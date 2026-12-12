#!/usr/bin/env bash
set -Eeuo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
ACTION="${1:---plan}"
UNIT_DIR="$HOME/.config/systemd/user"
UNIT_NAME=basalt-ada.service
UNIT="$UNIT_DIR/$UNIT_NAME"
RELEASE=/srv/llm-tools/basalt-ada-forkhead-k8v4-release-20261212
BINARY="$RELEASE/bin/basalt"
PORT=30031

api_ready() {
  curl -fsS --max-time 3 "http://127.0.0.1:${PORT}/v1/models" >/dev/null 2>&1
}
metrics_ready() {
  curl -fsS --max-time 3 "http://127.0.0.1:${PORT}/metrics?format=prometheus" >/dev/null 2>&1
}

if [ "$ACTION" = "--plan" ]; then
  cat <<PLAN
Basalt Ada production plan
  tag: v0.7.2-ada.4-forkhead-k8v4-20261212
  head: 12289f8b2d1a9572f564d66558ed232e6066d475
  checkpoint: UD-Q5_K_M
  port: 30031
  gpu: 0 only (RTX 3500 Ada)
  kv: k8v4
  kv-resident: 0
  pool-workers: 8
  unit: $UNIT
Next: $0 --apply
PLAN
  exit 0
fi

if [ "$ACTION" = "--check" ]; then
  failures=0
  [ -x "$BINARY" ] || { echo "FAIL binary"; failures=$((failures+1)); }
  ACTUAL=$(sha256sum "$BINARY" 2>/dev/null | awk '{print $1}')
  EXPECTED=$(python3 -c 'import json;print(json.load(open("/srv/llm-tools/basalt-ada-forkhead-k8v4-release-20261212/RELEASE.json"))["sha256"])' 2>/dev/null || true)
  [ "$ACTUAL" = "$EXPECTED" ] || { echo "FAIL binary hash"; failures=$((failures+1)); }
  [ -f "$UNIT" ] || { echo "FAIL unit file"; failures=$((failures+1)); }
  systemctl --user is-enabled "$UNIT_NAME" >/dev/null 2>&1 || { echo "FAIL unit disabled"; failures=$((failures+1)); }
  systemctl --user is-active "$UNIT_NAME" >/dev/null 2>&1 || { echo "FAIL unit inactive"; failures=$((failures+1)); }
  api_ready || { echo "FAIL API"; failures=$((failures+1)); }
  metrics_ready || { echo "FAIL metrics"; failures=$((failures+1)); }
  [ "$failures" -eq 0 ] && echo "OK Basalt Ada production"
  exit "$failures"
fi

if [ "$ACTION" = "--uninstall" ]; then
  systemctl --user disable --now "$UNIT_NAME" 2>/dev/null || true
  rm -f "$UNIT"
  systemctl --user daemon-reload
  echo "Basalt Ada unit removed; release files remain intact"
  exit 0
fi

[ "$ACTION" = "--apply" ] || { echo "usage: $0 --plan|--apply|--check|--uninstall" >&2; exit 2; }

[ -x "$BINARY" ] || { echo "missing release binary: $BINARY" >&2; exit 1; }
[ -f "$RELEASE/RELEASE.json" ] || { echo "missing release manifest" >&2; exit 1; }
ACTUAL=$(sha256sum "$BINARY" | awk '{print $1}')
EXPECTED=$(python3 -c 'import json;print(json.load(open("/srv/llm-tools/basalt-ada-forkhead-k8v4-release-20261212/RELEASE.json"))["sha256"])')
[ "$ACTUAL" = "$EXPECTED" ] || { echo "release binary hash mismatch" >&2; exit 1; }

ADA_LINE=$(nvidia-smi --query-gpu=index,name --format=csv,noheader 2>/dev/null | grep 'NVIDIA RTX 3500 Ada' | head -1 || true)
ADA_IDX=$(printf '%s' "$ADA_LINE" | sed 's/,.*//' | tr -d ' ')
[ "$ADA_IDX" = "0" ] || { echo "Refused: Ada GPU index is '${ADA_IDX:-missing}', expected 0" >&2; exit 1; }

mkdir -p "$UNIT_DIR"
install -m 0644 "$root/systemd/$UNIT_NAME" "$UNIT"
systemctl --user daemon-reload
systemctl --user enable --now "$UNIT_NAME"

for i in $(seq 1 120); do
  if api_ready; then
    curl -fsS --max-time 5 "http://127.0.0.1:${PORT}/v1/models" >/tmp/basalt-ada-models.json
    cat >/tmp/basalt-ada-receipt.json <<RECEIPT
{"arm":"basalt-ada-forkhead-k8v4","tag":"v0.7.2-ada.4-forkhead-k8v4-20261212","head":"12289f8b2d1a9572f564d66558ed232e6066d475","gpu_index":0,"kv":"k8v4","kv_resident":0,"pool_workers":8,"port":30031,"sha256":"$ACTUAL"}
RECEIPT
    echo "API_READY_AFTER=$((i*5))s"
    head -c 500 /tmp/basalt-ada-models.json
    echo
    echo "NEXT: $0 --check"
    exit 0
  fi
  sleep 5
done

echo "TIMEOUT: Basalt Ada did not become ready" >&2
journalctl --user -u "$UNIT_NAME" -n 30 --no-pager >&2 || true
exit 1
