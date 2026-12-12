# Monitoring-Betrieb (Stand 2026-11-16)

Stack: Prometheus (Scrape) + Alertmanager (Alarmweitergabe) +
Alloy/loki.source.docker und loki.source.journal (Logs -> Loki) + Grafana
(Dashboards, Datei-provisioniert, aenderbar NUR ueber dieses Repo) +
node/gpu-exporter + Textfile-Collector.

## Datenflusse
- Metriken: Exporter -> Prometheus (30d Retention) -> Grafana.
- Alarmsaetze: Prometheus (`alerting:`-Block) -> Alertmanager -> Kanal
  (Kanal bewusst noch zu, siehe Abschnitt Alarmkanal).
- Logs: Podman-Socket -> Alloy -> Loki -> Grafana Explore/Dashboards.
- Logs der unmanaged Runtime (flash-next-v3): Journald -> Alloy
  `loki.source.journal` -> Loki (Grund im Abschnitt Alloy unten).
- Host-Fakten (llm_*): `scripts/collect-host-facts.sh` alle 30s ueber
  systemd-user-Timer `llm-infra-collect-facts.timer` in den Textfile-Ordner.
  Ausfall der Fakten? -> `systemctl --user status llm-infra-collect-facts.timer`.

## Neu seit 2026-11-16 (Beobachtungsstapel)

### Alertmanager (der Alarmweg)

`quadlet/alertmanager.container` (Bild `docker.io/prom/alertmanager:v0.27.0`)
haengt an `llm-observability.network`, alias `alertmanager`, und ist auf dem
Host nur unter `127.0.0.1:9093` erreichbar. Die Konfiguration kommt schreibgeschuetzt
aus `config/monitoring/alertmanager.yml`, der Zustand liegt unter
`~/.local/share/llm-infra/alertmanager`. Prometheus meldet ihm die Regeln ueber
den `alerting:`-Block in `config/monitoring/prometheus.yml` (target
`alertmanager:9093`). Ohne diesen Block werten sich die Regeln in `alerts.yml`
zwar aus, landen aber nirgends - ein defekter Alarm, der nie laut wird. Der
Alertmanager ist Teil von `OBSERVABILITY_UNITS` in `lib/units.sh` und wird von
`./scripts/60-install-monitoring.sh` mitinstalliert. Eine Inhibit-Regel
(`BeobachtungZieltNicht` unterdrueckt bei ausgefallenem Collector die Alarme
desselben `job`-Labels) verhindert eine Lawine doppelter Meldungen.

Pruefen:

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9093/-/ready   # muss 200 sein
curl -s http://127.0.0.1:9093/api/v2/alerts | python3 -m json.tool | head
```

### Alarmkanal

Die Weiterleitung ist bewusst ohne Versand ausgeliefert: ntfy und E-Mail sind
in `config/monitoring/alertmanager.yml` vorbereitet und auskommentiert. Solange
der Betreiber keinen der beiden Kanaele waehlt, bleiben alle Alarme im
Alertmanager unter `http://127.0.0.1:9093` und in der Prometheus-Oberflaeche
sichtbar, statt ungelesen in ein leeres Postfach zu gehen.

**Betreiberentscheidung vom 2026-11-16: ohne Empfaenger.** Kein Kanal ist getragen,
und das ist der Soll-Zustand, keine offene Baustelle. Gewechselt wird erst, wenn
Alarme regelmaessig gelesen werden sollen; die beiden vorbereiteten Kanaele sind
dann in zwei Zeilen aktiviert (Telegram ist hier nicht vorgesehen - der vorbereitete
Push-Kanal ist ntfy ohne Konto).

- ntfy: ohne Konto, nur ein frei gewaehltes Themenwort auf dem Handy
  (`uri: https://ntfy.sh/<eigenes Themenwort>`).
- E-Mail: braucht SMTP-Zugang des Betreibers; das Passwort kommt aus
  `~/.config/workstation/secrets.env` (`ALERT_SMTP_PASS`), niemals als
  Klartext ins YAML.

Aktivieren: im Receiver `hinweise` den passenden Block (`ntfy_configs` oder
`email_configs`) einkommentieren, dann den Dienst neu starten und die
Uebernahme pruefen:

```bash
nano config/monitoring/alertmanager.yml
systemctl --user restart alertmanager.service
curl -s http://127.0.0.1:9093/api/v2/status | python3 -c 'import json,sys;print("cluster:",json.load(sys.stdin)["cluster"]["status"])'
```

### Alloy: Journal-Stroeme fuer flash-next-v3

Zwei Aenderungen an `quadlet/alloy.container` waren noetig; ohne sie lieferte
`loki.source.journal` null Stroeme:

- `Volume=/var/log/journal:/var/log/journal:ro` - die Komponente liest ueber
  libsystemd und braucht dafuer die Journal-Dateien im Container. Fehlt der
  dauerhafte Ordner `/var/log/journal` auf dem Host, lehnt Podman die
  Bind-Quelle ab; `scripts/60-install-monitoring.sh` weist dann mit den drei
  sudo-Befehlen darauf hin.
- `--server.http.listen-addr=0.0.0.0:12345` im Exec - standardmaessig
  lauscht Alloy nur auf `127.0.0.1` seines Containers; ohne die Bindung auf
  `0.0.0.0` ist er im Containernetz unter seinem Alias nicht ansprechbar und
  der Prometheus-Job `alloy` bleibt down.
- `--disable-reporting` im Exec - ohne die Flagge meldet Alloy alle paar
  Minuten die aktiven Komponenten an `stats.grafana.org`. Von diesem Rechner
  gibt es aus dem Observability-Netz keinen DNS/Egress dorthin; jeder Versuch
  scheitert nach Timeout und fuellt das Journal (gemessen 2026-11-18, drei
  Fehlserien je Minute). Die Flagge ist reine Protokollhygiene - Sammlung und
  Zustellung der Logs haengen nicht daran.

Warum ueberhaupt Journal statt Docker-API: `flash-next-v3` wurde mit
`podman run` gestartet und schreibt mit Logtreiber journald. Die
Docker-kompatible API des Podman-Sockets liefert fuer diesen Treiber keinen
Logstream (`error inspecting Docker container ... no such container` im
Alloy-Log), deshalb war die vLLM-Ausgabe bisher unsichtbar. In
`config/monitoring/alloy.alloy` liest jetzt `loki.source.journal` mit
`matches = "CONTAINER_NAME=qwen38-rc2"` (zweiter Block haelt die Fork-Referenz `flash-next-v3`), eine relabel-Regel (`keep` auf
`__journal_container_name`) sichert ausdruecklich ab, dass kein anderer
Container mitkommt.

Pruefen (liefert Ziffern pro Container; die laufende Runtime aus `lib/units.sh`
(`runtime_identity`) muss dabei sein - hier: `qwen38-rc2`):

```bash
curl -sG 'http://127.0.0.1:3100/loki/api/v1/query' \
  --data-urlencode 'query=count by (container) (count_over_time({job="containerlogs"}[1h]))' | head -c 400
```

### Prometheus: neue Jobs und zwei bewusst auskommentierte

Neu aktiv in `config/monitoring/prometheus.yml`:

| Job | Target | Sinn |
|---|---|---|
| `grafana` | `grafana:3000` | Panels koennen still sein, ohne Alarm - der Job macht es zum Alarm (`BeobachtungZieltNicht`) |
| `alloy` | `alloy:12345` | Protokollsammler aus, keine Logs in Loki -> `ProtokollsammlungSteht` |
| `alertmanager` | `alertmanager:9093` | Alarmweg kaputt -> `AlarmwegFehlt` |
| `caddy` | `llm-proxy:8080` | Der LAN-Proxy ist ein eigener Dienst und braucht ein Metrikziel (Regel in `AGENTS.md`). Der Port ist nicht veroeffentlicht; durchgereicht wird nur `/metrics` auf den Caddy-Admin-Endpunkt, der den Host-Wert auf `127.0.0.1:2019` braucht (sonst 403) |
| `vllm` | `host.containers.internal:30000` | Runtime metrics (vLLM or SGLang) scraped directly on the stable runtime port via the host gateway (`AddHost=host.containers.internal:host-gateway`); the runtime must bind 0.0.0.0. `config/monitoring/runtime-compat.yml` records `sglang:*` under the `vllm:*` names used by dashboards and alerts |
| `basalt-ada` | `host.containers.internal:30032` | Ada Forkhead Qwen4-35B-A3B K8V4 metrics from `/metrics?format=prometheus`; engine stays loopback-only on 30031 and is reached through `llm-basalt-ada-forwarder.service` on 30032 |

Nach jeder Aenderung an `config/monitoring/prometheus.yml` oder `alerts.yml`:
`systemctl --user reload prometheus.service` (SIGHUP). Prometheus kennt kein
selbsttaetiges Neuladen - ein Flag wie `--config.reload.interval` gibt es nicht,
und der Versuch bringt die Unit in eine Crash-Schleife. Gemaenderte Dateien
erreichen den Container zuverlaessig, weil der Ordner
`config/monitoring` nach `/etc/prometheus/conf` gemountet ist statt der
Einzeldateien (Einzel-Datei-Bindungen folgen keinem Inode-Wechsel, `git pull`
aber tauscht sie aus).

Ist-Zustand am 2026-11-16: alle acht Jobs up. Der Job `grafana` war zeitweise
down, und zwar nicht wegen Grafana, sondern wegen des Unterpfads:
`GF_SERVER_ROOT_URL` bewirkt, dass Grafana `/metrics` per 301 auf die
oeffentliche https-Adresse umleitet, und Caddys interne CA vertraut Prometheus
nicht (`x509: certificate signed by unknown authority`). Beoben war der Scrape
im Containernetz direkt auf `/grafana/metrics` - eingetragen als `metrics_path`
im Job (Generatoren-Aenderung in `config/monitoring/prometheus.yml`). Beleg:

```bash
curl -s 'http://127.0.0.1:9090/api/v1/targets' | python3 -c '
import json,sys
for t in json.load(sys.stdin)["data"]["activeTargets"]:
    print("%-14s %-6s %s" % (t["labels"]["job"], t["health"], t.get("lastError","")[:90]))'
```

Zwei Jobs stehen auskommentiert in der Datei, die Begruendung steht dort als
Kommentar (waortlich):

- `pennyroyal`: "Pennyroyal ist auf diesem Rechner nicht im Einsatz: die
  Inferenz-Laufzeit ist vLLM (job \"vllm\" unten). Der Block bleibt fuer
  Rechner mit Pennyroyal erhalten und wird dort wieder ausgkommentiert; als
  totes Target wurde er sonst dauerhaft als Alarm schlagen."
- `litellm-liveliness`: "/health/liveliness ist der einzige keyless Endpunkt
  des Gateways, antwortet aber mit application/json - Prometheus kann daraus
  keine Messgroessen bilden (Fehler: unsupported Content-Type). ... Die
  Gateway-Laufzeit wird ueber llm_unit_active{unit=\"litellm\"} ueberwacht
  (siehe scripts/collect-host-facts.sh und config/monitoring/alerts.yml)."
- Zusaetzlich der Schluesselblock `litellm` (/metrics): der Chainguard-Bau des
  LiteLLM-Containers enthaelt kein prometheus-client, /metrics liefert 404;
  mit gueltigem Schluessel 404, ohne 401. Freischaltweg steht im Kommentar
  (eigenes Image mit prometheus-client, Schluessel nur als Secret-Datei).

### Alarmregeln auf die vLLM-Messgroessen umgelenkt

`sglang:*`-Messgroessen existieren auf diesem Rechner nicht; die Regeln sind
samtlich auf die vorhandenen `vllm:*`-Messgroessen umgelenkt
(`config/monitoring/alerts.yml`): `RuntimeNichtErreichbar` (`up{job="vllm"}`,
for 15m wegen Kaltstart), `RuntimeOhneFortschritt`, `VorlaufzeitZuHoch`,
`SchreibrateGering`, `VorhersageWirktNicht`, `KVSpeicherVolllaeuft`. Kein `sglang`
kommt in den Dashboards und Regeln mehr vor (Pruefung: `grep -c sglang
config/monitoring/alerts.yml` liefert 0).

Syntax mit dem mitgelieferten promtool im laufenden Container pruefen:

```bash
podman exec systemd-prometheus promtool check rules /etc/prometheus/conf/alerts.yml
```

### Grafana-Unterpfad (Voraussetzung der oeffentlichen Route)

Der oeffentliche Zugang der Kollegen bedient mehrere Dienste aus einem
Caddy-Serverblock an 443; Grafana sitzt dabei unter `/grafana/`
(`docs/gateway-proxy.md`). Damit login-Seite und Dashboards nicht ungestylt
erscheinen, muss Grafana seine Links und Assets selbst unter diesem Unterpfad
anbieten. Die zwei Einstellungen haengen am Gateway-Namen und liegen deshalb
ausserhalb von Git in `~/.config/llm-infra/grafana.env` (0600): Vorlage ist
`config/grafana.env.example`, erzeugt wird die Datei von
`scripts/60-install-monitoring.sh` (mit dem DNS-Namen aus
`config/gateway-proxy.env`). Das Quadlet `quadlet/grafana.container` bindet sie
als `EnvironmentFile` ein.

Pruefen:

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3000/grafana/api/health   # 200
```

## Status-Seiten und Vorfallsanalyse (neu 2026-11-18)

Drei Grafana-Seiten im Ordner `LLM Infrastructure`, Demo am eigenen Stack und
ohne Umbau auf andere Umgebungen uebertragbar:

| Seite | uid | Zeigt |
|---|---|---|
| Stack-Status: Up/Down | `llm-stack-status` | Ampel je Dienst, Zeitachse wer-wann-down, Grund, ETA, Verfuegbarkeit 24 h, Alarmgeschichte |
| Incident-Analyse (KI-Agent) | `llm-incident-analyse` | offener Vorfall, Phasenverlauf und KI-Befunde (Loki `job="incident"`), Kundenstatus, Ticket-Hinweis |
| Service-Status (Kundenansicht) | `llm-kunden-status` | grosse Statusmeldung ('Stoerung erkannt und in Bearbeitung', 'OFTP-Ausgang: Ausfall, ca. 30 min'), Ampeln, 24-h-Verlauf |

Datenpfad: `scripts/collect-stack-status.sh` (Timer alle 30 s,
`llm-stack-status.timer`) schreibt `stack-status.prom` in den
Textfile-Ordner des node_exporters. Kennzahlen: `llm_service_up`,
`llm_service_info` (Grund), `llm_service_start_time_seconds`,
`llm_service_downtime_estimate_seconds`, `llm_customer_status_info`,
`llm_incident_open`.

Vorfallspipeline (Demo, intern - der externe Versand bleibt bewusst leer,
siehe Abschnitt Alarmkanal): Alarm `DienstNichtErreichbar` -> Alertmanager
Empfaenger `incident-agent` -> Webhook an den Agenten-Container
(`scripts/incident-agent/server.py`, nur im Beobachtungsnetz, kein
Host-Port) -> Ticket in SQLite (`~/.local/share/llm-infra/incident/tickets.db`,
Zugriff per SQL = das "Problemtool" dieser Demo) -> Beweise aus Loki-Logs,
Prometheus-Metriken, Ticket-Historie und Git-Verlauf -> KI-Analyse ueber das
eigene Gateway (Modell `AGENT_MODEL` in
`~/.config/llm-infra/incident-agent.env`) -> Befund zurueck nach Loki
(`job="incident"`) und in die Kunden-Statusdatei. Externe Quellen (Splunk,
Oracle, PostgreSQL-Instanzen, OpenShift, Ticketsystem per MCP) sind Adapter
in `config/monitoring/incident-agent-adapters.json` und standardmaessig
abgeschaltet; fuer Nagios/CHECK-Kommandos antwortet der Agent auf
`GET /health` und liefert ueber `/tickets` die Befunde.

Einrichten: `make incident-agent` (oder `./scripts/80-setup-incident-agent.sh`,
braucht ein laufendes Gateway fuer die Schluesselvergabe). Pruefen:
`./scripts/80-setup-incident-agent.sh --check`. Demo-Alarm durchjagen:
`make incident-agent-demo`. Der Agent liest und schreibt nichts ausserhalb
von `~/.local/share/llm-infra/incident`.

### Plattform- und Containersicht (`llm-plattform`, Datei `14-plattform.json`)

Beantwortet die Fragen, die sonst eine Kubernetes-Plattformseite beantwortet - auf
diesem Rechner als Podman-Entsprechung: **Cluster = Host, Pod = Container, Node =
entfaellt**. Ein Markdown-Panel oben sagt das ausdruecklich und nennt die Messluecken,
damit niemand eine Attrappe fuer eine Messung haelt:

| Kubernetes-Signal | Stand auf diesem Host | Ersatz auf der Seite |
|---|---|---|
| CPU, Speicher und Netz je Container | cAdvisor im Stapel (job `cadvisor`, Unit-Label aus dem Cgroup-Pfad) | Plattform-Seite `llm-plattform`, Zeile Auslastung |
| Neustartgrund je Pod (Event, `LastState`) | fehlt - keine Events | `llm_service_restart_total`, `llm_service_info{reason}` |
| `OOMKilled` je Container | fehlt - kein Attribut | `llm_oom_events_24h` plus `llm_oom_source_available` (Kernel-Sicht, ohne Containerzuordnung) |
| Deployment, Replicaset, Replikate | nicht anwendbar - jede Komponente existiert genau einmal | - |

Reihen: Endpunktsonden (`llm_endpoint_up{endpoint,code}`), Zeitachsen je Komponentengruppe
aus `llm_service_up` (Inferenz; API und Zugang; Chat und Portale; Beobachtung),
Neustarts (Bargauge auf `llm_service_restart_total` plus `increase(...[6h])` -
dieselbe Rechnung wie der Alarm `HaeufigeNeustarts`), OOM-Zahler und
Sichtbarkeitsstatus, Wartungsfenster (`llm_maintenance_info`, gesetzt mit
`scripts/set-maintenance.sh`) und zwei Loki-Logpanels.

Die gespeicherten Explore-links je Fehlerart (ERROR, WARN, timeout, connection refused,
OOM) sitzen in der **Kopfzeile** der Seite, nicht als Paneel-links: Grafana 12 stellte
Paneel-links auf dieser provisionierten Seite nicht dar (im DOM nachweislich null
Anker, Kopfzeilen-links dagegen vorhanden). Fuer die anonyme Ansicht bleiben sie
funktionslos, weil diese Instanz `GF_AUTH_ANONYMOUS_ORG_ROLE=Viewer` mit deaktiviertem
Login-Formular faehrt und schon ein nacktes `/grafana/explore` auf die Startseite
zurueckleitet (geprueft 2026-11-18) - die Links gehoeren damit an die angemeldete
Sicht. Rohe Container-Protokolle ohne Anmeldung zeigt Dozzle.

Die Logselektoren sind gegen die laufende Loki-Instanz geprueft (2026-11-18):
`{job="containerlogs", stack="llm-infra", container=~"$container"}` liefert die
Containerstroeme, die Variable ladt `label_values({job="containerlogs",
stack="llm-infra"}, container)`. Bewusst **nicht** benutzt: `detected_level` - Loki
liefert die Marke zwar in den Abfrageergebnissen, als Label-Selektor gibt der Index
sie aber nicht her (Versuch lieferte null Stroeme). Die Fehlerfilter sind deshalb
Zeilen-Regexe (`level=error`, `warn`, `timed out`, `connection refused`,
`out of memory`). Siehe auch [statusseiten.md](statusseiten.md#telemetrie-inventur-2026-11-18).

### KV-Cache: warum die Anzeige oft ~90 % sagt und sgtop ~40 % { #kvcache }

Beides ist richtig, es sind zwei Messgroessen (gemessen 2026-11-18:
Pool 0.91, effektiv 0.43): `sglang:token_usage` zaehlt nur tatsaechlich
belegte KV-Token (sgtop-Wert, Panel 'Effektive Token-Nutzung'). Der
KV-Pool wirkt dauerhaft fast voll, weil der Radix-Prefix-Cache
loeschbare Token (`sglang:kv_evictable_tokens`) zurueckhaelt, bis neue
Anfragen Platz brauchen - das ist die Recording-Regel `sglang:kv_pool_usage
= (num_used + evictable) / max_total`. Die drei Panels der Reihe
'Speicher und Cache' zeigen beide Seiten plus freie Token; der Alarm
`KVSpeicherVolllaeuft` haengt an der effektiven Serie (`vllm:kv_cache_usage_perc`).

## Bekannte Datengrenzen (bewusst, kein Bug)
| Signal | Wo verfuegbar | Warum |
|---|---|---|
| llm_zfs_*, llm_smart_*, node_zfs_* | nur echter KVM-CachyOS-Host | WSL: kein ZFS, keine nvme-Devs |
| llm_pcie_* | nur echter Host | WSL haengt GPU an dxgkrnl, lspci blind |
| node_cpu_scaling_frequency_hertz | nur echter Host | WSL zeigt keinen cpufreq-Treiber |
| Pennyroyal Warnung "CP delta rule" | - | flashinfer upstream-Fallback, folgenlos |
| Tokenwarnung 262682>262144 | - | Base-Tokenizer-Check vor YaRN-Faktor 2.0, Fehlalarm moeglich; beobachten |

## Fixed 2026-10-08
1. node-exporter schrie 720 Fehler/3h: WSL dubliziert /run/user-tmpfs ->
   `--collector.filesystem.mount-points-exclude='^/run/user(/.*)?$'`.
2. llm_*-Fakten fehlten komplett: Timer war nie installiert -> enabled.
3. Open-WebUI quatschte totes Ollama an -> ENABLE_OLLAMA_API=false.
4. Homepage-Konfig lebte ausserhalb des Repos -> nach config/homepage/
   umgezogen, Quadlet-Mount geaendert (GitOps jetzt konsistent).
5. Grafana-Dashboards 02/04 bekennen ihre WSL-Datengrenze als Hinweis-Panel.

## Beobachtungsliste
- litellm "Malformed API Key" / "No api key passed in." war die Welle
  keyloser Prueflaeufer gegen /health und /metrics (beide master-key-
  geschuetzt). Behoben 2026-10-08: interne Tests auf keyless
  /health/liveliness umgestellt; Scrape-Vorlage dokumentiert. Taucht es
  wieder auf: Loki `job="litellm" |= "Malformed"` nach Client-IP durchsuchen
  und docs/troubleshooting.md#gateway-log-voll-401 no api key passed in --malformed-api-key folgen.
- Alloy meldet nach Container-Recreates kurz "no such container" (selbstheilend).
  Gemessen 2026-11-18: nach jeder Containertloeschung retryt `loki.source.docker`
  die tote ID noch bis zur naechsten Discovery-Aktualisierung (Standard 1 Minute,
  Retry alle 5 Sekunden); der Abbau ist im Journal mit "removing entry from
  positions file" belegt. Kein Handeln noetig — ausser der Betreiber moechte
  das Experimentier-Churn der sglang-Container reduzieren.
- Prometheus-Job `grafana` war nach der Unterpfad-Umstellung down (301 auf die
  oeffentliche Adresse, x509 der Caddy-CA). Behoben 2026-11-16: `metrics_path:
  /grafana/metrics` im Job, damit der Scrape im Containernetz bleibt. Beleg im
  Abschnitt "Prometheus: neue Jobs und zwei bewusst auskommentierte".

## Beschraenkungen des rootless Beobachtungsstapels (Stand 2026-11-18)

* node_exporter sieht rootless keine Host-Netzwerkschnittstellen
  (`node_network_*` nur Container-veth); dafuer existiert bewusst kein Panel.
* cAdvisor kann rootless keine Container-Network-Series liefern; die
  Plattform-Seite zeigt CPU/RAM je Unit. OOM-Ereignisse (`oom_event`) bleiben
  leer (`/dev/kmsg` nicht zugaenglich) - OOM-Faelle laufen ueber das
  systemd-Journal und die Vorfallspipeline.
* Die Runtime `qwen38-rc2` laeuft ausserhalb von Quadlet und erhaelt daher
  kein `unit`-Label; ihre Kennzahlen kommen aus job `vllm` und gpu-exporter.
* cAdvisor-Flags `--pid=host --cgroupns=host` erlauben Lesezugriff auf alle
  Host-Prozessstatistiken; Secret-Werte sind durch `kernel.yama.ptrace_scope=1`
  abgeschirmt. Bewusst in Kauf genommen, siehe dazu docs/COMPLIANCE.md.

## HP-Subknoten (192.168.0.93)

`scripts/78-setup-hp-subnode.sh` bindet HP als Subknoten an den Hub an
(idempotent, `--check` prueft nur):

- **Exporter** (ufw faerbt Ports nur aus `192.168.0.0/24` frei, P16 scrapt):
  node-exporter `:9100`, gpu-exporter (nvidia-smi, CDI) `:9835`,
  postgres-exporter `:9187` (pg19-lab01), oracle-exporter `:9161`
  (ora21c-lab01/PDB EDILAB). Die DB-Exporter laufen `Network=host` und
  verbinden sich ueber die auf Loopback veroeffentlichten DB-Ports (55432/1521)
  der separaten rootful-Podman-Instanz `/srv/podman/storage/ora2pg-cachyos-lab`.
- **Dozzle-Agent** `:7007`: P16s Dozzle verbindet sich per
  `DOZZLE_REMOTE_AGENT=192.168.0.93:7007` (siehe `quadlet/dozzle.container`,
  `/data`-Volume fuer UI-verwaltete Hosts). Der angezeigte Name "HP" kommt
  von `DOZZLE_HOSTNAME` im Agent-Quadlet - v8.14.7 kennt kein
  `endpoint|name`-Schema (das ist aelter als die aktuelle Doku-Seite).
- **Alloy** (`config/monitoring/alloy-hp.alloy`): Container-Logs (Podman-Socket)
  + Benutz-Journal von `qwen4-basalt-hp` -> Hub-Loki `192.168.0.203:3100`,
  Labels `stack=llm-infra`, `host=hp`.
- **DB-Monitoring-Nutzer**: `pgexporter` (pg_monitor) und `ora_exporter`
  (PDB, SELECT_CATALOG_ROLE) mit Zufallspasswoertern; DSNs in
  `~/.config/llm-infra/hp-db-exporters.env` (0600, nie in Git).
- **P16-Seite**: `prometheus.yml`-Jobs `hp-node/hp-gpu/hp-postgres/hp-oracle`
  (`systemctl --user reload prometheus.service` nach Deploy).

Quadlets werden zur Laufzeit in `~/.config/containers/systemd/` erzeugt
(Hostmuster wie `70-setup-hp-mcp-forwarders.sh`); Bildpinse kommen aus
`versions.lock`. Bekannte Grenze: `qwen4-basalt-hp` `/health` bleibt 200, auch
wenn die Engine tot ist (siehe Memory-Note `beob-2026-12-12-basalt-engine-dead-window`).
