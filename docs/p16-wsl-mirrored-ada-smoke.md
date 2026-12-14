# P16 WSL Mirrored Networking and Ada Smoke

Stand: 2026-12-14

## Network

- Windows `.wslconfig`: `networkingMode=mirrored` confirmed.
- Windows Ethernet and P16 WSL `eth0` use the same live LAN address: `192.168.0.123`.
- `/etc/wsl.conf`: `generateHosts=false` and `systemd=true`.
- `/etc/hosts` is clean for P16:
  - `192.168.0.196 hp hp.local`
  - `192.168.0.123 p16 p16.local p16-wsl p16-wsl.local`
- Live-address caveat: `192.168.0.123` is currently the confirmed P16 LAN address, so it is retained as the P16 address rather than replaced with an unobserved address.

## SSH and HP Health

- `ssh hp 'hostname'` succeeded and returned `hp`.
- `ssh hp-wlan` is configured for the same address `192.168.0.196`.
- `http://hp.local:8088/health` returned healthy status.
- `http://192.168.0.196:8088/health` returned healthy status.

## Ada Ports and Firewall

- Engine: loopback-only listener `127.0.0.1:30031`.
- Forwarder: loopback and P16 LAN listener `30032`; unit `llm-basalt-ada-forwarder.service` is active.
- UFW is active. Rule: `30032/tcp ALLOW IN 192.168.0.0/24`.
- `30031/tcp` is not exposed by the forwarder and the engine listener remains loopback-only.
- Health checks passed:
  - `http://127.0.0.1:30032/health`
  - `http://p16.local:30032/health`
  - `http://127.0.0.1:30031/health`
- Model checks passed:
  - `http://127.0.0.1:30032/v1/models`
  - `http://p16.local:30032/v1/models`

## Chat Smoke

- Direct Ada forwarder chat accepted the requested model string `Qwen4-35B-A3B UD-Q5_K_M` and returned exactly `ADA_OK`.
- Live forwarder health currently reports model id `qwen4-ada` and the loaded Ada process is a Swift checkpoint, not the UD-Q5_K_M baseline.
- LiteLLM model catalogue exposes both `qwen4-ada` and `qwen4-auto`.
- P16 LiteLLM and HP local LiteLLM chat calls with both names completed; their replies were not exact-reply smoke replies and are intentionally not used as the direct Ada exact-reply proof.

## LiteLLM Routes

- Ada route: `http://host.containers.internal:30032/v1`
- HP route: `http://hp.local:8088/v1`
- No P16 LiteLLM model route uses a literal LAN IP.

## Open Errors

- The UD-Q5_K_M baseline pack is absent from the expected P16 model location, so the baseline checkpoint cannot currently be restored through the P16 runner.
- The live Ada process remains on Swift NVFP4 until the UD-Q5_K_M basalt pack is restored.
- No DeepSeek or GPU1 activation was attempted. No GPU power limits or other models were changed.
