"""The target-independent representation. No backend-specific expressions here."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal


@dataclass(frozen=True)
class Location:
    line: int
    column: int


class SpecError(ValueError):
    def __init__(self, message: str, at: Location | None = None):
        super().__init__(message)
        self.at = at

    def diagnostic(self, path: str, source: str) -> str:
        if self.at is None:
            return f"{path}: {self}"
        line, column = self.at.line, self.at.column
        excerpt = source.split("\n")[line - 1].expandtabs(4)
        prefix = source.split("\n")[line - 1][: column - 1].expandtabs(4)
        return f"{path}:{line}:{column}: {self}\n  {excerpt}\n  {' ' * len(prefix)}^"


Value = bool | int | str


@dataclass(frozen=True)
class Type:
    kind: Literal["boolean", "unsigned", "enum"]
    width: int
    name: str = ""
    members: tuple[str, ...] = ()

    def __str__(self):
        if self.kind == "enum":
            return self.name
        return "boolean" if self.kind == "boolean" else f"unsigned {self.width}"

    @property
    def size(self):
        return len(self.members) if self.members else 1 << self.width

    def encode(self, value: Value) -> int:
        if self.members:
            return self.members.index(value)
        return int(value)

    def decode(self, number: int) -> Value:
        if self.members:
            return self.members[number]
        return bool(number) if self.kind == "boolean" else number

    def accepts(self, value: object) -> bool:
        if self.members:
            return type(value) is str and value in self.members
        if self.kind == "boolean":
            return type(value) is bool
        return type(value) is int and 0 <= value < self.size


BOOL = Type("boolean", 1)


@dataclass(frozen=True)
class Expr:
    op: str
    at: Location
    args: tuple[Expr, ...] = ()
    value: Value | None = None
    type: Type | None = None  # Filled by type checking, always present in Model.


@dataclass(frozen=True)
class Signal:
    name: str
    type: Type
    at: Location
    initial: Value | None = None


@dataclass(frozen=True)
class Equation:
    name: str
    expr: Expr
    at: Location


@dataclass(frozen=True)
class Claim:
    kind: Literal["assume", "invariant", "require", "cover"]
    label: str
    test: Expr
    at: Location
    trigger: Expr | None = None
    within: int | None = None


@dataclass(frozen=True)
class Model:
    name: str
    intent: str
    enums: tuple[Type, ...]
    constants: tuple[Signal, ...]
    inputs: tuple[Signal, ...]
    states: tuple[Signal, ...]
    outputs: tuple[Signal, ...]
    equations: tuple[Equation, ...]  # Combinational, in dependency order.
    updates: tuple[Equation, ...]  # One simultaneous assignment per register.
    claims: tuple[Claim, ...]
    phrases: dict[str, str]  # Identifier to controlled-English terminology.

    def initial(self):
        return {s.name: s.initial for s in self.states}

    def to_dict(self):
        return {"format": "plainstep/1", **asdict(self)}

    @property
    def checks(self):
        return tuple(c for c in self.claims if c.kind in ("require", "invariant"))

    @property
    def assumptions(self):
        return tuple(c for c in self.claims if c.kind == "assume")

    @property
    def monitors(self):
        return tuple(c for c in self.claims if c.within is not None)

    @property
    def goals(self):
        return tuple(c for c in self.claims if c.kind == "cover" or c.trigger is not None)
