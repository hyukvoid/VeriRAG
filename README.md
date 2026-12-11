# VeriRAG — Agent-First Z3 Formal Verification, Policy Linter & Guardrail Engine

> **AI writes the code & runs the tools. Z3 mathematically proves they can't be exploited.**  
> Unit tests only test examples the AI *thought* of. **VeriRAG** brings the **Z3 SMT Prover** into **Coding Agents (`SKILL.md` + MCP)**, **Python AI Agents (`@guardrail`)**, and **CI/CD (`verirag lint` / `verirag audit`)** — searching the *entire infinite input space* in **~20ms** with **zero external LLM API keys**.

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/)
[![MCP Ready](https://img.shields.io/badge/MCP-2.0%20Ready-6e56cf.svg)](https://modelcontextprotocol.io/)
[![Z3 Solver](https://img.shields.io/badge/SMT-Z3%20Prover-008080.svg)](https://github.com/Z3Prover/z3)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)

---

## The 19ms "Aha!" Moment — Finding Exploits That LLMs & Unit Tests Miss

Give a seemingly reasonable 6-rule e-commerce promo + refund policy ([`examples/ecommerce_promo_buggy.yaml`](examples/ecommerce_promo_buggy.yaml)) to `verirag audit`:

```bash
$ verirag audit examples/ecommerce_promo_buggy.yaml
[verirag audit] ecommerce_promo_buggy -> 1 LOOPHOLE(S) FOUND (1 invariant(s), 19ms)
  [LOOPHOLE FOUND] NO_NEGATIVE_NET_REVENUE: Combined VIP + promo + referral credit + partial refund must NEVER exceed the order subtotal.
    Exploit counterexample: {
      "order_subtotal": 300, "is_vip": true, "has_promo_code": true,
      "vip_discount": 60.0, "promo_discount": 45.0,
      "referral_credit": 195, "partial_refund": 1
    }
    # -> $301 total payout on a $300 order (-$1.00 net revenue) while obeying ALL 6 rules!
```

When paired with [`SKILL.md`](SKILL.md) and `verirag mcp`, your coding agent (**Claude Code / Cursor / Antigravity / Codex**) runs `verirag audit --json` autonomously, sees the exact Z3 counterexample, patches the logic, and loops until Z3 returns **`PROVEN_SAFE`**.

---

## Why VeriRAG? (What Frontier LLMs & `if/else` Cannot Do)

| Capability | Plain LLM / Thinking Model | Hand-Written `if/else` | **VeriRAG (Z3 SMT)** |
|---|---|---|---|
| **Tamper-Proof Agent Guardrail** | Prompt-injectable, 2–45s latency, paid API | Fast, single-point `True/False` only | **<5ms**, `$0`, disk-resident **immutable YAML Policy Packs** + `SMT-LIB2` proof |
| **Counterfactual Optimization** | Hallucinates fixes that break another rule | Cannot invert coupled equations | **`z3.Optimize`** computes the **minimal valid change** across `mutable` vars only |
| **Policy Contradiction Linter** | Misses hidden conflicts across clauses | Cannot lint its own rules | **`verirag lint`**: proves `UNSAT Core` contradictions, dead rules & redundancies |
| **Adversarial Loophole Finder** | Cannot prove absence of exploits | Requires manual fuzzing | **`verirag audit`**: proves `PROVEN_SAFE` or outputs an exact **exploit counterexample** |

---

## 30-Second Quickstart

### 1. Install
```bash
git clone https://github.com/hyukvoid/VeriRAG.git
cd VeriRAG
pip install -e .
```

### 2. Lint & Adversarially Audit Policies from the CLI
```bash
# Check for hidden contradictions, dead rules, or redundancies
verirag lint policies/stripe_refund_guardrail.yaml

# Ask Z3 to mathematically prove an invariant — or synthesize an exploit!
verirag audit policies/stripe_refund_guardrail.yaml
verirag audit policies/prod_deploy_guardrail.yaml
```

### 3. Protect Any Python AI Agent Tool with `@guardrail` (Zero LLM in the Loop)
Rules live **immutably on disk** in human-readable YAML (`policies/stripe_refund_guardrail.yaml`) using safe infix math (parsed via `ast.parse`, **zero `eval()`**):

```python
from backend.guardrail import guardrail, GuardrailViolationError

@guardrail(
    "stripe_refund_guardrail",
    context_fn=lambda args: {
        "refunded_today": 30000,      # Trusted DB state — never from chat text!
        "days_since_delivery": 5,
        "is_opened": True,
        "manager_approved": False,
    },
)
def issue_refund(requested_refund: int, coupon_amount: int = 0):
    return {"status": "refunded", "amount": requested_refund}

# Blocked in ~5ms even if the LLM was prompt-injected!
issue_refund(requested_refund=35000, coupon_amount=5000)
# -> raises GuardrailViolationError with violated clauses + Z3 safe_alternative!
```

### 4. Connect to Claude Desktop / Cursor / Antigravity / Windsurf (MCP)
Add to `claude_desktop_config.json` or `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "verirag": {
      "command": "verirag",
      "args": ["mcp"]
    }
  }
}
```
*(No `OPENAI_API_KEY` or `QWEN_API_KEY` needed — the host AI uses VeriRAG directly over local `stdio`.)*

---

## MCP Tools Included

### Core Z3 Guardrail, Solver & Audit Tools
| Tool | What It Does |
|---|---|
| `list_policy_packs` | Discover all immutable human-authored `.yaml` Policy Packs in `policies/` |
| `enforce_policy` | **Tamper-proof Z3 guardrail** against a disk-resident Policy Pack (`allow`, `violated_rules`, `safe_alternative`, `smt2`) |
| `verify_constraints` | Ad-hoc Z3 constraint solver & counterfactual optimizer using **clean infix strings** (`"rent + deposit * 0.06 / 12 <= 700000"`) or JSON AST |
| `lint_policy` | Formally detect global contradictions (`UNSAT Core`), unreachable dead rules, and redundant rules |
| `audit_loopholes` | Solve `All(rules) AND Not(invariant)` → returns `PROVEN_SAFE` or a concrete `exploit_counterexample` |
| `check_action_guardrail` | Quick ad-hoc action check when no YAML Policy Pack is registered yet |

### Optional Local Document Tools (Zero-Key Multilingual BM25)
`list_rule_documents`, `search_rules`, `read_rule_document`, `add_rule_document` (`.pdf`/`.md`/`.txt`), `remove_rule_document` — backed by an offline pure-Python BM25 retriever (`<5ms`, zero external binaries). Includes bilingual/Korean everyday eligibility & contract examples in `data/policies/`.

---

## Ready-to-Use YAML Policy Packs (`policies/`)
- [`stripe_refund_guardrail.yaml`](policies/stripe_refund_guardrail.yaml) — Split-refund defense, opened-item cap, coupon-stacking block, and global exposure invariant.
- [`prod_deploy_guardrail.yaml`](policies/prod_deploy_guardrail.yaml) — Production coverage gate, zero-CVE gate, Friday change-freeze, and DBA migration approval.
- [`saas_pricing_optimizer.yaml`](policies/saas_pricing_optimizer.yaml) — Multi-tier seat, annual discount, Enterprise SSO, and budget optimization.

---

## Optional: Visual Web Playground
Want an interactive React + FastAPI console with conflict graphs, step-by-step Z3 traces, and PDF drag-and-drop?

```bash
pip install -e ".[web]"
cp .env.example .env   # Configure any OpenAI-compatible LLM_BASE_URL / LLM_API_KEY / LLM_MODEL

verirag web                         # Terminal 1: FastAPI (127.0.0.1:8000)
cd frontend && npm install && npm run dev   # Terminal 2: Vite UI (localhost:5173)
```

---

## Run Tests
```bash
pytest backend/tests -v
```

## License
MIT License
