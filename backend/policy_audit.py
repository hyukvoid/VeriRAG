"""Z3 Formal Policy Linter & Adversarial Loophole Auditor.

Two capabilities that neither plain LLMs nor `if/else` scripts can perform:
1. `lint_rules` / `lint_policy_pack`:
   - Proves whether a rule set has a global mathematical contradiction (`UNSAT Core`).
   - Detects unreachable / dead rules (antecedent/condition can never be satisfied).
   - Detects strictly redundant rules (mathematically implied by other rules).
2. `audit_loopholes` / `audit_policy_loopholes`:
   - Solves `All(rules) AND Not(invariant)` to either:
     - Prove mathematically (`UNSAT`) that NO input can ever violate the safety invariant, OR
     - Synthesize an exact concrete exploit `counterexample` (`SAT`) that obeys every rule yet breaks the invariant.
"""

from __future__ import annotations

import time
from datetime import date
from typing import Any, Optional

import z3

from backend.config import Z3_CHECK_TIMEOUT_MS
from backend.models import ASTNode, ASTRule, ASTVariable
from backend.policy_pack import PolicyInvariant, PolicyPack
from backend.z3_engine import _iso_to_ord_int, compile_ast_node


def _build_sym_table(variables: list[ASTVariable]) -> dict[str, z3.ExprRef]:
    sym: dict[str, z3.ExprRef] = {}
    for v in variables:
        if v.type == "Int":
            sym[v.name] = z3.Int(v.name)
        elif v.type == "Real":
            sym[v.name] = z3.Real(v.name)
        elif v.type == "Bool":
            sym[v.name] = z3.Bool(v.name)
        else:
            sym[v.name] = z3.String(v.name)
    return sym


def _extract_model_values(model: z3.ModelRef, variables: list[ASTVariable], sym: dict[str, z3.ExprRef]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for v in variables:
        val = model.eval(sym[v.name], model_completion=True)
        if v.type == "Bool":
            out[v.name] = z3.is_true(val)
        elif v.type == "Int":
            try:
                out[v.name] = val.as_long()
            except Exception:
                out[v.name] = str(val)
        elif v.type == "Real":
            try:
                out[v.name] = round(float(val.as_fraction()), 4)
            except Exception:
                out[v.name] = str(val)
        else:
            s = str(val)
            if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
                s = s[1:-1]
            out[v.name] = s
    return out


def _filter_active_official_rules(rules: list[ASTRule], eval_date: str) -> list[ASTRule]:
    eval_ord = _iso_to_ord_int(eval_date)
    active: list[ASTRule] = []
    for r in rules:
        if r.authority != "OFFICIAL":
            continue
        eff_ord = _iso_to_ord_int(r.effective_from)
        if eff_ord is not None and eval_ord is not None and eff_ord > eval_ord:
            continue
        exp_ord = _iso_to_ord_int(r.valid_until)
        if exp_ord is not None and eval_ord is not None and exp_ord < eval_ord:
            continue
        active.append(r)
    return active


def lint_rules(
    variables: list[ASTVariable],
    rules: list[ASTRule],
    *,
    policy_id: str = "inline_policy",
    as_of_date: Optional[str] = None,
) -> dict[str, Any]:
    """Formally lint a rule set for contradictions (UNSAT Core), dead rules, and redundant rules."""
    t0 = time.perf_counter()
    eval_date = as_of_date or date.today().isoformat()
    sym = _build_sym_table(variables)
    active_rules = _filter_active_official_rules(rules, eval_date)

    compiled: list[tuple[ASTRule, z3.ExprRef, Optional[z3.ExprRef]]] = []
    for r in active_rules:
        expr_z3 = compile_ast_node(r.expr, sym, expected_sort="Bool")
        antecedent_z3: Optional[z3.ExprRef] = None
        if r.when is not None:
            antecedent_z3 = compile_ast_node(r.when, sym, expected_sort="Bool")
            expr_z3 = z3.Implies(antecedent_z3, expr_z3)
        elif r.expr.op == "implies" and len(r.expr.args) == 2:
            antecedent_z3 = compile_ast_node(r.expr.args[0], sym, expected_sort="Bool")
        compiled.append((r, expr_z3, antecedent_z3))

    # 1. Global consistency check
    s_all = z3.Solver()
    s_all.set("timeout", Z3_CHECK_TIMEOUT_MS)
    s_all.set("unsat_core", True)
    rule_map: dict[str, ASTRule] = {}
    for r, expr_z3, _ in compiled:
        tag = f"RULE_{r.id}"
        rule_map[tag] = r
        s_all.assert_and_track(expr_z3, tag)

    status = s_all.check()
    smt2_text = s_all.to_smt2()
    contradictions: list[dict[str, Any]] = []
    dead_rules: list[dict[str, Any]] = []
    redundant_rules: list[dict[str, Any]] = []

    if status == z3.unsat:
        for c in s_all.unsat_core():
            tag = str(c)
            r = rule_map.get(tag)
            if r is not None:
                contradictions.append(
                    {
                        "rule_id": r.id,
                        "clause": r.clause,
                        "summary": r.summary or r.clause,
                    }
                )
    elif status == z3.sat:
        # 2. Check for unreachable/dead rule triggers & strictly redundant rules
        for idx, (r, expr_z3, ant_z3) in enumerate(compiled):
            others = [e for j, (_, e, _) in enumerate(compiled) if j != idx]

            if ant_z3 is not None:
                s_dead = z3.Solver()
                s_dead.set("timeout", Z3_CHECK_TIMEOUT_MS)
                s_dead.add(*others, ant_z3)
                if s_dead.check() == z3.unsat:
                    dead_rules.append(
                        {
                            "rule_id": r.id,
                            "clause": r.clause,
                            "reason": "Rule condition/antecedent can never be satisfied under the remaining rules.",
                        }
                    )

            if others:
                s_red = z3.Solver()
                s_red.set("timeout", Z3_CHECK_TIMEOUT_MS)
                s_red.add(*others, z3.Not(expr_z3))
                if s_red.check() == z3.unsat:
                    redundant_rules.append(
                        {
                            "rule_id": r.id,
                            "clause": r.clause,
                            "reason": "Mathematically implied by the other active rules (strictly redundant).",
                        }
                    )

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return {
        "ok": True,
        "policy_id": policy_id,
        "as_of_date": eval_date,
        "consistent": status == z3.sat,
        "z3_status": "SAT" if status == z3.sat else ("UNSAT" if status == z3.unsat else "UNKNOWN"),
        "active_rule_count": len(compiled),
        "contradictions": contradictions,
        "dead_rules": dead_rules,
        "redundant_rules": redundant_rules,
        "elapsed_ms": elapsed_ms,
        "smt2": smt2_text,
    }


def lint_policy_pack(pack: PolicyPack, *, as_of_date: Optional[str] = None) -> dict[str, Any]:
    return lint_rules(
        variables=pack.variables,
        rules=pack.rules,
        policy_id=pack.policy_id,
        as_of_date=as_of_date,
    )


def audit_loopholes(
    variables: list[ASTVariable],
    rules: list[ASTRule],
    invariants: list[PolicyInvariant],
    *,
    policy_id: str = "inline_policy",
    as_of_date: Optional[str] = None,
) -> dict[str, Any]:
    """Formally search for exploit inputs that satisfy ALL policy rules while violating safety invariants."""
    t0 = time.perf_counter()
    eval_date = as_of_date or date.today().isoformat()
    sym = _build_sym_table(variables)
    active_rules = _filter_active_official_rules(rules, eval_date)

    rule_exprs: list[z3.ExprRef] = []
    for r in active_rules:
        e = compile_ast_node(r.expr, sym, expected_sort="Bool")
        if r.when is not None:
            e = z3.Implies(compile_ast_node(r.when, sym, expected_sort="Bool"), e)
        rule_exprs.append(e)

    results: list[dict[str, Any]] = []
    loopholes_found = 0

    for inv in invariants:
        inv_z3 = compile_ast_node(inv.expr, sym, expected_sort="Bool")
        s = z3.Solver()
        s.set("timeout", Z3_CHECK_TIMEOUT_MS)
        s.add(*rule_exprs)
        s.add(z3.Not(inv_z3))

        chk = s.check()
        if chk == z3.unsat:
            results.append(
                {
                    "invariant_id": inv.id,
                    "description": inv.description,
                    "safe": True,
                    "status": "PROVEN_SAFE",
                    "exploit_counterexample": None,
                    "smt2": s.to_smt2(),
                }
            )
        elif chk == z3.sat:
            loopholes_found += 1
            cex = _extract_model_values(s.model(), variables, sym)
            results.append(
                {
                    "invariant_id": inv.id,
                    "description": inv.description,
                    "safe": False,
                    "status": "LOOPHOLE_FOUND",
                    "exploit_counterexample": cex,
                    "smt2": s.to_smt2(),
                }
            )
        else:
            results.append(
                {
                    "invariant_id": inv.id,
                    "description": inv.description,
                    "safe": False,
                    "status": "UNKNOWN",
                    "exploit_counterexample": None,
                    "smt2": s.to_smt2(),
                }
            )

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return {
        "ok": True,
        "policy_id": policy_id,
        "as_of_date": eval_date,
        "all_safe": loopholes_found == 0 and all(r["safe"] for r in results),
        "audited_count": len(results),
        "loopholes_found": loopholes_found,
        "results": results,
        "elapsed_ms": elapsed_ms,
    }


def audit_policy_loopholes(
    pack: PolicyPack,
    extra_invariants: Optional[list[dict[str, Any]]] = None,
    *,
    as_of_date: Optional[str] = None,
) -> dict[str, Any]:
    invs = list(pack.invariants)
    for idx, raw in enumerate(extra_invariants or [], start=1):
        invs.append(
            PolicyInvariant.model_validate(
                {
                    "id": raw.get("id") or f"INV_EXTRA_{idx}",
                    "expr": raw["expr"],
                    "description": raw.get("description") or "",
                }
            )
        )
    return audit_loopholes(
        variables=pack.variables,
        rules=pack.rules,
        invariants=invs,
        policy_id=pack.policy_id,
        as_of_date=as_of_date,
    )
