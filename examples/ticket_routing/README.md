# Route a support ticket

The [ticket router](src/ticket_routing.english) has no persistent state. It chooses one team per ticket. The [eight cases](src/ticket_routing.jsonl) exhaust the possible combinations of three flags.

| The customer reports | Queue |
| --- | --- |
| An outage, with or without other issues | Incident response |
| An account issue, possibly with an invoice question | Account support |
| An invoice question alone | Billing |
| None of those | General support |

The preferences matter. An invoice makes billing eligible, but eligibility alone also leaves general support available. The last command deliberately reports a gap with exit status 1.

```sh
spec=examples/ticket_routing/src/ticket_routing.english
uv run plainstep expand "$spec"
uv run plainstep check "$spec" --strict
uv run plainstep challenge "$spec" --requirements-only
```

The [closed expansion](output/ticket_routing.expanded.english) implements the selected queue and retains the hard requirements. Its behavior is identical. A uniqueness challenge on that expansion considers only the hard requirements because the preference declarations are in the original source. Use the original for a policy audit. Use `plainstep prove examples/ticket_routing/output/ticket_routing.expanded.english --strict` to replay the safety claims and witnesses.

## Connect the classifier to counters

The [support desk](src/ticket_counts.english) adds four independent [counters](src/ticket_counter.english). The [connection pattern](src/patterns/count_by_queue.english) reads the names of the four possible queues and pairs them with the counters in declaration order. It checks every possible returned queue independently of the classifier. Each counter stops increasing at 65,535. Caller-visible totals are sampled before the current ticket is counted.

```sh
uv run plainstep tree examples/ticket_routing/src/ticket_counts.english --wires
uv run plainstep run examples/ticket_routing/src/ticket_counts.english examples/ticket_routing/src/ticket_counts.jsonl
```

After the [eight requests](src/ticket_counts.jsonl), the counts are 4 incidents, 2 account issues, 1 invoice and 1 other.

Compare [the router in Python](output/TicketRouter.py) and [C](output/TicketRouter.c) with [the connected desk in Python](output/SupportDesk.py).

## Run both software examples

The [demo](../../tools/run_software.py) builds the ticket router and [room booking service](../room_booking/) in a temporary directory. It compares each response and next state with the Plainstep model. Run it from the repository root. The second command includes the four counters.

```sh
uv run python -m tools.run_software
uv run python -m tools.run_software --counts
```

The demo uses Python and a C11 compiler called `cc`. Add `--python-only` to either command to run without a C compiler.
