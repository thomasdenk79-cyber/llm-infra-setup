# REQ-16 eval summary

Generated: 2026-12-11T22:04:29.529183+00:00

Method: one pre-fetched knowledge MCP ask + one headless OpenCode answer turn; 180 s per task; exact keywords plus qwen4 judge. This completed matrix is on p16. Windows and hp matrix runners are documented but were not executed in this subagent run.

| Host | Model | Tasks | Correct | Accuracy | Avg tools | Avg input tok | Avg output tok | Avg seconds | Timeouts | Hangs % | Leaks |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| p16 | github-copilot/claude-sonnet-5.5 | 5 | 0 | 0.0% | 1.00 | 0 | 0 | 180.01 | 5 | 100.0% | 0 |
| p16 | github-copilot/mai-code-2-flash | 25 | 7 | 28.0% | 1.00 | 2606 | 69 | 3.75 | 0 | 0.0% | 0 |
| p16 | litellm-gateway/qwen4 | 25 | 14 | 56.0% | 2.84 | 3632 | 263 | 48.35 | 0 | 0.0% | 0 |
| p16 | litellm-p16/qwen4 | 25 | 13 | 52.0% | 3.76 | 3953 | 260 | 49.11 | 0 | 0.0% | 0 |
| p16 | siemens/deepseek-v4.1-flash | 25 | 9 | 36.0% | 1.28 | 4179 | 167 | 68.79 | 4 | 16.0% | 1 |
| p16 | siemens/gpt-oss-120b | 25 | 9 | 36.0% | 7.12 | 3903 | 146 | 27.87 | 1 | 4.0% | 0 |
| p16 | siemens/kimi-k3.1-pro | 25 | 0 | 0.0% | 1.00 | 0 | 0 | 1.62 | 0 | 0.0% | 0 |
| p16 | siemens/qwen-3.8-27b | 25 | 9 | 36.0% | 2.12 | 7438 | 287 | 33.58 | 0 | 0.0% | 0 |
