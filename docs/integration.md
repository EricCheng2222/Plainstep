# Connecting implementations

## Shared vocabulary

Compile a document with `plainstep compile examples/buffer.english -o build`. The compiler uses the same typed model for all targets. A leading article is removed from English names. Words are joined into PascalCase for the system and lowercase with underscores for signals. The model's `phrases` dictionary maps symbols back to their original terms. Collisions are errors.

| English | Symbol | Verilog step port |
| --- | --- | --- |
| the incoming word | `incoming_word` | `i_incoming_word` |
| the buffer is full | `buffer_is_full` | `s_buffer_is_full` |
| the stored word after the step | `stored_word` in next state | `n_stored_word` |
| a word is available | `word_is_available` | `o_word_is_available` |

Run `plainstep explain FILE` to see the mapping for your document.

## JSON Lines for any programming or description language

A producer can write one JSON object per line. Each trace begins at reset. The minimum record contains the exact current input map.

```json
{"inputs":{"sender_is_offering_a_word":true,"receiver_is_ready":false,"incoming_word":42}}
```

A device or program can also supply observed outputs, state before the step and state after it. The following row describes the same transition.

```json
{"inputs":{"sender_is_offering_a_word":true,"receiver_is_ready":false,"incoming_word":42},"outputs":{"sender_can_proceed":true,"word_is_available":false,"outgoing_word":0},"next":{"buffer_is_full":true,"stored_word":42}}
```

Run `plainstep run examples/buffer.english examples/buffer.jsonl` or pipe the records into `plainstep run examples/buffer.english -`. Each optional map that you include must be complete. The simulator returns JSON Lines including the zero-based `step`, `state`, `inputs`, `outputs`, `next`, `hits`, `failures` and `pending`. The latter three record satisfied goals, failed claims and earliest outstanding deadlines. If supplied on replay, those fields must also agree. Unexpected keys, duplicate JSON keys, wrong types, invalid enum names and assumption violations are errors.

Use JSON booleans for facts, nonnegative integers for unsigned words and symbolic strings for choices. Preserve integer precision for wide values. A passing trace only covers the sampled execution. This interface does not require the implementation to expose its internal state if you only compare outputs.

## Python

`build/OneWordBuffer.py` is a standalone module with no project imports. Call `initial()` to obtain a fresh state dictionary and `step(state, inputs)` to obtain `(outputs, next_state)`. It validates the input and state shapes and checks assumptions. Use `plainstep run` or `Machine` to check claims over a trace.

```python
from plainstep import load
from plainstep.runtime import Machine

spec = load("examples/buffer.english")
machine = Machine(spec)
frame = machine.step({
    "sender_is_offering_a_word": True,
    "receiver_is_ready": False,
    "incoming_word": 42,
})
assert frame.outputs["word_is_available"] is False
assert frame.next["stored_word"] == 42
assert not frame.failures
```

A [handwritten adapter](../examples/implementations/buffer.py) demonstrates the same calling convention. A wrapper may marshal dictionaries to another runtime or existing software. `compare-python` executes the adapter in the compiler process. Only use trusted code.

```sh
plainstep compare-python examples/buffer.english examples/implementations/buffer.py
```

The checker calls `initial` and compares the returned values of `step` over all typed state/input pairs satisfying the assumptions, including unreachable states. This is exhaustive finite testing under the contract that the function is pure, deterministic, total, and has no hidden state. It cannot establish these conditions or verify arbitrary Python semantics. There is a default limit of one million raw state/input pairs before filtering. Increase `--limit` explicitly if affordable. Larger domains return `UNKNOWN` without sampling.

## Verilog-2005

`build/OneWordBuffer.v` contains two modules. Both use unsigned packed words with bit 0 least significant. Booleans use one bit. Enum values are their zero-based declaration indices, using the minimum width. Drive only valid encodings on normal cycles.

| Module | Inputs | Outputs |
| --- | --- | --- |
| `ps_OneWordBuffer_step` | `i_` inputs and `s_` current state | `o_` results and `n_` next state |
| `ps_OneWordBuffer` | `clk`, `rst` and `i_` inputs | `o_` results and `s_` registered state |

The wrapper uses synchronous active-high reset on the rising edge. Assert `rst` for a rising edge before the first normal step. Observe the combinational outputs before committing the next state. Deassert reset for normal operation. A stateless wrapper has no clock or reset. The compiler generates implementation logic without verification monitors. Assumptions remain the environment's responsibility.

```sh
plainstep compare-verilog examples/buffer.english examples/implementations/buffer.v
plainstep compare-verilog examples/buffer.english build/OneWordBuffer.v --clocked
```

The [handwritten step module](../examples/implementations/buffer.v) illustrates the first interface. To connect existing RTL, provide a self-contained Verilog file with a top-level adapter matching one of these interfaces. The comparison lowers the design with Yosys, checks the port types and supported netlist cells, binds SMT functions to the spec inputs and state, and asks Z3 whether any output or next-state bit can differ.

The default check proves combinational equality for every legal state and input. With `--clocked`, every register bit must be exposed once through the `s_` ports and use the rising edge of `clk`. The checker additionally requires that a reset edge establishes the specified initial state from arbitrary register and input bits, even unused encodings. Normal edges are checked under the declared types and assumptions. No pre-reset output guarantee is made. The check is about the synthesized two-valued transition relation. A concrete difference may start in an unreachable state.

The supported subset excludes latches, hidden registers, memories, asynchronous resets, black boxes, unknown bits in checked connections and unsupported cell kinds. Delay behavior, non-synthesizable testbench code and four-state simulation are outside the proof. The compiler uses native `yosys` if available and otherwise `yowasp-yosys`.

## Typed JSON for a new backend

`build/OneWordBuffer.json` is the export format `plainstep/1`. Reject other versions before interpretation. Lists preserve declaration or dependency order. Source locations consist of one-based line and column numbers.

| Field | Meaning |
| --- | --- |
| `name`, `intent`, `phrases` | System identifier, purpose and terminology |
| `enums` | Named choice types, each with its ordered `members` and `width` |
| `constants`, `inputs`, `states`, `outputs` | Named typed values. `initial` is set for constants and states. |
| `equations` | Local definitions and outputs in dependency order |
| `updates` | One expression per state. Evaluate all before committing any. |
| `claims` | Kind, label, test, optional trigger, optional response bound and source location |

Every expression includes `op`, ordered `args`, `value`, `type` and `at`. Type records include `kind`, `width`, `name` and `members`. Boolean values are distinct from one-bit unsigned words. The ordinary English front end uses a subset of these operations.

| Operations | Semantics |
| --- | --- |
| `literal`, `ref`, `next` | Typed value, named current value, named next state |
| `if` | Condition, true arm, false arm. Ordered rules are nested conditionals. |
| `and`, `or`, `xor`, `not` | Boolean operators |
| `eq`, `ne`, `lt`, `le`, `gt`, `ge` | Equality and unsigned order comparisons |
| `add`, `sub`, `mul` | Modular arithmetic with truncation at each node |
| `band`, `bor`, `bxor`, `bnot` | Width-preserving bitwise operations |
| `bit`, `resize` | Index or target width in `value`. Zero extend or retain low bits. |
| `concat` | First argument is the more significant part |

See [the IR types](../plainstep/ir.py) and [the reference interpreter](../plainstep/runtime.py). A new backend can first consume the JSON and replay common traces before implementing a stronger equivalence check. JSON is an export interface. The compiler accepts the English or compact source document as input.

## Command status

Status 0 indicates success, 1 indicates a failed check, incomplete proof or missing strict goal, and 2 indicates a usage, compilation, input, trace comparison or tool error. A successful `check` means the source is well formed. Use `prove` to verify claims. The `--python` and `--verilog` options on `prove` include implementation checks in the report and command status, independently of the safety result.
