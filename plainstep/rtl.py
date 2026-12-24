"""Lower self-contained RTL and validate the hardware proof boundary."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import z3

from .codegen import ports
from .ir import BOOL, SpecError

# Gate-level reasoning is restricted to total combinational primitives.
COMBINATIONAL = set(
    """
$not $pos $neg $and $or $xor $xnor $reduce_and $reduce_or $reduce_xor $reduce_xnor
$reduce_bool $shl $shr $sshl $sshr $shift $lt $le $eq $ne $ge $gt $add $sub $mul
$logic_not $logic_and $logic_or $mux $slice $concat $scopeinfo
""".split()
)


def validate_netlist(model, module, clocked):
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
        if any(clock[0] in p["bits"] for n, p in module["ports"].items() if n != "clk"):
            raise SpecError("clk must not drive a data port")
    for cell in module["cells"].values():
        if clocked and cell["type"] == "$dff":
            if (
                cell["connections"]["CLK"] != clock
                or int(cell["parameters"]["CLK_POLARITY"], 2) != 1
            ):
                raise SpecError("all registers must use the rising edge of clk directly")
            registers.extend(cell["connections"]["Q"])
        elif cell["type"] not in COMBINATIONAL:
            raise SpecError(f"unsupported or sequential RTL cell {cell['type']!r} in step module")
        if clocked and any(
            clock[0] in bits
            for port, bits in cell["connections"].items()
            if port != "CLK" or cell["type"] != "$dff"
        ):
            raise SpecError("clk must not be used as data or a logic input")
        nets.extend(cell["connections"].values())
    if any(bit in ("x", "z") for net in nets for bit in net):
        raise SpecError("RTL step module contains an undefined X or Z bit")
    if clocked and (
        len(set(exposed)) != len(exposed)
        or len(registers) != len(exposed)
        or set(exposed) != set(registers)
    ):
        raise SpecError("state ports must expose every register bit exactly once")


@dataclass
class Netlist:
    module: dict
    smt: str = ""
    xprop: str = ""


def lower(path, name, *, formal=False, clocked=False, xz=False):
    """Retain the original cells for structural checks before any X encoding."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9$]*", name):
        raise SpecError("expected a simple Verilog module identifier")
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
    )
    if formal:
        script += "write_smt2 model.smt2; "
    if xz:
        # Clock validity is checked on the ORIGINAL netlist before any proof is
        # accepted. A single, known rising edge becomes one formal transition.
        if clocked:
            script += "formalff -clk2ff; "
        script += "xprop -split-ports -required -formal; check -assert; write_smt2 xprop.smt2"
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
            raise SpecError("Yosys could not lower the RTL. " + (p.stderr or p.stdout).strip())
        modules = json.loads((folder / "raw.json").read_text())["modules"]
        if name not in modules:
            raise SpecError(f"missing top module {name}")
        return Netlist(
            modules[name],
            (folder / "model.smt2").read_text() if formal else "",
            (folder / "xprop.smt2").read_text() if xz else "",
        )


@dataclass
class Binding:
    values: dict
    masks: dict
    constraints: list

    def known(self, name):
        mask = self.masks[name]
        return z3.Not(mask) if z3.is_bool(mask) else mask == 0


def bind(model, smt, name, clocked, *, xz=False, index=0):
    """Map physical ports (and optional unknown masks) to typed expressions."""
    dut = f"dut_{index}"
    successor = f"successor_{index}"
    smt += f"\n(declare-const {dut} |{name}_s|)\n"
    interface = ports(model)
    if clocked:
        smt += f"(declare-const {successor} |{name}_s|)\n"
        smt += f"(assert (|{name}_t| {dut} {successor}))\n"
        interface.extend([("input", "rst", BOOL), ("input", "clk", BOOL)])
    values, masks, decls = {}, {}, {}
    for _, port, typ in interface:
        following = clocked and port.startswith("n_")
        signal = "s_" + port[2:] if following else port
        phase = successor if following else dut
        for suffix in ("_d", "_x") if xz else ("",):
            var = f"rtl_{index}_{port}{suffix}"
            raw = z3.Bool(var) if typ.width == 1 else z3.BitVec(var, typ.width)
            decls[var] = raw
            smt += f"(assert (= {var} (|{name}_n {signal}{suffix}| {phase})))\n"
            if suffix == "_x":
                masks[port] = raw
            else:
                values[port] = (
                    z3.If(raw, z3.BitVecVal(1, 1), z3.BitVecVal(0, 1))
                    if (typ.width == 1 and typ != BOOL)
                    else raw
                )
    try:
        constraints = list(z3.parse_smt2_string(smt, decls=decls))
    except z3.Z3Exception as err:
        raise SpecError(f"unsupported Yosys SMT output: {err}") from err
    result = Binding(values, masks, constraints)
    if xz and clocked:
        constraints.extend([result.known("clk"), result.known("rst")])
    return result
