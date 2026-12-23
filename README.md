# Plainstep

Plainstep is a **controlled subset of English** for specifying what a system observes, remembers, reports and must do. The English document is the human-facing intermediate representation. The compiler gives its sentences a precise meaning and produces a typed JSON model, executable Python, synthesizable Verilog and proof queries.

Here is a complete specification. You can paste it into a file called `counter.english`.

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

### Review the English and two independent implementations

```sh
plainstep prove examples/buffer.english --strict --challenge \
  --python examples/implementations/buffer.py \
  --verilog examples/implementations/buffer.v \
  --report build/OneWordBuffer.html \
  --traces build/one-word-buffer \
  --smt2 build/OneWordBuffer.smt2
```

Open `build/OneWordBuffer.html` locally. It contains the source, the compiler's interpretation, proof scope, implementation results, concrete examples, review checkboxes and downloadable notes. It needs no server. The command **executes the specified Python file**. Use trusted adapters.

For this buffer, fourteen safety requirements hold by induction. All fifteen trigger and scenario goals have witnesses. The claims uniquely determine the outputs and next state. The handwritten Python model agrees at reset and on all 524,288 typed state/input pairs. Z3 proves equality of the handwritten Verilog step module for all such pairs.

The compiler also generates a clocked module. To check its synchronous reset and rising-edge behavior, run

```sh
plainstep compare-verilog examples/buffer.english build/OneWordBuffer.v --clocked
plainstep compare-python examples/buffer.english build/OneWordBuffer.py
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

The test suite includes both successful and intentionally broken proofs, input validation, program mutations, Python enumeration, Z3 replay and RTL comparisons. For two additional simulation tests install Icarus Verilog with `iverilog` and `vvp` on `PATH`. Tool-dependent tests report skips when their tools are unavailable.
