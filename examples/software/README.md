# Two software services

Both services process one request per call. The caller supplies inputs and retains the returned state. Running the examples needs Python and, for the C programs, a C11 compiler called `cc`. None of these commands needs a hardware simulator.

From the repository root, run either version.

```sh
uv run python -m examples.software.demo
uv run python -m examples.software.demo --counts
```

The [demo](demo.py) builds both implementations in a temporary directory, runs them against the supplied requests, and compares each response and next state to the reference model. Add `--python-only` to either command to run without a C compiler.

## 1. Route a support ticket

The [ticket router](ticket_routing.english) has no persistent state. It chooses one team per ticket. The [eight cases](ticket_routing.jsonl) exhaust the possible combinations of three flags.

| The customer reports | Queue |
| --- | --- |
| An outage, with or without other issues | Incident response |
| An account issue, possibly with an invoice question | Account support |
| An invoice question alone | Billing |
| None of those | General support |

The preferences matter. An invoice makes billing eligible, but eligibility alone also leaves general support available. The last command deliberately reports a gap with exit status 1.

```sh
spec=examples/software/ticket_routing.english
uv run plainstep expand "$spec"
uv run plainstep check "$spec" --strict
uv run plainstep challenge "$spec" --requirements-only
```

The [closed expansion](../expanded/ticket_routing.english) implements the selected queue and retains the hard requirements. Its behavior is identical. A uniqueness challenge on that expansion considers only the hard requirements because the preference declarations are in the original source. Use the original for a policy audit. Use `plainstep prove examples/expanded/ticket_routing.english --strict` to replay the safety claims and witnesses.

### Connect the classifier to counters

The [support desk](ticket_counts.english) adds four independent [counters](ticket_counter.english). The [connection pattern](patterns/count_by_queue.english) reads the names of the four possible queues and pairs them with the counters in declaration order. It checks every possible returned queue independently of the classifier. Each counter stops increasing at 65,535. Caller-visible totals are sampled before the current ticket is counted.

```sh
uv run plainstep tree examples/software/ticket_counts.english --wires
uv run plainstep run examples/software/ticket_counts.english examples/software/ticket_counts.jsonl
```

After the [eight requests](ticket_counts.jsonl), the counts are 4 incidents, 2 account issues, 1 invoice and 1 other.

## 2. Book or cancel a room

The [room booking service](room_booking.english) records the owner of one room. Guest numbers range from 1 to 255. Zero represents no owner and is rejected as a guest number. A legitimate request from a different guest is processed and declined. A repeated booking from the owner succeeds without changing the reservation. Only the owner can cancel.

```sh
spec=examples/software/room_booking.english
uv run plainstep run "$spec" examples/software/room_booking.jsonl
uv run plainstep compile "$spec" --target python --verified --challenge -o build/booking/python
uv run plainstep compile "$spec" --target c --verified --challenge -o build/booking/c
```

The Python proof uses Z3. The C proof needs CBMC. Omit `--verified --challenge` for code generation without target proofs. The commands keep both proof manifests in separate directories.

### Call the generated Python

```sh
PYTHONPATH=build/booking/python python3 - <<'PY'
from RoomBookingService import initial, step

state = initial()
for action, guest in [("book", 17), ("cancel", 42), ("cancel", 17)]:
    reply, state = step(state, {"action": action, "guest_number": guest})
    print(action, guest, reply["request_succeeds"], state["owner"])
PY
```

The printed owner is 17, then 17, then 0. The `room_is_free` response refers to the room before the call. The next state records the effect of the current request.

### Run the generated C program

The command-line adapter accepts one row per call. The first field is the action, with `0` for book and `1` for cancel. The second field is the guest number. The generated header also exposes named constants and the typed `ps_RoomBookingService_step` function for direct integration.

```sh
cc -std=c11 build/booking/c/RoomBookingService.c build/booking/c/RoomBookingService_main.c \
  -o build/booking/booking
printf '0 17\n1 42\n1 17\n' | build/booking/booking
```

The [full trace](room_booking.jsonl) also tests booking an occupied room, cancelling an empty room and transferring the room to another guest. The example has one room and sequential requests. Authentication, persistence, concurrency and transactions across processes belong to an integrating application.
