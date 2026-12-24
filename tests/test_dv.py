"""Exercise generated testbenches against real implementations and injected mistakes."""

import json
import shutil
from hashlib import sha256

import pytest

from plainstep import SpecError, compile_text, load
from plainstep.cli import main
from plainstep.codegen import Verilog, emit
from plainstep.dv import generate, random_trace
from plainstep.prove_systemc import prove_systemc
from plainstep.runtime import replay

ARB = "examples/arbiter/src/arbiter.english"
COUNTER = "examples/counter/src/counter.pspec"
OVERFLOW = "examples/overflow/src/overflow.english"
icarus = pytest.mark.skipif(
    not (shutil.which("iverilog") and shutil.which("vvp")), reason="requires Icarus Verilog"
)


def write_spec(tmp_path, source):
    path = tmp_path / "test.pspec"
    path.write_text(source)
    return str(path)


def test_seeded_random_cases_are_replayable_and_legal():
    model = load(COUNTER)
    files, report = generate(model, cycles=180, seed=8675309)
    assert (files, report) == generate(model, cycles=180, seed=8675309)
    assert generate(model, cycles=180, seed=8)[0]["Counter.mem"] != files["Counter.mem"]
    frames = list(replay(model, files["Counter.random.jsonl"].decode().splitlines()))
    assert len(frames) == report["cycles"] == 180
    assert all(not (f.inputs["arrive"] and f.inputs["depart"]) for f in frames)
    assert report["runs"] == {} and report["failures"] == []
    rows = files["Counter.mem"].splitlines()
    assert rows[0] == b"1000100000000"
    assert all(r.startswith(b"00") and len(r) == 13 for r in rows[1:])


def test_rare_constraint_and_unrelated_field():
    model = compile_text("""spec Rare.
        input tag is unsigned 128.
        input data is unsigned 16.
        output y is unsigned 16.
        assume "rare" that tag is 31337.
        emit y as data.
    """)
    frames = list(random_trace(model, 30, 27))
    assert all(f.inputs["tag"] == 31337 for f in frames)
    assert len({f.outputs["y"] for f in frames}) > 5
    blocked = compile_text('spec F. output y is boolean. emit y as true. assume "none" that false.')
    with pytest.raises(SpecError, match="no legal stimulus"):
        generate(blocked, cycles=1)


def test_goal_cases_replay_and_restart(tmp_path):
    model = load(COUNTER)
    files, report = generate(model, goals=True, cycles=0)
    assert all(c["hits"] for c in report["coverage"])
    rows = files["Counter.mem"].splitlines()
    assert len(rows) == report["cycles"]
    assert [i for i, row in enumerate(rows) if row[0:1] == b"1"] == [
        case["first_vector"] for case in report["cases"]
    ]
    assert len(report["cases"]) >= 2
    for case in report["cases"]:
        frames = list(replay(model, files[case["trace"]].decode().splitlines()))
        assert frames[0].state == model.initial()
        assert len(frames) == case["cycles"]


def test_trace_checks_observations_defaults_and_protection(tmp_path):
    trace = tmp_path / "source.jsonl"
    trace.write_text('{"inputs":{"arrive":true,"depart":false},"next":{"count":0}}\n')
    args = ["dv", COUNTER, "--trace", str(trace), "-o", str(tmp_path)]
    assert main(args) == 2
    assert not (tmp_path / "Counter.dv.json").exists()
    trace.write_text('{"inputs":{"arrive":true,"depart":false},"next":{"count":1}}\n')
    assert main([*args, "--trace", str(trace)]) == 0
    report = json.loads((tmp_path / "Counter.dv.json").read_text())
    assert report["status"] == "generated" and report["runs"] == {}
    assert report["cycles"] == 2 and report["random_cycles"] == 0
    assert len(set((tmp_path / "Counter.mem").read_text().splitlines())) == 1
    for name, digest in report["sha256"].items():
        assert digest == sha256((tmp_path / name).read_bytes()).hexdigest()
    emitted = tmp_path / "Counter.trace-01.jsonl"
    original = emitted.read_bytes()
    assert main(["dv", COUNTER, "--trace", str(emitted), "-o", str(tmp_path)]) == 2
    assert emitted.read_bytes() == original
    trace.write_text("")
    assert main(args) == 2


def test_strict_goals_and_counterexamples(tmp_path):
    args = ["dv", COUNTER, "--cycles", "1", "-o", str(tmp_path)]
    assert main(args) == 0
    assert main([*args, "--strict"]) == 1
    assert main([*args, "--strict", "--goals"]) == 0
    assert main(["dv", OVERFLOW, "--cycles", "0", "--goals", "-o", str(tmp_path)]) == 1
    data = json.loads((tmp_path / f"{load(OVERFLOW).name}.dv.json").read_text())
    assert data["status"] == "failed" and data["failures"]
    assert data["cases"][0]["trace"].endswith(".counterexample.jsonl")


@pytest.mark.parametrize(
    "options",
    [
        ["--cycles", "-1"],
        ["--cycles", "0"],
        ["--waves"],
        ["--run", "systemc", "--rtl", "wrong.v"],
        ["--run", "icarus", "--systemc", "wrong.hpp"],
    ],
)
def test_usage_errors(tmp_path, options):
    assert main(["dv", ARB, "-o", str(tmp_path), *options]) == 2
    assert not list(tmp_path.iterdir())


def test_missing_tool_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "")
    assert main(["dv", ARB, "-o", str(tmp_path), "--run"]) == 2
    data = json.loads((tmp_path / "FairArbiter.dv.json").read_text())
    assert data["status"] == "error"
    assert "iverilog" in data["runs"]["icarus"]["reason"]
    assert main(["dv", ARB, "-o", str(tmp_path), "--run", "systemc"]) == 2


def test_all_simulators_use_same_vectors(tmp_path, simulator):
    args = [
        "dv",
        ARB,
        "--goals",
        "--strict",
        "--cycles",
        "123",
        "--seed",
        "42",
        "--run",
        simulator,
        "--waves",
        "-o",
        str(tmp_path),
    ]
    assert main(args) == 0
    data = json.loads((tmp_path / "FairArbiter.dv.json").read_text())
    run = data["runs"][simulator]
    assert run["status"] == data["status"] == "passed"
    assert data["cycles"] > 123
    assert "$enddefinitions" in (tmp_path / run["waves"]).read_text()
    assert "PLAINSTEP PASS" in (tmp_path / run["log"]).read_text()
    if simulator != "systemc":
        assert run["observed_hits"] == {str(g["id"]): g["hits"] for g in data["coverage"]}


WIDE = f"""spec Arithmetic.
type Choice is one of first, second, third.
input x is unsigned 128.
input y is unsigned 128.
input choose is Choice.
input b is unsigned 1.
state saved is unsigned 256 initially {2**256 - 1}.
output packed is unsigned 256.
output result is unsigned 128.
output flag is boolean.
output borrow is boolean.
output extended is unsigned 256.
output old is unsigned 256.
let delta be x minus y.
emit result as if choose is first then (~x & y) | (x ^ y) else delta times x.
emit flag as not (bit 127 of delta) xor bit 0 of b.
emit packed as concat(result, y).
emit borrow as delta > x.
emit extended as resize(delta, 256).
emit old as saved.
update saved: when flag, use packed. otherwise, use extended.
require "unsigned comparison" that borrow is (x < y).
require "bottom bits" that resize(packed, 128) is y.
require "previous" that old is saved.
cover "enum" when choose is third.
"""


@pytest.mark.parametrize("simulator", ["systemc", "icarus"], indirect=True)
@pytest.mark.parametrize(
    "source",
    [
        WIDE,
        "spec Static. output y is boolean. emit y as true.",
        "spec Flip. state s is boolean initially true. update s: when s, use false. otherwise, use true.",
        "spec Comb. input x is unsigned 7. output y is unsigned 7. emit y as x plus 1.",
    ],
)
def test_edge_cases(tmp_path, simulator, source):
    spec = write_spec(tmp_path, source)
    model = load(spec)
    assert main(["dv", spec, "--cycles", "100", "-o", str(tmp_path), "--run", simulator]) == 0
    assert prove_systemc(model, tmp_path / f"{model.name}.hpp").status == "proved"


@pytest.mark.parametrize(
    ("replacement", "status", "error"),
    [
        ("assign o_grant = 2'bxx;", 1, "o_grant"),
        ("assign o_grant = 2'bzz;", 1, "o_grant"),
        ("assign o_grant = 2'd0;", 1, "o_grant"),
        ("initial $finish;", 2, "completion marker"),
        ("invalid =", 2, "compile exited"),
    ],
)
@icarus
def test_external_rtl_cannot_silently_pass(tmp_path, replacement, status, error):
    model = load(ARB)
    rtl = tmp_path / "FairArbiter.v"
    broken = Verilog(model).source().replace("assign o_grant = t_8;", replacement)
    rtl.write_text(broken)
    args = ["dv", ARB, "--goals", "--run", "--rtl", str(rtl), "-o", str(tmp_path)]
    assert main(args) == status
    assert rtl.read_text() == broken
    data = json.loads((tmp_path / "FairArbiter.dv.json").read_text())
    assert data["external"] == [rtl.name]
    run = data["runs"]["icarus"]
    assert error in run["reason"] + (tmp_path / run["log"]).read_text()


@pytest.mark.parametrize("simulator", ["systemc"], indirect=True)
def test_external_systemc_catches_wrong_output(tmp_path, simulator):
    (header,) = emit(load(ARB), tmp_path, target="systemc")
    broken = header.read_text().replace(
        "o_grant.write(v_grant);", "o_grant.write(sc_dt::sc_biguint<2>(0));"
    )
    header.write_text(broken)
    assert (
        main(
            [
                "dv",
                ARB,
                "--goals",
                "--run",
                simulator,
                "--systemc",
                str(header),
                "-o",
                str(tmp_path),
            ]
        )
        == 1
    )
    assert header.read_text() == broken
    assert "o_grant" in (tmp_path / "FairArbiter.systemc.log").read_text()


@icarus
def test_deadline_monitor_overlapping_obligations_and_restart(tmp_path):
    spec = write_spec(
        tmp_path,
        """spec Pulse.
        input ask is boolean. input ack is boolean.
        output seen is boolean. emit seen as ack.
        require "soon" when ask then seen within 2 steps.
    """,
    )
    trace = tmp_path / "pulse.jsonl"
    ask = '{"inputs":{"ask":true,"ack":false}}\n'
    ack = '{"inputs":{"ask":false,"ack":true}}\n'
    args = ["dv", spec, "--trace", str(trace), "--trace", str(trace), "--run", "-o", str(tmp_path)]
    trace.write_text(ask * 2)
    assert main(args) == 0
    data = json.loads((tmp_path / "Pulse.dv.json").read_text())
    assert all(c["pending_at_end"] == {"soon": 1} for c in data["cases"])
    trace.write_text(ask * 2 + ack)
    assert main(args) == 0
    trace.write_text(ask * 3)
    assert main(args) == 1
    assert "step 2 deadline" in (tmp_path / "Pulse.icarus.log").read_text()


@icarus
@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ("rst=0;", "missing reset"),
        ("result=1'bx;", "unknown X/Z"),
        ("result=1;", "require 1"),
        ("state_after=1;", "invariant 2"),
        ("request=1;", "assume 3"),
    ],
)
def test_monitor_is_independent_of_the_scoreboard(tmp_path, change, expected):
    import subprocess

    from plainstep.monitor import monitor

    model = compile_text("""
        spec Probe.
        input request is boolean.
        state latch is boolean initially false.
        output result is boolean.
        emit result as latch.
        update latch to latch.
        let observed be result.
        require "low" that not observed.
        invariant "clear" that not latch.
        assume "idle" that not request.
    """)
    # A handwritten environment drives observed outputs and state directly.
    # There is no emitted DUT, vector file, or interpreter failure flag.
    tb = """
        module manual;
          reg clk=0, rst=1, request=0, result=0, latch=0, state_after=0;
          ps_Probe_monitor check_pins(clk, rst, request, result, latch);
          initial begin
            FAULT
            #1; clk=1; #1; clk=0; #1; rst=0;
            #1; clk=1; #1; latch=state_after; #1; clk=0; #1;
            $finish;
          end
        endmodule
    """
    src = tmp_path / "probe.sv"
    src.write_text(monitor(model) + tb.replace("FAULT", change))
    subprocess.run(
        ["iverilog", "-g2012", "-s", "manual", "-o", "sim", src], cwd=tmp_path, check=True
    )
    run = subprocess.run(["vvp", "sim"], cwd=tmp_path, capture_output=True, text=True)
    assert run.returncode != 0 and expected in run.stdout + run.stderr


def test_monitor_counts_are_complete_per_instance():
    from plainstep.sim import observed_hits

    log = "PLAINSTEP HIT A 1 0\nPLAINSTEP HIT B 1 3\nPLAINSTEP HIT A 2 1\n"
    assert observed_hits(log, "A") == {1: 0, 2: 1}
    assert observed_hits(log, "B") == {1: 3}
    with pytest.raises(SpecError, match="duplicate"):
        observed_hits(log + log, "B")
