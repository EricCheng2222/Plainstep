# Semantics and evidence

## One step

A model defines a finite state space S, an input domain I, a reset state s₀, an input predicate A, an output function O and a transition function T.

For each step t starting at zero, sample a typed iₜ satisfying A. Compute all named facts and outputs in dependency order using sₜ and iₜ. The observable result is O(sₜ, iₜ). Compute sₜ₊₁ = T(sₜ, iₜ) using the same snapshot. Replace the state simultaneously. No rule sees another rule’s partially updated state.

A software step is a call with an explicit state argument. On a clocked device the old state and outputs are sampled before the active edge. A synchronous reset edge establishes s₀ and is outside the numbered transitions. The environment must supply valid inputs and respect A on normal steps.

Booleans, unsigned words and enumeration values have disjoint types. Unsigned operations use arithmetic modulo 2ⁿ at each n-bit operation. Integers never silently widen. The verifier constrains unused enum bit patterns out of the domain. Every branch returns a value of the exact destination type.

## Composed steps

A [composition](composition.md) takes the product of the child state spaces. Its reset tuple contains the reset value of each instance, including repeated instances of the same definition. The compiler substitutes each input with its external pin or the unique driving output. Combinational dependencies must admit a topological order after substitution. Current registers are sources in that order. All next registers take effect together.

The combined assumptions contain the parent input constraints and every child assumption that depends only on external inputs and constants. If a child assumption depends on a connected input, even through a local expression, the compiler promotes that whole predicate to a safety requirement. This prevents a violation on a wire from excluding the failing transition. Ordinary child checks, deadline monitors and coverage goals are retained per instance. A witness that existed for an isolated child may disappear after wiring.

The ambiguity challenge reopens child outputs, including private wires. For a synthesized child, a certificate establishes the selected policy on its legal environment. The parent checks that environment and recomputes certified decisions on the alternative wires. Independent explicit outputs and state updates remain open. An unresolved tie in an imported policy fails the default challenge conservatively, even when the parent may restrict its inputs further. `--requirements-only` reopens the decisions as well. A portable expansion preserves the chosen behavior and claims. Use the original sources to retain synthesis priorities and certificates.

## What is proved

For a fixed spec, the safety predicate P at a step is the conjunction of all checks.

- For an invariant J, require J(sₜ) and J(sₜ₊₁). Invariants are proof obligations, never trusted assumptions.
- For an ordinary requirement with guard G and consequence C, require G ⇒ C. An omitted guard is true. C may compare current values with the computed next state.
- For a bounded response, require every trigger at time t to have some response at t through t + N inclusive. The verifier adds an N-bit history of unanswered triggers, initially zero. A response clears it. On other steps the history shifts, inserting the current trigger at bit zero. An unanswered oldest bit at the current deadline is a violation. Multiple obligations can overlap without postponing an earlier deadline.

The history is verification state. The exported implementation omits these shift registers. A synthesized controller may remember a smaller waiting counter when its decisions need that information. The simulator reports the earliest remaining deadline for each property. Ending a trace with a pending obligation is inconclusive about that future response. The simulator prints a warning and returns success if no violation has occurred yet.

## Controller synthesis

The [synthesis examples](synthesis.md) use a fully observed, finite safety game. In the open model, a joint action `a` supplies all chosen output values and controlled next-state values at once. Explicit equations still apply. The environment picks a legal input `i`, then the controller picks `a` knowing the current state and input. Assumptions can depend only on external inputs. The solver rejects contradictory assumptions before searching.

### From obligations to a policy

The [contract parser](../plainstep/contract.py) computes which input expressions influence an obligation, an update or a preference. An input-only comparison can contribute one Boolean observation even if its operands are wide. Z3 enumerates the satisfiable combinations of these observations under the assumptions. Equal observations must give equal checks, state updates and preference scores at fixed state and action. Each combination has a concrete witness. Stable ordering of observation values keeps solver enumeration order out of the resulting rules.

Let `s` include the authored state and one age for each bounded response. Age zero means no outstanding trigger. The first unanswered trigger sets the next age to one. Further steps without a response increment the age even if a new trigger arrives. At age N the response is compulsory. A response clears all pending triggers for that obligation. This retains the oldest unanswered trigger, which has the earliest deadline.

The [game solver](../plainstep/game.py) explores the states reachable from reset by any locally safe actions. Write `P(s,i,a)` for the step checks and `T(s,i,a)` for the successor, including ages. Starting with the entire explored set, repeatedly apply

```
W_next = { s in W | for every legal i, there exists an a
                     with P(s,i,a) and T(s,i,a) in W }
```

The set can only shrink. A work queue propagates each loss to predecessors whose last possible response to some input just disappeared. The fixed point contains exactly the explored states from which a controller can preserve the checks indefinitely. A loss at reset means the environment can force a violation. A search budget or query timeout yields `INCONCLUSIVE`.

For every state and input reached by the chosen policy, rank the actions that satisfy `P` and stay in the winning set. Compare preferences lexicographically in document order. Ignore a preference whose guard is false. Break remaining ties by the first differing decision in declaration order, using the lowest encoded value. The objective is local to this transition, with future safety compulsory. Covers and purpose text have no effect on this ranking.

The [policy generator](../plainstep/policy.py) compacts decisions into ordered rules, removing irrelevant tests and widening numeric ranges only where other required results remain distinguishable. It uses ordinary state for any waiting ages needed by the rules. Remaining histories stay in the proof.

### What a synthesis certificate checks

The [certificate checker](../plainstep/certificate.py) uses a second, symbolic encoding. It represents pending triggers with the same shift registers used by `prove`. An age of zero corresponds to a zero register. An age of j greater than zero corresponds to a register whose highest set bit is j − 1. Newer unanswered triggers may occupy the lower bits.

1. For each excluded state in order, fix the environment's witness input. Check that it is legal and no typed joint action can both pass the checks and avoid all earlier losses. Induction on the order of exclusion justifies each loss, including a claim of unrealizability at reset.
2. Reparse the expanded rules. Compare the external interface, authored state, fixed definitions and claims with the open contract. Reset must establish the first policy state with empty history.
3. For every state in the selected policy, leave **all legal raw inputs** symbolic. Check that the state relation is feasible. Search for a violation of the original checks, a mismatch with the chosen action, a missing input case or a successor outside the specified state and history relation. This establishes closure from reset for arbitrary execution length.
4. At the same input, state and history, allow a second, independent joint action. Search for a safe alternative outside the proven losses that outranks the selected action. Check the final tie-break, absence of unreported ties and the alternatives shown to reviewers.

`plainstep synthesize FILE --smt2 policy.smt2` saves the symbolic queries, each with an expected result. Structural checks such as matching source declarations run in the compiler. The separate `prove --smt2` output covers induction on the closed model. A specific inductive relation supplied by synthesis can succeed even when a general depth-limited induction search returns `UNKNOWN`.

The result depends on the grammar, group expansion, type checker, symbolic encoding and SMT solver. It establishes the contract as interpreted by these components. It cannot decide whether the author chose the right assumptions, priorities or meaning of fairness. Use independent examples and review the [expanded documents](../examples/README.md) before relying on a policy.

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

`plainstep challenge FILE` first proves safety. For an explicit model without deadlines it replaces reported outputs and next-state assignments with arbitrary values of the correct types. It keeps the same inputs and current state. It recomputes local facts, guards and consequences using the alternative outputs. All safety obligations must hold for both transitions. Covers are requests for examples and cannot constrain the alternatives.

- **UNIQUE** means no alternative exists even when starting from an arbitrary typed state where the original transition satisfies the checks. This implies uniqueness on reachable transitions. Reset values, inputs, state representation and the meanings of local definitions remain fixed.
- **GAP** supplies a reachable prefix and a second result allowed by the claims on the final step. It demonstrates local freedom. That alternative might violate some later obligation. Deliberate freedom may be appropriate, for example for unused data bits.
- **UNKNOWN** means the safety proof was incomplete or failed, a query timed out, or an arbitrary candidate could not be reached within the bound.

Use `prove --challenge` to include this result in a review and require uniqueness for success. Explicit models need output-independent assumptions and state invariants. When deadlines are present, the checker reopens outputs and updates as finite choices and solves the safety game, retaining all deadline ages. It reports a gap only when an alternative has a winning continuation. A budget limit yields `UNKNOWN`. An incorrect but completely specified policy can still be unique.

For a synthesized document the command examines the authored decisions, before the compiler introduces memory. It checks for ties after priorities and reports an example when the hard requirements alone admit another winning decision. Use [`challenge --requirements-only`](verification.md#challenge-the-specification) to fail on that weaker form of ambiguity.

## Source equivalence

Plainstep uses **translation validation**. It checks individual generated programs against the typed model. For each program, the obligations are

1. Its initial state equals the IR initial state.
2. For Python and C, the program accepts exactly the inputs the IR permits for every typed state. SystemC and Verilog rely on the environment to supply legal values.
3. For every accepted pair, its outputs and next state match every field of the IR transition.

The check first rules out contradictory assumptions. It includes unreachable typed states. A difference on such a state is a mismatch in the interface contract, even if it never appears on a trace from reset. Starting from equal reset states, each step preserves equality and produces the same observations. This induction argument extends the result to all legal traces if the entire persistent state passes through the interface. It does not cover out-of-domain values, resource exhaustion, scheduling, I/O, concurrency or undocumented side effects.

### Python

`prove-python` reads the actual Python AST without executing the module. The checker recognizes the generated function layout, concrete input maps, field access, type and range checks, local expressions, conditional rejection, and dictionary results. It models Booleans and choice strings separately from integers. Signed bit vectors grow to hold intermediate results, including negative values produced by subtraction, until the Python code explicitly masks or narrows them. A missing truncation can therefore produce a counterexample. Unsupported syntax such as imports, decorators, mutation and arbitrary calls is rejected.

The solver asks whether any typed input and state violate an obligation. Replay the exported query with `z3 build/OneWordBuffer_python.smt2`. An `unsat` answer discharges the mismatch query. A `sat` answer identifies a difference. The Python subset interpreter, CPython's parser, the IR encoding and Z3 remain trusted. The result assumes standard builtins, ordinary dictionaries and the declared primitive types. It does not certify arbitrary Python programs or Python bytecode.

### C

`prove-c` builds a [CBMC](https://www.cprover.org/cbmc/) harness from the IR. The reference arithmetic uses CBMC bit vectors with explicit narrowing after operations. The candidate C source uses an independent representation with native unsigned arithmetic and 32-bit limbs. Symbolic state and inputs are unconstrained except for type domains. The harness compares reset, rejection, outputs and next state with valid destination pointers. Its assertions also run alongside CBMC's bounds, pointer, shift and signed-overflow checks.

Run the saved harness from the output directory with the matching header and implementation. The harness uses CBMC extensions, so use CBMC for this file.

```sh
cd build
cbmc OneWordBuffer.c OneWordBuffer_proof.c --c11 --unwind 257 --unwinding-assertions --z3
```

On macOS the Plainstep driver puts the system developer tools first for preprocessing. If a direct CBMC replay picks up a different Clang installation, prefix the command with `PATH="/usr/bin:/bin:$PATH"` to match the driver.

Plainstep selects the Z3 backend when the executable is available and otherwise uses CBMC's default solver. A loop bound here concerns the internal computation of one step. It is independent of the number of steps the system can take. [Unwinding assertions](https://model-checking.github.io/cbmc-training/faq/loop-unwinding.html) must succeed. A timeout or insufficient unwinding yields `UNKNOWN`. No passing result is reported if the expected assertions are missing.

Supply a trusted, self-contained C file implementing the generated header. The contract assumes normal return, no extra assumptions or verification directives, no hidden mutable state and no outside effects. The check covers the generated library interface on CBMC's selected C machine model. The separate stdin runner, an optimizing C compiler, and the deployed binary remain outside this theorem. Use `compare-c` as a complementary check on compiled behavior.

### SystemC

`prove-systemc` reads the supplied C++ header without executing it. The [checker](../plainstep/prove_systemc.py) recognizes the generated module layout, typed ports, method registration, sensitivity lists, rising edge, synchronous reset and register writes. It rejects additional code, missing writes, unsupported operations and changes to this scheduling structure. The combinational method consists of typed local values and explicit signal writes. The checker interprets those expressions independently of the emitter, with unsigned fixed-width arithmetic and truncation at each assignment.

Z3 searches for a differing reset value, output or next-state field over all typed states and legal input values. The reset branch must write constants, so its values are independent of the old state and inputs. Replay the mismatch query with `z3 build/ApbMaster.systemc.smt2` after a verified SystemC build. A different sensitivity list fails the structural check before the solver runs.

This proof assumes the [settled signal contract](integration.md#systemc) and the stated semantics of `bool` and `sc_biguint`. The parser, symbolic encoding, Z3 and those assumptions are trusted. The theorem excludes preprocessing in a larger program, arbitrary C++, the compiler, the actual event scheduler, HLS and physical timing. [Run the testbench](dv.md) to check a concrete executable and its port bindings on specific traces.

## Recheck the evidence

```sh
plainstep prove examples/counter/src/counter.english --depth 12 --strict \
  --smt2 build/VisitorCounter.smt2 --traces build/visitor-counter
z3 build/VisitorCounter.smt2
plainstep run examples/counter/src/counter.english build/visitor-counter/goal-08.jsonl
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
