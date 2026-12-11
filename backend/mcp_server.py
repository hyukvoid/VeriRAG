"""VeriRAG Zero-API-Key Neuro-Symbolic Z3 MCP Server.

Exposes local rule retrieval (pure-Python BM25 + PDF/MD/TXT ingestion) and deterministic
Z3 SMT verification (SAT/UNSAT, UNSAT Core, conditional branching, and minimal counterfactual
optimization) directly to any MCP client (Claude Desktop, Cursor, Antigravity, Windsurf, etc.)
with ZERO external LLM API keys required.
"""

from __future__ import annotations

import argparse
from datetime import date
from typing import Any, Optional

import z3
from pydantic import ValidationError

try:
    from mcp.server import MCPServer as _MCPHost
except ImportError:  # pragma: no cover - mcp 1.x compatibility
    from mcp.server.fastmcp import FastMCP as _MCPHost  # type: ignore[no-redef]

from backend.manifest import (
    delete_policy_by_id,
    get_manifest_by_id,
    ingest_local_file,
    load_manifest,
    load_policy_text,
    verify_quote,
)
from backend.models import (
    ASTAuthority,
    ASTFact,
    ASTRule,
    ASTVariable,
    UnifiedConstraintAST,
)
from backend.policy_audit import (
    audit_loopholes as _audit_loopholes_core,
    audit_policy_loopholes,
    lint_policy_pack,
    lint_rules,
)
from backend.policy_pack import (
    PolicyInvariant,
    evaluate_policy_pack,
    list_policy_packs as _list_policy_packs_core,
    load_policy_pack,
)
from backend.retriever import LocalBM25Retriever
from backend.z3_engine import ASTCompileError, get_z3_version, run_z3_ast_verification


MCP_INSTRUCTIONS = """VeriRAG is a deterministic Z3 SMT Policy Guardrail, Constraint Optimizer & Contradiction Linter (zero external API keys, ~20ms proofs).

HOW TO USE VERIRAG EFFECTIVELY:
1. IMMUTABLE GUARDRAILS (Security-Critical Actions):
   - Call `list_policy_packs` and `enforce_policy(policy_id, action_params, context_params)` BEFORE executing sensitive tool calls (refunds, prod deploys, transfers). Rules live immutably on disk — you only pass runtime parameters.
2. AD-HOC CONSTRAINT SOLVING & COUNTERFACTUAL OPTIMIZATION (`verify_constraints`):
   - Never do mental math on multi-condition thresholds, dates, tax/rate brackets, split sums, or exceptions!
   - Write natural infix expression strings directly in `expr` and `when` (no nested JSON AST required!):
     - Examples: `"monthly_rent + (deposit * 0.06 / 12) <= 700000"`, `"19 <= age <= 34 and region in ('US', 'EU')"`, `"implies(is_audit, retention_days >= 180)"`, `"ite(is_annual, cost * 0.8, cost) <= budget"`, `"sum(a, b) <= 50000"`.
   - Unify currency to integer units (KRW 원 or cents) and dates to `YYYYMMDD` integers when comparing in formulas.
   - Mark user-adjustable choices `mutable: true` and immutable truths `mutable: false`.
   - Set `role: "primary_limit"` on at most one `Int` target quantity to get exact feasible `[min, max]`, and `role: "unknown_condition"` on unconfirmed `Bool` prerequisites (`value: null`) to get `{false, true}` branch analysis.
3. POLICY LINTING & ADVERSARIAL LOOPHOLE AUDITING:
   - Call `lint_policy` to formally detect contradictory rules (`UNSAT Core`), dead/unreachable rules, and redundant rules.
   - Call `audit_loopholes` to mathematically prove an invariant holds across ALL inputs (`PROVEN_SAFE`) or synthesize an exact exploit `counterexample` (`LOOPHOLE_FOUND`).
4. OPTIONAL LOCAL DOCUMENT STORE:
   - Use `list_rule_documents`, `search_rules`, `read_rule_document`, `add_rule_document` if checking local PDF/MD/TXT documents."""


mcp = _MCPHost(
    "verirag",
    instructions=MCP_INSTRUCTIONS,
    version="2.1.0",
)

_retriever = LocalBM25Retriever()


def _tier_to_authority(tier: str, approves_exceptions: bool) -> ASTAuthority:
    if tier == "FORMAL_WAIVER" and approves_exceptions:
        return "FORMAL_WAIVER"
    if tier == "INFORMAL_EMAIL_CHAT":
        return "INFORMAL"
    return "OFFICIAL"


@mcp.tool()
def list_rule_documents() -> dict[str, Any]:
    """List all rule/policy/contract documents currently registered in the local VeriRAG store."""
    entries = load_manifest()
    return {
        "count": len(entries),
        "z3_version": get_z3_version(),
        "documents": [
            {
                "doc_id": e.id,
                "filename": e.filename,
                "title": e.title,
                "category": e.category,
                "authority_tier": e.authority_tier,
                "approves_exceptions": e.approves_exceptions,
                "effective_from": e.effective_from,
                "effective_to": e.effective_to,
            }
            for e in entries
        ],
    }


@mcp.tool()
def search_rules(query: str, top_k: int = 5) -> dict[str, Any]:
    """Search local rule/policy/contract documents using multilingual BM25 (word + n-gram)."""
    k = max(1, min(int(top_k), 20))
    hits = _retriever.search_sync(query, top_k=k)
    manifest_by_id = get_manifest_by_id()
    results = []
    for h in hits:
        entry = manifest_by_id.get(h.doc_id)
        results.append(
            {
                "doc_id": h.doc_id,
                "title": entry.title if entry else h.doc_id,
                "authority_tier": entry.authority_tier if entry else "OFFICIAL_POLICY",
                "section": h.section,
                "score": h.score,
                "excerpt": h.excerpt,
            }
        )
    return {"query": query, "count": len(results), "results": results}


@mcp.tool()
def read_rule_document(doc_id: str) -> dict[str, Any]:
    """Read the full verbatim text and trusted authority metadata of a registered document."""
    manifest_by_id = get_manifest_by_id()
    entry = manifest_by_id.get(doc_id)
    if entry is None:
        return {
            "ok": False,
            "error": f"Unknown doc_id '{doc_id}'. Call list_rule_documents() to see valid IDs.",
        }
    return {
        "ok": True,
        "doc_id": entry.id,
        "title": entry.title,
        "filename": entry.filename,
        "authority_tier": entry.authority_tier,
        "approves_exceptions": entry.approves_exceptions,
        "effective_from": entry.effective_from,
        "effective_to": entry.effective_to,
        "content": load_policy_text(entry.id),
    }


@mcp.tool()
def add_rule_document(file_path: str, authority_tier: str = "OFFICIAL_POLICY") -> dict[str, Any]:
    """Ingest a local .pdf, .md, or .txt document into VeriRAG and rebuild the search index.

    authority_tier must be one of:
    - OFFICIAL_POLICY (binding rules, notices, contracts, terms)
    - FORMAL_WAIVER (official written exception/addendum that can conditionally override specific clauses)
    - INFORMAL_EMAIL_CHAT (informal emails, chat logs, verbal claims — never overrides OFFICIAL_POLICY)
    """
    try:
        entry = ingest_local_file(file_path, authority_tier=authority_tier)
        diag = _retriever.build_index()
        return {
            "ok": True,
            "doc_id": entry.id,
            "filename": entry.filename,
            "title": entry.title,
            "authority_tier": entry.authority_tier,
            "indexed_documents": diag["indexed_documents"],
        }
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


@mcp.tool()
def remove_rule_document(doc_id: str) -> dict[str, Any]:
    """Remove a dynamically added (*-UPL-*) document from the VeriRAG store and rebuild index."""
    try:
        deleted = delete_policy_by_id(doc_id, allow_base_delete=False)
        diag = _retriever.build_index()
        return {
            "ok": deleted,
            "doc_id": doc_id,
            "deleted": deleted,
            "indexed_documents": diag["indexed_documents"],
        }
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


@mcp.tool()
def verify_constraints(
    variables: list[dict[str, Any]],
    rules: list[dict[str, Any]],
    facts: Optional[list[dict[str, Any]]] = None,
    as_of_date: Optional[str] = None,
    verify_quotes: bool = True,
) -> dict[str, Any]:
    """Deterministically verify rules, facts, and user conditions with Z3 SMT solver (~20ms).

    Enforces 3 built-in meta-rules:
    1. Authority Hierarchy: OFFICIAL > FORMAL_WAIVER (only when valid & `when` holds) > INFORMAL.
    2. Temporal Validity: auto-invalidates rules/waivers where `valid_until < as_of_date`.
    3. Counterfactual & Range Synthesis: returns exact UNSAT Core, feasible `[min, max]` range,
       unknown boolean branches, minimal mutable-variable counterfactuals, and verbatim SMT-LIB2.
    """
    eval_date = as_of_date or date.today().isoformat()
    try:
        ast_obj = UnifiedConstraintAST.model_validate(
            {
                "variables": variables,
                "facts": facts or [],
                "rules": rules,
            }
        )
    except ValidationError as exc:
        return {
            "ok": False,
            "error_code": "AST_SCHEMA_ERROR",
            "message": "Invalid Constraint AST schema. Fix the field types/operators and retry.",
            "details": exc.errors()[:5],
        }

    manifest_by_id = get_manifest_by_id()
    inline_sources: list[str] = []
    rejected_quotes: list[dict[str, str]] = []

    clean_facts: list[ASTFact] = []
    for f in ast_obj.facts:
        if f.source_doc != "user_request" and f.source_doc in manifest_by_id:
            entry = manifest_by_id[f.source_doc]
            auth = _tier_to_authority(entry.authority_tier, entry.approves_exceptions)
            if verify_quotes and f.raw_quote:
                ok_q, exact_q = verify_quote(f.raw_quote, load_policy_text(f.source_doc))
                if not ok_q:
                    rejected_quotes.append({"id": f.id, "doc_id": f.source_doc, "raw_quote": f.raw_quote})
                    continue
                f = f.model_copy(update={"raw_quote": exact_q})
            clean_facts.append(f.model_copy(update={"authority": auth}))
        else:
            if f.source_doc != "user_request" and f.source_doc not in inline_sources:
                inline_sources.append(f.source_doc)
            clean_facts.append(f)

    clean_rules: list[ASTRule] = []
    for r in ast_obj.rules:
        if r.doc_id in manifest_by_id:
            entry = manifest_by_id[r.doc_id]
            trusted_auth = _tier_to_authority(entry.authority_tier, entry.approves_exceptions)
            if verify_quotes and r.raw_quote:
                ok_q, exact_q = verify_quote(r.raw_quote, load_policy_text(r.doc_id))
                if not ok_q:
                    rejected_quotes.append({"id": r.id, "doc_id": r.doc_id, "raw_quote": r.raw_quote})
                    continue
                r = r.model_copy(update={"raw_quote": exact_q})
            eff_from = r.effective_from or entry.effective_from
            valid_until = r.valid_until or (entry.effective_to if trusted_auth == "FORMAL_WAIVER" else None)
            clean_rules.append(
                r.model_copy(
                    update={
                        "authority": trusted_auth,
                        "effective_from": eff_from,
                        "valid_until": valid_until,
                    }
                )
            )
        else:
            if r.doc_id not in inline_sources:
                inline_sources.append(r.doc_id)
            clean_rules.append(r)

    sanitized_ast = ast_obj.model_copy(update={"facts": clean_facts, "rules": clean_rules})

    try:
        out = run_z3_ast_verification(ast=sanitized_ast, as_of_date=eval_date)
    except (ASTCompileError, z3.Z3Exception) as exc:
        return {
            "ok": False,
            "error_code": "Z3_COMPILE_ERROR",
            "message": f"{type(exc).__name__}: {exc}. Fix variable declarations or operand types and call verify_constraints again.",
        }

    # Fail-closed verdict determination
    grounded_vars = [
        v for v in sanitized_ast.variables if v.provenance != "derived" and v.value is not None
    ]
    if not out.fact_consistent:
        verdict = "REJECTED"
        verdict_reason = "Contradictory input facts detected."
    elif out.request_status == "UNKNOWN" or not out.active_rule_ids:
        verdict = "INDETERMINATE"
        verdict_reason = "No active official rules or solver returned UNKNOWN."
    elif out.request_status == "UNSAT":
        verdict = "REJECTED"
        verdict_reason = f"Violates {len(out.analysis.unsat_core)} constraint(s) in Z3 UNSAT Core."
    elif (
        (out.primary_limit_var is not None and out.primary_limit_var.value is None)
        or (len(grounded_vars) == 0 and len(sanitized_ast.facts) == 0)
    ):
        verdict = "INDETERMINATE"
        verdict_reason = "Missing concrete input values (vacuous SAT prevented by fail-closed guard)."
    else:
        has_unverified_user_fact = any(
            v.provenance == "user_request" and v.value is not None for v in sanitized_ast.variables
        )
        verdict = "CONDITIONAL_APPROVAL" if has_unverified_user_fact else "APPROVED"
        verdict_reason = "All active constraints are mathematically satisfiable (SAT)."

    return {
        "ok": True,
        "as_of_date": eval_date,
        "verdict": verdict,
        "verdict_reason": verdict_reason,
        "z3_status": out.analysis.status,
        "feasible_range": (
            {
                "variable": out.primary_limit_var.name,
                "min": out.analysis.feasible_retention_range.min,
                "max": out.analysis.feasible_retention_range.max,
            }
            if (out.primary_limit_var and out.analysis.feasible_retention_range)
            else None
        ),
        "computed_primary_cost": out.witness_cost_krw,
        "unsat_core": [c.model_dump() for c in out.analysis.unsat_core],
        "informal_directives_blocked": [
            {"id": r.id, "doc_id": r.doc_id, "clause": r.clause, "summary": r.summary}
            for r in out.informal_directives_blocked
        ],
        "expired_waivers_ignored": [
            {"id": r.id, "doc_id": r.doc_id, "valid_until": r.valid_until}
            for r in out.expired_waivers
        ],
        "branches": [b.model_dump() for b in out.analysis.branches],
        "counterfactual": out.analysis.counterfactual.model_dump(),
        "rejected_quotes": rejected_quotes,
        "inline_unregistered_sources": inline_sources,
        "smt2": out.analysis.smt2,
    }


@mcp.tool()
def check_action_guardrail(
    action_name: str,
    action_params: dict[str, Any],
    rules: list[dict[str, Any]],
    context_params: Optional[dict[str, Any]] = None,
    facts: Optional[list[dict[str, Any]]] = None,
    as_of_date: Optional[str] = None,
) -> dict[str, Any]:
    """Deterministic Z3 Guardrail for AI Agent tool calls.

    Validates proposed `action_params` (mutable agent parameters) + `context_params` (immutable
    environment/order/account state) against `rules`. Returns `allow: true/false`, exact violated
    clauses, and a Z3-verified `safe_alternative` when blocked.
    """
    variables: list[dict[str, Any]] = []

    def _infer_type(val: Any) -> str:
        if isinstance(val, bool):
            return "Bool"
        if isinstance(val, int):
            return "Int"
        if isinstance(val, float):
            return "Real"
        return "String"

    primary_assigned = False
    for k, v in action_params.items():
        vtype = _infer_type(v)
        role = "none"
        if not primary_assigned and vtype == "Int":
            role = "primary_limit"
            primary_assigned = True
        variables.append(
            {
                "name": k,
                "type": vtype,
                "value": v,
                "mutable": True,
                "role": role,
                "provenance": "user_request",
            }
        )

    for k, v in (context_params or {}).items():
        if k in action_params:
            continue
        variables.append(
            {
                "name": k,
                "type": _infer_type(v) if v is not None else "Bool",
                "value": v,
                "mutable": False,
                "role": "unknown_condition" if v is None else "none",
                "provenance": "official_document",
            }
        )

    res = verify_constraints(
        variables=variables,
        rules=rules,
        facts=facts,
        as_of_date=as_of_date,
        verify_quotes=False,
    )
    if not res.get("ok"):
        return {
            "ok": False,
            "action": action_name,
            "allow": False,
            "error": res.get("message"),
            "details": res.get("details"),
        }

    allowed = res["z3_status"] == "SAT" and res["verdict"] in ("APPROVED", "CONDITIONAL_APPROVAL")
    return {
        "ok": True,
        "action": action_name,
        "allow": allowed,
        "z3_status": res["z3_status"],
        "violated_rules": res["unsat_core"],
        "informal_overrides_blocked": res["informal_directives_blocked"],
        "safe_alternative": res["counterfactual"] if not allowed else None,
        "feasible_range": res["feasible_range"],
        "smt2": res["smt2"],
    }


@mcp.tool()
def list_policy_packs() -> dict[str, Any]:
    """List all immutable human-authored YAML Policy Packs available for tamper-proof enforcement & auditing."""
    packs = _list_policy_packs_core()
    return {
        "count": len(packs),
        "z3_version": get_z3_version(),
        "policy_packs": [
            {
                "policy_id": p.policy_id,
                "version": p.version,
                "description": p.description,
                "variables": [v.name for v in p.variables],
                "rule_count": len(p.rules),
                "invariant_count": len(p.invariants),
                "source_path": p.source_path,
            }
            for p in packs
        ],
    }


@mcp.tool()
def enforce_policy(
    policy_id: str,
    action_params: dict[str, Any],
    context_params: Optional[dict[str, Any]] = None,
    as_of_date: Optional[str] = None,
) -> dict[str, Any]:
    """Enforce an immutable disk-resident YAML Policy Pack against proposed agent action parameters (~5-20ms).

    Unlike ad-hoc guardrails, the LLM cannot modify or omit policy rules. Returns deterministic
    `allow: true/false`, violated clauses, Z3-optimized `safe_alternative`, and verbatim `smt2`.
    """
    try:
        pack = load_policy_pack(policy_id)
        return evaluate_policy_pack(
            pack,
            action_params=action_params,
            context_params=context_params,
            as_of_date=as_of_date,
        )
    except Exception as exc:
        return {
            "ok": False,
            "policy_id": policy_id,
            "allow": False,
            "error": f"{type(exc).__name__}: {exc}",
        }


@mcp.tool()
def lint_policy(
    policy_id: Optional[str] = None,
    variables: Optional[list[dict[str, Any]]] = None,
    rules: Optional[list[dict[str, Any]]] = None,
    as_of_date: Optional[str] = None,
) -> dict[str, Any]:
    """Formally lint a YAML Policy Pack (by `policy_id`) or ad-hoc `variables` + `rules` using Z3.

    Detects:
    - Global policy contradictions (`UNSAT Core`: conflicting rules that make ANY valid input impossible)
    - Dead / unreachable rules (preconditions that can never be true)
    - Redundant rules (mathematically implied by other rules)
    """
    try:
        if policy_id:
            pack = load_policy_pack(policy_id)
            return lint_policy_pack(pack, as_of_date=as_of_date)
        if not variables or not rules:
            return {
                "ok": False,
                "error": "Provide either `policy_id` or both `variables` and `rules`.",
            }
        ast_obj = UnifiedConstraintAST.model_validate({"variables": variables, "facts": [], "rules": rules})
        return lint_rules(ast_obj.variables, ast_obj.rules, as_of_date=as_of_date)
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


@mcp.tool()
def audit_loopholes(
    policy_id: Optional[str] = None,
    invariant_expr: Optional[str] = None,
    variables: Optional[list[dict[str, Any]]] = None,
    rules: Optional[list[dict[str, Any]]] = None,
    as_of_date: Optional[str] = None,
) -> dict[str, Any]:
    """Adversarial Z3 Loophole Finder: proves whether ALL valid inputs obey safety invariants.

    Solves `All(rules) AND Not(invariant_expr)`:
    - `PROVEN_SAFE` (UNSAT): mathematically impossible to bypass the invariant under these rules.
    - `LOOPHOLE_FOUND` (SAT): returns an exact concrete `exploit_counterexample` that satisfies
      every rule while breaking the safety invariant.
    """
    try:
        if policy_id:
            pack = load_policy_pack(policy_id)
            extra = [{"id": "CLI_INVARIANT", "expr": invariant_expr}] if invariant_expr else None
            return audit_policy_loopholes(pack, extra_invariants=extra, as_of_date=as_of_date)
        if not variables or not rules or not invariant_expr:
            return {
                "ok": False,
                "error": "Provide either `policy_id` (with optional `invariant_expr`) or (`variables`, `rules`, `invariant_expr`).",
            }
        ast_obj = UnifiedConstraintAST.model_validate({"variables": variables, "facts": [], "rules": rules})
        inv = PolicyInvariant.model_validate({"id": "INV_1", "expr": invariant_expr})
        return _audit_loopholes_core(ast_obj.variables, ast_obj.rules, [inv], as_of_date=as_of_date)
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def main() -> None:
    parser = argparse.ArgumentParser(description="VeriRAG Neuro-Symbolic Z3 MCP Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse", "streamable-http"],
        default="stdio",
        help="MCP transport protocol (default: stdio)",
    )
    args = parser.parse_args()
    _retriever.build_index()
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
