"""Independent behavioral checks for policies derived from open requirements."""

import re
import shutil
import subprocess
from dataclasses import replace
from hashlib import sha256
from itertools import product
from pathlib import Path

import pytest
import z3

from plainstep import SpecError, compile_document, compile_text, load, synthesis
from plainstep.behavior import expand
from plainstep.cli import main
from plainstep.codegen import Verilog, emit
from plainstep.proof import prove
from plainstep.prove_python import prove_python
from plainstep.runtime import Machine
from plainstep.symbolic import all_of, any_of, unroll

BOTH = (False, True)


def source(name):
    return Path(f"examples/{name}/src/{name}.english").read_text()


def test_exported_boolean_identities_are_valid_smtlib(tmp_path):
    # The Z3 parser tolerates bare 'and' and 'or' symbols. Other solvers
    # require Boolean constants when a conjunction or disjunction is empty.
    assert z3.is_true(all_of()) and z3.is_false(any_of())
    x = z3.Bool("x")
    assert all_of(x).eq(x) and any_of(x).eq(x)
    doc = compile_document(source("issue"), include_certificate=True)
    py = emit(doc.model, tmp_path, target="python")[0]
    script = tmp_path / "python.smt2"
    assert prove_python(doc.model, py, export=script).status == "proved"
    for smt2 in (doc.certificate, script.read_text()):
        formulas = re.sub(r";[^\n]*", "", smt2)
        assert not re.search(r"(?<!\()\b(?:and|or)\b", formulas)


def test_synthesis_is_deterministic_and_expands_to_standalone_english(synthesis_spec):
    path = synthesis_spec
    doc = compile_document(path.read_text())
    assert doc.synthesis.startswith("SYNTHESIZED")
    assert (
        doc.expanded
        == (path.parent.parent / "output" / f"{path.stem}.expanded.english").read_text()
    )
    assert doc.expanded == expand(path.read_text()) == expand(doc.expanded)
    assert "_choice_" not in str(doc.model.to_dict())
    rebuilt = compile_document(doc.expanded)
    assert rebuilt.synthesis is None
    assert Verilog(rebuilt.model).source() == Verilog(doc.model).source()
    assert [c.label for c in rebuilt.model.claims] == [c.label for c in doc.model.claims]
    result = prove(doc.model)
    assert result.status == "proved" and not result.missing(doc.model)


def test_replay_synthesis_certificate(synthesis_spec, tmp_path, capsys):
    path = synthesis_spec
    out = tmp_path / "proof" / "policy.smt2"
    assert main(["synthesize", str(path), "--smt2", str(out)]) == 0
    assert capsys.readouterr().out.endswith(expand(path.read_text()))
    script = out.read_text()
    expected = re.findall("expected (unsat|sat)", script)
    assert "Unsafe, mismatched or suboptimal" in script
    assert expected[-2:] == ["sat", "unsat"]
    if path.stem == "reserve":
        assert "Escape from losing state" in script
    if shutil.which("z3"):
        assert subprocess.check_output(["z3", out], text=True).splitlines() == expected


def test_issue_matches_independent_maximum_over_whole_domain():
    spec = source("issue")
    machine = Machine(compile_text(spec))
    for ready, space, redirect in product(range(4), range(4), BOTH):
        frame = machine.step(
            dict(ready_count=ready, space_available=space, redirect_is_active=redirect)
        )
        assert frame.outputs["issue_count"] == (0 if redirect else min(2, ready, space))
    # The cover is a request for evidence, never an implicit constraint or preference.
    slower = compile_text(spec.replace("Maximize", "Minimize"))
    result = prove(slower)
    assert result.status == "proved"
    assert result.missing(slower) == ["Show an example where the issue count is two."]


def test_shipping_matches_independent_oracle_for_every_32_bit_weight():
    doc = compile_document(source("shipping"))
    assert "6 distinguishable input cases" in doc.synthesis
    frame = unroll(doc.model, 0)
    grams = frame.inputs["weight_in_grams"]
    fast = frame.inputs["express_delivery_is_requested"]
    assert doc.model.outputs[0].type.members == ("pickup", "ground", "express")
    expected = z3.If(z3.And(fast, z3.ULE(grams, 2000)), 2, z3.If(z3.ULE(grams, 30000), 1, 0))
    solver = z3.Solver()
    solver.add(*frame.constraints, z3.BV2Int(frame.outputs["service"]) != expected)
    assert solver.check() == z3.unsat


def test_arbitration_synthesizes_only_one_wait_bit_and_respects_cancellation():
    model = load(Path("examples/arbiter/src/arbiter.english"))
    assert [s.type.width for s in model.states] == [1]
    assert Verilog(model).source() == Path("examples/arbiter/output/FairArbiter.v").read_text()
    for sequence in product(list(product(BOTH, repeat=2)), repeat=4):
        machine = Machine(model)
        owed = None
        for reader, writer in sequence:
            frame = machine.step(dict(reader_is_waiting=reader, writer_is_waiting=writer))
            grant = frame.outputs["grant"]
            assert not frame.failures
            if reader and writer:
                assert grant == (owed or "reading")
                owed = "writing" if grant == "reading" else "reading"
            else:
                assert grant == ("reading" if reader else "writing" if writer else "idle")
                owed = None


def test_priority_changes_policy_without_weakening_guarantees():
    spec = source("arbiter").replace(
        "Prefer that the grant is reading", "Prefer that the grant is writing"
    )
    machine = Machine(compile_text(spec))
    grants = [
        machine.step(dict(reader_is_waiting=True, writer_is_waiting=True)).outputs["grant"]
        for _ in range(8)
    ]
    assert grants == ["writing", "reading"] * 4
    assert prove(machine.model).status == "proved"


def test_reserve_rejects_locally_legal_action_until_assumption_changes():
    spec = source("reserve")
    job = dict(priority_task_is_requested=False, background_task_is_available=True)
    doc = compile_document(spec)
    assert "excluded 1 losing state" in doc.synthesis
    machine = Machine(doc.model)
    assert [machine.step(job).next["capacity"] for _ in range(4)] == [1, 2, 1, 2]
    restricted = Machine(compile_text(spec + "Assume that a priority task is not requested."))
    assert [restricted.step(job).next["capacity"] for _ in range(3)] == [1, 0, 2]
    with pytest.raises(SpecError, match="input violates assumption"):
        restricted.step(job | {"priority_task_is_requested": True})


def test_loss_can_be_forced_several_steps_after_reset():
    forced = (
        source("reserve")
        + "Whenever a background task is available, a background task must be admitted."
    )
    with pytest.raises(SpecError, match="UNREALIZABLE") as err:
        compile_text(forced)
    assert "losing state {'capacity': 1}" in str(err.value)
    assert "losing state {'capacity': 0}" in str(err.value)


def test_managed_display_and_ordinary_report_observe_distinct_instants():
    machine = Machine(load(Path("examples/display/src/display.english")))
    events = [(True, True), (True, False), (True, False), (True, True), (False, True)]
    trace = [
        machine.step(dict(room_is_occupied=present, key_is_pressed=key)) for present, key in events
    ]
    assert [f.next["display"] for f in trace] == ["bright", "dim", "dark", "bright", "dark"]
    assert [f.outputs["content_is_visible"] for f in trace] == [False, True, True, False, True]


def test_no_artifact_on_impossible_grants(tmp_path, capsys):
    path = Path("examples/arbiter/src/rejected/immediate.english")
    assert main(["compile", str(path), "-o", str(tmp_path)]) == 2
    message = capsys.readouterr().err
    assert "UNREALIZABLE" in message
    assert "reader_is_waiting': True" in message and "writer_is_waiting': True" in message
    assert all("grant=" + x in message for x in ("idle", "reading", "writing"))
    assert "fails line 8" in message and "fails line 9" in message
    assert not list(tmp_path.iterdir())


def test_report_preserves_source_expansion_and_policy(tmp_path, capsys):
    path = Path("examples/issue/src/issue.english")
    report = tmp_path / "review.html"
    assert main(["prove", str(path), "--strict", "--report", str(report)]) == 0
    text = report.read_text()
    assert "Which decisions did the compiler make?" in text
    assert "Author · Require · line 9" in text
    assert "Maximize the issue count." in text
    assert "Otherwise, report 0." in text
    assert sha256(expand(path.read_text()).encode()).hexdigest() in text
    assert "@@" not in text
    copy = tmp_path / "input.english"
    copy.write_text(path.read_text())
    assert main(["synthesize", str(copy), "--smt2", str(copy)]) == 2
    assert copy.read_text() == path.read_text()
    assert main(["synthesize", "examples/counter/src/counter.english"]) == 2


def test_certificate_detects_lowering_error_that_safety_alone_would_miss(monkeypatch):
    original = synthesis.lower

    def corrupt(*args):
        rows, stored = original(*args)
        return [(at, text.replace("report 2", "report 1")) for at, text in rows], stored

    spec = source("issue")
    assert prove(compile_text(expand(spec).replace("report 2", "report 1"))).status == "proved"
    monkeypatch.setattr(synthesis, "lower", corrupt)
    with pytest.raises(SpecError, match="selected issue_count=1, expected issue_count=2"):
        compile_text(spec)


def test_certificate_detects_search_optimizing_in_wrong_direction(monkeypatch):
    solve = synthesis.solve

    def backwards(contract, observations):
        wrong = [replace(p, maximize=False) for p in contract.preferences]
        return solve(replace(contract, preferences=wrong), observations)

    monkeypatch.setattr(synthesis, "solve", backwards)
    with pytest.raises(SpecError, match="a better alternative is issue_count="):
        compile_text(source("issue"))


def test_certificate_rejects_false_unrealizability(monkeypatch):
    solve = synthesis.solve

    def wrong(contract, observations):
        result = solve(contract, observations)
        return replace(result, states=[], losses={(): observations[0]})

    monkeypatch.setattr(synthesis, "solve", wrong)
    with pytest.raises(SpecError, match="invalid losing certificate, a safe alternative exists"):
        compile_text(source("issue"))


def test_no_ties_gate_prevents_an_unreviewed_default(tmp_path, capsys):
    path = tmp_path / "tie.english"
    spec = source("arbiter")
    path.write_text(spec.replace("Prefer that the grant is reading.", ""))
    assert compile_document(path.read_text()).ties == 1
    assert main(["synthesize", str(path), "--no-ties"]) == 1
    assert "Equally preferred alternative" in capsys.readouterr().out
    build = tmp_path / "build"
    command = ["compile", str(path), "--no-ties", "-o", str(build)]
    assert main(command) == 1
    assert "Remaining ties in 1 case." in capsys.readouterr().err
    assert not build.exists()
    path.write_text(spec)
    assert main(command) == 0
    assert (build / "FairArbiter.v").is_file()


def test_certificate_detects_hidden_ties(monkeypatch):
    solve = synthesis.solve

    def hide_ties(contract, observations):
        policy = solve(contract, observations)
        for row in policy.selections:
            row.tied_with = None
        return policy

    monkeypatch.setattr(synthesis, "solve", hide_ties)
    with pytest.raises(SpecError, match="equally preferred alternative went unreported"):
        compile_text(source("arbiter").replace("Prefer that the grant is reading.", ""))
