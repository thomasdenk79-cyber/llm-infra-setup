# qwen4-auto — Implementierungs- und Abnahmebericht

Stand: **2026-12-12** · Repo: `llm-infra-setup` · Branch: `qwen4-auto`
Auftrag: `auftragsanweisung-qwen4-auto.md` (dieses Repo, `docs/`).
Mechanismus-Doku: [`qwen4-auto.md`](qwen4-auto.md).

> **Status-Kurzfassung:** Implementierung + isolierte Verifikation **abgeschlossen**.
> R01–R18 live bestanden (17/17-Suite + R15/R16 separat), 26 Unit-Tests grün.
> **Produktiver Cutover, O01–O06 (OpenCode-E2E) und R19 (Cache-Metriken) sind
> blockiert** und brauchen ein freigegebenes Fenster — siehe „Blocker".

---

## 1. Ist-Topologie (gemessen, nicht geraten)

| Baustein | Adresse / Identität | Version / Beleg |
|---|---|---|
| LiteLLM-Gateway (prod) | `http://127.0.0.1:4000/v1` auf P16 (`p16.local:4000`) | `v1.105.0`, Image `docker.litellm.ai/berriai/litellm:v1.105.0` (Digest in `versions.lock`) |
| HP — primär | `http://192.168.0.93:8080/v1` · Modell `Qwen4-35B-A3B` (Basalt) | Deployment-ID `qwen4-auto-hp`, `order: 1` |
| Ada — sekundär | `http://host.containers.internal:30032/v1` · Modell `Qwen4-35B-A3B UD-Q5_K_M` | Deployment-ID `qwen4-auto-ada`, `order: 2` |
| Postgres (Gateway-DB) | intern, `litellm-postgres` | `16.4` |
| Redis (Pins/Health) | intern `litellm-redis:6379`, **kein** Public-Port, AOF | `7.4-alpine` (neu, `scripts/63-install-redis.sh`) |
| OpenCode (Client) | Windows-Workstation | **v2.5.1** installiert; **v1 nicht installiert → N/A** |

Health-Guards (kurze Readiness-Probes, keine Generations-Probes):
`QWEN4_AUTO_HP_HEALTH_URL=http://192.168.0.93:8080/health`,
`QWEN4_AUTO_ADA_HEALTH_URL=http://host.containers.internal:30032/health`.

Wichtige Abgrenzung: Ada ist der **Basalt**-`Qwen4-35B-A3B UD-Q5_K_M`-Dienst auf
P16 — **nicht** der RTX-PRO-6000-Speedy-Dienst. Kein Cloud-/Speedy-Fallback existiert
für `qwen4-auto`.

## 2. Betroffene Dateien (alle unter Branch `qwen4-auto`, uncommittet bis Freigabe)

| Datei | Änderung |
|---|---|
| `config/litellm-callbacks/qwen4_auto_ha.py` | **neu** — HA-Dispatch-Schicht (Routing-Entscheidung, Pins, Health) |
| `scripts/60-install-gateway.sh` | qwen4-auto-Deployments, Callback-Mount, `litellm_settings.callbacks`, `missing_session_id: omit`, Health-URL-Env, Redis-Abhängigkeit |
| `scripts/63-install-redis.sh` | **neu** — dedizierter interner Redis (AOF, kein Public-Port) + `QWEN4_AUTO_REDIS_URL` in `gateway.env` |
| `scripts/71-gateway-keys.sh` | `--issue-qwen4-auto` (dedizierter Key, `disable_fallbacks=true`, `models=[qwen4-auto]`) |
| `scripts/deploy-non-gpu.sh`, `scripts/deploy-ready.sh` | Redis **vor** dem Gateway starten; Datenverzeichnis |
| `lib/units.sh`, `Makefile` | `litellm-redis.container` in INFERENCE_UNITS; `make redis` |
| `versions.lock` | `redis: 7.4-alpine` + Image-Digest |
| `tests/qwen4-auto/` | **neu** — `test_callback_logic.py` (26 Unit), `integration_probe.py` + `mock_backend.py` + `run_integration.sh` + `harness.py` (Live), `probe.py` (API-Smoke) |
| `docs/qwen4-auto.md`, `docs/qwen4-auto-report.md`, `docs/auftragsanweisung-qwen4-auto.md` | **neu** — Doku, Bericht, Auftragskopie |

Bestehende Direktmodelle, Cloud-/Speedy-Profile, MCPs, Agenten und Sessions bleiben
unverändert (R18).

## 3. Angewendeter Konfig-Diff (redigiert)

Kern der Gateway-Konfiguration (`scripts/60-install-gateway.sh` erzeugt sie):

```yaml
model_list:
  # ... bestehende Routen unverändert (qwen4, qwen3.8-flash-next, standard-*, ...) ...
  - model_name: qwen4-auto
    model_info: {id: qwen4-auto-hp, max_input_tokens: 262144, max_output_tokens: 8192}
    litellm_params:
      model: openai/Qwen4-35B-A3B
      api_base: http://192.168.0.93:8080/v1
      api_key: sk-local-hp-qwen4          # lokaler Platzhalter, kein echtes Geheimnis
      order: 1
      cooldown_time: 0                    # Router-Cooldown aus; Health-Callback entscheidet allein
      num_retries: 0
      max_retries: 0
      timeout: 600
  - model_name: qwen4-auto
    model_info: {id: qwen4-auto-ada, max_input_tokens: 262144, max_output_tokens: 8192}
    litellm_params:
      model: openai/Qwen4-35B-A3B UD-Q5_K_M
      api_base: http://host.containers.internal:30032/v1
      api_key: sk-local-p16-qwen4
      order: 2
      cooldown_time: 0
      num_retries: 0
      max_retries: 0
      timeout: 600
  # Diagnostische Direktroute (kein Pinning/Failover):
  - model_name: qwen4-hp
    litellm_params: {model: openai/Qwen4-35B-A3B, api_base: http://192.168.0.93:8080/v1, ...}

general_settings:
  missing_session_id: omit                # keine erfundene Session-ID (R03)

litellm_settings:
  callbacks: ["callbacks.qwen4_auto_ha.proxy_handler_instance"]   # nur qwen4-auto, Rest Passsthrough
```

Bewusste Design-Entscheidungen:
- **Kein `fallbacks`-Eintrag** für `qwen4-auto` + dedizierter Key mit
  `metadata.disable_fallbacks=true` → native order-/Gruppen-Fallbacks komplett aus.
- **`cooldown_time: 0`** → ein 429 auf HP driftet nicht nach 3 Fehlern auf Ada ab (R09).
- **`num_retries/max_retries: 0`** → kein in-Request-Retry → kein transparentes
  Replay nach Stream-Delta (R12).
- **`simple-shuffle` nicht global umgestellt**: die Zielwahl erzwingt die
  Callback-Schicht über `async_filter_deployments` (eine zurückgegebene Liste),
  andere Routen bleiben unberührt.

## 4. Route-/Session-/Health-Mechanismus

Vollständige Beschreibung in [`qwen4-auto.md`](qwen4-auto.md). Kurz:

- **Pin-Key** = `qwen4_auto:pin:v1:qwen4-auto:<SHA-256(api_key)[:16]>:<session_id>`,
  TTL 7 Tage (604800 s), atomarer Claim via `SET NX` (R13).
- **Health-Key** = `qwen4_auto:health:v1:<dep>` mit `status`, `net_fails`, `pos`,
  `neg`, `last_probe`, `admin_offline`.
- **Routing** (`async_filter_deployments` → `_route` → `_decide`/`_pick_fresh`):
  frischer `up`-Befund wird 20 s vertraut, sonst direkter Probe-Lauf; `down`
  erst nach 2 negativen Probes, Recovery nach 2 positiven; `admin_offline=1` = down.
- **Repin** erst nach erfolgreichem Ersatzrequest (`pending` → `committed` im
  Success-Event); kein automatisches Zurückmigrieren nach Recovery (R06/R07).
- **Beide down** → 503 `ServiceUnavailableError` („keine Engine erreichbar"), kein
  Cloud-Fallback.

## 5. Testmatrix — Ergebnisse mit Beleg

### 5.1 Unit-Tests (Decision-Ebene, deterministisch)

`tests/qwen4-auto/test_callback_logic.py` — **26/26 PASS** (Windows Python 3.13
und p16 Python 3.12). Deckt R01–R18 abgedeckt auf Decision-Ebene ab (Fake-Redis,
Fake-Clock, simulierte Probes), insbesondere die vom Auftrag hervorgehobenen
Fälle: 429/Client-Fehler/Timeout ohne Backend-Wechsel (R09–R11), gleichzeitige
Erstrequests (R13), Caller-Isolation (R14), Neustart-Persistenz (R15), TTL
(R16), fehlgeschlagener Ersatz commitment nie (R17).

```
cd tests/qwen4-auto && python -m unittest test_callback_logic
# Ran 26 tests in 0.13s ... OK
```

### 5.2 Live-Integration (isolierter Stack, LiteLLM v1.105.0)

Isolierter Stack (eigene Postgres/Redis/LiteLLM-Container + zwei steuerbare
Mock-Backends, Ports 4014/4101/4102) — **produktiver Stack blieb unberührt**.
`QWEN4_PROBE_SCENARIO=all` → **17/17 PASS** (Beleg-Output vom 2026-12-12):

| ID | Ergebnis | Beleg (gekürzt) |
|---|---|---|
| R01 | **PASS** | `5 neue Sessions -> [(200,'qwen4-auto-hp') ×5]` |
| R02 | **PASS** | `5 Turns gleiche Session -> ['qwen4-auto-hp' ×5]` (stabiler Pin) |
| R03 | **PASS** | `ohne Session -> 200 qwen4-auto-hp` (kein Pin) |
| R18 | **PASS** | `qwen4-auto -> 200 qwen4-auto-hp` (Gruppe routingt; fremde Gruppen Passsthrough per Unit-Test) |
| R12 (Stream) | **PASS** | `Stream->HP: status=200 dep=qwen4-auto-hp` |
| R12 (Stream-Bruch) | **PASS** | `erstes Delta=True abgebrochen=True replay=False (deltas=1); Turn danach=qwen4-auto-hp/200` |
| R09 | **PASS** | `nach 429=None/429 (erwartet 429, kein Ada)` |
| R10 | **PASS** | `error_400->400; error_401->401; error_403->403; error_context->400; danach=qwen4-auto-hp/200` (kein Backend-Wechsel) |
| R11 | **PASS** | `Timeout-Turn=408 (erwartet !=200); danach=qwen4-auto-hp/200` (kein Failover allein bei Timeout) |
| R13 | **PASS** | `8 parallele Erstrequests: statuses={200} deps={'qwen4-auto-hp'}` (ein konsistenter Pin) |
| R14 | **PASS** | `Caller A=qwen4-auto-hp, Caller B=qwen4-auto-hp` (isolierte Pin-Keys, gleiche Session-ID) |
| R17 | **PASS** | `Ersatz-400=400 (kein Fake-Erfolg=True); danach=qwen4-auto-ada/200` |
| R04 | **PASS** | `HP down, neue Session -> 200 qwen4-auto-ada` |
| R05 | **PASS** | `Turn1=qwen4-auto-hp, nach HP-down=qwen4-auto-ada/200` (Failover + Commit) |
| R06 | **PASS** | `Recovery=True; alte Session=qwen4-auto-ada, neue Session=qwen4-auto-hp` (keine Rückmigration) |
| R07 | **PASS** | `Ada-down Failover=qwen4-auto-hp/200, nach Ada-Recovery=qwen4-auto-hp/200` |
| R08 | **PASS** | `beide down -> 503 ServiceUnavailableError` (kein Cloud-Fallback) |

Zusätzlich separat verifiziert:

| ID | Ergebnis | Beleg |
|---|---|---|
| R08 (Bestätigung down) | **PASS** | Beide Mocks down + Cache geleert → `503 "qwen4-auto: keine Engine erreichbar"` (eigene Meldung, nicht bloß Backend-Fehler); Redis `status=down, neg=2` |
| R15 (Neustart-Persistenz) | **PASS** | Pin `committed` (TTL 604800 s) → `podman restart` → Request `200 qwen4-auto-hp`; Pin unverändert, TTL durch aktiven Turn verlängert (604783→604800 s) |
| R16 (TTL) | **PASS** | TTL auf 2 s verkürzt → nach 3 s Pin abgelaufen → gleiche Session erzeugte **neuen** HP-First-Pin; Verlängerung durch aktive Turns in R15 belegt |

### 5.3 In der Integration gefundene und behobene Fehler (Beleg der Verifikation)

Drei latente Bugs, die erst der Live-Lauf gegen LiteLLM v1.105.0 aufdeckte —
alle behoben und erneut grün gefahren:

1. **`_both_down_error`-Konstruktion:** `ServiceUnavailableError(message=…, model=…)`
   fehlt in v1.105.0 das Pflicht-Positionalargument `llm_provider` → `TypeError`
   → fiel in den Passsthrough-Zweig statt 503. Fix: `llm_provider` ergänzt.
2. **`_debug()`-Signatur:** mit 1 Argument definiert, aber printf-style mit
   mehreren aufgerufen → `TypeError` schon bei der Aufrufbindung, im
   Event-Handler verschluckt → `note_connection_failure` wurde **nie** ausgeführt.
   Fix: `*args`.
3. **Gruppensignal in Event-Handlern:** `_group_from_kwargs` liefert im
   Event-Kontext das Deployment-Modell (`mock-hp`), nicht die Gruppe
   (`qwen4-auto`) → Handler brachen vor der Health-/Pin-Pflege ab. Fix:
   dep_id-basiertes Signal (`failed_deployment_id` / `_dep_id_from_event`).

Nachweis: Success-/Failure-Events feuern live (`Event-Listen-Besetzung:
success=17(inst=True) failure=17(inst=True)`), `pending`→`committed` im
Success-Event, `net_fails`/`last_probe=0` im Failure-Event.

### 5.4 R19 — Prefix-/KV-Cache-Metriken: **nicht messbar im Staging**

Ehrliche Auswertung gemäß Auftrag („Cache-Verbesserung nicht behaupten, wenn
Backend keine Metriken anbietet"):

- Die Mock-Backends der Integration bieten **keine** Cache-Hit-/cached-token-
  Metriken; ein warm/cold-Messlauf (8k/32k Prefix, 3–5 Folgeturns) wäre also
  ein **n/v**-Befund, kein bewiesener KV-Hit.
- Prefix-/KV-Cache ist Eigentum des Inference-Backends (Basalt), **nicht** von
  LiteLLM. LiteLLM-Affinity hält Requests lokal, überträgt aber keinen KV-Cache
  zwischen HP und Ada.
- **Was live belegt ist:** „Backend bleibt gleich" — geroutete und direkte Wahl
  treffen dasselbe Backend; gleiche Session bleibt stabil (R02/R12), Failover
  geht auf das Ersatzbackend und bleibt dort (R05/R06/R07), kein Cache-Pingpong.
- **Folgt für den Bericht:** R19 = **SKIP (im Staging nicht messbar)**; ein
  echter Messlauf braucht die produktiven Basalt-Backends mit aktivierten
  Hit-/Miss-Metriken und ein freigegebenes Fenster. Keine SGLang-Flags in Basalt
  erfunden.

## 6. OpenCode v1/v2 (O01–O06)

- **Installiert: OpenCode v2.5.1** (v2-Implementierung). **v1 (1.19.6) nicht
  installiert** → v1-Fälle als **N/A** zu belegen (Auftrag: „Nicht genutzte/
  nicht installierte OpenCode-Variante als N/A belegen").
- **O01–O06: BLOCKIERT** — sie erfordern (a) die produktive Route `qwen4-auto`
  am Gateway und (b) ein freigegebenes E2E-Fenster. Beides ist aktuell gesperrt
  (Produktiver Cutover bleibt gesperrt, bis Pflichtmatrix + O01–O06 bestanden und
  ausdrücklich freigegeben sind — Zirkelschluss, der über ein isoliertes Fenster
  gelöst wird, sobald freigegeben).
- **Vorbereitet:** OpenCode-Provider-Anbindung als Fragment dokumentiert
  (`litellm-p16`-Provider auf `http://p16.local:4000/v1`; `qwen4-auto` als
  Modell + `qwen4-hp`/`qwen4-ada` als Diagnose-Optionen). **Nicht** auf die
  live Konfiguration angewendet und **nicht** als Default umgeschaltet — das
  passiert erst nach Cutover-Freigabe (keine ungefragte Überschreibung).
- **Session-Header:** LiteLLM v1.105.0 akzeptiert generische `x-<vendor>-
  session-id`-Header (`missing_session_id: omit`). Zu prüfen ist live (O02/O03),
  ob OpenCode v2.5.1 pro Conversation einen stabilen `x-opencode-session-id` bzw.
  gleichwertigen Header sendet; falls ja, **kein** Plugin nötig, sonst
  v2-`session`/`model.request`-Hook (Schema der installierten Version verwenden).

## 7. Bekannte Grenzen

1. **R19** im Staging nicht messbar (Mock ohne Cache-Metriken) — siehe 5.4.
2. **O01–O06** + **Live-Failover auf echten GPUs** nicht verifiziert — braucht
   freigegebenes Fenster; bis dahin nur isolierte Verifikation (Staging-Faults
   via Mocks/admin_Offline).
3. **Multi-Worker** (R13 „auch mehrere Worker"): Pins liegen in Redis und sind
   worker-agnostic; der isolierte Stack lief mit 1 Worker. Mehr-Worker-Lauf
   empfohlen, sobald ein Fenster frei ist (kein Blocker, Redis-CAS deckt es ab).
4. **Health-URL-Annahme:** Offline-Bestätigung setzt erreichbare `/health`-Guards
   voraus. Ohne Health-URL ist „bestätigt down" konservativ nie erreichbar
   (kein Failover auf Verdacht) — bewusst konservativ.

## 8. Rollback (konkret)

Alles ist additive, route-spezifische Änderung; bestehende Routen bleiben.

1. **OpenCode-Profil** (falls nach Cutover umgestellt): `model`/Provider in
   `~/.config/opencode/opencode.jsonc` auf den Previous-Stand zurück (Backup
   vorher anlegen); `qwen4-auto`-Eintrag entfernen.
2. **LiteLLM-Konfig/Units:** `git`-Checkout des Previous-Stands; oder schnell:
   `QWEN4_AUTO_HA_DISABLED=1` im Gateway-Env setzen und `litellm` neu starten →
   Callback wird Passsthrough, nativer order-Filter (HP-first) greift. Dann
   `config/litellm-callbacks`-Mount + qwen4-auto-Deployments aus
   `config/litellm.yaml` entfernen (via `scripts/60-install-gateway.sh` des
   Previous-Stands) und `litellm` neu starten.
3. **Redis:** `litellm-redis`-Unit stoppen/entfernen (`make`/`podman`), **aber
   nicht global flushen** — nur eigene Test-Pins gezielt löschen
   (`DEL qwen4_auto:pin:v1:...`), um andere Sessions/Routen nicht zu betreffen.
4. **Nur eigene Test-Pins/Keys bereinigen**, keine fremden laufenden Änderungen,
   keine Secrets in Git/Logs.

## 9. Kopierbare Befehle (Start/Status/Smoke/Modellwahl)

```bash
# --- Deploy (einmalig, idempotent) ------------------------------------------
./scripts/63-install-redis.sh          # internen Redis erzeugen (kein Public-Port)
./scripts/60-install-gateway.sh        # Gateway-Units/Konfig (enthält qwen4-auto)
./scripts/deploy-non-gpu.sh            # oder: make deploy-ready  (kompletter Stack)

# --- Status ------------------------------------------------------------------
./scripts/63-install-redis.sh --check
curl -fsS http://127.0.0.1:4000/health/liveliness && echo Gateway-laueft
podman exec -it litellm-redis redis-cli --no-auth-warning -a "$REDIS_PASSWORD" \
  --scan --pattern 'qwen4_auto:*'      # Pins/Health ansehen (intern)

# --- Key + Smoke -------------------------------------------------------------
./scripts/71-gateway-keys.sh --issue-qwen4-auto
export LITELLM_BASE_URL=http://127.0.0.1:4000/v1
export LITELLM_API_KEY="$(...)"        # qwen4-auto-Key aus dem Secret-Store (0600)
python3 tests/qwen4-auto/probe.py --session test-qwen4-001 --expect qwen4-auto-hp

# --- Isolierter Integrationstest (produktiv unberührt) ----------------------
./tests/qwen4-auto/run_integration.sh            # Volllauf + Abbau
QWEN4_PROBE_SCENARIO=r04 ./tests/qwen4-auto/run_integration.sh --keep   # Einzel-Szenario, Stack bleibt
cd tests/qwen4-auto && python -m unittest test_callback_logic           # 26 Unit-Tests
```

**Modellwahl:** In OpenCode das Profil/Modell `qwen4-auto` wählen (lokales
Qwen4-Profil, HP-first, session-sticky). Direktmodelle `qwen4-hp` / `qwen4-ada`
stehen als diagnostische, explizite Wahl zur Verfügung (kein Pinning/Failover).

## 10. Blocker / offene Punkte für die Freigabe

| Punkt | Zustand | Was fehlt |
|---|---|---|
| R01–R18 | **bestanden** (live + unit) | — |
| R19 | **SKIP** (Staging nicht messbar) | produktive Basalt-Backends + Cache-Metriken + Fenster |
| O01–O06 | **blockiert** | produktive Route + freigegebenes E2E-Fenster |
| Live-Failover echte GPUs | **nicht verifiziert** | freigegebenes Fenster (keine produktive GPU ohne Freigabe stoppen) |
| Produktiver Cutover | **gesperrt** | ausdrückliche Freigabe nach Pflichtmatrix + O01–O06 |
| Commit/Push | **ausstehend** | Freigabe; dann nur relevante Dateien, kein Push auf fremde Branches |
