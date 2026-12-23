"""Implementation checks against the same typed transition relation."""

from __future__ import annotations

import itertools
import json
import math
import runpy
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import z3

from .c_runner import comparison_source
from .cgen import C
from .codegen import ports
from .ir import BOOL, SpecError
from .runtime import evaluate, transition, validate
from .symbolic import literal, read, unroll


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


# Restrict the proof to combinational cells with total two-valued semantics.
_CELLS = set(
    """
$not $pos $neg $and $or $xor $xnor $reduce_and $reduce_or $reduce_xor $reduce_xnor
$reduce_bool $shl $shr $sshl $sshr $shift $lt $le $eq $ne $ge $gt $add $sub $mul
$logic_not $logic_and $logic_or $mux $slice $concat $scopeinfo
""".split()
)


def _validate_netlist(model, module, clocked):
    want = {name: (direction, t.width) for direction, name, t in ports(model)}
    if clocked:
        want.update(clk=("input", 1), rst=("input", 1))
        for s in model.states:
            del want["n_" + s.name]
            want["s_" + s.name] = ("output", s.type.width)
    actual = {n: (p["direction"], len(p["bits"])) for n, p in module["ports"].items()}
    if actual != want:
        raise SpecError(f"wrong step interface. Expected {want}, got {actual}")
    if module.get("memories") or module.get("attributes", {}).get("blackbox"):
        raise SpecError("memories and black boxes are outside the supported interface")
    nets = [port["bits"] for port in module["ports"].values()]
    registers = []
    if clocked:
        clock = module["ports"]["clk"]["bits"]
        exposed = [b for s in model.states for b in module["ports"]["s_" + s.name]["bits"]]
    for cell in module["cells"].values():
        if clocked and cell["type"] == "$dff":
            if (
                cell["connections"]["CLK"] != clock
                or int(cell["parameters"]["CLK_POLARITY"], 2) != 1
            ):
                raise SpecError("all registers must use the rising edge of clk directly")
            registers.extend(cell["connections"]["Q"])
        elif cell["type"] not in _CELLS:
            raise SpecError(f"unsupported or sequential RTL cell {cell['type']!r} in step module")
        nets.extend(cell["connections"].values())
    if any(bit in ("x", "z") for net in nets for bit in net):
        raise SpecError("RTL step module contains an undefined X or Z bit")
    if clocked and (len(set(exposed)) != len(exposed) or set(exposed) != set(registers)):
        raise SpecError("state ports must expose every register bit exactly once")


def _yosys(model, path, name, clocked):
    yosys = (
        shutil.which("yosys")
        or shutil.which("yowasp-yosys")
        or shutil.which("yowasp-yosys", path=str(Path(sys.executable).parent))
    )
    if not yosys:
        raise SpecError("install Yosys or the 'rtl' extra to check Verilog")
    script = (
        f"read_verilog -noautowire design.v; hierarchy -check -top {name}; "
        "proc -noopt; flatten; check -assert; write_json raw.json; "
        "write_smt2 model.smt2"
    )
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        shutil.copyfile(path, folder / "design.v")
        try:
            p = subprocess.run(
                [yosys, "-q", "-p", script],
                cwd=directory,
                text=True,
                capture_output=True,
                timeout=120,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise SpecError("Yosys timed out after 120 seconds") from None
        if p.returncode:
            raise SpecError(
                "Yosys could not lower the step module. " + (p.stderr or p.stdout).strip()
            )
        modules = json.loads((folder / "raw.json").read_text())["modules"]
        if name not in modules:
            raise SpecError(f"missing top module {name}")
        _validate_netlist(model, modules[name], clocked)
        return (folder / "model.smt2").read_text()


def _bind(model, smt, name, clocked):
    # Yosys exposes one function per port on an uninterpreted module state.
    # For sequential circuits connect state outputs on consecutive rising edges.
    smt += f"\n(declare-const dut |{name}_s|)\n"
    interface = ports(model)
    if clocked:
        smt += f"(declare-const successor |{name}_s|)\n(assert (|{name}_t| dut successor))\n"
        interface.append(("input", "rst", BOOL))
    bindings, decls = {}, {}
    for _, port, typ in interface:
        var = f"rtl_{port}"
        raw = z3.Bool(var) if typ.width == 1 else z3.BitVec(var, typ.width)
        decls[var] = raw
        following = clocked and port.startswith("n_")
        signal = "s_" + port[2:] if following else port
        phase = "successor" if following else "dut"
        smt += f"(assert (= {var} (|{name}_n {signal}| {phase})))\n"
        bindings[port] = (
            z3.If(raw, z3.BitVecVal(1, 1), z3.BitVecVal(0, 1))
            if (typ.width == 1 and typ != BOOL)
            else raw
        )
    try:
        constraints = z3.parse_smt2_string(smt, decls=decls)
    except z3.Z3Exception as err:
        raise SpecError(f"unsupported Yosys SMT output: {err}") from err
    return bindings, constraints


def compare_verilog(model, path, timeout_ms=5000, clocked=False):
    """Prove equality of the step ports and, optionally, synchronous reset."""
    if clocked and not model.states:
        raise SpecError("--clocked needs a spec with state")
    name = f"ps_{model.name}" + ("" if clocked else "_step")
    bindings, constraints = _bind(model, _yosys(model, path, name, clocked), name, clocked)
    spec = unroll(model, 0)
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.add(constraints)
    if clocked:
        # Reset must work even from invalid enum encodings and with arbitrary inputs.
        reset_errors = {
            s.name: bindings["n_" + s.name] != literal(s.type, s.initial) for s in model.states
        }
        reset = solver.check(bindings["rst"], z3.Or(*reset_errors.values()))
        if reset == z3.unknown:
            return Comparison("unknown", solver.reason_unknown())
        if reset == z3.sat:
            sol = solver.model()
            wrong = [k for k, test in reset_errors.items() if z3.is_true(sol.eval(test))]
            return Comparison("different", "synchronous reset disagrees for " + ", ".join(wrong))
        solver.add(z3.Not(bindings["rst"]))
    solver.add(*spec.constraints)
    differences = {}
    for prefix, values in (("i_", spec.inputs), ("s_", spec.state)):
        for key, expr in values.items():
            solver.add(bindings[prefix + key] == expr)
    for prefix, values in (("o_", spec.outputs), ("n_", spec.following)):
        for key, expr in values.items():
            differences[prefix + key] = bindings[prefix + key] != expr
    feasible = solver.check()
    if feasible == z3.unsat:
        return Comparison("inconsistent", "no legal input for the combined model")
    if feasible == z3.unknown:
        return Comparison("unknown", solver.reason_unknown())
    solver.add(z3.Or(*differences.values()))
    status = solver.check()
    if status == z3.unsat:
        scope = "synchronous reset and step ports" if clocked else "step ports"
        return Comparison("proved", f"{scope} agree for all legal states and inputs")
    if status == z3.unknown:
        return Comparison("unknown", solver.reason_unknown())
    solution = solver.model()
    state = {s.name: read(solution, spec.state[s.name], s.type) for s in model.states}
    inputs = {s.name: read(solution, spec.inputs[s.name], s.type) for s in model.inputs}
    env, following = transition(model, state, inputs)
    wrong = []
    for key, test in differences.items():
        if z3.is_true(solution.eval(test, model_completion=True)):
            expected = (env if key.startswith("o_") else following)[key[2:]]
            observed = solution.eval(bindings[key], model_completion=True)
            wrong.append(f"{key} expected {expected}, RTL encoded {observed}")
    return Comparison("different", f"state {state}, inputs {inputs}, " + ", ".join(wrong))
