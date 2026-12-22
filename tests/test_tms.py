import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from backend.database import bind, transaction
from backend.intake import scan
from backend.models import Credential, Ndr, Reservation, Shipment, Timeline
from backend.privacy import Vault
from backend.tms import client as tms
from backend.tms.client import ORIGIN, TmsClient, TmsError
from backend.tms.quota import Quota
from tests.sandbox import AWB, Sandbox, event, page


def make_client(engine, settings, handler, key=None):
    tenant = bind(engine, Vault(settings), SecretStr(key or uuid4().hex))
    return TmsClient(engine, tenant, settings, httpx.MockTransport(handler))


def test_successful_reads_and_binding(engine, settings):
    server = Sandbox()
    client = make_client(engine, settings, server, server.key)
    assert client.lookup(AWB).status == "open"
    assert client.shipment(AWB).status == "NDR"
    assert client.pincode("123456").serviceable
    with pytest.raises(TmsError, match="invalid_pin"):
        client.pincode("12345")
    assert server.calls == ["GET"] * 3


def test_pagination_duplicate_and_rescan(engine, settings):
    rows = [event(str(i), f"s-{i}") for i in range(101)]
    visited = []

    def feed(request):
        assert str(request.url).startswith(ORIGIN + "/v1/ndr?")
        assert request.url.params["per_page"] == "50"
        assert request.url.params["status"] == "open"
        p = int(request.url.params["page"])
        visited.append(p)
        batch = rows[(p - 1) * 50 : p * 50]
        if p == 2 and len(visited) == 2:
            batch[0] = rows[49]  # a shifted page duplicates one row and hides another
        return httpx.Response(200, json=page(batch, p, p + 1 if p < 3 else None))

    key = uuid4().hex
    for expected in [100, 101]:
        client = make_client(engine, settings, feed, key)
        assert scan(engine, Vault(settings), client) == 101
        with transaction(engine, client.tenant) as db:
            for table in (Ndr, Shipment, Timeline):
                assert db.scalar(select(func.count()).select_from(table)) == expected
        client.close()
    assert visited == [1, 2, 3] * 2


def test_pagination_loop_and_wrong_awb(engine, settings):
    client = make_client(
        engine, settings, lambda _: httpx.Response(200, json=page([event()], next_page=1))
    )
    with pytest.raises(TmsError, match="invalid_pagination"):
        list(client.pages())
    with pytest.raises(TmsError, match="ambiguous_ndr"):
        client.lookup("different")


@pytest.mark.parametrize("status", [500, 503, 429, "connect", "timeout"])
def test_transient_recovery(engine, settings, monkeypatch, status):
    requests = []

    def source(request):
        requests.append(request.method)
        if len(requests) == 1:
            if status == "timeout":
                raise httpx.ReadTimeout("synthetic")
            if status == "connect":
                raise httpx.ConnectTimeout("synthetic")
            return httpx.Response(status, headers={"Retry-After": "0"})
        return httpx.Response(200, json=page([event()]))

    waits = []
    monkeypatch.setattr(tms, "jitter", lambda n: waits.append(n) or 0)
    client = make_client(engine, settings, source)
    assert client.lookup(AWB).awb == AWB
    assert waits == [1]
    with transaction(engine, client.tenant) as db:
        assert db.scalar(select(func.count()).select_from(Reservation)) == 2


@pytest.mark.parametrize("status,count", [(401, 1), (422, 1), (302, 1), (500, 3), (200, 1)])
def test_retry_bounds_and_masking(engine, settings, caplog, status, count):
    caplog.set_level(logging.DEBUG)
    key = "canary-key-" + uuid4().hex
    secret = "private-address-canary"
    calls = []

    def source(request):
        calls.append(request.method)
        return httpx.Response(status, json={"detail": secret, "key": key})

    client = make_client(engine, settings, source, key)
    with pytest.raises(TmsError) as exc:
        client.shipment(secret)
    with transaction(engine, client.tenant) as db:
        assert key.encode() not in db.get_one(Credential, client.tenant).encrypted_key
    assert len(calls) == count
    for value in [secret, key]:
        assert value not in str(exc.value) + repr(client.key) + caplog.text


def test_rolling_quota_concurrent_across_process_connections(engine, settings, monkeypatch):
    now = datetime(2026, 1, 1, tzinfo=UTC)
    monkeypatch.setattr("backend.tms.quota.db_time", lambda db: now)
    tenant = bind(engine, Vault(settings), SecretStr("tenant-a"))
    other = bind(engine, Vault(settings), SecretStr("tenant-b"))

    def reserve(_):
        return Quota(engine, tenant).reserve()

    with ThreadPoolExecutor(max_workers=6) as pool:
        delays = list(pool.map(reserve, range(36)))
    assert delays.count(0) == 30
    assert min(x for x in delays if x) > 60
    assert Quota(engine, other).reserve() == 0
    now += timedelta(seconds=59)
    assert reserve(None) > 1
    now += timedelta(seconds=2)
    assert reserve(None) == 0


def test_retry_after_pauses_only_the_same_key(engine, settings, monkeypatch):
    now = datetime(2026, 1, 1, tzinfo=UTC)
    monkeypatch.setattr("backend.tms.quota.db_time", lambda db: now)
    calls = []

    def limited(request):
        calls.append(1)
        return httpx.Response(429, headers={"Retry-After": "90"})

    client = make_client(engine, settings, limited)
    with pytest.raises(TmsError, match="quota_deferred"):
        client.lookup(AWB)
    peer = Quota(engine, client.tenant)
    assert peer.reserve() == 90
    assert len(calls) == 1
    now += timedelta(seconds=90)
    assert peer.reserve() == 0


def test_jitter_bounds(monkeypatch):
    bounds = []
    monkeypatch.setattr(tms.random, "uniform", lambda a, b: bounds.append((a, b)))
    for n in (1, 2, 3):
        tms.jitter(n)
    assert bounds == [(0, 0.25), (0, 0.5), (0, 1.0)]


def test_full_2000_row_feed_crosses_rate_window(engine, settings, monkeypatch):
    now = datetime(2026, 1, 1, tzinfo=UTC)
    sent = []

    def wait(seconds):
        nonlocal now
        now += timedelta(seconds=seconds)

    monkeypatch.setattr("backend.tms.quota.db_time", lambda db: now)
    monkeypatch.setattr("backend.tms.quota.time.sleep", wait)

    def feed(request):
        sent.append(now)
        number = int(request.url.params["page"])
        data = [event(f"n-{number}-{i}", f"a-{number}-{i}") for i in range(50)]
        return httpx.Response(
            200, json=dict(page(data, number, number + 1 if number < 40 else None), total=2000)
        )

    client = make_client(engine, settings, feed)
    assert len({row.ndr_id for batch in client.pages() for row in batch.data}) == 2000
    assert len(sent) == 40 and (sent[30] - sent[0]).total_seconds() >= 60


def test_http_date_retry_and_invalid_value():
    assert tms.retry_after("Mon, 01 Jan 2001 00:00:00 GMT") == 0
    assert tms.retry_after(None) == 60
    assert tms.retry_after("invalid") == 60


def test_no_credential_fallback(engine, settings):
    first = make_client(engine, settings, Sandbox())
    different = settings.model_copy(update={"fingerprint_key": SecretStr("x" * 43 + "=")})
    with pytest.raises(ValueError, match="binding mismatch"):
        TmsClient(engine, first.tenant, different, httpx.MockTransport(Sandbox()))
