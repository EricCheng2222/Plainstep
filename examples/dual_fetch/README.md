# Ordered dual fetch

The [specification](src/dual_fetch.english) accepts up to two consecutive instructions per cycle. If only the second port is ready, neither instruction moves. A redirect clears pending instructions before fetch resumes at the target.

Read the [local pattern](src/patterns/ordered_stream.english) to see how those sentences become [explicit rules](output/dual_fetch.expanded.english). The [generated Verilog](output/DualFetch.v) implements the result.

Run from the repository root.

```sh
spec=examples/dual_fetch/src/dual_fetch.english
uv run plainstep check "$spec" --strict
uv run plainstep run "$spec" examples/dual_fetch/src/dual_fetch.jsonl
uv run pytest -q tests/test_dual_fetch.py
```

The [independent test](../../tests/test_dual_fetch.py) checks the short source and a [handwritten alternative](src/refinements/dual_fetch.english) against a queue. It covers 72 control combinations with symbolic addresses and data. Follow the [14-cycle trace](../../docs/architecture.md#walk-through-the-14-cycle-trace) to inspect how the buffer fills and drains.
