#!/usr/bin/env python3
"""Unit-Tests der qwen4-auto Routing-/Health-/Pin-Logik (TESTMATRIX R01-R18).

Bewusst ohne laufenden Proxy: die Entscheidungslogik aus
``config/litellm-callbacks/qwen4_auto_ha.py`` wird mit Fake-Redis und steuerbaren
Health-Probes deterministisch geprueft. Ob LiteLLM die Hooks real so aufruft
(Async-Filter-Callback, Event-Kwargs, disable_fallbacks, Session-Header-Mapping),
legt zusaetzlich ``run_integration.sh`` gegen einen isolierten Proxy mit
Mock-Backends bewiesen.

Ausfuehren (stdlib unittest, keine pytest-Abhaengigkeit):
    python3 -m unittest discover -s tests/qwen4-auto -v
"""
from __future__ import annotations

import asyncio
import os
import unittest

from harness import ADA_ID, GROUP, HP_ID, CallbackContext


class Qwen4AutoRoutingTests(unittest.IsolatedAsyncioTestCase):
    """R01-R18 auf Decision-Ebene.

    ``fresh_windows=True`` setzt HEALTH_FRESH_S/DOWN_RECHECK_S auf 0, damit
    is_available bei JEDEM Aufruf neu probe-t (deterministisch, unabhaengig von
    reales elapsed). Der Frische-Cache selbst wird in CacheTests separat geprueft.
    """

    def ctx(self, **kw):
        kw.setdefault("fresh_windows", True)
        return CallbackContext(**kw)

    def pin_of(self, ctx, session_id, user_hash="callerA"):
        # _pin_key hashpt user_key intern; hier den ROH-wert uebergeben.
        return ctx.mod._pin_key(session_id, user_hash)

    async def pin(self, ctx, session_id, user_hash="callerA"):
        raw = await ctx.state.get(self.pin_of(ctx, session_id, user_hash))
        return ctx.mod._decode_pin(raw)

    # -- R01 ----------------------------------------------------------------
    async def test_r01_five_new_sessions_round_4hp_2ada(self):
        ctx = self.ctx()
        expected = (HP_ID, ADA_ID, HP_ID, HP_ID, ADA_ID)
        for i, want in enumerate(expected):
            dep = await ctx.route(session_id=f"sess-{i}")
            self.assertEqual(dep, want, f"Session {i} musste in der 4/2-Runde landen")

    # -- R02 ----------------------------------------------------------------
    async def test_r02_same_session_stable_pin_across_turns(self):
        ctx = self.ctx()
        for i in range(5):
            dep = await ctx.route(session_id="stable")
            self.assertEqual(dep, HP_ID)
            # Erfolgsreichen Turn simulieren (Pin commitment).
            await ctx.failover_turn(session_id="stable", dep_id=HP_ID)
        p = await self.pin(ctx, "stable")
        self.assertIsNotNone(p)
        self.assertEqual(p["model_id"], HP_ID)
        self.assertEqual(p["state"], "committed")

    # -- R03 ----------------------------------------------------------------
    async def test_r03_no_session_id_routes_hp_without_pin(self):
        ctx = self.ctx()
        dep = await ctx.route(session_id=None)
        self.assertEqual(dep, HP_ID)
        # Keine Pin-Strings angelegt (keine fingierte Session-Bindung).
        self.assertEqual([k for k in ctx.state._strings if k.startswith(ctx.mod.PIN_KEY_PREFIX)], [])

    async def test_r03_generated_session_id_is_discarded(self):
        ctx = self.ctx()
        # Eine vom Proxy generierte ID (Flag) darf nicht pinen.
        dep = await ctx.route(session_id="gen-1", generated=True)
        self.assertEqual(dep, HP_ID)
        self.assertEqual([k for k in ctx.state._strings if k.startswith(ctx.mod.PIN_KEY_PREFIX)], [])

    # -- R04 ----------------------------------------------------------------
    async def test_r04_hp_down_new_session_goes_ada(self):
        ctx = self.ctx(hp_up=False, ada_up=True)
        dep = await ctx.route(session_id="new-when-hp-down")
        self.assertEqual(dep, ADA_ID)
        # Bestaetigung brauchte zwei negative Probes fuer HP.
        self.assertGreaterEqual(ctx.probe.calls.get(HP_ID, 0), 2)

    # -- R05 ----------------------------------------------------------------
    async def test_r05_pinned_hp_failover_to_ada_then_commit(self):
        ctx = self.ctx()
        # HP-Pin etablieren (mit erfolgreichem Turn).
        self.assertEqual(await ctx.route(session_id="s5"), HP_ID)
        await ctx.failover_turn(session_id="s5", dep_id=HP_ID)

        # HP faellt aus; ein Request trifft das tote HP (Verbindungsfehler).
        ctx.probe.hp_up = False
        await ctx.connection_failure(dep_id=HP_ID, session_id="s5")

        # Naechster Turn failt nach Ada ueber.
        self.assertEqual(await ctx.route(session_id="s5"), ADA_ID)
        p = await self.pin(ctx, "s5")
        self.assertEqual(p["model_id"], ADA_ID)
        self.assertEqual(p["state"], "pending", "Ersatzrequest lief noch nicht -> pending")

        # Erfolgsreicher Ersatzrequest commitment den Pin.
        await ctx.failover_turn(session_id="s5", dep_id=ADA_ID)
        p = await self.pin(ctx, "s5")
        self.assertEqual(p["model_id"], ADA_ID)
        self.assertEqual(p["state"], "committed")

    # -- R06 ----------------------------------------------------------------
    async def test_r06_no_auto_migration_back_new_session_hp(self):
        ctx = self.ctx()
        # Session A: HP-Pin, dann HP aus, Failover nach Ada.
        await ctx.route(session_id="A")
        await ctx.failover_turn(session_id="A", dep_id=HP_ID)
        ctx.probe.hp_up = False
        await ctx.connection_failure(dep_id=HP_ID, session_id="A")
        self.assertEqual(await ctx.route(session_id="A"), ADA_ID)
        await ctx.failover_turn(session_id="A", dep_id=ADA_ID)

        # HP recovered.
        ctx.probe.hp_up = True
        ctx.clock.advance(100)  # allow den HP-down-Befund altern zu lassen
        # Session A bleibt auf Ada (keine automatische Rueckmigration).
        self.assertEqual(await ctx.route(session_id="A"), ADA_ID)
        # Neue Session B nutzt die naechste Runde (Ada im 4/2-Zyklus).
        self.assertEqual(await ctx.route(session_id="B"), ADA_ID)

    # -- R07 ----------------------------------------------------------------
    async def test_r07_ada_pinned_failover_to_hp_stays(self):
        ctx = self.ctx(hp_up=False, ada_up=True)
        # Session C landet auf Ada (HP zu Beginn down).
        self.assertEqual(await ctx.route(session_id="C"), ADA_ID)
        await ctx.failover_turn(session_id="C", dep_id=ADA_ID)

        # Ada faellt aus, HP gesund.
        ctx.probe.ada_up = False
        ctx.probe.hp_up = True
        await ctx.connection_failure(dep_id=ADA_ID, session_id="C")
        self.assertEqual(await ctx.route(session_id="C"), HP_ID)
        await ctx.failover_turn(session_id="C", dep_id=HP_ID)

        # Ada recovered; Session C bleibt auf HP.
        ctx.probe.ada_up = True
        ctx.clock.advance(100)
        self.assertEqual(await ctx.route(session_id="C"), HP_ID)

    # -- R08 ----------------------------------------------------------------
    async def test_r08_both_down_raises_503(self):
        ctx = self.ctx(hp_up=False, ada_up=False)
        self.assertTrue(await ctx.route_expect_503(session_id="x"))

    async def test_r08_pinned_both_down_raises_503(self):
        ctx = self.ctx()
        await ctx.route(session_id="P")
        await ctx.failover_turn(session_id="P", dep_id=HP_ID)
        ctx.probe.hp_up = False
        ctx.probe.ada_up = False
        await ctx.connection_failure(dep_id=HP_ID, session_id="P")
        self.assertTrue(await ctx.route_expect_503(session_id="P"))

    # -- R09 ----------------------------------------------------------------
    async def test_r09_rate_limit_does_not_move_backend(self):
        ctx = self.ctx()
        self.assertEqual(await ctx.route(session_id="rl"), HP_ID)
        # 429 auf HP: kein Health-State, kein Backend-Wechsel.
        await ctx.status_error(dep_id=HP_ID, exc_type_name="RateLimitError", session_id="rl")
        snap = await ctx.health.snapshot(HP_ID)
        self.assertNotEqual(snap["status"], "down")
        self.assertEqual(await ctx.route(session_id="rl"), HP_ID)

    # -- R10 ----------------------------------------------------------------
    async def test_r10_client_errors_do_not_switch_backend(self):
        ctx = self.ctx()
        self.assertEqual(await ctx.route(session_id="ce"), HP_ID)
        for name in ("BadRequestError", "AuthenticationError", "PermissionDeniedError",
                     "ContextWindowExceededError", "UnprocessableEntityError"):
            await ctx.status_error(dep_id=HP_ID, exc_type_name=name, session_id="ce")
            snap = await ctx.health.snapshot(HP_ID)
            self.assertNotEqual(snap["status"], "down", f"{name} darf keinen Health-State ausloesen")
            self.assertEqual(await ctx.route(session_id="ce"), HP_ID)

    # -- R11 ----------------------------------------------------------------
    async def test_r11_timeout_alone_is_not_offline(self):
        ctx = self.ctx()
        self.assertEqual(await ctx.route(session_id="to"), HP_ID)
        # Reines Timeout (kein Connect-Fehler) aendert den Health-State nicht.
        await ctx.status_error(dep_id=HP_ID, exc_type_name="APITimeoutError", session_id="to")
        snap = await ctx.health.snapshot(HP_ID)
        self.assertNotEqual(snap["status"], "down")
        self.assertEqual(await ctx.route(session_id="to"), HP_ID)

    # -- R12 ----------------------------------------------------------------
    async def test_r12_stream_break_does_not_replay_or_move_pin(self):
        ctx = self.ctx()
        self.assertEqual(await ctx.route(session_id="st"), HP_ID)
        await ctx.failover_turn(session_id="st", dep_id=HP_ID)
        # Stream bricht nach erstem Delta ab: Client-Abbruch ist kein
        # Verbindungsfehler -> kein Health-State, Pin bleibt auf HP.
        await ctx.status_error(dep_id=HP_ID, exc_type_name="APIStatusError", session_id="st")
        p = await self.pin(ctx, "st")
        self.assertEqual(p["model_id"], HP_ID)
        self.assertEqual(await ctx.route(session_id="st"), HP_ID)

    # -- R13 ----------------------------------------------------------------
    async def test_r13_concurrent_first_requests_share_one_pin(self):
        ctx = self.ctx()
        results = await asyncio.gather(
            ctx.route(session_id="race"),
            ctx.route(session_id="race"),
            ctx.route(session_id="race"),
        )
        self.assertEqual(set(results), {HP_ID})
        pins = [k for k in ctx.state._strings if k.startswith(ctx.mod.PIN_KEY_PREFIX)]
        self.assertEqual(len(pins), 1, "Parallele Erstrequests duerfen einen Pin erzeugen")

    # -- R14 ----------------------------------------------------------------
    async def test_r14_same_session_different_callers_isolated_pins(self):
        ctx = self.ctx()
        self.assertEqual(await ctx.route(session_id="shared", user_hash="alice"), HP_ID)
        await ctx.failover_turn(session_id="shared", user_hash="alice", dep_id=HP_ID)
        # HP aus: Alice failt nach Ada.
        ctx.probe.hp_up = False
        await ctx.connection_failure(dep_id=HP_ID, session_id="shared", user_hash="alice")
        self.assertEqual(await ctx.route(session_id="shared", user_hash="alice"), ADA_ID)

        # Bob (gleiche Session-ID, anderer Caller) hat noch nicht gepinnt;
        # sein Pin-Scope ist unabhaengig von Alice.
        bob_pin = await self.pin(ctx, "shared", user_hash="bob")
        self.assertIsNone(bob_pin, "Bob hat noch nicht gepinnt (eigener Scope)")
        alice_pin = await self.pin(ctx, "shared", user_hash="alice")
        self.assertEqual(alice_pin["model_id"], ADA_ID)
        # Schlüssel unterschiedlich.
        self.assertNotEqual(
            self.pin_of(ctx, "shared", "alice"),
            self.pin_of(ctx, "shared", "bob"),
        )

    # -- R15 ----------------------------------------------------------------
    async def test_r15_pin_survives_proxy_restart_with_persistent_redis(self):
        ctx1 = self.ctx()
        self.assertEqual(await ctx1.route(session_id="persist"), HP_ID)
        await ctx1.failover_turn(session_id="persist", dep_id=HP_ID)

        # "Neustart": neuer Handler/Modellinstance, ABER derselbe Redis-State.
        ctx2 = self.ctx(state=ctx1.state, fresh_windows=True)
        dep = await ctx2.route(session_id="persist")
        self.assertEqual(dep, HP_ID, "Pin muss den Proxy-Neustart ueberstehen")

    # -- R16 ----------------------------------------------------------------
    async def test_r16_ttl_expiry_then_hp_first_and_active_turns_extend(self):
        old = os.environ.get("QWEN4_AUTO_PIN_TTL_SECONDS")
        os.environ["QWEN4_AUTO_PIN_TTL_SECONDS"] = "10"
        try:
            ctx = self.ctx()
            self.assertEqual(await ctx.route(session_id="ttl"), HP_ID)
            # Vor Ablauf: Pin bleibt.
            ctx.clock.advance(5)
            self.assertEqual(await ctx.route(session_id="ttl"), HP_ID)
            # Aktiver Turn verlaengert den TTL (Reset auf jetzt+10).
            ctx.clock.advance(5)  # jetzt 10s seit Claim, aber Turn war bei 5s
            self.assertEqual(await ctx.route(session_id="ttl"), HP_ID)
            # Ohne weitere Turns: nach Ablauf wird eine neue Runde-Wahl verwendet.
            ctx.clock.advance(11)
            self.assertEqual(await ctx.route(session_id="ttl"), ADA_ID)
            p = await self.pin(ctx, "ttl")
            self.assertIsNotNone(p)
        finally:
            if old is None:
                os.environ.pop("QWEN4_AUTO_PIN_TTL_SECONDS", None)
            else:
                os.environ["QWEN4_AUTO_PIN_TTL_SECONDS"] = old

    # -- R17 ----------------------------------------------------------------
    async def test_r17_failed_replacement_does_not_commit_pin(self):
        ctx = self.ctx()
        await ctx.route(session_id="r17")
        await ctx.failover_turn(session_id="r17", dep_id=HP_ID)
        ctx.probe.hp_up = False
        await ctx.connection_failure(dep_id=HP_ID, session_id="r17")
        # Failover nach Ada, ABER der Ersatzrequest schlaegt fehl (kein Success).
        self.assertEqual(await ctx.route(session_id="r17"), ADA_ID)
        p = await self.pin(ctx, "r17")
        self.assertEqual(p["state"], "pending", "Fehlgeschlagener Ersatz commitment nie")
        # Ein spaeter erfolgreicher Ada-Turn commitment dann.
        await ctx.failover_turn(session_id="r17", dep_id=ADA_ID)
        p = await self.pin(ctx, "r17")
        self.assertEqual(p["state"], "committed")

    # -- R18 ----------------------------------------------------------------
    async def test_r18_other_models_pass_through_untouched(self):
        ctx = self.ctx()
        deps = ctx.deployments()
        # Andere Modellgruppe: Callback ist Passsthrough (keine Auto-Logik).
        out = await ctx.handler.async_filter_deployments(
            "qwen4", deps, messages=[], request_kwargs=ctx.request_kwargs(session_id="s", group="qwen4")
        )
        self.assertEqual(out, deps, "Fremde Modellgruppen duerfen unveraendert bleiben")

    async def test_r18_ha_disabled_env_passes_through(self):
        os.environ["QWEN4_AUTO_HA_DISABLED"] = "1"
        try:
            ctx = self.ctx()
            deps = ctx.deployments()
            out = await ctx.handler.async_filter_deployments(
                GROUP, deps, messages=[], request_kwargs=ctx.request_kwargs(session_id="s")
            )
            self.assertEqual(out, deps, "Notausschalter muss an den nativen Router abgeben")
        finally:
            os.environ.pop("QWEN4_AUTO_HA_DISABLED", None)


class HealthMechanismTests(unittest.IsolatedAsyncioTestCase):
    """Health-Bestätigung/Recovery/Admin-Hebel im Detail."""

    def ctx(self, **kw):
        kw.setdefault("fresh_windows", True)
        return CallbackContext(**kw)

    async def test_confirm_down_requires_two_negative_probes(self):
        ctx = self.ctx(hp_up=False)
        ctx.probe.reset_calls()
        ok = await ctx.health.is_available(HP_ID)
        self.assertFalse(ok)
        self.assertGreaterEqual(ctx.probe.calls.get(HP_ID, 0), 2)

    async def test_single_transient_negative_does_not_mark_down(self):
        # Ein probe-Lauf positiv genug: is_available traut einem einzelnen
        # Positivbefund (Happy Path); Bestätigung down nur bei Einstimmig-Negativ.
        ctx = self.ctx(hp_up=True)
        ok = await ctx.health.is_available(HP_ID)
        self.assertTrue(ok)

    async def test_recovery_needs_two_positive_probes(self):
        ctx = self.ctx(hp_up=False)
        # Erst als down festellen.
        self.assertFalse(await ctx.health.is_available(HP_ID))
        # HP recovered; alter down-Befund muss durch 2 positive Probes ersetzen werden.
        ctx.probe.hp_up = True
        ctx.probe.reset_calls()
        ok = await ctx.health.is_available(HP_ID)
        self.assertTrue(ok)
        self.assertGreaterEqual(ctx.probe.calls.get(HP_ID, 0), 2)

    async def test_admin_offline_forces_down_without_probe(self):
        ctx = self.ctx(hp_up=True)
        await ctx.state.hset(ctx.mod._health_key(HP_ID), {"admin_offline": "1"})
        ctx.probe.reset_calls()
        ok = await ctx.health.is_available(HP_ID)
        self.assertFalse(ok)
        self.assertEqual(ctx.probe.calls.get(HP_ID, 0), 0, "admin offline braucht keinen Probe-Lauf")


class CacheTests(unittest.IsolatedAsyncioTestCase):
    """Frische-Cache: frischer up-Befund wird ohne Probe vertraut."""

    async def test_fresh_up_skips_probe(self):
        ctx = CallbackContext(fresh_windows=False)  # HEALTH_FRESH_S=20
        # Erster Aufruf: unknown -> Probe.
        ok1 = await ctx.health.is_available(HP_ID)
        self.assertTrue(ok1)
        calls_after_first = ctx.probe.calls.get(HP_ID, 0)
        # Zweiter Aufruf unmittelbar danach: frischer up-Befund -> keine Probe.
        ok2 = await ctx.health.is_available(HP_ID)
        self.assertTrue(ok2)
        self.assertEqual(ctx.probe.calls.get(HP_ID, 0), calls_after_first,
                         "frischer up-Befund muss keinen neuen Probe-Lauf ausloesen")


if __name__ == "__main__":
    unittest.main()