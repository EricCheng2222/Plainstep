"""Resolve names, reject cycles, infer fixed widths, and lower to a typed model."""

import re
from dataclasses import dataclass, field, replace
from difflib import get_close_matches
from pathlib import Path

from .ir import BOOL, Expr, Model, SpecError, Type
from .syntax import Parsed, Parser


class WidthNeeded(SpecError):
    """Retry unsized expressions if the other operand gives us a width."""


class Checker:
    def __init__(self, parsed: Parsed):
        self.p = parsed
        self.roles = {s.name: kind for kind, s in parsed.declarations}
        self.types = {s.name: s.type for _, s in parsed.declarations}
        self.members = {m: t for t in parsed.enums.values() for m in t.members}
        self.equations = {}
        self.ordered = {}
        self.active = []
        self.sources = {}
        for kind, eq in parsed.equations:
            if kind == "emit" and self.roles.get(eq.name) != "output":
                raise SpecError(f"declare output {eq.name!r} before emitting it", eq.at)
            if eq.name in self.equations:
                raise SpecError(f"multiple definitions of {eq.name!r}", eq.at)
            self.equations[eq.name] = eq
        for kind, s in parsed.declarations:
            if kind == "output" and s.name not in self.equations:
                raise SpecError(f"missing 'emit {s.name} as ...' for output", s.at)
            self.sources[s.name] = {kind} if kind in ("state", "input") else set()

    def resolve(self, name):
        if name in self.ordered:
            return
        eq = self.equations[name]
        if name in self.active:
            cycle = self.active[self.active.index(name) :] + [name]
            raise SpecError("combinational cycle through " + " -> ".join(cycle), eq.at)
        self.active.append(name)
        try:
            expected = self.types.get(name)
            if self.p.phrases and expected is None:
                # English local definitions are facts introduced by 'exactly when'.
                expected = BOOL
            value = self.check(eq.expr, expected)
        except WidthNeeded as err:
            raise SpecError(f"{err} in definition of {name!r}", err.at) from None
        finally:
            self.active.pop()
        self.types[name] = value.type
        self.ordered[name] = replace(eq, expr=value)
        self.sources[name] = self.dependencies(value)

    def dependencies(self, expr):
        if expr.op == "ref":
            return self.sources[expr.value]
        if expr.op == "next":
            return {"next"}
        return set().union(*(self.dependencies(arg) for arg in expr.args))

    def pair(self, first, second, expected, post):
        try:
            a = self.check(first, expected, post)
        except WidthNeeded:
            b = self.check(second, expected, post)
            a = self.check(first, b.type, post)
        else:
            b = self.check(second, a.type, post)
        return a, b

    def check(self, expr: Expr, expected=None, post=False):
        op, value, args = expr.op, expr.value, expr.args

        def unsigned(arg):
            if arg.type.kind != "unsigned":
                raise SpecError(f"{op} needs an unsigned operand, found {arg.type}", arg.at)

        if op == "literal":
            if expr.type is not None and expr.type.accepts(value):
                # A linked expression may already contain resolved enum literals.
                typ = expr.type
            elif type(value) is bool:
                typ = BOOL
            elif expected is None:
                raise WidthNeeded(
                    "integer needs a width from a declaration or another operand", expr.at
                )
            elif expected.kind != "unsigned" or not expected.accepts(value):
                raise SpecError(f"{value} does not fit {expected}", expr.at)
            else:
                typ = expected
        elif op == "ref":
            if value in self.members:
                typ = self.members[value]
                op = "literal"
            else:
                if value in self.equations:
                    self.resolve(value)
                if value not in self.types:
                    names = set(self.types) | set(self.equations) | set(self.members)
                    close = get_close_matches(value, sorted(names), n=1)
                    hint = f". Did you mean {close[0]!r}?" if close else ""
                    raise SpecError(f"unknown name {value!r}{hint}", expr.at)
                typ = self.types[value]
        elif op == "next":
            if not post or self.roles.get(value) != "state":
                raise SpecError(
                    "'next' needs a state name in a same-step requirement or cover", expr.at
                )
            typ = self.types[value]
        elif op in ("and", "or", "xor", "not"):
            args = tuple(self.check(a, BOOL, post) for a in args)
            typ = BOOL
        elif op == "if":
            test = self.check(args[0], BOOL, post)
            yes, no = self.pair(args[1], args[2], expected, post)
            args, typ = (test, yes, no), yes.type
        elif op in ("eq", "ne", "lt", "le", "gt", "ge"):
            args = self.pair(*args, None, post)
            if op not in ("eq", "ne"):
                unsigned(args[0])
            typ = BOOL
        elif op in ("resize", "bit", "concat"):
            try:
                args = tuple(self.check(a, None, post) for a in args)
            except WidthNeeded:
                if op != "resize":
                    raise
                args = (self.check(args[0], Type("unsigned", value), post),)
            for a in args:
                unsigned(a)
            if op == "bit":
                if value >= args[0].type.width:
                    raise SpecError(f"bit {value} is outside {args[0].type}", expr.at)
                typ = BOOL
            elif op == "resize":
                typ = Type("unsigned", value)
            else:
                width = sum(a.type.width for a in args)
                if width > 256:
                    raise SpecError("concat result exceeds 256 bits", expr.at)
                typ = Type("unsigned", width)
        else:
            if op == "bnot":
                args = (self.check(args[0], expected, post),)
            else:
                args = self.pair(*args, expected, post)
            unsigned(args[0])
            typ = args[0].type
        if expected is not None and typ != expected:
            raise SpecError(f"expected {expected}, found {typ}", expr.at)
        return replace(expr, op=op, type=typ, args=args)

    def build(self):
        def group(kind):
            return tuple(s for k, s in self.p.declarations if k == kind)

        for name in self.equations:
            self.resolve(name)
        updates = {}
        for eq in self.p.updates:
            if self.roles.get(eq.name) != "state":
                raise SpecError(f"only state can be updated, found {eq.name!r}", eq.at)
            if eq.name in updates:
                raise SpecError(f"multiple updates for {eq.name!r}", eq.at)
            updates[eq.name] = replace(eq, expr=self.check(eq.expr, self.types[eq.name]))
        for s in group("state"):
            if s.name not in updates:
                raise SpecError(f"missing update for state {s.name!r}", s.at)
        labels = set()
        claims = []
        for claim in self.p.claims:
            if claim.label in labels:
                raise SpecError(f"duplicate claim label {claim.label!r}", claim.at)
            labels.add(claim.label)
            trigger = self.check(claim.trigger, BOOL) if claim.trigger else None
            post = claim.kind in ("require", "cover") and claim.within is None
            test = self.check(claim.test, BOOL, post)
            deps = self.dependencies(test)
            if claim.kind == "assume" and "state" in deps:
                raise SpecError("assumptions may depend only on inputs and constants", claim.at)
            if claim.kind == "invariant" and "input" in deps:
                raise SpecError("invariants may depend only on state and constants", claim.at)
            claims.append(replace(claim, trigger=trigger, test=test))
        if not group("state") and not group("output"):
            raise SpecError("a spec needs at least one state or output")
        return Model(
            self.p.name,
            self.p.intent,
            tuple(self.p.enums.values()),
            group("constant"),
            group("input"),
            group("state"),
            group("output"),
            tuple(self.ordered.values()),
            tuple(updates.values()),
            tuple(claims),
            self.p.phrases,
            opposites=self.p.opposites,
        )


@dataclass(frozen=True)
class Compilation:
    """The closed model plus optional English source and synthesis evidence."""

    model: Model
    expanded: str | None = None
    synthesis: str | None = None
    certificate: str | None = None
    ties: int = 0
    # Retain decision-level evidence before hidden deadline state is introduced.
    hard_alternative: str | None = None
    tied_alternative: str | None = None
    # The synthesized decisions and any memory used by their proven policy.
    policy_symbols: tuple[str, ...] = ()
    dependencies: dict[Path, str] = field(default_factory=dict)
    # Architectural metadata for review. The closed IR contains the actual circuit.
    ranges: dict[str, dict[str, tuple[int, int]]] = field(default_factory=dict)

    def dependency_hashes(self, spec):
        """Record the exact transitive inputs by project-relative path."""
        root = Path(spec).parent.resolve()
        return {
            p.relative_to(root).as_posix(): digest
            for p, digest in sorted(self.dependencies.items())
        }

    def check_dependencies(self):
        from hashlib import sha256

        for path, digest in self.dependencies.items():
            if sha256(path.read_bytes()).hexdigest() != digest:
                raise SpecError(f"included file {path.name} changed during verification")

    @classmethod
    def from_sentences(cls, model, rows, **evidence):
        return cls(model, "".join(f"{sentence}.\n" for _, sentence in rows), **evidence)


def compile_document(
    source: str,
    *,
    include_certificate: bool = False,
    base_dir: str | Path | None = None,
    _stack: tuple[Path, ...] = (),
    _resolver=None,
) -> Compilation:
    try:
        from .behavior import lower_sentences
        from .english import English, _sentences

        if not re.match(r"(?:\s|#[^\n]*)*(?:this\b|the\s+system\s+contains\b)", source, re.I):
            return Compilation(Checker(Parser(source).parse()).build())
        rows = list(_sentences(source))
        if rows and rows[0][1].lower().startswith("the system contains "):
            rows.insert(0, (rows[0][0], "This specification describes a connected system"))
        dependencies = {}
        start = 2 if len(rows) > 1 and rows[1][1].lower().startswith("its purpose is ") else 1
        if len(rows) > start and rows[start][1].lower().endswith('" for this behavior'):
            from .composition import Library
            from .templates import behavior

            library = Library({}, base_dir, _stack, include_certificate, _resolver)
            rows = behavior(rows, library)
            dependencies = library.dependencies
        if any(
            s.lower().startswith(("the system contains ", "include ", 'use "')) for _, s in rows
        ):
            from .composition import compose

            document = compose(rows, base_dir, _stack, include_certificate, _resolver)
            return replace(document, dependencies=dependencies | document.dependencies)
        interfaces = [r for r in rows if re.fullmatch(r"the .+ interface carries .+", r[1], re.I)]
        if interfaces:
            rows = [r for r in rows if r not in interfaces]
        rows = lower_sentences(rows)
        if any(
            s.lower().startswith(
                ("the system chooses ", "the system decides whether ", "the system controls ")
            )
            for _, s in rows
        ):
            from .synthesis import synthesize

            document = synthesize(rows, include_certificate)
        else:
            document = Compilation.from_sentences(Checker(English(rows).parse()).build(), rows)
        if interfaces:
            from .composition import declare_interfaces

            document = declare_interfaces(document, interfaces)
        return replace(document, dependencies=dependencies)
    except RecursionError:
        raise SpecError("expression or dependency chain is too deeply nested") from None


def compile_text(source: str, *, base_dir: str | Path | None = None) -> Model:
    return compile_document(source, base_dir=base_dir).model


def load(path: str | Path) -> Model:
    path = Path(path)
    return compile_document(
        path.read_text(encoding="utf-8"), base_dir=path.parent, _stack=(path.resolve(),)
    ).model
