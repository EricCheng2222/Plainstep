"""Conservative structural checks for explicitly declared level crossings."""

from collections import defaultdict, deque
from dataclasses import dataclass

from .ir import SpecError
from .rtl import COMBINATIONAL, lower


@dataclass
class ClockReport:
    clocks: list[str]
    registers: int
    crossings: list[str]
    issues: list[str]

    def describe(self):
        status = "UNSAFE" if self.issues else "CHECKED"
        summary = (
            f"{status} clock structure — {len(self.clocks)} clock(s), "
            f"{self.registers} register bit(s), {len(self.crossings)} recognized crossing(s)"
        )
        return "\n".join([summary, *self.crossings, *self.issues])


def _domains(ports, declarations, asynchronous):
    """Require a declared origin or sampling clock on every external data port."""
    clocks, assigned = {}, {}

    def assign(port, clock):
        if port not in ports:
            raise SpecError(f"no such top-level port {port!r}")
        if port in assigned:
            raise SpecError(f"duplicate domain declaration for {port!r}")
        assigned[port] = clock

    for declaration in declarations:
        clock, _, names = declaration.partition("=")
        assign(clock, clock)
        p = ports[clock]
        if p["direction"] != "input" or len(p["bits"]) != 1:
            raise SpecError(f"{clock!r} must be a one-bit clock input")
        clocks[p["bits"][0]] = clock
        if names:
            for port in names.split(","):
                assign(port, clock)
    for port in asynchronous:
        assign(port, None)
        if ports[port]["direction"] != "input" or len(ports[port]["bits"]) != 1:
            raise SpecError("--async requires a single-bit level input")
    if unknown := sorted(ports.keys() - assigned.keys()):
        raise SpecError("declare a clock domain for " + ", ".join(unknown))
    if not clocks:
        raise SpecError("declare at least one clock with --domain")
    return clocks, assigned


def check_cdc(path, top, domains, levels=(), asynchronous=()):
    """Trace all input/register sources to register data pins and external outputs.

    Only a directly wired two-flop receiver for an explicitly identified
    one-bit level is recognized. No timing or analog behavior is inferred.
    """
    m = lower(path, top).module
    if m.get("memories") or m.get("attributes", {}).get("blackbox"):
        raise SpecError(
            "CDC inspection requires a flattened design without memories or black boxes"
        )
    ports = m["ports"]
    clocks, assigned = _domains(ports, domains, asynchronous)
    names = {}
    for name, net in m["netnames"].items():
        if not net.get("hide_name"):
            for n, bit in enumerate(net["bits"]):
                names.setdefault(bit, name if len(net["bits"]) == 1 else f"{name}[{n}]")

    def label(bit):
        return names.get(bit, f"bit {bit}")

    sources, uses, pins = {}, defaultdict(list), {}
    wide = set()
    for name, port in ports.items():
        bits = port["bits"]
        if port["direction"] == "input":
            if len(bits) > 1:
                wide.update(bits)
            for bit in bits:
                if bit not in clocks:
                    names[bit] = name if len(bits) == 1 else label(bit)
                    sources[bit] = assigned[name]
        elif port["direction"] == "output":
            for bit in bits:
                uses[bit].append(("output", name))
        else:
            raise SpecError(f"unsupported bidirectional port {name!r}")

    # Record direct fan-out separately from transitive combinational cones.
    # Vector primitives conservatively connect each operand to every result bit.
    logic = {}
    for key, cell in m["cells"].items():
        kind, con = cell["type"], cell["connections"]
        if any(b in ("x", "z") for bits in con.values() for b in bits):
            raise SpecError("CDC inspection found an undefined X or Z bit")
        if kind == "$dff":
            clock = clocks.get(con["CLK"][0])
            if clock is None or int(cell["parameters"]["CLK_POLARITY"], 2) != 1:
                raise SpecError(
                    f"{label(con['Q'][0])} must use the rising edge of a declared clock directly"
                )
            if len(con["Q"]) > 1:
                wide.update(con["Q"])
            for d, q in zip(con["D"], con["Q"], strict=True):
                sources[q] = clock
                pins[q] = d
                uses[d].append(("D", q))
        elif kind in COMBINATIONAL:
            logic[key] = [
                bit
                for pin, bits in con.items()
                if cell["port_directions"][pin] == "output"
                for bit in bits
            ]
            for pin, bits in con.items():
                if cell["port_directions"][pin] == "input":
                    for bit in bits:
                        uses[bit].append(("logic", key))
        else:
            raise SpecError(f"unsupported CDC cell {kind!r} at {key}")
    for bit, clock in clocks.items():
        if uses[bit]:
            raise SpecError(f"clock {clock!r} is also used as data or logic")
    if not pins:
        raise SpecError("CDC inspection needs at least one register")
    authorized = {}
    for level in [*levels, *asynchronous]:
        net = m["netnames"].get(level)
        if not net or len(net["bits"]) != 1:
            raise SpecError(f"{level!r} must name a single-bit source level")
        bit = net["bits"][0]
        if bit not in sources or bit in wide:
            raise SpecError(f"{level!r} must be a scalar input or register, outside a bus")
        if bit in authorized:
            raise SpecError(f"duplicate level declaration for {level!r}")
        authorized[bit] = level

    issues, crossings = set(), []
    receivers = {}
    requested = set(authorized)
    # For each launch, follow combinational edges up to the first capture.
    for start, origin in sources.items():
        seen, cells, pending = {start}, set(), [start]
        for bit in pending:
            for kind, target in uses[bit]:
                if kind == "logic":
                    if target not in cells:
                        cells.add(target)
                        for net in logic[target]:
                            if net not in seen:
                                seen.add(net)
                                pending.append(net)
                    continue
                destination = sources[target] if kind == "D" else assigned[target]
                if origin == destination:
                    continue
                source = authorized.get(start, label(start))
                requested.discard(start)
                endpoint = label(target) if kind == "D" else f"output {target}"
                path_name = f"{source} ({origin or 'async'}) -> {endpoint} ({destination})"
                if kind == "output":
                    issues.add(f"{path_name}: unsynchronized output")
                elif bit != start:
                    issues.add(f"{path_name}: combinational logic before synchronization")
                elif start not in authorized:
                    issues.add(f"{path_name}: undeclared crossing, only scalar levels supported")
                elif target in wide or len(uses[target]) != 1 or uses[target][0][0] != "D":
                    issues.add(f"{path_name}: first stage needs a single direct second-stage load")
                else:
                    second = uses[target][0][1]
                    if sources[second] != destination or second in wide or second == target:
                        issues.add(f"{path_name}: invalid second stage or clock")
                    elif (start, destination) in receivers:
                        issues.add(f"{path_name}: duplicated synchronizer into {destination}")
                    else:
                        receivers[start, destination] = second
                        crossings.append(f"{path_name} -> {label(second)} ({destination})")

    # Flag independently synchronized levels that meet again, even after
    # further register stages. We cannot establish a coherent word or protocol.
    tags = defaultdict(set)
    queue = deque((bit, source) for (source, _), bit in receivers.items())
    while queue:
        bit, source = queue.popleft()
        if source in tags[bit]:
            continue
        tags[bit].add(source)
        if len(tags[bit]) > 1:
            issues.add(f"{label(bit)}: separately synchronized levels reconverge")
        for kind, target in uses[bit]:
            if kind == "logic":
                queue.extend((out, source) for out in logic[target])
            elif kind == "D":
                queue.append((target, source))
    for bit in requested:
        issues.add(f"{authorized[bit]}: declared level has no crossing to check")
    return ClockReport(sorted(clocks.values()), len(pins), sorted(crossings), sorted(issues))
