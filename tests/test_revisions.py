"""Action revision regressions using real PostgreSQL and synthetic HTTP calls."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from backend.database import transaction
from backend.ledger import Conflict
from backend.models import Action, Timeline
from backend.tms.schemas import CorrectAddress
from backend.worker import recover_once
from tests.sandbox import Sandbox, delivery, setup


def address(pin):
    return CorrectAddress(line1="Unit A", landmark="Gate", city="Test city", pincode=pin)


def rejected_booking(engine, settings, server):
    runner, ndr = setup(engine, settings, server)
    booking = delivery()
    server.fault = "reject"
    original = runner.ledger.prepare(ndr, booking, confirmed=True)
    assert runner.run(original) == "rejected"
    assert not server.effects
    server.fault = None
    return runner, ndr, original, booking.model_copy(update={"slot": "evening"})


def make_due(ledger, action_id):
    with transaction(ledger.engine, ledger.tenant) as db:
        row = db.get_one(Action, (ledger.tenant, action_id))
        row.due_at = datetime.now(UTC) - timedelta(seconds=1)


def history(ledger, action_id):
    with transaction(ledger.engine, ledger.tenant) as db:
        events = (
            select(Timeline.event)
            .where(Timeline.tenant_id == ledger.tenant, Timeline.action_id == action_id)
            .order_by(Timeline.sequence)
        )
        return list(db.scalars(events))


def test_correct_unserviceable_pin(engine, settings):
    server = Sandbox()
    runner, ndr = setup(engine, settings, server)
    ledger = runner.ledger
    server.available = False
    original = ledger.prepare(ndr, address("123456"), confirmed=True)
    assert runner.run(original) == "review"
    assert not server.posts
    old = ledger.get(original)
    before = history(ledger, original)
    assert before[-1] == "unserviceable"
    server.available = True
    corrected = ledger.prepare(ndr, address("654321"), confirmed=True)
    assert corrected != original
    assert runner.run(corrected) == "verified"
    assert server.state["address"]["pincode"] == "654321"
    assert len(server.effects) == len(server.posts) == 1
    assert ledger.get(original).encrypted_request == old.encrypted_request
    assert ledger.get(original).idempotency_key == old.idempotency_key
    assert ledger.get(original).superseded
    assert ledger.get(corrected).idempotency_key != old.idempotency_key
    assert history(ledger, original) == before + ["superseded"]
    assert history(ledger, corrected)[:2] == ["correction_confirmed", "reserved"]


def test_correct_slot_after_first_post_422(engine, settings):
    server = Sandbox()
    runner, ndr, original, new_slot = rejected_booking(engine, settings, server)
    ledger = runner.ledger
    corrected = ledger.prepare(ndr, new_slot, confirmed=True)
    assert corrected != original
    assert runner.run(corrected) == "verified"
    assert server.state["next_attempt"]["slot"] == "evening"
    assert server.posts[0][0] != server.posts[1][0]
    assert len(server.effects) == 1
    assert ledger.get(original).state == "rejected"
    assert ledger.get(corrected).revision == 2
    assert runner.run(original) == "rejected"
    assert len(server.posts) == 2


def test_correction_requires_new_confirmation(engine, settings):
    server = Sandbox()
    runner, ndr, original, new_slot = rejected_booking(engine, settings, server)
    with pytest.raises(Conflict, match="confirmation_required"):
        runner.ledger.prepare(ndr, new_slot, confirmed=False)
    assert not runner.ledger.get(original).superseded
    assert history(runner.ledger, original)[-1] == "http_422"
    assert runner.ledger.due() == []


@pytest.mark.parametrize("different", [False, True])
def test_concurrent_corrections(engine, settings, different):
    server = Sandbox()
    first, ndr, original, new_slot = rejected_booking(engine, settings, server)
    second, same = setup(engine, settings, server)
    assert same == ndr
    other = new_slot.model_copy(update={"slot": "afternoon"}) if different else new_slot
    barrier = threading.Barrier(2)

    def reserve(runner, change):
        barrier.wait(timeout=30)
        try:
            return runner.ledger.prepare(ndr, change, confirmed=True)
        except Conflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(reserve, [first, second], [new_slot, other]))
    assert ids.count(None) == int(different)
    assert len(set(ids) - {None}) == 1
    winner = ids[0] or ids[1]
    assert first.ledger.due() == [winner]
    assert first.run(winner) == "verified"
    assert second.run(winner) == "verified"
    assert history(first.ledger, original).count("superseded") == 1
    assert len(server.posts) == 2 and len(server.effects) == 1


def test_duplicate_correction_and_retry_keep_the_new_key(engine, settings):
    server = Sandbox()
    runner, ndr, original, new_slot = rejected_booking(engine, settings, server)
    ledger = runner.ledger
    assert ledger.prepare(ndr, delivery(), confirmed=True) == original
    corrected = ledger.prepare(ndr, new_slot, confirmed=True)
    assert ledger.prepare(ndr, new_slot, confirmed=True) == corrected
    server.fault = "before"
    assert runner.run(corrected) == "uncertain"
    assert ledger.prepare(ndr, new_slot, confirmed=True) == corrected
    make_due(ledger, corrected)
    server.fault = None
    assert runner.run(corrected) == "verified"
    assert ledger.prepare(ndr, new_slot, confirmed=True) == corrected
    assert server.posts[1] == server.posts[2]
    assert server.posts[0][0] != server.posts[1][0]
    assert len(server.effects) == 1


@pytest.mark.parametrize("state", ["pending", "dispatching", "uncertain", "verified"])
def test_protect_booking(engine, settings, state):
    server = Sandbox()
    runner, ndr = setup(engine, settings, server)
    ledger = runner.ledger
    booking = delivery()
    original = ledger.prepare(ndr, booking, confirmed=True)
    if state == "dispatching":
        server.fault = "crash"
        with pytest.raises(SystemExit):
            runner.run(original)
    elif state != "pending":
        server.fault = "before" if state == "uncertain" else None
        runner.run(original)
    assert ledger.get(original).state == state
    before = history(ledger, original)
    corrected = booking.model_copy(update={"slot": "evening"})
    with pytest.raises(Conflict, match="intent_already_reserved"):
        ledger.prepare(ndr, corrected, confirmed=True)
    assert history(ledger, original) == before
    assert not ledger.get(original).superseded
    assert ledger.prepare(ndr, booking, confirmed=True) == original


def test_restart_after_corrected_booking_commits(engine, settings):
    server = Sandbox()
    runner, ndr, original, new_slot = rejected_booking(engine, settings, server)
    ledger = runner.ledger
    corrected = ledger.prepare(ndr, new_slot, confirmed=True)
    server.fault = "crash"
    with pytest.raises(SystemExit):
        runner.run(corrected)
    saved = ledger.get(corrected)
    assert saved.state == "dispatching"
    assert str(saved.idempotency_key) in server.effects
    make_due(ledger, corrected)
    server.fault = None
    engine.dispose()
    assert recover_once(engine, settings, httpx.MockTransport(server)) == 0
    assert ledger.get(corrected).state == "verified"
    assert ledger.get(corrected).idempotency_key == saved.idempotency_key
    assert history(ledger, corrected)[-1] == "reconciled"
    assert ledger.get(original).superseded
    assert not ledger.due()
    assert len(server.posts) == 2 and len(server.effects) == 1


@pytest.mark.parametrize("failure", ["pin", "422"])
def test_later_rejection_cannot_clear_uncertainty(engine, settings, failure):
    server = Sandbox()
    runner, ndr = setup(engine, settings, server)
    ledger = runner.ledger
    booking = delivery()
    if failure == "pin":
        initial, changed = address("123456"), address("654321")
    else:
        initial, changed = booking, booking.model_copy(update={"slot": "evening"})
    original = ledger.prepare(ndr, initial, confirmed=True)
    server.fault = "before"
    assert runner.run(original) == "uncertain"
    make_due(ledger, original)
    server.fault = "reject"
    server.available = False
    assert runner.run(original) == "review"
    expected = "unserviceable_after_dispatch" if failure == "pin" else "http_422"
    assert history(ledger, original)[-1] == expected
    assert ledger.get(original).attempts == (1 if failure == "pin" else 2)
    with pytest.raises(Conflict, match="intent_already_reserved"):
        ledger.prepare(ndr, changed, confirmed=True)
    assert not ledger.get(original).superseded


def test_generic_review_before_dispatch_is_protected(engine, settings):
    server = Sandbox()
    runner, ndr = setup(engine, settings, server)
    ledger = runner.ledger
    server.history = []
    original = ledger.prepare(ndr, address("123456"), confirmed=True)
    assert runner.run(original) == "review"
    assert history(ledger, original)[-1] == "unsafe_to_dispatch"
    assert not server.posts
    with pytest.raises(Conflict, match="intent_already_reserved"):
        ledger.prepare(ndr, address("654321"), confirmed=True)


def test_old_payload_cannot_return_as_another_revision(engine, settings):
    server = Sandbox()
    runner, ndr, original, new_slot = rejected_booking(engine, settings, server)
    ledger = runner.ledger
    second = ledger.prepare(ndr, new_slot, confirmed=True)
    server.fault = "reject"
    assert runner.run(second) == "rejected"
    with pytest.raises(Conflict, match="stale_revision"):
        ledger.prepare(ndr, delivery(), confirmed=True)
    assert not ledger.get(second).superseded
    third_slot = new_slot.model_copy(update={"slot": "afternoon"})
    third = ledger.prepare(ndr, third_slot, confirmed=True)
    assert ledger.get(third).revision == 3
    assert ledger.get(original).superseded and ledger.get(second).superseded
    server.fault = None
    assert runner.run(third) == "verified"
    assert len({key for key, _ in server.posts}) == 3
    assert len(server.effects) == 1


def test_shipment_conflict_rolls_back_supersession(engine, settings):
    server = Sandbox()
    runner, ndr, original, new_slot = rejected_booking(engine, settings, server)
    ledger = runner.ledger
    other = ledger.prepare(ndr, address("123456"), confirmed=True)
    with pytest.raises(Conflict, match="shipment_busy"):
        ledger.prepare(ndr, new_slot, confirmed=True)
    assert ledger.due() == [other]
    assert not ledger.get(original).superseded
    assert history(ledger, original)[-1] == "http_422"


def test_revision_migration_preserves_old_actions_and_refuses_loss(engine, settings):
    server = Sandbox()
    runner, ndr, original, new_slot = rejected_booking(engine, settings, server)
    ledger = runner.ledger
    saved = ledger.get(original)
    events = history(ledger, original)
    cfg = Config("alembic.ini")
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0001")
        command.upgrade(cfg, "head")
    restored = ledger.get(original)
    assert restored.revision == 1 and not restored.superseded
    assert restored.encrypted_request == saved.encrypted_request
    assert restored.idempotency_key == saved.idempotency_key
    assert history(ledger, original) == events
    corrected = ledger.prepare(ndr, new_slot, confirmed=True)
    with pytest.raises(DBAPIError, match="Cannot downgrade"):
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.downgrade(cfg, "0001")
    assert ledger.get(original).superseded
    assert ledger.get(corrected).revision == 2
    assert runner.run(corrected) == "verified"
