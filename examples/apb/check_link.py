"""Check the connected IR against an independent APB register transaction.

One symbolic transition covers any legal phase, saved command, register contents,
new command and peripheral readiness. There is no fairness or latency assumption.
"""

import argparse
from pathlib import Path

import z3
from z3.z3util import get_vars

from plainstep import SpecError, load
from plainstep.symbolic import domain, environment, literal, signals, term

EXAMPLES = Path(__file__).resolve().parents[1]
FORWARD = ("psel", "penable", "pwrite", "paddr", "pwdata")
REVERSE = ("pready", "pslverr", "prdata")


def check_link(master, slave, export=None, *, system=None):
    if master.assumptions or slave.assumptions:
        raise SpecError("the link check requires unrestricted inputs")
    if master.initial() != dict(phase="idle", address=0, data=0, operation_is_a_write=False):
        raise SpecError("unexpected master reset")
    if slave.initial() != dict(control_register=0, scratch_register=0):
        raise SpecError("unexpected peripheral reset")

    saved = signals(master.states, "saved_")
    registers = signals(slave.states, "register_")
    request = signals(master.inputs, "request_")
    available = z3.Bool("peripheral_is_ready")
    # Resolve the forward bus first. A dependency on any of the slave's
    # return pins would invalidate this evaluation order.
    open_loop = environment(master, saved, request)
    bus = {key: open_loop[key] for key in FORWARD}
    for pin, value in bus.items():
        if any(z3.eq(pin_var, request[k]) for pin_var in get_vars(value) for k in REVERSE):
            raise SpecError(f"possible combinational feedback through {pin}")
    peripheral = environment(slave, registers, bus | {"peripheral_is_ready": available})
    reply = {key: peripheral[key] for key in REVERSE}
    controller = environment(master, saved, request | reply)
    m_next = {eq.name: term(eq.expr, controller) for eq in master.updates}
    s_next = {eq.name: term(eq.expr, peripheral) for eq in slave.updates}

    phase = next(s.type for s in master.states if s.name == "phase")
    idle, setup, access = [literal(phase, name) for name in ("idle", "setup", "access")]
    old = saved["phase"]
    write, address, data = saved["operation_is_a_write"], saved["address"], saved["data"]
    complete = z3.And(old == access, available)
    ready = z3.Or(old == idle, complete)
    accept = z3.And(ready, request["request_is_valid"])
    invalid = z3.And(complete, address != 0, address != 4)
    read = z3.And(complete, z3.Not(invalid), z3.Not(write))
    value = z3.If(address == 0, registers["control_register"], registers["scratch_register"])
    result = z3.If(read, value, 0)
    # An access holds until completion. Only an accepted request can replace
    # the payload. Completion and replacement can share the same rising edge.
    phase_next = z3.If(accept, setup, z3.If(ready, idle, access))
    checks = {
        "select": bus["psel"] == (old != idle),
        "enable": bus["penable"] == (old == access),
        "direction": bus["pwrite"] == write,
        "address": bus["paddr"] == address,
        "data": bus["pwdata"] == data,
        "peripheral completion": reply["pready"] == complete,
        "decode error": reply["pslverr"] == invalid,
        "peripheral read": reply["prdata"] == result,
        "request ready": controller["master_is_ready"] == ready,
        "response valid": controller["response_is_valid"] == complete,
        "response error": controller["response_is_an_error"] == invalid,
        "response data": controller["read_result"] == result,
        "next phase": m_next["phase"] == phase_next,
        "latched direction": m_next["operation_is_a_write"]
        == z3.If(accept, request["request_is_a_write"], write),
        "latched address": m_next["address"]
        == z3.If(accept, request["requested_address"], address),
        "latched data": m_next["data"] == z3.If(accept, request["requested_data"], data),
    }
    for offset, key in [(0, "control_register"), (4, "scratch_register")]:
        commit = z3.And(complete, write, address == offset)
        checks[key] = s_next[key] == z3.If(commit, data, registers[key])
    if system is not None:
        # Compare the *compiler's* connections with this independent wiring
        # for arbitrary typed pre-state and inputs, including private APB nets.
        start = {f"controller_{k}": v for k, v in master.initial().items()}
        start.update({f"peripheral_{k}": v for k, v in slave.initial().items()})
        if system.assumptions or system.initial() != start:
            raise SpecError("unexpected subsystem reset or restricted environment")
        inputs = {k: v for k, v in request.items() if k not in REVERSE}
        inputs["peripheral_is_ready"] = available
        state = {f"controller_{k}": v for k, v in saved.items()}
        state.update({f"peripheral_{k}": v for k, v in registers.items()})
        actual = environment(system, state, inputs)
        observed = {s.name: controller[s.name] for s in master.outputs if s.name not in FORWARD}
        observed.update(registers)
        if {s.name for s in system.inputs} != set(inputs) or {
            s.name for s in system.outputs
        } != set(observed):
            raise SpecError("unexpected subsystem interface")
        observed.update({f"controller_{k}": v for k, v in bus.items()})
        observed.update({f"peripheral_{k}": v for k, v in reply.items()})
        for key, expected in observed.items():
            checks[f"linked {key}"] = actual[key] == expected
        after = {f"controller_{k}": v for k, v in m_next.items()}
        after.update({f"peripheral_{k}": v for k, v in s_next.items()})
        for eq in system.updates:
            checks[f"linked next {eq.name}"] = term(eq.expr, actual) == after[eq.name]
    solver = z3.Solver()
    solver.set(timeout=10000)
    solver.add(*domain(master.states, saved), *domain(slave.states, registers))
    solver.add(z3.Not(z3.And(*checks.values())))
    if export:
        export.write_text("; Connected APB IR mismatch — expected unsat\n" + solver.to_smt2())
    status = solver.check()
    if status == z3.unknown:
        raise SpecError(solver.reason_unknown())
    if status == z3.sat:
        witness = solver.model()
        failed = [
            k for k, v in checks.items() if z3.is_false(witness.eval(v, model_completion=True))
        ]
        raise SpecError(f"APB mismatch in {', '.join(failed)}\n{witness}")
    return len(checks)


def prove_pair(path=None):
    master = load(EXAMPLES / "APB_master.english")
    slave = load(EXAMPLES / "APB_slave.english")
    system = load(EXAMPLES / "APB_system.english")
    count = check_link(master, slave, path, system=system)
    print(f"APB PROVED 18 connected IR checks plus reset and {count - 18} subsystem comparisons")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smt2", type=Path)
    args = parser.parse_args()
    try:
        prove_pair(args.smt2)
    except (SpecError, OSError) as exc:
        parser.error(str(exc))
