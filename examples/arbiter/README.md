# Share one bus between two clients

The [arbiter](src/arbiter.english) favors the reader. If both clients continue to request the bus, the deadline forces a write on the next cycle. Inspect [the selected rules](output/arbiter.expanded.english), [Verilog](output/FairArbiter.v) or [SystemC](output/FairArbiter.hpp).

From the repository root, try the full policy and then ask what the deadlines alone allow.

```sh
spec=examples/arbiter/src/arbiter.english
uv run plainstep challenge "$spec"
uv run plainstep challenge "$spec" --requirements-only
```

The first command reports `UNIQUE`. The second reports `GAP` and exits with status 1 because either client could go first. The [conflicting version](src/rejected/immediate.english) requires both grants immediately. The compiler rejects it when both clients request the bus.

[Try the interactive arbiter](https://ericcheng2222.github.io/Plainstep/#demo) or read [how synthesis resolves choices](../../docs/synthesis.md).
