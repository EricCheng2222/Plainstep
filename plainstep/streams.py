"""Compile an addressed, ordered stream with variable delivery and fetch widths."""

from dataclasses import dataclass

from .behavior import ORDINALS, Rules, is_claim, number
from .ir import Location, SpecError

CAPACITY = ("blocked", "single", "double", "triple", "quadruple")


def alternatives(words):
    return ", ".join(words[:-1]) + (" or " if len(words) == 2 else ", or ") + words[-1]


def any_of(parts):
    return " or ".join(f"({part})" for part in parts)


@dataclass(frozen=True)
class Stream:
    item: str
    consumer: str
    reads: int
    lanes: int
    size: int
    bits: int
    address_bits: int
    start: int
    read_at: Location
    gap_at: Location
    bits_at: Location
    address_at: Location
    buffer_at: Location
    lane_at: Location
    redirect_at: Location


def lower_stream(r: Rules):
    read_at = r.at
    item, count = r.take(
        r"fetch as many consecutive ([a-z-]+)s as fit, up to ([\w-]+) per cycle",
        "'Fetch as many consecutive items as fit, up to N per cycle.'",
    )
    reads = number(count, read_at, 1, len(CAPACITY) - 1)
    r.take(rf"stop at the first unavailable {item}", f"'Stop at the first unavailable {item}.'")
    gap_at = r.at
    (bits,) = r.take(rf"each {item} is ([\w-]+) bits? wide", f"'Each {item} is N bits wide.'")
    bits_at = r.at
    bits = number(bits, r.at)
    address_at, address_bits, start = r.addresses()
    count, noun, consumer = r.take(
        r"buffer up to ([\w-]+) ([a-z-]+) for ([a-z-]+)", "'Buffer up to N items for a consumer.'"
    )
    buffer_at = r.at
    size = number(count, r.at, 1, len(ORDINALS))
    if noun != item + ("s" if size > 1 else ""):
        raise SpecError("the buffer must hold the items being fetched", r.at)
    if size >= 1 << address_bits:
        raise SpecError("the address space must be larger than the buffer", address_at)
    (count,) = r.take(
        rf"{consumer} takes the oldest {item}s first, up to ([\w-]+) per cycle",
        f"'{consumer.capitalize()} takes the oldest {item}s first, up to N per cycle.'",
    )
    lane_at = r.at
    lanes = number(count, r.at, 1, len(CAPACITY) - 1)
    if max(lanes, reads) > size:
        raise SpecError("the buffer must accommodate a full fetch or delivery", buffer_at)
    r.take(
        rf"on a redirect, discard pending {item}s and resume at the target address next cycle",
        f"'On a redirect, discard pending {item}s and resume at the target address next cycle.'",
    )
    redirect_at = r.at
    stream = Stream(
        item,
        consumer,
        reads,
        lanes,
        size,
        bits,
        address_bits,
        start,
        read_at,
        gap_at,
        bits_at,
        address_at,
        buffer_at,
        lane_at,
        redirect_at,
    )
    build_stream(r, stream)
    for at, sentence in r.source:
        if not is_claim(sentence):
            raise SpecError("only requirements and examples may follow the stream contract", at)
        r.add(at, sentence)


def build_stream(r: Rules, s: Stream):
    """Compact the unconsumed suffix, then append a prefix of the memory ports."""
    read_at, bits_at, address_at = s.read_at, s.bits_at, s.address_at
    buffer_at, lane_at, redirect_at = s.buffer_at, s.lane_at, s.redirect_at
    capacity = f"the {s.consumer} capacity"
    head = f"the {s.consumer} pointer"
    reads = ORDINALS[: s.reads]
    lanes = ORDINALS[: s.lanes]
    modes = CAPACITY[: s.lanes + 1]
    slots = ["the front word"] + [f"the {n} buffered word" for n in ORDINALS[1 : s.size]]
    if s.size > 1:
        slots[-1] = "the back word"
    r.add(redirect_at, "The system observes whether a redirect is active")
    r.quantity(redirect_at, "observes", "the target address", s.address_bits)
    r.add(lane_at, f"The system observes {capacity}, which can be {alternatives(modes)}")
    for n in reads:
        r.add(read_at, f"The system observes whether the {n} port is ready")
    for n in reads:
        r.quantity(bits_at, "observes", f"the {n} word", s.bits)
    for pointer in ("the fetch pointer", head):
        r.quantity(address_at, "remembers", pointer, s.address_bits, s.start)
    r.quantity(buffer_at, "remembers", "the depth", s.size.bit_length(), 0)
    for slot in slots:
        r.quantity(buffer_at, "remembers", slot, s.bits, 0)

    item = "delivered word" if s.item == "word" else s.item
    for n in reads:
        r.quantity(read_at, "reports", f"the {n} read address", s.address_bits)
    for n in reads:
        r.add(read_at, f"The system reports whether the {n} read is accepted")
    for n in lanes:
        r.add(lane_at, f"The system reports whether the {n} lane is valid")
    for n in lanes:
        r.quantity(lane_at, "reports", f"the {n} {item} address", s.address_bits)
    for n in lanes:
        r.quantity(lane_at, "reports", f"the {n} {item}", s.bits)

    def offset(pointer, i):
        return f"{pointer} plus {i}" if i else pointer

    checks = []

    def report(at, lhs, rhs):
        r.add(at, f"{lhs} equals {rhs}")
        checks.append((at, f"{lhs} must equal {rhs}"))

    for i, n in enumerate(lanes):
        report(lane_at, f"the {n} {item} address", offset(head, i))
        report(lane_at, f"the {n} {item}", slots[i])
        enough = " or ".join(f"{capacity} is {mode}" for mode in modes[i + 1 :])
        r.add(
            lane_at,
            f"The {n} lane is valid exactly when a redirect is not active and the depth is greater than {i}",
            f"The {n} lane is consumed exactly when the {n} lane is valid and ({enough})",
        )
        checks.append(
            (
                lane_at,
                f"It must be true that (the {n} lane is valid) equals "
                f"(the depth is at least {i + 1} and a redirect is not active)",
            )
        )

    # Position i remains occupied if there are more than i+k words and the
    # consumer takes k. The resulting occupied positions form a prefix.
    for i, n in enumerate(ORDINALS[: s.size]):
        keep = any_of(
            f"{capacity} is {mode} and the depth is greater than {i + k}"
            for k, mode in enumerate(modes)
            if i + k < s.size
        )
        r.add(buffer_at, f"The {n} position is retained exactly when {keep}")

    def remaining(count):
        parts = []
        if count:
            parts.append(f"the {ORDINALS[count - 1]} position is retained")
        if count < s.size:
            parts.append(f"the {ORDINALS[count]} position is not retained")
        return " and ".join(parts)

    for i, n in enumerate(reads):
        report(read_at, f"the {n} read address", offset("the fetch pointer", i))
        predecessor = f"the {reads[i - 1]} read is accepted" if i else "a redirect is not active"
        free = f"the {ORDINALS[s.size - i - 1]} position is not retained"
        r.add(
            read_at,
            f"The {n} read is accepted exactly when {predecessor} and the {n} port is ready and {free}",
        )
        ready = " and ".join(f"the {port} port is ready" for port in reads[: i + 1])
        room = any_of(
            f"{capacity} is {mode} and the depth is at most {min(s.size, s.size - i - 1 + k)}"
            for k, mode in enumerate(modes)
        )
        checks.append(
            (
                s.gap_at if i else read_at,
                f"It must be true that (the {n} read is accepted) equals "
                f"(a redirect is not active and {ready} and ({room}))",
            )
        )

    def advance(at, pointer, events):
        cases = [("a redirect is active", "becomes the target address")]
        for i, event in reversed(list(enumerate(events))):
            cases.append((event, f"increases by {i + 1}"))
            exact = event
            if i + 1 < len(events):
                exact += " and " + events[i + 1].replace(" is ", " is not ")
            checks.append((at, f"Whenever {exact}, {pointer} must increase by {i + 1}"))
        none = events[0].replace(" is ", " is not ")
        checks.append(
            (at, f"Whenever a redirect is not active and {none}, {pointer} must stay the same")
        )
        checks.append(
            (
                redirect_at,
                f"Whenever a redirect is active, {pointer} must become the target address",
            )
        )
        r.update(at, pointer, cases)

    advance(read_at, "the fetch pointer", [f"the {n} read is accepted" for n in reads])
    advance(lane_at, head, [f"the {n} lane is consumed" for n in lanes])

    cases = [("a redirect is active", "becomes zero")]
    for count in range(s.size + 1):
        for added in range(min(s.reads, s.size - count), 0, -1):
            guard = f"{remaining(count)} and the {reads[added - 1]} read is accepted"
            cases.append((guard, f"becomes {count + added}"))
        if count < s.size:
            cases.append((remaining(count), f"becomes {count}"))
    r.update(buffer_at, "the depth", cases, f"becomes {s.size}")

    for i, slot in enumerate(slots):
        cases = [("a redirect is active", "becomes zero")]
        for k, mode in enumerate(modes[: s.size - i]):
            guard = f"{capacity} is {mode} and the depth is greater than {i + k}"
            cases.append((guard, f"becomes {slots[i + k]}"))
            checks.append(
                (
                    lane_at,
                    f"Whenever a redirect is not active and {guard}, "
                    f"{slot} must become {slots[i + k]}",
                )
            )
        for j, n in enumerate(reads[: i + 1]):
            guard = f"{remaining(i - j)} and the {n} read is accepted"
            cases.append((guard, f"becomes the {n} word"))
            checks.append((read_at, f"Whenever {guard}, {slot} must become the {n} word"))
        r.update(buffer_at, slot, cases, "becomes zero")

    # The distance fixes the depth uniquely because the address space is
    # larger than the queue. The other invariant fixes every unused word.
    distance = any_of(
        f"the depth is {i} and the fetch pointer is {offset(head, i)}" for i in range(s.size + 1)
    )
    clear = " and ".join(
        f"(the depth is greater than {i} or {slot} is zero)" for i, slot in enumerate(slots)
    )
    r.add(
        buffer_at,
        f"The distance is correct exactly when {distance}",
        f"The padding is clear exactly when {clear}",
        f"At all times, the depth must not exceed {s.size}",
        "At all times, the distance must be correct",
        "At all times, the padding must be clear",
    )
    for at, check in checks:
        r.add(at, check)
    r.add(read_at, f"Show an example where the {reads[-1]} read is accepted")
    r.add(lane_at, f"Show an example where the {lanes[-1]} lane is consumed")
    r.add(redirect_at, f"Show an example where the depth is {s.size} and a redirect is active")
