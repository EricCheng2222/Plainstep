# Verified builds and hardware review

## Check while writing

`plainstep check FILE` resolves the complete hierarchy, then checks safety and ambiguity. A type error, missing wire, duplicate driver or combinational loop stops the compiler before proof. Once the design is well formed, the checker reports contradictions, refuted requirements and alternative legal decisions. A gap includes an input and the two possible answers. Missing checks and `UNKNOWN` also return a nonzero status.

```sh
plainstep check examples/apb/src/APB_system.english --strict
plainstep check examples/incomplete/src/incomplete.english
plainstep check examples/overflow/src/overflow.english
```

The last two commands deliberately fail. The lamp has two permitted outputs with the button released. The counter violates an obligation at step 3. Use `--syntax-only` to stop after elaboration and type checking. Use `--strict` to require a witness for every trigger and scenario. Increase `--depth` or the per-query `--timeout` in milliseconds for larger designs.

A regular `compile` also diagnoses model issues. It reports gaps as warnings so partial specifications can still produce simulation models. On a composed design, an inconsistent environment or a failed or inconclusive safety proof stops code generation. Requirements on driven inputs are checked as part of system safety. See [composition](composition.md) for the assumption rules.

## Check a connection independently

The system proof evaluates the actual connected components. A [connection check](composition.md#verify-the-connections-independently) also substitutes arbitrary well-typed outputs for the named components and asks whether the remaining circuit violates any requirement in the block. This second query uses no environmental assumptions. A mismatch can be unreachable in the original system, so the diagnostic gives symbolic pin values instead of a trace from reset.

```sh
uv run plainstep check examples/ticket_routing/src/ticket_counts.english --strict
uv run plainstep compile examples/apb/src/APB_minimal.english \
  --target json --verified --challenge -o build/routes
z3 build/routes/ConnectedSystem.connections.smt2
```

An `unsat` answer means no mismatch exists for this instance of the pattern. The proof is about the declared claims. A reader must still decide whether the direction, range boundaries, choice order, and treatment of invalid requests capture the intended behavior. `prove --smt2 FILE` appends the independent query to the system queries. A verified build saves it separately.

## Check the generated files

Use `--verified` to check the selected implementation before replacing an earlier build. Add `--challenge` to make a gap or inconclusive uniqueness check block publication.

```sh
spec=examples/arbiter/src/arbiter.english
uv run --extra rtl plainstep compile "$spec" --verified --challenge --target verilog -o build
```

The build proves the IR safety checks by induction, requires a witness for every scenario and trigger, and checks the selected targets. An empty set of checks, inconsistent assumptions, missing witnesses, a mismatch, a timeout or a missing tool prevents publication. `--depth` controls the proof and witness search. `--timeout` sets the per-query budget in milliseconds for the model and implementation checks.

| Target | Checks |
| --- | --- |
| `verilog` | Check the standalone step and top module with Yosys and Z3. Compare every output and next-state bit. Check reset when present. Prove the safety claims again by induction using the wrapper's actual transitions. Include unknown masks. |
| `python` | Prove the supported Python source against the IR with Z3. |
| `c` | Use CBMC 6 or later on the C step implementation with the generated header. This excludes the command-line runner. |
| `systemc` | Validate ports, method sensitivity, reset and clock connections. Prove the supported two-valued source expressions against the IR with Z3. The SystemC library is only needed to execute a simulation. |
| `json` | Prove the IR and compare its serialized data with the model. |
| `all` | Default. Run Python, C, SystemC and Verilog checks and compare the JSON IR. Requires Yosys and CBMC. |

Open `build/FairArbiter.review.html` offline. `FairArbiter.proof.json` lists the checked files, SHA-256 hashes, obligations and assumptions. Check the hashes before reusing old evidence. A later plain compile or hand edit can change the files. The manifest is unsigned. The proofs cover supported source semantics, excluding compiled binaries, technology mapping and physical timing.

For a composed system, the review shows driver, receiver and type for each internal wire. The manifest records transitive source hashes in `dependencies` using paths relative to the root specification. A changed child invalidates the build. The check concerns the linked transition system under its stated environment. A child used in a different system may have a different set of legal inputs.

Replay a query file with `z3 build/FairArbiter.rtl.smt2`. Read the expected answers in the comments. A feasible context should return `sat`, and a search for a violation should return `unsat`. The build also exports model, policy, step, Python and SystemC queries when applicable, and a C harness for CBMC. See [formal semantics](semantics.md).

Run [simulation-based verification](dv.md) separately to exercise the compiled model and surrounding connections. For example, `uv run python -m examples.apb.src.run --waves` checks the linked APB models with Z3, then drives a pair of generated RTL modules in Icarus. The scoreboard uses expected values from a separate transaction model. A verified build never silently counts a simulation as a proof.

## Read a timing chart

`plainstep chart` creates an offline HTML review. The same viewer appears in `prove --report` and `compile --verified`. Plainstep draws the response window directly from each bounded requirement. For `within one step` the response can occur on the trigger step or on the following step. A later response misses that deadline.

```sh
plainstep chart examples/arbiter/src/arbiter.english -o build/arbiter.html
plainstep chart examples/dual_fetch/src/dual_fetch.english --trace examples/dual_fetch/src/dual_fetch.jsonl -o build/fetch.html
plainstep chart examples/apb/src/APB_master.english --trace examples/apb/src/APB_master.jsonl -o build/apb.html
plainstep chart examples/overflow/src/overflow.english -o build/failure.html
```

The last command deliberately returns status 1. Open `build/failure.html` at step 3 to see the counter wrap from 3 to 0. A refuted requirement, an incomplete proof or a specification without safety checks still gets a report. A malformed trace or an observation that disagrees with the interpreter is an input error.

Select a signal column or move the step slider. Outputs use the state before the update. Each deadline cell shows the earliest pending due step. A witness can end while a response is pending. A simulation illustrates one possible run, while the proof result at the top applies under the listed assumptions.

On [the arbiter chart](https://ericcheng2222.github.io/Plainstep/slides/arbiter-review.html#timing), choose **Try different inputs**. Change the requests at any step, extend the simulation or restore the original. The viewer recomputes later values from the interpreter's transition table. The original proof, witnesses and counterexample stay unchanged. **Save trace** downloads JSON Lines for `plainstep run examples/arbiter/src/arbiter.english plainstep-trace.jsonl`.

The editor appears when at least two input combinations are legal and the complete table fits within 16 raw input combinations, 64 chart rows and 256 reachable transitions including monitor history. Larger designs still support chart inspection, exact signal values and trace replay. Use `--trace` to supply other inputs. The viewer keeps wide integers as decimal strings and preserves their exact values in downloaded JSON Lines.

## Challenge the specification

```sh
plainstep challenge examples/incomplete/src/incomplete.english
plainstep challenge examples/arbiter/src/arbiter.english --requirements-only
plainstep challenge examples/arbiter/src/arbiter.english
```

The first two commands deliberately return a gap with exit status 1. The lamp can stay on when the button is released. The arbiter can serve either client first while preserving both deadlines. The last command includes the written preference for reading and returns `UNIQUE`. A fallback to declaration order still counts as a tie. Add `--challenge` to `prove` or `compile --verified` to require uniqueness.

For an explicit model without deadlines, a gap concerns one reachable step. With deadlines the checker asks whether another controller can win for all future legal inputs, tracking pending obligations. Explicit temporal challenges allow up to 256 joint actions and 1,024 distinct legal input assignments, subject to the game budget. Exceeding a budget leaves uniqueness unknown. For an open document, the checked choices are the author's decisions, excluding compiler-generated waiting registers. Human review still determines whether the claims reflect the intended behavior.

## Hardware boundaries

```sh
plainstep compare-verilog examples/arbiter/src/arbiter.english build/FairArbiter.v \
  --clocked --xz --smt2 build/clocked.smt2
plainstep check-cdc examples/level_bridge/src/level_bridge.v --top level_bridge \
  --domain src_clk=request --domain dst_clk=observed --level source_level
```

**Unknown bits.** The binary comparison covers all legal states and inputs. A separate [Yosys X propagation](https://yosyshq.readthedocs.io/projects/yosys/en/0.45/cmd/xprop.html) encoding uses a value and an unknown mask per signal. It checks that a known reset edge establishes known, correct registers even with arbitrary unknown old state and data inputs. Normal steps must produce known, correct outputs and next state from known legal values. Add `--unknown-input i_reader_is_waiting` to allow any mask on that input. This deliberately fails on the arbiter because the grant depends on that request. Multiple flags allow simultaneous unknown inputs.

X and Z share a mask. The proof assumes a clean clock and known reset and concerns the supported synthesized netlist. It excludes wire strengths, tri-state resolution, pre-reset outputs, and simulator-specific behavior. The [hardware tests](../tests/test_hardware.py) also run a four-state simulator with X and Z separately on a reset mutation. Replacing zero with `request ^ request` passes a binary check but can leave the register unknown.

**Clock-domain crossings.** The generated wrapper assumes a single domain. Inspect the surrounding design separately. Declare each clock and every port it drives or samples with `--domain CLK=PORT,PORT`. Use `--domain CLK` for a clock with no other top-level ports. Use `--level NAME` for a scalar launch signal or `--async PORT` for an asynchronous external level. The [example](../examples/level_bridge/src/level_bridge.v) uses two destination registers.

The structural traversal checks direct positive-edge clocks, traces combinational fan-in, and flags unsynchronized data, logic ahead of a receiver, first-stage fan-out, duplicated receivers and reconvergence. It accepts a narrow single-bit structure. The designer must confirm level stability, reset sequencing, physical placement and timing. A recognized register chain cannot establish pulse delivery, metastability resolution, or [multi-bit coherence](https://docs.amd.com/r/en-US/ug906-vivado-design-analysis/Multi-Bit-Synchronizer). Use appropriate protocol checks and implementation tools before hardware sign-off.
