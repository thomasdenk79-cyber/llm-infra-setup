# Pflicht-Testmatrix

Für jeden Fall Datum, Version, Test-Session (redigiert), erwartete/tatsächliche Deployment-ID, HTTP-Status, Backend-Log-Beleg und PASS/FAIL/SKIP erfassen. Kein Produktiv-Ausfall für Tests provozieren.

| ID | Test | Erwartung |
|---|---|---|
| R01 | Beide gesund, 5 neue IDs | Alle HP |
| R02 | Dieselbe ID, 5 Turns und wechselnde Request-IDs | Alle HP, stabiler Pin |
| R03 | Neue Session ohne ID | HP, keine fiktive Session-Bindung |
| R04 | HP bewusst offline (Staging), neue Session | Ada |
| R05 | Bereits HP-gepinnte Session, HP offline | Ein erfolgreicher Failover auf Ada; vollständiger Verlauf |
| R06 | HP wieder gesund, R04/R05 fortsetzen und neue ID | Alte IDs bleiben Ada, neue ID HP |
| R07 | Ada-gepinnte Session, Ada offline, HP gesund | HP; nach Ada-Recovery weiter HP |
| R08 | Beide offline | 503/klare Fehlermeldung, kein Cloud-Fallback |
| R09 | HP gesund, Queue/C4/C8/429 | HP oder Backpressure/Fehler; kein Ada |
| R10 | 400, 401/403, Kontextlimit, Tool-Fehler bei gesundem HP | Originalfehler, kein Backend-Wechsel |
| R11 | Langer Prefill/Timeout bei weiterhin positiver Readiness | Kein Failover allein aufgrund Timeout |
| R12 | Stream bricht nach erstem Delta ab | Kein transparenter Replay, keine doppelten Tool-Aktionen |
| R13 | Gleichzeitige Erstrequests derselben ID (auch mehrere Worker) | Konsistenter Pin; nach erfolgreichem Failover kein Pingpong |
| R14 | Gleiche ID bei zwei Test-Callern, unterschiedliche Ausfallhistorie | Isolierte Pins |
| R15 | Proxy-Neustart/Workerwechsel mit persistentem Redis | Pins innerhalb TTL erhalten |
| R16 | TTL mit kurzer Staging-TTL verifizieren | Nach Ablauf neue Wahl nach HP-First; aktive Turns verlängern TTL |
| R17 | Ersatzbackend scheitert oder unterstützt Kontext nicht | Kein Erfolg vortäuschen, keine stille Kürzung/Pin-Migration |
| R18 | Beide Direktrouten + bisherige andere Modellrouten | Unverändert korrekt, kein ungefragter Failover |
| R19 | Prefix 8k/32k, kalt/warm, direkter und gerouteter Test | Backend bleibt gleich; tatsächliche Cache-Hits bzw. klar als nicht messbar dokumentiert |
| O01 | OpenCode v1/v2 Modellauflistung und CLI/TUI | Auto und Direktmodelle verfügbar, Auto als gewähltes lokales Profil |
| O02 | OpenCode Mehrturn mit Tool-Calling/Streaming | Stabiler echter Session-Header; korrektes Tool-Ergebnis, stabiler Backend-ID |
| O03 | OpenCode serve/Web, reconnect und Resume | Identische Session-ID und GPU, MCPs funktionieren |
| O04 | Zwei unabhängige Sessions/Subagents/Fork/Compaction | Keine Cross-Session-Kollision, Hauptsession behält Pin |
| O05 | OpenCode E2E-Failover, Recovery, weitere Turns | Ada bleibt nach HP-Recovery; neue Session HP; kein doppelter Tool-Aufruf |
| O06 | Bisherige Provider/Modelle, Agenten und MCPs | Keine Regression |

**Abnahme:** R01–R18 und O01–O06 müssen für produktiv genutzte Varianten bestanden sein (Staging-Faults zulässig, live nicht getestete Fälle kennzeichnen). R19 muss durchgeführt und ehrlich ausgewertet werden; Cache-Verbesserung nicht behaupten, wenn Backend keine Metriken anbietet. Nicht genutzte/nicht installierte OpenCode-Variante als N/A belegen. Bei FAIL kein produktiver Cutover. Kein künstliches Performance-Ziel vorgeben, primär korrekte Lokalität und Ausfallsemantik sicherstellen.
