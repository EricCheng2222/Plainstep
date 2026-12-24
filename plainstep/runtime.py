"""Concrete reference semantics and the language-independent trace protocol."""

from __future__ import annotations

import json
import operator
from dataclasses import asdict, dataclass

from .ir import Model, SpecError

BINARY = {
    "and": operator.and_,
    "or": operator.or_,
    "xor": operator.xor,
    "eq": operator.eq,
    "ne": operator.ne,
    "lt": operator.lt,
    "gt": operator.gt,
    "le": operator.le,
    "ge": operator.ge,
    "add": operator.add,
    "sub": operator.sub,
    "mul": operator.mul,
    "band": operator.and_,
    "bor": operator.or_,
    "bxor": operator.xor,
}


def evaluate(e, env, following=None):
    op = e.op
    if op == "ref":
        return env[e.value]
    if op == "next":
        return following[e.value]
    if op == "literal":
        return e.value
    if op == "if":
        test, yes, no = e.args
        return evaluate(yes if evaluate(test, env, following) else no, env, following)
    args = [evaluate(a, env, following) for a in e.args]
    if op == "not":
        return not args[0]
    if op == "bit":
        return bool((args[0] >> e.value) & 1)
    if op == "bnot":
        value = ~args[0]
    elif op == "resize":
        value = args[0]
    elif op == "concat":
        value = (args[0] << e.args[1].type.width) | args[1]
    else:
        value = BINARY[op](*args)
    return value % e.type.size if e.type.kind == "unsigned" else value


def validate(signals, actual, context):
    if type(actual) is not dict:
        raise SpecError(f"{context} must be an object")
    expected = {s.name for s in signals}
    if actual.keys() != expected:
        missing = sorted(expected - actual.keys())
        extra = sorted(map(str, actual.keys() - expected))
        raise SpecError(f"{context} has missing keys {missing} and extra keys {extra}")
    for s in signals:
        if not s.type.accepts(actual[s.name]):
            raise SpecError(f"{context}.{s.name} expects {s.type}, found {actual[s.name]!r}")


def environment(model, state, inputs):
    env = {s.name: s.initial for s in model.constants} | state | inputs
    for eq in model.equations:
        env[eq.name] = evaluate(eq.expr, env)
    return env


def transition(model, state, inputs):
    """Given typed values, return combinational values and the simultaneous next state."""
    env = environment(model, state, inputs)
    following = {eq.name: evaluate(eq.expr, env) for eq in model.updates}
    return env, following


@dataclass
class Frame:
    step: int
    state: dict
    inputs: dict
    outputs: dict
    next: dict
    failures: list[str]
    hits: list[str]
    pending: dict[str, int]

    def to_dict(self):
        return asdict(self)


class Machine:
    """Runs from reset. A rejected input does not advance the machine."""

    def __init__(self, model: Model):
        self.model = model
        self.state = model.initial()
        self.pending = {}
        self._history = {}
        self.index = 0

    def position(self):
        """Everything that affects future steps, including all outstanding triggers."""
        return (
            tuple(self.state[s.name] for s in self.model.states),
            tuple(self._history.get(c.label, 0) for c in self.model.monitors),
        )

    def fork(self):
        other = Machine(self.model)
        other.state = self.state.copy()
        other.pending = self.pending.copy()
        other._history = self._history.copy()
        other.index = self.index
        return other

    def step(self, inputs: dict) -> Frame:
        m = self.model
        validate(m.inputs, inputs, "inputs")
        env, following = transition(m, self.state, inputs)
        for c in m.assumptions:
            if not evaluate(c.test, env):
                raise SpecError(f"input violates assumption {c.label!r} (line {c.at.line})")
        after = None
        failures, hits, timers = [], [], {}
        for c in m.claims:
            if c.kind == "assume":
                continue
            test = evaluate(c.test, env, following)
            active = c.trigger is None or evaluate(c.trigger, env)
            if c.kind == "cover":
                if test:
                    hits.append(c.label)
                continue
            if c.trigger and active:
                hits.append(c.label)
            if c.kind == "invariant":
                if after is None:
                    after = environment(m, following, inputs)
                ok = test and evaluate(c.test, after)
            elif c.within is not None:
                # Keep later obligations even when an earlier deadline is missed.
                history = self._history.get(c.label, 0)
                ok = test or history.bit_length() < c.within
                history = 0 if test else ((history << 1) | active) & ((1 << c.within) - 1)
                self._history[c.label] = history
                if history:
                    timers[c.label] = c.within - history.bit_length() + 1
            else:
                ok = not active or test
            if not ok:
                failures.append(c.label)
        frame = Frame(
            self.index,
            self.state.copy(),
            inputs.copy(),
            {s.name: env[s.name] for s in m.outputs},
            following.copy(),
            failures,
            hits,
            timers.copy(),
        )
        self.state, self.pending = following, timers
        self.index += 1
        return frame


def _object(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise SpecError("duplicate JSON key")
    return data


def replay(model, lines):
    """Read JSON Lines. Supplied state, outputs and next are checked exactly."""
    machine = Machine(model)
    fields = {"step", "inputs", "state", "outputs", "next", "hits", "failures", "pending"}
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line, object_pairs_hook=_object)
            if type(row) is not dict or "inputs" not in row:
                raise SpecError("expected a JSON object containing 'inputs'")
            if extra := row.keys() - fields:
                raise SpecError(f"unknown trace keys {sorted(extra)}")
            frame = machine.step(row["inputs"])
            for key, signals in (
                ("state", model.states),
                ("outputs", model.outputs),
                ("next", model.states),
            ):
                if key in row:
                    validate(signals, row[key], key)
                if key in row and row[key] != getattr(frame, key):
                    raise SpecError(
                        f"expected {key} {getattr(frame, key)!r}, observed {row[key]!r}"
                    )
            for key in ("step", "hits", "failures", "pending"):
                if key in row and json.dumps(row[key], sort_keys=True) != json.dumps(
                    getattr(frame, key), sort_keys=True
                ):
                    raise SpecError(
                        f"expected {key} {getattr(frame, key)!r}, observed {row[key]!r}"
                    )
        except ValueError as err:
            raise SpecError(f"trace line {number}: {err}") from None
        yield frame
    if not machine.index:
        raise SpecError("trace is empty")
