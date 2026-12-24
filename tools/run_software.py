"""Build and exercise the two software services with ordinary function calls."""

import argparse
import json
import runpy
import subprocess
import tempfile
from pathlib import Path

from plainstep import load
from plainstep.codegen import emit
from plainstep.runtime import replay

ROOT = Path(__file__).resolve().parents[1] / "examples"
TICKETS = ROOT / "ticket_routing" / "src"
BOOKING = ROOT / "room_booking" / "src"


def run_service(spec, directory, *, python_only=False):
    model = load(spec)
    cases = spec.with_suffix(".jsonl").read_text(encoding="utf-8").splitlines()
    frames = list(replay(model, cases))
    (source,) = emit(model, directory, target="python")
    service = runpy.run_path(str(source))
    state = service["initial"]()
    print(model.name)
    for f in frames:
        outputs, state = service["step"](state, f.inputs)
        if f.failures or outputs != f.outputs or state != f.next:
            raise RuntimeError(f"Python disagrees on request {f.step + 1}: {f.inputs}")
        if "queue" in outputs:
            reasons = [key for key, value in f.inputs.items() if value]
            print(f"  {', '.join(reasons) or 'other'} -> {outputs['queue']}")
        else:
            status = "accepted" if outputs["request_succeeds"] else "declined"
            print(
                f"  {f.inputs['action']} by {f.inputs['guest_number']} -> {status}, owner {state['owner'] or 'none'}"
            )
    if "queue" in outputs and state:
        print(f"  Totals after the last request {state}")
    if not python_only:
        _, c, runner = emit(model, directory, target="c")
        binary = directory / model.name
        subprocess.run(["cc", "-std=c11", str(c), str(runner), "-o", str(binary)], check=True)
        # The generated C command-line adapter accepts one numeric row per call.
        requests = "".join(
            " ".join(str(s.type.encode(f.inputs[s.name])) for s in model.inputs) + "\n"
            for f in frames
        )
        result = subprocess.run(
            [str(binary)], input=requests, text=True, capture_output=True, check=True
        )
        actual = [json.loads(line) for line in result.stdout.splitlines()]
        expected = [dict(inputs=f.inputs, outputs=f.outputs, next=f.next) for f in frames]
        if actual != expected:
            raise RuntimeError(f"C disagrees with {spec.stem}.jsonl")
    languages = "Python" if python_only else "Python and C"
    print(f"  {languages} passed {len(frames)} requests.\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-only", action="store_true", help="run without a C compiler")
    parser.add_argument("--counts", action="store_true", help="connect the router to four counters")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        tickets = "ticket_counts.english" if args.counts else "ticket_routing.english"
        for spec in (TICKETS / tickets, BOOKING / "room_booking.english"):
            run_service(spec, Path(tmp), python_only=args.python_only)


if __name__ == "__main__":
    main()
