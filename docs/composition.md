# Connecting components

A Plainstep file defines a block or connects other blocks. The parent names the instances, declares their timing, connects their ports and decides which signals its caller can see. Add requirements that only make sense when the blocks run together.

## Read a system from the top

The [APB subsystem](../examples/APB_system.english) imports a [master](../examples/APB_master.english) and a [peripheral](../examples/APB_slave.english). The master sends a command and the peripheral returns completion, error and read data.

```english
Include "APB_master.english" as the APB master.
Include "APB_slave.english" as the APB slave.

The system contains an APB master called controller.
The system contains an APB slave called peripheral.
Both components share the same clock and reset.

Connect the APB interface of the controller to the APB interface of the peripheral.
Expose the request interface of the controller.
Expose the wait control interface of the peripheral.
Expose the control register of the peripheral.
Expose the scratch register of the peripheral.

Whenever the response is an error, the control register must stay the same.
```

From the repository root, inspect the wiring before building anything.

```sh
spec=examples/APB_system.english
uv run plainstep tree "$spec" --wires
uv run plainstep check "$spec" --strict
mkdir -p build
uv run plainstep expand "$spec" > build/ApbSubsystem.english
uv run plainstep check build/ApbSubsystem.english --strict
```

| Driver | Receiver | Signals |
| --- | --- | --- |
| `controller` | `peripheral` | `psel`, `penable`, `pwrite`, `paddr`, `pwdata` |
| `peripheral` | `controller` | `pready`, `pslverr`, `prdata` |

The compact connection and the [expanded English](../examples/expanded/APB_system.english) produce the same hardware. Expansion spells out individual wires, public ports and local definitions. It can travel as a single file. The expansion contains the lowered rules, so keep the original source for reviewing high-level choices, comments and preferences.

## Import a definition once

`Include "ip/buffer.english" as the buffer.` binds the local name `buffer`. It creates no hardware. Each `The system contains a buffer called ...` sentence creates an independent instance. Two buffers can have the same internal register names, initial values and claims.

- A quoted path is relative to the file that declares it. A nested import can reach a shared directory with `..` while remaining within the root specification's directory tree. Absolute paths and symlinks escaping that tree are rejected.
- `Include "APB_master.english".` derives `APB master` from the filename. Supply an alias if the stem is unsuitable as English. Aliases are local to the importing file and may be declared after use.
- In a document without includes or inline definitions, `The system contains a buffer called upstream.` can resolve a unique sibling `buffer.english`. Case, spaces, underscores and hyphens are normalized for this lookup. An ambiguous match fails. Once a document declares imports, all its components must have explicit definitions.
- A build resolves each file once. Different parents can reuse it through different local names. Unused imports, duplicate local names, recursive imports and conflicting definitions of a generated module all fail. A child error includes the referring sentence and the failing line in the child.
- Each file has its own vocabulary. A parent sees public ports and named interfaces. A direct leaf register can be exposed explicitly for observation. To carry a register across another boundary, expose it from the inner system first.

The [four-stage buffer](../examples/four_buffers.english) uses the [two-stage buffer](../examples/two_buffers.english) twice. Each pair contains two instances of [one buffer](../examples/buffer.english). Run `uv run plainstep tree examples/four_buffers.english`.

```
FourStageBuffer
  first (TwoStageBuffer)
    upstream (OneWordBuffer)
    downstream (OneWordBuffer)
  second (TwoStageBuffer)
    upstream (OneWordBuffer)
    downstream (OneWordBuffer)
  include buffer.english
  include two_buffers.english
```

The design has four independent storage locations. The Verilog and SystemC files each contain one definition per module type.

## Connect and expose

A leaf groups existing ports with a declaration such as

```english
The APB interface carries PSEL, PENABLE, PWRITE, PADDR, PWDATA, PREADY, PSLVERR, and PRDATA.
```

The declaration reuses the direction and type of every pin. A bundle connection requires the same interface name, the same set of pin names, complementary directions and identical types. Declaration order does not affect the match. Plainstep has no built-in APB wire list. Protocol timing and meaning come from the checks you write.

For different names, wire individual pins in the direction of data flow. Quote a phrase containing words like `to` that could be mistaken for syntax.

```english
Connect "a word is available" of the upstream to "the sender is offering a word" of the downstream.
Connect the outgoing word of the upstream to the incoming word of the downstream.
Connect "the sender can proceed" of the downstream to "the receiver is ready" of the upstream.
```

Every input needs exactly one driver. An output can feed several inputs and can also be exposed. `Expose the incoming word of the upstream as the payload.` changes its external name. Exposing a whole interface also exports the bundle for the next parent. With `as` on a bundle, the alias prefixes the bundle and its pin names. Two public names that normalize to the same identifier are an error.

Stateful designs must declare a shared clock and reset. Use `Both components` for a pair or `All components` at any size. All outputs see the same pre-edge state. All registers update simultaneously. A register tap reads its old value. Feedback through a register is legal. A purely combinational cycle is an error, even if it spans several files. Separate clocks require an external boundary and a [CDC review](verification.md).

## Catch integration errors before code generation

| Command | What it checks |
| --- | --- |
| `plainstep check FILE --syntax-only` | Parse, resolve imports, elaborate interfaces, type-check, check drivers and reject combinational cycles. Policy synthesis still runs where required. |
| `plainstep check FILE` | Also prove safety and ask whether two different outputs or next states satisfy the claims. A gap includes a concrete example. Missing checks and inconclusive results return a failure status. |
| `plainstep check FILE --strict` | Also require a witness for every trigger and scenario within `--depth` steps. The default is 12. |
| `plainstep compile FILE --verified --challenge` | Gate the selected implementation on model safety, witnesses, uniqueness and the target's [implementation checks](verification.md). |

For example, remove `Expose the wait control interface of the peripheral.` from a copy of the APB system in the same directory. The checker reports `undriven inputs: peripheral.peripheral_is_ready`. Adding another driver for `PREADY` is also an error. A one-bit unsigned number and a Boolean are distinct types.

A child can assume something about its inputs when it runs alone. Suppose a receiver says `Assume that the lamp is off.` Once another component drives that lamp, the sentence becomes a requirement on the linked system. The compiler follows aliases when checking this dependency. A producer that lights the lamp can now produce a counterexample. An assumption about external inputs alone remains an environmental obligation. Combined assumptions involving both internal and external inputs are promoted as a whole. Write separate assumptions when the external constraint should stand independently.

The ambiguity check varies internal child outputs as well as visible outputs and next states. A result of `UNIQUE` applies to the formal claims and their assumptions. It cannot establish that these are the right requirements. Review representative traces, independent expectations and the English expansion.

An imported controller may use `Maximize`, `Minimize` or `Prefer`. The normal challenge honors its certified decisions. `plainstep challenge FILE --requirements-only` asks what remains open without those priorities. An unresolved tie in any imported definition is reported even if it arises only in isolation. See [composed step semantics](semantics.md#composed-steps).

## Compile, verify and simulate

```sh
spec=examples/APB_system.english
uv run --extra rtl plainstep compile "$spec" --verified --challenge --target verilog -o build/apb
uv run plainstep compile "$spec" --verified --challenge --target systemc -o build/apb-sc
uv run plainstep dv "$spec" --trace examples/APB_system.jsonl --strict --run icarus --waves
uv run python -m examples.apb.check_link
```

- [Verilog](../examples/verilog/ApbSubsystem.v) instantiates the children with named port bindings. Yosys flattens the implementation for comparison with the closed IR. The wrapper shares one synchronous active-high reset.
- [SystemC](../examples/systemc/ApbSubsystem.hpp) instantiates child modules and connects them with typed channels. The source checker reads the child operations, checks the actual bindings and process sensitivities, and resolves the signal dependencies before comparing settled behavior with the IR.
- Python and C expose one step over the combined state. The JSON IR includes the closed equations, port bindings and unique module definitions. A verified build records the SHA-256 digest of each transitive source dependency and checks for changes before publishing.
- The [APB walkthrough](../examples/apb/README.md) describes the separate register model, symbolic wiring comparison and the 29-cycle directed trace. Use `--run all` with Icarus, Verilator and SystemC installed.

Each emitted hardware file contains its complete hierarchy. Compile the top file once. Supplying the same leaf definitions separately to a tool can cause duplicate module definitions. Imported definitions are Plainstep `.english` files. External RTL or C++ implementations can be checked through the [integration interfaces](integration.md).

From Python, `load("examples/APB_system.english")` resolves dependencies automatically. For in-memory text, pass `base_dir` explicitly to `compile_document` or `compile_text`. A self-contained expansion needs no directory.
