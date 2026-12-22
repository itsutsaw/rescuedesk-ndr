import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm.exc import NoResultFound

from backend.database import transaction
from backend.dispatch import Dispatcher
from backend.intake import ingest
from backend.ledger import Conflict, LostLease, schedule_valid
from backend.models import Action, Ndr, Shipment, Timeline
from backend.tms.schemas import CorrectAddress, OptOut, Prepaid, Reattempt, Return
from backend.worker import recover_once
from tests.sandbox import AWB, Sandbox, delivery, setup


def entries(engine, tenant):
    with transaction(engine, tenant) as db:
        return list(db.scalars(select(Timeline.event).order_by(Timeline.sequence)))


def expire(engine, ledger, action_id):
    with transaction(engine, ledger.tenant) as db:
        db.get_one(Action, (ledger.tenant, action_id)).due_at = datetime.now(UTC) - timedelta(
            seconds=1
        )


def test_commit_before_write_and_deduplication(engine, settings):
    server = Sandbox()
    runner, ndr = setup(engine, settings, server)
    ledger = runner.ledger
    change = delivery()
    with pytest.raises(Conflict):
        ledger.prepare(ndr, change, confirmed=False)
    action_id = ledger.prepare(ndr, change, confirmed=True)

    def inspect():
        # A different connection sees this row while the HTTP call is in flight.
        saved = ledger.get(action_id)
        assert saved.state == "dispatching"
        key, body = server.posts[-1]
        assert str(saved.idempotency_key) == key
        assert json.loads(ledger.vault.open(saved.encrypted_request))["body"].encode() == body

    server.before_post = inspect
    assert runner.run(action_id) == "verified"
    assert ledger.prepare(ndr, change, confirmed=True) == action_id
    assert runner.run(action_id) == "verified"
    with pytest.raises(Conflict):
        ledger.prepare(ndr, change.model_copy(update={"slot": "evening"}), confirmed=True)
    assert len(server.posts) == 1
    assert entries(engine, ledger.tenant) == [
        "ingested",
        "reserved",
        "claimed",
        "shipment_checked",
        "dispatching",
        "write_verified",
    ]
    with pytest.raises(DBAPIError):
        with transaction(engine, ledger.tenant) as db:
            db.get_one(Action, (ledger.tenant, action_id)).encrypted_request = b"changed"


def test_lost_response_reconciles_without_second_post(engine, settings):
    server = Sandbox()
    server.fault = "after"
    runner, ndr = setup(engine, settings, server)
    action_id = runner.ledger.prepare(ndr, delivery(), confirmed=True)
    assert runner.run(action_id) == "verified"
    assert len(server.posts) == len(server.effects) == 1
    assert entries(engine, runner.ledger.tenant)[-3:] == [
        "network",
        "reconciliation_read",
        "reconciled",
    ]


@pytest.mark.parametrize("stage", ["reserved", "crash", "before"])
def test_restart(engine, settings, stage):
    server = Sandbox()
    runner, ndr = setup(engine, settings, server)
    ledger = runner.ledger
    action_id = ledger.prepare(ndr, delivery(), confirmed=True)
    if stage == "crash":
        server.fault = "crash"
        with pytest.raises(SystemExit):
            runner.run(action_id)
        assert ledger.get(action_id).state == "dispatching"
        expire(engine, ledger, action_id)
    if stage == "before":
        server.fault = "before"
        assert runner.run(action_id) == "uncertain"
        expire(engine, ledger, action_id)
    server.fault = None
    runner.client.close()
    engine.dispose()
    assert recover_once(engine, settings, httpx.MockTransport(server)) == 0
    assert ledger.get(action_id).state == "verified"
    assert recover_once(engine, settings, httpx.MockTransport(server)) == 0
    assert len(server.effects) == 1
    assert len(server.posts) == (2 if stage == "before" else 1)
    assert len(set(server.posts)) == 1


def test_conflicting_remote_booking_is_held(engine, settings):
    server = Sandbox()
    runner, ndr = setup(engine, settings, server)
    action_id = runner.ledger.prepare(ndr, delivery(), confirmed=True)
    server.fault = "crash"
    with pytest.raises(SystemExit):
        runner.run(action_id)
    server.state["next_attempt"]["slot"] = "evening"
    expire(engine, runner.ledger, action_id)
    assert runner.run(action_id) == "review"
    assert len(server.posts) == 1


def test_parallel_duplicates(engine, settings):
    server = Sandbox()
    runner, ndr = setup(engine, settings, server)
    other, same = setup(engine, settings, server)
    assert same == ndr
    barrier = threading.Barrier(2)
    gate = threading.Event()
    entered = threading.Event()

    def block():
        entered.set()
        assert gate.wait(15)

    server.before_post = block

    def prepare(target):
        barrier.wait(timeout=15)
        return target.ledger.prepare(ndr, delivery(), confirmed=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(prepare, [runner, other])
        assert a == b
        future = pool.submit(runner.run, a)
        try:
            assert entered.wait(15)
            assert other.run(b) == "dispatching"
        finally:
            gate.set()
        assert future.result() == "verified"
    assert len(server.posts) == len(server.effects) == 1
    assert entries(engine, runner.ledger.tenant).count("reserved") == 1


def test_expired_owner_and_pending_optout(engine, settings):
    server = Sandbox()
    runner, ndr = setup(engine, settings, server)
    ledger = runner.ledger
    a = ledger.prepare(ndr, delivery(), confirmed=True)
    old = ledger.claim(a)
    expire(engine, ledger, a)
    current = ledger.claim(a)
    assert current.lease != old.lease
    with pytest.raises(LostLease), ledger.owned(old):
        pytest.fail("stale owner")
    stop = ledger.prepare(ndr, OptOut(), confirmed=False)
    expire(engine, ledger, a)
    assert runner.run(a) == "review"
    assert runner.run(stop) == "verified"
    assert len(server.posts) == 1 and server.posts[0][1] == b"{}"


@pytest.mark.parametrize("fault,state,count", [("server", "review", 3), ("reject", "rejected", 1)])
def test_retry_limit_and_validation_failure(engine, settings, fault, state, count):
    server = Sandbox()
    server.fault = fault
    runner, ndr = setup(engine, settings, server)
    a = runner.ledger.prepare(ndr, delivery(), confirmed=True)
    for _ in range(4):
        expire(engine, runner.ledger, a)
        runner.run(a)
    assert runner.ledger.get(a).state == state
    assert len(server.posts) == count and len(set(server.posts)) == 1


def correction():
    return CorrectAddress(
        line1="Protected test line", landmark="Test gate", city="Test city", pincode="123456"
    )


@pytest.mark.parametrize(
    "change", [correction(), Prepaid(), Return(reason="Customer declined delivery"), OptOut()]
)
def test_other_mutations_and_lost_ack(engine, settings, change):
    server = Sandbox()
    server.fault = "after"
    runner, ndr = setup(engine, settings, server)
    a = runner.ledger.prepare(ndr, change, confirmed=True)
    assert runner.run(a) == "verified"
    assert len(server.posts) == 1 and server.history[-1]["event"] == change.event
    assert b"Protected test line" not in runner.ledger.get(a).encrypted_request


def test_unserviceable_never_writes(engine, settings):
    server = Sandbox()
    server.available = False
    runner, ndr = setup(engine, settings, server)
    a = runner.ledger.prepare(ndr, correction(), confirmed=True)
    assert runner.run(a) == "review" and not server.posts


def test_tenant_isolation_and_duplicate_event(engine, settings):
    a, b = Sandbox(), Sandbox()
    first, ndr = setup(engine, settings, a)
    second, same_external = setup(engine, settings, b)
    assert first.ledger.tenant != second.ledger.tenant
    assert ndr != same_external
    assert ingest(engine, first.ledger.tenant, first.ledger.vault, first.client.lookup(AWB)) == ndr
    action = first.ledger.prepare(ndr, delivery(), confirmed=True)
    with pytest.raises(NoResultFound):
        second.ledger.get(action)
    with pytest.raises(NoResultFound):
        second.ledger.prepare(ndr, delivery(), confirmed=True)
    with pytest.raises(ValueError):
        Dispatcher(first.ledger, second.client)
    with transaction(engine, second.ledger.tenant) as db:
        assert not list(db.scalars(select(Action)))
        assert list(db.scalars(select(Ndr.id))) == [same_external]
        assert AWB.encode() not in db.scalar(select(Shipment.encrypted_awb))
    with engine.connect() as conn:
        assert not conn.execute(select(Shipment)).all()
    assert first.run(action) == "verified"
    assert (
        second.run(second.ledger.prepare(same_external, delivery(), confirmed=True)) == "verified"
    )
    assert a.posts[0][0] != b.posts[0][0]
    assert entries(engine, first.ledger.tenant).count("ingested") == 1


@pytest.mark.parametrize(
    "offset,allowed", [(-1, False), (0, True), (1, False), (2, True), (3, True), (4, False)]
)
def test_ist_schedule_boundaries(offset, allowed):
    now = datetime(2026, 1, 2, 19, tzinfo=UTC)  # Saturday in India
    change = Reattempt(date=now.date() + timedelta(days=1 + offset), slot="evening")
    assert schedule_valid(change, now) == allowed


def test_rewritten_history_and_historical_booking(engine, settings):
    server = Sandbox()
    server.history.insert(0, dict(server.history[0], event="REATTEMPT_SCHEDULED"))
    server.fault = "before"
    runner, ndr = setup(engine, settings, server)
    action = runner.ledger.prepare(ndr, delivery(), confirmed=True)
    assert runner.run(action) == "uncertain"
    server.history[0]["detail"] = "different history"
    expire(engine, runner.ledger, action)
    assert runner.run(action) == "review"
    assert len(server.posts) == 1
    assert entries(engine, runner.ledger.tenant)[-1] == "history_changed"


def test_uncertain_replay_expires(engine, settings, monkeypatch):
    server = Sandbox()
    server.fault = "before"
    runner, ndr = setup(engine, settings, server)
    action = runner.ledger.prepare(ndr, delivery(), confirmed=True)
    assert runner.run(action) == "uncertain"
    expire(engine, runner.ledger, action)
    monkeypatch.setattr("backend.dispatch.REPLAY_WINDOW", timedelta(0))
    assert runner.run(action) == "review"
    assert len(server.posts) == 1


def test_recovery_after_bad_success_body(engine, settings):
    server = Sandbox()
    server.fault = "broken_json"
    runner, ndr = setup(engine, settings, server)
    action = runner.ledger.prepare(ndr, delivery(), confirmed=True)
    assert runner.run(action) == "verified"
    assert len(server.posts) == 1
    assert "invalid_response" in entries(engine, runner.ledger.tenant)


def test_opt_out_survives_rejection_and_blocks_future_booking(engine, settings):
    server = Sandbox()
    server.fault = "server"
    runner, ndr = setup(engine, settings, server)
    stop = runner.ledger.prepare(ndr, OptOut(), confirmed=False)
    assert runner.run(stop) == "uncertain"
    with pytest.raises(Conflict):
        runner.ledger.prepare(ndr, delivery(), confirmed=True)
    assert len(server.posts) == 1 and server.posts[0][1] == b"{}"


def test_conflicting_change_and_append_only_timeline(engine, settings):
    server = Sandbox()
    runner, ndr = setup(engine, settings, server)
    runner.ledger.prepare(ndr, delivery(), confirmed=True)
    with pytest.raises(Conflict):
        runner.ledger.prepare(ndr, Prepaid(), confirmed=True)
    with transaction(engine, runner.ledger.tenant) as db:
        assert db.execute(Timeline.__table__.delete()).rowcount == 0
    assert entries(engine, runner.ledger.tenant) == ["ingested", "reserved"]


def test_remote_opt_out_beats_local_booking(engine, settings):
    server = Sandbox()
    server.state["opted_out"] = True
    runner, ndr = setup(engine, settings, server)
    action = runner.ledger.prepare(ndr, delivery(), confirmed=True)
    assert runner.run(action) == "review"
    assert not server.posts
    with transaction(engine, runner.ledger.tenant) as db:
        assert db.scalar(select(Shipment.opted_out)) is True


def test_failed_reconciliation_read_then_restart(engine, settings):
    server = Sandbox()
    server.fault = "lost_and_offline"
    runner, ndr = setup(engine, settings, server)
    action = runner.ledger.prepare(ndr, delivery(), confirmed=True)
    assert runner.run(action) == "uncertain"
    expire(engine, runner.ledger, action)
    server.fault = None
    engine.dispose()
    assert recover_once(engine, settings, httpx.MockTransport(server)) == 0
    assert runner.ledger.get(action).state == "verified"
    assert len(server.posts) == 1


def test_migration_roundtrip_on_empty_test_schema(engine):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    from backend.models import Base

    with engine.begin() as connection:
        cfg = Config("alembic.ini")
        cfg.attributes["connection"] = connection
        command.downgrade(cfg, "base")
        assert inspect(connection).get_table_names() == ["alembic_version"]
        command.upgrade(cfg, "head")
        assert set(inspect(connection).get_table_names()) == set(Base.metadata.tables) | {
            "alembic_version"
        }
