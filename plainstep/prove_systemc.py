"""Translation validation for Plainstep's restricted SystemC source profile.

Read the actual header independently of the emitter. Only the straight-line,
explicit-width method and fixed process wiring below have a symbolic meaning.
No attempt is made to execute C++, the preprocessor or the simulation kernel.
"""

import re
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

import z3

from .compare import Comparison
from .ir import BOOL, SpecError
from .symbolic import any_of, literal, read, signals, variable
from .translation import feasible, reference

_ID = r"(?:v_[A-Za-z_0-9]+|t_[0-9]+)"
_WORD = r"sc_dt::sc_biguint<([1-9][0-9]{0,2})>"
_VALUE = re.compile(rf"\[\[maybe_unused\]\] const (bool|{_WORD}) ({_ID}) = (.+);")
_WRITE = re.compile(rf"([on]_[A-Za-z_0-9]+)\.write\(({_ID})\);")
_BINARY = re.compile(rf"({_ID}) (\+|-|\*|&&|\|\||&|\||\^|==|!=|<|<=|>|>=) ({_ID})")
_OPS = {
    "+": lambda x, y: x + y,
    "-": lambda x, y: x - y,
    "*": lambda x, y: x * y,
    "&": lambda x, y: x & y,
    "|": lambda x, y: x | y,
    "^": lambda x, y: x ^ y,
    "&&": z3.And,
    "||": z3.Or,
    "==": lambda x, y: x == y,
    "!=": lambda x, y: x != y,
    "<": z3.ULT,
    "<=": z3.ULE,
    ">": z3.UGT,
    ">=": z3.UGE,
}


def _type(typ):
    return "bool" if typ == BOOL else f"sc_dt::sc_biguint<{typ.width}>"


def _typed(value, spelling):
    expected = "bool" if z3.is_bool(value) else f"sc_dt::sc_biguint<{value.size()}>"
    if expected != spelling:
        raise SpecError(f"SystemC expression has type {expected}, expected {spelling}")
    return value


def _literal(text):
    if text in ("true", "false"):
        return z3.BoolVal(text == "true")
    if match := re.fullmatch(rf'{_WORD}\("0x0([0-9a-f]{{1,64}})"\)', text):
        width, bits = int(match[1]), int(match[2], 16)
        if width <= 256 and bits < 1 << width:
            return z3.BitVecVal(bits, width)
    raise SpecError(f"unsupported SystemC literal {text!r}")


def _expression(text, values, reads):
    def get(key):
        if key not in values:
            raise SpecError(f"unknown SystemC local {key!r}")
        return values[key]

    if text in reads:
        return reads[text]
    if text in values:
        return values[text]
    if m := re.fullmatch(rf"({_ID}) \? ({_ID}) : ({_ID})", text):
        cond, yes, no = map(get, m.groups())
        if z3.is_bool(cond) and yes.sort() == no.sort():
            return z3.If(cond, yes, no)
    elif m := _BINARY.fullmatch(text):
        a, op, b = get(m[1]), m[2], get(m[3])
        boolean = op in ("&&", "||")
        if a.sort() == b.sort() and (op in ("==", "!=") or boolean == z3.is_bool(a)):
            return _OPS[op](a, b)
    elif m := re.fullmatch(rf"([!~])({_ID})", text):
        a = get(m[2])
        if (m[1] == "!") == z3.is_bool(a):
            return z3.Not(a) if z3.is_bool(a) else ~a
    elif m := re.fullmatch(rf"({_ID})\.test\((0|[1-9][0-9]{{0,2}})\)", text):
        a, bit = get(m[1]), int(m[2])
        if z3.is_bv(a) and bit < a.size():
            return z3.Extract(bit, bit, a) == 1
    elif m := re.fullmatch(rf"{_WORD}\(({_ID})\)", text):
        width, a = int(m[1]), get(m[2])
        if z3.is_bv(a) and width <= 256:
            if width < a.size():
                return z3.Extract(width - 1, 0, a)
            return z3.ZeroExt(width - a.size(), a)
    elif m := re.fullmatch(rf"\({_WORD}\(({_ID})\) << ([1-9][0-9]{{0,2}})\) \| ({_ID})", text):
        width, a, shift, b = int(m[1]), get(m[2]), int(m[3]), get(m[4])
        if (
            z3.is_bv(a)
            and z3.is_bv(b)
            and width == a.size() + b.size() <= 256
            and shift == b.size()
        ):
            return z3.Concat(a, b)
    else:
        return _literal(text)
    raise SpecError(f"unsupported SystemC operation or operand type in {text!r}")


def _settle(wires, drivers, values):
    """Substitute the parsed drivers in dependency order, even for bidirectional buses."""
    index = {v.get_id(): k for k, v in wires.items()}

    def dependencies(expr):
        pending, seen = [expr], set()
        while pending:
            term = pending.pop()
            key = term.get_id()
            if key in seen:
                continue
            seen.add(key)
            if key in index:
                yield index[key]
            else:
                pending.extend(term.children())

    edges = {k: set(dependencies(v)) for k, v in drivers.items()}
    resolved = {}
    try:
        for k in TopologicalSorter(edges).static_order():
            pairs = [(wires[p], resolved[p]) for p in edges[k]]
            resolved[k] = z3.substitute(drivers[k], *pairs)
    except CycleError as exc:
        raise SpecError("combinational cycle in SystemC: " + " -> ".join(exc.args[1])) from None
    replacements = [(wire, resolved[k]) for k, wire in wires.items()]
    return {k: z3.substitute(v, *replacements) for k, v in values.items()}


def _connections(model, expect, inputs, state, modules):
    """Check actual child bindings, then compose the parsed C++ operations."""
    wires = {}
    for child in model.instances:
        unit = "u_" + child.name
        expect(f'ps_{child.model.name} {unit}{{"{unit}"}};')
        for port in child.model.outputs + child.model.states:
            key = child.bindings[port.name]
            expect(f'sc_core::sc_signal<{_type(port.type)}> w_{key}{{"w_{key}"}};')
            if key not in state:
                wires[key] = variable(port.type, "link_" + key)

    expect(f"SC_CTOR(ps_{model.name}) {{")
    env = inputs | state | wires
    drivers, writes, reset = {}, {}, {}
    for child in model.instances:
        unit = "u_" + child.name
        if child.model.states:
            expect(f"{unit}.clk(clk);")
            expect(f"{unit}.rst(rst);")
        for prefix, ports in (
            ("i", child.model.inputs),
            ("o", child.model.outputs),
            ("s", child.model.states),
        ):
            for port in ports:
                key = child.bindings[port.name]
                net = ("i_" if key in inputs else "w_") + key
                expect(f"{unit}.{prefix}_{port.name}({net});")
        read_inputs, read_state, body, initial = modules[child.model.name]
        pairs = [(v, env[child.bindings[k]]) for k, v in (read_inputs | read_state).items()]
        for port in child.model.outputs:
            drivers[child.bindings[port.name]] = z3.substitute(body["o_" + port.name], *pairs)
        for reg in child.model.states:
            key = child.bindings[reg.name]
            writes["n_" + key] = z3.substitute(body["n_" + reg.name], *pairs)
            reset[key] = initial[reg.name]

    expect("SC_METHOD(publish);")
    # Taps may forward an old register value as well as the debug state port.
    equations = {eq.name: eq.expr for eq in model.equations}
    public = {}
    for port in model.outputs:
        key = port.name if port.name in wires else equations[port.name].value
        public["o_" + port.name] = key
        writes["o_" + port.name] = env[key]
    public.update({"s_" + key: key for key in state})
    for key in dict.fromkeys(public.values()):
        expect(f"sensitive << w_{key};")
    expect("}")
    expect("private:")
    expect("void publish() {")
    for name, key in public.items():
        expect(f"{name}.write(w_{key}.read());")
    expect("}")
    expect("};")
    return _settle(wires, drivers, writes), reset


def _parse(model, source, inputs, state):
    lines = iter(line.strip() for line in source.split("\n") if line.strip())

    def expect(text):
        if next(lines, None) != text:
            raise SpecError(f"unsupported SystemC structure, expected {text!r}")

    # Reject extra code, directives and hidden state. Sensitivity and register
    # connections are audited directly, before interpreting any expressions.
    expect("// Generated by Plainstep. Drive legal inputs and settle before each rising edge.")
    expect("#pragma once")
    expect("#include <systemc>")
    modules = {}
    for m in model.modules():
        ports = inputs if m is model else signals(m.inputs, "child_input_")
        regs = state if m is model else signals(m.states, "child_state_")
        writes, reset = _module(m, lines, expect, ports, regs, modules)
        modules[m.name] = ports, regs, writes, reset
    if next(lines, None) is not None:
        raise SpecError("unexpected code after SystemC module")
    return writes, reset


def _module(model, lines, expect, inputs, state, modules):
    expect(f"struct ps_{model.name} : sc_core::sc_module {{")
    if model.states:
        expect('sc_core::sc_in<bool> clk{"clk"};')
        expect('sc_core::sc_in<bool> rst{"rst"};')
    for prefix, group in (("i", model.inputs), ("o", model.outputs), ("s", model.states)):
        direction = "in" if prefix == "i" else "out"
        for s in group:
            name = f"{prefix}_{s.name}"
            expect(f'sc_core::sc_{direction}<{_type(s.type)}> {name}{{"{name}"}};')
    if model.instances:
        return _connections(model, expect, inputs, state, modules)
    expect(f"SC_CTOR(ps_{model.name}) {{")
    expect("SC_METHOD(evaluate);")
    reads = {}
    for prefix, group in (("i", inputs), ("s", state)):
        for key, value in group.items():
            expect(f"sensitive << {prefix}_{key};")
            reads[f"{prefix}_{key}.read()"] = value
    if model.states:
        expect("SC_METHOD(commit);")
        expect("sensitive << clk.pos();")
        expect("dont_initialize();")
    expect("}")
    expect("private:")
    for s in model.states:
        expect(f'sc_core::sc_signal<{_type(s.type)}> n_{s.name}{{"n_{s.name}"}};')
    expect("void evaluate() {")
    required = {"o_" + s.name: _type(s.type) for s in model.outputs}
    required.update({"n_" + s.name: _type(s.type) for s in model.states})
    values, writes, reset = {}, {}, {}
    for line in lines:
        if line == "}":
            break
        if m := _VALUE.fullmatch(line):
            typ, key, rhs = m[1], m[3], m[4]
            if key in values:
                raise SpecError(f"duplicate SystemC local {key}")
            values[key] = _typed(_expression(rhs, values, reads), typ)
        elif m := _WRITE.fullmatch(line):
            port, key = m.groups()
            if port not in required or key not in values:
                raise SpecError(f"invalid SystemC write {line}")
            writes[port] = _typed(values[key], required.pop(port))
        else:
            raise SpecError(f"unsupported SystemC statement {line!r}")
    if required:
        raise SpecError("missing SystemC writes to " + ", ".join(required))
    if model.states:
        expect("void commit() {")
        expect("if (rst.read()) {")
        for s in model.states:
            m = re.fullmatch(rf"s_{re.escape(s.name)}\.write\((.+)\);", next(lines, ""))
            if not m:
                raise SpecError(f"invalid SystemC reset for {s.name}")
            reset[s.name] = _typed(_literal(m[1]), _type(s.type))
        expect("} else {")
        for s in model.states:
            expect(f"s_{s.name}.write(n_{s.name}.read());")
        expect("}")
        expect("}")
    expect("};")
    return writes, reset


def prove_systemc(model, path, timeout_ms=30000, export=None):
    """Prove the supported method's bit-vector operations, under a settled clock contract."""
    if issue := feasible(model, timeout_ms):
        return issue
    inputs, state, typed, legal, outputs, following = reference(model)
    writes, reset = _parse(model, Path(path).read_text(encoding="utf-8"), inputs, state)
    mismatch = {
        "reset." + s.name: reset[s.name] != literal(s.type, s.initial) for s in model.states
    }
    for prefix, group in (("o_", outputs), ("n_", following)):
        mismatch.update(
            {prefix + key: writes[prefix + key] != value for key, value in group.items()}
        )
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.add(typed, legal, any_of(*mismatch.values()))
    status = solver.check()
    if export:
        Path(export).write_text(
            f"; SystemC profile versus IR — expected {status}\n" + solver.to_smt2(),
            encoding="utf-8",
        )
    if status == z3.unknown:
        return Comparison("unknown", solver.reason_unknown())
    if status == z3.sat:
        solution = solver.model()
        old = {s.name: read(solution, state[s.name], s.type) for s in model.states}
        sample = {s.name: read(solution, inputs[s.name], s.type) for s in model.inputs}
        wrong = [
            key
            for key, test in mismatch.items()
            if z3.is_true(solution.eval(test, model_completion=True))
        ]
        return Comparison(
            "different", f"state {old}, inputs {sample}, mismatch in " + ", ".join(wrong)
        )
    return Comparison(
        "proved",
        "Z3 verified the generated SystemC subset's reset, outputs and next state "
        "under legal inputs and settled signal semantics. Process wiring checked structurally.",
    )
