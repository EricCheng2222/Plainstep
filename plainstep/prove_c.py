"""Source-level translation validation of Plainstep C step functions using CBMC.

The reference side uses CBMC's exact-width scalar bit vectors, independently of
the C backend's uint64 masks, choice constants and multi-limb implementations.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .cgen import C
from .compare import Comparison
from .ir import BOOL, SpecError


def _constant(value):
    # Avoid C literal size limits. Construct values in a 256-bit unsigned type.
    if value < 1 << 64:
        return f"((ref_word)UINT64_C({value}))"
    return f"(({_constant(value >> 64)} << 64) | {_constant(value % (1 << 64))})"


def _narrow(expr, width):
    # Keep reference arithmetic unsigned even for widths subject to C int promotion.
    return f"((ref_word)(unsigned __CPROVER_bitvector[{width}])({expr}))"


def _ref(e):
    if e.op == "literal":
        if e.type == BOOL:
            return "true" if e.value else "false"
        return _constant(e.type.encode(e.value))
    if e.op == "ref":
        return f"ref_v_{e.value}"
    args = [_ref(child) for child in e.args]
    if e.op == "if":
        return f"({args[0]} ? {args[1]} : {args[2]})"
    if e.op == "not":
        return f"(!{args[0]})"
    if e.op == "bit":
        return f"((({args[0]} >> {e.value}) & 1u) != 0)"
    if e.op == "bnot":
        expr = "~" + args[0]
    elif e.op == "resize":
        expr = args[0]
    elif e.op == "concat":
        expr = f"({args[0]} << {e.args[1].type.width}) | {args[1]}"
    else:
        op = {
            "and": "&&",
            "or": "||",
            "xor": "!=",
            "eq": "==",
            "ne": "!=",
            "lt": "<",
            "le": "<=",
            "gt": ">",
            "ge": ">=",
            "add": "+",
            "sub": "-",
            "mul": "*",
            "band": "&",
            "bor": "|",
            "bxor": "^",
        }[e.op]
        expr = f"({args[0]} {op} {args[1]})"
    return expr if e.type == BOOL else _narrow(expr, e.type.width)


def _write_input(field, value, typ):
    if typ.width <= 64:
        return [f"    {field} = ({'bool' if typ == BOOL else 'uint64_t'}){value};"]
    return [f"    {field}.limb[{i}] = (uint32_t)({value} >> {32 * i});" for i in range(8)]


def _read(field, typ):
    if typ == BOOL:
        return field
    if typ.width <= 64:
        return f"(ref_word){field}"
    parts = [f"((ref_word){field}.limb[{i}] << {32 * i})" for i in range(8)]
    return "(" + " | ".join(parts) + ")"


def harness(model):
    """A universal reset and one-step equivalence obligation, including rejection."""
    p = f"ps_{model.name}"
    lines = [
        "/* CBMC verification harness. Compile alongside the candidate implementation. */",
        f'#include "{model.name}.h"',
        "typedef unsigned __CPROVER_bitvector[256] ref_word;",
        "extern ref_word nondet_word(void);",
        "extern bool nondet_bool(void);",
        "int main(void) {",
        f"    {p}_State reset = {p}_initial();",
        f"    {p}_State state = {{0}}, next;",
        f"    {p}_Inputs inputs = {{0}};",
        f"    {p}_Outputs outputs;",
    ]
    obligations = []

    def check(test, label):
        obligations.append(label)
        lines.append(f'    __CPROVER_assert({test}, "{label}");')

    for s in model.states:
        expected = (
            ("true" if s.initial else "false")
            if s.type == BOOL
            else _constant(s.type.encode(s.initial))
        )
        check(f"{_read('reset.s_' + s.name, s.type)} == {expected}", f"reset.{s.name}")
    for s in model.constants:
        value = (
            ("true" if s.initial else "false")
            if s.type == BOOL
            else _constant(s.type.encode(s.initial))
        )
        lines.append(
            f"    const {'bool' if s.type == BOOL else 'ref_word'} ref_v_{s.name} = {value};"
        )
    for prefix, group in (("state.s_", model.states), ("inputs.i_", model.inputs)):
        for s in group:
            name = f"ref_v_{s.name}"
            if s.type == BOOL:
                lines.append(f"    bool {name} = nondet_bool();")
            else:
                lines.append(f"    ref_word {name} = {_narrow('nondet_word()', s.type.width)};")
                if s.type.members:
                    lines.append(f"    __CPROVER_assume({name} < {_constant(s.type.size)});")
            lines.extend(_write_input(prefix + s.name, name, s.type))
    for eq in model.equations:
        typ = "bool" if eq.expr.type == BOOL else "ref_word"
        lines.append(f"    const {typ} ref_v_{eq.name} = {_ref(eq.expr)};")
    legal = " && ".join(_ref(c.test) for c in model.assumptions) or "true"
    lines += [
        f"    const bool legal = {legal};",
        f"    bool accepted = {p}_step(state, inputs, &outputs, &next);",
    ]
    check("accepted == legal", "acceptance")
    lines.append("    if (!legal) return 0;")
    for s in model.outputs:
        check(f"{_read('outputs.o_' + s.name, s.type)} == ref_v_{s.name}", f"output.{s.name}")
    for eq in model.updates:
        check(f"{_read('next.s_' + eq.name, eq.expr.type)} == {_ref(eq.expr)}", f"next.{eq.name}")
    lines += ["    return 0;", "}", ""]
    return "\n".join(lines), set(obligations)


def _result(proc, expected):
    try:
        messages = json.loads(proc.stdout)
    except ValueError as err:
        raise SpecError("CBMC did not return JSON. " + proc.stderr[-500:]) from err
    checks = [r for msg in messages for r in msg.get("result", [])]
    if proc.returncode == 10:
        failures = [r for r in checks if r.get("status") == "FAILURE"]
        if any("unwind" in r["property"] for r in failures):
            return Comparison("unknown", "CBMC could not finish unwinding the C loops")
        if failures:
            return Comparison(
                "different", "CBMC failed " + ", ".join(r["description"] for r in failures[:5])
            )
    confirmed = {
        r["description"]
        for r in checks
        if r.get("status") == "SUCCESS" and r.get("sourceLocation", {}).get("function") == "main"
    }
    if (
        proc.returncode != 0
        or not any(msg.get("cProverStatus") == "success" for msg in messages)
        or not expected <= confirmed
        or any(r.get("status") != "SUCCESS" for r in checks)
    ):
        errors = [
            msg.get("messageText", "") for msg in messages if msg.get("messageType") == "ERROR"
        ]
        detail = (
            " ".join(errors)
            or proc.stderr[-500:]
            or f"missing obligations {sorted(expected - confirmed)}"
        )
        raise SpecError("CBMC did not establish every obligation. " + detail)
    return Comparison(
        "proved",
        f"CBMC verified reset, acceptance, outputs and next state ({len(expected)} IR obligations)",
    )


def prove_c(model, path, timeout_ms=30000, export=None):
    """Check a trusted, terminating, side-effect-free implementation of the generated ABI."""
    from .translation import feasible

    issue = feasible(model, timeout_ms)
    if issue:
        return issue
    binary = shutil.which("cbmc") or shutil.which("cbmc", path=str(Path(sys.executable).parent))
    if not binary:
        raise SpecError("install CBMC 6 or newer and put cbmc on PATH for C proof")
    path = Path(path)
    code = path.read_text(encoding="utf-8")
    header = C(model).header()
    sibling = path.with_name(model.name + ".h")
    if sibling.exists() and sibling.read_text(encoding="utf-8") != header:
        raise SpecError("the adjacent C header differs from the spec. Recompile the spec first")
    if re.search(r"__CPROVER|\b(?:exit|abort|longjmp|_Exit|__builtin_unreachable)\s*\(", code):
        raise SpecError(
            "C adapters must return normally and cannot contain verification directives"
        )
    driver, expected = harness(model)
    if export:
        Path(export).write_text(driver, encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "candidate.c").write_text(code, encoding="utf-8")
        (folder / f"{model.name}.h").write_text(header, encoding="utf-8")
        (folder / "harness.c").write_text(driver, encoding="utf-8")
        env = os.environ.copy()
        if sys.platform == "darwin":
            # Use the system developer tools for preprocessing on macOS.
            env["PATH"] = "/usr/bin:/bin:" + env.get("PATH", "")
        env["PATH"] += os.pathsep + str(Path(sys.executable).parent)
        # SMT bit-vector simplification can avoid bit-blasting whole multipliers.
        solver = ["--z3"] if shutil.which("z3", path=env["PATH"]) else []
        try:
            proc = subprocess.run(
                [
                    str(Path(binary).resolve()),
                    "candidate.c",
                    "harness.c",
                    "--c11",
                    "--unwind",
                    "257",
                    "--unwinding-assertions",
                    "--bounds-check",
                    "--pointer-check",
                    "--signed-overflow-check",
                    "--undefined-shift-check",
                    *solver,
                    "--json-ui",
                ],
                cwd=folder,
                env=env,
                timeout=timeout_ms / 1000,
                capture_output=True,
                text=True,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return Comparison("unknown", "CBMC timed out")
        return _result(proc, expected)
