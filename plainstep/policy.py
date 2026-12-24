"""Turn winning decisions into ordinary, readable, ordered English rules."""

from __future__ import annotations

from collections import Counter

from .behavior import ORDINALS, Rules
from .contract import Contract, Feature, describe
from .english import _stem
from .game import Strategy
from .ir import BOOL, SpecError, Type


def _value(typ, value, phrases):
    if typ == BOOL:
        return "yes" if value else "no"
    return phrases[value] if typ.members else str(value)


def _test(column, bounds, phrases):
    phrase, typ = column
    low, high = bounds
    if typ == BOOL:
        if phrase.startswith("("):
            if low:
                return phrase
            for op, inverse in (
                ("is at most", "is greater than"),
                ("is at least", "is less than"),
                ("is greater than", "is at most"),
                ("is less than", "is at least"),
            ):
                if phrase.count("(") == 1 and f" {op} " in phrase:
                    return phrase.replace(f" {op} ", f" {inverse} ")
            return f"not {phrase}"
        if low:
            return phrase
        if " is " in phrase:
            return phrase.replace(" is ", " is not ", 1)
        return f"not ({phrase})"
    if low == high:
        return f"{phrase} is {_value(typ, low, phrases)}"
    if low == 0:
        return f"{phrase} is at most {high}"
    if high == typ.size - 1:
        return f"{phrase} is at least {low}"
    return f"{phrase} is at least {low} and {phrase} is at most {high}"


def _matches(row, bounds):
    return all(lo <= row[i] <= hi for i, (lo, hi) in bounds.items())


def _generalize(example, value, pairs, columns):
    # Widen one dimension at a time, keeping all remaining counterexamples out.
    bounds = {i: (x, x) for i, x in enumerate(example)}
    for i in reversed(range(len(columns))):
        point, _ = bounds.pop(i)
        conflicts = {x[i] for x, y in pairs if y != value and _matches(x, bounds)}
        if not conflicts:
            continue
        if point in conflicts:
            raise SpecError("synthesis could not distinguish two decision cases")
        typ = columns[i][1]
        if typ.kind == "unsigned":
            lo = max((x + 1 for x in conflicts if x < point), default=0)
            hi = min((x - 1 for x in conflicts if x > point), default=typ.size - 1)
            bounds[i] = lo, hi
        else:
            bounds[i] = point, point
    return bounds


def _cases(pairs, columns, phrases, used):
    """Emit ordered exceptions to the most frequent result, collecting used features."""
    frequency = Counter(y for _, y in pairs)
    order = sorted(frequency, key=lambda y: frequency[y])
    cases = []
    for value in order[:-1]:
        while True:
            example = next((x for x, y in pairs if y == value), None)
            if example is None:
                break
            if len(cases) >= 96:
                raise SpecError("INCONCLUSIVE: synthesized decision exceeds 96 report cases")
            bounds = _generalize(example, value, pairs, columns)
            used.update(bounds)
            tests = [_test(columns[i], bounds[i], phrases) for i in sorted(bounds)]
            cases.append((" and ".join(tests), value))
            pairs = [(x, y) for x, y in pairs if not _matches(x, bounds)]
    return cases, order[-1]


def _counters(m):
    # Keep an author's vocabulary intact even when it includes our default name.
    occupied = {_stem(p.partition(" is ")[0]).replace("-", " ") for p in m.phrases.values()}
    for i, claim in enumerate(m.monitors):
        trigger = describe(claim.trigger, m)
        if claim.trigger.op == "ref" and " is " in trigger:
            name = "the wait for " + trigger.partition(" is ")[0]
        elif i < len(ORDINALS):
            name = f"the {ORDINALS[i]} waiting time"
        else:
            name = "the waiting time for rule " + " ".join("abcdefghij"[int(n)] for n in str(i + 1))
        while _stem(name).replace("-", " ") in occupied:
            name += " counter"
        occupied.add(_stem(name).replace("-", " "))
        yield name, Type("unsigned", claim.within.bit_length())


def lower(contract: Contract, tests: list[Feature], strategy: Strategy):
    r = Rules(contract.rows)
    r.lines = contract.rows.copy()
    m = contract.model
    columns = [(m.phrases[s.name], s.type) for s in m.states]
    counters = list(_counters(m))
    columns.extend(counters)
    columns.extend((test.phrase, test.expr.type) for test in tests)
    tables, used = [], set()
    for i in range(len(contract.decisions)):
        pairs = [
            (row.state + row.observation.values, row.move.action[i]) for row in strategy.selections
        ]
        tables.append(_cases(pairs, columns, m.phrases, used))

    # Keep deadline history in the proof. Only materialize the counters
    # actually consulted by the selected policy in the generated hardware.
    stored = list(range(len(m.states)))
    for i, (claim, (name, typ)) in enumerate(zip(m.monitors, counters, strict=True), len(m.states)):
        if i not in used:
            continue
        stored.append(i)
        r.quantity(claim.at, "remembers", name, typ.width, 0)
        trigger = describe(claim.trigger, m)
        cases = [(describe(claim.test, m), "becomes zero")]
        if claim.within == 1:
            cases.append((trigger, "becomes one"))
        else:
            cases.extend(
                [
                    (f"{name} is {claim.within}", "stays the same"),
                    (f"{name} is not zero or ({trigger})", "increases by one"),
                ]
            )
        r.update(claim.at, name, cases)
    for decision, (cases, default) in zip(contract.decisions, tables, strict=True):
        phrase = m.phrases[decision.name]
        at, typ = decision.port.at, decision.port.type
        if decision.state:
            subject, _, prop = phrase.partition(" is ")

            def action(value, typ=typ, prop=prop):
                if typ == BOOL:
                    return "becomes " + (prop if value else "not " + prop)
                return "becomes " + _value(typ, value, m.phrases)

            if cases:
                r.update(at, subject, [(guard, action(v)) for guard, v in cases], action(default))
            else:
                r.add(at, f"At every step, {subject} {action(default)}")
        else:
            whether = "whether " if typ == BOOL else ""
            r.add(at, f"Report {whether}{phrase} as follows")
            for j, (guard, value) in enumerate(cases):
                prefix = "Otherwise, when" if j else "When"
                r.add(at, f"{prefix} {guard}, report {_value(typ, value, m.phrases)}")
            prefix = "Otherwise," if cases else "Always"
            r.add(at, f"{prefix} report {_value(typ, default, m.phrases)}")
    return r.lines, stored
