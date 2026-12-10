"""Domain-Agnostic Constraint AST -> Z3 SMT Compiler & Verifier.

ZERO DOMAIN HARDCODING:
- Compiles arbitrary whitelisted Constraint AST nodes (Int, Real, Bool, String) directly into Z3.
- ZERO eval() calls; ZERO domain-specific variable names or scenario/person/number literals.
- Built-in generic meta-rules:
  1. Authority Hierarchy: OFFICIAL > FORMAL_WAIVER (when valid & conditions met) > INFORMAL.
  2. Temporal Validity: effective_from <= as_of_date <= valid_until (auto-invalidates expired waivers).
  3. Tracked Proofs + Conditional Branching + Mutable-Variable Counterfactual Repair + verbatim SMT-LIB2.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Optional

import z3

from backend.config import MAX_UNKNOWN_BOOLEANS, Z3_CHECK_TIMEOUT_MS
from backend.models import (
    ASTFact,
    ASTNode,
    ASTRule,
    ASTVariable,
    Branch,
    CoreItem,
    Counterfactual,
    RetentionRange,
    UnifiedConstraintAST,
    Z3Analysis,
    Z3TraceEntry,
)


class ASTCompileError(Exception):
    """Raised when a Qwen-generated Constraint AST fails type/syntax compilation to Z3."""


def get_z3_version() -> str:
    try:
        from importlib.metadata import version as pkg_version

        return pkg_version("z3-solver")
    except Exception:
        return z3.get_version_string()


def _iso_to_ord_int(iso_date: Optional[str]) -> Optional[int]:
    if not iso_date or not isinstance(iso_date, str):
        return None
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", iso_date.strip())
    if not m:
        return None
    return int(m.group(1)) * 10000 + int(m.group(2)) * 100 + int(m.group(3))


def _coerce_numeric_pair(a: z3.ExprRef, b: z3.ExprRef) -> tuple[z3.ExprRef, z3.ExprRef]:
    """Promote Int -> Real automatically when mixed with Real in linear arithmetic."""
    if z3.is_int(a) and z3.is_real(b):
        return z3.ToReal(a), b
    if z3.is_real(a) and z3.is_int(b):
        return a, z3.ToReal(b)
    return a, b


def _coerce_numeric_list(exprs: list[z3.ExprRef]) -> list[z3.ExprRef]:
    has_real = any(z3.is_real(e) for e in exprs)
    if not has_real:
        return exprs
    return [z3.ToReal(e) if z3.is_int(e) else e for e in exprs]


def _make_const_for_type(val: Any, var_type: str) -> z3.ExprRef:
    if var_type == "Bool":
        if isinstance(val, bool):
            return z3.BoolVal(val)
        if isinstance(val, str) and val.lower() in ("true", "false"):
            return z3.BoolVal(val.lower() == "true")
        raise ASTCompileError(f"Expected Bool constant, got {val!r}")
    if var_type == "Int":
        if isinstance(val, bool):
            raise ASTCompileError(f"Expected Int constant, got Bool {val!r}")
        if isinstance(val, int):
            return z3.IntVal(val)
        if isinstance(val, float) and val.is_integer():
            return z3.IntVal(int(val))
        if isinstance(val, str):
            date_ord = _iso_to_ord_int(val)
            if date_ord is not None:
                return z3.IntVal(date_ord)
            try:
                return z3.IntVal(int(val.replace(",", "")))
            except ValueError:
                pass
        raise ASTCompileError(f"Expected Int constant, got {val!r}")
    if var_type == "Real":
        if isinstance(val, bool):
            raise ASTCompileError(f"Expected Real constant, got Bool {val!r}")
        if isinstance(val, (int, float)):
            return z3.RealVal(str(val))
        if isinstance(val, str):
            try:
                return z3.RealVal(val.replace(",", ""))
            except Exception:
                pass
        raise ASTCompileError(f"Expected Real constant, got {val!r}")
    if var_type == "String":
        return z3.StringVal(str(val))
    raise ASTCompileError(f"Unsupported variable type: {var_type}")


def compile_ast_node(
    node: ASTNode,
    sym_table: dict[str, z3.ExprRef],
    *,
    expected_sort: Optional[str] = None,
) -> z3.ExprRef:
    """Recursively compile a whitelisted ASTNode into a Z3 expression (zero eval)."""
    op = node.op

    if op == "var":
        if not node.name or node.name not in sym_table:
            raise ASTCompileError(f"Undeclared variable in AST: {node.name!r}")
        return sym_table[node.name]

    if op == "const":
        val = node.value
        if val is None:
            raise ASTCompileError("Constant AST node has null value")
        if expected_sort in ("Bool", "Int", "Real", "String"):
            return _make_const_for_type(val, expected_sort)
        if isinstance(val, bool):
            return z3.BoolVal(val)
        if isinstance(val, int):
            return z3.IntVal(val)
        if isinstance(val, float):
            return z3.RealVal(str(val))
        if isinstance(val, str):
            date_ord = _iso_to_ord_int(val)
            if date_ord is not None:
                return z3.IntVal(date_ord)
            return z3.StringVal(val)
        raise ASTCompileError(f"Unsupported constant value type: {type(val).__name__}")

    if op == "not":
        if len(node.args) != 1:
            raise ASTCompileError(f"'not' requires 1 argument, got {len(node.args)}")
        child = compile_ast_node(node.args[0], sym_table, expected_sort="Bool")
        if not z3.is_bool(child):
            raise ASTCompileError(f"'not' operand must be Bool, got {child.sort()}")
        return z3.Not(child)

    if op in ("and", "or"):
        if not node.args:
            return z3.BoolVal(op == "and")
        children = [compile_ast_node(a, sym_table, expected_sort="Bool") for a in node.args]
        for c in children:
            if not z3.is_bool(c):
                raise ASTCompileError(f"'{op}' operand must be Bool, got {c.sort()}")
        return z3.And(*children) if op == "and" else z3.Or(*children)

    if op == "implies":
        if len(node.args) != 2:
            raise ASTCompileError(f"'implies' requires 2 arguments, got {len(node.args)}")
        lhs = compile_ast_node(node.args[0], sym_table, expected_sort="Bool")
        rhs = compile_ast_node(node.args[1], sym_table, expected_sort="Bool")
        if not z3.is_bool(lhs) or not z3.is_bool(rhs):
            raise ASTCompileError(f"'implies' operands must be Bool, got {lhs.sort()}, {rhs.sort()}")
        return z3.Implies(lhs, rhs)

    if op == "ite":
        if len(node.args) != 3:
            raise ASTCompileError(f"'ite' requires 3 arguments, got {len(node.args)}")
        cond = compile_ast_node(node.args[0], sym_table, expected_sort="Bool")
        if not z3.is_bool(cond):
            raise ASTCompileError(f"'ite' condition must be Bool, got {cond.sort()}")
        t_br = compile_ast_node(node.args[1], sym_table)
        f_br = compile_ast_node(node.args[2], sym_table)
        t_br, f_br = _coerce_numeric_pair(t_br, f_br)
        if t_br.sort() != f_br.sort():
            raise ASTCompileError(f"'ite' branches have mismatched sorts: {t_br.sort()} vs {f_br.sort()}")
        return z3.If(cond, t_br, f_br)

    if op in ("==", "!="):
        if len(node.args) != 2:
            raise ASTCompileError(f"'{op}' requires 2 arguments, got {len(node.args)}")
        lhs = compile_ast_node(node.args[0], sym_table)
        rhs = compile_ast_node(node.args[1], sym_table)
        lhs, rhs = _coerce_numeric_pair(lhs, rhs)
        if lhs.sort() != rhs.sort():
            raise ASTCompileError(f"'{op}' sort mismatch: {lhs.sort()} vs {rhs.sort()}")
        return (lhs == rhs) if op == "==" else (lhs != rhs)

    if op in ("<", "<=", ">", ">="):
        if len(node.args) != 2:
            raise ASTCompileError(f"'{op}' requires 2 arguments, got {len(node.args)}")
        lhs = compile_ast_node(node.args[0], sym_table)
        rhs = compile_ast_node(node.args[1], sym_table)
        lhs, rhs = _coerce_numeric_pair(lhs, rhs)
        if not (z3.is_arith(lhs) and z3.is_arith(rhs)):
            raise ASTCompileError(f"'{op}' requires numeric operands, got {lhs.sort()} and {rhs.sort()}")
        if op == "<":
            return lhs < rhs
        if op == "<=":
            return lhs <= rhs
        if op == ">":
            return lhs > rhs
        return lhs >= rhs

    if op in ("+", "sum"):
        if not node.args:
            return z3.IntVal(0)
        children = _coerce_numeric_list([compile_ast_node(a, sym_table) for a in node.args])
        for c in children:
            if not z3.is_arith(c):
                raise ASTCompileError(f"'{op}' requires numeric operands, got {c.sort()}")
        return z3.Sum(*children) if len(children) > 1 else children[0]

    if op == "-":
        if len(node.args) == 1:
            c = compile_ast_node(node.args[0], sym_table)
            if not z3.is_arith(c):
                raise ASTCompileError(f"Unary '-' requires numeric operand, got {c.sort()}")
            return -c
        if len(node.args) < 2:
            raise ASTCompileError("'-' requires at least 1 argument")
        children = _coerce_numeric_list([compile_ast_node(a, sym_table) for a in node.args])
        for c in children:
            if not z3.is_arith(c):
                raise ASTCompileError(f"'-' requires numeric operands, got {c.sort()}")
        acc = children[0]
        for c in children[1:]:
            acc = acc - c
        return acc

    if op == "*":
        if len(node.args) < 2:
            raise ASTCompileError(f"'*' requires at least 2 arguments, got {len(node.args)}")
        children = _coerce_numeric_list([compile_ast_node(a, sym_table) for a in node.args])
        for c in children:
            if not z3.is_arith(c):
                raise ASTCompileError(f"'*' requires numeric operands, got {c.sort()}")
        acc = children[0]
        for c in children[1:]:
            acc = acc * c
        return acc

    if op == "/":
        if len(node.args) != 2:
            raise ASTCompileError(f"'/' requires 2 arguments, got {len(node.args)}")
        num = compile_ast_node(node.args[0], sym_table)
        den = compile_ast_node(node.args[1], sym_table)
        if not (z3.is_arith(num) and z3.is_arith(den)):
            raise ASTCompileError(f"'/' requires numeric operands, got {num.sort()} / {den.sort()}")
        if z3.is_int_value(den) and den.as_long() == 0:
            raise ASTCompileError("Division by zero constant in AST")
        num_r = z3.ToReal(num) if z3.is_int(num) else num
        den_r = z3.ToReal(den) if z3.is_int(den) else den
        return num_r / den_r

    raise ASTCompileError(f"Unsupported AST operator: {op!r}")


def format_ast_expr(node: ASTNode) -> str:
    """Render an ASTNode into a concise human-readable constraint string."""
    op = node.op
    if op == "var":
        return str(node.name or "?")
    if op == "const":
        if isinstance(node.value, int) and not isinstance(node.value, bool):
            return f"{node.value:,}"
        return str(node.value)
    if op == "not" and len(node.args) == 1:
        return f"¬({format_ast_expr(node.args[0])})"
    if op == "and":
        return " ∧ ".join(format_ast_expr(a) for a in node.args)
    if op == "or":
        return "(" + " ∨ ".join(format_ast_expr(a) for a in node.args) + ")"
    if op == "implies" and len(node.args) == 2:
        return f"{format_ast_expr(node.args[0])} ⇒ {format_ast_expr(node.args[1])}"
    if op == "ite" and len(node.args) == 3:
        return f"if {format_ast_expr(node.args[0])} then {format_ast_expr(node.args[1])} else {format_ast_expr(node.args[2])}"
    if op == "sum":
        return "(" + " + ".join(format_ast_expr(a) for a in node.args) + ")"
    sym_map = {"==": "=", "!=": "≠", "<=": "≤", ">=": "≥", "*": "·"}
    disp = sym_map.get(op, op)
    if len(node.args) == 2:
        return f"({format_ast_expr(node.args[0])} {disp} {format_ast_expr(node.args[1])})"
    return f"{op}({', '.join(format_ast_expr(a) for a in node.args)})"


def _eval_model_value(model: z3.ModelRef, zvar: z3.ExprRef, var_type: str) -> Any:
    val = model.eval(zvar, model_completion=True)
    if var_type == "Bool":
        return z3.is_true(val)
    if var_type == "Int":
        return val.as_long()
    if var_type == "Real":
        if z3.is_rational_value(val):
            return round(val.numerator_as_long() / val.denominator_as_long())
        if z3.is_int_value(val):
            return val.as_long()
        return None
    if var_type == "String":
        return val.as_string()
    return str(val)


def _eval_model_int(model: z3.ModelRef, zvar: z3.ExprRef) -> Optional[int]:
    val = model.eval(zvar, model_completion=True)
    if z3.is_int_value(val):
        return val.as_long()
    if z3.is_rational_value(val):
        return round(val.numerator_as_long() / val.denominator_as_long())
    return None


@dataclass
class EngineOutput:
    analysis: Z3Analysis
    trace: list[Z3TraceEntry]
    fact_consistent: bool
    policy_consistent: bool
    request_status: str  # SAT | UNSAT | UNKNOWN
    witness_cost_krw: Optional[int]
    active_rule_ids: set[str]
    conflict_rule_ids: set[str]
    conflict_doc_ids: set[str]
    cited_doc_ids: set[str]
    informal_directives_blocked: list[ASTRule]
    expired_waivers: list[ASTRule]
    primary_limit_var: Optional[ASTVariable]
    primary_cost_var: Optional[ASTVariable]


def _build_solver_from_ast(
    *,
    ast: UnifiedConstraintAST,
    as_of_date: str,
    relax_var_names: Optional[set[str]] = None,
    override_var_values: Optional[dict[str, Any]] = None,
    include_rules: bool = True,
    enable_unsat_core: bool = True,
) -> tuple[z3.Solver, dict[str, z3.ExprRef], dict[str, CoreItem], dict[str, Any]]:
    """Compile a UnifiedConstraintAST into an isolated z3.Solver with the 3 generic meta-rules."""
    s = z3.Solver()
    s.set("timeout", Z3_CHECK_TIMEOUT_MS)
    if enable_unsat_core:
        s.set("unsat_core", True)

    relax_set = relax_var_names or set()
    overrides = override_var_values or {}
    as_of_ord = _iso_to_ord_int(as_of_date) or 20260101
    as_of_z3 = z3.Int("as_of_date_ord")
    s.add(as_of_z3 == as_of_ord)

    # 1. Declare all AST variables in sym_table
    sym_table: dict[str, z3.ExprRef] = {"as_of_date_ord": as_of_z3}
    var_by_name: dict[str, ASTVariable] = {}
    for v in ast.variables:
        if v.name in var_by_name:
            continue
        var_by_name[v.name] = v
        if v.type == "Int":
            sym_table[v.name] = z3.Int(v.name)
        elif v.type == "Real":
            sym_table[v.name] = z3.Real(v.name)
        elif v.type == "Bool":
            sym_table[v.name] = z3.Bool(v.name)
        elif v.type == "String":
            sym_table[v.name] = z3.String(v.name)
        else:
            raise ASTCompileError(f"Unknown variable type {v.type!r} for {v.name!r}")

    core_catalog: dict[str, CoreItem] = {}
    meta: dict[str, Any] = {
        "active_rule_ids": set(),
        "informal_directives_blocked": [],
        "expired_waivers": [],
        "var_by_name": var_by_name,
    }

    def track(tid: str, expr: z3.ExprRef, doc_id: str, clause: str, desc: str) -> None:
        if not z3.is_bool(expr):
            raise ASTCompileError(f"Constraint '{tid}' must evaluate to Bool, got {expr.sort()}")
        uniq_tid = re.sub(r"[^A-Za-z0-9_]", "_", tid) or "p_rule"
        base_tid = uniq_tid
        idx = 2
        while uniq_tid in core_catalog or uniq_tid in sym_table:
            uniq_tid = f"{base_tid}_{idx}"
            idx += 1
        core_catalog[uniq_tid] = CoreItem(
            tracking_id=uniq_tid,
            doc_id=doc_id,
            clause=clause,
            constraint=desc,
        )
        if enable_unsat_core:
            s.assert_and_track(expr, uniq_tid)
        else:
            s.add(expr)

    # 2. Pin variable values (unless relaxed or overridden)
    for v in ast.variables:
        zvar = sym_table[v.name]
        if v.name in overrides:
            val_expr = _make_const_for_type(overrides[v.name], v.type)
            s.add(zvar == val_expr)
        elif v.name not in relax_set and v.value is not None:
            val_expr = _make_const_for_type(v.value, v.type)
            s.add(zvar == val_expr)
        # Non-negativity domain guard for numeric limit/cost variables
        if v.type in ("Int", "Real") and v.role in ("primary_limit", "primary_cost"):
            s.add(zvar >= 0)

    # 3. Compile operational & user facts
    for fact in ast.facts:
        # If a fact directly pins a relaxed variable (e.g. var == const), skip during relaxation
        if _fact_pins_relaxed_var(fact.expr, relax_set | set(overrides.keys())):
            continue
        compiled = compile_ast_node(fact.expr, sym_table, expected_sort="Bool")
        desc = fact.summary or format_ast_expr(fact.expr)
        track(f"f_{fact.id}", compiled, fact.source_doc, fact.clause, desc)

    if not include_rules:
        return s, sym_table, core_catalog, meta

    # 4. Separate rules by Meta-Rule ① (Authority) & Meta-Rule ② (Temporal Validity)
    official_rules: list[ASTRule] = []
    active_formal_waivers: list[ASTRule] = []
    superseded_official_ids: set[str] = set()

    for rule in ast.rules:
        eff_ord = _iso_to_ord_int(rule.effective_from)
        until_ord = _iso_to_ord_int(rule.valid_until)

        # Future rule not yet effective
        if eff_ord is not None and as_of_ord < eff_ord:
            continue

        # Meta-Rule ①: INFORMAL rules NEVER enter official constraints or override official policies
        if rule.authority == "INFORMAL":
            meta["informal_directives_blocked"].append(rule)
            if until_ord is not None and as_of_ord > until_ord:
                meta["expired_waivers"].append(rule)
            continue

        # Meta-Rule ②: Expired waiver/rule auto-invalidated
        if until_ord is not None and as_of_ord > until_ord:
            meta["expired_waivers"].append(rule)
            continue

        if rule.authority == "FORMAL_WAIVER":
            active_formal_waivers.append(rule)
        else:
            official_rules.append(rule)
            # An active official amendment may supersede specific older official rule IDs
            for target_id in rule.overrides:
                if target_id != rule.id and target_id != rule.doc_id:
                    superseded_official_ids.add(target_id)

    # 5. Compile active FORMAL_WAIVER defeasible overrides (Meta-Rule ① + ②)
    override_guards_by_target: dict[str, list[z3.BoolRef]] = {}
    for w in active_formal_waivers:
        meta["active_rule_ids"].add(w.id)
        conds: list[z3.BoolRef] = []
        until_ord = _iso_to_ord_int(w.valid_until)
        if until_ord is not None:
            conds.append(as_of_z3 <= z3.IntVal(until_ord))
        if w.when is not None:
            when_expr = compile_ast_node(w.when, sym_table, expected_sort="Bool")
            if not z3.is_bool(when_expr):
                raise ASTCompileError(f"Waiver '{w.id}' 'when' must be Bool, got {when_expr.sort()}")
            conds.append(when_expr)
        w_active = z3.Bool(f"waiver_active_{re.sub(r'[^A-Za-z0-9_]', '_', w.id)}")
        s.add(w_active == (z3.And(*conds) if conds else z3.BoolVal(True)))
        for tgt in w.overrides:
            override_guards_by_target.setdefault(tgt, []).append(w_active)
        w_body = compile_ast_node(w.expr, sym_table, expected_sort="Bool")
        desc = w.summary or format_ast_expr(w.expr)
        track(w.id, z3.Implies(w_active, w_body), w.doc_id, w.clause, desc)

    # 6. Compile active OFFICIAL rules (respecting defeasible overrides from FORMAL_WAIVER)
    for r in official_rules:
        if r.id in superseded_official_ids:
            continue
        meta["active_rule_ids"].add(r.id)
        r_body = compile_ast_node(r.expr, sym_table, expected_sort="Bool")
        guards = (
            (override_guards_by_target.get(r.id) or [])
            + (override_guards_by_target.get(r.doc_id) or [])
        )
        if guards:
            final_expr = z3.Implies(z3.Not(z3.Or(*guards)), r_body)
        else:
            final_expr = r_body
        desc = r.summary or format_ast_expr(r.expr)
        track(r.id, final_expr, r.doc_id, r.clause, desc)

    return s, sym_table, core_catalog, meta


def _fact_pins_relaxed_var(expr: ASTNode, relaxed: set[str]) -> bool:
    if not relaxed:
        return False
    if expr.op == "==" and len(expr.args) == 2:
        a, b = expr.args
        if a.op == "var" and a.name in relaxed and b.op == "const":
            return True
        if b.op == "var" and b.name in relaxed and a.op == "const":
            return True
    return False


def _find_feasible_int_range(
    *,
    ast: UnifiedConstraintAST,
    as_of_date: str,
    limit_var: ASTVariable,
    cost_var: Optional[ASTVariable],
    relax_vars: set[str],
    override_values: Optional[dict[str, Any]] = None,
    upper_bound: Optional[int] = None,
) -> tuple[Optional[RetentionRange], Optional[int], str, int, list[str], dict[str, CoreItem], str]:
    """Generic binary-search solver finding exact [min, max] for any Int primary_limit variable."""
    t0 = time.perf_counter()
    s, syms, catalog, _ = _build_solver_from_ast(
        ast=ast,
        as_of_date=as_of_date,
        relax_var_names=relax_vars | {limit_var.name},
        override_var_values=override_values,
        include_rules=True,
        enable_unsat_core=True,
    )
    smt2 = s.to_smt2()
    res = s.check()
    if res == z3.unsat:
        core_ids = [str(c) for c in s.unsat_core()]
        elapsed = int((time.perf_counter() - t0) * 1000)
        return None, None, "UNSAT", elapsed, core_ids, catalog, smt2
    if res != z3.sat:
        elapsed = int((time.perf_counter() - t0) * 1000)
        return None, None, "UNKNOWN", elapsed, [], catalog, smt2

    m = s.model()
    lvar = syms[limit_var.name]
    sample_val = _eval_model_int(m, lvar)
    if sample_val is None:
        elapsed = int((time.perf_counter() - t0) * 1000)
        return None, None, "SAT", elapsed, [], catalog, smt2

    # Choose sensible upper bound based on scale of requested value
    req_scale = abs(int(limit_var.value)) if isinstance(limit_var.value, (int, float)) else 0
    hi_cap = upper_bound if upper_bound is not None else max(3650, req_scale * 10, sample_val * 2)

    # Exact minimum via binary search on [0, sample_val]
    lo, hi = 0, max(0, sample_val)
    min_v = sample_val
    while lo <= hi:
        mid = (lo + hi) // 2
        s.push()
        s.add(lvar <= mid)
        if s.check() == z3.sat:
            cand = _eval_model_int(s.model(), lvar)
            if cand is None:
                s.pop()
                break
            min_v = cand
            hi = min_v - 1
        else:
            lo = mid + 1
        s.pop()

    # Exact maximum via binary search on [sample_val, hi_cap]
    lo, hi = sample_val, hi_cap
    max_v = sample_val
    s.push()
    s.add(lvar >= hi_cap)
    if s.check() == z3.sat:
        max_v = hi_cap
        s.pop()
    else:
        s.pop()
        while lo <= hi:
            mid = (lo + hi) // 2
            s.push()
            s.add(lvar >= mid)
            if s.check() == z3.sat:
                cand = _eval_model_int(s.model(), lvar)
                if cand is None:
                    s.pop()
                    break
                max_v = cand
                lo = max_v + 1
            else:
                hi = mid - 1
            s.pop()

    witness_cost: Optional[int] = None
    if cost_var is not None and cost_var.name in syms:
        s.push()
        s.add(lvar == min_v)
        if s.check() == z3.sat:
            witness_cost = _eval_model_int(s.model(), syms[cost_var.name])
        s.pop()

    elapsed = int((time.perf_counter() - t0) * 1000)
    return RetentionRange(min=min_v, max=max_v), witness_cost, "SAT", elapsed, [], catalog, smt2


def run_z3_ast_verification(
    *,
    ast: UnifiedConstraintAST,
    as_of_date: str,
) -> EngineOutput:
    """Compile and execute 4-stage generic Z3 verification on any UnifiedConstraintAST."""
    trace: list[Z3TraceEntry] = []

    primary_limit = next(
        (v for v in ast.variables if v.role == "primary_limit" and v.type == "Int"),
        None,
    )
    primary_cost = next(
        (v for v in ast.variables if v.role == "primary_cost" and v.type in ("Int", "Real")),
        None,
    )
    unknown_bools = [
        v
        for v in ast.variables
        if v.role == "unknown_condition" and v.type == "Bool" and v.value is None
    ][:MAX_UNKNOWN_BOOLEANS]

    # Conservative base assumption: unconfirmed prerequisite booleans default to False (fail-closed)
    base_unknown_overrides: dict[str, Any] = {v.name: False for v in unknown_bools}

    # ------------------------------------------------------------------------
    # Stage 1: fact_consistency (no normative rules)
    # ------------------------------------------------------------------------
    t1 = time.perf_counter()
    s1, _, s1_catalog, _ = _build_solver_from_ast(
        ast=ast,
        as_of_date=as_of_date,
        override_var_values=base_unknown_overrides or None,
        include_rules=False,
        enable_unsat_core=True,
    )
    s1_smt2 = s1.to_smt2()
    s1_res = s1.check()
    s1_ms = int((time.perf_counter() - t1) * 1000)
    s1_status = "SAT" if s1_res == z3.sat else ("UNSAT" if s1_res == z3.unsat else "UNKNOWN")
    s1_core = [str(c) for c in s1.unsat_core()] if s1_status == "UNSAT" else []
    trace.append(
        Z3TraceEntry(
            stage="fact_consistency",
            branch_id="b0",
            status=s1_status,
            tracked_core_ids=s1_core,
            elapsed_ms=s1_ms,
            z3_ms=s1_ms,
            backend="z3_python_sidecar",
            smt2=s1_smt2,
        )
    )

    if s1_status != "SAT":
        core_items = [s1_catalog[tid] for tid in s1_core if tid in s1_catalog]
        analysis = Z3Analysis(
            status="UNSAT" if s1_status == "UNSAT" else "UNKNOWN",
            feasible_retention_range=None,
            unsat_core=core_items,
            branches=[],
            counterfactual=Counterfactual(
                available=False,
                suggested_change=None,
                calculated_budget_krw=None,
                explanation="입력 사실 간 논리적 모순이 발견되어 규정 검사를 중단했습니다.",
            ),
            smt2=s1_smt2,
        )
        return EngineOutput(
            analysis=analysis,
            trace=trace,
            fact_consistent=False,
            policy_consistent=False,
            request_status=s1_status,
            witness_cost_krw=None,
            active_rule_ids=set(),
            conflict_rule_ids=set(s1_core),
            conflict_doc_ids={c.doc_id for c in core_items},
            cited_doc_ids=set(),
            informal_directives_blocked=[],
            expired_waivers=[],
            primary_limit_var=primary_limit,
            primary_cost_var=primary_cost,
        )

    # ------------------------------------------------------------------------
    # Stage 2: policy_consistency (relax primary_limit if present to find feasible [min, max])
    # ------------------------------------------------------------------------
    feas_range: Optional[RetentionRange] = None
    s2_core_ids: list[str] = []
    s2_catalog: dict[str, CoreItem] = {}

    if primary_limit is not None:
        feas_range, _, s2_status, s2_ms, s2_core_ids, s2_catalog, s2_smt2 = _find_feasible_int_range(
            ast=ast,
            as_of_date=as_of_date,
            limit_var=primary_limit,
            cost_var=primary_cost,
            relax_vars=set(),
            override_values=base_unknown_overrides or None,
        )
    else:
        t2 = time.perf_counter()
        s2, _, s2_catalog, _ = _build_solver_from_ast(
            ast=ast,
            as_of_date=as_of_date,
            relax_var_names={v.name for v in ast.variables if v.mutable},
            override_var_values=base_unknown_overrides or None,
            include_rules=True,
            enable_unsat_core=True,
        )
        s2_smt2 = s2.to_smt2()
        s2_res = s2.check()
        s2_ms = int((time.perf_counter() - t2) * 1000)
        s2_status = "SAT" if s2_res == z3.sat else ("UNSAT" if s2_res == z3.unsat else "UNKNOWN")
        if s2_status == "UNSAT":
            s2_core_ids = [str(c) for c in s2.unsat_core()]

    trace.append(
        Z3TraceEntry(
            stage="policy_consistency",
            branch_id="b0",
            status=s2_status,
            tracked_core_ids=s2_core_ids,
            elapsed_ms=s2_ms,
            z3_ms=s2_ms,
            backend="z3_python_sidecar",
            smt2=s2_smt2,
        )
    )

    # ------------------------------------------------------------------------
    # Stage 3: request_compatibility (all user facts & requested values pinned)
    # ------------------------------------------------------------------------
    t3 = time.perf_counter()
    s3, s3_syms, s3_catalog, s3_meta = _build_solver_from_ast(
        ast=ast,
        as_of_date=as_of_date,
        override_var_values=base_unknown_overrides or None,
        include_rules=True,
        enable_unsat_core=True,
    )
    s3_smt2 = s3.to_smt2()
    s3_res = s3.check()
    s3_ms = int((time.perf_counter() - t3) * 1000)
    s3_status = "SAT" if s3_res == z3.sat else ("UNSAT" if s3_res == z3.unsat else "UNKNOWN")

    witness_cost: Optional[int] = None
    core_ids: list[str] = []
    unsat_core_items: list[CoreItem] = []

    if s3_status == "SAT":
        m = s3.model()
        if primary_cost is not None and primary_cost.name in s3_syms:
            witness_cost = _eval_model_int(m, s3_syms[primary_cost.name])
    elif s3_status == "UNSAT":
        # Prefer global UNSAT core from Stage 2 when globally infeasible
        chosen_ids = s2_core_ids if (s2_status == "UNSAT" and s2_core_ids) else [str(c) for c in s3.unsat_core()]
        chosen_cat = s2_catalog if (s2_status == "UNSAT" and s2_core_ids) else s3_catalog
        core_ids = chosen_ids
        for tid in core_ids:
            if tid in chosen_cat:
                unsat_core_items.append(chosen_cat[tid])

    trace.append(
        Z3TraceEntry(
            stage="request_compatibility",
            branch_id="b0",
            status=s3_status,
            tracked_core_ids=core_ids,
            elapsed_ms=s3_ms,
            z3_ms=s3_ms,
            backend="z3_python_sidecar",
            smt2=s3_smt2,
        )
    )

    # ------------------------------------------------------------------------
    # Generic Conditional Branching (for unknown_condition Bool variables, <= 8 branches)
    # ------------------------------------------------------------------------
    branches: list[Branch] = []
    if unknown_bools:
        combos: list[dict[str, bool]] = [{}]
        for v in unknown_bools:
            combos = [{**c, v.name: val} for c in combos for val in (False, True)]

        for idx, assumption in enumerate(combos):
            if primary_limit is not None:
                br_range, br_cost, br_status, br_ms, br_core, _, br_smt2 = _find_feasible_int_range(
                    ast=ast,
                    as_of_date=as_of_date,
                    limit_var=primary_limit,
                    cost_var=primary_cost,
                    relax_vars=set(),
                    override_values=assumption,
                )
            else:
                tb = time.perf_counter()
                sb, sb_syms, _, _ = _build_solver_from_ast(
                    ast=ast,
                    as_of_date=as_of_date,
                    override_var_values=assumption,
                    include_rules=True,
                    enable_unsat_core=True,
                )
                br_smt2 = sb.to_smt2()
                br_res = sb.check()
                br_ms = int((time.perf_counter() - tb) * 1000)
                br_status = "SAT" if br_res == z3.sat else ("UNSAT" if br_res == z3.unsat else "UNKNOWN")
                br_range = None
                br_cost = (
                    _eval_model_int(sb.model(), sb_syms[primary_cost.name])
                    if (br_status == "SAT" and primary_cost is not None and primary_cost.name in sb_syms)
                    else None
                )
                br_core = [str(c) for c in sb.unsat_core()] if br_status == "UNSAT" else []

            branches.append(
                Branch(
                    assumption=assumption,
                    status=br_status,
                    feasible_retention_range=br_range,
                    budget_krw=br_cost,
                )
            )
            trace.append(
                Z3TraceEntry(
                    stage="request_compatibility",
                    branch_id=f"branch_{idx}",
                    status=br_status,
                    tracked_core_ids=br_core,
                    elapsed_ms=br_ms,
                    z3_ms=br_ms,
                    backend="z3_python_sidecar",
                    smt2=br_smt2,
                )
            )

    # ------------------------------------------------------------------------
    # Stage 4: Generic Mutable-Variable Counterfactual Exploration
    # ------------------------------------------------------------------------
    counterfactual = _explore_mutable_counterfactual(
        ast=ast,
        as_of_date=as_of_date,
        s3_status=s3_status,
        witness_cost=witness_cost,
        primary_limit=primary_limit,
        primary_cost=primary_cost,
        feas_range=feas_range,
        base_unknown_overrides=base_unknown_overrides,
        trace=trace,
    )

    active_rule_ids: set[str] = set(s3_meta.get("active_rule_ids") or set())
    conflict_rule_ids = {c.tracking_id for c in unsat_core_items}
    conflict_doc_ids = {c.doc_id for c in unsat_core_items if c.doc_id != "user_request"}
    cited_doc_ids = {r.doc_id for r in ast.rules if r.id in active_rule_ids} | conflict_doc_ids

    analysis = Z3Analysis(
        status=s3_status,
        feasible_retention_range=feas_range,
        unsat_core=unsat_core_items,
        branches=branches,
        counterfactual=counterfactual,
        smt2=s3_smt2,
    )

    return EngineOutput(
        analysis=analysis,
        trace=trace,
        fact_consistent=True,
        policy_consistent=(s2_status == "SAT"),
        request_status=s3_status,
        witness_cost_krw=witness_cost,
        active_rule_ids=active_rule_ids,
        conflict_rule_ids=conflict_rule_ids,
        conflict_doc_ids=conflict_doc_ids,
        cited_doc_ids=cited_doc_ids,
        informal_directives_blocked=s3_meta.get("informal_directives_blocked") or [],
        expired_waivers=s3_meta.get("expired_waivers") or [],
        primary_limit_var=primary_limit,
        primary_cost_var=primary_cost,
    )


def _explore_mutable_counterfactual(
    *,
    ast: UnifiedConstraintAST,
    as_of_date: str,
    s3_status: str,
    witness_cost: Optional[int],
    primary_limit: Optional[ASTVariable],
    primary_cost: Optional[ASTVariable],
    feas_range: Optional[RetentionRange],
    base_unknown_overrides: dict[str, Any],
    trace: list[Z3TraceEntry],
) -> Counterfactual:
    """Generically relax ONLY mutable variables to discover a minimal legal SAT counterfactual."""
    if s3_status == "SAT":
        cost_note = (
            f" Z3 산출 금액은 {witness_cost:,}원입니다." if witness_cost is not None else ""
        )
        return Counterfactual(
            available=False,
            suggested_change=None,
            calculated_budget_krw=witness_cost,
            explanation=f"요청이 이미 검사된 모든 규정과 양립(SAT)하므로 대안 변경이 필요하지 않습니다.{cost_note}",
        )

    mutable_vars = [v for v in ast.variables if v.mutable and v.value is not None]
    non_limit_mutables = [
        v for v in mutable_vars if (primary_limit is None or v.name != primary_limit.name)
    ]

    # Candidate A: Relax 1 non-primary_limit mutable variable (e.g. contract choice) keeping primary_limit fixed
    for mv in non_limit_mutables:
        t0 = time.perf_counter()
        sr, sr_syms, _, _ = _build_solver_from_ast(
            ast=ast,
            as_of_date=as_of_date,
            relax_var_names={mv.name},
            override_var_values=base_unknown_overrides or None,
            include_rules=True,
            enable_unsat_core=False,
        )
        # Ensure witness actually changes the mutable variable
        orig_const = _make_const_for_type(mv.value, mv.type)
        sr.add(sr_syms[mv.name] != orig_const)
        smt2 = sr.to_smt2()
        res = sr.check()
        ms = int((time.perf_counter() - t0) * 1000)
        st = "SAT" if res == z3.sat else ("UNSAT" if res == z3.unsat else "UNKNOWN")
        trace.append(
            Z3TraceEntry(
                stage="repair",
                branch_id=f"relax_{mv.name}",
                status=st,
                tracked_core_ids=[],
                elapsed_ms=ms,
                z3_ms=ms,
                backend="z3_python_sidecar",
                smt2=smt2,
            )
        )
        if st == "SAT":
            m = sr.model()
            new_val = _eval_model_value(m, sr_syms[mv.name], mv.type)
            rep_cost = (
                _eval_model_int(m, sr_syms[primary_cost.name])
                if (primary_cost is not None and primary_cost.name in sr_syms)
                else None
            )
            range_note = ""
            if primary_limit is not None:
                rep_range, _, rep_st, _, _, _, _ = _find_feasible_int_range(
                    ast=ast,
                    as_of_date=as_of_date,
                    limit_var=primary_limit,
                    cost_var=primary_cost,
                    relax_vars=set(),
                    override_values={**base_unknown_overrides, mv.name: new_val},
                )
                if rep_st == "SAT" and rep_range is not None:
                    range_note = f" 허용 구간은 {rep_range.min}~{rep_range.max}입니다."

            cost_note = f" Z3 산출 금액은 {rep_cost:,}원이며," if rep_cost is not None else ""
            keep_note = (
                f", {primary_limit.name} = {primary_limit.value} 유지"
                if (primary_limit is not None and primary_limit.value is not None)
                else ""
            )
            return Counterfactual(
                available=True,
                suggested_change=f"{mv.name}: {mv.value} → {new_val}{keep_note}",
                calculated_budget_krw=rep_cost,
                explanation=(
                    f"공식 규정·승인을 변경하지 않고 조정 가능 변수({mv.name})만 "
                    f"{mv.value} → {new_val}(으)로 변경하면 모든 규정을 충족합니다(SAT).{cost_note}{range_note}"
                ),
            )

    # Candidate B: Relax primary_limit alone into Stage 2 feasible range (nearest feasible integer)
    if primary_limit is not None and primary_limit.mutable and feas_range is not None and isinstance(primary_limit.value, int):
        orig_v = primary_limit.value
        target_v = feas_range.min if orig_v < feas_range.min else feas_range.max
        t0 = time.perf_counter()
        sr, sr_syms, _, _ = _build_solver_from_ast(
            ast=ast,
            as_of_date=as_of_date,
            override_var_values={**base_unknown_overrides, primary_limit.name: target_v},
            include_rules=True,
            enable_unsat_core=False,
        )
        smt2 = sr.to_smt2()
        res = sr.check()
        ms = int((time.perf_counter() - t0) * 1000)
        st = "SAT" if res == z3.sat else "UNSAT"
        trace.append(
            Z3TraceEntry(
                stage="repair",
                branch_id=f"relax_{primary_limit.name}",
                status=st,
                tracked_core_ids=[],
                elapsed_ms=ms,
                z3_ms=ms,
                backend="z3_python_sidecar",
                smt2=smt2,
            )
        )
        if st == "SAT":
            rep_cost = (
                _eval_model_int(sr.model(), sr_syms[primary_cost.name])
                if (primary_cost is not None and primary_cost.name in sr_syms)
                else None
            )
            cost_note = f" Z3 산출 금액은 {rep_cost:,}원입니다." if rep_cost is not None else ""
            return Counterfactual(
                available=True,
                suggested_change=(
                    f"{primary_limit.name}: {orig_v:,} → {target_v:,} "
                    f"(허용 구간 {feas_range.min:,}~{feas_range.max:,})"
                ),
                calculated_budget_krw=rep_cost,
                explanation=(
                    f"{primary_limit.name} 값을 {target_v:,}(으)로 조정하면 모든 규정을 만족합니다(SAT).{cost_note}"
                ),
            )

    # Candidate C: Relax all mutable variables simultaneously (minimal multi-variable repair)
    if len(mutable_vars) >= 2:
        t0 = time.perf_counter()
        relax_all = {v.name for v in mutable_vars}
        sr, sr_syms, _, _ = _build_solver_from_ast(
            ast=ast,
            as_of_date=as_of_date,
            relax_var_names=relax_all,
            override_var_values=base_unknown_overrides or None,
            include_rules=True,
            enable_unsat_core=False,
        )
        smt2 = sr.to_smt2()
        res = sr.check()
        ms = int((time.perf_counter() - t0) * 1000)
        st = "SAT" if res == z3.sat else "UNSAT"
        trace.append(
            Z3TraceEntry(
                stage="repair",
                branch_id="relax_all_mutable",
                status=st,
                tracked_core_ids=[],
                elapsed_ms=ms,
                z3_ms=ms,
                backend="z3_python_sidecar",
                smt2=smt2,
            )
        )
        if st == "SAT":
            # Refine multi-variable witness toward maximal legal positive values (closest to requested)
            opt = z3.Optimize()
            opt.set("timeout", Z3_CHECK_TIMEOUT_MS)
            for a in sr.assertions():
                opt.add(a)
            for v in mutable_vars:
                if v.type == "Int" and isinstance(v.value, int) and v.value > 0:
                    opt.add(sr_syms[v.name] >= 0)
                    opt.add(sr_syms[v.name] <= v.value)
                    opt.maximize(sr_syms[v.name])
            m = opt.model() if opt.check() == z3.sat else sr.model()
            changes = []
            for v in mutable_vars:
                nv = _eval_model_value(m, sr_syms[v.name], v.type)
                if nv != v.value:
                    changes.append(f"{v.name}: {v.value} → {nv}")
            rep_cost = (
                _eval_model_int(m, sr_syms[primary_cost.name])
                if (primary_cost is not None and primary_cost.name in sr_syms)
                else None
            )
            change_str = ", ".join(changes) if changes else "조정 가능 변수 최적화"
            cost_note = f" Z3 산출 금액은 {rep_cost:,}원입니다." if rep_cost is not None else ""
            return Counterfactual(
                available=True,
                suggested_change=change_str,
                calculated_budget_krw=rep_cost,
                explanation=f"조정 가능 변수를 [{change_str}](으)로 변경하면 모든 규정을 만족합니다(SAT).{cost_note}",
            )

    return Counterfactual(
        available=False,
        suggested_change=None,
        calculated_budget_krw=None,
        explanation="조정 가능한 요청 변수 변경만으로는 검사된 모든 규정 제약을 동시에 만족하는 해가 존재하지 않습니다.",
    )
