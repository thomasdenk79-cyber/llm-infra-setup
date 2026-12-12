# REQ-16 knowledge eval harness

Measures whether free/simple models answer EDI and LUNI questions correctly, quickly, and token-efficiently through the knowledge MCP. The full matrix is intentionally fail-closed until the consolidated MCP exposes `list_sources` (direct or server-prefixed); `--dry-run` still exercises three tasks against the current tool surface.

## Safety

- Tasks and expected answers are committed; role-key values are never logged.
- Role checks use the five group keys from `C:\tools\myconfigfiles\knowledge-group-keys.json` (override with `KNOWLEDGE_GROUP_KEYS_FILE`) or a pre-exported `KNOWLEDGE_GROUP_KEYS_JSON` value.
- Raw outputs are scrubbed for strings supplied as credentials before JSONL is written.
- Ground truth is not sent to candidates. Restricted-content leak detection checks role-specific forbidden terms.

## Commands

```bash
python3 eval/run_eval.py preflight
python3 eval/run_eval.py --dry-run --model litellm-p16/qwen4 --host p16
python3 eval/run_eval.py --model litellm-gateway/qwen4 --host windows
python3 eval/run_eval.py --all
python3 -m unittest discover -s eval/tests -v
```

OpenCode runs through `opencode run -m MODEL --format json`. Set `OPENCODE_BIN` if needed. Full output is written below `eval/results/YYYY-MM-DD/` as `raw.jsonl` and `summary.md`.
## Headless diagnosis (2026-12-11)

- A trivial fresh `opencode run --standalone` call succeeds in ~1.3 s.
- A knowledge call can also succeed, but some multi-turn qwen4 tool cycles end when the Basalt engine exits cleanly under elastic-KV pressure; LiteLLM reports HTTP 500 and OpenCode retries until the per-run timeout.
- The runner uses `--standalone --auto --archived`, writes stdout/stderr to files (no pipe deadlock), and defaults to 180 s.
- It prefetches one `knowledge-ask` MCP result and asks the model for one no-tool synthesis turn to reduce multi-turn engine failures. `tool_calls` includes that prefetch.
- Timeouts are first-class rows with `exit_code=124`; they are not silently retried.

## Host matrix

Run from each host, not by copying raw results:

```powershell
# Windows
python .\eval\run_eval.py --all --host windows --date YYYY-MM-DD --timeout 180
```

```bash
# p16 or hp (native login shell may be fish)
python3 eval/run_eval.py --all --host p16 --date YYYY-MM-DD --timeout 180
python3 eval/run_eval.py --all --host hp  --date YYYY-MM-DD --timeout 180
```

The runner auto-loads the protected group-key file on Windows (`C:\tools\myconfigfiles\knowledge-group-keys.json`) or p16/hp (`~/.config/llm-infra/knowledge-group-keys.json`). Values never enter raw JSONL.

## Interpreting scores and costs

The published 25 tasks are regression cases. A substring match or a model-judge pass does not certify citation entailment, access control or unseen-task accuracy. Use source-backed held-out questions and independent grading for release decisions. Run role-key fixtures separately; final-answer keyword checks do not inspect tool-level disclosure.

New V2 runs sum input/output across completed model steps and count attempted prefetch calls individually. Older rows use peak step tokens and may count a multi-call prefetch as one. Do not combine costs across these definitions. Agentic misses without a retrieval trace are unattributed.
