"""Tests for VeriRAG v2.1:
- Safe Infix Expression Parser (zero eval())
- Immutable YAML Policy Packs & Python @guardrail SDK
- Z3 Policy Contradiction Linter (UNSAT Core, dead rules, redundant rules)
- Z3 Adversarial Loophole Auditor (PROVEN_SAFE vs LOOPHOLE_FOUND counterexample)
- MCP server tool discovery for all v2.1 tools
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.expr_parser import ExprParseError, parse_infix_expr
from backend.guardrail import Guardrail, GuardrailViolationError, guardrail
from backend.mcp_server import (
    audit_loopholes as mcp_audit_loopholes,
    enforce_policy as mcp_enforce_policy,
    lint_policy as mcp_lint_policy,
    list_policy_packs as mcp_list_policy_packs,
    mcp,
    verify_constraints,
)
from backend.policy_audit import audit_loopholes, audit_policy_loopholes, lint_policy_pack, lint_rules
from backend.policy_pack import PolicyInvariant, load_policy_pack
from backend.models import ASTRule, ASTVariable


def test_infix_parser_arithmetic_chained_comparisons_and_security():
    # Chained comparison + boolean + `in` operator
    ast_chain = parse_infix_expr("19 <= age <= 34 and region in ('US', 'EU')")
    assert ast_chain["op"] == "and"

    # implies + ite + sum
    ast_fn = parse_infix_expr("implies(is_annual, sum(a, b) <= ite(vip, 200, 100))")
    assert ast_fn["op"] == "implies"

    # Security: reject eval / __import__ / attribute access / lambda
    for bad in [
        "__import__('os').system('echo pwn')",
        "x.__class__",
        "open('/etc/passwd')",
        "(lambda x: x)(1)",
        "eval('1+1')",
    ]:
        with pytest.raises(ExprParseError):
            parse_infix_expr(bad)


def test_verify_constraints_with_infix_strings():
    res = verify_constraints(
        variables=[
            {"name": "deposit", "type": "Int", "value": 60000000, "mutable": True, "role": "primary_limit"},
            {"name": "monthly_rent", "type": "Int", "value": 450000, "mutable": False},
        ],
        rules=[
            {
                "id": "CONVERTED_RENT_CAP",
                "doc_id": "POL-HSG-001",
                "clause": "제3조",
                "expr": "monthly_rent + (deposit * 0.06 / 12) <= 700000",
            },
            {
                "id": "MIN_DEPOSIT",
                "doc_id": "POL-HSG-001",
                "clause": "제1조",
                "expr": "deposit >= 0",
            },
        ],
        verify_quotes=False,
    )
    assert res["ok"] is True
    assert res["z3_status"] == "UNSAT"
    assert res["verdict"] == "REJECTED"
    assert res["feasible_range"]["max"] == 50000000
    assert res["counterfactual"]["available"] is True


def test_immutable_yaml_policy_packs_and_guardrail_decorator():
    packs = mcp_list_policy_packs()
    assert packs["count"] >= 3
    ids = {p["policy_id"] for p in packs["policy_packs"]}
    assert {"stripe_refund_guardrail", "prod_deploy_guardrail", "saas_pricing_optimizer"}.issubset(ids)

    # 1. MCP enforce_policy blocks split refund + opened item violation
    blocked = mcp_enforce_policy(
        policy_id="stripe_refund_guardrail",
        action_params={"requested_refund": 35000, "coupon_amount": 5000},
        context_params={
            "refunded_today": 30000,
            "days_since_delivery": 5,
            "is_opened": True,
            "manager_approved": False,
        },
    )
    assert blocked["ok"] is True
    assert blocked["allow"] is False
    assert blocked["z3_status"] == "UNSAT"
    assert len(blocked["violated_rules"]) >= 1
    assert blocked["safe_alternative"]["available"] is True

    # 2. Python @guardrail decorator blocks execution before function body runs
    executed = {"called": False}

    @guardrail(
        "prod_deploy_guardrail",
        context_fn=lambda args: {
            "environment": "prod",
            "has_db_migration": True,
            "is_friday_freeze": False,
            "incident_override": False,
        },
    )
    def deploy_release(test_coverage_pct: int, critical_cves: int, dba_approved: bool):
        executed["called"] = True
        return "DEPLOYED"

    with pytest.raises(GuardrailViolationError) as exc_info:
        deploy_release(test_coverage_pct=92, critical_cves=0, dba_approved=False)
    assert executed["called"] is False
    assert "prod_deploy_guardrail" in str(exc_info.value)

    # Valid call passes Z3 and executes function body
    assert deploy_release(test_coverage_pct=92, critical_cves=0, dba_approved=True) == "DEPLOYED"
    assert executed["called"] is True


def test_policy_linter_detects_contradiction_dead_and_redundant_rules():
    # 1. Clean production packs should be consistent
    res_clean = mcp_lint_policy(policy_id="prod_deploy_guardrail")
    assert res_clean["ok"] is True
    assert res_clean["consistent"] is True
    assert res_clean["contradictions"] == []

    # 2. Contradictory rules -> UNSAT Core detected
    res_conflict = mcp_lint_policy(
        variables=[{"name": "days", "type": "Int"}],
        rules=[
            {"id": "MIN_180", "clause": "Audit §1", "expr": "days >= 180"},
            {"id": "MAX_90", "clause": "Overseas §2", "expr": "days <= 90"},
        ],
    )
    assert res_conflict["ok"] is True
    assert res_conflict["consistent"] is False
    conflict_ids = {c["rule_id"] for c in res_conflict["contradictions"]}
    assert conflict_ids == {"MIN_180", "MAX_90"}

    # 3. Dead rule + redundant rule detection
    res_dead = lint_rules(
        variables=[
            ASTVariable(name="x", type="Int"),
            ASTVariable(name="flag", type="Bool"),
        ],
        rules=[
            ASTRule(id="R_BASE", clause="§1", expr="x >= 100"),
            ASTRule(id="R_REDUNDANT", clause="§2", expr="x >= 50"),
            ASTRule(id="R_DEAD", clause="§3", expr="implies(x < 10, flag == True)"),
        ],
    )
    assert res_dead["consistent"] is True
    assert any(r["rule_id"] == "R_REDUNDANT" for r in res_dead["redundant_rules"])
    assert any(r["rule_id"] == "R_DEAD" for r in res_dead["dead_rules"])


def test_adversarial_loophole_auditor_proves_safe_and_finds_exploits():
    # 1. prod_deploy_guardrail invariant is mathematically PROVEN_SAFE
    safe_res = mcp_audit_loopholes(policy_id="prod_deploy_guardrail")
    assert safe_res["ok"] is True
    assert safe_res["all_safe"] is True
    assert safe_res["loopholes_found"] == 0
    assert safe_res["results"][0]["status"] == "PROVEN_SAFE"

    # 2. stripe_refund_guardrail invariant (total exposure <= 50000) is PROVEN_SAFE
    #    WAIT — let's check! If refunded_today=25000, requested_refund=5000 (sum=30000), coupon=10000 -> total=40000 <= 50000!
    #    What if we audit a tighter invariant <= 35000? Z3 MUST synthesize a concrete exploit counterexample!
    exploit_res = mcp_audit_loopholes(
        policy_id="stripe_refund_guardrail",
        invariant_expr="implies(not manager_approved, refunded_today + requested_refund + coupon_amount <= 35000)",
    )
    assert exploit_res["ok"] is True
    assert exploit_res["loopholes_found"] >= 1
    cli_inv = [r for r in exploit_res["results"] if r["invariant_id"] == "CLI_INVARIANT"][0]
    assert cli_inv["status"] == "LOOPHOLE_FOUND"
    cex = cli_inv["exploit_counterexample"]
    assert cex["manager_approved"] is False
    assert cex["refunded_today"] + cex["requested_refund"] + cex["coupon_amount"] > 35000


def test_all_v21_mcp_tools_registered():
    res = mcp.list_tools()
    tools = asyncio.run(res) if asyncio.iscoroutine(res) else res
    names = {t.name for t in tools}
    assert {
        "list_policy_packs",
        "enforce_policy",
        "lint_policy",
        "audit_loopholes",
        "verify_constraints",
        "check_action_guardrail",
        "list_rule_documents",
        "search_rules",
        "read_rule_document",
        "add_rule_document",
        "remove_rule_document",
    }.issubset(names)


def test_byok_request_override_isolation():
    from backend.llm_client import LLMClient, reset_request_llm_override, set_request_llm_override

    client = LLMClient()
    default_cfg = client._effective_config()
    tok = set_request_llm_override(
        base_url="https://api.openai.com/v1/",
        api_key="sk-test-byok-only",
        model="gpt-4o-mini",
    )
    try:
        ov_url, ov_key, ov_chain = client._effective_config()
        assert ov_url == "https://api.openai.com/v1"
        assert ov_key == "sk-test-byok-only"
        assert ov_chain == ["gpt-4o-mini"]
    finally:
        reset_request_llm_override(tok)

    # Must cleanly revert after request ends (zero cross-request leak)
    assert client._effective_config() == default_cfg

