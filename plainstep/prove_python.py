"""Validate the actual Python AST of a generated module against the IR with Z3.

No adapter code is executed. Reject unsupported syntax. Integer operators
are evaluated with enough sign bits for exact Python intermediate values.
"""

import ast
from pathlib import Path

import z3

from .compare import Comparison
from .ir import BOOL, SpecError
from .symbolic import all_of, any_of, literal, read
from .translation import feasible, reference


def _unsupported(node):
    raise SpecError(
        f"unsupported Python {type(node).__name__} at adapter line {getattr(node, 'lineno', '?')}"
    )


def _name(node, text):
    return isinstance(node, ast.Name) and node.id == text


def _bool(value, node):
    if not z3.is_bool(value):
        _unsupported(node)
    return value


def _integer(n):
    return z3.BitVecVal(n, max(2, n.bit_length() + 1))


def _symbolic(value, typ):
    if typ == BOOL:
        return value
    if typ.members:
        result = z3.StringVal(typ.members[-1])
        for i, member in enumerate(typ.members[:-1]):
            result = z3.If(value == i, z3.StringVal(member), result)
        return result
    return z3.ZeroExt(1, value)


def _extend(x, n):
    if n > 16384:
        raise SpecError("Python proof intermediate exceeds 16384 bits")
    return z3.SignExt(n - x.size(), x)


def _align(a, b, node, extra=0):
    if z3.is_bv(a) and z3.is_bv(b):
        width = max(a.size(), b.size()) + extra
        return _extend(a, width), _extend(b, width)
    if not extra and ((z3.is_string(a) and z3.is_string(b)) or (z3.is_bool(a) and z3.is_bool(b))):
        return a, b
    _unsupported(node)


def _bin(node, a, b):
    op = node.op
    if isinstance(op, (ast.LShift, ast.RShift)):
        if (
            not z3.is_bv(a)
            or not isinstance(node.right, ast.Constant)
            or type(node.right.value) is not int
        ):
            _unsupported(node)
        count = node.right.value
        if isinstance(op, ast.LShift):
            return _extend(a, a.size() + count) << count
        return a >> min(count, a.size())
    if isinstance(op, (ast.BitAnd, ast.BitOr, ast.BitXor)):
        x, y = _align(a, b, node)
        if z3.is_string(x):
            _unsupported(node)
        if isinstance(op, ast.BitAnd):
            return x & y
        if isinstance(op, ast.BitOr):
            return x | y
        return x ^ y
    if not z3.is_bv(a) or not z3.is_bv(b):
        _unsupported(node)
    if isinstance(op, ast.Mult):
        width = a.size() + b.size()
        return _extend(a, width) * _extend(b, width)
    x, y = _align(a, b, node, 1)
    if isinstance(op, ast.Add):
        return x + y
    if isinstance(op, ast.Sub):
        return x - y
    _unsupported(node)


def _equal(a, b):
    """Reduce equality of literal choice trees to the same Boolean guards.

    The supported string expressions are constants and conditional selections.
    Keeping them out of a large bit-vector miter avoids mixing theories. Never
    assume a legal enum encoding or discard a branch of the Python program.
    """
    if not z3.is_string(a):
        return a == b
    seen = {}

    def compare(x, y):
        key = (x.get_id(), y.get_id())
        if key not in seen:
            if z3.is_app_of(x, z3.Z3_OP_ITE):
                cond, yes, no = x.children()
                result = z3.If(cond, compare(yes, y), compare(no, y))
            elif z3.is_app_of(y, z3.Z3_OP_ITE):
                result = compare(y, x)
            else:
                result = z3.simplify(x == y)
            seen[key] = result
        return seen[key]

    return compare(a, b)


def _compare(node, op, a, b):
    if isinstance(op, (ast.Is, ast.IsNot)):
        if type(a) is not type or type(b) is not type:
            _unsupported(node)
        return z3.BoolVal((a is b) == isinstance(op, ast.Is))
    if isinstance(op, ast.In) and z3.is_string(a) and type(b) is tuple:
        return any_of(*(_equal(a, z3.StringVal(item)) for item in b))
    if type(a) is frozenset and type(b) is frozenset:
        if not isinstance(op, (ast.Eq, ast.NotEq)):
            _unsupported(node)
        return z3.BoolVal((a == b) == isinstance(op, ast.Eq))
    x, y = _align(a, b, node)
    if isinstance(op, ast.Eq):
        return _equal(x, y)
    if isinstance(op, ast.NotEq):
        return z3.Not(_equal(x, y))
    if not z3.is_bv(x):
        _unsupported(node)
    if isinstance(op, ast.Lt):
        return x < y
    if isinstance(op, ast.LtE):
        return x <= y
    if isinstance(op, ast.Gt):
        return x > y
    if isinstance(op, ast.GtE):
        return x >= y
    _unsupported(node)


class Expressions:
    def __init__(self, model=None, inputs=None, state=None):
        if model is None:
            self.env = {}
            return
        self.env = {
            "state": {s.name: _symbolic(state[s.name], s.type) for s in model.states},
            "inputs": {s.name: _symbolic(inputs[s.name], s.type) for s in model.inputs},
            "bool": bool,
            "int": int,
            "str": str,
            "dict": dict,
        }

    def call(self, node):
        if node.keywords:
            _unsupported(node)
        fn = node.func
        if isinstance(fn, ast.Attribute) and fn.attr == "keys" and not node.args:
            obj = self.eval(fn.value)
            if type(obj) is dict:
                return frozenset(obj)
        if len(node.args) != 1:
            _unsupported(node)
        arg = self.eval(node.args[0])
        if _name(fn, "type"):
            if type(arg) is dict:
                return dict
            if z3.is_bool(arg):
                return bool
            if z3.is_bv(arg):
                return int
            if z3.is_string(arg):
                return str
        if _name(fn, "set") and type(arg) is tuple:
            return frozenset(arg)
        if _name(fn, "bool") and z3.is_bv(arg):
            return arg != 0
        _unsupported(node)

    def eval(self, node):
        if isinstance(node, ast.Name) and node.id in self.env:
            return self.env[node.id]
        if isinstance(node, ast.Constant):
            if type(node.value) is bool:
                return z3.BoolVal(node.value)
            if type(node.value) is int:
                return _integer(node.value)
            if type(node.value) is str and node.value.isascii() and "\\" not in node.value:
                return z3.StringVal(node.value)
        if isinstance(node, ast.Tuple) and all(
            isinstance(n, ast.Constant)
            and type(n.value) is str
            and n.value.isidentifier()
            and n.value.isascii()
            for n in node.elts
        ):
            return tuple(n.value for n in node.elts)
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
            obj = self.eval(node.value)
            if type(obj) is dict and node.slice.value in obj:
                return obj[node.slice.value]
        if isinstance(node, ast.Call):
            return self.call(node)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return z3.Not(_bool(self.eval(node.operand), node))
        if isinstance(node, ast.BoolOp):
            args = [_bool(self.eval(n), node) for n in node.values]
            return z3.And(*args) if isinstance(node.op, ast.And) else z3.Or(*args)
        if isinstance(node, ast.BinOp):
            return _bin(node, self.eval(node.left), self.eval(node.right))
        if isinstance(node, ast.Compare):
            a = self.eval(node.left)
            comparisons = []
            for op, right in zip(node.ops, node.comparators, strict=True):
                b = self.eval(right)
                comparisons.append(_compare(node, op, a, b))
                a = b
            return all_of(*comparisons)
        if isinstance(node, ast.IfExp):
            cond = _bool(self.eval(node.test), node)
            a, b = _align(self.eval(node.body), self.eval(node.orelse), node)
            return z3.If(cond, a, b)
        _unsupported(node)

    def fields(self, node, group):
        if not isinstance(node, ast.Dict):
            _unsupported(node)
        result = {}
        for key, value in zip(node.keys, node.values, strict=True):
            if (
                not isinstance(key, ast.Constant)
                or type(key.value) is not str
                or key.value in result
            ):
                _unsupported(node)
            result[key.value] = self.eval(value)
        if result.keys() != {s.name for s in group}:
            raise SpecError(f"incorrect Python result fields on line {node.lineno}")
        return result

    def step(self, body, model):
        guards = []
        for stmt in body[:-1]:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                lhs = stmt.targets[0]
                if not isinstance(lhs, ast.Name) or not lhs.id.startswith("v_"):
                    _unsupported(stmt)
                self.env[lhs.id] = self.eval(stmt.value)
            elif isinstance(stmt, ast.If) and not stmt.orelse and len(stmt.body) == 1:
                exception = stmt.body[0]
                if not isinstance(exception, ast.Raise) or exception.cause is not None:
                    _unsupported(stmt)
                call = exception.exc
                if not (
                    isinstance(call, ast.Call)
                    and _name(call.func, "ValueError")
                    and not call.keywords
                    and len(call.args) == 1
                    and isinstance(call.args[0], ast.Constant)
                    and type(call.args[0].value) is str
                ):
                    _unsupported(stmt)
                guards.append(_bool(self.eval(stmt.test), stmt.test))
            else:
                _unsupported(stmt)
        last = body[-1]
        if not (
            isinstance(last, ast.Return)
            and isinstance(last.value, ast.Tuple)
            and len(last.value.elts) == 2
        ):
            _unsupported(last)
        outputs, following = last.value.elts
        return (
            z3.Not(any_of(*guards)),
            self.fields(outputs, model.outputs),
            self.fields(following, model.states),
        )


def _body(node):
    body = node.body
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and type(body[0].value.value) is str
    ):
        body = body[1:]
    if not body:
        _unsupported(node)
    return body


def _parse(path):
    try:
        source = Path(path).read_text(encoding="utf-8")
        module = ast.parse(source)
        compile(
            module, str(path), "exec"
        )  # Check Python syntax and scoping. Never execute the file.
    except (ValueError, SyntaxError) as err:
        raise SpecError(f"invalid Python source. {err}") from err
    definitions = {}
    for fn in _body(module):
        if (
            not isinstance(fn, ast.FunctionDef)
            or fn.name not in ("initial", "step", "_evaluate")
            or fn.name in definitions
        ):
            _unsupported(fn)
        args = fn.args
        expected = [] if fn.name == "initial" else ["state", "inputs"]
        if (
            fn.decorator_list
            or fn.returns
            or getattr(fn, "type_params", None)
            or args.posonlyargs
            or args.kwonlyargs
            or args.vararg
            or args.kwarg
            or args.defaults
            or any(a.annotation for a in args.args)
            or [a.arg for a in args.args] != expected
        ):
            _unsupported(fn)
        definitions[fn.name] = _body(fn)
    initial = definitions.get("initial", [])
    if len(initial) != 1 or not isinstance(initial[0], ast.Return) or "step" not in definitions:
        raise SpecError("expected initial() and step(state, inputs) in Python module")
    if "_evaluate" in definitions:
        wrapper = ast.parse("return _evaluate(state, inputs)").body[0]
        if len(definitions["step"]) != 1 or ast.dump(definitions["step"][0]) != ast.dump(wrapper):
            raise SpecError(
                "the Python step wrapper must delegate directly to _evaluate(state, inputs)"
            )
    return initial[0].value, definitions.get("_evaluate", definitions["step"])


def prove_python(model, path, timeout_ms=30000, export=None):
    """Compare the Python source semantics with the IR over arbitrary typed inputs."""
    initial, body = _parse(path)
    issue = feasible(model, timeout_ms)
    if issue:
        return issue
    inputs, state, typed, legal, outputs, following = reference(model)
    values = Expressions().fields(initial, model.states)
    accepted, actual, after = Expressions(model, inputs, state).step(body, model)
    differences = {"acceptance": accepted != legal}
    for label, group, observed, expected in (
        ("reset", model.states, values, {s.name: literal(s.type, s.initial) for s in model.states}),
        ("output", model.outputs, actual, outputs),
        ("next", model.states, after, following),
    ):
        for s in group:
            a, b = _align(observed[s.name], _symbolic(expected[s.name], s.type), initial)
            different = z3.Not(_equal(a, b))
            differences[f"{label}.{s.name}"] = (
                different if label == "reset" else z3.And(legal, different)
            )
    solver = z3.Solver()
    solver.set(timeout=timeout_ms)
    solver.add(typed, z3.Or(*differences.values()))
    if export:
        Path(export).write_text(
            "; Python versus IR. A mismatch exists iff SAT.\n" + solver.to_smt2(), encoding="utf-8"
        )
    status = solver.check()
    if status == z3.unknown:
        return Comparison("unknown", solver.reason_unknown())
    if status == z3.unsat:
        return Comparison(
            "proved",
            "Z3 verified Python reset, acceptance, outputs and next state for every typed state/input pair",
        )
    sol = solver.model()
    wrong = [
        name
        for name, test in differences.items()
        if z3.is_true(sol.eval(test, model_completion=True))
    ]
    s0 = {s.name: read(sol, state[s.name], s.type) for s in model.states}
    i0 = {s.name: read(sol, inputs[s.name], s.type) for s in model.inputs}
    return Comparison("different", f"state {s0}, inputs {i0}, mismatch in {', '.join(wrong)}")
