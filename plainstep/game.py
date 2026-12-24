"""Finite, fully observed reactive safety games for Plainstep contracts."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from itertools import product

from .contract import Contract, Observation, describe
from .ir import SpecError, Value
from .runtime import environment, evaluate, transition

State = tuple[Value, ...]
Action = tuple[Value, ...]
MAX_STATES = 4096
MAX_TRANSITIONS = 500_000


@dataclass(frozen=True)
class Move:
    action: Action
    successor: State
    score: tuple[int, ...]


@dataclass
class Selection:
    state: State
    observation: Observation
    move: Move
    alternatives: int
    tied_with: Action | None
    other_winner: Action | None


@dataclass
class Strategy:
    selections: list[Selection]
    states: list[State]
    explored: int
    losses: dict[State, Observation]  # Forcing inputs in order of elimination.


def _actions(contract):
    return list(
        product(
            *[[d.port.type.decode(i) for i in range(d.port.type.size)] for d in contract.decisions]
        )
    )


def initial(contract):
    m = contract.model
    return tuple(m.initial().values()) + (0,) * len(m.monitors)


def show_state(contract, state):
    names = [s.name for s in contract.model.states]
    names += [
        f"wait {i} for {describe(c.trigger, contract.model)}"
        for i, c in enumerate(contract.model.monitors, 1)
    ]
    return dict(zip(names, state, strict=True))


def show_action(contract, action):
    return ", ".join(
        f"{'next ' if d.state else ''}{d.name}={v}"
        for d, v in zip(contract.decisions, action, strict=True)
    )


def step(contract, state, observation, action):
    """One controller move. Track only the oldest unfulfilled trigger per deadline."""
    m = contract.model
    current = {s.name: state[i] for i, s in enumerate(m.states)}
    inputs = observation.inputs | {
        d.port.name: v for d, v in zip(contract.decisions, action, strict=True)
    }
    env, following = transition(m, current, inputs)
    after = None
    ages = []
    for c in m.checks:
        holds = evaluate(c.test, env, following)
        active = c.trigger is None or evaluate(c.trigger, env)
        if c.kind == "invariant":
            if after is None:
                after = environment(m, following, inputs)
            holds = holds and evaluate(c.test, after)
        elif c.within:
            age = state[len(m.states) + len(ages)]
            if not holds and age == c.within:
                return c
            ages.append(0 if holds or not (age or active) else age + 1)
            continue
        if active and not holds:
            return c
    score = tuple(
        0
        if p.guard and not evaluate(p.guard, env)
        else int(evaluate(p.expr, env, following)) * (1 if p.maximize else -1)
        for p in contract.preferences
    )
    successor = tuple(following[s.name] for s in m.states) + tuple(ages)
    return Move(action, successor, score)


def unrealizable(contract, losses):
    """Follow one branch of the environment's forcing strategy to a failed obligation."""
    state = initial(contract)
    actions = _actions(contract)
    lines = ["UNREALIZABLE: no controller can satisfy all requirements from reset."]
    blame = None
    for _ in range(6):
        obs = losses[state]
        next_loss = None
        location = f"state {show_state(contract, state)}" if state else "a stateless decision"
        lines.append(f"  At {location}, legal inputs {obs.inputs}")
        reasons = {}
        for action in actions:
            move = step(contract, state, obs, action)
            if isinstance(move, Move):
                reason = f"leads to losing state {show_state(contract, move.successor)}"
                if next_loss is None:
                    next_loss = move.successor
            else:
                reason = f"fails line {move.at.line} ({move.label})"
                if blame is None:
                    blame = move.at
            reasons.setdefault(reason, []).append(action)
        for reason, group in list(reasons.items())[:6]:
            choices = [show_action(contract, action) for action in group[:4]]
            if len(group) > 4:
                choices.append(f"{len(group) - 4} more")
            lines.append(f"    {' or '.join(choices)} {reason}")
        if len(reasons) > 6:
            lines.append("    Additional losing choices omitted.")
        if next_loss is None:
            break
        state = next_loss
    else:
        lines.append("  Further steps omitted.")
    raise SpecError("\n".join(lines), blame or contract.decisions[0].port.at)


def solve(contract: Contract, observations: list[Observation]) -> Strategy:
    """Compute the greatest winning region, then choose a deterministic policy."""
    reset = initial(contract)
    actions = _actions(contract)
    graph = {}
    predecessors = defaultdict(list)
    counts = {}
    losses = {}
    queue = deque([reset])
    discovered = {reset}
    # Explore every safe alternative. A locally legal move may still make a
    # future obligation impossible against a different input on the next step.
    while queue:
        state = queue.popleft()
        if (
            len(discovered) > MAX_STATES
            or (len(graph) + 1) * len(actions) * len(observations) > MAX_TRANSITIONS
        ):
            raise SpecError(
                "INCONCLUSIVE: controller search budget exceeded "
                f"({MAX_STATES} states or {MAX_TRANSITIONS} candidate transitions)"
            )
        graph[state] = []
        for i, obs in enumerate(observations):
            moves = []
            for action in actions:
                move = step(contract, state, obs, action)
                if not isinstance(move, Move):
                    continue
                moves.append(move)
                predecessors[move.successor].append((state, i))
                if move.successor not in discovered:
                    discovered.add(move.successor)
                    queue.append(move.successor)
            graph[state].append(moves)
            counts[state, i] = len(moves)
            if not moves:
                losses.setdefault(state, obs)
    # Leave exactly the states where for EVERY legal input there EXISTS an
    # action that satisfies the contract and remains in the region.
    lost = deque(losses)
    while lost:
        successor = lost.popleft()
        for state, i in predecessors[successor]:
            counts[state, i] -= 1
            if counts[state, i] == 0 and state not in losses:
                losses[state] = observations[i]
                lost.append(state)
    if reset in losses:
        return Strategy([], [], len(graph), losses)

    # Optimize only among winning moves. Stable action order breaks score ties.
    states = [reset]
    seen = {reset}
    selections = []
    for state in states:
        for obs, moves in zip(observations, graph[state], strict=True):
            eligible = [move for move in moves if move.successor not in losses]
            chosen = max(eligible, key=lambda move: move.score)
            alternative = next(
                (
                    move.action
                    for move in eligible
                    if move is not chosen and move.score == chosen.score
                ),
                None,
            )
            other = next((move.action for move in eligible if move is not chosen), None)
            selections.append(Selection(state, obs, chosen, len(eligible) - 1, alternative, other))
            if chosen.successor not in seen:
                seen.add(chosen.successor)
                states.append(chosen.successor)
    return Strategy(selections, states, len(graph), losses)
