#!/usr/bin/env bash
# P16/WSL: UFW deaktivieren.
# Grund: Im Mirrored-Netzwerk blockierte UFW (default deny) auch Loopback-
# Verbindungen (30031/30032/4000/22022) -> Engines/Routeringen hingen im
# Timeout. LAN-Freigabe laeuft ueber die Windows-Firewall (Inbound default
# block), nicht ueber UFW in WSL.
set -euo pipefail
if command -v ufw >/dev/null 2>&1; then
  status=$(sudo ufw status 2>/dev/null | head -1 || true)
  if echo "$status" | grep -qi active; then
    sudo ufw disable
    echo "ufw deaktiviert"
  else
    echo "ufw bereits inaktiv"
  fi
fi