"""One leased dispatch cycle. A replay is only possible after checking remote state."""

import json
from datetime import timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from backend.database import transaction
from backend.ledger import LEASE, Ledger, LostLease, record, schedule_valid
from backend.models import Action, Ndr, Shipment
from backend.tms.client import MAX_ATTEMPTS, TmsClient, TmsError, jitter, shipment_path
from backend.tms.quota import db_time
from backend.tms.schemas import (
    Attempt,
    CorrectAddress,
    Operation,
    OptOut,
    Prepaid,
    Reattempt,
    Return,
    ShipmentView,
    State,
    parse_operation,
)

# A conservative local cutoff, not a claim about TMS key retention.
REPLAY_WINDOW = timedelta(minutes=10)


def matches(change: Operation, remote: State) -> bool:
    match change:
        case Reattempt():
            return remote.status == change.event and remote.next_attempt == Attempt(
                date=change.date, slot=change.slot
            )
        case CorrectAddress():
            return remote.address.model_dump() == change.model_dump()
        case Prepaid():
            return remote.payment_mode == "PREPAID_PENDING"
        case Return():
            return remote.status == change.event
        case OptOut():
            return remote.opted_out


def observe(db: Session, shipment: Shipment, remote: State) -> None:
    shipment.status = remote.status
    shipment.payment_mode = remote.payment_mode
    shipment.opted_out |= remote.opted_out
    shipment.observed_at = db_time(db)


def finish(db: Session, row: Action, state: str, event: str, delay: float = 0) -> None:
    row.state = state
    row.lease = None
    row.due_at = db_time(db) + timedelta(seconds=delay)
    if state == "verified":
        row.verified_at = db_time(db)
    record(db, row, event)


class Dispatcher:
    def __init__(self, ledger: Ledger, client: TmsClient):
        if ledger.tenant != client.tenant:
            raise ValueError("Tenant mismatch")
        self.ledger = ledger
        self.client = client

    def run(self, action_id: UUID) -> str:
        """A competing caller only observes state. Success strictly means 'verified'."""
        claim = self.ledger.claim(action_id)
        if claim:
            try:
                try:
                    self._process(claim)
                except TmsError as error:
                    self._read_failed(claim, error)
            except LostLease:
                pass  # Only the new owner may persist results.
        return self.ledger.get(action_id).state

    def recover(self) -> int:
        ids = self.ledger.due()
        for action_id in ids:
            self.run(action_id)
        return len(ids)

    def _process(self, claim: Action) -> None:
        vault = self.ledger.vault
        raw = vault.open(claim.encrypted_request)
        if vault.digest(f"{claim.tenant_id}:{claim.ndr_id}", raw) != claim.request_digest:
            raise TmsError("intent_mismatch")
        request = json.loads(raw)
        change = parse_operation(claim.kind, request["body"])
        with transaction(self.ledger.engine, claim.tenant_id) as db:
            shipment = db.get_one(Shipment, (claim.tenant_id, claim.shipment_id))
            ndr = db.get_one(Ndr, (claim.tenant_id, claim.ndr_id))
            awb = vault.open(shipment.encrypted_awb)

        expected = shipment_path(awb) + "/" + change.kind
        if request["method"] != "POST" or request["path"] != expected or claim.kind != change.kind:
            raise TmsError("route_mismatch")

        # On restart check for a committed effect even if the NDR has already closed.
        before = self.client.shipment(awb)
        if claim.attempts and self._reconcile(claim, change, before):
            return
        # Commit observations separately. A later eligibility rejection must never
        # roll back a newly discovered opt-out.
        with self.ledger.owned(claim) as (db, row, local):
            observe(db, local, before)
            local.opted_out |= any(e.event == OptOut.event for e in before.timeline)
            record(db, row, "shipment_checked")
            if local.opted_out and not isinstance(change, OptOut):
                finish(db, row, "review", "suppressed")
                return
        if not isinstance(change, OptOut):
            current = self.client.lookup(awb)
            if (
                current.status != "open"
                or vault.digest(f"{claim.tenant_id}:ndr", current.ndr_id) != ndr.external_digest
            ):
                raise TmsError("stale_ndr")
        if isinstance(change, CorrectAddress):
            pin = self.client.pincode(change.pincode)
            if not (pin.valid and pin.serviceable):
                with self.ledger.owned(claim) as (db, row, _):
                    reason = (
                        "unserviceable" if row.attempts == 0 else "unserviceable_after_dispatch"
                    )
                    finish(db, row, "review", reason)
                return

        self._send(claim, change, before, request["path"], request["body"].encode())

    def _send(
        self, claim: Action, change: Operation, before: ShipmentView, path: str, body: bytes
    ) -> None:
        def mark_dispatched() -> None:
            with self.ledger.owned(claim) as (db, row, local):
                self._check_eligibility(db, row, local, before, change)
                if row.attempts == 0:
                    row.baseline_count = len(before.timeline)
                    row.baseline_digest = self._history(before, row.baseline_count)
                row.state = "dispatching"
                row.attempts += 1
                row.due_at = db_time(db) + LEASE
                record(db, row, "dispatching")

        try:
            result = self.client.write_once(path, body, claim.idempotency_key, mark_dispatched)
        except TmsError as error:
            if error.code == "quota_deferred":
                raise
            with self.ledger.owned(claim) as (db, row, _):
                # A rejection on replay says nothing about a prior ambiguous dispatch.
                if error.code == "http_422" and row.attempts == 1:
                    finish(db, row, "rejected", error.code)
                    return
                if not error.transient and error.code != "invalid_response":
                    finish(db, row, "review", error.code)
                    return
                row.state = "uncertain"
                record(db, row, error.code)
            self._reconcile(claim, change, self.client.shipment(before.awb), after_error=True)
        else:
            with self.ledger.owned(claim) as (db, row, local):
                if result.awb != before.awb or not matches(change, result):
                    finish(db, row, "review", "response_mismatch")
                    return
                observe(db, local, result)
                finish(db, row, "verified", "write_verified")

    @staticmethod
    def _check_eligibility(
        db: Session, row: Action, local: Shipment, before: ShipmentView, change: Operation
    ) -> None:
        now = db_time(db)
        if isinstance(change, OptOut):
            return
        if (
            local.opted_out
            or before.status != "NDR"
            or before.next_attempt is not None
            or not before.timeline
            or before.timeline[-1].event != "DELIVERY_FAILED"
            or any(e.event == OptOut.event for e in before.timeline)
            or not schedule_valid(change, now)
            or now - row.created_at > REPLAY_WINDOW
        ):
            raise TmsError("unsafe_to_dispatch")

    def _history(self, view: ShipmentView, count: int) -> str:
        prefix = [item.model_dump(mode="json") for item in view.timeline[:count]]
        return self.ledger.vault.digest(
            f"{self.ledger.tenant}:history", json.dumps(prefix, sort_keys=True)
        )

    def _reconcile(
        self, claim: Action, change: Operation, view: ShipmentView, after_error: bool = False
    ) -> bool:
        """Return False only when an identical replay can safely proceed this cycle."""
        with self.ledger.owned(claim) as (db, row, local):
            observe(db, local, view)
            count = row.baseline_count
            record(db, row, "reconciliation_read")
            if count is None or self._history(view, count) != row.baseline_digest:
                finish(db, row, "review", "history_changed")
            elif [entry.event for entry in view.timeline[count:]] == [change.event] and matches(
                change, view
            ):
                finish(db, row, "verified", "reconciled")
            elif len(view.timeline) != count or matches(change, view):
                finish(db, row, "review", "conflicting_evidence")
            elif row.attempts >= MAX_ATTEMPTS or db_time(db) - row.created_at > REPLAY_WINDOW:
                finish(db, row, "review", "retry_limit")
            elif after_error:
                finish(db, row, "uncertain", "replay_scheduled", jitter(row.attempts))
            else:
                return False
            return True

    def _read_failed(self, claim: Action, error: TmsError) -> None:
        with self.ledger.owned(claim) as (db, row, _):
            if error.code != "quota_deferred":
                row.read_failures += 1
            if not error.transient or row.read_failures >= MAX_ATTEMPTS:
                finish(db, row, "review", error.code)
            else:
                delay = 10 if error.code == "quota_deferred" else jitter(row.read_failures)
                finish(db, row, "uncertain" if row.attempts else "pending", error.code, delay)
