#!/usr/bin/env bash
# Grafana Tempo (Traces) fuer den LLM-Stack installieren.
#
# Tempo nimmt OTLP-Traces im Beobachtungsnetz entgegen (kein PublishPort,
# damit Traces nicht auf dem Host offen liegen). Die Grafana-Datenquelle
# "Tempo" (provisioniert in config/monitoring/grafana/provisioning) fragt im
# selben Netz ab. Alloy leitet OTLP weiter (config/monitoring/alloy.alloy).
#
#   ./scripts/67-install-tempo.sh            Quadlet erzeugen + starten
#   ./scripts/67-install-tempo.sh --check    Zustand pruefen, nichts aendern
set -Eeuo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
source "${root}/lib/common.sh"

lock_feld() { awk -F': ' -v f="$1" '$1==f{gsub(/ /,"",$2); print $2; exit}' "${root}/versions.lock" 2>/dev/null || true; }
tempo_image="$(lock_feld tempo_image)"
[[ -z "${tempo_image}" ]] && tempo_image="docker.io/grafana/tempo:$(lock_feld tempo)"
tempo_digest="$(lock_feld tempo_image_digest)"
[[ -n "${tempo_digest}" && "${tempo_image}" != *"@sha256:"* ]] && tempo_image="${tempo_image}@${tempo_digest}"

data_dir="${HOME}/.local/share/llm-infra/tempo"

if [[ "${1:-}" == "--check" ]]; then
  if podman ps --format '{{.Names}}' 2>/dev/null | grep -qx tempo; then
    if curl -sf -o /dev/null --max-time 5 http://127.0.0.1:3200/ready 2>/dev/null; then
      log 'tempo laeuft und ist bereit.'
    else
      log 'tempo-Container laeuft, /ready antwortet noch nicht (Anlaufzeit oder Config-Pruefung).'
    fi
  else
    log 'tempo laeuft NICHT (dieses Skript ausfuehren oder ./scripts/deploy-non-gpu.sh).'
    exit 1
  fi
  exit 0
fi

install -d -m 0700 "${data_dir}"

# Bild vorziehen, damit der erste Start nicht am Netzwerk haengt.
podman image exists "${tempo_image}" || podman pull "${tempo_image}"

# Quadlet rendern (Platzhalter einsetzen) und starten.
tempo_src="${root}/quadlet/tempo.container"
[[ -f "${tempo_src}" ]] || die "Fehlt: ${tempo_src}"
unit_dir="${HOME}/.config/containers/systemd"
install -d -m 0755 "${unit_dir}"
sed -e "s#@CONFIG_ROOT@#${root}#g" \
    -e "s#@TEMPO_IMAGE@#${tempo_image}#g" \
    "${tempo_src}" > "${unit_dir}/tempo.container.tmp"
mv "${unit_dir}/tempo.container.tmp" "${unit_dir}/tempo.container"
# Die Units kommen aus dem Podman-Quadlet-Generator; bei erzeugten Units ist
# "enable" nicht erlaubt (Generator-Units sind nicht persistent verlinkt),
# deshalb: enable versuchen, sonst direkt starten (wie lib/units.sh es tut).
systemctl --user daemon-reload
systemctl --user enable --now tempo.service 2>/dev/null || systemctl --user start tempo.service
log 'tempo installiert und gestartet (OTLP nur im Containernetz, Such-API ueber Grafana).'
