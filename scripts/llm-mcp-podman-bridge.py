#!/usr/bin/env python3
import asyncio

ROUTES = {
    18091: 8091,
    18092: 8092,
}


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    finally:
        writer.close()


async def relay(
    client_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
    target_port: int,
) -> None:
    try:
        upstream_reader, upstream_writer = await asyncio.open_connection(
            "127.0.0.1", target_port
        )
        headers = await client_reader.readuntil(b"\r\n\r\n")
        lines = headers.split(b"\r\n")
        for index, line in enumerate(lines):
            if line.lower().startswith(b"host:"):
                lines[index] = f"Host: 127.0.0.1:{target_port}".encode()
                break
        upstream_writer.write(b"\r\n".join(lines))
        await upstream_writer.drain()
        await asyncio.gather(
            pipe(client_reader, upstream_writer),
            pipe(upstream_reader, client_writer),
        )
    except (ConnectionError, asyncio.IncompleteReadError):
        client_writer.close()
    finally:
        await client_writer.wait_closed()


async def main() -> None:
    servers = []
    for listen_port, target_port in ROUTES.items():
        server = await asyncio.start_server(
            lambda reader, writer, target=target_port: relay(reader, writer, target),
            "10.89.0.1",
            listen_port,
        )
        servers.append(server)
    await asyncio.gather(*(server.serve_forever() for server in servers))


asyncio.run(main())
