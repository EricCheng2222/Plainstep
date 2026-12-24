"""Expand a bounded group of named subjects into ordinary independent sentences."""

import re
from itertools import combinations

from .behavior import Rules, Sentence, number
from .english import _stem, checked_phrase
from .ir import SpecError


def _members(words, at, *, limit=8):
    prefix, sep, last = words.rpartition(" and ")
    if not sep:
        raise SpecError("finish the list of subjects with 'and'", at)
    subjects = prefix.removesuffix(",").split(", ") + [last]
    for item in subjects:
        checked_phrase(item, at)
        if " is " in item:
            raise SpecError("use subjects, without properties, in a group", at)
    if len({_stem(item).replace("-", " ") for item in subjects}) != len(subjects):
        raise SpecError("a group needs distinct subjects", at)
    if len(subjects) > limit:
        raise SpecError(
            "a group holds two to eight subjects"
            if limit == 8
            else f"a group holds at most {limit} subjects",
            at,
        )
    return subjects


def _bound(kind, count, facts):
    """A cap excludes every subset of size count+1. A floor is its dual."""
    clauses = []
    if kind in ("at most", "exactly"):
        for group in combinations(facts, count + 1):
            clauses.append("not (" + " and ".join(group) + ")")
    if kind in ("at least", "exactly"):
        for group in combinations(facts, len(facts) - count + 1):
            clauses.append("(" + " or ".join(group) + ")")
    # A full cap or empty floor is true, but still type-check all the facts.
    return " and ".join(clauses or [f"({fact} or not ({fact}))" for fact in facts])


def expand_groups(rows: list[Sentence]) -> list[Sentence]:
    rules = Rules(rows)
    groups = {}
    for at, sentence in rows:
        text = sentence.lower()
        if item := re.fullmatch(r"treat (.+) as ([a-z-]+)s", text):
            role = checked_phrase(item[2], at)
            if role in groups:
                raise SpecError(f"duplicate group {role!r}", at)
            groups[role] = _members(item[1], at)
        elif loop := re.fullmatch(r"for each ([a-z-]+), (.+)", text):
            role, body = loop.groups()
            if role not in groups:
                raise SpecError(f"undeclared group {role!r}", at)
            if body.startswith(
                (
                    "for each ",
                    "treat ",
                    "when ",
                    "otherwise, ",
                    "report ",
                    "the system controls ",
                    "the system remembers ",
                )
            ):
                raise SpecError("use a single complete sentence after 'For each'", at)
            placeholder = re.compile(rf"(?<![a-z-])that {role}(?![a-z-])")
            if not placeholder.search(body):
                raise SpecError(f"refer to the current subject as 'that {role}'", at)
            for subject in groups[role]:
                rules.add(at, placeholder.sub(subject, body))
        elif bound := re.fullmatch(
            r"(?:whenever (.+?), )?(at most|at least|exactly) ([\w-]+) ([a-z-]+) (may|must) be (.+)",
            text,
        ):
            guard, kind, n, word, modal, prop = bound.groups()
            singular = number(n, at, 0, 8) == 1
            role = word if singular else word.removesuffix("s")
            if word != (role if singular else role + "s") or role not in groups:
                if word in groups or word.removesuffix("s") in groups:
                    raise SpecError("use the singular group name only for one subject", at)
                raise SpecError(f"undeclared group {word!r}", at)
            if modal != ("may" if kind == "at most" else "must"):
                raise SpecError("use 'at most ... may be' or 'at least/exactly ... must be'", at)
            checked_phrase(prop, at)
            facts = [f"{item} is {prop}" for item in groups[role]]
            count = number(n, at, 0, len(facts))
            prefix = f"Whenever {guard}, require " if guard else "Require "
            rules.add(at, prefix + _bound(kind, count, facts))
        else:
            rules.lines.append((at, sentence))
    return rules.lines
