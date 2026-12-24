"""System-level tests are optional on hosts with just the base package."""

import os
import shutil
from pathlib import Path

import pytest

from plainstep import SpecError
from plainstep.sim import systemc_flags

# Only compiler inputs belong in backend tests. Patterns are dependencies
# and the conflicting arbiter in rejected/ must fail during synthesis.
SOURCES = sorted(
    spec
    for spec in Path("examples").glob("*/src/**/*")
    if spec.suffix in {".english", ".pspec"}
    and not {"patterns", "rejected"}.intersection(spec.parts)
)
POLICIES = ("arbiter", "dispatch", "display", "equal_share", "issue", "reserve", "shipping")


@pytest.fixture(params=SOURCES, ids=str)
def example_spec(request):
    return request.param


@pytest.fixture(params=POLICIES)
def synthesis_spec(request):
    name = request.param
    return Path("examples") / name / "src" / f"{name}.english"


@pytest.fixture(params=["icarus", "verilator", "systemc"])
def simulator(request):
    engine = request.param
    if engine == "systemc":
        try:
            systemc_flags()
        except SpecError as exc:
            if os.environ.get("SYSTEMC_HOME"):
                raise
            pytest.skip(str(exc))
    tools = {
        "icarus": ["iverilog", "vvp"],
        "verilator": ["verilator"],
        "systemc": [os.environ.get("CXX", "c++")],
    }
    for name in tools[engine]:
        if not shutil.which(name):
            pytest.skip(f"requires {name}")
    return engine
