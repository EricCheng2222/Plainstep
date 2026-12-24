# Simulation-based design verification

Use `plainstep dv` to generate executable tests for a block or an entire [hierarchy](composition.md). The formal checks and the simulations answer different questions.

| Question | Evidence |
| --- | --- |
| Can a legal input sequence violate a written claim? | `prove` checks the IR by induction. A failing trace can become a regression test. |
| Does this implementation match the IR? | `compile --verified` checks the selected target under its [source or RTL assumptions](verification.md). |
| Does the compiled design give the expected answers on these cycles? | `dv --run` drives a simulator and compares each output and state field with a reference trace. |
| Do blocks agree across their interface? | [The APB pair](../examples/apb/src/run.py) connects two DUTs. A separate register model checks the bus and end-to-end results. |

## First run

From the repository root with [uv](https://docs.astral.sh/uv/getting-started/installation/) and Icarus Verilog installed, try

```sh
spec=examples/apb/src/APB_master.english
uv run plainstep dv "$spec" --trace examples/apb/src/APB_master.jsonl \
  --goals --cycles 1000 --seed 42 --strict --run icarus --waves
```

Open `build/dv/ApbMaster/ApbMaster.dv.json`. Each case starts from reset. The supplied trace covers 10 transfers. Solver witnesses exercise named goals. The last case drives 1,000 seeded cycles, including boundary values. Only the supplied trace models this particular peripheral. The other cases can drive any inputs permitted by the master specification.

To exercise the actual master and slave instances in the generated hierarchy, use

```sh
uv run plainstep dv examples/apb/src/APB_system.english --trace examples/apb/src/APB_system.jsonl \
  --strict --run icarus --waves
```

The system trace contains the external request and peripheral readiness. The connected blocks determine all eight APB wires. The [transaction model](../examples/apb/src/transactions.py) supplies the expected response and pre-edge register values. The [separate pair benches](../examples/apb/README.md) also compare each internal bus pin. Keep the JSON report with its component source hashes.

Omit `--run icarus --waves` to generate both benches, the monitor, the designs and the vectors with just Python and Z3. The report will say `generated`. Use a fresh `-o DIR` per regression or read the file list in the manifest. Unrelated files from earlier runs are left in place.

### Simulator setup

| Option | Requirements |
| --- | --- |
| `--run` or `--run icarus` | Icarus Verilog with `iverilog` and `vvp` on `PATH`. Use this for four-state simulation. |
| `--run verilator` | Verilator with `--binary` and `--timing` support, a C++ compiler and Make. Treat this run as two-valued. |
| `--run systemc` | A C++17 compiler and a matching SystemC installation. Set `CXX` to the compiler executable if needed. |
| `--run both` | Icarus and SystemC, using the same vector file. |
| `--run all` | Icarus, Verilator and SystemC. |

For SystemC, install a library built for your compiler and C++17. See [Accellera's releases](https://www.accellera.org/downloads/standards/systemc) and [installation guide](https://github.com/accellera-official/systemc/blob/main/INSTALL.md). One way to build from an unpacked SystemC source directory is

```sh
export SYSTEMC_HOME="$HOME/.local/systemc"
cmake -S . -B build -DCMAKE_CXX_STANDARD=17 \
  -DCMAKE_INSTALL_PREFIX="$SYSTEMC_HOME" -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel 4
cmake --install build
```

Plainstep checks `--systemc-home PREFIX` first, then `SYSTEMC_HOME`. The prefix must contain `include/systemc` and a library under `lib`, `lib64` or `lib-*`. With neither prefix set, it asks `pkg-config` for `systemc`. Generating or formally validating a header requires no SystemC installation.

## Inputs and coverage

- Repeat `--trace PATH` for independent [JSON Lines](integration.md#json-lines-for-any-programming-or-description-language) cases. Plainstep recomputes each transition and rejects supplied observations that disagree, including state and outputs. Use a trace from a proof, another model or an earlier simulation.
- `--cycles N` adds one constrained random case. The default is 100 cycles without a trace and zero with a trace. Values start with corners and then mix uniform words, individual bits and boundaries. The generator rejects illegal samples and can ask Z3 for a legal assignment under tight assumptions. `--seed` defaults to 1. Retain the JSONL or `.mem` file for exact replay across tool versions.
- `--goals` adds distinct witness traces and any counterexample found by the model checker. `--depth N` sets the search bound, default 12. To use just these cases, add `--cycles 0`. Generating zero vectors is an input error. A bounded search can miss reachable goals.
- `--strict` fails when any declared cover or requirement trigger has zero hits across the cases. These counts measure scenario coverage. They do not measure code, toggle, cross or exhaustive state coverage. A pending obligation at the end of a case appears in `pending_at_end`. Its deadline has yet to expire and it cannot carry into another case.
- `--waves` requests per-engine VCD files. `--timeout N` allows N seconds per simulator build or execution, default 120.

The reference is the Plainstep interpreter. A generated bench checks that the device under test (DUT) agrees with it. They share the same source specification. For independent evidence about intent, add expected observations from a separate model, as in [transactions.py](../examples/apb/src/transactions.py).

## Files and timing

For a model called `Name`, the default directory is `build/dv/Name/`.

| File | Use |
| --- | --- |
| `Name.v` and `Name.hpp` | The [Verilog wrapper](integration.md#verilog-2005) and [SystemC module](integration.md#systemc). |
| `Name_tb.sv` and `Name_tb.cpp` | Standalone drivers and scoreboards. Each runs from the directory containing `Name.mem`. |
| `Name_monitor.sv` | Passive SystemVerilog checker for another simulation environment. |
| `Name.mem` | One binary row per ordinary cycle. From left to right, restart bit, reference-failure bit, inputs, expected outputs and expected next state. Each group follows declaration order. Each word is most significant bit first. |
| `Name.*.jsonl` | Human-readable stimulus, observations, hits, failures and pending obligations per case. |
| `Name.dv.json` | Seed, case offsets, source and file hashes, external designs, coverage, failures, tool status and log paths. |
| `Name.ENGINE.log` and `Name.ENGINE.vcd` | Build and simulation log, and optional waveform. |

On a restart, the bench applies synchronous reset and checks all initial state. It then drives legal inputs, waits for signals to settle, checks outputs **before** the rising edge, clocks the DUT and compares exposed state **after** the edge. Combinational designs skip the DUT clock and reset. The RTL scoreboard uses case inequality so an X or Z cannot equal a known reference bit in a four-state simulator.

The passive `ps_Name_monitor` uses `clk`, `rst` and the same `i_`, `o_`, `s_` ports as the wrapper. Give it a sampling clock and an initial reset even for a combinational design. Keep inputs stable through the sampling edge. It samples on rising edges and checks at falling edges after nonblocking updates settle. It checks reset, known values, legal encodings, input assumptions, invariants, immediate requirements and bounded responses, including overlapping triggers. Each observed trigger or cover increments a counter. A reset clears pending deadlines and preserves aggregate hit counts.

For RTL runs the runner compares the monitor's final counts with reference counts. SystemC uses the scoreboard and reference trace coverage. A successful simulator exit alone is insufficient. The runner requires a matching end-of-test marker and any requested waveform. A design mismatch or failed requirement returns status 1. A missing tool, compilation error, timeout, missing completion marker or malformed trace returns 2.

### Run the checked-in testbench without Python

The [generated slave tests](../examples/apb/output/dv) use the [29-cycle slave trace](../examples/apb/src/APB_slave.jsonl). From the repository root, the following commands run the checked-in RTL, monitor and scoreboard without invoking Plainstep.

```sh
mkdir -p build
iverilog -g2012 -s ps_ApbSlave_tb -o build/slave-sim examples/apb/output/ApbSlave.v \
  examples/apb/output/dv/ApbSlave_monitor.sv examples/apb/output/dv/ApbSlave_tb.sv
(cd examples/apb/output/dv && vvp ../../../../build/slave-sim)
```

Expect `PLAINSTEP PASS ApbSlave 29` and a `PLAINSTEP HIT ApbSlave` line for each goal. The [SystemC driver](../examples/apb/output/dv/ApbSlave_tb.cpp) reads the same file. Give the C++ compiler `-Iexamples/apb/output` and the installation's include and library flags, link with `-lsystemc`, then run the executable from `examples/apb/output/dv`.

## Exercise another implementation

Use only trusted sources. `--run` compiles and executes supplied code in a temporary directory with the user's permissions. A self-contained wrapper must present the same module or class name, data types, reset contract and observable state as the generated design.

```sh
uv run plainstep dv examples/apb/src/APB_slave.english \
  --trace examples/apb/src/APB_slave.jsonl --strict --run both \
  --rtl examples/apb/output/ApbSlave.v --systemc examples/apb/output/ApbSlave.hpp \
  --waves -o build/slave-replay
```

The runner stages each supplied file under its canonical name without overwriting the original. Bind the passive monitor alone in an existing testbench to check the written claims on traffic from your own driver. The monitor does not compare every unconstrained output with the IR. Use the scoreboard for that stronger comparison on specific inputs.

## Reproduce a failure

```sh
uv run plainstep dv examples/overflow/src/overflow.english --goals --cycles 0 --run icarus --waves
```

This intentionally exits with status 1. The counter wraps on the fourth pulse. Even an implementation that exactly follows this faulty rule violates the stated requirement. Review the failing trace and simulator log to decide which part of the specification needs to change.
