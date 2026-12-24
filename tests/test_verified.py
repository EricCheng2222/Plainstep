"""The verified build is a proof gate, including the precise released bytes."""

import json
import shutil
import sys
from hashlib import sha256
from pathlib import Path

import pytest

from plainstep import SpecError, load, verified
from plainstep.cli import main
from plainstep.codegen import Verilog
from plainstep.compare import Comparison, _Queries, _rtl_induction
from plainstep.rtl import lower

ARB = "examples/arbiter/src/arbiter.english"
rtl = pytest.mark.skipif(
    not (
        shutil.which("yosys")
        or shutil.which("yowasp-yosys")
        or shutil.which("yowasp-yosys", path=str(Path(sys.executable).parent))
    ),
    reason="requires Yosys or the rtl extra",
)


def build(out, spec=ARB, target="python", *args):
    return main(["compile", str(spec), "--target", target, "--verified", "-o", str(out), *args])


def test_manifest_and_proof_inputs(tmp_path):
    out = tmp_path / "results"
    assert build(out, ARB, "python", "--challenge") == 0
    manifest = out / "FairArbiter.proof.json"
    report = json.loads(manifest.read_text())
    assert report["source_sha256"] == sha256(Path(ARB).read_bytes()).hexdigest()
    assert report["model"]["challenge"] == "unique"
    assert report["model"]["induction_order"] == 1
    assert len(report["model"]["checks"]) == 5
    assert len(report["implementations"]) == 1
    assert report["implementations"][0]["file"] == "FairArbiter.py"
    assert report["sha256"] == {
        file.name: sha256(file.read_bytes()).hexdigest()
        for file in out.iterdir()
        if file != manifest
    }
    assert (out / "FairArbiter.expanded.english").read_text()
    assert (out / "FairArbiter.model.smt2").read_text()
    assert (out / "FairArbiter.policy.smt2").read_text()
    assert (out / "FairArbiter.python.smt2").read_text()
    assert "grant=writing" in (out / "FairArbiter.review.html").read_text()


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        ("spec No. output a is boolean. emit a as true.", "NO CHECKS"),
        ('spec Fail. output a is boolean. emit a as true. require "off" that not a.', "REFUTED"),
        (
            "spec Never. input x is boolean. output a is boolean. emit a as x. "
            'assume "low" that not x. require "high" when x then a.',
            "UNWITNESSED",
        ),
        (
            "spec Bad. input x is boolean. output a is boolean. emit a as x. "
            'assume "none" that x and not x. require "high" that a.',
            "INCONSISTENT",
        ),
    ],
)
def test_no_emission_on_incomplete_result(tmp_path, capsys, source, reason):
    spec = tmp_path / "test.pspec"
    spec.write_text(source)
    out = tmp_path / "release"
    assert build(out, spec) == 1
    assert reason in capsys.readouterr().out
    assert not out.exists()


def test_gate_on_challenge(tmp_path):
    out = tmp_path / "out"
    assert build(out, "examples/incomplete/src/incomplete.english", "python", "--challenge") == 1
    assert not out.exists()
    assert build(out, "examples/incomplete/src/incomplete.english") == 0
    assert main(["compile", ARB, "--challenge", "-o", str(out)]) == 2


@pytest.mark.parametrize("mode", ["missing", "timeout", "different", "changed"])
def test_keeps_good_build_and_unrelated_files(monkeypatch, tmp_path, mode):
    out = tmp_path / "good"
    assert build(out) == 0
    (out / "user.txt").write_text("preserve")
    before = {f.name: f.read_bytes() for f in out.iterdir()}

    def broken(model, path, **kwargs):
        if mode == "missing":
            raise SpecError("missing proof tool")
        if mode == "changed":
            path.write_text("changed")
            return Comparison("proved", "")
        return Comparison("unknown" if mode == "timeout" else "different", mode)

    monkeypatch.setattr(verified, "prove_python", broken)
    assert build(out) == (2 if mode in ("missing", "changed") else 1)
    assert before == {f.name: f.read_bytes() for f in out.iterdir()}


def test_rejects_overwriting_spec_and_symlink(tmp_path):
    source = tmp_path / "FairArbiter.expanded.english"
    source.write_bytes(Path(ARB).read_bytes())
    assert build(tmp_path, source) == 2
    assert source.read_bytes() == Path(ARB).read_bytes()
    target = tmp_path / "FairArbiter.py"
    target.symlink_to(source)
    assert build(tmp_path) == 2
    assert target.is_symlink()
    assert list(tmp_path.glob("*.smt2")) == []


@rtl
def test_verified_rtl_both_modules_and_direct_induction(tmp_path):
    assert build(tmp_path, ARB, "verilog") == 0
    data = json.loads((tmp_path / "FairArbiter.proof.json").read_text())
    assert [c["check"] for c in data["implementations"]] == ["Verilog step", "Verilog wrapper"]
    script = (tmp_path / "FairArbiter.rtl.smt2").read_text()
    assert "RTL induction violation — expected unsat" in script
    assert "RTL base violation — expected unsat" in script
    assert "X/Z reset mismatch — expected unsat" in script
    assert "X/Z outputs mismatch" in (tmp_path / "FairArbiter.step.smt2").read_text()


@rtl
def test_stateless_wrapper_is_not_silently_skipped(tmp_path, monkeypatch, capsys):
    spec = tmp_path / "direct.pspec"
    spec.write_text(
        "spec A. input x is boolean. output b is boolean. emit b as x. "
        'require "direct" that b is x.'
    )
    original = Verilog.source
    monkeypatch.setattr(
        Verilog, "source", lambda self: original(self).replace(".i_x(i_x)", ".i_x(~i_x)")
    )
    assert build(tmp_path, spec, "verilog") == 1
    log = capsys.readouterr().out
    assert "Verilog step PROVED" in log and "Verilog wrapper DIFFERENT" in log
    assert list(tmp_path.iterdir()) == [spec]


@rtl
def test_direct_induction_does_not_assume_correct_ir_outputs(tmp_path):
    model = load(ARB)
    file = tmp_path / "bad.v"
    file.write_text(
        Verilog(model).source().replace("assign o_grant = t_8;", "assign o_grant = 2'd0;")
    )
    netlist = lower(file, "ps_FairArbiter", formal=True, clocked=True)
    result = _rtl_induction(model, netlist.smt, "ps_FairArbiter", True, 1, _Queries(5000, None))
    assert result.status == "different" and "from reset" in result.detail
