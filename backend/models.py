"""PostgreSQL schema. All customer-bearing tables are subject to forced RLS."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}


class Tenant(Base):
    """Only an opaque keyed UUID is enumerable by the recovery process."""

    __tablename__ = "tenants"
    id: Mapped[UUID] = mapped_column(primary_key=True)


class Credential(Base):
    __tablename__ = "credentials"
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    encrypted_key: Mapped[bytes]
    paused_until: Mapped[datetime | None]


class Scoped:
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)


class Reservation(Scoped, Base):
    __tablename__ = "quota_reservations"
    reserved_at: Mapped[datetime]
    __table_args__ = (Index("ix_quota_time", "tenant_id", "reserved_at"),)


class Shipment(Scoped, Base):
    __tablename__ = "shipments"
    awb_digest: Mapped[str]
    encrypted_awb: Mapped[bytes]
    brand: Mapped[str]
    status: Mapped[str | None]
    payment_mode: Mapped[str | None]
    opted_out: Mapped[bool] = mapped_column(default=False)
    observed_at: Mapped[datetime | None]
    __table_args__ = (UniqueConstraint("tenant_id", "awb_digest"),)


class Ndr(Scoped, Base):
    __tablename__ = "ndr_events"
    shipment_id: Mapped[UUID]
    external_digest: Mapped[str]
    reason: Mapped[str]
    language: Mapped[str | None]
    attempt_no: Mapped[int]
    attempted_at: Mapped[datetime]
    observed_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
    __table_args__ = (
        UniqueConstraint("tenant_id", "external_digest"),
        UniqueConstraint("tenant_id", "shipment_id", "id"),
        ForeignKeyConstraint(["tenant_id", "shipment_id"], ["shipments.tenant_id", "shipments.id"]),
        Index("ix_ndr_history", "tenant_id", "shipment_id", "attempted_at"),
    )


class Action(Scoped, Base):
    __tablename__ = "actions"
    shipment_id: Mapped[UUID]
    ndr_id: Mapped[UUID]
    kind: Mapped[str]
    revision: Mapped[int] = mapped_column(server_default=text("1"))
    superseded: Mapped[bool] = mapped_column(server_default=text("false"))
    idempotency_key: Mapped[UUID] = mapped_column(default=uuid4)
    encrypted_request: Mapped[bytes]
    request_digest: Mapped[str]
    baseline_digest: Mapped[str | None]
    baseline_count: Mapped[int | None]
    state: Mapped[str] = mapped_column(default="pending")
    attempts: Mapped[int] = mapped_column(default=0)
    read_failures: Mapped[int] = mapped_column(default=0)
    lease: Mapped[UUID | None]
    due_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
    verified_at: Mapped[datetime | None]
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "shipment_id", "ndr_id"],
            ["ndr_events.tenant_id", "ndr_events.shipment_id", "ndr_events.id"],
        ),
        UniqueConstraint("tenant_id", "ndr_id", "kind", "revision", name="uq_action_revision"),
        UniqueConstraint("tenant_id", "ndr_id", "kind", "request_digest", name="uq_action_payload"),
        CheckConstraint("revision > 0", name="ck_positive_revision"),
        CheckConstraint(
            "NOT superseded OR (lease IS NULL AND verified_at IS NULL AND "
            "((kind = 'address' AND state = 'review' AND attempts = 0) OR "
            "(kind IN ('address','reattempt') AND state = 'rejected' AND attempts = 1)))",
            name="ck_superseded_outcome",
        ),
        Index(
            "one_current_revision",
            "tenant_id",
            "ndr_id",
            "kind",
            unique=True,
            postgresql_where=text("NOT superseded"),
        ),
        UniqueConstraint("tenant_id", "idempotency_key"),
        UniqueConstraint("tenant_id", "shipment_id", "id"),
        CheckConstraint(
            "state IN ('pending','dispatching','uncertain','verified','rejected','review')"
        ),
        Index("ix_actions_due", "tenant_id", "state", "due_at"),
        Index(
            "one_active_change",
            "tenant_id",
            "shipment_id",
            unique=True,
            postgresql_where=text(
                "NOT superseded AND kind <> 'opt-out' "
                "AND state IN ('pending','dispatching','uncertain','review')"
            ),
        ),
    )


class Timeline(Base):
    __tablename__ = "timeline_events"
    sequence: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    tenant_id: Mapped[UUID]
    shipment_id: Mapped[UUID]
    ndr_id: Mapped[UUID]
    action_id: Mapped[UUID | None]
    event: Mapped[str]
    attempt: Mapped[int | None]
    recorded_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "shipment_id", "ndr_id"],
            ["ndr_events.tenant_id", "ndr_events.shipment_id", "ndr_events.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "shipment_id", "action_id"],
            ["actions.tenant_id", "actions.shipment_id", "actions.id"],
        ),
        Index("ix_timeline_shipment", "tenant_id", "shipment_id", "sequence"),
    )
