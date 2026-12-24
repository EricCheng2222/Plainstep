"""Elaborate named, synchronous IP connections into the ordinary transition IR."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from difflib import get_close_matches
from hashlib import sha256
from pathlib import Path

from .behavior import is_claim
from .compiler import Checker, Compilation, compile_document
from .english import English, _stem, checked_phrase
from .ir import BOOL, Claim, ConnectionCheck, Equation, Expr, Instance, Signal, SpecError

_INCLUDE = re.compile(r'include "([^"]+)"(?: as (.+))?', re.I)
_BEGIN = re.compile(r"the definition of (.+) follows", re.I)
_END = "end of definition"
_CHECK = "check the connections with arbitrary outputs from "
_END_CHECK = "end of connection checks"
_CONTAINS = re.compile(r"the system contains (.+) called ([a-z]+(?:-[a-z]+)*)", re.I)
_INTERFACE = re.compile(r"the (.+) interface carries (.+)", re.I)
_CLOCK = {
    "both components share the same clock and reset",
    "all components share the same clock and reset",
}


def _key(text):
    return re.sub("[- ]", "_", _stem(text.lower().removeprefix("whether ")))


def _name(text, at):
    return _key(checked_phrase(text.lower(), at))


def _known(name, choices, kind, at):
    if name not in choices:
        near = get_close_matches(name, choices, n=1)
        hint = f". Did you mean {near[0]!r}?" if near else ""
        raise SpecError(f"unknown {kind} {name!r}{hint}", at)
    return name


def _text(rows):
    return "".join(sentence + ".\n" for _, sentence in rows)


def declare_interfaces(document, rows):
    """A bundle records names only. Direction and type come from each port."""
    model = document.model
    groups = dict(model.interfaces)
    ports = {s.name: s for s in model.inputs + model.outputs}
    for at, sentence in rows:
        title, items = _INTERFACE.fullmatch(sentence).groups()
        key = _name(title, at)
        if key in groups or key + "_interface" in ports:
            raise SpecError(f"duplicate or ambiguous interface {title!r}", at)
        items = re.split(r", (?:and )?| and ", items.lower())
        names = tuple(_key(item) for item in items)
        for name, item in zip(names, items, strict=True):
            _known(name, ports, f"port in the {title} interface", at)
            if item.startswith("whether ") and ports[name].type != BOOL:
                raise SpecError(f"'whether' requires a Boolean port, found {name}", at)
        if len(set(names)) != len(names):
            raise SpecError(f"duplicate port in the {title} interface", at)
        groups[key] = names
    return replace(
        document, model=replace(model, interfaces=groups), expanded=document.expanded + _text(rows)
    )


def _definitions(rows):
    """An expansion includes its own definitions and needs no filesystem lookup."""
    main, bodies = [], {}
    index = 0
    while index < len(rows):
        at, sentence = rows[index]
        index += 1
        if not (match := _BEGIN.fullmatch(sentence)):
            if sentence.lower() == _END:
                raise SpecError("unexpected end of definition", at)
            main.append((at, sentence))
            continue
        key = _name(match[1], at)
        if key in bodies:
            raise SpecError(f"duplicate definition of {key!r}", at)
        start = index
        level = 1
        while index < len(rows):
            line = rows[index][1]
            level += int(bool(_BEGIN.fullmatch(line))) - int(line.lower() == _END)
            index += 1
            if not level:
                break
        if level or index - 1 == start:
            raise SpecError(
                "expected a component specification followed by 'End of definition.'", at
            )
        bodies[key] = _text(rows[start : index - 1])
    return main, bodies


class Resolver:
    """One immutable snapshot per source file, scoped to a single build."""

    def __init__(self, base, certificate):
        self.root = base.resolve() if base is not None else None
        self.certificate = certificate
        self.cache = {}
        self.sources = {}

    def resolve(self, base, filename, at):
        if base is None:
            raise SpecError("provide base_dir to resolve a component file", at)
        name = Path(filename)
        if (
            name.is_absolute()
            or name.suffix != ".english"
            or not re.fullmatch(r"[a-zA-Z0-9_. /-]+", filename)
        ):
            raise SpecError(f"expected a relative .english filename, found {filename!r}", at)
        try:
            path = (base / name).resolve()
        except (OSError, RuntimeError) as exc:
            raise SpecError(f"cannot resolve {filename!r}: {exc}", at) from None
        if not path.is_relative_to(self.root):
            raise SpecError(f"include {filename!r} escapes the project directory", at)
        if not path.is_file():
            raise SpecError(f"missing component file {filename!r} relative to {base.name}/", at)
        return path

    def source(self, path, at):
        if path not in self.sources:
            try:
                data = path.read_bytes()
                source = data.decode("utf-8")
            except (OSError, UnicodeError) as exc:
                raise SpecError(f"cannot read {path.name}: {exc}", at) from None
            self.sources[path] = source, sha256(data).hexdigest()
        return self.sources[path]

    def read(self, path, stack, at):
        if path in stack:
            chain = " -> ".join(p.name for p in (*stack, path))
            raise SpecError(f"recursive component definitions: {chain}", at)
        if path not in self.cache:
            source, digest = self.source(path, at)
            label = path.relative_to(self.root).as_posix()
            doc = self.compile(source, label, at, path.parent, (*stack, path))
            self.cache[path] = (doc, digest)
        return self.cache[path]

    def compile(self, source, label, at, base, stack):
        try:
            doc = compile_document(
                source,
                base_dir=base,
                _stack=stack,
                _resolver=self,
                include_certificate=self.certificate,
            )
        except SpecError as exc:
            raise SpecError(exc.diagnostic(label, source), at) from None
        if doc.expanded is None:
            raise SpecError(f"expected controlled English in {label}", at)
        return doc


class Library:
    """Includes introduce local component names. Nothing is pasted into the caller."""

    def __init__(self, bodies, base_dir, stack, certificate, resolver):
        self.bodies = bodies
        self.base = Path(base_dir).resolve() if base_dir is not None else None
        self.stack = stack
        self.resolver = resolver or Resolver(self.base, certificate)
        self.includes = {}
        self.documents = {}
        self.dependencies = {}

    def include(self, sentence, at):
        match = _INCLUDE.fullmatch(sentence)
        if not match:
            raise SpecError('expected Include "file.english" as the component name.', at)
        filename, alias = match.groups()
        key = _name(alias or Path(filename).stem.replace("_", " "), at)
        if key in self.includes or key in self.bodies:
            raise SpecError(f"duplicate definition of {key!r}", at)
        path = self.resolver.resolve(self.base, filename, at)
        self.includes[key] = (path, at)

    def siblings(self, key):
        if self.base is None:
            return []
        return sorted(
            p
            for p in self.base.iterdir()
            if p.suffix == ".english" and re.sub(r"[ -]", "_", p.stem.lower()) == key
        )

    def load(self, key, at):
        if key in self.documents:
            return self.documents[key]
        if key in self.bodies:
            # Closed expansions must remain buildable away from the source tree.
            doc = self.resolver.compile(self.bodies[key], key, at, None, self.stack)
        else:
            if self.includes or self.bodies:
                _known(key, self.includes.keys() | self.bodies.keys(), "component", at)
                path, at = self.includes[key]
            else:
                if self.base is None:
                    raise SpecError(f"provide base_dir or an inline definition for {key!r}", at)
                paths = self.siblings(key)
                if not paths:
                    raise SpecError(
                        f"missing component {key!r}. Expected sibling {key}.english", at
                    )
                if len(paths) != 1:
                    raise SpecError(
                        f"ambiguous component {key!r}: " + ", ".join(p.name for p in paths), at
                    )
                path = self.resolver.resolve(self.base, paths[0].name, at)
            doc, self.dependencies[path] = self.resolver.read(path, self.stack, at)
        self.dependencies.update(doc.dependencies)
        self.documents[key] = doc
        return doc

    def check_used(self):
        for key, (_, at) in self.includes.items():
            if key not in self.documents:
                raise SpecError(f"unused include for {key!r}", at)
        if unknown := self.bodies.keys() - self.documents.keys():
            raise SpecError("unused component definition: " + ", ".join(sorted(unknown)))


@dataclass(frozen=True)
class Pin:
    instance: str
    role: str
    signal: Signal
    phrase: str

    @property
    def name(self):
        return self.signal.name

    @property
    def path(self):
        return self.instance + "." + self.name

    def describe(self):
        return f'"{self.phrase}" of the {self.instance.replace("_", "-")}'


class Wiring:
    def __init__(self, instances, locations):
        self.models = instances
        self.locations = locations
        self.pins = {}
        for name, m in instances.items():
            self.pins[name] = {
                s.name: Pin(name, role, s, m.phrases.get(s.name, s.name.replace("_", " ")))
                for role, signals in (
                    ("input", m.inputs),
                    ("output", m.outputs),
                    ("state", m.states),
                )
                for s in signals
            }
        self.drivers = {}
        self.exposed = {}
        self.names = {}
        self.at = None
        self.lines = []
        self.interfaces = []

    def endpoint(self, text):
        match = re.fullmatch(r'("[^"]+"|.+) of (?:the )?([a-z]+(?:-[a-z]+)*)', text)
        if not match:
            raise SpecError(
                f"expected a signal or interface 'of the component', found {text!r}", self.at
            )
        item, name = match.groups()
        name = _known(_key(name), self.models, "instance", self.at)
        if '"' in item and not re.fullmatch(r'"[^"]+"', item):
            raise SpecError("quote the whole pin name with matching double quotes", self.at)
        if item.endswith(" interface"):
            groups = self.models[name].interfaces
            label = _known(_key(item[:-10]), groups, f"interface of {name}", self.at)
            return label, [self.pins[name][k] for k in groups[label]]
        item = item.strip('"')
        key = _known(_key(item), self.pins[name], f"pin of {name}", self.at)
        pin = self.pins[name][key]
        if item.startswith("whether ") and pin.signal.type != BOOL:
            raise SpecError(f"'whether' requires a Boolean pin, found {pin.path}", self.at)
        if pin.role == "state" and self.models[name].instances:
            raise SpecError(f"{pin.path} is private. Expose it in the inner system first", self.at)
        return None, [pin]

    def driver(self, pin, source):
        if pin in self.drivers:
            other = self.drivers[pin]
            origin = other.path if other else "the external interface"
            raise SpecError(f"multiple drivers for {pin.path}, already driven by {origin}", self.at)
        self.drivers[pin] = source

    def connect(self, text):
        # An explicit wire always points from source to sink. For a bundle,
        # both directions are determined independently by the port declarations.
        parts = re.split(r'(?<=\w) to (?=(?:[^"]*"[^"]*")*[^"]*$)', text)
        if len(parts) != 2:
            raise SpecError("use 'Connect ... of the source to ... of the destination.'", self.at)
        a, left = self.endpoint(parts[0])
        b, right = self.endpoint(parts[1])
        if a != b:
            raise SpecError(
                f"incompatible interfaces {a!r} and {b!r}. Connect individual pins explicitly",
                self.at,
            )
        if a:
            other = {pin.name: pin for pin in right}
            diff = {pin.name for pin in left} ^ set(other)
            if diff:
                raise SpecError(
                    f"{a} interface has unmatched pins: " + ", ".join(sorted(diff)), self.at
                )
            right = [other[pin.name] for pin in left]
        for src, dst in zip(left, right, strict=True):
            if a and src.role == "input":
                src, dst = dst, src
            if src.role != "output" or dst.role != "input":
                raise SpecError(
                    f"expected output to input, found {src.path} ({src.role}) "
                    f"to {dst.path} ({dst.role})",
                    self.at,
                )
            if src.signal.type != dst.signal.type:
                raise SpecError(
                    f"type mismatch: {src.path} ({src.signal.type}) and "
                    f"{dst.path} ({dst.signal.type})",
                    self.at,
                )
            self.driver(dst, src)
            self.lines.append(f"Connect {src.describe()} to {dst.describe()}.")

    def expose(self, text):
        match = re.fullmatch(r"(.+ of (?:the )?[a-z-]+)(?: as (.+))?", text)
        if not match:
            raise SpecError("expected 'Expose ... of the component [as ...].'", self.at)
        group, pins = self.endpoint(match[1])
        alias = match[2]
        for pin in pins:
            if pin in self.exposed:
                raise SpecError(f"duplicate exposure of {pin.path}", self.at)
            phrase = pin.phrase
            if alias:
                if alias.startswith("whether ") and pin.signal.type != BOOL:
                    raise SpecError(f"'whether' requires a Boolean pin, found {pin.path}", self.at)
                phrase = alias + " " + _stem(pin.phrase) if group else alias
                phrase = phrase.removeprefix("whether ")
            key = _name(phrase, self.at)
            if key in self.names:
                raise SpecError(
                    f"ambiguous external name {key!r} for {pin.path} and "
                    f"{self.names[key].path}. Give one an 'as' name",
                    self.at,
                )
            self.names[key] = pin
            self.exposed[pin] = (key, phrase, self.at)
            if pin.role == "input":
                self.driver(pin, None)
            rename = f" as {phrase}" if alias else ""
            self.lines.append(f"Expose {pin.describe()}{rename}.")
        if group:
            # Preserve the named bundle across the boundary. Expansion emits
            # its declaration explicitly so per-pin text retains this contract.
            title = (alias + " " if alias else "") + group.replace("_", " ")
            members = [
                ("whether " if p.signal.type == BOOL else "") + self.exposed[p][1] for p in pins
            ]
            if len(members) > 2:
                members[-1] = "and " + members[-1]
            items = (" and " if len(members) == 2 else ", ").join(members)
            self.interfaces.append((self.at, f"The {_stem(title)} interface carries {items}"))

    def validate(self):
        missing = [
            p
            for pins in self.pins.values()
            for p in pins.values()
            if p.role == "input" and p not in self.drivers
        ]
        if missing:
            raise SpecError(
                "undriven inputs: "
                + ", ".join(p.path for p in missing)
                + ". Connect or expose every input",
                self.locations[missing[0].instance],
            )


def _rewrite(expr, names, at):
    value = names[expr.value] if expr.op in ("ref", "next") else expr.value
    return replace(expr, value=value, at=at, args=tuple(_rewrite(e, names, at) for e in expr.args))


def _refs(expr):
    if expr.op == "ref":
        yield expr.value
    for arg in expr.args:
        yield from _refs(arg)


def _connected_assumptions(model, connected):
    """Propagate dependence through aliases before substituting any wires."""
    if not connected or not model.assumptions:
        return {}
    depends = {k: {path} for k, path in connected.items()}

    def origins(expr):
        return set().union(*(depends.get(name, ()) for name in _refs(expr)))

    for eq in model.equations:
        depends[eq.name] = origins(eq.expr)
    return {c.label: sorted(paths) for c in model.assumptions if (paths := origins(c.test))}


def _pin_terms(language, sentence, wiring, mappings):
    """Bind a bracketed endpoint to the actual net without exposing a new port."""
    if "@" in sentence:
        raise SpecError("unexpected @ in a requirement", language.at)

    def term(match):
        wiring.at = language.at
        group, pins = wiring.endpoint(match[1])
        if group or pins[0].role == "state":
            raise SpecError("name a single input or output pin in brackets", language.at)
        pin = pins[0]
        token = f"@{pin.path}"
        language.symbols[token] = mappings[pin.instance][pin.name], True
        return token

    return re.sub(r"\[([^\[\]]+)\]", term, sentence)


def _lower(header, wiring, claims):
    language = English(header)
    parsed = language.parse()
    # The children were type checked independently. Re-check the closed equations
    # with the usual dependency sorter, including cycles through multiple blocks.
    phrases = {}
    identifiers = {}
    mappings = {}
    instances = []

    def reserve(key, origin, phrase, at):
        if key in identifiers:
            raise SpecError(f"ambiguous name {key!r} for {origin} and {identifiers[key]}", at)
        identifiers[key] = origin
        phrases[key] = phrase

    for pin, (key, phrase, at) in wiring.exposed.items():
        reserve(key, pin.path, phrase, at)
        language.at = at
        role = "input" if pin.role == "input" else "output"
        if pin.signal.type == BOOL:
            opposite = wiring.models[pin.instance].opposites.get(pin.name)
            pair = " or " + opposite if opposite and " is " in phrase else ""
            language.fact(phrase + pair, role)
        else:
            language.bind(phrase, role)
        parsed.declarations.append((role, Signal(key, pin.signal.type, at)))

    # Choices stay local until the caller exposes or explicitly names a pin.
    visible = {pin: at for pin, (_, _, at) in wiring.exposed.items()}
    for at, sentence in claims:
        wiring.at = at
        for endpoint in re.findall(r"\[([^\[\]]+)\]", sentence.lower()):
            group, pins = wiring.endpoint(endpoint)
            if not group:
                visible[pins[0]] = at
    for pin, at in visible.items():
        typ = pin.signal.type
        if not typ.members:
            continue
        if typ.name in parsed.enums and parsed.enums[typ.name] != typ:
            raise SpecError(f"conflicting public choice declarations for {typ.name}", at)
        parsed.enums[typ.name] = typ
        for member in typ.members:
            if member in language.roles and language.roles[member] != "member":
                raise SpecError(f"ambiguous public choice {member!r}", at)
            phrase = wiring.models[pin.instance].phrases.get(member, member.replace("_", " "))
            language.roles[member] = "member"
            language.symbols[phrase] = member, True
            phrases[member] = phrase

    for alias, m in wiring.models.items():
        names = mappings[alias] = {}
        at = wiring.locations[alias]
        for kind, group in (("constant", m.constants), ("state", m.states), ("wire", m.equations)):
            for s in group:
                pin = wiring.pins[alias].get(s.name)
                if kind == "wire" and pin in wiring.exposed:
                    names[s.name] = wiring.exposed[pin][0]
                    continue
                key = names[s.name] = f"{alias}_{s.name}"
                phrase = m.phrases.get(s.name, s.name.replace("_", " "))
                reserve(key, f"{alias}.{s.name}", f"{phrase} of the {alias}", at)
                if kind != "wire":
                    parsed.declarations.append((kind, replace(s, name=key, at=at)))

    for alias, m in wiring.models.items():
        names = mappings[alias]
        at = wiring.locations[alias]
        connected = {}
        for s in m.inputs:
            pin = wiring.pins[alias][s.name]
            driver = wiring.drivers[pin]
            if driver is None:
                names[s.name] = wiring.exposed[pin][0]
            else:
                names[s.name] = mappings[driver.instance][driver.name]
                connected[s.name] = f"{driver.path} -> {pin.path}"
        instances.append(Instance(alias, m, {k: names[k] for k in wiring.pins[alias]}))
        for eq in m.equations:
            key = names[eq.name]
            kind = "emit" if key in wiring.names else "let"
            parsed.equations.append((kind, Equation(key, _rewrite(eq.expr, names, at), at)))
        for eq in m.updates:
            parsed.updates.append(Equation(names[eq.name], _rewrite(eq.expr, names, at), at))
        obligations = _connected_assumptions(m, connected)
        for c in m.claims:
            internal = c.label in obligations
            prefix = "Input contract of " if internal else ""
            via = " via " + ", ".join(obligations[c.label]) if internal else ""
            label = f"{prefix}{alias} (line {c.at.line}){via} — {c.label}"
            parsed.claims.append(
                replace(
                    c,
                    label=label,
                    at=at,
                    kind="require" if internal else c.kind,
                    test=_rewrite(c.test, names, at),
                    trigger=_rewrite(c.trigger, names, at) if c.trigger else None,
                )
            )

    taps = {}
    for pin, (key, phrase, at) in wiring.exposed.items():
        if pin.role != "state":
            continue
        # An exposed register is an observation of its old value, never a
        # second register. Its next value can still be used in a system claim.
        internal = taps[key] = mappings[pin.instance][pin.name]
        subject = phrase.partition(" is ")[0] if pin.signal.type == BOOL else phrase
        if subject in language.states:
            raise SpecError(f"ambiguous exposed state {subject!r}", at)
        language.states[subject] = internal, pin.signal.type
        if key in language.meanings:
            language.meanings[internal] = language.meanings[key]
            parsed.phrases[internal] = phrase
        ref = Expr("ref", at, value=internal)
        parsed.equations.append(("emit", Equation(key, ref, at)))
        test = Expr("eq", at, (Expr("ref", at, value=key), ref))
        parsed.claims.append(Claim("require", f"Report {phrase} from {pin.path}.", test, at))
    checks = []
    boundary = None
    for at, sentence in claims:
        language.at = at
        text = sentence.lower()
        if text.startswith(_CHECK):
            if boundary:
                raise SpecError("finish the previous connection checks first", at)
            names = re.split(r", (?:and )?| and ", text.removeprefix(_CHECK))
            boundary = tuple(_known(_name(k, at), wiring.models, "instance", at) for k in names)
            if len(set(boundary)) != len(boundary):
                raise SpecError("duplicate instance in connection checks", at)
            if any(not wiring.models[k].outputs for k in boundary):
                raise SpecError("each arbitrary component needs an output", at)
            start = len(parsed.claims)
            continue
        if text == _END_CHECK:
            if not boundary or len(parsed.claims) == start:
                raise SpecError("expected one or more connection requirements", at)
            checks.append(ConnectionCheck(boundary, tuple(range(start, len(parsed.claims)))))
            boundary = None
            continue
        if boundary and not text.startswith("require "):
            raise SpecError("use unconditional 'Require' sentences in connection checks", at)
        if text.startswith("assume that ") and "[" in text:
            raise SpecError("a system assumption may mention only public inputs", at)
        language.claim(_pin_terms(language, text, wiring, mappings), sentence)
        claim = parsed.claims[-1]
        if boundary and (claim.trigger or claim.within or claim.kind != "require"):
            raise SpecError("use unconditional connection requirements", at)
        if claim.kind == "assume" and any(
            key in wiring.names and wiring.names[key].role != "input" for key in _refs(claim.test)
        ):
            raise SpecError(
                "a system assumption may mention only public inputs. Use 'Require' for outputs", at
            )
        if claim.kind == "invariant" and taps:
            # A register invariant is about actual state, independent of how
            # the observation port is implemented in an alternative design.
            names = {name: taps.get(name, name) for name in _refs(claim.test)}
            parsed.claims[-1] = replace(claim, test=_rewrite(claim.test, names, at))
    if boundary:
        raise SpecError("expected 'End of connection checks.'", language.at)
    # Hidden outputs may be words or choices, unlike ordinary English fact aliases.
    parsed.phrases = {}
    checker = Checker(parsed)
    for typ in parsed.enums.values():
        for member in typ.members:
            if member in identifiers or checker.members[member] != typ:
                raise SpecError(f"ambiguous choice {member!r} across components", header[0][0])
    flat = checker.build()
    types = tuple(dict.fromkeys(t for m in wiring.models.values() for t in m.enums))
    model = replace(
        flat,
        instances=tuple(instances),
        phrases=phrases,
        enums=types,
        connection_checks=tuple(checks),
    )
    model.modules()  # Ensure that every module name denotes just one implementation.
    return model


def compose(rows, base_dir, stack, certificate, resolver):
    from .patterns import expand_connections

    rows, bodies = _definitions(rows)
    start = 2 if len(rows) > 1 and rows[1][1].lower().startswith("its purpose is ") else 1
    header = rows[:start]
    library = Library(bodies, base_dir, stack, certificate, resolver)
    # File declarations are order independent, including forward references.
    for at, sentence in rows[start:]:
        if sentence.lower().startswith("include "):
            library.include(sentence, at)
    body, assignments = expand_connections(rows[start:], header[0][1], library)
    declarations, actions, claims, interfaces, defaults = [], [], [], [], []
    instances, locations, documents = {}, {}, {}
    clock = None
    for at, sentence in body:
        text = sentence.lower()
        if text.startswith("include "):
            continue
        if match := _CONTAINS.fullmatch(sentence):
            kind, alias = (_name(name, at) for name in match.groups())
            if alias in instances:
                raise SpecError(
                    f"duplicate instance {alias!r}, first declared on line {locations[alias].line}",
                    at,
                )
            documents[alias] = library.load(kind, at)
            instances[alias] = documents[alias].model
            locations[alias] = at
            declarations.append((at, sentence))
        elif text.startswith("by default, expose "):
            defaults.append((at, text.removeprefix("by default, expose ")))
        elif text == "by default, all components share the same clock and reset":
            if not clock:
                clock = at, "All components share the same clock and reset"
        elif text in _CLOCK:
            if clock:
                raise SpecError("duplicate clock and reset declaration", at)
            clock = at, sentence
        elif (
            "clock" in text.split()
            and not is_claim(sentence)
            and not text.startswith(("connect ", "expose "))
        ):
            raise SpecError(
                "clock-domain crossing is unsupported. Declare a shared clock and reset", at
            )
        elif text.startswith(("connect ", "expose ")):
            actions.append((at, text))
        elif _INTERFACE.fullmatch(sentence):
            interfaces.append((at, sentence))
        elif text.startswith(_CHECK) or text == _END_CHECK or is_claim(sentence):
            claims.append((at, sentence))
        else:
            raise SpecError(f"unrecognized composition sentence {sentence!r}", at)
    if not instances:
        raise SpecError(
            "declare a component with 'The system contains ... called ...'", header[0][0]
        )
    library.check_used()
    if not clock and any(model.states for model in instances.values()):
        raise SpecError(
            "declare 'All components share the same clock and reset.'", declarations[0][0]
        )
    if clock and clock[1].lower().startswith("both ") and len(instances) != 2:
        raise SpecError("'Both components' requires exactly two instances", clock[0])
    wiring = Wiring(instances, locations)
    for at, text in actions:
        wiring.at = at
        if text.startswith("connect "):
            wiring.connect(text[8:])
        else:
            wiring.expose(text[7:])
    for at, text in defaults:
        wiring.at = at
        _, pins = wiring.endpoint(text.partition(" as ")[0])
        if all(pin not in wiring.exposed and pin not in wiring.drivers for pin in pins):
            wiring.expose(text)
    wiring.validate()
    model = _lower(header, wiring, claims)
    interfaces = wiring.interfaces + interfaces
    expanded = _text(header + declarations + ([clock] if clock else []))
    expanded += "".join(line + "\n" for line in wiring.lines)
    expanded += _text(claims + interfaces)
    for name, doc in library.documents.items():
        expanded += f"\nThe definition of {name.replace('_', ' ')} follows.\n"
        expanded += doc.expanded + "End of definition.\n"
    policies = {name: doc for name, doc in library.documents.items() if doc.synthesis}
    ranges = {k: v for doc in library.documents.values() for k, v in doc.ranges.items()}
    if assignments:
        ranges[model.name] = assignments
    result = Compilation(
        model,
        expanded,
        synthesis="\n\n".join(f"Component {k}\n{doc.synthesis}" for k, doc in policies.items())
        or None,
        certificate="\n(reset)\n".join(
            f"; Component {k}\n{doc.certificate}" for k, doc in policies.items() if doc.certificate
        )
        or None,
        policy_symbols=tuple(
            child.bindings[key]
            for child in model.instances
            for key in documents[child.name].policy_symbols
        ),
        ties=sum(d.ties for d in library.documents.values()),
        dependencies=library.dependencies,
        ranges=ranges,
    )
    if interfaces:
        result = replace(declare_interfaces(result, interfaces), expanded=expanded)
    return result
