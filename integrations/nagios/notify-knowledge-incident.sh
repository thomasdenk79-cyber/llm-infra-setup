#!/usr/bin/env bash
set -euo pipefail

: "${KNOWLEDGE_OPERATOR_URL:?set KNOWLEDGE_OPERATOR_URL}"
: "${KNOWLEDGE_OPERATOR_ROLE:=edi-3rd-ops}"
: "${KNOWLEDGE_OPERATOR_USER:?set KNOWLEDGE_OPERATOR_USER}"
: "${KNOWLEDGE_OPERATOR_TENANTS:=edi-business}"

id="${1:?incident id required}"
status="${2:?status required}"
severity="${3:?severity required}"
service="${4:?service required}"
public_summary="${5:?public summary required}"
internal_details="${6:?internal details required}"
now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
started="${NAGIOS_INCIDENT_STARTED:-$now}"
impact="${NAGIOS_CUSTOMER_IMPACT:-Customers may experience degraded service.}"

python3 - "$id" "$status" "$severity" "$service" "$public_summary" "$internal_details" "$started" "$now" "$impact" > /tmp/knowledge-incident.json <<'PY'
import json,sys
keys = ('id','status','severity','service','public_summary','internal_details','started','updated','impact')
v = dict(zip(keys, sys.argv[1:]))
print(json.dumps({
  'id': v['id'], 'status': v['status'], 'severity': v['severity'],
  'services': [v['service']], 'customer_impact': v['impact'],
  'started': v['started'], 'updated': v['updated'],
  'public_summary': v['public_summary'], 'internal_details': v['internal_details'],
}))
PY
curl --fail --silent --show-error --max-time 10 \
  -H 'Content-Type: application/json' \
  -H "x-luni-role: ${KNOWLEDGE_OPERATOR_ROLE}" \
  -H "x-luni-user: ${KNOWLEDGE_OPERATOR_USER}" \
  -H "x-luni-tenants: ${KNOWLEDGE_OPERATOR_TENANTS}" \
  --data-binary @/tmp/knowledge-incident.json \
  "${KNOWLEDGE_OPERATOR_URL}/operator/incidents"
rm -f /tmp/knowledge-incident.json
