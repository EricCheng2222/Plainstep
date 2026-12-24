"""The target-independent representation. No backend-specific expressions here."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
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
class Instance:
    """A child and the mapping from its ports to names in the enclosing IR."""

    name: str
    model: Model
    bindings: dict[str, str]


@dataclass(frozen=True)
class ConnectionCheck:
    """Check the indexed requirements again with these instances' outputs unconstrained."""

    instances: tuple[str, ...]
    claims: tuple[int, ...]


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
    interfaces: dict[str, tuple[str, ...]] = field(default_factory=dict)
    instances: tuple[Instance, ...] = ()
    opposites: dict[str, str] = field(default_factory=dict)
    connection_checks: tuple[ConnectionCheck, ...] = ()

    def initial(self):
        return {s.name: s.initial for s in self.states}

    def to_dict(self):
        # Equations are already closed over top-level inputs. Keep the physical
        # port map alongside them without serializing every child tree twice.
        result = {"format": "plainstep/1", **asdict(replace(self, instances=()))}
        del result["instances"]
        if not self.connection_checks:
            del result["connection_checks"]
        if not self.interfaces:
            del result["interfaces"]
        if not self.opposites:
            del result["opposites"]
        if self.instances:

            def bindings(module):
                return [
                    dict(name=i.name, model=i.model.name, bindings=i.bindings)
                    for i in module.instances
                ]

            result["instances"] = bindings(self)
            result["components"] = []
            for m in self.modules():
                if m is self:
                    continue
                component = dict(
                    name=m.name,
                    inputs=[s.name for s in m.inputs],
                    outputs=[s.name for s in m.outputs],
                    states=[s.name for s in m.states],
                    interfaces=m.interfaces,
                    instances=bindings(m),
                )
                if m.connection_checks:
                    component["connection_checks"] = [
                        dict(
                            instances=block.instances,
                            claims=[m.claims[i].label for i in block.claims],
                        )
                        for block in m.connection_checks
                    ]
                result["components"].append(component)
        return result

    def modules(self):
        """Reachable module definitions, dependencies before their users."""
        seen = {}

        def visit(model):
            if model.name in seen:
                if seen[model.name] != model:
                    raise SpecError(f"conflicting component definitions named {model.name}")
                return
            for item in model.instances:
                visit(item.model)
            if model.name in seen:
                raise SpecError(f"component and enclosing system both named {model.name}")
            seen[model.name] = model

        visit(self)
        return tuple(seen.values())

    @property
    def internal_outputs(self):
        """Child outputs still subject to the contract inside a closed system."""
        public = {s.name for s in self.outputs}
        hidden = []
        for child in self.instances:
            for s in child.model.outputs + child.model.internal_outputs:
                key = child.bindings.get(s.name, f"{child.name}_{s.name}")
                if key not in public:
                    hidden.append(replace(s, name=key))
        return tuple(hidden)

    def output_drivers(self):
        """In a structural module, a public output is a child port or a state tap."""
        ports = {i.bindings[s.name] for i in self.instances for s in i.model.outputs}
        equations = {e.name: e.expr for e in self.equations}
        return {
            s.name: s.name if s.name in ports else equations[s.name].value for s in self.outputs
        }

    def connections(self):
        """Return each immediate connection with the direction resolved."""
        drivers = {
            child.bindings[s.name]: f"{child.name}.{s.name}"
            for child in self.instances
            for s in child.model.outputs + child.model.states
        }
        for child in self.instances:
            for pin in child.model.inputs:
                if source := drivers.get(child.bindings[pin.name]):
                    yield source, f"{child.name}.{pin.name}", pin.type

    def state_paths(self):
        if not self.instances:
            return {s.name: s.name for s in self.states}
        return {
            i.bindings[key]: f"{i.name}.{path}"
            for i in self.instances
            for key, path in i.model.state_paths().items()
        }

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
