import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from plainstep import SpecError, compile_text, load
from plainstep.cli import main
from plainstep.codegen import emit
from plainstep.compare import compare_c
from plainstep.runtime import replay

pytestmark = pytest.mark.skipif(not shutil.which("cc"), reason="requires a C11 compiler")


def test_checked_in_example_matches_generator(tmp_path):
    paths = emit(load("examples/counter/src/counter.english"), tmp_path, target="c")
    for generated in paths:
        assert (
            generated.read_text() == (Path("examples/counter/output") / generated.name).read_text()
        )


def build(model, folder, custom=None):
    header, source, driver = emit(model, folder, target="c")
    if custom:
        driver.write_text(custom.strip() + "\n")
    exe = folder / "runner"
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-pedantic",
            "-Werror",
            source,
            driver,
            "-o",
            exe,
        ],
        check=True,
    )
    return exe


@pytest.mark.parametrize(
    "name", ["buffer", "crossing", "counter", "overflow", "incomplete", "publication"]
)
def test_compiled_english(name, tmp_path):
    m = load(f"examples/{name}/src/{name}.english")
    exe = build(m, tmp_path)
    source = tmp_path / f"{m.name}.c"
    comparison = compare_c(m, source)
    assert comparison.status == "exhaustive", comparison.detail
    if name == "counter":
        assert "48 legal" in comparison.detail and "16 disallowed" in comparison.detail
    if name == "buffer":
        data = "1 0 42\n1 0 91\n1 1 91\n0 1 0\n"
        proc = subprocess.run([exe], input=data, text=True, capture_output=True, check=True)
        expected = list(
            replay(m, Path("examples/buffer/src/buffer.jsonl").read_text().splitlines())
        )
        assert list(replay(m, proc.stdout.splitlines())) == expected


def test_handwritten_c_and_cli(tmp_path):
    assert (
        main(
            [
                "compare-c",
                "examples/buffer/src/buffer.english",
                "examples/buffer/src/implementations/buffer.c",
            ]
        )
        == 0
    )
    spec = "examples/counter/src/counter.english"
    assert main(["compile", spec, "--target", "c", "-o", str(tmp_path)]) == 0
    assert {p.name for p in tmp_path.iterdir()} == {
        "VisitorCounter.h",
        "VisitorCounter.c",
        "VisitorCounter_main.c",
    }
    c = tmp_path / "VisitorCounter.c"
    report = tmp_path / "report.html"
    assert main(["prove", spec, "--c", str(c), "--report", str(report)]) == 0
    assert "48 legal" in report.read_text()
    assert main(["compare-c", spec, str(c), "--limit", "1"]) == 1
    assert main(["compare-c", spec, str(c), "--cc", "missing-compiler-name"]) == 2
    original = c.read_text()
    c.write_text(
        original.replace(
            "result.o_displayed_count = v_displayed_count;", "result.o_displayed_count = 0;"
        )
    )
    assert main(["prove", spec, "--c", str(c), "--report", str(report)]) == 1
    assert "DIFFERENT" in report.read_text()
    c.write_text(
        original.replace(
            "state.s_number_of_visitors = UINT64_C(0)", "state.s_number_of_visitors = UINT64_C(1)"
        )
    )
    assert "reset expected" in compare_c(load(spec), c).detail
    c.write_text("this is invalid C")
    with pytest.raises(SpecError, match="compilation failed"):
        compare_c(load(spec), c)


@pytest.mark.parametrize(
    "line", ["1 1", "1", "1 0 0", "2 0", "-1 0", "true 0", "18446744073709551616 0", "9" * 5000]
)
def test_rejects_malformed_rows(line, tmp_path):
    exe = build(load("examples/counter/src/counter.english"), tmp_path)
    p = subprocess.run(
        [exe], input="1 0\n" + line + "\n", capture_output=True, text=True, check=False
    )
    assert p.returncode == 2 and "line 2" in p.stderr
    assert len(p.stdout.splitlines()) == 1


def test_rejection_preserves_destinations_and_allows_inplace_update(tmp_path):
    src = """
    #include "VisitorCounter.h"
    #include <assert.h>
    int main(void) {
        ps_VisitorCounter_State s = ps_VisitorCounter_initial();
        ps_VisitorCounter_Outputs out = { .o_displayed_count = 42 };
        ps_VisitorCounter_Inputs in = { .i_visitor_is_entering = true, .i_visitor_is_leaving = true };
        assert(!ps_VisitorCounter_step(s, in, &out, &s));
        assert(out.o_displayed_count == 42 && s.s_number_of_visitors == 0);
        in.i_visitor_is_leaving = false;
        assert(!ps_VisitorCounter_step(s, in, 0, &s));
        assert(!ps_VisitorCounter_step(s, in, &out, 0));
        assert(ps_VisitorCounter_step(s, in, &out, &s));
        assert(out.o_displayed_count == 0 && s.s_number_of_visitors == 1);
        s.s_number_of_visitors = 16;
        assert(!ps_VisitorCounter_step(s, in, &out, &s));
        assert(out.o_displayed_count == 0 && s.s_number_of_visitors == 16);
        return 0;
    }
    """
    exe = build(load("examples/counter/src/counter.english"), tmp_path, src)
    subprocess.run([exe], check=True)


@pytest.mark.parametrize("width", [1, 4, 31, 32, 63, 64, 65, 95, 96, 127, 128, 129, 192, 255, 256])
def test_words_and_intermediate_truncation(width, tmp_path):
    # Keep the model wide enough to exercise the transition API even at 256 bits.
    maximum = (1 << width) - 1
    m = compile_text(f"""
    spec Arithmetic.
    input x is unsigned {width}.
    input y is unsigned {width}.
    state last is unsigned {width} initially {maximum}.
    output sum is unsigned {width}.
    output diff is unsigned {width}.
    output product is unsigned {width}.
    output combined is unsigned {width}.
    output small is unsigned 5.
    output flag is boolean.
    output ext is unsigned 256.
    emit sum as x plus y.
    emit diff as x minus y.
    emit product as x times y.
    emit combined as ((x | y) & ~x) ^ last.
    emit small as resize(product,5).
    emit flag as (x < y) xor bit {width - 1} of x.
    emit ext as resize(sum,256).
    update last to if x is y then y else combined.
    """)
    exe = build(m, tmp_path)
    rng = random.Random(width)
    values = [0, 1, maximum // 2, maximum - 1, maximum]
    cases = [(x, y) for x in values for y in values]
    cases += [(rng.getrandbits(width), rng.getrandbits(width)) for _ in range(25)]
    data = "".join(f"{x} {y}\n" for x, y in cases)
    result = subprocess.run([exe], input=data, text=True, capture_output=True, check=True)
    frames = list(replay(m, result.stdout.splitlines()))
    assert len(frames) == len(cases)
    for (x, y), frame in zip(cases, frames, strict=True):
        assert frame.inputs == {"x": x, "y": y}
        assert frame.outputs["product"] == x * y & maximum
        assert frame.outputs["ext"] == (x + y) & maximum
    bad = subprocess.run(
        [exe], input=f"{maximum + 1} 0\n", text=True, capture_output=True, check=False
    )
    assert bad.returncode == 2


def test_concat_between_words_and_enum_io(tmp_path):
    model = compile_text("""
    spec Concat.
    type Mode is one of asleep, awake, ready.
    input choice is Mode.
    input x is unsigned 88.
    input y is unsigned 73.
    output packed is unsigned 161.
    output mode is Mode.
    output mixed is unsigned 129.
    emit packed as concat(x,y).
    emit mixed as resize(concat(resize(y,64),x),129).
    emit mode as choice.
    """)
    exe = build(model, tmp_path)
    x, y = 2**87 + 9, 2**73 - 3
    result = subprocess.run([exe], input=f"2 {x} {y}\n", text=True, capture_output=True, check=True)
    row = json.loads(result.stdout)
    assert row["outputs"]["packed"] == (x << 73) | y
    assert row["outputs"]["mode"] == "ready"
    assert len(list(replay(model, [result.stdout]))) == 1
    assert (
        subprocess.run(
            [exe], input="3 1 2\n", text=True, capture_output=True, check=False
        ).returncode
        == 2
    )


def test_no_inputs_wide_output_and_no_outputs(tmp_path):
    m = compile_text("spec Free. state n is unsigned 3 initially 7. update n to n plus 1.")
    exe = build(m, tmp_path)
    result = subprocess.run([exe], input="\n\n", text=True, capture_output=True, check=True)
    assert list(replay(m, result.stdout.splitlines()))[-1].next == {"n": 1}
    assert compare_c(m, tmp_path / "Free.c").status == "exhaustive"
    m = compile_text("spec Wide. output x is unsigned 256. emit x as 100000000000000000000000.")
    build(m, tmp_path)
    assert compare_c(m, tmp_path / "Wide.c").status == "exhaustive"


@pytest.mark.parametrize("name", ["dual_fetch", "dispatch", "equal_share"])
def test_compiled_trace(name, tmp_path):
    model = load(f"examples/{name}/src/{name}.english")
    with open(f"examples/{name}/src/{name}.jsonl") as stream:
        frames = list(replay(model, stream))
    rows = [
        " ".join(str(s.type.encode(frame.inputs[s.name])) for s in model.inputs) for frame in frames
    ]
    runner = build(model, tmp_path)
    proc = subprocess.run(
        [runner], input="\n".join(rows) + "\n", text=True, capture_output=True, check=True
    )
    assert list(replay(model, proc.stdout.splitlines())) == frames
