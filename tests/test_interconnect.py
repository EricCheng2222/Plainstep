"""The example protocol is an ordinary user of the pattern and composition languages."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from examples.apb.src.check_equivalence import decoder, equivalent
from examples.apb.src.vectors import apb_vectors
from examples.fanout.src.vectors import pulse_vectors
from plainstep import SpecError, compile_document, compile_text, load
from plainstep.cli import main
from plainstep.codegen import emit
from plainstep.proof import prove
from plainstep.prove_connections import prove_connections
from plainstep.runtime import Machine, replay

APB = Path("examples/apb/src")
OUTPUT = APB.parent / "output"
MINIMAL = (APB / "APB_minimal.english").read_text()


def compile_example(source):
    return compile_document(source, base_dir=APB)


def test_architectural_paragraph_and_closed_expansion(tmp_path):
    doc = compile_example(MINIMAL)
    assert {str(k) for k in doc.dependency_hashes(APB / "APB_minimal.english")} == {
        "APB_master.english",
        "APB_slave.english",
        "patterns/APB_interconnect.english",
    }
    assert len(list(doc.model.connections())) == 40
    assert len(doc.model.instances) == 6
    assert len(doc.model.modules()) == 4
    assert len(doc.model.connection_checks[0].claims) == 42
    assert "through an APB interconnect" not in doc.expanded
    assert 'Include "' not in doc.expanded and "{" not in doc.expanded
    assert doc.expanded == (OUTPUT / "APB_minimal.expanded.english").read_text()
    assert doc.expanded == compile_example(MINIMAL).expanded
    closed = compile_document(doc.expanded)
    assert not closed.dependencies and closed.expanded == doc.expanded
    assert prove(closed.model).connections.status == "proved"
    for target in ("python", "c", "systemc", "verilog"):
        a = emit(doc.model, tmp_path / "original", target=target)
        b = emit(closed.model, tmp_path / "closed", target=target)
        assert [p.read_bytes() for p in a] == [p.read_bytes() for p in b]


@pytest.mark.parametrize("mixed", [False, True])
def test_equal_to_hand_wiring_for_every_state_and_input(mixed, tmp_path):
    name = "APB_mixed" if mixed else "APB_four"
    design = load(APB / f"{name}.english")
    wired = load(APB / f"{name}_wired.english")
    assert equivalent(decoder(design), decoder(wired)) == 14
    path = tmp_path / "equivalence.smt2"
    assert equivalent(design, wired, path) == (54 if mixed else 64)
    if shutil.which("z3"):
        assert subprocess.check_output(["z3", path], text=True).strip() == "unsat"
    assert (
        compile_example((APB / f"{name}.english").read_text()).expanded
        == (OUTPUT / f"{name}.expanded.english").read_text()
    )
    trace = (APB / f"{name}.jsonl").read_text().splitlines()
    assert list(map(json.loads, trace)) == apb_vectors(mixed)
    for model in (design, wired):
        proof = prove(model)
        assert proof.status == "proved" and not proof.missing(model)
        frames = list(replay(model, trace))
        assert len(frames) == 90 and sum(f.outputs["response_is_valid"] for f in frames) == 32
        assert all(not f.failures for f in frames)
        assert {hit for frame in frames for hit in frame.hits} == {g.label for g in model.goals}
    for language in ("verilog", "systemc"):
        (file,) = emit(design, tmp_path, target=language)
        assert file.read_bytes() == (OUTPUT / file.name).read_bytes()


def test_one_output_drives_four_receivers(tmp_path):
    path = Path("examples/fanout/src/fanout.english")
    model = load(path)
    assert {src for src, _, _ in model.connections()} == {"source.pulse_arrives"}
    assert len(list(model.connections())) == 4
    lines = path.with_suffix(".jsonl").read_text().splitlines()
    assert list(map(json.loads, lines)) == pulse_vectors()
    assert all(not f.failures for f in replay(model, lines))
    for language in ("verilog", "systemc"):
        (file,) = emit(model, tmp_path, target=language)
        assert file.read_bytes() == (path.parent.parent / "output" / file.name).read_bytes()


def routed(names, ranges):
    count = len(names)
    members = ", ".join(names[:-1]) + " and " + names[-1]
    entries = "\n".join(
        f"Assign {key} addresses {hex(a)} through {hex(b)}."
        for key, (a, b) in zip(names, ranges, strict=True)
    )
    return f"""The system contains an APB master called cpu.
    The system contains {count} peripherals called {members}.
    Connect the cpu to all {count} peripherals through an APB interconnect called bridge.
    {entries}
    Unmapped accesses must return an error.
    At most one peripheral may be selected."""


@pytest.mark.parametrize(
    "names",
    [
        ["a", "b"],
        ["red", "blue-green", "yellow"],
        ["a", "b", "c", "d", "e", "f", "g", "h", "i"],
    ],
)
def test_names_width_and_port_count_come_from_the_project(names):
    windows = [(i * 31 + 7, i * 31 + 29) for i in range(len(names))]
    doc = compile_example(routed(names, windows))
    assert doc.model.instances[-1].name == "bridge"
    assert len(list(doc.model.connections())) == 8 * (len(names) + 1)
    assert prove_connections(doc.model).status == "proved"
    assert compile_document(doc.expanded).expanded == doc.expanded


def test_sparse_inclusive_map_and_hostile_unselected_responses():
    high = (1 << 32) - 1
    windows = [(11, 17), (0, 0), (high - 2, high)]
    names = ["red", "green", "blue"]
    model = compile_example(routed(names, windows)).model
    router = Machine(model.instances[-1].model)
    for address in (0, 1, 10, 11, 12, 17, 18, high - 3, high - 2, high):
        chosen = next((i for i, (a, b) in enumerate(windows) if a <= address <= b), None)
        for select, enable, write, wait, error in [
            (False, False, False, False, False),
            (False, True, False, False, False),
            (True, False, True, False, False),
            (True, True, True, False, False),
            (True, True, False, True, True),
            (True, True, False, False, True),
            (True, True, False, False, False),
        ]:
            pins = dict(psel=select, penable=enable, pwrite=write, paddr=address, pwdata=123)
            for i, key in enumerate(names):
                pins[key + "_pready"] = not wait if i == chosen else True
                pins[key + "_pslverr"] = error if i == chosen else True
                pins[key + "_prdata"] = 50 + i
            frame = router.step(pins)
            bus = frame.outputs
            assert [bus[key + "_is_selected"] for key in names] == [
                select and i == chosen for i in range(len(names))
            ]
            if chosen is not None:
                assert bus[names[chosen] + "_address"] == address - windows[chosen][0]
            done = select and enable and (chosen is None or not wait)
            failed = done and (chosen is None or error)
            assert (bus["pready"], bus["pslverr"]) == (done, failed)
            assert bus["prdata"] == (50 + chosen if done and not failed and not write else 0)
            assert bus["shared_pwdata"] == 123 and bus["shared_pwrite"] == write
            assert bus["shared_penable"] == enable
    assert prove_connections(model).status == "proved"


def test_full_map_does_not_require_an_impossible_miss():
    doc = compile_example(
        routed(["lower", "upper"], [(0, (1 << 31) - 1), (1 << 31, (1 << 32) - 1)])
    )
    router = doc.model.instances[-1].model
    assert len(router.goals) == 2
    assert prove_connections(doc.model).status == "proved"


@pytest.mark.parametrize(
    "old,new,detail",
    [
        ("0 through 4095", "0 through 4096", "overlapping addresses"),
        ("4096 through 8191", "4096 through 2", "reversed range"),
        ("0 through 4095", "-1 through 6", "nonnegative"),
        ("16383", "4294967296", "does not fit"),
        ("north addresses", "noth addresses", "Did you mean 'north'"),
        ("north addresses", "controller addresses", "unknown assignment target"),
        ("Assign west addresses 12288 through 16383.", "", "missing assignment"),
        ("Assign east addresses", "Assign north addresses", "duplicate assignment"),
        ("four peripherals called", "three peripherals called", "distinct"),
        ("all four peripherals", "all three peripherals", "expected three"),
        ("east, south", "east, east", "distinct"),
        ("controller to all", "gadget to all", "unknown controller instance"),
        ("controller to all", "north to all", "own destination"),
        ("an APB master", "an APB slave", "expected output to input"),
        ("Unmapped accesses must return an error.", "", "state the policy"),
        ("At most one peripheral may be selected.", "", "state the policy"),
        ("APB interconnect.", "APB interconnect called north.", "duplicate instance"),
        ("APB interconnect.", "unknown interconnect.", "unknown connection pattern"),
        ("APB interconnect.", "APB interconnect. Expose PSEL of the north.", "multiple drivers"),
    ],
)
def test_ambiguous_or_invalid_connections_fail_at_elaboration(old, new, detail):
    assert old in MINIMAL
    with pytest.raises(SpecError, match=detail) as exc:
        compile_example(MINIMAL.replace(old, new))
    assert exc.value.at is not None


@pytest.mark.parametrize(
    "old,new,detail",
    [
        ('of the north to "north prdata"', 'of the east to "north prdata"', "PRDATA"),
        ('of the north to "north pready"', 'of the west to "north pready"', "PREADY"),
        ('"north is selected" of the decoder to', '"south is selected" of the decoder to', "PSEL"),
        ("PADDR minus 4096", "PADDR minus 4095", "PADDR"),
    ],
)
def test_independent_checker_rejects_crossed_wires_and_wrong_offsets(old, new, detail):
    source = compile_example(MINIMAL).expanded
    assert old in source
    mutant = compile_text(source.replace(old, new, 1))
    result = prove_connections(mutant)
    assert result.status == "different" and detail in result.detail


def test_verified_manifest_and_review_include_project_rules_and_boundaries(tmp_path):
    source = str(APB / "APB_minimal.english")
    assert (
        main(
            [
                "compile",
                source,
                "--target",
                "json",
                "--verified",
                "--challenge",
                "-o",
                str(tmp_path),
            ]
        )
        == 0
    )
    report = json.loads((tmp_path / "ConnectedSystem.proof.json").read_text())
    assert "patterns/APB_interconnect.english" in report["dependencies"]
    assert report["ranges"]["ConnectedSystem"]["east addresses"] == dict(first=4096, last=8191)
    assert "ConnectedSystem.connections.smt2" in report["sha256"]
    assert "Assigned ranges" in (tmp_path / "ConnectedSystem.review.html").read_text()
