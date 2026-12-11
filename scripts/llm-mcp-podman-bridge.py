#!/usr/bin/env python3
import asyncio
import base64
import hashlib
import hmac
import json
import os

ROUTES = {18091: 8091, 18092: 8092}
ROLE_KEYS_FILE = os.path.expanduser(os.getenv("KNOWLEDGE_ROLE_KEYS_FILE", "~/.config/llm-infra/knowledge-role-keys.json"))


def key_hash(token: bytes) -> str:
    return hashlib.sha256(token).hexdigest()


def load_role_map() -> dict[str, str]:
    try:
        with open(ROLE_KEYS_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return {}
    return {key_hash(value.encode()): role for role, value in data.items() if isinstance(value, str)}


def caller_identity(headers: bytes) -> tuple[str, str]:
    role = "public"
    user = "anonymous"
    role_map = load_role_map()
    for line in headers.split(b"\r\n"):
        name, _, value = line.partition(b":")
        if name.lower() != b"authorization":
            continue
        token = value.strip()
        if token.lower().startswith(b"bearer "):
            token = token[7:].strip()
        role = role_map.get(key_hash(token), "public")
        user = hashlib.sha256(token).hexdigest()[:16] if token else "anonymous"
        break
    return role, user


async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    finally:
        writer.close()


async def relay(client_reader, client_writer, target_port):
    try:
        upstream_reader, upstream_writer = await asyncio.open_connection("127.0.0.1", target_port)
        headers = await client_reader.readuntil(b"\r\n\r\n")
        role, user = caller_identity(headers)
        lines = headers.split(b"\r\n")
        sanitized = []
        for line in lines:
            if line.lower().startswith((b"x-luni-role:", b"x-luni-user:")):
                continue
            if line.lower().startswith(b"host:"):
                line = f"Host: 127.0.0.1:{target_port}".encode()
            sanitized.append(line)
        insert_at = len(sanitized) - 2
        sanitized[insert_at:insert_at] = [
            f"X-Luni-Role: {role}".encode(),
            f"X-Luni-User: {user}".encode(),
        ]
        upstream_writer.write(b"\r\n".join(sanitized))
        await upstream_writer.drain()
        await asyncio.gather(pipe(client_reader, upstream_writer), pipe(upstream_reader, client_writer))
    except (ConnectionError, asyncio.IncompleteReadError):
        client_writer.close()
    finally:
        await client_writer.wait_closed()


async def main():
    servers=[]
    for listen_port,target_port in ROUTES.items():
        server=await asyncio.start_server(lambda r,w,t=target_port: relay(r,w,t),'0.0.0.0',listen_port)
        servers.append(server)
    await asyncio.gather(*(s.serve_forever() for s in servers))

asyncio.run(main())
