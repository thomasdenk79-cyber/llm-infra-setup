#!/usr/bin/env bash
set -Eeuo pipefail
scope="$HOME/.config/llm-infra/knowledge-role-scope.json"
tmp="$(mktemp "${scope}.tmp.XXXXXX")"
script="$(mktemp)"
trap 'rm -f "$tmp" "$script"' EXIT
cat > "$script" <<'PY'
import json,os
import psycopg
with psycopg.connect(os.environ['DATABASE_URL']) as conn:
 rows=conn.execute('''select token,key_alias,user_id,team_id,coalesce(metadata,'{}'::jsonb) from "LiteLLM_VerificationToken" where blocked is not true''').fetchall()
out=[]
for token,alias,user,team,metadata in rows:
 if not isinstance(token,str) or len(token)!=64: continue
 role=str((metadata or {}).get('knowledge_role') or team or 'public').lower()
 tenants=(metadata or {}).get('knowledge_tenants')
 if role in {'edi-kunde','edi-1st-level','edi-2nd-level','edi-3rd-dev','edi-3rd-ops'}:
  scope_values=tenants if isinstance(tenants,list) else ['luni-private']
 else: continue
 out.append({'key_hash':token,'role':role,'tenants':scope_values,'user':str(alias or user or team or 'mapped-user')})
if not out: raise SystemExit('refusing empty identity mapping')
print(json.dumps({'identities':out,'count':len(out)}))
PY
podman cp "$script" litellm:/tmp/export-knowledge-role-scope.py
podman exec litellm python /tmp/export-knowledge-role-scope.py > "$tmp"
python3 - "$tmp" "$scope" <<'PY'
import json,os,sys
src,dst=sys.argv[1:]; data=json.load(open(src))
if not data.get('identities'): raise SystemExit('invalid empty identity map')
os.chmod(src,0o600); os.replace(src,dst)
PY
printf 'knowledge scopes refreshed: %s identities\n' "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["count"])' "$scope")"
