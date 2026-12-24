"""Negative controls for unknown propagation and integration clock checks."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from plainstep import SpecError, compile_text, load
from plainstep.cdc import check_cdc
from plainstep.cli import main
from plainstep.codegen import Verilog
from plainstep.compare import compare_verilog

pytestmark = pytest.mark.skipif(
    not (
        shutil.which("yosys")
        or shutil.which("yowasp-yosys")
        or shutil.which("yowasp-yosys", path=str(Path(sys.executable).parent))
    ),
    reason="requires Yosys or the rtl extra",
)
BRIDGE = Path("examples/level_bridge/src/level_bridge.v")
DOMAINS = ["src_clk=request", "dst_clk=observed"]
ARBITER = "examples/arbiter/src/arbiter.english"


def bridge(tmp_path, text, domains=DOMAINS, levels=("source_level",)):
    path = tmp_path / "bridge.v"
    path.write_text(text)
    return check_cdc(path, "level_bridge", domains, levels)


def test_checked_bridge_and_command(tmp_path, capsys):
    command = [
        "check-cdc",
        str(BRIDGE),
        "--top",
        "level_bridge",
        "--domain",
        DOMAINS[0],
        "--domain",
        DOMAINS[1],
    ]
    assert main([*command, "--level", "source_level"]) == 0
    summary = capsys.readouterr().out
    assert "1 recognized crossing" in summary and "first_stage (dst_clk)" in summary
    assert main(command) == 1
    assert "undeclared crossing" in capsys.readouterr().out
    assert main([*command, "--async", "request"]) == 2
    assert "duplicate" in capsys.readouterr().err
    with pytest.raises(SpecError, match="declare a clock domain"):
        bridge(tmp_path, BRIDGE.read_text(), ["src_clk", "dst_clk=observed"])


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("observed = second_stage", "observed = source_level", "unsynchronized output"),
        ("observed = second_stage", "observed = first_stage", "single direct"),
        ("first_stage <= source_level", "first_stage <= ~source_level", "combinational logic"),
        ("second_stage <= first_stage", "second_stage <= ~first_stage", "single direct"),
        ("second_stage <= first_stage", "second_stage <= source_level", "single direct"),
        ("observed = second_stage", "observed = second_stage & first_stage", "single direct"),
    ],
)
def test_unsafe_receivers(tmp_path, old, new, problem):
    result = bridge(tmp_path, BRIDGE.read_text().replace(old, new))
    assert any(problem in err for err in result.issues), result


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("posedge dst_clk", "negedge dst_clk", "rising edge"),
        ("posedge dst_clk", "posedge (dst_clk & request)", "declared clock"),
        ("observed = second_stage", "observed = dst_clk", "also used as data"),
        ("request,", "[2:0] request,", "scalar input"),
    ],
)
def test_unsupported_clocks_and_buses(tmp_path, old, new, problem):
    text = BRIDGE.read_text().replace(old, new)
    if old == "request,":
        text = text.replace("reg source_level;", "reg [2:0] source_level;")
        problem = "single-bit"
    with pytest.raises(SpecError, match=problem):
        bridge(tmp_path, text)


def test_external_level_and_reconvergence(tmp_path):
    path = tmp_path / "external.v"
    path.write_text("""
    module external(input clk, input a, input b, output result);
        reg a1, a2, b1, b2, next_a;
        always @(posedge clk) begin
            a1 <= a; a2 <= a1; next_a <= a2;
            b1 <= b; b2 <= b1;
        end
        assign result = next_a & b2;
    endmodule
    """)
    report = check_cdc(path, "external", ["clk=result"], asynchronous=["a", "b"])
    assert len(report.crossings) == 2
    assert "reconverge" in report.describe()
    path.write_text(path.read_text().replace("b1 <= b;", "b1 <= a;"))
    report = check_cdc(path, "external", ["clk=result,b"], asynchronous=["a"])
    assert "duplicated synchronizer" in report.describe()


def test_xz_catches_reset_that_is_correct_in_binary(tmp_path):
    m = load(ARBITER)
    path = tmp_path / "reset.v"
    path.write_text(
        Verilog(m)
        .source()
        .replace(
            "s_wait_for_the_writer <= 1'd0",
            "s_wait_for_the_writer <= i_reader_is_waiting ^ i_reader_is_waiting",
        )
    )
    assert compare_verilog(m, path, clocked=True).status == "proved"
    result = compare_verilog(m, path, clocked=True, xz=True)
    assert result.status == "different" and "X/Z synchronous reset" in result.detail


def test_output_only_mismatch_is_distinct_from_reset_and_update(tmp_path):
    m = load(ARBITER)
    path = tmp_path / "grant.v"
    path.write_text(Verilog(m).source().replace("assign o_grant = t_8;", "assign o_grant = 2'd0;"))
    result = compare_verilog(m, path, clocked=True, xz=True)
    assert result.status == "different" and "o_grant" in result.detail


def test_xz_export_and_negative_control(tmp_path, capsys):
    smt = tmp_path / "arbiter.smt2"
    base = [
        "compare-verilog",
        ARBITER,
        "examples/arbiter/output/FairArbiter.v",
        "--clocked",
        "--xz",
    ]
    assert main([*base, "--smt2", str(smt)]) == 0
    assert "X/Z mask proof" in capsys.readouterr().out
    text = smt.read_text()
    for mode in ["Binary", "X/Z"]:
        for goal in [
            "reset feasible",
            "reset mismatch",
            "legal step feasible",
            "outputs mismatch",
            "next state mismatch",
        ]:
            assert f"; {mode} {goal}" in text
    if shutil.which("z3"):
        replay = subprocess.check_output(["z3", str(smt)], text=True)
        assert replay.splitlines() == ["sat", "unsat", "sat", "unsat", "unsat"] * 2
    assert main([*base, "--unknown-input", "i_reader_is_waiting"]) == 1
    out = capsys.readouterr().out
    assert "X/Z masks" in out and "o_grant" in out
    assert main([*base, "--unknown-input", "rst"]) == 2
    assert main([*base[:-1], "--unknown-input", "i_reader_is_waiting"]) == 2


def test_unknown_mask_does_not_need_to_affect_results(tmp_path):
    spec = compile_text("""
    spec Mask. input x is unsigned 8. input enable is boolean. output y is unsigned 8.
    emit y as if enable then x else 0. assume "inactive" that not enable.
    """)
    path = tmp_path / "mask.v"
    path.write_text(Verilog(spec).source())
    assert compare_verilog(spec, path, xz=True, unknown_inputs=["i_x"]).status == "proved"
    assert compare_verilog(spec, path, xz=True, unknown_inputs=["i_enable"]).status == "different"


def test_clock_as_data_is_rejected_even_when_binary_equivalent(tmp_path):
    m = load(ARBITER)
    path = tmp_path / "clock.v"
    path.write_text(Verilog(m).source().replace("if (rst)", "if (rst | (clk & ~clk))"))
    with pytest.raises(SpecError, match="clk must not"):
        compare_verilog(m, path, clocked=True)


@pytest.mark.skipif(
    not (shutil.which("iverilog") and shutil.which("vvp")), reason="requires Icarus Verilog"
)
@pytest.mark.parametrize("symbol", ["x", "z"])
def test_real_four_state_simulator_matches_mask_example(tmp_path, symbol):
    m = load(ARBITER)
    original = Verilog(m).source()
    for expected, rtl in [
        ("0", original),
        (
            "x",
            original.replace(
                "s_wait_for_the_writer <= 1'd0",
                "s_wait_for_the_writer <= i_reader_is_waiting ^ i_reader_is_waiting",
            ),
        ),
    ]:
        path = tmp_path / "test.v"
        path.write_text(
            rtl
            + f"""
        module top;
          reg clk, rst;
          wire wait_bit;
          ps_FairArbiter dut(clk, rst, 1'b{symbol}, 1'b{symbol}, , wait_bit);
          initial begin
            clk = 0; rst = 1; #1 clk = 1; #1 $display("%b", wait_bit);
          end
        endmodule
        """
        )
        exe = tmp_path / "sim"
        subprocess.run(["iverilog", "-g2005", "-s", "top", "-o", exe, path], check=True)
        assert subprocess.check_output(["vvp", exe], text=True).strip() == expected


def test_real_hierarchy_closes_and_detects_a_crossed_apb_bus(tmp_path):
    m = load("examples/apb/src/APB_system.english")
    path = tmp_path / "ApbSubsystem.v"
    text = Verilog(m).source()
    path.write_text(text)
    assert compare_verilog(m, path, clocked=True, xz=True).status == "proved"
    original = ".i_paddr(w_controller_paddr)"
    assert text.count(original) == 2
    path.write_text(text.replace(original, ".i_paddr(w_controller_pwdata)"))
    for clocked in (False, True):
        assert compare_verilog(m, path, clocked=clocked).status == "different"
