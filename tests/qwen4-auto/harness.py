#!/usr/bin/env python3
"""Gemeinsame Harness-Bausteine fuer die qwen4-auto-Tests.

Zweck: die Routing-/Health-/Pin-Logik aus ``config/litellm-callbacks/qwen4_auto_ha.py``
deterministisch testen, OHNE dass ein LiteLLM-Proxy laeuft. Dafuer werden

  * die LiteLLM-Importe gestubbt (nur noetig, wenn litellm nicht installierte ist),
  * der Redis-Zugriff durch einen speicherlosen Fake ersetzt (TTL ueber injizierbare
    Uhr, damit R16 ohne Warten testbar ist),
  * die Health-Probes durch einen steuerbaren Simulator ersetzt (up/down/recovery
    ohne echte Endpunkte).

Die Unit-Tests beweisen die Entscheidungslogik. Ob LiteLLM die Hooks real so aufruft
(Async-Filter-Callback, Event-Kwargs, disable_fallbacks, Session-Header-Mapping)
belegt zusaetzlich der Integrationstest (run_integration.sh) gegen einen isolierten
Proxy mit Mock-Backends.

Konvention: unittest (stdlib), keine pytest-Abhaengigkeit - wie eval/tests.
"""
from __future__ import annotations

import asyncio
import importlib.util
import sys
import time
import types
from pathlib import Path

# Pfad zur Callback-Datei (Repo-Layout: tests/qwen4-auto/harness.py -> .../config/litellm-callbacks/)
REPO_ROOT = Path(__file__).resolve().parents[2]
CALLBACK_PATH = REPO_ROOT / "config" / "litellm-callbacks" / "qwen4_auto_ha.py"

HP_ID = "qwen4-auto-hp"
ADA_ID = "qwen4-auto-ada"
GROUP = "qwen4-auto"


# ---------------------------------------------------------------------------
# LiteLLM-Stub: nurinstallieren, wenn echtes litellm fehlt.
# ---------------------------------------------------------------------------


def install_litellm_stub() -> bool:
    """Stelle sicher, dass der Callback-Import gelingt.

    Gibt True zurueck, wenn ein Stub installiert werden musste, False wenn das
    echte litellm verfuegbar ist. Der Stub liefert nur die zwei Symbole, die der
    Callback beim Import braucht (CustomLogger-Basisklasse + ServiceUnavailableError).
    """
    try:  # Echte litellm-Importe bevorzugen.
        import litellm  # noqa: F401
        import litellm.integrations.custom_logger  # noqa: F401

        return False
    except Exception:
        pass

    litellm_mod = types.ModuleType("litellm")
    integrations_mod = types.ModuleType("litellm.integrations")
    custom_logger_mod = types.ModuleType("litellm.integrations.custom_logger")

    class CustomLogger:  # Minimal-Basisklasse.
        pass

    class ServiceUnavailableError(Exception):
        def __init__(self, message=None, model=None, **kwargs):
            super().__init__(message)
            self.message = message
            self.model = model

    custom_logger_mod.CustomLogger = CustomLogger
    litellm_mod.integrations = integrations_mod
    integrations_mod.custom_logger = custom_logger_mod
    litellm_mod.ServiceUnavailableError = ServiceUnavailableError

    sys.modules.setdefault("litellm", litellm_mod)
    sys.modules.setdefault("litellm.integrations", integrations_mod)
    sys.modules.setdefault("litellm.integrations.custom_logger", custom_logger_mod)
    return True


def load_callback_module(name: str = "qwen4_auto_ha_under_test"):
    """Callback-Modelladung (wie eval/tests: importlib, kein package-Import)."""
    install_litellm_stub()
    spec = importlib.util.spec_from_file_location(name, CALLBACK_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Callback-Datei nicht ladbar: {CALLBACK_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Injizierbare Uhr + speicherloser Redis-Fake.
# ---------------------------------------------------------------------------


class MutableClock:
    """Manuell steigerbare Uhr fuer TTL-Tests (R16)."""

    def __init__(self, start: float = 1000.0):
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


class FakeRedisState:
    """Speicherloser Ersatz fuer RedisState (gleiches Interface).

    - String-Keys mit optionalem TTL (Uhr injizierbar).
    - Hashes fuer Health-State.
    - ``nx`` fuer atomares Claiming (R13).
    """

    def __init__(self, clock=None):
        self._clock = clock or time.monotonic
        self._strings: dict[str, tuple[str, float | None]] = {}
        self._hashes: dict[str, dict[str, str]] = {}
        self.degraded = False

    def _expired(self, expires_at: float | None) -> bool:
        return expires_at is not None and self._clock() > expires_at

    def _get_string(self, key: str) -> str | None:
        entry = self._strings.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if self._expired(expires_at):
            self._strings.pop(key, None)
            return None
        return value

    async def get(self, key: str):
        return self._get_string(key)

    async def set(self, key: str, value: str, ttl_s: float | None = None, nx: bool = False) -> bool:
        if nx and self._get_string(key) is not None:
            return False
        expires_at = self._clock() + ttl_s if ttl_s else None
        self._strings[key] = (value, expires_at)
        return True

    async def incr(self, key: str) -> int:
        existing = self._get_string(key)
        try:
            value = int(existing) + 1 if existing is not None else 1
        except (TypeError, ValueError):
            value = 1
        expires_at = None
        self._strings[key] = (str(value), expires_at)
        return value

    async def delete(self, key: str) -> None:
        self._strings.pop(key, None)
        self._hashes.pop(key, None)

    async def hgetall(self, key: str) -> dict[str, str]:
        return dict(self._hashes.get(key, {}))

    async def hset(self, key: str, mapping: dict) -> None:
        bucket = self._hashes.setdefault(key, {})
        bucket.update({str(k): str(v) for k, v in mapping.items()})

    async def expire(self, key: str, ttl_s: float) -> None:
        entry = self._strings.get(key)
        if entry is not None:
            value, _ = entry
            self._strings[key] = (value, self._clock() + ttl_s)

    # Test-Helfer -----------------------------------------------------------
    def raw_string(self, key: str) -> str | None:
        return self._get_string(key)

    def raw_hash(self, key: str) -> dict[str, str]:
        return dict(self._hashes.get(key, {}))

    def clear(self) -> None:
        self._strings.clear()
        self._hashes.clear()


# ---------------------------------------------------------------------------
# Steuerbarer Health-Probe-Simulator.
# ---------------------------------------------------------------------------


class ProbeSim:
    """Ersetzt ``HealthStore._probe_once``; liefert up/down je Deployment.

    ``calls`` zaehlt Probe-Laufe pro Deployment (fuer 2-Probe-Asserts).
    """

    def __init__(self, hp_up: bool = True, ada_up: bool = True):
        self.hp_up = hp_up
        self.ada_up = ada_up
        self.calls: dict[str, int] = {}

    async def __call__(self, dep_id: str) -> bool:
        self.calls[dep_id] = self.calls.get(dep_id, 0) + 1
        if dep_id == HP_ID:
            return self.hp_up
        if dep_id == ADA_ID:
            return self.ada_up
        return False

    def reset_calls(self) -> None:
        self.calls.clear()


# ---------------------------------------------------------------------------
# Test-Kontext: laedt den Callback, drahtet Fake-State + ProbeSim ein.
# ---------------------------------------------------------------------------


class CallbackContext:
    """Frisch geladener Callback mit Fake-State, steuerbaren Probes und Helpers."""

    def __init__(self, *, hp_up: bool = True, ada_up: bool = True, fresh_windows: bool = False,
                 state: "FakeRedisState | None" = None, probe: "ProbeSim | None" = None):
        self.mod = load_callback_module()
        self._ensure_connection_error_stub()
        self.clock = MutableClock()
        # state und Probe injizierbar: R15 (Proxy-Neustart) teilt den Redis-Zustand
        # zwischen zwei Kontexten, waehrend Uhr/Probes neu sind.
        self.state = state if state is not None else FakeRedisState(clock=self.clock)
        self.probe = probe if probe is not None else ProbeSim(hp_up=hp_up, ada_up=ada_up)

        # Frische-Fenster auf 0 setzen -> is_available probt bei JEDEM Aufruf neu
        # (deterministisch). Wer Cache-Verhalten testen will, laesst es default.
        if fresh_windows:
            self.mod.HEALTH_FRESH_S = 0.0
            self.mod.DOWN_RECHECK_S = 0.0
        self.mod.PROBE_INTERVAL_S = 0.0  # keine echten Sleeps in Bestaetigung/Recovery

        # STATE/HEALTH austauschen. HealthStore->Fake-State; Probes->Sim.
        self.mod.STATE = self.state
        self.health = self.mod.HealthStore(self.state)
        self.health._probe_once = self.probe
        self.mod.HEALTH = self.health
        self.handler = self.mod.Qwen4AutoHA()

    def _ensure_connection_error_stub(self) -> None:
        """Exception mit Typ-Namen aus _CONNECTION_FAILURE_NAMES fuer Failure-Tests."""
        if not hasattr(self.mod, "APIConnectionErrorStub"):
            class APIConnectionError(Exception):
                pass

            APIConnectionError.__name__ = "APIConnectionError"
            self.mod.APIConnectionErrorStub = APIConnectionError

    # -- Deployments / Requests synthetisieren ------------------------------
    def deployments(self) -> list[dict]:
        return [
            {"model_info": {"id": HP_ID}, "model": "openai/Qwen4-35B-A3B"},
            {"model_info": {"id": ADA_ID}, "model": "openai/Qwen4-35B-A3B UD-Q5_K_M"},
        ]

    def request_kwargs(self, *, session_id: str | None, user_hash: str | None = "callerA",
                       group: str = GROUP, generated: bool = False) -> dict:
        metadata: dict = {"model_group": group}
        if session_id is not None:
            metadata["session_id"] = session_id
            if generated:
                metadata[self.mod._GENERATED_SESSION_FLAG] = True
        if user_hash is not None:
            metadata["user_api_key_hash"] = user_hash
        return {"model": group, "messages": [], "metadata": metadata}

    def event_kwargs(self, dep_id: str, *, session_id: str | None = None,
                     user_hash: str | None = "callerA", group: str = GROUP) -> dict:
        metadata: dict = {"model_group": group}
        if session_id is not None:
            metadata["session_id"] = session_id
        if user_hash is not None:
            metadata["user_api_key_hash"] = user_hash
        return {
            "model": group,
            "messages": [],
            "litellm_params": {"model_info": {"id": dep_id}},
            "metadata": metadata,
        }

    # -- Routing-Aufrufe ----------------------------------------------------
    async def route(self, *, session_id: str | None, user_hash: str | None = "callerA",
                    generated: bool = False) -> str | None:
        """Gibt die gewahlte Deployment-ID zurueck (oder None bei 503/Passthrough)."""
        kwargs = self.request_kwargs(session_id=session_id, user_hash=user_hash, generated=generated)
        result = await self.handler.async_filter_deployments(
            GROUP, self.deployments(), messages=[], request_kwargs=kwargs
        )
        if not result:
            return None
        model_info = result[0].get("model_info", {})
        return model_info.get("id")

    async def route_expect_503(self, *, session_id: str | None, user_hash: str | None = "callerA") -> bool:
        """True, wenn das Routing mit beiderseits-down-Fehler (503) endet."""
        kwargs = self.request_kwargs(session_id=session_id, user_hash=user_hash)
        try:
            await self.handler.async_filter_deployments(
                GROUP, self.deployments(), messages=[], request_kwargs=kwargs
            )
        except self.mod._BothDownError:
            return True
        return False

    async def failover_turn(self, *, session_id: str, user_hash: str = "callerA",
                            dep_id: str = ADA_ID) -> None:
        """Erfolgreichen Ersatzrequest simulieren: Success-Event (Pin-Commit)."""
        kwargs = self.event_kwargs(dep_id, session_id=session_id, user_hash=user_hash)
        await self.handler.async_log_success_event(kwargs, {"model_id": dep_id}, None, None)

    async def connection_failure(self, *, dep_id: str, session_id: str | None = None,
                                 user_hash: str = "callerA") -> None:
        """Verbindungsfehler simulieren (failed_deployment_id gestempelt)."""
        exc = self.mod.APIConnectionErrorStub()
        exc.failed_deployment_id = dep_id
        kwargs = self.event_kwargs(dep_id, session_id=session_id, user_hash=user_hash)
        await self.handler.async_log_failure_event(kwargs, exc, None, None)

    async def status_error(self, *, dep_id: str, exc_type_name: str,
                           session_id: str | None = None, user_hash: str = "callerA") -> None:
        """Nicht verbindungsfehlertypischen Fehler simulieren (429/400/Timeout...)."""
        exc = type(exc_type_name, (Exception,), {})()
        exc.failed_deployment_id = dep_id
        kwargs = self.event_kwargs(dep_id, session_id=session_id, user_hash=user_hash)
        await self.handler.async_log_failure_event(kwargs, exc, None, None)


def run(coro):
    """Async-Helfer fuer unittest-Sync-Tests."""
    return asyncio.run(coro)