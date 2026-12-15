# Route-spezifische HA-Dispatch-Schicht fuer die Modellgruppe `qwen4-auto`.
#
# Warum kein reines YAML?
#   LiteLLM 1.105.0 deckt Session-Affinity und `order`-Filtering nativ ab, aber:
#   1. Native `order`-Fallbacks greifen bei JEDEM Exception-Typ (ausser
#      ContextWindow/ContentPolicy) - auch bei 429/400/401/Timeout. Das waere
#      ein Failover ohne bestaetigten Ausfall (Pflicht R09-R11).
#   2. Native Session-Pins werden per CAS nie ueberschrieben
#      (`claim_affinity_pin` ohne `eligible_values`): faellt eine Session auf
#      Ada weg, bleibt der Pin auf HP stood, und nach HP-Recovery migriert die
#      Session zurueck (verboten: "keine automatische Rueckmigration").
#   3. Ein bestaetigter Ausfall verlangt Verbindungsfehler + negative
#      Health-Probes (2 im Abstand ~2 s), Recovery nach 2 positiven Probes -
#      dieser Ablauf ist im Router nicht konfiguriert.
#   Diese Datei ist deshalb die einzige Routing-Entscheidung fuer qwen4-auto:
#   fester Ziel-Deployment-Aufruf ueber `async_filter_deployments` (eine
#   zurueckgegebene Liste erwingt das Ziel-Deployment), Health-State und Pins
#   in Redis (atomarer Claim, ueberlebt Proxy-Neustarts), Repin erst nach
#   erfolgreichem Ersatzrequest (`pending` -> `committed` im Success-Event).
#
# Verdrahtung (scripts/60-install-gateway.sh erzeugt beides):
#   - Mount: config/litellm-callbacks/ -> /etc/litellm/callbacks (ro)
#   - config: litellm_settings.callbacks: ["callbacks.qwen4_auto_ha.proxy_handler_instance"]
#   - Env (litellm.env): QWEN4_AUTO_REDIS_URL, QWEN4_AUTO_HP_HEALTH_URL,
#     QWEN4_AUTO_ADA_HEALTH_URL, optional QWEN4_AUTO_PIN_TTL_SECONDS,
#     Notausschalter QWEN4_AUTO_HA_DISABLED=1 (Passsthrough -> nativer order-Filter).
#
# Wichtige Betriebsregel:
#   qwen4-auto muss mit einem Schluessel mit `metadata.disable_fallbacks=true`
#   aufgerufen werden (s. scripts/71-gateway-keys.sh, Konto "qwen4-auto").
#   Nur so unterdrueckt LiteLLM die nativen order-/Gruppen-Fallbacks fuer diese
#   Gruppe vollständig; ohne diesen Schluessel koennte ein 429 von HP einen
#   order-Fallback-Hop auf Ada ausloesen (R09-Verletzung).
#
# Fehlersemantik (TESTMATRIX R04-R17):
#   - 429/400/401/403/Kontextlimit/Tool-Fehler/langsame TTFT/Timeout allein:
#     KEIN Health-State, KEIN Failover - der Fehler geht unveraendert an den
#     Client zurueck, die Session bleibt auf ihrem Deployment.
#   - Verbindungsfehler (APIConnectionError/httpx-Transport): zaehlt als
#     Netto-Fehler und verwirft den frischen Health-Befund. Die eigentliche
#     Up/Down-Entscheidung trifft is_available beim ROUTING (1 direkter Probe;
#     bei Negativ 2. Probe im Abstand => bestaetigt down). Das Failure-Event
#     selbst probe-t nicht (verzoegerte sonst die Fehlerantwort).
#   - `down` +Pin: Ersatz waehlt, Pin geht auf `pending`; erst der erfolgreiche
#     Ersatzrequest commitment den Pin (keine falschliche dauerhafte Umbindung).
#   - Beide Backends bestaetigt down: 503 (ServiceUnavailableError), kein
#     Cloud-/Speedy-Fallback (dafuer existiert fuer qwen4-auto kein fallbacks-Eintrag).
#   - Ohne Session-ID: HP-First (Ada wenn HP bestaetigt down), KEIN Pin.
#
# Admin-Hebel (Redis, keys s. unten): health:<dep> Felder `admin_offline` (1/0)
# und `status` (up/down) setzen/aendern; Pins loeschen via
# `DEL qwen4_auto:pin:v1:...`. Siehe docs/qwen4-auto.md.
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
from typing import Any

from litellm.integrations.custom_logger import CustomLogger

log = logging.getLogger("qwen4_auto_ha")


def _debug_enabled() -> bool:
    return os.environ.get("QWEN4_AUTO_DEBUG", "") not in ("", "0", "false", "False")


def _debug(msg: str, *args: object) -> None:
    """Diagnose-Log (QWEN4_AUTO_DEBUG=1). Standardmaessig stumm.

    printf-style: ``msg`` ist ein Formatstring, ``args`` werden eingestuept.
    Wichtig: Ein Aufruf mit zu vielen Argumenten fuer eine 1-Arg-Signatur wuerfe
    einen TypeError schon bei der Aufrufbindung - *vor* jeder Pruefung. Da die
    Event-Handler den Aufruf in ein try/except einbetten, wuerde ein solcher
    Fehler verschluckt und die Health-Pflege (note_connection_failure) nie
    ausgefuehrt. Darum hier explizit *args.
    """
    if _debug_enabled():
        if args:
            log.warning("qwen4-auto HA DEBUG: " + msg, *args)
        else:
            log.warning("qwen4-auto HA DEBUG: %s", msg)


# LiteLLM verteilt Success-/Failure-Events (async_log_success_event /
# async_log_failure_event) NICHT an `litellm_settings.callbacks`. Dieser Key
# befuellt allein `litellm.callbacks`, das der Router fuer
# `async_filter_deployments` (Routing-Entscheidung) liest. Die Event-Hooks
# werden stattdessen von `async_success_handler`/`async_failure_handler` aus
# `litellm._async_success_callback` bzw. `litellm._async_failure_callback`
# aufgerufen. Ohne explizite Registrierung hier bleiben diese Listen leer und
# Health-/Pin-Pflege (note_success / note_connection_failure / Pin-Commit)
# feuern nie - die Folge waere ein Failover, das nie auf Bestaetigung reagiert.
# CustomLogger-Instanzen in den SYNC-Listen (`litellm.success_callback` /
# `failure_callback`) sind fuer die Sync-Dispatch-Schicht bewusst unsichtbar
# (`_remove_internal_custom_logger_callbacks`), daher geht nur der async-Pfad.
_events_dispatch_registered = False


def _register_for_event_dispatch(instance: "Qwen4AutoHA") -> None:
    """Traegt die Instanz idempotent in die LiteLLM-async-Event-Listen ein.

    Wird beim Import aufgerufen und zusaetzlich (guenstig, Flag-gestuetzt) aus
    `async_filter_deployments`, falls der Import-Kontext die Listen noch nicht
    hergab. Nie werfend: Routing darf niemals durch eine Registrierungsstoerung
    blockiert werden.
    """
    global _events_dispatch_registered
    if _events_dispatch_registered:
        return
    try:
        import litellm as _litellm
    except Exception:  # noqa: BLE001
        return
    ok = True
    for attr in ("_async_success_callback", "_async_failure_callback"):
        lst = getattr(_litellm, attr, None)
        if not isinstance(lst, list):
            ok = False
            continue
        if not any(cb is instance for cb in lst):
            lst.append(instance)
    if ok:
        _events_dispatch_registered = True
        _debug("Event-Dispatch-Registrierung in _async_success/_async_failure_callback abgeschlossen")


GROUP = "qwen4-auto"
HP_ID = "qwen4-auto-hp"
ADA_ID = "qwen4-auto-ada"
HP_ORDER = 1
ADA_ORDER = 2

PIN_KEY_PREFIX = "qwen4_auto:pin:v1"
HEALTH_KEY_PREFIX = "qwen4_auto:health:v1"
NEW_ROUND_KEY = "qwen4_auto:new_round:v1"
FRESH_ROUND = (HP_ID, ADA_ID, HP_ID, HP_ID, ADA_ID, HP_ID)

# Richtwerte aus AUFTRAGSANWEISUNG.md section 3 (Health): 2 negative Probes im
# Abstand ~2-5 s, Recovery nach 2 positiven Probes.
PROBE_TIMEOUT_S = 3.0
PROBE_INTERVAL_S = 2.0
CONFIRM_NEGATIVES = 2
RECOVERY_POSITIVES = 2
# Ein `up`-Befund wird HEALTH_FRESH_S lang ohne erneuten Probe-Lauf vertraut
# (vermeidet einen Probe-Lauf bei JEDEM Request). Erst danach prueft
# is_available neu. Ein `down`-Befund wird DOWN_RECHECK_S lang vertraut; danach
# wird auf Recovery hin geprobt (2 positive Probes), damit eine neue Session
# nach HP-Recovery nicht laenger noetig auf Ada haengt.
HEALTH_FRESH_S = 20.0
DOWN_RECHECK_S = 10.0

# Slot-aware Auswahl fuer NEUE Sessions. Bestehende Session-Pins werden nie
# aufgrund von Last verschoben; nur ein bestaetigter Health-Ausfall darf den
# Pin auf das Ersatz-Deployment legen (R13/R09-R11).
DEFAULT_HP_CAPACITY = 4
DEFAULT_ADA_CAPACITY = 2
LOAD_TIMEOUT_S = 1.5

DEFAULT_PIN_TTL_S = 604800  # 7 Tage, wie deployment_affinity_ttl_seconds im Auftrag

_GENERATED_SESSION_FLAG = "litellm_session_id_generated"
_USER_ID_PREFIX = "user_id:"


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        log.warning("%s=%r ist keine Ganzzahl - verwende Default %d", name, raw, default)
        return default


def _pin_ttl_s() -> int:
    return _env_int("QWEN4_AUTO_PIN_TTL_SECONDS", DEFAULT_PIN_TTL_S)


def _health_url(dep_id: str) -> str | None:
    if dep_id == HP_ID:
        return os.environ.get("QWEN4_AUTO_HP_HEALTH_URL") or None
    if dep_id == ADA_ID:
        return os.environ.get("QWEN4_AUTO_ADA_HEALTH_URL") or None
    return None


def _metrics_url(dep_id: str) -> str | None:
    if dep_id == HP_ID:
        return os.environ.get("QWEN4_AUTO_HP_METRICS_URL") or None
    if dep_id == ADA_ID:
        return os.environ.get("QWEN4_AUTO_ADA_METRICS_URL") or None
    return None


def _capacity(dep_id: str) -> int:
    if dep_id == HP_ID:
        return max(1, _env_int("QWEN4_AUTO_HP_CAPACITY", DEFAULT_HP_CAPACITY))
    if dep_id == ADA_ID:
        return max(1, _env_int("QWEN4_AUTO_ADA_CAPACITY", DEFAULT_ADA_CAPACITY))
    return 1


def _hash_user_key(user_key: str) -> str:
    return hashlib.sha256(user_key.encode("utf-8")).hexdigest()[:16]


def _pin_key(session_id: str, user_key: str | None) -> str:
    # Caller-Scoped: zwei Caller mit derselben Session-ID teilen keinen Pin (R14).
    scoped = _hash_user_key(user_key) if user_key else "unscoped"
    return f"{PIN_KEY_PREFIX}:{GROUP}:{scoped}:{session_id}"


def _health_key(dep_id: str) -> str:
    return f"{HEALTH_KEY_PREFIX}:{dep_id}"


# ---------------------------------------------------------------------------
# Request-Kontext: Session-ID und Caller wie der native DeploymentAffinityCheck.
# Gleiche Semantik, aber eigenstaendig, damit dieses Modul keine internen
# LiteLLM-Funktionen imported (deren Signaturen in Patch-Versionen wandern).
# ---------------------------------------------------------------------------


def _metadata_buckets(request_kwargs: dict) -> tuple[dict, ...]:
    buckets = []
    for key in ("litellm_metadata", "metadata"):
        value = request_kwargs.get(key)
        if isinstance(value, dict):
            buckets.append(value)
    # Event-Kontext: In Success-/Failure-Events gibt es top-level meist kein
    # `metadata`/`litellm_metadata`; der Caller-Kontext (session_id,
    # user_api_key_hash) liegt dann unter `litellm_params.metadata`. Dieses
    # zusaetzliche Bucket macht _session_id_from_kwargs/_user_key_from_kwargs
    # im Event-Pfad funktionsfaehig, ohne den Routing-Pfad zu veraendern (dort
    # existiert `litellm_params` im request_kwargs i. d. R. nicht).
    litellm_params = request_kwargs.get("litellm_params")
    if isinstance(litellm_params, dict):
        nested = litellm_params.get("metadata")
        if isinstance(nested, dict):
            buckets.append(nested)
    return tuple(buckets)


def _session_id_from_kwargs(request_kwargs: dict) -> str | None:
    """Echte, vom Caller gesendete Session-ID oder None.

    Eine vom Proxy generierte ID (flag `litellm_session_id_generated`) wird
    verworfen: ohne echte Session-ID gibt es kein Pinning (R03, "ohne
    vorgetaeuschten Pinning").
    """
    for bucket in _metadata_buckets(request_kwargs):
        if bucket.get(_GENERATED_SESSION_FLAG):
            continue
        session_id = bucket.get("session_id")
        if session_id is not None:
            return str(session_id)
    return None


def _user_key_from_kwargs(request_kwargs: dict) -> str | None:
    """Authentifizierter Caller: Key-Hash (virtual key) oder user_id (JWT)."""
    for bucket in _metadata_buckets(request_kwargs):
        key_hash = bucket.get("user_api_key_hash")
        if key_hash is not None:
            return str(key_hash)
    for bucket in _metadata_buckets(request_kwargs):
        user_id = bucket.get("user_api_key_user_id")
        if user_id is not None:
            return f"{_USER_ID_PREFIX}{user_id}"
    return None


def _dep_id_from_deployment(deployment: dict) -> str | None:
    model_info = deployment.get("model_info")
    if isinstance(model_info, dict):
        dep_id = model_info.get("id")
        if dep_id is not None:
            return str(dep_id)
    return None


# ---------------------------------------------------------------------------
# Redis-Zugriff mit degradiertem Local-Fallback.
#
# Pins und Health-State liegen in Redis, damit sie Proxy-Neustarts ueberstehen
# (R15) und alle Worker/Pods denselben Stand sehen. Faellt Redis aus, geht das
# Modul in einen prozesslokalen Dict-Modus ueber: Routing bleibt deterministisch
# (HP-First + Pins innerhalb dieses Prozesses), aber Persistenz und Cross-Worker-
# Sichtbarkeit gehen verloren. Das ist bewusst so: ein Redis-Ausfall darf das
# Gateway nicht lahmlegen, darf aber stillschweigend keine falschen Zusagen
# machen - also wird der Moduswechsel geloggt.
# ---------------------------------------------------------------------------


class _LocalStore:
    """Prozesslokal erzwungener Fallback, wenn Redis nicht erreichbar ist."""

    def __init__(self) -> None:
        self._data: dict[str, tuple[Any, float | None]] = {}

    def get(self, key: str) -> Any:
        entry = self._data.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if expires_at is not None and time.monotonic() > expires_at:
            self._data.pop(key, None)
            return None
        return value

    def set(self, key: str, value: Any, ttl_s: float | None = None, nx: bool = False) -> bool:
        existing = self.get(key)
        if nx and existing is not None:
            return False
        expires_at = time.monotonic() + ttl_s if ttl_s else None
        self._data[key] = (value, expires_at)
        return True

    def incr(self, key: str) -> int:
        existing = self.get(key)
        try:
            value = int(existing) + 1 if existing is not None else 1
        except (TypeError, ValueError):
            value = 1
        self._data[key] = (str(value), None)
        return value

    def delete(self, key: str) -> None:
        self._data.pop(key, None)

    def hgetall(self, key: str) -> dict[str, str]:
        value = self.get(key)
        if isinstance(value, dict):
            return {str(k): str(v) for k, v in value.items()}
        return {}

    def hset(self, key: str, mapping: dict[str, Any]) -> None:
        current = self.hgetall(key)
        current.update({k: str(v) for k, v in mapping.items()})
        # TTL geht fuer Health-Hashes verloren - im Local-Modus ohnehin short-lived.
        self._data[key] = (current, None)


class RedisState:
    """Duenner Wrapper um redis.asyncio mit Local-Fallback und Lazy-Connect."""

    def __init__(self) -> None:
        self._client: Any = None
        self._local = _LocalStore()
        self._degraded = False
        self._degraded_logged = False
        self._lock: asyncio.Lock | None = None

    def _url(self) -> str | None:
        return os.environ.get("QWEN4_AUTO_REDIS_URL") or None

    async def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            if self._client is None:
                url = self._url()
                if url:
                    import redis.asyncio as aioredis  # im LiteLLM-Venv vorhanden

                    self._client = aioredis.from_url(url, socket_timeout=2.0, socket_connect_timeout=2.0)
        return self._client

    def _mark_degraded(self, reason: str) -> None:
        self._degraded = True
        if not self._degraded_logged:
            self._degraded_logged = True
            log.warning("qwen4-auto HA: Redis nicht erreichbar (%s) - prozesslokaler Fallback-Modus", reason)

    @property
    def degraded(self) -> bool:
        return self._degraded

    async def get(self, key: str) -> Any:
        client = await self._safe_client()
        if client is not None:
            try:
                raw = await client.get(key)
                return raw.decode("utf-8") if isinstance(raw, bytes) else raw
            except Exception as exc:  # noqa: BLE001
                self._mark_degraded(str(exc))
        return self._local.get(key)

    async def set(self, key: str, value: str, ttl_s: float | None = None, nx: bool = False) -> bool:
        client = await self._safe_client()
        if client is not None:
            try:
                ok = await client.set(key, value, ex=int(ttl_s) if ttl_s else None, nx=nx)
                return bool(ok)
            except Exception as exc:  # noqa: BLE001
                self._mark_degraded(str(exc))
        return self._local.set(key, value, ttl_s=ttl_s, nx=nx)

    async def incr(self, key: str) -> int:
        client = await self._safe_client()
        if client is not None:
            try:
                return int(await client.incr(key))
            except Exception as exc:  # noqa: BLE001
                self._mark_degraded(str(exc))
        return self._local.incr(key)

    async def delete(self, key: str) -> None:
        client = await self._safe_client()
        if client is not None:
            try:
                await client.delete(key)
                return
            except Exception as exc:  # noqa: BLE001
                self._mark_degraded(str(exc))
        self._local.delete(key)

    async def hgetall(self, key: str) -> dict[str, str]:
        client = await self._safe_client()
        if client is not None:
            try:
                raw = await client.hgetall(key)
                return {(k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v) for k, v in (raw or {}).items()}
            except Exception as exc:  # noqa: BLE001
                self._mark_degraded(str(exc))
        return self._local.hgetall(key)

    async def hset(self, key: str, mapping: dict[str, Any]) -> None:
        client = await self._safe_client()
        if client is not None:
            try:
                await client.hset(key, mapping={k: str(v) for k, v in mapping.items()})
                return
            except Exception as exc:  # noqa: BLE001
                self._mark_degraded(str(exc))
        self._local.hset(key, mapping)

    async def expire(self, key: str, ttl_s: float) -> None:
        client = await self._safe_client()
        if client is not None:
            try:
                await client.expire(key, int(ttl_s))
                return
            except Exception as exc:  # noqa: BLE001
                self._mark_degraded(str(exc))

    async def _safe_client(self) -> Any:
        if self._degraded:
            return None
        try:
            return await self._get_client()
        except Exception as exc:  # noqa: BLE001
            self._mark_degraded(str(exc))
            return None


STATE = RedisState()


# ---------------------------------------------------------------------------
# Slot-/Queue-Load fuer NEUE Session-Claims.
#
# Bestehende Pins werden in _decide() nie wegen Load verschoben. Dieses Modul
# liest nur Live-Slots/Queue einer freien Engine fuer die frische Auswahl.
# Fehler werden konservativ ignoriert; dann gilt weiterhin HP-First.
# ---------------------------------------------------------------------------


class LoadStore:
    def __init__(self) -> None:
        self._http: Any = None

    async def _client(self) -> Any:
        if self._http is None:
            import httpx
            self._http = httpx.AsyncClient(timeout=LOAD_TIMEOUT_S)
        return self._http

    async def snapshot(self, dep_id: str) -> dict[str, int | bool]:
        url = _metrics_url(dep_id)
        if not url:
            return {"known": False, "active": 0, "queued": 0, "capacity": _capacity(dep_id)}
        try:
            client = await self._client()
            response = await client.get(url)
            if response.status_code != 200:
                return {"known": False, "active": 0, "queued": 0, "capacity": _capacity(dep_id)}
            data = response.json()
            live = data.get("live") or {}
            slots = live.get("slots") or {}
            active = int(slots.get("active", live.get("running", 0) or 0))
            queued = int(slots.get("queue_depth", live.get("queued", 0) or 0))
            if queued == 0 and isinstance(live.get("queue"), list):
                queued = len(live.get("queue") or [])
            engine = data.get("engine") or {}
            capacity = int(slots.get("total", engine.get("batch_slots", 0) or 0) or _capacity(dep_id))
            return {"known": True, "active": max(0, active), "queued": max(0, queued), "capacity": max(1, capacity)}
        except Exception:
            return {"known": False, "active": 0, "queued": 0, "capacity": _capacity(dep_id)}


LOAD = LoadStore()


# ---------------------------------------------------------------------------
# Health-State und Probes.
#
# Status pro Deployment in Redis (Hash):
#   status:        "up" | "down" | "unknown"
#   net_fails:     aufeinanderfolgende verbindungsfehlertypische Fehler
#   pos / neg:     Probe-Zaehler (Resolution)
#   last_probe:    Unix-Zeitstempel des letzten Probe-Laufs
#   admin_offline: 1 = administrativ offline (ignorrt Probe-Ergebnisse)
#
# Entscheidungsregeln (AUFTRAGSANWEISUNG.md section 1/3):
#   - Nur verbindungsfehlertypische Fehler (APIConnectionError /
#     httpx-Transportfehler) aendern den Health-State. 429/400/401/403/
#     Kontextlimit/Tool-Fehler/Timeout lassen ihn unveraendert (R09-R11).
#   - Ab dem ersten solchen Fehler laeuft sofort eine Bestaetigung: 2 negative
#     Probes im Abstand PROBE_INTERVAL_S. Erst beide negativ => status=down.
#   - Recovery: 2 positive Probes (aktiv bei stalem `down` oder passiv ueber
#     erfolgreiches Traffic-Ereignis) => status=up.
# ---------------------------------------------------------------------------


class HealthStore:
    def __init__(self, state: RedisState) -> None:
        self._state = state
        self._probe_locks: dict[str, asyncio.Lock] = {}
        self._http: Any = None

    async def _client(self) -> Any:
        if self._http is None:
            import httpx  # im LiteLLM-Venv vorhanden

            self._http = httpx.AsyncClient(timeout=PROBE_TIMEOUT_S)
        return self._http

    def _lock_for(self, dep_id: str) -> asyncio.Lock:
        lock = self._probe_locks.get(dep_id)
        if lock is None:
            lock = asyncio.Lock()
            self._probe_locks[dep_id] = lock
        return lock

    async def snapshot(self, dep_id: str) -> dict[str, str]:
        raw = await self._state.hgetall(_health_key(dep_id))
        return {
            "status": raw.get("status", "unknown"),
            "net_fails": raw.get("net_fails", "0"),
            "pos": raw.get("pos", "0"),
            "neg": raw.get("neg", "0"),
            "last_probe": raw.get("last_probe", "0"),
            "admin_offline": raw.get("admin_offline", "0"),
        }

    async def is_available(self, dep_id: str) -> bool:
        """Routing-Zeit-Entscheidung: ist dep_id JETZT nutzbar (up)?

        Massgebliche Gesundheitsquelle fuer das Routing. Vertraut einen frischen
        Befund (vermeidet einen Probe-Lauf bei jedem Request), sonst kurzer
        direkter Probe-Lauf:
          - status=up und frisch   -> True (ohne Probe).
          - status=down und frisch -> False (ohne Probe); Recovery erst wenn der
            down-Befund Alt ist (DOWN_RECHECK_S).
          - unknown / stale        -> _verify: 1 Probe, bei Negativ 2. Probe im
            Abstand => bestaetigt down (CONFIRM_NEGATIVES).
          - down und alt           -> _recover: 2 positive Probes.
        admin_offline=1 ist immer down (administrativer Hebel, R04/O05).
        """
        snap = await self.snapshot(dep_id)
        if snap["admin_offline"] == "1":
            return False
        now = time.time()
        last = float(snap.get("last_probe") or 0)
        status = snap.get("status", "unknown")
        age = now - last
        if status == "up" and age < HEALTH_FRESH_S:
            return True
        if status == "down" and age < DOWN_RECHECK_S:
            return False
        if status == "down":
            return await self._recover(dep_id)
        return await self._verify(dep_id)

    async def _verify(self, dep_id: str) -> bool:
        """Unknown/stale-Befund: 1 direkter Probe; bei Negativ Bestaetigung.

        1 positiver Befund genuegt fuer die Routingszeit (schneller Happy Path).
        1 Negativ startet die Bestaetigung: eine weitere Probe im Abstand; erst
        CONFIRM_NEGATIVES Einstimmig-Negativ setzt `down` (kein Failover auf
        Verdacht). Laeuft unter der Per-Deployment-Lock, damit parallele Requests
        nicht mehrere Probe-Laeufe ausloesen.
        """
        async with self._lock_for(dep_id):
            if await self._probe_once(dep_id):
                await self._write(dep_id, status="up", pos="0", neg="0", net_fails="0", last_probe=int(time.time()))
                return True
            for _ in range(CONFIRM_NEGATIVES - 1):
                await asyncio.sleep(PROBE_INTERVAL_S)
                if await self._probe_once(dep_id):
                    await self._write(dep_id, status="up", pos="0", neg="0", net_fails="0", last_probe=int(time.time()))
                    return True
            await self._write(dep_id, status="down", neg=str(CONFIRM_NEGATIVES), pos="0", last_probe=int(time.time()))
            return False

    async def _recover(self, dep_id: str) -> bool:
        """Alter down-Befund: Recovery ausschliesslich nach RECOVERY_POSITIVES
        positiven Probes (kein Flattern). Bleibt ein Probe-Lauf negativ, wird der
        down-Befund aufgefrischt, damit nicht bei jeder Anfrage sofort erneut 2
        Probes laufen.
        """
        async with self._lock_for(dep_id):
            for attempt in range(RECOVERY_POSITIVES):
                if attempt:
                    await asyncio.sleep(PROBE_INTERVAL_S)
                if not await self._probe_once(dep_id):
                    await self._write(dep_id, status="down", pos="0", last_probe=int(time.time()))
                    return False
            await self._write(dep_id, status="up", pos="0", neg="0", net_fails="0", last_probe=int(time.time()))
            return True

    async def _write(self, dep_id: str, **fields: Any) -> None:
        fields["updated"] = int(time.time())
        await self._state.hset(_health_key(dep_id), fields)

    async def _probe_once(self, dep_id: str) -> bool:
        """Einzelner Health-Guard: True wenn der Guard positiv antwortet."""
        url = _health_url(dep_id)
        if not url:
            # Ohne Health-URL laesst sich ein Ausfall nicht bestaetigen;
            # connected-Fehler zaehlen weiterhin, aber bestaetigt down wird
            # nie. Das ist die conservative Seite (kein Failover auf Verdacht).
            return False
        try:
            client = await self._client()
            response = await client.get(url)
            return response.status_code == 200
        except Exception:  # noqa: BLE001
            return False

    async def note_success(self, dep_id: str) -> None:
        """Erfolgreicher Traffic: Verbindung funktioniert nachweislich.

        Setzt den Fehler-Gezähler zurueck und bestaetgt einen frischen `up`-Befund
        (last_probe), damit is_available ohne Probe-Lauf vertrauen kann. Ein
        `down`-Status wird hier NICHT umgebogen: Recovery laeuft ausschliesslich
        ueber is_available/_recover (2 positive Health-Probes), nicht ueber
        Traffic - so bleibt die 2-Probe-Recovery-Regel ehrlich.
        """
        snap = await self.snapshot(dep_id)
        fields: dict[str, Any] = {"net_fails": "0", "pos": "0"}
        if snap.get("status") != "down":
            fields["status"] = "up"
            fields["last_probe"] = int(time.time())
        await self._write(dep_id, **fields)

    async def note_connection_failure(self, dep_id: str) -> None:
        """Verbindungsfehler aus dem Failure-Event: nur Zaehlen + Verwerfen.

        Bewusst NICHT blockierend (kein Probe-Lauf hier): ein Probe-Lauf wuerde
        die Fehlerantwort fuer den Client verzoegern. Stattdessen wird last_probe
        geleert (auf 0), damit is_available beim naechsten Request neu verifiziert
        und dann mit CONFIRM_NEGATIVES negativen Probes bestaetigt.
        """
        snap = await self.snapshot(dep_id)
        net_fails = int(snap.get("net_fails") or 0) + 1
        await self._write(dep_id, net_fails=str(net_fails), pos="0", last_probe="0")


HEALTH = HealthStore(STATE)


# ---------------------------------------------------------------------------
# Pin-Store: {model_id, state: pending|committed, ts} als JSON mit TTL.
#
# `pending`  -> Auswahl getroffen, aber noch kein erfolgreicher Request auf dem
#               Ziel. Ein fehlgeschlagener Ersatzrequest commitment nie.
# `committed`-> successful Request hat das Ziel bestaetigt. Commit erfolgt
#               ausschliesslich im Success-Event (Repin nur bei erfolgreichem
#               Failover, AUFTRAGSANWEISUNG.md section 3).
#
# Der erste Claim pro (Caller, Modellgruppe, Session-ID) erfolgt mit SET NX
# (atomarer Wettlauf um den Pin, R13). Spaetere Failover-Wechsel ueberschreiben
# den Pin bedingungslos - nur diese Schicht kennt die Bestaetigungslogik, die
# native `claim_affinity_pin` (set-if-absent) ueberschreibt niemals und wuerde
# nach HP-Recovery automatisch zurueckmigrieren (verboten).
# ---------------------------------------------------------------------------


def _pin_json(dep_id: str, state: str) -> str:
    return json.dumps({"model_id": dep_id, "state": state, "ts": int(time.time())})


def _decode_pin(raw: Any) -> dict | None:
    if not raw:
        return None
    try:
        value = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    except (TypeError, ValueError):
        return None
    if isinstance(value, dict) and value.get("model_id") in (HP_ID, ADA_ID):
        return value
    return None


try:  # 503-mapping braucht die LiteLLM-Exceptionklasse; ohne sie 500 statt 503.
    from litellm import ServiceUnavailableError as _BothDownError

    def _both_down_error(detail: str) -> Exception:
        # Signatur v1.105.0: (message, llm_provider, model, response=None, ...).
        # llm_provider und model sind PFLICHT-Positionalargumente. Were den
        # weggelassen (nur message/model), raised die Konstraktion einen
        # TypeError -> der fiele im Routing in den Passsthrough-Zweig statt ein
        # sauberes 503 zu produzieren. Darum alle drei Pflicht-Argumente setzen.
        return _BothDownError(
            message=f"{GROUP}: {detail}",
            llm_provider="qwen4_auto_ha",
            model=GROUP,
        )

except Exception:  # noqa: BLE001  # pragma: no cover - nur ausserhalb des Proxy
    class _BothDownError(RuntimeError):
        pass

    def _both_down_error(detail: str) -> Exception:
        return _BothDownError(f"{GROUP}: {detail}")


_CONNECTION_FAILURE_NAMES = frozenset(
    {
        # OpenAI-/LiteLLM-Client: Verbindung fehlgeschlagen (connect/refused/reset).
        "APIConnectionError",
        # httpx-Transportebene: nur Connect/Network, KEIN ReadTimeout (R11:
        # Timeout allein ist kein Offline-Beweis).
        "ConnectError",
        "ConnectTimeout",
        "NetworkError",
        "RemoteProtocolError",
        "CloseError",
        # 502/503 eines dazwischenliegenden Proxys zaehlen als nicht erreichbar.
        "BadGatewayError",
        "ServiceUnavailableError",
    }
)
# CancelledError/Timeout/APIStatus-basierte Fehler sind bewusst NICHT dabei.


def _is_connection_failure(exc: BaseException) -> bool:
    return type(exc).__name__ in _CONNECTION_FAILURE_NAMES


def _group_from_kwargs(kwargs: dict) -> str | None:
    for bucket in _metadata_buckets(kwargs):
        group = bucket.get("model_group")
        if isinstance(group, str):
            return group
    model = kwargs.get("model")
    return model if isinstance(model, str) else None


def _dep_id_from_event(kwargs: dict, response_obj: Any) -> str | None:
    """Deployment-ID aus einem Success-/Failure-Event extrahieren.

    Die LiteLLM-Event-Kwargs variieren je Pfad (router/proxy/stream). Alle
    ueblichen carrier werden probiert; nicht gefunden -> None (Health-Update
    wird uebersprungen, Routing bleibt korrekt).
    """
    candidates: list[Any] = []
    for bucket in _metadata_buckets(kwargs):
        candidates.append(bucket.get("deployment_id"))
        model_info = bucket.get("model_info")
        if isinstance(model_info, dict):
            candidates.append(model_info.get("id"))
    litellm_params = kwargs.get("litellm_params")
    if isinstance(litellm_params, dict):
        model_info = litellm_params.get("model_info")
        if isinstance(model_info, dict):
            candidates.append(model_info.get("id"))
        candidates.append(litellm_params.get("model_id"))
    if isinstance(response_obj, dict):
        candidates.append(response_obj.get("model_id"))
    for candidate in candidates:
        if candidate is None:
            continue
        text = str(candidate)
        if text in (HP_ID, ADA_ID):
            return text
    return None


def _exception_from_event(kwargs: dict, response_obj: Any) -> BaseException | None:
    for candidate in (kwargs.get("exception"), response_obj if isinstance(response_obj, BaseException) else None):
        if isinstance(candidate, BaseException):
            return candidate
    return None


class Qwen4AutoHA(CustomLogger):
    """Routing-Gehirn fuer `qwen4-auto` (siehe Modul-Header)."""

    _passthrough_warned = False

    async def async_filter_deployments(
        self,
        model: str,
        healthy_deployments: list,
        messages: list | None = None,
        request_kwargs: dict | None = None,
        parent_otel_span: Any = None,
    ) -> list:
        # Sicherheitsnetz: stellt sicher, dass die Event-Hooks (Success/Failure)
        # registered sind, auch wenn die Import-Zeit-Registrierung nicht greift.
        # Flag-gestuetzt idempotent und nie werfend (blockiert Routing nie).
        _register_for_event_dispatch(self)
        if _debug_enabled():
            try:
                import litellm as _litellm_diag

                _succ = getattr(_litellm_diag, "_async_success_callback", None)
                _fail = getattr(_litellm_diag, "_async_failure_callback", None)
                _debug(
                    "Event-Listen-Besetzung: success=%s(inst=%s) failure=%s(inst=%s) registered_flag=%s",
                    len(_succ) if isinstance(_succ, list) else _succ,
                    any(c is self for c in _succ) if isinstance(_succ, list) else "?",
                    len(_fail) if isinstance(_fail, list) else _fail,
                    any(c is self for c in _fail) if isinstance(_fail, list) else "?",
                    _events_dispatch_registered,
                )
            except Exception:  # noqa: BLE001
                pass
        if model != GROUP:
            return healthy_deployments
        if os.environ.get("QWEN4_AUTO_HA_DISABLED"):
            return healthy_deployments
        try:
            return await self._route(healthy_deployments, request_kwargs or {})
        except _BothDownError:
            raise
        except Exception:  # noqa: BLE001
            # Safety-Net: bei einem internen Fehler des Gehirns gilt der native
            # order-Filter (HP-First) weiter - schlechter, aber funktionsfaehig.
            if not self._passthrough_warned:
                self._passthrough_warned = True
                log.exception("qwen4-auto HA: interne Exception - Passsthrough an den nativen Router")
            return healthy_deployments

    async def _route(self, healthy: list, kwargs: dict) -> list:
        by_id: dict[str, dict] = {}
        for deployment in healthy:
            dep_id = _dep_id_from_deployment(deployment)
            if dep_id in (HP_ID, ADA_ID):
                by_id[dep_id] = deployment
        if len(by_id) < 2:
            if not self._passthrough_warned:
                self._passthrough_warned = True
                log.warning("qwen4-auto HA: erwartete Deployments %s/%s nicht in der Healthy-Liste - Passsthrough", HP_ID, ADA_ID)
            return healthy

        session_id = _session_id_from_kwargs(kwargs)
        if session_id is None:
            # R03: ohne echte Session-ID kein Pinning, nur HP-First-Wahl.
            target = await self._pick_fresh(by_id)
            if target is None:
                raise _both_down_error("keine Engine erreichbar (anonyme Anfrage)")
            return [by_id[target]]

        user_key = _user_key_from_kwargs(kwargs)
        pin_key = _pin_key(session_id, user_key)
        return await self._decide(by_id, pin_key)

    async def _pick_fresh(self, by_id: dict[str, dict]) -> str | None:
        """Neue Sessions: atomare 6er-Runde (4 HP / 2 Ada), Slots beachten.

        Bestehende Sessions werden in _decide() nie wegen Last verschoben. Nur
        neue Claims nutzen die Runde; wenn das gewuenschte Deployment voll ist,
        pruefen wir das andere, das noch einen freien Slot hat.
        """
        round_value = await STATE.incr(NEW_ROUND_KEY)
        preferred = FRESH_ROUND[(round_value - 1) % len(FRESH_ROUND)]
        alternate = ADA_ID if preferred == HP_ID else HP_ID

        async def usable(dep_id: str, fallback: bool = False) -> bool:
            if dep_id not in by_id:
                return False
            if not await HEALTH.is_available(dep_id):
                return False
            snap = await LOAD.snapshot(dep_id)
            if not snap.get("known"):
                # Ohne Live-Metrik konservativ nur HP-First-Reserve verwenden;
                # Ada wird nur mit bekannter freier Kapazitaet gewaehtt.
                if dep_id == ADA_ID:
                    return fallback
                return True
            capacity = int(snap["capacity"])
            active = int(snap["active"])
            queued = int(snap["queued"])
            return capacity - active - queued > 0

        if await usable(preferred):
            return preferred
        if await usable(alternate, fallback=True):
            return alternate
        return None

    async def _decide(self, by_id: dict[str, dict], pin_key: str) -> list:
        ttl = _pin_ttl_s()
        for attempt in range(2):
            raw = await STATE.get(pin_key)
            pin = _decode_pin(raw)
            if pin is not None:
                # Jeder aktive Turn verlaengert den TTL (R16).
                await STATE.expire(pin_key, ttl)
                target_id = str(pin.get("model_id"))
                if target_id in by_id and await HEALTH.is_available(target_id):
                    return [by_id[target_id]]
                # Gepinntes Ziel jetzt nicht nutzbar (bestaetigt down oder
                # administrativ offline): auf das Ersatz-Deployment umbinden.
                # Erst `pending`; der erfolgreiche Ersatzrequest commitment den
                # Pin im Success-Event (kein failed Ersatzrequest => keine
                # falschliche dauerhafte Umbindung).
                candidate_id = ADA_ID if target_id == HP_ID else HP_ID
                if candidate_id in by_id and await HEALTH.is_available(candidate_id):
                    await STATE.set(pin_key, _pin_json(candidate_id, "pending"), ttl_s=ttl)
                    return [by_id[candidate_id]]
                # Weder Ziel noch Ersatz nutzbar -> klare 503. Kein Cloud-/Speedy-
                # Fallback: qwen4-auto hat keinen fallbacks-Eintrag und der
                # Schluessel traegt disable_fallbacks=true.
                raise _both_down_error(
                    f"gepinntes Ziel {target_id} und Ersatz {candidate_id} beide nicht erreichbar"
                )

            # Kein Pin: HP-First waehlen und atomic claiming (R13).
            target = await self._pick_fresh(by_id)
            if target is None:
                raise _both_down_error("keine Engine erreichbar")
            claimed = await STATE.set(pin_key, _pin_json(target, "pending"), ttl_s=ttl, nx=True)
            if claimed:
                return [by_id[target]]
            # Wettlauf verloren: zweiten Durchlauf laeuft ueber den Pin-Path
            # (Winner-Logik), damit parallele Erstrequests einen Pin teilen.
            if attempt == 0:
                continue
            return [by_id[target]]

        # Theoretisch unerreichbar: letzte Verteidigungslinie.
        target = await self._pick_fresh(by_id)
        if target is None:
            raise _both_down_error("keine Engine erreichbar")
        return [by_id[target]]

    # -- Health-/Pin-Pflege aus den Event-Hooks ------------------------------

    async def async_log_success_event(self, kwargs: dict, response_obj: Any, start_time: Any, end_time: Any) -> None:
        try:
            # Gruppensignal: Die Deployment-ID (HP_ID/ADA_ID) identifiziert
            # qwen4-auto eindeutig. `_group_from_kwargs` liefert im Event-Kontext
            # das Deployment-Modell (z.B. 'mock-hp'), nicht die Gruppe - dort
            # unbrauchbar. `_dep_id_from_event` dagegen liefert die ID korrekt.
            dep_id = _dep_id_from_event(kwargs, response_obj)
            if dep_id is None:
                return  # Nicht unser Deployment -> Passsthrough (fremde Gruppe).
            await HEALTH.note_success(dep_id)
            session_id = _session_id_from_kwargs(kwargs)
            user_key = _user_key_from_kwargs(kwargs)
            _debug(
                "success-Event: dep_id=%r session_id=%r user_key=%r metadata_buckets=%d",
                dep_id, session_id, user_key, len(_metadata_buckets(kwargs)),
            )
            if session_id is None:
                return
            pin_key = _pin_key(session_id, user_key)
            pin = _decode_pin(await STATE.get(pin_key))
            if pin is not None and pin.get("model_id") == dep_id and pin.get("state") == "pending":
                await STATE.set(pin_key, _pin_json(dep_id, "committed"), ttl_s=_pin_ttl_s())
        except Exception:  # noqa: BLE001
            log.debug("qwen4-auto HA: success-Event konnte nicht verarbeitet werden", exc_info=True)

    async def async_log_failure_event(self, kwargs: dict, response_obj: Any, start_time: Any, end_time: Any) -> None:
        try:
            exc = _exception_from_event(kwargs, response_obj)
            # Gruppensignal: wie im Success-Handler - die Deployment-ID ist das
            # verlaessliche Signal. `_group_from_kwargs` liefert im Event-Kontext
            # das Deployment-Modell (z.B. 'mock-hp'), nicht die Gruppe, was einen
            # fruehen Abbruch (group != GROUP) und damit ein Unterlassen der
            # Health-Pflege causing waere. `failed_deployment_id` der Exception
            # ist prioraer, `_dep_id_from_event` der Fallback.
            dep_id = getattr(exc, "failed_deployment_id", None)
            dep_id = str(dep_id) if dep_id else _dep_id_from_event(kwargs, response_obj)
            _debug(
                "failure-Event: dep_id=%r exc=%s is_conn_failure=%s model=%r",
                dep_id, type(exc).__name__ if exc else None,
                _is_connection_failure(exc) if exc else None, kwargs.get("model"),
            )
            if dep_id not in (HP_ID, ADA_ID):
                return  # Nicht unser Deployment -> Passsthrough (fremde Gruppe).
            if exc is None or not _is_connection_failure(exc):
                # R09-R11: 429/400/401/403/Kontext/Tool/Timeout/Client-Abbruch
                # aendern den Health-State nicht - Backpressure bleibt auf der
                # gleichen GPU.
                return
            await HEALTH.note_connection_failure(dep_id)
            _debug("failure-Event: connection-failure fuer %s vermerkt", dep_id)
        except Exception:  # noqa: BLE001
            log.debug("qwen4-auto HA: failure-Event konnte nicht verarbeitet werden", exc_info=True)


# LiteLLM laeuft als Instanz (keine Klassenobjekte in `litellm_settings.callbacks`).
proxy_handler_instance = Qwen4AutoHA()

# Beim Import in die LiteLLM-async-Event-Listen eintragen, damit
# async_log_success_event / async_log_failure_event (Health-/Pin-Pflege)
# tatsaechlich dispatched werden. Idempotent; die zusaetzliche registration in
# async_filter_deployments ist das Sicherheitsnetz fuer Sonderfaelle.
_register_for_event_dispatch(proxy_handler_instance)


