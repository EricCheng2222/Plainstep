import re
from hashlib import sha256
from pathlib import Path

import pytest

from plainstep import compile_text, load
from plainstep.cli import main
from plainstep.codegen import emit
from plainstep.proof import prove


@pytest.mark.parametrize(
    "file", ["README.md", "docs/compact.md", "docs/architecture.md", "docs/synthesis.md"]
)
def test_complete_specifications_in_documentation(file):
    examples = re.findall(r"\x60{3}text\n(.*?)\x60{3}", Path(file).read_text(), re.S)
    assert examples
    for source in examples:
        # Resolve each excerpt in the same project as its full source.
        directory = None
        if "APB" in source:
            directory = "examples/apb/src"
        elif "ordered_stream.english" in source:
            directory = "examples/dual_fetch/src"
        elif "staged_execution.english" in source:
            directory = "examples/pipeline/src"
        model = compile_text(source, base_dir=directory)
        evidence = prove(model, depth=12)
        assert evidence.status == "proved"
        assert not evidence.missing(model)


def test_admission_pattern_in_guide_is_executable(tmp_path):
    blocks = re.findall(r"\x60{3}english\n(.*?)\x60{3}", Path("docs/patterns.md").read_text(), re.S)
    (tmp_path / "rules.english").write_text(blocks[1])
    source = tmp_path / "visits.english"
    source.write_text(blocks[0])
    assert main(["check", str(source), "--strict"]) == 0


def test_report_records_mismatch_even_when_spec_proved(tmp_path, capsys):
    spec = "examples/crossing/src/crossing.english"
    py, _, _ = emit(load(spec), tmp_path)
    report = tmp_path / "proof.html"
    params = ["prove", spec, "--report", str(report), "--python", str(py)]
    assert main(params) == 0
    assert "EXHAUSTIVE" in report.read_text()
    assert sha256(py.read_bytes()).hexdigest() in report.read_text()
    py.write_text(py.read_text().replace("'phase': 'idle'", "'phase': 'walking'"))
    assert main(params) == 1
    assert "DIFFERENT" in report.read_text()
    assert "PROVED" in report.read_text()
    assert "reset expected" in capsys.readouterr().out


def test_report_paths_cannot_overwrite_inputs(tmp_path):
    spec = "examples/crossing/src/crossing.english"
    py, _, _ = emit(load(spec), tmp_path)
    text = py.read_text()
    assert main(["prove", spec, "--python", str(py), "--report", str(py)]) == 2
    assert py.read_text() == text


def test_cli_from_source_to_evidence(tmp_path):
    path = "examples/buffer/src/buffer.english"
    assert main(["check", path]) == 0
    assert main(["compile", path, "-o", str(tmp_path)]) == 0
    assert main(["prove", path, "--strict", "--traces", str(tmp_path)]) == 0
    assert main(["run", path, str(tmp_path / "goal-07.jsonl")]) == 0
    assert main(["run", path, "examples/buffer/src/buffer.jsonl"]) == 0
    assert main(["compare-python", path, str(tmp_path / "OneWordBuffer.py"), "--limit", "1"]) == 1
    assert main(["prove", path, "--clocked"]) == 2
