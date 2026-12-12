#!/usr/bin/env bash
# Dedizierter, interner Redis fuer die Modellgruppe `qwen4-auto`:
#   - Session-Pins (Caller + Modellgruppe + echte Session-ID)
#   - Health-State der beiden Backends (HP / Ada)
# Der Redis ist AUSCHLIESSLICH intern: kein PublishPort, nur im Container-Netz
# `llm-inference` erreichbar (dort laeuft auch der LiteLLM-Proxy). Persistenz
# ueber AOF (appendonlyfile), damit Pins/Health einen Proxy-Neustart ueberstehen
# (Pflichttest R15).
#
#   ./scripts/63-install-redis.sh            Quadlet erzeugen + Secret anlegen
#   ./scripts/63-install-redis.sh --check    nur Zustand melden, nichts aendern
set -Eeuo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
source "${root}/lib/common.sh"

lock_feld() { awk -F': ' -v f="$1" '$1==f{gsub(/ /,"",$2); print $2; exit}' "${root}/versions.lock" 2>/dev/null || true; }
: "${REDIS_IMAGE:=$(lock_feld redis_image)}"
[[ -z "${REDIS_IMAGE}" ]] && REDIS_IMAGE="docker.io/library/redis:$(lock_feld redis)"
redis_digest="$(lock_feld redis_image_digest)"
[[ -n "${redis_digest}" && "${REDIS_IMAGE}" != *"@sha256:"* ]] && REDIS_IMAGE="${REDIS_IMAGE}@${redis_digest}"

secrets_dir="${LLM_INFRA_SECRETS_DIR:-${HOME}/.config/llm-infra}"
secret_file="${secrets_dir}/redis.env"
gateway_env="${secrets_dir}/gateway.env"
data_dir="${HOME}/.local/share/llm-infra/redis"

if [[ "${1:-}" == "--check" ]]; then
  if podman ps --format '{{.Names}}' 2>/dev/null | grep -qx litellm-redis; then
    log 'litellm-redis laeuft.'
  else
    log 'litellm-redis laeuft NICHT (./scripts/deploy-non-gpu.sh oder make deploy-ready).'
  fi
  exit 0
fi

# --- Passwort (idempotent: einmal erzeugen, danach wiederverwenden) ----------
install -d -m 0700 "${secrets_dir}"
if [[ -f "${secret_file}" ]] && grep -q '^REDIS_PASSWORD=' "${secret_file}"; then
  # shellcheck disable=SC1090
  set -a; # shellcheck disable=SC1090
  source "${secret_file}"; set +a
  log 'redis.env vorhanden - Passwort wird wiederverwendet.'
else
  REDIS_PASSWORD="$(head -c 24 /dev/urandom | base64 | tr -d '/+=' | cut -c1-32)"
  ( umask 077; printf 'REDIS_PASSWORD=%s\n' "${REDIS_PASSWORD}" > "${secret_file}" )
  chmod 600 "${secret_file}"
  log 'redis.env erzeugt (Passwort nicht ausgegeben).'
fi

# --- Datenverzeichnis fuer AOF/RDB ------------------------------------------
install -d -m 0700 "${data_dir}"

# --- Redis-URL in die geteilte Gateway-Env schreiben (idempotent) ------------
# 60-install-gateway.sh leitet litellm.env aus gateway.env ab; QWEN4_AUTO_*
# muss daher in gateway.env stehen, damit ein erneuter Gateway-Deploy die
# Variablen nicht verwirft.
[[ -f "${gateway_env}" ]] || { install -d -m 0700 "${secrets_dir}"; : > "${gateway_env}"; chmod 600 "${gateway_env}"; }
redis_url="redis://:${REDIS_PASSWORD}@litellm-redis:6379/0"
if grep -q '^QWEN4_AUTO_REDIS_URL=' "${gateway_env}" 2>/dev/null; then
  # Vorhandenen Eintrag mit aktuellem Passwort synchron halten.
  tmp="$(mktemp)"
  awk -v u="${redis_url}" 'BEGIN{done=0} /^QWEN4_AUTO_REDIS_URL=/{if(!done){print "QWEN4_AUTO_REDIS_URL=" u; done=1}; next} {print}' "${gateway_env}" > "${tmp}"
  cat "${tmp}" > "${gateway_env}"; rm -f "${tmp}"
  chmod 600 "${gateway_env}"
else
  printf 'QWEN4_AUTO_REDIS_URL=%s\n' "${redis_url}" >> "${gateway_env}"
  chmod 600 "${gateway_env}"
fi
log 'QWEN4_AUTO_REDIS_URL in gateway.env ergaenzt/aktualisiert.'

# --- Quadlet erzeugen --------------------------------------------------------
install -d "${root}/quadlet"
cat > "${root}/quadlet/litellm-redis.container" <<UNIT
# GENERIERT von scripts/63-install-redis.sh - dort ändern, nicht hier.
[Unit]
Description=Redis for qwen4-auto session pins and health state
Wants=llm-inference-network.service

[Container]
Image=${REDIS_IMAGE}
ContainerName=litellm-redis
Network=llm-inference.network
# Kein PublishPort: intern. Nur Container im llm-inference-Netz (LiteLLM)
# erreichen den Redis; der Host-Port-Bereich bleibt unberuehrt.
EnvironmentFile=%h/.config/llm-infra/redis.env
Volume=%h/.local/share/llm-infra/redis:/data:Z,U
# Der Default-Entrypoint des Redis-Images gibt /bin/sh unveraendert durch; die
# Shell expandiert \$REDIS_PASSWORD aus der EnvironmentFile. so steht das Geheimnis
# nur in redis.env (0600, nie in Git) und nicht im Quadlet (in Git). AOF fuer
# Persistenz ueber Neustarts (R15); noeviction, damit Pins nicht still verworfen
# werden.
# WICHTIG: Der Quadlet-Key fuer den Container-Befehl heisst Exec= (nicht Command=;
# Command= wird vom podman-Quadlet-Generator 4.9.x als "unsupported key" abgelehnt
# und die .service wird dann Gar nicht erst erzeugt).
Exec=/bin/sh -c 'exec redis-server --requirepass "\$REDIS_PASSWORD" --appendonly yes --appendfsync everysec --save 900 1 --maxmemory-policy noeviction --port 6379 --dir /data'

[Service]
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
UNIT

log "Redis-Quadlet erzeugt: ${root}/quadlet/litellm-redis.container"
cat <<NEXT
Naechste Schritte:
  ./scripts/deploy-non-gpu.sh        (installiert + startet litellm-redis vor dem Gateway)
  oder: make deploy-ready
Pruefen:  ./scripts/63-install-redis.sh --check
NEXT