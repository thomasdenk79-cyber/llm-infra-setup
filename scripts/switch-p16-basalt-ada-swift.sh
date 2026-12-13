#!/usr/bin/env bash
set -Eeuo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
action="${1:---plan}"
unit_name=basalt-ada.service
embed_unit=llm-embed-lane.service
unit_dir="$HOME/.config/systemd/user/$unit_name.d"
dropin="$unit_dir/20-swift-checkpoint.conf"
state_dir="$root/state/basalt-ada-swift"
state_file="$state_dir/active.env"
port=30031

swift_model=/srv/llm-models/Swift-Qwen4-35B-A3B-Basalt/Swift-Qwen4-35B-A3B-NVFP4.basalt
baseline_model=/srv/llm-models/Qwen4-35B-A3B-GGUF-basalt/Qwen4-35B-A3B-UD-Q5_K_M.basalt
expert_profile=/srv/llm-models/Qwen4-35B-A3B-Basalt/profile/qwen4exp-40x256.prof

api_ready() {
  curl -fsS --max-time 3 "http://127.0.0.1:${port}/v1/models" 2>/dev/null |
    python3 -c 'import json,sys; d=json.load(sys.stdin); print(d)' >/dev/null 2>&1 || return 1
  curl -fsS --max-time 3 "http://127.0.0.1:${port}/v1/models" 2>/dev/null |
    python3 -c 'import json,sys; d=json.load(sys.stdin); ms=d.get("data") or d.get("models") or []; raise SystemExit(0 if ms and all(m.get("status",{}).get("value") in ("loaded",None) for m in ms) else 1)' 2>/dev/null
}

wait_ready() {
  local label="$1"
  local i
  for i in $(seq 1 120); do
    if ! systemctl --user is-active --quiet "$unit_name"; then
      echo "FAIL: ${label} exited while becoming ready" >&2
      journalctl --user -u "$unit_name" -n 60 --no-pager >&2 || true
      return 1
    fi
    if api_ready; then
      echo "${label}_READY_AFTER=$((i * 5))s"
      return 0
    fi
    sleep 5
  done
  echo "TIMEOUT: ${label} did not become ready" >&2
  journalctl --user -u "$unit_name" -n 60 --no-pager >&2 || true
  return 1
}

require_deployed_knobs() {
  local script
  script=$(systemctl --user show -p ExecStart --value "$unit_name" | sed -n 's/.*{ path=\([^;]*\) ;.*/\1/p')
  if [[ -z "$script" || ! -x "$script" ]]; then
    echo "REFUSED: cannot resolve executable ExecStart for $unit_name" >&2
    return 1
  fi
  if ! grep -q 'BASALT_ADA_MODEL' "$script" || ! grep -q 'BASALT_ADA_KV' "$script"; then
    echo "REFUSED: deployed runner lacks Swift model/KV knobs: $script" >&2
    return 1
  fi
}

write_dropin() {
  local ple_io="$1"
  mkdir -p "$unit_dir"
  {
    echo '[Service]'
    printf 'Environment="BASALT_ADA_MODEL=%s"\n' "$swift_model"
    printf 'Environment="BASALT_ADA_PROFILE=%s"\n' "$expert_profile"
    echo 'Environment="BASALT_ADA_KV=int8"'
    printf 'Environment="BASALT_ADA_PLE_IO=%s"\n' "$ple_io"
    echo 'Environment="BASALT_ADA_RESIDENT_BUDGET_GIB=12"'
    echo 'Environment="BASALT_ADA_CHECKPOINT_POOL_MIB=1024"'
    echo 'Environment="BASALT_ADA_PROMPT_CACHE=4"'
    echo 'Environment="BASALT_ADA_CONVERSATION_CACHE_MIB=3072"'
    echo 'Environment="BASALT_ADA_CONVERSATION_CACHE_SLOTS=4"'
    echo 'Environment="BASALT_ADA_EXPERT_PLACEMENT=resident"'
  } > "$dropin"
  chmod 0644 "$dropin"
  systemctl --user daemon-reload
}

clear_dropin() {
  rm -f "$dropin"
  rmdir "$unit_dir" 2>/dev/null || true
  systemctl --user daemon-reload
}

record_state() {
  local ple_io="$1"
  local embed_was_active="$2"
  mkdir -p "$state_dir"
  local tmp
  tmp=$(mktemp "$state_dir/active.env.XXXXXX")
  cat > "$tmp" <<STATE
activated_at=$(date -u '+%Y-%m-%dT%H:%M:%SZ')
ple_io=$ple_io
embed_was_active=$embed_was_active
dropin=$dropin
STATE
  chmod 0644 "$tmp"
  mv -f "$tmp" "$state_file"
}

read_state_value() {
  local key="$1"
  [[ -f "$state_file" ]] || return 1
  sed -n "s/^${key}=//p" "$state_file" | tail -n 1
}

clear_state() {
  rm -f "$state_file"
  rmdir "$state_dir" 2>/dev/null || true
}

smoke() {
  local ple_io="${1:-unknown}"
  local models_json model_id response
  models_json=$(curl -fsS --max-time 10 "http://127.0.0.1:${port}/v1/models")
  model_id=$(python3 -c 'import json,sys; d=json.load(sys.stdin); ms=d.get("data") or d.get("models") or []; print(ms[0]["id"] if ms else "")' <<<"$models_json")
  [[ -n "$model_id" ]] || { echo 'FAIL: /v1/models returned no model id' >&2; return 1; }
  response=$(curl -fsS --max-time 120 -H 'Content-Type: application/json' \
    -d '{"model":"'"$model_id"'","messages":[{"role":"user","content":"Reply exactly with SWIFT_OK and no extra text."}],"reasoning_effort":"none","temperature":0,"max_tokens":16,"stream":false}' \
    "http://127.0.0.1:${port}/v1/chat/completions")
  printf '%s' "$response" | python3 -c 'import json,sys; r=json.load(sys.stdin); c=r.get("choices",[]); print(json.dumps(r,ensure_ascii=False)[:1000] if not c else c[0].get("message",{}).get("content","").strip())'
  if printf '%s' "$response" | python3 -c 'import json,sys; r=json.load(sys.stdin); c=r.get("choices",[]); s=c[0].get("message",{}).get("content","") if c else ""; raise SystemExit(0 if "SWIFT_OK" in s else 1)'; then
    echo "SMOKE_${ple_io}=PASS"
  else
    echo "SMOKE_${ple_io}=FAIL" >&2
    return 1
  fi
}

apply_profile() {
  local ple_io="$1"
  require_deployed_knobs
  [[ -r "$swift_model" ]] || { echo "REFUSED: missing Swift pack: $swift_model" >&2; return 1; }

  local embed_was_active=0
  if [[ -f "$state_file" ]]; then
    local state_ple
    state_ple=$(read_state_value ple_io || true)
    case "$state_ple" in
      direct|ram) ;;
      *) echo "REFUSED: invalid Swift state in $state_file: ple_io=${state_ple:-missing}" >&2; return 1 ;;
    esac
    embed_was_active=$(read_state_value embed_was_active || true)
    [[ "$embed_was_active" =~ ^[01]$ ]] || embed_was_active=0
  else
    if systemctl --user is-active --quiet "$embed_unit"; then
      embed_was_active=1
    fi
  fi

  write_dropin "$ple_io"
  if systemctl --user is-active --quiet "$embed_unit"; then
    systemctl --user stop "$embed_unit"
  fi
  record_state "$ple_io" "$embed_was_active"
  systemctl --user restart "$unit_name"
  wait_ready "SWIFT_${ple_io}"
  smoke "$ple_io"
  echo "APPLIED: Swift Qwen4 NVFP4 on P16 Ada, PLE=$ple_io, KV=int8, port=$port"
}

restore_q5() {
  local had_dropin=0
  local had_state=0
  if [[ -f "$dropin" ]]; then
    clear_dropin
    had_dropin=1
  fi
  if [[ -f "$state_file" ]]; then
    had_state=1
    local embed_was_active
    embed_was_active=$(read_state_value embed_was_active || true)
    if [[ "$embed_was_active" = 1 ]]; then
      systemctl --user start "$embed_unit"
    fi
    clear_state
  fi
  if [[ "$had_dropin" = 0 && "$had_state" = 0 ]]; then
    echo 'NOTHING_TO_RESTORE: no Swift drop-in or state record'
    return 0
  fi
  systemctl --user restart "$unit_name"
  wait_ready Q5_K_M
  echo 'RESTORED: Baseline Q5_K_M K8V4 RAM-PLE profile'
}

status() {
  echo "dropin=$dropin"
  [[ -f "$dropin" ]] && echo 'swift_dropin=yes' || echo 'swift_dropin=no'
  systemctl --user is-active "$unit_name" >/dev/null 2>&1 && echo 'ada=active' || echo 'ada=inactive'
  systemctl --user is-active "$embed_unit" >/dev/null 2>&1 && echo 'embed=active' || echo 'embed=inactive'
  if api_ready; then echo 'api=ready_loaded'; else echo 'api=not-ready'; fi
  curl -fsS --max-time 3 "http://127.0.0.1:${port}/v1/models" 2>/dev/null |
    python3 -m json.tool 2>/dev/null | head -35 || true
  pgrep -af '[b]asalt.*30031|[s]erve\.server.*30031' | head -5 || true
  nvidia-smi --query-gpu=index,uuid,memory.used,memory.total,temperature.gpu,power.draw,utilization.gpu --format=csv,noheader 2>/dev/null
}

case "$action" in
  --plan)
    cat <<PLAN
P16 Basalt Ada Swift plan
  Swift: $swift_model
  SHA256: e8b3afdd3494e4b6230fe15e627bda6fdac972787de7110701f55f3fce307052
  Baseline: $baseline_model
  Unit: $unit_name
  GPU: PCI/ nvidia-smi index 0 (RTX 3500 Ada)
  Port: $port
  KV: int8 for Swift; K8V4 for baseline rollback
  PLE arms: direct, ram
  Resident budget: 12 GiB
  Smoke: exact SWIFT_OK reply; no extra text
  Rollback: --restore-q5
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
  --restore-q5)
    restore_q5
    ;;
  --status)
    status
    ;;
  *)
    echo "usage: $0 --plan|--apply-direct|--apply-ram|--smoke [label]|--restore-q5|--status" >&2
    exit 2
    ;;
esac
