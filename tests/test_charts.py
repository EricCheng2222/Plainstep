"""Timing diagrams must tell the same story as the interpreter and solver."""

import json
from html.parser import HTMLParser
from io import StringIO
from pathlib import Path

from plainstep import compile_text, load
from plainstep.charts import _editor, scenarios, timing_window
from plainstep.cli import main
from plainstep.proof import prove
from plainstep.runtime import Machine, replay

SPEC = "examples/arbiter/src/arbiter.english"


class Timing(HTMLParser):
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "section" and attrs.get("id") == "timing":
            self.traces = json.loads(attrs["data-traces"])
            self.editor = json.loads(attrs["data-editor"])


def read_chart(path):
    result = Timing()
    result.feed(path.read_text())
    return result


def test_chart_shows_exact_witnesses_and_deadlines_in_review(tmp_path):
    report = tmp_path / "path" / "chart.html"
    assert main(["chart", SPEC, "-o", str(report)]) == 0
    html = report.read_text()
    assert html.count('<figure class="window">') == 2
    assert "t + 1" in html and "At least one response" in html
    assert "Try different inputs" in html
    assert "@@chart" not in html and html.count("</script>") == 1
    chart = read_chart(report)
    model = load(SPEC)
    assert any(case["title"].startswith("Witness") for case in chart.traces)
    for case in chart.traces:
        frames = list(replay(model, StringIO(case["trace"])))
        assert len(frames) == len(case["pending"])
        for row in case["rows"]:
            assert len(row["values"]) == len(frames)
    rows = chart.traces[0]["rows"]
    writer = next(row for row in rows if "writer must be satisfied" in row["label"])
    assert writer["values"] == ["Due 1", "Met", "Due 3", "Met", "Due 5", "Met"]
    assert any(line.endswith("Due at step 1.") for line in chart.traces[0]["pending"][0])
    assert chart.editor and len(chart.editor["options"]) == 4


def test_jump_to_counterexample_and_export_its_failure(tmp_path):
    report = tmp_path / "failed.html"
    assert main(["chart", "examples/overflow/src/overflow.english", "-o", str(report)]) == 1
    case = read_chart(report).traces[0]
    assert case["title"] == "Counterexample" and case["focus"] == 3
    assert any(row["values"][3] == "Failed" for row in case["rows"])
    frames = list(replay(load("examples/overflow/src/overflow.english"), StringIO(case["trace"])))
    assert frames[-1].failures


def test_supplied_trace_is_checked_and_wide_models_remain_viewable(tmp_path):
    report = tmp_path / "replay.html"
    trace = "examples/dual_fetch/src/dual_fetch.jsonl"
    cmd = ["chart", "examples/dual_fetch/src/dual_fetch.english", "--trace", trace]
    assert main([*cmd, "-o", str(report)]) == 0
    chart = read_chart(report)
    assert chart.editor is None
    assert chart.traces[0]["title"] == "Supplied trace"
    assert len(chart.traces[0]["pending"]) == len(Path(trace).read_text().splitlines())
    wrong = tmp_path / "wrong.jsonl"
    wrong.write_text('{"inputs":{},"outputs":{}}\n')
    assert main(["chart", SPEC, "--trace", str(wrong), "-o", str(report)]) == 2
    assert main([*cmd, "-o", trace]) == 2
    assert main(["chart", SPEC, "-o", SPEC]) == 2


def test_dynamic_trace_uses_real_monitor_memory():
    # No design registers. Histories alone distinguish obligation states.
    m = compile_text("""
        spec Pulse.
        input request is boolean. input ack is boolean.
        output done is boolean. emit done as ack.
        require "complete" when request then done within 2 steps.
    """)
    cases = scenarios(m, prove(m))
    ed = _editor(m, cases)
    assert len(ed["transitions"]) == 4
    state = 0
    stream = []
    statuses = []
    for action in [2, 2, 0, 1, 0]:
        edge = ed["transitions"][state][action]
        state = edge["next"]
        stream.append(edge["record"])
        statuses.append(edge["values"][-1])
    frames = list(replay(m, stream))
    assert frames[2].failures == ["complete"] and frames[2].pending == {"complete": 1}
    assert statuses == ["Due 2", "Due 1", "Failed", "Met", "—"]
    assert state == 0


def test_editor_uses_legal_inputs_and_preserves_wide_values():
    m = compile_text("""
        spec Wide.
        input x is unsigned 2. output big is unsigned 256.
        emit big as ~resize(x, 256).
        assume "valid" that x < 3.
        require "set" that bit 255 of big.
    """)
    cases = scenarios(m, prove(m))
    ed = _editor(m, cases)
    assert len(ed["options"]) == 3
    first = ed["transitions"][0][0]
    assert first["values"][1] == str((1 << 256) - 1)
    assert list(replay(m, [first["record"]]))[0].outputs == {"big": (1 << 256) - 1}


def test_large_window_and_state_budget():
    spec = compile_text("""
        spec Large.
        input go is boolean. state count is unsigned 20 initially 0.
        update count to count plus 1.
        require "soon" when go then go within 65535 steps.
    """)
    window = timing_window(spec.monitors[0])
    assert len(window) < 550 and "65,534 intervening" in window and "t + 65535" in window
    machine = Machine(spec)
    assert machine.fork().position() == machine.position()
    # Large state spaces cannot be partially represented as if complete.
    assert _editor(spec, [{"rows": []}]) is None


def test_verified_build_contains_chart_without_network(tmp_path):
    assert main(["compile", SPEC, "--verified", "--target", "python", "-o", str(tmp_path)]) == 0
    report = tmp_path / "FairArbiter.review.html"
    assert read_chart(report).editor
    assert "<script src=" not in report.read_text()


def test_published_demo_and_review_follow_generated_arbiter(tmp_path):
    import runpy

    from plainstep.codegen import emit

    model = load(SPEC)
    step = runpy.run_path(str(emit(model, tmp_path, target="python")[0]))["step"]
    script = Path("docs/slides/deck.js").read_text()
    table, _ = json.JSONDecoder().raw_decode(script.split("const transitions = ", 1)[1])
    chart = read_chart(Path("docs/slides/arbiter-review.html"))
    for old in (0, 1):
        for requests in range(4):
            inputs = {
                "reader_is_waiting": bool(requests & 2),
                "writer_is_waiting": bool(requests & 1),
            }
            output, after = step({"wait_for_the_writer": old}, inputs)
            grant = {"reading": "Read", "writing": "Write", "idle": "Idle"}[output["grant"]]
            assert table[old][requests] == [grant, after["wait_for_the_writer"]]
    assert chart.editor
    for case in chart.traces:
        assert list(replay(model, StringIO(case["trace"])))


def test_published_apb_chart_and_slide_match_the_checked_trace():
    from xml.etree import ElementTree

    model = load("examples/apb/src/APB_master.english")
    chart = read_chart(Path("docs/slides/apb-review.html"))
    cases = [list(replay(model, StringIO(case["trace"]))) for case in chart.traces]
    supplied = Path("examples/apb/src/APB_master.jsonl").read_text()
    assert cases[0] == list(replay(model, StringIO(supplied)))
    assert len(cases[0]) == 29
    html = Path("docs/index.html").read_text()
    start = html.index('<table class="timeline apb-trace"')
    table = ElementTree.fromstring(html[start : html.index("</table>", start) + len("</table>")])
    rows = [[cell.text for cell in row] for row in table.iter("tr")]
    assert rows[0] == ["Trace step", "1", "2", "3", "4", "5", "6"]
    for index, frame in enumerate(cases[0][1:7], 1):
        write = frame.outputs["pwrite"]
        ready = frame.inputs["pready"]
        action = "Wait" if frame.outputs["penable"] else "–"
        if ready:
            action = "Write" if write else "Read"
        assert [row[index] for row in rows[1:]] == [
            frame.state["phase"].title(),
            str(int(write)),
            str(int(ready)),
            action,
        ]
    assert cases[0][6].outputs["read_result"] == 0x12345678
