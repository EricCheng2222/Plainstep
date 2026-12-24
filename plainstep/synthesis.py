"""Construct a finite controller from required behavior, then verify its expansion."""

from .certificate import Certificate
from .compiler import Checker, Compilation
from .contract import features, observations, parse_contract
from .english import English
from .game import show_action, show_state, solve, unrealizable
from .policy import lower


def _count(n, noun):
    return f"{n} {noun}{'s' if n != 1 else ''}"


def _describe(contract, inputs, strategy, ties):
    alternatives = sum(bool(row.alternatives) for row in strategy.selections)
    summary = [
        f"SYNTHESIZED {contract.model.name} with {_count(len(contract.decisions), 'decision')} "
        f"and {_count(len(inputs), 'distinguishable input case')}.",
        f"Explored {_count(strategy.explored, 'state')}, excluded {_count(len(strategy.losses), 'losing state')}, "
        f"reached {len(strategy.states)} under the selected policy.",
        "PROVED reset, hard requirements, policy agreement and per-step priorities for every legal input "
        "in every reachable controller state.",
        f"Multiple winning actions in {alternatives} of {len(strategy.selections)} cases.",
    ]
    if contract.preferences:
        summary.append("Preferences in priority order")
        summary.extend("  " + p.label for p in contract.preferences)
    if ties:
        example = ties[0]

        summary.extend(
            [
                f"Remaining ties in {_count(len(ties), 'case')}. Declaration order breaks ties, with false "
                "or smaller numbers first.",
                f"  State {show_state(contract, example.state)}, inputs {example.observation.inputs}",
                f"  Selected {show_action(contract, example.move.action)}. "
                f"Equally preferred alternative {show_action(contract, example.tied_with)}.",
            ]
        )
    else:
        summary.append("The priorities leave no ties in reachable cases.")
    return "\n".join(summary)


def _alternative(contract, strategy, *, tied):
    """Reach a decision from reset using only the chosen policy as a prefix."""
    parent = {strategy.states[0]: None}
    for row in strategy.selections:
        other = row.tied_with if tied else row.other_winner
        if other is not None:
            path = [row]
            while (previous := parent[path[-1].state]) is not None:
                path.append(previous)
            lines = [
                f"Step {i}. Inputs {entry.observation.inputs}"
                for i, entry in enumerate(reversed(path))
            ]
            lines.append(
                f"Selected {show_action(contract, row.move.action)}. "
                f"Alternative {show_action(contract, other)}."
            )
            lines.append(
                "Both actions allow a controller to satisfy every future deadline "
                "and safety requirement for every legal input sequence."
            )
            return "\n".join(lines)
        parent.setdefault(row.move.successor, row)
    return None


def synthesize(rows, capture=False):
    contract = parse_contract(rows)
    tests = features(contract)
    inputs = observations(contract, tests)
    strategy = solve(contract, inputs)
    certificate = Certificate(contract, capture)
    certificate.verify_losses(strategy.losses)
    if not strategy.states:
        unrealizable(contract, strategy.losses)
    expanded, stored = lower(contract, tests, strategy)
    model = Checker(English(expanded).parse()).build()
    certificate.verify_policy(model, tests, strategy, stored)
    ties = [row for row in strategy.selections if row.tied_with is not None]
    return Compilation.from_sentences(
        model,
        expanded,
        synthesis=_describe(contract, inputs, strategy, ties),
        certificate=certificate.script(),
        ties=len(ties),
        hard_alternative=_alternative(contract, strategy, tied=False),
        tied_alternative=_alternative(contract, strategy, tied=True),
        policy_symbols=tuple(d.name for d in contract.decisions)
        + tuple(s.name for s in model.states[len(contract.model.states) :]),
    )
