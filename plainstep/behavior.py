"""Lower sentence-level behavior into the existing synchronous English language.

Every generated sentence keeps the location of the rule that caused it. No
backend knows about stages, streams, or the names of the example programs.
"""

from __future__ import annotations

import re

from .english import _number, _sentences
from .ir import Location, SpecError

ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth")
Sentence = tuple[Location, str]


def number(text, at, low=1, high=256):
    value = _number(text)
    if value is None or not low <= value <= high:
        raise SpecError(f"expected a number from {low} to {high}, found {text!r}", at)
    return value


class Rules:
    """Consume a short contract and collect ordinary English sentences."""

    def __init__(self, sentences):
        self.source = iter(sentences)
        self.lines: list[Sentence] = []
        self.at = sentences[0][0]

    def take(self, pattern, expected):
        row = next(self.source, None)
        if row is None:
            raise SpecError(f"missing sentence, expected {expected}", self.at)
        self.at, sentence = row
        match = re.fullmatch(pattern, sentence.lower())
        if not match:
            raise SpecError(f"expected {expected}", self.at)
        return match.groups()

    def add(self, at, *lines):
        self.lines.extend((at, line[0].upper() + line[1:]) for line in lines)

    def quantity(self, at, role, noun, width, initial=None):
        article = "an" if str(width).startswith("8") or width in (11, 18) else "a"
        self.add(at, f"The system {role} {noun} as {article} {width}-bit unsigned number")
        if initial is not None:
            self.add(at, f"Initially, {noun} is {initial}")

    def addresses(self):
        width, start = self.take(
            r"use ([\w-]+)-bit word addresses starting at ([\w-]+)",
            "'Use N-bit word addresses starting at A.'",
        )
        bits = number(width, self.at)
        return self.at, bits, number(start, self.at, 0, (1 << bits) - 1)

    def update(self, at, subject, cases, default="stays the same"):
        for index, (guard, action) in enumerate(cases):
            prefix = "Otherwise, when" if index else "When"
            self.add(at, f"{prefix} {guard}, {subject} {action}")
        self.add(at, f"Otherwise, {subject} {default}")


def expand_sentences(source: str) -> list[Sentence]:
    return lower_sentences(list(_sentences(source)))


def lower_sentences(rows: list[Sentence]) -> list[Sentence]:
    start = 1
    if len(rows) > 1 and rows[1][1].lower().startswith("its purpose is "):
        start += 1
    if start >= len(rows):
        return rows
    first = rows[start][1].lower()
    if first.startswith("fetch as many "):
        from .streams import lower_stream as lower
    elif first.startswith("process each "):
        from .pipeline import lower_pipeline as lower
    else:
        if any(s.lower().startswith(("treat ", "for each ")) for _, s in rows[start:]):
            from .groups import expand_groups

            return rows[:start] + expand_groups(rows[start:])
        return rows
    rules = Rules(rows[start:])
    lower(rules)
    return rows[:start] + rules.lines


def expand(source: str, *, base_dir=None) -> str:
    """A printable, re-compilable view of the elaborated English specification."""
    from .compiler import compile_document

    text = compile_document(source, base_dir=base_dir).expanded
    if text is None:
        raise SpecError("expand requires an English specification")
    return text


def is_claim(sentence):
    text = sentence.lower()
    return (
        text.startswith(
            ("whenever ", "at all times, ", "show an example where ", "assume that ", "require ")
        )
        or " must " in text
        or " only when " in text
    )
