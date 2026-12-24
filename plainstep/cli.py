"""Command line entry points. Data streams go to stdout, diagnostics to stderr."""

import argparse
import json
import sys
from hashlib import sha256
from pathlib import Path

from .codegen import emit
from .compiler import compile_document
from .ir import SpecError
from .runtime import replay


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return value


def arguments():
    parser = argparse.ArgumentParser(
        prog="plainstep", description="Compile and check Plainstep behavior specs."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, description):
        p = commands.add_parser(name, help=description, description=description)
        p.add_argument("spec", type=Path, help="Plainstep source file")
        return p

    check = command("check", "Check structure, safety and ambiguous requirements")
    check.add_argument("--depth", type=positive, default=12, help="proof and witness depth")
    check.add_argument("--timeout", type=positive, default=5000, help="milliseconds per query")
    mode = check.add_mutually_exclusive_group()
    mode.add_argument(
        "--syntax-only", action="store_true", help="stop after type and wiring checks"
    )
    mode.add_argument("--strict", action="store_true", help="also require witnesses for every goal")
    tree = command("tree", "Show the resolved instance hierarchy and source dependencies")
    tree.add_argument("--wires", action="store_true", help="show internal connections")
    command("expand", "Show the English rules generated from a behavior specification")
    synth = command("synthesize", "Construct a controller and explain the policy and proof")
    synth.add_argument(
        "--smt2", type=Path, help="export the synthesis certificate as SMT-LIB queries"
    )
    command("explain", "Read the compiled model back in English")
    probe = command("challenge", "Look for another result allowed by the written requirements")
    probe.add_argument(
        "--requirements-only",
        action="store_true",
        help="for a synthesized controller, flag choices resolved only by preferences",
    )
    probe.add_argument("--depth", type=positive, default=12, help="maximum proof and witness depth")
    probe.add_argument(
        "--timeout", type=positive, default=5000, help="milliseconds per solver query"
    )
    build = command("compile", "Emit C11, Python, Verilog-2005, SystemC and typed JSON IR")
    for p in (synth, build):
        p.add_argument(
            "--no-ties",
            action="store_true",
            help="fail if equally preferred winning actions remain",
        )
    build.add_argument(
        "--target", choices=("all", "c", "python", "verilog", "systemc", "json"), default="all"
    )
    build.add_argument("-o", "--out", type=Path, default=Path("build"), help="output directory")
    build.add_argument(
        "--verified",
        action="store_true",
        help="require safety, all witnesses and selected implementation proofs before emission",
    )
    build.add_argument(
        "--challenge", action="store_true", help="also gate a verified build on uniqueness"
    )
    build.add_argument(
        "--depth", type=positive, help="verified build induction and witness depth (12)"
    )
    build.add_argument(
        "--timeout", type=positive, help="verified build milliseconds per query (30000)"
    )
    dv = command("dv", "Generate self-checking SystemVerilog and SystemC simulation code")
    dv.add_argument("-o", "--out", type=Path, help="output directory (default build/dv/NAME)")
    dv.add_argument(
        "--trace",
        type=Path,
        action="append",
        default=[],
        help="replay a JSONL trace from reset (repeatable)",
    )
    dv.add_argument("--cycles", type=int, help="additional random cycles (100, or 0 with --trace)")
    dv.add_argument("--seed", type=int, default=1, help="random seed (default 1)")
    dv.add_argument(
        "--goals", action="store_true", help="add solver witnesses and any counterexample"
    )
    dv.add_argument("--depth", type=positive, default=12, help="maximum solver witness depth")
    dv.add_argument("--strict", action="store_true", help="fail on uncovered triggers or scenarios")
    dv.add_argument(
        "--run",
        choices=("icarus", "systemc", "verilator", "both", "all"),
        nargs="?",
        const="icarus",
        help="execute trusted designs (both = Icarus and SystemC)",
    )
    dv.add_argument(
        "--rtl", type=Path, help="use a trusted, self-contained wrapper instead of generated RTL"
    )
    dv.add_argument(
        "--systemc", type=Path, help="use a trusted SystemC header instead of generated code"
    )
    dv.add_argument(
        "--systemc-home", type=Path, help="SystemC installation prefix (or SYSTEMC_HOME)"
    )
    dv.add_argument("--waves", action="store_true", help="capture VCD waveforms with --run")
    dv.add_argument("--timeout", type=positive, default=120, help="seconds per build or simulation")
    run = command("run", "Replay JSON Lines from reset, checking any supplied observations")
    run.add_argument("trace", nargs="?", default="-", help="JSONL file or - for stdin")
    chart = command("chart", "Render timing windows and interactive trace charts in offline HTML")
    chart.add_argument("--trace", type=Path, help="also replay and chart this JSON Lines file")
    chart.add_argument("-o", "--out", type=Path, help="output HTML file (build/NAME.chart.html)")
    chart.add_argument("--depth", type=positive, default=12, help="proof and witness depth")
    chart.add_argument(
        "--timeout", type=positive, default=5000, help="milliseconds per solver query"
    )
    proof = command("prove", "Search for failures and examples, and prove safety by induction")
    proof.add_argument(
        "--depth", type=positive, default=12, help="maximum steps and induction order (default 12)"
    )
    proof.add_argument(
        "--timeout", type=positive, default=5000, help="milliseconds per solver query"
    )
    proof.add_argument(
        "--strict", action="store_true", help="also fail if any cover or trigger lacks a witness"
    )
    proof.add_argument("--smt2", type=Path, help="write replayable SMT-LIB proof queries")
    proof.add_argument("--challenge", action="store_true", help="also require a unique outcome")
    proof.add_argument("--report", type=Path, help="write an offline HTML review")
    proof.add_argument("--traces", type=Path, help="directory for replayable JSONL evidence")
    proof.add_argument(
        "--python", type=Path, help="also execute and check this trusted Python adapter"
    )
    proof.add_argument("--verilog", type=Path, help="also check this Verilog implementation")
    proof.add_argument(
        "--c", type=Path, help="also compile and execute this trusted C implementation"
    )
    proof.add_argument("--cc", default="cc", help="C compiler executable (default cc)")
    proof.add_argument(
        "--formal-python", type=Path, help="prove the supported Python source equivalent using Z3"
    )
    proof.add_argument("--formal-c", type=Path, help="prove C source equivalent using CBMC")
    proof.add_argument(
        "--formal-systemc", type=Path, help="check a generated SystemC header with Z3"
    )
    for language, tool, flag in (
        ("python", "Z3", "--smt2"),
        ("c", "CBMC", "--harness"),
        ("systemc", "Z3", "--smt2"),
    ):
        p = command(
            f"prove-{language}",
            f"Prove {language} implementation agreement with the IR using {tool}",
        )
        p.add_argument("adapter", type=Path, help="implementation source file")
        p.add_argument(flag, dest="export", type=Path, help=f"save the {tool} verification input")
        p.add_argument(
            "--timeout", type=positive, default=30000, help="milliseconds per tool query"
        )
    proof.add_argument(
        "--clocked",
        action="store_true",
        help="include reset and clocked state in the Verilog check",
    )
    proof.add_argument(
        "--limit",
        type=positive,
        default=1_000_000,
        help="maximum raw C or Python state/input combinations",
    )
    c = command(
        "compare-c", "Exhaustively check a trusted C11 file (compiles and executes its code)"
    )
    c.add_argument("adapter", type=Path, help="trusted C source implementing the generated header")
    c.add_argument("--cc", default="cc", help="C compiler executable (default cc)")
    c.add_argument(
        "--limit", type=positive, default=1_000_000, help="maximum raw state/input combinations"
    )
    py = command("compare-python", "Exhaustively check a trusted Python file (executes its code)")
    py.add_argument(
        "adapter", type=Path, help="trusted .py file with initial() and step(state, inputs)"
    )
    py.add_argument(
        "--limit", type=positive, default=1_000_000, help="maximum raw state/input combinations"
    )
    rtl = command("compare-verilog", "Check a Verilog implementation with Yosys and Z3")
    rtl.add_argument("adapter", type=Path, help="self-contained .v file")
    rtl.add_argument(
        "--clocked",
        action="store_true",
        help="check the registered module, including synchronous reset",
    )
    rtl.add_argument("--timeout", type=positive, default=5000, help="milliseconds per solver query")
    rtl.add_argument("--smt2", type=Path, help="save the Verilog proof queries for replay")
    for p in (proof, rtl):
        p.add_argument("--xz", action="store_true", help="also prove RTL unknown-mask behavior")
        p.add_argument(
            "--unknown-input",
            action="append",
            default=[],
            metavar="i_PORT",
            help="with --xz, require known, correct results even if this input has unknown bits",
        )
    cdc = commands.add_parser("check-cdc", help="Check declared clock crossings in integrated RTL")
    cdc.add_argument("adapter", type=Path, help="self-contained Verilog design")
    cdc.add_argument("--top", required=True, help="top module name")
    cdc.add_argument(
        "--domain",
        action="append",
        required=True,
        metavar="CLK=PORT,PORT",
        help="declare a clock and the ports driven or sampled in this domain (repeatable)",
    )
    cdc.add_argument(
        "--level", action="append", default=[], help="single-bit level allowed to cross domains"
    )
    cdc.add_argument(
        "--async",
        dest="asynchronous",
        action="append",
        default=[],
        help="asynchronous single-bit level input requiring synchronization",
    )
    return parser


def _trace(path, frames):
    path.write_text("".join(json.dumps(f.to_dict()) + "\n" for f in frames), encoding="utf-8")


def _tree(document, args):
    def visit(model, indent):
        if windows := document.ranges.get(model.name):
            print(f"{indent}Assigned ranges (inclusive)")
            for name, (first, last) in windows.items():
                print(f"{indent}  {name} {first} through {last}")
        for child in model.instances:
            print(f"{indent}{child.name} ({child.model.name})")
            visit(child.model, indent + "  ")
        if args.wires:
            for source, dest, typ in model.connections():
                print(f"{indent}{source} -> {dest} ({typ})")

    print(document.model.name)
    visit(document.model, "  ")
    for path in document.dependency_hashes(args.spec):
        print(f"  include {path}")


def _inspect(document, depth=12, timeout=5000, *, strict=False, building=False):
    """Catch contradictions and concrete ambiguity before emitting an implementation."""
    from .challenge import challenge_document
    from .proof import prove

    model = document.model
    result = prove(model, depth, timeout)
    stream = sys.stderr if building else sys.stdout
    if not building or result.status != "proved":
        print(result.summary(model), file=stream)
    if result.counterexample:
        last = result.counterexample[-1]
        print(f"State {last.state}, inputs {last.inputs}", file=stream)
    if result.status != "proved":
        # A raw build can be useful for simulation without requirements.
        # Never emit a composed design under a failed or unproved contract.
        return int(not building or (bool(model.instances) and result.status != "no-checks"))
    if result.connections and not building:
        print("Connections PROVED", result.connections.detail, file=stream)
    missing = result.missing(model)
    for label in missing:
        print(f"UNWITNESSED in {depth} steps — {label}", file=stream)
    try:
        probe = challenge_document(document, depth, timeout, proof=result)
    except SpecError as exc:
        print(f"UNKNOWN — {exc}", file=stream)
        return int(not building)
    if not building or probe.status != "unique":
        print(probe.describe(model), file=stream)
    return int(not building and (probe.status != "unique" or (strict and bool(missing))))


def _prove(args, document, source):
    from .compare import compare_c, compare_python, compare_verilog
    from .proof import prove
    from .prove_c import prove_c
    from .prove_python import prove_python
    from .prove_systemc import prove_systemc
    from .review import write_review

    m = document.model
    if args.clocked and not args.verilog:
        raise SpecError("--clocked needs --verilog")
    if (args.xz or args.unknown_input) and not args.verilog:
        raise SpecError("--xz and --unknown-input need --verilog")
    sources = {
        p
        for p in (
            args.spec,
            args.python,
            args.c,
            args.verilog,
            args.formal_python,
            args.formal_c,
            args.formal_systemc,
        )
        if p
    }
    sources.update(document.dependencies)
    destinations = [p for p in (args.smt2, args.report) if p]
    if args.traces:
        destinations.append(args.traces / "failure.jsonl")
        destinations.extend(args.traces / f"goal-{i:02}.jsonl" for i in range(1, len(m.goals) + 1))
    paths = list(sources) + destinations
    if len({p.resolve() for p in paths}) != len(paths):
        raise SpecError("choose separate paths for inputs and outputs")
    for p in destinations:
        p.parent.mkdir(parents=True, exist_ok=True)
    result = prove(m, args.depth, args.timeout, args.smt2)
    print(result.summary(m))
    if document.synthesis:
        print(document.synthesis)
    if m.assumptions:
        print("Under assumptions " + ", ".join(repr(c.label) for c in m.assumptions))
    if args.traces:
        args.traces.mkdir(parents=True, exist_ok=True)
    if result.counterexample:
        for frame in result.counterexample:
            print(json.dumps(frame.to_dict()))
        if args.traces:
            _trace(args.traces / "failure.jsonl", result.counterexample)
    for index, goal in enumerate(m.goals, 1):
        kind = "TRIGGER" if goal.trigger else "COVER"
        witness = result.witnesses.get(goal.label)
        if witness:
            print(f"{kind} {goal.label!r} reached at step {witness[-1].step}")
            if args.traces:
                _trace(args.traces / f"goal-{index:02}.jsonl", witness)
        else:
            print(f"UNWITNESSED {kind} {goal.label!r} in {result.depth} steps")
    comparisons = []
    if result.connections:
        if result.connections.status == "proved":
            print("Connections PROVED", result.connections.detail)
        digest = sha256(document.expanded.encode()).hexdigest()
        comparisons.append(("Connections", "expanded English", digest, result.connections))
    for language, path in (
        ("Python", args.python),
        ("C", args.c),
        ("Verilog", args.verilog),
        ("Python source", args.formal_python),
        ("C source", args.formal_c),
        ("SystemC source", args.formal_systemc),
    ):
        if not path:
            continue
        digest = sha256(path.read_bytes()).hexdigest()
        if language == "Python":
            check = compare_python(m, path, args.limit)
        elif language == "C":
            check = compare_c(m, path, args.limit, args.cc)
        elif language == "Python source":
            check = prove_python(m, path, args.timeout)
        elif language == "C source":
            check = prove_c(m, path, args.timeout)
        elif language == "SystemC source":
            check = prove_systemc(m, path, args.timeout)
        else:
            check = compare_verilog(
                m, path, args.timeout, args.clocked, xz=args.xz, unknown_inputs=args.unknown_input
            )
        if digest != sha256(path.read_bytes()).hexdigest():
            raise SpecError(f"{path} changed during verification")
        print(language, check.status.upper(), check.detail)
        comparisons.append((language, path.name, digest, check))
    probe = None
    if args.challenge:
        from .challenge import challenge_document

        probe = challenge_document(document, args.depth, args.timeout, proof=result)
        print(probe.describe(m))
    if args.report:
        write_review(args.report, document, source, result, comparisons, probe)
        print(f"Review written to {args.report}")
    failed = any(check.status not in ("proved", "exhaustive") for *_, check in comparisons)
    failed |= probe is not None and probe.status != "unique"
    return int(failed or result.status != "proved" or (args.strict and bool(result.missing(m))))


def _run(model, stream):
    failed = False
    for frame in replay(model, stream):
        print(json.dumps(frame.to_dict()), flush=True)
        failed |= bool(frame.failures)
    if frame.pending:
        print(f"PENDING at end of trace {frame.pending}", file=sys.stderr)
    return int(failed)


def _chart(args, document, source):
    from .challenge import challenge_document
    from .proof import prove
    from .review import write_review

    model = document.model
    path = args.out or Path("build") / f"{model.name}.chart.html"
    if path.resolve() in {
        p.resolve() for p in (args.spec, args.trace, *document.dependencies) if p
    }:
        raise SpecError("choose separate paths for inputs and chart")
    frames = None
    if args.trace:
        with args.trace.open(encoding="utf-8") as stream:
            frames = list(replay(model, stream))
    result = prove(model, args.depth, args.timeout)
    print(result.summary(model))
    probe = challenge_document(document, proof=result) if document.synthesis else None
    path.parent.mkdir(parents=True, exist_ok=True)
    write_review(path, document, source, result, probe=probe, replayed=frames)
    print(f"Chart written to {path}")
    return int(result.status != "proved" or any(f.failures for f in frames or []))


def main(argv=None):
    args = arguments().parse_args(argv)
    source = ""
    try:
        if args.command == "check-cdc":
            from .cdc import check_cdc

            result = check_cdc(args.adapter, args.top, args.domain, args.level, args.asynchronous)
            print(result.describe())
            return int(bool(result.issues))
        source = args.spec.read_text(encoding="utf-8")
        export = (args.command == "synthesize" and args.smt2 is not None) or (
            args.command == "compile" and args.verified
        )
        document = compile_document(
            source,
            include_certificate=export,
            base_dir=args.spec.parent,
            _stack=(args.spec.resolve(),),
        )
        model = document.model
        if args.command == "check":
            if not args.syntax_only and _inspect(
                document, args.depth, args.timeout, strict=args.strict
            ):
                return 1

            def count(group, noun):
                return f"{len(group)} {noun}{'s' if len(group) != 1 else ''}"

            print(
                f"OK {model.name} — "
                + ", ".join(
                    (
                        count(model.inputs, "input"),
                        count(model.states, "state variable"),
                        count(model.outputs, "output"),
                        count(model.checks, "check"),
                    )
                )
            )
        elif args.command == "tree":
            _tree(document, args)
        elif args.command == "expand":
            if document.expanded is None:
                raise SpecError("expand requires an English specification")
            print(document.expanded, end="")
        elif args.command == "synthesize":
            if document.synthesis is None:
                raise SpecError("synthesize requires a choice or controlled state")
            if export:
                if args.smt2.resolve() in {args.spec.resolve(), *document.dependencies}:
                    raise SpecError("choose separate paths for input and certificate")
                args.smt2.parent.mkdir(parents=True, exist_ok=True)
                args.smt2.write_text(document.certificate, encoding="utf-8")
            print(document.synthesis)
            if args.no_ties and document.ties:
                return 1
            print()
            print(document.expanded, end="")
        elif args.command == "explain":
            from .reading import Reading

            print(Reading(model).text())
        elif args.command == "compile":
            if document.ties:
                print(
                    document.synthesis
                    or f"Included controllers have {document.ties} unresolved ties.",
                    file=sys.stderr,
                )
                if args.no_ties:
                    return 1
            if args.verified:
                from .verified import verified_build

                return verified_build(
                    document,
                    source,
                    args.spec,
                    args.out,
                    args.target,
                    depth=args.depth or 12,
                    timeout_ms=args.timeout or 30000,
                    challenge=args.challenge,
                )
            if args.challenge or args.depth or args.timeout:
                raise SpecError("compile --challenge, --depth and --timeout require --verified")
            if _inspect(document, building=True):
                return 1
            document.check_dependencies()
            for path in emit(model, args.out, target=args.target):
                print(path)
        elif args.command == "run":
            if args.trace == "-":
                return _run(model, sys.stdin)
            with Path(args.trace).open(encoding="utf-8") as stream:
                return _run(model, stream)
        elif args.command == "chart":
            return _chart(args, document, source)
        elif args.command == "dv":
            from .dv import design_verification

            return design_verification(document, args)
        elif args.command == "prove":
            return _prove(args, document, source)
        elif args.command in ("prove-python", "prove-c", "prove-systemc"):
            from .prove_c import prove_c
            from .prove_python import prove_python
            from .prove_systemc import prove_systemc

            checker = {
                "prove-c": prove_c,
                "prove-python": prove_python,
                "prove-systemc": prove_systemc,
            }[args.command]
            if args.export:
                paths = (
                    args.spec,
                    args.adapter,
                    args.adapter.with_name(model.name + ".h"),
                    *document.dependencies,
                )
                if args.export.resolve() in {p.resolve() for p in paths}:
                    raise SpecError("choose separate paths for source and proof artifacts")
                args.export.parent.mkdir(parents=True, exist_ok=True)
            result = checker(model, args.adapter, args.timeout, args.export)
            print(result.status.upper(), result.detail)
            return int(result.status != "proved")
        elif args.command == "challenge":
            from .challenge import challenge_document

            result = challenge_document(
                document, args.depth, args.timeout, requirements_only=args.requirements_only
            )
            print(result.describe(model))
            return int(result.status != "unique")
        else:
            from .compare import compare_c, compare_python, compare_verilog

            if args.command == "compare-python":
                result = compare_python(model, args.adapter, args.limit)
            elif args.command == "compare-c":
                result = compare_c(model, args.adapter, args.limit, args.cc)
            else:
                if args.smt2:
                    if args.smt2.resolve() in {
                        args.spec.resolve(),
                        args.adapter.resolve(),
                        *document.dependencies,
                    }:
                        raise SpecError("choose separate paths for inputs and proof artifacts")
                    args.smt2.parent.mkdir(parents=True, exist_ok=True)
                result = compare_verilog(
                    model,
                    args.adapter,
                    args.timeout,
                    args.clocked,
                    xz=args.xz,
                    unknown_inputs=args.unknown_input,
                    export=args.smt2,
                )
            print(result.status.upper(), result.detail)
            return int(result.status not in ("proved", "exhaustive"))
        return 0
    except SpecError as err:
        path = args.adapter if args.command == "check-cdc" else args.spec
        print(err.diagnostic(str(path), source), file=sys.stderr)
    except (OSError, UnicodeError) as err:
        print(f"plainstep: {err}", file=sys.stderr)
    return 2
