"""Portable simulation scoreboards. Both kernels consume the very same vectors."""

from .codegen import _number, _width
from .ir import BOOL
from .systemc import cpp_type


def _fields(model):
    return [
        (prefix + signal.name, signal)
        for prefix, signals in (("i_", model.inputs), ("o_", model.outputs), ("s_", model.states))
        for signal in signals
    ]


def vector(model, frame, *, start):
    """MSB first. The marker starts a new run from reset, including the first row."""

    def bits(signals, values):
        return "".join(f"{s.type.encode(values[s.name]):0{s.type.width}b}" for s in signals)

    return (
        str(int(start))
        + str(int(bool(frame.failures)))
        + bits(model.inputs, frame.inputs)
        + bits(model.outputs, frame.outputs)
        + bits(model.states, frame.next)
    )


def verilog_bench(model, count):
    fields = _fields(model)
    width = 2 + sum(s.type.width for _, s in fields)
    unpack = ["restart", "failed"]
    names = [name for name, _ in fields]
    connections = [f".{n}({n})" for n in names]
    clocking = [".clk(clk)", ".rst(rst)"]
    lines = [
        "// Self-checking SystemVerilog. Run from the directory containing the .mem file.",
        "`timescale 1ns/1ps",
        "`default_nettype none",
        f"module ps_{model.name}_tb;",
        f"  localparam integer COUNT = {count};",
        f"  reg [{width - 1}:0] vectors [0:COUNT-1];",
        "  reg clk, rst, restart, failed;",
        "  integer row;",
    ]
    for name, s in fields:
        if name.startswith("i_"):
            lines.append(f"  reg {_width(s.type)}{name};")
            unpack.append(name)
        else:
            lines += [
                f"  wire {_width(s.type)}{name};",
                f"  reg {_width(s.type)}expected_{name};",
            ]
            unpack.append("expected_" + name)
    lines += [
        f"  ps_{model.name} dut(",
        "    " + ",\n    ".join((clocking if model.states else []) + connections),
        "  );",
        f"  ps_{model.name}_monitor monitor(",
        "    " + ",\n    ".join(clocking + connections),
        "  );",
        "  initial begin",
        "    clk = 0; rst = 1;",
        '    if ($test$plusargs("waves")) begin',
        f'      $dumpfile("{model.name}.rtl.vcd");',
        f"      $dumpvars(0, ps_{model.name}_tb);",
        "    end",
        f'    $readmemb("{model.name}.mem", vectors);',
        "    for (row = 0; row < COUNT; row = row + 1) begin",
        "      if (^vectors[row] === 1'bx)",
        '        $fatal(1, "Missing or unknown vector %0d", row);',
        "      {" + ", ".join(unpack) + "} = vectors[row];",
        '      if (row == 0 && !restart) $fatal(1, "Missing reset marker");',
        "      if (restart) begin",
        "        rst = 1; #1; clk = 1; #1;",
    ]

    def compare(port, expected, indent="      "):
        lines.extend(
            [
                f"{indent}if ({port} !== {expected})",
                f'{indent}  $fatal(1, "FAIL vector %0d {port} expected %h, got %h", row, {expected}, {port});',
            ]
        )

    for s in model.states:
        compare("s_" + s.name, _number(s.type, s.initial), "        ")
    lines += [
        "        clk = 0; #1;",
        "      end",
        "      rst = 0; #1;",
        "      // Combinational outputs use the old state.",
    ]
    for s in model.outputs:
        compare("o_" + s.name, "expected_o_" + s.name)
    lines.append("      clk = 1; #1;")
    for s in model.states:
        compare("s_" + s.name, "expected_s_" + s.name)
    lines += [
        "      clk = 0; #1;",
        '      if (failed) $fatal(1, "Reference requirement failed at vector %0d", row);',
        "    end",
        f'    $display("PLAINSTEP PASS {model.name} %0d", row);',
        "    $finish;",
        "  end",
        "endmodule",
        "`default_nettype wire",
        "",
    ]
    return "\n".join(lines)


def systemc_bench(model, count):
    fields = _fields(model)
    width = 2 + sum(s.type.width for _, s in fields)
    lines = [
        "// SystemC scoreboard. Run from the directory containing the .mem file.",
        f'#include "{model.name}.hpp"',
        "#include <fstream>",
        "#include <iostream>",
        "#include <string>",
        "",
        "int sc_main(int argc, char** argv) {",
        "  using namespace sc_core;",
        '  sc_signal<bool> clk("clk"), rst("rst");',
        f'  ps_{model.name} dut("dut");',
    ]
    if model.states:
        lines.append("  dut.clk(clk); dut.rst(rst);")
    for name, s in fields:
        lines.extend(
            [
                f'  sc_signal<{cpp_type(s.type)}> {name}("{name}");',
                f"  dut.{name}({name});",
            ]
        )
    lines += [
        "  sc_trace_file* waves = nullptr;",
        '  if (argc > 1 && std::string(argv[1]) == "--waves") {',
        f'    waves = sc_create_vcd_trace_file("{model.name}.systemc");',
        *(f'    sc_trace(waves, {n}, "{n}");' for n in ["clk", "rst", *(n for n, _ in fields)]),
        "  }",
        "  auto done = [&](int status) {",
        "    if (waves) sc_close_vcd_trace_file(waves);",
        "    return status;",
        "  };",
        f'  std::ifstream data("{model.name}.mem");',
        "  std::string bits;",
        "  unsigned row = 0;",
        "  auto settle = []() { sc_start(1, SC_NS); };",
        "  while (data >> bits) {",
        f'    if (bits.size() != {width} || bits.find_first_not_of("01") != std::string::npos',
        "        || (!row && bits[0] != '1')) {",
        '      std::cerr << "Invalid vector " << row << "\\n"; return done(1);',
        "    }",
    ]
    offset = 2
    for name, s in fields:
        if s.type == BOOL:
            value = f"(bits[{offset}] == '1')"
        else:
            value = f'{cpp_type(s.type)}(("0b0" + bits.substr({offset}, {s.type.width})).c_str())'
        offset += s.type.width
        if name.startswith("i_"):
            lines.append(f"    {name}.write({value});")
        else:
            lines.append(f"    const auto expected_{name} = {value};")
    lines += [
        "    if (bits[0] == '1') {",
        "      rst.write(true); settle(); clk.write(true); settle();",
    ]

    def compare(port, expected, indent="    "):
        lines.extend(
            [
                f"{indent}if ({port}.read() != {expected}) {{",
                f'{indent}  std::cerr << "FAIL vector " << row << " {port} expected " << {expected}',
                f'{indent}            << ", got " << {port}.read() << "\\n";',
                f"{indent}  return done(1);",
                f"{indent}}}",
            ]
        )

    for s in model.states:
        # Encode the reset from the IR independently of the SystemC emitter.
        value = (
            str(s.initial).lower()
            if s.type == BOOL
            else (f'{cpp_type(s.type)}("0b0{s.type.encode(s.initial):b}")')
        )
        compare("s_" + s.name, value, "      ")
    lines += [
        "      clk.write(false); settle();",
        "    }",
        "    rst.write(false); settle();",
    ]
    for s in model.outputs:
        compare("o_" + s.name, "expected_o_" + s.name)
    lines.append("    clk.write(true); settle();")
    for s in model.states:
        compare("s_" + s.name, "expected_s_" + s.name)
    lines += [
        "    clk.write(false); settle();",
        "    if (bits[1] == '1') {",
        '      std::cerr << "Reference requirement failed at vector " << row << "\\n";',
        "      return done(1);",
        "    }",
        "    ++row;",
        "  }",
        f"  if (row != {count} || !data.eof()) {{",
        '    std::cerr << "Missing or incomplete vectors\\n"; return done(1);',
        "  }",
        f'  std::cout << "PLAINSTEP PASS {model.name} " << row << "\\n";',
        "  return done(0);",
        "}",
        "",
    ]
    return "\n".join(lines)
