#!/usr/bin/env bash
# Integrations test for qwen4-auto against an ISOLATED test gateway.
#
# Brings up (all isolated, never touching the running production stack):
#   - two mock backends (host processes, ports 4101/4102)
#   - a dedicated test Postgres  (container, internal only)
#   - a dedicated test Redis     (container, internal only)
#   - an isolated LiteLLM proxy  (container, 127.0.0.1:4014) with the
#     qwen4-auto HA callback mounted and pointed at the mocks
# Then creates a test key with disable_fallbacks=true, runs integration_probe.py
# (live subset of R01-R18), and tears everything down.
#
#   ./tests/qwen4-auto/run_integration.sh          # full run + teardown
#   ./tests/qwen4-auto/run_integration.sh --keep   # leave containers running for debugging
#
# Requirements: podman, python3, the pinned litellm image present (or pullable).
set -Eeuo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd -- "${here}/../.." && pwd)"

GATEWAY_PORT=4014
HP_PORT=4101
ADA_PORT=4102
NET=qwen4-test-net
REDIS_NAME=qwen4-test-redis
PG_NAME=qwen4-test-postgres
GW_NAME=qwen4-test-gateway
REDIS_PASS="test-redis-$(head -c 6 /dev/urandom | od -An -tx1 | tr -d ' \n')"
PG_PASS="test-pg-$(head -c 6 /dev/urandom | od -An -tx1 | tr -d ' \n')"
MASTER_KEY="sk-test-master-$(head -c 8 /dev/urandom | od -An -tx1 | tr -d ' \n')"
LITELLM_IMAGE="${LITELLM_IMAGE:-docker.litellm.ai/berriai/litellm:v1.105.0}"
POSTGRES_IMAGE="${POSTGRES_IMAGE:-docker.io/library/postgres:16.4}"
KEEP=0
[[ "${1:-}" == "--keep" ]] && KEEP=1

HP_MOCK_PID=""
ADA_MOCK_PID=""
cleanup() {
  local rc=$?
  echo "== Cleanup =="
  if [[ "${KEEP}" == "1" ]]; then
    # --keep: Mocks, Container und Netz am Leben lassen fuer Debugging.
    echo "--keep: Stack laeuft weiter."
    echo "--keep:   Mocks:      HP :${HP_PORT} (PID ${HP_MOCK_PID}), Ada :${ADA_PORT} (PID ${ADA_MOCK_PID})"
    echo "--keep:   Container:  ${GW_NAME} ${REDIS_NAME} ${PG_NAME}"
    echo "--keep:   Abbauen:    pkill -f mock_backend.py; podman rm -f ${GW_NAME} ${REDIS_NAME} ${PG_NAME}; podman network rm ${NET}"
    exit $rc
  fi
  [[ -n "${HP_MOCK_PID}" ]] && kill "${HP_MOCK_PID}" 2>/dev/null || true
  [[ -n "${ADA_MOCK_PID}" ]] && kill "${ADA_MOCK_PID}" 2>/dev/null || true
  podman rm -f "${GW_NAME}" "${REDIS_NAME}" "${PG_NAME}" >/dev/null 2>&1 || true
  podman network rm "${NET}" >/dev/null 2>&1 || true
  exit $rc
}
trap cleanup EXIT

log() { echo "[integration] $*"; }

log "Pruefe Voraussetzungen"
command -v podman >/dev/null || { echo "podman fehlt"; exit 1; }
command -v python3 >/dev/null || { echo "python3 fehlt"; exit 1; }

log "Erzeuge Test-Netz ${NET}"
# Alte Test-Container/Netz eines frueheren Laufs entfernen, damit der Lauf
# idempotent startet (network rm scheitert, solange noch ein Container haengt).
# Hinweis: Diese Podman-Version kennt keinen `net`-Alias -> `podman network`.
podman rm -f "${GW_NAME}" "${REDIS_NAME}" "${PG_NAME}" >/dev/null 2>&1 || true
for _ in 1 2 3 4 5; do
  podman network rm "${NET}" >/dev/null 2>&1 && break
  sleep 1
done
podman network create "${NET}" >/dev/null

log "Starte Mock-Backends (HP :${HP_PORT}, Ada :${ADA_PORT})"
python3 "${here}/mock_backend.py" --port "${HP_PORT}" --id hp --host 0.0.0.0 >/tmp/qwen4-mock-hp.log 2>&1 &
HP_MOCK_PID=$!
python3 "${here}/mock_backend.py" --port "${ADA_PORT}" --id ada --host 0.0.0.0 >/tmp/qwen4-mock-ada.log 2>&1 &
ADA_MOCK_PID=$!
sleep 1
curl -fsS "http://127.0.0.1:${HP_PORT}/health" >/dev/null || { echo "Mock HP nicht lebendig"; cat /tmp/qwen4-mock-hp.log; exit 1; }
curl -fsS "http://127.0.0.1:${ADA_PORT}/health" >/dev/null || { echo "Mock Ada nicht lebendig"; cat /tmp/qwen4-mock-ada.log; exit 1; }

log "Starte Test-Postgres ${PG_NAME}"
podman run -d --name "${PG_NAME}" --network "${NET}" \
  -e POSTGRES_PASSWORD="${PG_PASS}" -e POSTGRES_DB="testlitellm" \
  "${POSTGRES_IMAGE}" >/dev/null

log "Starte Test-Redis ${REDIS_NAME}"
podman run -d --name "${REDIS_NAME}" --network "${NET}" \
  docker.io/library/redis:7.4-alpine \
  redis-server --requirepass "${REDIS_PASS}" --appendonly no --port 6379 >/dev/null

# Test-Config schreiben (Callback + qwen4-auto -> Mocks).
CFG="$(mktemp -d)/config.yaml"
cat > "${CFG}" <<YAML
model_list:
  - model_name: qwen4-auto
    model_info:
      id: qwen4-auto-hp
      max_input_tokens: 32000
      max_output_tokens: 1024
    litellm_params:
      model: openai/mock-hp
      api_base: http://host.containers.internal:${HP_PORT}/v1
      api_key: mock
      order: 1
      cooldown_time: 0
      num_retries: 0
      max_retries: 0
      timeout: 30
  - model_name: qwen4-auto
    model_info:
      id: qwen4-auto-ada
      max_input_tokens: 32000
      max_output_tokens: 1024
    litellm_params:
      model: openai/mock-ada
      api_base: http://host.containers.internal:${ADA_PORT}/v1
      api_key: mock
      order: 2
      cooldown_time: 0
      num_retries: 0
      max_retries: 0
      timeout: 30

general_settings:
  master_key: os.environ/LITELLM_MASTER_KEY
  database_url: os.environ/DATABASE_URL
  missing_session_id: omit

litellm_settings:
  drop_params: true
  request_timeout: 30
  callbacks: ["callbacks.qwen4_auto_ha.proxy_handler_instance"]

router_settings:
  num_retries: 0
  cooldown_time: 0
YAML

log "Starte Test-Gateway ${GW_NAME} auf 127.0.0.1:${GATEWAY_PORT}"
podman run -d --name "${GW_NAME}" --network "${NET}" \
  -p "127.0.0.1:${GATEWAY_PORT}:4000" \
  -e LITELLM_MASTER_KEY="${MASTER_KEY}" \
  -e DATABASE_URL="postgres://postgres:${PG_PASS}@${PG_NAME}:5432/testlitellm" \
  -e QWEN4_AUTO_REDIS_URL="redis://:${REDIS_PASS}@${REDIS_NAME}:6379/0" \
  -e QWEN4_AUTO_HP_HEALTH_URL="http://host.containers.internal:${HP_PORT}/health" \
  -e QWEN4_AUTO_ADA_HEALTH_URL="http://host.containers.internal:${ADA_PORT}/health" \
  -e QWEN4_AUTO_DEBUG="${QWEN4_AUTO_DEBUG:-0}" \
  -v "${repo}/config/litellm-callbacks:/etc/litellm/callbacks:ro,Z" \
  -v "${CFG}:/etc/litellm/config.yaml:ro,Z" \
  "${LITELLM_IMAGE}" --config /etc/litellm/config.yaml --port 4000 --host 0.0.0.0 >/dev/null

log "Warte auf Gateway-Liveliness (max 90s)"
ok=0
for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:${GATEWAY_PORT}/health/liveliness" >/dev/null 2>&1; then ok=1; break; fi
  sleep 3
done
if [[ "${ok}" != "1" ]]; then
  echo "Gateway wurde nicht lebendig. Log:"
  podman logs --tail 40 "${GW_NAME}" 2>&1 || true
  exit 1
fi
log "Gateway lebendig"

log "Erzeuge Test-Key mit disable_fallbacks=true"
KEY_JSON="$(curl -fsS -X POST "http://127.0.0.1:${GATEWAY_PORT}/key/generate" \
  -H "Authorization: Bearer ${MASTER_KEY}" -H "Content-Type: application/json" \
  -d "{\"key_alias\": \"qwen4-integration\", \"models\": [\"qwen4-auto\"], \"metadata\": {\"disable_fallbacks\": true}, \"duration\": \"1h\"}")"
TEST_KEY="$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("key",""))' <<<"${KEY_JSON}")"
if [[ -z "${TEST_KEY}" ]]; then
  echo "Test-Key konnte nicht erzeugt werden: ${KEY_JSON}"; exit 1
fi
log "Test-Key erzeugt"

# Zweiter Caller-Key fuer R14 (isolierte Pins bei gleicher Session-ID).
KEY_B_JSON="$(curl -fsS -X POST "http://127.0.0.1:${GATEWAY_PORT}/key/generate" \
  -H "Authorization: Bearer ${MASTER_KEY}" -H "Content-Type: application/json" \
  -d "{\"key_alias\": \"qwen4-integration-b\", \"models\": [\"qwen4-auto\"], \"metadata\": {\"disable_fallbacks\": true}, \"duration\": \"1h\"}")"
TEST_KEY_B="$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("key",""))' <<<"${KEY_B_JSON}")"
if [[ -z "${TEST_KEY_B}" ]]; then
  echo "Zweit-Key (R14) konnte nicht erzeugt werden: ${KEY_B_JSON}"; exit 1
fi
log "Zweit-Key (R14) erzeugt"

log "Fahre Live-Integrationsprobe"
GATEWAY_URL="http://127.0.0.1:${GATEWAY_PORT}/v1"
# Szenario waehlbar (fuer gezieltes Debugging), Default: alles.
SCENARIO="${QWEN4_PROBE_SCENARIO:-all}"
# Probe-RC einfangen, ohne dass `set -e` das Skript bei einem Test-FAIL abbricht.
set +e
python3 "${here}/integration_probe.py" \
  --gateway "${GATEWAY_URL}" --key "${TEST_KEY}" --key-b "${TEST_KEY_B}" \
  --hp-ctl "http://127.0.0.1:${HP_PORT}/testctl" \
  --ada-ctl "http://127.0.0.1:${ADA_PORT}/testctl" \
  --scenario "${SCENARIO}"
PROBE_RC=$?
set -e

log "Gateway-Log (Auszug Routing/Health)"
podman logs "${GW_NAME}" 2>&1 | grep -iE 'qwen4-auto|qwen4_auto_ha|fallback|cooldown|deployment|qwen4' | tail -30 || true

exit ${PROBE_RC}