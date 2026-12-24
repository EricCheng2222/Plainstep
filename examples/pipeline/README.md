# Three-stage accumulator CPU

Start with [the architecture](src/accumulator.english). Each byte below 255 adds to the accumulator. Byte 255 jumps to address zero when the accumulator is nonzero. A stall pauses every stage. A taken jump discards younger instructions.

The [staged execution pattern](src/patterns/staged_execution.english) supplies the rules for fetch, decode and execute. Compare the two descriptions of the same processor.

| Input | Generated files |
| --- | --- |
| [Architecture](src/accumulator.english) | [Expanded rules](output/accumulator.expanded.english) and [AccumulatorCpu.v](output/AccumulatorCpu.v) |
| [Explicit stage updates](src/pipeline.english) | [TinyPipeline.v](output/TinyPipeline.v) |

From the repository root, inspect the expansion and replay the [trace](src/pipeline.jsonl) on the explicit model. Its register names match the trace.

```sh
uv run plainstep expand examples/pipeline/src/accumulator.english
uv run plainstep run examples/pipeline/src/pipeline.english examples/pipeline/src/pipeline.jsonl
uv run pytest -q tests/test_pipeline.py
```

The [comparison test](../../tests/test_pipeline.py) checks that both models produce the same fetch address, result and branch decision from reset despite their different internal registers. See the [cycle walkthrough](../../docs/architecture.md#three-stage-accumulator-cpu) for the stall and jump.
