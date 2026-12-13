# Basalt Qwen3.8-FN on RTX PRO 6000: comparison evidence

## Status

- Last live audit: 2026-12-13
- DQ8 and DQ6_K downloads are complete and SHA-verified.
- Live lane: main Basalt `88036636f79bb2834bf62aa941ae96429da76b3b`, DQ8, port `8088`, direct PLE.
- Fresh live exact smoke passed with `reasoning_effort=none`: `SWIFT_OK`; prompt 23, decode 4, 536.1 prompt tok/s, 212.8 decode tok/s.
- Port `30000`, Speedy/SGLang and port `8088` lifecycle state were not changed by this audit.
- Historical owner approval exists in `/srv/luni-repos/luni-ai-operator/log/actions.log` at 2026-12-12 21:36Z and 22:01Z for the port 8088 Basalt window and stopping/restoring Speedy. It has no renewed post-Xid-79/post-recovery scope, so new post-recovery benchmark or lifecycle action requires explicit re-confirmation.

## Requirements register

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| REQ-DQ-DOWNLOAD | DQ8/DQ6_K are complete and immutable | PASS | DQ8 SHA-256 `c96e8...`; DQ6_K SHA-256 `177f9b...` |
| REQ-STABLE-MAIN | Stable and main Basalt builds are audited | PASS | Stable `fc721dec25ad`; main `88036636f79b` |
| REQ-CTEST | CPU/build gates are run on candidate binaries | PASS | Fresh stable 139/142 and main 139/141 full CPU-label runs; fresh stable/main NVFP4-MTP-KV-PLE target subsets 10/10 each |
| REQ-P3-HARDENING | Lossless and launcher hardening are tested | PASS | P3 `test_basalt_hardening.py`: 24/24 passed |
| REQ-LOSSLESS-CPU | Lossless flag, quality-suite and KV-pool CPU gates pass | PASS | Fresh stable/main `quality_suite_test`, `flag_rules_test`, `kv_pool_test`: 3/3 each |
| REQ-LIVE-DQ8 | DQ8 exact smoke passes on live main lane | PASS | HTTP 200, exact `SWIFT_OK`, direct PLE |
| REQ-LIVE-DQ6 | DQ6_K exact smoke passes on main lane | PASS | Direct PLE, exact `basalt-smoke-ok` smoke in the 064812 run |
| REQ-NO-SPEEDY | No Speedy/SGLang or port 30000 lifecycle change | PASS | Historical owner window policy exists; no new lifecycle change |
| REQ-GPU-WINDOW | DQ8/DQ6 and direct/RAM comparison requires an owner gate | BLOCKED | Historical approval exists for 8088, but no renewed post-Xid-79/post-recovery window record is present |

## Download identity

| Pack | Size | SHA-256 | State |
|---|---:|---|---|
| DQ8 | 132367747589 B | `c96e8f301df7156d0ee7cf6158dd210bbeec4ef8a80418a427826955d0e3fe69` | complete |
| DQ6_K | 131681979197 B | `177f9b70c63ecd7efd17fc705ad85a8c8253d59e4f04dd10a001b556d15fad33` | complete |

No `.part`, `.incomplete`, or `.tmp` file remains under the model directory.

## Candidate identity

| Candidate | Build HEAD | Binary SHA-256 | CMake |
|---|---|---|---|
| Stable | `fc721dec25adfb0ea7fb1dcbc2bd05c6508599af` | `86b284899c611fa17d55602d04459837e8d280e7bf80ca112c45b62154719de6` | Release, SM120 |
| Main/live | `88036636f79bb2834bf62aa941ae96429da76b3b` | `5fbe2542019dba144772341417c4110544bb7355d24ca15dda1fbe745c113276` | Release, SM120 |

Main improved the stable CPU gate from 139/142 to 139/141: it removes the stable-only `platform_cpu_test` failure. Both retain the PDL allowlist finding (`pdl_order`) and the host/no-CUDA GPU-select environment finding. The fresh isolated NVFP4/MTP/KV/PLE subset passed 10/10 on both stable `fc721dec25ad` and main `88036636f79b`; P3 launcher hardening passed 24/24. The lossless CPU sample (`quality_suite_test`, `flag_rules_test`, `kv_pool_test`) passed 3/3 on both builds. Full stable/main CPU-label runs were saved under `/srv/llm-cache/basalt-fn/ctest-cpu-*-fresh-20261213.log`.

## Lossless precision evidence

The source precision gate documents the following for Flash-Next:

- `int8` KV against FP16 KV: dKLD `+0.0000 [-0.0010, +0.0010]`, top-1 `+0.15`; verdict lossless.
- Draft/window width: 275 prompts gave identical greedy output and 275 of 275 exact token sequences; forced rows were identical.
- Relaxed drafting, route-prior and route-tail-skip are lossy opt-ins and must remain off for a lossless arm.
- DQ8 dense against BF16: dKLD `-0.0014 [-0.0025, -0.0003]`, top-1 `+0.27`.
- DQ6_K dense against Q8_0 dense: dKLD `-0.0059 [-0.0074, -0.0043]`, top-1 `+0.55`.

Therefore DQ8 is the closer/lower-loss dense arm. DQ6_K is faster on dense/decode in the upstream paired gate: 7.8% prose, 5.6% conversation and 10.2% structured in the cited 400 W + 180 W result.

## Live PLE and pack evidence

### Main DQ8 direct

- Live run: `/srv/llm-cache/basalt-fn/runs/20261213-073202Z-main-dq8`
- Exact smoke: `basalt-smoke-ok` in the run artifact; independent audit prompt returned exact `SWIFT_OK`.
- Decode smoke: 289.9 tok/s in the run artifact; independent exact chat: 207.3 predicted tok/s.
- Launch: 262416 context, INT8 KV/KV pool, MTP spec 8, suffix draft 3, prefill auto, direct PLE, 24 GiB RAM reserve, 2 GiB VRAM reserve, 8 running slots.

### Main DQ6_K direct

- Live run: `/srv/llm-cache/basalt-fn/runs/20261213-064812Z-main-dq6k`
- Exact smoke: `basalt-smoke-ok`.
- Decode smoke: 292.7 predicted tok/s.
- Launch: same main build and direct PLE/INT8 KV/MTP/spec 8 profile.

### Stable DQ6_K

- Run: `/srv/llm-cache/basalt-fn/runs/20261212-111354Z-stable-dq6k`
- Stable DQ6 did not pass model checks because its launch passed `--kv-pool on`; the server reported `unknown argument: on`.
- This is launch-arm evidence, not a stable-DQ6 model-quality result.

## Direct/RAM DQ8 benchmark evidence

Existing 512-output DQ8 runs on main `88036636f79b` used the matched method and 20 passes:

| Arm | 262K shared prefill aggregate | C8 synchronous aggregate | C8 decode/TTFT | Result |
|---|---:|---:|---:|---|
| Direct | 2.604M tok/s | 469.5 aggregate | 75.6 decode, 513 ms TTFT | slightly better deep prefill |
| RAM | 2.182M tok/s | 464.9 aggregate | 73.8 decode, 456 ms TTFT | slightly lower TTFT and C8 decode |

The direct deep-prefill target-depth run reached 262144-token target evidence before a later direct-C1-C8 run hit a GPU/driver fault. The RAM target-depth run completed in its 023132 evidence bundle. The fault investigation concluded that the engine reported normal CUDA/K/V copies correctly; the first visible fault was followed by NVIDIA driver/eGPU failure. It was not attributed to Basalt logic.

PCIe state is now recovered: GPU1 is present, Gen4 x4, P5/idle. No post-recovery DQ8/DQ6 matched repeat suite was recorded in the current audit.

## Provisional best arm

For a lossless and quality-first candidate, the evidence supports:

- Main Basalt `88036636f79bb2834bf62aa941ae96429da76b3b`, not stable `fc721dec25ad`.
- DQ8 over DQ6_K for lossless/quality-first use.
- INT8 KV, MTP/spec 8 with verification, and prefill auto.
- Relaxed drafting, route-prior and route-tail-skip remain off.
- PLE RAM remains the conservative default until matched post-recovery direct/RAM repeats: the RAM target-depth bundle completed and direct deep-load had a hardware/driver fault.
- Direct PLE remains the throughput candidate; it showed slightly better 131K/262K shared prefill in the existing benchmark bundle.

This is a provisional arm, not a final post-recovery winner.

## Exact blocker

Historical owner approval is recorded for the port 8088 Basalt window, including stop Speedy/run Basalt/restore Speedy policy. It is not a renewed post-Xid-79/post-recovery benchmark authorization. A final winner requires a matched, repeated GPU benchmark after explicit re-confirmation of the post-recovery RTX PRO 6000 GPU window:

1. verify stable-DQ6 and main-DQ6 with the corrected `--kv-pool` launch syntax;
2. compare DQ8/DQ6_K at equal direct/RAM PLE, INT8 KV, spec/MTP and max-running settings;
3. repeat 262K depth and C1-C8 under a bounded evidence batch;
4. require exact DQ6/DQ8 quality or exact greedy replay evidence plus matched throughput/TTFT;
5. record PCIe/AER/Xid and GPU/host identity for every repeat.

Without renewed re-confirmation, no safe local action can switch the live 8088 engine, stop unrelated work or claim a fully verified best fork/settings pair.
