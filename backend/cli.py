"""Unified VeriRAG CLI (`verirag mcp | lint | audit | web`)."""

from __future__ import annotations

import argparse
import json
import sys

from backend.policy_audit import audit_policy_loopholes, lint_policy_pack
from backend.policy_pack import load_policy_pack


def _cmd_lint(args: argparse.Namespace) -> int:
    pack = load_policy_pack(args.policy)
    res = lint_policy_pack(pack, as_of_date=args.as_of_date)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        status = "CONSISTENT (SAT)" if res["consistent"] else "CONTRADICTION FOUND (UNSAT)"
        print(f"[verirag lint] {res['policy_id']} -> {status} ({res['active_rule_count']} rules, {res['elapsed_ms']}ms)")
        for c in res["contradictions"]:
            print(f"  [CONTRADICTION] {c['rule_id']} ({c['clause']}): {c['summary']}")
        for d in res["dead_rules"]:
            print(f"  [DEAD RULE]     {d['rule_id']} ({d['clause']}): {d['reason']}")
        for r in res["redundant_rules"]:
            print(f"  [REDUNDANT]     {r['rule_id']} ({r['clause']}): {r['reason']}")
        if res["consistent"] and not res["dead_rules"] and not res["redundant_rules"]:
            print("  No contradictions, dead rules, or redundant rules detected.")
    return 0 if res["consistent"] and not res["dead_rules"] else 1


def _cmd_audit(args: argparse.Namespace) -> int:
    pack = load_policy_pack(args.policy)
    extra = [{"id": f"INV_CLI_{i+1}", "expr": e} for i, e in enumerate(args.invariant or [])]
    res = audit_policy_loopholes(pack, extra_invariants=extra, as_of_date=args.as_of_date)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        header = "ALL PROVEN SAFE" if res["all_safe"] else f"{res['loopholes_found']} LOOPHOLE(S) FOUND"
        print(f"[verirag audit] {res['policy_id']} -> {header} ({res['audited_count']} invariant(s), {res['elapsed_ms']}ms)")
        for item in res["results"]:
            if item["safe"]:
                print(f"  [PROVEN SAFE]    {item['invariant_id']}: {item.get('description') or ''}")
            else:
                print(f"  [LOOPHOLE FOUND] {item['invariant_id']}: {item.get('description') or ''}")
                print(f"    Exploit counterexample: {json.dumps(item['exploit_counterexample'], ensure_ascii=False)}")
    return 0 if res["all_safe"] else 1


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="verirag",
        description="VeriRAG — Deterministic Z3 Policy Guardrail, Constraint Optimizer & Contradiction Linter",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_mcp = sub.add_parser("mcp", help="Run the Zero-API-Key VeriRAG MCP Server")
    p_mcp.add_argument(
        "--transport",
        choices=["stdio", "sse", "streamable-http"],
        default="stdio",
        help="MCP transport protocol (default: stdio)",
    )

    p_lint = sub.add_parser("lint", help="Formally lint a YAML policy pack for contradictions & dead rules")
    p_lint.add_argument("policy", help="Policy ID (in policies/) or path to a .yaml file")
    p_lint.add_argument("--as-of-date", default=None, help="ISO evaluation date (YYYY-MM-DD)")
    p_lint.add_argument("--json", action="store_true", help="Output raw JSON")

    p_audit = sub.add_parser("audit", help="Adversarially search for loopholes violating safety invariants")
    p_audit.add_argument("policy", help="Policy ID (in policies/) or path to a .yaml file")
    p_audit.add_argument(
        "--invariant",
        action="append",
        default=[],
        help="Extra infix invariant expression that must always hold (repeatable)",
    )
    p_audit.add_argument("--as-of-date", default=None, help="ISO evaluation date (YYYY-MM-DD)")
    p_audit.add_argument("--json", action="store_true", help="Output raw JSON")

    sub.add_parser("web", help="Run the optional FastAPI Web Playground server (127.0.0.1:8000)")

    args = parser.parse_args()
    if args.command == "mcp":
        from backend.mcp_server import _retriever, mcp

        _retriever.build_index()
        mcp.run(transport=args.transport)
        return
    if args.command == "lint":
        sys.exit(_cmd_lint(args))
    if args.command == "audit":
        sys.exit(_cmd_audit(args))
    if args.command == "web":
        from backend.main import run_server

        run_server()
        return


if __name__ == "__main__":
    main()
