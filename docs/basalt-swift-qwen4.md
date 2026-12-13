# Swift Qwen4 PLE and Basalt evidence

## Requirements register

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| REQ-SWIFT-P16-DIRECT | P16 Ada uses Swift NVFP4, INT8 KV, direct PLE, resident 12 GiB, port 30031 | PASS | Live Swift model, exact `SWIFT_OK`, 255.1 ms TTFT, 37.1 tok/s decode |
| REQ-SWIFT-P16-RAM | P16 Ada tests Swift NVFP4, INT8 KV and RAM PLE | NEGATIVE ARM | RAM loaded, exact 120 s smoke timed out; direct arm was reverified afterward |
| REQ-SWIFT-HP-DIRECT | HP uses Swift NVFP4, INT8 KV, direct PLE, mmap experts, spec 0 | PASS | Final direct launch ready in 50 s; exact `SWIFT_OK` |
| REQ-SWIFT-HP-RAM | HP tests Swift NVFP4, INT8 KV and RAM PLE | PASS | RAM launch ready in 40 s; exact `SWIFT_OK` |
| REQ-SWIFT-ROLLBACK | Preserve P16 Q5 K_M and HP Piggy12 rollback | PASS | P16 script restores K8V4 Q5; HP backup is `qwen4-basalt-hp.piggy12-pre-swift-20261213` |
| REQ-NO-TOUCH | Never alter Speedy/SGLang or port 30000/8088, and do not start a GPU window | PASS | P16/HP and read-only audits only; no window or Speedy lifecycle action |

## P16 Ada

- Live drop-in: `BASALT_ADA_PLE_IO=direct`, `BASALT_ADA_KV=int8`, resident budget 12 GiB.
- Unit: `basalt-ada.service`, port `30031`, GPU0, Swift checkpoint.
- Direct smoke: exact response `SWIFT_OK`, prompt 34 tokens, completion 4 tokens, TTFT 255.1 ms, decode 37.1 tok/s.
- RAM smoke: Swift loaded with 30.3 GiB placement data, but exact HTTP smoke did not return within 120 s. The final live state is direct PLE.
- P16 scripts: `scripts/run-p16-basalt-ada.sh`, `scripts/switch-p16-basalt-ada-swift.sh`.

## HP Basalt

- Basalt runtime: 0.7.3 at `/srv/community-repos/basalt-upstream-20261211/bin/basalt`.
- Swift checkpoint SHA-256: `e8b3afdd3494e4b6230fe15e627bda6fdac972787de7110701f55f3fce307052`.
- Conservative common launch: expert cache 6960, VRAM reserve 1024 MiB, RAM reserve 6144 MiB, mmap experts, spec 0, max-running 1.
- Direct final: ready in 50 s, exact `SWIFT_OK` smoke pass.
- RAM: ready in 40 s, exact `SWIFT_OK` smoke pass.
- Rollback container: `qwen4-basalt-hp.piggy12-pre-swift-20261213`.
- Launcher: `scripts/switch-hp-basalt-swift.sh`; HP cache copy: `/srv/llm-cache/qwen4-basalt/start-hp-swift.sh`.

## RTX PRO 6000 and DQ packs

- DQ8: 132367747589 bytes, SHA-256 `c96e8f301df7156d0ee7cf6158dd210bbeec4ef8a80418a427826955d0e3fe69`.
- DQ6_K: 131681979197 bytes, SHA-256 `177f9b70c63ecd7efd17fc705ad85a8c8253d59e4f04dd10a001b556d15fad33`.
- No `.part`, `.incomplete`, or `.tmp` DQ downloads remain.
- Live main build observed earlier on port 8088: `88036636f79b`, CMake architecture SM120, DQ8, direct PLE, K8V5 KV, MTP/spec 8, max-running 8. Port 8088 was not changed or restarted.
- CTest: main build `88036636f79b` has 315 registered tests. A final 36-test targeted CPU/subsystem subset passed 36/36. A broader CPU-labelled run passed 139/141; repeated GPU-sensitive findings were `pdl_order` and `gpu_select_test` (plus `prompt_split_state_test` in the first subset).
- Historical owner approval exists for the port 8088 Basalt window. After the post-Xid-79 GPU recovery, renewed explicit owner re-confirmation is required before any post-recovery DQ8/DQ6 or fork/flag lifecycle or benchmark action.

## Stop gate

No safe local next action can start or stop GPU workloads. Continue only after renewed explicit owner re-confirmation of the post-recovery RTX PRO 6000 GPU window, then preserve engine identity and run matched DQ8/DQ6 measurements with the existing benchmark driver.
