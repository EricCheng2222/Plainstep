# Book or cancel a room

The [room booking service](src/room_booking.english) records the owner of one room. Guest numbers range from 1 to 255. Zero represents no owner and is rejected as a guest number. A legitimate request from a different guest is processed and declined. A repeated booking from the owner succeeds without changing the reservation. Only the owner can cancel.

You can call the [generated Python](output/RoomBookingService.py) or [C library](output/RoomBookingService.c) directly. To regenerate and verify both, run these commands from the repository root.

```sh
spec=examples/room_booking/src/room_booking.english
uv run plainstep run "$spec" examples/room_booking/src/room_booking.jsonl
uv run plainstep compile "$spec" --target python --verified --challenge -o build/booking/python
uv run plainstep compile "$spec" --target c --verified --challenge -o build/booking/c
```

The Python proof uses Z3. The C proof needs CBMC. Omit `--verified --challenge` for code generation without target proofs. The commands keep both proof manifests in separate directories.

## Call the generated Python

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

## Run the generated C program

The command-line adapter accepts one row per call. The first field is the action, with `0` for book and `1` for cancel. The second field is the guest number. The generated header also exposes named constants and the typed `ps_RoomBookingService_step` function for direct integration.

```sh
cc -std=c11 build/booking/c/RoomBookingService.c build/booking/c/RoomBookingService_main.c \
  -o build/booking/booking
printf '0 17\n1 42\n1 17\n' | build/booking/booking
```

The [full trace](src/room_booking.jsonl) also tests booking an occupied room, cancelling an empty room and transferring the room to another guest. The example has one room and sequential requests. Authentication, persistence, concurrency and transactions across processes belong to an integrating application.

For a comparison with a stateless decision, run the [ticket routing demo](../ticket_routing/README.md#run-both-software-examples). It also runs all eight booking requests.
