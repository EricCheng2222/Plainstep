"""Compare synthesized and hand-wired APB systems for every typed state and input."""

import argparse
from pathlib import Path

import z3

from plainstep import SpecError, load
from plainstep.symbolic import domain, environment, signals, term

ROOT = Path(__file__).resolve().parents[1]


def equivalent(generated, manual, export=None):
    for group in ("inputs", "states", "outputs"):
        left, right = ({s.name: s.type for s in getattr(m, group)} for m in (generated, manual))
        if left != right:
            raise SpecError(f"different {group} in {generated.name} and {manual.name}")
    if generated.assumptions or manual.assumptions:
        raise SpecError("these examples need unrestricted inputs")
    if generated.initial() != manual.initial():
        raise SpecError("different reset states")
    state = signals(generated.states, "state_")
    inputs = signals(generated.inputs, "input_")

    def observe(model):
        env = environment(model, state, inputs)
        values = {f"output.{s.name}": env[s.name] for s in model.outputs}
        values.update({f"next.{e.name}": term(e.expr, env) for e in model.updates})
        # Inspect each actual endpoint, including nets hidden from the caller.
        for child in model.instances:
            if child.name != "decoder":
                for pin in child.model.interfaces["apb"]:
                    values[f"{child.name}.{pin}"] = env[child.bindings[pin]]
        return values

    actual, expected = observe(generated), observe(manual)
    if actual.keys() != expected.keys():
        raise SpecError("different APB endpoints")
    differences = {key: actual[key] != expected[key] for key in actual}
    solver = z3.Solver()
    solver.set(timeout=10000)
    solver.add(*domain(generated.inputs, inputs), *domain(generated.states, state))
    solver.add(z3.Or(*differences.values()))
    if export:
        export.write_text(
            "; APB implementation mismatch — expected unsat\n" + solver.to_smt2(), encoding="utf-8"
        )
    status = solver.check()
    if status == z3.unknown:
        raise SpecError(solver.reason_unknown())
    if status == z3.sat:
        witness = solver.model()
        failed = [
            k for k, v in differences.items() if z3.is_true(witness.eval(v, model_completion=True))
        ]
        raise SpecError(f"APB mismatch in {', '.join(failed)}\n{witness}")
    return len(differences)


def decoder(system):
    return next(i.model for i in system.instances if i.name == "decoder")


def check_examples(directory=None):
    if directory:
        directory.mkdir(parents=True, exist_ok=True)
    for name in ("APB_four", "APB_mixed"):
        design = load(ROOT / f"{name}.english")
        manual = load(ROOT / f"{name}_wired.english")
        for label, left, right in [
            (f"{name}_router", decoder(design), decoder(manual)),
            (name, design, manual),
        ]:
            count = equivalent(left, right, directory / f"{label}.smt2" if directory else None)
            print(f"{label} PROVED reset and {count} signal comparisons")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="directory for replayable Z3 queries")
    args = parser.parse_args()
    try:
        check_examples(args.out)
    except (SpecError, OSError) as exc:
        parser.error(str(exc))
