"""Generate, run and account for simulation-based design verification."""

import json
import random
from collections import Counter
from hashlib import sha256
from pathlib import Path

import z3

from .benches import systemc_bench, vector, verilog_bench
from .codegen import Verilog
from .ir import SpecError
from .monitor import monitor
from .runtime import Machine, environment, evaluate, replay
from .sim import simulate
from .symbolic import domain, literal, read, signals, term
from .symbolic import environment as symbolic_environment
from .systemc import source as systemc_source


def _legalizer(model):
    """Use solver repair when rejection sampling cannot find a legal rare input."""
    args = signals(model.inputs, "stimulus_")
    state = {s.name: literal(s.type, s.initial) for s in model.states}
    env = symbolic_environment(model, state, args)
    solver = z3.Solver()
    solver.set(timeout=5000)
    solver.add(*domain(model.inputs, args), *(term(c.test, env) for c in model.assumptions))

    def possible(*constraints):
        status = solver.check(*constraints)
        if status == z3.unknown:
            raise SpecError("input constraint search incomplete: " + solver.reason_unknown())
        return status == z3.sat

    if not possible():
        raise SpecError("assumptions permit no legal stimulus")

    def repair(sample):
        # Keep randomized values of unrelated fields even if one is highly constrained.
        pins = []
        for s in model.inputs:
            pin = args[s.name] == literal(s.type, sample[s.name])
            if possible(*pins, pin):
                pins.append(pin)
        possible(*pins)
        solution = solver.model()
        return {s.name: read(solution, args[s.name], s.type) for s in model.inputs}

    return repair


def random_trace(model, cycles, seed):
    """Exercise corners first, then random words, single bits and boundary values."""
    rng = random.Random(seed)
    machine = Machine(model)
    repair = None

    def choose(typ, index):
        if index < 3:
            value = (0, typ.size - 1, 1)[index]
        elif typ.members or typ.size <= 4 or rng.randrange(4):
            value = rng.randrange(typ.size)
        else:
            value = rng.choice([0, 1, typ.size - 1, 1 << rng.randrange(typ.width)])
        return typ.decode(value)

    for i in range(cycles):
        for attempt in range(12 if repair is None else 1):
            sample = {s.name: choose(s.type, i if not attempt else 3) for s in model.inputs}
            if not model.assumptions:
                break
            env = environment(model, machine.state, sample)
            if all(evaluate(c.test, env) for c in model.assumptions):
                break
        else:
            repair = repair or _legalizer(model)
            sample = repair(sample)
        yield machine.step(sample)


def _cases(model, traces, cycles, seed, goals, depth):
    for i, path in enumerate(traces, 1):
        with path.open(encoding="utf-8") as stream:
            yield f"trace-{i:02}", list(replay(model, stream))
    if goals:
        from .proof import prove

        result = prove(model, depth=depth)
        if result.counterexample:
            yield "counterexample", result.counterexample
        seen = set()
        for i, goal in enumerate(model.goals, 1):
            frames = result.witnesses.get(goal.label, ())
            key = tuple(tuple(f.inputs.values()) for f in frames)
            if frames and key not in seen:
                seen.add(key)
                yield f"goal-{i:02}", frames
    if cycles:
        yield "random", list(random_trace(model, cycles, seed))


def generate(model, *, traces=(), cycles=None, seed=1, goals=False, depth=12):
    """Return independent test runs, the packed vectors and their reference coverage."""
    if cycles is None:
        cycles = 0 if traces else 100
    if cycles < 0:
        raise SpecError("cycles must be nonnegative")
    report = {
        "format": "plainstep-dv/1",
        "model": model.name,
        "seed": seed,
        "random_cycles": cycles,
        "cases": [],
        "runs": {},
        "failures": [],
    }
    files, vectors, hits = {}, [], Counter()
    for label, frames in _cases(model, traces, cycles, seed, goals, depth):
        trace = f"{model.name}.{label}.jsonl"
        files[trace] = "".join(json.dumps(f.to_dict()) + "\n" for f in frames).encode()
        report["cases"].append(
            {
                "trace": trace,
                "first_vector": len(vectors),
                "cycles": len(frames),
                "pending_at_end": frames[-1].pending,
            }
        )
        for frame in frames:
            if frame.failures:
                report["failures"].append(
                    {
                        "vector": len(vectors),
                        "trace": trace,
                        "step": frame.step,
                        "claims": frame.failures,
                    }
                )
            hits.update(frame.hits)
            vectors.append(vector(model, frame, start=frame.step == 0))
    if not vectors:
        raise SpecError("no simulation vectors. Add --cycles or a nonempty --trace")
    count = len(vectors)
    report["cycles"] = count
    report["coverage"] = [
        dict(
            id=i,
            kind="trigger" if c.trigger else "cover",
            label=c.label,
            line=c.at.line,
            hits=hits[c.label],
        )
        for i, c in enumerate(model.claims, 1)
        if c.trigger or c.kind == "cover"
    ]
    files.update(
        {
            f"{model.name}.mem": ("\n".join(vectors) + "\n").encode(),
            f"{model.name}_tb.sv": verilog_bench(model, count).encode(),
            f"{model.name}_monitor.sv": monitor(model).encode(),
            f"{model.name}_tb.cpp": systemc_bench(model, count).encode(),
        }
    )
    return files, report


def _engines(run):
    if run == "both":
        return ("icarus", "systemc")
    if run == "all":
        return ("icarus", "verilator", "systemc")
    return (run,) if run else ()


def design_verification(document, args):
    model = document.model
    directory = args.out or Path("build") / "dv" / model.name
    engines = _engines(args.run)
    if args.waves and not engines:
        raise SpecError("--waves needs --run")
    if args.rtl and engines and not {"icarus", "verilator"}.intersection(engines):
        raise SpecError("--rtl needs an RTL simulator")
    if args.systemc and engines and "systemc" not in engines:
        raise SpecError("--systemc needs a SystemC simulation")
    files, report = generate(
        model,
        traces=args.trace,
        cycles=args.cycles,
        seed=args.seed,
        goals=args.goals,
        depth=args.depth,
    )
    # A supplied implementation is consumed in a private build. Never replace it.
    external = {}
    for suffix, adapter, render in (
        (".v", args.rtl, lambda: Verilog(model).source()),
        (".hpp", args.systemc, lambda: systemc_source(model)),
    ):
        name = model.name + suffix
        if adapter:
            external[name] = adapter.read_bytes()
        else:
            files[name] = render().encode()
    report["source_sha256"] = sha256(args.spec.read_bytes()).hexdigest()
    report["dependencies"] = document.dependency_hashes(args.spec)
    report["sha256"] = {name: sha256(data).hexdigest() for name, data in (files | external).items()}
    report["external"] = list(external)
    coverage = {goal["id"]: goal["hits"] for goal in report["coverage"]}
    missing = [goal["label"] for goal in report["coverage"] if not goal["hits"]]
    hits = len(coverage) - len(missing)
    n = len(report["cases"])
    print(
        f"{model.name}: {report['cycles']} vectors in {n} {'run' if n == 1 else 'runs'} from reset, "
        f"seed {args.seed}, reference coverage {hits}/{len(coverage)} goals"
    )
    for goal in missing:
        print(f"UNCOVERED {goal}")
    if report["failures"]:
        first = report["failures"][0]
        print(f"REFUTED vector {first['vector']} — " + ", ".join(first["claims"]))
    result = int(bool(report["failures"]) or (args.strict and bool(missing)))
    simulations = {}
    for engine in engines:
        run, generated = simulate(
            engine,
            model,
            files | external,
            report["cycles"],
            coverage,
            waves=args.waves,
            home=args.systemc_home,
            timeout=args.timeout,
        )
        report["runs"][engine] = run
        simulations.update(generated)
        print(engine, run["status"].upper(), run.get("reason", ""), run["log"])
        if run["status"] != "passed":
            result = max(result, 2 if run["status"] == "error" else 1)
            print(generated[run["log"]].decode()[-1200:].strip())
    files.update(simulations)
    report["status"] = (
        "error" if result == 2 else "failed" if result else "passed" if engines else "generated"
    )
    manifest = directory / f"{model.name}.dv.json"
    files[manifest.name] = (json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode()
    protected = {p.resolve() for p in [args.spec, *args.trace, args.rtl, args.systemc] if p}
    protected.update(document.dependencies)
    document.check_dependencies()
    for name in files:
        path = directory / name
        if (
            path.resolve() in protected
            or path.is_symlink()
            or (path.exists() and not path.is_file())
        ):
            raise SpecError(f"choose a separate DV output path for {path}")
    directory.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (directory / name).write_bytes(data)
    print(f"DV report {manifest}")
    return result
