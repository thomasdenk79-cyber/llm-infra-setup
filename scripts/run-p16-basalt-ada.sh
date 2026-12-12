#!/usr/bin/env bash
set -Eeuo pipefail

# shellcheck disable=SC2034
RELEASE_TAG=v0.7.2-ada.4-forkhead-k8v4-20261212
RELEASE_DIR=/srv/llm-tools/basalt-ada-forkhead-k8v4-release-20261212
WORKTREE=/srv/community-repos/basalt-ada-forkhead-k8v4-release-20261212
BINARY="$RELEASE_DIR/bin/basalt"
MODEL=/srv/llm-models/Qwen4-35B-A3B-GGUF-basalt/Qwen4-35B-A3B-UD-Q5_K_M.basalt
PROFILE=/srv/llm-models/Qwen4-35B-A3B-Basalt/profile/qwen4exp-40x256.prof

[ -x "$BINARY" ] || { echo "missing release binary: $BINARY" >&2; exit 1; }
[ -x "$WORKTREE/.venv/bin/python" ] || { echo "missing worktree python: $WORKTREE/.venv/bin/python" >&2; exit 1; }

ADA_LINE=$(nvidia-smi --query-gpu=index,name --format=csv,noheader 2>/dev/null | grep 'NVIDIA RTX 3500 Ada' | head -1 || true)
ADA_IDX=$(printf '%s' "$ADA_LINE" | sed 's/,.*//' | tr -d ' ')
[ "$ADA_IDX" = "0" ] || { echo "Refused: Ada GPU index is '${ADA_IDX:-missing}', expected 0" >&2; exit 1; }

export CUDA_DEVICE_ORDER=PCI_BUS_ID
export CUDA_VISIBLE_DEVICES=0
export PYTHONUNBUFFERED=1
cd "$WORKTREE"

exec "$WORKTREE/.venv/bin/python" -m serve.server \
  --engine-bin "$BINARY" \
  --model "$MODEL" \
  --expert-profile "$PROFILE" \
  --host 127.0.0.1 --port 30031 --gpu 0 --allowed-host host.containers.internal \
  --kv k8v4 --kv-resident 0 \
  --expert-cache auto --pool-workers 8 \
  --adapt-swaps 96 --peer-adapt-swaps 0 --prefill-cpu-share 0 \
  --vram-reserve-mib 128 --ram-reserve-mib 2048 --resident-budget-gib 12 \
  --checkpoint-pool-mib 1024 --prompt-cache 4 \
  --conversation-cache-mib 3072 --conversation-cache-slots 4 --conversation-cache-disk-mib 0 \
  --max-context 262144 --fit-max-tokens --ple-io ram --resident-experts
