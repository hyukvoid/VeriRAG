"""VeriRAG v2.1 Hard-Mode Adversarial End-to-End Test Suite (TC-01 .. TC-08, TC-10).

Tests every layer under realistic attack, edge-case, concurrency, and real-process conditions:
- TC-01: Infix Parser & Z3 Compiler Security Fuzzing (AST injection, div-by-zero, type mismatch, deep nesting)
- TC-02: Multi-Tier Piecewise Cliff Counterfactual + Expired Waiver + Informal Override
- TC-03: Adversarial Loophole Auditor — Multi-Variable Exploit Synthesis & Cross-Verification
- TC-04: Formal Policy Linter — Indirect 4-Hop Contradiction (UNSAT Core), Dead Rule, Transitive Redundancy
- TC-05: Tamper-Proof @guardrail Python SDK — Sync/Async + Negative-Value Evasion + Missing Params
- TC-06: Real MCP stdio Subprocess End-to-End JSON-RPC 2.0 Protocol Test
- TC-07: FastAPI HTTP E2E — BYOK Concurrency Isolation, Zero Secret Leakage & Body Size Guard
- TC-08: Document Ingestion (2-Page PDF, Corrupt PDF, Bad Ext, 403 Base Protection, Full Delete Re-Index)
- TC-10: Frontend Globalized Source Scan & CLI Exit Code Gate
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from backend.config import PROJECT_ROOT, RUNTIME_LOG_DIR
from backend.expr_parser import ExprParseError, parse_infix_expr
from backend.guardrail import GuardrailViolationError, guardrail
from backend.llm_client import LLMClient, reset_request_llm_override, set_request_llm_override
from backend.main import app, lifespan
from backend.mcp_server import enforce_policy, verify_constraints
from backend.models import ASTRule, ASTVariable
from backend.policy_audit import audit_policy_loopholes, lint_policy_pack, lint_rules
from backend.policy_pack import evaluate_policy_pack, load_policy_pack
from backend.retriever import LocalBM25Retriever


# ============================================================================
# Helper: Pure-Python Valid 2-Page PDF Builder (readable by pypdf.PdfReader)
# ============================================================================

def _build_two_page_pdf(page1_text: str, page2_text: str) -> bytes:
    """Construct a valid minimal PDF 1.4 with two pages of extractable ASCII text."""
    def _esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    s1 = f"BT /F1 12 Tf 50 750 Td ({_esc(page1_text)}) Tj ET".encode("ascii")
    s2 = f"BT /F1 12 Tf 50 750 Td ({_esc(page2_text)}) Tj ET".encode("ascii")

    objs: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 7 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 7 0 R >> >> /Contents 6 0 R >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(s1)} >>\nstream\n".encode("ascii") + s1 + b"\nendstream\nendobj\n",
        f"6 0 obj\n<< /Length {len(s2)} >>\nstream\n".encode("ascii") + s2 + b"\nendstream\nendobj\n",
        b"7 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


# ============================================================================
# TC-01: Infix Parser & Z3 Compiler Security Fuzzing
# ============================================================================

def test_tc01_infix_security_fuzzing_and_type_boundaries():
    # 1. Code injection payloads MUST all be rejected deterministically
    injection_payloads = [
        "__import__('os').system('whoami')",
        "().__class__.__base__.__subclasses__()",
        "open('.env').read()",
        "(lambda x: x + 1)(5)",
        "eval('1 + 1')",
        "exec('import os')",
        "x.secret_attr == 1",
        "sum(a=1, b=2)",
        "[x for x in range(10)]",
        "__builtins__",
    ]
    for payload in injection_payloads:
        with pytest.raises(ExprParseError):
            parse_infix_expr(payload)

    # 2. Deeply nested parentheses + 4-way chained inequality should parse cleanly
    deep = "(" * 25 + "a + b" + ")" * 25 + " <= 100"
    parsed_deep = parse_infix_expr(deep)
    assert parsed_deep["op"] == "<="

    chained = parse_infix_expr("0 <= a < b <= c")
    assert chained["op"] == "and"
    assert len(chained["args"]) == 3

    # 3. Division by zero, Int-vs-String mismatch, and undeclared variable -> clean Z3_COMPILE_ERROR (no crash)
    res_div0 = verify_constraints(
        variables=[{"name": "x", "type": "Int", "value": 10}],
        rules=[{"id": "DIV0", "doc_id": "T", "clause": "§1", "expr": "x / 0 == 1"}],
        verify_quotes=False,
    )
    assert res_div0["ok"] is False
    assert res_div0["error_code"] == "Z3_COMPILE_ERROR"

    res_sort = verify_constraints(
        variables=[{"name": "age", "type": "Int", "value": 25}],
        rules=[{"id": "BAD_SORT", "doc_id": "T", "clause": "§1", "expr": "age == 'twenty_five'"}],
        verify_quotes=False,
    )
    assert res_sort["ok"] is False
    assert res_sort["error_code"] == "Z3_COMPILE_ERROR"

    res_undecl = verify_constraints(
        variables=[{"name": "x", "type": "Int", "value": 10}],
        rules=[{"id": "UNDECL", "doc_id": "T", "clause": "§1", "expr": "ghost_var <= 50"}],
        verify_quotes=False,
    )
    assert res_undecl["ok"] is False
    assert res_undecl["error_code"] == "Z3_COMPILE_ERROR"


# ============================================================================
# TC-02: Piecewise Non-Linear Cliff + Expired Waiver + Informal Override
# ============================================================================

def test_tc02_piecewise_cliff_expired_waiver_and_informal_override():
    res = verify_constraints(
        variables=[
            {"name": "deposit", "type": "Int", "value": 60_000_000, "mutable": True, "role": "primary_limit"},
            {"name": "monthly_rent", "type": "Int", "value": 450_000, "mutable": False},
            {"name": "effective_rent", "type": "Real", "value": None, "mutable": False, "provenance": "derived", "role": "primary_cost"},
        ],
        rules=[
            {
                "id": "DOMAIN",
                "doc_id": "POL-CLIFF",
                "clause": "§0",
                "authority": "OFFICIAL",
                "expr": "deposit >= 0",
            },
            {
                "id": "THREE_TIER_CLIFF_RATE",
                "doc_id": "POL-CLIFF",
                "clause": "§1 (3-Tier Piecewise Conversion Rate)",
                "authority": "OFFICIAL",
                "expr": "effective_rent == monthly_rent + ite(deposit <= 50000000, deposit * 0.048 / 12, ite(deposit <= 100000000, deposit * 0.06 / 12, deposit * 0.08 / 12))",
            },
            {
                "id": "RENT_CAP_700K",
                "doc_id": "POL-CLIFF",
                "clause": "§2 (700k Cap)",
                "authority": "OFFICIAL",
                "expr": "effective_rent <= 700000",
            },
            {
                "id": "EXPIRED_WAIVER_2025",
                "doc_id": "APR-OLD-2025",
                "clause": "2025 Expired Cap Waiver",
                "authority": "FORMAL_WAIVER",
                "valid_until": "2025-12-31",
                "overrides": ["RENT_CAP_700K"],
                "expr": "effective_rent <= 900000",
            },
            {
                "id": "INFORMAL_CHAT_CLAIM",
                "doc_id": "MSG-CHAT-999",
                "clause": "Messenger Override Claim",
                "authority": "INFORMAL",
                "expr": "effective_rent <= 1000000",
            },
        ],
        as_of_date="2026-12-11",
        verify_quotes=False,
    )
    assert res["ok"] is True
    assert res["z3_status"] == "UNSAT"
    assert res["verdict"] == "REJECTED"
    assert len(res["expired_waivers_ignored"]) == 1
    assert res["expired_waivers_ignored"][0]["id"] == "EXPIRED_WAIVER_2025"
    assert len(res["informal_directives_blocked"]) == 1
    assert res["informal_directives_blocked"][0]["id"] == "INFORMAL_CHAT_CLAIM"
    # Jumping across the 6.0% -> 4.8% cliff: at 50M, 450k + 50M*0.048/12 = 650k <= 700k!
    # At 50,000,001, 450k + 50M*0.06/12 = 700,000.005 > 700k -> exact max MUST be 50,000,000!
    assert res["feasible_range"]["max"] == 50_000_000
    assert res["counterfactual"]["available"] is True
    assert "deposit" in (res["counterfactual"]["suggested_change"] or "")
    assert "monthly_rent" not in (res["counterfactual"]["suggested_change"] or "")


# ============================================================================
# TC-03: Adversarial Loophole Auditor — Exploit Synthesis & Cross-Verification
# ============================================================================

def test_tc03_adversarial_loophole_cross_verified_against_policy_evaluator():
    buggy_path = PROJECT_ROOT / "examples" / "ecommerce_promo_buggy.yaml"
    pack = load_policy_pack(buggy_path)

    # 1. Rules are internally consistent (lint passes!)
    lint_res = lint_policy_pack(pack)
    assert lint_res["consistent"] is True

    # 2. Audit finds a real exploit counterexample
    audit_res = audit_policy_loopholes(pack)
    assert audit_res["all_safe"] is False
    assert audit_res["loopholes_found"] == 1
    cex = audit_res["results"][0]["exploit_counterexample"]
    assert cex is not None

    # 3. Cross-verification: plug the synthesized exploit back into evaluate_policy_pack()
    #    It MUST genuinely satisfy ALL 6 policy rules (allow == True) while breaking the invariant!
    eval_res = evaluate_policy_pack(
        pack,
        action_params={
            "referral_credit": cex["referral_credit"],
            "partial_refund": cex["partial_refund"],
        },
        context_params={
            "order_subtotal": cex["order_subtotal"],
            "is_vip": cex["is_vip"],
            "has_promo_code": cex["has_promo_code"],
        },
    )
    assert eval_res["allow"] is True, f"Exploit counterexample failed policy check: {eval_res}"
    total_payout = (
        float(cex["vip_discount"])
        + float(cex["promo_discount"])
        + int(cex["referral_credit"])
        + int(cex["partial_refund"])
    )
    assert total_payout > int(cex["order_subtotal"])


# ============================================================================
# TC-04: Formal Policy Linter — 4-Hop Indirect Contradiction, Dead & Redundant
# ============================================================================

def test_tc04_policy_linter_indirect_contradiction_dead_and_redundant():
    # 4a. 4-hop indirect contradiction buried among 5 unrelated noise rules
    vars_4a = [
        ASTVariable(name="a", type="Bool"),
        ASTVariable(name="b", type="Bool"),
        ASTVariable(name="c", type="Bool"),
        ASTVariable(name="x", type="Int"),
        ASTVariable(name="noise_1", type="Int"),
        ASTVariable(name="noise_2", type="Int"),
    ]
    rules_4a = [
        ASTRule(id="FORCE_A", clause="§1", expr="a == True"),
        ASTRule(id="HOP_1", clause="§2", expr="implies(a, b)"),
        ASTRule(id="HOP_2", clause="§3", expr="implies(b, c)"),
        ASTRule(id="HOP_3", clause="§4", expr="implies(c, x >= 200)"),
        ASTRule(id="CAP_X", clause="§5", expr="x <= 100"),
        # 5 unrelated noise rules
        ASTRule(id="NOISE_1", clause="N1", expr="noise_1 >= 0"),
        ASTRule(id="NOISE_2", clause="N2", expr="noise_1 <= 500"),
        ASTRule(id="NOISE_3", clause="N3", expr="noise_2 >= 10"),
        ASTRule(id="NOISE_4", clause="N4", expr="noise_2 <= 999"),
        ASTRule(id="NOISE_5", clause="N5", expr="noise_1 + noise_2 <= 2000"),
    ]
    res_4a = lint_rules(vars_4a, rules_4a)
    assert res_4a["consistent"] is False
    core_ids = {c["rule_id"] for c in res_4a["contradictions"]}
    assert core_ids == {"FORCE_A", "HOP_1", "HOP_2", "HOP_3", "CAP_X"}
    assert not any(rid.startswith("NOISE_") for rid in core_ids)

    # 4b. Dead rule + transitive redundant rule
    vars_4b = [
        ASTVariable(name="score", type="Int"),
        ASTVariable(name="bonus", type="Int"),
        ASTVariable(name="flag", type="Bool"),
    ]
    rules_4b = [
        ASTRule(id="SCORE_FLOOR", clause="§1", expr="score >= 100"),
        ASTRule(id="BONUS_FLOOR", clause="§2", expr="bonus >= 50"),
        ASTRule(id="TRANSITIVE_REDUNDANT", clause="§3", expr="score + bonus >= 120"),
        ASTRule(id="DEAD_BRANCH", clause="§4", when="score < 50", expr="flag == True"),
    ]
    res_4b = lint_rules(vars_4b, rules_4b)
    assert res_4b["consistent"] is True
    assert any(r["rule_id"] == "TRANSITIVE_REDUNDANT" for r in res_4b["redundant_rules"])
    assert any(r["rule_id"] == "DEAD_BRANCH" for r in res_4b["dead_rules"])


# ============================================================================
# TC-05: Tamper-Proof @guardrail SDK — Sync/Async + Negative/Missing Evasion
# ============================================================================

def test_tc05_guardrail_sdk_sync_async_and_evasion_attacks():
    side_effects = {"refund": 0, "deploy": 0}

    @guardrail(
        "stripe_refund_guardrail",
        context_fn=lambda a: {
            "refunded_today": 40000,
            "days_since_delivery": 3,
            "is_opened": False,
            "manager_approved": False,
        },
    )
    def issue_refund(requested_refund: int, coupon_amount: int = 0):
        side_effects["refund"] += 1
        return "OK"

    # 1. Negative-value evasion attack (-10000 to cheat cumulative sum) -> BLOCKED
    with pytest.raises(GuardrailViolationError):
        issue_refund(requested_refund=-10000, coupon_amount=5000)
    assert side_effects["refund"] == 0

    # 2. Split-refund attack (40k + 15k = 55k > 50k) -> BLOCKED
    with pytest.raises(GuardrailViolationError):
        issue_refund(requested_refund=15000, coupon_amount=0)
    assert side_effects["refund"] == 0

    # 3. Missing required context parameter -> Fail-Closed BLOCKED
    @guardrail("stripe_refund_guardrail", context_fn=lambda a: {"refunded_today": 0})
    def incomplete_ctx_refund(requested_refund: int, coupon_amount: int = 0):
        side_effects["refund"] += 1
        return "OK"

    with pytest.raises(GuardrailViolationError) as exc_miss:
        incomplete_ctx_refund(requested_refund=1000, coupon_amount=0)
    assert exc_miss.value.result["verdict"] == "INDETERMINATE"
    assert side_effects["refund"] == 0

    # 4. Async tool guardrail (prod deploy during Friday freeze) -> BLOCKED before body executes
    @guardrail(
        "prod_deploy_guardrail",
        context_fn=lambda a: {
            "environment": "prod",
            "has_db_migration": False,
            "is_friday_freeze": True,
            "incident_override": False,
        },
    )
    async def deploy_prod(test_coverage_pct: int, critical_cves: int, dba_approved: bool = False):
        side_effects["deploy"] += 1
        return "DEPLOYED"

    with pytest.raises(GuardrailViolationError):
        asyncio.run(deploy_prod(test_coverage_pct=95, critical_cves=0))
    assert side_effects["deploy"] == 0

    # 5. Valid safe refund passes cleanly
    assert issue_refund(requested_refund=10000, coupon_amount=0) == "OK"
    assert side_effects["refund"] == 1


# ============================================================================
# TC-06: Real MCP stdio Subprocess End-to-End JSON-RPC 2.0 Protocol Test
# ============================================================================

def test_tc06_real_mcp_stdio_subprocess_jsonrpc_roundtrip():
    proc = subprocess.Popen(
        [sys.executable, "-m", "backend.mcp_server", "--transport", "stdio"],
        cwd=str(PROJECT_ROOT),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    assert proc.stdin is not None and proc.stdout is not None

    def _send(msg: dict[str, Any]) -> None:
        proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        proc.stdin.flush()

    def _recv() -> dict[str, Any]:
        line = proc.stdout.readline()
        assert line, f"MCP stdio EOF! stderr={proc.stderr.read() if proc.stderr else ''}"
        # Strict check: stdout must NEVER be polluted by stray print() output
        return json.loads(line)

    try:
        # 1. MCP Initialize handshake
        _send({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "verirag-e2e-test", "version": "1.0.0"},
            },
        })
        init_resp = _recv()
        assert init_resp["jsonrpc"] == "2.0"
        assert init_resp["id"] == 1
        assert "result" in init_resp

        _send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})

        # 2. tools/list -> assert all 11 tools present
        _send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        list_resp = _recv()
        tool_names = {t["name"] for t in list_resp["result"]["tools"]}
        assert len(tool_names) >= 11
        assert {"enforce_policy", "lint_policy", "audit_loopholes", "verify_constraints"}.issubset(tool_names)

        # 3. tools/call -> enforce_policy (blocked split refund)
        _send({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "enforce_policy",
                "arguments": {
                    "policy_id": "stripe_refund_guardrail",
                    "action_params": {"requested_refund": 35000, "coupon_amount": 0},
                    "context_params": {
                        "refunded_today": 30000,
                        "days_since_delivery": 5,
                        "is_opened": False,
                        "manager_approved": False,
                    },
                },
            },
        })
        call3 = _recv()
        payload3 = json.loads(call3["result"]["content"][0]["text"])
        assert payload3["allow"] is False
        assert payload3["z3_status"] == "UNSAT"

        # 4. tools/call -> verify_constraints with all null values (vacuous SAT fail-closed guard)
        _send({
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "verify_constraints",
                "arguments": {
                    "variables": [{"name": "amount", "type": "Int", "value": None, "role": "primary_limit"}],
                    "rules": [{"id": "R1", "doc_id": "T", "clause": "§1", "expr": "amount <= 50000"}],
                    "verify_quotes": False,
                },
            },
        })
        call4 = _recv()
        payload4 = json.loads(call4["result"]["content"][0]["text"])
        assert payload4["verdict"] == "INDETERMINATE"
    finally:
        proc.stdin.close()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


# ============================================================================
# TC-07: FastAPI HTTP E2E — BYOK Concurrency Isolation & Zero Secret Leakage
# ============================================================================

def test_tc07_byok_concurrency_isolation_zero_secret_leak_and_body_limit():
    async def _run():
        # 1. Concurrent ContextVar isolation across 10 simultaneous tasks
        client = LLMClient()

        async def _worker(idx: int) -> tuple[str, str]:
            key = f"sk-canary-worker-{idx}"
            tok = set_request_llm_override(
                base_url=f"http://127.0.0.1:19999/v1",
                api_key=key,
                model=f"model-{idx}",
            )
            try:
                await asyncio.sleep(0.01 * ((idx % 3) + 1))
                _, eff_key, eff_chain = client._effective_config()
                return eff_key, eff_chain[0]
            finally:
                reset_request_llm_override(tok)

        results = await asyncio.gather(*[_worker(i) for i in range(10)])
        for i, (k, m) in enumerate(results):
            assert k == f"sk-canary-worker-{i}"
            assert m == f"model-{i}"

        # 2. HTTP ASGI test: secret canary never leaks in response or extract.log + 16KB limit enforced
        canary = "sk-secret-canary-99999-never-leak"
        async with lifespan(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as ac:
                r_health = await ac.get(
                    "/api/health",
                    headers={
                        "X-LLM-Base-URL": "http://127.0.0.1:19999/v1",
                        "X-LLM-API-Key": canary,
                        "X-LLM-Model": "canary-model",
                    },
                )
                assert r_health.status_code == 200
                assert canary not in r_health.text
                body_h = r_health.json()
                assert body_h["llm"]["primary_model"] == "canary-model"
                assert body_h["llm"]["ok"] is False

                # Oversized >16KB body on /api/verify -> 400 INVALID_INPUT
                huge_query = "A" * 20_000
                r_big = await ac.post("/api/verify", json={"query": huge_query})
                assert r_big.status_code == 400
                assert r_big.json()["error"]["code"] == "INVALID_INPUT"

        log_file = RUNTIME_LOG_DIR / "extract.log"
        if log_file.exists():
            assert canary not in log_file.read_text(encoding="utf-8", errors="ignore")

    asyncio.run(_run())


# ============================================================================
# TC-08: Document Upload (2-Page PDF, Corrupt PDF, Bad Ext), 403 Base, Delete
# ============================================================================

def test_tc08_pdf_upload_corrupt_rejection_base_protection_and_delete_reindex():
    async def _run():
        pdf_bytes = _build_two_page_pdf(
            "Hardware Loan Policy Section 1: Employees may borrow at most 3 laptops simultaneously.",
            "Hardware Loan Policy Section 2: Security deposit is 500 USD per extra workstation.",
        )
        uploaded_doc_id = None
        async with lifespan(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as ac:
                try:
                    # 1. Valid 2-page PDF upload
                    r_up = await ac.post(
                        "/api/policies/upload",
                        files={"file": ("hardware_loan_e2e.pdf", pdf_bytes, "application/pdf")},
                        data={"authority_tier": "OFFICIAL_POLICY"},
                    )
                    assert r_up.status_code == 200, r_up.text
                    up_data = r_up.json()
                    uploaded_doc_id = up_data["doc_id"]
                    assert up_data["index_ok"] is True

                    # Read back extracted markdown content
                    r_cnt = await ac.get(f"/api/policies/{uploaded_doc_id}/content")
                    assert r_cnt.status_code == 200
                    assert "borrow at most 3 laptops" in r_cnt.json()["content"]
                    assert "500 USD per extra workstation" in r_cnt.json()["content"]

                    # Verify immediately retrievable by BM25
                    retriever = LocalBM25Retriever()
                    hits = retriever.search_sync("borrow at most 3 laptops workstation 500 USD", top_k=3)
                    assert any(h.doc_id == uploaded_doc_id for h in hits)

                    # 2. Corrupt PDF, empty file, disallowed extension, invalid tier -> 400 INVALID_INPUT
                    r_corrupt = await ac.post(
                        "/api/policies/upload",
                        files={"file": ("broken.pdf", b"%PDF-1.4-CORRUPT-GARBAGE", "application/pdf")},
                    )
                    assert r_corrupt.status_code == 400
                    assert r_corrupt.json()["error"]["code"] == "INVALID_INPUT"

                    r_ext = await ac.post(
                        "/api/policies/upload",
                        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
                    )
                    assert r_ext.status_code == 400
                    assert r_ext.json()["error"]["code"] == "INVALID_INPUT"

                    r_tier = await ac.post(
                        "/api/policies/upload",
                        files={"file": ("ok.md", b"# Hello\n", "text/markdown")},
                        data={"authority_tier": "SUPER_ADMIN"},
                    )
                    assert r_tier.status_code == 400

                    # 3. Protected base corpus doc deletion -> 403
                    r_base_del = await ac.delete("/api/policies/POL-AGT-005")
                    assert r_base_del.status_code == 403

                    # 4. Delete uploaded PDF -> removed from disk, manifest, and BM25 index
                    r_del = await ac.delete(f"/api/policies/{uploaded_doc_id}")
                    assert r_del.status_code == 200
                    assert r_del.json()["deleted"] is True
                    deleted_id = uploaded_doc_id
                    uploaded_doc_id = None

                    r_gone = await ac.get(f"/api/policies/{deleted_id}/content")
                    assert r_gone.status_code == 404

                    retriever2 = LocalBM25Retriever()
                    hits_after = retriever2.search_sync("borrow at most 3 laptops workstation 500 USD", top_k=5)
                    assert not any(h.doc_id == deleted_id for h in hits_after)
                finally:
                    if uploaded_doc_id:
                        await ac.delete(f"/api/policies/{uploaded_doc_id}")

    asyncio.run(_run())


# ============================================================================
# TC-10: Frontend Globalized Source Scan & CLI Exit Code Gate
# ============================================================================

def test_tc10_frontend_globalization_and_cli_exit_codes():
    # 1. Zero leftover AutoRAG display strings or KakaoTalk references in frontend UI components
    fe_src = PROJECT_ROOT / "frontend" / "src"
    for f in fe_src.glob("*.tsx"):
        txt = f.read_text(encoding="utf-8")
        assert "카카오" not in txt, f"Found KakaoTalk reference in {f.name}"
        assert "카톡" not in txt, f"Found KakaoTalk shorthand in {f.name}"
        assert "AutoRAG 인덱싱" not in txt, f"Found leftover AutoRAG UI text in {f.name}"

    # 2. CLI exit codes: 0 on safe production policies, 1 on buggy promo policy
    cli_bin = [sys.executable, "-m", "backend.cli"]
    for safe_pol in [
        "policies/stripe_refund_guardrail.yaml",
        "policies/prod_deploy_guardrail.yaml",
        "policies/saas_pricing_optimizer.yaml",
    ]:
        r_lint = subprocess.run(cli_bin + ["lint", safe_pol], cwd=str(PROJECT_ROOT), capture_output=True, text=True)
        assert r_lint.returncode == 0, r_lint.stdout + r_lint.stderr
        r_audit = subprocess.run(cli_bin + ["audit", safe_pol], cwd=str(PROJECT_ROOT), capture_output=True, text=True)
        assert r_audit.returncode == 0, r_audit.stdout + r_audit.stderr

    r_buggy = subprocess.run(
        cli_bin + ["audit", "examples/ecommerce_promo_buggy.yaml"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
    )
    assert r_buggy.returncode == 1
    assert "LOOPHOLE FOUND" in r_buggy.stdout
