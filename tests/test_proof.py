import itertools
import json
import shutil
import subprocess

import pytest

from plainstep import compile_text, load
from plainstep.cli import main
from plainstep.proof import prove
from plainstep.runtime import Machine, replay

RESPONSE = """
spec Service.
input ask is boolean.
input done is boolean.
output busy is boolean.
emit busy as ask and not done.
require "finish" when ask then done within 2 steps.
"""


@pytest.mark.parametrize("name", ["buffer", "counter", "crossing"])
def test_examples_have_witnesses_and_proofs(name):
    model = load(f"examples/{name}/src/{name}.pspec")
    result = prove(model, depth=12)
    assert result.status == "proved"
    assert not result.missing(model)
    for label, frames in result.witnesses.items():
        assert label in frames[-1].hits
        assert frames == list(replay(model, (json.dumps(f.to_dict()) for f in frames)))


def test_shortest_overflow_counterexample():
    model = load("examples/overflow/src/overflow.pspec")
    short = prove(model, depth=3)
    assert short.status == "unknown" and not short.counterexample
    result = prove(model, depth=4)
    assert result.status == "refuted"
    assert [f.next["count"] for f in result.counterexample] == [1, 2, 3, 0]
    assert result.counterexample[-1].failures == ["A full counter stays full"]


def test_unreachable_bad_state_requires_higher_induction_order():
    model = compile_text("""
    spec Trap.
    state n is unsigned 2 initially 0.
    update n to if n is 0 then 0 else 3.
    require "safe" that n is not 3.
    """)
    assert prove(model, depth=1).status == "unknown"
    result = prove(model, depth=2)
    assert (result.status, result.induction) == ("proved", 2)


def test_an_induction_gap_is_not_a_real_counterexample():
    source = """
    spec Trap.
    input advance is boolean.
    state n is unsigned 2 initially 0.
    update n to if n is 1 and advance then 2 else n.
    require "safe" that n is not 2.
    """
    result = prove(compile_text(source))
    assert result.status == "unknown"
    assert not result.counterexample
    stronger = source + 'invariant "reset is preserved" that n is 0.'
    assert prove(compile_text(stronger)).status == "proved"


@pytest.mark.parametrize(("initial", "following"), [(1, 0), (0, 1)])
def test_invariant_checks_both_sides(initial, following):
    model = compile_text(f"""
    spec Bad.
    state n is unsigned 2 initially {initial}.
    update n to {following}.
    invariant "zero" that n is 0.
    """)
    assert prove(model).counterexample[0].failures == ["zero"]


def test_deadlines_overlap_and_are_inclusive():
    model = compile_text(RESPONSE)
    # Compare the monitor with a direct definition over every four-step trace.
    for events in itertools.product((False, True), repeat=8):
        m = Machine(model)
        answers = events[1::2]
        requests = events[0::2]
        for t in range(4):
            f = m.step({"ask": requests[t], "done": answers[t]})
            missed = t >= 2 and requests[t - 2] and not any(answers[t - 2 : t + 1])
            assert bool(f.failures) == missed
    result = prove(model)
    assert result.status == "refuted"
    assert len(result.counterexample) == 3
    assert result.counterexample[0].pending["finish"] == 2
    assert result.counterexample[1].pending["finish"] == 1
    assert result.counterexample[-1].failures == ["finish"]


def test_triggers_are_distinct_from_safety(tmp_path):
    text = """
    spec Impossible.
    input request is boolean.
    output ack is boolean.
    emit ack as false.
    assume "never asked" that not request.
    require "ack on request" when request then ack.
    cover "asked" when request.
    """
    path = tmp_path / "t.pspec"
    path.write_text(text)
    model = load(path)
    result = prove(model)
    assert result.status == "proved"
    assert result.missing(model) == ["ack on request", "asked"]
    assert main(["prove", str(path)]) == 0
    assert main(["prove", str(path), "--strict"]) == 1
    contradictory = compile_text(text + 'assume "always asked" that request.')
    assert prove(contradictory).status == "inconsistent"


def test_model_without_properties_gets_no_proof():
    model = compile_text('spec C. output y is boolean. emit y as true. cover "yes" when y.')
    result = prove(model)
    assert result.status == "no-checks"
    assert result.witnesses["yes"]


def test_enum_encoding_excludes_spare_bits():
    m = compile_text("""
    spec Color.
    type Color is one of red, green, blue.
    input color is Color.
    output c is Color.
    emit c as color.
    require "valid" that c is red or c is green or c is blue.
    """)
    assert prove(m).status == "proved"


@pytest.mark.skipif(not shutil.which("z3"), reason="Z3 CLI not available")
@pytest.mark.parametrize(
    ("name", "expected"), [("buffer", ["sat", "unsat", "unsat"]), ("overflow", ["sat", "sat"])]
)
def test_exported_solver_queries(tmp_path, name, expected):
    output = tmp_path / "proof.smt2"
    prove(load(f"examples/{name}/src/{name}.pspec"), smt2=output)
    proc = subprocess.run(["z3", str(output)], check=True, capture_output=True, text=True)
    assert proc.stdout.splitlines() == expected


def test_review_escapes_untrusted_spec(tmp_path):
    path = tmp_path / "t.pspec"
    path.write_text("""spec X. intent "<img src=x>". output y is boolean.
    emit y as true. require "a.b</script>@@name@@" that y.""")
    report = tmp_path / "review.html"
    assert main(["prove", str(path), "--report", str(report)]) == 0
    html = report.read_text()
    assert "<img" not in html
    assert "a.b&lt;/script&gt;@@name@@" in html
    assert html.count("</script>") == 1
    assert "PROVED" in html
    assert main(["prove", str(path), "--report", str(path)]) == 2


def test_failure_evidence_replays(tmp_path):
    path = "examples/overflow/src/overflow.pspec"
    assert main(["prove", path, "--traces", str(tmp_path)]) == 1
    assert main(["run", path, str(tmp_path / "failure.jsonl")]) == 1
    assert (
        main(["run", "examples/buffer/src/buffer.pspec", "examples/buffer/src/compact.jsonl"]) == 0
    )
