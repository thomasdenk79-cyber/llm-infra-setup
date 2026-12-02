# P16 Ubuntu 24.04 port

This document lists CachyOS and WSL assumptions found in live setup files.
Ubuntu/P16 values are supplied by `config/host.env`; scripts must detect the host platform rather than assume P16.

| Assumption | File:line | Ubuntu/P16 handling |
|---|---|---|
| `.cachyos-x8664` host names in generated units/proxy/dashboard content | `quadlet/homepage.container:17`; `quadlet/llm-node-exporter.container:23`; `config/homepage/services.yaml:405`; `config/monitoring/alertmanager.yml:56` | Host-derived names remain optional; P16 monitoring uses `host.env` and loopback addresses. No hard-coded P16 hostname is required. |
| `/srv/llm/models` model root | `scripts/40-download-model.sh:7`; `scripts/doctor.sh:21`; `scripts/collect-host-facts.sh:21`; `scripts/20-zfs-setup.sh:39,76,78`; `scripts/backup.sh:113` | P16 data root is `/srv/llm-models` via `LLM_MODELS_DIR` in `config/host.env`. ZFS scripts are unused on this host and must not create storage. |
| `pacman` package manager | `scripts/10-install-packages.sh:12`; `scripts/15-install-tools.sh:9`; `scripts/35-install-nvidia-driver.sh:14,22,26`; `scripts/75-setup-local-dns.sh:73,190`; `scripts/74-setup-local-proxy.sh:592,721,722,723` | Ubuntu package operations use the named apt packages owned by H2; monitoring deployment detects existing tools and does not call pacman. |
| `/opt/cuda` CUDA assumption | No active P16 script reference found; NVIDIA uses `/usr/local/cuda-13.5` on P16. | Do not synthesize `/opt/cuda`; container and host setup use installed CUDA paths and CDI. |
| WSL CDI mode and `/dev/dxg` assumptions | `scripts/30-nvidia-podman.sh:20-24`; `scripts/deploy-ready.sh:32-54`; `config/pennyroyal/serve-flash-next-frspec.sh:183,220-263`; `quadlet/pennyroyal.container:27,29,77` | `scripts/30-nvidia-podman.sh` uses native CDI unless `/proc/sys/fs/binfmt_misc/WSLInterop` exists. Native P16 keeps `nvidia-cdi-refresh` and its Podman 4.9 compatibility drop-in unchanged. |

## P16 runtime values

- GPU UUID: `GPU-780d3589-9811-40ec-db66-93a9146697f3`
- Engine: `127.0.0.1:30000`
- CDI device: `nvidia.com/gpu=GPU-780d3589-9811-40ec-db66-93a9146697f3`
- Live model root: `/srv/llm-models`
- Mutable data root: `~/.local/share/llm-infra`

The final row's UUID is typo-safe: use the exact architecture UUID `GPU-780d3589-9811-40ec-db66-93a9146697f3`.
