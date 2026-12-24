# Connecting one component to four

There are two different intentions. A pulse can go to all four listeners at once. A bus request can select one peripheral by address. Both designs use ordinary typed connections in their expansions.

## Deliver one event to all listeners

In the [pulse hub](broadcast/fanout.english), two instances of an [indicator](broadcast/indicator.english), a [counter](broadcast/counter.english) and an [alarm](broadcast/alarm.english) receive the same pulse from one [source](broadcast/source.english).

```english
The system contains two indicators called front and rear.
Treat front, rear, meter, and bell as listeners.
For each listener, connect the event interface of the source to the event interface of that listener.
```

The group names existing instances in declaration order. Each listener has independent state. The [24 steps](broadcast/fanout.jsonl) include idle calls, consecutive pulses and a counter wrap. Inspect the [Verilog](../verilog/PulseHub.v) or [SystemC](../systemc/PulseHub.hpp).

## Route by address

Start with the [minimal input](../APB_minimal.english). It references the [controller](../APB_master.english), [register bank](../APB_slave.english) and [connection pattern](../patterns/APB_interconnect.english) from the project. The [closed expansion](../expanded/APB_minimal.english) requires no other files.

```
    request    +------------+       +---------------+ <--> north
  -----------> |            | ----> | decoder       | <--> east
  <----------- | controller | <---- | reply selector| <--> south
    response   +------------+       +---------------+ <--> west
```

Each range includes both endpoints. The decoder subtracts the base address so every peripheral sees its own window starting at zero.

| Target | Global bytes | [Four equal banks](../APB_four.english) | [Four different devices](../APB_mixed.english) |
| --- | --- | --- | --- |
| north | 0–4095 | Register bank | Register bank |
| east | 4096–8191 | Register bank | [Read-only ID](APB_id.english) at local 0 returns `0x12345678` |
| south | 8192–12287 | Register bank | [Mailbox](APB_mailbox.english) at local 0 stores one word |
| west | 12288–16383 | Register bank | [Status port](APB_status.english) at local 0 reads the external status word |
| No target | 16384–4294967295 | Error | Error |

For example, the address 4100 reaches east at offset 4. The register bank accepts that offset. The ID device rejects it. Both designs reject address 16384 before it reaches a device.

A bank accepts offsets 0 and 4. Every other offset returns an error. During setup the decoder asserts the addressed select. During access, only that peripheral's ready, error and read data affect the response. An unmapped access completes with an error even if every peripheral stalls. Reads return zero unless they succeed. An error leaves stored words unchanged.

The pattern uses the project's eight-signal APB interface in a single synchronous clock and reset domain. The example uses 32-bit byte addresses and data. Components with other data or address widths must agree on types. Extra inputs, such as the status word, need explicit connections or exposures. This example does not establish compliance with every optional APB feature, analog timing or clock crossings.

## Inspect and reproduce

Run from the repository root. The first commands need Plainstep and Z3 only.

```sh
spec=examples/APB_mixed.english
uv run plainstep tree "$spec" --wires
uv run plainstep check "$spec" --strict
mkdir -p build/one-to-four
uv run plainstep expand "$spec" > build/one-to-four/mixed.english
uv run plainstep check build/one-to-four/mixed.english --strict
uv run python -m examples.one_to_four.check_equivalence --out build/one-to-four/proofs
```

[Four-bank expansion](../expanded/APB_four.english) · [Verilog](../verilog/FourBankApbSystem.v) · [SystemC](../systemc/FourBankApbSystem.hpp)
[Mixed expansion](../expanded/APB_mixed.english) · [Verilog](../verilog/MixedApbSystem.v) · [SystemC](../systemc/MixedApbSystem.hpp)

## What is verified

1. **The authored ranges.** Unknown names, missing or overlapping windows, out-of-width bounds, duplicate assignments and absent policy sentences are rejected before simulation.
2. **The composed system.** Induction proves 99 checks in the minimal design, 116 in the four-bank design and 93 in the mixed design. The larger specifications add register observations and error requirements.
3. **The connection in isolation.** Each four-way system also proves 42 of its requirements with arbitrary typed controller and peripheral outputs. This includes one-hot-or-zero selection, byte offsets, wait states, read data and errors. A target's implementation cannot hide a wiring fault in this check.
4. **An independent implementation.** The [comparison](check_equivalence.py) checks the [hand-written router](APB_router.english) and manually wired [four-bank](../APB_four_wired.english) and [mixed](../APB_mixed_wired.english) designs. The router comparison covers its 14 outputs with arbitrary inputs. The system comparison covers reset and all 40 bus pins plus public outputs and next states, for every typed state and input. There are 64 signal comparisons for four banks and 54 for the mixed system. Each exported query asks whether a mismatch exists. The expected result is `unsat`.
5. **The emitted code.** A [verified build](../../docs/verification.md) separately checks the requested source against the IR. It records hashes of imported sources and patterns and exports `.connections.smt2` for the independent checks.

```sh
uv run --extra rtl plainstep compile examples/APB_four.english \
  --verified --challenge --target verilog -o build/one-to-four/rtl
z3 build/one-to-four/rtl/FourBankApbSystem.connections.smt2
```

## Run the simulations

The [scoreboard](vectors.py) independently generates expected responses. Both [four-bank](../APB_four.jsonl) and [mixed](../APB_mixed.jsonl) traces exercise 32 transfers over 90 cycles, including back-to-back requests, stalls, window boundaries, illegal offsets and unmapped addresses. The trace writes each bank before reading any back to catch accidental aliasing.

```sh
uv run python -m examples.one_to_four.vectors
for name in APB_four APB_mixed; do
  uv run plainstep dv "examples/$name.english" --trace "examples/$name.jsonl" \
    --strict --run all -o "build/one-to-four/$name"
done
uv run plainstep dv examples/one_to_four/broadcast/fanout.english \
  --trace examples/one_to_four/broadcast/fanout.jsonl \
  --strict --run all -o build/one-to-four/fanout
```

The traces exercise 76 of 76 reference goals for four banks, 46 of 46 for mixed devices and 13 of 13 for broadcast. See [simulator setup](../../docs/dv.md) for Icarus, Verilator and SystemC. The traces are finite observations. The symbolic checks above quantify over all typed inputs in their stated domains.
