"""Schedule in-order effects in a pipeline of named stages."""

import re
from collections import defaultdict
from dataclasses import dataclass

from .behavior import ORDINALS, Rules, is_claim, number
from .ir import Location, SpecError


@dataclass(frozen=True)
class Schedule:
    stages: tuple[str, ...]
    item: str
    width: int
    address_bits: int
    start: int
    stages_at: Location
    address_at: Location
    stall_at: Location
    flush_at: Location | None


@dataclass(frozen=True)
class Effect:
    at: Location
    guard: str
    condition: str
    action: str

    @property
    def obligation(self):
        verb, rest = self.action.split(" ", 1)
        return f"{verb.removesuffix('s')} {rest}"


def lower_pipeline(r: Rules):
    """Carry tokens through a fixed schedule. Only a completed token has effects."""
    stages_at = r.at
    width, item, names = r.take(
        r"process each ([\w-]+)-bit ([a-z-]+) through (.+)",
        "'Process each N-bit item through stage, stage, and stage.'",
    )
    width = number(width, r.at)
    if not re.fullmatch(r"[a-z-]+(?:, [a-z-]+)*,? and [a-z-]+", names):
        raise SpecError(
            "list at least two stages ending in 'and' followed by the final stage", r.at
        )
    stages = re.split(r", and |, | and ", names)
    if len(set(stages)) != len(stages):
        raise SpecError("each pipeline stage needs a distinct name", r.at)
    address_at, bits, start = r.addresses()
    r.take("a stall pauses the whole pipeline", "'A stall pauses the whole pipeline.'")
    stall_at = r.at
    registers = {}
    reports = []
    effects = defaultdict(list)
    claims = []
    flush_at = None
    count = 0
    for at, sentence in r.source:
        text = sentence.lower()
        if text == "a taken jump discards all younger instructions":
            if flush_at:
                raise SpecError("duplicate jump policy", at)
            flush_at = at
        elif m := re.fullmatch(r"(the [a-z -]+) starts at ([\w-]+) and holds ([\w-]+) bits?", text):
            name, initial, size = m.groups()
            if name in registers or name in ("the program counter", f"the {item}"):
                raise SpecError(f"duplicate or reserved quantity {name!r}", at)
            size = number(size, at)
            registers[name] = (at, size, number(initial, at, 0, (1 << size) - 1))
        elif m := re.fullmatch(r"report (the [a-z -]+) as (the [a-z -]+)", text):
            reports.append((at, *m.groups()))
        elif m := re.fullmatch(r"if (.+?), (.+)", text):
            condition, action = m.groups()
            if a := re.fullmatch(r"add (.+) to (the [a-z -]+)", action):
                target, change = a[2], f"increases by {a[1]}"
            elif a := re.fullmatch(r"subtract (.+) from (the [a-z -]+)", action):
                target, change = a[2], f"decreases by {a[1]}"
            elif a := re.fullmatch(r"set (the [a-z -]+) to (.+)", action):
                target, change = a[1], f"becomes {a[2]}"
            elif a := re.fullmatch(r"jump to address ([\w-]+)", action):
                target = "the program counter"
                change = f"becomes {number(a[1], at, 0, (1 << bits) - 1)}"
            else:
                raise SpecError(
                    "an effect must add, subtract, set a value, or jump to an address", at
                )
            if target == "the program counter" and not action.startswith("jump "):
                raise SpecError("use 'jump to address' to change the program counter", at)
            if count == len(ORDINALS):
                raise SpecError(f"at most {len(ORDINALS)} instruction effects are supported", at)
            guard = f"the {ORDINALS[count]} effect is enabled"
            effects[target].append(Effect(at, guard, condition, change))
            count += 1
        elif is_claim(text):
            claims.append((at, sentence))
        else:
            raise SpecError("expected a quantity, report, instruction effect, or requirement", at)

    pc = "the program counter"
    for name, rules in effects.items():
        if name != pc and name not in registers:
            raise SpecError(f"declare the quantity {name!r} before updating it", rules[0].at)
    jumps = effects.get(pc, [])
    if jumps and not flush_at:
        raise SpecError("specify 'A taken jump discards all younger instructions.'", jumps[0].at)
    if flush_at and not jumps:
        raise SpecError("a jump policy needs a jump instruction", flush_at)
    if not count:
        raise SpecError("describe at least one instruction effect", stages_at)

    schedule = Schedule(
        tuple(stages), item, width, bits, start, stages_at, address_at, stall_at, flush_at
    )
    build_pipeline(r, schedule, registers, reports, effects)
    for at, sentence in claims:
        r.add(at, sentence)


def build_pipeline(r: Rules, schedule: Schedule, registers, reports, effects):
    stages, item, width = schedule.stages, schedule.item, schedule.width
    stages_at, address_at = schedule.stages_at, schedule.address_at
    stall_at, flush_at = schedule.stall_at, schedule.flush_at
    bits, start = schedule.address_bits, schedule.start
    pc = "the program counter"
    jumps = effects.get(pc, [])
    incoming = f"the incoming {item}"
    r.quantity(stages_at, "observes", incoming, width)
    r.add(stall_at, "The system observes whether the pipeline is stalled or running")
    r.quantity(address_at, "remembers", pc, bits, start)
    data = [incoming]
    for stage in stages[1:]:
        word = f"the {item}" if stage == stages[-1] else f"the {stage} {item}"
        r.quantity(stages_at, "remembers", word, width, 0)
        r.add(
            stages_at,
            f"The system remembers whether the {stage} stage is occupied or empty",
            f"Initially, the {stage} stage is empty",
        )
        data.append(word)
    for name, (at, size, initial) in registers.items():
        r.quantity(at, "remembers", name, size, initial)
    address = f"the {stages[0]} address"
    r.quantity(address_at, "reports", address, bits)
    r.add(address_at, f"{address} equals {pc}", f"{address} must equal {pc}")
    for at, name, output in reports:
        if name not in registers:
            raise SpecError(f"unknown quantity {name!r}", at)
        r.quantity(at, "reports", output, registers[name][1])
        r.add(at, f"{output} equals {name}", f"{output} must equal {name}")

    for group in effects.values():
        for effect in group:
            r.add(
                effect.at,
                f"{effect.guard} exactly when the pipeline is running and "
                f"the {stages[-1]} stage is occupied and ({effect.condition})",
            )
    advancing = "the pipeline is running"
    if jumps:
        jumping = " or ".join(effect.guard for effect in jumps)
        r.add(
            flush_at,
            "The system reports whether the branch is taken",
            f"The branch is taken exactly when {jumping}",
            f"It must be true that (the branch is taken) equals ({jumping})",
        )
        advancing += " and the branch is not taken"

    def apply_effects(name, at):
        rules = effects.get(name, [])
        if not rules and name != pc:
            r.add(at, f"At every step, {name} stays the same", f"{name} must stay the same")
            return
        for i, effect in enumerate(rules):
            # Two writes to one target conflict, even if their values agree.
            for previous in rules[:i]:
                forbidden = previous.guard.replace(" is ", " must not be ")
                r.add(effect.at, f"Whenever {effect.guard}, {forbidden}")
            r.add(effect.at, f"Whenever {effect.guard}, {name} must {effect.obligation}")
        cases = [(effect.guard, effect.action) for effect in rules]
        if name == pc:
            cases.append(("the pipeline is stalled", "stays the same"))
            r.update(at, name, cases, "increases by one")
            r.add(
                stall_at,
                f"Whenever the pipeline is stalled, {pc} must stay the same",
                f"Whenever {advancing}, {pc} must increase by one",
            )
        else:
            r.update(at, name, cases)
            idle = " and ".join(guard.replace(" is ", " is not ") for guard, _ in cases)
            r.add(at, f"Whenever {idle}, {name} must stay the same")

    apply_effects(pc, address_at)
    for i, stage in enumerate(stages[1:], 1):
        occupied = f"the {stage} stage"
        for subject, empty, action in [
            (data[i], "zero", data[i - 1]),
            (occupied, "empty", "occupied"),
        ]:
            cases = [("the pipeline is stalled", "stays the same")]
            r.add(stall_at, f"Whenever the pipeline is stalled, {subject} must stay the same")
            if jumps:
                cases.append(("the branch is taken", f"becomes {empty}"))
                r.add(flush_at, f"Whenever the branch is taken, {subject} must become {empty}")
            if subject == occupied and i > 1:
                prev = f"the {stages[i - 1]} stage"
                cases.append((f"{prev} is empty", "becomes empty"))
                r.add(
                    stages_at,
                    f"Whenever {advancing} and {prev} is empty, {subject} must become empty",
                    f"Whenever {advancing} and {prev} is occupied, {subject} must become occupied",
                )
            else:
                r.add(stages_at, f"Whenever {advancing}, {subject} must become {action}")
            r.update(stages_at, subject, cases, f"becomes {action}")
    for name, (at, _, _) in registers.items():
        apply_effects(name, at)
    r.add(
        stages_at,
        f"Show an example where the {stages[-1]} stage is occupied and the pipeline is running",
    )
    if jumps:
        r.add(flush_at, "Show an example where the branch is taken")
