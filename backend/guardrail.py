"""Python SDK & Function Decorator for Deterministic Z3 AI Agent Guardrails.

Usage:
    from backend.guardrail import Guardrail, guardrail, GuardrailViolationError

    @guardrail("stripe_refund_guardrail", context_fn=lambda args: fetch_order_state(args["order_id"]))
    def issue_refund(order_id: str, requested_refund: int, coupon_amount: int = 0):
        ...  # Only executes if Z3 proves SAT against the immutable YAML policy!
"""

from __future__ import annotations

import functools
import inspect
from pathlib import Path
from typing import Any, Callable, Optional

from backend.policy_pack import PolicyPack, evaluate_policy_pack, load_policy_pack


class GuardrailViolationError(PermissionError):
    """Raised when an AI agent action is deterministically blocked by a Z3 Policy Pack."""

    def __init__(self, policy_id: str, result: dict[str, Any]):
        self.policy_id = policy_id
        self.result = result
        violated = [r.get("clause") or r.get("rule_id") for r in result.get("violated_rules", [])]
        alt = (result.get("safe_alternative") or {}).get("suggested_change")
        msg = f"VeriRAG Guardrail [{policy_id}] BLOCKED action: {result.get('reason', 'Policy violation')}"
        if violated:
            msg += f" | Violated: {', '.join(str(v) for v in violated)}"
        if alt:
            msg += f" | Safe alternative: {alt}"
        super().__init__(msg)


class Guardrail:
    """Reusable deterministic Z3 policy enforcer backed by an immutable YAML PolicyPack."""

    def __init__(self, pack: PolicyPack):
        self.pack = pack

    @classmethod
    def from_yaml(
        cls,
        path_or_id: str | Path,
        policy_dir: Optional[Path] = None,
    ) -> "Guardrail":
        return cls(load_policy_pack(path_or_id, policy_dir=policy_dir))

    def check(
        self,
        action_params: dict[str, Any],
        context_params: Optional[dict[str, Any]] = None,
        *,
        as_of_date: Optional[str] = None,
    ) -> dict[str, Any]:
        return evaluate_policy_pack(
            self.pack,
            action_params=action_params,
            context_params=context_params,
            as_of_date=as_of_date,
        )

    def enforce(
        self,
        action_params: dict[str, Any],
        context_params: Optional[dict[str, Any]] = None,
        *,
        as_of_date: Optional[str] = None,
    ) -> dict[str, Any]:
        res = self.check(action_params, context_params=context_params, as_of_date=as_of_date)
        if not res.get("allow", False):
            raise GuardrailViolationError(self.pack.policy_id, res)
        return res


def guardrail(
    policy_path_or_id: str | Path,
    *,
    context_fn: Optional[Callable[[dict[str, Any]], dict[str, Any]]] = None,
    policy_dir: Optional[Path] = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator that enforces a Z3 YAML Policy Pack before a sync or async tool function runs."""
    enforcer = Guardrail.from_yaml(policy_path_or_id, policy_dir=policy_dir)

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        sig = inspect.signature(fn)

        def _check_call(*args: Any, **kwargs: Any) -> None:
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            action_params = dict(bound.arguments)
            ctx_params = context_fn(action_params) if context_fn is not None else None
            enforcer.enforce(action_params=action_params, context_params=ctx_params)

        if inspect.iscoroutinefunction(fn):
            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                _check_call(*args, **kwargs)
                return await fn(*args, **kwargs)

            return async_wrapper

        @functools.wraps(fn)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            _check_call(*args, **kwargs)
            return fn(*args, **kwargs)

        return sync_wrapper

    return decorator
