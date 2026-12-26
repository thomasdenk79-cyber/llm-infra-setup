#!/usr/bin/env bash
set -Eeuo pipefail

ACTION=${1:---plan}
RELEASE=/srv/llm-tools/basalt-qwen4-stq-ada
MODEL=/srv/llm-models/Qwen4-35B-A3B-STQ-Basalt/Qwen4-35B-A3B-STQ-2.000bpw-6GB-8GB.basalt
BINARY="$RELEASE/bin/basalt"
UNIT_NAME=basalt-qwen4-stq-ada.service
UNIT_DIR="$HOME/.config/systemd/user"
UNIT="$UNIT_DIR/$UNIT_NAME"
RUNNER="$RELEASE/run-p16-qwen4-stq-ada.sh"
EXPECTED_BINARY=d087ee01b82e7401c2395cd1df32add66d5318daa4a641138d519d1e9958a4af
EXPECTED_MODEL=41ad456ae5041dcb445e7176f10ad5f04c5b05e569d8eaa1a2ee0eee07662985
PORT=30041

check_artifacts() {
  [ -x "$BINARY" ] || { echo "FAIL: missing Basalt binary $BINARY" >&2; return 1; }
  [ -r "$MODEL" ] || { echo "FAIL: missing model pack $MODEL" >&2; return 1; }
  [ -f "$RELEASE/pyproject.toml" ] && [ -f "$RELEASE/uv.lock" ] && [ -d "$RELEASE/serve" ] && [ -r "$RELEASE/tools/model_file.py" ] || {
    echo "FAIL: missing pinned Basalt Python server files in $RELEASE" >&2; return 1;
  }
  local binary_sha model_sha
  binary_sha=$(sha256sum "$BINARY" | awk '{print $1}')
  model_sha=$(sha256sum "$MODEL" | awk '{print $1}')
  [ "$binary_sha" = "$EXPECTED_BINARY" ] || { echo "FAIL: Basalt binary SHA-256 mismatch: $binary_sha" >&2; return 1; }
  [ "$model_sha" = "$EXPECTED_MODEL" ] || { echo "FAIL: STQ pack SHA-256 mismatch: $model_sha" >&2; return 1; }
}

case "$ACTION" in
  --plan)
    printf 'P16 Qwen4 STQ Ada\n  model: %s\n  binary SHA-256: %s\n  port: %s (loopback)\n  GPU: RTX 3500 Ada, index 0\n  service: %s\n' \
      "$MODEL" "$EXPECTED_BINARY" "$PORT" "$UNIT"
    echo 'Next: --apply'
    ;;
  --check)
    check_artifacts
    systemctl --user is-enabled --quiet "$UNIT_NAME" || { echo "FAIL: unit not enabled" >&2; exit 1; }
    systemctl --user is-active --quiet "$UNIT_NAME" || { echo "FAIL: unit not active" >&2; exit 1; }
    curl -fsS --max-time 5 "http://127.0.0.1:$PORT/health" | python -c 'import json,sys; d=json.load(sys.stdin); assert d.get("loaded") is True, d; print("OK: loaded")'
    ;;
  --apply)
    check_artifacts
    [ -x "$RUNNER" ] || { echo "FAIL: runner is not installed at $RUNNER" >&2; exit 1; }
    command -v uv >/dev/null || { echo "FAIL: install uv before applying this service" >&2; exit 1; }
    (cd "$RELEASE" && uv sync --frozen)
    GPU_LINE=$(nvidia-smi --query-gpu=index,name --format=csv,noheader | grep 'RTX 3500 Ada' | head -1 || true)
    GPU_INDEX=$(printf '%s' "$GPU_LINE" | sed 's/,.*//' | tr -d ' ')
    [ "$GPU_INDEX" = 0 ] || { echo "Refused: RTX 3500 Ada must be GPU 0" >&2; exit 1; }
    read -r MEM_AVAILABLE_KIB ARC_RECLAIMABLE_MIB < <(awk '
      /^MemAvailable:/ {mem=$2}
      $1 == "c" {arc=$3}
      $1 == "c_min" {arc_min=$3}
      END {reclaim=(arc > arc_min ? int((arc-arc_min)/1048576) : 0); print mem, reclaim}
    ' /proc/meminfo /proc/spl/kstat/zfs/arcstats 2>/dev/null)
    HOST_MEMORY_BUDGET_MIB=$((MEM_AVAILABLE_KIB / 1024 + ARC_RECLAIMABLE_MIB))
    [ "$HOST_MEMORY_BUDGET_MIB" -ge 16384 ] || {
      echo "Refused to start: need a 16 GiB host-memory budget; MemAvailable=$((MEM_AVAILABLE_KIB / 1024)) MiB, reclaimable ZFS ARC=${ARC_RECLAIMABLE_MIB} MiB" >&2
      exit 1
    }
    mkdir -p "$UNIT_DIR"
    install -m 0644 "$RELEASE/basalt-qwen4-stq-ada.service" "$UNIT"
    chmod 0644 "$UNIT"
    systemctl --user daemon-reload
    systemctl --user enable --now "$UNIT_NAME"
    for _ in $(seq 1 180); do
      if curl -fsS --max-time 3 "http://127.0.0.1:$PORT/health" 2>/dev/null | python -c 'import json,sys; raise SystemExit(0 if json.load(sys.stdin).get("loaded") is True else 1)' 2>/dev/null; then
        echo "READY: qwen4-stq-ada on 127.0.0.1:$PORT"
        exit 0
      fi
      if ! systemctl --user is-active --quiet "$UNIT_NAME"; then
        journalctl --user -u "$UNIT_NAME" -n 60 --no-pager >&2 || true
        exit 1
      fi
      sleep 5
    done
    echo "TIMEOUT: service did not report loaded=true" >&2
    journalctl --user -u "$UNIT_NAME" -n 60 --no-pager >&2 || true
    exit 1
    ;;
  --install-only)
    check_artifacts
    [ -x "$RUNNER" ] || { echo "FAIL: runner is not installed at $RUNNER" >&2; exit 1; }
    command -v uv >/dev/null || { echo "FAIL: install uv before applying this service" >&2; exit 1; }
    (cd "$RELEASE" && uv sync --frozen)
    mkdir -p "$UNIT_DIR"
    install -m 0644 "$RELEASE/basalt-qwen4-stq-ada.service" "$UNIT"
    systemctl --user daemon-reload
    systemctl --user disable "$UNIT_NAME" >/dev/null 2>&1 || true
    echo "INSTALLED but disabled: $UNIT_NAME; start with $0 --apply after MemAvailable reaches 16 GiB"
    ;;
  --stop)
    systemctl --user disable --now "$UNIT_NAME"
    ;;
  *)
    echo "Usage: $0 --plan|--install-only|--apply|--check|--stop" >&2
    exit 2
    ;;
esac
