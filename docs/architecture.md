# Reviewing a CPU design in Plainstep

An architect reviewing a fetch unit needs to decide what happens when memory offers two instructions and decode can accept only one. That decision belongs in the specification. The project's [ordered stream](../examples/dual_fetch/src/patterns/ordered_stream.english) and [staged execution](../examples/pipeline/src/patterns/staged_execution.english) patterns define how to realize these decisions using ordinary English rules. They use the same [pattern language](patterns.md) as other designs.

| Design | Architecture | Detailed design | Generated hardware |
| --- | --- | --- | --- |
| Fetch two instructions | [Dual fetch](../examples/dual_fetch/src/dual_fetch.english) | [Independent queue implementation](../examples/dual_fetch/src/refinements/dual_fetch.english) | [DualFetch.v](../examples/dual_fetch/output/DualFetch.v) |
| Execute instructions in three stages | [Accumulator CPU](../examples/pipeline/src/accumulator.english) | [Original CPU](../examples/pipeline/src/pipeline.english) | [AccumulatorCpu.v](../examples/pipeline/output/AccumulatorCpu.v) · [TinyPipeline.v](../examples/pipeline/output/TinyPipeline.v) |

These are separate examples. The fetch unit feeds up to two 32-bit instructions to an external decoder. The small CPU takes one eight-bit instruction per cycle. No two-wide execution unit is implied.

Read the actual output of `expand` for [dual fetch](../examples/dual_fetch/output/dual_fetch.expanded.english) and [the accumulator](../examples/pipeline/output/accumulator.expanded.english). Both use deterministic expansion rules for their architectural operations. For an example that leaves a controller decision open, the [issue specification](../examples/issue/src/issue.english) gives constraints on throughput and redirects. The [synthesis pass](synthesis.md) derives [the issue policy](../examples/issue/output/issue.expanded.english) from those constraints.

## Dual fetch

```
  memory[PC]   ----+
                   +--> ordered buffer --> oldest instruction --> decode
  memory[PC+1] ----+    (two entries)  --> next instruction   --> decode
                             ^
                 redirect clears both entries
```

The address counts words. Multiply it by four to get a byte address. The two ports expose PC and PC + 1, even when PC is odd. Each port indicates whether its word is available at the displayed address this cycle. Memory supplies the contents. A response that arrives later needs an adapter with its own request tracking.

**What if the second port is ready first?** Neither word is accepted. Accepting the second alone would silently skip an address.

**What if decode stops?** The buffer can still fill. Once full it holds both instructions until decode makes space or a redirect discards them. Newly fetched words become visible on the next cycle. Decode consumes the oldest available words first. A slot freed on an edge can receive a replacement on that same edge.

**What if a redirect coincides with a transfer?** The redirect wins. Both decode-valid flags and both read-accept flags are false on that cycle. At the next edge the buffer is empty and both pointers move to the target. A second redirect can replace that target.

### Walk through the 14-cycle trace

Each number in brackets is an instruction value. A dash means no transfer. The last column is the queue after the edge. The [replay file](../examples/dual_fetch/src/dual_fetch.jsonl) also specifies all addresses and payloads, including invalid lanes.

| Cycle | Event | Delivered | Accepted | Queue after edge |
| ---: | --- | --- | --- | --- |
| 1 | Initial fill | — | 10, 11 | [10, 11] |
| 2 | Full throughput | 10, 11 | 12, 13 | [12, 13] |
| 3 | Decode takes one | 12 | 14 | [13, 14] |
| 4 | Decode stalls | — | — | [13, 14] |
| 5 | Only the second port is ready | 13, 14 | — | [] |
| 6 | Decode blocked, one word ready | — | 15 | [15] |
| 7 | Fill the remaining slot | — | 16 | [15, 16] |
| 8 | Redirect to the last word address | — | — | [] |
| 9 | Read addresses 1,073,741,823 and 0 | — | 4,294,967,295 and 10 | [4294967295, 10] |
| 10 | Consume one across wraparound | 4294967295 | 11 | [10, 11] |
| 11 | Redirect to 7 during a stall | — | — | [] |
| 12 | Redirect again to 9 | — | — | [] |
| 13 | Zero is a valid instruction | — | 0, 20 | [0, 20] |
| 14 | Drain with no memory data | 0, 20 | — | [] |

The [independent FIFO proof](../tests/test_dual_fetch.py) represents the queue as an ordered list and the address of its head. It starts empty. For an ordinary step, remove the consumed prefix and append the longest contiguous ready prefix that fits. For a redirect, throw the list away and replace the head address.

The proof considers all 72 control cases from three occupancies, three decode capacities, four memory-ready patterns and two redirect values. The addresses and instruction words are symbolic. Z3 checks that each case is feasible, then checks for any difference in outputs or the encoded next list. Neither design's own requirements are assumed. Reset establishes the relation and each transition preserves it, so the result extends to arbitrarily long legal traces. The proof covers order, preservation, and transfer counts at the interface. Memory correctness and eventual readiness are external.

## Three-stage accumulator CPU

The entire [short specification](../examples/pipeline/src/accumulator.english) fits on one screen.

```text
This specification describes an accumulator CPU.
Use "patterns/staged_execution.english" for this behavior.

Process each eight-bit instruction through fetch, decode, and execute.
Use eight-bit word addresses starting at zero.
A stall pauses the whole pipeline.
A taken jump discards all younger instructions.

The accumulator starts at zero and holds eight bits.
Report the accumulator as the result.

If the instruction is less than 255, add the instruction to the accumulator.
If the instruction is 255 and the accumulator is not zero, jump to address zero.

Whenever the branch is taken, the accumulator must stay the same.
Whenever the accumulator is zero, the branch must not be taken.
```

In the [original trace](../examples/pipeline/src/pipeline.jsonl), the CPU fetches 3, 5 and 255. On cycle 3 it executes the addition of 3, decodes 5 and fetches 255 concurrently. Cycle 4 stalls. The second addition completes on cycle 5, producing 8. On cycle 6 the jump discards 9 and 11 before either can change the result.

The original design stores an addend and a pending-jump flag. The staged execution pattern keeps an instruction and a flag indicating whether its stage is occupied. The [state-relation proof](../tests/test_pipeline.py) connects those representations. From reset, any stream of instruction bytes and stall signals produces the same fetch address, result and branch decision each cycle.

### A review question only a person can settle

Would adding one extra to every operand be a mistake? Changing the instruction rule to `add the instruction plus one` yields a consistent model that still satisfies the branch requirements. The first operand 3 now produces 4. The original design and the new design disagree. A reviewer has to decide which behavior is wanted. The test suite includes this deliberate change.

## Reproduce the checks

Follow the [installation instructions](../README.md#try-it). The combined command uses CBMC 6 for C and Yosys for Verilog. The two Python test files below run the independent architecture proofs with Z3.

```sh
plainstep compile examples/dual_fetch/src/dual_fetch.english -o build
plainstep expand examples/dual_fetch/src/dual_fetch.english > build/dual_fetch.expanded.english
plainstep run examples/dual_fetch/src/dual_fetch.english examples/dual_fetch/src/dual_fetch.jsonl
plainstep prove examples/dual_fetch/src/dual_fetch.english --strict --challenge \
  --formal-python build/DualFetch.py --formal-c build/DualFetch.c \
  --formal-systemc build/DualFetch.hpp \
  --verilog examples/dual_fetch/output/DualFetch.v --clocked --report build/DualFetch.html

plainstep compile examples/pipeline/src/accumulator.english -o build
plainstep prove examples/pipeline/src/accumulator.english --strict --challenge \
  --formal-python build/AccumulatorCpu.py --formal-c build/AccumulatorCpu.c \
  --formal-systemc build/AccumulatorCpu.hpp \
  --verilog examples/pipeline/output/AccumulatorCpu.v --clocked --report build/AccumulatorCpu.html

pytest -q tests/test_dual_fetch.py tests/test_pipeline.py
```

Open either HTML report locally to review the source, explicit requirements, generated obligations, and example traces. The independent architecture proofs run separately in pytest. The source-equivalence checks apply to the particular compiled files. See [verification limits](semantics.md#source-equivalence) for the trusted tools and hardware assumptions.
