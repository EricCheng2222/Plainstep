"""Ask whether local claims determine each observable transition uniquely."""

from dataclasses import dataclass, field

import z3

from .ir import SpecError
from .proof import prove
from .reading import Reading
from .runtime import Frame, Machine
from .symbolic import domain, literal, read, signals, term, unroll


@dataclass
class Challenge:
    status: str
    message: str
    trace: list[Frame] = field(default_factory=list)
    outputs: dict = field(default_factory=dict)
    following: dict = field(default_factory=dict)

    def describe(self, model):
        lines = [self.status.upper() + " — " + self.message]
        if self.trace:
            reading = Reading(model)
            for f in self.trace:
                assignments = ", ".join(
                    f"{reading.noun(k)} = {reading.value(v)}"
                    for k, v in (f.state | f.inputs).items()
                )
                lines.append(f"Step {f.step}. {assignments}")
            last = self.trace[-1]
            for kind, original, alternative in (
                ("output", last.outputs, self.outputs),
                ("next state", last.next, self.following),
            ):
                for key, value in alternative.items():
                    if value != original[key]:
                        lines.append(
                            f"The {kind} {reading.noun(key)} could be {reading.value(value)} "
                            f"instead of {reading.value(original[key])}."
                        )
            lines.append("This alternative passes the local claims. Future steps were not checked.")
        return "\n".join(lines)


def _check_scope(model):
    if model.monitors:
        raise SpecError("challenge supports only single-step requirements and state invariants")
    # The alternative may replace all reported values. Keep the input domain and
    # state invariants independent of that replacement, including aliases via lets.
    depends = {s.name for s in model.outputs}

    def mentions_output(e):
        return (e.op == "ref" and e.value in depends) or any(mentions_output(a) for a in e.args)

    for eq in model.equations:
        if mentions_output(eq.expr):
            depends.add(eq.name)
    for c in model.claims:
        if c.kind in ("assume", "invariant") and mentions_output(c.test):
            raise SpecError(
                "challenge requires assumptions and invariants independent of outputs", c.at
            )


def _alternative(model, frame):
    outputs = signals(model.outputs, "alt_o_")
    following = signals(model.states, "alt_n_")
    env = {s.name: literal(s.type, s.initial) for s in model.constants}
    env.update(frame.inputs | frame.state | outputs)
    for eq in model.equations:
        if eq.name not in outputs:
            env[eq.name] = term(eq.expr, env)
    after = env | following
    for eq in model.equations:
        if eq.name not in outputs:
            after[eq.name] = term(eq.expr, after)
    constraints = domain(model.outputs, outputs) + domain(model.states, following)
    for c in model.checks:
        check = term(c.test, env, following)
        if c.trigger:
            check = z3.Implies(term(c.trigger, env), check)
        constraints.append(check)
        if c.kind == "invariant":
            constraints.append(term(c.test, after))
    differences = [v != frame.outputs[k] for k, v in outputs.items()]
    differences += [v != frame.following[k] for k, v in following.items()]
    return outputs, following, z3.And(*constraints, z3.Or(*differences))


def challenge(model, depth=12, timeout_ms=5000, *, proof=None):
    """Check uniqueness over arbitrary safe transitions, then seek a reachable gap."""
    _check_scope(model)
    if proof is None:
        proof = prove(model, depth, timeout_ms)
    if proof.status != "proved":
        return Challenge("unknown", "First establish safety. " + proof.summary(model))
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    arbitrary = unroll(model, 0)
    _, _, different = _alternative(model, arbitrary)
    status = solver.check(*arbitrary.constraints, arbitrary.safe, different)
    if status == z3.unsat:
        return Challenge(
            "unique", "The claims determine every output and next state on all reachable steps."
        )

    frames = []
    for i in range(depth):
        frame = unroll(model, i, reset=(i == 0))
        frames.append(frame)
        solver.add(*frame.constraints)
        outputs, following, different = _alternative(model, frame)
        status = solver.check(different)
        if status == z3.unknown:
            return Challenge("unknown", solver.reason_unknown())
        if status == z3.sat:
            solution = solver.model()
            machine = Machine(model)
            trace = [
                machine.step(
                    {s.name: read(solution, f.inputs[s.name], s.type) for s in model.inputs}
                )
                for f in frames
            ]
            return Challenge(
                "gap",
                f"Two transitions satisfy the written checks at step {i}.",
                trace,
                {s.name: read(solution, outputs[s.name], s.type) for s in model.outputs},
                {s.name: read(solution, following[s.name], s.type) for s in model.states},
            )
    return Challenge(
        "unknown", f"No reachable gap in {depth} steps. Uniqueness was not established."
    )
