# Compact notation for bit-level models

The primary input is [controlled English](english.md). A second front end serves authors who need explicit bit operations, named constants or short hardware identifiers. A file starting with `spec` selects the compact grammar. Both front ends construct the same typed expressions and use the same transition, proof, code generation and trace semantics.

See [the byte adder](../examples/meter/src/meter.pspec) and [the buffer](../examples/buffer/src/buffer.pspec).

```text
spec Example.
intent "Make the high bit visible".
input word is unsigned 8.
output high is boolean.
emit high as bit 7 of word.
require "High half" that high is (word is at least 128).
cover "All bits set" when word is 255.
```

Identifiers start with an ASCII letter and continue with letters, digits or underscores. They are case sensitive. Keywords are lowercase. Strings use JSON quoting. A `#` starts a line comment. Each declaration, branch and claim ends with a period.

```text
spec Name.
intent "Optional purpose".
type Phase is one of idle, active, done.
constant limit is unsigned 4 with value 10.
input request is boolean.
state phase is Phase initially idle.
output busy is boolean.
let starting be request and phase is idle.
emit busy as phase is active.
update phase:
    when starting, use active.
    when phase is active, use done.
    otherwise, keep.
# Assumptions constrain inputs only.
invariant "Valid state" that phase is idle or phase is active or phase is done.
require "Start" when starting then next phase is active.
require "Completion" when starting then phase is done within 2 steps.
cover "Reached completion" when phase is done.
```

An unconditional assignment can use `update phase to idle.`. Use `next` only with a state name in a same-step requirement or cover. Use `require "label" that condition.` for an unconditional safety check. Labels must be unique. Declare choice types before use. Definitions may refer forward to other definitions when the dependency graph is acyclic.

Expressions bind in this order from low to high.

1. `or`, then `xor`, then `and`, then prefix `not`
2. `is`, `equals`, `=`, `is not`, `!=`, `is less than`, `<`, `is greater than`, `>`, `is at most`, `<=`, `is at least`, `>=`
3. Bitwise `|`, then `^`, then `&`
4. `plus` or `+`, `minus` or `-`
5. `times` or `*`
6. Bitwise complement `~` and `bit N of X`

Use parentheses to group expressions. `if C then A else B` selects one of two equally typed values. `resize(X, W)` zero extends or truncates to W low bits. `concat(A, B)` places A above B. Boolean values are `true` and `false`. Decimal integers need a width from a destination, another operand, a typed constant or a resize. Bit positions start at zero.
