"""Check a controller against the open contract using symbolic inputs and actions."""

from __future__ import annotations

from collections import defaultdict

import z3

from .contract import TIMEOUT, Contract, Feature, checked
from .game import Strategy, show_action, show_state
from .ir import BOOL, Model, SpecError
from .symbolic import all_of, any_of, environment, literal, read, term, timers, unroll


def _relation(m, state, history, values, stored):
    # Relate explicit ages to the independent shift registers in symbolic.unroll.
    # The oldest pending trigger corresponds to the highest set bit.
    equal = [
        state[s.name] == literal(s.type, values[i]) for s, i in zip(m.states, stored, strict=True)
    ]
    for claim, age in zip(m.monitors, values[len(values) - len(m.monitors) :], strict=True):
        bits = history[claim.label]
        equal.append(bits == 0 if not age else z3.LShR(bits, age - 1) == 1)
    return all_of(*equal)


def _rank(contract, actual, selected, other):
    """An independent lexicographic comparison, including the final stable tie-break."""
    current = environment(actual, selected.state, selected.inputs)
    candidate = environment(contract.model, other.state, other.inputs)
    better = z3.BoolVal(False)
    tie = z3.BoolVal(False)
    for d in reversed(contract.decisions):
        a = other.inputs[d.port.name]
        b = (selected.following if d.state else selected.outputs)[d.name]
        earlier = z3.Not(a) if d.port.type == BOOL else z3.ULT(a, b)
        tie = z3.Or(tie, a != b)
        better = z3.If(a != b, earlier, better)
    for p in reversed(contract.preferences):
        a = term(p.expr, candidate, other.following)
        b = term(p.expr, current, selected.following)
        prefer = a if p.expr.type == BOOL else (z3.UGT if p.maximize else z3.ULT)(a, b)
        different = a != b
        if p.guard:
            different = z3.And(term(p.guard, current), different)
        better = z3.If(different, prefer, better)
        tie = z3.And(tie, z3.Not(different))
    return better, tie


def _interface(m, contract, strategy, stored):
    original = contract.model
    reset = tuple(original.initial().values()) + (0,) * len(original.monitors)
    if (
        m.inputs != contract.inputs
        or m.outputs != original.outputs
        or m.states[: len(original.states)] != original.states
        or strategy.states[0] != reset
        or tuple(m.initial().values()) != tuple(reset[i] for i in stored)
    ):
        raise SpecError("synthesis certificate failed on the interface or reset")
    if m.claims != original.claims:
        raise SpecError("synthesis changed a requirement during expansion")
    decisions = {d.name for d in contract.decisions}
    for before, after in ((original.updates, m.updates), (original.equations, m.equations)):
        fixed = {e.name: e for e in after}
        if any(e.name not in decisions and e != fixed.get(e.name) for e in before):
            raise SpecError("synthesis changed an explicit definition during expansion")


class Certificate:
    """Frames 0 and 1 represent the implementation. Frames 2 and 3 allow any decision."""

    def __init__(self, contract: Contract, capture=False):
        self.contract = contract
        self.other = unroll(contract.model, 2)
        self.excluded = []
        self.scripts = [] if capture else None

    def _query(self, solver, label):
        status = checked(solver)
        if self.scripts is not None:
            self.scripts.append(f"; {label} — expected {status}\n" + solver.to_smt2())
        return status

    def verify_losses(self, losses):
        """Each losing state has a legal input forcing failure or an earlier loss.

        Check this before declaring a problem unrealizable or using a loss to
        rule out a more desirable alternative. Controller actions remain free.
        """
        if not losses:
            return
        m, f = self.contract.model, self.other
        current, future = timers(m, 2), timers(m, 3)
        stored = range(len(m.states))
        escape = z3.Bool("try_escape")
        solver = z3.Solver()
        solver.set(timeout=TIMEOUT)
        solver.add(*f.constraints, z3.Implies(escape, f.safe))
        for state, witness in losses.items():
            solver.push()
            solver.add(_relation(m, f.state, current, state, stored))
            for s in self.contract.inputs:
                solver.add(f.inputs[s.name] == literal(s.type, witness.inputs[s.name]))
            if self._query(solver, f"Legal forcing input for {state}") != z3.sat:
                raise SpecError("invalid losing certificate, forcing input is infeasible")
            solver.add(escape)
            if self._query(solver, f"Escape from losing state {state}") != z3.unsat:
                raise SpecError("invalid losing certificate, a safe alternative exists")
            solver.pop()
            lost = _relation(m, f.following, future, state, stored)
            self.excluded.append(lost)
            solver.add(z3.Implies(escape, z3.Not(lost)))

    def verify_policy(self, m: Model, tests: list[Feature], strategy: Strategy, stored: list[int]):
        """Prove induction and preference optimality for all legal raw inputs."""
        contract, other = self.contract, self.other
        _interface(m, contract, strategy, stored)
        f = unroll(m, 0)
        env = environment(m, f.state, f.inputs)
        current, future = timers(m, 0), timers(m, 1)
        solver = z3.Solver()
        solver.set(timeout=TIMEOUT)
        solver.add(*f.constraints)
        solver.push()
        solver.add(*(f.state[s.name] == literal(s.type, s.initial) for s in m.states))
        solver.add(*(h == 0 for h in current.values()))
        solver.add(z3.Not(_relation(m, f.state, current, strategy.states[0], stored)))
        if self._query(solver, "Reset outside initial region") != z3.unsat:
            raise SpecError("synthesis certificate failed on reset")
        solver.pop()

        # Compare a completely free controller move at the same state and input.
        solver.add(*other.constraints)
        for group, shared in (
            (f.inputs, other.inputs),
            (other.state, f.state),
            (current, timers(contract.model, 2)),
        ):
            solver.add(*(v == shared[k] for k, v in group.items()))
        wins = z3.And(other.safe, z3.Not(any_of(*self.excluded)))
        earlier, tie = _rank(contract, m, f, other)
        better = z3.And(wins, earlier)
        alternative = z3.And(wins, tie)
        distinct = any_of(
            *(
                other.inputs[d.port.name] != (f.following if d.state else f.outputs)[d.name]
                for d in contract.decisions
            )
        )
        hard_alternative = z3.And(wins, distinct)

        def check_example(action, condition):
            if action is None:
                return z3.Not(condition)
            matches = [
                other.inputs[d.port.name] == literal(d.port.type, v)
                for d, v in zip(contract.decisions, action, strict=True)
            ]
            return z3.Implies(all_of(*matches), condition)

        cases = defaultdict(list)
        reachable = set(strategy.states)
        columns = [term(test.expr, env) for test in tests]
        for row in strategy.selections:
            if row.move.successor not in reachable:
                raise SpecError("synthesis certificate is missing a successor")
            conditions = [
                col == literal(test.expr.type, value)
                for col, test, value in zip(columns, tests, row.observation.values, strict=True)
            ]
            actions = [
                (f.following if d.state else f.outputs)[d.name] == literal(d.port.type, v)
                for d, v in zip(contract.decisions, row.move.action, strict=True)
            ]
            following = _relation(m, f.following, future, row.move.successor, stored)
            # A unique case must admit no tie. For an ambiguous case also check
            # the specific alternative shown to the reviewer.
            ties_ok = check_example(row.tied_with, alternative)
            hard_ok = check_example(row.other_winner, hard_alternative)
            cases[row.state].append(z3.And(*conditions, *actions, following, ties_ok, hard_ok))

        for state in strategy.states:
            solver.push()
            solver.add(_relation(m, f.state, current, state, stored))
            if self._query(solver, f"State {state} admits a legal input") != z3.sat:
                raise SpecError("synthesis certificate has an empty state or input domain")
            solver.add(z3.Or(z3.Not(f.safe), z3.Not(any_of(*cases[state])), better))
            if self._query(solver, f"Unsafe, mismatched or suboptimal move at {state}") != z3.unsat:
                solution = solver.model()
                inputs = {s.name: read(solution, f.inputs[s.name], s.type) for s in m.inputs}
                selected = tuple(
                    read(solution, (f.following if d.state else f.outputs)[d.name], d.port.type)
                    for d in contract.decisions
                )
                values = tuple(
                    read(solution, c, t.expr.type) for c, t in zip(columns, tests, strict=True)
                )
                expected = next(
                    (
                        row.move.action
                        for row in strategy.selections
                        if row.state == state and row.observation.values == values
                    ),
                    None,
                )
                detail = f"selected {show_action(contract, selected)}"
                if expected and selected != expected:
                    detail += f", expected {show_action(contract, expected)}"
                elif z3.is_true(solution.eval(better, model_completion=True)):
                    witness = tuple(
                        read(solution, other.inputs[d.port.name], d.port.type)
                        for d in contract.decisions
                    )
                    detail += f", a better alternative is {show_action(contract, witness)}"
                elif z3.is_true(solution.eval(alternative, model_completion=True)):
                    detail += ", an equally preferred alternative went unreported"
                elif z3.is_true(solution.eval(hard_alternative, model_completion=True)):
                    detail += ", an alternative satisfying the hard requirements went unreported"
                raise SpecError(
                    f"synthesis certificate failed at state {show_state(contract, state)}, "
                    f"inputs {inputs}, {detail}"
                )
            solver.pop()

    def script(self):
        return "\n(reset)\n".join(self.scripts) if self.scripts is not None else None
