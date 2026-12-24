# Writing controlled English

For an ordered stream or pipeline, start with the [architecture examples](architecture.md). To leave decisions to the compiler, see [controller synthesis](synthesis.md). For a general state machine, separate five questions. What can the environment choose? What does the system remember? What is observable now? What changes next? What must hold even if somebody implements the rules differently?

Plainstep binds **whole phrases** to typed symbols. The compiler recognizes a fixed sentence grammar and a vocabulary you introduce in the spec. It does no statistical interpretation. Every sentence except the title and optional purpose contributes behavior, an assumption, a claim or a request for an example.

## 1. Name the system

```text
This specification describes a visitor counter.
Its purpose is to count visitors in a room with space for ten people.
```

Start with a title. A composition beginning directly with `The system contains` gets the default title `ConnectedSystem`. Give reusable modules distinct titles. The purpose is an optional single sentence immediately after the title. Only the purpose may contain free prose. A period ends a sentence. A sentence can span lines. Letter case and repeated whitespace are insignificant for matching terms. A `#` starts a comment through the end of the line.

Use words joined by spaces or hyphens for names. Repeat the same phrase including its article. “The incoming word” and “an incoming word” are distinct wording and cannot be declared as two values with the same normalized name. Pronouns have no implicit referent. Avoid the operator words `and`, `or`, `not`, `plus`, `minus`, `times`, `equals`, `exactly` and `must` in names.

## Choose the level of detail

After the title and optional purpose, write a composition, ordinary declarations and rules, or a reference to a [project-defined behavior pattern](patterns.md). Explicit definitions and decisions left to the solver can coexist. Run `plainstep expand FILE` to see the complete deterministic rules or save them as another compilable document. Run `plainstep explain FILE` for the typed model's interpretation. Both commands leave the source intact.

### Composing components

`Include "buffer.english" as the buffer.` makes a component available in this document. `The system contains a buffer called upstream.` creates one instance. Add another instance, `Connect` their ports, and `Expose` the signals seen by the caller. `Both components share the same clock and reset.` declares one synchronous domain. See [two buffers](../examples/buffer/src/two_buffers.english) and [the full composition grammar and examples](composition.md).

Use `plainstep tree FILE --wires` to inspect directions. Run `plainstep check FILE` while writing to catch wiring, safety and ambiguity problems. A quoted path preserves its spelling and may contain periods. A quoted endpoint names an existing phrase, such as `"the sender can proceed"`.

### Ordered streams

The example opts into its vocabulary with `Use "patterns/ordered_stream.english" for this behavior.` The [pattern](../examples/dual_fetch/src/patterns/ordered_stream.english) supplies the following conventions.

Use [dual fetch](../examples/dual_fetch/src/dual_fetch.english) as a starting point. Its seven sentences specify the fetch limit, handling of gaps, item width, address range, buffering, delivery order and redirect policy. Keep the sentence order. You can rename the items and consumer. Use single words or hyphenated names, with plurals formed by adding `s`. For example, a stream can deliver samples to playback.

Fetch and delivery widths can differ. Each ranges from one to four items per cycle. A buffer holds one to eight items and must fit one complete batch in either direction. Word and address widths range from 1 to 256 bits. There must be more distinct addresses than buffer entries so that pointer distance uniquely represents occupancy. Addresses wrap.

One cycle consumes as many of the oldest buffered items as the consumer accepts. Its capacity is a choice starting at `blocked` (zero), followed by `single`, `double`, `triple` and `quadruple` up to the configured limit. In the same cycle, the fetch unit fills available space from consecutive ready ports in order. The new items appear next cycle. A redirect takes priority over all transfers, clears the buffer and restarts at the supplied target.

### Pipelines

The example selects `Use "patterns/staged_execution.english" for this behavior.` The [pattern](../examples/pipeline/src/patterns/staged_execution.english) defines the following scheduling policy.

Use the [accumulator CPU](../examples/pipeline/src/accumulator.english) to specify a sequence of at least two distinct stages. The first stage reads an externally supplied item at the current address. Each subsequent stage receives the preceding stage's item on an advancing edge. All occupied stages work concurrently. A stall holds the entire pipeline, including its address and architectural quantities. Reset starts with no pending items.

An `If` rule acts on the item in the final stage. Up to eight effects may add, subtract, set a quantity or jump to a constant address. Every right-hand side reads the same old state. An unmatched quantity holds its value. A jump requires the explicit sentence “A taken jump discards all younger instructions.” A taken jump empties the younger stages and restarts fetching at the target. The compiler generates a failed proof obligation if two effects can write one quantity on the same step. Check the proof before relying on a policy.

### Independent review

Both forms accept additional requirements and example requests. The HTML review labels author and compiler checks separately. A generated check can detect an inconsistent implementation of a policy. An independent claim, expected trace or second model can reveal a mistaken policy. See [the review walkthrough](architecture.md) for a concrete example.

## 2. Introduce observations, memory and results

| Sentence beginning | Meaning |
| --- | --- |
| The system observes ... | The caller supplies this input on every step. |
| The system remembers ... | This is state. Give its initial value immediately afterward. |
| The system reports ... | This is an output. Define it exactly once. |
| The system chooses ... | Leave the current output open for synthesis. |
| The system decides whether ... | Leave a Boolean output open for synthesis. |
| The system controls ... | Give the initial value immediately afterward. The solver chooses the next value. |

An open decision cannot also have an explicit definition or update. A synthesis document needs at least one hard check. The same types apply to authored and synthesized behavior.

There are three forms of value.

**Facts** have a true and a false value.

```text
The system observes whether a pulse arrives.
The system observes whether the receiver is ready.
The system remembers whether the buffer is full or empty.
Initially, the buffer is empty.
The system reports whether a word is available.
```

A fact like “a pulse arrives” is an indivisible name. For a fact shaped like “the receiver is ready”, you can also say “the receiver is not ready”. A declaration ending in “full or empty” introduces exact opposites. “The buffer is empty” and “the buffer is not full” both mean the positive fact is false. A remembered fact requires the form *subject is property*. Its subject identifies the state in update sentences.

The fact “the sender can proceed” also permits “the sender cannot proceed”. Use “the sender must be able to proceed” or “the sender must not be able to proceed” as obligations about that fact.

**Numbers** are unsigned with an explicit width of 1 to 256 bits.

```text
The system observes the incoming word as an eight-bit unsigned number.
The system remembers the stored word as an eight-bit unsigned number.
Initially, the stored word is zero.
The system reports the outgoing word as an eight-bit unsigned number.
```

Use decimal digits or the English names zero through ninety-nine. Hyphenate compound names such as “twenty-one”. A four-bit unsigned number has values 0 through 15. Arithmetic wraps at the operand width, including intermediate results. A literal must fit its inferred width. Comparisons require matching types. A bare comparison between two unsized literals has no width and is rejected.

**Choices** name two or more possible values.

```text
The system remembers the phase, which can be idle, walking, or clearing.
Initially, the phase is idle.
```

Each list defines a distinct type. The alternatives must have unique names in the document. They are encoded in declaration order starting at zero. A choice can be tested for equality or inequality. Arithmetic and ordering on choices are rejected.

## 3. Define the current results

```text
A word is available exactly when the buffer is full.
The outgoing word equals the stored word.
A word is delivered exactly when a word is available and the receiver is ready.
```

Use “exactly when” for a fact and “equals” for a reported number or choice. A new fact introduced with “exactly when” is a local definition. Use terms after introducing them. The compiler checks all definitions for combinational cycles. The definition of a local fact must evaluate to a Boolean.

Conditions support the following operations.

| Form | Meaning |
| --- | --- |
| A and B, A or B | Conjunction, inclusive disjunction |
| not (A) | Negation of a complete condition |
| A is B, A equals B, A is equal to B | Equality |
| A is not B, A differs from B, A is not equal to B | Inequality |
| A is less than B, A is greater than B | Strict comparison |
| A is at most B, A is at least B | Inclusive comparison |
| A plus B, A minus B, A times B | Fixed-width arithmetic |

Multiplication binds more tightly than addition and subtraction. Arithmetic binds more tightly than comparisons. Comparisons bind more tightly than conjunction or disjunction. Group mixed “and” and “or” with parentheses. For example, write “(the buffer is empty or the receiver is ready) and the sender is offering a word”. Split chained comparisons into two complete comparisons.

For an ordered set of cases, introduce a declared output with `Report ... as follows.` The first matching condition wins. Include an unconditional last branch. An output with a single constant rule can use `Always report ...`. This form also appears in synthesized expansions.

```
Report the service as follows.
When (the weight in grams is at most 2000) and express delivery is requested, report express.
Otherwise, when (the weight in grams is greater than 30000), report pickup.
Otherwise, report ground.
```

For a fact write `Report whether a light is on as follows.` and use `report yes` or `report no`. Numeric and enumeration outputs accept expressions of the declared type.

## 4. Specify the transition

```text
When a word is received, the buffer becomes full.
Otherwise, when a word is delivered, the buffer becomes empty.
Otherwise, the buffer stays the same.

When a word is received, the stored word becomes the incoming word.
Otherwise, the stored word stays the same.
```

Read the first group from top to bottom. The first matching condition wins. If a word is delivered and a replacement is received, the buffer remains full. The second group stores the replacement in the same step. Both groups read the old state and the same inputs. Their order in the file does not affect the result.

Each remembered subject needs exactly one complete group. End conditional groups with “Otherwise,”. For unconditional behavior write “At every step, the count increases by one.” Allowed actions are *becomes a value*, *increases by a value*, *decreases by a value* and *stays the same*. A Boolean can become a declared property or its negation. Becoming a value means having that value after the step, even if it was already so.

## 5. Write checks separately

```text
Assume that if a visitor is entering, a visitor is not leaving.
At all times, the number of visitors must be at most ten.
Whenever a visitor is entering and space is available, the number of visitors must increase by one.
Whenever the button is pressed and the phase is idle, the walk light must be on within one step.
Show an example where a visitor is leaving and the number of visitors is ten.
```

These are independent sentence examples from different systems.

- **Assume that** constrains only inputs. “Assume that if A, B” has the logical meaning “not A or B”. Assumptions also restrict implementation comparisons. Avoid excluding precisely the case you want to check.
- **At all times,** introduces a state invariant, checked at reset and after each step. It may reference derived values only if they depend exclusively on state and constants.
- **Whenever A,** requires an obligation each time A holds. A plain obligation without “Whenever” applies on every transition. “It must be true that A” checks any Boolean condition.
- **Require A.** checks a Boolean condition. You can also write `Whenever A, require B.` or `Whenever A, require B within two steps.`
- **A only when B.** requires B whenever A holds. For example, “An item is accepted only when an item is valid” still allows rejecting a valid item.
- **Within N steps** ends a conditional obligation about observable values. A response at the triggering step or any of the following N steps suffices. N ranges from 1 to 65,535. Use “one step” or “two steps”. A response satisfies every currently pending trigger of that requirement.
- **Show an example where** asks for a concrete reachable case. It does not assert that all executions contain that case.

| Obligation | Checked when |
| --- | --- |
| The light must be on. | Now |
| The light must not be on. | Now |
| The reading must equal the count. | Now |
| The reading must differ from the previous reading. | Now, if “the previous reading” is explicitly declared |
| The count must not exceed ten. | Now |
| The light must become dark. | After this update |
| The status must not become published. | After this update |
| The count must increase by one. | Next value compared with current value plus one |
| The count must decrease by one. | Next value compared with current value minus one |
| The count must stay the same. | Current and next values compared |

“Must be” also accepts the numeric comparisons above. “Must become” and other next-state obligations cannot be combined with “within” or a state invariant. A deadline checks future observations. A next-state obligation compares the two sides of a single transition.

## 6. Rank the safe alternatives

```
Whenever express delivery is requested, prefer that the service is express.
Prefer that the service is ground.
```

Preferences apply in sentence order after accounting for all hard requirements and future safety. A condition on a preference can read current state and external inputs. It cannot depend on a decision taken on this step. The preferred expression must depend on a decision. `Prefer that the display becomes dark.` and `Prefer that the display stays the same.` refer to the next display state. `Maximize the issue count.` and `Minimize the cost.` rank unsigned quantities on this step.

If all preferences tie, the first differing decision in declaration order settles it. False, smaller numbers and earlier named alternatives come first. `plainstep synthesize FILE` prints an example of any remaining tie. Use `--no-ties` with `synthesize` or `compile` to require an explicit resolution.

## 7. State a rule once for a group

```
Treat the parser, the renderer, and the indexer as workers.
For each worker, the system observes whether that worker is ready.
For each worker, the system decides whether that worker is running.
For each worker, that worker is running only when that worker is ready.
At most two workers may be running.
```

`Treat` introduces two to eight distinct subjects and a single-word role with a regular plural ending in `s`. Use `that worker` inside a `For each worker,` sentence. The expansion substitutes each named subject in list order. This order matters for preferences. A group body must be a single complete sentence. Nested groups and multi-sentence blocks are excluded.

`At most N workers may be running.` sets a ceiling. `At least N workers must be running.` sets a floor. `Exactly N workers must be running.` sets both. A count from zero through the group size is allowed. Use the singular for one. A guard such as `Whenever all workers are ready, exactly two workers must be running.` can limit a rule to an explicitly defined condition. In that sentence “all workers are ready” is a named fact with a definition in the [equal-share example](../examples/equal_share/src/equal_share.english).

## Sentence patterns

The [full EBNF grammar](plainstep.ebnf) gives the sentence forms, expression precedence and vocabulary rules. The [English parser](../plainstep/english.py) handles deterministic rules, the [group expander](../plainstep/groups.py) instantiates named subjects and the [contract parser](../plainstep/contract.py) binds decisions and priorities.

Angle brackets denote vocabulary or expressions. Square brackets mark an optional part. An asterisk means zero or more repetitions. The enclosing punctuation is part of the sentence.

```text
document     = This specification describes <name>.
               [Its purpose is <prose>.]
               <sentence>*

declaration  = The system <observes | remembers | reports | chooses | controls> <item>.
             | The system decides whether <fact>.
item         = whether <fact> [or <opposite>]
             | <noun> as <a | an> <width>-bit unsigned number
             | <noun>, which can be <choice list>
initial      = Initially, <subject> is <literal or property>.
definition   = <fact> exactly when <condition>.
             | <noun> equals <expression>.

transition   = At every step, <action>.
             | When <condition>, <action>.
               [Otherwise, when <condition>, <action>.]*
               Otherwise, <action>.

claim        = Assume that <condition>.
             | Assume that if <condition>, <condition>.
             | At all times, <obligation>.
             | Whenever <condition>, <obligation> [within <N> <step | steps>].
             | <obligation>.
             | <condition> only when <condition>.
             | Require <condition>.
             | It must be true that <condition>.
             | Show an example where <condition>.

preference   = [Whenever <condition>,] prefer that <condition or next-state preference>.
             | <Maximize | Minimize> <unsigned expression>.
```

Run `plainstep explain FILE` after editing. Compare the normalized conditions and next values with the story you had in mind before reading the proof result.
