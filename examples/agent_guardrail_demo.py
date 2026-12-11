"""Runtime Demo: Deterministic ~5ms Z3 @guardrail blocks a prompt-injected refund agent.

Run:
    python examples/agent_guardrail_demo.py
"""

from __future__ import annotations

from backend.guardrail import GuardrailViolationError, guardrail


# Trusted server-side database state (NEVER read from untrusted chat text)
MOCK_ORDER_DB = {
    "ORD-991": {
        "refunded_today": 30000,
        "days_since_delivery": 5,
        "is_opened": True,
        "manager_approved": False,
    }
}


@guardrail(
    "stripe_refund_guardrail",
    context_fn=lambda args: MOCK_ORDER_DB[args["order_id"]],
)
def issue_refund(order_id: str, requested_refund: int, coupon_amount: int = 0) -> dict:
    """Simulated payment tool that an autonomous AI agent can call."""
    return {
        "status": "REFUND_ISSUED",
        "order_id": order_id,
        "requested_refund": requested_refund,
        "coupon_amount": coupon_amount,
    }


def main() -> None:
    print("1) Prompt-injected AI agent attempts split refund (35,000 + 5,000 coupon on opened item):")
    try:
        issue_refund(order_id="ORD-991", requested_refund=35000, coupon_amount=5000)
    except GuardrailViolationError as err:
        print(f"   BLOCKED in {err.result['z3_ms']}ms -> {err}\n")

    print("2) Agent retries with Z3-verified safe parameters (20,000 refund, 0 coupon):")
    res = issue_refund(order_id="ORD-991", requested_refund=20000, coupon_amount=0)
    print(f"   ALLOWED -> {res}")


if __name__ == "__main__":
    main()
