"""Request-level behavior, including the two services' generated Python and C."""

import shutil
from pathlib import Path

import pytest

from plainstep import SpecError, compile_document, load
from plainstep.challenge import challenge_document
from plainstep.proof import prove
from plainstep.runtime import Machine, replay
from tools.run_software import run_service

TICKETS = Path("examples/ticket_routing/src")
BOOKING = Path("examples/room_booking/src/room_booking.english")
SERVICES = (TICKETS / "ticket_routing.english", TICKETS / "ticket_counts.english", BOOKING)


@pytest.mark.parametrize("spec", SERVICES)
def test_software_examples(spec, tmp_path):
    doc = compile_document(spec.read_text(), base_dir=spec.parent)
    model = doc.model
    result = prove(model)
    assert result.status == "proved" and not result.missing(model)
    assert challenge_document(doc, proof=result).status == "unique"
    frames = list(replay(model, spec.with_suffix(".jsonl").read_text().splitlines()))
    assert len(frames) == 8 and not any(f.failures for f in frames)
    assert {hit for f in frames for hit in f.hits} == {g.label for g in model.goals}
    run_service(spec, tmp_path, python_only=True)
    assert {p.suffix for p in tmp_path.iterdir()} == {".py"}


@pytest.mark.skipif(not shutil.which("cc"), reason="requires C11")
@pytest.mark.parametrize("spec", SERVICES)
def test_run_c_and_python(spec, tmp_path):
    run_service(spec, tmp_path)


def test_ticket_preferences_are_material_and_resolve_every_tie():
    doc = compile_document((TICKETS / "ticket_routing.english").read_text())
    assert not doc.model.states and doc.ties == 0
    assert challenge_document(doc, requirements_only=True).status == "gap"
    assert doc.expanded == (TICKETS.parent / "output/ticket_routing.expanded.english").read_text()
    frames = list(replay(doc.model, (TICKETS / "ticket_routing.jsonl").read_text().splitlines()))
    assert len({tuple(f.inputs.values()) for f in frames}) == 8
    assert frames[3].outputs == {"queue": "account_support"}
    assert frames[7].outputs == {"queue": "incident_response"}


def test_booking_distinguishes_invalid_requests_from_denials():
    machine = Machine(load(BOOKING))
    assert machine.step(dict(action="book", guest_number=17)).next == {"owner": 17}
    with pytest.raises(SpecError, match="assumption"):
        machine.step(dict(action="cancel", guest_number=0))
    assert machine.state == {"owner": 17} and machine.index == 1
    denied = machine.step(dict(action="cancel", guest_number=42))
    assert not denied.outputs["request_succeeds"] and denied.next == {"owner": 17}
    cancelled = machine.step(dict(action="cancel", guest_number=17))
    assert cancelled.outputs == {"room_is_free": False, "request_succeeds": True}
    assert cancelled.next == {"owner": 0}


def test_ticket_counts_saturate_and_only_the_selected_team_changes():
    model = load(TICKETS / "ticket_counts.english")
    machine = Machine(model)
    machine.state["incidents_total"] = 65535
    ticket = dict(
        outage_is_reported=True, customer_needs_account_help=True, question_concerns_an_invoice=True
    )
    full = machine.step(ticket)
    assert not full.failures and full.state == full.next
    account = machine.step(ticket | {"outage_is_reported": False})
    assert account.next == full.state | {"accounts_total": 1}
    assert prove(model).connections.status == "proved"


def test_distribution_rejects_an_unassigned_queue():
    source = (TICKETS / "ticket_counts.english").read_text()
    source = source.replace("four counters", "three counters").replace(
        "invoices, and other", "and invoices"
    )
    with pytest.raises(SpecError, match="exactly one counter"):
        compile_document(source, base_dir=TICKETS)
