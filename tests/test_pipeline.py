"""Relate the scheduled instruction stream to the original decoded pipeline."""

import json
from pathlib import Path

import z3

from plainstep import compile_text, load
from plainstep.proof import prove
from plainstep.runtime import Machine
from plainstep.symbolic import unroll


def related(new, old):
    # The original decode stage split one byte into an addend and a jump flag.
    # Its bubbles behave like instruction zero. The scheduled model keeps the
    # whole byte and represents a bubble by clearing the occupied flag.
    opcode = new["instruction"]
    return z3.And(
        new["program_counter"] == old["program_counter"],
        new["accumulator"] == old["accumulator"],
        new["decode_instruction"] == old["fetched_instruction"],
        old["jump_is_pending"] == (opcode == 255),
        old["addend"] == z3.If(opcode == 255, 0, opcode),
        z3.Implies(z3.Not(new["decode_stage_is_occupied"]), new["decode_instruction"] == 0),
        z3.Implies(z3.Not(new["execute_stage_is_occupied"]), opcode == 0),
    )


def test_pipeline_preserves_cycle_by_cycle_behavior():
    high, low = load("examples/accumulator.english"), load("examples/pipeline.english")
    assert not high.assumptions and not low.assumptions
    assert z3.is_true(z3.simplify(related(high.initial(), low.initial())))

    # Use distinct symbols for the two implementations, then equate only
    # their inputs and the state relation. Neither set of claims is assumed.
    new, old = unroll(high, 0), unroll(low, 2)
    assert new.inputs.keys() == old.inputs.keys()
    assert new.outputs.keys() == old.outputs.keys()
    solver = z3.Solver()
    solver.set(timeout=5000)
    solver.add(*new.constraints, *old.constraints, related(new.state, old.state))
    solver.add([value == old.inputs[name] for name, value in new.inputs.items()])
    assert solver.check() == z3.sat
    observable = z3.And([value == old.outputs[name] for name, value in new.outputs.items()])
    solver.add(z3.Not(z3.And(observable, related(new.following, old.following))))
    assert solver.check() == z3.unsat


def test_pipeline_replays_the_original_external_trace():
    machine = Machine(load("examples/accumulator.english"))
    for row in Path("examples/pipeline.jsonl").read_text().splitlines():
        trace = json.loads(row)
        frame = machine.step(trace["inputs"])
        assert frame.outputs == trace["outputs"]
        assert not frame.failures


def test_written_policy_can_be_consistent_but_disagree_with_the_original():
    source = Path("examples/accumulator.english").read_text()
    mutant = compile_text(
        source.replace("add the instruction", "add the instruction plus one"), base_dir="examples"
    )
    assert prove(mutant).status == "proved"
    wrong, original = Machine(mutant), Machine(load("examples/pipeline.english"))
    inputs = {"pipeline_is_stalled": False, "incoming_instruction": 3}
    for _ in range(4):
        lhs, rhs = wrong.step(inputs), original.step(inputs)
    assert (lhs.outputs["result"], rhs.outputs["result"]) == (4, 3)
