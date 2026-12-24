# Synthesize a controller from requirements

Three workers need to share two execution slots. A reviewer cares about capacity, priority and how long a ready worker can wait. Can the compiler derive the scheduling rules and any memory they need?

This is the entire [dispatcher specification](../examples/dispatch/src/dispatch.english).

```text
This specification describes a parallel dispatcher.
Its purpose is to share two execution slots among three workers without starving any worker.

Treat the parser, the renderer, and the indexer as workers.
For each worker, the system observes whether that worker is ready.
For each worker, the system decides whether that worker is running.

At most two workers may be running.
For each worker, that worker is running only when that worker is ready.
For each worker, that worker is satisfied exactly when that worker is running or that worker is not ready.
For each worker, whenever that worker is ready, that worker must be satisfied within one step.

Prefer that the parser is running.
Prefer that the renderer is running.
Prefer that the indexer is running.

Show an example where the parser is running and the indexer is running.
```

When all three workers stay ready, Plainstep produces this schedule.

| Step | First worker running | Second worker running | Waiting after this step |
| ---: | --- | --- | --- |
| 0 | Parser | Renderer | Indexer |
| 1 | Parser | Indexer | Renderer |
| 2 | Parser | Renderer | Indexer |
| 3 | Parser | Indexer | Renderer |

The parser runs every step. The renderer and indexer take turns because their deadlines outrank the preferences. The [expanded rules](../examples/dispatch/output/dispatch.expanded.english) store one bit to remember whether the indexer waited. The [generated Verilog](../examples/dispatch/output/ParallelDispatcher.v) implements the same decisions.

**Is that the intended kind of fairness?** A one-step waiting bound allows the parser to receive twice as much service as either other worker. If every worker should receive an equal share, the author needs a stronger contract. This is a judgment for a human reviewer.

### Express equal service

The [equal-share revision](../examples/equal_share/src/equal_share.english) adds four sentences.

```
All workers are ready exactly when the parser is ready and the renderer is ready and the indexer is ready.
Whenever all workers are ready, exactly two workers must be running.
For each worker, that worker is resting exactly when that worker is not running or not (all workers are ready).
For each worker, whenever all workers are ready, that worker must be resting within two steps.
```

While all three stay ready, two must run on every step and each must sit out at least once in any three consecutive steps. That leaves six turns and caps each worker at two. Each therefore gets exactly two. Losing full demand cancels the rest obligation. The original service bound still applies.

The [new expansion](../examples/equal_share/output/equal_share.expanded.english) uses two waiting bits. Under continuous demand it runs the parser and renderer, then the parser and indexer, then the renderer and indexer. Compare the [new Verilog](../examples/equal_share/output/EqualShareDispatcher.v) with [the original](../examples/dispatch/output/ParallelDispatcher.v).

Replay the [original trace](../examples/dispatch/src/dispatch.jsonl) and the [equal-share trace](../examples/equal_share/src/equal_share.jsonl). They supply identical inputs. On the third step the original controller runs the parser and renderer while the revised controller runs the renderer and indexer.

```sh
plainstep run examples/dispatch/src/dispatch.english examples/dispatch/src/dispatch.jsonl
plainstep run examples/equal_share/src/equal_share.english examples/equal_share/src/equal_share.jsonl
```

An [independent test](../tests/test_groups.py) counts turns directly from the implementation equations. It checks the first three steps from reset and any three steps following an arbitrary legal transition. These two cases cover every reachable window. Allowing both waiting bits to start set would introduce an unreachable state and a spurious failure.

## Change a requirement

Try these edits in a copy of the dispatcher. The service window includes the triggering step.

| Capacity sentence | Service deadline | Result under continuous demand |
| --- | --- | --- |
| At most two workers may be running. | within one step | Feasible. Four slot opportunities cover three workers in two steps. |
| At most one worker may be running. | within one step | Impossible. Two opportunities cannot cover three workers. |
| At most one worker may be running. | within two steps | Feasible. The schedule repeats parser, renderer, indexer. |

The compiler also has to handle every pattern of requests arriving and disappearing. The phrase “or that worker is not ready” permits cancellation. Removing it changes what the system owes a worker who stops requesting service.

## Six contracts, one solver

| Specification | What the author leaves open | What to check in the expansion |
| --- | --- | --- |
| [Parallel dispatcher](../examples/dispatch/src/dispatch.english) and [equal-share revision](../examples/equal_share/src/equal_share.english) | Three simultaneous decisions under one capacity limit | Compare [bounded waiting](../examples/dispatch/output/dispatch.expanded.english) with [equal service under full demand](../examples/equal_share/output/equal_share.expanded.english). |
| [Bus arbiter](../examples/arbiter/src/arbiter.english) | Which client gets the bus when both want it | [The preferred reader yields to an overdue writer](../examples/arbiter/output/arbiter.expanded.english). See [Verilog](../examples/arbiter/output/FairArbiter.v). |
| [Issue controller](../examples/issue/src/issue.english) | How many ready instructions to issue | [Two thresholds and a default](../examples/issue/output/issue.expanded.english) implement the maximum safe count, including a redirect. |
| [Capacity reserve](../examples/reserve/src/reserve.english) | A background admission and the next capacity | [The last unit stays available](../examples/reserve/output/reserve.expanded.english) even before a priority request arrives. |
| [Parcel routing](../examples/shipping/src/shipping.english) | Which service to use for a weight and customer preference | [The selected service](../examples/shipping/output/shipping.expanded.english) changes at 2,000 and 30,000 grams. |
| [Display controller](../examples/display/src/display.english) | The next brightness level of a persistent display | [Bright goes through dim](../examples/display/output/display.expanded.english) after activity stops in an occupied room. Leaving the room overrides that sequence. |

A useful negative example is the [impossible arbiter](../examples/arbiter/src/rejected/immediate.english). It promises immediate service to two clients that can request the same single grant. Running `plainstep synthesize examples/arbiter/src/rejected/immediate.english` reports a legal input where both wait and the source requirement each possible grant violates.

## Read the contract

| Form | Interpretation |
| --- | --- |
| `The system observes ...` | The environment supplies this value on the current step. |
| `The system chooses ...` | The controller selects a current output. Facts, numbers and named alternatives are allowed. |
| `The system decides whether ...` | Another spelling of `The system chooses whether ...` for a Boolean output. |
| `The system controls ...` | The controller selects the **next** value of this state. Give its reset value with `Initially,`. |
| `The system reports ...` or `The system remembers ...` | The author supplies an explicit definition or update. These can coexist with decisions. |
| `Assume that ...` | Restrict legal external inputs. A decision cannot restrict the environment through an assumption. |
| `A only when B.` | A implies B. When B holds, A remains optional. |
| `Require ...`, `must`, `Whenever ...`, `At all times, ...` | Hard obligations. At least one is required for synthesis. |
| `Prefer that ...` | Prefer a true condition. Use `becomes` or `stays the same` for the next value of state. |
| `Whenever A, prefer that B.` | Apply a preference when A holds. The guard must be independent of the current choices. |
| `Maximize ...` or `Minimize ...` | Rank the value of an unsigned expression on this step, after fixed-width arithmetic. |
| `Show an example where ...` | Ask `prove` for a reachable witness. Use `prove --strict` to require all trigger and scenario witnesses in its search. |

Order matters for preferences. The first preference where two candidates differ decides between them. A hard requirement always wins. For example, a requested express service is preferred first, then ground service. A parcel over 2,000 grams cannot go express. A parcel over 30,000 grams must go to pickup. These thresholds are inclusive on the lighter side.

When priorities still tie, Plainstep compares the decisions in declaration order. False precedes true, smaller numbers precede larger ones and named alternatives follow their declaration order. `synthesize` shows a tied input and two possible actions. `compile --no-ties` refuses to emit code while any such tie remains in a reachable case. Try removing the read preference in the arbiter. The first simultaneous request can then go either way.

See [the writing guide](english.md) and [grammar](plainstep.ebnf) for the exact sentence forms.

## What `expand` does

1. Expand groups into one sentence per named subject. A limit of two among three becomes `Require not (the parser is running and the renderer is running and the indexer is running).`
2. Type-check the requirements with each decision still free. Determine which distinctions between legal inputs affect the checks, updates and preferences. Z3 finds realizable combinations of these distinctions. The shipping example has six cases for 2³³ input combinations.
3. Explore the possible states and unanswered deadlines from reset. Exclude any state where a legal input can force a violation, immediately or on a later step.
4. At each remaining reachable decision, choose the highest-priority action that stays safe. Turn the selected decisions into ordered English rules. Remove unused waiting counters and simplify guards.
5. Parse the expanded English again. Check the resulting rules against the original obligations and selected actions, with every raw input symbolic. Check the priorities against a separate, freely chosen alternative. Emission requires a successful [certificate check](semantics.md#controller-synthesis).

The stream and pipeline examples in the [architecture guide](architecture.md) declare their own [expansion patterns](patterns.md). A pattern describes how to generate ordinary sentences. Synthesis chooses among behaviors permitted by the requirements. The expanded document contains a concrete implementation and its hard checks. Keep the original document to retain the preferences and re-synthesize after edits.

## Reproduce a review

After [installation](../README.md#try-it), run these commands from the repository root.

```sh
spec=examples/dispatch/src/dispatch.english
plainstep synthesize "$spec" --no-ties --smt2 build/dispatch-policy.smt2
plainstep expand "$spec" > build/dispatch-expanded.english
plainstep check build/dispatch-expanded.english
plainstep compile "$spec" --no-ties -o build
plainstep prove "$spec" --strict --report build/dispatch.html --smt2 build/dispatch-safety.smt2
z3 build/dispatch-policy.smt2
z3 build/dispatch-safety.smt2
```

Open `build/dispatch.html` to review the original document, priorities, ties, expansion, assumptions and witness traces. The comments in each SMT-LIB file give the expected results. A satisfiable feasibility query shows that the input case exists. An unsatisfiable counterexample query rules out the particular failure it asks about.

With CBMC and the RTL tools installed, add the generated implementations to the review.

```sh
plainstep prove examples/dispatch/src/dispatch.english --strict \
  --formal-python build/ParallelDispatcher.py \
  --formal-c build/ParallelDispatcher.c \
  --formal-systemc build/ParallelDispatcher.hpp \
  --verilog build/ParallelDispatcher.v --clocked \
  --report build/dispatch.html
```

## Scope and failure modes

The supported problem is a finite, fully observed controller. The environment picks the current input before the controller acts. The solver can introduce memory for bounded responses. Time is discrete. Preferences apply to the current step among actions that preserve future safety. Global throughput, gate count, unbounded eventual progress and partially observed environments are outside this model.

| Outcome | Meaning |
| --- | --- |
| `SYNTHESIZED` | The selected policy and its expansion passed the checks under the assumptions. |
| `UNREALIZABLE` | For every controller policy the environment has a way to force a violation from reset. Diagnostics show a branch of the environment's strategy. |
| `INCONSISTENT` | The assumptions exclude every input. There is no usable contract to implement. |
| `INCONCLUSIVE` | A resource limit or solver timeout prevented a decision. |

The current budgets are 256 joint actions, 1,024 distinguishable legal input cases, 4,096 explored states including pending deadlines, 500,000 state/input/action trials and 96 conditional branches per decision plus a default. The synthesis solver uses a five-second timeout per query. Large data words can pass through explicit rules. A wide value used directly in a decision can exhaust the search, while a few threshold comparisons can fit easily.

A syntax, type or certificate error also stops compilation. A failed run does not replace previously generated files. Check the command's exit status before using an output directory.
