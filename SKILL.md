---
name: verirag-formal-verification
description: Use VeriRAG (Z3 SMT Prover) to formally lint business rules, find hidden edge-case exploits (counterexamples) in pricing/refund/permission/agent logic, and enforce immutable runtime guardrails with zero external API keys.
---

# VeriRAG — Agent-First Formal Verification Skill

Use this skill whenever you write, modify, or review **business rules, pricing/discount formulas, refund/payout caps, permission gates, SLA/contract eligibility, or AI agent tool guardrails**.

Unit tests (`pytest`) only test examples you *thought* of. **VeriRAG (Z3)** mathematically searches the *entire infinite input space* in ~20ms and either proves your logic `PROVEN_SAFE` or hands you an exact **exploit counterexample** you missed.

---

## Autonomous Verify-Fix Loop (Coding Agents)

Whenever you implement or edit non-trivial rule/limit logic:

1. **Express the rules & safety invariant in a YAML Policy Pack** (using safe infix math, zero `eval()`):
   ```yaml
   policy_id: my_feature_policy
   variables:
     order_total:   { type: Int, mutable: false }
     discount_amt:  { type: Int, mutable: true }
     refund_amt:    { type: Int, mutable: true }
   rules:
     - id: DOMAIN
       expr: "order_total >= 0 and discount_amt >= 0 and refund_amt >= 0"
     - id: MAX_DISCOUNT
       expr: "discount_amt <= order_total * 0.5"
   invariants:
     - id: NO_NEGATIVE_REVENUE
       description: "Total discount + refund can never exceed the order total."
       expr: "discount_amt + refund_amt <= order_total"
   ```

2. **Lint for contradictions & dead rules:**
   ```bash
   verirag lint path/to/policy.yaml --json
   ```
   - If `consistent == false`, inspect `contradictions` (`UNSAT Core`) and resolve the conflicting clauses.
   - If `dead_rules` is non-empty, remove or fix unreachable conditions.

3. **Adversarially hunt for exploits:**
   ```bash
   verirag audit path/to/policy.yaml --json
   ```
   - If `status == "LOOPHOLE_FOUND"`, read `exploit_counterexample` (exact variable assignment that satisfies ALL rules while breaking the invariant!).
   - Patch your business logic AND policy rules to close the exploit.
   - Re-run `verirag audit --json` until `all_safe == true` (`PROVEN_SAFE`).

4. **Enforce at runtime (for AI agent tools):**
   - Wrap sensitive Python tool functions with `@guardrail("my_feature_policy", context_fn=...)` from `backend.guardrail`, OR call the MCP tool `enforce_policy(policy_id, action_params, context_params)` before executing irreversible actions.

---

## MCP Tools Quick Reference (`verirag mcp`)

| Tool | When to Call |
|---|---|
| `audit_loopholes` | Prove an invariant holds across ALL inputs or synthesize an exploit counterexample |
| `lint_policy` | Detect hidden rule contradictions (`UNSAT Core`), dead rules, and redundant rules |
| `enforce_policy` | Tamper-proof runtime guardrail against a disk-resident YAML Policy Pack |
| `verify_constraints` | Ad-hoc multi-constraint solving, feasible `[min, max]` ranges, and minimal counterfactuals |
| `search_rules` / `read_rule_document` | Optional offline BM25 search over local `.pdf` / `.md` / `.txt` policy documents |
