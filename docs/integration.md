# Connecting implementations

## Shared vocabulary

Compile a document with `plainstep compile examples/buffer/src/buffer.english -o build`. The default emits all targets. Select one with `--target c`, `--target python`, `--target systemc`, `--target verilog` or `--target json`. The compiler uses the same typed model for all targets. A leading article is removed from English names. Words are joined into PascalCase for the system and lowercase with underscores for signals. The model's `phrases` dictionary maps symbols back to their original terms. Collisions are errors.

| English | Symbol | Verilog step port |
| --- | --- | --- |
| the incoming word | `incoming_word` | `i_incoming_word` |
| the buffer is full | `buffer_is_full` | `s_buffer_is_full` |
| the stored word after the step | `stored_word` in next state | `n_stored_word` |
| a word is available | `word_is_available` | `o_word_is_available` |

Run `plainstep explain FILE` to see the mapping for your document.

## Hierarchical compilation

[Define the connections in English](composition.md) and run `plainstep tree examples/apb/src/APB_system.english --wires`. A [Verilog file](../examples/apb/output/ApbSubsystem.v) or [SystemC header](../examples/apb/output/ApbSubsystem.hpp) contains the entire dependency hierarchy in child-first order. Instantiate its top module `ps_ApbSubsystem`. The file already contains both child definitions.

The Python and C step interfaces use one closed model. Its state names include the instance path, such as `controller_phase`. The public ports follow the `Expose` sentences. A public register tap reports the pre-edge value. After the step, inspect `peripheral_control_register` in the returned state for the new value. JSON records direct instance bindings and one entry per distinct component alongside the typed equations.

## Synthesized controllers

The same backends handle explicit and synthesized rules. A choice is an output. A controlled value is state. A waiting counter used by the selected policy is also state and must survive between calls. The temporary decision variables used during synthesis are absent from the exported interface.

```python
from pathlib import Path
from plainstep import compile_document
from plainstep.runtime import Machine

source = Path("examples/arbiter/src/arbiter.english").read_text()
document = compile_document(source, include_certificate=True)
print(document.synthesis)       # Search and proof summary
print(document.expanded)        # Standalone deterministic English
print(document.ties)            # Reachable cases with equally preferred choices
machine = Machine(document.model)
both = {"reader_is_waiting": True, "writer_is_waiting": True}
assert [machine.step(both).outputs["grant"] for _ in range(4)] == [
    "reading", "writing", "reading", "writing"
]
```

The optional `document.certificate` contains replayable SMT-LIB text for a synthesized policy when requested. `compile_text` and `load` return the closed model directly. They perform the same synthesis checks. The model keeps claims tied to the original source locations. Recompiling a saved expansion assigns locations in that new file.

## JSON Lines for any programming or description language

A producer can write one JSON object per line. Each trace begins at reset. The minimum record contains the exact current input map.

```json
{"inputs":{"sender_is_offering_a_word":true,"receiver_is_ready":false,"incoming_word":42}}
```

A device or program can also supply observed outputs, state before the step and state after it. The following row describes the same transition.

```json
{"inputs":{"sender_is_offering_a_word":true,"receiver_is_ready":false,"incoming_word":42},"outputs":{"sender_can_proceed":true,"word_is_available":false,"outgoing_word":0},"next":{"buffer_is_full":true,"stored_word":42}}
```

Run `plainstep run examples/buffer/src/buffer.english examples/buffer/src/buffer.jsonl` or pipe the records into `plainstep run examples/buffer/src/buffer.english -`. Each optional map that you include must be complete. The simulator returns JSON Lines including the zero-based `step`, `state`, `inputs`, `outputs`, `next`, `hits`, `failures` and `pending`. The latter three record satisfied goals, failed claims and earliest outstanding deadlines. If supplied on replay, those fields must also agree. Unexpected keys, duplicate JSON keys, wrong types, invalid enum names and assumption violations are errors.

Use JSON booleans for facts, nonnegative integers for unsigned words and symbolic strings for choices. Preserve integer precision for wide values. A passing trace only covers the sampled execution. This interface does not require the implementation to expose its internal state if you only compare outputs.

## Python

`build/OneWordBuffer.py` is a standalone module with no project imports. Call `initial()` to obtain a fresh state dictionary and `step(state, inputs)` to obtain `(outputs, next_state)`. It validates the input and state shapes and checks assumptions. Use `plainstep run` or `Machine` to check claims over a trace.

```python
from plainstep import load
from plainstep.runtime import Machine

spec = load("examples/buffer/src/buffer.english")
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

A [handwritten adapter](../examples/buffer/src/implementations/buffer.py) demonstrates the same calling convention. A wrapper may marshal dictionaries to another runtime or existing software. `compare-python` executes the adapter in the compiler process. Only use trusted code.

```sh
plainstep compare-python examples/buffer/src/buffer.english examples/buffer/src/implementations/buffer.py
```

The checker calls `initial` and compares the returned values of `step` over all typed state/input pairs satisfying the assumptions, including unreachable states. This is exhaustive finite testing under the contract that the function is pure, deterministic, total, and has no hidden state. It cannot establish these conditions or verify arbitrary Python semantics. There is a default limit of one million raw state/input pairs before filtering. Increase `--limit` explicitly if affordable. Larger domains return `UNKNOWN` without sampling.

## C11

```sh
plainstep compile examples/buffer/src/buffer.english --target c -o build
cc -std=c11 -O2 -Wall -Wextra build/OneWordBuffer.c build/OneWordBuffer_main.c -o build/buffer
printf '1 0 42\n1 0 91\n1 1 91\n0 1 0\n' | build/buffer > build/c-trace.jsonl
plainstep run examples/buffer/src/buffer.english build/c-trace.jsonl
plainstep compare-c examples/buffer/src/buffer.english build/OneWordBuffer.c
```

The generated header and implementation can be used in another program with no Python dependency. The separate `_main.c` file is an optional command-line runner. It reads one line per step, with whitespace-separated unsigned decimal values in declaration order. Use 0 or 1 for a fact and the zero-based declaration index for a choice. For this buffer the order is offer, accept, incoming word. For zero inputs send a blank line per step. The runner emits JSON Lines containing inputs, old-state outputs and next state. A malformed row or a violated assumption stops the runner with status 2. Replay the JSON Lines in Plainstep to check the requirements, including temporal conditions.

For embedding, include the generated header, link only the implementation and supply both destination pointers.

```c
#include "OneWordBuffer.h"

int main(void) {
    ps_OneWordBuffer_State state = ps_OneWordBuffer_initial();
    ps_OneWordBuffer_Inputs inputs = {
        .i_sender_is_offering_a_word = true,
        .i_receiver_is_ready = false,
        .i_incoming_word = 42
    };
    ps_OneWordBuffer_Outputs outputs;
    if (!ps_OneWordBuffer_step(state, inputs, &outputs, &state)) return 2;
    return outputs.o_word_is_available || state.s_stored_word != 42;
}
```

State and inputs are passed by value. The next-state destination can be the same state variable. A false return signals a null destination, invalid numeric or choice value, or assumption violation. Neither destination changes on rejection. The library uses fixed-size values and no dynamic allocation.

Facts use `bool`. Choice constants use the prefix `ps_<Name>_choice_`. Choices and unsigned words up to 64 bits use `uint64_t`. Wider values use a `ps_<Name>_Word` with eight 32-bit unsigned limbs, least significant first. Set unused high bits to zero. Arithmetic wraps after each operation at its declared width. The target needs a C11 implementation with exact 32-bit and 64-bit unsigned integer types.

The [handwritten C buffer](../examples/buffer/src/implementations/buffer.c) demonstrates the same interface. `compare-c` compiles a trusted, self-contained C source file against a fresh header in a temporary directory and runs a separate enumeration program. Use `--cc clang` or another C compiler executable if needed. Leave standard output to the checker. The adapter must accept legal pairs and reject pairs excluded by assumptions. The same one-million-pair default and `--limit` option apply as for Python. This is exhaustive testing of the compiled binary under an explicit, deterministic state contract. It cannot rule out undefined behavior, hidden state, or differences between compilers. Only execute trusted C code.

## SystemC

```sh
plainstep compile examples/apb/src/APB_slave.english --target systemc --verified -o build
plainstep prove-systemc examples/apb/src/APB_slave.english build/ApbSlave.hpp
plainstep dv examples/apb/src/APB_slave.english --trace examples/apb/src/APB_slave.jsonl \
  --systemc build/ApbSlave.hpp --run systemc --waves
```

Include [`ApbSlave.hpp`](../examples/apb/output/ApbSlave.hpp) in a C++17 simulation and instantiate `ps_ApbSlave slave("slave")`. Bind each port to a signal, including the exposed state outputs. See the [complete wired example](../examples/apb/src/pair_tb.cpp). A stateless module has no clock or reset.

| Port | Type and meaning |
| --- | --- |
| `clk`, `rst` | `sc_in<bool>` for the clock and active-high synchronous reset |
| `i_…` | `sc_in<T>` for the current inputs |
| `o_…` | `sc_out<T>` for combinational outputs using the old state |
| `s_…` | `sc_out<T>` for the registered state, visible after the edge settles |

Facts use `bool`. Unsigned words and choices use `sc_dt::sc_biguint<W>` with the declared width or the minimum choice width. Choices start at zero in declaration order. Drive legal, two-valued encodings. Every intermediate calculation wraps to its declared width.

Assert reset across a rising edge before normal execution. Drive data and reset away from the rising edge. Let the combinational methods and signal updates settle before sampling outputs and raising the clock. Let state settle again before checking the update. The generated bench advances one nanosecond at each phase to allow all delta cycles to run. That interval is a testbench convention.

See [source proof scope](semantics.md#systemc) and [simulator setup](dv.md). The implementation models cycle-level behavior. It supplies neither a TLM socket nor an HLS guarantee.

## Verilog-2005

`build/OneWordBuffer.v` contains two modules. Both use unsigned packed words with bit 0 least significant. Booleans use one bit. Enum values are their zero-based declaration indices, using the minimum width. Drive only valid encodings on normal cycles.

| Module | Inputs | Outputs |
| --- | --- | --- |
| `ps_OneWordBuffer_step` | `i_` inputs and `s_` current state | `o_` results and `n_` next state |
| `ps_OneWordBuffer` | `clk`, `rst` and `i_` inputs | `o_` results and `s_` registered state |

The wrapper uses synchronous active-high reset on the rising edge. Assert `rst` for a rising edge before the first normal step. Observe the combinational outputs before committing the next state. Deassert reset for normal operation. A stateless wrapper has no clock or reset. The compiler generates implementation logic without verification monitors. Assumptions remain the environment's responsibility.

```sh
plainstep compare-verilog examples/buffer/src/buffer.english examples/buffer/src/implementations/buffer.v
plainstep compare-verilog examples/buffer/src/buffer.english build/OneWordBuffer.v --clocked
```

The [handwritten step module](../examples/buffer/src/implementations/buffer.v) illustrates the first interface. To connect existing RTL, provide a self-contained Verilog file with a top-level adapter matching one of these interfaces. The comparison lowers the design with Yosys, checks the port types and supported netlist cells, binds SMT functions to the spec inputs and state, and asks Z3 whether any output or next-state bit can differ.

The default check proves combinational equality for every legal state and input. With `--clocked`, every register bit must be exposed once through the `s_` ports and use the rising edge of `clk`. The checker additionally requires that a reset edge establishes the specified initial state from arbitrary register and input bits, even unused encodings. Normal edges are checked under the declared types and assumptions. No pre-reset output guarantee is made. The check is about the synthesized two-valued transition relation. A concrete difference may start in an unreachable state.

The supported subset excludes latches, hidden registers, memories, asynchronous resets, black boxes, unknown bits in checked connections and unsupported cell kinds. Delay behavior, non-synthesizable testbench code and four-state simulation are outside the proof. The compiler uses native `yosys` if available and otherwise `yowasp-yosys`.

Add `--xz` to run a separate unknown-mask proof. Use `compile --verified --target verilog` for both modules and direct induction on the RTL. For an integrated design with multiple clocks, run [`check-cdc` with explicit port domains](verification.md#hardware-boundaries).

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

Status 0 indicates success, 1 indicates a failed check, incomplete proof or missing strict goal, and 2 indicates a usage, compilation, input, trace comparison or tool error. A successful `check` means the source is well formed. Use `prove` to verify claims. The `--python`, `--c`, `--formal-python`, `--formal-c`, `--formal-systemc` and `--verilog` options on `prove` include implementation checks in the report and command status, independently of the safety result.
