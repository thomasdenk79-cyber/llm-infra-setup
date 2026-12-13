#!/usr/bin/env bash
set -Eeuo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
action="${1:---plan}"
unit_name=basalt-ada.service
embed_unit=llm-embed-lane.service
unit_dir="$HOME/.config/systemd/user/$unit_name.d"
dropin="$unit_dir/10-measurement-lowmem.conf"
state_dir="$root/state/basalt-ada-measurement-lowmem"
state_file="$state_dir/active.env"
port=30031

lowmem_environment=(
  'BASALT_ADA_PLE_IO=direct'
  'BASALT_ADA_EXPERT_PLACEMENT=mmap'
  'BASALT_ADA_RESIDENT_BUDGET_GIB=0'
  'BASALT_ADA_CHECKPOINT_POOL_MIB=0'
  'BASALT_ADA_PROMPT_CACHE=0'
  'BASALT_ADA_CONVERSATION_CACHE_MIB=0'
  'BASALT_ADA_CONVERSATION_CACHE_SLOTS=0'
)

api_ready() {
  curl -fsS --max-time 3 "http://127.0.0.1:${port}/v1/models" >/dev/null 2>&1
}

wait_ready() {
  local label="$1"
  local i
  for i in $(seq 1 120); do
    if ! systemctl --user is-active --quiet "$unit_name"; then
      echo "FAIL: ${label} exited while becoming ready" >&2
      journalctl --user -u "$unit_name" -n 40 --no-pager >&2 || true
      return 1
    fi
    if api_ready; then
      echo "${label}_READY_AFTER=$((i * 5))s"
      return 0
    fi
    sleep 5
  done
  echo "TIMEOUT: ${label} did not become ready" >&2
  journalctl --user -u "$unit_name" -n 40 --no-pager >&2 || true
  return 1
}

benchmark_active() {
  pgrep -f '[b]enchmark\.py' >/dev/null 2>&1
}

deployed_run_script() {
  systemctl --user show -p ExecStart --value "$unit_name" |
    sed -n 's/.*{ path=\([^;]*\) ;.*/\1/p'
}

require_deployed_knobs() {
  local script
  script=$(deployed_run_script)
  if [[ -z "$script" || ! -x "$script" ]]; then
    echo "REFUSED: cannot resolve executable ExecStart for $unit_name" >&2
    return 1
  fi
  if ! grep -q 'BASALT_ADA_PLE_IO' "$script"; then
    echo "REFUSED: deployed runner lacks Basalt Ada memory knobs: $script" >&2
    echo "Deploy scripts/run-p16-basalt-ada.sh from this repository first." >&2
    return 1
  fi
}

read_state_value() {
  local key="$1"
  [[ -f "$state_file" ]] || return 1
  sed -n "s/^${key}=//p" "$state_file" | tail -n 1
}

write_dropin() {
  mkdir -p "$unit_dir"
  local entry
  {
    echo '[Service]'
    # systemd drop-ins require Environment= directives; bare KEY=VALUE lines
    # are ignored with "Unknown key name" warnings (2026-12-13 live failure).
    for entry in "${lowmem_environment[@]}"; do
      printf 'Environment="%s"\n' "$entry"
    done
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
  local embed_was_active="$1"
  local tmp
  mkdir -p "$state_dir"
  tmp=$(mktemp "$state_dir/active.env.XXXXXX")
  cat > "$tmp" <<STATE
activated_at=$(date -u '+%Y-%m-%dT%H:%M:%SZ')
embed_was_active=$embed_was_active
dropin=$dropin
STATE
  chmod 0644 "$tmp"
  mv -f "$tmp" "$state_file"
}

clear_state() {
  rm -f "$state_file"
  rmdir "$state_dir" 2>/dev/null || true
}

case "$action" in
  --plan)
    cat <<PLAN
Basalt Ada Messfenster-Low-Memory-Plan
  Ziel: host-RAM fuer Basalt Flash-Next PLE-RAM freigegeben
  Unit: $unit_name
  Embedding: $embed_unit (während des Fensters pausiert)
  Drop-in: $dropin
  Aendern: PLE direct, Experten mmap, Resident-/Checkpoint-/Prompt-/Conversation-Caches 0
  Unveraendert: Modell, KV-Format, GPU0/Ada, Port $port, API
  Hinweis: waehrend des Fensters sind Embedding-Anfragen auf Port 8095 pausiert
  Schutz: bricht ab, wenn ein Benchmark-Lauf aktiv ist
Naechster Schritt nach sauberem Messfenster: $0 --apply
PLAN
    ;;

  --stage)
    if benchmark_active; then
      echo 'REFUSED: active benchmark process; wait for a measurement boundary' >&2
      exit 1
    fi
    require_deployed_knobs || exit 1
    write_dropin
    echo "STAGED: drop-in written and systemd reloaded; service not restarted"
    echo "NEXT: $0 --apply after the measurement window is clean"
    ;;

  --apply)
    if benchmark_active; then
      echo 'REFUSED: active benchmark process; wait for a measurement boundary' >&2
      exit 1
    fi
    if [[ -f "$state_file" ]]; then
      echo "REFUSED: measurement window is already recorded in $state_file" >&2
      echo "Run $0 --restore first, then apply again if this is intentional." >&2
      exit 1
    fi
    require_deployed_knobs || exit 1
    systemctl --user is-active --quiet "$unit_name" || {
      echo "FAIL: $unit_name is not active" >&2
      exit 1
    }
    embed_was_active=0
    if systemctl --user is-active --quiet "$embed_unit"; then
      embed_was_active=1
    fi
    write_dropin
    if [[ "$embed_was_active" = 1 ]]; then
      systemctl --user stop "$embed_unit"
    fi
    record_state "$embed_was_active"
    systemctl --user restart "$unit_name"
    wait_ready "$unit_name"
    echo 'APPLIED: Basalt Ada measurement low-memory profile active'
    echo "NEXT: $0 --status"
    ;;

  --restore)
    had_dropin=0
    had_state=0
    if [[ -f "$dropin" ]]; then
      clear_dropin
      had_dropin=1
    fi
    if [[ -f "$state_file" ]]; then
      had_state=1
      embed_was_active=$(read_state_value embed_was_active || true)
      if [[ "$embed_was_active" = 1 ]]; then
        systemctl --user start "$embed_unit"
      fi
      clear_state
    fi
    if [[ "$had_dropin" = 0 && "$had_state" = 0 ]]; then
      echo 'NOTHING_TO_RESTORE: no measurement low-memory drop-in or state record'
      exit 0
    fi
    if [[ "$had_dropin" = 1 || "$had_state" = 1 ]]; then
      systemctl --user restart "$unit_name"
      wait_ready "$unit_name"
    fi
    echo 'RESTORED: production Basalt Ada profile and embedding lane restored'
    ;;

  --status)
    echo "dropin=$dropin"
    if [[ -f "$dropin" ]]; then echo 'staged_or_active=yes'; else echo 'staged_or_active=no'; fi
    systemctl --user is-active "$unit_name" >/dev/null 2>&1 && echo 'ada=active' || echo 'ada=inactive'
    systemctl --user is-active "$embed_unit" >/dev/null 2>&1 && echo 'embed=active' || echo 'embed=inactive'
    if api_ready; then echo 'api=ready'; else echo 'api=not-ready'; fi
    ;;

  *)
    echo "usage: $0 --plan|--stage|--apply|--restore|--status" >&2
    exit 2
    ;;
esac
