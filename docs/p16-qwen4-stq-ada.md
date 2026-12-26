# P16 Qwen4 STQ on RTX 3500 Ada

## Requirements register

| ID | Requirement | Status | Acceptance evidence |
|---|---|---|---|
| REQ-STQ-P16-PACK | Deploy the verified small Qwen4 STQ 2.000-bpw pack | Implemented | SHA-256 `41ad456ae5041dcb445e7176f10ad5f04c5b05e569d8eaa1a2ee0eee07662985` |
| REQ-STQ-P16-ENGINE | Use the tested Ada Qwen4 KV-auto Basalt fork and pinned binary | Implemented | Binary SHA-256 `d087ee01b82e7401c2395cd1df32add66d5318daa4a641138d519d1e9958a4af`; Basalt `v0.10.0 (728e697488-dirty)` |
| REQ-STQ-P16-RUNTIME | Serve on P16 Ada with INT8 KV, automatic KV pool, speculative decode and resident PLE | Implemented | Loopback port `30041`; GPU 0; `max-running=1`; `kv-pool=auto`; `spec=8`; `ple-io=ram` |
| REQ-STQ-P16-CONCURRENCY | Preserve a known safe default and report concurrency evidence accurately | Open | P16 STQ C1 was measured; STQ C2–C8 scaling evidence is from HP GPUs, not the P16 Ada |

## Artifacts and operation

- Model: `/srv/llm-models/Qwen4-35B-A3B-STQ-Basalt/Qwen4-35B-A3B-STQ-2.000bpw-6GB-8GB.basalt`.
- Release tree: `/srv/llm-tools/basalt-qwen4-stq-ada` (Basalt binary, Python server sources, locked Python dependencies).
- User unit: `basalt-qwen4-stq-ada.service`; API binds to `127.0.0.1:30041`.
- Install/check: `scripts/install-p16-qwen4-stq-ada.sh --install-only|--apply|--check`.
- Stop: `scripts/install-p16-qwen4-stq-ada.sh --stop`.
- Current launch reserves GPU 0 for this model, uses INT8 KV and `kv-pool=auto`, and allows one running request to fit the 12 GiB Ada conservatively.
- Start requires a 16 GiB host-memory budget, adding reclaimable ZFS ARC above its configured minimum to `MemAvailable`. This reflects the measured PLE and expert RAM placement without treating warm model-file cache as pinned use. `--install-only` lays down the disabled unit when another workload currently holds host memory.

## Measurement boundary

The 2.000-bpw pack was exercised on P16 with the Ada fork at 8k prompt length. The buffered-file-read arm measured 3,881 prompt tokens/s and 83.4 decode tokens/s for a 511-token client window. This was one run. The separate concurrency ladder was Swift NVFP4 on Ada. The STQ C1–C8 matrix used HP RTX PRO 4000/6000; its 6000 results do not establish Ada scaling. Do not claim parallel scaling on P16 until an Ada STQ ladder is measured.
