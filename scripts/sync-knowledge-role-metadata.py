#!/usr/bin/env python3
import json,os
owner_ids={'ADMIN_THOMAS'}
roles={'edi-kunde','edi-1st-level','edi-2nd-level','edi-3rd-dev','edi-3rd-ops'}

# Only the explicitly assigned personal administrator combines domains. Group
# keys are domain roles, even when the group has full EDI operations rights.
def expected_metadata(team, alias, user, developer_ids=()):
    alias = str(alias or '')
    labels = {alias.upper(), str(user or '').upper()}
    group = alias.startswith('knowledge-group-') or user == 'knowledge-group'
    if not group and labels & owner_ids:
        role, tenants = 'edi-3rd-ops', ['luni-private', 'edi-business']
    elif team in roles:
        role, tenants = team, ['edi-business']
    elif team == 'luni' and labels.intersection(developer_ids):
        role, tenants = 'edi-3rd-dev', ['edi-business']
    elif team == 'luni':
        role, tenants = 'edi-3rd-dev', ['luni-private']
    else:
        return None
    return {'knowledge_role': role, 'knowledge_tenants': tenants,
            'knowledge_identity': 'group' if group else 'person'}

if __name__ == '__main__':
 import psycopg
 developer_ids = {item.strip().upper() for item in os.getenv('KNOWLEDGE_EDI_DEVELOPER_IDS', '').split(',') if item.strip()}
 with psycopg.connect(os.environ['DATABASE_URL']) as conn:
  rows=conn.execute('select token,key_alias,user_id,team_id,coalesce(metadata,\'{}\'::jsonb) from "LiteLLM_VerificationToken" where blocked is not true').fetchall()
  changed=[]
  for token,alias,user,team,metadata in rows:
   meta=dict(metadata or {})
   values=expected_metadata(team, alias, user, developer_ids)
   if values is None: continue
   if any(meta.get(k)!=v for k,v in values.items()):
    meta.update(values);conn.execute('update "LiteLLM_VerificationToken" set metadata=%s::jsonb where token=%s',(json.dumps(meta),token));changed.append(str(alias))
  conn.commit()
 print('metadata updated:',len(changed))
