# Writing controlled English

Start by separating five questions. What can the environment choose? What does the system remember? What is observable now? What changes next? What must hold even if somebody implements the rules differently?

Plainstep binds **whole phrases** to typed symbols. The compiler recognizes a fixed sentence grammar and a vocabulary you introduce in the spec. It does no statistical interpretation. Every sentence except the title and optional purpose contributes behavior, an assumption, a claim or a request for an example.

## 1. Name the system

```text
This specification describes a visitor counter.
Its purpose is to count visitors in a room with space for ten people.
```

The title is required. The purpose is an optional single sentence immediately after it. Only the purpose may contain free prose. A period ends a sentence. A sentence can span lines. Letter case and repeated whitespace are insignificant for matching terms. A `#` starts a comment through the end of the line.

Use words joined by spaces or hyphens for names. Repeat the same phrase including its article. “The incoming word” and “an incoming word” are distinct wording and cannot be declared as two values with the same normalized name. Pronouns have no implicit referent. Avoid the operator words `and`, `or`, `not`, `plus`, `minus`, `times`, `equals`, `exactly` and `must` in names.

## 2. Introduce observations, memory and results

| Sentence beginning | Meaning |
| --- | --- |
| The system observes ... | The caller supplies this input on every step. |
| The system remembers ... | This is state. Give its initial value immediately afterward. |
| The system reports ... | This is an output. Define it exactly once. |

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
| A is B, A equals B, A is equal to B | Equality |
| A is not B, A differs from B, A is not equal to B | Inequality |
| A is less than B, A is greater than B | Strict comparison |
| A is at most B, A is at least B | Inclusive comparison |
| A plus B, A minus B, A times B | Fixed-width arithmetic |

Multiplication binds more tightly than addition and subtraction. Arithmetic binds more tightly than comparisons. Comparisons bind more tightly than conjunction or disjunction. Group mixed “and” and “or” with parentheses. For example, write “(the buffer is empty or the receiver is ready) and the sender is offering a word”. Split chained comparisons into two complete comparisons.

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

## Sentence patterns

The [full EBNF grammar](plainstep.ebnf) gives the sentence forms, expression precedence, and vocabulary rules. The [English parser](../plainstep/english.py) implements these forms directly.

Angle brackets denote vocabulary or expressions. Square brackets mark an optional part. An asterisk means zero or more repetitions. The enclosing punctuation is part of the sentence.

```text
document     = This specification describes <name>.
               [Its purpose is <prose>.]
               <sentence>*

declaration  = The system <observes | remembers | reports> <item>.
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
             | It must be true that <condition>.
             | Show an example where <condition>.
```

Run `plainstep explain FILE` after editing. Compare the normalized conditions and next values with the story you had in mind before reading the proof result.
