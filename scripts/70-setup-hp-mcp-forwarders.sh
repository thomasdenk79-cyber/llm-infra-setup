#!/usr/bin/env bash
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
unit_dir="$HOME/.config/systemd/user"
install -d -m 0755 "$unit_dir"
for spec in local-ai:8091:18091 knowledge:8092:18092; do
  IFS=: read -r name remote_port local_port <<<"$spec"
  unit="$unit_dir/llm-hp-mcp-$name.service"
  cat > "$unit" <<EOF
[Unit]
Description=HP $name MCP loopback forwarder
After=network-online.target
Wants=network-online.target
[Service]
ExecStart=/usr/bin/autossh -M 0 -N -L 127.0.0.1:$local_port:127.0.0.1:$remote_port -L 192.168.0.203:$local_port:127.0.0.1:$remote_port -o BatchMode=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes z000g9hu@192.168.0.93
Restart=always
RestartSec=10
[Install]
WantedBy=default.target
EOF
done
systemctl --user daemon-reload
systemctl --user enable --now llm-hp-mcp-local-ai.service llm-hp-mcp-knowledge.service
systemctl --user restart llm-hp-mcp-local-ai.service llm-hp-mcp-knowledge.service
systemctl --user is-active llm-hp-mcp-local-ai.service llm-hp-mcp-knowledge.service
