# REQ-16 eval summary

Generated: 2026-12-12T07:00:19.072651+00:00

| Host | Model | Tasks | Correct | Accuracy | Avg tools | Avg input tok | Avg output tok | Avg seconds | Timeouts | Hangs % | Leaks |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| p16 | github-copilot/claude-sonnet-5.5 | 5 | 5 | 100.0% | 2.40 | 9 | 658 | 9.62 | 0 | 0.0% | 0 |
| p16 | litellm-gateway/qwen4 | 15 | 15 | 100.0% | 4.13 | 10379 | 736 | 20.18 | 0 | 0.0% | 0 |

## Failure attribution

- Retrieval misses: 0
- Retrieval hit / model wrong: 0

| Task | Model | Cause |
|---|---|---|
