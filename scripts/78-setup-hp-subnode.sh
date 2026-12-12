#!/usr/bin/env bash
# HP-Subknoten: Telemetrie von HP (192.168.0.93) an den Hub (P16) anbinden.
#
#   ./scripts/78-setup-hp-subnode.sh          alles installieren und starten
#   ./scripts/78-setup-hp-subnode.sh --check  nur pruefen, nichts aendern
#
# Was danach auf HP laeuft (Quadlets werden zur Laufzeit in UNIT_DIR erzeugt,
# wie bei scripts/70-setup-hp-mcp-forwarders.sh; hostspezifische Werte kommen
# aus config/host.env bzw. versions.lock):
#   hp-dozzle-agent       :7007  Dozzle-Agent; P16s Dozzle zeigt HP ueber
#                                DOZZLE_REMOTE_AGENT=192.168.0.93:7007
#                                (Agent-Name "HP" via DOZZLE_HOSTNAME)
#   hp-node-exporter      :9100  Host-Metriken    -> P16-Prometheus-Job hp-node
#   hp-gpu-exporter       :9835  nvidia-smi       -> P16-Job hp-gpu
#   hp-postgres-exporter  :9187  pg19-lab01       -> P16-Job hp-postgres
#   hp-oracle-exporter    :9161  ora21c-lab01     -> P16-Job hp-oracle
#   hp-alloy              Container-Logs (Podman-Socket) + Benutz-Journal von
#                         qwen4-basalt-hp -> Hub-Loki http://192.168.0.203:3100
#
# DB-Zugang: PostgreSQL und Oracle laufen in einer separaten rootful-Podman-
# Instanz (Storage /srv/podman/storage/ora2pg-cachyos-lab). Ihre Ports sind
# auf die Host-Loopback veroeffentlicht (55432->5432, 1521->1521). Die DB-
# Exporter laufen deshalb mit Network=host und verbinden sich ueber 127.0.0.1.
# Dedicated Monitoring-Nutzer werden mit Zufallspasswoertern angelegt:
#   - pgexporter  (PostgreSQL, Role pg_monitor)
#   - ora_exporter (PDB EDILAB, CREATE SESSION + SELECT_CATALOG_ROLE)
# Die DSNs liegen in ${SECRETS_DIR}/hp-db-exporters.env (0600, niemals in Git).
set -Eeuo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=../lib/common.sh
source "${root}/lib/common.sh"
# shellcheck source=../lib/units.sh
source "${root}/lib/units.sh"
[[ -f "${root}/config/host.env" ]] && source "${root}/config/host.env"

: "${HUB_ADDR:=192.168.0.203}"
: "${HP_LAN_IP:=192.168.0.93}"
: "${LAN_ALLOW:=192.168.0.0/24}"
: "${GPU_CDI_DEVICE:=nvidia.com/gpu=GPU-0b193169-a4ca-a38c-c0eb-266b068395e6}"
: "${ORA2PG_ROOT:=/srv/podman/storage/ora2pg-cachyos-lab}"
: "${ORA2PG_RUNROOT:=/run/user/$(id -u)/containers-ora2pg-cachyos-lab}"
: "${PG_CONTAINER:=pg19-lab01}"
: "${ORA_CONTAINER:=ora21c-lab01}"
: "${ORA_PDB:=EDILAB}"
: "${PG_LOOP_PORT:=55432}"
: "${ORA_LOOP_PORT:=1521}"
DB_EXPORTERS_ENV="${SECRETS_DIR}/hp-db-exporters.env"
HP_UNITS=(hp-dozzle-agent hp-node-exporter hp-gpu-exporter hp-postgres-exporter hp-oracle-exporter hp-alloy)

ora_podman() { sudo -n podman --root "${ORA2PG_ROOT}" --runroot "${ORA2PG_RUNROOT}" "$@"; }
lock_feld() { awk -F': ' -v f="$1" '$1==f{gsub(/ /,"",$2); print $2; exit}' "${root}/versions.lock" 2>/dev/null || true; }
port_up() { local c; c=$(curl -s -o /dev/null --max-time 3 -w '%{http_code}' "http://127.0.0.1:$1/" 2>/dev/null || true); [[ "$c" != "000" ]]; }
# Der Dozzle-Agent spricht gRPC ueber TLS (Dozzle v8.x: internal/agent -
# eingebettetes Selbstsigniert-Zertifikat, Client mit InsecureSkipVerify).
# Eine HTTP-Sonde (curl http://...) scheitert daher immer mit "Empty reply",
# auch wenn der Agent gesund ist. openssl s_client liefert fuer den
# Handshake NICHTS Verlaessliches als Exit-Code (1 bei Self-Signed und bei
# totem Port); decisive ist das server-Zertifikat in der Ausgabe. Die
# Ausgabe wird gesammelt statt pipe-gegrript: grep -q schliesst die Pipe
# frueh, openssl stirbt an SIGPIPE und pipefail wuerde das Ergebnis
# faelschlich verdrehen.
port_up_tls() {
  local out
  out=$(echo | timeout 5 openssl s_client -connect "127.0.0.1:$1" 2>/dev/null) || true
  [[ "${out}" == *"subject="* ]]
}

# write_unit schreibt ein Quadlet atomar (tmp+mv, abruchssicher) und meldet
# per Exit-Code 1, ob sich der Inhalt geaendert hat oder die Datei neu ist.
# Ohne diese Meldung bliebe ein erneuter Lauf nach Skriptkorrekturen still
# beim alten Stand: `start` ist auf aktiven Units ein No-Op. Die CHANGED-Liste
# steuert unten den Restart nur dort, wo das Quadlet sich wirklich geaendert
# hat (Review 2026-12-13, Minor #5 / Nit #7).
declare -a CHANGED_UNITS=()
write_unit() {
  local f="$1" tmp
  tmp="$(mktemp "${UNIT_DIR}/.$(basename "${f}").tmp.XXXXXX")"
  cat > "${tmp}"
  if [[ -f "${f}" ]] && cmp -s "${tmp}" "${f}"; then
    rm -f "${tmp}"
    return 0
  fi
  chmod 0644 "${tmp}"
  mv "${tmp}" "${f}"
  return 1
}

check_only=0
[[ "${1:-}" == "--check" ]] && check_only=1

if (( check_only )); then
  missing=0
  for u in "${HP_UNITS[@]}"; do
    systemctl --user is-active --quiet "${u}.service" || { printf 'FEHLT: %s laeuft nicht\n' "$u"; missing=1; }
  done
  systemctl --user is-active --quiet podman.socket || { printf 'FEHLT: podman.socket ist nicht aktiv\n'; missing=1; }
  [[ -f "${DB_EXPORTERS_ENV}" ]] || { printf 'FEHLT: %s fehlt\n' "${DB_EXPORTERS_ENV}"; missing=1; }
  for p in 9100 9835 9187 9161; do
    port_up "$p" || { printf 'FEHLT: Port %s antwortet nicht\n' "$p"; missing=1; }
  done
  port_up_tls 7007 || { printf 'FEHLT: Port 7007 (Dozzle-Agent, TLS) antwortet nicht\n'; missing=1; }
  (( missing == 0 )) && printf 'OK: HP-Subknoten vollstaendig\n'
  exit "${missing}"
fi

need_cmd podman 'Jetzt ausfuehren: make install'
command -v sudo >/dev/null || die 'sudo fehlt'
sudo -n true 2>/dev/null || die 'sudo -n (NOPASSWD) wird fuer die getrennte DB-Podman-Instanz benoetigt'

# 1) Podman-Socket aktiv (Dozzle-Agent und Alloy lesen ihn).
run systemctl --user enable --now podman.socket

# 2) ufw: nur das LAN (Hub) darf Agent- und Exporter-Ports erreichen.
#    ufw allow ist idempotent (Duplikate werden nicht erzeugt). 12346 ist
#    Alloy' eigener HTTP-Port (Metriken + readiness); der Hub scrapt ihn als
#    Job hp-alloy (config/monitoring/prometheus.yml).
need_cmd ufw 'ufw fehlt - die Ports liessen sich sonst nicht auf das LAN beschraenken. CachyOS/Arch: sudo pacman -S ufw, dann erneut ausfuehren.'
for spec in 7007:dozzle-agent 9100:node-exporter 9835:gpu-exporter 9187:postgres-exporter 9161:oracle-exporter 12346:alloy; do
  port="${spec%%:*}"; name="${spec##*:}"
  run sudo ufw allow from "${LAN_ALLOW}" to any port "${port}" proto tcp comment "HP ${name} (LUNI hub)"
done

# 3) DB-Monitoring-Nutzer + Secrets-Datei (einmalig; Passwoerter bleiben lokal).
if [[ ! -f "${DB_EXPORTERS_ENV}" ]]; then
  install -d -m 0700 "${SECRETS_DIR}"
  pg_pw="$(openssl rand -hex 16)"
  # Oracle-quoted-Identifikatoren (Passwoerter in "..." ) sind hier auf 30
  # Zeichen begrenzt (ORA-00972 bei 32, gemessen auf 21c EE) -> hex 12 = 24.
  ora_pw="$(openssl rand -hex 12)"

  log "PostgreSQL: Monitoring-Rolle pgexporter (pg_monitor) in ${PG_CONTAINER}"
  ora_podman exec -i "${PG_CONTAINER}" sh -c 'PGPASSWORD=$(cat "$POSTGRES_PASSWORD_FILE") psql -U postgres -v ON_ERROR_STOP=1 -q' <<SQL
DO \$\$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pgexporter') THEN
    CREATE ROLE pgexporter LOGIN PASSWORD '${pg_pw}';
  ELSE
    ALTER ROLE pgexporter WITH LOGIN PASSWORD '${pg_pw}';
  END IF;
END \$\$;
GRANT pg_monitor TO pgexporter;
SQL

  log "Oracle: Monitoring-Nutzer ora_exporter in PDB ${ORA_PDB} (${ORA_CONTAINER})"
  # Das SQL muss zu sqlplus und nicht zu bash: hieredoc als stdin an sqlplus.
  ora_podman exec -i "${ORA_CONTAINER}" bash -lc 'sqlplus -s / as sysdba' <<SQL
whenever sqlerror exit sql.sqlcode
alter session set container=${ORA_PDB};
declare n number;
begin
  select count(*) into n from dba_users where username = 'ORA_EXPORTER';
  if n = 0 then
    execute immediate 'CREATE USER ora_exporter IDENTIFIED BY "${ora_pw}"';
  else
    execute immediate 'ALTER USER ora_exporter IDENTIFIED BY "${ora_pw}"';
  end if;
end;
/
grant create session to ora_exporter;
grant select_catalog_role to ora_exporter;
exit
SQL

  umask 077
  cat > "${DB_EXPORTERS_ENV}" <<EOF
# HP DB-Exporter-DSNs - erzeugt von scripts/78-setup-hp-subnode.sh.
# Nicht in Git; 0600. Die DB-Nutzer heißen pgexporter / ora_exporter.
# Part 3 rendert daraus die je-Container-Env-Dateien (beide Exporter lesen
# DATA_SOURCE_NAME, koennen sich eine Datei also nicht teilen).
PG_EXPORTER_DSN=postgres://pgexporter:${pg_pw}@127.0.0.1:${PG_LOOP_PORT}/postgres?sslmode=disable
ORA_EXPORTER_DSN=oracle://ora_exporter:${ora_pw}@127.0.0.1:${ORA_LOOP_PORT}/${ORA_PDB}
EOF
  chmod 600 "${DB_EXPORTERS_ENV}"
  log "Secrets geschrieben: ${DB_EXPORTERS_ENV}"
else
  log "Secrets-Datei existiert bereits: ${DB_EXPORTERS_ENV}"
fi

# 4) Env-Dateien je Exporter: beide lesen DATA_SOURCE_NAME, koennen sich also
#    eine gemeinsame Datei nicht teilen (wuerde sich gegenseitig ueberschreiben).
set -a; source "${DB_EXPORTERS_ENV}"; set +a
render_env() {
  local name="$1" dsn="$2"
  umask 077
  printf 'DATA_SOURCE_NAME=%s\n' "${dsn}" > "${SECRETS_DIR}/${name}.env"
  chmod 600 "${SECRETS_DIR}/${name}.env"
}
render_env hp-postgres-exporter "${PG_EXPORTER_DSN}"
render_env hp-oracle-exporter "${ORA_EXPORTER_DSN}"

# 5) Bildreferenzen aus versions.lock (einzige Quelle der Wahrheit).
lock_img() { # $1=feld $2=digest-feld $3=fallback
  local img dig
  img="$(lock_feld "$1")"; dig="$(lock_feld "$2")"
  [[ -z "${img}" ]] && img="$3"
  [[ -n "${dig}" && "${img}" != *@* ]] && img="${img}@${dig}"
  printf '%s' "${img}"
}
node_img="$(lock_img node_exporter_image node_exporter_image_digest 'docker.io/prom/node-exporter:v1.8.2')"
gpu_img="$(lock_img nvidia_gpu_exporter_image nvidia_gpu_exporter_image_digest 'docker.io/utkuozdemir/nvidia_gpu_exporter:1.4.0')"
# DB-Exportier ebenfalls digest-gepinnt (lock_img haengt @digest an): ein
# freier Tag im Quadlet driftet sonst still von versions.lock weg.
pgexp_img="$(lock_img postgres_exporter_image postgres_exporter_image_digest 'quay.io/prometheuscommunity/postgres-exporter:v0.21.1')"
oraexp_img="$(lock_img oracle_exporter_image oracle_exporter_image_digest 'ghcr.io/iamseth/oracledb_exporter:0.5.0')"
# Dozzle/Alloy: wie in den P16-Quadlets (Tag; Digest steht in versions.lock).
dozzle_img="docker.io/amir20/dozzle:v8.14.7"
alloy_img="docker.io/grafana/alloy:v1.10.2"

# 6) Quadlets erzeugen (Laufzeit-Rendering wie bei 70-setup-hp-mcp-forwarders).
install -d "${UNIT_DIR}"

write_unit "${UNIT_DIR}/hp-node-exporter.container" <<EOF || CHANGED_UNITS+=("hp-node-exporter")
# ERZEUGT von scripts/78-setup-hp-subnode.sh - nicht per Hand editieren.
[Unit]
Description=HP node exporter (Host-Metriken fuer den Hub-Prometheus)

[Container]
Image=${node_img}
ContainerName=hp-node-exporter
Network=host
Volume=/:/host:ro,rslave
PodmanArgs=--hostname=hp
Exec=--path.rootfs=/host --web.listen-address=0.0.0.0:9100 --collector.netdev.device-exclude=^(lo|veth|tap|docker|podman|cni|br-|wg|tun|virbr) --collector.filesystem.mount-points-exclude=^(/run/user|/etc/hostname)(/.*)?\$

[Service]
Restart=always
RestartSec=15

[Install]
WantedBy=default.target
EOF

write_unit "${UNIT_DIR}/hp-gpu-exporter.container" <<EOF || CHANGED_UNITS+=("hp-gpu-exporter")
# ERZEUGT von scripts/78-setup-hp-subnode.sh - nicht per Hand editieren.
[Unit]
Description=HP GPU exporter (nvidia-smi) fuer den Hub-Prometheus

[Container]
Image=${gpu_img}
ContainerName=hp-gpu-exporter
Network=host
AddDevice=${GPU_CDI_DEVICE}
Exec=--web.listen-address=0.0.0.0:9835

[Service]
Restart=always
RestartSec=15

[Install]
WantedBy=default.target
EOF

write_unit "${UNIT_DIR}/hp-postgres-exporter.container" <<EOF || CHANGED_UNITS+=("hp-postgres-exporter")
# ERZEUGT von scripts/78-setup-hp-subnode.sh - nicht per Hand editieren.
# Network=host: pg19-lab01 veroeffentlicht 5432 auf die Host-Loopback (55432);
# der Exporter verbindet sich ueber 127.0.0.1 (DATA_SOURCE_NAME aus Env-Datei).
[Unit]
Description=HP PostgreSQL exporter (pg19-lab01) fuer den Hub-Prometheus

[Container]
Image=${pgexp_img}
ContainerName=hp-postgres-exporter
Network=host
EnvironmentFile=${SECRETS_DIR}/hp-postgres-exporter.env

[Service]
Restart=always
RestartSec=15

[Install]
WantedBy=default.target
EOF

write_unit "${UNIT_DIR}/hp-oracle-exporter.container" <<EOF || CHANGED_UNITS+=("hp-oracle-exporter")
# ERZEUGT von scripts/78-setup-hp-subnode.sh - nicht per Hand editieren.
# Network=host: ora21c-lab01 veroeffentlicht 1521 auf die Host-Loopback;
# verbindet sich als ora_exporter (PDB ${ORA_PDB}) ueber 127.0.0.1.
# Hinweis: das Projekt ist seit 2021 nicht mehr gewartet (Oracle verweist auf
# oracle-db-appdev-monitoring); 0.5.0 mit Go-Treiber ist fuer die Lab-
# ueberwachung der pragmatische Stand.
[Unit]
Description=HP Oracle exporter (ora21c-lab01/PDB ${ORA_PDB}) fuer den Hub-Prometheus

[Container]
Image=${oraexp_img}
ContainerName=hp-oracle-exporter
Network=host
EnvironmentFile=${SECRETS_DIR}/hp-oracle-exporter.env

[Service]
Restart=always
RestartSec=15

[Install]
WantedBy=default.target
EOF

write_unit "${UNIT_DIR}/hp-dozzle-agent.container" <<EOF || CHANGED_UNITS+=("hp-dozzle-agent")
# ERZEUGT von scripts/78-setup-hp-subnode.sh - nicht per Hand editieren.
# Der Hub-Dozzle (P16) verbindet sich mit DOZZLE_REMOTE_AGENT=192.168.0.93:7007
# (siehe quadlet/dozzle.container). v8.14.7 kennt kein endpoint|name-Schema;
# der angezeigte Host-Name kommt von DOZZLE_HOSTNAME hier im Agent.
[Unit]
Description=Dozzle agent (HP) - Log-Endpunkt fuer den Hub-Dozzle auf P16

[Container]
Image=${dozzle_img}
ContainerName=hp-dozzle-agent
# Network=host: Der Agent lauscht im agent-Modus standardmaessig auf :7007
# (DOZZLE_PORT wird von v8.14.7 nicht erkannt - "Unexpected environment
# variable" im Log). Pasta-PublishPort wurde auf diesem Host nicht korrekt
# weitergeleitet (pasta hoerte 0.0.0.0:7007, gab die Verbindung aber leer
# zurueck); host ist das bewaehrte Muster auf HP (basalt, prometheus,
# node-exporter). bindv6only=0 -> der [::]-Listener nimmt IPv4 an.
Network=host
Environment=DOZZLE_HOSTNAME=HP
Volume=%t/podman/podman.sock:/var/run/docker.sock:ro
Exec=agent

[Service]
Restart=always
RestartSec=15

[Install]
WantedBy=default.target
EOF

write_unit "${UNIT_DIR}/hp-alloy.container" <<EOF || CHANGED_UNITS+=("hp-alloy")
# ERZEUGT von scripts/78-setup-hp-subnode.sh - nicht per Hand editieren.
# Schickt HP-Logs (Container-Socket + Benutz-Journal von qwen4-basalt-hp)
# an das Hub-Loki auf P16 (config/monitoring/alloy-hp.alloy).
[Unit]
Description=Alloy log shipper (HP -> Hub-Loki auf P16)

[Container]
Image=${alloy_img}
ContainerName=hp-alloy
# host-Netz wie alle HP-Dienste: Pasta-PublishPort ist auf HP kaputt (nimmt
# TCP an, beantwortet nichts), und ohne host-Netz bliebe :12346 im Container-
# Netns unsichtbar - der Hub-Scraper haeelte ein totes Ziel (Befund 2026-12-13).
Network=host
Volume=${root}/config/monitoring/alloy-hp.alloy:/etc/alloy/config.alloy:ro,Z
Volume=/var/log/journal:/var/log/journal:ro
Volume=%t/podman/podman.sock:/var/run/docker.sock:ro
Volume=hp-alloy-data:/var/lib/alloy/data
# 0.0.0.0, damit der Hub-Prometheus hp-alloy als Metrikziel scrapt (ufw auf
# HP begrenzt den Port aufs LAN); alloy-hp.alloy shippt die Logs zum Hub-Loki.
Exec=run /etc/alloy/config.alloy --server.http.listen-addr=0.0.0.0:12346 --disable-reporting

[Service]
Restart=always
RestartSec=15

[Install]
WantedBy=default.target
EOF

# 7) Erzeugen, starten, Pruefen.
run systemctl --user daemon-reload
# Quadlets sind systemd-generierte Units (list-unit-files zeigt STATE=generated):
# `enable` ist darauf nicht moeglich ("transient or generated") und auch nicht
# noetig - der Generator verdrahtet den Autostart aus der [Install]-Sektion
# (default.target.wants unter /run/user/<uid>/systemd/generator). Hier genuegt
# `start`; nach einem Reboot zieht default.target die Wants-Symlinks. Units
# deren Quadlet-Inhalt sich geaendert hat (CHANGED_UNITS) werden zusaetzlich
# neu gestartet, damit die Aenderung (z.B. ein neues Image) wirksam wird.
for u in "${HP_UNITS[@]}"; do
  changed=0
  if [[ ${#CHANGED_UNITS[@]} -gt 0 ]]; then
    for c in "${CHANGED_UNITS[@]}"; do
      if [[ "${c}" == "${u}" ]]; then changed=1; fi
    done
  fi
  if [[ "${changed}" == 1 ]] && systemctl --user is-active --quiet "${u}.service"; then
    log "${u}: Quadlet-Inhalt geaendert - Unit wird neu gestartet"
    run systemctl --user restart "${u}.service"
    sleep 2
    if ! systemctl --user is-active --quiet "${u}.service"; then
      # Fallback: alt Container klemmt den Namen fest (aelteres Podman setzt
      # kein --replace im generierten ExecStart).
      podman rm -f "${u}" >/dev/null 2>&1 || true
      run systemctl --user start "${u}.service"
    fi
  else
    run systemctl --user start "${u}.service"
  fi
done

sleep 8
fail=0
for u in "${HP_UNITS[@]}"; do
  if systemctl --user is-active --quiet "${u}.service"; then
    log "OK:   ${u}"
  else
    log "FEHLT: ${u} ist nicht aktiv"
    systemctl --user --no-pager -n 5 status "${u}.service" 2>&1 | sed 's/^/       /' || true
    fail=1
  fi
done
for p in 9100 9835 9187 9161; do
  if port_up "$p"; then log "OK:   Port ${p} antwortet"; else log "WARNUNG: Port ${p} antwortet nicht (noch)"; fail=1; fi
done
if port_up_tls 7007; then log "OK:   Port 7007 (Dozzle-Agent, TLS-Handshake)"; else log "WARNUNG: Port 7007 antwortet nicht (noch)"; fail=1; fi

if (( fail == 0 )); then
  log "HP-Subknoten komplett. Naechste Schritte am Hub (P16):"
  log "  1. Repo-Aenderungen am Hub anwenden: git pull && make apply-units"
  log "     (prometheus.yml hp-*-Jobs + quadlet/dozzle.container:"
  log "      DOZZLE_REMOTE_AGENT=${HP_LAN_IP}:7007, Agent-Name via DOZZLE_HOSTNAME)"
  log "  2. Prometheus-Reload: systemctl --user reload prometheus.service"
  log "  3. Pruefen: http://P16:9090/targets (hp-node/hp-gpu/hp-postgres/hp-oracle = UP)"
  log "     Dozzle-UI: Host-Waehler zeigt jetzt P16 + HP."
  log "     Grafana/Loki: HP-Logs unter {host=\"hp\"} (Alloy schiebt an :3100)."
else
  die 'Einzelteile fehlen - Ausgabe oben prüfen, Skript erneut ausführen (idempotent)'
fi
