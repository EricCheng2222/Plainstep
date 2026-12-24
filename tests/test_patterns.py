"""Project-local grammars, parameter checks, arbitrary wiring and proof boundaries."""

import json
import shutil
import subprocess
from hashlib import sha256

import pytest

from plainstep import SpecError, compile_document, compile_text, load
from plainstep.cli import main
from plainstep.proof import prove
from plainstep.runtime import Machine

RELAY = """This specification describes a relay.
The system observes the incoming word as an eight-bit unsigned number.
The system reports the outgoing word as an eight-bit unsigned number.
The outgoing word equals the incoming word.
The outgoing word must equal the incoming word.
"""

CHAIN = """This specification describes a chain.
Include "relay.english".
The system contains three relays called head, middle, and tail.
For each adjacent pair of relays, connect the outgoing word of the first relay to the incoming word of the second relay.
Expose the incoming word of the head.
Expose the outgoing word of the tail.
The outgoing word must equal the incoming word.
"""

RULES = """This pattern defines behavior.
Read "Allow {limit:1..20} visits for each {role:name}".
Read "Record the {role} using {width:1..16} bits".
The expansion follows.
Check {bits(limit) <= width} or report "limit does not fit".
The system observes the {role} as {word(width)}.
The system reports whether the visit is allowed.
The visit is allowed exactly when the {role} is less than {limit}.
Require (the visit is allowed) is (the {role} is at most {limit - 1}).
"""

SPEC = """This specification describes an admission policy.
Use "rules.english" for this behavior.
Allow eight visits for each customer.
Record the customer using four bits.
Show an example where the visit is allowed.
"""


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_project_defines_new_sentences_and_preserves_input_hashes(tmp_path):
    pattern = write(tmp_path / "rules.english", RULES)
    source = write(tmp_path / "policy.english", SPEC)
    document = compile_document(SPEC, base_dir=tmp_path)
    assert document.dependencies == {pattern.resolve(): sha256(pattern.read_bytes()).hexdigest()}
    assert "Allow eight" not in document.expanded and "Use " not in document.expanded
    assert compile_document(document.expanded).expanded == document.expanded
    assert prove(document.model).status == "proved"
    machine = Machine(load(source))
    assert [machine.step({"customer": i}).outputs["visit_is_allowed"] for i in range(16)] == [
        True
    ] * 8 + [False] * 8
    write(pattern, RULES + "# updated")
    with pytest.raises(SpecError, match="changed during verification"):
        document.check_dependencies()
    with pytest.raises(SpecError, match="base_dir"):
        compile_text(SPEC)
    with pytest.raises(SpecError, match="unrecognized sentence"):
        compile_text(SPEC.replace('Use "rules.english" for this behavior.', ""))


@pytest.mark.parametrize(
    "old,new,reason",
    [
        ("eight visits", "twenty-one visits", "from 1 to 20"),
        ("the customer", "the vendor", "expected"),
        ("four bits", "two bits", "limit does not fit"),
        ("Allow eight", "Maybe allow eight", "expected"),
        ("Show an example where the visit is allowed", "Always accept customers", "no rule"),
    ],
)
def test_pattern_rejects_ambiguous_or_out_of_domain_inputs(tmp_path, old, new, reason):
    write(tmp_path / "rules.english", RULES)
    with pytest.raises(SpecError, match=reason):
        compile_document(SPEC.replace(old, new), base_dir=tmp_path)


def test_overlapping_user_defined_verbs_are_never_resolved_by_file_order(tmp_path):
    rules = RULES.replace(
        "The expansion follows.",
        """Collect credits from "Give {value:number} credits".
    Collect rewards from "Give {points:number} credits".
    The expansion follows.""",
    )
    write(tmp_path / "rules.english", rules)
    with pytest.raises(SpecError, match="ambiguous sentence"):
        compile_document(SPEC + "Give five credits.", base_dir=tmp_path)


def test_a_single_form_cannot_silently_choose_between_two_splits(tmp_path):
    rules = RULES.replace(
        "The expansion follows.",
        'Collect routes from "Route {origin:phrase} to {destination:phrase}". The expansion follows.',
    )
    write(tmp_path / "rules.english", rules)
    compile_document(SPEC + "Route mail to sales.", base_dir=tmp_path)
    with pytest.raises(SpecError, match="ambiguous value"):
        compile_document(SPEC + "Route mail to sales to support.", base_dir=tmp_path)


@pytest.mark.parametrize(
    "expression",
    [
        "unknown",
        "open('sentinel')",
        "role.upper()",
        "role.__class__",
        "lambda: 1",
        "range(5000)",
        "word(0)",
        "[1, 2][5]",
        "number + 1",
    ],
)
def test_template_expressions_are_data_only(tmp_path, expression):
    write(tmp_path / "rules.english", RULES.replace("{word(width)}", "{" + expression + "}"))
    with pytest.raises(SpecError, match="pattern expression"):
        compile_document(SPEC, base_dir=tmp_path)


def test_sibling_boundary_applies_to_patterns_too(tmp_path):
    write(tmp_path / "rules.english", RULES)
    project = tmp_path / "project"
    project.mkdir()
    with pytest.raises(SpecError, match="escapes the project"):
        compile_text(SPEC.replace("rules.english", "../rules.english"), base_dir=project)


def test_adjacent_pairs_form_a_chain_and_detect_a_feedback_loop(tmp_path):
    write(tmp_path / "relay.english", RELAY)
    document = compile_document(CHAIN, base_dir=tmp_path)
    assert len(list(document.model.connections())) == 2
    assert prove(document.model).status == "proved"
    assert compile_document(document.expanded).expanded == document.expanded
    assert Machine(document.model).step({"incoming_word": 171}).outputs == {"outgoing_word": 171}
    loop = CHAIN.replace(
        "Expose the incoming word of the head.",
        "Connect the outgoing word of the tail to the incoming word of the head.",
    ).replace("The outgoing word must equal the incoming word.", "")
    with pytest.raises(SpecError, match="cycle"):
        compile_document(loop, base_dir=tmp_path)


def test_zip_and_cartesian_product_use_declared_group_order(tmp_path):
    write(tmp_path / "relay.english", RELAY)
    source = """This specification describes parallel relays.
    Include "relay.english" as the sender.
    Include "relay.english" as the receiver.
    The system contains two senders called green and red.
    The system contains two receivers called yellow and blue.
    For each sender, expose the incoming word of that sender as that sender input.
    For each receiver, expose the outgoing word of that receiver as that receiver result.
    For each sender and receiver in order, connect the outgoing word of that sender to the incoming word of that receiver.
    For each sender and receiver, require [outgoing word of that sender] is [incoming word of that sender] or [incoming word of that receiver] is zero.
    """
    model = compile_text(source, base_dir=tmp_path)
    assert len(model.checks) == 8
    assert Machine(model).step({"green_input": 1, "red_input": 2}).outputs == {
        "yellow_result": 1,
        "blue_result": 2,
    }
    with pytest.raises(SpecError, match="equal sizes"):
        compile_text(
            source.replace(
                "two senders called green and red", "three senders called green, gold, and red"
            ),
            base_dir=tmp_path,
        )
    with pytest.raises(SpecError, match="multiple drivers"):
        compile_text(
            source.replace("in order, connect", ", connect").replace("receiver ,", "receiver,"),
            base_dir=tmp_path,
        )


@pytest.mark.parametrize("order,count", [("", 3), ("ordered ", 6), ("adjacent ", 2)])
def test_each_pair_has_a_defined_cardinality(tmp_path, order, count):
    write(tmp_path / "relay.english", RELAY)
    extra = f"For each {order}pair of relays, require [outgoing word of the first relay] is [outgoing word of the second relay]."
    doc = compile_document(CHAIN + extra, base_dir=tmp_path)
    assert len(doc.model.checks) == 4 + count


def test_two_named_connections_can_use_the_same_new_definition(tmp_path):
    write(tmp_path / "relay.english", RELAY)
    pattern = write(
        tmp_path / "patterns/identity.english",
        """This pattern connects one origin to many recipients.
    The expansion follows.
    For each x in {recipients}.
        Connect the outgoing word of the {origin} to the incoming word of the {x}.
    End for.
    Check the connections with arbitrary outputs from {origin}.
    For each x in {recipients}.
        Require [outgoing word of the {origin}] is [incoming word of the {x}].
    End for.
    End of connection checks.
    """,
    )
    source = CHAIN.replace(
        next(line for line in CHAIN.splitlines() if line.startswith("For each")),
        "Connect the head to the middle through an identity. Connect the middle to the tail through an identity.",
    )
    doc = compile_document(source, base_dir=tmp_path)
    assert len(doc.model.connection_checks) == 2
    assert pattern.resolve() in doc.dependencies
    assert prove(doc.model).connections.status == "proved"
    with pytest.raises(SpecError, match="unknown connection pattern"):
        compile_text(source.replace("an identity", "a nonexistent pattern"), base_dir=tmp_path)


def test_wrong_wire_hidden_by_equivalent_producers_fails_at_an_open_boundary(tmp_path):
    write(tmp_path / "relay.english", RELAY)
    write(
        tmp_path / "source.english",
        """This specification describes a source.
    The system observes the number as an eight-bit unsigned number.
    The system reports the original as an eight-bit unsigned number.
    The system reports the copy as an eight-bit unsigned number.
    The original equals the number.
    The copy equals the number.
    The original must equal the number.
    The copy must equal the number.
    """,
    )
    base = """This specification describes a link.
    The system contains a source called sender.
    The system contains a relay called receiver.
    Expose the number of the sender.
    Expose the outgoing word of the receiver.
    Connect the copy of the sender to the incoming word of the receiver.
    """
    claim = "Require [the original of the sender] is [the incoming word of the receiver]."
    assert prove(compile_text(base + claim, base_dir=tmp_path)).status == "proved"
    checked = (
        base
        + "Check the connections with arbitrary outputs from sender. "
        + claim
        + " End of connection checks."
    )
    bad = write(tmp_path / "link.english", checked)
    result = prove(load(bad))
    assert result.status == "different" and not result.counterexample
    assert "original" in result.connections.detail
    out = tmp_path / "out"
    assert main(["compile", str(bad), "--verified", "--target", "json", "-o", str(out)]) == 1
    assert main(["compile", str(bad), "--target", "python", "-o", str(out)]) == 1
    assert not out.exists()
    write(bad, checked.replace("Connect the copy", "Connect the original"))
    comparison = tmp_path / "model.smt2"
    assert main(["prove", str(bad), "--smt2", str(comparison)]) == 0
    assert "Connection mismatch" in comparison.read_text()
    if shutil.which("z3"):
        assert subprocess.check_output(["z3", comparison], text=True).splitlines()[-1] == "unsat"
    # Reusing the link at another level must retain its independent check.
    wrapper = write(
        tmp_path / "wrapper.english",
        """This specification describes a wrapper.
    The system contains a link called child.
    Expose the number of the child.
    Expose the outgoing word of the child.
    """,
    )
    assert prove(load(wrapper)).connections.status == "proved"
    assert main(["compile", str(wrapper), "--verified", "--target", "json", "-o", str(out)]) == 0
    manifest = json.loads((out / "Wrapper.proof.json").read_text())
    assert "Wrapper.connections.smt2" in manifest["sha256"]
    write(bad, checked)
    assert prove(load(wrapper)).status == "different"


@pytest.mark.parametrize("many", [False, True])
def test_group_sources_and_destinations_have_no_implicit_arbitration(tmp_path, many):
    write(tmp_path / "relay.english", RELAY)
    source = """This specification describes a reduction.
    Include "relay.english" as the source.
    Include "relay.english" as the receiver.
    The system contains two sources called alpha and beta.
    For each source, expose the incoming word of that source as that source value.
    """
    if many:
        source += """The system contains two receivers called east and west.
        Connect all two sources to all two receivers through an addition.
        For each receiver, expose the outgoing word of that receiver as that receiver total."""
    else:
        source += """The system contains a receiver called east.
        Connect all two sources to the east through an addition.
        Expose the outgoing word of the east as east total."""
    body = """This pattern connects many senders to many recipients.
    Let width be the width of "outgoing word" of each sender.
    The expansion follows.
    The system contains a reducer called joint.
    For each s in {senders}.
        Connect the outgoing word of the {s} to "{s} contribution" of the joint.
    End for.
    For each r in {recipients}.
        Connect the total of the joint to the incoming word of the {r}.
    End for.
    Check the connections with arbitrary outputs from {list_of(senders)}.
    Let expected be {join(' plus ', ['[outgoing word of the ' + s + ']' for s in senders])}.
    For each r in {recipients}.
        Require [incoming word of the {r}] is {expected}.
    End for.
    End of connection checks.
    The definition of the reducer follows.
    This specification describes a reducer.
    For each s in {senders}.
        The system observes {s} contribution as {word(width)}.
    End for.
    The system reports the total as {word(width)}.
    The total equals {join(' plus ', [s + ' contribution' for s in senders])}.
    End of definition."""
    if not many:
        body = body.replace("to many recipients", "to one recipient").replace(
            "{recipients}", "{[recipient]}"
        )
    write(tmp_path / "patterns/addition.english", body)
    model = compile_text(source, base_dir=tmp_path)
    assert prove(model).connections.status == "proved"
    outputs = Machine(model).step({"alpha_value": 250, "beta_value": 17}).outputs
    assert outputs == ({"east_total": 11, "west_total": 11} if many else {"east_total": 11})
