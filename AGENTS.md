# Agentenleitfaden fuer dieses Repository

## LUNI-Bootstrap

Zuerst `~/work/luni-base/AGENTS.md` lesen. Danach
`~/work/luni-knowledge-as-code/AGENTS.md` und
`~/work/luni-knowledge-as-code/docs/agent-start.md` fuer gemeinsames Gedächtnis und
Wissensnavigation verwenden. Die nachfolgenden Repository-Regeln gelten fuer dieses
Projekt.

## Zweck

Versionierte Quelle der Wahrheit fuer die lokale LLM-Infrastruktur: CachyOS/Arch,
rootless Podman, NVIDIA RTX PRO 6000, vLLM-Laufzeit `flash-next` (die
Pennyroyal/SGLang-Unit bleibt als Referenz gepflegt, laeuft hier aber nicht),
LiteLLM, Open WebUI und die Beobachtungsstapel (Prometheus, Grafana, Loki, Alloy,
Dozzle). ZFS und PLE sind vorgesehen, auf diesem Rechner aber nicht in Betrieb -
welche Speicherform tatsaechlich laeuft, steht in `docs/status.md`.

## Grundregel 0: Arbeitsstand ist gesichert, bevor etwas anderes passiert

Das Repository ist das einzige Backup dieser Arbeit. Deshalb gilt fuer jeden Schritt:

```bash
./scripts/session-checkpoint.sh "kurze Notiz"     # pruefen, committen, pushen
```

* **Wann:** nach jedem abgeschlossenen Schritt, vor jedem riskanten Eingriff
  (Neustart der Laufzeit, Speicherveraenderungen, Unit-Aenderungen), und bevor
  eine Sitzung mit grossem Kontext fortgesetzt wird.
* Die Seite `docs/HANDOFF.md` ist der Fortsetzungsanker: Was gilt jetzt, was ist
  offen, welche Befehle braucht der naechste Leser. Das Skript aktualisiert deren
  Zeitstempel; inhaltliche Aenderungen gehoeren von Hand nachgepflegt.
* `state/` ist bewusst nicht in Git (Laufzeitkram). Arbeitsstaende, Messreihen und
  Protokolle, die jemand brauchen koennte, deshalb nach `docs/` oder als Auszug in
  `docs/HANDOFF.md` sichern - nie nur in `state/`.
* `./scripts/session-checkpoint.sh --status` zeigt, was noch ungesichert ist.
* Ein fehlgeschlagener Push (Netz, Rechner) bedeutet: nur lokal sicher. Dann erneut versuchen und
  im naechsten Schritt darauf hinweisen.

## Grundregeln

1. **Alles als Skript.** Dauerhafte Aenderungen entstehen zuerst als idempotentes
   Skript, Quadlet oder versionierte Konfiguration - danach ausfuehren, pruefen,
   dokumentieren, committen, pushen. Kein manueller Einzelbefehl ohne Skript.
2. **Die Grafikkarte gehoert dem Modell.** Kein zweiter Container, keine VM, kein
   Training mit GPU-Zugriff, `TP_SIZE` bleibt 1. Siehe `docs/adr/0013-*.md`.
3. **Nichts zerstoeren.** Keine `zpool create/destroy`, kein `zfs destroy`, kein
   `mkfs` auf vorhandenen Geraeten, kein Umschreiben von Benutzerdateien, die der
   Betreiber geaendert haben koennte (z. B. `~/.config/opencode/opencode.json`).
   Ein Skript, das eine vorhandene Datei ersetzen will, legt eine Vorlage daneben
   und erklaert den Unterschied.
4. **Laufende Anfragen nicht werfen.** Ein Neustart der Runtime kostet ~15
   Minuten. Aenderungen an Units ueber `scripts/apply-runtime-unit.sh` anwenden
   (bricht bei laufenden Anfragen ab); ein Neustart ist ein eigener, ausdruecklicher
   Schritt.
5. **Keine Geheimnisse im Git.** Zugangswerte werden erzeugt und liegen unter
   `~/.config/llm-infra/` (0600) oder als Podman-Secret. Beispiele enthalten nur
   Platzhalter. `make validate` prueft auf Standard-Passwoerter und Schluesselmuster.
6. **Deutsch fuer Menschen, Englisch fuer Logs.** Kommentare und Ausgabe fuer
   Betreiber sind Deutsch; maschinenlesbare Zeilen (`log`, Kennzahlen) Englisch.
7. **Einsteiger zuerst.** Jeder Pfad endet mit einer Ausgabe, die sagt, welcher
   Befehl als naechstes hilft. Faengt ein Skript mit einer Fehlermeldung auf,
   nennt sie den Befehl, nicht nur den Grund.

## Ablauf fuer jede Aenderung

1. Stand lesen: `README.md`, `docs/status.md`, `versions.lock`, betroffene Skripte.
2. Aenderung umsetzen (Skript, Quadlet, Konfiguration, Doku).
3. Statische Pruefung: `make validate`.
4. Wenn Units betroffen sind: `make drift` (Generatoren muessen die committeten
   Dateien exakt erzeugen).
5. Live-Anwendung, soweit ohne Runtime-Neustart moeglich:
   `./scripts/doctor.sh`, `./scripts/healthcheck.sh`, ggf. `./scripts/benchmark.sh quick`.
6. Doku nachziehen: betroffene `docs/*.md`, `CHANGELOG.md`, `docs/status.md`.
7. Commit mit praeziser Nachricht, nur zugehoerige Dateien stagen, dann pushen.

## Skript-Map

| Datei | Aufgabe |
|---|---|
| `setup.sh` | Einstieg, reicht weiter an `scripts/setup-qwen-pennyroyal.sh` |
| `scripts/setup-qwen-pennyroyal.sh` | Phasen 1-8 mit Statusdatei, Neustart-Pause, `--dry-run`, `--check` |
| `scripts/00-preflight.sh` | Read-only Hostaufnahme -> `state/preflight-report.txt`, `state/host-facts.txt` |
| `scripts/10-install-packages.sh` | fehlende Pakete installieren |
| `scripts/15-install-tools.sh` | Zusatzwerkzeuge, OpenCode, PATH fuer Bash/Fish |
| `scripts/20-zfs-setup.sh` | Dataset und ARC-Deckel, keine Zerstoerung |
| `scripts/30-nvidia-podman.sh` | rootless Podman, Linger, CDI (neu erzeugt), GPU-Test |
| `scripts/35-install-nvidia-driver.sh` | open DKMS, Nouveau-Ausschluss, Initramfs |
| `scripts/40-download-model.sh` | Modell laden, fortsetzbar |
| `scripts/42-verify-model.sh` | Index- und Shard-Pruefung, Revision in `versions.lock` |
| `scripts/45-configure-kwin-egpu.sh` | KWin-Grafikauswahl L15 (prueft Geraetename) |
| `scripts/46-ensure-swap.sh` | Ausweich-Auslagerung auf der NVMe (32G-Datei, Pruefung mit `--check`) |
| `scripts/47-setup-ple-storage.sh` | ext4-Loop oder echte Partition, `--verify` prueft fstab |
| `scripts/48-prepare-ple-nvme.sh` | PLE-Tabelle erzeugen (atomar, tmp-Ordner) |
| `scripts/50-install-pennyroyal.sh` | Bild ziehen, Digest pinnen, Runtime-Unit erzeugen |
| `scripts/60-install-gateway.sh` | LiteLLM-Konfiguration und Unit |
| `scripts/60-install-open-webui.sh` | Chat-Unit |
| `scripts/60-install-homepage.sh` | Portal-Unit |
| `scripts/60-install-wiki.sh` | Wiki-Portal (Caddy :3003) + Rebuild-Timer |
| `scripts/60-install-monitoring.sh` | ganze Beobachtungsstufe inkl. Timer, `--check` |
| `scripts/61-install-autossh.sh` | optionaler Wartungstunnel, nur ein Schluessel, kein `apk add` zur Laufzeit |
| `scripts/62-install-komodo.sh` | optionale Periphery, bricht ohne echten Server ab |
| `scripts/63-install-postgres.sh` | Datenbank-Unit |
| `scripts/64-setup-open-webui-account.sh` | erstes Chat-Konto anlegen, Zugangswert nach `~/.config/llm-infra/`, `--check` |
| `scripts/65-configure-siemens-api.sh` | Siemens-API-Schluessel in der Gateway-Umgebung, ohne ihn auszugeben |
| `scripts/65-install-gpu-exporter.sh` | GPU-Metriken (nvidia-smi oder dcgm) |
| `scripts/66-install-cadvisor.sh` | cAdvisor-Unit (CPU/RAM je Container, Port 127.0.0.1:9188; Netz je Host) |
| `scripts/70-setup-gateway-proxy.sh` | oeffentlicher Zugang: Reverse-Tunnel zur Azure-Gateway-VM, Caddy mit TLS an 443 |
| `scripts/71-gateway-keys.sh` | persoenliche Virtual-Keys ausgeben und widerrufen |
| `scripts/73-setup-vllm-forwarder.sh` | Weiterleiter der vLLM-Runtime ins Inferenz-Netz (Gateway versteht vLLM nicht direkt) |
| `scripts/74-setup-local-proxy.sh` | lokales HTTPS unter Namen (Loopback: `homepage.localhost`, `grafana.localhost`; LAN ueber `LAN_BIND_IPS`: sechs Namen unter `.<LAN_DOMAIN>`), `--plan\|--check\|--status\|--ca-import\|--ca-export\|--print-hosts\|--windows-setup` |
| `scripts/75-setup-local-dns.sh` | Namensaufloesung fuer die LAN-Namen im Netz (dnsmasq-Zone `*.<LAN_DOMAIN>`, keine Weiterleitung, nur auf `LAN_BIND_IPS`), `--plan\|--render\|--check\|--remove`; Clients brauchen damit keine hosts-Datei |
| `scripts/76-setup-runtime-unit.sh` | Laufzeit-Unit aus dem laufenden Container aufnehmen (`--import-from-container`) und bauen, `--check` |
| `scripts/incident-agent/server.py` | Vorfallsagent: Webhook, Tickets (SQLite), Beweise, KI-Hypothese mit Zuversicht, Kunden-/Hotline-/Betriebsstatus |
| `integrations/nagios/notify-knowledge-incident.sh` | unverbundenes Nagios-Muster, das strukturierte Vorfaelle an Knowledge MCP sendet |
| `scripts/sync-edi-incident-notes.ps1` | Windows-Planaufgabe: p16-Outbox nach `edi-ai-coding` kopieren, validieren, committen, pushen |
| `scripts/set-maintenance.sh` | Wartungsfenster ein-/ausplanen (Statusseiten melden dann MAINTENANCE) |
| `scripts/grafana-dashboard-qualitaet.mjs` | Abnahme: Screenshot + DOM-Pruefung je Dashboard nach `docs/screenshots/` |
| `scripts/collect-host-facts.sh` | Host-Kennzahlen als Textdatei fuer den node_exporter |
| `scripts/runtime-watchdog.sh` | wacht ueber die Runtime, `--install`/`--uninstall` |
| `scripts/litellm-watchdog.sh` | wacht ueber den Gateway (Liveliness+Smoke), `--install`/`--uninstall`/`--reset` |
| `scripts/litellm-failover-drill.sh` | beweist die dreistufige Fallback-Kette im Wegwerf-Container |
| `scripts/wait-for-runtime.sh` | auf die API warten, Zeit als Umgebungsvariable |
| `scripts/deploy.sh` | nur Runtime |
| `scripts/deploy-non-gpu.sh` | ohne GPU: Portal, Chat, Gateway, Beobachtung |
| `scripts/deploy-ready.sh` | Vollstaendiger Einstieg nach Neustart, prueft Voraussetzungen |
| `scripts/deploy-all.sh` | Wrapper ueber mehrere Units (Betreiberaktion) |
| `scripts/apply-runtime-unit.sh` | Unit-Aenderungen sicher anwenden, `--list`, `--dry-run`, `--install-only`, `--restart-only`, `--takeover` (bricht bei laufenden Anfragen ab) |
| `scripts/takeover-when-idle.sh` | wartet auf Leerlauf und meldet die Uebernahmebereitheit, `--install`/`--uninstall`/`--status`; Neustart nur mit `LLM_TAKEOVER_AUTOMATIK=1` |
| `scripts/doctor.sh` | gefuehrte Diagnose; Ausgabe endet mit dem naechsten Befehl |
| `scripts/healthcheck.sh` | Kurzpruefung; Langform ist `doctor.sh` |
| `scripts/benchmark.sh` + `benchmark_probe.py` | Messung von Vorlaufzeit und Schreibrate |
| `scripts/backup.sh` / `scripts/restore.sh` | Sicherung und Rueckgabe inkl. Pruefsummentest |
| `scripts/ensure-credentials.sh` / `show-credentials.sh` / `rotate-secrets.sh` | Zugangswerte |
| `scripts/wiki-rebuild.sh` | Wiki-Inhalt bei neuen Commits neu bauen (Timer) |
| `scripts/check-drift.sh` | committete Units gegen Generatoren pruefen |
| `scripts/validate.sh` | Syntax, YAML/JSON, Quadlet, Geheimnisse, Pflichtdateien |
| `scripts/backup-config.sh` | alt, ruft nur noch `backup.sh` auf |
| `tui/llmctl.py` | Terminal-Zugriff auf dieselben Skripte |

## Einheiten und Netze

* `llm-inference`: Runtime, Gateway, Datenbank, Chat.
* `llm-observability`: Prometheus, Grafana, Loki, Alloy, Dozzle, Portal, Exporter.
* Prometheus haengt an beiden Netzen, die Runtime nur an einem
  (`docs/adr/0009-scrape-across-networks.md`).
* Unit-Dateien kommen aus `quadlet/`; generierte Dateien tragen einen Header
  `GENERIERT von ...`. Aendern im Generator, nicht in der Datei.
* Autostart folgt der Unit-Datei: nur Dateien mit `WantedBy=` werden in
  `default.target.wants` eingetragen. Die Referenz-Unit `pennyroyal.container` hat
  bewusst keines - sonst laeuft beim Login ein zweites Bild auf der Grafikkarte.

## Qualitaetspruefungen

```bash
make validate   # Syntax, YAML/JSON, Quadlet-Sektionen, Geheimnismuster, Pflichtdateien
make drift      # Generatoren erzeugen exakt die committeten Units
make docs-build # mkdocs --strict, kaputte Querverweise fallen auf
make ci         # alle drei
```

## Erweitern

Neue Dienste als Quadlet plus Generator-Skript plus Beispielkonfiguration plus
Doku-Abschnitt. Voraussetzungen, Ausführung, Fehlerdiagnose und Status
dokumentieren. Upstream-Versionen pruefen und in `versions.lock` festhalten.
Bei jedem neuen Dienst direkt mitdenken: Port nur auf `127.0.0.1`, Datenvolume
unter `~/.local/share/llm-infra`, Metrikziel in Prometheus, Diagnosefall in
`scripts/doctor.sh`.

## Bekannte offene Punkte

* Eigenes Seccomp-Profil statt `unconfined` fuer die Runtime.
* HTTPS und Firewallbetrachtung, falls das Netz jemals grosser wird.
* PLE auf echter NVMe-Partition gemessen gegen Loop-Datei (Anleitung in
  `docs/performance.md`).
* KVM/libvirt als spaetere, getrennte Phase (ohne GPU-Durchreichung).
