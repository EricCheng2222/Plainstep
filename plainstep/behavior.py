"""Lower repeated controlled-English statements to the ordinary core language."""

from __future__ import annotations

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

    def add(self, at, *lines):
        self.lines.extend((at, line[0].upper() + line[1:]) for line in lines)

    def quantity(self, at, role, noun, width, initial=None):
        article = "an" if str(width).startswith("8") or width in (11, 18) else "a"
        self.add(at, f"The system {role} {noun} as {article} {width}-bit unsigned number")
        if initial is not None:
            self.add(at, f"Initially, {noun} is {initial}")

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
    if any(s.lower().startswith(("treat ", "for each ")) for _, s in rows[start:]):
        from .groups import expand_groups

        return rows[:start] + expand_groups(rows[start:])
    return rows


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
