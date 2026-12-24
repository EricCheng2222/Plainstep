"""A sentence grammar with a spec-local vocabulary.

Phrases bind to symbols, never to guessed meanings. Both front ends build
the same syntax tree, so type checking, execution and proof are shared.
"""

from __future__ import annotations

import re
from difflib import get_close_matches

from .ir import BOOL, Claim, Equation, Expr, Location, Signal, SpecError, Type
from .syntax import Parsed

_NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_WORDS = re.compile(r"[a-z]+(?:[- ][a-z]+)*")
_COMPARISONS = {
    "is at least": "ge",
    "is at most": "le",
    "is greater than": "gt",
    "is less than": "lt",
    "is not equal to": "ne",
    "is equal to": "eq",
    "differs from": "ne",
    "equals": "eq",
    "is not": "ne",
    "is": "eq",
}
_ARITHMETIC = {"plus": "add", "minus": "sub", "times": "mul"}
_LOGIC = {"and": "and", "or": "or"}
_ACTION = re.compile(r"(.+?) (becomes (.+)|increases by (.+)|decreases by (.+)|stays the same)$")


def _number(text):
    if re.fullmatch("[0-9]{1,80}", text):
        return int(text)
    if text in _NUMBERS:
        return _NUMBERS.index(text)
    tens, sep, unit = text.partition("-")
    if tens in _TENS and (not sep or unit in _NUMBERS[1:10]):
        return (_TENS.index(tens) + 2) * 10 + (_NUMBERS.index(unit) if sep else 0)
    return None


def _sentences(source):
    # Comments are blanked to preserve source positions in diagnostics.
    text = re.sub(r"#[^\n]*", lambda m: " " * len(m[0]), source)
    # The full stop in an included filename is part of the path. Mask quoted
    # spans only while finding sentence boundaries, retaining source offsets.
    boundaries = re.sub(r'"[^"\n]*"|\{[^{}\n]*\}', lambda m: "x" * len(m[0]), text)
    for m in re.finditer(r"[^.]*\.|[^.]+$", boundaries):
        sentence = text[m.start() : m.end()].strip()
        if not sentence:
            continue
        pos = m.start() + len(m.group()) - len(m.group().lstrip())
        at = Location(text.count("\n", 0, pos) + 1, pos - text.rfind("\n", 0, pos))
        if not sentence.endswith("."):
            raise SpecError("finish the sentence with a period", at)
        if sentence == ".":
            raise SpecError("empty sentence", at)
        normalized = re.sub(r"\s*,\s*", ", ", " ".join(sentence[:-1].split())).strip()
        if path := re.match(r'(?:include|use)\s+("[^"\n]*")', sentence, re.I):
            # English whitespace normalization must not select a different file.
            normalized = re.sub(r'"[^"]*"', lambda _: path[1], normalized, count=1)
        yield at, normalized


def _stem(phrase):
    return re.sub(r"^(?:a|an|the) ", "", phrase)


def checked_phrase(phrase, at):
    if not _WORDS.fullmatch(phrase) or re.search(
        r"\b(and|or|plus|minus|times|must|exactly|equals|not)\b", phrase
    ):
        raise SpecError(f"expected a simple noun or fact phrase, found {phrase!r}", at)
    if _number(phrase) is not None:
        raise SpecError(f"{phrase!r} is already a number", at)
    return phrase


def _pascal(phrase):
    return "".join(word.capitalize() for word in re.split("[- ]", _stem(phrase)))


def _split(text, operators):
    """Top-level infix operators, respecting grouping and multi-word comparisons."""
    pattern = r"\(|\)|\b(?:" + "|".join(operators) + r")\b"
    level = 0
    for match in re.finditer(pattern, text):
        token = match[0]
        if token == "(":
            level += 1
        elif token == ")":
            level -= 1
        elif level == 0:
            yield match.start(), match.end(), operators[token]


class English:
    def __init__(self, source):
        from .behavior import expand_sentences

        # The synthesizer also parses located sentences before and after solving.
        self.sentences = iter(expand_sentences(source) if isinstance(source, str) else source)
        self.at = Location(1, 1)
        self.symbols = {}  # phrase -> (identifier, positive polarity)
        self.roles = {}
        self.facts = set()
        self.fact_subjects = set()
        self.states = {}  # subject -> (identifier, type)
        self.meanings = {}  # boolean state -> predicate phrases and polarities

    def error(self, message):
        raise SpecError(message, self.at)

    def checked_phrase(self, phrase):
        return checked_phrase(phrase, self.at)

    def bind(self, phrase, role):
        self.checked_phrase(phrase)
        key = re.sub("[- ]", "_", _stem(phrase))
        if key in self.roles or phrase in self.symbols or phrase in self.fact_subjects:
            self.error(f"ambiguous or duplicate phrase {phrase!r}")
        self.symbols[phrase] = (key, True)
        self.roles[key] = role
        self.parsed.phrases[key] = phrase
        return key

    def fact(self, phrase, role):
        fact, _, opposite = phrase.partition(" or ")
        key = self.bind(fact, role)
        self.facts.add(key)
        subject, copula, positive = fact.partition(" is ")
        if not copula:
            if opposite or role == "state":
                self.error("use 'subject is property' for a remembered fact or an opposite pair")
            if " can " in fact:
                negative = fact.replace(" can ", " cannot ", 1)
                if negative in self.symbols:
                    self.error(f"ambiguous fact {negative!r}")
                self.symbols[negative] = key, False
            return key, fact
        self.checked_phrase(subject)
        self.checked_phrase(positive)
        if subject in self.symbols:
            self.error(f"{subject!r} already names a value and cannot also introduce a fact")
        self.fact_subjects.add(subject)
        if " is " in positive:
            self.error("a fact must have a single subject and property")
        alternatives = {positive: True, "not " + positive: False}
        if opposite:
            self.checked_phrase(opposite)
            if opposite == positive:
                self.error("opposite properties must differ")
            alternatives[opposite] = False
            alternatives["not " + opposite] = True
            self.parsed.opposites[key] = opposite
        for pred, polarity in alternatives.items():
            form = subject + " is " + pred
            if form != fact and form in self.symbols:
                self.error(f"ambiguous fact {form!r}")
            self.symbols[form] = key, polarity
        self.meanings[key] = alternatives
        return key, subject

    def expr(self, text):
        text = text.strip()
        if text in self.symbols:
            key, positive = self.symbols[text]
            ref = Expr("ref", self.at, value=key)
            return ref if positive else Expr("not", self.at, (ref,))
        number = _number(text)
        if number is not None:
            return Expr("literal", self.at, value=number)
        level = 0
        for ch in text:
            level += (ch == "(") - (ch == ")")
            if level < 0:
                self.error("unmatched closing parenthesis")
        if level:
            self.error("unmatched opening parenthesis")
        for group in (_LOGIC, _COMPARISONS, _ARITHMETIC):
            splits = list(_split(text, group))
            if not splits:
                continue
            if group is _LOGIC and len({s[2] for s in splits}) > 1:
                self.error("group mixed 'and' and 'or' conditions with parentheses")
            if group is _COMPARISONS and len(splits) > 1:
                self.error("use one comparison per condition and join conditions with 'and'")
            if group is _ARITHMETIC:
                splits = [s for s in splits if s[2] != "mul"] or splits
            start, end, op = splits[-1]
            left, right = self.expr(text[:start]), self.expr(text[end:])
            return Expr(op, self.at, (left, right))
        if text.startswith("not (") and text.endswith(")"):
            return Expr("not", self.at, (self.expr(text[5:-1]),))
        if text.startswith("(") and text.endswith(")"):
            return self.expr(text[1:-1])
        near = get_close_matches(text, self.symbols, n=1, cutoff=0.52)
        hint = f". Did you mean {near[0]!r}?" if near else ""
        self.error(f"unknown phrase {text!r}{hint}")

    def target(self, subject):
        if subject not in self.states:
            self.error(f"no remembered quantity or fact has subject {subject!r}")
        return self.states[subject]

    def value(self, key, phrase):
        if key in self.meanings:
            if phrase not in self.meanings[key]:
                self.error(f"{phrase!r} is not a property of {self.parsed.phrases[key]!r}")
            return Expr("literal", self.at, value=self.meanings[key][phrase])
        return self.expr(phrase)

    def initial(self, key, typ, subject):
        line = next(self.sentences, None)
        if line is None:
            self.error("give the initial value in a sentence starting 'Initially,'")
        self.at, sentence = line
        prefix = f"initially, {subject} is "
        if not sentence.lower().startswith(prefix):
            self.error(f"expected 'Initially, {subject} is ...' after this declaration")
        phrase = sentence.lower()[len(prefix) :]
        expr = self.value(key, phrase)
        if expr.op not in ("literal", "ref") or not typ.accepts(expr.value):
            self.error(f"{phrase!r} is not an initial value of {typ}")
        return expr.value

    def declaration(self, role, text):
        at = self.at
        if text.startswith("whether "):
            key, subject = self.fact(text[8:], role)
            typ = BOOL
        elif match := re.fullmatch(r"(.+) as an? ([a-z0-9-]+)-bit unsigned number", text):
            subject = match[1]
            if " is " in subject:
                self.error("use a noun phrase to name a number")
            width = _number(match[2])
            if width is None or not 1 <= width <= 256:
                self.error("a number needs a width from one to 256 bits")
            typ = Type("unsigned", width)
            key = self.bind(subject, role)
        elif ", which can be " in text:
            subject, options = text.split(", which can be ", 1)
            if " is " in subject:
                self.error("use a noun phrase to name a choice")
            key = self.bind(subject, role)
            if " or " not in options:
                self.error("finish the list of alternatives with 'or'")
            items = re.split(r", or |, | or ", options)
            members = tuple(self.bind(item, "member") for item in items)
            name = _pascal(subject) + "Choice"
            if name in self.parsed.enums:
                self.error(f"duplicate choice type {name}")
            typ = Type("enum", (len(items) - 1).bit_length(), name, members)
            self.parsed.enums[name] = typ
        else:
            self.error(
                "declare a fact with 'whether', a number with 'as', or alternatives with 'which can be'"
            )
        initial = None
        if role == "state":
            if subject in self.states:
                self.error(f"two remembered values use the same subject {subject!r}")
            self.states[subject] = key, typ
            initial = self.initial(key, typ, subject)
        self.parsed.declarations.append((role, Signal(key, typ, at, initial)))

    def action(self, text):
        m = _ACTION.fullmatch(text)
        if not m:
            self.error(
                "expected a subject followed by 'becomes', 'increases by', 'decreases by' or 'stays the same'"
            )
        key, _ = self.target(m[1])
        current = Expr("ref", self.at, value=key)
        if m[3]:
            value = self.value(key, m[3])
        elif m[4] or m[5]:
            value = Expr("add" if m[4] else "sub", self.at, (current, self.expr(m[4] or m[5])))
        else:
            value = current
        return key, value

    def split_condition(self, text):
        if ", " not in text:
            self.error("separate the condition and its consequence with a comma")
        guard, consequence = text.split(", ", 1)
        return self.expr(guard), consequence

    def update(self, text):
        start = self.at
        branches = []
        target = None
        while text.startswith("when "):
            guard, action = self.split_condition(text[5:])
            key, value = self.action(action)
            if target is not None and key != target:
                self.error("every branch must change the same subject")
            target = key
            branches.append((self.at, guard, value))
            line = next(self.sentences, None)
            if line is None:
                self.error("finish the update with 'Otherwise, ...'")
            self.at, sentence = line
            if not sentence.lower().startswith("otherwise, "):
                self.error("expected 'Otherwise, ...' or 'Otherwise, when ...'")
            text = sentence.lower()[11:]
        key, value = self.action(text)
        if key != target:
            self.error("every branch must change the same subject")
        for at, guard, branch in reversed(branches):
            value = Expr("if", at, (guard, branch, value))
        self.parsed.updates.append(Equation(key, value, start))

    def obligation(self, text):
        if text.startswith("require "):
            return self.expr(text.removeprefix("require "))
        subject, modal, rest = text.partition(" must ")
        if not modal:
            self.error("state the obligation with 'must'")
        if rest.startswith("be able to "):
            return self.expr(subject + " can " + rest.removeprefix("be able to "))
        if rest.startswith("not be able to "):
            return self.expr(subject + " cannot " + rest.removeprefix("not be able to "))
        if rest.startswith("not become "):
            key, value = self.action(subject + " becomes " + rest.removeprefix("not become "))
            return Expr("ne", self.at, (Expr("next", self.at, value=key), value))
        for verb, change in (
            ("become ", "becomes "),
            ("increase by ", "increases by "),
            ("decrease by ", "decreases by "),
            ("stay the same", "stays the same"),
        ):
            if rest.startswith(verb):
                key, value = self.action(subject + " " + change + rest[len(verb) :])
                return Expr("eq", self.at, (Expr("next", self.at, value=key), value))
        for verb, relation in (
            ("be ", "is "),
            ("not be ", "is not "),
            ("equal ", "equals "),
            ("differ from ", "differs from "),
            ("not exceed ", "is at most "),
        ):
            if rest.startswith(verb):
                return self.expr(subject + " " + relation + rest[len(verb) :])
        self.error("unknown obligation after 'must'")

    def claim(self, text, label):
        trigger = within = None
        kind = "require"
        if text.startswith("assume that "):
            kind = "assume"
            condition = text.removeprefix("assume that ")
            if condition.startswith("if "):
                guard, consequence = self.split_condition(condition[3:])
                test = Expr("or", self.at, (Expr("not", self.at, (guard,)), self.expr(consequence)))
            else:
                test = self.expr(condition)
        elif text.startswith("show an example where "):
            kind = "cover"
            test = self.expr(text.removeprefix("show an example where "))
        elif text.startswith("at all times, "):
            kind = "invariant"
            test = self.obligation(text.removeprefix("at all times, "))
        elif text.startswith("whenever "):
            trigger, consequence = self.split_condition(text.removeprefix("whenever "))
            if " within " in consequence:
                consequence, deadline = consequence.rsplit(" within ", 1)
                n, _, unit = deadline.partition(" ")
                within = _number(n)
                if not within or within > 65535 or unit != ("step" if within == 1 else "steps"):
                    self.error("give a deadline of one step or 2 to 65535 steps")
            test = self.obligation(consequence)
        elif text.startswith("it must be true that "):
            test = self.expr(text.removeprefix("it must be true that "))
        elif " only when " in text:
            condition, required = text.split(" only when ", 1)
            trigger, test = self.expr(condition), self.expr(required)
        else:
            test = self.obligation(text)
        self.parsed.claims.append(Claim(kind, label + ".", test, self.at, trigger, within))

    def report_cases(self, phrase):
        """An ordered, total expression for a reported value, including synthesized ones."""
        start = self.at
        fact = phrase.startswith("whether ")
        phrase = phrase.removeprefix("whether ")
        if phrase not in self.symbols:
            self.error(f"unknown output {phrase!r}")
        name, positive = self.symbols[phrase]
        if not positive or self.roles[name] != "output" or fact != (name in self.facts):
            self.error("use the positive form of a declared output, with 'whether' for a fact")
        branches = []
        while True:
            row = next(self.sentences, None)
            if not row:
                self.error("finish the report with 'Otherwise, report ...' or 'Always report ...'")
            self.at, sentence = row
            text = sentence.lower()
            if branches:
                if not text.startswith("otherwise, "):
                    self.error("expected 'Otherwise, ...' in report")
                text = text.removeprefix("otherwise, ")
            conditional = text.startswith("when ")
            if conditional:
                guard, text = self.split_condition(text[5:])
            if not conditional and not branches:
                if not text.startswith("always "):
                    self.error("start with 'When ...' or 'Always report ...'")
                text = text.removeprefix("always ")
            if not text.startswith("report "):
                self.error("expected 'report' followed by a value")
            raw = text.removeprefix("report ")
            if fact:
                if raw not in ("yes", "no"):
                    self.error("report yes or no for a fact")
                value = Expr("literal", self.at, value=raw == "yes")
            else:
                value = self.expr(raw)
            if not conditional:
                break
            branches.append((self.at, guard, value))
        for at, guard, selected in reversed(branches):
            value = Expr("if", at, (guard, selected, value))
        self.parsed.equations.append(("emit", Equation(name, value, start)))

    def definition(self, text, separator):
        phrase, condition = text.split(separator, 1)
        if phrase in self.symbols:
            key, positive = self.symbols[phrase]
            if not positive or self.roles[key] != "output":
                self.error(f"define the positive form of a reported value, found {phrase!r}")
            if (key in self.facts) != (separator == " exactly when "):
                self.error(
                    "use 'exactly when' for a reported fact and 'equals' for a reported value"
                )
            kind = "emit"
        elif separator == " exactly when ":
            key, _ = self.fact(phrase, "let")
            kind = "let"
        else:
            self.error(f"declare {phrase!r} as a reported value first")
        expr = self.expr(condition)
        self.parsed.equations.append((kind, Equation(key, expr, self.at)))

    def parse(self):
        self.at, title = next(self.sentences, (self.at, ""))
        prefix = "this specification describes "
        if not title.lower().startswith(prefix):
            self.error("begin with 'This specification describes ...'")
        name = self.checked_phrase(title.lower()[len(prefix) :])
        self.parsed = Parsed(_pascal(name))
        for index, (at, sentence) in enumerate(self.sentences):
            self.at = at
            text = sentence.lower()
            if not index and text.startswith("its purpose is "):
                self.parsed.intent = sentence + "."
            elif m := re.fullmatch(r"the system (observes|remembers|reports) (.+)", text):
                role = {"observes": "input", "remembers": "state", "reports": "output"}[m[1]]
                self.declaration(role, m[2])
            elif m := re.fullmatch(r"report (.+) as follows", text):
                self.report_cases(m[1])
            elif text.startswith("when "):
                self.update(text)
            elif text.startswith("at every step, "):
                key, value = self.action(text.removeprefix("at every step, "))
                self.parsed.updates.append(Equation(key, value, self.at))
            elif (
                text.startswith(
                    ("whenever ", "at all times, ", "assume that ", "show an example where ")
                )
                or " must " in text
                or " only when " in text
                or text.startswith("require ")
            ):
                self.claim(text, sentence)
            elif " exactly when " in text:
                self.definition(text, " exactly when ")
            elif " equals " in text:
                self.definition(text, " equals ")
            else:
                self.error(f"unrecognized sentence {sentence!r}")
        return self.parsed
