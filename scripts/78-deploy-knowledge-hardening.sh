#!/usr/bin/env bash
set -euo pipefail
repo=${KNOWLEDGE_CODE_REPO:-/srv/community-repos/hp-npu-openvino}
config=${KNOWLEDGE_BRIDGE_SCRIPT:-/srv/luni-repos/llm-infra-setup/scripts/llm-mcp-podman-bridge.py}
install -m 0755 "$config" "$HOME/.local/bin/llm-mcp-podman-bridge.py"
systemctl --user daemon-reload
"$repo/scripts/setup-knowledge-postgres.sh"
PREFERRED_DEVICE=NPU "$repo/scripts/setup.sh" --preferred-device NPU --skip-bootstrap --skip-opencode
"/srv/luni-repos/llm-infra-setup/scripts/73-setup-knowledge-roles.sh"
systemctl --user restart llm-mcp-podman-bridge.service
printf 'knowledge hardening units installed\n'
