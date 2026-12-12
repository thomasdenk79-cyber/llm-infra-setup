# ADR draft: EDI multi-tenant knowledge access and memory write flow

Status: proposed (architect Opus 5.5, 2026-12-11). Implements REQ-18, REQ-19. Target repo: `llm-infra-setup` (docs/adr).

## Context
- One knowledge MCP behind LiteLLM serves agents and browser users (opencode serve).
- LiteLLM already authenticates every call by API key, so it knows the caller.
- Knowledge sources: edi-ai-coding + wiki OKF (target: one multi-tenant OKF repo), luni lab repos.
- Need 5 EDI roles with graded visibility, and agent memory writes without letting low tiers change rules.

## Decision 1: classification on content, not on repo
Every OKF concept carries `access:` in frontmatter (default `internal`), ordered:

| Level | Meaning | Example |
|---|---|---|
| `public` | customer-safe | service status, incident summaries, how to contact |
| `internal` | NDA staff | architecture, runbooks without hosts/creds |
| `restricted` | test access, prod read | hostnames, schemas, test procedures, code read |
| `confidential` | ops/dev only | prod write procedures, network paths, code write workflows |
| `secret` | never indexed | credentials -> stay outside Git (secret store) |

Lint rule: missing `access` fails; regex/gitleaks hit in a non-`secret` concept fails.

## Decision 2: roles map to a max level plus capabilities

| Role (LiteLLM team) | Max access | Knowledge write | Tools |
|---|---|---|---|
| `edi-kunde` | public | proposal only (feedback) | search only |
| `edi-1st-level` | internal | proposal | search |
| `edi-2nd-level` | restricted | proposal | search, code read, test-system tools, prod read-only |
| `edi-3rd-dev` | confidential (dev tags) | direct to `memory`, proposal for `verified` | + code write |
| `edi-3rd-ops` | confidential | direct incl. `verified` | all (rw) |

## Decision 3: enforcement chain (single point = LiteLLM)
1. Browser: Entra ID login (later; OpenShift OAuth proxy / oauth2-proxy) -> group claim -> server-side role API key (one virtual key per role, stored as OpenShift secret) -> LiteLLM.
2. Agents/power users: personal LiteLLM virtual key, assigned to a team = role.
3. LiteLLM passes `team`/`role` to the MCP via server-set header (`x-luni-role`, `x-luni-user`); clients cannot set it (LiteLLM strips client-provided values).
4. MCP filters at SQL level: `access_rank <= role_max` and tenant set; never trusts tool arguments for scope. No role header -> `public` only.
5. The role key and MCP/SQL filters are the security boundary. OpenCode tool denies, including Code Mode catalog restrictions, are defense in depth and client UX controls only; bypassing a client tool control cannot grant access to a role-disallowed document.
6. Browser role keys remain server-side behind the identity proxy; they are never exposed to browser JavaScript or user-set headers.
7. Audit: every MCP call logs user, role, query hash, returned concept ids.

## Decision 4: memory writes = Git-backed proposal flow (store_memory stays)
- `store_memory` always writes a Markdown note to Git (`bundles/proposals/<role>/<date>-<slug>.md`, `status: proposed`) and to the DB as `trust: unreviewed`, visible only to the author's role and above.
- 3rd-level roles may write directly to `memory` (still `draft`); promotion to `verified` requires a reviewer (human or designated review agent + human ack) via merge request.
- Notes from lower tiers can never modify existing concepts; they can only propose. Rules (`verified`, AGENTS, skills) are write-protected for all MCP calls; changes only via Git MR.
- Commit+push per write (small commits on `main` for memory/proposals; MR for `verified`) - matches GitLab-flow practice for docs-as-code: trunk for drafts, review gate for canonical knowledge.

## Consequences
- One repo per domain stays possible; tenancy is data-driven via `access` + tags.
- Initial migration: default `internal`; bulk-classify wiki pages by namespace, then review high-risk pages (hostnames, passwords) to `restricted`/`confidential`.
- Test matrix: each role key x sample queries must return only allowed concept ids (automated, run in CI and on p16/hp/Windows).
