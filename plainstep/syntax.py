"""Lexer and recursive-descent parser for the controlled English grammar."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .ir import BOOL, Claim, Equation, Expr, Location, Signal, SpecError, Type

_TOKEN = re.compile(
    r'(?P<skip>\s+|\#[^\n]*)|(?P<string>"(?:[^"\\\n]|\\.)*")'
    r"|(?P<word>[A-Za-z][A-Za-z0-9_]*)|(?P<number>[0-9]+)"
    r"|(?P<punct>!=|<=|>=|[.,:()+*<>=&|^~-])"
)
# The infix table is also used to reserve all operator words.
INFIX = {
    "or": (10, "or"),
    "xor": (15, "xor"),
    "and": (20, "and"),
    "is": (30, "eq"),
    "equals": (30, "eq"),
    "=": (30, "eq"),
    "!=": (30, "ne"),
    "<": (30, "lt"),
    ">": (30, "gt"),
    "<=": (30, "le"),
    ">=": (30, "ge"),
    "|": (40, "bor"),
    "^": (45, "bxor"),
    "&": (50, "band"),
    "+": (60, "add"),
    "plus": (60, "add"),
    "-": (60, "sub"),
    "minus": (60, "sub"),
    "*": (70, "mul"),
    "times": (70, "mul"),
}
RESERVED = set(INFIX) | set(
    """
spec intent type one of constant input output state initially boolean unsigned true false
let be emit as update to when use otherwise keep assume invariant require cover that
then within not if else next bit resize concat at less greater
""".split()
)


@dataclass(frozen=True)
class Token:
    kind: str
    text: str
    at: Location


def lex(source: str):
    offset = 0
    line, start = 1, 0
    while offset < len(source):
        at = Location(line, offset - start + 1)
        m = _TOKEN.match(source, offset)
        if not m:
            reason = (
                "unterminated string"
                if source[offset] == '"'
                else f"unexpected character {source[offset]!r}"
            )
            raise SpecError(reason, at)
        token = m.group()
        if m.lastgroup != "skip":
            yield Token(m.lastgroup, token, at)
        if "\n" in token:
            line += token.count("\n")
            start = offset + token.rindex("\n") + 1
        offset = m.end()
    yield Token("end", "<end of file>", Location(line, offset - start + 1))


@dataclass
class Parsed:
    name: str
    intent: str = ""
    enums: dict[str, Type] = field(default_factory=dict)
    declarations: list[tuple[str, Signal]] = field(default_factory=list)
    equations: list[tuple[str, Equation]] = field(default_factory=list)
    updates: list[Equation] = field(default_factory=list)
    claims: list[Claim] = field(default_factory=list)
    phrases: dict[str, str] = field(default_factory=dict)
    opposites: dict[str, str] = field(default_factory=dict)


class Parser:
    def __init__(self, source):
        self.tokens = iter(lex(source))
        self.token = next(self.tokens)
        self.names = {}

    def take(self):
        old = self.token
        if old.kind != "end":
            self.token = next(self.tokens)
        return old

    def accept(self, word):
        if self.token.text == word:
            return self.take()
        return None

    def expect(self, word):
        if not self.accept(word):
            raise SpecError(f"expected {word!r}, found {self.token.text!r}", self.token.at)

    def name(self, declare=False):
        tok = self.token
        if tok.kind != "word" or tok.text in RESERVED:
            raise SpecError(f"expected an identifier, found {tok.text!r}", tok.at)
        if declare:
            if tok.text in self.names:
                raise SpecError(
                    f"{tok.text!r} already declared on line {self.names[tok.text]}", tok.at
                )
            self.names[tok.text] = tok.at.line
        return self.take().text

    def number(self, minimum=0, maximum=(1 << 256) - 1):
        tok = self.token
        if tok.kind != "number" or len(tok.text) > 80 or not minimum <= int(tok.text) <= maximum:
            raise SpecError(f"expected an integer from {minimum} to {maximum}", tok.at)
        return int(self.take().text)

    def string(self):
        tok = self.token
        if tok.kind != "string":
            raise SpecError("expected text in double quotes", tok.at)
        try:
            result = json.loads(self.take().text)
            result.encode("utf-8")
        except (ValueError, UnicodeError):
            raise SpecError("invalid quoted text or escape", tok.at) from None
        if not result.strip():
            raise SpecError("text cannot be empty", tok.at)
        return result

    def parse(self):
        self.expect("spec")
        p = Parsed(self.name())
        self.expect(".")
        if self.accept("intent"):
            p.intent = self.string()
            self.expect(".")
        while self.token.kind != "end":
            tok = self.take()
            kind = tok.text
            if kind == "type":
                name = self.name(True)
                self.expect("is")
                self.expect("one")
                self.expect("of")
                items = [self.name(True)]
                while self.accept(","):
                    items.append(self.name(True))
                if len(items) < 2:
                    raise SpecError("an enumeration needs at least two members", tok.at)
                p.enums[name] = Type("enum", (len(items) - 1).bit_length(), name, tuple(items))
            elif kind in ("constant", "state", "input", "output"):
                name = self.name(True)
                self.expect("is")
                t = self.token
                if self.accept("unsigned"):
                    typ = Type("unsigned", self.number(1, 256))
                elif self.accept("boolean"):
                    typ = BOOL
                elif t.text in p.enums:
                    typ = p.enums[self.take().text]
                else:
                    raise SpecError(
                        "expected boolean, unsigned WIDTH or a previously declared type", t.at
                    )
                initial = None
                if kind in ("state", "constant"):
                    if kind == "state":
                        self.expect("initially")
                    else:
                        self.expect("with")
                        self.expect("value")
                    literal = self.token
                    if literal.kind == "number":
                        initial = self.number()
                    elif literal.text in ("true", "false"):
                        initial = self.take().text == "true"
                    else:
                        initial = self.name()
                    if not typ.accepts(initial):
                        raise SpecError(f"{literal.text!r} is not a value of {typ}", literal.at)
                p.declarations.append((kind, Signal(name, typ, tok.at, initial)))
            elif kind in ("let", "emit"):
                name = self.name(kind == "let")
                self.expect("be" if kind == "let" else "as")
                p.equations.append((kind, Equation(name, self.expression(), tok.at)))
            elif kind == "update":
                name = self.name()
                if self.accept("to"):
                    expr = self.expression()
                else:
                    self.expect(":")
                    branches = []
                    while when := self.accept("when"):
                        condition = self.expression()
                        self.expect(",")
                        branches.append((when.at, condition, self.action(name)))
                        self.expect(".")
                    if not branches:
                        raise SpecError("expected at least one 'when' branch", self.token.at)
                    self.expect("otherwise")
                    self.expect(",")
                    expr = self.action(name)
                    for at, condition, action in reversed(branches):
                        expr = Expr("if", at, (condition, action, expr))
                p.updates.append(Equation(name, expr, tok.at))
            elif kind in ("assume", "invariant", "require", "cover"):
                label = self.string()
                trigger = within = None
                if kind == "require" and self.accept("when"):
                    trigger = self.expression()
                    self.expect("then")
                else:
                    self.expect("when" if kind == "cover" else "that")
                test = self.expression()
                if trigger and self.accept("within"):
                    within = self.number(1, 65535)
                    self.expect("step" if within == 1 else "steps")
                p.claims.append(Claim(kind, label, test, tok.at, trigger, within))
            else:
                raise SpecError(f"unknown sentence starting with {kind!r}", tok.at)
            self.expect(".")
        return p

    def action(self, name):
        if tok := self.accept("keep"):
            return Expr("ref", tok.at, value=name)
        self.expect("use")
        return self.expression()

    def expression(self, minimum=0):
        left = self.prefix()
        compared = False
        while self.token.text in INFIX:
            precedence, op = INFIX[self.token.text]
            if precedence < minimum:
                break
            tok = self.take()
            if precedence == 30:
                if compared:
                    raise SpecError("write two comparisons joined by 'and'", tok.at)
                compared = True
            if tok.text == "is":
                if self.accept("not"):
                    op = "ne"
                elif self.accept("at"):
                    if self.accept("least"):
                        op = "ge"
                    else:
                        self.expect("most")
                        op = "le"
                elif self.token.text in ("less", "greater"):
                    op = "lt" if self.take().text == "less" else "gt"
                    self.expect("than")
            right = self.expression(precedence + 1)
            left = Expr(op, tok.at, (left, right))
        return left

    def prefix(self):
        tok = self.token
        if self.accept("("):
            expr = self.expression()
            self.expect(")")
            return expr
        if tok.text in ("true", "false"):
            return Expr("literal", tok.at, value=self.take().text == "true")
        if tok.kind == "number":
            return Expr("literal", tok.at, value=self.number())
        if self.accept("if"):
            test = self.expression()
            self.expect("then")
            yes = self.expression()
            self.expect("else")
            return Expr("if", tok.at, (test, yes, self.expression()))
        if self.accept("next"):
            return Expr("next", tok.at, value=self.name())
        if self.accept("not"):
            return Expr("not", tok.at, (self.expression(25),))
        if self.accept("~"):
            return Expr("bnot", tok.at, (self.expression(80),))
        if self.accept("bit"):
            index = self.number(0, 255)
            self.expect("of")
            return Expr("bit", tok.at, (self.expression(80),), index)
        if tok.text in ("resize", "concat"):
            self.take()
            self.expect("(")
            first = self.expression()
            self.expect(",")
            if tok.text == "resize":
                result = Expr("resize", tok.at, (first,), self.number(1, 256))
            else:
                result = Expr("concat", tok.at, (first, self.expression()))
            self.expect(")")
            return result
        if tok.kind == "word" and tok.text not in RESERVED:
            return Expr("ref", tok.at, value=self.name())
        raise SpecError(f"expected an expression, found {tok.text!r}", tok.at)
