#!/usr/bin/env bash
# qwen4-6000: Qwen4-35B-A3B-NVFP4 via sglang auf der P16 RTX PRO 6000 (Blackwell, 98 GB).
#
# Konfliktregel: Dieselbe GPU traegt flash-next (speedy-prod). VOR dem Start
# speedy-prod stoppen; Neustart von flash-next danach ueber
#   speedy-luni-sglang-rtx6000/container/run.sh
# Dieses Script verweigert den Start, solange speedy-prod laeuft (VRAM-Schutz).
#
# Flags-Stand 2026-12-08: altes Template qwen4-sglang-p16-6000 (lief bis
# 12:14, 1228 tok/s, NEXTN accept 1.8) plus Nutzer-Flags: context-length
# 262144, kv-cache-dtype nvfp4 (im Image bestaetigt: Choices
# {auto,fp8_e5m2,fp8_e4m3,mxfp8,bf16,bfloat16,int8,nvfp4,fp4_mx_block16,
# fp4_e4m3_block16}), mem-fraction-static 0.92.
#
# GPU-Zugriff (bewaehrt, aus altem Container uebernommen): Device-Nodes
# /dev/nvidia1 (Blackwell-Node) + nvidiactl/uvm + dri-Repeater, dazu
# NVIDIA_VISIBLE_DEVICES=all und CUDA_VISIBLE_DEVICES=0 -> der Container
# sieht genau eine GPU.
set -euo pipefail

NAME=qwen4-sglang-p16-6000-v2
IMAGE=docker.io/lmsysorg/sglang:qwen4
MODEL=/srv/llm-models/Qwen4-35B-A3B-NVFP4
CACHE=/srv/llm-cache/sglang-root-cache-6000
PORT=30021
HEALTH_TIMEOUT_S=1200

[ -d "$MODEL" ] || { echo "Modell fehlt: $MODEL" >&2; exit 1; }
[ -e /dev/nvidia1 ] || { echo "/dev/nvidia1 (Blackwell-Device-Node) fehlt" >&2; exit 1; }

if podman ps --format '{{.Names}}' 2>/dev/null | grep -qx speedy-prod; then
  echo "ABBRUCH: speedy-prod laeuft und blockiert das VRAM auf der 6000." >&2
  echo "UEbernahme nur nach bewusstem Stop: podman stop speedy-prod" >&2
  echo "(flash-next danach neu starten via speedy-luni-sglang-rtx6000/container/run.sh)" >&2
  exit 1
fi

podman rm -f "$NAME" >/dev/null 2>&1 || true
podman create \
  --name "$NAME" \
  --network host \
  --device /dev/nvidia-modeset --device /dev/nvidia-uvm --device /dev/nvidia-uvm-tools \
  --device /dev/nvidiactl --device /dev/nvidia1 \
  --device /dev/dri/card0 --device /dev/dri/renderD130 \
  -e NVIDIA_VISIBLE_DEVICES=all -e CUDA_VISIBLE_DEVICES=0 \
  -v "$MODEL":/models \
  -v "$CACHE":/root/.cache \
  "$IMAGE" \
  python3 -m sglang.launch_server --model-path /models --host 127.0.0.1 --port "$PORT" \
  --served-model-name qwen4-6000 --trust-remote-code --tp 1 \
  --mem-fraction-static 0.92 --context-length 262144 --kv-cache-dtype nvfp4 \
  --max-running-requests 8 --cuda-graph-max-bs-decode 8 \
  --max-mamba-cache-size 40 --mamba-full-memory-ratio 0.99 --mamba-ssm-dtype bfloat16 \
  --attention-backend flashinfer --prefill-attention-backend flashinfer --decode-attention-backend flashinfer \
  --linear-attn-prefill-backend flashinfer --linear-attn-decode-backend flashinfer \
  --moe-runner-backend flashinfer_cutlass \
  --speculative-algorithm NEXTN --speculative-draft-model-path /models \
  --speculative-num-steps 1 --speculative-eagle-topk 1 --speculative-num-draft-tokens 2 \
  --skip-server-warmup --watchdog-timeout 1800 \
  --reasoning-parser qwen4 --tool-call-parser qwen4

podman start "$NAME"
echo "Container gestartet - warte auf Health (Gewichte 44 GB + JIT, bis ~20 Min)..."

deadline=$(( $(date +%s) + HEALTH_TIMEOUT_S ))
while [ "$(date +%s)" -lt "$deadline" ]; do
  if curl -fsS --max-time 3 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
    echo "HEALTH OK ($(date +%H:%M:%S))"
    curl -fsS "http://127.0.0.1:$PORT/v1/models" | head -c 300
    echo
    exit 0
  fi
  sleep 5
done

echo "TIMEOUT nach ${HEALTH_TIMEOUT_S}s - Logs: podman logs $NAME" >&2
exit 1
