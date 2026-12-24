# Plainstep

Plainstep lets you write one specification in **controlled English** and compile it into **Python, C11, and synthesizable Verilog**.

## Why Plainstep?

The goal is to let people review the same rules that drive the software and hardware. A small, precise subset of English describes what the system observes, remembers, reports, and must do.

```
              Human intent
                   |
                   v
       Controlled English spec <------- Human review
                   |                         ^
           Parse and type-check              |
                   v                         |
           Typed model (IR) -------> Check requirements
                   |                      with Z3
             Generate code
                   |
        +----------+----------+
        v          v          v
      Python      C11      Verilog
        |          |          |
        +----------+----------+
                   v
     Check each target against the IR
```

The compiler turns the English specification into a typed intermediate representation (IR) that you can inspect as JSON. The proof checks run separately from compilation.

- **Did we describe what we meant?** People review the compiler's interpretation, examples, and counterexamples.
- **Do the rules satisfy the requirements?** Z3 checks the model against the obligations written in the specification.
- **Does the generated code match the model?** Each target has its own equivalence check against the IR.

## A two-bit counter

Save this complete specification as `counter.english`.

```text
This specification describes a two-bit counter.
Its purpose is to stop at three even if more pulses arrive.

The system observes whether a pulse arrives.
The system remembers the count as a two-bit unsigned number.
Initially, the count is zero.
The system reports the reading as a two-bit unsigned number.

The reading equals the count.
When a pulse arrives and the count is less than three, the count increases by one.
Otherwise, the count stays the same.

Whenever the count is three, the count must stay the same.
Show an example where the count is three.
```

**“When” defines behavior. “Whenever” states an independent obligation.** Remove “and the count is less than three” and the obligation fails. Four pulses produce the sequence 0 → 1 → 2 → 3 → 0. See the [deliberately faulty version](examples/overflow.english).

The purpose sentence is for people. A human still has to ask whether the obligations capture everything the author meant. For example, a counter that never increments would satisfy the safety requirement above. The final sentence asks the solver to demonstrate that three can actually be reached.

## What is verified?

| Level | Evidence and limits |
| --- | --- |
| English and intent | A person checks the compiler's readback, examples and assumptions. The purpose sentence is never a theorem. |
| Typed behavioral model | Z3 checks safety by induction. A successful proof covers executions of arbitrary length under the assumptions. A bounded search alone can find a bug or return unknown. |
| Completeness of local claims | Optional `challenge` checks whether the same local claims allow different outputs or next state, given the fixed inputs, state and local definitions. Delayed responses are outside this check. |
| Verilog | Yosys and Z3 check equality of the supported two-valued transition logic. `--clocked` adds rising-edge state and synchronous reset. This excludes physical timing and analog effects. |
| Python source | `prove-python` translates the supported Python syntax tree into a separate Z3 model and checks reset, acceptance, outputs and next state against the IR. |
| C source | `prove-c` uses CBMC to check a trusted C step implementation against an independently generated bit-vector reference. Loop unwinding must be complete. |
| Executed code | `compare-c` and `compare-python` exhaustively test small domains in the selected runtime. The source proofs do not certify machine code or the runtime itself. |

See [Semantics and evidence](docs/semantics.md) for proof obligations and the trusted components.

## Try it

Use Python 3.11 or newer. From the project directory, run the following commands on macOS or Linux.

```sh
uv sync --extra rtl
source .venv/bin/activate
plainstep explain examples/buffer.english
plainstep compile examples/buffer.english -o build
plainstep run examples/buffer.english examples/buffer.jsonl
```

Alternatively, install with `python -m pip install -e '.[rtl]'` in a virtual environment. The optional `rtl` extra supplies Yosys for comparing Verilog. Without it, `python -m pip install -e .` supports the compiler, simulator, proof checker and Python comparisons. `python -m plainstep` also works as the command.

### Compile English into a C program

The [visitor counter](examples/counter.english) accepts two input flags in declaration order. The first indicates an arrival and the second a departure. Try two arrivals followed by a departure.

```sh
plainstep compile examples/counter.english --target c -o build
cc -std=c11 -Wall -Wextra build/VisitorCounter.c build/VisitorCounter_main.c -o build/visitors
printf '1 0\n1 0\n0 1\n' | build/visitors
plainstep compare-c examples/counter.english build/VisitorCounter.c
```

The displayed count is 0, 1, 2 before the updates. The new count is 1, 2, 1. To run the [checked-in C example](examples/c) with just a C compiler, use the same `cc` command with both source paths under `examples/c/` and choose `-o visitors`. See [the C interface](docs/integration.md#c11) for embedding and trace replay.

### Prove the generated source agrees with the IR

Compile the buffer as above. Python source validation uses the installed Z3 dependency. For the C proof, install [CBMC](https://github.com/diffblue/cbmc/releases) 6 and make `cbmc` available on `PATH`. This is a separate tool from the C compiler.

```sh
plainstep prove-python examples/buffer.english build/OneWordBuffer.py --smt2 build/OneWordBuffer_python.smt2
plainstep prove-c examples/buffer.english build/OneWordBuffer.c --harness build/OneWordBuffer_proof.c
plainstep prove examples/buffer.english --strict --challenge \
  --formal-python build/OneWordBuffer.py --formal-c build/OneWordBuffer.c \
  --verilog build/OneWordBuffer.v --clocked --report build/Translations.html
```

Each proof concerns one particular translation. Agreement on reset and every legal transition implies agreement over any finite sequence of legal inputs, provided the functions are deterministic and have no hidden state. See [source validation and its limits](docs/semantics.md#source-equivalence).

### Review the English and three independent implementations

```sh
plainstep prove examples/buffer.english --strict --challenge \
  --python examples/implementations/buffer.py \
  --c examples/implementations/buffer.c \
  --verilog examples/implementations/buffer.v \
  --report build/OneWordBuffer.html \
  --traces build/one-word-buffer \
  --smt2 build/OneWordBuffer.smt2
```

Open `build/OneWordBuffer.html` locally. It contains the source, the compiler's interpretation, proof scope, implementation results, concrete examples, review checkboxes and downloadable notes. It needs no server. The command **executes the specified Python and C code**. Use trusted adapters.

For this buffer, fourteen safety requirements hold by induction. All fifteen trigger and scenario goals have witnesses. The claims uniquely determine the outputs and next state. The handwritten Python and C models agree at reset and on all 524,288 typed state/input pairs. Z3 proves equality of the handwritten Verilog step module for all such pairs.

The compiler also generates a clocked module. To check its synchronous reset and rising-edge behavior, run

```sh
plainstep compare-verilog examples/buffer.english build/OneWordBuffer.v --clocked
plainstep compare-python examples/buffer.english build/OneWordBuffer.py
plainstep compare-c examples/buffer.english build/OneWordBuffer.c
```

### Find a missing requirement

The [reading lamp](examples/incomplete.english) has a rule that turns the lamp off when the button is released. Its only obligation says “Whenever the button is pressed, the lamp must be on.”

```sh
plainstep prove examples/incomplete.english --strict
plainstep challenge examples/incomplete.english
```

The proof passes. The second command finds a gap. With the button released, either lamp value satisfies the written obligation. Add “Whenever the button is released, the lamp must be off.” to make the outcome unique. This tests the precision of the written requirements. Only the reviewer can decide whether the requirements express the right intention.

### Inspect a failure

```sh
plainstep prove examples/overflow.english --report build/TwoBitCounter.html \
  --traces build/two-bit-counter
plainstep run examples/overflow.english build/two-bit-counter/failure.jsonl
```

Both commands intentionally exit with status 1. Step 0 is the first transition after reset. The fourth transition violates the claim. A proof result of `UNKNOWN` means the search exhausted its bound or a solver query timed out. It establishes neither safety nor a concrete bug.

## Explore the language

| English document | What to inspect |
| --- | --- |
| [Visitor counter](examples/counter.english) | Environment assumptions, capacity and simultaneous events. Use `--depth 12` to reach the full room and depart. |
| [Publication workflow](examples/publication.english) | A software policy with draft, review and publication states. |
| [Pedestrian crossing](examples/crossing.english) | A finite-state controller, opposite terms and a bounded response. |
| [One-word buffer](examples/buffer.english) | Backpressure, simultaneous replacement and old versus new data. |
| [Three-stage CPU](examples/pipeline.english) | Fetch, decode and execute in parallel. A stall freezes the pipeline and a taken branch flushes both younger instructions. [Generated Verilog](examples/verilog/TinyPipeline.v) · [Trace](examples/pipeline.jsonl) |
| [Two parallel lanes](examples/lanes.english) | Two independent 16-bit accumulators update on the same edge. [Generated Verilog](examples/verilog/TwoLanes.v) · [Trace](examples/lanes.jsonl) |
| [Overflow](examples/overflow.english) | A short, replayable counterexample. |
| [Reading lamp](examples/incomplete.english) | A correct implementation with an incomplete requirement. |

Read [Writing controlled English](docs/english.md) for the exact grammar and [Semantics and evidence](docs/semantics.md) for the proof method. [Connecting implementations](docs/integration.md) defines the portable JSON, trace and hardware interfaces. The [compact notation](docs/compact.md) exposes additional bit operations for hardware work.

## Scope

A step can represent a software call, a transaction or a clock cycle. All state is explicit, finite and updated simultaneously. The model is deterministic. Inputs may vary freely at each step subject to the declared assumptions. Time is measured in steps. There is no built-in model of threads, continuous time, unbounded storage, analog behavior, metastability or Verilog X/Z logic.

The compiler accepts the documented sentence patterns. It does not guess at arbitrary prose, pronouns or synonyms. A phrase like “the editor is granting approval” names a Boolean input. Mapping that observation to a real application is an engineering and review decision.

## Development

```sh
uv sync --extra rtl
source .venv/bin/activate
pytest -q
ruff check plainstep tests
ruff format --check plainstep tests
```

The test suite includes both successful and intentionally broken proofs, input validation, program mutations, C and Python enumeration, Z3 replay and RTL comparisons. C execution tests use a C11 compiler called `cc` and C proof tests use CBMC. For two additional simulation tests install Icarus Verilog with `iverilog` and `vvp` on `PATH`. Tool-dependent tests report skips when their tools are unavailable.
