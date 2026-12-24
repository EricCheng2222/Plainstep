"""Separate compilation, closed-system semantics and diagnostics at the boundary."""

import json
import shutil
from hashlib import sha256
from pathlib import Path

import pytest

from plainstep import SpecError, compile_document, compile_text, load
from plainstep.behavior import expand
from plainstep.challenge import challenge
from plainstep.cli import main
from plainstep.codegen import emit
from plainstep.proof import prove
from plainstep.prove_systemc import prove_systemc
from plainstep.runtime import Machine

APB = Path("examples/apb/src/APB_system.english")
FOUR = Path("examples/buffer/src/four_buffers.english")
FETCH = Path("examples/dual_fetch/src/dual_fetch.english")

DRIVER = """This specification describes a driver.
The system observes whether the button is pressed or released.
The system reports whether the lamp is on or off.
The lamp is on exactly when the button is pressed.
Whenever the button is pressed, the lamp must be on.
Whenever the button is released, the lamp must be off.
"""

RECEIVER = """This specification describes a receiver.
The system observes whether the lamp is on or off.
The system reports whether the room is bright or dark.
The room is bright exactly when the lamp is on.
Require (the room is bright) is (the lamp is on).
"""

LINK = """This specification describes a lighting system.
Include "ip/driver.english" as the driver.
Include "ip/receiver.english" as the receiver.
The system contains a driver called source.
The system contains a receiver called sink.
Connect "the lamp is on" of the source to "the lamp is on" of the sink.
Expose "the button is pressed" of the source.
Expose "the room is bright" of the sink.
"""


def write(path, source):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return path


@pytest.fixture
def lighting(tmp_path):
    write(tmp_path / "ip/driver.english", DRIVER)
    write(tmp_path / "ip/receiver.english", RECEIVER)
    return write(tmp_path / "root.english", LINK)


@pytest.mark.parametrize(
    "path,modules,states,checks",
    [
        (APB, ["ApbMaster", "ApbSlave", "ApbSubsystem"], 6, 35),
        (FOUR.with_name("two_buffers.english"), ["OneWordBuffer", "TwoStageBuffer"], 4, 29),
        (FOUR, ["OneWordBuffer", "TwoStageBuffer", "FourStageBuffer"], 8, 59),
    ],
)
def test_closed_expansion_and_proof(path, modules, states, checks, tmp_path):
    model = load(path)
    assert [m.name for m in model.modules()] == modules
    assert len(model.states) == states
    assert len(model.checks) == checks
    assert not model.assumptions
    result = prove(model)
    assert result.status == "proved" and not result.missing(model)
    assert challenge(model, proof=result).status == "unique"
    text = expand(path.read_text(), base_dir=path.parent)
    assert 'Include "' not in text
    assert expand(text) == text
    closed = compile_text(text)
    assert closed.initial() == model.initial()
    for target in ("python", "systemc", "verilog", "c"):
        files = emit(model, tmp_path / "linked", target=target)
        copies = emit(closed, tmp_path / "expanded", target=target)
        assert [p.read_bytes() for p in files] == [p.read_bytes() for p in copies]
    v = (tmp_path / "linked" / f"{model.name}.v").read_text()
    header = (tmp_path / "linked" / f"{model.name}.hpp").read_text()
    for name in modules:
        assert v.count(f"module ps_{name}(") == 1
        assert v.count(f"module ps_{name}_step(") == 1
        assert header.count(f"struct ps_{name} :") == 1
    assert len(model.to_dict()["instances"]) == 2


def test_apb_tree_and_wires(capsys):
    assert main(["tree", str(APB), "--wires"]) == 0
    text = capsys.readouterr().out
    assert text.count(" -> ") == 8
    assert "controller.paddr -> peripheral.paddr (unsigned 32)" in text
    assert "peripheral.pready -> controller.pready (boolean)" in text
    assert text.count("include APB_") == 2


def test_four_words_are_buffered_and_return_in_order():
    machine = Machine(load(FOUR))

    def advance(offer, ready, value=0):
        frame = machine.step(
            dict(sender_is_offering_a_word=offer, receiver_is_ready=ready, incoming_word=value)
        )
        assert not frame.failures
        return frame.outputs

    words = [72, 33, 111, 51]
    for word in words:
        assert advance(True, False, word)["sender_can_proceed"]
    assert not advance(True, False, 92)["sender_can_proceed"]
    assert [advance(False, True)["outgoing_word"] for _ in words] == words
    assert not advance(False, True)["word_is_available"]


def test_imports_are_local_order_independent_and_cached(tmp_path, monkeypatch):
    # Two different parents refer to a single leaf through different paths.
    leaf = write(tmp_path / "ip/driver.english", DRIVER)
    for alias in ("kitchen", "hall"):
        write(
            tmp_path / alias / "lamp.english",
            f"""This specification describes a {alias} light.
The system contains a light called local.
Expose "the button is pressed" of the local.
Expose "the lamp is on" of the local.
Include "../ip/driver.english" as a light.
""",
        )
    path = write(
        tmp_path / "building.english",
        """This specification describes a building.
Include "kitchen/lamp.english" as a kitchen.
Include "hall/lamp.english" as a hall.
The system contains a kitchen called kitchen.
The system contains a hall called hall.
Expose "the button is pressed" of the kitchen as the top button is pressed.
Expose "the button is pressed" of the hall as the bottom button is pressed.
Expose "the lamp is on" of the kitchen as the top light is on.
Expose "the lamp is on" of the hall as the bottom light is on.
Whenever the top button is released, the top light must be off.
""",
    )
    original = Path.read_bytes
    calls = []

    def count(file):
        calls.append(file)
        return original(file)

    monkeypatch.setattr(Path, "read_bytes", count)
    monkeypatch.chdir(tmp_path.parent)
    doc = compile_document(path.read_text(), base_dir=path.parent)
    assert calls.count(leaf.resolve()) == 1
    a, b = doc.model.instances
    assert a.model.instances[0].model is b.model.instances[0].model
    assert len(doc.model.modules()) == 4
    assert set(doc.dependency_hashes(path)) == {
        "ip/driver.english",
        "kitchen/lamp.english",
        "hall/lamp.english",
    }
    assert compile_text(doc.expanded).name == "Building"
    assert challenge(doc.model).status == "unique"
    leaf.write_text(DRIVER.replace("pressed.\nWhenever", "presssed.\nWhenever"))
    with pytest.raises(SpecError, match="changed during verification"):
        doc.check_dependencies()
    with pytest.raises(SpecError, match="driver.english"):
        load(path)


def test_local_shortcuts_and_explicit_selection(lighting):
    source = "\n".join(s for s in LINK.splitlines() if not s.startswith("Include "))
    ip = lighting.parent / "ip"
    assert compile_text(source, base_dir=ip).name == "LightingSystem"
    assert (
        compile_text(LINK.replace(" as the driver.", "."), base_dir=lighting.parent).name
        == "LightingSystem"
    )
    write(ip / "driver-test.english", DRIVER)
    write(ip / "driver_test.english", DRIVER)
    with pytest.raises(SpecError, match="ambiguous component"):
        compile_text(source.replace("a driver called", "a driver test called"), base_dir=ip)
    with pytest.raises(SpecError, match="base_dir"):
        compile_text(LINK)


@pytest.mark.parametrize(
    "old,new,error",
    [
        ("driver.english", "typo.english", "missing component file"),
        ("ip/driver.english", "/driver.english", "relative .english"),
        ("ip/driver.english", "../driver.english", "escapes"),
        ("ip/driver.english", "ip/driver.h", "relative .english"),
        ('"ip/driver.english"', "ip/driver", "expected Include"),
        ("as the receiver.", "as the driver.", "duplicate definition"),
        ("a driver called", "a drivr called", "Did you mean 'driver'"),
        ("called sink", "called source", "duplicate instance"),
        ("of the sink.", "of the synk.", "Did you mean 'sink'"),
        ('"the lamp is on" of the source', '"the light is on" of the source', "unknown pin"),
        ('Expose "the button is pressed" of the source.', "", "undriven inputs"),
        (
            'Expose "the button is pressed" of the source.',
            'Expose "the lamp is on" of the sink.',
            "multiple drivers",
        ),
        (
            'Expose "the room is bright" of the sink.',
            'Expose "the room is bright" of the sink as the button is pressed.',
            "ambiguous external name",
        ),
        (
            '"the lamp is on" of the source',
            '"the button is pressed" of the source',
            "expected output to input",
        ),
        (
            '"the lamp is on" of the sink',
            '"the room is bright" of the sink',
            "expected output to input",
        ),
    ],
)
def test_diagnostics_before_emission(lighting, old, new, error, capsys):
    assert old in LINK
    lighting.write_text(LINK.replace(old, new))
    out = lighting.parent / "out"
    assert main(["compile", str(lighting), "-o", str(out)]) == 2
    message = capsys.readouterr().err
    assert error in message and "root.english:" in message and "^" in message
    assert not out.exists()


def test_missing_quote_unused_duplicate_and_recursion(lighting, tmp_path):
    with pytest.raises(SpecError, match="unused include"):
        compile_text(LINK + 'Include "ip/driver.english" as lamp.', base_dir=tmp_path)
    with pytest.raises(SpecError, match="duplicate exposure"):
        compile_text(LINK + LINK.splitlines()[-1], base_dir=tmp_path)
    with pytest.raises(SpecError, match="multiple drivers"):
        compile_text(LINK + LINK.splitlines()[5], base_dir=tmp_path)
    with pytest.raises(SpecError, match="Include"):
        compile_text(LINK.replace('driver.english"', "driver.english"), base_dir=tmp_path)
    child = tmp_path / "ip/driver.english"
    child.write_text("""This specification describes a recursive child.
Include "../root.english" as a parent.
The system contains a parent called loop.
""")
    with pytest.raises(SpecError, match="root.english -> driver.english -> root.english"):
        load(lighting)


def test_source_diagnostic_includes_child_and_parent(lighting, capsys):
    bad = lighting.parent / "ip/driver.english"
    bad.write_text(DRIVER.replace("exactly when the button", "exactly when the bttn"))
    assert main(["check", str(lighting)]) == 2
    error = capsys.readouterr().err
    assert "root.english:2:1:" in error
    assert "ip/driver.english:4:1:" in error
    assert "bttn" in error and "Did you mean" in error


def test_reject_symlink_outside_tree(tmp_path):
    outside = write(tmp_path / "outside.english", DRIVER)
    project = tmp_path / "project"
    project.mkdir()
    (project / "hidden.english").symlink_to(outside)
    with pytest.raises(SpecError, match="escapes"):
        compile_text(LINK.replace("ip/driver.english", "hidden.english"), base_dir=project)


def test_bundles_match_by_name_and_check_every_direction(tmp_path):
    for stem in ("master", "slave"):
        shutil.copy(APB.parent / f"APB_{stem}.english", tmp_path)
    source = APB.read_text()

    def compile_apb():
        return compile_text(source, base_dir=tmp_path)

    path = tmp_path / "APB_slave.english"
    original = path.read_text()
    path.write_text(original.replace("PSEL, PENABLE, PWRITE", "PWRITE, PENABLE, PSEL"))
    assert list(compile_apb().connections()) == list(load(APB).connections())
    for change, error in [
        ("PSEL, PWRITE", "unmatched pins: penable"),
        ("PSEL, PSEL, PWRITE", "duplicate port"),
        ("PSEL, PENABL, PWRITE", "Did you mean 'penable'"),
    ]:
        path.write_text(original.replace("PSEL, PENABLE, PWRITE", change))
        with pytest.raises(SpecError, match=error):
            compile_apb()
    path.write_text(original)
    with pytest.raises(SpecError, match="incompatible interfaces"):
        compile_text(
            source.replace(
                "APB interface of the controller", "request interface of the controller"
            ),
            base_dir=tmp_path,
        )
    with pytest.raises(SpecError, match="duplicate or ambiguous interface"):
        compile_text(original + "The APB interface carries PSEL.")


@pytest.mark.parametrize(
    "old,new,error",
    [
        ("Both components share the same clock and reset.", "", "share the same clock"),
        (
            "Both components share the same clock and reset.",
            "The peripheral uses a different clock.",
            "clock-domain crossing",
        ),
        (
            "Both components",
            "Both components share the same clock and reset. Both components",
            "duplicate clock",
        ),
        ("APB interface of the controller", "APB interfac of the controller", "unknown pin"),
        (
            "Expose the wait control interface of the peripheral.",
            "",
            "peripheral.peripheral_is_ready",
        ),
        (
            "Expose the control register of the peripheral.",
            "Expose PREADY of the controller.",
            "multiple drivers",
        ),
    ],
)
def test_clock_and_connectivity_errors(old, new, error):
    with pytest.raises(SpecError, match=error):
        compile_text(APB.read_text().replace(old, new), base_dir=APB.parent)


@pytest.mark.parametrize(
    "output,kind",
    [
        ("whether light", "boolean"),
        ("light as a two-bit unsigned number", "unsigned 2"),
        ("light, which can be bright or dark", "LightChoice"),
    ],
)
def test_no_implicit_casts_between_port_types(tmp_path, output, kind):
    value = (
        "Light exactly when the button is pressed."
        if output.startswith("whether")
        else "Light equals bright."
        if "which" in output
        else "Light equals zero."
    )
    write(
        tmp_path / "a.english",
        f"""This specification describes a lamp.
The system observes whether the button is pressed.
The system reports {output}.
{value}
""",
    )
    write(
        tmp_path / "b.english",
        """This specification describes a monitor.
The system observes the code as a one-bit unsigned number.
The system reports whether the lamp is on.
The lamp is on exactly when the code is one.
""",
    )
    source = """This specification describes a pair.
The system contains a called left.
The system contains b called right.
Connect light of the left to the code of the right.
Expose "the button is pressed" of the left.
Expose "the lamp is on" of the right.
"""
    with pytest.raises(SpecError, match="type mismatch") as info:
        compile_text(source, base_dir=tmp_path)
    assert kind in str(info.value) and "unsigned 1" in str(info.value)


def test_cycle_across_two_components_and_legal_register_feedback(tmp_path):
    unit = tmp_path / "unit.english"
    unit.write_text("""This specification describes a repeater.
The system observes whether the input is high.
The system reports whether the output is high.
The output is high exactly when the input is high.
""")
    source = """This specification describes a loop.
The system contains a unit called left.
The system contains a unit called right.
Both components share the same clock and reset.
Connect "the output is high" of the left to "the input is high" of the right.
Connect "the output is high" of the right to "the input is high" of the left.
Expose "the output is high" of the left.
"""
    with pytest.raises(SpecError, match="combinational cycle"):
        compile_text(source, base_dir=tmp_path)
    unit.write_text("""This specification describes a delay.
The system observes whether the input is high.
The system remembers whether the bit is high or low.
Initially, the bit is low.
The system reports whether the output is high.
The output is high exactly when the bit is high.
When the input is high, the bit becomes high.
Otherwise, the bit becomes low.
""")
    model = compile_text(source, base_dir=tmp_path)
    assert len(model.states) == 2
    assert Machine(model).step({}).outputs == {"output_is_high": False}


def test_private_enum_names_do_not_leak(tmp_path):
    for unit, choices in (("outer", "idle or active"), ("inner", "running or idle")):
        write(
            tmp_path / f"{unit}.english",
            f"""This specification describes an {unit} timer.
The system remembers the phase, which can be {choices}.
Initially, the phase is idle.
At every step, the phase stays the same.
The phase must stay the same.
""",
        )
    source = """This specification describes a timer pair.
The system contains an outer called a.
The system contains an inner called b.
Both components share the same clock and reset.
"""
    model = compile_text(source, base_dir=tmp_path)
    assert model.initial() == {"a_phase": "idle", "b_phase": "idle"}
    assert [s.type.encode(s.initial) for s in model.states] == [0, 1]
    assert challenge(model).status == "unique"
    h, c, _ = emit(model, tmp_path, target="c")
    assert "_choice_0_idle" in h.read_text() and "_choice_1_idle" in h.read_text()
    assert "Update b.phase." in c.read_text()
    (hpp,) = emit(model, tmp_path, target="systemc")
    assert prove_systemc(model, hpp).status == "proved"
    with pytest.raises(SpecError, match="unknown phrase"):
        compile_text(source + "Require idle is idle.", base_dir=tmp_path)


def test_taps_preserve_boolean_meaning_and_old_state(tmp_path):
    write(
        tmp_path / "light.english",
        """This specification describes a light.
The system remembers whether the lamp is on or off.
Initially, the lamp is off.
At every step, the lamp becomes on.
The lamp must become on.
""",
    )
    source = """This specification describes a panel.
The system contains a light called local.
All components share the same clock and reset.
Expose "the lamp is on" of the local.
Whenever the lamp is off, the lamp must become on.
"""
    model = compile_text(source, base_dir=tmp_path)
    machine = Machine(model)
    assert not machine.step({}).outputs["lamp_is_on"]
    assert machine.step({}).outputs["lamp_is_on"]
    assert challenge(model).status == "unique"


def test_promote_connected_assumptions_including_through_aliases(lighting, tmp_path, capsys):
    sink = tmp_path / "ip/receiver.english"
    sink.write_text(
        RECEIVER
        + "A power outage occurs exactly when the lamp is off.\nAssume that a power outage occurs.\n"
    )
    model = load(lighting)
    assert not model.assumptions
    result = prove(model)
    assert result.status == "refuted" and "Input contract of sink" in result.summary(model)
    assert "source.lamp_is_on -> sink.lamp_is_on" in result.summary(model)
    assert main(["check", str(lighting)]) == 1
    out = capsys.readouterr().out
    assert "button_is_pressed" in out and "REFUTED" in out and "OK " not in out
    assert main(["compile", str(lighting), "-o", str(tmp_path / "out")]) == 1
    assert not (tmp_path / "out").exists()
    lighting.write_text(LINK + "Assume that the button is released.")
    model = load(lighting)
    assert len(model.assumptions) == 1 and prove(model).status == "proved"
    assert main(["check", str(lighting)]) == 0
    assert main(["check", str(lighting), "--strict"]) == 1
    assert "UNWITNESSED" in capsys.readouterr().out


def test_check_reopens_hidden_outputs_even_when_the_boundary_is_unique(lighting, tmp_path, capsys):
    write(tmp_path / "ip/driver.english", DRIVER.rsplit("Whenever", 1)[0])
    write(
        tmp_path / "ip/receiver.english",
        RECEIVER.split("The room is bright exactly")[0]
        + "The room is bright exactly when the lamp is on and the lamp is off.\nRequire the room is dark.\n",
    )
    model = load(lighting)
    assert prove(model).status == "proved"
    assert challenge(model).status == "gap"
    assert main(["check", str(lighting), "--syntax-only"]) == 0
    capsys.readouterr()
    assert main(["check", str(lighting)]) == 1
    output = capsys.readouterr().out
    assert "GAP" in output and "lamp is on of the source" in output and "instead of" in output
    assert "OK " not in output
    out = tmp_path / "verified"
    assert (
        main(
            [
                "compile",
                str(lighting),
                "--target",
                "python",
                "--verified",
                "--challenge",
                "-o",
                str(out),
            ]
        )
        == 1
    )
    assert not out.exists()


def test_check_and_build_fail_early_on_contradictory_environment(lighting):
    lighting.write_text(
        LINK + "Assume that the button is pressed.\nAssume that the button is released.\n"
    )
    assert main(["check", str(lighting)]) == 1
    assert main(["compile", str(lighting), "-o", str(lighting.parent / "none")]) == 1
    assert not (lighting.parent / "none").exists()


def test_existing_ambiguous_and_broken_examples_are_caught_early(capsys):
    for example, reason in (("incomplete", "GAP"), ("overflow", "REFUTED")):
        assert main(["check", f"examples/{example}/src/{example}.english"]) == 1
        assert reason in capsys.readouterr().out


def test_verified_build_tracks_the_whole_input_set(tmp_path, lighting):
    out = tmp_path / "release"
    assert (
        main(
            [
                "compile",
                str(lighting),
                "--target",
                "systemc",
                "--verified",
                "--challenge",
                "-o",
                str(out),
            ]
        )
        == 0
    )
    report = json.loads((out / "LightingSystem.proof.json").read_text())
    assert report["dependencies"] == {
        f"ip/{p.name}": sha256(p.read_bytes()).hexdigest() for p in (tmp_path / "ip").iterdir()
    }
    review = (out / "LightingSystem.review.html").read_text()
    assert "source.lamp_is_on" in review and "sink.lamp_is_on" in review
    assert "Read every connection" in review
    assert main(["dv", str(lighting), "-o", str(out)]) == 0
    assert (
        json.loads((out / "LightingSystem.dv.json").read_text())["dependencies"]
        == report["dependencies"]
    )


def test_included_files_are_protected(lighting, tmp_path):
    dependency = tmp_path / "ip/driver.english"
    for cmd, option in [("prove", "--report"), ("prove", "--smt2"), ("chart", "-o")]:
        assert main([cmd, str(lighting), option, str(dependency)]) == 2
    assert dependency.read_text() == DRIVER


def test_systemc_bad_binding_and_wrong_logic_are_not_certified(tmp_path):
    model = load(APB)
    (file,) = emit(model, tmp_path, target="systemc")
    text = file.read_text()
    original = "u_peripheral.i_paddr(w_controller_paddr);"
    assert original in text
    file.write_text(text.replace(original, "u_peripheral.i_paddr(w_controller_pwdata);"))
    with pytest.raises(SpecError, match="u_peripheral.i_paddr"):
        prove_systemc(model, file)
    file.write_text(text.replace("o_paddr.write(v_paddr);", "o_paddr.write(v_pwdata);"))
    assert prove_systemc(model, file).status == "different"
    # A mutated child can introduce a feedback loop after elaboration.
    file.write_text(text.replace("o_psel.write(v_psel);", "o_psel.write(v_pready);"))
    with pytest.raises(SpecError, match="combinational cycle in SystemC"):
        prove_systemc(model, file)


def test_real_apb_system_simulation(tmp_path, simulator):
    assert (
        main(
            [
                "dv",
                str(APB),
                "--trace",
                str(APB.with_suffix(".jsonl")),
                "--strict",
                "--run",
                simulator,
                "-o",
                str(tmp_path),
            ]
        )
        == 0
    )
    report = json.loads((tmp_path / "ApbSubsystem.dv.json").read_text())
    assert report["cycles"] == 29 and report["status"] == "passed"
    assert len(report["coverage"]) == 32
    assert all(case["hits"] for case in report["coverage"])


def test_checked_expansion_artifact():
    assert (
        expand(APB.read_text(), base_dir=APB.parent)
        == Path("examples/apb/output/APB_system.expanded.english").read_text()
    )


def test_high_level_specs_can_also_declare_interfaces():
    source = FETCH.read_text()
    doc = compile_document(
        source
        + "The redirect interface carries whether a redirect is active and the target address.",
        base_dir=FETCH.parent,
    )
    assert doc.model.interfaces["redirect"] == ("redirect_is_active", "target_address")
    assert compile_text(doc.expanded).interfaces == doc.model.interfaces


def test_verified_build_refuses_a_changed_child(tmp_path, lighting, monkeypatch):
    from plainstep import verified

    original = verified.prove_python

    def change(*args, **kwargs):
        result = original(*args, **kwargs)
        write(tmp_path / "ip/driver.english", DRIVER + "# changed\n")
        return result

    monkeypatch.setattr(verified, "prove_python", change)
    out = tmp_path / "last-good"
    assert main(["compile", str(lighting), "--target", "python", "--verified", "-o", str(out)]) == 2
    assert not out.exists()


def test_exposed_bundle_survives_the_next_level_and_inline_expansion():
    spec = """This specification describes a board.
Include "APB_system.english" as a subsystem.
The system contains a subsystem called bus.
All components share the same clock and reset.
Expose the request interface of the bus.
Expose the wait control interface of the bus.
Expose the control register of the bus.
Expose the scratch register of the bus.
Whenever the response is an error, the scratch register must equal the scratch register.
"""
    doc = compile_document(spec, base_dir=APB.parent)
    model = doc.model
    assert set(model.interfaces) == {"request", "wait_control"}
    assert model.interfaces == compile_text(doc.expanded).interfaces
    assert len(model.to_dict()["components"]) == 3
    assert len(model.to_dict()["components"][-1]["instances"]) == 2
    assert len(doc.dependencies) == 3
    assert challenge(model).status == "unique"
    with pytest.raises(SpecError, match="is private"):
        compile_text(spec + "Expose the controller phase of the bus.", base_dir=APB.parent)


def test_component_names_and_filenames_have_different_matching_rules(lighting, tmp_path):
    spaced = tmp_path / "ip/separate  file.english"
    spaced.write_text(DRIVER)
    write(tmp_path / "ip/separate file.english", "This is the wrong file.")
    doc = compile_document(LINK.replace("driver.english", spaced.name), base_dir=tmp_path)
    assert spaced.resolve() in doc.dependencies
    assert not doc.model.assumptions


def test_reject_mismatched_whether_and_malformed_pin_quotes(lighting, tmp_path):
    with pytest.raises(SpecError, match="Boolean port"):
        compile_text(
            (APB.parent / "APB_master.english")
            .read_text()
            .replace("PWRITE, PADDR", "PWRITE, whether PADDR")
        )
    with pytest.raises(SpecError, match="Boolean pin"):
        compile_text(
            APB.read_text().replace(
                "Expose the control register", "Expose whether the control register"
            ),
            base_dir=APB.parent,
        )
    with pytest.raises(SpecError, match="matching double quotes"):
        compile_text(LINK.replace('"the room is bright"', '"the room is bright'), base_dir=tmp_path)


def test_certified_preferences_follow_a_child_across_a_wire(tmp_path):
    from plainstep.challenge import challenge_document

    shutil.copy(Path("examples/issue/src/issue.english"), tmp_path)
    write(
        tmp_path / "monitor.english",
        """This specification describes an issue monitor.
The system observes the issue count as a two-bit unsigned number.
The system reports whether the pipeline is busy.
The pipeline is busy exactly when the issue count is not zero.
Require (the pipeline is busy) is (the issue count is not zero).
""",
    )
    root = write(
        tmp_path / "stage.english",
        """This specification describes a dispatch stage.
Include "issue.english" as the issue controller.
Include "monitor.english".
The system contains an issue controller called scheduler.
The system contains a monitor called display.
Connect the issue count of the scheduler to the issue count of the display.
Expose the ready count of the scheduler.
Expose the space available of the scheduler.
Expose "a redirect is active" of the scheduler.
Expose "the pipeline is busy" of the display.
""",
    )
    doc = compile_document(root.read_text(), base_dir=tmp_path, include_certificate=True)
    assert doc.policy_symbols == ("scheduler_issue_count",)
    assert doc.certificate and "Maximize the issue count" in doc.synthesis
    assert challenge_document(doc).status == "unique"
    assert challenge_document(doc, requirements_only=True).status == "gap"
    out = tmp_path / "release"
    assert (
        main(
            [
                "compile",
                str(root),
                "--target",
                "python",
                "--verified",
                "--challenge",
                "-o",
                str(out),
            ]
        )
        == 0
    )
    assert (out / "DispatchStage.policy.smt2").read_text()
    review = (out / "DispatchStage.review.html").read_text()
    assert "scheduler.issue_count" in review and "Maximize the issue count" in review
    # A certified producer may not conceal an unconstrained receiver.
    monitor = tmp_path / "monitor.english"
    monitor.write_text(monitor.read_text().split("Require")[0])
    assert main(["check", str(root)]) == 1
    # Even an independent child tie blocks a build that requires no ties.
    issue = tmp_path / "issue.english"
    issue.write_text(issue.read_text().replace("Maximize the issue count.", ""))
    assert main(["compile", str(root), "--no-ties", "-o", str(out)]) == 1


def test_register_invariant_and_environment_boundary(lighting, tmp_path):
    with pytest.raises(SpecError, match="only public inputs"):
        compile_text(LINK + "Assume that the room is dark.", base_dir=tmp_path)
    source = APB.read_text() + "\nAt all times, the control register must not exceed 4294967295.\n"
    doc = compile_document(source, base_dir=APB.parent)
    assert challenge(doc.model).status == "unique"
