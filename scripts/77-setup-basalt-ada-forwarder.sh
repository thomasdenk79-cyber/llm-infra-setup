#!/usr/bin/env bash
set -Eeuo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
ACTION="${1:---plan}"
UNIT_NAME=llm-basalt-ada-forwarder.service
UNIT="$HOME/.config/systemd/user/$UNIT_NAME"
UPSTREAM_PORT=30031
FORWARD_PORT=30032

if [ "$ACTION" = "--plan" ]; then
  cat <<PLAN
Basalt Ada forwarder plan
  upstream: 127.0.0.1:$UPSTREAM_PORT
  forward: $FORWARD_PORT
  purpose: LiteLLM and Prometheus reach the loopback engine
  unit: $UNIT
Next: $0 --apply
PLAN
  exit 0
fi

if [ "$ACTION" = "--check" ]; then
  failures=0
  [ -f "$UNIT" ] || { echo "FAIL unit file"; failures=$((failures+1)); }
  systemctl --user is-enabled "$UNIT_NAME" >/dev/null 2>&1 || { echo "FAIL unit disabled"; failures=$((failures+1)); }
  systemctl --user is-active "$UNIT_NAME" >/dev/null 2>&1 || { echo "FAIL unit inactive"; failures=$((failures+1)); }
  curl -fsS --max-time 3 "http://127.0.0.1:$UPSTREAM_PORT/v1/models" >/dev/null 2>&1 || { echo "FAIL upstream"; failures=$((failures+1)); }
  curl -fsS --max-time 3 "http://127.0.0.1:$FORWARD_PORT/v1/models" >/dev/null 2>&1 || { echo "FAIL forward"; failures=$((failures+1)); }
  [ "$failures" -eq 0 ] && echo "OK Basalt Ada forwarder"
  exit "$failures"
fi

if [ "$ACTION" = "--uninstall" ]; then
  systemctl --user disable --now "$UNIT_NAME" 2>/dev/null || true
  rm -f "$UNIT"
  systemctl --user daemon-reload
  echo "Basalt Ada forwarder removed"
  exit 0
fi

[ "$ACTION" = "--apply" ] || { echo "usage: $0 --plan|--apply|--check|--uninstall" >&2; exit 2; }

curl -fsS --max-time 3 "http://127.0.0.1:$UPSTREAM_PORT/v1/models" >/dev/null || {
  echo "Basalt Ada upstream port $UPSTREAM_PORT is not ready" >&2
  exit 1
}
mkdir -p "$HOME/.config/systemd/user"
install -m 0644 "$root/systemd/$UNIT_NAME" "$UNIT"
systemctl --user daemon-reload
systemctl --user enable --now "$UNIT_NAME"

for i in $(seq 1 30); do
  if curl -fsS --max-time 3 "http://127.0.0.1:$FORWARD_PORT/v1/models" >/dev/null 2>&1; then
    echo "FORWARD_READY_AFTER=$((i*2))s"
    echo "NEXT: $0 --check"
    exit 0
  fi
  sleep 2
done

echo "TIMEOUT: Basalt Ada forwarder did not become ready" >&2
journalctl --user -u "$UNIT_NAME" -n 30 --no-pager >&2 || true
exit 1
