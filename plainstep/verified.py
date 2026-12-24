"""Stage code and proof evidence together and release only a checked generation."""

import json
import tempfile
from hashlib import sha256
from pathlib import Path

from .challenge import challenge_document
from .codegen import emit
from .compare import compare_verilog
from .ir import SpecError
from .proof import prove
from .prove_c import prove_c
from .prove_python import prove_python
from .prove_systemc import prove_systemc
from .review import write_review


def _digest(path):
    return sha256(path.read_bytes()).hexdigest()


def _publish(stage, files, directory, source, dependencies=()):
    """Replace individual files, keeping unrelated outputs and rolling back I/O failures."""
    directory.mkdir(parents=True, exist_ok=True)
    destinations = [directory / p.name for p in files]
    for target in destinations:
        if target.resolve() in {source.resolve(), *dependencies} or target.is_symlink():
            raise SpecError(f"refusing to overwrite an input or symlink at {target}")
        if target.exists() and not target.is_file():
            raise SpecError(f"expected a regular output file at {target}")
    backup = stage / "previous"
    backup.mkdir()
    changed = []
    try:
        for src, dst in zip(files, destinations, strict=True):
            old = backup / dst.name
            if dst.exists():
                dst.replace(old)
            changed.append((dst, old))
            src.replace(dst)
    except OSError:
        for target, old in reversed(changed):
            if old.exists():
                old.replace(target)
            else:
                target.unlink(missing_ok=True)
        raise
    for dst in destinations:
        print(dst)


def verified_build(document, source, spec, out, target, *, depth, timeout_ms, challenge=False):
    """Return status 1 on an incomplete check. Errors and missing tools propagate."""
    m = document.model
    out.parent.mkdir(parents=True, exist_ok=True)
    # Keep temporary output on the same filesystem as the destination.
    root = out if out.is_dir() else out.parent
    with tempfile.TemporaryDirectory(dir=root, prefix=".plainstep-") as directory:
        stage = Path(directory)

        def artifact(suffix):
            return stage / (m.name + suffix)

        result = prove(
            m,
            depth,
            timeout_ms,
            artifact(".model.smt2"),
            connection_smt2=artifact(".connections.smt2"),
        )
        print(result.summary(m))
        if result.status != "proved":
            return 1
        if missing := result.missing(m):
            print("UNWITNESSED " + ", ".join(missing))
            return 1
        probe = None
        if document.synthesis or challenge:
            probe = challenge_document(document, depth, timeout_ms, proof=result)
            print(probe.describe(m))
            if challenge and probe.status != "unique":
                return 1
        if document.certificate:
            artifact(".policy.smt2").write_text(document.certificate, encoding="utf-8")
        if document.expanded:
            artifact(".expanded.english").write_text(document.expanded, encoding="utf-8")
        generated = emit(m, stage, target=target)
        if target not in ("all", "json"):
            generated.extend(emit(m, stage, target="json"))
        ir = json.loads(artifact(".json").read_text(encoding="utf-8"))
        if ir != json.loads(json.dumps(m.to_dict())):
            raise SpecError("serialized IR differs from the proved model")
        digests = {p: _digest(p) for p in generated}
        comparisons = []
        if result.connections:
            print("Connections PROVED", result.connections.detail)
            path = artifact(".expanded.english")
            comparisons.append(("Connections", path.name, _digest(path), result.connections))

        def check(label, suffix, fn, evidence, **kwargs):
            path = artifact(suffix)
            outcome = fn(m, path, timeout_ms=timeout_ms, export=artifact(evidence), **kwargs)
            print(label, outcome.status.upper(), outcome.detail)
            comparisons.append((label, path.name, digests[path], outcome))
            return outcome.status == "proved"

        if target in ("all", "python"):
            if not check("Python source", ".py", prove_python, ".python.smt2"):
                return 1
        if target in ("all", "c"):
            if not check("C source", ".c", prove_c, ".harness.c"):
                return 1
        if target in ("all", "systemc"):
            if not check("SystemC source", ".hpp", prove_systemc, ".systemc.smt2"):
                return 1
        if target in ("all", "verilog"):
            if not check("Verilog step", ".v", compare_verilog, ".step.smt2", xz=True):
                return 1
            if not check(
                "Verilog wrapper",
                ".v",
                compare_verilog,
                ".rtl.smt2",
                clocked=bool(m.states),
                wrapper=True,
                xz=True,
                induction=result.induction,
            ):
                return 1

        write_review(artifact(".review.html"), document, source, result, comparisons, probe)
        for path, digest in digests.items():
            if _digest(path) != digest:
                raise SpecError(f"{path.name} changed during verification")
        if spec.read_text(encoding="utf-8") != source:
            raise SpecError("specification changed during verification")
        document.check_dependencies()
        files = sorted(stage.iterdir())
        evidence = {
            "format": "plainstep-proof/1",
            "target": target,
            "source_sha256": _digest(spec),
            "dependencies": document.dependency_hashes(spec),
            "sha256": {p.name: _digest(p) for p in files},
            "model": {
                "status": result.status,
                "checks": [c.label for c in m.checks],
                "assumptions": [c.label for c in m.assumptions],
                "induction_order": result.induction,
                "witnesses": {k: v[-1].step for k, v in result.witnesses.items()},
                "challenge": probe.status if probe else "unchecked",
            },
            "implementations": [
                dict(check=label, file=file, status=check.status, scope=check.detail)
                for label, file, _, check in comparisons
            ],
            "scope": [
                "Source-level checks exclude compiled binaries and the C command-line runner.",
                "SystemC assumes settled inputs. The C++ compiler and simulation kernel are outside the proof.",
                "RTL uses one synchronous domain. Integration crossings need a separate check.",
                "X/Z are unknown masks. Timing, analog effects and tri-state resolution are excluded.",
            ],
        }
        if document.ranges:
            evidence["ranges"] = {
                name: {key: dict(first=first, last=last) for key, (first, last) in windows.items()}
                for name, windows in document.ranges.items()
            }
        manifest = artifact(".proof.json")
        manifest.write_text(
            json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        _publish(stage, [*files, manifest], out, spec, document.dependencies)
        return 0
