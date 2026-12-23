# Semantics and evidence

## One step

A model defines a finite state space S, an input domain I, a reset state s₀, an input predicate A, an output function O and a transition function T.

For each step t starting at zero, sample a typed iₜ satisfying A. Compute all named facts and outputs in dependency order using sₜ and iₜ. The observable result is O(sₜ, iₜ). Compute sₜ₊₁ = T(sₜ, iₜ) using the same snapshot. Replace the state simultaneously. No rule sees another rule’s partially updated state.

A software step is a call with an explicit state argument. On a clocked device the old state and outputs are sampled before the active edge. A synchronous reset edge establishes s₀ and is outside the numbered transitions. The environment must supply valid inputs and respect A on normal steps.

Booleans, unsigned words and enumeration values have disjoint types. Unsigned operations use arithmetic modulo 2ⁿ at each n-bit operation. Integers never silently widen. The verifier constrains unused enum bit patterns out of the domain. Every branch returns a value of the exact destination type.

## What is proved

For a fixed spec, the safety predicate P at a step is the conjunction of all checks.

- For an invariant J, require J(sₜ) and J(sₜ₊₁). Invariants are proof obligations, never trusted assumptions.
- For an ordinary requirement with guard G and consequence C, require G ⇒ C. An omitted guard is true. C may compare current values with the computed next state.
- For a bounded response, require every trigger at time t to have some response at t through t + N inclusive. The verifier adds an N-bit history of unanswered triggers, initially zero. A response clears it. On other steps the history shifts, inserting the current trigger at bit zero. An unanswered oldest bit at the current deadline is a violation. Multiple obligations can overlap without postponing an earlier deadline.

The history is verification state. It is absent from the exported implementation. The simulator reports the earliest remaining deadline for each property. Ending a trace with a pending obligation is inconclusive about that future response. The simulator prints a warning and returns success if no violation has occurred yet.

## Proof search

The `prove` command uses Z3 Boolean and fixed-width bit-vector formulas. Each query has a timeout, defaulting to 5,000 milliseconds. First the checker verifies that a legal input exists. Assumptions are input-only, so a feasible assumption cannot deadlock a particular state.

For k from 1 through `--depth`, the checker asks two questions.

1. **Base.** Starting at reset, does any legal trace violate P on one of the first k transitions?
2. **Induction.** Starting at an arbitrary typed state and arbitrary verification history, can P hold for k consecutive transitions and fail on the next?

If the base is satisfiable, the solver's inputs are replayed in the concrete interpreter. The first failure found in this incremental search is shortest in number of transitions. A satisfiable induction query alone may start in an unreachable state. It does not establish a real bug.

If both queries are unsatisfiable, P holds at every step of every legal execution, including executions longer than k. The proof is simultaneous across the checks. If a proof fails to close, a useful next step is to add an independent state invariant or increase the depth. An added invariant must also pass the base and induction checks.

| Result | Meaning |
| --- | --- |
| `PROVED` | The conjunction passes base and induction. |
| `REFUTED` | A concrete legal trace from reset violates a check. |
| `UNKNOWN` | The bound or solver budget was insufficient. |
| `INCONSISTENT` | No input satisfies the assumptions. |
| `NO CHECKS` | There was no safety claim to prove. |

### Witnesses and vacuity

The verifier separately searches from reset for an example of every “Show an example” condition and every “Whenever” trigger. A trigger witness ends when the trigger is reached. A delayed response can still be pending in that witness. The search stops at the supplied depth, when all goals and proof obligations are settled, or on a failure. An unwitnessed condition might be unreachable, beyond the bound or missed due to timeout.

`--strict` makes missing witnesses a failing result even when the safety proof succeeded. Reachability of a guard does not establish that the consequent is a useful or complete specification. Nothing checks that every desired obligation has been written.

## Could the same claims permit a different result?

`plainstep challenge FILE` first proves safety. It then replaces reported outputs and next-state assignments with arbitrary values of the correct types. It keeps the same inputs and current state. It recomputes local facts, guards and consequences using the alternative outputs. All safety obligations must hold for both transitions. Covers are requests for examples and cannot constrain the alternatives.

- **UNIQUE** means no alternative exists even when starting from an arbitrary typed state where the original transition satisfies the checks. This implies uniqueness on reachable transitions. Reset values, inputs, state representation and the meanings of local definitions remain fixed.
- **GAP** supplies a reachable prefix and a second result allowed by the claims on the final step. It demonstrates local freedom. That alternative might violate some later obligation. Deliberate freedom may be appropriate, for example for unused data bits.
- **UNKNOWN** means the safety proof was incomplete or failed, a query timed out, or an arbitrary candidate could not be reached within the bound.

Use `prove --challenge` to include this result in a review and require uniqueness for success. This optional check supports single-step claims with output-independent assumptions and state invariants. It excludes delayed responses. An incorrect but completely specified policy can still be unique. Review the intended policy separately.

## Recheck the evidence

```sh
plainstep prove examples/counter.english --depth 12 --strict \
  --smt2 build/VisitorCounter.smt2 --traces build/visitor-counter
z3 build/VisitorCounter.smt2
plainstep run examples/counter.english build/visitor-counter/goal-08.jsonl
```

For a successful proof Z3 prints `sat`, `unsat`, `unsat` for feasibility, the base counterexample query and the induction counterexample query. Each query is independent, separated by an SMT-LIB reset. The export contains the final proof queries, not a formal proof certificate or the implementation comparisons. If the result is a counterexample, the second query is satisfiable.

JSON Lines files are named in source goal order, starting with `goal-01.jsonl`. The failing trace is `failure.jsonl`. Use a fresh trace directory for each run to avoid confusing older files with new evidence.

## Human review

1. Decide what counts as a step. Compare the actual reset and observation points with the model.
2. Read the vocabulary mapping. Verify that an input such as “the editor is granting approval” is measured correctly in the surrounding system.
3. Inspect the ordered choices with `plainstep explain`. Ask what happens when multiple conditions hold.
4. Read each assumption aloud. Try removing it, rerunning the proof and inspecting newly possible cases.
5. Inspect witnesses for ordinary cases, boundaries, simultaneous events and prolonged stalls. Look for requirements that could pass if an implementation did nothing.
6. Compare implementations. Keep the report, its downloaded review notes and the source together. The report identifies the normalized spec by a SHA-256 digest. A digest identifies the reviewed text and does not authenticate a reviewer.

The trusted components include the parser, type checker, semantic encodings, solver, relevant runtimes and any implementation adapters. Simulation, differential checking and replay reduce the chance of a translation mistake. No part of this pipeline proves the correctness of the compiler itself, physical timing, or the match between prose intent and the chosen claims.
