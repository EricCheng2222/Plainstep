"""Implementation checks against the same typed transition relation."""

from __future__ import annotations

import itertools
import json
import math
import runpy
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import z3

from .c_runner import comparison_source
from .cgen import C
from .ir import SpecError
from .rtl import bind, lower, validate_netlist
from .runtime import evaluate, transition, validate
from .symbolic import all_of, any_of, literal, read, timers, unroll


@dataclass
class Comparison:
    status: str
    detail: str


def _values(group):
    for numbers in itertools.product(*(range(s.type.size) for s in group)):
        yield {s.name: s.type.decode(n) for s, n in zip(group, numbers, strict=True)}


def compare_python(model, path, limit=1_000_000):
    """Exhaustively exercise a trusted pure Python step function on its finite domain."""
    total = math.prod(s.type.size for s in model.inputs + model.states)
    if total > limit:
        return Comparison("unknown", f"{total} state/input pairs exceed the limit of {limit}")
    try:
        module = runpy.run_path(str(path))
        initial = module["initial"]()
        step = module["step"]
    except Exception as err:
        raise SpecError(f"cannot load Python adapter {path}: {err}") from err
    validate(model.states, initial, "initial")
    if initial != model.initial():
        return Comparison("different", f"reset expected {model.initial()}, got {initial}")
    count = 0
    for inputs in _values(model.inputs):
        for state in _values(model.states):
            env, following = transition(model, state, inputs)
            if any(not evaluate(c.test, env) for c in model.assumptions):
                # Assumptions cannot depend on state.
                break
            expected = {s.name: env[s.name] for s in model.outputs}, following
            try:
                outputs, after = step(state.copy(), inputs.copy())
                validate(model.outputs, outputs, "outputs")
                validate(model.states, after, "next")
            except Exception as err:  # noqa: BLE001 - report the failing call to user code
                return Comparison(
                    "different", f"state {state}, inputs {inputs}, adapter error: {err}"
                )
            if (outputs, after) != expected:
                return Comparison(
                    "different",
                    f"state {state}, inputs {inputs}, expected {expected}, got {(outputs, after)}",
                )
            count += 1
    if not count:
        return Comparison("inconsistent", "assumptions permit no input")
    return Comparison("exhaustive", f"reset and all {count} legal state/input pairs agree")


def _c_records(model, stream):
    """Compare an independently compiled traversal of the finite domain in order."""

    def record():
        line = stream.readline()
        if not line:
            raise SpecError("C adapter stopped before producing all records")
        if line == b"rejected\n":
            return None
        try:
            return json.loads(line)
        except ValueError as err:
            raise SpecError("invalid output from C driver. Keep adapter stdout empty") from err

    initial = record()
    validate(model.states, initial, "C initial")
    if initial != model.initial():
        return Comparison("different", f"reset expected {model.initial()}, got {initial}")
    count = 0
    rejected = 0
    for inputs in _values(model.inputs):
        for state in _values(model.states):
            actual = record()
            env, following = transition(model, state, inputs)
            if any(not evaluate(c.test, env) for c in model.assumptions):
                if actual is not None:
                    return Comparison(
                        "different", f"state {state}, illegal inputs {inputs} accepted"
                    )
                rejected += 1
                continue
            if actual is None:
                return Comparison("different", f"state {state}, legal inputs {inputs} rejected")
            if not isinstance(actual, dict) or actual.keys() != {"outputs", "next"}:
                raise SpecError("malformed C driver record")
            try:
                validate(model.outputs, actual["outputs"], "outputs")
                validate(model.states, actual["next"], "next")
            except SpecError as err:
                return Comparison("different", f"state {state}, inputs {inputs}, {err}")
            expected = {"outputs": {s.name: env[s.name] for s in model.outputs}, "next": following}
            if actual != expected:
                return Comparison(
                    "different",
                    f"state {state}, inputs {inputs}, expected {expected}, got {actual}",
                )
            count += 1
    if stream.read(1):
        raise SpecError("extra C driver output. Keep adapter stdout empty")
    if not count:
        return Comparison("inconsistent", "assumptions permit no input")
    detail = f"reset and all {count} legal state/input pairs agree"
    if rejected:
        detail += f", {rejected} disallowed pairs rejected"
    return Comparison("exhaustive", detail)


def compare_c(model, path, limit=1_000_000, cc="cc"):
    """Build and execute trusted C in a separate process, without a foreign-function ABI."""
    total = math.prod(s.type.size for s in model.inputs + model.states)
    if total > limit or total >= 1 << 64:
        return Comparison(
            "unknown", f"{total} state/input pairs exceed the limit of {min(limit, (1 << 64) - 1)}"
        )
    compiler = shutil.which(cc)
    if not compiler:
        raise SpecError(f"cannot find C compiler {cc!r}. Select one with --cc")
    with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryFile() as output:
        root = Path(directory)
        (root / f"{model.name}.h").write_text(C(model).header(), encoding="utf-8")
        shutil.copyfile(path, root / "adapter.c")
        (root / "driver.c").write_text(comparison_source(model), encoding="utf-8")
        executable = root / "check"
        try:
            build = subprocess.run(
                [
                    str(Path(compiler).resolve()),
                    "-std=c11",
                    "-O2",
                    "adapter.c",
                    "driver.c",
                    "-o",
                    str(executable),
                ],
                cwd=root,
                capture_output=True,
                timeout=60,
                text=True,
                check=False,
            )
            if build.returncode:
                raise SpecError("C compilation failed. " + (build.stderr or build.stdout).strip())
            run = subprocess.run(
                [str(executable)],
                cwd=root,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.PIPE,
                timeout=120,
                check=False,
            )
        except subprocess.TimeoutExpired as err:
            raise SpecError(
                f"C compilation or execution timed out after {err.timeout} seconds"
            ) from None
        if run.returncode:
            raise SpecError(
                f"C adapter exited with status {run.returncode}. "
                + run.stderr.decode(errors="replace").strip()
            )
        output.seek(0)
        return _c_records(model, output)


class _Queries:
    """Save each obligation as a standalone, replayable SMT-LIB query."""

    def __init__(self, timeout_ms, export):
        self.timeout_ms = timeout_ms
        self.export = export
        self.scripts = []

    def check(self, label, constraints, *, feasible=False):
        solver = z3.Solver()
        solver.set(timeout=self.timeout_ms)
        solver.add(*constraints)
        status = solver.check()
        if self.export:
            self.scripts.append(f"; {label} — expected {status}\n" + solver.to_smt2())
        if status == z3.unknown:
            return Comparison("unknown", f"{label}: {solver.reason_unknown()}")
        if feasible and status == z3.unsat:
            return Comparison("inconsistent", f"{label}: no legal assignment")
        if not feasible and status == z3.sat:
            return solver.model()
        return None

    def save(self):
        if self.export:
            Path(self.export).write_text("\n(reset)\n".join(self.scripts), encoding="utf-8")


def _true(sol, expr):
    return z3.is_true(sol.eval(expr, model_completion=True))


def _agreement(model, binding, clocked, queries, unknown_inputs):
    values = binding.values
    xz = bool(binding.masks)
    label = "X/Z" if xz else "Binary"
    constraints = binding.constraints.copy()

    def differs(port, expected):
        diff = values[port] != expected
        return z3.Or(z3.Not(binding.known(port)), diff) if xz else diff

    if clocked:
        # Neither type bounds nor environmental assumptions restrict reset.
        reset = constraints + [values["rst"]]
        case = reset.copy()
        if xz:
            # Explicitly witness a fully unknown startup, as well as allowing
            # *every* partial mask in the universal reset proof below.
            for key, mask in binding.masks.items():
                if key.startswith(("s_", "i_")):
                    case.append(mask if z3.is_bool(mask) else mask == -1)
        error = queries.check(f"{label} reset feasible", case, feasible=True)
        if error:
            return error
        errors = {s.name: differs("n_" + s.name, literal(s.type, s.initial)) for s in model.states}
        answer = queries.check(f"{label} reset mismatch", reset + [any_of(*errors.values())])
        if isinstance(answer, Comparison):
            return answer
        if answer is not None:
            wrong = [key for key, test in errors.items() if _true(answer, test)]
            return Comparison(
                "different", f"{label} synchronous reset disagrees for " + ", ".join(wrong)
            )
        constraints.append(z3.Not(values["rst"]))

    spec = unroll(model, 0)
    constraints.extend(spec.constraints)
    for prefix, group in (("i_", spec.inputs), ("s_", spec.state)):
        for key, expr in group.items():
            port = prefix + key
            constraints.append(values[port] == expr)
            if xz and port not in unknown_inputs:
                constraints.append(binding.known(port))
    error = queries.check(f"{label} legal step feasible", constraints, feasible=True)
    if error:
        return error

    for prefix, group, title in (
        ("o_", spec.outputs, "outputs"),
        ("n_", spec.following, "next state"),
    ):
        if not group:
            continue
        differences = {prefix + k: differs(prefix + k, expr) for k, expr in group.items()}
        solution = queries.check(
            f"{label} {title} mismatch", constraints + [any_of(*differences.values())]
        )
        if isinstance(solution, Comparison):
            return solution
        if solution is None:
            continue
        state = {s.name: read(solution, spec.state[s.name], s.type) for s in model.states}
        inputs = {s.name: read(solution, spec.inputs[s.name], s.type) for s in model.inputs}
        env, following = transition(model, state, inputs)
        wrong = []
        for key, test in differences.items():
            if _true(solution, test):
                expected = (env if key.startswith("o_") else following)[key[2:]]
                observed = solution.eval(values[key], model_completion=True)
                if xz and not _true(solution, binding.known(key)):
                    observed = f"unknown (X/Z mask {solution.eval(binding.masks[key])})"
                wrong.append(f"{key} expected {expected}, RTL encoded {observed}")
        masks = ""
        if xz and unknown_inputs:
            masked = {n: str(solution.eval(binding.masks[n])) for n in sorted(unknown_inputs)}
            masks = f", X/Z masks {masked}"
        return Comparison(
            "different", f"state {state}, inputs {inputs}{masks}, " + ", ".join(wrong)
        )
    return None


def _rtl_induction(model, smt, name, clocked, k, queries):
    """Run the requirements against the RTL relation without assuming equivalence."""
    if k < 1 or not model.checks:
        raise SpecError("RTL induction needs safety claims and a positive induction order")

    def transition_at(index, state, inputs):
        bound = bind(model, smt, name, clocked, index=index)
        values = bound.values
        relation = bound.constraints.copy()
        if clocked:
            relation.append(z3.Not(values["rst"]))
        for prefix, group in (("s_", state), ("i_", inputs)):
            relation.extend(values[prefix + key] == expr for key, expr in group.items())
        outputs = {s.name: values["o_" + s.name] for s in model.outputs}
        following = {s.name: values["n_" + s.name] for s in model.states}
        return outputs, following, relation

    frames = [unroll(model, i, implementation=transition_at) for i in range(k + 1)]
    prefix = [constraint for f in frames[:k] for constraint in f.constraints]
    safe = all_of(*(f.safe for f in frames[:k]))
    base = prefix + [h == 0 for h in timers(model, 0).values()]
    if clocked:
        # The first state comes from a real RTL reset edge. There is no IR
        # update equation or assumed IR initial register value in this base.
        reset = bind(model, smt, name, True, index=k + 1)
        base.extend(reset.constraints)
        base.append(reset.values["rst"])
        base.extend(reset.values["n_" + key] == v for key, v in frames[0].state.items())
    else:
        base.extend(frames[0].state[s.name] == literal(s.type, s.initial) for s in model.states)
    induction = prefix + [safe, *frames[k].constraints]
    for label, context, goal in (("base", base, safe), ("induction", induction, frames[k].safe)):
        error = queries.check(f"RTL {label} feasible", context, feasible=True)
        if error:
            return error
        failure = queries.check(f"RTL {label} violation", context + [z3.Not(goal)])
        if isinstance(failure, Comparison):
            return failure
        if failure is not None:
            if label == "base":
                return Comparison("different", "RTL violates a requirement from reset")
            return Comparison("unknown", f"direct RTL {k}-induction did not close")
    return None


def compare_verilog(
    model,
    path,
    timeout_ms=5000,
    clocked=False,
    *,
    xz=False,
    unknown_inputs=(),
    wrapper=False,
    export=None,
    induction=None,
):
    """Prove equality of all ports, optionally including reset and unknown masks."""
    if clocked and not model.states:
        raise SpecError("--clocked needs a spec with state")
    if wrapper and model.states and not clocked:
        raise SpecError("a stateful wrapper needs --clocked")
    if timeout_ms < 1:
        raise SpecError("timeout must be positive")
    unknown_inputs = set(unknown_inputs)
    invalid = unknown_inputs - {"i_" + s.name for s in model.inputs}
    if invalid:
        raise SpecError("unknown data input: " + ", ".join(sorted(invalid)))
    if unknown_inputs and not xz:
        raise SpecError("--unknown-input needs --xz")
    name = f"ps_{model.name}" + ("" if clocked or wrapper else "_step")
    netlist = lower(path, name, formal=True, clocked=clocked, xz=xz)
    validate_netlist(model, netlist.module, clocked)
    queries = _Queries(timeout_ms, export)
    for masked in [False, True] if xz else [False]:
        smt = netlist.xprop if masked else netlist.smt
        binding = bind(model, smt, name, clocked, xz=masked)
        result = _agreement(model, binding, clocked, queries, unknown_inputs)
        if result:
            queries.save()
            return result
    if induction is not None:
        result = _rtl_induction(model, netlist.smt, name, clocked, induction, queries)
        if result:
            queries.save()
            return result
    queries.save()
    scope = "synchronous reset, outputs and next state" if clocked else "step ports"
    detail = f"{scope} agree for all legal states and inputs"
    if xz:
        detail += ". X/Z mask proof: known results on normal steps"
        if unknown_inputs:
            detail += " even with arbitrary masks on " + ", ".join(sorted(unknown_inputs))
        if clocked:
            detail += ", reset establishes known state despite unknown state and data inputs"
    if induction is not None:
        detail += f". Direct RTL {induction}-induction proved {len(model.checks)} safety checks"
    return Comparison("proved", detail)
