"""Synthetic HTTP test double with idempotent remote effects independent of the ledger."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from pydantic import SecretStr

from backend.database import bind
from backend.dispatch import Dispatcher
from backend.intake import ingest
from backend.ledger import Ledger
from backend.privacy import Vault
from backend.tms.client import TmsClient
from backend.tms.schemas import Event, Reattempt

AWB = "synthetic-awb"
TEST_TIME = "2026-01-05T04:00:00Z"


def delivery():
    date = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)
    if date.weekday() == 6:
        date += timedelta(days=1)
    return Reattempt(date=date, slot="morning")


def event(ref="synthetic-ndr", awb=AWB):
    return dict(
        ndr_id=ref,
        awb=awb,
        brand="test",
        reason_code="CUSTOMER_NOT_REACHABLE",
        attempt_no=1,
        attempted_at=TEST_TIME,
        customer={"preferred_language": None},
    )


def page(data, number=1, next_page=None):
    return dict(data=data, page=number, per_page=50, total=len(data), next_page=next_page)


class Sandbox:
    def __init__(self, key=None):
        self.key = key or uuid4().hex
        self.calls = []
        self.posts = []
        self.effects = {}
        self.before_post = None
        self.fault = None
        self.available = True
        self.history = [dict(at=TEST_TIME, event="DELIVERY_FAILED", detail="synthetic")]
        self.state = dict(
            awb=AWB,
            status="NDR",
            next_attempt=None,
            opted_out=False,
            address=dict(line1="Test house", city="Test city", pincode="123456"),
            payment_mode="COD",
            payment_link=None,
        )

    def __call__(self, request):
        assert request.headers["Authorization"] == "Bearer " + self.key
        self.calls.append(request.method)
        path = request.url.path
        if path == "/v1/ndr":
            return httpx.Response(200, json=page([dict(event(), status="open")]))
        if path.startswith("/v1/pincodes/"):
            return httpx.Response(
                200, json=dict(pincode=path.split("/")[-1], valid=True, serviceable=self.available)
            )
        if request.method == "GET":
            if self.fault == "lost_and_offline" and self.effects:
                return httpx.Response(503)
            assert path == "/v1/shipments/" + AWB
            return httpx.Response(200, json=dict(self.state, timeline=self.history))

        key = request.headers["Idempotency-Key"]
        self.posts.append((key, request.content))
        if self.before_post:
            self.before_post()
        if self.fault == "before":
            raise httpx.ReadTimeout("test")
        if self.fault == "reject":
            return httpx.Response(422)
        if self.fault == "server":
            return httpx.Response(500)
        body = json.loads(request.content)
        if key not in self.effects:
            self.effects[key] = request.content
            suffix = path.split("/")[-1]
            match suffix:
                case "reattempt":
                    assert set(body) == {"date", "slot", "note"}
                    action = "REATTEMPT_SCHEDULED"
                    self.state.update(
                        status=action, next_attempt={"date": body["date"], "slot": body["slot"]}
                    )
                case "address":
                    assert set(body) == {"line1", "city", "landmark", "pincode"}
                    self.state["address"] = body
                    action = "ADDRESS_UPDATED"
                case "payment-mode":
                    assert body == {"mode": "prepaid"}
                    self.state.update(payment_mode="PREPAID_PENDING", payment_link="sensitive-link")
                    action = "PAYMENT_LINK_SENT"
                case "rto":
                    assert set(body) == {"reason"}
                    action = "RTO_CONFIRMED"
                    self.state["status"] = action
                case "opt-out":
                    assert body == {}
                    self.state["opted_out"] = True
                    action = "CUSTOMER_OPTED_OUT"
                case _:
                    raise AssertionError("Unknown route")
            self.history.append(dict(at=datetime.now(UTC).isoformat(), event=action, detail="test"))
        else:
            assert self.effects[key] == request.content
        if self.fault == "broken_json":
            return httpx.Response(200, content=b"invalid")
        if self.fault in ("after", "lost_and_offline"):
            raise httpx.ReadTimeout("response lost")
        if self.fault == "crash":
            raise SystemExit("simulated process exit")
        return httpx.Response(200, json=self.state)


def setup(engine, settings, server):
    vault = Vault(settings)
    tenant = bind(engine, vault, SecretStr(server.key))
    client = TmsClient(engine, tenant, settings, httpx.MockTransport(server))
    dispatcher = Dispatcher(Ledger(engine, tenant, vault), client)
    ndr_id = ingest(engine, tenant, vault, Event.model_validate_json(json.dumps(event())))
    return dispatcher, ndr_id
