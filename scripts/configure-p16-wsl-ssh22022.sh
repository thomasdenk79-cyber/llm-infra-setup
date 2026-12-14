#!/bin/bash
set -e
sudo mkdir -p /etc/ssh/sshd_config.d
cat <<EOF | sudo tee /etc/ssh/sshd_config.d/99-p16-wsl.conf >/dev/null
ListenAddress 127.0.0.1
Port 22022
EOF
sudo sshd -t
sudo systemctl enable --now sshd
