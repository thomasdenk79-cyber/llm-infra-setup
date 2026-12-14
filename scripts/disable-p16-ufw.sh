#!/usr/bin/env bash
# P16/WSL: UFW-Haertung gegen Policy-Reaktivierung.
# Ein Policy-Agent hat UFW wieder aktiviert und blockierte damit im
# Mirrored-Netzwerk sogar Loopback (30031/30032/4000/22022/5432 haengen
# im Timeout, der P16->HP-Tunnel brach). Fix:
#  1) UFW deaktivieren (LAN-Freigaebe laeuft ueber die Windows-Firewall)
#  2) Vorsorge-Regeln: falls UFW wieder aktiv wird, bleiben unsere Ports
#     auf loopback0/lo allowlisted.
set -euo pipefail
if command -v ufw >/dev/null 2>&1; then
  for p in 30031 30032 4000 22022 5432; do
    sudo ufw allow in on loopback0 to any port "$p" proto tcp >/dev/null 2>&1 || true
    sudo ufw allow in on lo to any port "$p" proto tcp >/dev/null 2>&1 || true
  done
  status=$(sudo ufw status 2>/dev/null | head -1 || true)
  if echo "$status" | grep -qi active; then
    sudo ufw disable
    echo "ufw deaktiviert (Vorsorge-Regeln fuer loopback gesetzt)"
  else
    echo "ufw inaktiv (Vorsorge-Regeln fuer loopback gesetzt)"
  fi
fi