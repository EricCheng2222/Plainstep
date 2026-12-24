"""Boundary cases for open English contracts and their generated rules."""

from itertools import product

import pytest
import z3

from plainstep import SpecError, compile_document, compile_text, contract, game
from plainstep.runtime import Machine

PULSE = """This specification describes a signal.
The system observes whether a pulse arrives.
The system chooses whether a light is on or off.
"""
DELAY = (
    PULSE
    + """Whenever a pulse arrives, a light must be on within two steps.
Prefer that a light is off.
"""
)
LATCH = """This specification describes a latch.
The system observes whether a pulse arrives.
The system controls whether the latch is open or closed.
Initially, the latch is closed.
"""
REPORT = """This specification describes a signal.
The system observes whether a pulse arrives.
The system reports whether a light is on.
Report whether a light is on as follows.
"""


def test_oldest_deadline_wins_even_when_request_goes_away_or_repeats():
    model = compile_text(DELAY)
    machine = Machine(model)
    frames = [
        machine.step({"pulse_arrives": x}) for x in [True, True, False, False, True, False, False]
    ]
    assert [f.outputs["light_is_on"] for f in frames] == [
        False,
        False,
        True,
        False,
        False,
        False,
        True,
    ]
    assert not any(f.failures for f in frames)
    assert [next(iter(f.pending.values()), None) for f in frames] == [2, 1, None, None, 2, 1, None]


def test_drop_unused_timers_and_keep_proof_history():
    doc = compile_document(
        DELAY.replace("Prefer that a light is off.", "Prefer that a light is on.")
    )
    assert len(doc.model.monitors) == 1 and not doc.model.states
    assert "Always report yes." in doc.expanded


def test_avoid_hidden_counter_colliding_with_an_authored_name():
    s = DELAY.replace(
        "The system chooses",
        "The system observes the first waiting time as a four-bit unsigned number.\nThe system chooses",
    )
    doc = compile_document(s)
    assert doc.model.states[0].name == "first_waiting_time_counter"
    assert compile_text(doc.expanded).states[0].name == "first_waiting_time_counter"


def test_tie_breaks_are_visible_and_use_declared_order():
    doc = compile_document("""This specification describes a selector.
    The system chooses the action, which can be stop, proceed, or wait.
    The system chooses whether a lamp is lit.
    The system chooses the tag as a two-bit unsigned number.
    The action must not be stop.
    """)
    assert "Remaining ties" in doc.synthesis and "Equally preferred alternative" in doc.synthesis
    assert Machine(doc.model).step({}).outputs == {
        "action": "proceed",
        "lamp_is_lit": False,
        "tag": 0,
    }


def test_boolean_controlled_state_with_conditional_hold_and_manual_state():
    spec = (
        LATCH
        + """The system remembers whether a flag is high or low.
    Initially, a flag is low.
    When the latch is open, a flag becomes high.
    Otherwise, a flag becomes low.
    Whenever a pulse arrives, the latch must become open.
    Whenever a flag is low, prefer that the latch stays the same.
    Prefer that the latch becomes closed.
    """
    )
    machine = Machine(compile_text(spec))
    frames = [machine.step({"pulse_arrives": p}) for p in (True, False, False, False)]
    assert [f.next["latch_is_open"] for f in frames] == [True, True, False, False]
    assert [f.next["flag_is_high"] for f in frames] == [False, True, True, False]


def test_manual_rules_facts_and_wide_data_can_depend_on_a_decision():
    doc = compile_document("""This specification describes a router.
    The system observes whether an item is valid.
    The system observes the data as a 64-bit unsigned number.
    The system decides whether an item is accepted.
    The system reports the payload as a 64-bit unsigned number.
    Report the payload as follows.
    When an item is accepted, report the data.
    Otherwise, report zero.
    An item is accepted only when an item is valid.
    Prefer that an item is accepted.
    """)
    assert "2 distinguishable input cases" in doc.synthesis
    for valid in [False, True]:
        result = Machine(doc.model).step({"item_is_valid": valid, "data": 2**64 - 1})
        assert result.outputs["payload"] == (2**64 - 1 if valid else 0)


def test_derived_fact_and_negation_remain_exact_with_wide_inputs():
    doc = compile_document("""This specification describes a comparison.
    The system observes the size as a 64-bit unsigned number.
    The system observes whether a pulse arrives.
    The system chooses whether a request is admitted.
    A request fits exactly when the size is less than 9.
    Require not (a request is admitted and not (a request fits and a pulse arrives)).
    Prefer that a request is admitted.
    """)
    assert "4 distinguishable input cases" in doc.synthesis
    for size, pulse in product((0, 8, 9, 2**64 - 1), (True, False)):
        result = Machine(doc.model).step({"size": size, "pulse_arrives": pulse})
        assert result.outputs["request_is_admitted"] == (size < 9 and pulse)


def test_assumptions_correlate_inputs_and_accept_only_legal_regions():
    spec = """This specification describes a chooser.
    The system observes the mode, which can be normal, urgent, or blocked.
    The system observes whether the caller is waiting.
    The system decides whether an item is selected.
    Assume that if the mode is blocked, the caller is not waiting.
    An item is selected only when the caller is waiting.
    Whenever the mode is urgent, prefer that an item is selected.
    Prefer that an item is not selected.
    """
    doc = compile_document(spec)
    assert (
        Machine(doc.model)
        .step({"mode": "urgent", "caller_is_waiting": True})
        .outputs["item_is_selected"]
    )
    assert (
        not Machine(doc.model)
        .step({"mode": "normal", "caller_is_waiting": True})
        .outputs["item_is_selected"]
    )
    with pytest.raises(SpecError, match="assumption"):
        Machine(doc.model).step({"mode": "blocked", "caller_is_waiting": True})


@pytest.mark.parametrize(
    ("spec", "error"),
    [
        (PULSE + "Prefer that a light is on.", "one hard requirement"),
        (PULSE + "Show an example where a light is on.", "one hard requirement"),
        (DELAY + "A light is on exactly when a pulse arrives.", "explicit rule"),
        (
            LATCH + "At every step, the latch stays the same. The latch must be closed.",
            "explicit rule",
        ),
        (DELAY + "Assume that a light is on.", "cannot restrict a decision"),
        (
            DELAY
            + "Power is available exactly when a light is on. Assume that power is available.",
            "cannot restrict a decision",
        ),
        (DELAY + "Assume that a pulse arrives. Assume that not (a pulse arrives).", "INCONSISTENT"),
        (DELAY + "Prefer that a pulse arrives.", "depend on a decision"),
        (
            DELAY + "Whenever a light is on, prefer that a light is off.",
            "guard must be independent",
        ),
        (DELAY + "Maximize a light is on.", "unsigned quantity"),
        (LATCH + "The latch must be closed. Prefer that the latch is closed.", "Use 'becomes'"),
        (LATCH + "When a pulse arrives, the latch becomes open.", "Otherwise"),
        (LATCH + "At all times, the latch must be open.", "UNREALIZABLE"),
        (
            LATCH + "At all times, the latch must be closed. The latch must become open.",
            "UNREALIZABLE",
        ),
        (
            LATCH + "Whenever a pulse arrives, the latch must become open within two steps.",
            "same-step",
        ),
        (REPORT + "When a pulse arrives, report yes.", "finish the report"),
        (REPORT + "Always report on.", "yes or no"),
        (REPORT + "Otherwise, report no.", "start with"),
        (
            REPORT + "When a pulse arrives, report yes. When a pulse arrives, report no.",
            "Otherwise",
        ),
    ],
)
def test_reject_ambiguous_or_malformed_contracts(spec, error):
    with pytest.raises(SpecError, match=error):
        compile_text(spec)


@pytest.mark.parametrize(
    ("module", "limit"),
    [
        (contract, "MAX_ACTIONS"),
        (contract, "MAX_OBSERVATIONS"),
        (game, "MAX_STATES"),
        (game, "MAX_TRANSITIONS"),
    ],
)
def test_resource_limit_is_inconclusive(monkeypatch, module, limit):
    monkeypatch.setattr(module, limit, 1)
    with pytest.raises(SpecError, match="INCONCLUSIVE"):
        compile_text(DELAY)


def test_solver_timeout_is_inconclusive(monkeypatch):
    monkeypatch.setattr(z3.Solver, "check", lambda *_: z3.unknown)
    with pytest.raises(SpecError, match="INCONCLUSIVE"):
        compile_text(DELAY)


def test_every_one_bit_safety_game_agrees_with_exhaustive_policy_search():
    # Four (state, input) cells, each allowing any subset of the two next values.
    # Independently try all 16 deterministic policies for each of the 256 games.
    cells = list(product(range(2), repeat=2))
    policies = list(product(range(2), repeat=4))

    def wins(policy, allowed):
        for i, (state, _) in enumerate(cells):
            if state and not any(policy[:2]):
                continue  # The closed latch can never open under this policy.
            if not (allowed[i] & (1 << policy[i])):
                return False
        return True

    for masks in product(range(4), repeat=4):
        spec = [LATCH, "Require the latch is open or the latch is closed."]
        for (state, pulse), mask in zip(cells, masks, strict=True):
            latch = "open" if state else "closed"
            event = "a pulse arrives" if pulse else "not (a pulse arrives)"
            for next_value, name in enumerate(("closed", "open")):
                if not mask & (1 << next_value):
                    spec.append(
                        f"Whenever the latch is {latch} and {event}, the latch must not become {name}."
                    )
        expected = any(wins(policy, masks) for policy in policies)
        text = "\n".join(spec)
        if not expected:
            with pytest.raises(SpecError, match="UNREALIZABLE"):
                compile_text(text)
            continue
        model = compile_text(text)
        selected = []
        for state, pulse in cells:
            machine = Machine(model)
            machine.state = {"latch_is_open": bool(state)}
            selected.append(machine.step({"pulse_arrives": bool(pulse)}).next["latch_is_open"])
        assert wins(selected, masks)
