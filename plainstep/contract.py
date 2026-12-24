"""Type an open controller and find exactly which input distinctions it can see."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

import z3

from .behavior import Sentence
from .compiler import Checker
from .english import English
from .ir import BOOL, Equation, Expr, Model, Signal, SpecError, Value
from .reading import _CONNECTIVES
from .symbolic import any_of, domain, environment, literal, read, signals, term

# These are search budgets. Crossing a budget says nothing about realizability.
MAX_ACTIONS = 256
MAX_OBSERVATIONS = 1024
TIMEOUT = 5000


@dataclass(frozen=True)
class Decision:
    name: str
    port: Signal  # Temporary action input. Removed by synthesis.
    state: bool


@dataclass(frozen=True)
class Preference:
    expr: Expr
    maximize: bool
    label: str
    guard: Expr | None = None


@dataclass
class Contract:
    model: Model
    rows: list[Sentence]
    decisions: list[Decision]
    preferences: list[Preference]
    inputs: tuple[Signal, ...]


def parse_contract(rows: list[Sentence]) -> Contract:
    """Replace an open output or next value with an independent, typed action."""
    declarations = {}
    choice_count = 0
    ordinary, wishes = [], []
    for at, sentence in rows:
        text = sentence.lower()
        if match := re.fullmatch(r"the system (chooses|controls|decides whether) (.+)", text):
            state = match[1] == "controls"
            declarations[at] = state
            choice_count += 1  # A group can declare several decisions at one location.
            verb = "remembers" if state else "reports"
            item = ("whether " if match[1] == "decides whether" else "") + match[2]
            ordinary.append((at, f"The system {verb} {item}"))
        elif text.startswith(("prefer that ", "maximize ", "minimize ")) or (
            text.startswith("whenever ") and ", prefer that " in text
        ):
            wishes.append((at, sentence))
        else:
            ordinary.append((at, sentence))
    if not declarations:
        raise SpecError(
            "declare a choice with 'The system chooses' or 'The system controls'", rows[0][0]
        )
    language = English(ordinary)
    parsed = language.parse()
    decisions = []
    for _, signal in list(parsed.declarations):
        if signal.at not in declarations:
            continue
        state = declarations[signal.at]
        if any(eq.name == signal.name for _, eq in parsed.equations) or any(
            eq.name == signal.name for eq in parsed.updates
        ):
            raise SpecError("a synthesized decision cannot also have an explicit rule", signal.at)
        port = Signal(f"_choice_{signal.name}", signal.type, signal.at)
        decisions.append(Decision(signal.name, port, state))
        parsed.declarations.append(("input", port))
        equation = Equation(signal.name, Expr("ref", signal.at, value=port.name), signal.at)
        if state:
            parsed.updates.append(equation)
        else:
            parsed.equations.append(("emit", equation))
    if len(decisions) != choice_count:
        raise SpecError("each choice must declare a distinct decision", next(iter(declarations)))
    checker = Checker(parsed)
    model = checker.build()
    if not model.checks:
        raise SpecError("synthesis needs at least one hard requirement", decisions[0].port.at)
    count = math.prod(d.port.type.size for d in decisions)
    if count > MAX_ACTIONS:
        raise SpecError(
            f"INCONCLUSIVE: {count} joint actions exceed the search budget of {MAX_ACTIONS}",
            decisions[0].port.at,
        )
    preferences = []
    for at, sentence in wishes:
        language.at = at
        text = sentence.lower()
        guard = None
        if text.startswith(("maximize ", "minimize ")):
            expr = checker.check(language.expr(text.split(" ", 1)[1]))
            if expr.type.kind != "unsigned":
                raise SpecError("maximize or minimize an unsigned quantity", at)
            maximize = text.startswith("maximize ")
        else:
            if text.startswith("whenever "):
                condition, desired = text[9:].split(", prefer that ", 1)
                guard = checker.check(language.expr(condition), BOOL)
            else:
                desired = text.removeprefix("prefer that ")
            if " becomes " in desired or desired.endswith(" stays the same"):
                key, value = language.action(desired)
                expr = Expr("eq", at, (Expr("next", at, value=key), value))
            else:
                expr = language.expr(desired)
            expr = checker.check(expr, BOOL, post=True)
            maximize = True
        preferences.append(Preference(expr, maximize, sentence + ".", guard))
    external = tuple(s for s in model.inputs if not s.name.startswith("_choice_"))
    return Contract(model, ordinary, decisions, preferences, external)


def describe(e: Expr, model: Model) -> str:
    """Spell a typed English expression using its original vocabulary."""
    if e.op == "ref":
        return model.phrases[e.value]
    if e.op == "literal":
        return model.phrases[e.value] if e.type.members else str(e.value)
    if e.op == "not":
        return f"not ({describe(e.args[0], model)})"
    a, b = (describe(arg, model) for arg in e.args)
    if e.op in ("eq", "ne") and e.args[0].type == BOOL:
        a, b = f"({a})", f"({b})"
    return f"({a} {_CONNECTIVES[e.op]} {b})"


@dataclass(frozen=True)
class Feature:
    phrase: str
    expr: Expr


@dataclass
class Observation:
    values: tuple[Value, ...]
    inputs: dict[str, Value]


def features(contract: Contract) -> list[Feature]:
    """Cut the expression graph at input-only observations.

    Equal observations imply identical checks, updates and preference scores
    for each fixed state and action. In particular a 64-bit comparison needs
    just one Boolean observation, not 2**64 concrete input values.
    """
    m = contract.model
    external = {s.name for s in contract.inputs}
    action_names = {d.port.name for d in contract.decisions}
    equations = {eq.name: eq.expr for eq in m.equations}
    updates = {eq.name: eq.expr for eq in m.updates}
    dependencies = {}

    def support(expr):
        if expr.op == "next":
            return support(updates[expr.value])
        if expr.op == "ref":
            return dependencies.get(expr.value, {expr.value})
        return set().union(*(support(a) for a in expr.args))

    for key, expression in equations.items():
        dependencies[key] = support(expression)
    for claim in m.assumptions:
        if not support(claim.test) <= external:
            raise SpecError(
                "assumptions cannot restrict a decision, even through a derived fact", claim.at
            )
    result = {}

    def visit(e):
        deps = support(e)
        if not deps.intersection(external):
            return
        if deps <= external and (e.op == "ref" or e.op in ("eq", "ne", "lt", "le", "gt", "ge")):
            phrase = describe(e, m)
            result.setdefault(phrase, Feature(phrase, e))
        elif e.op == "ref":
            visit(equations[e.value])
        else:
            for arg in e.args:
                visit(arg)

    for claim in m.checks:
        if claim.trigger:
            visit(claim.trigger)
        visit(claim.test)
    for update in m.updates:
        visit(update.expr)
    for wish in contract.preferences:
        if wish.guard:
            if support(wish.guard) & action_names:
                raise SpecError(
                    "a preference guard must be independent of the decisions", wish.guard.at
                )
            visit(wish.guard)
        if not support(wish.expr) & action_names:
            raise SpecError(
                "a preference must depend on a decision. Use 'becomes' to prefer a next state",
                wish.expr.at,
            )
        visit(wish.expr)
    return list(result.values())


def checked(solver):
    status = solver.check()
    if status == z3.unknown:
        raise SpecError(f"INCONCLUSIVE: solver returned unknown ({solver.reason_unknown()})")
    return status


def observations(
    contract: Contract, tests: list[Feature], *, timeout_ms=TIMEOUT
) -> list[Observation]:
    """Obtain one witness per realizable observation, including correlated predicates."""
    m = contract.model
    inputs = signals(m.inputs, "input_")
    env = environment(m, signals(m.states, "state_"), inputs)
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.add(*domain(m.inputs, inputs), *(term(c.test, env) for c in m.assumptions))
    terms = [term(feature.expr, env) for feature in tests]
    result = []
    while checked(solver) == z3.sat:
        if len(result) >= MAX_OBSERVATIONS:
            raise SpecError(
                f"INCONCLUSIVE: more than {MAX_OBSERVATIONS} observable input cases. "
                "Use input-only comparisons to group large data domains."
            )
        witness = solver.model()
        values = tuple(read(witness, t, f.expr.type) for t, f in zip(terms, tests, strict=True))
        example = {s.name: read(witness, inputs[s.name], s.type) for s in contract.inputs}
        result.append(Observation(values, example))
        solver.add(
            any_of(
                *(
                    t != literal(f.expr.type, v)
                    for t, f, v in zip(terms, tests, values, strict=True)
                )
            )
        )
    if not result:
        raise SpecError("INCONSISTENT: the assumptions exclude every input", m.assumptions[0].at)
    # Never let the solver's model enumeration order choose an implementation.
    return sorted(result, key=lambda row: row.values)
