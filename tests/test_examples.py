"""Keep copied example projects usable without the rest of the gallery."""

import re
import shutil
import sys
from pathlib import Path

import pytest

from tools import example_outputs


@pytest.mark.parametrize("name", example_outputs.RECIPES)
def test_published_files_rebuild_from_src_alone(name, tmp_path, monkeypatch):
    if name == "level_bridge" and not (
        shutil.which("yosys")
        or shutil.which("yowasp-yosys")
        or shutil.which("yowasp-yosys", path=str(Path(sys.executable).parent))
    ):
        pytest.skip("requires Yosys or the rtl extra")

    original = example_outputs.ROOT / name
    copy = tmp_path / name
    shutil.copytree(original / "src", copy / "src")
    monkeypatch.setattr(example_outputs, "ROOT", tmp_path)

    created = example_outputs.rebuild(name, write=True)
    assert created
    for path in created:
        expected = original / "output" / path.relative_to(copy / "output")
        assert path.read_bytes() == expected.read_bytes(), expected


def test_output_check_is_read_only_and_refresh_is_selective(tmp_path, monkeypatch):
    project = tmp_path / "pipeline"
    shutil.copytree(example_outputs.ROOT / "pipeline", project)
    monkeypatch.setattr(example_outputs, "ROOT", tmp_path)
    output = project / "output"
    changed = output / "AccumulatorCpu.v"
    missing = output / "TinyPipeline.v"
    extra = output / "my_notes.txt"
    changed.write_text("stale")
    missing.unlink()
    extra.write_text("keep")

    assert set(example_outputs.rebuild("pipeline")) == {changed, missing}
    assert changed.read_text() == "stale" and not missing.exists()
    assert set(example_outputs.rebuild("pipeline", write=True)) == {changed, missing}
    assert not example_outputs.rebuild("pipeline")
    assert extra.read_text() == "keep"


def test_example_index_and_documented_paths():
    root = example_outputs.ROOT
    index = (root / "README.md").read_text()
    for project in example_outputs.RECIPES:
        assert f"]({project}/)" in index
        assert (root / project / "src").is_dir()
        assert (root / project / "output").is_dir()

    # Include both relative README links and the public links in the slides.
    for file in [Path("README.md"), *Path("docs").rglob("*.md"), *root.rglob("*.md")]:
        for link in re.findall(r"\]\(([^)#]+)", file.read_text()):
            if "://" not in link and (file.is_relative_to(root) or "examples/" in link):
                assert (file.parent / link).exists(), (file, link)
    slides = Path("docs/index.html").read_text()
    for target in re.findall(r'/Plainstep/(?:blob|tree)/main/examples/([^"#]+)', slides):
        assert (root / target).exists(), target
