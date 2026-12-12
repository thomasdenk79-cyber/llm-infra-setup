#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
source "$HOME/.config/llm-infra/gateway.env"
: "${LITELLM_MASTER_KEY:?missing LiteLLM master key}"
: "${KNOWLEDGE_EDI_DEVELOPER_IDS:?missing explicitly assigned EDI developer identities}"
export LITELLM_MASTER_KEY KNOWLEDGE_EDI_DEVELOPER_IDS
out="$HOME/.config/llm-infra/knowledge-group-keys.json"
export out
python3 - <<'PY'
import json,os,pathlib,urllib.request
roles=['edi-kunde','edi-1st-level','edi-2nd-level','edi-3rd-dev','edi-3rd-ops']
p=pathlib.Path(os.environ['out']); existing=json.load(open(p)) if p.exists() else {}
for role in roles:
 if existing.get(role): continue
 body={'key_alias':'knowledge-group-'+role,'user_id':'knowledge-group','team_id':role,'duration':'365d','metadata':{'knowledge_role':role,'knowledge_tenants':['edi-business'],'knowledge_identity':'group','managed_by':'73-setup-knowledge-roles.sh'}}
 req=urllib.request.Request('http://127.0.0.1:4000/key/generate',data=json.dumps(body).encode(),headers={'Authorization':'Bearer '+os.environ['LITELLM_MASTER_KEY'],'Content-Type':'application/json'},method='POST')
 with urllib.request.urlopen(req) as r: data=json.load(r)
 if not data.get('key'): raise SystemExit('no group key returned for '+role)
 existing[role]=data['key']
p.parent.mkdir(parents=True,exist_ok=True)
p.write_text(json.dumps(existing,indent=2)+'\n');os.chmod(p,0o600)
PY
podman cp "$root/scripts/sync-knowledge-role-metadata.py" litellm:/tmp/sync-knowledge-role-metadata.py
podman exec --env KNOWLEDGE_EDI_DEVELOPER_IDS litellm python /tmp/sync-knowledge-role-metadata.py
"$root/scripts/refresh-knowledge-role-scope.sh"
