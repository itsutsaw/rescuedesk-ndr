"""Durable action identity, conflict detection and worker leases."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from backend.database import transaction
from backend.models import Action, Ndr, Shipment, Timeline
from backend.privacy import Vault
from backend.tms.client import shipment_path
from backend.tms.quota import db_time
from backend.tms.schemas import Operation, OptOut, Reattempt

ACTIVE = ("pending", "dispatching", "uncertain")
LEASE = timedelta(seconds=90)


class Conflict(Exception):
    """A different or ineligible change needs explicit human review."""


class LostLease(Exception):
    """Another process took over before this worker could commit."""


def record(db: Session, action: Action, event: str) -> None:
    db.add(
        Timeline(
            tenant_id=action.tenant_id,
            shipment_id=action.shipment_id,
            ndr_id=action.ndr_id,
            action_id=action.id,
            event=event,
            attempt=action.attempts,
        )
    )


def schedule_valid(change: Operation, now: datetime) -> bool:
    if not isinstance(change, Reattempt):
        return True
    today = now.astimezone(ZoneInfo("Asia/Kolkata")).date()
    return 0 <= (change.date - today).days <= 3 and change.date.weekday() != 6


class Ledger:
    def __init__(self, engine: Engine, tenant: UUID, vault: Vault):
        self.engine = engine
        self.tenant = tenant
        self.vault = vault

    def prepare(self, ndr_id: UUID, change: Operation, *, confirmed: bool) -> UUID:
        """Persist an already confirmed command. STOP needs no further confirmation."""
        stop = isinstance(change, OptOut)
        if not stop and not confirmed:
            raise Conflict("confirmation_required")
        with transaction(self.engine, self.tenant) as db:
            ndr = db.get_one(Ndr, (self.tenant, ndr_id))
            shipment = db.get_one(Shipment, (self.tenant, ndr.shipment_id), with_for_update=True)
            awb = self.vault.open(shipment.encrypted_awb)
            path = shipment_path(awb) + "/" + change.kind
            request = json.dumps(
                {"method": "POST", "path": path, "body": change.model_dump_json()},
                sort_keys=True,
                separators=(",", ":"),
            )
            digest = self.vault.digest(f"{self.tenant}:{ndr_id}", request)
            existing = db.scalar(
                select(Action).where(
                    Action.tenant_id == self.tenant,
                    Action.ndr_id == ndr_id,
                    Action.kind == change.kind,
                )
            )
            if existing:
                if existing.request_digest != digest:
                    raise Conflict("intent_already_reserved")
                return existing.id

            if stop:
                shipment.opted_out = True
            else:
                if shipment.opted_out or not schedule_valid(change, db_time(db)):
                    raise Conflict("ineligible")
                other = db.scalar(
                    select(Action.id).where(
                        Action.tenant_id == self.tenant,
                        Action.shipment_id == shipment.id,
                        Action.state.in_((*ACTIVE, "review")),
                        Action.kind != "opt-out",
                    )
                )
                if other:
                    raise Conflict("shipment_busy")

            action = Action(
                tenant_id=self.tenant,
                ndr_id=ndr_id,
                shipment_id=shipment.id,
                kind=change.kind,
                encrypted_request=self.vault.seal(request),
                request_digest=digest,
            )
            db.add(action)
            db.flush()
            record(db, action, "reserved")
            return action.id

    def claim(self, action_id: UUID) -> Action | None:
        with transaction(self.engine, self.tenant) as db:
            action = db.get_one(Action, (self.tenant, action_id), with_for_update=True)
            now = db_time(db)
            if action.state not in ACTIVE or action.due_at > now:
                return None
            record(db, action, "lease_recovered" if action.lease else "claimed")
            action.lease = uuid4()
            action.due_at = now + LEASE
            return action

    @contextmanager
    def owned(self, claim: Action) -> Iterator[tuple[Session, Action, Shipment]]:
        """Fence both the send marker and final result against expired leases."""
        with transaction(self.engine, self.tenant) as db:
            shipment = db.get_one(Shipment, (self.tenant, claim.shipment_id), with_for_update=True)
            action = db.get_one(Action, (self.tenant, claim.id), with_for_update=True)
            if action.lease != claim.lease or action.due_at <= db_time(db):
                raise LostLease
            yield db, action, shipment

    def due(self, limit: int = 50) -> list[UUID]:
        with transaction(self.engine, self.tenant) as db:
            return list(
                db.scalars(
                    select(Action.id)
                    .where(
                        Action.tenant_id == self.tenant,
                        Action.state.in_(ACTIVE),
                        Action.due_at <= db_time(db),
                    )
                    .order_by((Action.kind == "opt-out").desc(), Action.due_at)
                    .limit(limit)
                )
            )

    def get(self, action_id: UUID) -> Action:
        with transaction(self.engine, self.tenant) as db:
            return db.get_one(Action, (self.tenant, action_id))
