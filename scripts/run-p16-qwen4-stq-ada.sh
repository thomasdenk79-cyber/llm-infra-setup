#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE=/srv/llm-tools/basalt-qwen4-stq-ada
MODEL=/srv/llm-models/Qwen4-35B-A3B-STQ-Basalt/Qwen4-35B-A3B-STQ-2.000bpw-6GB-8GB.basalt
BINARY="$RELEASE/bin/basalt"
PYTHON="$RELEASE/.venv/bin/python"

[ -x "$BINARY" ] || { echo "Missing Basalt Ada binary: $BINARY" >&2; exit 1; }
[ -x "$PYTHON" ] || { echo "Missing server environment: run install-p16-qwen4-stq-ada.sh" >&2; exit 1; }
[ -r "$MODEL" ] || { echo "Missing STQ 2.000-bpw model pack: $MODEL" >&2; exit 1; }

GPU_LINE=$(nvidia-smi --query-gpu=index,name --format=csv,noheader | grep 'RTX 3500 Ada' | head -1 || true)
GPU_INDEX=$(printf '%s' "$GPU_LINE" | sed 's/,.*//' | tr -d ' ')
[ "$GPU_INDEX" = 0 ] || { echo "Refused: RTX 3500 Ada must be GPU 0 (found '${GPU_INDEX:-none}')" >&2; exit 1; }
read -r MEM_AVAILABLE_KIB ARC_RECLAIMABLE_MIB < <(awk '
  /^MemAvailable:/ {mem=$2}
  $1 == "c" {arc=$3}
  $1 == "c_min" {arc_min=$3}
  END {reclaim=(arc > arc_min ? int((arc-arc_min)/1048576) : 0); print mem, reclaim}
' /proc/meminfo /proc/spl/kstat/zfs/arcstats 2>/dev/null)
HOST_MEMORY_BUDGET_MIB=$((MEM_AVAILABLE_KIB / 1024 + ARC_RECLAIMABLE_MIB))
[ "$HOST_MEMORY_BUDGET_MIB" -ge 16384 ] || {
  echo "Refused: Qwen4 STQ needs a 16 GiB host-memory budget; MemAvailable=$((MEM_AVAILABLE_KIB / 1024)) MiB, reclaimable ZFS ARC=${ARC_RECLAIMABLE_MIB} MiB" >&2
  exit 1
}

export CUDA_DEVICE_ORDER=PCI_BUS_ID
export CUDA_VISIBLE_DEVICES=0
export PYTHONUNBUFFERED=1
cd "$RELEASE"
exec "$PYTHON" -m serve.server \
  --engine-bin "$BINARY" \
  --model "$MODEL" \
  --alias qwen4-stq-ada \
  --host 127.0.0.1 \
  --port 30041 \
  --gpu 0 \
  --kv int8 \
  --kv-pool auto \
  --max-context 327680 \
  --max-running 1 \
  --max-queue 8 \
  --expert-cache auto \
  --ple-io ram \
  --spec 8 \
  --pool-workers 8 \
  --prompt-cache 0 \
  --vram-reserve-mib 0
