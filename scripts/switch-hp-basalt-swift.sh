#!/usr/bin/env bash
set -Eeuo pipefail

action="${1:---plan}"
PLE_IO="${PLE_IO:-direct}"
unit=qwen4-basalt-hp.service
name=qwen4-basalt-hp
backup=qwen4-basalt-hp.piggy12-pre-swift-20261213
port=8080
runtime=/srv/community-repos/basalt-upstream-20261211
swift_model=/srv/llm-models/Swift-Qwen4-35B-A3B-Basalt/Swift-Qwen4-35B-A3B-NVFP4.basalt
swift_sha=e8b3afdd3494e4b6230fe15e627bda6fdac972787de7110701f55f3fce307052
profile=/srv/llm-models/Qwen4-35B-A3B-Basalt/qwen4exp-40x256.prof
state=/srv/llm-cache/qwen4-basalt/swift-active.env
snapshot=/srv/llm-cache/qwen4-basalt/PIGGY12-PRE-SWIFT-20261213.txt

case "$PLE_IO" in direct|ram) ;; *) echo "invalid PLE_IO=$PLE_IO" >&2; exit 2;; esac

api_ready() {
  curl -fsS --max-time 3 "http://127.0.0.1:${port}/v1/models" 2>/dev/null |
    python3 -c 'import json,sys; d=json.load(sys.stdin); ms=d.get("data") or d.get("models") or []; raise SystemExit(0 if ms and all(m.get("status",{}).get("value") in ("loaded",None) for m in ms) else 1)' 2>/dev/null
}

wait_ready() {
  local label="$1"
  local i
  for i in $(seq 1 120); do
    if api_ready; then echo "${label}_READY_AFTER=$((i*5))s"; return 0; fi
    if podman ps -a --format '{{.Names}} {{.Status}}' | grep -q "^${name} "; then
      podman logs --tail 3 "$name" 2>/dev/null | sed 's/^/[probe] /' | head -3
    fi
    sleep 5
  done
  echo "TIMEOUT: $label did not become ready" >&2
  podman logs --tail 80 "$name" 2>/dev/null >&2 || true
  return 1
}

snapshot_live() {
  if podman container exists "$name"; then
    podman inspect "$name" > "$snapshot.json" 2>/dev/null || true
    {
      echo "snapshot_at=$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
      echo "container=$name"
      podman inspect "$name" --format 'image={{.ImageName}};state={{.State.Status}}' 2>/dev/null || true
      podman inspect "$name" --format 'binds={{range .HostConfig.Binds}}{{.}};{{end}}' 2>/dev/null || true
      podman inspect "$name" --format 'cmd={{json .Config.Cmd}}' 2>/dev/null || true
    } > "$snapshot"
  fi
}

stop_unit() {
  systemctl --user stop "$unit" >/dev/null 2>&1 || true
  podman stop "$name" --time 120 >/dev/null 2>&1 || true
}

ensure_egl_compat() {
  local target=/usr/lib/libnvidia-egl-wayland2.so.1.0.2
  local source=/usr/lib/libnvidia-egl-wayland2.so.1.0.4
  if [[ -e "$target" ]]; then return 0; fi
  [[ -e "$source" ]] || { echo "missing EGL compatibility source: $source" >&2; return 1; }
  sudo -n ln -sfn "$source" "$target" || return 1
  sudo -n ln -sfn /usr/lib64/libnvidia-egl-wayland2.so.1.0.4 /usr/lib64/libnvidia-egl-wayland2.so.1.0.2 2>/dev/null || true
  [[ -e "$target" ]] || return 1
  echo "EGL_COMPAT_READY=$target->$source"
}

record_state() {
  cat > "$state" <<STATE
activated_at=$(date -u '+%Y-%m-%dT%H:%M:%SZ')
ple_io=$1
model=$swift_model
sha256=$swift_sha
runtime=$runtime
state=swift
STATE
}

apply_profile() {
  local ple="$1"
  ensure_egl_compat
  [[ -r "$swift_model" ]] || { echo "missing Swift pack: $swift_model" >&2; return 1; }
  [[ -r "$profile" ]] || { echo "missing expert profile: $profile" >&2; return 1; }
  snapshot_live
  stop_unit

  if podman container exists "$name"; then
    if podman container exists "$backup"; then
      podman rm -f "$name" >/dev/null 2>&1 || true
    else
      podman rename "$name" "$backup"
    fi
  fi
  podman rm -f "$name" >/dev/null 2>&1 || true

  podman run -d --name "$name" --replace --hostname hp \
    --restart unless-stopped --log-driver journald --network host \
    --memory 96g --memory-swap 96g --ulimit memlock=-1:-1 --shm-size 65536000 \
    --device nvidia.com/gpu=0 \
    -v "$runtime:/basalt:rprivate,rbind" \
    -v /srv/community-repos/basalt-maxrio-rc2/.venv:/basalt/.venv:ro,rprivate,rbind \
    -v /srv/llm-models/Qwen4-35B-A3B-Basalt:/models:ro,rprivate,rbind \
    -v /srv/llm-models/Swift-Qwen4-35B-A3B-Basalt:/swift:ro,rprivate,rbind \
    -v /srv/llm-cache/qwen4-basalt:/var/cache/qwen4-basalt:rprivate,rbind \
    localhost/qwen4-basalt-hp-runtime:rc2 \
    bash -lc '
set -euo pipefail
cd /basalt
export CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES=0
exec ./bin/basalt serve \
  --python /basalt/.venv/bin/python \
  --model /swift/Swift-Qwen4-35B-A3B-NVFP4.basalt \
  --host 0.0.0.0 --port 8080 \
  --expert-profile /models/qwen4exp-40x256.prof \
  --gpu 0 --kv int8 --kv-resident 0 \
  --expert-cache 6960 --pool-workers 8 \
  --adapt-swaps 0 --peer-adapt-swaps 0 --prefill-cpu-share 0 \
  --vram-reserve-mib 1024 --ram-reserve-mib 6144 \
  --checkpoint-pool-mib 0 --prompt-cache 0 \
  --conversation-cache-mib 0 --conversation-cache-slots 0 \
  --conversation-cache-disk-mib 0 \
  --conversation-cache-dir /var/cache/qwen4-basalt \
  --max-context 262144 --max-running 1 --fit-max-tokens --grammar \
  --ple-io '"$ple"' --mmap-experts --spec 0 \
  --reasoning-budget-tokens 8192 --idle-sleep 1800 --idle-unload 86400
'

record_state "$ple"
systemctl --user start "$unit"
wait_ready "SWIFT_${ple}"
smoke "$ple"
echo "APPLIED: HP Swift NVFP4 PLE=$ple KV=int8 spec=0 port=$port"
}

smoke() {
  local ple="${1:-unknown}" models_json model_id response
  models_json=$(curl -fsS --max-time 10 "http://127.0.0.1:${port}/v1/models")
  model_id=$(python3 -c 'import json,sys; d=json.load(sys.stdin); ms=d.get("data") or d.get("models") or []; print(ms[0]["id"] if ms else "")' <<<"$models_json")
  [[ -n "$model_id" ]] || { echo 'FAIL: /v1/models returned no model id' >&2; return 1; }
  response=$(curl -fsS --max-time 120 -H 'Content-Type: application/json' \
    -d '{"model":"'"$model_id"'","messages":[{"role":"user","content":"Reply exactly with SWIFT_OK and no extra text."}],"reasoning_effort":"none","temperature":0,"max_tokens":16,"stream":false}' \
    "http://127.0.0.1:${port}/v1/chat/completions")
  python3 -c 'import json,sys; r=json.load(sys.stdin); c=r.get("choices",[]); print(c[0].get("message",{}).get("content","").strip() if c else json.dumps(r)[:1000])' <<<"$response"
  if python3 -c 'import json,sys; r=json.load(sys.stdin); c=r.get("choices",[]); s=c[0].get("message",{}).get("content","") if c else ""; raise SystemExit(0 if "SWIFT_OK" in s else 1)' <<<"$response"; then
    echo "SMOKE_${ple}=PASS"
  else
    echo "SMOKE_${ple}=FAIL" >&2
    return 1
  fi
}

restore_piggy12() {
  stop_unit
  podman rm -f "$name" >/dev/null 2>&1 || true
  if podman container exists "$backup"; then
    podman rename "$backup" "$name"
  else
    echo "REFUSED: rollback container missing: $backup" >&2
    return 1
  fi
  rm -f "$state"
  systemctl --user start "$unit"
  wait_ready PIGGY12_ROLLBACK
  echo 'RESTORED: HP Piggy12 DMTP baseline container'
}

status() {
  echo "unit=$(systemctl --user is-active "$unit" 2>/dev/null || true)"
  echo "swift_state=$(if [[ -f "$state" ]]; then tr '\n' ' ' < "$state"; else echo none; fi)"
  podman ps -a --format '{{.Names}} {{.Status}} {{.Image}}' | grep -E "^($name|$backup) " || true
  if api_ready; then echo 'api=ready_loaded'; else echo 'api=not-ready'; fi
  curl -fsS --max-time 3 "http://127.0.0.1:${port}/v1/models" 2>/dev/null | python3 -m json.tool 2>/dev/null | head -35 || true
  podman logs --tail 12 "$name" 2>/dev/null || true
  nvidia-smi --query-gpu=index,uuid,memory.used,memory.total,temperature.gpu,power.draw,utilization.gpu --format=csv,noheader 2>/dev/null
}

case "$action" in
  --plan)
    cat <<PLAN
HP Basalt Swift plan
  Swift: $swift_model
  SHA256: $swift_sha
  Runtime: Basalt 0.7.3 $runtime
  GPU: NVIDIA RTX PRO 4000 Blackwell 16 GB
  Port: $port
  PLE arms: direct, ram
  KV: int8
  Expert placement: mmap-experts
  Plain decode: spec=0 (no MTP/DFlash/DMTP)
  Conservative 16GB profile: expert-cache=6960, VRAM reserve=1024 MiB, RAM reserve=6144 MiB
  Rollback: $backup
  Smoke: exact SWIFT_OK reply; no extra text
PLAN
    ;;
  --apply-direct)
    apply_profile direct
    ;;
  --apply-ram)
    apply_profile ram
    ;;
  --smoke)
    smoke "${2:-unknown}"
    ;;
  --restore-piggy12)
    restore_piggy12
    ;;
  --status)
    status
    ;;
  *) echo "usage: $0 --plan|--apply-direct|--apply-ram|--smoke [label]|--restore-piggy12|--status" >&2; exit 2;;
esac
