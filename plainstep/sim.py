"""Build and run trusted simulation sources in an isolated working directory."""

import os
import re
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from .ir import SpecError


def _tool(name):
    executable = shutil.which(name)
    if not executable:
        raise SpecError(f"cannot find {name!r} on PATH for simulation")
    return str(Path(executable).absolute())


def systemc_flags(home=None):
    """C++17 compile and link flags for a SystemC installation."""
    home = home or os.environ.get("SYSTEMC_HOME")
    if home:
        root = Path(home).resolve()
        lib = next(
            (
                d
                for d in [root / "lib", root / "lib64", *sorted(root.glob("lib-*"))]
                if any(d.glob("libsystemc.*"))
            ),
            None,
        )
        if not (root / "include" / "systemc").is_file() or lib is None:
            raise SpecError(f"missing SystemC headers or library under {root}")
        return [
            "-isystem",
            str(root / "include"),
            "-L",
            str(lib),
            "-Wl,-rpath," + str(lib),
            "-lsystemc",
        ]
    if shutil.which("pkg-config"):
        flags = subprocess.run(
            ["pkg-config", "--cflags", "--libs", "systemc"],
            capture_output=True,
            text=True,
            check=False,
        )
        if flags.returncode == 0:
            return shlex.split(flags.stdout)
    raise SpecError(
        "set SYSTEMC_HOME to a SystemC installation or provide systemc.pc via pkg-config"
    )


def _commands(engine, name, waves, home):
    top = f"ps_{name}_tb"
    rtl = [name + ".v", name + "_monitor.sv", name + "_tb.sv"]
    plusargs = ["+waves"] if waves else []
    if engine == "icarus":
        return (
            [_tool("iverilog"), "-g2012", "-s", top, "-o", "sim", *rtl],
            [_tool("vvp"), "sim", *plusargs],
        )
    if engine == "verilator":
        return (
            [
                _tool("verilator"),
                "--binary",
                "--timing",
                "--timescale",
                "1ns/1ps",
                "--top-module",
                top,
                "-Wno-fatal",
                "-j",
                "2",
                *(["--trace"] if waves else []),
                *rtl,
            ],
            ["./obj_dir/V" + top, *plusargs],
        )
    if engine != "systemc":
        raise SpecError(f"unknown simulator {engine}")
    return (
        [
            _tool(os.environ.get("CXX", "c++")),
            "-std=c++17",
            name + "_tb.cpp",
            *systemc_flags(home),
            "-pthread",
            "-o",
            "sim",
        ],
        ["./sim", *(["--waves"] if waves else [])],
    )


def observed_hits(log, name):
    """Read one named monitor's counters, including goals with zero hits."""
    hits = re.findall(rf"^PLAINSTEP HIT {re.escape(name)} (\d+) (\d+)$", log, re.M)
    observed = {int(i): int(n) for i, n in hits}
    if len(observed) != len(hits):
        raise SpecError(f"duplicate monitor counts for {name}")
    return observed


def simulate(engine, model, files, count, coverage, *, waves=False, home=None, timeout=120):
    """Require a complete scoreboard run. A simulator that exits early cannot pass."""
    name = model.name
    status = {"status": "error"}
    log = ""
    generated = {}
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        for file, data in files.items():
            (folder / file).write_bytes(data)
        try:
            build, run = _commands(engine, name, waves, home)
            for phase, command in (("compile", build), ("simulate", run)):
                proc = subprocess.run(
                    command,
                    cwd=folder,
                    capture_output=True,
                    text=True,
                    errors="replace",
                    check=False,
                    timeout=timeout,
                    stdin=subprocess.DEVNULL,
                )
                output = proc.stdout + proc.stderr
                log += f"--- {phase} ---\n{output}\n"
                if proc.returncode:
                    status = {
                        "status": "failed" if phase == "simulate" else "error",
                        "reason": f"{phase} exited with {proc.returncode}",
                    }
                    break
            else:
                marker = f"PLAINSTEP PASS {name} {count}"
                if proc.stdout.splitlines().count(marker) != 1:
                    status["reason"] = "simulation ended without its exact completion marker"
                elif engine == "systemc":
                    status["status"] = "passed"
                else:
                    observed = observed_hits(proc.stdout, name)
                    status["observed_hits"] = observed
                    if observed != coverage:
                        status["status"] = "failed"
                        status["reason"] = "monitor coverage disagrees with the reference trace"
                    else:
                        status["status"] = "passed"
        except (OSError, SpecError, subprocess.TimeoutExpired) as err:
            status["reason"] = str(err)
            log += str(err) + "\n"
        if waves:
            wave = folder / (name + (".systemc.vcd" if engine == "systemc" else ".rtl.vcd"))
            if wave.is_file() and wave.stat().st_size:
                status["waves"] = f"{name}.{engine}.vcd"
                generated[status["waves"]] = wave.read_bytes()
            elif status["status"] == "passed":
                status.update(
                    status="error", reason="simulator did not produce the requested waveform"
                )
    status["log"] = f"{name}.{engine}.log"
    generated[status["log"]] = log.encode()
    return status, generated
