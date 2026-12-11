"""Safe Infix Expression Parser -> VeriRAG Whitelisted Constraint AST (ZERO eval()).

Parses human- and LLM-friendly mathematical/logical expressions such as:
    "monthly_rent + (deposit * 0.06 / 12) <= 700000"
    "19 <= age <= 34 and region in ('US', 'EU')"
    "implies(is_audit, retention_days >= 180)"
    "ite(is_annual, base_cost * 0.8, base_cost)"

Uses Python's `ast.parse(..., mode='eval')` purely as a syntax tree parser and walks
strictly whitelisted AST nodes. Never invokes eval(), exec(), attribute access, or
arbitrary function calls.
"""

from __future__ import annotations

import ast
from typing import Any


class ExprParseError(ValueError):
    """Raised when an infix expression contains invalid syntax or disallowed constructs."""


_BINOP_MAP: dict[type[ast.operator], str] = {
    ast.Add: "+",
    ast.Sub: "-",
    ast.Mult: "*",
    ast.Div: "/",
}

_CMPOP_MAP: dict[type[ast.cmpop], str] = {
    ast.Eq: "==",
    ast.NotEq: "!=",
    ast.Lt: "<",
    ast.LtE: "<=",
    ast.Gt: ">",
    ast.GtE: ">=",
}

_BOOLOP_MAP: dict[type[ast.boolop], str] = {
    ast.And: "and",
    ast.Or: "or",
}

_ALLOWED_FUNCS = {"implies", "ite", "sum", "abs", "min", "max", "not"}


def _const_node(val: Any) -> dict[str, Any]:
    return {"op": "const", "value": val, "args": []}


def _var_node(name: str) -> dict[str, Any]:
    return {"op": "var", "name": name, "args": []}


def _fold_minmax(op: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    if len(items) < 2:
        raise ExprParseError(f"'{op}' requires at least 2 arguments")
    cmp_op = "<=" if op == "min" else ">="
    acc = items[0]
    for nxt in items[1:]:
        acc = {
            "op": "ite",
            "args": [{"op": cmp_op, "args": [acc, nxt]}, acc, nxt],
        }
    return acc


def _walk(node: ast.AST) -> dict[str, Any]:
    if isinstance(node, ast.Expression):
        return _walk(node.body)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, (bool, int, float, str)):
            return _const_node(node.value)
        raise ExprParseError(f"Unsupported literal type: {type(node.value).__name__}")

    if isinstance(node, ast.Name):
        ident = node.id
        if ident == "true":
            return _const_node(True)
        if ident == "false":
            return _const_node(False)
        if ident.startswith("__"):
            raise ExprParseError(f"Disallowed identifier: {ident!r}")
        return _var_node(ident)

    if isinstance(node, ast.UnaryOp):
        operand = _walk(node.operand)
        if isinstance(node.op, ast.Not):
            return {"op": "not", "args": [operand]}
        if isinstance(node.op, ast.UAdd):
            return operand
        if isinstance(node.op, ast.USub):
            if operand.get("op") == "const" and isinstance(operand.get("value"), (int, float)) and not isinstance(operand.get("value"), bool):
                return _const_node(-operand["value"])
            return {"op": "-", "args": [_const_node(0), operand]}
        raise ExprParseError(f"Disallowed unary operator: {type(node.op).__name__}")

    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in _BINOP_MAP:
            raise ExprParseError(f"Disallowed binary operator: {op_type.__name__}")
        return {
            "op": _BINOP_MAP[op_type],
            "args": [_walk(node.left), _walk(node.right)],
        }

    if isinstance(node, ast.BoolOp):
        op_type = type(node.op)
        if op_type not in _BOOLOP_MAP:
            raise ExprParseError(f"Disallowed boolean operator: {op_type.__name__}")
        return {
            "op": _BOOLOP_MAP[op_type],
            "args": [_walk(v) for v in node.values],
        }

    if isinstance(node, ast.Compare):
        parts: list[dict[str, Any]] = []
        left = _walk(node.left)
        for op_obj, comparator in zip(node.ops, node.comparators):
            if isinstance(op_obj, (ast.In, ast.NotIn)):
                if not isinstance(comparator, (ast.Tuple, ast.List, ast.Set)):
                    raise ExprParseError("'in' / 'not in' right-hand side must be a tuple, list, or set")
                elems = [_walk(e) for e in comparator.elts]
                if not elems:
                    part = _const_node(isinstance(op_obj, ast.NotIn))
                else:
                    eqs = [{"op": "==", "args": [left, el]} for el in elems]
                    disj = eqs[0] if len(eqs) == 1 else {"op": "or", "args": eqs}
                    part = {"op": "not", "args": [disj]} if isinstance(op_obj, ast.NotIn) else disj
                parts.append(part)
                left = _walk(comparator) if not isinstance(comparator, (ast.Tuple, ast.List, ast.Set)) else left
                continue

            cmp_type = type(op_obj)
            if cmp_type not in _CMPOP_MAP:
                raise ExprParseError(f"Disallowed comparison operator: {cmp_type.__name__}")
            right = _walk(comparator)
            parts.append({"op": _CMPOP_MAP[cmp_type], "args": [left, right]})
            left = right

        if len(parts) == 1:
            return parts[0]
        return {"op": "and", "args": parts}

    if isinstance(node, ast.IfExp):
        return {
            "op": "ite",
            "args": [_walk(node.test), _walk(node.body), _walk(node.orelse)],
        }

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise ExprParseError("Only direct whitelisted function calls are allowed (no attribute/method calls)")
        if node.keywords:
            raise ExprParseError("Keyword arguments are not supported in constraint expressions")
        fname = node.func.id.lower()
        if fname not in _ALLOWED_FUNCS:
            raise ExprParseError(f"Disallowed function call: {node.func.id!r}. Allowed: {sorted(_ALLOWED_FUNCS)}")

        if fname == "sum":
            # Support both sum(a, b, c) and sum([a, b, c])
            if len(node.args) == 1 and isinstance(node.args[0], (ast.List, ast.Tuple)):
                inner = [_walk(e) for e in node.args[0].elts]
                return {"op": "sum", "args": inner}
            return {"op": "sum", "args": [_walk(a) for a in node.args]}

        args = [_walk(a) for a in node.args]
        if fname == "implies":
            if len(args) != 2:
                raise ExprParseError("'implies(a, b)' requires exactly 2 arguments")
            return {"op": "implies", "args": args}
        if fname == "ite":
            if len(args) != 3:
                raise ExprParseError("'ite(cond, then_val, else_val)' requires exactly 3 arguments")
            return {"op": "ite", "args": args}
        if fname == "abs":
            if len(args) != 1:
                raise ExprParseError("'abs(x)' requires exactly 1 argument")
            x = args[0]
            return {
                "op": "ite",
                "args": [{"op": "<", "args": [x, _const_node(0)]}, {"op": "-", "args": [_const_node(0), x]}, x],
            }
        if fname in ("min", "max"):
            return _fold_minmax(fname, args)
        if fname == "not":
            if len(args) != 1:
                raise ExprParseError("'not(x)' requires exactly 1 argument")
            return {"op": "not", "args": args}

    raise ExprParseError(f"Disallowed syntax node: {type(node).__name__}")


def parse_infix_expr(expr: str) -> dict[str, Any]:
    """Parse a safe infix expression string into a whitelisted ASTNode dict."""
    if not isinstance(expr, str) or not expr.strip():
        raise ExprParseError("Expression string must be non-empty")
    raw = expr.strip()
    # Allow common symbolic implication arrow `=>` as shorthand? Only if unambiguous:
    # Keep standard Python syntax + `implies(a, b)` for zero ambiguity with `>=` / `<=`.
    try:
        tree = ast.parse(raw, mode="eval")
    except SyntaxError as exc:
        raise ExprParseError(f"Syntax error in expression {raw!r}: {exc.msg}") from exc
    return _walk(tree)
