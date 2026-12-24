"""Refine a simple FIFO into the dual-fetch implementation without assuming its claims."""

from itertools import product
from pathlib import Path

import pytest
import z3

from plainstep import compile_text, load
from plainstep.challenge import challenge
from plainstep.proof import prove
from plainstep.symbolic import unroll

SPEC = Path("examples/dual_fetch/src/dual_fetch.english")
DETAILED = Path("examples/dual_fetch/src/refinements/dual_fetch.english")


def encode(pc, words):
    """The head address and an ordered list uniquely determine the physical registers."""
    front, back = (words + [0, 0])[:2]
    return {
        "decode_pointer": pc,
        "fetch_pointer": pc + len(words),
        "depth": len(words),
        "front_word": front,
        "back_word": back,
    }


def matches(signals, expected):
    assert signals.keys() == expected.keys()
    return z3.And([signal == expected[key] for key, signal in signals.items()])


@pytest.mark.parametrize("path", [SPEC, DETAILED])
def test_every_step_preserves_the_ordered_instruction_stream(path):
    model = load(path)
    assert model.initial() == encode(0, [])
    assert not model.assumptions
    frame = unroll(model, 0)
    solver = z3.Solver()
    solver.set(timeout=5000)
    solver.add(*frame.constraints)  # Only the transition relation. Never assert frame.safe.
    inputs = frame.inputs
    pc = frame.state["decode_pointer"]
    incoming = [inputs["first_word"], inputs["second_word"]]
    stored = [frame.state["front_word"], frame.state["back_word"]]

    # Exhaust all 72 control cases. Addresses and all four data words stay symbolic.
    for case in product(range(3), range(3), (False, True), (False, True), (False, True)):
        depth, capacity, redirect, first_ready, second_ready = case
        queue = stored[:depth]
        solver.push()
        solver.add(
            matches(frame.state, encode(pc, queue)),
            inputs["decode_capacity"] == capacity,
            inputs["redirect_is_active"] == redirect,
            inputs["first_port_is_ready"] == first_ready,
            inputs["second_port_is_ready"] == second_ready,
        )
        assert solver.check() == z3.sat, case

        # Abstract FIFO policy: drop the consumed prefix, then append the longest
        # contiguous prefix of memory responses that fits in the remaining space.
        remaining = queue[capacity:]
        offered = incoming[: 1 + int(second_ready)] if first_ready else []
        accepted = [] if redirect else offered[: 2 - len(remaining)]
        if redirect:
            following = encode(inputs["target_address"], [])
        else:
            following = encode(pc + min(capacity, depth), remaining + accepted)

        expected = {
            "first_read_address": pc + depth,
            "second_read_address": pc + depth + 1,
            "first_read_is_accepted": len(accepted) >= 1,
            "second_read_is_accepted": len(accepted) == 2,
            "first_lane_is_valid": not redirect and depth >= 1,
            "second_lane_is_valid": not redirect and depth == 2,
            "first_instruction_address": pc,
            "second_instruction_address": pc + 1,
            "first_instruction": queue[0] if depth else 0,
            "second_instruction": queue[1] if depth == 2 else 0,
        }
        solver.add(
            z3.Not(z3.And(matches(frame.outputs, expected), matches(frame.following, following)))
        )
        assert solver.check() == z3.unsat, case
        solver.pop()


@pytest.mark.parametrize("path", [SPEC, DETAILED])
def test_dual_fetch_claims_determine_every_transition(path):
    model = load(path)
    proof = prove(model)
    assert proof.status == "proved" and not proof.missing(model)
    assert challenge(model, proof=proof).status == "unique"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("the fetch pointer increases by two", "the fetch pointer increases by one"),
        ("the front word becomes the back word", "the front word stays the same"),
        ("the back word becomes the second word", "the back word becomes the first word"),
        ("the first read is accepted and the queue is drained", "the queue is drained"),
        ("the decode pointer becomes the target address", "the decode pointer becomes zero"),
    ],
)
def test_faulty_dual_fetch_has_a_replayable_counterexample(before, after):
    original = DETAILED.read_text()
    assert original.count(before) == 1
    model = compile_text(original.replace(before, after))
    result = prove(model, depth=3)
    assert result.status == "refuted" and result.counterexample[-1].failures
