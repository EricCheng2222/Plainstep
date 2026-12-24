"""System-level tests are optional on hosts with just the base package."""

import os
import shutil

import pytest

from plainstep import SpecError
from plainstep.sim import systemc_flags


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
