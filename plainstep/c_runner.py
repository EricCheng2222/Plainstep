"""Generate a small C trace program and a separate exhaustive comparison driver."""

import json
import math

from .ir import BOOL


def _write(group, obj, field):
    lines = ['fputs("{", stdout);']
    for i, s in enumerate(group):
        key = json.dumps(("," if i else "") + json.dumps(s.name) + ":")
        lines.append(f"fputs({key}, stdout);")
        value = f"{obj}.{field}_{s.name}"
        if s.type == BOOL:
            lines.append(f'fputs({value} ? "true" : "false", stdout);')
        elif s.type.members:
            lines.append(f"switch ({value}) {{")
            for index, member in enumerate(s.type.members):
                text = json.dumps(json.dumps(member))
                lines.append(f"case {index}: fputs({text}, stdout); break;")
            lines += ['default: fputs("null", stdout); break;', "}"]
        elif s.type.width > 64:
            lines.append(f"print_word({value});")
        else:
            lines.append(f'printf("%" PRIu64, {value});')
    return lines + ['fputs("}", stdout);']


def _prelude(m, need_input):
    p = "ps_" + m.name
    lines = [f'#include "{m.name}.h"', "#include <stdio.h>", "#include <inttypes.h>"]
    if need_input:
        lines += ["#include <string.h>"]
    if any(s.type.width > 64 for s in m.outputs + m.states + m.inputs):
        lines += [
            "",
            f"static void print_word({p}_Word x) "
            + """{
    char digits[78];
    unsigned n = 0;
    bool more;
    do {
        uint64_t rem = 0;
        more = false;
        for (int i = 7; i >= 0; --i) {
            uint64_t part = (rem << 32) | x.limb[i];
            x.limb[i] = (uint32_t)(part / 10);
            rem = part % 10;
            if (x.limb[i]) more = true;
        }
        digits[n++] = (char)('0' + rem);
    } while (more);
    while (n) putchar(digits[--n]);
}""",
        ]
    if need_input and any(s.type.width <= 64 for s in m.inputs):
        lines += [
            "",
            """static bool number(const char *token, uint64_t *result) {
    if (!token || !*token) return false;
    uint64_t value = 0;
    for (; *token; ++token) {
        if (*token < '0' || *token > '9') return false;
        unsigned digit = (unsigned)(*token - '0');
        if (value > (UINT64_MAX - digit) / 10) return false;
        value = value * 10 + digit;
    }
    *result = value;
    return true;
}""",
        ]
    if need_input and any(s.type.width > 64 for s in m.inputs):
        lines += [
            "",
            f"static bool word(const char *token, {p}_Word *value) "
            + """{
    if (!token || !*token) return false;
    for (; *token; ++token) {
        if (*token < '0' || *token > '9') return false;
        uint64_t carry = (unsigned)(*token - '0');
        for (unsigned i = 0; i < 8; ++i) {
            carry += (uint64_t)value->limb[i] * 10;
            value->limb[i] = (uint32_t)carry;
            carry >>= 32;
        }
        if (carry) return false;
    }
    return true;
}""",
        ]
    return lines


def _indent(lines, spaces=8):
    return [" " * spaces + line for line in lines]


def _record(m, inputs):
    lines = ['fputs("{", stdout);']
    if inputs:
        lines += [
            r'fputs("\"inputs\":", stdout);',
            *_write(m.inputs, "inputs", "i"),
            r'fputs(",", stdout);',
        ]
    return lines + [
        r'fputs("\"outputs\":", stdout);',
        *_write(m.outputs, "outputs", "o"),
        r'fputs(",\"next\":", stdout);',
        *_write(m.states, "next", "s"),
        r'puts("}");',
    ]


def main_source(m):
    """Each stdin line represents one step. No arguments or external JSON library."""
    p = "ps_" + m.name
    order = " ".join(s.name for s in m.inputs) or "(blank line)"
    lines = [
        "/* Generated Plainstep trace runner. Enter unsigned decimal values, one step per line.",
        f"   Input order: {order} */",
        *_prelude(m, True),
        "",
        "int main(void) {",
        f"    {p}_State state = {p}_initial();",
        f"    char line[{max(4096, len(m.inputs) * 82 + 2)}];",
        "    size_t row = 0;",
        "    while (fgets(line, sizeof line, stdin)) {",
        "        ++row;",
        r"        if (!strchr(line, '\n') && !feof(stdin)) goto invalid;",
        f"        {p}_Inputs inputs = {{0}};",
        f"        {p}_Outputs outputs;",
        f"        {p}_State next;",
        r'        const char *sep = " \t\r\n";',
    ]
    if any(s.type == BOOL for s in m.inputs):
        lines.append("        uint64_t flag;")
    for i, s in enumerate(m.inputs):
        token = "strtok(line, sep)" if i == 0 else "strtok(NULL, sep)"
        var = "inputs.i_" + s.name
        if s.type == BOOL:
            lines += [
                f"        if (!number({token}, &flag) || flag > 1) goto invalid;",
                f"        {var} = flag != 0;",
            ]
        else:
            reader = "word" if s.type.width > 64 else "number"
            lines.append(f"        if (!{reader}({token}, &{var})) goto invalid;")
    last = "NULL" if m.inputs else "line"
    lines += [
        f"        if (strtok({last}, sep)) goto invalid;",
        f"        if (!{p}_step(state, inputs, &outputs, &next)) goto invalid;",
        *_indent(_record(m, True)),
        "        state = next;",
        "    }",
        "    return ferror(stdin) || fflush(stdout) != 0;",
        "invalid:",
        f'    fprintf(stderr, "Rejected line %zu. Expected legal input values in order: {order}\\n", row);',
        "    return 2;",
        "}",
        "",
    ]
    return "\n".join(lines)


def comparison_source(m):
    """Enumerate small input/state domains in the same order as itertools.product."""
    p = "ps_" + m.name
    group = m.inputs + m.states
    total = math.prod(s.type.size for s in group)
    lines = [
        *_prelude(m, False),
        "",
        "int main(void) {",
        f"    {p}_State initial = {p}_initial();",
        "    (void)initial;",
        *_indent(_write(m.states, "initial", "s"), 4),
        '    puts("");',
        f"    for (uint64_t i = 0; i < UINT64_C({total}); ++i) {{",
        f"        {p}_Inputs inputs = {{0}};",
        f"        {p}_State state = {{0}};",
        f"        {p}_Outputs outputs = {{0}};",
        f"        {p}_State next = {{0}};",
    ]
    if group:
        lines.append("        uint64_t n = i;")
    for index, s in enumerate(reversed(group)):
        name = "inputs.i_" if s in m.inputs else "state.s_"
        lines.append(f"        {name}{s.name} = n % UINT64_C({s.type.size});")
        if index + 1 < len(group):
            lines.append(f"        n /= UINT64_C({s.type.size});")
    lines += [
        f"        if (!{p}_step(state, inputs, &outputs, &next)) {{",
        '            puts("rejected");',
        "            continue;",
        "        }",
        *_indent(_record(m, False)),
        "    }",
        "    return fflush(stdout) != 0;",
        "}",
        "",
    ]
    return "\n".join(lines)
