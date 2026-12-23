"""Read the typed IR back independently of the original sentence structure."""

from .ir import BOOL, Model

_CONNECTIVES = {
    "add": "plus",
    "sub": "minus",
    "mul": "times",
    "and": "and",
    "or": "or",
    "xor": "exclusive or",
    "eq": "equals",
    "ne": "differs from",
    "le": "is at most",
    "ge": "is at least",
    "lt": "is less than",
    "gt": "is greater than",
    "bor": "bitwise or",
    "band": "bitwise and",
    "bxor": "bitwise exclusive or",
}


class Reading:
    def __init__(self, model: Model):
        self.m = model
        self.outputs = {s.name for s in model.outputs}

    def noun(self, key):
        return f"“{self.m.phrases.get(key, key)}”"

    def value(self, x):
        return self.noun(x) if isinstance(x, str) else str(x).lower()

    def expr(self, expr):
        op = expr.op
        if op == "literal":
            return self.value(expr.value)
        if op == "ref":
            return self.noun(expr.value)
        if op == "next":
            return f"the next value of {self.noun(expr.value)}"
        a = [self.expr(x) for x in expr.args]
        if op in _CONNECTIVES:
            return f"({a[0]} {_CONNECTIVES[op]} {a[1]})"
        if op == "not":
            return f"not {a[0]}"
        if op == "bnot":
            return f"the bitwise complement of {a[0]}"
        if op == "bit":
            return f"bit {expr.value} of {a[0]}"
        if op == "concat":
            return f"({a[0]} followed by {a[1]})"
        if op == "resize":
            return f"({a[0]} resized to {expr.value} bits)"
        if op == "if":
            return f"(if {a[0]} then {a[1]} else {a[2]})"
        raise ValueError(op)

    def claim(self, c):
        test = self.expr(c.test)
        if c.kind == "assume":
            return f"Consider only inputs satisfying {test}."
        if c.kind == "cover":
            return f"Seek a trace from reset reaching {test}."
        if c.kind == "invariant":
            return f"Check {test} at reset and after every update."
        if c.within:
            return (
                f"If {self.expr(c.trigger)} holds at step t, check {test} at least once "
                f"from t through t + {c.within}, inclusive."
            )
        if c.trigger:
            return f"If {self.expr(c.trigger)} holds, check {test} on this transition."
        return f"Check {test} on every transition."

    def update(self, eq):
        result = [f"For {self.noun(eq.name)}, use the first matching rule."]
        value = eq.expr
        while value.op == "if":
            guard, yes, value = value.args
            result.append(f"  If {self.expr(guard)}, use {self.expr(yes)}.")
        action = (
            "keep the current value"
            if value.op == "ref" and value.value == eq.name
            else f"use {self.expr(value)}"
        )
        result.append("  " + ("Otherwise, " if len(result) > 1 else "Always ") + action + ".")
        return result

    def behavior(self):
        lines = []
        for s in self.m.states:
            lines.append(f"At reset, set {self.noun(s.name)} to {self.value(s.initial)}.")
        for s in self.m.constants:
            lines.append(f"Fix {self.noun(s.name)} at {self.value(s.initial)}.")
        lines += ["", "Read the inputs and current state together."]
        for eq in self.m.equations:
            verb = "Report" if eq.name in self.outputs else "Define"
            relation = "as true exactly when" if eq.expr.type == BOOL else "as"
            lines.append(f"{verb} {self.noun(eq.name)} {relation} {self.expr(eq.expr)}.")
        if self.m.updates:
            lines += ["", "Choose all new values before changing any state."]
            for eq in self.m.updates:
                lines += self.update(eq)
        return "\n".join(lines).strip()

    def text(self):
        lines = [self.m.name, self.m.intent, "", "Vocabulary"]
        for kind, group in (
            ("Input", self.m.inputs),
            ("State", self.m.states),
            ("Output", self.m.outputs),
        ):
            for s in group:
                lines.append(f"  {kind} {self.noun(s.name)} → {s.name} ({s.type})")
        lines += ["", self.behavior(), "", "Claims"]
        lines += [f"  Line {c.at.line}. {self.claim(c)}" for c in self.m.claims]
        return "\n".join(lines)
