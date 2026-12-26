Zuletzt gesichert: 2026-12-26T19:21:38+01:00 durch `scripts/session-checkpoint.sh`

# Arbeitsstand und Uebergabe (2026-11-17)

**Diese Seite ist der Fortsetzungsanker.** Wenn eine Sitzung abreisst, der
Rechner neu startet oder ein anderer Agent uebernimmt: hier steht, was gilt.
Regel aus `AGENTS.md`: Nach jedem abgeschlossenen Schritt
`./scripts/session-checkpoint.sh` (aktualisiert diese Seite, committet, pusht).
Das Repository ist das Backup.

## 1. Was gilt jetzt (Stand 2026-11-17, Beweis-Befehle am 2026-11-17 erneut bestaetigt)

* Gesamtpruefung des Beobachtungsstapels am 2026-11-18: alle 14 Einheiten aktiv
  und autostart-faehig, alle Prometheus-Ziele up, Dozzle- und Alloy-Pipeline
  live belegt, Gateway- und Portal-Checks gruen. Zwei Korrekturen: Alloy erhaelt
  `--disable-reporting` im Exec (kein DNS/Egress zu stats.grafana.org, das Bild
  spamte das Journal; Begruendung in `docs/monitoring.md`), und `scripts/doctor.sh`
  Pruefpunkt 15 erwartet fuer die Dozzle-LAN-Route jetzt 200 statt 401 - die
  Anmeldungsfreiheit ist Betreiberentscheidung vom 2026-11-17, die Pruefung war
  veraltet. Doctor meldet danach 0 Fehler.
* Zweite Welle Observability (2026-11-18): drei Statusseiten (Betrieb,
  Hotline, Kunde), Plattform-Seite, sgtop-Spiegel und GPU-Deep-Dive sind
  provisioniert; Vorfallsagent mit Zustandsmaschine (Meldefrist statt
  erfundener ETA, KI nur mit Zuversichtsstufe, Problemrecord-Entwurf mit
  Freigabe) laeuft als `llm-incident-agent`; 29 Alarmregeln inkl.
  Endpunkt-/OOM-/Neustart-Alarme. Runbook und Telemetrie-Inventur:
  `docs/statusseiten.md`. Abnahme: `make status-qualitaet`
  (Screenshots nach `docs/screenshots/`). Wartungsfenster:
  `./scripts/set-maintenance.sh start|end`.
* Repo-Wurzel ist `/srv/work/llm-infra-setup` (nicht mehr `~/work/...`).
  Die Arbeiten des Tages sind in Themen-Commits gesichert (`git log --oneline -8`);
  der Fortschritt liegt damit in Git und ist nicht nur lokal vorhanden.
* Der Chat haelt einen **eigenen** Gateway-Schluessel (Alias `open-webui`, nie den
  Master): Aussteller ist `chat_service_key()` in `lib/secrets.sh`, Speicher ist
  `~/.config/llm-infra/gateway-proxy/issued-keys.txt`, Dreh und Revoke laufen ueber
  `scripts/71-gateway-keys.sh`. `scripts/doctor.sh` Pruefpunkt 16 ueberwacht genau das
  und schlaegt fehl, wenn der Master wieder im Chat landet. Chat ueber die Oberflaeche
  Ende-zu-Ende gemessen (HTTP 200, angezeigte Antwort). Gateway-Eigenmetriken fehlen
  weiterhin bewusst (Image ohne `prometheus-client`), Lebensdauer ueber
  `llm_unit_active`.
* Erste Sicherung existiert: `./scripts/backup.sh` legt ein Archiv unter
  `state/backups/` an (Konfiguration, `pg_dump`, Zustandsordner, Manifest mit
  Pruefsummen); ansehen mit `./scripts/restore.sh --list`. Das Skript endet bei
  fehlenden Teilen mit Rueckgabewert 1 und naechstem Befehl — ein Lauf mit 0 bedeutet
  also wirklich vollstaendig. Nicht enthalten (bewusst): Grafanas Ausfuhrordner
  `png/csv/pdf`.
* Autostart folgt der Unit-Datei (`WantedBy=`): die Referenz-Unit `pennyroyal.container`
  hat keins und nimmt beim Login kein zweites Bild auf die Grafikkarte; starten ist
  Betreiberaktion (`systemctl --user start pennyroyal.service`). Pruefen: `ls -l
  ~/.config/containers/systemd/default.target.wants/` - dort muss nur die laufende
  Laufzeit-Unit stehen (`flash-next.container`).
* Uebernahme der Laufzeit unter `flash-next.service` ist vorbereitet und wartet auf
  Leerlauf: `llm-runtime-takeover.timer` misst alle 10 Minuten und meldet
  `state/runtime-takeover/bereits.txt`. Ansehen: `./scripts/takeover-when-idle.sh
  --status`; ausfuehren: `./scripts/apply-runtime-unit.sh --takeover` (bricht bei
  laufenden Anfragen ab, zweifach geprueft). Rueckweg: `state/runtime-restore-flash-next-v3.sh`.
* Beide Waechter sind installiert und laufen: `llm-litellm-watchdog.timer`
  (5 Minuten, startet nur `litellm.service`) und `llm-runtime-watchdog.timer`
  (60 Sekunden, **warnt nur** - `PENNY_WATCHDOG_RESTART=0`). Beide fragen die Zahl
  laufender Anfragen jetzt beim Weiterleiter (`vllm:num_requests_running`) und
  verschieben bei fehlender Zahl, statt zu raten. Arztlauf-Pruefpunkt 17 prueft,
  ob die Timer eine naechste Laufzeit haben.
* Alarmierung ist entschieden: **ohne Empfaenger** (Betreiberentscheidung 2026-11-16).
  ntfy und E-Mail bleiben vorbereitet und auskommentiert; Begruendung und Umschaltweg
  in `docs/monitoring.md#alarmkanal`.
* Die Inferenz-Laufzeit bekommt eine Unit aus dem Repo: `scripts/76-setup-runtime-unit.sh`
  nimmt den laufenden Container auf (`config/runtime/flash-next.spec`: 53 Umgebungs-
  variablen, 65 Schalter, 7 Geraete, 5 Ordner, 3 Obergrenzen) und erzeugt daraus
  `quadlet/flash-next.container`. Spec und Laeufer muessen uebereinstimmen: bei
  Bild- oder Schalterzahlabweichung bricht die Uebernahme ab und nennt den
  Aufnahmefall. Spec-Aufnahme bei Aenderungen am Container nicht vergessen.
* Inferenz-Laufzeit ist der unmanaged Container `flash-next-v3` (vLLM) mit
  API nur auf `127.0.0.1:30000`. Es gibt auf diesem Rechner KEIN Pennyroyal;
  `config/host.env` (`RUNTIME_CONTAINER=flash-next-v3`, `RUNTIME_UNIT=` leer,
  `RUNTIME_PORT=30000`) ist die kanonische Ansprache fuer Pruefskripte.
  Metriken stellt die Repo-Unit `llm-vllm-forwarder.service` auf Port 30001
  bereit (`scripts/73-setup-vllm-forwarder.sh`); sie bindet Loopback und die
  Host-Adressen, weil rootless pasta die Host-Loopback nicht an Container
  durchreicht (`docs/runtime.md`). Die auswaertige `luni-vllm-pub.service` ist
  retired: `~/.config/systemd/user/luni-vllm-pub.service.retired-20261116`.
* Gateway: `litellm` v1.105.0, nur `127.0.0.1:4000`, 13 Modelle in
  `config/litellm.yaml`. `chatgpt/gpt-6-luna` ist ausgelassen: Das Token unter
  `~/.config/llm-infra/chatgpt-tokens/auth.json` ist eine reine Merkdatei
  (nur `device_code_requested_at`), der ungebundene OpenAI-Device-Code-Flow
  verhinderte sonst die Bindung von :4000. Faellkette laeuft als zwei Stufen
  `qwen3.8-flash-next -> bonsai-2-27b`.
* Oeffentlicher Zugang der Kollegen: ausschliesslich Port 443 des
  Azure-Gateways `edipoc-gateway.westeurope.cloudapp.azure.com` (20.73.54.102)
  ueber die verwaltete `llm-reverse-tunnel.service` + Caddy auf der VM.
  Gemessen: `/health/liveliness` 200, `/v1/models` 401, `/` 401, `/grafana/`
  401 (DNS wie Roh-IP). Basic-Auth-Personen: owner, thomas, martin, johannes,
  holger. Persoenliche Gateway-Schluessel: `scripts/71-gateway-keys.sh`.
  Die alte unverwaltete `reverse-tunnel.service` ist gestoppt, deaktiviert und
  liegt wiederherstellbar unter
  `~/.config/systemd/user/reverse-tunnel.service.retired-20261116`.
  Doku: `docs/gateway-proxy.md`.
* Lokaler HTTPS-Zugang ueber Namen (2026-11-16): Container
  `llm-proxy` (Caddy; Netz `llm-observability`, bei aktivem LAN zusaetzlich
  `llm-inference`; Veroeffentlichung `127.0.0.1:443` plus LAN - siehe naechster Punkt) bedient
  `https://homepage.localhost/` (Portal) und `https://grafana.localhost/grafana/`
  (Grafana ohne Anmeldung, Unterpfad bleibt). Generator
  `scripts/74-setup-local-proxy.sh` (`make local-proxy`, `--check`,
  `--ca-import`, `--render` fuer `make drift`), Vorlage
  `config/proxy/Caddyfile.template`, Quadlet `quadlet/llm-proxy.container`.
  Caddy-CA im Systemtrust verankert; Kernelgrenze
  `net.ipv4.ip_unprivileged_port_start=443` ueber
  `/etc/sysctl.d/99-llm-infra-local-proxy.conf` (sudo, reversibel).
  Grafana anonym+einbettbar via `~/.config/llm-infra/grafana.env` (Generator
  `scripts/60-install-monitoring.sh`); dazu entfiel die
  `Environment=GF_AUTH_ANONYMOUS_ENABLED=false`-Zeile in
  `quadlet/grafana.container` (podman: `--env` schlaegt `--env-file`).
  Gemessen: beide Namen 200 ohne `-k`, `d-solo?panelId=2` 200 ohne Cookies
  (alle fuenf Dashboards), oeffentlich weiterhin `/grafana/` 401 und
  `/v1/models` 401. Doku: `docs/operations.md`, `docs/status.md`.
* Beobachtung: Alertmanager laeuft (127.0.0.1:9093), Prometheus meldet ihm
  die Regeln, Versandkanal bewusst noch zu. Alloy sammelt jetzt auch
  `flash-next-v3` ueber das Journal (`/var/log/journal` read-only, Alloy
  lauscht auf `0.0.0.0:12345`). Alle Alarmregeln und Dashboards sind von
  `sglang:*` auf die vorhandenen `vllm:*`-Messgroessen umgelenkt;
  Dashboard-Stand 2026-11-17: 120 Panel-Abfragen (`grep -o '"expr"' ... | wc -l`),
  `validate.sh` meldet keine leeren Panels mehr; Browser-Pruefung 2026-11-16: 89
  Panelfelder, 8 ohne Daten (allein ZFS/ARC/PLE in `04-speicher.json` - dieser
  Rechner hat nichts davon). Grafana haengt wegen des oeffentlichen
  Unterpfads an `~/.config/llm-infra/grafana.env`
  (`GF_SERVER_ROOT_URL=.../grafana/`, `GF_SERVER_SERVE_FROM_SUB_PATH=true`).
* Wiki: `wiki.service` liefert `http://127.0.0.1:3003/` (200),
  `wiki-rebuild.timer` laeuft alle 30 Minuten, `site/.built-sha` gleicht HEAD.
* Portal: `homepage.service` laeuft auf dem in `versions.lock` gepinnten
  Digest `ghcr.io/gethomepage/homepage@sha256:3e38fe78…` (Tag v2.6.0) -
  gemessen 2026-11-16: `--check` rc=0, `https://homepage.localhost/` 200,
  alle 16 `/icons/<datei>` 200, Playwright-Netzliste 0 externe Anfragen
  (kein `cdn.jsdelivr.net`). Erst 2.6.0 kennt Tabs: die sechs Gruppen aus
  `config/homepage/settings.yaml` (Dashboard, LLM, INFRA, SYSTEM, BETRIEB,
  TOOLS) sind gemessen klickbar (Screens `/tmp/qa/screens/portal-260-*.png`).
  Der Installer rollt die Unit jetzt ueber `lib/units.sh` aus; vorher
  installierte `scripts/60-install-homepage.sh` die Unit nie nach
  `~/.config/containers/systemd`, der Live-Container hing dadurch auf
  v2.4.0 fest. Beweise: `CHANGELOG.md`, `docs/status.md`.
* LAN-HTTPS fuer den Windows-Arbeitsplatz (2026-11-17, offene Aufgabe aus
  `.omo-work/todo-local-llm-network.md`): derselbe Caddy (`llm-proxy`) bedient
  jetzt `https://homepage|grafana|littlem|llm-direct|dozzle|direct-llm.cachyos-x8664/`
  auf `192.168.0.198:443` und bleibt auf `127.0.0.1:443`; unbekannte Namen laufen
  in eine Fallback-Site (403). Backend-Ports bleiben geschlossen mit Ausnahme
  des bewusst im privaten Kabel-LAN erreichbaren vLLM-Weiterleiters auf 30001.
  Konfiguration steht in `config/host.env` (`LAN_BIND_IPS`, `LAN_DOMAIN`);
  Dozzle und `direct-llm` sind ohne Anmeldung nur im vertrauenswuerdigen
  privaten LAN erreichbar. LiteLLM-Schluessel gelten weiterhin fuer
  `littlem` und `llm-direct`.
  Gemessen: alle Adressen wie erwartet, `direct-llm` liefert die Modelliste,
  ueber `littlem` ein echter `chat/completions`-Durchlauf mit
  `qwen3.8-flash-next`, Loopback unveraendert, `--check` rc=0. Doku:
  `docs/operations.md` (LAN, Windows 11, Rueckbau, Fehlerbilder,
  Tunnel-Lebensdauer), `docs/status.md`. Die Windows-Abnahme ist in
  `handover/WIN-LAN-REPORT-2026-11-17.md` dokumentiert; die Browserwarnung wurde
  nicht unabhaengig beobachtet.
* Review-Runde 2026-11-17 (vier Gegenpruefer auf der lokalen Modellplatte):
  drei stille Defekte gefixt und gemessen - (a) der Proxy lud nach
  `write_if_changed` weiterhin die alte Caddyfile (Einzel-Datei-Bindung folgt
  keinem Inode-Wechsel, der Reload lief ins Leere); der Generator prueft jetzt
  die laufende Fassung im Container und rollt bei Bedarf neu, `--check` meldet
  die Abweichung, (b) Prometheus bekam kein `ExecReload` und montierte die
  Konfiguration als Einzeldateien (neu: Ordner `/etc/prometheus/conf`, Reload
  ueber `systemctl --user reload prometheus.service`), (c) Grafana warf
  LAN-Besucher per 301 auf `grafana.localhost` zurueck (Location wird jetzt auf
  den Namen der Anfrage gesetzt). Dazu: Metrikziel `caddy` (AGENTS.md-Regel,
  10 Serien), Gegenprobe "falsches Passwort" und vier zusaetzliche
  Loopback-Hafen in `--check`, `--ca-export` mit Fingerabdruck, Weiterleiter
  bindet nur noch die bevorzugte Standard-Route (WLAN zu), `loginctl
  enable-linger` gesetzt (der Benutzermanager startet damit ohne
  Desktop-Anmeldung), Doku-Deckung `docs/en/` neu, HANDOFF-Punkte 5-8
  entstaubt. Offen: Nr. 20 (DHCP-Festlegung), Nr. 21 (Router-DNS).
* Verifizierter Einzelzustand mit den Beweis-Befehlen: `docs/status.md`.

## 2. Was ist offen

- **Laufzeit ohne Unit (wichtigster offener Punkt, Stand 2026-11-18 aktualisiert):**
  der Inferenz-Container `qwen38-rc2` (Bild
  `docker.io/lmsysorg/sglang:nightly-dev-cu13-20261117-25c1c439`, per `podman run
  --net=host` gestartet) wird von keiner Unit verwaltet; `versions.lock` und
  `config/host.env` beschreiben jetzt genau diesen Bestand (zuvor: veraltete
  vLLM-Angaben). Zwei offene Entscheidungen des Betreibers:
  1. Unit-Stellung: `./scripts/76-setup-runtime-unit.sh --import-from-container`
     (danach `apply-runtime-unit.sh`, bricht bei laufenden Anfragen ab) - sonst
     fehlt das Modell nach jedem Neustart, weil nur `--restart unless-stopped` hilft.
  2. Bindung: sglang lauscht mit `--host 0.0.0.0` auf allen Interfaces an Port
     30000, nicht nur an der Loopback wie dokumentiert; der einzige Schutz ist der
     bewusst freie Schluessel. Empfehlung: beim naechsten planbaren Neustart auf
     `--host 127.0.0.1` stellen und nur den Weiterleiter (30001) ins Netz lassen.
  Die Referenz-Unit `flash-next.service` steht seit 2026-11-17 auf failed; sie ist
  nur Rueckfall, kein Betriebszustand.
- **Review-Welle 2026-11-18 (zwei Agenten je Pod) - Restrisiken nach Abschluss:**
  unveraendert bewusst: Dozzle-LAN ohne Anmeldung, Alertmanager ohne Empfaenger,
  Incident-Endpunkte `/webhook` und `/replay` ohne Token (nur in den beiden
  Stack-Netzen erreichbar), uvicorn `--forwarded-allow-ips '*'` (Loopback-Publish),
  cAdvisor `--pid=host` (Secret-Lesen durch yama ptrace_scope=1 abgeschwaecht),
  veraltete Docker-Discovery-Ziele in Alloy (Journal-Schiene ist der Lehrpfad).
  Betreiberentscheidung offen: PostgreSQL 16.4 -> aktuelles 16.x (Neustartfenster),
  Open WebUI v0.11.4 -> v0.13.x, GPU-Kuehlung (86 Grad unter Last bei 88-Grad-Schwelle).
  Kleine Reste: Prometheus-Token im Beobachtungsstapel ist der Master-Key (statt
  read-only Virtual-Key), Phasenliste des Incident-Agenten nennt zwei nie vergebene
  Zustande, LAN-Name `littlem` bleibt als Alias neben `llm-direct` Bestandsschutz.
- **Anleitung wieder bedient (2026-11-16, gemessen):** die TOOLS-Kachel zeigte auf
  `https://homepage.localhost/anleitung/`, ohne dass jemand die Seite auslieferte.
  Sie liegt jetzt als `config/proxy/site/anleitung/index.html` im Repo, haelt den
  Windows-Schnellstart aus dem alten Bestand (`luni-llmops-linux`, Zweig
  `fix/homepage-local-recovery`) und den Betriebsteil, und wird von Caddy unter
  `/anleitung/` bedient. Gemessen: `200`, Kachelklick oeffnet `_blank` mit `200`.
- **`check-drift.sh` aendert den Baum nicht mehr (2026-11-16, gemessen):** die Pruefung
  liess die Generatoren im Arbeitsverzeichnis laufen und verglich dann mit `git diff`
  - derselbe Eingriff, den sie melden soll. Nach jedem `make drift` lag eine
  geaenderte `quadlet/pennyroyal.container` im Baum, und ein `git add` darauf haette
  unbeaufsichtigt die Generatorfassung unterschrieben. Genau das ist passiert: Commit
  `88a95c8` brachte das Upstream-Bild `ghcr.io/jpezzulli/sglang-rtxpro6000:v2.5.3`
  statt der Fork-Fassung des Betreibers ins Repo; zurueckgenommen in `093e2bf`
  (Stand `e9085c6`). Heute laufen die Generatoren in einer weggeworfenen
  `git worktree`-Kopfe, und die Drift-Kapsel in `lib/units.sh` (`LLM_DRIFT=1`)
  verhindert Installation, `daemon-reload` und Starts - auch bei Generatoren, die
  `systemctl` direkt aufrufen. Gemessen nach dem Umbau: `make drift` schlaegt weiter
  rot an fuer die bekannte Pennyroyal-Abweichung, das Arbeitsverzeichnis bleibt
  unbearbeitet, Unit-Verzeichnis und Container unveraendert. `--restore` ist
  weggefallen (nichts mehr zurueckzuholen).

*Nummernhinweis: Die Liste fuehrt die Nummern 1-8 und 15-20; 9-14 sind in frueheren
Runden erledigt entfallen. Die Nummern bleiben als Referenzanker stabil (Verweise
wie "Nr. 18" gelten weiter).*

1. Nach jeder Aenderung sichern: `./scripts/session-checkpoint.sh "kurze Notiz"`
   (AGENTS Grundregel 0; prueft, committet, pushed).
2. Alarmkanal waehlen und eintragen: `docs/monitoring.md#alarmkanal`
   (ntfy ohne Konto oder SMTP; danach `systemctl --user restart alertmanager.service`).
3. Oeffentliche Browser-Pruefung des Grafana-Zugangs steht aus: dafuer braucht
   es ein Basic-Auth-Passwort. `team-users.txt` enthaelt nur bcrypt-Hashes, die
   Klartexte kennt nur der Betreiber. HTTP-seitig ist die Kette gemessen
   (401 ohne Zugang, 200 auf `/health/liveliness`, Tunnel-Forward 4000/3000/3002).
4. Falls Luna gewollt ist: Geraetelogin durchfuehren (echtes Token unter
   `~/.config/llm-infra/chatgpt-tokens`), danach `./scripts/60-install-gateway.sh`
   erneut ausfuehren.
5. Altbestand in den Docs, ausserhalb der heutigen Sechserliste: `docs/install.md`
   (zeigt noch `~/work/llm-infra-setup` als Pfad, Zeilen 10-11), `docs/performance.md`
   (acht sglang-Formulierungen, drei Befehle auf `127.0.0.1:8001`),
   `docs/troubleshooting.md` (ein sglang-Verweis). Der README ist inzwischen sauber
   (kein 8001, kein `~/work`-Pfad; die Zahlentabelle ist als Stand 2026-10-02
   ausgewiesen); die Zweckzeile in `AGENTS.md` kennzeichnet Pennyroyal/SGLang
   inzwischen ausdrücklich als Referenz. Nachziehen in einer eigenen Runde.
6. **Pennyroyal-Ausnahme in `check-drift.sh` aufloesen.** Die Betreiberentscheidung
   vom 2026-11-16 ist gefallen (siehe `docs/status.md`, Abschnitt "Pennyroyal-Abweichung"):
   der Fork `localhost/flash-next-sm120:serving` bleibt die committete Wahrheit, und
   `make drift` ist gruen **ueber die dokumentierte Ausnahmeliste** in
   `scripts/check-drift.sh`. Offen ist nur noch das Aufloesen: Fork-Werte (Bild,
   `Ulimit`-Deckel, Modellpfad, Start-Gate) in `scripts/50-install-pennyroyal.sh`
   eintragen, dann kann die Ausnahme leer. Die Unit laeuft hier nicht.
   Naechster Befehl: `make drift` (meldet die Ausnahme mit Statistik und Aufloeseweg).
7. **Erledigt 2026-11-16: Chat-Konto existiert und haelt einen eigenen Schluessel.**
   Das erste Konto ist angelegt (`scripts/64-setup-open-webui-account.sh`, Zugangswert
   in `~/.config/llm-infra/credentials.txt` 0600); gemessen 2026-11-17:
   `./scripts/64-setup-open-webui-account.sh --check` meldet "Konto vorhanden und
   Anmeldung erfolgreich", die Playwright-Pruefung der Chat-Antwort ist bestanden
   (siehe `docs/status.md`, Abschnitt Chat). Der fruehere Zustand "kein Konto" ist
   damit gegenstandslos. Naechster Befehl: `./scripts/60-install-open-webui.sh --check`.
8. Waechter- und GitOps-Timer: `llm-runtime-watchdog` und `llm-litellm-watchdog`
   sind installiert und laufend gemessen (doctor Pruefpunkt 17, 2026-11-17:
   beide Timer mit naechstem Lauf); offen bleiben `llm-crashguard` und
   `llm-infra-gitops` - bei Bedarf ueber die `--install`-Pfade der jeweiligen Skripte.

15. **Erledigt 2026-11-16: Portal-Symbole und Tabs laufen lokal.** Das Portal
    laeuft digest-pinnt auf v2.6.0 (`versions.lock`), die sechs Tabs aus
    `config/homepage/settings.yaml` sind gemessen klickbar, und die Symbole
    liegen versioniert unter `config/homepage/icons/` und werden dateiweise
    read-only nach `/app/public/icons/` eingebunden: alle 16 Dateien
    liefern 200, die Playwright-Netzliste zaehlt 0 Anfragen an
    `cdn.jsdelivr.net` oder andere externe Hosts. Der fruehere Stand dieser
    Nummer (v2.4.0 ohne lokale Symbolaufloesung, tote PNGs unter
    `config/homepage/public/icons/`) ist damit gegenstandslos; Beweise in
    `CHANGELOG.md`, `docs/status.md` und `/tmp/qa/playwright-network.json`.
    Naechster Befehl: `./scripts/60-install-homepage.sh --check`.
16. **Grafana-Wurzeladresse ist jetzt der lokale Name.** Eine Instanz kann nur
    eine `GF_SERVER_ROOT_URL` haben; sie zeigt auf
    `https://grafana.localhost/grafana/` (Betreiberauftrag: lokaler Zugang ohne
    301 auf Azure). Der oeffentliche Zugang bleibt durch Basic-Auth geschuetzt
    (gemessen 401 auf `/grafana/` und `/v1/models`), aber absolute Links der
    ausgelieferten Seiten zeigen auf `grafana.localhost` - fuer Eingeloggte ausserhalb
    des Rechners brachen damit Assets. Optionen: Gateway-Caddy eine zweite
    `grafana.localhost`-Site geben und Einwahl-Rechnern eine Hosts-Zuordnung
    mitgeben, oder eine zweite Grafana-Instanz fuer den oeffentlichen Weg. Naechster
    Befehl: mit einem Zugangsschluessel
    `curl -u person https://edipoc-gateway.westeurope.cloudapp.azure.com/grafana/`
    ziehen und die Link-Ziele im HTML zaehlen, bevor entschieden wird.
17. **Erledigt 2026-11-17: `make drift` ist wieder gruen.** Die ausstehenden
    generierten Dateien (`quadlet/llm-proxy.container`, `quadlet/homepage.container`)
    sind committet, die Pruefung laeuft wieder auf dem Stand "nur die bekannte
    Pennyroyal-Abweichung". Generator fuer den Proxy ist
    `scripts/74-setup-local-proxy.sh`, die Werte stammen aus `config/host.env`.
    Naechster Befehl bei Veraenderungen: `./scripts/74-setup-local-proxy.sh --plan`
    vor `make local-proxy`, danach `make drift`.
18. **Abgeschlossen 2026-11-17: LAN-Zugang am Windows-PC.** Ethernet-DNS wurde
    auf `192.168.0.198` gesetzt, der Caddy-Root-Fingerprint geprueft/importiert
    und alle Routen erfolgreich getestet. `direct-llm/v1/models` liefert ohne
    Key HTTP 200; `littlem` und `llm-direct` liefern mit dem vorhandenen
    Prozess-Schluessel HTTP 200. Fuer Windows-curl war `--ssl-no-revoke` noetig;
    der erste Lauf endete mit Exitcode 35. Browserwarnung/Cache wurden nicht
    unabhaengig geprueft. Vollstaendige Messung:
    `handover/WIN-LAN-REPORT-2026-11-17.md`.
19. **Abgeschlossen 2026-11-17: vertrauenswuerdiges Kabel-LAN ist die
    Zugangsgrenze.** Port 30001 und `direct-llm` liefern die Modell-API dort
    ohne Zugangswerte; direct-llm wurde so ausgerollt und geprueft. Der
    Weiterleiter bindet nur die Adresse der bevorzugten Standard-Route; die
    WLAN-Adresse ist nicht gebunden. Loopback plus Podman-Gateways blieb
    technisch nicht ausfuehrbar (Messung und Begruendung: `docs/runtime.md`).
    Bei Erweiterung des Netzes muss die Bindung neu bewertet werden.
20. **LAN-Bindung gegen DHCP-Wechsel sichern (Betreiberentscheidung).** Aendert
    der DHCP die Adresse des Hosts, ist `llm-proxy.service` nicht mehr startbar
    (`pasta: Cannot assign requested address`) und reisst auch
    `127.0.0.1:443` mit - der Arzt meldet es, reparieren kann er es nicht.
    Empfehlung: DHCP-Reservierung am Router fuer `192.168.0.198`; sonst nach
    jedem Adresswechsel `LAN_BIND_IPS` in `config/host.env` nachziehen und
    `./scripts/74-setup-local-proxy.sh` laufen lassen. Zu pruefen nach einem
    Neustart: `./scripts/doctor.sh` (Pruefpunkt "Lokaler Zugang ueber Namen").
21. **Router-DNS eintragen (ein Handgriff ausserhalb dieses Repos).** Die Zone
    dafuer ist gebaut und ausgerollt: `scripts/75-setup-local-dns.sh` schreibt
    `/etc/llm-infra/dnsmasq/lan-zone.conf` und haengt sie dem Paket-Dienst per
    Drop-in an. Gemessen: sechs Namen zeigen auf `192.168.0.198`, fremde Anfragen
    bleiben leer (kein offener Resolver), gehorcht wird nur auf
    `192.168.0.198:53`, `--check` rc=0. Traegt der Router `192.168.0.198` als DNS
    ein, entfaellt auf jedem Geraet der hosts-Eintrag aus Nr. 18. Pruefen vom
    Geraet: `Resolve-DnsName homepage.cachyos-x8664`. Zuruecknehmen:
    `./scripts/75-setup-local-dns.sh --remove`.

## 3. Welche Befehle braucht der naechste Leser

```bash
cd /srv/work/llm-infra-setup

# Lagebild
./scripts/doctor.sh                                  # nennt zu jedem Punkt den naechsten Befehl
./scripts/healthcheck.sh
./scripts/session-checkpoint.sh --status

# oeffentlicher Zugang
./scripts/70-setup-gateway-proxy.sh --check
./scripts/70-setup-gateway-proxy.sh --status
./scripts/71-gateway-keys.sh --list

# LAN-Zugang (Windows-Arbeitsplatz)
./scripts/74-setup-local-proxy.sh --check    # alle LAN-Namen, Basic-Auth, Loopback-Ausschluss
./scripts/74-setup-local-proxy.sh --status   # Unit, Listener, Netze, LAN, CA
./scripts/74-setup-local-proxy.sh --print-hosts  # hosts-Zeile fuer den Windows-PC

# Beobachtung
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9093/-/ready
curl -s 'http://127.0.0.1:9090/api/v1/targets' | python3 -c 'import json,sys;[print(t["labels"]["job"],t["health"]) for t in json.load(sys.stdin)["data"]["activeTargets"]]'
./scripts/60-install-monitoring.sh --check
./scripts/80-setup-incident-agent.sh --check    # Vorfallsagent (Status-Seiten)
make incident-agent-demo                        # Beispielalarm durch die Pipeline

# Laufzeit und Gateway
podman ps --filter name=flash-next-v3
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:30000/health
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:4000/health/liveliness
```

## 4. Historische Notizen (unveraendert uebernommen)

Die Mikronotizen 2026-10-02 bis 2026-10-09 (Tuning-Runden, Profile,
Messprotokolle der WSL-Zeit) sind unveraendert im Git-Verlauf:
`git show HEAD:docs/HANDOFF.md`. Hier steht noch der komplette Uebergabeblock
vor der CachyOS-Neuinstallation, weil seine Fakten (Modell-Backup auf externer
SSD, Speicherbefund) ausserhalb des Git-Verlaufs sonst nirgends stehen.

### Handover vor CachyOS-Neuinstallation (2026-10-11)

Die laufende Infrastruktur wurde vor der Neuinstallation angehalten:
`systemctl --user stop pennyroyal.service`. LiteLLM-/Hermes-Konfiguration,
Gateway-Fallback und die lokalen Änderungen liegen im Git-Repository.

#### Bewiesenes Routing

Hermes ist auf `qwen3.8-flash-next` ueber `http://127.0.0.1:4000/v1`
konfiguriert. Als Pennyroyal zuvor nicht startete, lieferte eine direkte
LiteLLM-Anfrage mit diesem Alias `model: gpt-6-luna`; Ursache war die bewusst
konfigurierte Kette `qwen3.8-flash-next -> bonsai-2-27b -> gpt-6-luna`.
Nach erfolgreichem Pennyroyal-Start lief dieselbe Probe ueber LiteLLM mit
`model: qwen3.8-flash-next`.

#### Speicherbefund und offene Korrektur

Der Rechner hat 197,5 GB RAM (188 GiB). Der fruehere Startfehler war
Host-RAM, nicht VRAM:

```text
ValueError: Not enough host memory available. Requesting 26.56 GB but only have 25.34 GB free. Please reduce the size of the hierarchical cache.
```

Das war kein cgroup-Limit (`MemoryMax=infinity`). Beim Ladepeak lagen laut
systemd 133,5 GB Prozess-RAM und 1,1 GB Swap-Peak an; die RAM-PLE-Konfiguration
und der Modell-Lader liessen in diesem Moment nur 25,34 GB fuer den HiCache
uebrig. `free` zeigte spaeter 197,5 GB total, 67,4 GB `MemAvailable`, davon
10,8 GB wirklich frei und 81,2 GB Page Cache. Linux-Cache ist reclaimable,
aber SGLang prueft den akut freien Host-Pool und reserviert nicht einfach
gegen den gesamten theoretisch freien RAM.

Die zwischenzeitlich erfolgreiche Konfiguration lief mit `HiCache: 8 GB` und
`PENNY_PLE_BACKEND=ram`. Sie startete und erreichte fuer C1 gute Decode-Werte
bis etwa 225 Token/s. Fuer die urspruenglich gewuenschte Kombination
`HiCache=32 GB` muss die alte SSD-PLE-Strecke wiederhergestellt werden; die
SSD-PLE-Datei war auf dem Rechner noch nicht vorbereitet. Der erste Versuch,
das Overlay zu bauen, scheiterte nur an einem Namens-Mismatch:

```text
prepare_ple_nvme: [Errno 2] No such file or directory: '/models/Qwen3.8-Flash-Next-NVFP4'
```

Das vorhandene Modell heisst im aktiven `/srv`-Layout
`RadixArk-Qwen3.8-Flash-Next-NVFP4`. `scripts/48-prepare-ple-nvme.sh` hat jetzt
dafuer `PENNY_PLE_SOURCE_DIR` als explizite Quelle.

#### Letzter Lauf: erfolgreich, dann spaeterer GPU-Abbruch

Der Server war nach dem Start gesund und beantwortete `/health`. Ein C1-Lauf
zeigte unter anderem:

```text
Decode batch, #running-req: 1, #full token: 143488, accept len: 2.38,
accept rate: 0.46, cuda graph: True, gen throughput (token/s): 225.08
Decode batch, #running-req: 1, #full token: 144320, accept len: 2.20,
accept rate: 0.40, cuda graph: True, gen throughput (token/s): 209.72
```

Der spaetere Abbruch am 14:16:56 war ein anderer Fehler als der Startup-RAM-
Fehler. Der relevante Stacktrace:

```text
Scheduler hit an exception
  scheduler.event_loop_overlap()
  scheduler.get_next_batch_to_run()
  scheduler.get_new_batch_prefill()
  flatten_arrays_to_pinned_cpu(input_ids, _pin)
  cpu_t.pin_memory()
torch.AcceleratorError: CUDA error: unspecified launch failure
Search for `cudaErrorLaunchFailure'
For debugging consider passing CUDA_LAUNCH_BLOCKING=1
```

Unmittelbar davor liefen Mamba-Reclaim/Match-Meldungen (`mamba_used=17`,
`mamba_total=17`). Der Prozess beendete sich danach mit SIGQUIT; systemd
meldete 109,5 GB Speicher-Peak und nur 112 KB Swap-Peak. Dieser Fehler ist
VRAM-/CUDA-/asynchroner Kernel-Kontext und muss getrennt vom Host-HiCache-
Problem untersucht werden. Fuer die naechste Sitzung zuerst reproduzieren mit
`CUDA_LAUNCH_BLOCKING=1`, dann C1 ohne lange Prefill-Fortsetzung und mit
SSD-PLE vergleichen.

#### Aktueller Stand / naechste Schritte (Stand 2026-10-11, historisch)

* Pennyroyal ist gestoppt; kein weiterer Analyse- oder Neustartlauf wurde
  gestartet.
* Repo-Defaults wurden auf `PENNY_HICACHE_SIZE_GB=8` gesetzt, damit der
  RAM-PLE-Start robust bleibt; der aktive alte Startscript-Stand liegt unter
  `/srv/ai/pennyroyal/config/config/` und wurde ebenfalls auf 8 gesetzt.
* Fuer SSD-PLE zuerst Overlay korrekt erzeugen, z.B. mit
  `PENNY_PLE_SOURCE_DIR=/srv/ai/models/RadixArk-Qwen3.8-Flash-Next-NVFP4`
  und einem passenden `PENNY_PLE_NVME_MODEL` unter `/srv/ai/pennyroyal/ple`.
  Danach aktive Unit auf `PENNY_PLE_BACKEND=nvme`, `/ple`-Mount und 32-GB-
  HiCache umstellen und erst dann neu starten.
* Die CachyOS-/WSL-/GPU-Konfiguration, das vorhandene Modell unter `/srv/ai`
  und die lokalen Secrets vor der Neuinstallation extern sichern.

#### Lokales Modell-Backup auf externer SSD

Das vollständige Modell `RadixArk-Qwen3.8-Flash-Next-NVFP4` ist bereits auf
der externen SSD vorhanden:

```text
Quelle: /srv/ai/models/RadixArk-Qwen3.8-Flash-Next-NVFP4
Backup: /run/media/z000g9hu/DATA_NTFS/HF-models/RadixArk-Qwen3.8-Flash-Next-NVFP4
```

Die SSD ist `/dev/sda3` (NTFS, Label `DATA_NTFS`) und wurde mit `ntfs3,force`
gemountet. Ein `rsync --dry-run` meldete danach 682 Quelldateien, 682
Backup-Dateien und `Number of regular files transferred: 0`; das Backup ist
damit strukturell vollständig. Die Größenanzeige von NTFS (`319G`) kann von
der logischen Modellgröße (`341.621.827.210` Bytes, etwa 281 GiB) abweichen.
Fortsetzen/erneut prüfen:

```bash
rsync -a --human-readable --info=progress2 --partial \
  /srv/ai/models/RadixArk-Qwen3.8-Flash-Next-NVFP4/ \
  /run/media/z000g9hu/DATA_NTFS/HF-models/RadixArk-Qwen3.8-Flash-Next-NVFP4/
```

Andere Agenten sollen vor einem erneuten Hugging-Face-Download zuerst diesen
lokalen Backup-Pfad prüfen. Ein späterer Restore kann per `rsync` zurück nach
`/srv/ai/models/` erfolgen.

## Naechste Befehle

```bash
cd /srv/work/llm-infra-setup
./scripts/doctor.sh                                   # Lagebild, nennt den naechsten Befehl
./scripts/74-setup-local-proxy.sh --check             # lokaler HTTPS-Zugang ueber Namen?
./scripts/60-install-homepage.sh --check              # Portal: Bild, Unit, Symbole, Antworten?
./scripts/session-checkpoint.sh --status              # ungesicherte Aenderungen zeigen
./scripts/session-checkpoint.sh "Doku-Stand 2026-11-16"   # sichern (kommender Schritt des Betreibers)
```

## Notiz 2026-11-16T13:07:21+01:00

portal+proxy: benanntes HTTPS (homepage/grafana.localhost), Grafana anonym und einbettbar, Kachelsonden

## Notiz 2026-11-16T13:45 (Portal-Umstellung abgeschlossen)

`scripts/60-install-homepage.sh` rollt die Quadlet-Unit jetzt ueber
`lib/units.sh` aus (install_units + systemd_reload, Start/Restart nur bei
Abweichung); der --check prueft seiteneffektfrei und ueberlebt den
frueheren SIGPIPE-Bildvergleich. Portal laeuft auf dem gepinnten
2.6.0-Digest, Tabs klickbar, alle Symbole lokal, 0 externe Anfragen.
Bericht: `/tmp/qa/homepage-install-bericht.md`. Nichts committet
(Betreiberauftrag); `make drift` wartet weiter auf den Commit (Punkt 17).

## Notiz 2026-11-16T13:42:46+01:00

portal: 2.6.0 mit Tabs, lokale Symbole statt CDN, Proxy-Kennzahlen und Diagnosefall

## Notiz 2026-11-16T14:25:22+01:00

Diagnosefall Laufzeit-Unit, Dashboard ohne No-Data-Panels, eigener Chat-Schluessel

## Notiz 2026-11-16T14:28:31+01:00

chat: eigener Gateway-Schluessel, Dashboard ohne No-Data, Diagnosefall Laufzeit-Unit

## Notiz 2026-11-16T14:33:25+01:00

doku: chat-eigener-schluessel und pruefpunkt 16

## Notiz 2026-11-16T14:37:41+01:00

sicherung: teilfehler scheitern laut, grafana-ausfuhren ausgeschlossen

## Notiz 2026-11-16T15:06:41+01:00

drift: dokumentierte ausnahmeliste fuer die pennyroyal-fork-unit

## Notiz 2026-11-16T15:18:39+01:00

laufzeit: Unit aus Aufnahmen des laufenden Containers, Neustart-Schutz fails closed

## Notiz 2026-11-16T15:24:09+01:00

uebernahme-Modus mit Leerlaufschutz, Rueckweg und Spec-Vergleich

## Notiz 2026-11-16T15:26:18+01:00

alarmkanal-entscheidung ohne empfaenger dokumentiert

## Notiz 2026-11-16T15:26:47+01:00

arztlauf: Laufzeit-Unit wird ueber ContainerName gefunden

## Notiz 2026-11-16T15:34:30+01:00

laektuere auf stand: README, install.md und skriptkarte

## Notiz 2026-11-16T15:36:05+01:00

speicher-dashboard ohne totes ple-ziel, alle sichtbaren panels mit daten

## Notiz 2026-11-16T15:41:30+01:00

waechter installiert und fail-closed, dashboards ohne tote zeile

## Notiz 2026-11-16T15:44:43+01:00

rueckgabepfad repariert, sicherung mit selbstpruefung und aufbewahrung

## Notiz 2026-11-16T15:45:24+01:00

aenderungsprotokoll fuer rueckgabe und sicherung

## Notiz 2026-11-16T15:52:58+01:00

warteinheit fuer die laufzeit-uebernahme bei leerlauf

## Notiz 2026-11-16T16:00:11+01:00

uebernahme-warten an gemessene leerlauf-fenster angepasst

## Notiz 2026-11-16T16:01:43+01:00

referenz-unit ohne autostart, autostart folgt der unit-datei

## Notiz 2026-11-17T07:42:06+01:00

LAN-HTTPS abgeschlossen (Aufgabe .omo-work/todo-local-llm-network.md): sieben Routen auf cachyos-x8664, Basic-Auth wo noetig, --check rc=0, Windows-Geraet bleibt als Abnahme offen (HANDOFF Nr. 18).

## Notiz 2026-11-17T07:42:50+01:00

Windows-Gegenprobe als Einzelfall vorbereitet: scripts/windows-lan-client-setup.ps1 (hosts, Root-Import, alle Routen gegen erwartete Codes). Abnahme am Geraet bleibt HANDOFF Nr. 18.

## Notiz 2026-11-17T09:41:27+01:00

Deep-Review-Runde: Proxy-/Prometheus-Reload-Defekte, Grafana-Location, Metrikziel caddy, Weiterleiter ohne WLAN

## Notiz 2026-11-17T10:11:50+01:00

Neuer Modus --windows-setup: PowerShell-Block fuer das Notebook in einem Ausgeben; Doku und HANDOFF Nr. 18 nachgezogen

## Notiz 2026-11-17T10:17:15+01:00

LAN-DNS-Zone ausgerollt, Root-Download auf 8081, Uebergabe fuer Windows-Agent

## Notiz 2026-11-17T10:20:01+01:00

mDNS-Hinweis im Arztlauf, Uebergabe-Checkliste mit DNS-Adapter-Einstellung

## Notiz 2026-11-17T10:24:42+01:00

LAN_DNS_SUFFIXES in scripts/75, Gegentest geprueft

## Notiz 2026-11-17T10:27:33+01:00

401-Unterscheidung Gateway-Schluessel versus Basic-Auth, Pruefschritt 4b

## Notiz 2026-11-17T10:30:34+01:00

Arztlauf vergleicht /etc/hosts mit der Zone, Cache-Schritt in der Uebergabe

## Notiz 2026-11-17T10:30:57+01:00

Cache-Gegenprobe auch in der englischen LAN-Deckung

## Notiz 2026-11-17T10:34:14+01:00

Ein-Zeilen-Prompt fuer den Windows-Agenten in der Checkliste

## Notiz 2026-11-18T10:51:55+01:00

Alloy: Report-Spam deaktiviert; Doctor-Pruefpunkt 15 auf Dozzle-Sollstand 200 aktualisiert

## Notiz 2026-11-18T10:55:03+01:00

Doku: Alloy no-such-container selbstheilend, gemessenes Retry-Fenster

## Ada Forkhead 2026-12-12

- Live lane: `basalt-ada.service` on GPU0, port 30031, plus `llm-basalt-ada-forwarder.service` on port 30032.
- Release: `v0.7.2-ada.4-forkhead-k8v4-20261212`, source head `12289f8b2d1a9572f564d66558ed232e6066d475`, binary SHA-256 `6ce06630f99225ad1ffa513038445c122410e0cb94ab39eb3288598444794508`.
- LiteLLM alias: `qwen4-ada`. Prometheus target: `basalt-ada` on host.containers.internal:30032.
- P16 is native Linux, not WSL. Podman Quadlets and Ada native units use `Restart=always`; no Windows boot policy is required.

## Notiz 2026-12-12T23:16:22+01:00

qwen4-auto HA live + monitoring-updates sichern (Hub-Setup Phase)

## Notiz 2026-12-14T16:27:25+01:00

P16

## Notiz 2026-12-14T16:27:51+01:00

P16

## Notiz 2026-12-14T16:30:33+01:00

P16

## Notiz 2026-12-14T16:32:24+01:00

P16

## Notiz 2026-12-14T16:33:30+01:00

P16

## Notiz 2026-12-14T16:34:15+01:00

P16

## Notiz 2026-12-14T16:38:32+01:00

P16

## Notiz 2026-12-14T16:39:51+01:00

P16

## Notiz 2026-12-14T16:46:09+01:00

LiteLLM

## Notiz 2026-12-14T17:27:51+01:00

P16

## Notiz 2026-12-14T17:34:13+01:00

P16

## Notiz 2026-12-14T17:37:03+01:00

P16

## Notiz 2026-12-14T18:07:29+01:00

Ada: allowed-host + litellm ada-route via host.containers.internal + hugepages-Fix

## Notiz 2026-12-14T18:24:23+01:00

UFW-Loopback-Blocker behoben; Ada-Routen P16+HP verifiziert

## Notiz 2026-12-14T20:30:08+01:00

UFW-Policy-Reaktivierung: Loopback-Vorsorge-Regeln + Tunnel verifiziert

## Notiz 2026-12-14T21:04:22+01:00

UFW-Ursache geklaert (fremder Agent); Ada-Task-Fix + mcp-bridge httpx-Fix

## Notiz 2026-12-26T18:50:42+01:00

Add the P16 Qwen4 STQ 2.000-bpw Ada service package and evidence notes.

## Notiz 2026-12-26T18:57:41+01:00

Add complete Python dependencies and a 16 GiB host RAM start guard for P16 STQ Ada.

## Notiz 2026-12-26T19:16:32+01:00

Count reclaimable ZFS ARC in the P16 STQ host-memory start guard.

## Notiz 2026-12-26T19:21:38+01:00

Record the live P16 STQ API smoke and the constrained SSD expert placement.
