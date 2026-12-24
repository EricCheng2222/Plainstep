from pathlib import Path

import pytest

from plainstep import SpecError, compile_text, load
from plainstep.challenge import challenge
from plainstep.cli import main


def test_safety_can_hold_despite_missing_requirement(tmp_path):
    path = "examples/incomplete/src/incomplete.english"
    report = tmp_path / "lamp.html"
    assert main(["prove", path, "--strict"]) == 0
    assert main(["prove", path, "--strict", "--challenge", "--report", str(report)]) == 1
    assert "GAP" in report.read_text()
    model = load(path)
    gap = challenge(model)
    assert gap.status == "gap"
    assert gap.outputs == {"lamp_is_on": True}
    assert gap.trace[0].inputs == {"button_is_pressed": False}
    assert gap.trace[0].outputs == {"lamp_is_on": False}
    fixed = Path(path).read_text() + "Whenever the button is released, the lamp must be off."
    assert challenge(compile_text(fixed)).status == "unique"


def test_uniqueness_for_the_reference_examples():
    assert main(["challenge", "examples/counter/src/counter.english"]) == 0
    assert main(["prove", "examples/buffer/src/buffer.english", "--challenge", "--strict"]) == 0


def test_reachable_later_gap_and_unreachable_candidate():
    source = """
    spec Local.
    state n is unsigned 1 initially 0.
    update n to 1.
    require "start" when n is 0 then next n is 1.
    """
    gap = challenge(compile_text(source))
    assert gap.status == "gap"
    assert len(gap.trace) == 2
    assert gap.following == {"n": 0}
    unreachable = source.replace("to 1", "to 0").replace("next n is 1", "next n is 0")
    assert challenge(compile_text(unreachable)).status == "unknown"


def test_derived_guards_are_recomputed_for_alternatives():
    model = compile_text("""
    spec Guard.
    output shown is boolean.
    emit shown as true.
    let enabled be shown.
    require "weak" when enabled then shown.
    """)
    assert challenge(model).outputs == {"shown": False}


def test_unsupported_scope_and_refuted_spec():
    assert challenge(load("examples/overflow/src/overflow.english")).status == "unknown"
    spec = compile_text("""
    spec Alias.
    output lamp is boolean.
    emit lamp as true.
    let ok be lamp.
    invariant "lit" that ok.
    """)
    with pytest.raises(SpecError, match="independent of outputs"):
        challenge(spec)


def test_decision_scope_ignores_generated_monitor_state(tmp_path, capsys):
    source = Path("examples/arbiter/src/arbiter.english")
    cmd = ["challenge", str(source)]
    assert main(cmd) == 0
    out = capsys.readouterr().out
    assert "UNIQUE" in out and "grant=reading" in out and "grant=writing" in out
    assert "wait_for_the_writer" not in out
    assert main([*cmd, "--requirements-only"]) == 1
    assert "GAP" in capsys.readouterr().out
    unranked = tmp_path / "unranked.english"
    unranked.write_text(source.read_text().replace("Prefer that the grant is reading.", ""))
    report = tmp_path / "report.html"
    assert main(["prove", str(unranked), "--challenge", "--report", str(report)]) == 1
    assert "Equally preferred" in report.read_text()


def test_deadline_gap_reaches_a_winning_successor():
    gap = challenge(load("examples/crossing/src/crossing.english"))
    assert gap.status == "gap" and gap.continuing
    assert gap.following["phase"] != gap.trace[-1].next["phase"]


def test_locally_possible_but_losing_move_does_not_count():
    source = """
    spec Locked.
    state ready is boolean initially true.
    update ready to true.
    require "responsive" when true then ready within 1 step.
    require "cannot recover" when not ready then not next ready.
    """
    assert challenge(compile_text(source)).status == "unique"
    gap = challenge(compile_text(source.split('require "cannot recover"')[0]))
    assert gap.status == "gap" and gap.following == {"ready": False}


def test_temporal_challenge_respects_game_budget():
    source = """
    spec Large.
    input turn is boolean.
    output count is unsigned 10.
    emit count as 0.
    require "zero" when turn then count is 0 within 1 step.
    """
    result = challenge(compile_text(source))
    assert result.status == "unknown" and "joint actions" in result.message
