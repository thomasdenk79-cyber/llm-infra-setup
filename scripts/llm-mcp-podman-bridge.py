#!/usr/bin/env python3
import asyncio, hashlib, json, os
import httpx

ROUTES={18091:8091,18092:8092}
ROLE_KEYS_FILE=os.path.expanduser(os.getenv('KNOWLEDGE_ROLE_KEYS_FILE','~/.config/llm-infra/knowledge-role-keys.json'))
SCOPE_FILE=os.path.expanduser(os.getenv('KNOWLEDGE_ROLE_SCOPE_FILE','~/.config/llm-infra/knowledge-role-scope.json'))
IDENTITY_CACHE=(0,{})

def key_hash(token): return hashlib.sha256(token.encode()).hexdigest()
def load_map():
 global IDENTITY_CACHE
 try: stamp=max(os.path.getmtime(ROLE_KEYS_FILE) if os.path.exists(ROLE_KEYS_FILE) else 0,os.path.getmtime(SCOPE_FILE) if os.path.exists(SCOPE_FILE) else 0)
 except OSError: stamp=0
 if stamp==IDENTITY_CACHE[0]: return IDENTITY_CACHE[1]
 out={}
 try:
  for role,value in json.load(open(ROLE_KEYS_FILE)).items():
   if isinstance(value,str): out[key_hash(value)]={'role':role,'tenants':['luni-private'],'user':role}
 except (OSError,ValueError): pass
 try:
  scopes=json.load(open(SCOPE_FILE)); values=scopes.get('identities',[]) if isinstance(scopes,dict) else scopes
  for scope in values:
   if isinstance(scope,dict) and isinstance(scope.get('key_hash'),str): out[scope['key_hash']]=scope
 except (OSError,ValueError): pass
 IDENTITY_CACHE=(stamp,out); return out

def identity(headers):
 auth=headers.get('authorization','').strip(); token=auth[7:].strip() if auth.lower().startswith('bearer ') else auth
 item=load_map().get(key_hash(token),{})
 role=str(item.get('role','public'))
 if role not in {'edi-kunde','edi-1st-level','edi-2nd-level','edi-3rd-dev','edi-3rd-ops'}: role='public'
 tenants=tuple(str(x) for x in item.get('tenants',[]) if x)
 return role,hashlib.sha256(token.encode()).hexdigest()[:16] if token else 'anonymous',tenants

def parse_headers(data):
 head,body=data.split(b'\r\n\r\n',1); lines=head.decode('iso-8859-1').split('\r\n'); method,path,version=lines[0].split(' ',2)
 headers={}
 for line in lines[1:]:
  if ':' in line:
   k,v=line.split(':',1); headers[k.strip().lower()]=v.strip()
 return method,path,version,headers,body

async def read_request(reader):
 data=await reader.readuntil(b'\r\n\r\n'); method,path,version,headers,body=parse_headers(data)
 length=int(headers.get('content-length','0') or 0)
 while len(body)<length: body+=await reader.readexactly(length-len(body))
 return method,path,version,headers,body[:length]

async def relay(reader,writer,target,client):
 try:
  while True:
   try: method,path,version,headers,body=await read_request(reader)
   except (asyncio.IncompleteReadError,asyncio.LimitOverrunError): break
   role,user,tenants=identity(headers)
   out={k:v for k,v in headers.items() if k not in {'host','connection','x-luni-role','x-luni-user','x-luni-tenants','transfer-encoding','content-length'}}
   out.update({'host':f'127.0.0.1:{target}','x-luni-role':role,'x-luni-user':user,'x-luni-tenants':','.join(tenants),'connection':'close'})
   try:
    response=await client.request(method,f'http://127.0.0.1:{target}{path}',headers=out,content=body,timeout=70.0)
    payload=response.content
    status=f'HTTP/1.1 {response.status_code} {response.reason_phrase}\r\n'
    response_headers={k.lower():v for k,v in response.headers.items()}
    response_headers.pop('connection',None);response_headers.pop('transfer-encoding',None)
    response_headers['content-length']=str(len(payload));response_headers['connection']='keep-alive' if headers.get('connection','').lower()=='keep-alive' or version=='HTTP/1.1' else 'close'
    encoded=''.join(f'{k}: {v}\r\n' for k,v in response_headers.items()).encode()
    writer.write(status.encode()+encoded+b'\r\n'+payload);await writer.drain()
    if response_headers['connection']=='close': break
   except Exception as exc:
    body=json.dumps({'detail':'upstream unavailable','error':type(exc).__name__}).encode()
    writer.write(b'HTTP/1.1 502 Bad Gateway\r\ncontent-type: application/json\r\ncontent-length: '+str(len(body)).encode()+b'\r\nconnection: close\r\n\r\n'+body);await writer.drain();break
 except (ConnectionError,BrokenPipeError): pass
 finally:
  writer.close();await writer.wait_closed()

async def main():
 async with httpx.AsyncClient(follow_redirects=False,limits=httpx.Limits(max_keepalive_connections=20,max_connections=40)) as client:
  servers=[]
  for listen,target in ROUTES.items():
   servers.append(await asyncio.start_server(lambda r,w,t=target: relay(r,w,t,client),'0.0.0.0',listen))
  await asyncio.gather(*(s.serve_forever() for s in servers))
asyncio.run(main())
