#!/usr/bin/env bash
set -euo pipefail
repo=${KNOWLEDGE_CODE_REPO:-/srv/community-repos/hp-npu-openvino}
config=${KNOWLEDGE_BRIDGE_SCRIPT:-/srv/luni-repos/llm-infra-setup/scripts/llm-mcp-podman-bridge.py}
install -m 0755 "$config" "$HOME/.local/bin/llm-mcp-podman-bridge.py"
install -m 0644 "$repo/quadlets/llm-knowledge-mcp.service" "$HOME/.config/systemd/user/llm-knowledge-mcp.service"
install -m 0644 "$repo/quadlets/llm-knowledge-reindex.service" "$HOME/.config/systemd/user/llm-knowledge-reindex.service"
install -m 0644 "$repo/quadlets/llm-knowledge-reindex.timer" "$HOME/.config/systemd/user/llm-knowledge-reindex.timer"
install -m 0644 "$repo/quadlets/llm-knowledge-backup.service" "$HOME/.config/systemd/user/llm-knowledge-backup.service"
install -m 0644 "$repo/quadlets/llm-knowledge-backup.timer" "$HOME/.config/systemd/user/llm-knowledge-backup.timer"
systemctl --user daemon-reload
"/srv/luni-repos/llm-infra-setup/scripts/73-setup-knowledge-roles.sh"
psql 'postgresql://postgres@127.0.0.1:5433/knowledge' -v ON_ERROR_STOP=1 -f "$repo/scripts/migrate-knowledge-schema.sql"
systemctl --user enable --now llm-knowledge-reindex.timer llm-knowledge-backup.timer
systemctl --user restart llm-mcp-podman-bridge.service
printf 'knowledge hardening units installed\n'
