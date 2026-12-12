# SGLang Hierarchical Cache (HiCache) fuer flash-next - vorbereitet, NICHT aktiv

Stand 2026-12-12. Option fuer den Owner zur Entscheidung, kein Rollout.
Die Runtime `speedy-prod` wird ausserhalb dieses Repos gestartet
(`speedy-luni-sglang-rtx6000/container/run.sh`); die Flags unten muessen dort
ergaenzt werden. Nur mit Owner-Freigabe und geplantem Neustart (Modell-Reload).

## Ist-Zustand (get_server_info, live)

| Parameter | Wert |
|---|---|
| max_running_requests | 8 (effektiv; spaeteres Flag ueberschreibt 4) |
| max_mamba_cache_size | 40 |
| mamba_radix_cache_strategy | extra_buffer |
| enable_hierarchical_cache | false |
| mem_fraction_static | 0.92 |
| page_size | 64 |

RAM P16 (free -m, 2026-12-12): gesamt 112401 MiB, benutzt 88025 MiB,
verfuegbar ~24375 MiB, Swap 0. GPU: 96090 / 97887 MiB belegt.

## Vorgeschlagene Flags

```
--enable-hierarchical-cache
--hicache-size 12            # GB Host-RAM fuer KV, explizit statt hicache-ratio
--hicache-write-policy write_through
```

Dimensionierung: `--hicache-ratio` (Default 2.0) bemisst den Host-Pool relativ
zum GPU-KV-Pool und wuerde bei ~0.92 VRAM-Anteil weit mehr als die ~24 GB
verfuegbaren RAM anfordern -> OOM-Risiko ohne Swap. Daher feste
`--hicache-size` von ca. halber freier RAM-Menge (12 GB), Rest als Reserve
fuer Page-Cache/andere Dienste. Vor Aktivierung `free -m` neu messen.

## Grenze durch --max-mamba-cache-size 40

flash-next ist ein Hybrid-Modell (Mamba/SSM + Attention). Ein Prefix-Treffer
braucht neben dem KV auch den gespeicherten Mamba-State am Trefferpunkt.
`--max-mamba-cache-size 40` begrenzt die Zahl dieser States auf 40 Slots
(laufende Requests plus gecachte Prefixe). Bei vielen parallelen, langen
Agent-Sessions (OpenCode, je mehrere Checkpoints) werden Mamba-States
verdraengt, und Prefix-Reuse faellt trotz vorhandenem KV (auch mit HiCache)
weg. HiCache allein loest das nicht; fuer viele Sessions muesste
max-mamba-cache-size steigen, was VRAM kostet (KV-Pool schrumpft).

## Aktivierung (spaeter, mit Freigabe)

1. `free -m` pruefen; hicache-size anpassen.
2. Flags im speedy run.sh ergaenzen, speedy-prod neu starten.
3. Pruefen: get_server_info `enable_hierarchical_cache: true`,
   /v1/models, LiteLLM-Alias qwen38-flash, Prefix-Hit-Rate in Grafana.
4. Rueckweg: Flags entfernen, Neustart.
