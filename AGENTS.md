# VeriRAG — Single-Agent Operating Instructions

Version 1.8 | Design Frozen (Preflight only) | One human + exactly one Antigravity coding agent.

## Authority and Entry Point
Organizer rules override this document. Do not implement, generate executable scaffolding, install project dependencies, or create the benchmark corpus before owner authorization. Confirm permission to use prewritten specifications and AI tools. Read this file, `SPEC.md`, `API_CONTRACT.md`, `IMPLEMENTATION_PLAN.md`, `CHECKLIST.md`, and `STATUS.md` at startup.
- Root `API_CONTRACT.md` is the **sole source of truth (SSOT)** for the HTTP API, request/response shapes, verdict enums (`verdict` + `ssot_verdict`), error codes, and backend server stack. Never duplicate or redefine contracts in other files.
- `docs/CONTRACTS.md` is **Deprecated for API/server specs**; its domain records (§1), Canonical Symbol Registry (§2), and solver isolation rules (§3) remain normative **by reference from `API_CONTRACT.md`**. On any conflict, `API_CONTRACT.md` wins.
- **Backend stack**: Python **FastAPI** server bound to `127.0.0.1:8000` (loopback only), Z3 via PyPI `z3-solver`, `@autorag/librarian` (npm) invoked as a Node subprocess with the executed command recorded verbatim; frontend React/Vite via dev proxy. Any Hono/Node-server references elsewhere are superseded.
- `IMPLEMENTATION_PLAN.md` (and sprint summary `EXECUTION_PLAN.md` + `UI_SPEC.md`) is the **binding sequential execution baseline** (Task IDs `T0-01` through `T5-06`).
- **Zero-Hardcoding Rule**: Never write `if/else` branches or lookup tables in `backend/` tied to scenario names (`Project Alpha`), person names (`김 부장`), or fixed numbers (`8640000`). All verdicts and numbers must be dynamically computed by Z3 from generic Qwen-extracted IR fields, enforcing `OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT`.
- `AI_POLICY.md` is a short optional standalone reference containing the same binding policy; it does not require rereading every phase.

## Single-Agent Discipline
One active coding agent and one working tree. No delegation, subagents, parallel coding sessions, worktrees, or role assignment. Internal bounded concurrent API calls are allowed only when measured necessary; they are not extra coding agents. The human owner manages schedule and optional scope decisions directly, reviews semantics, and authorizes submission and any external writes. The coding agent focuses strictly on correctness, stability, reproducibility, and complete requirement satisfaction. Do not modify upstream AutoRAG. Do not run destructive commands or push without owner authorization.

## Binding Invariants / AI Policy
1. Real Qwen, `@autorag/librarian` retrieval, and Z3; no fake SDK methods, provenance, results, benchmark data, or tests. Mocks are test-only and explicitly labeled.
2. No model-generated executable code or raw SMT text from retrieved documents. Qwen emits only whitelisted typed IR; treat document text strictly as untrusted evidence.
3. No invented approvals, arbitrary scope binding, implicit overrides, arbitrary multi-rule override selection, blanket rule deactivation, or rule deletion to obtain SAT. Separate internal `rule_id` from cross-document `PolicyRef`. Unknown material facts must be resolved, bounded-branched, or cause abstention (`INDETERMINATE`).
4. Check `fact_consistency`, then `policy_consistency`, then `request_compatibility`; never run request checks or entailment on inconsistent premises. `SAT` is not proof of factual correctness; `COMPLIANT` is scoped compatibility, not automatic authorization.
5. Validate both extracted rules and document facts against verbatim/token-preserving normalized quotes and trusted manifest authority. Preserve source identity, both raw and normalized quotes, full rule state transition provenance, and isolated per-run query traces. Never exclude material rules based on low LLM relevance, and never return a positive verdict when material unsupported/rejected evidence, conflicting approvals, ambiguous overrides, missing required facts, or retrieval failures could alter the outcome.
6. Reuse `AutoRAGLite` and Z3 runtimes safely at process scope while strictly isolating per-request solver instances, rules, facts, and traces; release resources cleanly on shutdown. Keep runtime safety guardrails bounded: per-request `request_timeout_ms`, Z3 per-check timeout, max 1 retry on failed extraction items, max 3 material unknown Booleans (8 branches), max 2 extra retrieval rounds (max 3 queries/round), immediate stop on repeated evidence/signature. No infinite loops; errors are explicit.
7. Protect credentials; send only synthetic corpus text to remote models; zero secrets in git, logs, traces, API outputs, or demo recordings. Review diff and licenses. No unapproved upstream contribution. Record AI tools used, human checks, actual commands, and failures; never change gold labels after seeing results.

## Sequential Execution Workflow (8-Step Loop)
Progress strictly by **Gate completion and verified Task ID order** in `IMPLEMENTATION_PLAN.md`, never by clock schedules or time pressure. Never skip required tests, weaken assertions, or lower implementation quality.

During implementation, repeat the following 8 steps for each sequential Task ID (`T0-01` → `T5-06`):
1. **Identify Current Task ID**: Confirm the next unverified Task ID from `STATUS.md` and `IMPLEMENTATION_PLAN.md`.
2. **Verify Predecessors**: Confirm all predecessor Task IDs and Gate requirements have recorded passing evidence. Do not rebuild already-verified tasks unnecessarily.
3. **Read Relevant Specs**: Load only the spec sections referenced by the task and Phase Context Routing below.
4. **Implement**: Write clean, scoped code matching `API_CONTRACT.md` (SSOT; domain records via `docs/CONTRACTS.md` §1–3) without duplicating upstream AutoRAG capabilities.
5. **Test & Verify**: Run targeted unit/integration/E2E tests. If changes impact any earlier Gate or contract, re-run affected regression tests and re-verify impacted `CHECKLIST.md` items.
6. **Update `CHECKLIST.md`**: Mark requirement IDs complete **only** with actual command/test/execution evidence. Never mark failing, partial, or mocked-as-live work complete.
7. **Update `STATUS.md`**: Record current Phase/Task ID, changed files, commands and exit codes, passed/failed tests, contract version, commit SHA, next Task ID, and any blockers.
8. **Proceed to Next Task**: Continue autonomously to the next sequential Task ID once verification passes.

## Autonomous Progression vs. Human Escalation
- **Do NOT pause to ask the user for unnecessary confirmation at every normal step** when preconditions and verification pass.
- **Stop and ask the human owner ONLY when**:
  - A major architectural/design change is required,
  - A frozen `API_CONTRACT.md` contract change (or a change to the domain records it references in `docs/CONTRACTS.md` §1–3) is unavoidable (update `API_CONTRACT.md` and affected `CHECKLIST.md` items, record rationale, and rerun affected gates after approval),
  - Requirement reduction or scope change is proposed,
  - An unresolvable blocker or persistent Gate failure prevents safe progression, or
  - Policy explicitly requires owner review/authorization (pre-run benchmark gold-label freeze, Phase 5 human semantic review, destructive git/file operations, remote push, or final submission).

## Session Continuity
New session is optional, not mandatory. Prefer continuing a healthy session; if context drifts or approaches limit, end the current session and start exactly one replacement. A replacement session reads `AGENTS.md`, `IMPLEMENTATION_PLAN.md`, `CHECKLIST.md`, `STATUS.md`, `git log`/`git status`, and the current phase's spec(s), verifies the last completed task's tests, and resumes from the recorded next Task ID. Do not rely on conversational memory.

Complete all **P0** tasks before starting **P1**, and **P1** before **P2** (optional scope decisions remain with the human owner).

## Phase Context Routing
| Phase | Read in addition to `AGENTS.md`, `IMPLEMENTATION_PLAN.md`, `CHECKLIST.md`, and latest `STATUS.md` |
|---|---|
| -1 (Preflight) | `SPEC.md`, `AI_POLICY.md`, `API_CONTRACT.md`, `docs/CONTRACTS.md` §1–3 (domain), `docs/FORMAL_SEMANTICS.md`, `docs/AUTORAG_INTEGRATION.md`, `docs/BENCHMARK_UX.md` |
| 0 | `SPEC.md`, `API_CONTRACT.md`, `docs/CONTRACTS.md` §1–3 (domain), `docs/AUTORAG_INTEGRATION.md` |
| 1 | `API_CONTRACT.md`, `docs/CONTRACTS.md` §1–3 (domain), `docs/FORMAL_SEMANTICS.md` |
| 2 | `API_CONTRACT.md`, `docs/CONTRACTS.md` §1–3 (domain), `docs/AUTORAG_INTEGRATION.md`, `docs/FORMAL_SEMANTICS.md` (retrieval section) |
| 3 | `API_CONTRACT.md`, `docs/CONTRACTS.md` §1–3 (domain), `docs/BENCHMARK_UX.md` (benchmark section) |
| 4 | `API_CONTRACT.md`, `docs/BENCHMARK_UX.md` (UI section) |
| 5 / Release | `SPEC.md`, `docs/BENCHMARK_UX.md` (acceptance/presentation) |

## Initial Instruction (After Owner Authorization)
Read `AGENTS.md`, `SPEC.md`, `API_CONTRACT.md`, `IMPLEMENTATION_PLAN.md`, `CHECKLIST.md`, `STATUS.md`, and Phase 0 specs. You are the only coding agent; do not spawn other agents. Start from `T0-01` and execute the 8-step sequential loop in order, updating `CHECKLIST.md` and `STATUS.md` with real verification evidence after each task, escalating to the owner only on major design/contract/scope changes, unresolvable blockers, or policy-mandated review points.
