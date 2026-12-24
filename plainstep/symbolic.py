"""Finite two-valued symbolic semantics. Bit-vector comparisons are unsigned."""

from __future__ import annotations

from dataclasses import dataclass

import z3

from .ir import BOOL

_OPS = {
    "and": z3.And,
    "or": z3.Or,
    "xor": z3.Xor,
    "not": z3.Not,
    "if": z3.If,
    "eq": lambda a, b: a == b,
    "ne": lambda a, b: a != b,
    "lt": z3.ULT,
    "le": z3.ULE,
    "gt": z3.UGT,
    "ge": z3.UGE,
    "add": lambda a, b: a + b,
    "sub": lambda a, b: a - b,
    "mul": lambda a, b: a * b,
    "bnot": lambda a: ~a,
    "band": lambda a, b: a & b,
    "bor": lambda a, b: a | b,
    "bxor": lambda a, b: a ^ b,
    "concat": z3.Concat,
}


def all_of(*terms):
    """SMT-LIB's and/or operators need two or more operands.

    Z3 also accepts zero or one. Its printer spells a nullary And as the
    undeclared symbol 'and', so normalize the short cases before export.
    """
    if len(terms) < 2:
        return terms[0] if terms else z3.BoolVal(True)
    return z3.And(*terms)


def any_of(*terms):
    if len(terms) < 2:
        return terms[0] if terms else z3.BoolVal(False)
    return z3.Or(*terms)


def variable(typ, name):
    return z3.Bool(name) if typ == BOOL else z3.BitVec(name, typ.width)


def literal(typ, value):
    if typ == BOOL:
        return z3.BoolVal(value)
    return z3.BitVecVal(typ.encode(value), typ.width)


def read(solution, var, typ):
    value = solution.eval(var, model_completion=True)
    return z3.is_true(value) if typ == BOOL else typ.decode(value.as_long())


def term(expr, env, following=None):
    if expr.op == "literal":
        return literal(expr.type, expr.value)
    if expr.op == "ref":
        return env[expr.value]
    if expr.op == "next":
        return following[expr.value]
    args = [term(a, env, following) for a in expr.args]
    if expr.op == "bit":
        return z3.Extract(expr.value, expr.value, args[0]) == 1
    if expr.op == "resize":
        diff = expr.value - args[0].size()
        if diff < 0:
            return z3.Extract(expr.value - 1, 0, args[0])
        return z3.ZeroExt(diff, args[0])
    return _OPS[expr.op](*args)


def environment(model, state, inputs, *, observed=None):
    env = {s.name: literal(s.type, s.initial) for s in model.constants} | state | inputs
    for eq in model.equations:
        if observed is not None and eq.name in observed:
            env[eq.name] = observed[eq.name]
        else:
            env[eq.name] = term(eq.expr, env)
    return env


def signals(group, prefix):
    return {s.name: variable(s.type, prefix + s.name) for s in group}


def domain(group, symbols):
    return [z3.ULT(symbols[s.name], s.type.size) for s in group if s.type.size < 1 << s.type.width]


def timers(model, index):
    return {
        c.label: z3.BitVec(f"history{index}_{n}", c.within) for n, c in enumerate(model.monitors)
    }


@dataclass
class SymbolicStep:
    inputs: dict
    state: dict
    outputs: dict
    following: dict
    constraints: list
    safe: z3.BoolRef
    goals: dict


def unroll(model, index, reset=False, *, implementation=None):
    """One step. An implementation can supply real output and next-state expressions."""
    inputs = signals(model.inputs, f"i{index}_")
    state = signals(model.states, f"s{index}_")
    later = signals(model.states, f"s{index + 1}_")
    due = timers(model, index)
    future = timers(model, index + 1)
    constraints = domain(model.inputs, inputs) + domain(model.states, state)
    # Assumptions always describe the reference input domain. A faulty output
    # must never be able to exclude its own counterexample.
    reference = environment(model, state, inputs)
    constraints += [term(c.test, reference) for c in model.assumptions]
    if implementation is None:
        env = reference
        following = {eq.name: term(eq.expr, env) for eq in model.updates}
    else:
        observed, following, relation = implementation(index, state, inputs)
        env = environment(model, state, inputs, observed=observed)
        constraints.extend(relation)
    constraints += [later[key] == value for key, value in following.items()]
    if reset:
        constraints += [state[s.name] == literal(s.type, s.initial) for s in model.states]
        constraints += [d == 0 for d in due.values()]

    checks, goals = [], {}
    after = None
    for c in model.claims:
        if c.kind == "assume":
            continue
        test = term(c.test, env, following)
        if c.kind == "cover":
            goals[c.label] = test
            continue
        active = term(c.trigger, env) if c.trigger else z3.BoolVal(True)
        if c.trigger:
            goals[c.label] = active
        if c.kind == "invariant":
            if after is None:
                after = environment(model, following, inputs)
            checks.extend((test, term(c.test, after)))
        elif c.within is not None:
            history = due[c.label]
            last = c.within - 1
            checks.append(z3.Or(test, z3.Extract(last, last, history) == 0))
            new = z3.If(active, z3.BitVecVal(1, c.within), 0)
            update = z3.If(test, 0, (history << 1) | new)
            constraints.append(future[c.label] == update)
        else:
            checks.append(z3.Implies(active, test))
    return SymbolicStep(
        inputs,
        state,
        {s.name: env[s.name] for s in model.outputs},
        following,
        constraints,
        all_of(*checks),
        goals,
    )
