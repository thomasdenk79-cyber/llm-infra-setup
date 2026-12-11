#!/usr/bin/env bash
set -Eeuo pipefail
scope="$HOME/.config/llm-infra/knowledge-role-scope.json"
tmp="$(mktemp)"
podman exec litellm python - <<'PY' > "$tmp"
import json,os
import psycopg
with psycopg.connect(os.environ['DATABASE_URL']) as conn:
 rows=conn.execute('select token,key_alias,user_id,team_id from "LiteLLM_VerificationToken" where team_id=%s and blocked is not true',('luni',)).fetchall()
out=[]
for token,alias,user,team in rows:
 if isinstance(token,str) and len(token)==64:
  out.append({'key_hash':token,'role':'edi-3rd-ops','tenants':['luni-private'],'user':str(alias or user or 'luni')})
print(json.dumps({'identities':out,'count':len(out)}))
PY
install -m 0600 "$tmp" "$scope"
rm -f "$tmp"
