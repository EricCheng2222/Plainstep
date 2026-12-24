"""Passive SystemVerilog property checks on observed DUT values and transitions."""

from .codegen import Verilog, _number, _width


class _Expressions(Verilog):
    def expression(self, expr):
        if expr.op == "next":
            return "s_" + expr.value
        return super().expression(expr)


def _observe(model, expr, *, after=False):
    # Use sampled outputs, never the DUT's implementation equations, in
    # current-step claims. Recompute local aliases from the observations.
    expr.names.update({s.name: "sample_i_" + s.name for s in model.inputs})
    expr.names.update({s.name: ("s_" if after else "sample_s_") + s.name for s in model.states})
    outputs = {s.name for s in model.outputs}
    for eq in model.equations:
        if eq.name in outputs and not after:
            expr.names[eq.name] = "sample_o_" + eq.name
        else:
            expr.names[eq.name] = expr.expression(eq.expr)


def monitor(model):
    """Sample just before the rising edge and examine settled state at the falling edge."""
    groups = [("i_", model.inputs), ("o_", model.outputs), ("s_", model.states)]
    signals = [(p + s.name, s.type) for p, group in groups for s in group]
    interface = ["  input wire clk", "  input wire rst"]
    interface.extend(f"  input wire {_width(t)}{n}" for n, t in signals)
    lines = [
        "// Generated passive monitor. Supply a sampling clock and a synchronous reset.",
        "// Rising edge: sample the old state, inputs and outputs. Falling edge: check the update.",
        "`default_nettype none",
        f"module ps_{model.name}_monitor(",
        ",\n".join(interface),
        ");",
        "  reg sampled = 0;",
        "  reg initialized = 0;",
        "  reg reset_seen;",
        "  integer step = 0;",
    ]
    lines += [f"  reg {_width(t)}sample_{n};" for n, t in signals]
    lines += [
        "  always @(posedge clk) begin",
        "    sampled <= 1'b1;",
        "    reset_seen <= rst;",
        *(f"    sample_{n} <= {n};" for n, _ in signals),
        "  end",
    ]
    expr = _Expressions(model)
    _observe(model, expr)
    declarations, reset, checks, report = [], [], [], []

    def check(condition, message):
        return f'if (({condition}) !== 1\'b1) $fatal(1, "{model.name} step %0d {message}", step);'

    for s in model.states:
        reset.append(check(f"s_{s.name} == {_number(s.type, s.initial)}", f"reset s_{s.name}"))
    for name, typ in signals:
        for port in [name, "sample_" + name] if name.startswith("s_") else ["sample_" + name]:
            checks.append(check(f"^{port} !== 1'bx", f"unknown X/Z on {port}"))
            if typ.size < (1 << typ.width):
                checks.append(check(f"{port} < {typ.width}'d{typ.size}", f"invalid {port}"))
    invariants = []
    for index, claim in enumerate(model.claims, 1):
        test = expr.expression(claim.test)
        trigger = expr.expression(claim.trigger) if claim.trigger else "1'b1"
        label = f"{claim.kind} {index} at source line {claim.at.line}"
        if claim.trigger or claim.kind == "cover":
            goal = test if claim.kind == "cover" else trigger
            declarations.append(f"  integer hits_{index} = 0;")
            checks.append(f"if ({goal}) hits_{index} = hits_{index} + 1;")
            report.append(f'    $display("PLAINSTEP HIT {model.name} {index} %0d", hits_{index});')
        if claim.kind == "cover":
            continue
        if claim.kind == "invariant":
            invariants.append((claim, label))
        if claim.within:
            age = f"pending_{index}"
            declarations.append(f"  reg [{claim.within - 1}:0] {age};")
            reset.append(f"{age} = '0;")
            checks += [
                check(f"{test} || !{age}[{claim.within - 1}]", f"deadline {label}"),
                f"if ({test}) {age} = '0;",
                f"else {age} = ({age} << 1) | {claim.within}'({trigger});",
            ]
        else:
            checks.append(check(f"!({trigger}) || ({test})", label))
    if invariants:
        _observe(model, expr, after=True)
        for claim, label in invariants:
            checks.append(check(expr.expression(claim.test), label + " after update"))
    lines.extend(declarations + expr.logic)
    lines += [
        "  always @(negedge clk) begin",
        "    if (sampled) begin",
        "      if (reset_seen === 1'b1) begin",
        "        initialized = 1'b1;",
        "        step = 0;",
        *("        " + line for line in reset),
        "      end else begin",
        f'        if (reset_seen !== 1\'b0 || !initialized) $fatal(1, "{model.name} invalid or missing reset");',
        *("        " + line for line in checks),
        "        step = step + 1;",
        "      end",
        "    end",
        "  end",
    ]
    if report:
        lines.extend(["  final begin", *report, "  end"])
    return "\n".join([*lines, "endmodule", "`default_nettype wire", ""])
