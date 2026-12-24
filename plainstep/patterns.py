"""Elaborate named component groups and user-defined connection patterns."""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import combinations, pairwise, permutations, product

from .behavior import number
from .composition import _CONTAINS, _definitions, _key, _known, _name
from .english import _number, _stem
from .groups import _members
from .ir import Location, SpecError
from .templates import Expansion, read_pattern

_ALIAS = r"[a-z]+(?:-[a-z]+)*"
_USE = re.compile(r'use "([^"]+)" as (.+) pattern', re.I)
_GROUP = re.compile(rf"the system contains ([\w-]+) ({_ALIAS})s called (.+)")
_TREAT = re.compile(rf"treat (.+) as ({_ALIAS})s")
_SIDE = rf"(?:all ([\w-]+) ({_ALIAS})s|(?:the )?({_ALIAS}))"
_ROUTE = re.compile(rf"connect {_SIDE} to {_SIDE} through (.+?)(?: called ({_ALIAS}))?$")
_ASSIGN = re.compile(rf"assign (?:the )?({_ALIAS}) ([a-z -]+?) (\S+) through (\S+)")
_RANGE = re.compile(
    r'each ([a-z]+) needs a disjoint range of ([a-z -]+) within "([^"]+)" of (?:the|each) ([a-z]+)'
)


def _value(word, at):
    value = int(word, 16) if re.fullmatch(r"0x[0-9a-f]{1,64}", word) else _number(word)
    if value is None:
        raise SpecError(f"expected a nonnegative range endpoint, found {word!r}", at)
    return value


def _group(names, at):
    items = _members(names, at, limit=256)
    if not all(re.fullmatch(_ALIAS, name) for name in items):
        raise SpecError("use single-word or hyphenated instance names", at)
    return items


def _repeat(text, groups, at):
    """Repeat a wiring statement over a list, its edges or two lists."""

    def group(key):
        return groups[_known(key, groups, "component group", at)]

    if match := re.fullmatch(rf"for each ({_ALIAS}), (.+)", text):
        role, body = match.groups()
        roles, items = [f"that {role}"], ((x,) for x in group(role))
    elif match := re.fullmatch(rf"for each (adjacent |ordered )?pair of ({_ALIAS})s, (.+)", text):
        order, role, body = match.groups()
        names = group(role)
        roles = [f"the first {role}", f"the second {role}"]
        items = (
            pairwise(names)
            if order == "adjacent "
            else (permutations(names, 2) if order else combinations(names, 2))
        )
    elif match := re.fullmatch(rf"for each ({_ALIAS}) and ({_ALIAS})( in order)?, (.+)", text):
        left, right, ordered, body = match.groups()
        if left == right:
            raise SpecError("use two different groups or 'For each pair of ...'", at)
        a, b = group(left), group(right)
        if ordered and len(a) != len(b):
            raise SpecError("paired groups must have equal sizes", at)
        roles = [f"that {left}", f"that {right}"]
        items = zip(a, b, strict=True) if ordered else product(a, b)
    else:
        raise SpecError("expected a group or a pair of groups after 'For each'", at)
    if not body.startswith(("connect ", "expose ", "require ", "whenever ", "show an example ")):
        raise SpecError("repeat a connection, exposure or requirement", at)
    pattern = re.compile(r"(?<![a-z-])(?:" + "|".join(roles) + r")(?![a-z-])")
    if set(pattern.findall(body)) != set(roles):
        raise SpecError("refer to " + " and ".join(roles) + " in the repeated sentence", at)
    for values in items:
        args = dict(zip(roles, values, strict=True))
        yield at, pattern.sub(lambda m, args=args: args[m[0]], body)


@dataclass(frozen=True)
class Assignment:
    name: str
    label: str
    first: int
    last: int
    at: Location


def _ranges(label, targets, assignments, typ, at):
    result = []
    for name in targets:
        row = assignments.pop((name, label), None)
        if row is None:
            raise SpecError(f"missing assignment of {label} for {name}", at)
        if not typ.accepts(row.last):
            raise SpecError(f"{row.last} does not fit {typ}", row.at)
        result.append(row)
    result.sort(key=lambda item: item.first)
    for prev, row in pairwise(result):
        if row.first <= prev.last:
            raise SpecError(
                f"overlapping {label} for {prev.name} (line {prev.at.line}) and {row.name} at {row.first}",
                row.at,
            )
    return {row.name: (row.first, row.last) for row in result}


def _lookup(key, paths, library, at):
    if key in paths:
        return paths.pop(key)
    # A shorthand names a project file. Never search the process directory,
    # the installed package or the network for missing definitions.
    if library.base:
        folder = library.base / "patterns"
        if folder.resolve().is_relative_to(library.resolver.root) and folder.is_dir():
            hits = [
                p
                for p in folder.iterdir()
                if p.suffix == ".english" and re.sub(r"[ -]", "_", p.stem.lower()) == key
            ]
            if len(hits) == 1:
                return f"patterns/{hits[0].name}"
            if hits:
                raise SpecError(f"ambiguous pattern {key!r} in patterns/", at)
    raise SpecError(
        f'unknown connection pattern {key!r}. Declare Use "file.english" as the {key.replace("_", " ")} pattern.',
        at,
    )


@dataclass(frozen=True)
class Role:
    """Bind a pattern's formal name to one instance or an ordered group."""

    names: list[str]
    group: str | None
    plural: bool

    @classmethod
    def bind(cls, form, endpoint, groups, at):
        count, group, name = endpoint
        if group:
            names = groups[_known(group, groups, "component group", at)]
            if len(names) != number(count, at, 2, 256):
                raise SpecError(f"expected {count} {group}s, found {len(names)}", at)
        else:
            names = [name]
        if form.startswith("one ") and len(names) != 1:
            raise SpecError(f"this pattern expects {form}, found {len(names)}", at)
        return cls(names, group, form.startswith("many "))


@dataclass
class Link:
    roles: dict[str, Role]
    alias: str | None
    at: Location
    filename: str
    header: list
    body: list

    @classmethod
    def bind(cls, route, groups, at, filename, header, body):
        form = r"(one [a-z]+|many [a-z]+s)"
        match = re.fullmatch(rf"this pattern connects {form} to {form}", header[0][1].lower())
        if not match:
            raise SpecError(
                f"{filename} needs 'This pattern connects one ... to many ...s.' or another pair of roles",
                at,
            )
        roles = {}
        reserved = {
            "system",
            "link",
            "inputs",
            "outputs",
            "interfaces",
            "first",
            "last",
            "span",
            "has_gaps",
        }
        for phrase, endpoint in zip(
            match.groups(), (route.groups()[:3], route.groups()[3:6]), strict=True
        ):
            role = Role.bind(phrase, endpoint, groups, at)
            name = phrase.split()[1]
            singular = name.removesuffix("s") if role.plural else name
            if {singular, name} & reserved:
                raise SpecError(f"reserved or duplicate pattern role {name!r}", at)
            reserved.update([singular, name])
            roles[singular] = role
        return cls(roles, route[8], at, filename, header[1:], body)

    def role(self, name):
        return self.roles[_known(name, self.roles, "pattern role", self.at)]

    def defaults(self, defaults, policies):
        for _, sentence in self.header:
            text = sentence.lower()
            if m := re.fullmatch(r"by default, each ([a-z]+) is (.+)", text):
                group = self.role(m[1]).group
                if group and defaults.setdefault(group, m[2]) != m[2]:
                    raise SpecError(f"conflicting default types for {group!r}", self.at)
            elif m := re.fullmatch(r'the caller must state "([^"]+)"', text):
                policies.add(m[1])

    def expand(self, title, models, assignments, ranges):
        participants = {}
        env = {
            "system": _stem(title.lower().removeprefix("this specification describes ")),
            "link": self.alias or "link",
        }
        for key, role in self.roles.items():
            for name in role.names:
                participants[name] = models[_known(name, models, f"{key} instance", self.at)]
            if role.plural:
                env[key + "s"] = role.names
            else:
                env[key] = role.names[0]
        env["inputs"] = {k: [s.name for s in m.inputs] for k, m in participants.items()}
        env["outputs"] = {k: [s.name for s in m.outputs] for k, m in participants.items()}
        env["interfaces"] = {k: list(m.interfaces) for k, m in participants.items()}

        def port(role, pin, kind):
            # A shared parameter may only be inferred if all port types agree.
            values = []
            for name in self.role(role).names:
                model = participants[name]
                pins = {p.name: p.type for p in model.inputs + model.outputs}
                typ = pins[_known(_key(pin), pins, f"port of {name}", self.at)]
                if typ.kind != kind:
                    raise SpecError(f"expected {kind} for {name}.{pin}", self.at)
                values.append(typ)
            if len(set(values)) != 1:
                raise SpecError(f"inconsistent port types for {role}.{pin}", self.at)
            return values[0]

        for _, sentence in self.header:
            text = sentence.lower()
            if re.fullmatch(r"by default, each ([a-z]+) is (.+)", text) or re.fullmatch(
                r'the caller must state "([^"]+)"', text
            ):
                continue
            if m := re.fullmatch(rf"call the connection ({_ALIAS}) by default", text):
                env["link"] = self.alias or m[1]
            elif m := re.fullmatch(
                r'let ([a-z_]+) be the (width|choices) of "([^"]+)" of (?:the|each) ([a-z]+)', text
            ):
                key, kind, pin, role = m.groups()
                if key in env:
                    raise SpecError(f"duplicate pattern binding {key!r}", self.at)
                if kind == "width":
                    env[key] = port(role, pin, "unsigned").width
                else:
                    typ = port(role, pin, "enum")
                    model = participants[self.role(role).names[0]]
                    env[key] = [model.phrases[k] for k in typ.members]
            elif m := _RANGE.fullmatch(text):
                if "first" in env:
                    raise SpecError("one range per connection pattern", self.at)
                role, label, pin, owner = m.groups()
                typ = port(owner, pin, "unsigned")
                bounds = _ranges(label, self.role(role).names, assignments, typ, self.at)
                for name, (low, high) in bounds.items():
                    ranges[f"{name} {label}"] = (low, high)
                env["first"] = {k: v[0] for k, v in bounds.items()}
                env["last"] = {k: v[1] for k, v in bounds.items()}
                env["span"] = {k: v[1] - v[0] for k, v in bounds.items()}
                env["has_gaps"] = sum(b - a + 1 for a, b in bounds.values()) < typ.size
            elif m := re.fullmatch(
                r"(?:the|each) ([a-z]+) needs the (.+) interface carrying (.+)", text
            ):
                pins = [_key(k) for k in re.split(r", (?:and )?| and ", m[3])]
                if len(set(pins)) != len(pins):
                    raise SpecError(f"duplicate pin in {m[2]} interface requirement", self.at)
                for name in self.role(m[1]).names:
                    actual = set(models[name].interfaces.get(_key(m[2]), ()))
                    if set(pins) != actual:
                        raise SpecError(
                            f"{name} needs the {m[2]} interface. Check pins "
                            + ", ".join(sorted(actual ^ set(pins))),
                            self.at,
                        )
            else:
                raise SpecError(f"unknown rule {sentence!r} in {self.filename}", self.at)
        return Expansion(self.at, self.filename).expand(self.body, env)


def expand_connections(rows, title, library):
    """Resolve declarations first, then lower patterns to ordinary composition sentences."""
    paths, groups, assignments = {}, {}, {}
    routes, ordinary, grouped = [], [], {}
    for at, sentence in rows:
        text = sentence.lower()
        if m := _USE.fullmatch(sentence):
            key = _name(m[2], at)
            if key in paths:
                raise SpecError(f"duplicate pattern {key!r}", at)
            paths[key] = m[1]
        elif (m := _GROUP.fullmatch(text)) and _number(m[1]) is not None:
            count, role, nouns = m.groups()
            names = _group(nouns, at)
            if len(names) != number(count, at, 2, 256):
                raise SpecError(f"expected {count} distinct {role}s, found {len(names)}", at)
            if role in groups:
                raise SpecError(f"duplicate group {role!r}", at)
            groups[role] = names
            grouped[at] = role
            ordinary.append((at, sentence))
        elif m := _TREAT.fullmatch(text):
            if m[2] in groups:
                raise SpecError(f"duplicate group {m[2]!r}", at)
            groups[m[2]] = _group(m[1], at)
        elif m := _ROUTE.fullmatch(text):
            routes.append((at, m))
        elif m := _ASSIGN.fullmatch(text):
            name, label = m[1], m[2]
            key = (name, label)
            if key in assignments:
                raise SpecError(
                    f"duplicate assignment of {label} for {name}, first on line {assignments[key].at.line}",
                    at,
                )
            first, last = _value(m[3], at), _value(m[4], at)
            if first > last:
                raise SpecError(f"reversed range {first} through {last} for {name}", at)
            assignments[key] = Assignment(name, label, first, last, at)
        else:
            ordinary.append((at, sentence))

    links, used, defaults, policies = [], {}, {}, set()
    for at, route in routes:
        key = _name(route[7], at)
        if key not in used:
            filename = _lookup(key, paths, library, at)
            used[key] = (filename, *read_pattern(library, filename, at))
        link = Link.bind(route, groups, at, *used[key])
        link.defaults(defaults, policies)
        links.append(link)
    if paths:
        raise SpecError("unused connection pattern " + ", ".join(sorted(paths)))
    for policy in sorted(policies):
        matches = [at for at, s in ordinary if s.lower() == policy]
        if not matches:
            raise SpecError(f"state the policy '{policy.capitalize()}.'", links[0].at)
        if len(matches) > 1:
            raise SpecError(f"duplicate policy {policy!r}", matches[1])

    result, kinds, ranges = [], {}, {}
    for at, sentence in ordinary:
        text = sentence.lower()
        if text in policies:
            continue
        if at in grouped:
            role = grouped[at]
            key = _key(role)
            kind = (
                role
                if key in library.includes or key in library.bodies
                else defaults.get(role, role)
            )
            result.extend((at, f"The system contains {kind} called {n}") for n in groups[role])
        elif text.startswith("for each "):
            result.extend(_repeat(text, groups, at))
        else:
            result.append((at, sentence))
    for at, sentence in result:
        if m := _CONTAINS.fullmatch(sentence):
            kinds[m[2].lower()] = (_name(m[1], at), at)
    for names in groups.values():
        for name in names:
            _known(name, kinds, "group member", rows[0][0])
    if links:
        targets = {
            name
            for link in links
            for _, sentence in link.header
            if (requirement := _RANGE.fullmatch(sentence.lower()))
            for name in link.role(requirement[1]).names
        }
        for row in assignments.values():
            _known(row.name, targets, "assignment target", row.at)
        models = {n: library.load(k, at).model for n, (k, at) in kinds.items()}
        for link in links:
            expanded, definitions = _definitions(link.expand(title, models, assignments, ranges))
            if any(s.lower().startswith(("include ", "use ")) for _, s in expanded):
                raise SpecError("declare imports in the calling specification", link.at)
            for key, body in definitions.items():
                if key in library.bodies or key in library.documents or key in library.includes:
                    raise SpecError(f"duplicate generated definition {key!r}", link.at)
                library.bodies[key] = body
            result.extend(expanded)
    if assignments:
        row = next(iter(assignments.values()))
        _known(row.name, kinds, "assignment target", row.at)
        raise SpecError(f"no connection consumes {row.name} {row.label}", row.at)
    return result, ranges
