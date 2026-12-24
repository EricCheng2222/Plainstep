import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from plainstep import SpecError, compile_text, load
from plainstep.cli import main
from plainstep.codegen import emit
from plainstep.prove_c import prove_c
from plainstep.prove_python import prove_python

cbmc = pytest.mark.skipif(
    not (shutil.which("cbmc") or shutil.which("cbmc", path=str(Path(sys.executable).parent))),
    reason="requires CBMC",
)
examples = (
    sorted(Path("examples").glob("*.english"))
    + sorted(Path("examples/compact").glob("*.pspec"))
    + sorted(Path("examples/synthesis").glob("*.english"))
    + sorted(Path("examples/software").glob("*.english"))
    + [Path("examples/one_to_four/broadcast/fanout.english")]
)


@pytest.mark.parametrize("path", examples)
def test_generated_python_matches_ir(path, tmp_path):
    model = load(path)
    py = emit(model, tmp_path, target="python")[0]
    assert prove_python(model, py).status == "proved"


@cbmc
@pytest.mark.parametrize("path", examples)
def test_generated_c_matches_ir(path, tmp_path):
    model = load(path)
    c = emit(model, tmp_path, target="c")[1]
    assert prove_c(model, c).status == "proved"


@pytest.mark.parametrize(
    ("old", "new", "error"),
    [
        ("'number_of_visitors': 0", "'number_of_visitors': 1", "reset.number_of_visitors"),
        ("'displayed_count': v_displayed_count", "'displayed_count': 1", "output.displayed_count"),
        ("v_number_of_visitors + 1", "v_number_of_visitors + 2", "next.number_of_visitors"),
        ("if not ((not v_visitor_is_entering)", "if not ((v_visitor_is_entering)", "acceptance"),
        ("v_number_of_visitors < 16", "v_number_of_visitors < 15", "acceptance"),
    ],
)
def test_python_mutations(tmp_path, old, new, error):
    m = load("examples/counter.english")
    py = emit(m, tmp_path, target="python")[0]
    assert old in py.read_text()
    py.write_text(py.read_text().replace(old, new))
    outcome = prove_python(m, py)
    assert outcome.status == "different" and error in outcome.detail


@pytest.mark.parametrize(
    "spec,old,new,error",
    [
        ("ticket_routing", "'billing'", "'general_support'", "output.queue"),
        ("ticket_routing", "'incident_response'", "'billing'", "output.queue"),
        ("room_booking", "('book', 'cancel')", "('book', 'book')", "acceptance"),
        ("room_booking", "v_action == 'book'", "v_action != 'book'", "output.request_succeeds"),
    ],
)
def test_python_choice_mutations(tmp_path, spec, old, new, error):
    model = load(f"examples/software/{spec}.english")
    (py,) = emit(model, tmp_path, target="python")
    assert old in py.read_text()
    py.write_text(py.read_text().replace(old, new))
    outcome = prove_python(model, py)
    assert outcome.status == "different" and error in outcome.detail


def test_python_rejects_side_effects_and_invalid_wrappers_without_execution(tmp_path):
    m = load("examples/buffer.english")
    py = emit(m, tmp_path, target="python")[0]
    original = py.read_text()
    side_effect = tmp_path / "sentinel"
    py.write_text(f"open({str(side_effect)!r}, 'w')\n" + original)
    with pytest.raises(SpecError, match="unsupported"):
        prove_python(m, py)
    assert not side_effect.exists()
    py.write_text(
        original.replace("return _evaluate(state, inputs)", "return _evaluate(inputs, state)")
    )
    with pytest.raises(SpecError, match="wrapper"):
        prove_python(m, py)
    py.write_text(original.replace("def initial", "@custom\ndef initial"))
    with pytest.raises(SpecError, match="unsupported"):
        prove_python(m, py)


def test_exact_integer_intermediate_not_implicitly_wrapped(tmp_path):
    m = compile_text(
        "spec T. input word is unsigned 64. output y is unsigned 64. emit y as word minus 1."
    )
    py = emit(m, tmp_path, target="python")[0]
    assert prove_python(m, py).status == "proved"
    py.write_text(py.read_text().replace(" & 18446744073709551615", ""))
    assert prove_python(m, py).status == "different"


def test_cli_python_queries(tmp_path):
    path = "examples/counter.english"
    py = emit(load(path), tmp_path, target="python")[0]
    smt = tmp_path / "proof.smt2"
    assert main(["prove-python", path, str(py), "--smt2", str(smt)]) == 0
    if shutil.which("z3"):
        assert subprocess.check_output(["z3", smt], text=True).strip() == "unsat"
    assert main(["prove-python", path, str(py), "--smt2", str(py)]) == 2
    py.write_text(py.read_text().replace("v_number_of_visitors < 10", "v_number_of_visitors < 9"))
    assert main(["prove-python", path, str(py), "--smt2", str(smt)]) == 1
    if shutil.which("z3"):
        assert subprocess.check_output(["z3", smt], text=True).strip() == "sat"


def test_infeasible_inputs_cannot_pass(tmp_path):
    m = compile_text('spec F. output y is boolean. emit y as true. assume "none" that false.')
    py, _, _, _, c, *_ = emit(m, tmp_path, target="all")
    assert prove_python(m, py).status == "inconsistent"
    assert prove_c(m, c).status == "inconsistent"


WIDE = """spec Wide.
input word is unsigned 128.
input y is unsigned 128.
output packed is unsigned 256.
output sum is unsigned 128.
output check is boolean.
emit sum as word plus y.
emit packed as concat(word, y).
emit check as (bit 95 of y) xor (resize(sum,8) is 3).
"""


def test_wide_python(tmp_path):
    m = compile_text(WIDE)
    py = emit(m, tmp_path, target="python")[0]
    assert prove_python(m, py).status == "proved"


@cbmc
def test_wide_c(tmp_path):
    m = compile_text(WIDE)
    c = emit(m, tmp_path, target="c")[1]
    assert prove_c(m, c).status == "proved"


@cbmc
@pytest.mark.parametrize(
    ("old", "new", "error"),
    [
        (
            "s_number_of_visitors = UINT64_C(0)",
            "s_number_of_visitors = UINT64_C(1)",
            "reset.number_of_visitors",
        ),
        (
            "result.o_displayed_count = v_displayed_count",
            "result.o_displayed_count = 0",
            "output.displayed_count",
        ),
        (
            "s_number_of_visitors + UINT64_C(1)",
            "s_number_of_visitors + UINT64_C(2)",
            "next.number_of_visitors",
        ),
        ("!inputs.i_visitor_is_entering", "inputs.i_visitor_is_entering", "acceptance"),
    ],
)
def test_c_mutations(tmp_path, old, new, error):
    m = load("examples/counter.english")
    c = emit(m, tmp_path, target="c")[1]
    assert old in c.read_text()
    c.write_text(c.read_text().replace(old, new))
    outcome = prove_c(m, c)
    assert outcome.status == "different" and error in outcome.detail


@cbmc
def test_unwinding_is_not_a_pass(tmp_path):
    m = load("examples/buffer.english")
    c = emit(m, tmp_path, target="c")[1]
    c.write_text(
        c.read_text().replace(
            "*outputs = result;",
            "for (unsigned i=0;i<500;i++) { result.o_outgoing_word ^= i; }\n    *outputs = result;",
        )
    )
    assert prove_c(m, c).status == "unknown"


@cbmc
def test_c_header_and_proof_directive_rejected(tmp_path):
    m = load("examples/counter.english")
    header, c, _ = emit(m, tmp_path, target="c")
    h = header.read_text()
    header.write_text(h.replace("bool", "int"))
    with pytest.raises(SpecError, match="header"):
        prove_c(m, c)
    header.write_text(h)
    c.write_text(c.read_text() + "\nvoid hidden(void) { __CPROVER_assume(0); }\n")
    with pytest.raises(SpecError, match="directives"):
        prove_c(m, c)


@cbmc
def test_combined_report(tmp_path):
    path = "examples/counter.english"
    py, _, _, _, c, *_ = emit(load(path), tmp_path, target="all")
    report = tmp_path / "review.html"
    harness = tmp_path / "obligations.c"
    assert main(["prove-c", path, str(c), "--harness", str(harness)]) == 0
    assert "next.number_of_visitors" in harness.read_text()
    params = [
        "prove",
        path,
        "--strict",
        "--challenge",
        "--formal-python",
        str(py),
        "--formal-c",
        str(c),
        "--report",
        str(report),
    ]
    assert main(params) == 0
    assert all(s in report.read_text() for s in ["CBMC verified", "Z3 verified Python"])
    c.write_text(
        c.read_text().replace(
            "result.o_displayed_count = v_displayed_count", "result.o_displayed_count = 1"
        )
    )
    assert main(params) == 1 and "DIFFERENT" in report.read_text()
