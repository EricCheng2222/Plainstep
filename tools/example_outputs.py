"""Rebuild or check the small set of published outputs for each example."""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from plainstep import SpecError, compile_document
from plainstep.cdc import check_cdc
from plainstep.challenge import challenge_document
from plainstep.codegen import emit
from plainstep.dv import generate
from plainstep.proof import prove

ROOT = Path(__file__).resolve().parents[1] / "examples"

# Keep the inputs and selected outputs explicit. A project can have multiple
# entry points, reference implementations, and intentionally failing inputs.
RECIPES = {
    "apb": {
        "APB_master.english": "verilog systemc",
        "APB_slave.english": "verilog systemc dv",
        "APB_system.english": "expanded verilog systemc",
        "APB_minimal.english": "expanded",
        "APB_four.english": "expanded verilog systemc",
        "APB_mixed.english": "expanded verilog systemc",
    },
    "arbiter": {"arbiter.english": "expanded verilog systemc"},
    "buffer": {"buffer.english": "verilog", "four_buffers.english": "expanded"},
    "counter": {"counter.english": "c"},
    "crossing": {"crossing.english": "verilog"},
    "dispatch": {"dispatch.english": "expanded verilog"},
    "display": {"display.english": "expanded"},
    "dual_fetch": {"dual_fetch.english": "expanded verilog"},
    "equal_share": {"equal_share.english": "expanded verilog"},
    "fanout": {"fanout.english": "verilog systemc"},
    "incomplete": {"incomplete.english": "gap"},
    "issue": {"issue.english": "expanded"},
    "lanes": {"lanes.english": "verilog"},
    "level_bridge": {"level_bridge.v": "cdc"},
    "meter": {"meter.pspec": "verilog"},
    "overflow": {"overflow.english": "failure"},
    "pipeline": {"accumulator.english": "expanded verilog", "pipeline.english": "verilog"},
    "publication": {"publication.english": "python"},
    "reserve": {"reserve.english": "expanded"},
    "room_booking": {"room_booking.english": "python c"},
    "shipping": {"shipping.english": "expanded"},
    "ticket_routing": {
        "ticket_routing.english": "expanded python c",
        "ticket_counts.english": "python",
    },
}


def generate_outputs(spec, targets, out):
    """Generate in a scratch directory. Diagnostics belong to the negative examples."""
    if targets == "cdc":
        result = check_cdc(
            spec, spec.stem, ["src_clk=request", "dst_clk=observed"], ["source_level"]
        )
        if result.issues:
            raise SpecError(result.describe())
        (out / "cdc.txt").write_text(result.describe() + "\n", encoding="utf-8")
        return

    doc = compile_document(spec.read_text(encoding="utf-8"), base_dir=spec.parent)
    for target in targets.split():
        if target == "expanded":
            (out / f"{spec.stem}.expanded.english").write_text(doc.expanded, encoding="utf-8")
        elif target == "dv":
            files, report = generate(doc.model, traces=[spec.with_suffix(".jsonl")])
            if report["failures"]:
                raise SpecError(f"failing test trace for {spec}")
            (out / "dv").mkdir(exist_ok=True)
            for name, data in files.items():
                if name.endswith((".sv", ".cpp", ".mem")):
                    (out / "dv" / name).write_bytes(data)
        elif target == "gap":
            result = challenge_document(doc)
            if result.status != "gap":
                raise SpecError(f"expected an incomplete requirement in {spec}")
            (out / "challenge.txt").write_text(result.describe(doc.model) + "\n", encoding="utf-8")
        elif target == "failure":
            result = prove(doc.model)
            if result.status != "refuted":
                raise SpecError(f"expected a counterexample for {spec}")
            trace = "".join(json.dumps(f.to_dict()) + "\n" for f in result.counterexample)
            (out / "failure.jsonl").write_text(trace, encoding="utf-8")
        else:
            emit(doc.model, out, target=target)


def rebuild(name, *, write=False):
    """Compare only published files. Never delete a user's local build products."""
    project = ROOT / name
    changed = []
    with TemporaryDirectory() as tmp:
        out = Path(tmp)
        for filename, targets in RECIPES[name].items():
            generate_outputs(project / "src" / filename, targets, out)
        for source in sorted(out.rglob("*")):
            if not source.is_file():
                continue
            dest = project / "output" / source.relative_to(out)
            data = source.read_bytes()
            if dest.is_file() and dest.read_bytes() == data:
                continue
            changed.append(dest)
            if write:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("examples", nargs="*", help="folder names under examples/ (default all)")
    parser.add_argument("--write", action="store_true", help="refresh changed or missing files")
    args = parser.parse_args()
    names = args.examples or RECIPES
    unknown = set(names) - RECIPES.keys()
    if unknown:
        parser.error(f"unknown examples: {', '.join(sorted(unknown))}")
    try:
        changes = [path for name in names for path in rebuild(name, write=args.write)]
    except (SpecError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    for path in changes:
        print("Updated" if args.write else "Missing or stale", path.relative_to(ROOT.parent))
    print(f"Checked {len(names)} examples, {len(changes)} changed files.")
    return int(bool(changes) and not args.write)


if __name__ == "__main__":
    sys.exit(main())
