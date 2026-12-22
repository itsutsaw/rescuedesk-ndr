"""Ingest failure snapshots without overwriting live shipment state."""

from uuid import UUID

from sqlalchemy import Engine, select
from sqlalchemy.dialects.postgresql import insert

from backend.database import transaction
from backend.models import Ndr, Shipment, Timeline
from backend.privacy import Vault
from backend.tms.client import TmsClient, TmsError
from backend.tms.schemas import Event


def ingest(engine: Engine, tenant: UUID, vault: Vault, event: Event) -> UUID:
    awb = vault.digest(f"{tenant}:awb", event.awb)
    external = vault.digest(f"{tenant}:ndr", event.ndr_id)
    with transaction(engine, tenant) as db:
        db.execute(
            insert(Shipment)
            .values(
                tenant_id=tenant,
                awb_digest=awb,
                encrypted_awb=vault.seal(event.awb),
                brand=event.brand,
            )
            .on_conflict_do_nothing()
        )
        shipment_id = db.scalar(
            select(Shipment.id).where(Shipment.tenant_id == tenant, Shipment.awb_digest == awb)
        )
        ndr_id = db.scalar(
            insert(Ndr)
            .values(
                tenant_id=tenant,
                shipment_id=shipment_id,
                external_digest=external,
                reason=event.reason_code,
                attempt_no=event.attempt_no,
                attempted_at=event.attempted_at,
                language=event.customer.preferred_language,
            )
            .on_conflict_do_nothing()
            .returning(Ndr.id)
        )
        if ndr_id is None:
            existing = db.scalars(
                select(Ndr).where(Ndr.tenant_id == tenant, Ndr.external_digest == external)
            ).one()
            if existing.shipment_id != shipment_id or existing.attempted_at != event.attempted_at:
                raise TmsError("inconsistent_event")
            return existing.id
        db.add(Timeline(tenant_id=tenant, shipment_id=shipment_id, ndr_id=ndr_id, event="ingested"))
        return ndr_id


def scan(engine: Engine, vault: Vault, client: TmsClient) -> int:
    """Restart at page one on each pass to repair shifting pages. Count rows seen."""
    seen = 0
    for page in client.pages():
        for event in page.data:
            ingest(engine, client.tenant, vault, event)
            seen += 1
    return seen
