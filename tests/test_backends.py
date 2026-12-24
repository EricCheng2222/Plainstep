import json
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from plainstep import SpecError, compile_text, load
from plainstep.codegen import Verilog, emit
from plainstep.compare import compare_python, compare_verilog
from plainstep.proof import prove
from plainstep.runtime import Machine, replay

HAS_YOSYS = (
    shutil.which("yosys")
    or shutil.which("yowasp-yosys")
    or shutil.which("yowasp-yosys", path=str(Path(sys.executable).parent))
)
rtl = pytest.mark.skipif(not HAS_YOSYS, reason="requires Yosys or the rtl extra")
sim = pytest.mark.skipif(
    not (shutil.which("iverilog") and shutil.which("vvp")), reason="requires Icarus Verilog"
)

BITS = """
spec Bits.
type Choice is one of first, second.
input x is unsigned 3.
input y is unsigned 3.
input choose is Choice.
input b is unsigned 1.
output packed is unsigned 7.
output result is unsigned 3.
output which is Choice.
output flag is boolean.
output borrow is boolean.
let delta be x minus y.
emit result as if choose is first then (~x & y) | (x ^ y) else delta times x.
emit flag as not (bit 1 of delta) xor bit 0 of b.
emit packed as concat(b, concat(resize(result, 3), y)).
emit which as if b is 1 then second else first.
emit borrow as delta > x.
require "unsigned comparison" that borrow is (x < y).
require "complement" that (~x plus x) is 7.
require "bottom bits" that resize(packed, 3) is y.
cover "one-bit enum" when which is first.
"""


@pytest.mark.parametrize("name", ["buffer", "crossing", "counter", "meter", "overflow"])
def test_emitted_files_roundtrip(name, tmp_path):
    model = load(f"examples/{name}/src/{name}.pspec")
    py, v, ir = emit(model, tmp_path)
    assert json.loads(ir.read_text()) == json.loads(json.dumps(model.to_dict()))
    assert f"module ps_{model.name}_step(" in v.read_text()
    assert compare_python(model, py).status == "exhaustive"


def test_python_handwritten_and_failures(tmp_path):
    m = load("examples/buffer/src/buffer.english")
    original = Path("examples/buffer/src/implementations/buffer.py")
    assert compare_python(m, original).status == "exhaustive"
    assert compare_python(m, original, limit=32).status == "unknown"
    mutated = tmp_path / "mutated.py"
    text = original.read_text()
    mutated.write_text(text.replace("full=True", "full=False"))
    diff = compare_python(m, mutated)
    assert diff.status == "different" and "inputs" in diff.detail
    mutated.write_text(text.replace('"stored_word": 0', '"stored_word": 1'))
    assert "reset" in compare_python(m, mutated).detail


def test_generated_python_validates_contract(tmp_path):
    model = load("examples/counter/src/counter.pspec")
    py = runpy.run_path(str(emit(model, tmp_path)[0]))
    with pytest.raises(ValueError, match="assumption"):
        py["step"](py["initial"](), {"arrive": True, "depart": True})
    with pytest.raises(ValueError, match="invalid state"):
        py["step"]({"count": 32}, {"arrive": False, "depart": True})


def test_all_bit_operations(tmp_path):
    model = compile_text(BITS)
    py, _, _ = emit(model, tmp_path)
    assert compare_python(model, py).status == "exhaustive"
    result = prove(model)
    assert result.status == "proved" and not result.missing(model)


@rtl
def test_synthesized_verilog_matches_ir(synthesis_spec, tmp_path):
    model = load(synthesis_spec)
    rtl_file = emit(model, tmp_path, target="verilog")[0]
    assert compare_verilog(model, rtl_file, clocked=bool(model.states)).status == "proved"


@rtl
@pytest.mark.parametrize("name", ["buffer", "crossing", "counter", "bits", "meter"])
def test_verilog_proof(name, tmp_path):
    m = compile_text(BITS) if name == "bits" else load(f"examples/{name}/src/{name}.pspec")
    _, v, _ = emit(m, tmp_path)
    assert compare_verilog(m, v, clocked=bool(m.states)).status == "proved"


@pytest.mark.parametrize("name", ["pipeline", "lanes", "dual_fetch", "accumulator"])
def test_published_rtl_examples(name, tmp_path):
    example = Path("examples") / ("pipeline" if name == "accumulator" else name)
    model = load(example / "src" / f"{name}.english")
    published = example / "output" / f"{model.name}.v"
    generated = emit(model, tmp_path, target="verilog")[0]
    assert generated.read_bytes() == published.read_bytes()
    result = prove(model)
    assert result.status == "proved" and not result.missing(model)
    if HAS_YOSYS:
        assert compare_verilog(model, published, clocked=True).status == "proved"


@pytest.mark.parametrize("name", ["pipeline", "lanes", "dual_fetch", "dispatch", "equal_share"])
def test_example_trace_matches_interpreter_and_generated_python(name, tmp_path):
    model = load(f"examples/{name}/src/{name}.english")
    with open(f"examples/{name}/src/{name}.jsonl") as stream:
        frames = list(replay(model, stream))
    assert frames and not any(frame.failures for frame in frames)
    program = runpy.run_path(str(emit(model, tmp_path, target="python")[0]))
    state = program["initial"]()
    for frame in frames:
        outputs, state = program["step"](state, frame.inputs)
        assert (outputs, state) == (frame.outputs, frame.next)


@rtl
def test_handwritten_verilog_and_faults(tmp_path):
    m = load("examples/buffer/src/buffer.english")
    original = Path("examples/buffer/src/implementations/buffer.v")
    assert compare_verilog(m, original).status == "proved"
    broken = tmp_path / "broken.v"
    broken.write_text(
        original.read_text().replace(
            "!o_sender_can_proceed || i_sender_is_offering_a_word", "i_sender_is_offering_a_word"
        )
    )
    result = compare_verilog(m, broken)
    assert result.status == "different" and "n_buffer_is_full" in result.detail
    design = Verilog(m).source()
    broken.write_text(design.replace("s_stored_word <= 8'd0", "s_stored_word <= 8'd1"))
    result = compare_verilog(m, broken, clocked=True)
    assert result.status == "different" and "stored_word" in result.detail
    broken.write_text(design.replace("posedge", "negedge"))
    with pytest.raises(SpecError, match="rising edge"):
        compare_verilog(m, broken, clocked=True)


@rtl
def test_undefined_rtl_output_rejected(tmp_path):
    m = compile_text("spec A. output b is boolean. emit b as false.")
    path = tmp_path / "bad.v"
    path.write_text("module ps_A_step(output o_b); assign o_b = 1'bx; endmodule")
    with pytest.raises(SpecError, match="undefined"):
        compare_verilog(m, path)


def run_verilog(tmp_path, model, bench):
    _, v, _ = emit(model, tmp_path)
    tb = tmp_path / "testbench.v"
    tb.write_text(bench)
    exe = tmp_path / "simulation"
    subprocess.run(["iverilog", "-g2005", "-Wall", "-s", "tb", "-o", exe, tb, v], check=True)
    return subprocess.run(
        ["vvp", exe], check=True, capture_output=True, text=True
    ).stdout.splitlines()


@sim
def test_clocked_verilog_replays_real_trace(tmp_path):
    m = load("examples/buffer/src/buffer.pspec")
    with open("examples/buffer/src/compact.jsonl") as stream:
        frames = list(replay(m, stream))
    steps = []
    expected = []
    for f in frames:
        i, o = f.inputs, f.outputs
        steps.append(f"""
        offer = {int(i["offer"])}; data = {i["data"]}; accept = {int(i["accept"])};
        #2 $display("%d %d %d %d %d", ready, valid, payload, full, saved);
        #2 clk = 1; #2 clk = 0;""")
        expected.append(
            [int(o["ready"]), int(o["valid"]), o["payload"], int(f.state["full"]), f.state["saved"]]
        )
    bench = (
        """
    module tb;
        reg clk, rst, offer, accept;
        reg [7:0] data;
        wire ready, valid, full;
        wire [7:0] payload, saved;
        ps_Buffer dut(clk, rst, offer, data, accept, ready, valid, payload, full, saved);
        initial begin
            clk=0; rst=1; #2 clk=1; #2 clk=0; rst=0;
    """
        + "\n".join(steps)
        + """
        #2 $display("%d %d", full, saved);
        end
    endmodule
    """
    )
    expected.append([0, 91])
    observed = run_verilog(tmp_path, m, bench)
    assert [list(map(int, row.split())) for row in observed] == expected


@sim
def test_bit_level_simulation(tmp_path):
    m = compile_text(BITS)
    bench = """
    module tb;
        reg [7:0] stim;
        wire [6:0] packed_word;
        wire [2:0] result;
        wire which, flag, borrow;
        integer n;
        ps_Bits dut(stim[7:5], stim[4:2], stim[1], stim[0], packed_word, result, which, flag, borrow);
        initial begin
            for (n=0; n<256; n=n+1) begin
                stim = n;
                #1 $display("%d %d %d %d %d", packed_word, result, which, flag, borrow);
            end
        end
    endmodule
    """
    lines = run_verilog(tmp_path, m, bench)
    assert len(lines) == 256
    machine = Machine(m)
    for n, line in enumerate(lines):
        frame = machine.step(
            {"x": n >> 5, "y": (n >> 2) & 7, "choose": "second" if n & 2 else "first", "b": n & 1}
        )
        assert not frame.failures
        expected = [s.type.encode(frame.outputs[s.name]) for s in m.outputs]
        assert list(map(int, line.split())) == expected


@sim
@pytest.mark.parametrize("name", ["dual_fetch", "dispatch", "equal_share"])
def test_clocked_verilog_against_expected_trace(name, tmp_path):
    model = load(f"examples/{name}/src/{name}.english")
    with open(f"examples/{name}/src/{name}.jsonl") as stream:
        frames = list(replay(model, stream))

    def bits(signals, values):
        return "".join(f"{s.type.encode(values[s.name]):0{s.type.width}b}" for s in signals)

    def bus(prefix, signals):
        return "{" + ", ".join(f"dut.{prefix}_{s.name}" for s in signals) + "}"

    ports = ", ".join(f".i_{s.name}(v_{s.name})" for s in model.inputs)
    bundle = "{" + ", ".join(f"v_{s.name}" for s in model.inputs) + "}"
    bench = [
        "module tb; reg clk, rst;",
        *(f"reg [{s.type.width - 1}:0] v_{s.name};" for s in model.inputs),
        f"ps_{model.name} dut(.clk(clk), .rst(rst), {ports});",
        "initial begin clk=0; rst=1; #1 clk=1; #1 clk=0; rst=0;",
    ]
    expected = []
    for frame in frames:
        inputs = bits(model.inputs, frame.inputs)
        bench += [
            f"{bundle} = {len(inputs)}'b{inputs};",
            f'#1 $display("%b", {bus("o", model.outputs)});',
            f'#1 clk=1; #1 clk=0; $display("%b", {bus("s", model.states)});',
        ]
        expected.extend([bits(model.outputs, frame.outputs), bits(model.states, frame.next)])
    bench.append("end endmodule")
    assert run_verilog(tmp_path, model, "\n".join(bench)) == expected
