#!/usr/bin/env python3
import json,os
import psycopg
owner_ids={'ADMIN_THOMAS'}
roles={'edi-kunde','edi-1st-level','edi-2nd-level','edi-3rd-dev','edi-3rd-ops'}

def expected_metadata(role: str, alias: str) -> dict[str, object]:
    return {
        'knowledge_role': role,
        'knowledge_tenants': ['luni-private', 'edi-business'] if role in roles else ['luni-private'],
        'knowledge_identity': 'group' if alias.startswith('knowledge-group-') else 'person',
    }

with psycopg.connect(os.environ['DATABASE_URL']) as conn:
 rows=conn.execute('select token,key_alias,user_id,team_id,coalesce(metadata,\'{}\'::jsonb) from "LiteLLM_VerificationToken" where blocked is not true').fetchall()
 changed=[]
 for token,alias,user,team,metadata in rows:
  meta=dict(metadata or {}); owner= str(user or alias or '').upper() in owner_ids or str(alias or '').upper() in owner_ids
  if team in roles: role=team
  elif owner: role='edi-3rd-ops'
  elif team=='luni': role='edi-3rd-dev'
  else: continue
  values=expected_metadata(role, str(alias or ''))
  if any(meta.get(k)!=v for k,v in values.items()):
   meta.update(values);conn.execute('update "LiteLLM_VerificationToken" set metadata=%s::jsonb where token=%s',(json.dumps(meta),token));changed.append(str(alias))
 conn.commit()
print('metadata updated:',len(changed))
