"""Immutable Declarative YAML Policy Packs for VeriRAG.

Separates human-authored, disk-resident security/business policies from untrusted
runtime LLM arguments. Supports natural infix expressions (parsed via safe
`ast.parse` with zero `eval()`) as well as JSON Constraint ASTs.
"""

from __future__ import annotations

import os
import time
from datetime import date
from pathlib import Path
from typing import Any, Optional

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

from backend.config import PROJECT_ROOT
from backend.expr_parser import parse_infix_expr
from backend.models import ASTNode, ASTRule, ASTVariable, UnifiedConstraintAST
from backend.z3_engine import run_z3_ast_verification


def get_policy_pack_dir() -> Path:
    raw = os.getenv("VERIRAG_POLICY_PACK_DIR")
    if raw:
        return Path(raw).expanduser().resolve()
    return (PROJECT_ROOT / "policies").resolve()


class PolicyInvariant(BaseModel):
    """Global safety invariant that must hold for ALL inputs satisfying the policy rules."""

    id: str
    expr: ASTNode
    description: str = ""

    @field_validator("expr", mode="before")
    @classmethod
    def _parse_expr_str(cls, v: Any) -> Any:
        if isinstance(v, str):
            return parse_infix_expr(v)
        return v


class PolicyPack(BaseModel):
    """Human-authored immutable policy pack loaded from YAML/JSON."""

    policy_id: str
    version: str = "1.0.0"
    description: str = ""
    variables: list[ASTVariable]
    rules: list[ASTRule]
    invariants: list[PolicyInvariant] = Field(default_factory=list)
    source_path: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _normalize_yaml_shorthands(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        pid = str(out.get("policy_id") or "policy_pack")

        # Allow dict shorthand for variables:
        # variables:
        #   requested_refund: { type: Int, mutable: true, role: primary_limit }
        raw_vars = out.get("variables")
        if isinstance(raw_vars, dict):
            norm_vars: list[dict[str, Any]] = []
            for vname, vspec in raw_vars.items():
                if isinstance(vspec, str):
                    norm_vars.append({"name": vname, "type": vspec})
                elif isinstance(vspec, dict):
                    item = dict(vspec)
                    item["name"] = vname
                    norm_vars.append(item)
            out["variables"] = norm_vars

        raw_rules = out.get("rules")
        if isinstance(raw_rules, list):
            norm_rules: list[dict[str, Any]] = []
            for idx, r in enumerate(raw_rules, start=1):
                if isinstance(r, dict):
                    item = dict(r)
                    item.setdefault("id", f"R{idx}")
                    item.setdefault("doc_id", pid)
                    item.setdefault("clause", item["id"])
                    norm_rules.append(item)
                else:
                    norm_rules.append(r)
            out["rules"] = norm_rules

        return out


def load_policy_pack(
    path_or_id: str | Path,
    policy_dir: Optional[Path] = None,
) -> PolicyPack:
    """Load a PolicyPack from an explicit file path or by policy_id in the policy directory."""
    candidate = Path(path_or_id)
    if candidate.exists() and candidate.is_file():
        target_path = candidate.resolve()
    else:
        base_dir = (policy_dir or get_policy_pack_dir()).resolve()
        target_path = None
        for ext in ("", ".yaml", ".yml", ".json"):
            p = base_dir / f"{path_or_id}{ext}"
            if p.exists() and p.is_file():
                target_path = p.resolve()
                break
        if target_path is None and base_dir.exists():
            # Fallback: scan YAML files for matching policy_id
            for p in sorted(base_dir.glob("*.y*ml")):
                try:
                    raw = yaml.safe_load(p.read_text(encoding="utf-8"))
                    if isinstance(raw, dict) and raw.get("policy_id") == str(path_or_id):
                        target_path = p.resolve()
                        break
                except Exception:
                    continue
        if target_path is None:
            raise FileNotFoundError(
                f"Policy pack '{path_or_id}' not found in {base_dir}. "
                "Provide a valid policy_id or path to a .yaml policy file."
            )

    raw_data = yaml.safe_load(target_path.read_text(encoding="utf-8"))
    if not isinstance(raw_data, dict):
        raise ValueError(f"Policy pack file must contain a YAML mapping: {target_path}")
    pack = PolicyPack.model_validate(raw_data)
    return pack.model_copy(update={"source_path": str(target_path)})


def list_policy_packs(policy_dir: Optional[Path] = None) -> list[PolicyPack]:
    """Discover and parse all YAML policy packs in the configured policies directory."""
    base_dir = (policy_dir or get_policy_pack_dir()).resolve()
    if not base_dir.exists():
        return []
    packs: list[PolicyPack] = []
    for p in sorted(list(base_dir.glob("*.yaml")) + list(base_dir.glob("*.yml"))):
        try:
            packs.append(load_policy_pack(p))
        except Exception:
            continue
    return packs


def evaluate_policy_pack(
    pack: PolicyPack,
    action_params: dict[str, Any],
    context_params: Optional[dict[str, Any]] = None,
    *,
    as_of_date: Optional[str] = None,
) -> dict[str, Any]:
    """Deterministically enforce an immutable PolicyPack against runtime action & context params."""
    t0 = time.perf_counter()
    eval_date = as_of_date or date.today().isoformat()
    ctx = context_params or {}

    bound_vars: list[ASTVariable] = []
    missing_required: list[str] = []

    for v in pack.variables:
        if v.name in ctx:
            bound_vars.append(
                v.model_copy(
                    update={
                        "value": ctx[v.name],
                        "mutable": False,
                        "provenance": "official_document",
                    }
                )
            )
        elif v.name in action_params:
            bound_vars.append(
                v.model_copy(
                    update={
                        "value": action_params[v.name],
                        "provenance": "user_request",
                    }
                )
            )
        else:
            # Keep default value from policy pack if set; derived / unknown_condition may remain None
            bound_vars.append(v)
            if v.value is None and v.provenance != "derived" and v.role != "unknown_condition":
                missing_required.append(v.name)

    if missing_required:
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "ok": True,
            "policy_id": pack.policy_id,
            "as_of_date": eval_date,
            "allow": False,
            "verdict": "INDETERMINATE",
            "z3_status": "UNKNOWN",
            "reason": f"Missing required input parameter(s): {', '.join(missing_required)}",
            "violated_rules": [],
            "safe_alternative": None,
            "feasible_range": None,
            "branches": [],
            "z3_ms": elapsed_ms,
            "smt2": "",
        }

    ast_obj = UnifiedConstraintAST(
        variables=bound_vars,
        facts=[],
        rules=pack.rules,
    )
    out = run_z3_ast_verification(ast=ast_obj, as_of_date=eval_date)
    elapsed_ms = int((time.perf_counter() - t0) * 1000)

    allowed = (
        out.fact_consistent
        and out.request_status == "SAT"
        and bool(out.active_rule_ids)
    )
    verdict = "APPROVED" if allowed else ("REJECTED" if out.request_status == "UNSAT" or not out.fact_consistent else "INDETERMINATE")

    return {
        "ok": True,
        "policy_id": pack.policy_id,
        "as_of_date": eval_date,
        "allow": allowed,
        "verdict": verdict,
        "z3_status": out.analysis.status,
        "reason": (
            "All immutable policy rules satisfied (Z3 SAT)."
            if allowed
            else f"Blocked by {len(out.analysis.unsat_core)} violated policy rule(s)."
        ),
        "violated_rules": [c.model_dump() for c in out.analysis.unsat_core],
        "safe_alternative": out.analysis.counterfactual.model_dump() if not allowed else None,
        "feasible_range": (
            {
                "variable": out.primary_limit_var.name,
                "min": out.analysis.feasible_retention_range.min,
                "max": out.analysis.feasible_retention_range.max,
            }
            if (out.primary_limit_var and out.analysis.feasible_retention_range)
            else None
        ),
        "branches": [b.model_dump() for b in out.analysis.branches],
        "z3_ms": elapsed_ms,
        "smt2": out.analysis.smt2,
    }
