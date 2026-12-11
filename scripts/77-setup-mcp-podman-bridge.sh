#!/usr/bin/env bash
# MCP services into the LiteLLM Podman network without SSH.
# Lab listeners remain openly bound; do not add firewall or LAN-auth rules.
#
#   ./scripts/77-setup-mcp-podman-bridge.sh           install and start
#   ./scripts/77-setup-mcp-podman-bridge.sh --check   verify only
set -Eeuo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
source "${root}/lib/common.sh"
source "${root}/lib/units.sh"

systemd_user_dir="${HOME}/.config/systemd/user"
bridge_script="${HOME}/.local/bin/llm-mcp-podman-bridge.py"
bridge_unit="${systemd_user_dir}/llm-mcp-podman-bridge.service"

if [[ "${1:-}" == "--check" ]]; then
  missing=0
  [[ -x "${bridge_script}" ]] || {
    echo "FEHLT: ${bridge_script}"
    missing=1
  }
  [[ -f "${bridge_unit}" ]] || {
    echo "FEHLT: ${bridge_unit}"
    missing=1
  }
  unit_is_active llm-mcp-podman-bridge.service || {
    echo "FEHLT: llm-mcp-podman-bridge.service laeuft nicht"
    missing=1
  }
  if ! ss -ltn | grep -Fq ':18091 ' || ! ss -ltn | grep -Fq ':18092 '; then
    echo "FEHLT: MCP bridge listener 18091/18092"
    missing=1
  fi
  [[ "${missing}" == 0 ]] && echo "OK: MCP Podman bridge laeuft"
  exit "${missing}"
fi

need_cmd python3 'Jetzt ausfuehren: make install'
python3 -c 'import ast,sys; ast.parse(open(sys.argv[1]).read())' \
  "${root}/scripts/llm-mcp-podman-bridge.py"
install -d -m 0755 "${HOME}/.local/bin"
install -m 0755 \
  "${root}/scripts/llm-mcp-podman-bridge.py" \
  "${bridge_script}"
install_systemd_units "${systemd_user_dir}" llm-mcp-podman-bridge.service
systemd_reload
systemctl --user enable --now llm-mcp-podman-bridge.service >/dev/null 2>&1 || true
systemctl --user restart llm-mcp-podman-bridge.service

log 'MCP Podman bridge installiert.'
