# EDI knowledge synchronization to p16

## Purpose

p16 cannot reach `code.siemens.com` without the Siemens VPN. Windows is therefore the synchronization authority: it reads committed Git `HEAD` snapshots and transfers them over SSH to p16.

## Components

- `workstation-setup/scripts/sync-edi-knowledge.ps1`: creates `git archive` snapshots for `edi-ai-coding`, `edi-wiki-okf`, and `edi-modernization-inventory-2026`; sends only archives over SCP/SSH; never includes the local worktree.
- Windows Scheduled Task `LUNI-Sync-EDI-Knowledge`: runs at logon and daily at 06:15, with a 30-minute execution limit and `StartWhenAvailable`.
- `llm-infra-setup/scripts/78-refresh-edi-knowledge.sh`: validates p16 snapshot repositories and runs incremental prune/reindex.
- `hp-npu-openvino/config/repositories-p16.yaml`: indexes the snapshots as tenant `edi-business`.

Example manual run on Windows:

```powershell
powershell -NoProfile -File C:\tools\myconfigfiles\scripts\sync-edi-knowledge.ps1
```

## Trust and access

The indexer reads only tracked files. Frontmatter `access:` maps to public/internal/restricted/confidential/secret; missing access defaults to internal. The owner and ops key receive both `luni-private` and `edi-business`; other role scopes remain server-derived from LiteLLM metadata.

Snapshots are synthetic local p16 repositories because the source clone may be shallow or partial. Their commit message records the source Windows `HEAD`; the source Git remote remains authoritative. A source repository with no commit is skipped only when marked optional (`edi-wiki-okf` until its first commit exists).

## Performance

Interactive search uses PostgreSQL full-text search first and does not wait for query embedding or reranking. Bulk embeddings are bounded and failures retain FTS-only rows, so repository completion is not held by an unavailable embedding lane. The hourly reindex unit has a job timeout and batches 32 chunks.

Client measurements use a fresh MCP HTTP call through LiteLLM `/mcp`, including TLS/auth/tool dispatch. The accepted endpoints are `http://p16.local:4000/mcp` and `https://edi-gateway.westeurope.cloudapp.azure.com/mcp`; `https://p16.local:4001/mcp` is not a LiteLLM MCP endpoint.
