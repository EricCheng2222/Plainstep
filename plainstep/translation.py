"""Shared reference relation for software translation validation."""

import z3

from .compare import Comparison
from .symbolic import all_of, domain, environment, signals, term


def reference(model):
    inputs = signals(model.inputs, "input_")
    state = signals(model.states, "state_")
    env = environment(model, state, inputs)
    typed = all_of(*domain(model.inputs, inputs), *domain(model.states, state))
    legal = all_of(*(term(c.test, env) for c in model.assumptions))
    outputs = {s.name: env[s.name] for s in model.outputs}
    following = {e.name: term(e.expr, env) for e in model.updates}
    return inputs, state, typed, legal, outputs, following


def feasible(model, timeout_ms):
    _, _, typed, legal, _, _ = reference(model)
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.add(typed, legal)
    status = solver.check()
    if status == z3.unsat:
        return Comparison("inconsistent", "assumptions permit no input")
    if status == z3.unknown:
        return Comparison("unknown", solver.reason_unknown())
    return None
