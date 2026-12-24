"""Source agreement, restricted C++ parsing and the verified release gate."""

import json
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path

import pytest

from plainstep import SpecError, compile_text, load
from plainstep.cli import main
from plainstep.codegen import emit
from plainstep.prove_systemc import prove_systemc

COUNTER = "examples/compact/counter.pspec"
EXAMPLES = (
    sorted(Path("examples").glob("*.english"))
    + sorted(Path("examples/compact").glob("*.pspec"))
    + sorted(Path("examples/synthesis").glob("*.english"))
)


@pytest.mark.parametrize("path", EXAMPLES)
def test_generated_source_matches_ir(path, tmp_path):
    model = load(path)
    (header,) = emit(model, tmp_path, target="systemc")
    assert header.name == model.name + ".hpp"
    assert prove_systemc(model, header).status == "proved"


def test_cli_verified_build_and_replay(tmp_path):
    out = tmp_path / "release"
    args = ["compile", COUNTER, "-o", str(out), "--target", "systemc", "--verified"]
    assert main(args) == 0
    manifest = json.loads((out / "Counter.proof.json").read_text())
    hpp = out / "Counter.hpp"
    assert manifest["sha256"][hpp.name] == sha256(hpp.read_bytes()).hexdigest()
    assert [i["check"] for i in manifest["implementations"]] == ["SystemC source"]
    assert (out / "Counter.systemc.smt2").is_file()
    assert "SystemC source" in (out / "Counter.review.html").read_text()
    assert main(["prove", COUNTER, "--formal-systemc", str(hpp)]) == 0
    assert main(["prove-systemc", COUNTER, str(hpp), "--smt2", str(hpp)]) == 2
    smt = tmp_path / "rerun.smt2"
    check = ["prove-systemc", COUNTER, str(hpp), "--smt2", str(smt)]
    assert main(check) == 0
    if shutil.which("z3"):
        assert subprocess.check_output(["z3", smt], text=True).strip() == "unsat"
    hpp.write_text(hpp.read_text().replace("v_count < v_capacity", "v_count <= v_capacity"))
    assert main(check) == 1
    if shutil.which("z3"):
        assert subprocess.check_output(["z3", smt], text=True).strip() == "sat"


@pytest.mark.parametrize(
    ("old", "new", "where"),
    [
        (
            's_count.write(sc_dt::sc_biguint<4>("0x00"))',
            's_count.write(sc_dt::sc_biguint<4>("0x01"))',
            "reset.count",
        ),
        ("v_count + t_2", "v_count - t_2", "n_count"),
        ("o_available.write(v_available)", "o_available.write(v_arrive)", "o_available"),
        ("o_reading.write(v_reading)", "o_reading.write(v_capacity)", "o_reading"),
        ("v_count < v_capacity", "v_count >= v_capacity", "o_available"),
    ],
)
def test_source_mismatch_has_witness(tmp_path, old, new, where):
    model = load(COUNTER)
    (hpp,) = emit(model, tmp_path, target="systemc")
    assert old in hpp.read_text()
    hpp.write_text(hpp.read_text().replace(old, new))
    result = prove_systemc(model, hpp)
    assert result.status == "different" and where in result.detail and "inputs" in result.detail


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("clk.pos()", "clk.neg()"),
        ("dont_initialize();", ""),
        ("sensitive << i_arrive;", ""),
        ("sensitive << s_count;", "sensitive << rst;"),
        ("rst.read()", "!rst.read()"),
        ("n_count.read()", "s_count.read()"),
        ("sc_in<bool> i_arrive", "sc_out<bool> i_arrive"),
        ("n_count.write(t_9);", ""),
        ("o_reading.write(v_reading);", "o_reading.write(v_reading); o_reading.write(v_count);"),
        ("o_available.write(v_available)", "o_available.write(v_count)"),
        ("v_count + t_2", "v_count / t_2"),
        ("v_count + t_2", "other(v_count)"),
        ("v_count + t_2", "v_count + t_555"),
        ('"0x0a"', '"0x010"'),
        ("#pragma once", "#pragma once\n#define bool int"),
        ("void evaluate() {", "void evaluate() {\nstatic int hidden;"),
        ("};\n", "};\nvoid extra() {}\n"),
    ],
)
def test_reject_unmodeled_source(tmp_path, old, new):
    model = load(COUNTER)
    (hpp,) = emit(model, tmp_path, target="systemc")
    assert old in hpp.read_text()
    hpp.write_text(hpp.read_text().replace(old, new))
    with pytest.raises(SpecError):
        prove_systemc(model, hpp)


def test_infeasible_input_is_not_a_proof(tmp_path):
    model = compile_text('spec F. output y is boolean. emit y as true. assume "none" that false.')
    (hpp,) = emit(model, tmp_path, target="systemc")
    assert prove_systemc(model, hpp).status == "inconsistent"


def test_verified_systemc_refuses_wrong_header(tmp_path, monkeypatch):
    from plainstep import codegen

    real = codegen.systemc_source
    monkeypatch.setattr(
        codegen, "systemc_source", lambda m: real(m).replace("v_count + t_2", "v_count - t_2")
    )
    args = ["compile", COUNTER, "--verified", "--target", "systemc", "-o", str(tmp_path)]
    assert main(args) == 1
    assert not list(tmp_path.iterdir())
