#!/usr/bin/env bash
# PostgreSQL-Exporter fuer die LiteLLM-Statistikdatenbank (Anfragen, Kosten,
# Schluessel-/Modellstatistik) installieren.
#
# Der Exporter haengt zusaetzlich am Inferenz-Netz (Erreichbarkeit der
# Datenbank) und am Beobachtungs-Netz (Scrape durch Prometheus). Der
# Verbindungsschluessel liegt in ~/.config/llm-infra/postgres-exporter.env
# (0600) und wird aus der bestehenden litellm.env-DATABASE_URL abgeleitet -
# nie ausgegeben, nie eingegeben.
#
#   ./scripts/68-install-postgres-exporter.sh          einrichten und starten
#   ./scripts/68-install-postgres-exporter.sh --check  Zustand pruefen
set -Eeuo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
source "${root}/lib/common.sh"

lock_feld() { awk -F': ' -v f="$1" '$1==f{gsub(/ /,"",$2); print $2; exit}' "${root}/versions.lock" 2>/dev/null || true; }
pg_image="$(lock_feld postgres_exporter_image)"
[[ -z "${pg_image}" ]] && pg_image="docker.io/prometheuscommunity/postgres-exporter:$(lock_feld postgres_exporter)"
pg_digest="$(lock_feld postgres_exporter_image_digest)"
[[ -n "${pg_digest}" && "${pg_image}" != *"@sha256:"* ]] && pg_image="${pg_image}@${pg_digest}"

secrets_dir="${LLM_INFRA_SECRETS_DIR:-${HOME}/.config/llm-infra}"
env_file="${secrets_dir}/postgres-exporter.env"
litellm_env="${secrets_dir}/litellm.env"

if [[ "${1:-}" == "--check" ]]; then
  if podman ps --format '{{.Names}}' 2>/dev/null | grep -qx llm-postgres-exporter; then
    log 'llm-postgres-exporter laeuft.'
  else
    log 'llm-postgres-exporter laeuft NICHT (dieses Skript ausfuehren).'
    exit 1
  fi
  exit 0
fi

# --- Schluesseldatei aus der bestehenden Gateway-Env ableiten (idempotent) ---
if [[ ! -f "${env_file}" ]]; then
  [[ -f "${litellm_env}" ]] || die "Fehlt: ${litellm_env} - zuerst 60-install-gateway.sh laufen lassen."
  dsn="$(awk -F= '/^DATABASE_URL=/{print substr($0,14); exit}' "${litellm_env}")"
  [[ -n "${dsn}" ]] || die "DATABASE_URL nicht gefunden in ${litellm_env}"
  ( umask 077; printf 'DATA_SOURCE_NAME=%s\n' "${dsn}" > "${env_file}" )
  chmod 600 "${env_file}"
  log 'postgres-exporter.env erzeugt (Schluessel aus litellm.env uebernommen, nicht ausgegeben).'
else
  log 'postgres-exporter.env vorhanden.'
fi

# --- DSN-Korrekturen (idempotent) ---
# Host: der Netz-Alias des Datenbank-Containers im Inferenz-Netz lautet
# "postgres" (der Name "litellm-postgres" ist der Containername und im
# DNS nicht naumlosbar, gemessen 2026-12-12). SSL: der Postgres laeuft
# ohne TLS; der libpq-Standard "prefer" scheitert sonst mit
# "SSL is not enabled on the server".
if [[ -f "${env_file}" ]] && grep -q '@litellm-postgres:' "${env_file}"; then
  tmp="$(mktemp)"
  sed 's/@litellm-postgres:/@postgres:/' "${env_file}" > "${tmp}"
  ( umask 077; cat "${tmp}" > "${env_file}" )
  rm -f "${tmp}"
  chmod 600 "${env_file}"
  log 'DSN-Host auf "postgres" (Netz-Alias im Inferenz-Netz) gestellt.'
fi
if [[ -f "${env_file}" ]] && grep -q '@postgres:' "${env_file}" && ! grep -q 'sslmode=' "${env_file}"; then
  tmp="$(mktemp)"
  sed 's#\(/litellm\)$#\1?sslmode=disable#' "${env_file}" > "${tmp}"
  ( umask 077; cat "${tmp}" > "${env_file}" )
  rm -f "${tmp}"
  chmod 600 "${env_file}"
  log 'DSN um sslmode=disable ergaenzt (Postgres ohne TLS, libpq-Standard scheitert).'
fi

# --- Bild + Quadlet ---
podman image exists "${pg_image}" || podman pull "${pg_image}"
src="${root}/quadlet/llm-postgres-exporter.container"
[[ -f "${src}" ]] || die "Fehlt: ${src}"
unit_dir="${HOME}/.config/containers/systemd"
install -d -m 0755 "${unit_dir}"
sed -e "s#@CONFIG_ROOT@#${root}#g" \
    -e "s#@PGEXPORTER_IMAGE@#${pg_image}#g" \
    -e "s#@PGEXP_NETWORKS@#llm-inference.network#g" \
    -e "s#@PGEXP_NETWORKS2@#llm-observability.network#g" \
    "${src}" > "${unit_dir}/llm-postgres-exporter.container.tmp"
mv "${unit_dir}/llm-postgres-exporter.container.tmp" "${unit_dir}/llm-postgres-exporter.container"
systemctl --user daemon-reload
systemctl --user enable --now llm-postgres-exporter.service 2>/dev/null || systemctl --user start llm-postgres-exporter.service
log 'llm-postgres-exporter installiert und gestartet (Scrape-Ziel: llm-postgres-exporter:9187).'
