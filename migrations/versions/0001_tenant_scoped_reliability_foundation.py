"""tenant-scoped reliability foundation

Revision ID: 0001
Revises:
Create Date: 2026-12-22 10:54:37.358563

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "tenants", sa.Column("id", sa.Uuid(), nullable=False), sa.PrimaryKeyConstraint("id")
    )
    op.create_table(
        "credentials",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("encrypted_key", sa.LargeBinary(), nullable=False),
        sa.Column("paused_until", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
        ),
        sa.PrimaryKeyConstraint("tenant_id"),
    )
    op.create_table(
        "quota_reservations",
        sa.Column("reserved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id"),
    )
    op.create_index(
        "ix_quota_time", "quota_reservations", ["tenant_id", "reserved_at"], unique=False
    )
    op.create_table(
        "shipments",
        sa.Column("awb_digest", sa.String(), nullable=False),
        sa.Column("encrypted_awb", sa.LargeBinary(), nullable=False),
        sa.Column("brand", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=True),
        sa.Column("payment_mode", sa.String(), nullable=True),
        sa.Column("opted_out", sa.Boolean(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id"),
        sa.UniqueConstraint("tenant_id", "awb_digest"),
    )
    op.create_table(
        "ndr_events",
        sa.Column("shipment_id", sa.Uuid(), nullable=False),
        sa.Column("external_digest", sa.String(), nullable=False),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("language", sa.String(), nullable=True),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "observed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "shipment_id"],
            ["shipments.tenant_id", "shipments.id"],
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id"),
        sa.UniqueConstraint("tenant_id", "external_digest"),
        sa.UniqueConstraint("tenant_id", "shipment_id", "id"),
    )
    op.create_index(
        "ix_ndr_history", "ndr_events", ["tenant_id", "shipment_id", "attempted_at"], unique=False
    )
    op.create_table(
        "actions",
        sa.Column("shipment_id", sa.Uuid(), nullable=False),
        sa.Column("ndr_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("encrypted_request", sa.LargeBinary(), nullable=False),
        sa.Column("request_digest", sa.String(), nullable=False),
        sa.Column("baseline_digest", sa.String(), nullable=True),
        sa.Column("baseline_count", sa.Integer(), nullable=True),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("read_failures", sa.Integer(), nullable=False),
        sa.Column("lease", sa.Uuid(), nullable=True),
        sa.Column(
            "due_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "state IN ('pending','dispatching','uncertain','verified','rejected','review')"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "shipment_id", "ndr_id"],
            ["ndr_events.tenant_id", "ndr_events.shipment_id", "ndr_events.id"],
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id"),
        sa.UniqueConstraint("tenant_id", "idempotency_key"),
        sa.UniqueConstraint("tenant_id", "ndr_id", "kind"),
        sa.UniqueConstraint("tenant_id", "shipment_id", "id"),
    )
    op.create_index("ix_actions_due", "actions", ["tenant_id", "state", "due_at"], unique=False)
    op.create_index(
        "one_active_change",
        "actions",
        ["tenant_id", "shipment_id"],
        unique=True,
        postgresql_where=sa.text(
            "kind <> 'opt-out' AND state IN ('pending','dispatching','uncertain','review')"
        ),
    )
    op.create_table(
        "timeline_events",
        sa.Column("sequence", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("shipment_id", sa.Uuid(), nullable=False),
        sa.Column("ndr_id", sa.Uuid(), nullable=False),
        sa.Column("action_id", sa.Uuid(), nullable=True),
        sa.Column("event", sa.String(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=True),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "shipment_id", "action_id"],
            ["actions.tenant_id", "actions.shipment_id", "actions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "shipment_id", "ndr_id"],
            ["ndr_events.tenant_id", "ndr_events.shipment_id", "ndr_events.id"],
        ),
        sa.PrimaryKeyConstraint("sequence"),
    )
    op.create_index(
        "ix_timeline_shipment",
        "timeline_events",
        ["tenant_id", "shipment_id", "sequence"],
        unique=False,
    )
    # The directory exposes only opaque tenant UUIDs to the recovery loop.
    scope = "tenant_id = nullif(current_setting('rescuedesk.tenant', true), '')::uuid"
    for table in (
        "credentials",
        "quota_reservations",
        "shipments",
        "ndr_events",
        "actions",
        "timeline_events",
    ):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        if table == "timeline_events":
            op.execute(f"CREATE POLICY read_events ON {table} FOR SELECT USING ({scope})")
            op.execute(f"CREATE POLICY append_events ON {table} FOR INSERT WITH CHECK ({scope})")
        else:
            op.execute(
                f"CREATE POLICY tenant_scope ON {table} USING ({scope}) WITH CHECK ({scope})"
            )

    # Freeze the intent, including its routing and tenant binding, across deployments.
    op.execute("""
        CREATE FUNCTION reject_intent_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'immutable action intent';
        END $$""")
    op.execute("""
        CREATE TRIGGER freeze_intent BEFORE UPDATE OF
          tenant_id, id, shipment_id, ndr_id, kind, idempotency_key,
          encrypted_request, request_digest, created_at
        ON actions FOR EACH ROW EXECUTE FUNCTION reject_intent_change()""")


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_timeline_shipment", table_name="timeline_events")
    op.drop_table("timeline_events")
    op.drop_index(
        "one_active_change",
        table_name="actions",
        postgresql_where=sa.text(
            "kind <> 'opt-out' AND state IN ('pending','dispatching','uncertain','review')"
        ),
    )
    op.drop_index("ix_actions_due", table_name="actions")
    op.drop_table("actions")
    op.execute("DROP FUNCTION reject_intent_change()")
    op.drop_index("ix_ndr_history", table_name="ndr_events")
    op.drop_table("ndr_events")
    op.drop_table("shipments")
    op.drop_index("ix_quota_time", table_name="quota_reservations")
    op.drop_table("quota_reservations")
    op.drop_table("credentials")
    op.drop_table("tenants")
