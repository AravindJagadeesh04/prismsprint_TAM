"""Tiny safe arithmetic evaluator. Formulas live in YAML and are evaluated here, never by an LLM."""
from __future__ import annotations

import ast
import operator as op
import re

_BIN = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv, ast.Pow: op.pow}
_UN = {ast.USub: op.neg, ast.UAdd: op.pos}
_FUNCS = {"min": min, "max": max}


class FormulaError(ValueError):
    pass


def _eval(node, env):
    if isinstance(node, ast.Expression):
        return _eval(node.body, env)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise FormulaError(f"unknown variable '{node.id}'")
        v = env[node.id]
        if v is None:
            raise FormulaError(f"variable '{node.id}' is missing")
        return v
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        return _BIN[type(node.op)](_eval(node.left, env), _eval(node.right, env))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UN:
        return _UN[type(node.op)](_eval(node.operand, env))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS:
        return _FUNCS[node.func.id](*(_eval(a, env) for a in node.args))
    raise FormulaError(f"unsupported expression: {ast.dump(node)[:60]}")


def evaluate(formula: str, env: dict) -> float:
    return float(_eval(ast.parse(formula, mode="eval"), env))


def evaluate_vec(formula: str, env: dict):
    """Same as evaluate but allows numpy arrays (used for Monte Carlo)."""
    return _eval(ast.parse(formula, mode="eval"), env)


def names_in(formula: str) -> set[str]:
    return {n.id for n in ast.walk(ast.parse(formula, mode="eval")) if isinstance(n, ast.Name)} - set(_FUNCS)


def _fmt(v: float) -> str:
    if float(v).is_integer() and 1800 <= v <= 2200:  # years
        return str(int(v))
    return f"{v:,.4g}"


def substitute(formula: str, env: dict, fmt=_fmt) -> str:
    """Render the formula with numbers in place of names, for the audit trail."""
    def repl(m):
        v = env.get(m.group(0))
        return m.group(0) if m.group(0) not in env else ("MISSING" if v is None else fmt(v))
    return re.sub(r"\b[A-Za-z_][A-Za-z0-9_]*\b", repl, formula)
