import json

import pytest

from plainstep import SpecError, compile_text, load
from plainstep.runtime import Machine, replay


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("input bad is unsigned 0.", "integer"),
        ("input bad is unsigned 257.", "integer"),
        ("state n is unsigned 2 initially 4.", "not a value"),
        ("state n is boolean initially 1.", "not a value"),
        ("state phase is Color initially red.", "previously declared"),
        ("type T is one of red.", "two members"),
        ("type T is one of red, red.", "already declared"),
        ("input a is boolean. input a is boolean.", "already declared"),
        ("output a is boolean.", "missing 'emit"),
        ("emit a as true.", "declare output"),
        ("state n is boolean initially true.", "missing update"),
        (
            "state n is boolean initially true. update n to n. update n to false.",
            "multiple updates",
        ),
        ("state n is boolean initially false. update n: when n, keep.", "otherwise"),
        ("input t is boolean. update t to false.", "only state"),
        ("output a is boolean. emit a as true. emit a as false.", "multiple definitions"),
        ("output a is boolean. emit a as a.", "cycle"),
        ("let a be b. let b be c. let c be a.", "a -> b -> c -> a"),
        ("output a is boolean. emit a as unknown.", "unknown name"),
        ("output a is boolean. emit a as 0.", "does not fit"),
        ("input n is unsigned 2. output a is unsigned 3. emit a as n.", "expected unsigned 3"),
        ("input n is unsigned 2. output a is boolean. emit a as n < 4.", "does not fit"),
        ("let a be 5.", "needs a width"),
        ("let a be 0. let b be a plus 2.", "needs a width"),
        ("let a be false < true.", "unsigned operand"),
        ("let a be false plus true.", "unsigned operand"),
        ("let a be false and 1.", "does not fit"),
        ("let a be 1 < 2 < 3.", "two comparisons"),
        ("let a be next missing.", "state name"),
        ("input a is unsigned 3. let b be bit 3 of a.", "outside"),
        ("input a is unsigned 129. let b be concat(a, a).", "256 bits"),
        (
            "type T is one of red, blue. type U is one of low, high. let a be red is low.",
            "expected T",
        ),
        ('let x be true. cover "a" when x. cover "a" when x.', "duplicate claim"),
        (
            'state n is boolean initially true. update n to n. let b be n. assume "x" that b.',
            "only on inputs",
        ),
        ('input n is boolean. let p be n. invariant "x" that p.', "only on state"),
        ('require "x" when true then true within 0 steps.', "integer"),
        ('require "x" when true then next x within 1 step.', "state name"),
        ('intent "".', "cannot be empty"),
        ('intent "never closed', "unterminated string"),
        ("please turn on.", "unknown sentence"),
        ("input n is boolean", "expected '.'"),
        ("input n is boolean. @", "unexpected character"),
        ("input n is boolean.", "state or output"),
    ],
)
def test_rejected(body, message):
    with pytest.raises(SpecError) as error:
        compile_text("spec Test. " + body)
    assert message in str(error.value)


def test_error_location_suggestion():
    source = "spec T.\ninput green is boolean.\noutput lit is boolean.\nemit lit as gren."
    with pytest.raises(SpecError) as err:
        compile_text(source)
    diagnostic = err.value.diagnostic("bad.pspec", source)
    assert "bad.pspec:4:13" in diagnostic
    assert "Did you mean 'green'?" in diagnostic
    assert diagnostic.endswith("              ^")


def test_priority_forward_dependencies_parallel_updates():
    model = compile_text("""
    spec Swap.
    intent "Test # marks and \\"quotes\\"".  # this comment is skipped
    input move is boolean.
    state x is unsigned 4 initially 2.
    state y is unsigned 4 initially 9.
    output diff is unsigned 4.
    emit diff as delta.
    let delta be y minus x.
    update x:
        when move, use y.
        when true, use 0.
        otherwise, keep.
    update y to x.
    """)
    assert [e.name for e in model.equations] == ["delta", "diff"]
    machine = Machine(model)
    f = machine.step({"move": True})
    assert f.outputs == {"diff": 7}
    assert f.next == {"x": 9, "y": 2}
    assert machine.step({"move": False}).outputs == {"diff": 9}
    assert machine.state == {"x": 0, "y": 9}
    assert json.loads(json.dumps(model.to_dict()))["format"] == "plainstep/1"


def test_width_order_and_precedence():
    m = compile_text("""
    spec Expressions.
    input x is unsigned 3.
    output ok is boolean.
    output wide is unsigned 6.
    let n be resize(1, 3).
    let wrapped be x plus 2 times n.
    emit ok as not x is 0 and bit 0 of x or false.
    emit wide as if ok then concat(~x, wrapped) else resize(x, 6).
    require "law" that x is at least 0 and x is at most 7.
    """)
    machine = Machine(m)
    for i in range(8):
        f = machine.step({"x": i})
        assert f.outputs["ok"] is bool(i & 1)
        assert f.outputs["wide"] == ((7 - i) * 8 + (i + 2) % 8 if i & 1 else i)
        assert not f.failures


@pytest.mark.parametrize(
    "bad", [{"increment": 1}, {}, {"increment": None}, {"increment": False, "a": 1}, []]
)
def test_exact_input_shape(bad):
    with pytest.raises(SpecError):
        Machine(load("examples/overflow/src/overflow.pspec")).step(bad)


def test_rejected_assumption_does_not_advance():
    machine = Machine(load("examples/counter/src/counter.pspec"))
    with pytest.raises(SpecError, match="One event"):
        machine.step({"arrive": True, "depart": True})
    assert machine.state == {"count": 0}
    assert machine.index == 0


@pytest.mark.parametrize(
    "line",
    [
        "{}",
        "invalid",
        "[]",
        "",
        '{"inputs":{"increment":true,"increment":false}}',
        '{"inputs":{"increment":true},"outputs":{"reading":true}}',
        '{"inputs":{"increment":true},"next":{"count":2}}',
        '{"inputs":{"increment":true},"step":true}',
        '{"inputs":{"increment":true},"outputs":{"reading":1}}',
        '{"inputs":{"increment":true},"unknown":1}',
    ],
)
def test_trace_rejects_malformed_or_incorrect_observations(line):
    with pytest.raises(SpecError):
        list(replay(load("examples/overflow/src/overflow.pspec"), [line]))


def test_trace_roundtrip_and_replacement():
    model = load("examples/buffer/src/buffer.pspec")
    with open("examples/buffer/src/compact.jsonl") as stream:
        frames = list(replay(model, stream))
    assert frames[2].outputs["payload"] == 42
    assert frames[2].next["saved"] == 91
    assert frames == list(replay(model, map(lambda f: json.dumps(f.to_dict()), frames)))
