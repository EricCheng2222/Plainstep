# Route one APB controller to four peripherals

An address selects one device for each mapped request. To send the same event to every listener, see the [broadcast example](../fanout/).

Start with the [minimal input](src/APB_minimal.english). It references the [controller](src/APB_master.english), [register bank](src/APB_slave.english) and [connection pattern](src/patterns/APB_interconnect.english) from the project. The [closed expansion](output/APB_minimal.expanded.english) requires no other files.

```
    request    +------------+       +---------------+ <--> north
  -----------> |            | ----> | decoder       | <--> east
  <----------- | controller | <---- | reply selector| <--> south
    response   +------------+       +---------------+ <--> west
```

Each range includes both endpoints. The decoder subtracts the base address so every peripheral sees its own window starting at zero.

| Target | Global bytes | [Four equal banks](src/APB_four.english) | [Four different devices](src/APB_mixed.english) |
| --- | --- | --- | --- |
| north | 0–4095 | Register bank | Register bank |
| east | 4096–8191 | Register bank | [Read-only ID](src/components/APB_id.english) at local 0 returns `0x12345678` |
| south | 8192–12287 | Register bank | [Mailbox](src/components/APB_mailbox.english) at local 0 stores one word |
| west | 12288–16383 | Register bank | [Status port](src/components/APB_status.english) at local 0 reads the external status word |
| No target | 16384–4294967295 | Error | Error |

For example, the address 4100 reaches east at offset 4. The register bank accepts that offset. The ID device rejects it. Both designs reject address 16384 before it reaches a device.

A bank accepts offsets 0 and 4. Every other offset returns an error. During setup the decoder asserts the addressed select. During access, only that peripheral's ready, error and read data affect the response. An unmapped access completes with an error even if every peripheral stalls. Reads return zero unless they succeed. An error leaves stored words unchanged.

The pattern uses the project's eight-signal APB interface in a single synchronous clock and reset domain. The example uses 32-bit byte addresses and data. Components with other data or address widths must agree on types. Extra inputs, such as the status word, need explicit connections or exposures. This example does not establish compliance with every optional APB feature, analog timing or clock crossings.

## Inspect and reproduce

Run from the repository root. The first commands need Plainstep and Z3 only.

```sh
spec=examples/apb/src/APB_mixed.english
uv run plainstep tree "$spec" --wires
uv run plainstep check "$spec" --strict
mkdir -p build/one-to-four
uv run plainstep expand "$spec" > build/one-to-four/mixed.english
uv run plainstep check build/one-to-four/mixed.english --strict
uv run python -m examples.apb.src.check_equivalence --out build/one-to-four/proofs
```

[Four-bank expansion](output/APB_four.expanded.english) · [Verilog](output/FourBankApbSystem.v) · [SystemC](output/FourBankApbSystem.hpp)
[Mixed expansion](output/APB_mixed.expanded.english) · [Verilog](output/MixedApbSystem.v) · [SystemC](output/MixedApbSystem.hpp)

## What is verified

1. **The authored ranges.** Unknown names, missing or overlapping windows, out-of-width bounds, duplicate assignments and absent policy sentences are rejected before simulation.
2. **The composed system.** Induction proves 99 checks in the minimal design, 116 in the four-bank design and 93 in the mixed design. The larger specifications add register observations and error requirements.
3. **The connection in isolation.** Each four-way system also proves 42 of its requirements with arbitrary typed controller and peripheral outputs. This includes one-hot-or-zero selection, byte offsets, wait states, read data and errors. A target's implementation cannot hide a wiring fault in this check.
4. **An independent implementation.** The [comparison](src/check_equivalence.py) checks the [hand-written router](src/components/APB_router.english) and manually wired [four-bank](src/APB_four_wired.english) and [mixed](src/APB_mixed_wired.english) designs. The router comparison covers its 14 outputs with arbitrary inputs. The system comparison covers reset and all 40 bus pins plus public outputs and next states, for every typed state and input. There are 64 signal comparisons for four banks and 54 for the mixed system. Each exported query asks whether a mismatch exists. The expected result is `unsat`.
5. **The emitted code.** A [verified build](../../docs/verification.md) separately checks the requested source against the IR. It records hashes of imported sources and patterns and exports `.connections.smt2` for the independent checks.

```sh
uv run --extra rtl plainstep compile examples/apb/src/APB_four.english \
  --verified --challenge --target verilog -o build/one-to-four/rtl
z3 build/one-to-four/rtl/FourBankApbSystem.connections.smt2
```

## Run the simulations

The [scoreboard](src/vectors.py) independently generates expected responses. Both [four-bank](src/APB_four.jsonl) and [mixed](src/APB_mixed.jsonl) traces exercise 32 transfers over 90 cycles, including back-to-back requests, stalls, window boundaries, illegal offsets and unmapped addresses. The trace writes each bank before reading any back to catch accidental aliasing.

```sh
uv run python -m examples.apb.src.vectors
for name in APB_four APB_mixed; do
  uv run plainstep dv "examples/apb/src/$name.english" --trace "examples/apb/src/$name.jsonl" \
    --strict --run all -o "build/one-to-four/$name"
done
```

The traces exercise 76 of 76 reference goals for four banks and 46 of 46 for mixed devices. See [simulator setup](../../docs/dv.md) for Icarus, Verilator and SystemC. The traces are finite observations. The symbolic checks above quantify over all typed inputs in their stated domains.
