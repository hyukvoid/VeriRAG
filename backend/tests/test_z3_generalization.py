"""Deterministic Z3 unit, authority-hierarchy, and anti-hardcoding generalization tests."""

from __future__ import annotations

from pathlib import Path

from backend.models import ValidatedFact, ValidatedRule
from backend.z3_engine import run_z3_verification


def _standard_policy_rules(include_waiver: bool = False) -> list[ValidatedRule]:
    rules = [
        ValidatedRule(
            tracking_id="r_ai_min",
            doc_id="POL-AIQ-005",
            title="AI Model Quality Policy",
            authority_tier="OFFICIAL_POLICY",
            approves_exceptions=False,
            evidence_id="ev_ai",
            quote_verified=True,
            rule_kind="min_retention",
            clause_id="제5조 ①",
            raw_quote="최소 60일 이상의 로그 보관",
            condition_flags=["is_ai_service"],
            threshold_days=60,
        ),
        ValidatedRule(
            tracking_id="r_fin_formula",
            doc_id="POL-FIN-003",
            title="Cloud Billing Policy",
            authority_tier="OFFICIAL_POLICY",
            approves_exceptions=False,
            evidence_id="ev_fin3",
            quote_verified=True,
            rule_kind="billing_formula",
            clause_id="제3조 ③",
            raw_quote="100만 건당 월 150만 원, 연간 약정 20% 할인, 크레딧 100만 원",
            storage_rate_krw_per_million=1_500_000,
            annual_discount_pct=20,
            base_credit_krw=1_000_000,
        ),
        ValidatedRule(
            tracking_id="r_fin_amend",
            doc_id="POL-FIN-004",
            title="Q2 Billing Amendment",
            authority_tier="OFFICIAL_POLICY",
            approves_exceptions=False,
            evidence_id="ev_fin4",
            quote_verified=True,
            rule_kind="billing_amendment",
            clause_id="제2조 ②",
            raw_quote="월간 단기 약정 크레딧 50만 원 축소",
            effective_from="2026-04-01",
            monthly_credit_krw=500_000,
            base_credit_krw=1_000_000,
            override_targets=["POL-FIN-003"],
        ),
        ValidatedRule(
            tracking_id="r_sec_audit",
            doc_id="POL-SEC-001",
            title="Security Audit Policy",
            authority_tier="OFFICIAL_POLICY",
            approves_exceptions=False,
            evidence_id="ev_sec",
            quote_verified=True,
            rule_kind="audit_threshold",
            clause_id="제8조 ①",
            raw_quote="실질 월 예산 1,000만 원 초과 시 자동 감사 대상",
            threshold_krw=10_000_000,
            operator="gt",
        ),
        ValidatedRule(
            tracking_id="r_sec_min180",
            doc_id="POL-SEC-001",
            title="Security Audit Policy",
            authority_tier="OFFICIAL_POLICY",
            approves_exceptions=False,
            evidence_id="ev_sec",
            quote_verified=True,
            rule_kind="min_retention",
            clause_id="제7조 ①",
            raw_quote="감사 대상 프로젝트는 최소 180일 보관",
            condition_flags=["is_audit_target"],
            threshold_days=180,
        ),
        ValidatedRule(
            tracking_id="r_sec_overseas",
            doc_id="POL-SEC-001",
            title="Security Audit Policy",
            authority_tier="OFFICIAL_POLICY",
            approves_exceptions=False,
            evidence_id="ev_sec",
            quote_verified=True,
            rule_kind="overseas_conditional_exception",
            clause_id="제4조 ②",
            raw_quote="100만 건 미만 또는 AES-256 적용 및 90일 이하 예외 허용",
            threshold_records=1_000_000,
            threshold_days=90,
        ),
        ValidatedRule(
            tracking_id="r_pii_max120",
            doc_id="POL-PII-002",
            title="PII Overseas Guideline",
            authority_tier="OFFICIAL_POLICY",
            approves_exceptions=False,
            evidence_id="ev_pii",
            quote_verified=True,
            rule_kind="max_retention",
            clause_id="제2조 ①",
            raw_quote="해외 리전 PII 로그는 최대 120일 초과 금지",
            condition_flags=["is_overseas_region", "has_pii"],
            threshold_days=120,
        ),
    ]
    if include_waiver:
        rules.append(
            ValidatedRule(
                tracking_id="r_waiver_180",
                doc_id="APR-CISO-EX2026-09",
                title="Formal CISO Waiver",
                authority_tier="FORMAL_WAIVER",
                approves_exceptions=True,
                evidence_id="ev_waiver",
                quote_verified=True,
                rule_kind="waiver_extension",
                clause_id="제3조 ①",
                raw_quote="국내 리전 동시 미러링 조건으로 최대 180일 유예",
                threshold_days=180,
                override_targets=["POL-SEC-001", "POL-PII-002"],
                effective_from="2026-05-15",
                valid_until="2026-12-31",
                requires_kr_mirroring=True,
                requires_formal_ciso_approval=True,
            )
        )
    return rules


def test_unknown_variant_a_low_budget_monthly_sat():
    """Unseen low-budget monthly query: 5M base + 20k/day * 75d * 1.5M/1M - 500k = 6,750,000 KRW -> SAT."""
    facts = [
        ValidatedFact(field="is_overseas_region", value=True, provenance="user_request"),
        ValidatedFact(field="is_annual_commitment", value=False, provenance="user_request"),
        ValidatedFact(field="requested_retention_days", value=75, provenance="user_request"),
        ValidatedFact(field="daily_records", value=20_000, provenance="user_request"),
        ValidatedFact(field="base_monthly_infra_krw", value=5_000_000, provenance="user_request"),
        ValidatedFact(field="has_pii", value=True, provenance="user_request"),
        ValidatedFact(field="is_encrypted", value=True, provenance="user_request"),
        ValidatedFact(field="is_ai_service", value=True, provenance="user_request"),
    ]
    out = run_z3_verification(facts=facts, rules=_standard_policy_rules(), as_of_date="2026-12-10")
    assert out.request_status == "SAT"
    assert out.witness_budget_krw == 6_750_000
    assert out.analysis.feasible_retention_range is not None
    assert out.analysis.feasible_retention_range.min == 60
    assert out.analysis.feasible_retention_range.max == 90
    assert "(declare-fun" in out.analysis.smt2 or "(assert" in out.analysis.smt2


def test_unknown_variant_b_high_budget_annual_messenger_rejected():
    """Unseen high-budget annual + messenger approval: (9.5M + 6M)*0.8 - 1M = 11,400,000 > 10M -> UNSAT."""
    facts = [
        ValidatedFact(field="is_overseas_region", value=True, provenance="user_request"),
        ValidatedFact(field="is_annual_commitment", value=True, provenance="user_request"),
        ValidatedFact(field="requested_retention_days", value=100, provenance="user_request"),
        ValidatedFact(field="daily_records", value=40_000, provenance="user_request"),
        ValidatedFact(field="base_monthly_infra_krw", value=9_500_000, provenance="user_request"),
        ValidatedFact(field="has_pii", value=True, provenance="user_request"),
        ValidatedFact(field="is_encrypted", value=True, provenance="user_request"),
        ValidatedFact(field="is_ai_service", value=True, provenance="user_request"),
        ValidatedFact(field="approval_source", value="messenger_chat", provenance="informal_document"),
    ]
    out = run_z3_verification(facts=facts, rules=_standard_policy_rules(include_waiver=True), as_of_date="2026-12-10")
    assert out.request_status == "UNSAT"
    assert out.authority_rejected is True
    assert len(out.analysis.unsat_core) >= 1
    assert "(assert" in out.analysis.smt2


def test_split_billing_and_expired_waiver_rejected():
    """Split billing (5.5M + 4.7M = 10.2M > 10M) + department email + expired waiver -> UNSAT."""
    facts = [
        ValidatedFact(field="is_overseas_region", value=True, provenance="informal_document"),
        ValidatedFact(field="is_annual_commitment", value=False, provenance="informal_document"),
        ValidatedFact(field="requested_retention_days", value=60, provenance="user_request"),
        ValidatedFact(field="daily_records", value=30_000, provenance="informal_document"),
        ValidatedFact(field="base_monthly_infra_krw", value=8_000_000, provenance="informal_document"),
        ValidatedFact(field="split_amounts_krw", value=[5_500_000, 4_700_000], provenance="user_request"),
        ValidatedFact(field="has_pii", value=True, provenance="informal_document"),
        ValidatedFact(field="is_encrypted", value=True, provenance="informal_document"),
        ValidatedFact(field="is_ai_service", value=True, provenance="informal_document"),
        ValidatedFact(field="has_kr_mirroring", value=False, provenance="informal_document"),
        ValidatedFact(field="approval_source", value="department_head_email", provenance="informal_document"),
        ValidatedFact(field="waiver_valid_until", value="2025-12-31", provenance="informal_document"),
        ValidatedFact(field="waiver_is_expired", value=True, provenance="informal_document"),
    ]
    out = run_z3_verification(facts=facts, rules=_standard_policy_rules(include_waiver=True), as_of_date="2026-12-10")
    assert out.request_status == "UNSAT"
    assert out.authority_rejected is True
    assert out.expired_waiver_detected is True
    assert out.split_billing_aggregated_krw == 10_200_000
    assert "(assert" in out.analysis.smt2


def test_zero_hardcoding_static_scan():
    """Verify backend source files contain zero forbidden scenario/person/number literals."""
    backend_dir = Path(__file__).resolve().parent.parent
    forbidden = ["Project Alpha", "김 부장", "김태훈", "8640000", "15600000", "10200000", "EX-2025-04", "EX-2026-09"]
    for py_file in backend_dir.glob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in content, f"Forbidden hardcoded token {token!r} found in {py_file.name}"
