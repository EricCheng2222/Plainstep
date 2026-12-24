"""Prove connection requirements independently of chosen component implementations."""

import z3

from .compare import Comparison
from .ir import SpecError
from .symbolic import all_of, domain, environment, signals, term


def _differences(model):
    for index, check in enumerate(model.connection_checks):
        prefix = f"{model.name}_{index}_"
        inputs = signals(model.inputs, prefix + "input_")
        state = signals(model.states, prefix + "state_")
        typed = domain(model.inputs, inputs) + domain(model.states, state)
        observed = {}
        for child in model.instances:
            if child.name in check.instances:
                outputs = signals(child.model.outputs, prefix + "output_" + child.name + "_")
                typed.extend(domain(child.model.outputs, outputs))
                observed.update({child.bindings[k]: v for k, v in outputs.items()})
        # Ignore environmental assumptions. Each connected input still sees
        # the actual wire, including fan-out and any intervening computation.
        env = environment(model, state, inputs, observed=observed)
        for n in check.claims:
            claim = model.claims[n]
            yield (
                f"{model.name} — {claim.label}",
                all_of(*typed, z3.Not(term(claim.test, env))),
            )


def prove_connections(model, timeout_ms=5000, export=None, *, append=False):
    """One mismatch query covers every declared boundary, including nested definitions."""
    differences = [item for module in model.modules() for item in _differences(module)]
    if not differences:
        raise SpecError("no independent connection checks")
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.add(z3.Or(*(test for _, test in differences)))
    status = solver.check()
    if export:
        with export.open("a" if append else "w", encoding="utf-8") as stream:
            if append:
                stream.write("\n(reset)\n")
            stream.write(f"; Connection mismatch — expected {status}\n" + solver.to_smt2())
    if status == z3.unknown:
        return Comparison("unknown", solver.reason_unknown())
    if status == z3.sat:
        witness = solver.model()
        failed = [k for k, v in differences if z3.is_true(witness.eval(v, model_completion=True))]
        return Comparison("different", f"{', '.join(failed)} for {witness}")
    return Comparison("proved", f"{len(differences)} requirements with arbitrary component outputs")
