"""Connected APB transactions, formal link check and published examples."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from examples.apb.src.check_link import check_link
from examples.apb.src.transactions import write_vectors
from plainstep import SpecError, compile_text, load
from plainstep.cli import main
from plainstep.codegen import emit
from plainstep.runtime import replay

MASTER = Path("examples/apb/src/APB_master.english")
SLAVE = Path("examples/apb/src/APB_slave.english")
SYSTEM = Path("examples/apb/src/APB_system.english")


@pytest.mark.parametrize("spec", [MASTER, SLAVE, SYSTEM])
def test_proof_and_published_examples(spec, tmp_path):
    model = load(spec)
    assert main(["prove", str(spec), "--strict", "--challenge"]) == 0
    for target in ("verilog", "systemc"):
        (generated,) = emit(model, tmp_path, target=target)
        assert (
            generated.read_bytes() == (spec.parent.parent / "output" / generated.name).read_bytes()
        )
    assert write_vectors(tmp_path) == 29
    published = spec.with_suffix(".jsonl")
    assert (tmp_path / published.name).read_bytes() == published.read_bytes()
    frames = list(replay(model, published.read_text().splitlines()))
    assert len(frames) == 29
    assert not any(frame.failures for frame in frames)
    assert {hit for f in frames for hit in f.hits} == {goal.label for goal in model.goals}
    if spec in (MASTER, SYSTEM):
        replies = [f.outputs for f in frames if f.outputs["response_is_valid"]]
        assert len(replies) == 10
        assert [i for i, r in enumerate(replies) if r["response_is_an_error"]] == [4, 5]
        assert [r["read_result"] for r in replies] == [
            0,
            0x12345678,
            0,
            0xDEADBEEF,
            0,
            0,
            0x12345678,
            0xDEADBEEF,
            0,
            0xFFFFFFFF,
        ]
        if spec == MASTER:
            assert sum(f.outputs["penable"] and not f.inputs["pready"] for f in frames) == 7
        else:
            assert frames[4].outputs["control_register"] == 0
            assert frames[5].outputs["control_register"] == 0x12345678
            assert frames[-1].outputs["scratch_register"] == 0xDEADBEEF
    else:
        assert [i for i, f in enumerate(frames) if f.state != f.next] == [4, 8, 25]
        assert frames[-1].next == {"control_register": 0xFFFFFFFF, "scratch_register": 0xDEADBEEF}


def test_symbolic_apb_connection(tmp_path):
    proof = tmp_path / "link.smt2"
    assert check_link(load(MASTER), load(SLAVE), proof) == 18
    assert check_link(load(MASTER), load(SLAVE), proof, system=load(SYSTEM)) == 38
    if shutil.which("z3"):
        assert subprocess.check_output(["z3", proof], text=True).strip() == "unsat"


@pytest.mark.parametrize(
    ("spec", "old", "new", "error"),
    [
        (MASTER, "PADDR equals the address.", "PADDR equals the requested address.", "address"),
        (MASTER, "PSEL exactly when", "PSEL exactly when PREADY and", "feedback"),
        (MASTER, "Initially, the address is zero.", "Initially, the address is four.", "reset"),
        (
            SLAVE,
            "an access is active and the peripheral is ready.",
            "an access is active.",
            "peripheral completion",
        ),
        (
            SLAVE,
            "the control register becomes PWDATA.",
            "the control register becomes PADDR.",
            "control_register",
        ),
    ],
)
def test_symbolic_apb_connection_rejects_fault(spec, old, new, error):
    assert old in spec.read_text()
    altered = compile_text(spec.read_text().replace(old, new, 1))
    with pytest.raises(SpecError, match=error):
        check_link(
            altered if spec == MASTER else load(MASTER), altered if spec == SLAVE else load(SLAVE)
        )


def test_real_connected_pair(tmp_path, simulator):
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "examples.apb.src.run",
            "-o",
            str(tmp_path),
            "--run",
            simulator,
            "--waves",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=150,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "APB PASS 29 cycles, 10 transfers, 7 waits, 2 errors" in run.stdout
    assert "$enddefinitions" in (tmp_path / f"apb_pair.{simulator}.vcd").read_text()


def test_published_slave_testbenches_are_generated():
    from plainstep.dv import generate

    files, report = generate(load(SLAVE), traces=[SLAVE.with_suffix(".jsonl")])
    assert report["cycles"] == 29
    for name in ("ApbSlave.mem", "ApbSlave_tb.sv", "ApbSlave_tb.cpp", "ApbSlave_monitor.sv"):
        assert (Path("examples/apb/output/dv") / name).read_bytes() == files[name]


def test_seeded_apb_traffic_and_reference_model(tmp_path):
    import json

    from examples.apb.src.transactions import plan

    commands, gaps = plan(1000, 42)
    assert (commands, gaps) == plan(1000, 42)
    assert commands != plan(1000, 43)[0]
    assert set(gaps.values()) == set(range(4))
    assert {cmd[3] for cmd in commands} == set(range(8))
    with pytest.raises(ValueError, match="nonnegative"):
        plan(-1)
    cycles = write_vectors(tmp_path, extra=1000, seed=42)
    scenario = json.loads((tmp_path / "apb.plan.json").read_text())
    assert cycles == scenario["cycles"] == 6534
    assert len(scenario["transfers"]) == 1010
    assert (tmp_path / "apb.vec").read_text().splitlines()[0] == "6534 1010 3502 327"
    for spec in (MASTER, SLAVE, SYSTEM):
        published = spec.with_suffix(".jsonl")
        trace = (tmp_path / published.name).read_text()
        assert trace.startswith(published.read_text())
        frames = list(replay(load(spec), trace.splitlines()))
        assert len(frames) == cycles and not any(f.failures for f in frames)
        if spec in (MASTER, SYSTEM):
            replies = [f for f in frames if f.outputs["response_is_valid"]]
            assert len(replies) == 1010
            assert sum(f.outputs["response_is_an_error"] for f in replies) == 327
            for old, new in zip(frames[:-1], frames[1:], strict=True):
                if old.inputs["request_is_valid"] and not old.outputs["master_is_ready"]:
                    for field in (
                        "request_is_valid",
                        "request_is_a_write",
                        "requested_address",
                        "requested_data",
                    ):
                        assert new.inputs[field] == old.inputs[field]


@pytest.mark.parametrize("simulator", ["icarus"], indirect=True)
def test_connected_bench_checks_traffic_counts(tmp_path, simulator):
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "examples.apb.src.run",
            "-o",
            str(tmp_path),
            "--run",
            simulator,
            "--extra-transfers",
            "50",
            "--seed",
            "42",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "60 transfers" in run.stdout
    vectors = tmp_path / "apb.vec"
    vectors.write_text("\n".join(vectors.read_text().splitlines()[:-1]) + "\n")
    failed = subprocess.run(["vvp", "pair-rtl"], cwd=tmp_path, capture_output=True, text=True)
    assert failed.returncode and "Incomplete APB exercise" in failed.stdout + failed.stderr
