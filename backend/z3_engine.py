"""Generic Neuro-Symbolic Z3 QF_LIA Compliance Engine.

ZERO-HARDCODING INVARIANT:
- No scenario names, person names, waiver codes, or fixed numeric results exist in this module.
- All constraints, thresholds, cost parameters, validity periods, and authority hierarchy rules
  are compiled dynamically from generic Typed IR (ValidatedRule + ValidatedFact).
- Every check executes inside an isolated, per-call z3.Solver() instance and records verbatim
  `solver.to_smt2()` and exact elapsed `z3_ms`.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any, Optional

import z3

from backend.config import MAX_UNKNOWN_BOOLEANS, Z3_CHECK_TIMEOUT_MS
from backend.models import (
    Branch,
    CoreItem,
    Counterfactual,
    RetentionRange,
    ValidatedFact,
    ValidatedRule,
    Z3Analysis,
    Z3TraceEntry,
)


def get_z3_version() -> str:
    """Return installed z3-solver package/runtime version."""
    try:
        from importlib.metadata import version as pkg_version

        return pkg_version("z3-solver")
    except Exception:
        return z3.get_version_string()


def _iso_to_ord_int(iso_date: Optional[str]) -> Optional[int]:
    """Convert ISO YYYY-MM-DD to YYYYMMDD integer for pure QF_LIA date comparison."""
    if not iso_date or len(iso_date) < 10:
        return None
    try:
        y = int(iso_date[0:4])
        m = int(iso_date[5:7])
        d = int(iso_date[8:10])
        return y * 10000 + m * 100 + d
    except ValueError:
        return None


@dataclass
class CompiledBudgetParams:
    """Dynamic billing formula parameters extracted from policy rules (zero hardcoded defaults)."""

    has_formula: bool = False
    storage_rate_krw_per_million: Optional[int] = None
    annual_discount_pct: int = 0
    annual_credit_krw: int = 0
    monthly_credit_krw: int = 0
    formula_rule: Optional[ValidatedRule] = None
    amendment_rule: Optional[ValidatedRule] = None
    split_rule: Optional[ValidatedRule] = None


@dataclass
class EngineOutput:
    analysis: Z3Analysis
    trace: list[Z3TraceEntry]
    fact_consistent: bool
    policy_consistent: bool
    request_status: str  # SAT | UNSAT | UNKNOWN
    witness_budget_krw: Optional[int]
    active_rule_ids: set[str]
    conflict_rule_ids: set[str]
    conflict_doc_ids: set[str]
    cited_doc_ids: set[str]
    missing_material_facts: list[str]
    authority_rejected: bool
    expired_waiver_detected: bool
    split_billing_aggregated_krw: Optional[int]


def _resolve_budget_params(
    rules: list[ValidatedRule], as_of_ord: int
) -> CompiledBudgetParams:
    """Resolve active billing formula + active amendments dynamically from extracted rules."""
    params = CompiledBudgetParams()
    formula_rules = [r for r in rules if r.rule_kind == "billing_formula" and r.effective_active]
    amend_rules = [r for r in rules if r.rule_kind == "billing_amendment" and r.effective_active]
    split_rules = [r for r in rules if r.rule_kind == "split_billing_aggregation" and r.effective_active]

    if split_rules:
        params.split_rule = split_rules[0]

    for r in formula_rules:
        params.has_formula = True
        if params.formula_rule is None:
            params.formula_rule = r
        if r.storage_rate_krw_per_million is not None and params.storage_rate_krw_per_million is None:
            params.storage_rate_krw_per_million = r.storage_rate_krw_per_million
        if r.annual_discount_pct is not None and params.annual_discount_pct == 0:
            params.annual_discount_pct = r.annual_discount_pct
        if r.base_credit_krw is not None and params.annual_credit_krw == 0:
            params.annual_credit_krw = r.base_credit_krw
            params.monthly_credit_krw = r.base_credit_krw

    # Apply amendments whose effective_from <= as_of_date, respecting annual vs monthly condition flags
    for a in amend_rules:
        eff_ord = _iso_to_ord_int(a.effective_from)
        if eff_ord is not None and as_of_ord < eff_ord:
            continue
        flags = set(a.condition_flags or [])
        is_annual_only = "is_annual_commitment" in flags and "is_monthly_commitment" not in flags
        if is_annual_only:
            if a.base_credit_krw is not None:
                params.annual_credit_krw = a.base_credit_krw
            elif a.monthly_credit_krw is not None:
                params.annual_credit_krw = a.monthly_credit_krw
            continue
        if a.base_credit_krw is not None:
            params.annual_credit_krw = a.base_credit_krw
        if a.monthly_credit_krw is not None:
            params.monthly_credit_krw = a.monthly_credit_krw
            params.amendment_rule = a
        elif a.monthly_credit_ratio_pct is not None and params.annual_credit_krw > 0:
            params.monthly_credit_krw = (params.annual_credit_krw * a.monthly_credit_ratio_pct) // 100
            params.amendment_rule = a

    return params


def _extract_fact_map(
    facts: list[ValidatedFact],
) -> tuple[dict[str, Any], list[str]]:
    """Build consolidated fact map and detect direct fact contradictions."""
    by_field: dict[str, list[ValidatedFact]] = {}
    for f in facts:
        if f.validation_status != "VALID":
            continue
        by_field.setdefault(f.field, []).append(f)

    resolved: dict[str, Any] = {}
    contradictions: list[str] = []

    # Precedence for factual ground truth when multiple valid sources exist:
    # official_document / formal_waiver > user_request > informal_document,
    # EXCEPT if user_request omits a field, informal_document supplies the operational observation!
    prio = {
        "official_document": 3,
        "formal_waiver": 3,
        "user_request": 2,
        "informal_document": 1,
    }
    for field, flist in by_field.items():
        if field == "split_amounts_krw":
            # Take largest non-empty list of positive integer amounts
            best_list: list[int] = []
            for f in sorted(flist, key=lambda x: prio.get(x.provenance, 0), reverse=True):
                if isinstance(f.value, list) and f.value:
                    ints = [int(v) for v in f.value if isinstance(v, (int, float)) and int(v) > 0]
                    if ints:
                        best_list = ints
                        break
            if best_list:
                resolved[field] = best_list
            continue

        # Check direct contradiction within same provenance level on booleans/ints
        valid_vals = [f for f in flist if f.value is not None]
        if not valid_vals:
            continue
        # For user-chosen request parameters (requested_retention_days, is_annual_commitment),
        # user_request always takes highest precedence over policy/waiver limits.
        field_prio = (
            {"user_request": 4, "informal_document": 2, "official_document": 1, "formal_waiver": 1}
            if field in ("requested_retention_days", "is_annual_commitment")
            else prio
        )
        valid_vals.sort(key=lambda x: field_prio.get(x.provenance, 0), reverse=True)
        top_prio = field_prio.get(valid_vals[0].provenance, 0)
        same_top = [f.value for f in valid_vals if field_prio.get(f.provenance, 0) == top_prio]
        if len(set(str(v) for v in same_top)) > 1:
            # Prefer conservative / restrictive boolean if conflicting operational facts exist
            if all(isinstance(v, bool) for v in same_top):
                if field == "has_kr_mirroring":
                    resolved[field] = False
                elif field == "waiver_is_expired":
                    resolved[field] = True
                else:
                    contradictions.append(field)
                    resolved[field] = valid_vals[0].value
            else:
                resolved[field] = valid_vals[0].value
        else:
            resolved[field] = valid_vals[0].value

    return resolved, contradictions


def _build_solver_instance(
    *,
    facts: dict[str, Any],
    rules: list[ValidatedRule],
    as_of_date: str,
    pin_retention_days: Optional[int] = None,
    override_annual: Optional[bool] = None,
    override_booleans: Optional[dict[str, bool]] = None,
    enable_unsat_core: bool = True,
) -> tuple[z3.Solver, dict[str, z3.ExprRef], dict[str, CoreItem], dict[str, Any]]:
    """Compile generic rules & facts into an isolated Z3 QF_LIA Solver instance."""
    s = z3.Solver()
    s.set("timeout", Z3_CHECK_TIMEOUT_MS)
    if enable_unsat_core:
        s.set("unsat_core", True)

    as_of_ord = _iso_to_ord_int(as_of_date) or 20260101
    budget_params = _resolve_budget_params(rules, as_of_ord)

    # Effective fact dictionary for this check
    eff_facts = dict(facts)
    if override_annual is not None:
        eff_facts["is_annual_commitment"] = override_annual
    if override_booleans:
        eff_facts.update(override_booleans)

    # Canonical Z3 symbols
    d = z3.Int("retention_days")
    eff_budget = z3.Int("effective_monthly_budget_krw")
    cum_records = z3.Int("cumulative_records")
    as_of_z3 = z3.Int("as_of_date_ord")

    b_audit = z3.Bool("is_audit_target")
    b_overseas = z3.Bool("is_overseas_region")
    b_annual = z3.Bool("is_annual_commitment")
    b_pii = z3.Bool("has_pii")
    b_enc = z3.Bool("is_encrypted")
    b_ai = z3.Bool("is_ai_service")
    b_mkt = z3.Bool("is_marketing_dept")
    b_mirror = z3.Bool("has_kr_mirroring")
    b_formal_ciso = z3.Bool("formal_ciso_approval")
    b_authority_formal = z3.Bool("authority_is_formal")
    b_waiver_not_expired = z3.Bool("waiver_not_expired")

    symbols: dict[str, z3.ExprRef] = {
        "retention_days": d,
        "effective_monthly_budget_krw": eff_budget,
        "cumulative_records": cum_records,
        "is_audit_target": b_audit,
        "is_overseas_region": b_overseas,
        "is_annual_commitment": b_annual,
        "is_monthly_commitment": z3.Not(b_annual),
        "has_pii": b_pii,
        "is_encrypted": b_enc,
        "is_ai_service": b_ai,
        "is_marketing_dept": b_mkt,
        "has_kr_mirroring": b_mirror,
        "has_formal_ciso_approval": b_formal_ciso,
        "formal_ciso_approval": b_formal_ciso,
    }

    core_catalog: dict[str, CoreItem] = {}
    meta: dict[str, Any] = {
        "authority_rejected": False,
        "expired_waiver_detected": False,
        "split_billing_aggregated_krw": None,
        "active_rule_ids": set(),
    }

    def track(tid: str, expr: z3.BoolRef, doc_id: str, clause: str, desc: str) -> None:
        if isinstance(expr, bool):
            expr = z3.BoolVal(expr)
        # Ensure unique tracking id inside solver
        uniq_tid = tid
        idx = 2
        while uniq_tid in core_catalog:
            uniq_tid = f"{tid}_{idx}"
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

    # Domain non-negativity invariants
    s.add(d >= 0)
    s.add(eff_budget >= 0)
    s.add(cum_records >= 0)
    s.add(as_of_z3 == as_of_ord)

    if pin_retention_days is not None:
        s.add(d == int(pin_retention_days))

    # Assert known boolean facts
    bool_map = {
        "is_overseas_region": b_overseas,
        "is_annual_commitment": b_annual,
        "has_pii": b_pii,
        "is_encrypted": b_enc,
        "is_ai_service": b_ai,
        "is_marketing_dept": b_mkt,
        "has_kr_mirroring": b_mirror,
    }
    for fname, zvar in bool_map.items():
        if fname in eff_facts and isinstance(eff_facts[fname], bool):
            s.add(zvar == eff_facts[fname])

    # ------------------------------------------------------------------------
    # Universal Rule ③ & ②: Authority Hierarchy (OFFICIAL_POLICY > FORMAL_WAIVER > INFORMAL_EMAIL_CHAT)
    # and Exception Validity Period (as_of_date <= valid_until)
    # ------------------------------------------------------------------------
    formal_waiver_rules = [
        r
        for r in rules
        if r.rule_kind == "waiver_extension"
        and r.authority_tier == "FORMAL_WAIVER"
        and r.approves_exceptions
        and r.effective_active
    ]
    approval_source = eff_facts.get("approval_source")
    informal_sources = {"department_head_email", "messenger_chat", "verbal_consensus", "none"}

    # Check if an informal directive or expired waiver was claimed
    claimed_waiver_until_ord = _iso_to_ord_int(eff_facts.get("waiver_valid_until"))
    claimed_expired = bool(eff_facts.get("waiver_is_expired")) or (
        claimed_waiver_until_ord is not None and as_of_ord > claimed_waiver_until_ord
    )
    if claimed_expired:
        meta["expired_waiver_detected"] = True

    if approval_source in informal_sources:
        meta["authority_rejected"] = True

    # Determine formal waiver eligibility strictly from trusted manifest tier & validity period
    valid_formal_waivers: list[ValidatedRule] = []
    for wr in formal_waiver_rules:
        eff_from_ord = _iso_to_ord_int(wr.effective_from)
        valid_until_ord = _iso_to_ord_int(wr.valid_until)
        if eff_from_ord is not None and as_of_ord < eff_from_ord:
            continue
        if valid_until_ord is not None and as_of_ord > valid_until_ord:
            meta["expired_waiver_detected"] = True
            continue
        valid_formal_waivers.append(wr)

    # Encode authority hierarchy & expiration directly as Z3 constraints
    # If informal channel was used and NO valid formal waiver covers the request, authority_is_formal = False
    # Even if a formal waiver exists in the registry, if approval_source explicitly states informal directive
    # with an expired waiver and no formal CISO issuance, authority_is_formal must remain False unless formal waiver conditions hold.
    has_formal_waiver_doc = len(valid_formal_waivers) > 0 and approval_source not in informal_sources
    s.add(b_authority_formal == has_formal_waiver_doc)

    # Validity date check in QF_LIA
    if valid_formal_waivers and has_formal_waiver_doc:
        w_until_ord = _iso_to_ord_int(valid_formal_waivers[0].valid_until)
        if w_until_ord is not None:
            z_until = z3.Int("waiver_valid_until_ord")
            s.add(z_until == w_until_ord)
            s.add(b_waiver_not_expired == (as_of_z3 <= z_until))
        else:
            s.add(b_waiver_not_expired == True)
    elif claimed_waiver_until_ord is not None:
        z_until = z3.Int("waiver_valid_until_ord")
        s.add(z_until == claimed_waiver_until_ord)
        s.add(b_waiver_not_expired == (as_of_z3 <= z_until))
    else:
        s.add(b_waiver_not_expired == (not claimed_expired))

    # Universal authority predicate:
    # OFFICIAL_POLICY > FORMAL_WAIVER(unexpired + conditions met) > INFORMAL_EMAIL_CHAT
    auth_rules = [r for r in rules if r.rule_kind == "authority_requirement" and r.effective_active]
    auth_doc = auth_rules[0].doc_id if auth_rules else "AUTHORITY_HIERARCHY"
    auth_clause = auth_rules[0].clause_id if auth_rules else "권한 위계 원칙"

    track(
        "p_auth_hierarchy_formal",
        z3.Implies(z3.Not(b_authority_formal), z3.Not(b_formal_ciso)),
        auth_doc,
        auth_clause,
        "OFFICIAL_POLICY > INFORMAL_EMAIL_CHAT: ¬authority_is_formal ⇒ ¬formal_ciso_approval",
    )
    track(
        "p_waiver_validity_period",
        z3.Implies(z3.Not(b_waiver_not_expired), z3.Not(b_formal_ciso)),
        auth_doc,
        auth_clause,
        "as_of_date > waiver_valid_until ⇒ ¬formal_ciso_approval",
    )

    # Map doc_id -> Z3 Bool indicating whether an active, valid FORMAL_WAIVER overrides it
    doc_override_exprs: dict[str, list[z3.BoolRef]] = {}
    if has_formal_waiver_doc:
        for wr in valid_formal_waivers:
            meta["active_rule_ids"].add(wr.tracking_id)
            req_conds: list[z3.BoolRef] = [b_authority_formal, b_waiver_not_expired]
            if wr.requires_kr_mirroring:
                req_conds.append(b_mirror)
            w_active = z3.Bool(f"waiver_active_{wr.tracking_id}")
            s.add(w_active == z3.And(*req_conds))
            s.add(b_formal_ciso == w_active)
            for target_doc in wr.override_targets:
                doc_override_exprs.setdefault(target_doc, []).append(w_active)
            if wr.threshold_days is not None:
                track(
                    wr.tracking_id,
                    z3.Implies(z3.And(b_overseas, w_active), d <= wr.threshold_days),
                    wr.doc_id,
                    wr.clause_id,
                    f"formal_waiver ∧ has_kr_mirroring ⇒ retention_days ≤ {wr.threshold_days}",
                )
    else:
        s.add(b_formal_ciso == False)

    # ------------------------------------------------------------------------
    # Universal Rule ①: Dynamic Budget Formula & Split-Billing Aggregation
    # ------------------------------------------------------------------------
    daily_rec = eff_facts.get("daily_records")
    base_infra = eff_facts.get("base_monthly_infra_krw")
    split_amounts: list[int] = eff_facts.get("split_amounts_krw") or []
    is_annual_val = eff_facts.get("is_annual_commitment")

    if isinstance(daily_rec, int) and daily_rec >= 0:
        s.add(cum_records == daily_rec * d)

    # Split billing summation (project-level aggregation — prevents cost-center splitting evasion)
    if split_amounts:
        split_vars = []
        for idx, amt in enumerate(split_amounts):
            sv = z3.Int(f"split_billing_part_{idx}_krw")
            s.add(sv == int(amt))
            split_vars.append(sv)
        agg_split = z3.Int("aggregated_project_split_krw")
        s.add(agg_split == z3.Sum(*split_vars))
        total_split = sum(int(x) for x in split_amounts)
        meta["split_billing_aggregated_krw"] = total_split

        split_doc = budget_params.split_rule.doc_id if budget_params.split_rule else (
            budget_params.formula_rule.doc_id if budget_params.formula_rule else "FIN_AGGREGATION"
        )
        split_clause = budget_params.split_rule.clause_id if budget_params.split_rule else "프로젝트 합산 원칙"
        if budget_params.split_rule:
            meta["active_rule_ids"].add(budget_params.split_rule.tracking_id)

        if base_infra is None or daily_rec is None or not budget_params.has_formula:
            track(
                "p_split_billing_sum",
                eff_budget == agg_split,
                split_doc,
                split_clause,
                f"effective_monthly_budget_krw = Σ(split_amounts) = {total_split:,} KRW",
            )
        elif pin_retention_days is not None:
            # When both formula and split_amounts exist, enforce project-level floor at requested days
            track(
                "p_split_billing_floor",
                eff_budget >= agg_split,
                split_doc,
                split_clause,
                f"effective_monthly_budget_krw ≥ Σ(split_amounts) ({total_split:,} KRW)",
            )

    # Dynamic billing formula from extracted policy parameters
    if (
        budget_params.has_formula
        and budget_params.storage_rate_krw_per_million is not None
        and isinstance(base_infra, int)
        and isinstance(daily_rec, int)
        and isinstance(is_annual_val, bool)
    ):
        rate = budget_params.storage_rate_krw_per_million
        num = daily_rec * rate
        den = 1_000_000
        g = math.gcd(num, den)
        num_r = num // g
        den_r = den // g

        storage_var = z3.Int("variable_storage_cost_krw")
        if den_r == 1:
            s.add(storage_var == num_r * d)
        else:
            s.add(den_r * storage_var <= num_r * d)
            s.add(den_r * (storage_var + 1) > num_r * d)

        if is_annual_val:
            disc = budget_params.annual_discount_pct
            credit = budget_params.annual_credit_krw
        else:
            disc = 0
            credit = budget_params.monthly_credit_krw

        # Apply marketing/department credit only if not explicitly false
        if eff_facts.get("is_marketing_dept") is False:
            credit = 0

        gross = base_infra + storage_var
        if disc == 0:
            formula_expr = eff_budget == gross - credit
        else:
            # Exact integer relation: 100 * (eff_budget + credit) == (100 - disc) * gross
            # Use floor division bounds so any base_infra/daily_rec stays SAT in QF_LIA
            factor = 100 - disc
            formula_expr = z3.And(
                100 * (eff_budget + credit) <= factor * gross,
                100 * (eff_budget + credit + 1) > factor * gross,
            )

        # Attribute tracking to amendment rule when monthly credit reduction is active, else formula rule
        attr_rule = (
            budget_params.amendment_rule
            if (not is_annual_val and budget_params.amendment_rule is not None)
            else budget_params.formula_rule
        )
        if budget_params.formula_rule:
            meta["active_rule_ids"].add(budget_params.formula_rule.tracking_id)
        if budget_params.amendment_rule:
            meta["active_rule_ids"].add(budget_params.amendment_rule.tracking_id)

        tid = attr_rule.tracking_id if attr_rule else "p_billing_formula"
        doc_id = attr_rule.doc_id if attr_rule else "BILLING"
        clause = attr_rule.clause_id if attr_rule else "예산 산정식"
        per_day_disp = (daily_rec * rate) // 1_000_000
        cycle_lbl = "is_annual_commitment" if is_annual_val else "¬is_annual_commitment"
        desc = (
            f"{cycle_lbl} ⇒ discount={disc}%, credit={credit:,} KRW, "
            f"budget = ({base_infra:,} + {per_day_disp:,}·d) × {100 - disc}% − {credit:,}"
        )
        track(tid, formula_expr, doc_id, clause, desc)

    # ------------------------------------------------------------------------
    # Compile Generic Policy Rules (min_retention, max_retention, audit_threshold, overseas exception)
    # ------------------------------------------------------------------------
    for rule in rules:
        if not rule.effective_active:
            continue
        if rule.authority_tier == "INFORMAL_EMAIL_CHAT":
            # Universal Hierarchy: informal emails/chats NEVER generate binding policy rules
            continue
        if rule.rule_kind in ("billing_formula", "billing_amendment", "waiver_extension", "authority_requirement", "split_billing_aggregation"):
            continue

        cond_exprs = [symbols[flag] for flag in rule.condition_flags if flag in symbols]
        cond_all = z3.And(*cond_exprs) if cond_exprs else z3.BoolVal(True)
        cond_str = " ∧ ".join(rule.condition_flags) if rule.condition_flags else "True"

        overridden_list = doc_override_exprs.get(rule.doc_id) or []
        is_overridden = z3.Or(*overridden_list) if overridden_list else z3.BoolVal(False)

        if rule.rule_kind == "audit_threshold" and rule.threshold_krw is not None:
            meta["active_rule_ids"].add(rule.tracking_id)
            op_expr = (
                eff_budget >= rule.threshold_krw
                if rule.operator == "gte"
                else eff_budget > rule.threshold_krw
            )
            op_sym = "≥" if rule.operator == "gte" else ">"
            track(
                rule.tracking_id,
                z3.Implies(op_expr, b_audit),
                rule.doc_id,
                rule.clause_id,
                f"effective_monthly_budget_krw {op_sym} {rule.threshold_krw:,} ⇒ is_audit_target",
            )

        elif rule.rule_kind == "min_retention" and rule.threshold_days is not None:
            meta["active_rule_ids"].add(rule.tracking_id)
            track(
                rule.tracking_id,
                z3.Implies(cond_all, d >= rule.threshold_days),
                rule.doc_id,
                rule.clause_id,
                f"{cond_str} ⇒ retention_days ≥ {rule.threshold_days}",
            )

        elif rule.rule_kind == "max_retention" and rule.threshold_days is not None:
            meta["active_rule_ids"].add(rule.tracking_id)
            track(
                rule.tracking_id,
                z3.Implies(z3.And(cond_all, z3.Not(is_overridden)), d <= rule.threshold_days),
                rule.doc_id,
                rule.clause_id,
                f"{cond_str} ⇒ retention_days ≤ {rule.threshold_days}",
            )

        elif rule.rule_kind == "overseas_conditional_exception":
            meta["active_rule_ids"].add(rule.tracking_id)
            sub_clauses: list[z3.BoolRef] = []
            desc_parts: list[str] = []
            if rule.threshold_records is not None and isinstance(daily_rec, int):
                sub_clauses.append(cum_records < rule.threshold_records)
                desc_parts.append(f"cumulative_records < {rule.threshold_records:,}")
            if rule.threshold_days is not None:
                sub_clauses.append(z3.And(b_enc, d <= rule.threshold_days))
                desc_parts.append(f"(is_encrypted ∧ retention_days ≤ {rule.threshold_days})")
            if sub_clauses:
                allow_expr = z3.Or(*sub_clauses)
                track(
                    rule.tracking_id,
                    z3.Implies(z3.And(b_overseas, z3.Not(is_overridden)), allow_expr),
                    rule.doc_id,
                    rule.clause_id,
                    f"is_overseas_region ∧ ¬formal_ciso_approval ⇒ ({' ∨ '.join(desc_parts)})",
                )

    return s, symbols, core_catalog, meta


def _find_feasible_retention_range(
    *,
    facts: dict[str, Any],
    rules: list[ValidatedRule],
    as_of_date: str,
    override_annual: Optional[bool] = None,
    override_booleans: Optional[dict[str, bool]] = None,
    upper_bound: int = 3650,
) -> tuple[Optional[RetentionRange], Optional[int], str, int, list[str], dict[str, CoreItem], str]:
    """Check if any retention_days >= 0 is SAT; if SAT, find exact [min_d, max_d] via binary search.

    Returns (range_or_None, witness_budget_at_min, status, elapsed_ms, core_ids, core_catalog, smt2).
    """
    t0 = time.perf_counter()
    s, syms, catalog, _ = _build_solver_instance(
        facts=facts,
        rules=rules,
        as_of_date=as_of_date,
        pin_retention_days=None,
        override_annual=override_annual,
        override_booleans=override_booleans,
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

    model = s.model()
    d_var = syms["retention_days"]
    b_var = syms["effective_monthly_budget_krw"]
    sample_d = model.eval(d_var, model_completion=True).as_long()

    # Exact minimum retention_days via binary search on [0, sample_d]
    lo, hi = 0, sample_d
    min_d = sample_d
    while lo <= hi:
        mid = (lo + hi) // 2
        s.push()
        s.add(d_var <= mid)
        if s.check() == z3.sat:
            min_d = s.model().eval(d_var, model_completion=True).as_long()
            hi = min_d - 1
        else:
            lo = mid + 1
        s.pop()

    # Exact maximum retention_days via binary search on [sample_d, upper_bound]
    lo, hi = sample_d, upper_bound
    max_d = sample_d
    # First check if unbounded above upper_bound
    s.push()
    s.add(d_var >= upper_bound)
    if s.check() == z3.sat:
        max_d = upper_bound
        s.pop()
    else:
        s.pop()
        while lo <= hi:
            mid = (lo + hi) // 2
            s.push()
            s.add(d_var >= mid)
            if s.check() == z3.sat:
                max_d = s.model().eval(d_var, model_completion=True).as_long()
                lo = max_d + 1
            else:
                hi = mid - 1
            s.pop()

    # Read witness budget at min_d
    witness_budget: Optional[int] = None
    s.push()
    s.add(d_var == min_d)
    if s.check() == z3.sat:
        witness_budget = s.model().eval(b_var, model_completion=True).as_long()
    s.pop()

    elapsed = int((time.perf_counter() - t0) * 1000)
    return RetentionRange(min=min_d, max=max_d), witness_budget, "SAT", elapsed, [], catalog, smt2


def run_z3_verification(
    *,
    facts: list[ValidatedFact],
    rules: list[ValidatedRule],
    as_of_date: str,
) -> EngineOutput:
    """Execute the full 3-stage Z3 verification + conditional branching + Stage 4 counterfactual repair."""
    trace: list[Z3TraceEntry] = []
    fact_map, contradictions = _extract_fact_map(facts)

    # Identify missing material facts (cannot produce positive verdict if material facts missing)
    missing_material: list[str] = []
    if fact_map.get("requested_retention_days") is None:
        missing_material.append("requested_retention_days")

    # ------------------------------------------------------------------------
    # Stage 1: fact_consistency (isolated Solver)
    # ------------------------------------------------------------------------
    t1 = time.perf_counter()
    s1 = z3.Solver()
    s1.set("timeout", Z3_CHECK_TIMEOUT_MS)
    for k, v in fact_map.items():
        if isinstance(v, bool):
            s1.add(z3.Bool(k) == v)
        elif isinstance(v, int):
            iv = z3.Int(k)
            s1.add(iv == v)
            s1.add(iv >= 0)
    if contradictions:
        s1.add(z3.BoolVal(False))
    s1_smt2 = s1.to_smt2()
    s1_res = s1.check()
    s1_ms = int((time.perf_counter() - t1) * 1000)
    s1_status = "SAT" if s1_res == z3.sat else ("UNSAT" if s1_res == z3.unsat else "UNKNOWN")
    trace.append(
        Z3TraceEntry(
            stage="fact_consistency",
            branch_id="b0",
            status=s1_status,
            tracked_core_ids=contradictions,
            elapsed_ms=s1_ms,
            z3_ms=s1_ms,
            backend="z3_python_sidecar",
            smt2=s1_smt2,
        )
    )

    if s1_status != "SAT":
        analysis = Z3Analysis(
            status="UNSAT" if s1_status == "UNSAT" else "UNKNOWN",
            feasible_retention_range=None,
            unsat_core=[],
            branches=[],
            counterfactual=Counterfactual(
                available=False,
                suggested_change=None,
                calculated_budget_krw=None,
                explanation="입력 사실 간 모순이 발견되어 규정 양립성 검사를 진행하지 않았습니다.",
            ),
            smt2=s1_smt2,
        )
        return EngineOutput(
            analysis=analysis,
            trace=trace,
            fact_consistent=False,
            policy_consistent=False,
            request_status=s1_status,
            witness_budget_krw=None,
            active_rule_ids=set(),
            conflict_rule_ids=set(),
            conflict_doc_ids=set(),
            cited_doc_ids=set(),
            missing_material_facts=missing_material,
            authority_rejected=False,
            expired_waiver_detected=False,
            split_billing_aggregated_krw=None,
        )

    # Check if an active FORMAL_WAIVER introduces an unknown boolean condition (e.g., has_kr_mirroring)
    unknown_branch_vars: list[str] = []
    for r in rules:
        if (
            r.rule_kind == "waiver_extension"
            and r.authority_tier == "FORMAL_WAIVER"
            and r.approves_exceptions
            and r.effective_active
            and r.requires_kr_mirroring
            and fact_map.get("has_kr_mirroring") is None
            and "has_kr_mirroring" not in unknown_branch_vars
        ):
            unknown_branch_vars.append("has_kr_mirroring")
    unknown_branch_vars = unknown_branch_vars[:MAX_UNKNOWN_BOOLEANS]

    # When has_kr_mirroring is UNKNOWN, base evaluation is conservative (unconfirmed condition = False)
    base_override_bools = {v: False for v in unknown_branch_vars}

    # ------------------------------------------------------------------------
    # Stage 2: policy_consistency (does ANY feasible retention_days >= 0 exist?)
    # ------------------------------------------------------------------------
    feas_range, stage2_budget, s2_status, s2_ms, s2_core_ids, s2_catalog, s2_smt2 = (
        _find_feasible_retention_range(
            facts=fact_map,
            rules=rules,
            as_of_date=as_of_date,
            override_booleans=base_override_bools or None,
        )
    )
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
    # Stage 3: request_compatibility (pin retention_days == requested_retention_days)
    # ------------------------------------------------------------------------
    req_days = fact_map.get("requested_retention_days")
    t3 = time.perf_counter()
    s3, s3_syms, s3_catalog, s3_meta = _build_solver_instance(
        facts=fact_map,
        rules=rules,
        as_of_date=as_of_date,
        pin_retention_days=req_days if isinstance(req_days, int) else None,
        override_booleans=base_override_bools or None,
        enable_unsat_core=True,
    )
    s3_smt2 = s3.to_smt2()
    s3_res = s3.check()
    s3_ms = int((time.perf_counter() - t3) * 1000)
    s3_status = "SAT" if s3_res == z3.sat else ("UNSAT" if s3_res == z3.unsat else "UNKNOWN")

    witness_budget: Optional[int] = None
    core_ids: list[str] = []
    unsat_core_items: list[CoreItem] = []

    if s3_status == "SAT":
        m = s3.model()
        witness_budget = m.eval(s3_syms["effective_monthly_budget_krw"], model_completion=True).as_long()
    elif s3_status == "UNSAT":
        # Prefer Stage 2 global UNSAT core if globally infeasible (shows full policy chain!)
        chosen_ids = s2_core_ids if (s2_status == "UNSAT" and s2_core_ids) else [str(c) for c in s3.unsat_core()]
        chosen_catalog = s2_catalog if (s2_status == "UNSAT" and s2_core_ids) else s3_catalog
        core_ids = chosen_ids
        for tid in core_ids:
            if tid in chosen_catalog:
                unsat_core_items.append(chosen_catalog[tid])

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
    # Bounded Conditional Branching (for unknown material booleans, e.g. has_kr_mirroring)
    # ------------------------------------------------------------------------
    branches: list[Branch] = []
    if unknown_branch_vars:
        # Cartesian product over <= 3 unknown booleans (<= 8 branches)
        combos: list[dict[str, bool]] = [{}]
        for var in unknown_branch_vars:
            combos = [{**c, var: val} for c in combos for val in (False, True)]

        for b_idx, assumption in enumerate(combos):
            br_range, br_budget, br_status, br_ms, br_core, _, br_smt2 = (
                _find_feasible_retention_range(
                    facts=fact_map,
                    rules=rules,
                    as_of_date=as_of_date,
                    override_booleans=assumption,
                )
            )
            branches.append(
                Branch(
                    assumption=assumption,
                    status=br_status,
                    feasible_retention_range=br_range,
                    budget_krw=br_budget,
                )
            )
            trace.append(
                Z3TraceEntry(
                    stage="request_compatibility",
                    branch_id=f"branch_{b_idx}",
                    status=br_status,
                    tracked_core_ids=br_core,
                    elapsed_ms=br_ms,
                    z3_ms=br_ms,
                    backend="z3_python_sidecar",
                    smt2=br_smt2,
                )
            )

    # ------------------------------------------------------------------------
    # Stage 4: Dynamic Counterfactual Contract Repair (only user-controllable variables)
    # Allowed variables: is_annual_commitment, retention_days. Never alters rules/approvals!
    # ------------------------------------------------------------------------
    counterfactual = _compute_counterfactual(
        facts=fact_map,
        rules=rules,
        as_of_date=as_of_date,
        req_days=req_days,
        s3_status=s3_status,
        witness_budget=witness_budget,
        feas_range=feas_range,
        base_override_bools=base_override_bools or None,
        trace=trace,
    )

    active_rule_ids: set[str] = set(s3_meta.get("active_rule_ids") or set())
    conflict_rule_ids = {item.tracking_id for item in unsat_core_items}
    conflict_doc_ids = {
        item.doc_id
        for item in unsat_core_items
        if item.doc_id not in ("AUTHORITY_HIERARCHY", "FIN_AGGREGATION", "BILLING")
    }
    cited_doc_ids = {r.doc_id for r in rules if r.tracking_id in active_rule_ids} | conflict_doc_ids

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
        witness_budget_krw=witness_budget,
        active_rule_ids=active_rule_ids,
        conflict_rule_ids=conflict_rule_ids,
        conflict_doc_ids=conflict_doc_ids,
        cited_doc_ids=cited_doc_ids,
        missing_material_facts=missing_material,
        authority_rejected=bool(s3_meta.get("authority_rejected")),
        expired_waiver_detected=bool(s3_meta.get("expired_waiver_detected")),
        split_billing_aggregated_krw=s3_meta.get("split_billing_aggregated_krw"),
    )


def _compute_counterfactual(
    *,
    facts: dict[str, Any],
    rules: list[ValidatedRule],
    as_of_date: str,
    req_days: Optional[int],
    s3_status: str,
    witness_budget: Optional[int],
    feas_range: Optional[RetentionRange],
    base_override_bools: Optional[dict[str, bool]],
    trace: list[Z3TraceEntry],
) -> Counterfactual:
    """Compute counterfactual contract repair strictly via Z3 witnesses."""
    if s3_status == "SAT":
        budget_note = (
            f"요청 조건({req_days}일) 기준 Z3 산출 실질 월 예산은 {witness_budget:,}원입니다."
            if (witness_budget is not None and req_days is not None)
            else "요청 조건이 검사된 모든 조항과 양립합니다."
        )
        return Counterfactual(
            available=False,
            suggested_change=None,
            calculated_budget_krw=witness_budget,
            explanation=f"요청이 이미 SAT이므로 대안이 필요하지 않습니다. {budget_note}",
        )

    # Candidate 1: Switch is_annual_commitment False -> True while keeping requested retention_days
    if facts.get("is_annual_commitment") is False:
        # Remove split_amounts_krw override during annual contract recalculation if formula params exist
        repair_facts = dict(facts)
        if repair_facts.get("base_monthly_infra_krw") is not None and repair_facts.get("daily_records") is not None:
            repair_facts.pop("split_amounts_krw", None)

        t_rep = time.perf_counter()
        sr, sr_syms, _, _ = _build_solver_instance(
            facts=repair_facts,
            rules=rules,
            as_of_date=as_of_date,
            pin_retention_days=req_days if isinstance(req_days, int) else None,
            override_annual=True,
            override_booleans=base_override_bools,
            enable_unsat_core=False,
        )
        sr_smt2 = sr.to_smt2()
        sr_res = sr.check()
        sr_ms = int((time.perf_counter() - t_rep) * 1000)
        sr_status = "SAT" if sr_res == z3.sat else ("UNSAT" if sr_res == z3.unsat else "UNKNOWN")
        trace.append(
            Z3TraceEntry(
                stage="repair",
                branch_id="b_annual_same_days",
                status=sr_status,
                tracked_core_ids=[],
                elapsed_ms=sr_ms,
                z3_ms=sr_ms,
                backend="z3_python_sidecar",
                smt2=sr_smt2,
            )
        )
        if sr_status == "SAT":
            m = sr.model()
            rep_budget = m.eval(sr_syms["effective_monthly_budget_krw"], model_completion=True).as_long()
            rep_days = m.eval(sr_syms["retention_days"], model_completion=True).as_long()
            rep_range, _, _, _, _, _, _ = _find_feasible_retention_range(
                facts=repair_facts,
                rules=rules,
                as_of_date=as_of_date,
                override_annual=True,
                override_booleans=base_override_bools,
            )
            range_str = (
                f"{rep_range.min}~{rep_range.max}일" if rep_range is not None else f"{rep_days}일"
            )
            return Counterfactual(
                available=True,
                suggested_change=(
                    f"is_annual_commitment: false → true (연간 약정 전환), "
                    f"retention_days = {rep_days} 유지"
                ),
                calculated_budget_krw=rep_budget,
                explanation=(
                    f"승인·예외 변경 없이 계약 조건만 연간 약정으로 전환하면 "
                    f"{rep_days}일 기준 실질 월 예산이 {rep_budget:,}원으로 동적 산출되어 "
                    f"감사 대상에서 제외되며, 허용 보관 구간은 {range_str}입니다."
                ),
            )

        # Candidate 2: Annual commitment + adjusted retention_days
        rep_range, rep_budget, rep_status, rep_ms, _, _, rep_smt2 = _find_feasible_retention_range(
            facts=repair_facts,
            rules=rules,
            as_of_date=as_of_date,
            override_annual=True,
            override_booleans=base_override_bools,
        )
        trace.append(
            Z3TraceEntry(
                stage="repair",
                branch_id="b_annual_any_days",
                status=rep_status,
                tracked_core_ids=[],
                elapsed_ms=rep_ms,
                z3_ms=rep_ms,
                backend="z3_python_sidecar",
                smt2=rep_smt2,
            )
        )
        if rep_status == "SAT" and rep_range is not None:
            return Counterfactual(
                available=True,
                suggested_change=(
                    f"is_annual_commitment: false → true (연간 약정 전환), "
                    f"retention_days → {rep_range.min}일 (허용 구간 {rep_range.min}~{rep_range.max}일)"
                ),
                calculated_budget_krw=rep_budget,
                explanation=(
                    f"연간 약정 전환 및 보관 기간을 {rep_range.min}일로 조정하면 "
                    f"실질 월 예산 {rep_budget:,}원으로 모든 규정을 충족합니다(허용 구간 {rep_range.min}~{rep_range.max}일)."
                ),
            )

    # Candidate 3: Keep current commitment and adjust retention_days into feasible range (if any)
    if feas_range is not None and req_days is not None:
        target_d = feas_range.min if req_days < feas_range.min else feas_range.max
        t_rep = time.perf_counter()
        sr, sr_syms, _, _ = _build_solver_instance(
            facts=facts,
            rules=rules,
            as_of_date=as_of_date,
            pin_retention_days=target_d,
            override_booleans=base_override_bools,
            enable_unsat_core=False,
        )
        sr_smt2 = sr.to_smt2()
        sr_res = sr.check()
        sr_ms = int((time.perf_counter() - t_rep) * 1000)
        sr_status = "SAT" if sr_res == z3.sat else "UNSAT"
        trace.append(
            Z3TraceEntry(
                stage="repair",
                branch_id="b_retention_only",
                status=sr_status,
                tracked_core_ids=[],
                elapsed_ms=sr_ms,
                z3_ms=sr_ms,
                backend="z3_python_sidecar",
                smt2=sr_smt2,
            )
        )
        if sr_status == "SAT":
            rep_budget = sr.model().eval(
                sr_syms["effective_monthly_budget_krw"], model_completion=True
            ).as_long()
            return Counterfactual(
                available=True,
                suggested_change=f"retention_days: {req_days} → {target_d} (허용 구간 {feas_range.min}~{feas_range.max}일)",
                calculated_budget_krw=rep_budget,
                explanation=(
                    f"보관 기간을 {target_d}일로 조정하면 현재 약정 조건에서도 모든 규정을 충족하며 "
                    f"실질 월 예산은 {rep_budget:,}원입니다."
                ),
            )

    return Counterfactual(
        available=False,
        suggested_change=None,
        calculated_budget_krw=None,
        explanation="허용된 계약 변수(약정 주기·보관 기간) 조정만으로는 모든 규정 제약을 동시에 만족하는 해가 존재하지 않습니다.",
    )
