#!/usr/bin/env bash
set -Eeuo pipefail

WORKTREE=/srv/community-repos/basalt-ada-latest
BINARY="$WORKTREE/bin/basalt"
MODEL=/home/z000g9hu/models/swift-qwen4-official/ukisai_Swift-Qwen4-35B-A3B-NVFP4.basalt

[ -x "$BINARY" ] || { echo "missing Ada engine binary: $BINARY" >&2; exit 1; }
[ -x "$WORKTREE/.venv/bin/python" ] || { echo "missing Ada worktree python: $WORKTREE/.venv/bin/python" >&2; exit 1; }
[ -r "$MODEL" ] || { echo "missing Ada model pack: $MODEL" >&2; exit 1; }

NVSMI=${NVSMI:-$(command -v nvidia-smi || true)}
[ -x "$NVSMI" ] || NVSMI=/usr/lib/wsl/lib/nvidia-smi
ADA_LINE=$("$NVSMI" --query-gpu=index,name --format=csv,noheader 2>/dev/null | grep 'NVIDIA RTX 3500 Ada' | head -1 || true)
ADA_IDX=$(printf '%s' "$ADA_LINE" | sed 's/,.*//' | tr -d ' ')
[ "$ADA_IDX" = "0" ] || { echo "Refused: Ada GPU index is '${ADA_IDX:-missing}', expected 0" >&2; exit 1; }

export CUDA_DEVICE_ORDER=PCI_BUS_ID
export CUDA_VISIBLE_DEVICES=0
export PYTHONUNBUFFERED=1
cd "$WORKTREE"

exec "$WORKTREE/.venv/bin/python" -m serve.server \
  --engine-bin "$BINARY" \
  --model "$MODEL" \
  --alias qwen4-ada \
  --host 127.0.0.1 \
  --port 30031 \
  --gpu 0 \
  --max-context 262144 \
  --max-running 2 \
  --kv-pool on \
  --allowed-host host.containers.internal \
  --allowed-host p16.local \
  --allowed-host p16-wsl.local
