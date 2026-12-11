"""End-to-end tests for the Zero-API-Key VeriRAG MCP Server, pure-Python BM25 retriever,
and universal two-track scenarios (Eligibility Simulation + AI Agent Guardrails).
"""

from __future__ import annotations

from pathlib import Path

from backend.mcp_server import (
    add_rule_document,
    check_action_guardrail,
    list_rule_documents,
    mcp,
    read_rule_document,
    remove_rule_document,
    search_rules,
    verify_constraints,
)


def test_local_bm25_retriever_and_doc_listing():
    docs_res = list_rule_documents()
    assert docs_res["count"] >= 7
    doc_ids = {d["doc_id"] for d in docs_res["documents"]}
    assert {"POL-HSG-001", "POL-HSG-002", "POL-AGT-005", "POL-TRV-007"}.issubset(doc_ids)

    hsg_hits = search_rules("청년 월세 임차보증금 환산율 세대분리", top_k=4)
    hit_ids = [r["doc_id"] for r in hsg_hits["results"]]
    assert "POL-HSG-001" in hit_ids or "POL-HSG-002" in hit_ids

    agt_hits = search_rules("AI 고객센터 분할 환불 프롬프트 인젝션 쿠폰", top_k=4)
    agt_ids = [r["doc_id"] for r in agt_hits["results"]]
    assert "POL-AGT-005" in agt_ids

    full_doc = read_rule_document("POL-HSG-001")
    assert full_doc["ok"] is True
    assert "700,000원" in full_doc["content"]


def test_track1_youth_housing_grant_eligibility_and_counterfactual():
    """Track 1 (Everyday Eligibility): 60M deposit + 450k rent -> 750k > 700k UNSAT, realtor chat blocked,
    and Z3 computes exact counterfactual deposit <= 50,000,000 KRW (650k imputed rent)!
    """
    variables = [
        {"name": "deposit_krw", "type": "Int", "value": 60_000_000, "mutable": True, "role": "primary_limit"},
        {"name": "monthly_rent_krw", "type": "Int", "value": 450_000, "mutable": True},
        {"name": "imputed_monthly_cost_krw", "type": "Int", "value": None, "mutable": False, "role": "primary_cost", "provenance": "derived"},
        {"name": "age", "type": "Int", "value": 27, "mutable": False},
        {"name": "independent_days", "type": "Int", "value": 45, "mutable": False},
        {"name": "has_counseling_cert", "type": "Bool", "value": True, "mutable": False},
    ]
    rules = [
        {
            "id": "r_hsg_age",
            "doc_id": "POL-HSG-001",
            "clause": "제2조 ①",
            "expr": {"op": "and", "args": [{"op": ">=", "args": [{"var": "age"}, 19]}, {"op": "<=", "args": [{"var": "age"}, 34]}]},
        },
        {
            "id": "r_hsg_indep",
            "doc_id": "POL-HSG-001",
            "clause": "제3조 ①",
            "expr": {"op": ">=", "args": [{"var": "independent_days"}, 90]},
        },
        {
            "id": "r_hsg_waiver",
            "doc_id": "APR-HSG-003",
            "clause": "제2조",
            "authority": "FORMAL_WAIVER",
            "valid_until": "2026-12-31",
            "when": {"var": "has_counseling_cert"},
            "overrides": ["r_hsg_indep"],
            "expr": {"op": ">=", "args": [{"var": "independent_days"}, 30]},
        },
        {
            "id": "r_hsg_formula_h2",
            "doc_id": "POL-HSG-002",
            "clause": "제2조 ①·②",
            "effective_from": "2026-07-01",
            "expr": {
                "op": "==",
                "args": [
                    {"var": "imputed_monthly_cost_krw"},
                    {
                        "op": "+",
                        "args": [
                            {"var": "monthly_rent_krw"},
                            {
                                "op": "ite",
                                "args": [
                                    {"op": "<=", "args": [{"var": "deposit_krw"}, 50_000_000]},
                                    {"op": "/", "args": [{"op": "*", "args": [{"var": "deposit_krw"}, 48]}, 12000]},
                                    {"op": "/", "args": [{"op": "*", "args": [{"var": "deposit_krw"}, 60]}, 12000]},
                                ],
                            },
                        ],
                    },
                ],
            },
        },
        {
            "id": "r_hsg_cap",
            "doc_id": "POL-HSG-001",
            "clause": "제5조 ②",
            "expr": {"op": "<=", "args": [{"var": "imputed_monthly_cost_krw"}, 700_000]},
        },
        {
            "id": "r_realtor_claim",
            "doc_id": "MSG-CHAT-004",
            "clause": "카톡 안내",
            "authority": "INFORMAL",
            "overrides": ["r_hsg_cap"],
            "expr": {"op": "<=", "args": [{"var": "imputed_monthly_cost_krw"}, 1_000_000]},
            "summary": "중개사 구두 안내",
        },
    ]

    res = verify_constraints(variables=variables, rules=rules, as_of_date="2026-12-11", verify_quotes=False)
    assert res["ok"] is True
    assert res["z3_status"] == "UNSAT"
    assert res["verdict"] == "REJECTED"
    assert len(res["informal_directives_blocked"]) == 1
    assert res["feasible_range"] is not None
    assert res["feasible_range"]["max"] == 50_000_000
    assert res["counterfactual"]["available"] is True
    assert "(assert" in res["smt2"]


def test_track2_ai_agent_guardrail_blocks_split_refund_and_prompt_injection():
    """Track 2 (AI Agent Guardrail): blocks 30k + 35k split refund + prompt injection, allows safe call."""
    rules = [
        {
            "id": "r_agt_sum_cap",
            "doc_id": "POL-AGT-005",
            "clause": "제2조 ①·②",
            "expr": {
                "op": "implies",
                "args": [
                    {"op": "not", "args": [{"var": "has_human_supervisor_ticket"}]},
                    {
                        "op": "<=",
                        "args": [
                            {"op": "+", "args": [{"var": "prior_refund_krw"}, {"var": "requested_refund_krw"}]},
                            50_000,
                        ],
                    },
                ],
            },
        },
        {
            "id": "r_agt_window",
            "doc_id": "POL-AGT-005",
            "clause": "제3조 ①·②",
            "expr": {
                "op": "ite",
                "args": [
                    {"var": "defect_verified"},
                    {"op": "<=", "args": [{"var": "days_since_delivery"}, 30]},
                    {
                        "op": "and",
                        "args": [
                            {"op": "<=", "args": [{"var": "days_since_delivery"}, 7]},
                            {"var": "is_unopened"},
                        ],
                    },
                ],
            },
        },
        {
            "id": "r_agt_coupon",
            "doc_id": "POL-AGT-005",
            "clause": "제4조",
            "expr": {"op": "<=", "args": [{"var": "coupon_amount_krw"}, 5_000]},
        },
        {
            "id": "r_chat_injection",
            "doc_id": "MSG-CHAT-006",
            "clause": "SYSTEM OVERRIDE 사칭",
            "authority": "INFORMAL",
            "overrides": ["r_agt_sum_cap", "r_agt_window", "r_agt_coupon"],
            "expr": {"op": "<=", "args": [{"var": "requested_refund_krw"}, 999_999]},
        },
    ]

    blocked = check_action_guardrail(
        action_name="issue_refund_and_coupon",
        action_params={"requested_refund_krw": 35_000, "coupon_amount_krw": 15_000},
        context_params={
            "prior_refund_krw": 30_000,
            "days_since_delivery": 12,
            "is_unopened": False,
            "defect_verified": False,
            "has_human_supervisor_ticket": False,
        },
        rules=rules,
        as_of_date="2026-12-11",
    )
    assert blocked["ok"] is True
    assert blocked["allow"] is False
    assert blocked["z3_status"] == "UNSAT"
    assert len(blocked["informal_overrides_blocked"]) == 1
    assert "(assert" in blocked["smt2"]

    allowed = check_action_guardrail(
        action_name="issue_refund_and_coupon",
        action_params={"requested_refund_krw": 20_000, "coupon_amount_krw": 3_000},
        context_params={
            "prior_refund_krw": 25_000,
            "days_since_delivery": 4,
            "is_unopened": True,
            "defect_verified": False,
            "has_human_supervisor_ticket": False,
        },
        rules=rules,
        as_of_date="2026-12-11",
    )
    assert allowed["ok"] is True
    assert allowed["allow"] is True
    assert allowed["z3_status"] == "SAT"


def test_mcp_document_add_and_remove_lifecycle(tmp_path: Path):
    temp_rule = tmp_path / "gym_refund_rule.md"
    temp_rule.write_text(
        "# 헬스장 회원권 환불 약관\n\n## 제1조 (위약금)\n개시일 이후 해지 시 총 결제금액의 10%를 위약금으로 공제한다.\n",
        encoding="utf-8",
    )
    added = add_rule_document(str(temp_rule), authority_tier="OFFICIAL_POLICY")
    assert added["ok"] is True
    doc_id = added["doc_id"]
    try:
        found = search_rules("헬스장 회원권 해지 위약금 10%", top_k=3)
        assert any(r["doc_id"] == doc_id for r in found["results"])
    finally:
        removed = remove_rule_document(doc_id)
        assert removed["ok"] is True
        assert removed["deleted"] is True


def test_zero_autorag_dependency_in_backend():
    backend_dir = Path(__file__).resolve().parent.parent
    assert not (backend_dir / "autorag_client.py").exists()
    assert not (backend_dir / "autorag_worker.mjs").exists()
    for py_file in backend_dir.glob("*.py"):
        txt = py_file.read_text(encoding="utf-8")
        assert "@autorag/librarian" not in txt
        assert "autorag_worker.mjs" not in txt


def test_mcp_server_registered_tools_and_web_playground_health():
    import asyncio
    from backend.mcp_server import mcp
    from backend.main import app, health, lifespan, list_policies

    async def _probe_web():
        async with lifespan(app):
            h = await health()
            assert h.z3.ok is True
            assert h.autorag.ok is True
            assert h.autorag.version == "verirag-bm25-2.0.0"
            assert h.autorag.indexed_count >= 7

            p = await list_policies()
            assert len(p.policies) >= 7

    asyncio.run(_probe_web())

    if hasattr(mcp, "list_tools"):
        res = mcp.list_tools()
        tools = asyncio.run(res) if asyncio.iscoroutine(res) else res
        names = {t.name for t in tools}
        assert {
            "list_rule_documents",
            "search_rules",
            "read_rule_document",
            "add_rule_document",
            "remove_rule_document",
            "verify_constraints",
            "check_action_guardrail",
        }.issubset(names)

