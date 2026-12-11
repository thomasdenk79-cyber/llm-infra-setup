#!/usr/bin/env bash
set -Eeuo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
source "$HOME/.config/llm-infra/gateway.env"
: "${LITELLM_MASTER_KEY:?missing LiteLLM master key}"
url="${LITELLM_URL:-http://127.0.0.1:4000}"
out="$HOME/.config/llm-infra/knowledge-role-keys.json"
export LITELLM_MASTER_KEY url
roles=(edi-kunde edi-1st-level edi-2nd-level edi-3rd-dev edi-3rd-ops)
for role in "${roles[@]}"; do
  body="$(ROLE="$role" python3 -c 'import json,os; print(json.dumps({"team_alias":os.environ["ROLE"],"team_id":os.environ["ROLE"],"description":"Knowledge role "+os.environ["ROLE"]}))')"
  curl -fsS -X POST "$url/team/new" -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H 'content-type: application/json' --data "$body" >/dev/null 2>&1 || true
done
python3 - <<'PY'
import json,os,urllib.request,pathlib
url=os.environ['url']; auth={'Authorization':'Bearer '+os.environ['LITELLM_MASTER_KEY'],'content-type':'application/json'}
out=pathlib.Path.home()/'.config/llm-infra/knowledge-role-keys.json'
existing={}
if out.exists(): existing=json.loads(out.read_text())
roles=['edi-kunde','edi-1st-level','edi-2nd-level','edi-3rd-dev','edi-3rd-ops']
for role in roles:
    if existing.get(role): continue
    body=json.dumps({'key_alias':f'knowledge-{role}','user_id':f'knowledge-{role}','team_id':role,'duration':'365d','metadata':{'knowledge_role':role,'managed_by':'73-setup-knowledge-roles.sh'}}).encode()
    req=urllib.request.Request(url+'/key/generate',data=body,headers=auth,method='POST')
    data=json.load(urllib.request.urlopen(req,timeout=30))
    if not data.get('key'): raise SystemExit(f'no key returned for {role}')
    existing[role]=data['key']
out.parent.mkdir(parents=True,exist_ok=True)
out.write_text(json.dumps(existing,indent=2)+'\n')
os.chmod(out,0o600)
print('knowledge roles configured:', ', '.join(roles))
PY
