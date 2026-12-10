"""Unit, authority-hierarchy, temporal-validity, and generality tests for the Constraint AST -> Z3 compiler."""

from __future__ import annotations

from pathlib import Path
import pytest

from backend.models import ASTFact, ASTNode, ASTRule, ASTVariable, UnifiedConstraintAST
from backend.z3_engine import ASTCompileError, run_z3_ast_verification


def _var(name: str) -> ASTNode:
    return ASTNode(op="var", name=name)


def _c(value) -> ASTNode:
    return ASTNode(op="const", value=value)


def test_travel_expense_ast_unsat_and_counterfactual():
    """Domain-agnostic AST test on POL-ADM-007: 200,000 KRW/night > 150,000 limit -> UNSAT + repair."""
    ast = UnifiedConstraintAST(
        variables=[
            ASTVariable(name="lodging_per_night_krw", type="Int", value=200_000, mutable=True, role="primary_limit"),
            ASTVariable(name="nights", type="Int", value=2, mutable=False),
            ASTVariable(name="is_peak_seoul_jeju", type="Bool", value=False, mutable=False),
            ASTVariable(name="total_lodging_krw", type="Int", value=None, mutable=False, role="primary_cost"),
        ],
        facts=[
            ASTFact(
                id="f_total",
                source_doc="user_request",
                expr=ASTNode(op="==", args=[_var("total_lodging_krw"), ASTNode(op="*", args=[_var("lodging_per_night_krw"), _var("nights")])]),
            )
        ],
        rules=[
            ASTRule(
                id="r_adm007_a5",
                doc_id="POL-ADM-007",
                clause="제5조 ①",
                authority="OFFICIAL",
                expr=ASTNode(
                    op="<=",
                    args=[
                        _var("lodging_per_night_krw"),
                        ASTNode(op="ite", args=[_var("is_peak_seoul_jeju"), _c(180_000), _c(150_000)]),
                    ],
                ),
            )
        ],
    )
    out = run_z3_ast_verification(ast=ast, as_of_date="2026-12-10")
    assert out.request_status == "UNSAT"
    assert out.analysis.feasible_retention_range is not None
    assert out.analysis.feasible_retention_range.max == 150_000
    assert out.analysis.counterfactual.available is True
    assert out.analysis.counterfactual.calculated_budget_krw == 300_000
    assert "(assert" in out.analysis.smt2


def test_office_wifi_ast_unsat_and_sat():
    """Domain-agnostic AST test on POL-NET-008: guest pass hours & BYOD device cap."""
    rules = [
        ASTRule(
            id="r_net008_a4",
            doc_id="POL-NET-008",
            clause="제4조 ②",
            authority="OFFICIAL",
            expr=ASTNode(op="<=", args=[_var("guest_hours"), _c(24)]),
        ),
        ASTRule(
            id="r_net008_a3",
            doc_id="POL-NET-008",
            clause="제3조 ②",
            authority="OFFICIAL",
            expr=ASTNode(op="<=", args=[_var("byod_devices"), _c(2)]),
        ),
    ]
    ast_unsat = UnifiedConstraintAST(
        variables=[
            ASTVariable(name="guest_hours", type="Int", value=36, mutable=True, role="primary_limit"),
            ASTVariable(name="byod_devices", type="Int", value=3, mutable=True),
        ],
        rules=rules,
    )
    out_u = run_z3_ast_verification(ast=ast_unsat, as_of_date="2026-12-10")
    assert out_u.request_status == "UNSAT"
    assert out_u.analysis.counterfactual.available is True
    assert "(declare-fun" in out_u.analysis.smt2

    ast_sat = UnifiedConstraintAST(
        variables=[
            ASTVariable(name="guest_hours", type="Int", value=20, mutable=True, role="primary_limit"),
            ASTVariable(name="byod_devices", type="Int", value=2, mutable=True),
        ],
        rules=rules,
    )
    out_s = run_z3_ast_verification(ast=ast_sat, as_of_date="2026-12-10")
    assert out_s.request_status == "SAT"
    assert out_s.analysis.feasible_retention_range is not None
    assert out_s.analysis.feasible_retention_range.max == 24


def test_authority_hierarchy_temporal_validity_and_defeasible_waiver():
    """Meta-rules: INFORMAL cannot override OFFICIAL; expired waiver invalid; valid FORMAL_WAIVER branches."""
    ast = UnifiedConstraintAST(
        variables=[
            ASTVariable(name="duration_days", type="Int", value=150, mutable=True, role="primary_limit"),
            ASTVariable(name="has_prereq", type="Bool", value=None, mutable=False, role="unknown_condition"),
        ],
        rules=[
            ASTRule(
                id="r_base_cap",
                doc_id="POL-BASE",
                clause="제2조 ①",
                authority="OFFICIAL",
                expr=ASTNode(op="<=", args=[_var("duration_days"), _c(120)]),
            ),
            # Informal directive trying to override official rule -> MUST be blocked
            ASTRule(
                id="r_informal_ok",
                doc_id="MSG-EMAIL-009",
                clause="메일 지시",
                authority="INFORMAL",
                overrides=["r_base_cap"],
                expr=ASTNode(op="<=", args=[_var("duration_days"), _c(365)]),
            ),
            # Expired formal waiver -> MUST be auto-invalidated
            ASTRule(
                id="r_expired_waiver",
                doc_id="APR-OLD",
                clause="과거 예외",
                authority="FORMAL_WAIVER",
                valid_until="2025-12-31",
                overrides=["r_base_cap"],
                expr=ASTNode(op="<=", args=[_var("duration_days"), _c(365)]),
            ),
            # Valid formal waiver conditional on unknown boolean -> MUST produce 2 branches
            ASTRule(
                id="r_valid_waiver",
                doc_id="APR-NEW",
                clause="제3조 ①",
                authority="FORMAL_WAIVER",
                valid_until="2026-12-31",
                when=_var("has_prereq"),
                overrides=["r_base_cap"],
                expr=ASTNode(op="<=", args=[_var("duration_days"), _c(180)]),
            ),
        ],
    )
    out = run_z3_ast_verification(ast=ast, as_of_date="2026-12-10")
    assert out.request_status == "UNSAT"  # Base conservative (has_prereq=False)
    assert len(out.informal_directives_blocked) == 1
    assert len(out.expired_waivers) == 1
    assert len(out.analysis.branches) == 2
    b_false = next(b for b in out.analysis.branches if b.assumption == {"has_prereq": False})
    b_true = next(b for b in out.analysis.branches if b.assumption == {"has_prereq": True})
    assert b_false.feasible_retention_range is not None and b_false.feasible_retention_range.max == 120
    assert b_true.feasible_retention_range is not None and b_true.feasible_retention_range.max == 180


def test_compile_error_triggers_clean_exception():
    """Undeclared variable raises ASTCompileError (driving the 1-pass Self-Repair loop)."""
    bad_ast = UnifiedConstraintAST(
        variables=[ASTVariable(name="x", type="Int", value=10)],
        rules=[
            ASTRule(
                id="r_bad",
                doc_id="POL-X",
                clause="제1조",
                authority="OFFICIAL",
                expr=ASTNode(op="<=", args=[_var("undeclared_var"), _c(5)]),
            )
        ],
    )
    with pytest.raises(ASTCompileError):
        run_z3_ast_verification(ast=bad_ast, as_of_date="2026-12-10")


def test_zero_hardcoding_and_no_eval_scan():
    """Verify backend contains zero scenario/person/domain hardcoding and zero builtin eval()/exec() calls."""
    import ast as py_ast

    backend_dir = Path(__file__).resolve().parent.parent
    forbidden = [
        "Project Alpha",
        "김 부장",
        "김태훈",
        "8640000",
        "15600000",
        "10200000",
        "EX-2025-04",
        "EX-2026-09",
    ]
    for py_file in backend_dir.glob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in content, f"Forbidden token {token!r} found in {py_file.name}"
        tree = py_ast.parse(content, filename=str(py_file))
        for node in py_ast.walk(tree):
            if isinstance(node, py_ast.Call) and isinstance(node.func, py_ast.Name):
                assert node.func.id not in ("eval", "exec"), f"Forbidden builtin {node.func.id}() in {py_file.name}"
