"""Quantified English requirements, shared resources and bounded service."""

from itertools import product
from pathlib import Path

import pytest
import z3

from plainstep import SpecError, compile_document, compile_text
from plainstep.behavior import expand
from plainstep.codegen import Verilog
from plainstep.runtime import Machine
from plainstep.symbolic import unroll

DISPATCH = Path("examples/dispatch/src/dispatch.english").read_text()
MEMBERS = ("parser", "renderer", "indexer")
REQUESTS = list(product((False, True), repeat=3))


def run(machine, requests):
    inputs = {x + "_is_ready": request for x, request in zip(MEMBERS, requests, strict=True)}
    frame = machine.step(inputs)
    assert not frame.failures
    running = tuple(frame.outputs[x + "_is_running"] for x in MEMBERS)
    return running


def test_two_slots_schedule_every_pattern_of_arrivals_and_cancellations():
    m = compile_text(DISPATCH)
    assert Verilog(m).source() == Path("examples/dispatch/output/ParallelDispatcher.v").read_text()
    assert [s.type.width for s in m.states] == [1]
    for history in product(REQUESTS, repeat=3):
        machine = Machine(m)
        waiting = set()
        for needs in history:
            ready = {i for i, flag in enumerate(needs) if flag}
            active = {i for i, flag in enumerate(run(machine, needs)) if flag}
            assert active <= ready
            assert len(active) == min(2, len(ready))
            assert (waiting & ready) <= active
            waiting = ready - active


def test_single_slot_requires_a_longer_deadline():
    spec = DISPATCH.replace("two workers", "one worker")
    with pytest.raises(SpecError, match="UNREALIZABLE") as failure:
        compile_text(spec)
    for name in MEMBERS:
        assert "for the " + name + " is ready" in str(failure.value)
    machine = Machine(compile_text(spec.replace("within one step", "within two steps")))
    grants = [run(machine, (True, True, True)) for _ in range(15)]
    assert grants == [(True, False, False), (False, True, False), (False, False, True)] * 5


@pytest.mark.parametrize(
    "kind,modal", [("At most", "may"), ("At least", "must"), ("Exactly", "must")]
)
@pytest.mark.parametrize("count", range(4))
def test_counting_has_correct_truth_table_without_synthesis(kind, modal, count):
    word = "worker" if count == 1 else "workers"
    doc = compile_document(f"""This specification describes a worker audit.
    Treat the parser, the renderer and the indexer as workers.
    For each worker, the system observes whether that worker is ready.
    The system reports whether the system is idle.
    The system is idle exactly when the parser is not ready and the renderer is not ready and the indexer is not ready.
    {kind} {count} {word} {modal} be ready.
    """)
    assert doc.synthesis is None and "For each" not in doc.expanded
    assert expand(doc.expanded) == doc.expanded
    for flags in REQUESTS:
        inputs = {x + "_is_ready": f for x, f in zip(MEMBERS, flags, strict=True)}
        ok = {
            "At most": sum(flags) <= count,
            "At least": sum(flags) >= count,
            "Exactly": sum(flags) == count,
        }
        assert (not Machine(doc.model).step(inputs).failures) == ok[kind]


@pytest.mark.parametrize(
    ("old", "new", "error"),
    [
        ("the renderer, and the indexer", "the renderer, and the parser", "distinct subjects"),
        ("For each worker,", "For each task,", "undeclared group"),
        ("whether that worker is ready", "whether the worker is ready", "that worker"),
        ("At most two workers", "At most one workers", "singular"),
        ("At most two workers", "At most two worker", "singular"),
        ("At most two workers", "At most four workers", "expected a number"),
        ("At most two workers may", "At most two workers must", "use 'at most"),
        ("may be running", "may be ready or running", "simple noun"),
    ],
)
def test_group_mistakes_produce_specific_diagnostics(old, new, error):
    with pytest.raises(SpecError, match=error):
        compile_text(DISPATCH.replace(old, new))


@pytest.mark.parametrize(("name", "equal"), [("dispatch", False), ("equal_share", True)])
@pytest.mark.parametrize("start", [0, 1], ids=["reset", "any-predecessor"])
def test_every_worker_gets_two_of_three_turns_only_with_the_stronger_contract(name, equal, start):
    # Use the implementation equations alone, without assuming its author checks.
    m = compile_text(Path(f"examples/{name}/src/{name}.english").read_text())
    assert Verilog(m).source() == Path(f"examples/{name}/output/{m.name}.v").read_text()
    # Every reachable window either starts at reset or has a predecessor.
    # Without either condition the two waiting bits could both start set.
    frames = [unroll(m, i, reset=(start == i == 0)) for i in range(3 + start)]
    solver = z3.Solver()
    for f in frames:
        solver.add(*f.constraints)
    for f in frames[start:]:
        solver.add(*f.inputs.values())
    assert solver.check() == z3.sat
    counts = [z3.Sum([z3.If(f.outputs[s.name], 1, 0) for f in frames[start:]]) for s in m.outputs]
    solver.add(z3.Or([n != 2 for n in counts]))
    assert solver.check() == (z3.unsat if equal else z3.sat)
