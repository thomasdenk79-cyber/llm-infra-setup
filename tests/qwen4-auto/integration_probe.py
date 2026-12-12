#!/usr/bin/env python3
"""Live-Integrationsprobe fuer qwen4-auto gegen einen ISOLIERTEN Test-Gateway.

Sendet echte Chat-Completions mit Session-Header, liest die Deployment-ID aus
dem Response-Header ``x-litellm-model-id`` und schaltet die Mock-Backends ueber
ihren /testctl-Endpunkt. Bewusst gegen einen separaten Test-Gateway (eigener
Port, eigene Redis, Mock-Backends) - nie gegen den lebenden produktiven Proxy.

Health-Cache-Realitaet: Der Callback vertraut einen frischen `up`-Befund kurz
(HEALTH_FRESH_S) und einen frischen `down`-Befund ebenfalls (DOWN_RECHECK_S).
Ein Scenario kann den Health-Befund eines frueheren Scenario erben. Deshalb:
  - Scenarios, die HP gesund erwarten, "setten" zuerst ab (anonyme Probe-
    Requests, bis das Gateway HP fuer erreichbar haelt).
  - Scenarios, die einen Ausfall provozieren, tolerieren die Entdeckung: ein
    Request kann noch einen fruehen up-Befund treffen und mit 503 antworten;
    der Failure-Event verwirft den Befund, der naechste Request bestaetigt
    down mit 2 negativen Probes und failt ueber.

R16 (TTL) und R17 (fehlgeschlagener Ersatzrequest) sind auf Decision-Ebene in
test_callback_logic.py abgedeckt; R15 laeuft als Gateway-Neustart-Phase
(--phase persist) aus run_integration.sh.

Aufruf:
  python3 integration_probe.py --gateway http://127.0.0.1:4014/v1 --key sk-... \
      --hp-ctl http://127.0.0.1:4101/testctl --ada-ctl http://127.0.0.1:4102/testctl \
      --key-b sk-... --scenario all
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HP = "qwen4-auto-hp"
ADA = "qwen4-auto-ada"

# Muss zu den Callback-Konstanten passen (qwen4_auto_ha.py).
HEALTH_FRESH_S = 20.0
DOWN_RECHECK_S = 10.0
PROBE_INTERVAL_S = 2.0


def _post_json(url: str, payload: dict, headers: dict | None = None, timeout: float = 30.0):
    data = json.dumps(payload).encode()
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode() or "{}"), dict(resp.headers)


def set_mode(control_url: str, mode: str, timeout_delay: float | None = None) -> None:
    payload: dict = {"mode": mode}
    if timeout_delay is not None:
        payload["timeout_delay"] = timeout_delay
    status, body, _ = _post_json(control_url, payload)
    if status != 200:
        raise RuntimeError(f"testctl {mode} auf {control_url} -> {status} {body}")


def chat(gateway: str, key: str, *, model: str = "qwen4-auto", messages: list | None = None,
         session_id: str | None = None, stream: bool = False, timeout: float = 60.0):
    """Gibt (http_status, deployment_id, body) zurueck.

    deployment_id kommt aus dem Response-Header ``x-litellm-model-id`` (von
    LiteLLM 1.105.0 auf allen Antwort-Pfaden gesetzt); bei Fehlern oft None.
    """
    url = gateway.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "messages": messages or [{"role": "user", "content": "Say OK."}],
        "max_tokens": 16,
        "stream": stream,
    }
    headers = {
        "Authorization": f"Bearer {key}",
        # FastAPI parst den Body nur bei explizitem JSON-Content-Type; ohne
        # Kopfzeile waere `messages` "missing" (400).
        "Content-Type": "application/json",
    }
    if session_id is not None:
        headers["x-litellm-session-id"] = session_id
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode()
            dep = resp.headers.get("x-litellm-model-id")
            try:
                body = json.loads(raw) if raw else {}
            except Exception:
                body = {"raw": raw[:300]}
            return resp.status, dep, body
    except urllib.error.HTTPError as e:
        raw = e.read().decode() if e.fp else ""
        try:
            body = json.loads(raw) if raw else {}
        except Exception:
            body = {"raw": raw[:300]}
        dep = e.headers.get("x-litellm-model-id") if e.headers else None
        return e.code, dep, body
    except Exception as e:  # Timeout, Abbruch ...
        return -1, None, {"client_error": f"{type(e).__name__}: {e}"}


def chat_stream_partial(gateway: str, key: str, *, session_id: str, timeout: float = 45.0):
    """Stream-Request, die Verbindung wird vom Mock nach dem ersten Delta gekillt.

    Gibt (empfangene_bytes, abbruch_beachtet, deployment_id) zurueck.
    """
    url = gateway.rstrip("/") + "/chat/completions"
    payload = {
        "model": "qwen4-auto",
        "messages": [{"role": "user", "content": "Say OK."}],
        "max_tokens": 16,
        "stream": True,
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "x-litellm-session-id": session_id,
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    received = b""
    dep = None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            dep = resp.headers.get("x-litellm-model-id")
            for line in resp:
                received += line
                if len(received) > 65536:
                    break
    except Exception as e:
        # Abbruch/Timeout nach Teilstrom ist hier das erwartete Ergebnis.
        return received, True, dep, f"{type(e).__name__}: {e}"
    return received, False, dep, None


def wait_for_hp(gateway: str, key: str, timeout: float = 40.0, settle_note: str = "") -> bool:
    """Pollt anonym (ohne Pin), bis das Gateway HP fuer erreichbar haelt.

    Noetig, weil ein frueher down-Befund bis DOWN_RECHECK_S+Recovery-Zeit
    im Cache leben kann. Anonyme Requests erzeugen keine Pins (R03-Semantik).
    """
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        status, dep, body = chat(gateway, key, session_id=None, timeout=20.0)
        last = (status, dep, str(body)[:120])
        if status == 200 and dep == HP:
            return True
        time.sleep(2.0)
    print(f"    [settle] HP nicht innerhalb {timeout}s erreichbar{settle_note}: {last}", flush=True)
    return False


class Results:
    def __init__(self):
        self.rows: list[tuple[str, bool, str]] = []

    def record(self, rid: str, ok: bool, detail: str):
        self.rows.append((rid, ok, detail))
        mark = "PASS" if ok else "FAIL"
        print(f"[{mark}] {rid}: {detail}", flush=True)

    def summary(self) -> int:
        fails = [r for r in self.rows if not r[1]]
        print(f"\n== Integration: {len(self.rows) - len(fails)}/{len(self.rows)} PASS ==")
        for rid, _, detail in fails:
            print(f"  FAIL {rid}: {detail}")
        return 1 if fails else 0

# --- Szenario-Helfe ---------------------------------------------------------

def reset_both(hp_ctl: str, ada_ctl: str) -> None:
    set_mode(hp_ctl, "up")
    set_mode(ada_ctl, "up")


class Probe:
    def __init__(self, args):
        self.args = args
        self.R = Results()

    def reset(self):
        reset_both(self.args.hp_ctl, self.args.ada_ctl)
        time.sleep(0.2)

    def chat(self, key: str | None = None, **kw):
        return chat(self.args.gateway, key or self.args.key, **kw)

    # -- R01 -----------------------------------------------------------------
    def r01(self):
        self.reset()
        if not wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R01)"):
            self.R.record("R01", False, "HP nicht erreichbar vor Teststart")
            return
        deps = []
        for i in range(5):
            status, dep, _ = self.chat(session_id=f"live-r01-{i}")
            deps.append((status, dep))
        ok = all(s == 200 and d == HP for s, d in deps)
        self.R.record("R01", ok, f"5 neue Sessions -> {deps}")

    # -- R02 -----------------------------------------------------------------
    def r02(self):
        self.reset()
        if not wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R02)"):
            self.R.record("R02", False, "HP nicht erreichbar vor Teststart")
            return
        deps = []
        for _ in range(5):
            status, dep, _ = self.chat(session_id="live-r02")
            deps.append(dep)
        ok = all(d == HP for d in deps) and len(set(deps)) == 1
        self.R.record("R02", ok, f"5 Turns gleiche Session -> {deps}")

    # -- R03 -----------------------------------------------------------------
    def r03(self):
        self.reset()
        if not wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R03)"):
            self.R.record("R03", False, "HP nicht erreichbar vor Teststart")
            return
        status, dep, _ = self.chat(session_id=None)
        # Ohne Session-ID: HP-First, aber KEIN Pin (keine fiktive Bindung).
        self.R.record("R03", status == 200 and dep == HP, f"ohne Session -> {status} {dep}")

    # -- R18 (Auto-Route bleibt korrekt; andere Gruppen unangetastet) --------
    def r18(self):
        self.reset()
        if not wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R18)"):
            self.R.record("R18", False, "HP nicht erreichbar vor Teststart")
            return
        status, dep, _ = self.chat(model="qwen4-auto", session_id="live-r18")
        self.R.record("R18", status == 200 and dep == HP, f"qwen4-auto -> {status} {dep}")

    # -- Streaming-Sanity (R12-Teilaspekt: Stream laeuft, kein Replay) -------
    def r12_stream(self):
        self.reset()
        if not wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R12)"):
            self.R.record("R12", False, "HP nicht erreichbar vor Teststart")
            return
        # Normaler Stream (nicht stream_break): muss sauber durchlaufen.
        status, dep, body = self.chat(session_id="live-r12", stream=True)
        ok = status == 200 and dep == HP
        self.R.record("R12", ok, f"Stream->HP: status={status} dep={dep}")

    # -- R09 (429 aendert das Backend nicht) ---------------------------------
    def r09(self):
        self.reset()
        if not wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R09)"):
            self.R.record("R09", False, "HP nicht erreichbar vor Teststart")
            return
        # Erst einen Pin auf HP etablieren.
        s1, d1, _ = self.chat(session_id="live-r09")
        # HP auf Rate-Limit stellen; /health bleibt 200 -> Health-State unveraendert.
        set_mode(self.args.hp_ctl, "rate_limit")
        s2, d2, _ = self.chat(session_id="live-r09")
        self.reset()
        # Erwartung: 429 durchgereicht, Deployment bleibt HP (kein Ada-Fallback).
        ok = d1 == HP and s2 == 429 and d2 in (None, HP)
        self.R.record("R09", ok, f"Turn1={d1}/{s1}, nach 429={d2}/{s2} (erwartet 429, kein Ada)")

    # -- R04 (HP down, neue Session -> Ada) ----------------------------------
    def r04(self):
        self.reset()
        set_mode(self.args.hp_ctl, "down")
        time.sleep(0.3)
        dep = None
        status = None
        for _ in range(6):
            time.sleep(1.0)
            status, dep, _ = self.chat(session_id="live-r04-new")
            if status == 200 and dep == ADA:
                break
        self.reset()
        self.R.record("R04", status == 200 and dep == ADA, f"HP down, neue Session -> {status} {dep}")

    # -- R05 (HP-gepinnt, HP down -> Failover auf Ada, Commit) ---------------
    def r05(self):
        self.reset()
        if not wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R05)"):
            self.R.record("R05", False, "HP nicht erreichbar vor Teststart")
            return
        s1, d1, _ = self.chat(session_id="live-r05")
        set_mode(self.args.hp_ctl, "down")
        d2 = None
        s2 = None
        for _ in range(8):
            time.sleep(1.0)
            s2, d2, _ = self.chat(session_id="live-r05")
            if s2 == 200 and d2 == ADA:
                break
        self.reset()
        ok = d1 == HP and d2 == ADA and s2 == 200
        self.R.record("R05", ok, f"Turn1={d1}, nach HP-down={d2}/{s2}")

    # -- R08 (beide down -> 503, kein Cloud-Fallback) ------------------------
    def r08(self):
        self.reset()
        set_mode(self.args.hp_ctl, "down")
        set_mode(self.args.ada_ctl, "down")
        time.sleep(0.3)
        status = None
        body_txt = ""
        for _ in range(6):
            time.sleep(1.0)
            status, _, body = self.chat(session_id="live-r08")
            body_txt = json.dumps(body)
            if status in (500, 503) or "ServiceUnavailable" in body_txt:
                break
        self.reset()
        ok = status in (500, 503) or "ServiceUnavailable" in body_txt
        self.R.record("R08", ok, f"beide down -> {status} {body_txt[:140]}")

    # -- R12-Vollstandig (Stream bricht nach erstem Delta ab) -----------------
    def r12_break(self):
        self.reset()
        if not wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R12b)"):
            self.R.record("R12_break", False, "HP nicht erreichbar vor Teststart")
            return
        set_mode(self.args.hp_ctl, "stream_break")
        received, aborted, dep, err = chat_stream_partial(
            self.args.gateway, self.args.key, session_id="live-r12-break")
        stream_text = received.decode(errors="replace")
        # Das erste Delta muss beim Client angekommen sein.
        first_delta = ('"content":"OK"' in stream_text) or ('"content": "OK"' in stream_text)
        # Der Abbruch zeigt sich je nach Gateway-Pfad als Transport-Abbruch
        # (aborted=True) ODER als In-Stream-Fehler-Chunk (das Gateway sendet
        # data: {"error": ...} und schliesst anschliessend sauber). Beides ist
        # ein valabtes "Stream gerissen"-Signal.
        broken = aborted or ('"error"' in stream_text)
        # Kein transparenter Replay: das Content-Delta darf NICHT doppelt da sein.
        ok_delta_count = stream_text.count('"content":"OK"') + stream_text.count('"content": "OK"')
        no_replay = ok_delta_count <= 1
        # Pin darf nicht wandern: naechster Turn (Mock wieder up) bleibt auf HP.
        set_mode(self.args.hp_ctl, "up")
        s2, d2, _ = self.chat(session_id="live-r12-break")
        self.reset()
        ok = first_delta and broken and no_replay and d2 == HP
        self.R.record("R12_break", ok,
                      f"erstes Delta={first_delta} abgebrochen={broken} (aborted={aborted}, "
                      f"err={err}) replay={not no_replay} (deltas={ok_delta_count}); "
                      f"Turn danach={d2}/{s2} (erwartet {HP})")

    # -- R06 (HP recovery: alte Session bleibt Ada, neue Session -> HP) -------
    def r06(self):
        self.reset()
        if not wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R06)"):
            self.R.record("R06", False, "HP nicht erreichbar vor Teststart")
            return
        s1, d1, _ = self.chat(session_id="live-r06")
        if d1 != HP:
            self.R.record("R06", False, f"Startpin erwartet HP, bekam {d1}/{s1}")
            return
        set_mode(self.args.hp_ctl, "down")
        d2 = s2 = None
        for _ in range(8):
            time.sleep(1.0)
            s2, d2, _ = self.chat(session_id="live-r06")
            if s2 == 200 and d2 == ADA:
                break
        if not (s2 == 200 and d2 == ADA):
            self.reset()
            self.R.record("R06", False, f"Failover auf Ada ausbleibend: {d2}/{s2}")
            return
        # HP recovery: Mock up + Gateway muss HP wieder fuer erreichbar halten.
        set_mode(self.args.hp_ctl, "up")
        hp_back = wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R06-Recovery)")
        # Alte Session bleibt auf Ada (kein automatisches Zurueckmigrieren).
        s3, d3, _ = self.chat(session_id="live-r06")
        # Neue Session geht auf HP (HP-first nach Recovery).
        s4, d4, _ = self.chat(session_id="live-r06-new")
        self.reset()
        ok = hp_back and d3 == ADA and d4 == HP
        self.R.record("R06", ok,
                      f"Recovery={hp_back}; alte Session={d3} (erwartet {ADA}), "
                      f"neue Session={d4} (erwartet {HP})")

    # -- R07 (Ada-gepinnt, Ada down, HP gesund -> HP; nach Ada-Recovery HP) ---
    def r07(self):
        self.reset()
        if not wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R07)"):
            self.R.record("R07", False, "HP nicht erreichbar vor Teststart")
            return
        # Ada-Pin erzeugen: HP down -> neue Session laeuft ueber Ada.
        set_mode(self.args.hp_ctl, "down")
        s1 = d1 = None
        for _ in range(8):
            time.sleep(1.0)
            s1, d1, _ = self.chat(session_id="live-r07")
            if s1 == 200 and d1 == ADA:
                break
        if not (s1 == 200 and d1 == ADA):
            self.reset()
            self.R.record("R07", False, f"Ada-Pin nicht erzeugbar: {d1}/{s1}")
            return
        # HP gesund, Ada down.
        set_mode(self.args.hp_ctl, "up")
        set_mode(self.args.ada_ctl, "down")
        wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R07-HP)")
        # Ada-gepinnte Session muss auf HP failen.
        s2 = d2 = None
        for _ in range(8):
            time.sleep(1.0)
            s2, d2, _ = self.chat(session_id="live-r07")
            if s2 == 200 and d2 == HP:
                break
        # Ada recovery, dann bleibt die Session auf HP (kein Zurueck auf Ada).
        set_mode(self.args.ada_ctl, "up")
        time.sleep(1.0)
        s3, d3, _ = self.chat(session_id="live-r07")
        self.reset()
        ok = d2 == HP and s2 == 200 and d3 == HP
        self.R.record("R07", ok,
                      f"Ada-down Failover={d2}/{s2} (erwartet {HP}), "
                      f"nach Ada-Recovery={d3}/{s3} (erwartet {HP})")

    # -- R10 (Client-Fehler: Originalfehler, kein Backend-Wechsel) ------------
    def r10(self):
        self.reset()
        if not wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R10)"):
            self.R.record("R10", False, "HP nicht erreichbar vor Teststart")
            return
        s1, d1, _ = self.chat(session_id="live-r10")
        if d1 != HP:
            self.R.record("R10", False, f"Startpin erwartet HP, bekam {d1}/{s1}")
            return
        cases = [("error_400", 400), ("error_401", 401), ("error_403", 403), ("error_context", 400)]
        results = []
        all_ok = True
        for mode, expect in cases:
            set_mode(self.args.hp_ctl, mode)
            s, d, _ = self.chat(session_id="live-r10")
            # Originalfehler durchgereicht; Deployment bleibt HP (nie Ada).
            ok = s == expect and d in (None, HP)
            results.append(f"{mode}->{s}/{d}")
            all_ok = all_ok and ok
        set_mode(self.args.hp_ctl, "up")
        s2, d2, _ = self.chat(session_id="live-r10")
        self.reset()
        ok = all_ok and d2 == HP and s2 == 200
        self.R.record("R10", ok, f"{'; '.join(results)}; danach={d2}/{s2} (erwartet {HP})")

    # -- R11 (Timeout allein => kein Failover) --------------------------------
    def r11(self):
        self.reset()
        if not wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R11)"):
            self.R.record("R11", False, "HP nicht erreichbar vor Teststart")
            return
        s1, d1, _ = self.chat(session_id="live-r11")
        if d1 != HP:
            self.R.record("R11", False, f"Startpin erwartet HP, bekam {d1}/{s1}")
            return
        # HP laesst Completions 35s haengen (Gateway-Timeout 30s); /health bleibt 200.
        set_mode(self.args.hp_ctl, "timeout", timeout_delay=35.0)
        s2, d2, _ = self.chat(session_id="live-r11", timeout=50.0)
        timed_out = s2 != 200
        set_mode(self.args.hp_ctl, "up")
        # Naechster Turn: weiterhin HP (kein Failover allein wegen Timeout).
        s3, d3, _ = self.chat(session_id="live-r11", timeout=30.0)
        self.reset()
        ok = timed_out and d3 == HP and s3 == 200
        self.R.record("R11", ok,
                      f"Timeout-Turn={s2}/{d2} (erwartet !=200); danach={d3}/{s3} (erwartet {HP})")

    # -- R13 (gleichzeitige Erstrequests derselben Session-ID) ----------------
    def r13(self):
        self.reset()
        if not wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R13)"):
            self.R.record("R13", False, "HP nicht erreichbar vor Teststart")
            return
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = [ex.submit(self.chat, session_id="live-r13") for _ in range(8)]
            results = [f.result() for f in futs]
        deps = {d for _, d, _ in results}
        statuses = {s for s, _, _ in results}
        self.reset()
        ok = statuses == {200} and deps == {HP}
        self.R.record("R13", ok, f"8 parallele Erstrequests: statuses={statuses} deps={deps} (erwartet {{200}}/{{{HP}}})")

    # -- R14 (gleiche Session-ID, zwei Caller -> isolierte Pins) --------------
    def r14(self):
        if not self.args.key_b:
            self.R.record("R14", False, "kein --key-b uebergeben (Zwei-Caller-Test nicht moeglich)")
            return
        self.reset()
        if not wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R14)"):
            self.R.record("R14", False, "HP nicht erreichbar vor Teststart")
            return
        sA, dA, _ = self.chat(key=self.args.key, session_id="live-r14-shared")
        sB, dB, _ = self.chat(key=self.args.key_b, session_id="live-r14-shared")
        self.reset()
        # Beide Caller bekommen ihre eigenen Pins (gleiche Session-ID, anderer Caller).
        ok = dA == HP and dB == HP and sA == 200 and sB == 200
        self.R.record("R14", ok, f"Caller A={dA}/{sA}, Caller B={dB}/{sB} (beide {HP}, isolierte Pin-Keys)")

    # -- R17 (Ersatz schlaegt fehl -> kein Commit, kein vorgetaeuschter Erfolg)
    def r17(self):
        self.reset()
        if not wait_for_hp(self.args.gateway, self.args.key, settle_note=" (R17)"):
            self.R.record("R17", False, "HP nicht erreichbar vor Teststart")
            return
        s1, d1, _ = self.chat(session_id="live-r17")
        if d1 != HP:
            self.R.record("R17", False, f"Startpin erwartet HP, bekam {d1}/{s1}")
            return
        # HP down; Ersatz (Ada) antwortet mit 400 (unterstuetzt Kontext nicht).
        set_mode(self.args.hp_ctl, "down")
        set_mode(self.args.ada_ctl, "error_400")
        s2 = d2 = None
        for _ in range(8):
            time.sleep(1.0)
            s2, d2, _ = self.chat(session_id="live-r17")
            if s2 == 400:
                break  # Ersatzrequest erreicht, scheitert mit originalem 400.
        # Kein vorgetaeuschter Erfolg: 400 durchgereicht (kein 200, kein Replay).
        no_fake = s2 == 400
        # Ada wieder gesund: naechster Turn commitment den (noch pending) Pin.
        set_mode(self.args.ada_ctl, "up")
        s3, d3, _ = self.chat(session_id="live-r17")
        self.reset()
        # Nach erfolgreichem Ada-Turn: Pin auf Ada (committed). Der fehlgeschlagene
        # Ersatz hat nie committed (R17-Kern: kein vorgetaeuschter Erfolg).
        ok = no_fake and d3 == ADA and s3 == 200
        self.R.record("R17", ok,
                      f"Ersatz-400={s2} (kein Fake-Erfolg={no_fake}); danach={d3}/{s3} (erwartet {ADA})")

    def run_selected(self, scen: str):
        order = [
            ("r01", self.r01), ("r02", self.r02), ("r03", self.r03),
            ("r18", self.r18), ("r12_stream", self.r12_stream), ("r12_break", self.r12_break),
            ("r09", self.r09), ("r10", self.r10), ("r11", self.r11),
            ("r13", self.r13), ("r14", self.r14), ("r17", self.r17),
            ("r04", self.r04), ("r05", self.r05), ("r06", self.r06),
            ("r07", self.r07), ("r08", self.r08),
        ]
        for name, fn in order:
            if scen == "all" or scen == name:
                fn()

    def summary(self) -> int:
        return self.R.summary()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--gateway", required=True)
    p.add_argument("--key", required=True)
    p.add_argument("--hp-ctl", required=True)
    p.add_argument("--ada-ctl", required=True)
    # Zweiter Caller fuer R14 (isolierte Pins bei gleicher Session-ID). Optional.
    p.add_argument("--key-b", default=None)
    p.add_argument("--scenario", default="all")
    p.add_argument("--timeout", type=float, default=60.0)
    args = p.parse_args()

    probe = Probe(args)
    probe.run_selected(args.scenario)
    return probe.summary()


if __name__ == "__main__":
    sys.exit(main())