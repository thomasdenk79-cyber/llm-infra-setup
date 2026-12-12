# ADR 0014: live incident knowledge (REQ-37, REQ-38)

Status: accepted  
Date: 2026-12-12

## Context

Operators need a live, access-controlled outage view without creating a second content store. The Knowledge MCP database is the authoritative live projection; `edi-ai-coding` Git history is the audit copy.

## Decision

- A Postgres `incidents` table is the live source of truth. `incident_upsert` is available only to `edi-3rd-ops` or an authenticated operator service key.
- The synchronous write transaction updates Postgres, FTS and the embedding. The endpoint returns only after the row is searchable; target lag is below 5 seconds. FTS remains available when the embedding service is temporarily unavailable.
- `GET /incidents?access=public` returns only public status/impact/timestamps/summary fields for Homepage and status consumers. Roles `edi-2nd-level` and above receive internal details through MCP/HTTP role-aware projections.
- `ask()` prepends active incidents only for outage-type questions and removes resolved incidents from the active projection.
- The MCP queues an OKF Markdown note at `incidents/live/<id>.md` with separate public and restricted sections. A timer moves queued files into the p16 mirror outbox. A Windows scheduled task pulls `edi-ai-coding`, copies notes, validates, commits and pushes because p16 cannot reach `code.siemens.com`.
- p16 mirror `post-receive` hooks call `/operator/refresh` for incremental indexing. The existing hourly timer remains the safety net.
- Prometheus exports `knowledge_incident_lag_seconds` and per-repository `knowledge_repo_index_lag_seconds`; alerts fire for >5 seconds and >2 hours respectively.
- A sample Nagios notification command is versioned but not deployed to production.

## Consequences

- Incident availability depends on the Knowledge MCP/Postgres path, not on Git push latency.
- Git remains an asynchronous audit trail; queue receipts make a failed Windows sync visible and replayable.
- Homepage must not be granted an operator role and must consume the public endpoint only.
- Restricted sections must never be copied into public-only endpoint projections.

## Verification

- Operator write, customer/public projection and 2nd-level detail projection complete within 5 seconds.
- Resolving an incident removes it from active `ask()` output immediately.
- Ten JSONL fixtures cover active and resolved states for evaluation.
- Run `scripts/check.sh`, infra `make validate`, and the incident unit tests before deployment.
