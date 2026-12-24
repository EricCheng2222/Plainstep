"""Regenerate the directed test vectors with an independent cycle-level scoreboard."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORTS = ["north", "east", "south", "west"]


def write(name, frames):
    path = ROOT / name
    path.write_text("".join(json.dumps(f) + "\n" for f in frames), encoding="utf-8")
    print(path.name, len(frames), "cycles")


def pulse_vectors():
    count = 0
    frames = []
    for value in [0, 1, 0, 1, 0, 0, 1, 0] + [1] * 15 + [0]:
        expected = dict(
            front_indicator_is_on=bool(count % 2),
            rear_indicator_is_on=bool(count % 2),
            count=count % 16,
            alarm_is_active=count > 0,
        )
        frames.append(dict(inputs=dict(command_arrives=bool(value)), outputs=expected))
        count += value
    return frames


def apb_vectors(mixed):
    # Write each bank before reading any back, to catch aliasing between windows.
    # Tuples hold byte address, write flag, write data and extra wait cycles.
    commands = []
    for i in range(4):
        commands.extend(
            [(4096 * i, True, 0xAA001100 + i, 2), (4096 * i + 4, True, 0xBB00FF00 + i, 1)]
        )
    for i in range(4):
        for offset in (0, 4, 2, 4095):
            commands.append((4096 * i + offset, False, 0, i % 3))
        commands.append((4096 * i + 8, True, 0xBAD, 0))
    commands.extend(
        [(16384, False, 0, 0), (0xFFFFFFFF, True, 1, 0), (0, False, 0, 0), (12288, False, 0, 0)]
    )

    frames = []
    taps = {p + "_" + k: 0 for p in (PORTS[:1] if mixed else PORTS) for k in ("control", "scratch")}
    if mixed:
        taps["message"] = 0
    status = 0xCAFEBABE

    def sample(command, ready, master_ready, valid=False, error=False, value=0):
        address, writing, data, _ = command or (0, False, 0, 0)
        inputs = dict(
            request_is_valid=command is not None,
            request_is_a_write=writing,
            requested_address=address,
            requested_data=data,
        )
        inputs.update(
            {port + "_port_is_ready": flag for port, flag in zip(PORTS, ready, strict=True)}
        )
        if mixed:
            inputs["status_word"] = status
        outputs = dict(
            master_is_ready=master_ready,
            response_is_valid=valid,
            response_is_an_error=error,
            read_result=value,
        )
        frames.append(dict(inputs=inputs, outputs=outputs | taps))

    sample(commands[0], [False] * 4, True)
    for index, (address, writing, data, waits) in enumerate(commands):
        next_request = commands[index + 1] if index + 1 < len(commands) else None
        bank, local = divmod(address, 4096)
        sample(next_request, [True] * 4, False)
        for _ in range(waits):
            # Only the addressed target stalls. Other ready pins must be ignored.
            sample(next_request, [i != bank for i in range(4)], False)
        new_values, error, value = {}, False, 0
        if bank >= 4:
            error = True
        elif not mixed or bank == 0:
            if local not in (0, 4):
                error = True
            else:
                key = PORTS[bank] + ("_control" if local == 0 else "_scratch")
                if writing:
                    new_values[key] = data
                else:
                    value = taps[key]
        elif bank == 2:
            error = local != 0
            if writing and not error:
                new_values["message"] = data
            if not writing and not error:
                value = taps["message"]
        else:
            error = writing or local != 0
            if not error:
                value = 0x12345678 if bank == 1 else status
        # On an unmapped access all peripheral ready inputs are false.
        sample(next_request, [i == bank for i in range(4)], True, True, error, value)
        taps.update(new_values)
    sample(None, [False] * 4, True)
    return frames


if __name__ == "__main__":
    write("one_to_four/broadcast/fanout.jsonl", pulse_vectors())
    write("APB_four.jsonl", apb_vectors(False))
    write("APB_mixed.jsonl", apb_vectors(True))
