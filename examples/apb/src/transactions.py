"""Independent transaction expectations for the connected APB example.

Emit pin-level cases for two real, wired DUTs and matching standalone JSONL
traces. No Plainstep interpreter or generated implementation supplies the
answers. Each tuple is (write, byte address, data, wait cycles).
"""

import json
import random
from pathlib import Path

TRANSFERS = [
    (1, 0, 0x12345678, 2),
    (0, 0, 0, 0),
    (1, 4, 0xDEADBEEF, 0),
    (0, 4, 0, 3),
    (1, 8, 0xBAD, 1),
    (0, 2, 0, 0),
    (0, 0, 0, 0),
    (0, 4, 0, 0),
    (1, 0, 0xFFFFFFFF, 1),
    (0, 0, 0, 0),
]


def plan(extra=0, seed=1):
    """Keep the directed cases first, then vary waits, idle gaps and commands."""
    if extra < 0:
        raise ValueError("extra transfers must be nonnegative")
    rng = random.Random(seed)
    commands, gaps = list(TRANSFERS), {}
    for i in range(extra):
        # Preserve the original final idle cycle as part of the prefix.
        gaps[len(commands) - 1] = 2 if i == 0 else rng.choice([0, 0, 0, 1, 2, 3])
        write = rng.randrange(2)
        address = rng.choice([0, 4, 0, 4, 0, 4, 2, 8, rng.getrandbits(32)])
        data = rng.getrandbits(32) if write else 0
        commands.append((write, address, data, rng.randrange(8)))
    return commands, gaps


def transactions(commands=TRANSFERS, gaps=None):
    registers = {0: 0, 4: 0}
    idle = (0, 0, 0, 0)

    def cycle(bus, command=None, *, selected=True, access=False, ready=True):
        write, address, data, _ = bus
        valid = command is not None
        new_write, new_address, new_data, _ = command or idle
        done = selected and access and ready
        error = done and address not in registers
        result = registers[address] if done and not error and not write else 0
        if done and not error and write:
            registers[address] = data
        request = dict(
            request_is_valid=valid,
            request_is_a_write=bool(new_write),
            requested_address=new_address,
            requested_data=new_data,
        )
        response = dict(
            master_is_ready=not selected or done,
            response_is_valid=done,
            response_is_an_error=error,
            read_result=result,
        )
        forward = dict(
            psel=selected, penable=access, pwrite=bool(write), paddr=address, pwdata=data
        )
        reverse = dict(pready=done, pslverr=error, prdata=result)
        after = dict(control_register=registers[0], scratch_register=registers[4])
        master = dict(inputs=request | reverse, outputs=response | forward)
        slave = dict(inputs=forward | {"peripheral_is_ready": ready}, outputs=reverse, next=after)
        stimulus = [*request.values(), ready]
        expected = [*response.values(), *forward.values(), *reverse.values(), *after.values()]
        return master, slave, stimulus + expected

    yield cycle(idle, commands[0], selected=False)
    for index, cmd in enumerate(commands):
        successor = commands[index + 1] if index + 1 < len(commands) else None
        # A requester may hold the next command while busy or present it
        # after an idle gap. Neither can disturb the current transfer.
        gap = (gaps or {}).get(index, 0)
        pending = None if gap else successor
        yield cycle(cmd, pending)
        for _ in range(cmd[3]):
            yield cycle(cmd, pending, access=True, ready=False)
        yield cycle(cmd, pending, access=True)
        for left in range(gap, 0, -1):
            yield cycle(cmd, successor if left == 1 else None, selected=False)
    yield cycle(commands[-1], selected=False)


def write_vectors(directory, *, extra=0, seed=1):
    commands, gaps = plan(extra, seed)
    directory.mkdir(parents=True, exist_ok=True)
    master, slave, rows = zip(*transactions(commands, gaps), strict=True)
    system = []
    before = dict(control_register=0, scratch_register=0)
    for m, s in zip(master, slave, strict=True):
        # Only boundary pins remain visible. Register taps report the values
        # before the active edge, including on the cycle of a completed write.
        inputs = {k: v for k, v in m["inputs"].items() if k not in s["outputs"]}
        inputs["peripheral_is_ready"] = s["inputs"]["peripheral_is_ready"]
        outputs = {k: v for k, v in m["outputs"].items() if k not in s["inputs"]}
        system.append(dict(inputs=inputs, outputs=outputs | before))
        before = s["next"]
    for name, frames in (("APB_master", master), ("APB_slave", slave), ("APB_system", system)):
        (directory / f"{name}.jsonl").write_text(
            "".join(json.dumps(frame) + "\n" for frame in frames), encoding="utf-8"
        )
    waits = sum(command[3] for command in commands)
    errors = sum(command[1] not in (0, 4) for command in commands)
    cycles = 2 + 2 * len(commands) + waits + sum(gaps.values())
    # A decimal header lets both simulators detect a truncated hex stream.
    (directory / "apb.vec").write_text(
        f"{cycles} {len(commands)} {waits} {errors}\n"
        + "".join(" ".join(f"{int(value):x}" for value in row) + "\n" for row in rows),
        encoding="ascii",
    )
    schedule = [
        dict(write=bool(w), address=a, data=d, waits=n, idle_after=gaps.get(i, 0))
        for i, (w, a, d, n) in enumerate(commands)
    ]
    (directory / "apb.plan.json").write_text(
        json.dumps(dict(seed=seed, extra=extra, cycles=cycles, transfers=schedule), indent=2) + "\n"
    )
    return len(rows)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--out", type=Path, default=Path("build/apb"))
    path = parser.parse_args().out
    print(f"Generated {write_vectors(path)} cycles for {len(TRANSFERS)} APB transfers in {path}")
