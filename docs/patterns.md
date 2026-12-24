# Define a vocabulary for a project

Suppose a team wants to write “Allow eight visits for each customer.” The team has to decide whether the eighth visit is allowed, when the count is sampled and what happens when the limit is zero. A **pattern** names the questions that callers must answer and supplies the ordinary Plainstep rules that follow from those answers.

The pattern lives with the project. The compiler reads it as data. There is no Python extension to install or backend to modify. A reviewer can inspect the pattern, the full English expansion, the typed IR, and the proof results separately.

## A behavior in two files

Save this as `visits.english`. The caller supplies the limit and the width of the count. The final requirement fixes a concrete boundary case independently of the pattern.

```english
This specification describes an admission policy.
Use "rules.english" for this behavior.
Allow eight visits for each customer.
The visit count uses four bits.
Whenever the customer visit count is eight, require not (the visit is allowed).
```

Save this as `rules.english` in the same directory. The caller supplies a count of prior visits per customer. The policy checks one call and keeps no database.

```english
This pattern defines behavior.
Read "Allow {limit:1..20} visits for each {role:name}".
Read "The visit count uses {width:1..16} bits".
The expansion follows.
Check {bits(limit) <= width} or report "limit does not fit".
The system observes the {role} visit count as {word(width)}.
The system reports whether the visit is allowed.
The visit is allowed exactly when the {role} visit count is less than {limit}.
Require (the visit is allowed) is (the {role} visit count is at most {limit - 1}).
```

```sh
plainstep expand visits.english > closed.english
plainstep check visits.english --strict
plainstep compile visits.english --target python --verified --challenge -o build
```

The first command produces a standalone document. Keep the short source with the pattern to change parameters. Use the closed version to reproduce the resulting transition rules without looking up dependencies.

## How a pattern interprets a sentence

A behavior pattern starts with `This pattern defines behavior.` Its header describes a local grammar. The `Use` sentence belongs immediately after the title and optional purpose.

| Header | Meaning |
| --- | --- |
| `Read "Allow {limit:1..20} visits".` | Consume one sentence in order. Reject missing text, misspelled literals and values outside the interval. |
| `Read "Count every {item:name}".` followed by `Read "Report each {item}".` | Bind a name and require the same term in the second sentence. |
| `Accept "Keep the previous value" as hold.` | Set a Boolean flag. Absence means false. Repetition is an error. |
| `Collect actions from "Add {amount:number}" as increment.` | Append a record to `actions`. The record has `amount` and `kind`, here `increment`. Multiple forms can populate one ordered list. |

After the required `Read` sentences, a caller can supply optional sentences, collected records, ordinary claims and interfaces. Unmatched sentences and overlapping forms fail. A single form must also admit only one way to divide its fields. For example, `Route {origin:phrase} to {destination:phrase}` rejects “Route mail to sales to support.” A narrower field type such as `name` or more specific wording can remove the ambiguity. The grammar matches whole sentences without their final periods. Literal `[s]` permits a plural suffix.

| Field type | Accepted value |
| --- | --- |
| `name`, `phrase` | One word or hyphenated name, or a checked multiword phrase respectively. |
| `names` | A list of distinct names ending with `and`. Order is preserved. |
| `number`, `lo..hi` | A nonnegative integer fitting 256 bits, or one in the specified inclusive bounds. Ordinary number words are accepted. |
| `expression` | Text made from words, digits, parentheses, hyphens, commas and spaces. When used in a generated equation, the normal expression parser checks its meaning and type. |

## How to write the expansion

`The expansion follows.` separates the grammar from the implementation. Use ordinary English sentences with optional `{...}` slots. A slot supplies one number or phrase. It cannot insert another sentence. Examples of finite expansion controls follow.

```english
Let indices be {range(len(items))}.
For each i in {indices}.
    If {i == 0}.
        The system reports whether {items[i]} is first.
    Otherwise.
        The system reports whether {items[i]} is waiting.
    End if.
End for.
```

`Let` creates a local value. `Check {condition} or report "message".` rejects a configuration during expansion. `If` and `For each` operate on parameters while compiling. For conditions on live inputs or old state use ordinary `When` and `Otherwise` sentences inside the expansion. Each iteration gets its own local names.

Expressions in braces use a restricted, data-only syntax. Names and record fields, integers, quoted strings, lists, indexing, slices, comparisons, `in`, `and`, `or`, `not`, conditional expressions, integer arithmetic and list concatenation are supported. A list comprehension may have one iterator and optional filters. Use single quotes for literal strings inside braces. Expression calls are limited to the following operations.

| Operation | Result |
| --- | --- |
| `range(n)`, `range(lo, hi)`, `reverse(xs)` | Finite index sequences with an exclusive upper bound, or a reversed sequence. |
| `len`, `min`, `max`, `distinct` | Size, extrema and distinctness. |
| `bits(n)`, `word(n)` | The bit length of a number, or the English description of an unsigned type. |
| `ordinal(i)` | `first` through `eighth`, starting at index zero. |
| `text(n)`, `join(' or ', xs)`, `list_of(xs, 'and')` | Decimal text, joined phrases, or an English list with a final conjunction. |

The compiler interprets a restricted expression tree. Imported functions, Python method calls, file operations and arbitrary code execution are unavailable. A range holds at most 4,096 elements. Each expansion has a work budget of 200,000 expression and statement visits and an output budget of two million characters. Large descriptions can hit parsing, solver or backend limits before those bounds.

## Define a connection

A pattern can emit ordinary wires, exposures, assertions, and entire component definitions. A binding can be singular or plural on either side. For example, a signal copier can deliver one source value to any number of consumers.

```english
This pattern connects one producer to many consumers.
The expansion follows.
For each c in {consumers}.
    Connect the outgoing word of the {producer} to the incoming word of the {c}.
End for.
Check the connections with arbitrary outputs from {producer}.
For each c in {consumers}.
    Require [incoming word of the {c}] is [outgoing word of the {producer}].
End for.
End of connection checks.
```

Save this pattern as `patterns/copy.english` relative to the system. Given the named instances and a group of three receivers, the caller writes `Connect the source to all three receivers through a copy.` An explicit `Use "links/copy.english" as the copy pattern.` selects another file. Implicit lookup resolves a unique normalized name under the caller's `patterns/` directory. All paths stay inside the root project. Neither lookup uses a built-in component library.

- `This pattern connects many senders to one collector.` and `This pattern connects many senders to many receivers.` work the same way. Use `Connect all three producers to the sink through a reduction.` or `Connect all three producers to all two sinks through a reduction.` The pattern defines the operation, including any arbitration or buffering. A direct wire always has one driver.
- `By default, each consumer is a worker.` gives the component type for a grouped declaration. Explicit definitions under the role name take precedence. A `Treat` group may contain different types.
- `Call the connection bridge by default.` sets `{link}`. A caller can append `called east-bridge` after the pattern name. `{system}` comes from the system title. Use the combination to give generated definitions unique names.
- `Let width be the width of "payload" of the producer.` checks for an unsigned port. `Let classes be the choices of "class" of the producer.` reads a named choice list. `of each producer` requires matching types. `inputs`, `outputs` and `interfaces` map participant names to lists of normalized identifiers.
- `Each consumer needs the data interface carrying valid and payload.` checks the exact pin set. Individual wires and bundles still enforce types and directions.
- `Each consumer needs a disjoint range of numbers within "index" of the producer.` accepts one inclusive `Assign west numbers 20 through 39.` per member. Endpoints may be decimal, number words or hexadecimal. The compiler rejects duplicates, overlaps, reversed ranges, omissions and overflow. The expansion receives `first[name]`, `last[name]`, `span[name]` equal to last minus first, and `has_gaps`. One pattern invocation consumes one family of ranges.
- `The caller must state "Unmapped requests must fail".` requires the exact sentence once. Its semantics come from the equations and checks in the pattern. Review both before trusting the wording.

## What the proof covers

Generated rules pass through the same type checker and proof engine as handwritten rules. A successful proof establishes the claims for the selected parameters. It does not certify every possible pattern invocation. A mistaken policy can generate mutually consistent logic and checks. Add independent caller requirements, compare an alternative implementation, and inspect the boundary traces.

The [connection checks](composition.md#verify-the-connections-independently) can expose a wiring error even when the chosen devices never exercise it. Verified builds record the SHA-256 digest of each pattern and imported component and recheck those dependencies before publishing.

## Working examples and migration

| Short specification | Local definition | What to review |
| --- | --- | --- |
| [Ticket counts](../examples/ticket_routing/src/ticket_counts.english) | [Count by queue](../examples/ticket_routing/src/patterns/count_by_queue.english) | A named choice drives exactly one counter. |
| [Four peripheral windows](../examples/apb/src/APB_minimal.english) | [Interconnect](../examples/apb/src/patterns/APB_interconnect.english) | Routing, offsets, independent endpoint checks and error behavior. |
| [Accumulator](../examples/pipeline/src/accumulator.english) | [Staged execution](../examples/pipeline/src/patterns/staged_execution.english) | Registers, simultaneous updates, stalls and flushing. |
| [Dual fetch](../examples/dual_fetch/src/dual_fetch.english) | [Ordered stream](../examples/dual_fetch/src/patterns/ordered_stream.english) | Retained items, first gap, backpressure and redirect. |

Older short architecture sources need the `Use "patterns/staged_execution.english" for this behavior.` or `Use "patterns/ordered_stream.english" for this behavior.` sentence and the corresponding pattern file. Existing closed expansions need no migration. The project examples already include the references. In Python use `load(path)`, or `compile_document(source, base_dir=project_directory)` for in-memory text.
