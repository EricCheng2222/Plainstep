"""Challenge a decision contract or an implementation's observable behavior."""

import math
from dataclasses import dataclass, field, replace

import z3

from .ir import BOOL, Claim, Expr, Signal, SpecError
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
    continuing: bool = False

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
            if self.continuing:
                lines.append(
                    "A controller can continue from this alternative and satisfy all deadlines "
                    "and safety checks for every legal future input sequence."
                )
            else:
                lines.append(
                    "This alternative passes the local claims. Future steps were not checked."
                )
        return "\n".join(lines)


def _check_scope(model):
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
    if model.instances:
        # Otherwise a producer's equation would fix its private wire even
        # while we ask whether the *requirements* actually determine it.
        model = replace(model, outputs=model.outputs + model.internal_outputs)
    _check_scope(model)
    if proof is None:
        proof = prove(model, depth, timeout_ms)
    if proof.status != "proved":
        return Challenge("unknown", "First establish safety. " + proof.summary(model))
    if model.monitors:
        return _temporal(model, timeout_ms)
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


def _temporal(model, timeout_ms):
    """Reopen all outputs and state updates, retaining the original deadline monitors.

    Use *raw* input observations so that a reachable prefix replays on the
    closed implementation, even if its decisions inspect additional inputs.
    """
    from .contract import MAX_ACTIONS, Contract, Decision, Feature, observations
    from .game import solve

    count = math.prod(s.type.size for s in model.outputs + model.states)
    if count > MAX_ACTIONS:
        return Challenge(
            "unknown", f"Temporal challenge needs {count} joint actions. Limit is {MAX_ACTIONS}."
        )
    # Internal names cannot collide with author identifiers, including compact source.
    decisions = [
        Decision(s.name, Signal(f"alt.{s.name}", s.type, s.at), state)
        for state, group in ((False, model.outputs), (True, model.states))
        for s in group
    ]
    ports = {d.name: d.port for d in decisions}

    def free(eq):
        if eq.name not in ports:
            return eq
        port = ports[eq.name]
        return replace(eq, expr=Expr("ref", eq.at, value=port.name, type=port.type))

    open_model = replace(
        model,
        inputs=(*model.inputs, *ports.values()),
        equations=tuple(map(free, model.equations)),
        updates=tuple(map(free, model.updates)),
    )
    contract = Contract(open_model, [], decisions, [], model.inputs)
    tests = [Feature(s.name, Expr("ref", s.at, value=s.name, type=s.type)) for s in model.inputs]
    try:
        inputs = observations(contract, tests, timeout_ms=timeout_ms)
        strategy = solve(contract, inputs)
    except SpecError as err:
        if str(err).startswith("INCONCLUSIVE"):
            return Challenge("unknown", str(err))
        raise
    if not strategy.states:
        return Challenge("unknown", "The game and the closed proof disagree about reset.")
    parent = {strategy.states[0]: None}
    for row in strategy.selections:
        if row.other_winner is None:
            parent.setdefault(row.move.successor, row)
            continue
        path = [row]
        while (prev := parent[path[-1].state]) is not None:
            path.append(prev)
        machine = Machine(model)
        trace = [machine.step(entry.observation.inputs) for entry in reversed(path)]
        last = trace[-1]
        # Every earlier move on this path was forced, so the prefix must
        # reach this same state on the original controller.
        if tuple(last.state[s.name] for s in model.states) != row.state[: len(model.states)]:
            return Challenge("unknown", "The alternative prefix failed to replay.")
        actual = tuple((last.next if d.state else last.outputs)[d.name] for d in decisions)
        alternative = row.other_winner if actual == row.move.action else row.move.action
        outputs, following = {}, {}
        for d, value in zip(decisions, alternative, strict=True):
            (following if d.state else outputs)[d.name] = value
        return Challenge(
            "gap",
            f"Two transitions preserve future safety at step {last.step}.",
            trace,
            outputs,
            following,
            continuing=True,
        )
    return Challenge(
        "unique", "The checks and deadlines force every reachable output and next state."
    )


def _with_policies(document):
    """Recompute certified choices on the alternative wires, leaving ordinary IP open."""
    model = document.model
    rules = []
    for op, equations in (("ref", model.equations), ("next", model.updates)):
        for eq in equations:
            if eq.name in document.policy_symbols:
                lhs = Expr(op, eq.at, value=eq.name, type=eq.expr.type)
                same = Expr("eq", eq.at, (lhs, eq.expr), type=BOOL)
                rules.append(Claim("require", f"Certified decision {eq.name}", same, eq.at))
    return replace(model, claims=model.claims + tuple(rules))


def challenge_document(document, depth=12, timeout_ms=5000, *, proof=None, requirements_only=False):
    """Preserve the boundary between an author's choices and synthesized memory."""
    if document.synthesis is None:
        return challenge(document.model, depth, timeout_ms, proof=proof)
    if proof is None:
        proof = prove(document.model, depth, timeout_ms)
    if proof.status != "proved":
        return Challenge("unknown", "First establish safety. " + proof.summary(document.model))
    if document.model.instances:
        if document.ties:
            return Challenge(
                "gap",
                f"Included controllers have {document.ties} unresolved ties when checked independently.\n"
                + document.synthesis,
            )
        model = document.model if requirements_only else _with_policies(document)
        result = challenge(model, depth, timeout_ms, proof=proof)
        if not requirements_only:
            result.message += " This includes the certified component policies."
        return result
    if document.tied_alternative:
        return Challenge(
            "gap",
            "Equally preferred decisions remain. Declaration order breaks the tie.\n"
            + document.tied_alternative,
        )
    if document.hard_alternative:
        if requirements_only:
            return Challenge(
                "gap",
                "The hard requirements allow more than one decision.\n" + document.hard_alternative,
            )
        return Challenge(
            "unique",
            "The written preferences resolve all remaining choices. "
            "The hard requirements alone allow another decision.\n" + document.hard_alternative,
        )
    return Challenge("unique", "The hard requirements force all reachable controller decisions.")
