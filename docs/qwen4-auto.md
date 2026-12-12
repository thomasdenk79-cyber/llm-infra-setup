# qwen4-auto — cache-affines HA-Routing (HP-first, session-sticky)

Stand: 2026-12-12. Diese Seite beschreibt die Modellroute `qwen4-auto` am
bestehenden LiteLLM-Gateway: Zwei lokale Basalt-Backends (HP und Ada), eine
session-sticky Wahl mit **ausschließlich bestätigtem Offline-Failover**. Kein
Cloud-/Speedy-Fallback, keine last-/latenz-/token-basierte Verteilung.

Die vollständige Abnahme (Testmatrix, Messwerte, Rollback) steht in
[`qwen4-auto-report.md`](qwen4-auto-report.md).

## Topologie

| Baustein | Adresse / ID | Rolle |
|---|---|---|
| LiteLLM-Gateway | `http://127.0.0.1:4000/v1` (prod, P16) | öffentlicher API-Einstieg, eine Adresse |
| HP (primär) | `http://192.168.0.93:8080/v1` · `Qwen4-35B-A3B` | Standard-Ziel, `order: 1` |
| Ada (sekundär) | `http://host.containers.internal:30032/v1` · `Qwen4-35B-A3B UD-Q5_K_M` | Ersatz bei **bestätigtem** HP-Ausfall, `order: 2` |
| Dedizierter Redis | `litellm-redis:6379` (intern, kein Public-Port) | Session-Pins + Health-State, AOF-persistent |
| Health-Guards | `QWEN4_AUTO_HP_HEALTH_URL` / `QWEN4_AUTO_ADA_HEALTH_URL` | kurze Readiness-Probes für Offline-/Recovery-Entscheid |

Modellgruppe `qwen4-auto` hat **feste** Deployment-IDs `qwen4-auto-hp` und
`qwen4-auto-ada` (`model_info.id`). Diagnose-Direktroute `qwen4-hp` (und
optional `qwen4-ada`) bleibt explizit und ohne Pinning/Failover erhalten.

## Warum eine Callback-Schicht statt reinem YAML?

LiteLLM v1.105.0 kann Session-Affinity und `order`-Filtering nativ. Drei
Gründe reichen nicht aus (Details im Modul-Header von
`config/litellm-callbacks/qwen4_auto_ha.py`):

1. Native `order`-Fallbacks greifen bei **jedem** Exception-Typ — auch 429/400/
   401/Timeout. Das wäre ein Failover ohne bestätigten Ausfall (verletzt R09–R11).
2. Native Session-Pins werden per CAS nie überschrieben; nach HP-Recovery
   migrierte die Session automatisch zurück (verboten: keine Rückmigration).
3. Bestätigter Ausfall (Verbindungsfehler + 2 negative Health-Probes im Abstand
   ~2 s) und Recovery (2 positive Probes) sind so nicht konfiguriert.

Deshalb ist `qwen4_auto_ha.py` die **einzige** Routing-Entscheidung für
`qwen4-auto`: `async_filter_deployments` erwingt ein einzelnes Ziel-Deployment.
Alle anderen Modellgruppen bleiben Passsthrough (unverändert).

## Mechanismus

- **Pinning** pro (authentifizierter Caller + Modellgruppe + echte
  Session-ID). Session-ID kommt aus `x-litellm-session-id` (oder dem nativen
  `x-opencode-session-id`); ohne echte ID **kein** Pin (nur HP-First, R03).
  Der Pin-Key ist caller-skopiert (`SHA-256(api_key)[:16]`), gleiche Session-ID
  bei zwei Callern bleibt isoliert (R14).
- **Atomic Claim** (`SET NX`) gegen Wettlauf paralleler Erstrequests (R13).
  State `pending` → `committed`: erst der **erfolgreiche** Ersatzrequest
  commitment den Pin im Success-Event; ein fehlgeschlagener Ersatz commitment
  nie (R17).
- **Health** in Redis (`qwen4_auto:health:v1:<dep>`): frischer `up`-Befund wird
  kurz vertraut (`HEALTH_FRESH_S = 20 s`); sonst kurzer direkter Probe-Lauf.
  Bestätigung `down` erst nach **2 negativen** Probes (`CONFIRM_NEGATIVES`),
  Recovery nach **2 positiven** Probes. `admin_offline=1` ist immer down.
- **Fehlersemantik:** 429/400/401/403/Kontextlimit/Tool-Fehler/langsame TTFT/
  Timeout allein ändern **nichts** am Health-State und rufen **kein** Failover
  auf (R09–R12). Nur verbindungsfehlertypische Fehler (APIConnectionError /
  httpx-Transport) zählen als Netto-Fehler und verwerfen den frischen Befund.
- **Beide Backends bestätigt down** → eindeutliche 503
  (`ServiceUnavailableError`, „keine Engine erreichbar"). Kein Cloud-/Speedy-
  Fallback: `qwen4-auto` hat keinen `fallbacks`-Eintrag und der dedizierte Key
  trägt `metadata.disable_fallbacks=true`.
- **Keine Rückmigration:** Nach HP-Recovery bleiben bereits auf Ada
  gepinnte Sessions auf Ada; **neue** Sessions gehen wieder auf HP (R06).
  Analog Ada-Ausfall → HP (R07).

Verdrahtet wird alles von `scripts/60-install-gateway.sh` (Deployments,
Callback-Mount, `litellm_settings.callbacks`, `missing_session_id: omit`) und
`scripts/63-install-redis.sh` (interner Redis + `QWEN4_AUTO_REDIS_URL` in
`gateway.env`).

## Dedizierter Key (Pflicht)

`qwen4-auto` **muss** mit einem Key mit `metadata.disable_fallbacks=true`
aufgerufen werden — nur so sind die nativen order-/Gruppen-Fallbacks für diese
Gruppe vollständig abgeschaltet:

```bash
./scripts/71-gateway-keys.sh --issue-qwen4-auto   # Key in ~/.config/llm-infra/gateway-keys (0600)
```

Ohne diesen Key könnte ein 429 von HP einen order-Fallback-Hop auf Ada auslösen
(R09-Verletzung). Personengebundene Keys anderer Modellgruppen bleiben unberührt.

## Betrieb

```bash
# Status / laeuft der Dienst?
./scripts/63-install-redis.sh --check
curl -fsS http://127.0.0.1:4000/health/liveliness

# Neuen Key ausstellen, Smoke mit echtem Session-Header
./scripts/71-gateway-keys.sh --issue-qwen4-auto
export LITELLM_BASE_URL=http://127.0.0.1:4000/v1
export LITELLM_API_KEY="$(... )"   # Key aus dem Secret-Store vorlesen, nie im Chat
python3 tests/qwen4-auto/probe.py --session test-qwen4-001 --expect qwen4-auto-hp   # 3 Turns, Pin stabil

# Deployments/Health/Pins ansehen (intern, im Redis-Container)
podman exec -it litellm-redis redis-cli --no-auth-warning -a "$REDIS_PASSWORD" --scan --pattern 'qwen4_auto:*'
```

**Admin-Hebel** (Redis, `litellm-redis`): `health:<dep>`-Feld `admin_offline`
auf `1` setzen ⇒ Deployment wird ohne Probe als down behandelt (kontrollierter
Offline-Test, R04/O05). Pins gezielt löschen: `DEL qwen4_auto:pin:v1:...`.
**Niemals** Redis/Backends global flushen (andere Routen/Sessions betroffen).

**Notausschalter:** `QWEN4_AUTO_HA_DISABLED=1` im Gateway-Env ⇒ Callback wird
Passsthrough, nativer `order`-Filter (HP-first) greift wieder. Nur für
Fehlersuche, dauerhafte Nutzung violates die Policy.

## Tests

- **Unit** (Decision-Ebene, ohne Gateway): `tests/qwen4-auto/test_callback_logic.py`
  — 26 Fälle R01–R18, deterministisch (Fake-Redis/Clock/Probe).
  `cd tests/qwen4-auto && python -m unittest test_callback_logic`.
- **Integration** (isolierter LiteLLM-v1.105.0-Stack + Mock-Backends, produktiver
  Stack unberührt): `tests/qwen4-auto/run_integration.sh` — startet Postgres/
  Redis/LiteLLM-Container + zwei steuerbare Mocks, fährt `integration_probe.py`
  (Live-Subset R01–R18). `--keep` lässt den Stack zum Debuggen laufen.
  `QWEN4_PROBE_SCENARIO=r04 ./tests/qwen4-auto/run_integration.sh --keep` wählt
  ein Einzel-Szenario; `QWEN4_AUTO_DEBUG=1` schaltet Diagnose-Logging des
  Callbacks ein.

Ergebnisse und Belege pro Fall: [`qwen4-auto-report.md`](qwen4-auto-report.md).

## Grenzen

- **R19 (Prefix-/KV-Cache-Hits)** ist **`n/v`**: weder die Mock-Backends (Staging) noch
  die produktiven Basalt-Backends liefern Cache-Hit-Metriken, die eine Routen-Auswirkung
  belegen könnten. Echtes Prefix-/KV-Verhalten gehört ins Inference-Backend (Basalt),
  nicht in LiteLLM. Es wird keine Cache-Verbesserung behauptet. Siehe Report.
- **O01–O06 (OpenCode v2 E2E)** wurden nach dem **produktiven Cutover (2026-12-12)**
  als E2E gegen den Azure-Endpunkt gefahren und bestanden (O03 gatewayseitig über die
  Session-Persistenz abgedeckt). Der produktive Cutover ist durchgeführt; Einzelheiten
  und Belege im Report. Offen bleibt nur ein Live-Failover durch echtes GPU-Killing
  (O05 bildete es über den `admin_offline`-Hebel ab).
