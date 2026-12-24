import json
from pathlib import Path

import pytest

from plainstep import SpecError, compile_text, load
from plainstep.cli import main
from plainstep.codegen import emit
from plainstep.compare import compare_python
from plainstep.proof import prove
from plainstep.reading import Reading
from plainstep.runtime import Machine, replay

HEADER = "This specification describes a small controller.\n"


@pytest.mark.parametrize("name", ["buffer", "counter", "publication", "crossing"])
def test_proved_english_models(name, tmp_path):
    model = load(f"examples/{name}/src/{name}.english")
    result = prove(model, depth=12)
    assert result.status == "proved"
    assert not result.missing(model)
    py, v, ir = emit(model, tmp_path)
    assert json.loads(ir.read_text())["phrases"] == model.phrases
    assert model.name in v.read_text()
    assert compare_python(model, py).status == "exhaustive"


def test_english_model_matches_manual_trace():
    m = load("examples/buffer/src/buffer.english")
    with open("examples/buffer/src/buffer.jsonl") as stream:
        frames = list(replay(m, stream))
    assert [f.next["stored_word"] for f in frames] == [42, 42, 91, 91]
    assert not any(f.failures for f in frames)
    assert any(label.startswith("Show an example where") for label in frames[2].hits)


def test_english_refutation_and_fix():
    text = Path("examples/overflow/src/overflow.english").read_text()
    result = prove(compile_text(text))
    assert result.status == "refuted"
    assert result.counterexample[-1].step == 3
    assert result.counterexample[-1].next == {"count": 0}
    corrected = text.replace(
        "When a pulse arrives,", "When a pulse arrives and the count is less than three,"
    )
    assert prove(compile_text(corrected)).status == "proved"


def test_observation_is_distinct_from_update():
    body = """
    The system observes whether a ticket is presented.
    The system remembers whether the gate is open or closed.
    Initially, the gate is closed.
    When a ticket is presented, the gate becomes open.
    Otherwise, the gate stays the same.
    Whenever a ticket is presented, the gate must become open.
    """
    assert prove(compile_text(HEADER + body)).status == "proved"
    premature = compile_text(HEADER + body.replace("must become", "must be"))
    assert prove(premature).status == "refuted"


def test_english_chained_rule_semantics():
    m = load("examples/publication/src/publication.english")
    sm = Machine(m)

    def advance(submit=False, revise=False, approve=False):
        frame = sm.step(
            {
                "author_submits_a_draft": submit,
                "editor_is_requesting_changes": revise,
                "editor_is_granting_approval": approve,
            }
        )
        assert not frame.failures
        return frame

    assert advance(submit=True, approve=True).next["status"] == "under_review"
    assert advance(revise=True).next["status"] == "draft"
    assert advance(submit=True).outputs["author_is_allowed_to_edit"]
    assert advance(approve=True).next["status"] == "published"
    assert advance(revise=True).outputs["article_is_public"]


def test_readback_and_cli(tmp_path, capsys):
    name = "examples/crossing/src/crossing.english"
    assert main(["explain", name]) == 0
    text = capsys.readouterr().out
    assert "from t through t + 1, inclusive" in text
    assert "not “the walk light is on”" in text
    path = tmp_path / "report.html"
    assert main(["prove", name, "--report", str(path), "--strict"]) == 0
    html = path.read_text()
    assert "from t through t + 1, inclusive" in html
    assert "How the compiler interpreted the rules" in html
    assert "the button is pressed" in html and "button_is_pressed" in html


def test_multiline_case_and_word_numbers():
    m = compile_text(
        "# comment\n"
        + HEADER.upper()
        + """
    The system remembers the sequence number
    as a seven-bit unsigned number. Initially, the sequence number is ninety-nine.
    At every step, the sequence number decreases by one.
    At all times, the sequence number must not exceed 127.
    The sequence number must decrease by one.
    """
    )
    assert m.initial() == {"sequence_number": 99}
    assert Machine(m).step({}).next["sequence_number"] == 98
    assert prove(m).status == "proved"
    assert "minus 1" in Reading(m).text()


def test_grouping_and_aliases():
    m = compile_text(
        HEADER
        + """
    The system observes whether a lamp is on or off.
    The system observes whether a switch is up or down.
    The system reports whether power is available.
    Power is available exactly when (a lamp is on or a switch is down) and a lamp is not off.
    It must be true that power is available.
    """
    )
    assert prove(m).status == "refuted"
    assert (
        Machine(m).step({"lamp_is_on": True, "switch_is_up": False}).outputs["power_is_available"]
    )


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("This part is just guesswork.", "unrecognized sentence"),
        ("The system observes whether the door is open", "period"),
        ("The system remembers whether the door is open.", "Initially"),
        ("The system remembers whether a visitor arrives.", "subject is property"),
        ("The system observes whether the door is open or open.", "opposite"),
        ("The system remembers the mode, which can be fast, slow.", "alternatives"),
        (
            "The system remembers the mode, which can be fast or slow. Initially, the mode is yellow.",
            "unknown phrase",
        ),
        ("The system observes the word as a zero-bit unsigned number.", "width"),
        (
            "The system observes the word as an eight-bit unsigned number. Data is valid exactly when the word.",
            "expected boolean",
        ),
        (
            "The system reports whether the door is open. The door is closed exactly when the door is open.",
            "missing",
        ),
        (
            "The system reports whether a lamp is on or off. A lamp is off exactly when a lamp is on.",
            "positive form",
        ),
        (
            "The system observes whether a lamp is on. It must be true that a lamp is on and a lamp is on or a lamp is on.",
            "group mixed",
        ),
        (
            "The system observes whether the bus is active. Whenever the bus is active, the bus must be idle within zero steps.",
            "deadline",
        ),
        (
            "The system observes whether the bus is active. Whenever the bus is active, the bus is busy.",
            "must",
        ),
        (
            "The system observes whether the bus is active. When the bus is active, the bus becomes busy.",
            "no remembered",
        ),
        (
            "The system remembers whether the door is open. Initially, the door is open. When the door is open, the door becomes wet.",
            "not a property",
        ),
        (
            "The system remembers whether the door is open. Initially, the door is open. When the door is open, the door stays the same.",
            "Otherwise",
        ),
        (
            "The system remembers the phase, which can be idle or busy. Initially, the phase is idle. The system observes whether the phase is busy.",
            "already names",
        ),
        (
            "The system observes whether a lamp is active. It must be true that a lamb is active.",
            "unknown phrase",
        ),
        (
            "The system observes the word as an eight-bit unsigned number. The system observes a word as an eight-bit unsigned number.",
            "duplicate",
        ),
        (
            "The system remembers whether the door is open. Initially, the door is open. The system remembers whether the lock is set. Initially, the lock is set. When the door is open, the door stays the same. Otherwise, the lock stays the same.",
            "same subject",
        ),
    ],
)
def test_no_silent_guessing(body, message):
    with pytest.raises(SpecError) as info:
        compile_text(HEADER + body)
    assert message in str(info.value)
    assert info.value.at.line == 2
