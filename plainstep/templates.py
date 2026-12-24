"""Finite, data-only expansion of project-local English patterns.

Expressions inside braces are parsed, never executed. The interpreter below
knows only named parameters, finite collections, and a short list of operations.
Every emitted sentence goes back through the normal Plainstep type checker.
"""

from __future__ import annotations

import ast
import operator
import re

from .behavior import ORDINALS, number
from .english import _sentences, checked_phrase
from .ir import SpecError

_SLOT = re.compile(r"\{([^{}]+)\}")
_NAME = r"[a-z][a-z_]*"
_LIMIT = 4096
_COMPARISONS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}


def _word(bits):
    if type(bits) is not int or not 1 <= bits <= 256:
        raise ValueError("a word width must be from 1 to 256")
    article = "an" if str(bits).startswith("8") or bits in (11, 18) else "a"
    return f"{article} {bits}-bit unsigned number"


def _list(items, conjunction="and"):
    if not isinstance(items, (list, tuple)) or conjunction not in ("and", "or"):
        raise ValueError("list_of expects a sequence and 'and' or 'or'")
    if len(items) < 2:
        return "".join(items)
    sep = " " if len(items) == 2 else ", "
    return _join(", ", items[:-1]) + f"{sep}{conjunction} {items[-1]}"


def _ordinal(n):
    if not 0 <= n < len(ORDINALS):
        raise ValueError(f"ordinal index must be between 0 and {len(ORDINALS) - 1}")
    return ORDINALS[n]


def _join(sep, values):
    if not isinstance(sep, str) or not isinstance(values, (tuple, list)):
        raise ValueError("join expects a separator and a list of phrases")
    if sum(map(len, values)) + max(0, len(values) - 1) * len(sep) > 65536:
        raise ValueError("pattern phrase too long")
    return sep.join(values)


def _range(*args):
    values = range(*args)
    if len(values) > _LIMIT:
        raise ValueError("pattern range too large")
    return list(values)


def _text(value):
    if type(value) not in (int, str):
        raise ValueError("text expects a number or phrase")
    return str(value)


_FUNCTIONS = {
    "len": len,
    "range": _range,
    "min": min,
    "max": max,
    "bits": int.bit_length,
    "word": _word,
    "ordinal": _ordinal,
    "join": _join,
    "list_of": _list,
    "reverse": lambda xs: xs[::-1],
    "distinct": lambda xs: len(set(xs)) == len(xs),
    "text": _text,
}


def _truth(value):
    if type(value) is not bool:
        raise ValueError("expected a Boolean condition")
    return value


class Expansion:
    def __init__(self, at, filename):
        self.at = at
        self.filename = filename
        self.line = 1
        self.remaining = 200000
        self.characters = 2000000
        self.lines = []
        self.trees = {}

    def visit(self, node, env):
        self.remaining -= 1
        if self.remaining < 0:
            raise ValueError("pattern expansion budget exceeded")

        def read(x):
            return self.visit(x, env)

        if isinstance(node, ast.Name):
            if node.id not in env:
                raise ValueError(f"unknown pattern parameter {node.id!r}")
            return env[node.id]
        if isinstance(node, ast.Constant) and type(node.value) in (str, int, bool):
            return node.value
        if isinstance(node, ast.List):
            return [read(item) for item in node.elts]
        if isinstance(node, ast.ListComp) and len(node.generators) == 1:
            gen = node.generators[0]
            if isinstance(gen.target, ast.Name) and not gen.is_async:
                items = []
                for item in read(gen.iter):
                    local = env | {gen.target.id: item}
                    if all(_truth(self.visit(guard, local)) for guard in gen.ifs):
                        items.append(self.visit(node.elt, local))
                return items
        if isinstance(node, ast.Attribute):
            # A record field is a data key, never Python attribute access.
            value = read(node.value)
            if type(value) is dict and node.attr in value:
                return value[node.attr]
            raise ValueError(f"unknown field {node.attr!r}")
        if isinstance(node, ast.Subscript):
            return read(node.value)[read(node.slice)]
        if isinstance(node, ast.Slice):
            return slice(*(read(k) if k else None for k in (node.lower, node.upper, node.step)))
        if isinstance(node, ast.IfExp):
            return read(node.body if _truth(read(node.test)) else node.orelse)
        if isinstance(node, ast.Compare):
            a = read(node.left)
            for op, rhs in zip(node.ops, node.comparators, strict=True):
                if type(op) not in _COMPARISONS:
                    raise ValueError("unsupported comparison")
                b = read(rhs)
                if not _COMPARISONS[type(op)](a, b):
                    return False
                a = b
            return True
        if isinstance(node, ast.BoolOp):
            combine = all if isinstance(node.op, ast.And) else any
            return combine(_truth(read(v)) for v in node.values)
        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.Not):
                return not _truth(read(node.operand))
            if isinstance(node.op, ast.USub):
                return -read(node.operand)
        if isinstance(node, ast.BinOp):
            a, b = read(node.left), read(node.right)
            if isinstance(node.op, ast.Add) and type(a) is type(b) and type(a) in (int, str, list):
                value = a + b
                if isinstance(value, (str, list)) and len(value) > 65536:
                    raise ValueError("pattern value too long")
                return value
            if type(a) is type(b) is int:
                if isinstance(node.op, ast.Sub):
                    return a - b
                if isinstance(node.op, ast.Mult) and a.bit_length() + b.bit_length() <= 1024:
                    return a * b
                if isinstance(node.op, ast.FloorDiv):
                    return a // b
                if isinstance(node.op, ast.Mod):
                    return a % b
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            if fn := _FUNCTIONS.get(node.func.id):
                return fn(*(read(arg) for arg in node.args))
        raise ValueError(f"unsupported pattern expression {type(node).__name__}")

    def expression(self, code, env):
        try:
            if code not in self.trees:
                self.trees[code] = ast.parse(code.strip(), mode="eval").body
            return self.visit(self.trees[code], env)
        except (SyntaxError, ValueError, TypeError, LookupError, ArithmeticError) as exc:
            raise SpecError(f"invalid pattern expression {{{code}}}: {exc}", self.at) from None

    def render(self, sentence, env):
        def insert(match):
            value = self.expression(match[1], env)
            if type(value) not in (int, str):
                raise SpecError(f"expected a number or phrase for {match[0]}", self.at)
            return str(value)

        text = _SLOT.sub(insert, sentence)
        if any(c in text for c in "{}\n\r#.") or not text.strip():
            raise SpecError("a pattern must emit one complete sentence at a time", self.at)
        self.characters -= len(text)
        if self.characters < 0:
            raise SpecError("too much expanded English", self.at)
        return text[0].upper() + text[1:]

    def block(self, rows, env):
        i = 0
        while i < len(rows):
            self.remaining -= 1
            if self.remaining < 0:
                raise SpecError("pattern expansion budget exceeded", self.at)
            location, sentence = rows[i]
            self.line = location.line
            i += 1
            text = sentence.lower()
            if m := re.fullmatch(rf"let ({_NAME}) be \{{(.+)\}}", text):
                if m[1] in env:
                    raise SpecError(f"duplicate pattern binding {m[1]!r}", self.at)
                env[m[1]] = self.expression(m[2], env)
            elif m := re.fullmatch(r'check \{(.+)\} or report "([^"]+)"', text):
                if not _truth(self.expression(m[1], env)):
                    raise SpecError(m[2], self.at)
            elif m := re.fullmatch(rf"(?:for each ({_NAME}) in|if) \{{(.+)\}}", text):
                end, middle = _end(rows, i, "for" if m[1] else "if", self.at)
                value = self.expression(m[2], env)
                if m[1]:
                    if type(value) not in (list, tuple) or m[1] in env:
                        raise SpecError("use a fresh loop name and a finite list", self.at)
                    for item in value:
                        self.block(rows[i:end], env | {m[1]: item})
                elif _truth(value):
                    self.block(rows[i:middle], env.copy())
                elif middle < end:
                    self.block(rows[middle + 1 : end], env.copy())
                i = end + 1
            elif text in ("otherwise", "end for", "end if"):
                raise SpecError(f"unexpected {sentence!r} in pattern", self.at)
            else:
                self.lines.append((self.at, self.render(sentence, env)))

    def expand(self, rows, env):
        try:
            self.block(rows, env.copy())
        except (ValueError, TypeError) as exc:
            raise SpecError(f"{self.filename}:{self.line}: {exc}", self.at) from None
        return self.lines


def _end(rows, start, kind, at):
    stack, middle = [kind], None
    for i in range(start, len(rows)):
        text = rows[i][1].lower()
        if text.startswith("if {"):
            stack.append("if")
        elif re.match(rf"for each {_NAME} in \{{", text):
            stack.append("for")
        elif text in ("end for", "end if"):
            if text != "end " + stack.pop():
                raise SpecError(f"mismatched {text!r} in pattern", at)
            if not stack:
                return i, middle or i
        elif text == "otherwise" and len(stack) == 1:
            if kind != "if" or middle:
                raise SpecError("unexpected 'Otherwise' in pattern", at)
            middle = i
    raise SpecError(f"expected 'End {kind}.' in pattern", at)


def read_pattern(library, filename, at):
    path = library.resolver.resolve(library.base, filename, at)
    source, library.dependencies[path] = library.resolver.source(path, at)
    try:
        rows = list(_sentences(source))
        for index, (_, sentence) in enumerate(rows):
            if sentence.lower() == "the expansion follows":
                if not index or index + 1 == len(rows):
                    break
                return rows[:index], rows[index + 1 :]
        raise SpecError("expected a pattern header, 'The expansion follows.' and a body")
    except SpecError as exc:
        raise SpecError(exc.diagnostic(filename, source), at) from None


def _capture(form, text, env, at):
    """Match literal prose with typed fields. An untyped field repeats an earlier value."""
    parts, types, positions, end = [], {}, {}, 0
    for match in _SLOT.finditer(form):
        parts.append(re.escape(form[end : match.start()]).replace(r"\[s\]", "s?"))
        name, _, kind = match[1].partition(":")
        if not re.fullmatch(_NAME, name):
            raise SpecError(f"invalid parameter {name!r}", at)
        if kind:
            if name in types or name in env:
                raise SpecError(f"duplicate pattern parameter {name!r}", at)
            types[name] = kind
            field = {
                "name": "[a-z]+(?:-[a-z]+)*",
                "phrase": "[a-z]+(?:[ -][a-z]+)*?",
                "names": "[a-z, -]+",
                "expression": "[a-z0-9(), -]+?",
            }.get(kind)
            if not field:
                if kind != "number" and not re.fullmatch(r"\d+\.\.\d+", kind):
                    raise SpecError(f"unknown pattern field type {kind!r}", at)
                field = "[a-z0-9-]+"
            positions[name] = len(parts)
            parts.append(f"(?P<{name}>{field})")
        elif name in env and type(env[name]) in (str, int):
            parts.append(re.escape(str(env[name])))
        elif name in types:
            parts.append(f"(?P={name})")
        else:
            raise SpecError(f"unbound pattern field {name!r}", at)
        end = match.end()
    parts.append(re.escape(form[end:]).replace(r"\[s\]", "s?"))
    text = text.lower()
    match = re.fullmatch("".join(parts), text)
    if not match:
        return None
    record = match.groupdict()
    # A single form may admit two different partitions of the same words.
    # Exclude each chosen boundary in turn by its distance to the end. A
    # second full match means the grammar would rely on regex greediness.
    if len(positions) > 1 or "[s]" in form:
        for key, index in positions.items():
            for boundary, offset in enumerate(match.span(key)):
                stop = index + boundary
                different = rf"(?!.{{{len(text) - offset}}}\Z)"
                candidate = "".join(parts[:stop]) + different + "".join(parts[stop:])
                if re.fullmatch(candidate, text):
                    raise SpecError(f"ambiguous value of {key!r} in {text!r}", at)
    for key, kind in types.items():
        value = record[key]
        if kind == "names":
            if not re.fullmatch(r"[a-z-]+(?:, [a-z-]+)*,? and [a-z-]+", value):
                raise SpecError("list at least two names, ending with 'and'", at)
            names = re.split(r", and |, | and ", value)
            if len(names) != len(set(names)):
                raise SpecError("a list needs distinct names", at)
            record[key] = [checked_phrase(name, at) for name in names]
        elif kind in ("name", "phrase"):
            checked_phrase(value, at)
        elif kind == "number":
            record[key] = number(value, at, 0, (1 << 256) - 1)
        elif ".." in kind:
            low, high = map(int, kind.split(".."))
            record[key] = number(value, at, low, high)
    return record


def behavior(rows, library):
    """Read project-defined sentences, then expand into ordinary declarations and claims."""
    from .behavior import is_claim

    start = 2 if len(rows) > 1 and rows[1][1].lower().startswith("its purpose is ") else 1
    at, use = rows[start]
    match = re.fullmatch(r'use "([^"]+)" for this behavior', use, re.I)
    if not match:
        raise SpecError('expected Use "file.english" for this behavior after the title', at)
    filename = match[1]
    header, body = read_pattern(library, filename, at)
    if header[0][1].lower() != "this pattern defines behavior":
        raise SpecError(f"{filename} must start with 'This pattern defines behavior.'", at)
    env, collections, optional, claims = {}, [], {}, []
    cursor = start + 1
    for _, rule in header[1:]:
        text = rule.lower()
        if m := re.fullmatch(r'read "(.+)"', text):
            if cursor >= len(rows):
                raise SpecError(f"expected {m[1]!r}", at)
            here, sentence = rows[cursor]
            record = _capture(m[1], sentence, env, here)
            if record is None:
                raise SpecError(f"expected {m[1]!r}", here)
            env.update(record)
            cursor += 1
        elif m := re.fullmatch(rf'collect ({_NAME}) from "(.+)"(?: as ({_NAME}))?', text):
            if m[1] in env and not any(key == m[1] for key, _, _ in collections):
                raise SpecError(f"duplicate binding {m[1]!r}", at)
            env.setdefault(m[1], [])
            if m.groups() in collections:
                raise SpecError(f"duplicate matching rule {rule!r}", at)
            if "{kind:" in m[2]:
                raise SpecError("the field 'kind' is reserved for the form name", at)
            collections.append(m.groups())
        elif m := re.fullmatch(rf'accept "(.+)" as ({_NAME})', text):
            if m[1] in optional or m[2] in env:
                raise SpecError("duplicate optional sentence or name", at)
            optional[m[1]] = m[2]
            env[m[2]] = False
        else:
            raise SpecError(f"unknown behavior rule in {filename}: {rule!r}", at)
    for here, sentence in rows[cursor:]:
        flag = optional.get(sentence.lower())
        matches = []
        for key, form, kind in collections:
            record = _capture(form, sentence, env, here)
            if record is not None:
                matches.append((key, record | {"kind": kind or key}))
        if len(matches) + bool(flag) > 1:
            raise SpecError(f"ambiguous sentence in {filename}: {sentence!r}", here)
        if flag:
            if env[flag]:
                raise SpecError(f"duplicate sentence {sentence!r}", here)
            env[flag] = True
        elif matches:
            key, record = matches[0]
            env[key].append(record)
        elif is_claim(sentence) or re.fullmatch(r"the .+ interface carries .+", sentence, re.I):
            claims.append((here, sentence))
        else:
            raise SpecError(f"no rule in {filename} matches {sentence!r}", here)
    return rows[:start] + Expansion(at, filename).expand(body, env) + claims
