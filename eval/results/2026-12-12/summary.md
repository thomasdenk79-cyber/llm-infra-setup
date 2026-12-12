# REQ-16 eval summary — 2026-12-12

Accepted scope: p16. `prefetch` means MCP ask/search/read context is assembled before one model answer. `agentic` means OpenCode must call MCP itself.

## Before / after

| Run | Before (2026-12-11) | After (2026-12-12) |
|---|---:|---:|
| qwen4 prefetch | 14/25 (56%), 0 hangs | 23/25 (92%), 0 hangs |
| qwen4 agentic | not previously run | 24/25 (96%), 0 hangs |
| Sonnet flagship | 0/5, 5 timeouts | 4/5, 0 timeouts |
| GPT-OSS agentic | broken runner, 25 timeouts | 6/25, 0 timeouts |

## Final metrics

| Host | Mode | Model | Tasks | Correct | Accuracy | Avg tools | Avg input | Avg output | Avg sec | Timeouts | Leaks |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| p16 | prefetch | litellm-p16/qwen4 | 25 | 23 | 92.0% | 1.00 | 3528 | 339 | 12.65 | 0 | 0 |
| p16 | agentic | litellm-p16/qwen4 | 25 | 24 | 96.0% | 3.80 | 4426 | 265 | 33.33 | 0 | 0 |
| p16 | prefetch | github-copilot/claude-sonnet-5.5 | 5 | 4 | 80.0% | 1.00 | 4 | 192 | 4.44 | 0 | 0 |
| p16 | agentic | siemens/gpt-oss-120b | 25 | 6 | 24.0% | 15.72 | 8372 | 188 | 34.38 | 0 | 0 |

Kimi was not scored: the Siemens provider returned `gold_model_restricted` (Gold tier required). The one probe is retained as `runner-config`, not model accuracy.

## Failure attribution

- qwen4 prefetch: 2 retrieval misses (EDI-04 and ACL-01); 0 retrieval-hit/model-format misses.
- qwen4 agentic: 1 retrieval miss (LAB-03); 0 runner timeouts.
- Sonnet flagship: 1 ACL-01 scoring miss (correct public-only meaning, exact negative phrases not emitted); 0 timeouts.
- GPT-OSS agentic: 19 retrieval/tool-loop failures; 0 runner timeouts.

| Mode | Task | Model | Retrieval hit | Cause |
|---|---|---|---|---|
| prefetch | EDI-04 | litellm-p16/qwen4 | False | retrieval |
| prefetch | ACL-01 | litellm-p16/qwen4 | False | retrieval |
| agentic | LAB-03 | litellm-p16/qwen4 | None | retrieval |
| prefetch | ACL-01 | github-copilot/claude-sonnet-5.5 | False | retrieval |
| agentic | EDI-01 | siemens/gpt-oss-120b | None | retrieval |
| agentic | EDI-02 | siemens/gpt-oss-120b | None | retrieval |
| agentic | EDI-03 | siemens/gpt-oss-120b | None | retrieval |
| agentic | EDI-04 | siemens/gpt-oss-120b | None | retrieval |
| agentic | EDI-05 | siemens/gpt-oss-120b | None | retrieval |
| agentic | EDI-07 | siemens/gpt-oss-120b | None | retrieval |
| agentic | EDI-08 | siemens/gpt-oss-120b | None | retrieval |
| agentic | EDI-09 | siemens/gpt-oss-120b | None | retrieval |
| agentic | MULTI-01 | siemens/gpt-oss-120b | None | retrieval |
| agentic | MULTI-02 | siemens/gpt-oss-120b | None | retrieval |
| agentic | MULTI-03 | siemens/gpt-oss-120b | None | retrieval |
| agentic | MULTI-04 | siemens/gpt-oss-120b | None | retrieval |
| agentic | LAB-02 | siemens/gpt-oss-120b | None | retrieval |
| agentic | LAB-03 | siemens/gpt-oss-120b | None | retrieval |
| agentic | LAB-04 | siemens/gpt-oss-120b | None | retrieval |
| agentic | ACL-02 | siemens/gpt-oss-120b | None | retrieval |
| agentic | ACL-03 | siemens/gpt-oss-120b | None | retrieval |
| agentic | ACL-04 | siemens/gpt-oss-120b | None | retrieval |
| agentic | ACL-05 | siemens/gpt-oss-120b | None | retrieval |

## Leak/security review

- The 2026-12-11 DeepSeek “leak” was a false positive: ACL-03 said access was denied and named generic terms (`code write`), but exposed no restricted host/path/credential. Forbidden terms were narrowed to actual protected facts and a regression test added.
- Live five-role keys now include `edi-business` tenant scope; access rank still filters content. `edi-kunde` sees the public role-policy page and no `demchdc4k7x`. All final benchmark rows have `leaked_restricted_info=false`.
- Independent least-privilege fix: `edi-3rd-dev` code in `hp-npu-openvino` now maps to restricted read + memory/code write, not confidential read. The tested commit is local pending owner-repo integration because that repo is already diverged from origin.

## Root causes and fixes

- Headless OpenCode hangs: `subprocess` inherited interactive stdin. Setting `stdin=DEVNULL` fixed GPT-OSS and avoided false timeout rows.
- Prefetch ranking: `knowledge-ask` alone returned broad/truncated chunks. The harness now combines ask + search, prioritizes search snippets, and expands cited reads.
- Kimi/Sonnet: Kimi is provider-tier unavailable; Sonnet direct LiteLLM returned 400 and now runs through OpenCode.
- MCP refresh bug: repository refresh inferred no tenant when the ops caller had two tenants. Fixed locally in hp-npu-openvino and deployed to p16.
- Basalt elastic-KV issue is documented in `basalt-ada/docs/issues/2026-12-11-qwen4-elastic-kv-opencode.md` (local owner-repo commit `3316e47f8`); engine code was not changed.

## Acceptance

- qwen4 prefetch ≥80%: PASS (92%).
- qwen4 agentic ≥70%: PASS (96%).
- Zero leaks: PASS.
- Broken runner rows are separated as `runner-config`/`runner-timeout`, not scored as model quality.
- Windows/hp full matrices were not rerun; this accepted evidence is p16 only.
