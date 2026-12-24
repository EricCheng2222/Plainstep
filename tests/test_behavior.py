"""Test the high-level grammar with different hardware policies and data types."""

from pathlib import Path

import pytest

from plainstep import SpecError, compile_text, load
from plainstep.behavior import expand
from plainstep.challenge import challenge
from plainstep.cli import main
from plainstep.codegen import Verilog
from plainstep.proof import prove
from plainstep.runtime import Machine

CPU = Path("examples/pipeline/src/accumulator.english")
FETCH = Path("examples/dual_fetch/src/dual_fetch.english")
BUFFER = Path("examples/buffer/src/buffer.english")

COMMANDS = """This specification describes a command processor.
Use "patterns/staged_execution.english" for this behavior.
Process each four-bit command through read, check, schedule, and apply.
Use six-bit word addresses starting at 63.
A stall pauses the whole pipeline.
The balance starts at seven and holds four bits.
Report the balance as the total.
If the command is zero, set the balance to three.
If the command is one, subtract one from the balance.
If the command is greater than one, add the command to the balance.
"""


@pytest.mark.parametrize("path", [CPU, FETCH, BUFFER])
def test_expanded_english_recompiles_to_identical_logic(path, capsys):
    assert main(["expand", str(path)]) == 0
    text = capsys.readouterr().out
    if path in (CPU, FETCH):
        expected = path.parent.parent / "output" / f"{path.stem}.expanded.english"
        assert text == expected.read_text()
    before, after = load(path), compile_text(text)
    assert Verilog(before).source() == Verilog(after).source()
    assert [c.label for c in before.claims] == [c.label for c in after.claims]
    assert expand(text) == text


def test_four_stages_include_bubbles_stalls_and_a_real_zero_command():
    model = compile_text(COMMANDS, base_dir=CPU.parent)
    assert challenge(model).status == "unique"
    machine = Machine(model)

    def step(word, stalled=False):
        frame = machine.step({"incoming_command": word, "pipeline_is_stalled": stalled})
        assert not frame.failures
        return (frame.outputs["read_address"], frame.next["balance"])

    assert step(0) == (63, 7)
    assert step(1) == (0, 7)
    assert step(15) == (1, 7)
    assert step(13, stalled=True) == (2, 7)
    assert step(0) == (2, 3)
    assert step(0) == (3, 2)
    assert step(0) == (4, 1)  # Four-bit wraparound.


def test_simultaneous_updates_read_old_values():
    model = compile_text(
        """This specification describes a swap.
    Use "patterns/staged_execution.english" for this behavior.
    Process each one-bit command through read and execute.
    Use one-bit word addresses starting at one.
    A stall pauses the whole pipeline.
    The left side starts at one and holds two bits.
    The right side starts at two and holds two bits.
    If the command is one, set the left side to the right side.
    If the command is one, set the right side to the left side.
    """,
        base_dir=CPU.parent,
    )
    machine = Machine(model)
    inputs = {"pipeline_is_stalled": False, "incoming_command": 1}
    machine.step(inputs)
    result = machine.step(inputs)
    assert (result.next["left_side"], result.next["right_side"]) == (2, 1)
    assert prove(model).status == "proved"


def test_conflicting_effects_fail_instead_of_hiding_a_write():
    source = COMMANDS + "If the command is zero, add three to the balance."
    result = prove(compile_text(source, base_dir=CPU.parent))
    assert result.status == "refuted"
    assert "the first effect must not be enabled" in result.counterexample[-1].failures[0]


def stream(reads, size, lanes):
    return f"""This specification describes a sample reader.
    Use "patterns/ordered_stream.english" for this behavior.
    Fetch as many consecutive samples as fit, up to {reads} per cycle.
    Stop at the first unavailable sample.
    Each sample is eight bits wide.
    Use four-bit word addresses starting at 15.
    Buffer up to {size} sample{"s" if size > 1 else ""} for playback.
    Playback takes the oldest samples first, up to {lanes} per cycle.
    On a redirect, discard pending samples and resume at the target address next cycle.
    """


@pytest.mark.parametrize(
    "reads,size,lanes", [(1, 1, 1), (1, 2, 2), (2, 3, 1), (3, 4, 2), (4, 8, 4)]
)
def test_asymmetric_streams_have_complete_reachable_claims(reads, size, lanes):
    model = compile_text(stream(reads, size, lanes), base_dir=FETCH.parent)
    assert model.initial()["playback_pointer"] == 15
    result = prove(model)
    assert result.status == "proved" and not result.missing(model)
    assert challenge(model, proof=result).status == "unique"


def test_three_ports_stop_at_first_gap_and_reuse_slots_freed_on_the_edge():
    machine = Machine(compile_text(stream(3, 3, 2), base_dir=FETCH.parent))

    def step(second_ready, capacity):
        frame = machine.step(
            {
                "redirect_is_active": False,
                "target_address": 0,
                "playback_capacity": capacity,
                "first_port_is_ready": True,
                "second_port_is_ready": second_ready,
                "third_port_is_ready": True,
                "first_word": 10,
                "second_word": 20,
                "third_word": 30,
            }
        )
        assert not frame.failures
        return frame

    first = step(False, "blocked")
    assert first.outputs["third_read_is_accepted"] is False
    assert first.next["depth"] == 1 and first.next["fetch_pointer"] == 0
    second = step(True, "single")
    assert second.outputs["first_sample"] == 10
    assert second.outputs["third_read_is_accepted"] is True
    assert second.next["depth"] == 3 and second.next["fetch_pointer"] == 3
    third = step(True, "double")
    assert (third.outputs["first_sample"], third.outputs["second_sample"]) == (10, 20)
    assert third.next["front_word"] == 30
    assert third.outputs["third_read_is_accepted"] is False


def test_an_author_can_add_an_independent_claim_and_get_a_failure():
    model = compile_text(
        FETCH.read_text() + "Whenever the first port is ready, the first read must be accepted.",
        base_dir=FETCH.parent,
    )
    result = prove(model)
    assert result.status == "refuted"
    assert result.counterexample[-1].inputs["redirect_is_active"]


@pytest.mark.parametrize(
    ("path", "before", "after", "detail"),
    [
        (CPU, "decode, and execute", "execute, and execute", "distinct"),
        (CPU, "255, add", "256, add", "fit"),
        (CPU, "A taken jump discards all younger instructions.", "", "jump discards"),
        (CPU, "add the instruction", "send the instruction", "no rule"),
        (CPU, "to the accumulator", "to the balance", "declare"),
        (CPU, "address zero.", "address 256.", "jump address does not fit"),
        (FETCH, "two instructions for", "one instruction for", "accommodate"),
        (FETCH, "30-bit", "one-bit", "address space"),
        (FETCH, "Each instruction", "Each packet", "expected"),
        (FETCH, "32 bits", "257 bits", "256"),
        (FETCH, "Stop at the first unavailable instruction.", "", "unavailable"),
        (FETCH, "two per cycle", "five per cycle", "from 1 to 4"),
    ],
)
def test_invalid_contracts_report_the_original_location(path, before, after, detail):
    edited = path.read_text().replace(before, after)
    with pytest.raises(SpecError, match=detail) as caught:
        compile_text(edited, base_dir=path.parent)
    assert 0 < caught.value.at.line <= len(edited.splitlines())


def test_review_puts_author_requirements_first_and_preserves_export_order(tmp_path):
    import json
    import re
    from html import unescape

    path = tmp_path / "review.html"
    assert main(["prove", str(CPU), "--strict", "--report", str(path)]) == 0
    html = path.read_text()
    assert "<details open><summary>Read the original specification" in html
    assert html.index("What behavior do we want?") < html.index("What changes in a step?")
    assert html.index('data-origin="Author"') < html.index("compiler-generated checks")
    assert html.count('data-origin="Author"') == 2
    assert 'data-origin="Compiler"' in html
    labels = json.loads(unescape(re.search(r'data-labels="([^"]+)"', html)[1]))
    assert labels[0] == "Whenever the branch is taken, the accumulator must stay the same."
    assert len(labels) == html.count("data-origin=")
