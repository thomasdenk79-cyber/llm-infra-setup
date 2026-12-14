#!/usr/bin/env bash
set -Eeuo pipefail

# shellcheck disable=SC2034
RELEASE_TAG=v0.7.2-ada.4-forkhead-k8v4-20261212
RELEASE_DIR=/srv/llm-tools/basalt-ada-forkhead-k8v4-release-20261212
if [ -x "$RELEASE_DIR/bin/basalt" ]; then
  WORKTREE=/srv/community-repos/basalt-ada-forkhead-k8v4-release-20261212
  BINARY="$RELEASE_DIR/bin/basalt"
else
  WORKTREE=/srv/community-repos/basalt-ada-latest
  BINARY="$WORKTREE/bin/basalt"
fi
MODEL=${BASALT_ADA_MODEL:-/srv/llm-models/Qwen4-35B-A3B-GGUF-basalt/Qwen4-35B-A3B-UD-Q5_K_M.basalt.partial}
PROFILE=${BASALT_ADA_PROFILE:-/srv/llm-models/Qwen4-35B-A3B-Basalt/profile/qwen4exp-40x256.prof}

# Measurement-window memory profile. The defaults preserve the production
# placement; the low-memory override only changes host-RAM placement, not the
# model, KV format, GPU, port or API.
BASALT_ADA_PLE_IO=${BASALT_ADA_PLE_IO:-ram}
BASALT_ADA_KV=${BASALT_ADA_KV:-k8v4}
BASALT_ADA_RESIDENT_BUDGET_GIB=${BASALT_ADA_RESIDENT_BUDGET_GIB:-12}
BASALT_ADA_CHECKPOINT_POOL_MIB=${BASALT_ADA_CHECKPOINT_POOL_MIB:-1024}
BASALT_ADA_PROMPT_CACHE=${BASALT_ADA_PROMPT_CACHE:-4}
BASALT_ADA_CONVERSATION_CACHE_MIB=${BASALT_ADA_CONVERSATION_CACHE_MIB:-3072}
BASALT_ADA_CONVERSATION_CACHE_SLOTS=${BASALT_ADA_CONVERSATION_CACHE_SLOTS:-4}
BASALT_ADA_EXPERT_PLACEMENT=${BASALT_ADA_EXPERT_PLACEMENT:-resident}

case "$BASALT_ADA_PLE_IO" in
  direct|ram) ;;
  *) echo "invalid BASALT_ADA_PLE_IO: $BASALT_ADA_PLE_IO" >&2; exit 1 ;;
esac
case "$BASALT_ADA_KV" in
  k8v4|int8|nvfp4) ;;
  *) echo "invalid BASALT_ADA_KV: $BASALT_ADA_KV" >&2; exit 1 ;;
esac
case "$BASALT_ADA_EXPERT_PLACEMENT" in
  resident|mmap) ;;
  *) echo "invalid BASALT_ADA_EXPERT_PLACEMENT: $BASALT_ADA_EXPERT_PLACEMENT" >&2; exit 1 ;;
esac
for value in \
  "$BASALT_ADA_RESIDENT_BUDGET_GIB" \
  "$BASALT_ADA_CHECKPOINT_POOL_MIB" \
  "$BASALT_ADA_PROMPT_CACHE" \
  "$BASALT_ADA_CONVERSATION_CACHE_MIB" \
  "$BASALT_ADA_CONVERSATION_CACHE_SLOTS"; do
  [[ "$value" =~ ^[0-9]+$ ]] || { echo "invalid numeric Basalt Ada memory setting: $value" >&2; exit 1; }
done

expert_placement_args=(--resident-experts)
if [[ "$BASALT_ADA_EXPERT_PLACEMENT" = mmap ]]; then
  expert_placement_args=(--mmap-experts)
fi

# The engine CLI requires --resident-budget-gib to be a positive number; the
# internal default (flag omitted) is resident_budget=0, i.e. no resident
# experts. Passing an explicit 0 is rejected, so omit the flag for 0.
resident_budget_args=(--resident-budget-gib "$BASALT_ADA_RESIDENT_BUDGET_GIB")
if [[ "$BASALT_ADA_RESIDENT_BUDGET_GIB" = 0 ]]; then
  resident_budget_args=()
fi

[ -x "$BINARY" ] || { echo "missing release binary: $BINARY" >&2; exit 1; }
[ -x "$WORKTREE/.venv/bin/python" ] || { echo "missing worktree python: $WORKTREE/.venv/bin/python" >&2; exit 1; }
[ -r "$MODEL" ] || { echo "missing model pack: $MODEL" >&2; exit 1; }
[ -r "$PROFILE" ] || { echo "missing expert profile: $PROFILE" >&2; exit 1; }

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
  --expert-profile "$PROFILE" \
  --host 127.0.0.1 --port 30031 --gpu 0 --allowed-host host.containers.internal \
  --kv "$BASALT_ADA_KV" --kv-resident 0 \
  --expert-cache auto --pool-workers 8 \
  --adapt-swaps 96 --peer-adapt-swaps 0 --prefill-cpu-share 0 \
  --vram-reserve-mib 128 --ram-reserve-mib 2048 \
  "${resident_budget_args[@]}" \
  --checkpoint-pool-mib "$BASALT_ADA_CHECKPOINT_POOL_MIB" \
  --prompt-cache "$BASALT_ADA_PROMPT_CACHE" \
  --conversation-cache-mib "$BASALT_ADA_CONVERSATION_CACHE_MIB" \
  --conversation-cache-slots "$BASALT_ADA_CONVERSATION_CACHE_SLOTS" \
  --conversation-cache-disk-mib 0 \
  --max-context 262144 --fit-max-tokens --ple-io "$BASALT_ADA_PLE_IO" \
  "${expert_placement_args[@]}"
