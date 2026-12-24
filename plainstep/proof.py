"""Bounded counterexample and witness search plus simultaneous k-induction."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import z3

from .ir import Model, SpecError
from .runtime import Frame, Machine
from .symbolic import all_of, any_of, read, unroll

if TYPE_CHECKING:
    from .compare import Comparison


@dataclass
class Result:
    status: str
    depth: int = 0
    induction: int | None = None
    counterexample: list[Frame] = field(default_factory=list)
    witnesses: dict[str, list[Frame]] = field(default_factory=dict)
    reason: str = ""
    connections: Comparison | None = None

    def missing(self, model):
        return [c.label for c in model.goals if c.label not in self.witnesses]

    def summary(self, model):
        if self.connections and self.connections.status != "proved":
            return f"Connections {self.connections.status.upper()} — {self.connections.detail}"
        if self.status == "proved":
            count = len(model.checks)
            method = "induction" if self.induction == 1 else f"{self.induction}-induction"
            return f"PROVED {count} check{'s' if count != 1 else ''} by {method}"
        if self.status == "refuted":
            last = self.counterexample[-1]
            return f"REFUTED at step {last.step} (zero-based) — " + ", ".join(last.failures)
        if self.status == "inconsistent":
            return "INCONSISTENT assumptions — no legal inputs"
        if self.status == "no-checks":
            return "NO CHECKS — add a requirement or invariant"
        return f"UNKNOWN after {self.depth} steps — {self.reason}"


def _concrete(model, frames, solution):
    machine = Machine(model)
    result = []
    for frame in frames:
        inputs = {s.name: read(solution, frame.inputs[s.name], s.type) for s in model.inputs}
        result.append(machine.step(inputs))
    return result


def _query(solver, predicate, capture=False):
    solver.push()
    solver.add(predicate)
    status = solver.check()
    solution = solver.model() if status == z3.sat else None
    reason = solver.reason_unknown() if status == z3.unknown else ""
    script = solver.to_smt2() if capture else ""
    solver.pop()
    return status, solution, reason, script


def prove(
    model: Model, depth=12, timeout_ms=5000, smt2: Path | None = None, *, connection_smt2=None
) -> Result:
    """Prove conjunction of checks, searching from reset for genuine failures.

    A k-step base checks frames 0..k-1. The induction step starts arbitrarily,
    assumes safety on 0..k-1 and asks for a violation on frame k.
    """
    if depth < 1 or timeout_ms < 1:
        raise SpecError("depth and timeout must be positive")
    base, induction = z3.Solver(), z3.Solver()
    for solver in (base, induction):
        solver.set(timeout=timeout_ms)
    result = Result("unknown" if model.checks else "no-checks", reason="induction did not close")
    frames = []
    missing = {c.label for c in model.goals}
    export = smt2 is not None
    scripts = {}

    def save(name, status, script):
        if export:
            scripts[name] = f"; {name} — expected {status}\n" + script

    def finish():
        if export:
            Path(smt2).write_text("\n(reset)\n".join(scripts.values()), encoding="utf-8")
        if result.status == "proved" and any(m.connection_checks for m in model.modules()):
            from .prove_connections import prove_connections

            path = connection_smt2 or (Path(smt2) if export else None)
            result.connections = prove_connections(
                model, timeout_ms, path, append=connection_smt2 is None
            )
            if result.connections.status != "proved":
                # A boundary counterexample need not be reachable from system reset.
                result.status = result.connections.status
                result.reason = result.connections.detail
        return result

    first = unroll(model, 0, reset=True)
    base.add(*first.constraints)
    status, _, reason, script = _query(base, True, export)
    save("Legal input exists", status, script)
    if status != z3.sat:
        result.status = "inconsistent" if status == z3.unsat else "unknown"
        result.reason = reason
        return finish()

    induction_head = None
    for i in range(depth):
        frame = first if i == 0 else unroll(model, i)
        frames.append(frame)
        if i:
            base.add(*frame.constraints)
        result.depth = i + 1
        # Each iteration either records at least one new goal or exits.
        while missing:
            any_goal = any_of(*(frame.goals[label] for label in sorted(missing)))
            hit, solution, _, _ = _query(base, any_goal)
            if hit != z3.sat:
                break
            trace = _concrete(model, frames, solution)
            reached = missing.intersection(trace[-1].hits)
            if not reached:
                raise RuntimeError("symbolic witness did not replay")
            for label in reached:
                result.witnesses[label] = trace
            missing -= reached

        if result.status == "unknown":
            # Earlier frames are included so the exported base is standalone.
            violation = z3.Not(all_of(*(f.safe for f in frames)))
            status, solution, reason, script = _query(base, violation, export)
            save("Failure from reset", status, script)
            if status == z3.sat:
                result.counterexample = _concrete(model, frames, solution)
                if not result.counterexample[-1].failures:
                    raise RuntimeError("symbolic counterexample did not replay")
                result.status = "refuted"
                scripts.pop("Induction counterexample", None)
                return finish()
            if status == z3.unknown:
                result.reason = f"base check incomplete ({reason})"
                scripts.pop("Induction counterexample", None)
                return finish()

            if induction_head is None:
                induction_head = unroll(model, 0)
                induction.add(*induction_head.constraints)
            induction.add(induction_head.safe)
            induction_head = unroll(model, i + 1)
            induction.add(*induction_head.constraints)
            status, _, reason, script = _query(induction, z3.Not(induction_head.safe), export)
            save("Induction counterexample", status, script)
            if status == z3.unsat:
                result.status, result.induction = "proved", i + 1
            elif status == z3.unknown:
                result.reason = f"induction incomplete ({reason})"
            else:
                result.reason = "induction did not close"
        if not missing and result.status != "unknown":
            break
    return finish()
