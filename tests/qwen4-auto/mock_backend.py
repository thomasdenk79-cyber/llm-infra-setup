#!/usr/bin/env python3
"""Steuerbarer Mock-Backend-Server fuer die qwen4-auto-Integrationstests.

Simuliert einen OpenAI-kompatiblen Inference-Endpunkt (HP oder Ada) und laesst
sich zur Laufzeit umschalten, damit die gesamte Fehlersemantik der HA-Schicht
ohne echte GPU getestet werden kann:

    GET  /health                 -> 200 (up) oder 503 (down/admin offline)
    POST /v1/chat/completions    -> Chat-Completion (stream oder non-stream)
    POST /testctl {"mode": "..."}-> Modus setzen
    GET  /testmode               -> aktuellen Modus melden

Modi:
    up           gesund: /health 200, Completions ok
    down         /health 503, Completions 503 (ServiceUnavailable)
    rate_limit   Completions 429 (R09: darf NICHT failen lassen)
    error_400    Completions 400 (R10)
    error_401    Completions 401 (R10: Auth-Fehler darf nicht failen lassen)
    error_403    Completions 403 (R10)
    error_context Completions 400 mit Kontextlimit-Nachricht (R10)
    timeout      Completions antwortet erst nach --timeout-delay (R11)
    stream_break Completions streamt ein Delta und bricht dann ab (R12)

Jede Antwort traegt X-Mock-Backend: <id> und model: mock-<id>, damit Tests
eindeutig sehen, welches Backend bedient hat. Prozesslokal, keine Abhaengigkeiten.

Start:
    python3 mock_backend.py --port 4101 --id hp
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODE = "up"
MODE_LOCK = threading.Lock()
TIMEOUT_DELAY = 5.0
REQUEST_LOG: list[dict] = []
LOG_LOCK = threading.Lock()


def _set_mode(mode: str) -> None:
    global MODE
    with MODE_LOCK:
        MODE = mode


def _get_mode() -> str:
    with MODE_LOCK:
        return MODE


def _log(entry: dict) -> None:
    with LOG_LOCK:
        REQUEST_LOG.append(entry)
        # Log begrenzen.
        del REQUEST_LOG[:-500]


class Handler(BaseHTTPRequestHandler):
    server_version = "Qwen4Mock/1.0"
    protocol_version = "HTTP/1.1"
    backend_id = "mock"

    def log_message(self, fmt, *args):  # silence default logging
        pass

    # -- helpers ------------------------------------------------------------
    def _send(self, code: int, payload: dict, extra_headers: dict | None = None) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Mock-Backend", self.backend_id)
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _completion_payload(self, model_label: str, stream: bool) -> dict:
        return {
            "id": f"chatcmpl-mock-{self.backend_id}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model_label,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": f"OK from {self.backend_id}"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 8, "completion_tokens": 5, "total_tokens": 13},
        }

    # -- routes -------------------------------------------------------------
    def do_GET(self):
        if self.path == "/health" or self.path.startswith("/health"):
            mode = _get_mode()
            if mode == "down":
                self._send(503, {"status": "unavailable", "backend": self.backend_id})
            else:
                self._send(200, {"status": "ok", "backend": self.backend_id, "mode": mode})
            return
        if self.path == "/testmode":
            self._send(200, {"mode": _get_mode(), "backend": self.backend_id})
            return
        if self.path == "/testlog":
            with LOG_LOCK:
                self._send(200, {"backend": self.backend_id, "entries": REQUEST_LOG[-50:]})
            return
        self._send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            req = json.loads(raw or b"{}")
        except Exception:
            req = {}

        if self.path == "/testctl":
            mode = (req.get("mode") or "").strip()
            delay = req.get("timeout_delay")
            if delay is not None:
                global TIMEOUT_DELAY
                TIMEOUT_DELAY = float(delay)
            if mode in ("up", "down", "rate_limit", "error_400", "error_401", "error_403",
                        "error_context", "timeout", "stream_break"):
                _set_mode(mode)
                self._send(200, {"mode": mode, "backend": self.backend_id})
            else:
                self._send(400, {"error": f"unknown mode {mode!r}"})
            return

        if self.path.startswith("/v1/chat/completions"):
            self._handle_completion(req)
            return

        self._send(404, {"error": "not found"})

    def _handle_completion(self, req: dict) -> None:
        mode = _get_mode()
        model_label = f"mock-{self.backend_id}"
        stream = bool(req.get("stream"))
        _log({"mode": mode, "stream": stream, "at": time.time()})

        if mode == "down":
            self._send(503, {"error": {"message": "backend down", "type": "server_error"}})
            return
        if mode == "rate_limit":
            self._send(429, {"error": {"message": "rate limit", "type": "rate_limit_error"}})
            return
        if mode == "error_400":
            self._send(400, {"error": {"message": "bad request", "type": "invalid_request_error"}})
            return
        if mode == "error_401":
            self._send(401, {"error": {"message": "invalid api key", "type": "authentication_error"}})
            return
        if mode == "error_403":
            self._send(403, {"error": {"message": "permission denied", "type": "permission_error"}})
            return
        if mode == "error_context":
            # Nachrichttlich wie ein Kontextlimit-Fehler (R10): LiteLLM kann dies
            # zu ContextWindowExceededError mappen - darf kein Failover ausloesen.
            self._send(400, {"error": {
                "message": "This model's maximum context length is 8192 tokens. "
                           "However, your messages resulted in 9000 tokens. "
                           "Please reduce the length of the messages.",
                "type": "invalid_request_error", "code": "context_length_exceeded",
            }})
            return
        if mode == "timeout":
            time.sleep(TIMEOUT_DELAY)
            self._send(200, self._completion_payload(model_label, stream))
            return
        if mode == "stream_break" and stream:
            self._stream_then_break(model_label)
            return

        # up (oder Nicht-Stream-Fehlermodi): normale Antwort.
        self._send(200, self._completion_payload(model_label, stream))

    def _stream_then_break(self, model_label: str) -> None:
        """Sendet ein erstes Delta und bricht die Verbindung dann ab (R12)."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Mock-Backend", self.backend_id)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        chunk = {
            "id": f"chatcmpl-mock-{self.backend_id}",
            "object": "chat.completion.chunk",
            "created": int(time.time()),
            "model": model_label,
            "choices": [{"index": 0, "delta": {"content": "OK"}, "finish_reason": None}],
        }
        data = f"data: {json.dumps(chunk)}\n\n".encode()
        try:
            # Chunked-Frame schreiben.
            self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
            self.wfile.flush()
        except Exception:
            pass
        # Kurze Pause, damit der Gateway-Client das erste Delta lesen und
        # weiterleiten kann, BEVOR der Stream reissst (realistischer als ein
        # sofortiger RST: Backend sendet Delta, stuerzt dann ab).
        time.sleep(1.0)
        # Abruch: Verbindung geschlossen, kein [DONE], kein zweites Chunk.
        try:
            self.close_connection = True
            self.connection.close()
        except Exception:
            pass


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--id", default="mock", choices=["hp", "ada", "mock"], help="Backend-Identitaet")
    p.add_argument("--host", default="127.0.0.1")
    args = p.parse_args()

    Handler.backend_id = args.id
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"mock_backend id={args.id} port={args.port} mode={_get_mode()}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()