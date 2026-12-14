#!/bin/bash
# Ada-Stack: Engine (30031, loopback) + Forwarder (30032) als systemd-Units.
#-fruehere Version startete eine zweite Engine direkt auf 0.0.0.0:30032
#und kollidierte damit mit dem Forwarder. Jetzt nur Units sicherstellen.
set -u
systemctl --user enable --now basalt-ada.service llm-basalt-ada-forwarder.service >/dev/null 2>&1 || true
for _ in $(seq 1 60); do
  curl -fsS --max-time 3 http://127.0.0.1:30032/health >/dev/null 2>&1 && { echo "ada stack healthy"; exit 0; }
  sleep 2
done
echo "ada stack NOT healthy after 120s" >&2
exit 1
