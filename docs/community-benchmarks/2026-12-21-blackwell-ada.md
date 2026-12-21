# Local inference measurements — Blackwell and Ada, 2026-12-16 to 19

Independent, personal hardware tests; not official model benchmarks, quality rankings or a cross-machine leaderboard. This is a sanitized transcription of measured run summaries. Raw logs remain local/private. Missing cells are not interpolated. Aggregate output rate means total generated tokens / elapsed batch wall time; do not compare against decode-only or per-stream rates. Cn = n concurrent clients unless explicitly stated. No HF/AA intelligence score is inferred from throughput.

## 1. DeepSeek V4.1 Flash 1214 STQ 1.750 bpw: Engram I/O matters

Checkpoint: [florian862-art/DeepSeek-V4.1-Flash-1214-STQ-Basalt](https://huggingface.co/florian862-art/DeepSeek-V4.1-Flash-1214-STQ-Basalt), exact 300093740251-byte pack, revision e2bff48251ab52676bb2d1f4aeeb49208e901e39, SHA256 1f3103d0a61dd94743a032e35348b21b2c9d8806f5f91932804e9c94520ca008. Linux, RTX PRO 6000 Blackwell 96 GB external PCIe Gen4 x4, ~187 GiB host RAM. Peer tests also use RTX PRO 4000 Blackwell laptop 16 GB. 6000 power limit 600 W, 4000 95 W as reported in the earlier PR.

Local experimental engine based on Basalt main 4a51298 plus external Engram reader changes (not stock Basalt). Same logical Engram bytes verified via SHA256, 161284798500 bytes. Original model data unchanged. Original backing: ZFS recordsize 4 MiB, zstd-3, primarycache=metadata, direct=disabled. Scratch backing: 128 KiB, compression=off, primarycache=all, direct=disabled. These properties change together: not an isolated recordsize experiment or a recommendation to change a whole pool.

Solo 6000; spec8, draft experts 32, 15 workers, FP8 KV, context 262144, PLE row cache 1048576, prompt cache 0, greedy seed 1214, thinking off, max 384 generated tokens.

| Backing / PLE mode | Fixed technical prompt 2x2 t/s (two sessions) | Varied prompts, mean t/s (five prompts) | Fresh-prompt C4 mean aggregate t/s (3 batches) |
|---|---:|---:|---:|
| Original direct | 30.94 / 32.18 | 33.36 | 40.34 |
| Original buffered | 32.01 / 32.47 | 32.71 | 40.16 |
| External direct | 57.09 / 59.08 | 59.18 | 66.85 |
| External buffered | 55.83 / 57.09 | 59.08 | 66.61 |

Varied prompt relative gain external direct +77.4%; C4 +65.7%. Fixed prompt 2x2 was effectively uncapped ARC (attempted 4 GiB cap below c_min); varied and C4 used verified effective 8 GiB ARC cap. No global cache flush: storage cache state unknown, even when prompt cache hits were zero. Different generated token sequences and arm-specific fresh prompts in C4 are caveats. Binary SHA256 prefixes: 81d83a30 (fixed), c16ead51 (varied), 7e0f2553 (fresh/C4). All measured sessions guarded against swap growth/OOM. C4 external direct individual batches 64.82/68.09/67.65; original direct 33.87/41.47/45.69. C4 stream median 10.84 → 17.14 t/s; TTFT p50 5.04 → 5.13 s. Fixed prompt external direct +84%; not the headline. Nsight observed 23,721 pread calls and substantial CPU waits; small 4 KiB random reads on large compressed records are a plausible source of I/O amplification. Reader collect time and p95 dropped sharply on scratch backing. Buffered flag alone did not materially improve throughput. No default changes or general quality claim; limited deterministic and serving parity checked, full quality/KLD and genuine cold storage tests pending. An attempted 11k-token original-backing prefill stalled; reduced 1k/2k screens completed.

### Peer topology — separate, original backing and stock nightly
G0, 2026-12-18, Basalt e29bf7300317b5555918d1eaaed2efdc98e05424; BetterBench cold short, 4-request schedule, 3 repetitions per level, same checkpoint, spec8, FP8 KV, 1M PLE rows, greedy. Zero cached prefixes, no swap growth/OOM. Forward order only, not a fully balanced topology conclusion.
| GPU configuration | C1 | C2 | C3 | C4 |
|---|---:|---:|---:|---:|
| 6000 + 4000 peer, 15 workers | 44.48 | 53.47 | 54.82 | 58.08 |
| 6000 solo, 15 workers | 26.84 | 32.67 | 34.30 | 34.65 |
| 6000 solo, 8 workers | 29.05 | 32.31 | 32.24 | 35.06 |
| 6000 + 4000 peer, 8 workers | 41.62 | 48.93 | 55.12 | 56.45 |

Separate matched fixed-technical-prompt test (Dec 17, 192-token default thinking, spec0, 2 balanced sessions per cell) peer C1/C2/C4/C8 24.39/28.81/32.38/32.51 vs solo 22.27/27.31/28.05/26.83. C8 was eight clients on four slots. For 384-token thinking-off cooled test, topology ranking reversed: solo faster at C1/C2/C4, parity at C8. Do not generalize peer superiority; no peer + new external backing combination established here.

Related upstream: [Basalt PR #2983](https://github.com/jesdga95/basalt/pull/2983) includes separate basalt-bench conv/struct results and actual PR evidence. The filesystem experiment above is not a test of the current PR head.

## 2. Glimmer and Nano — single RTX PRO 6000 Blackwell 96 GB

2026-12-19, Linux, BetterBench 0.6.0 corpus v1, quick 32K context cap, greedy, seed 1214, unique_nonce=true. Output aggregate throughput, not basalt-bench conv/struct/prose. No claim of identical output length/quality across models.
| Model | Engine / configuration | C1 | C2 | C4 | C8 | Peak VRAM |
|---|---|---:|---:|---:|---:|---:|
| Muse Glimmer 1.5 30B NVFP4 | Basalt 4d7beb5d0, DFlash2 spec16, FP16 KV, max-running 4 | 498.7 | — | 877.9 | — | 21.1 GiB |
| Muse Glimmer 1.5 30B NVFP4 | SGLang, DFlash draft16, FlashInfer, default BF16 KV | 301.7 | 489.0 | 805.6 | 966.5 | 71.5 GiB |
| Mistral 5 Nano Preview MXFP4 | Basalt 4d8e2389f99ab6f8236b671e8fdf849236559c3e, MTP spec4, FP8 KV, max-running 8 | 378.2 | 533.1 | 666.1 | 773.0 | 60.4 GiB |

Basalt Glimmer pack converted from Meta NVFP4 plus assistant, 2931 tensors byte-identical verified, SHA256 653c7117d974c760b4de28c837c5ec30187bf7a10c12219ffac3a5fc012ebd61. Same screening config spec0: C1 99.1, C4 322.0. Spec16 TTFT p50 C1 61 ms; prefill 2k/8k/16k/32k 12088/14715/14677/13854 t/s. No C8 or long-context/agent-task validation for this Basalt Glimmer arm. SGLang tested correct answers ~100k and ~195k prompt tokens; cold TTFT 20.38/44.61 s, warm 0.21/0.36 s. Some SGLang screens overlapped unrelated GPU0 activity; exact SGLang revision not established in the summary, so comparison is provisional.

Nano native MXFP4 pack SHA256 a4112e8130f4ac34979a4e3b41ef93327786e5cb85a8ccc64d8a25a653fcc200, all 512/512 experts per layer resident, hit 100%, reported PCIe expert traffic 0%. C1/C2/C4/C8 TTFT p50 66.6/80.2/99.7/382.0 ms. Prefill 2k/8k/16k/32k 11603/16155/16938/16570 t/s. Separate spec4 vs spec0 screen C1 380.7 vs 202.9, C4 705.1 vs 446.6. Long-context single slot ~100k/~195k correct with cold TTFT 6.39/13.81 s, warm 0.03/0.03 s; two OpenCode task smokes passed (not standardized agent quality tests). Peak measured GPU power ~603 W Glimmer / 602 W Nano, not average power. No claim for RTX 4000 or Ada Nano here.

## 3. RTX 3500 Ada laptop (12 GB) — Qwen4 35B A3B, historical screening

2026-12-08, Linux. UD-IQ4_XS-labeled screen, four short prompts (coding, JSON, reasoning, tool-call), greedy, reasoning off, output cap 128, warm repeat. Historical schema v1; corrected audit found incomplete token/pack provenance, so these are screening ranges only, not a verified winner or Swift NVFP4 measurements. Basalt-Ada separate Q5_K_M MTP arm is not a matched checkpoint.
| Engine | Warm decode t/s range | Warm TTFT s | Peak VRAM MiB |
|---|---:|---:|---:|
| Strata | 94.1–99.3 | 0.038–0.039 | 11273 |
| PolyStrata | 82.0–88.1 | 0.025–0.035 | 11769 |
| Ruskin | 71.0–92.0 | 0.107–0.356 | 11472 |
| RustingStrata | 53.1–72.3 | 0.054–0.066 | 11479 |
| ikllama | 40.8–48.5 | 0.133–0.495 | 6781 |
| llama.cpp | 37.5–41.1 | 0.100–0.164 | 6741 |
| FATE | 36.1–42.3 | 0.100–0.177 | 6741 |

Later corrected 2026-12-11 paired C1 E2E medians for forkhead (Basalt-Ada fork 12289f8b2, Q5_K_M) at 8k/32k/128k: 48.5/39.8/30.7; Strata-base 43.6/32.4/26.0. C2 32k distinct-prefix aggregate only 1.17–1.22x C1 across arms; same-prefix 1.32–1.40x. Do not attribute this to Swift or native Ada NVFP4 without exact receipt/pack identity. Production quality gates not passed; a prompt ambiguity affected one coding test. Upstream Basalt does not support Ada as primary compute; this was a third-party fork.

## 4. Contribution practice

- Publish exact checkpoint/revision/digest, GPU/VRAM, topology/OS/driver, engine commit, quant/KV, context and real prompt/output lengths, spec options, concurrency, cache state, power limit and errors.
- Report native basalt-bench conv/struct/prose separately from BetterBench workload/aggregate. Submit unmodified native `basalt-bench --community` artifacts through upstream's community contribution path after validating metadata. This report is not that artifact.
- Prefer negative results with controlled comparisons to unqualified speed records. Never use speculative estimates or historical peak scores as a current benchmark.
- Pending: exact Swift NVFP4 run receipts, fresh matched Windows/native Linux/WSL comparisons, Nano on small GPUs, complete C1–C8 native runs, reproducible SGLang comparison, and upstream-ready review of any Engram patch.
