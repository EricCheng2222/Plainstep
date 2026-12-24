# APB master and slave

To connect one master to several devices, see [address routing](interconnect.md) and [broadcast](../fanout/). The [minimal source](src/APB_minimal.english) uses a project-defined English connection pattern.

Read [APB_master.english](src/APB_master.english) and [APB_slave.english](src/APB_slave.english) side by side. They use the ordinary Plainstep grammar. The master manages one outstanding request. The slave implements a pair of 32-bit registers and can insert wait cycles. [Inspect the first write and read in the timing chart](https://ericcheng2222.github.io/Plainstep/slides/apb-review.html#timing).

```text
                       PSEL, PENABLE, PWRITE
                       PADDR, PWDATA
Requester --> Master --------------------------> Slave <-- peripheral ready
          <--        <--------------------------       --> control, scratch
                       PREADY, PSLVERR, PRDATA
```

## Compile the connection from English

[APB_system.english](src/APB_system.english) names both components, shares a clock and reset, connects the two APB interfaces and exposes requests, responses, peripheral readiness and register values. Read [every wire](output/APB_system.expanded.english) or jump to the generated [Verilog](output/ApbSubsystem.v) and [SystemC](output/ApbSubsystem.hpp).

```sh
spec=examples/apb/src/APB_system.english
uv run plainstep tree "$spec" --wires
uv run plainstep check "$spec" --strict
uv run --extra rtl plainstep compile "$spec" --target verilog --verified --challenge -o build/subsystem
uv run plainstep dv "$spec" --trace examples/apb/src/APB_system.jsonl --strict --run icarus --waves
```

The linked model checks 30 child requirements, two register taps and three system requirements. The directed trace reaches all 32 triggers and scenarios. A completed write at step 4 first appears on the control register tap at step 5. The state updates on the intervening edge.

## Run the independent pair benches

From the repository root, install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Icarus Verilog, then run

```sh
uv run python -m examples.apb.src.run --waves
```

The [runner](src/run.py) regenerates both DUTs and the passive monitors, checks the connection at the IR level, drives a connected simulation and leaves the results in `build/apb/`. The first line reports 18 symbolic checks plus reset and 20 comparisons with the compiled subsystem. The final simulation summary should read

```text
icarus  APB PASS 29 cycles, 10 transfers, 7 waits, 2 errors
```

Use `--run systemc`, `--run verilator` or `--run all` with the [corresponding tools installed](../../docs/dv.md#simulator-setup). Each engine writes `apb_pair.ENGINE.log` and, with `--waves`, `apb_pair.ENGINE.vcd`. Use `-o DIR` for a separate build directory. The `ApbMaster.dv.json` and `ApbSlave.dv.json` manifests describe standalone vector generation. The connected run has its own log.

### Stress the connected pair

```sh
uv run python -m examples.apb.src.run --run all --extra-transfers 1000 --seed 42 \
  -o build/apb-stress
```

This preserves the first 29 cycles, then varies the command, address, write data, wait cycles (0–7) and idle gaps (0–3). The requester holds its command until acceptance. The transaction model predicts the outcome before either DUT runs. The seed-42 run completed 1,010 transfers in 6,534 cycles with 3,502 waits and 327 expected errors in all three simulators.

Keep `apb.plan.json` for a readable list of transactions, `apb.vec` for exact connected replay and the three JSONL files for debugging the master, slave and composed system. The first line of `apb.vec` contains decimal counts for cycles, transfers, waits and errors. The remaining lines hold hexadecimal pin values. Both benches check the counts and the pin values, so truncating the trace fails the run. Add `--waves` to inspect this longer run in a waveform viewer.

| Block | Source | Verilog | SystemC | Pin-level stimulus and expected values |
| --- | --- | --- | --- | --- |
| Master | [English](src/APB_master.english) | [ApbMaster.v](output/ApbMaster.v) | [ApbMaster.hpp](output/ApbMaster.hpp) | [JSONL](src/APB_master.jsonl) |
| Slave | [English](src/APB_slave.english) | [ApbSlave.v](output/ApbSlave.v) | [ApbSlave.hpp](output/ApbSlave.hpp) | [JSONL](src/APB_slave.jsonl) |

## The example's contract

This example uses a single clock and one peripheral with [AMBA APB3 setup, access, wait and error signaling](https://documentation-service.arm.com/static/64257d8379edab6d64fb6f68). It omits later protocol extensions such as byte strobes and protection attributes. It models full 32-bit transfers with 32-bit byte addresses. The register map and the policy on invalid writes are specific to this example.

| Byte address | Read | Write |
| --- | --- | --- |
| `0x00000000` | Control register | Replace all 32 bits of control |
| `0x00000004` | Scratch register | Replace all 32 bits of scratch |
| Other, including misaligned addresses | Return zero and assert `PSLVERR` | Assert `PSLVERR` and preserve both registers |

Use `PCLK` as `clk`. The Plainstep wrappers expect a synchronous active-high `rst`. An integration with active-low `PRESETn` must adapt polarity and ensure reset is asserted across a rising edge. Both registers reset to zero and the master resets to idle. The example does not model asynchronous reset release.

1. Hold `request_is_valid`, direction, address and data until `master_is_ready` is high at the same rising edge. The master captures the command on that edge.
2. Setup lasts one cycle with `PSEL` high and `PENABLE` low. During access both are high. The slave raises `PREADY` when `peripheral_is_ready` is true during access.
3. During a wait, the master preserves direction, address and write data. Only a completed, mapped write changes a register. The design has no timeout. Progress depends on the peripheral eventually becoming ready.
4. On completion the master produces a one-cycle response. The requester consumes it immediately. The read result is zero except on a successful read. A simultaneous new request goes straight to its own setup cycle, with no intervening idle cycle.

## What to look for in the waveform

The [transaction model](src/transactions.py) produces expected values using a two-entry Python dictionary. It imports neither Plainstep nor generated code. The [SystemVerilog](src/pair_tb.sv) and [SystemC](src/pair_tb.cpp) benches drive only the request and peripheral availability. The two DUTs drive the bus. The benches compare every bus and response field before the rising edge and the two stored registers after the edge.

| Steps after reset | Event | Expected observation |
| --- | --- | --- |
| 0–4 | Write control with two waits | No update during setup or the two waits. Step 4 stores `0x12345678`. |
| 5–6 | Back-to-back read | The response returns `0x12345678`. |
| 7–13 | Write scratch and read after three waits | Scratch holds `0xDEADBEEF`. |
| 14–18 | Write to 8, then read from 2 | Two error responses. Neither register changes. |
| 19–22 | Read both mapped addresses | Both earlier values survive. |
| 23–28 | Write all ones, read and return to idle | Control reads as `0xFFFFFFFF`. Scratch is unchanged. |

## Check proof and simulation separately

```sh
uv run python -m examples.apb.src.check_link
uv run plainstep prove examples/apb/src/APB_master.english --strict --challenge
uv run plainstep prove examples/apb/src/APB_slave.english --strict --challenge
uv run --extra rtl plainstep compile examples/apb/src/APB_master.english \
  --target verilog --verified --challenge -o build/checked
uv run plainstep compile examples/apb/src/APB_slave.english \
  --target systemc --verified --challenge -o build/checked
```

The two individual proofs check 21 master requirements and 9 slave requirements. [The link checker](src/check_link.py) composes their IR equations without assuming those claims. It checks the initial state, rejects a feedback dependency on a return pin, and asks Z3 for a disagreement with a separately written transition relation for any legal phase, saved payload, register contents, new command and peripheral readiness. This covers response timing, payload stability, register updates, error handling and immediate replacement on completion. Replay `z3 build/apb/apb_link.smt2` after running the connected example. The expected answer is `unsat`.

The checker also compares the independently wired pair with the compiled subsystem across eight internal pins, six public outputs and six next-state values. Source and RTL validation use the per-target verified builds. Simulation exercises actual compiled connections for the listed transactions. None of these checks certifies full AMBA compliance, physical timing or eventual completion under unlimited stalls.

To run a single DUT against the independently predicted pins, use

```sh
uv run plainstep dv examples/apb/src/APB_slave.english --trace examples/apb/src/APB_slave.jsonl \
  --strict --run icarus --waves
```

See [simulation-based verification](../../docs/dv.md) for adding random cycles, replaying solver witnesses or substituting an existing RTL wrapper.
