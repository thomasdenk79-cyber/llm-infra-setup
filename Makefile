# llm-infra-setup - Bedienung fuer Betreiber
#
#   make            diese Uebersicht
#   make setup      der eine Befehl fuer den Gesamtaufbau (idempotent)
#   make doctor     gefuehrter Check mit exakten naechsten Befehlen
#
# Alle Ablaeufe sind Skripte im Ordner scripts/ - nichts muss von Hand getippt
# werden. Details in README.md und docs/.
.PHONY: help setup setup-check preflight install tools nvidia-driver kwin-egpu podman zfs model model-verify pennyroyal ple-nvme verify-ple gateway litellm open-webui homepage wiki portal autossh komodo postgres redis monitoring gpu-exporter collector watchdog watchdog-off watchdog-gateway watchdog-gateway-off failover-drill incident-agent incident-agent-check incident-agent-demo status-collector status-qualitaet gitops gitops-auto gitops-off local-dns tune tune-plan tune-conservative tune-sweet tune-sweet-an tune-c6 tune-c6-an tune-maxkv tune-maxkv-an tune-c16 tune-c16-an tune-rollback ple-native ple-copy ple-check ple-cache ple-warm gpu-frei gpu-frei-an gpu-frei-aus quality quality-lang quality-vergleich deploy deploy-all deploy-non-gpu deploy-ready apply-units wait healthcheck health backup restore doctor bench bench-normal bench-long validate drift local-proxy windows-client-package ci status docs docs-build pre-commit-install checkpoint ungesichert tui rotate-secrets show-credentials install-llmlogs llmlogs setup-agents

help:
	@echo 'llm-infra-setup - verfuegbare Befehle'
	@echo
	@echo 'Aufbau und Betrieb'
	@echo '  make setup             Gesamtaufbau, wiederholbar (./setup.sh)'
	@echo '  make setup-check       Aufbau-Pruefung ohne Aenderungen (./setup.sh --check)'
	@echo '  make doctor            gefuehrter Diagnose-Lauf mit naechsten Befehlen'
	@echo '  make preflight         Host-Zustand erfassen (state/preflight-report.txt)'
	@echo '  make install           fehlende Pakete installieren (braucht sudo)'
	@echo '  make zfs               Modell-Dataset anlegen bzw.pruefen'
	@echo '  make nvidia-driver     NVIDIA open DKMS einrichten (danach Neustart)'
	@echo '  make podman            rootless Podman, Linger, CDI, GPU-Test'
	@echo '  make model             Modell herunterladen (fortsetzbar)'
	@echo '  make model-verify      Modell vollstaendigkeit pruefen'
	@echo '  make pennyroyal        Image ziehen und Runtime-Unit erzeugen'
	@echo '  make ple-nvme          SSD-Speicher fuer Einbettungen vorbereiten'
	@echo '  make deploy            nur die GPU-Runtime starten'
	@echo '  make deploy-non-gpu    Portal, Chat, Gateway, Beobachtung (ohne GPU)'
	@echo '  make deploy-ready      kompletter Stack nach Neustart/GPU-Anschluss'
	@echo '  make redis             internaler Redis fuer qwen4-auto (Pins/Health, kein oeffentlicher Port)'
	@echo '  make apply-units       Unit-Aenderungen sicher overlegen (mit Schutz)'
	@echo '  make wait              auf die einsatzbereite Runtime warten'
	@echo
	@echo 'Beobachtung und Wartung'
	@echo '  make monitoring        Prometheus/Grafana/Loki/Dozzle/Portal installieren'
	@echo '  make local-proxy       Lokaler HTTPS-Zugang ueber Namen (scripts/74)'
	@echo '  make windows-client-package Windows-Paket fuer lokale LLM-Clients erstellen'
	@echo '  make local-dns         Namensaufloesung fuer die LAN-Namen im Netz (scripts/75)'
	@echo '  make gpu-exporter      GPU-Metriken-Einheit erzeugen'
	@echo '  make incident-agent     KI-Vorfallsanalyse (Demo) einrichten'
	@echo '  make incident-agent-demo Beispielalarm durch die Pipeline jagen'
	@echo '  make status-collector   Stack-Status-Kennzahlen (Timer alle 30 s)'
	@echo '  make status-qualitaet   Abnahme: Screenshot + DOM-Pruefung aller Dashboards'
	@echo '  make collector         Host-Kennzahlen (Timer alle 30 s)'
	@echo '  make watchdog          Runtime-Waechter aktivieren (warnt nur)'
	@echo '  make watchdog-gateway  Gateway-Waechter aktivieren (Timer 5 min)'
	@echo '  make failover-drill    Failover-Kette in Wegwerf-Container durchmessen'
	@echo '  make healthcheck       kurze Systempruefung'
	@echo '  make backup            Konfiguration, Datenbank, ZFS-Snapshot'
	@echo '  make restore           Wiederherstellungshilfe anzeigen'
	@echo '  make show-credentials  lokale Zugangsdaten anzeigen'
	@echo '  make llmlogs           Logs von Modellen und Agenten live verfolgen'
	@echo '  make setup-agents      Agenten-Konfiguration generieren (ohne Credentials zu ersetzen)'
	@echo '  make install-llmlogs   llmlogs im WSL-Benutzerpfad installieren'
	@echo '  make rotate-secrets    Standard-Passwoerter durch Zufallswerte ersetzen'
	@echo '  make bench             Schnelltest (Vorlaufzeit und Schreibrate getrennt)'
	@echo
	@echo 'Aendern der Runtime-Werte (startet die Runtime neu!)'
	@echo '  make tune-plan         zeigt nur, was das Tuning aendern wuerde'
	@echo '  make tune              Tuning anwenden, messen, bei Schlechterstellung zurueck'
	@echo '  make tune-conservative kleinerer Eingriff (nur Speicher und HiCache)'
	@echo '  make tune-rollback     letzte Sicherung zurueckholen'
	@echo '  make tune-sweet-an     empfohlener Punkt fuer 2-4 grosse Sitzungen'
	@echo '  make tune-c6-an        offizielles C6-Produktionsprofil mit Online-FP8'
	@echo '  make tune-maxkv        zwei grosse Sitzungen statt vieler kleiner'
	@echo '  make gpu-frei          wer belegt gerade die Rechenkarte?'
	@echo '  make gpu-frei-an       Desktop von der Rechenkarte nehmen'
	@echo '  make quality           kurze Qualitaetspruefung (vor dem Tuning)   '
	@echo '  make quality-vergleich zwei Pruefungen vergleichen'
	@echo '  make ple-native        Blockflaeche fuer Einbettungen anlegen'
	@echo '  make ple-copy          Einbettungstabelle dorthin kopieren und pruefen'
	@echo '  make ple-cache         zeigt, wie viel davon im Arbeitsspeicher liegt'
	@echo
	@echo 'Qualitaet'
	@echo '  make validate          Syntax, YAML/JSON, Geheimnisse, Quadlets'
	@echo '  make drift             committete Units gegen Generatoren pruefen'
	@echo '  make docs-build        Doku strengen Test bauen lassen'
	@echo '  make status            Git-Zustand zeigen'

setup:
	./setup.sh
setup-check:
	./setup.sh --check
setup-agents:
	./scripts/setup-agents.sh
install-llmlogs:
	./scripts/install-llmlogs.sh
llmlogs:
	./scripts/llmlogs.sh
doctor:
	./scripts/doctor.sh
preflight:
	./scripts/00-preflight.sh
install:
	./scripts/10-install-packages.sh
tools:
	./scripts/15-install-tools.sh
nvidia-driver:
	./scripts/35-install-nvidia-driver.sh
kwin-egpu:
	./scripts/45-configure-kwin-egpu.sh
podman:
	./scripts/30-nvidia-podman.sh
zfs:
	./scripts/20-zfs-setup.sh
validate:
	./scripts/validate.sh
drift:
	./scripts/check-drift.sh
ci: validate drift docs-build
status:
	git status --short --branch
model:
	./scripts/40-download-model.sh
model-verify:
	./scripts/42-verify-model.sh
pennyroyal:
	./scripts/50-install-pennyroyal.sh
ple-nvme:
	./scripts/47-setup-ple-storage.sh
	./scripts/48-prepare-ple-nvme.sh
verify-ple:
	./scripts/47-setup-ple-storage.sh --verify
gateway:
	./scripts/60-install-gateway.sh
litellm:
	./scripts/70-litellm.sh
open-webui:
	./scripts/60-install-open-webui.sh
windows-client-package:
	python3 ./scripts/build-windows-llm-package.py
local-proxy: windows-client-package
	./scripts/74-setup-local-proxy.sh

local-dns:
	./scripts/75-setup-local-dns.sh
homepage:
	./scripts/60-install-homepage.sh
wiki:
	./scripts/60-install-wiki.sh --first
portal:
	./scripts/start-portal.sh
autossh:
	./scripts/61-install-autossh.sh
komodo:
	./scripts/62-install-komodo.sh
postgres:
	./scripts/63-install-postgres.sh
redis:
	./scripts/63-install-redis.sh
monitoring:
	./scripts/60-install-monitoring.sh
gpu-exporter:
	./scripts/65-install-gpu-exporter.sh
incident-agent:
	./scripts/80-setup-incident-agent.sh
incident-agent-check:
	./scripts/80-setup-incident-agent.sh --check
incident-agent-demo:
	./scripts/80-setup-incident-agent.sh --demo
status-collector:
	./scripts/collect-stack-status.sh
	systemctl --user daemon-reload
	systemctl --user enable --now llm-stack-status.timer
status-qualitaet:
	bun scripts/grafana-dashboard-qualitaet.mjs llm-infra-runtime llm-infra-gpu llm-infra-host llm-infra-storage llm-infra-agent-observatorium llm-sglang-live llm-stack-status llm-hotline-status llm-incident-analyse llm-kunden-status llm-plattform
collector:
	./scripts/collect-host-facts.sh
	systemctl --user daemon-reload
	systemctl --user enable --now llm-infra-collect-facts.timer
watchdog:
	./scripts/runtime-watchdog.sh --install
watchdog-off:
	./scripts/runtime-watchdog.sh --uninstall
watchdog-gateway:
	./scripts/litellm-watchdog.sh --install
watchdog-gateway-off:
	./scripts/litellm-watchdog.sh --uninstall
failover-drill:
	./scripts/litellm-failover-drill.sh
tune-plan:
	./scripts/apply-tuning.sh --nur-plan
tune:
	./scripts/apply-tuning.sh
tune-conservative:
	./scripts/apply-tuning.sh --profil konservativ
tune-sweet:
	./scripts/apply-tuning.sh --profil sweet --nur-plan
tune-sweet-an:
	./scripts/apply-tuning.sh --profil sweet
tune-c6:
	./scripts/apply-tuning.sh --profil c6-production --nur-plan
tune-c6-an:
	./scripts/apply-tuning.sh --profil c6-production
tune-maxkv:
	./scripts/apply-tuning.sh --profil maxkv --nur-plan
tune-maxkv-an:
	./scripts/apply-tuning.sh --profil maxkv
tune-c16:
	./scripts/apply-tuning.sh --profil c16 --nur-plan
tune-c16-an:
	./scripts/apply-tuning.sh --profil c16
tune-rollback:
	./scripts/apply-tuning.sh --zurueck
ple-native:
	./scripts/46-create-ple-volume.sh
ple-copy:
	./scripts/49-migrate-ple.sh
ple-check:
	./scripts/49-migrate-ple.sh --nur-pruefen
ple-cache:
	./scripts/ple-preload.sh --status
ple-warm:
	./scripts/ple-preload.sh
gpu-frei:
	./scripts/44-isolate-blackwell.sh --zeige-nutzer
gpu-frei-an:
	./scripts/44-isolate-blackwell.sh
gpu-frei-aus:
	./scripts/44-isolate-blackwell.sh --ruckgaengig
quality:
	./scripts/quality_check.py --schnell
quality-lang:
	./scripts/quality_check.py
quality-vergleich:
	./scripts/quality_check.py --vergleich
gitops:
	./scripts/gitops-deploy.sh
gitops-auto:
	./scripts/install-gitops-timer.sh enable
gitops-off:
	./scripts/install-gitops-timer.sh disable
deploy:
	./scripts/deploy.sh
deploy-all:
	./scripts/deploy-all.sh
deploy-non-gpu:
	./scripts/deploy-non-gpu.sh
deploy-ready:
	./scripts/deploy-ready.sh
basalt-ada-plan:
	./scripts/install-p16-basalt-ada.sh --plan
basalt-ada:
	./scripts/install-p16-basalt-ada.sh --apply
basalt-ada-check:
	./scripts/install-p16-basalt-ada.sh --check
basalt-ada-lowmem-plan:
	./scripts/switch-p16-basalt-ada-measurement-lowmem.sh --plan
basalt-ada-lowmem-stage:
	./scripts/switch-p16-basalt-ada-measurement-lowmem.sh --stage
basalt-ada-lowmem:
	./scripts/switch-p16-basalt-ada-measurement-lowmem.sh --apply
basalt-ada-lowmem-restore:
	./scripts/switch-p16-basalt-ada-measurement-lowmem.sh --restore
basalt-ada-lowmem-status:
	./scripts/switch-p16-basalt-ada-measurement-lowmem.sh --status
basalt-ada-forwarder-plan:
	./scripts/77-setup-basalt-ada-forwarder.sh --plan
basalt-ada-forwarder:
	./scripts/77-setup-basalt-ada-forwarder.sh --apply
basalt-ada-forwarder-check:
	./scripts/77-setup-basalt-ada-forwarder.sh --check
apply-units:
	./scripts/apply-runtime-unit.sh
wait:
	./scripts/wait-for-runtime.sh
healthcheck:
	./scripts/healthcheck.sh
health: healthcheck
backup:
	./scripts/backup.sh
restore:
	./scripts/restore.sh --list
show-credentials:
	./scripts/show-credentials.sh
rotate-secrets:
	./scripts/rotate-secrets.sh
bench:
	./scripts/benchmark.sh
bench-normal:
	./scripts/benchmark.sh normal
bench-long:
	./scripts/benchmark.sh long
tui:
	./tui/llmctl.py
MKDOCS ?= $(shell test -x $(HOME)/.local/share/llm-infra/docs-venv/bin/mkdocs \
	&& echo $(HOME)/.local/share/llm-infra/docs-venv/bin/mkdocs || echo mkdocs)
docs:
	$(MKDOCS) serve
docs-build:
	$(MKDOCS) build --strict
checkpoint:
	./scripts/session-checkpoint.sh
ungesichert:
	./scripts/session-checkpoint.sh --status
pre-commit-install:
	pre-commit install

.PHONY: hp-subnode
hp-subnode:
	./scripts/78-setup-hp-subnode.sh
