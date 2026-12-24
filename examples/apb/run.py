"""Run the connected master and slave, with a transaction-level scoreboard.

From the repository root, run `uv run python -m examples.apb.run`.
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from plainstep import SpecError
from plainstep.cli import main as plainstep
from plainstep.sim import observed_hits, systemc_flags

from .check_link import prove_pair
from .transactions import write_vectors

HERE = Path(__file__).resolve().parent
RTL = [
    "ApbMaster.v",
    "ApbSlave.v",
    "ApbMaster_monitor.sv",
    "ApbSlave_monitor.sv",
    str(HERE / "pair_tb.sv"),
]


def run_pair(engine, out, waves):
    """Only the requester and the peripheral's availability come from the driver."""
    if engine == "systemc":
        build = [
            os.environ.get("CXX", "c++"),
            "-std=c++17",
            "-I.",
            str(HERE / "pair_tb.cpp"),
            *systemc_flags(),
            "-pthread",
            "-o",
            "pair-systemc",
        ]
        run = ["./pair-systemc"]
    elif engine == "verilator":
        build = [
            "verilator",
            "--binary",
            "--timing",
            "--timescale",
            "1ns/1ps",
            "--top-module",
            "apb_pair_tb",
            "-j",
            "2",
            *(["--trace"] if waves else []),
            *RTL,
        ]
        run = ["./obj_dir/Vapb_pair_tb"]
    else:
        build = ["iverilog", "-g2012", "-s", "apb_pair_tb", "-o", "pair-rtl", *RTL]
        run = ["vvp", "pair-rtl"]
    if waves:
        run.append("--waves" if engine == "systemc" else "+waves")
    log = out / f"apb_pair.{engine}.log"
    with log.open("w") as stream:
        subprocess.run(build, cwd=out, check=True, timeout=120, stdout=stream)
    result = subprocess.run(run, cwd=out, capture_output=True, text=True, timeout=120)
    with log.open("a") as stream:
        stream.write(result.stdout + result.stderr)
    summary = [line for line in result.stdout.splitlines() if line.startswith("APB PASS ")]
    if result.returncode or len(summary) != 1:
        raise SpecError(f"{engine} failed, see {log}\n{result.stdout}{result.stderr}")
    if engine != "systemc":
        for name in ("ApbMaster", "ApbSlave"):
            case = json.loads((out / f"{name}.dv.json").read_text())
            expected = {goal["id"]: goal["hits"] for goal in case["coverage"]}
            if observed_hits(result.stdout, name) != expected:
                raise SpecError(f"{engine} {name} monitor counts differ from the trace, see {log}")
    print(f"{engine}  {summary[0]}")
    if waves:
        vcd = out / ("apb_pair.systemc.vcd" if engine == "systemc" else "apb_pair.rtl.vcd")
        vcd.replace(out / f"apb_pair.{engine}.vcd")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--out", type=Path, default=Path("build/apb"))
    parser.add_argument(
        "--run", choices=["icarus", "verilator", "systemc", "all"], default="icarus"
    )
    parser.add_argument("--waves", action="store_true", help="record VCD for the connected pair")
    parser.add_argument("--extra-transfers", type=int, default=0, help="append seeded APB traffic")
    parser.add_argument("--seed", type=int, default=1, help="seed for the extra transfers")
    args = parser.parse_args()
    if args.extra_transfers < 0:
        parser.error("--extra-transfers must be nonnegative")
    out = args.out.resolve()
    try:
        write_vectors(out, extra=args.extra_transfers, seed=args.seed)
        if args.extra_transfers:
            print(f"Appended {args.extra_transfers} APB transfers with seed {args.seed}")
        prove_pair(out / "apb_link.smt2")
        for name in ("APB_master", "APB_slave"):
            status = plainstep(
                [
                    "dv",
                    str(HERE.parent / f"{name}.english"),
                    "--trace",
                    str(out / f"{name}.jsonl"),
                    "--seed",
                    str(args.seed),
                    "--strict",
                    "-o",
                    str(out),
                ]
            )
            if status:
                return status
        for engine in ("icarus", "verilator", "systemc") if args.run == "all" else (args.run,):
            run_pair(engine, out, args.waves)
    except (OSError, SpecError, subprocess.SubprocessError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
