"""Allow confirmed corrections without rewriting prior intents."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

ACTIVE = "kind <> 'opt-out' AND state IN ('pending','dispatching','uncertain','review')"
SCOPE = ["tenant_id", "ndr_id", "kind"]


def upgrade() -> None:
    op.add_column(
        "actions", sa.Column("revision", sa.Integer(), nullable=False, server_default="1")
    )
    op.add_column(
        "actions", sa.Column("superseded", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.create_check_constraint("ck_positive_revision", "actions", "revision > 0")
    op.create_check_constraint(
        "ck_superseded_outcome",
        "actions",
        "NOT superseded OR (lease IS NULL AND verified_at IS NULL AND "
        "((kind = 'address' AND state = 'review' AND attempts = 0) OR "
        "(kind IN ('address','reattempt') AND state = 'rejected' AND attempts = 1)))",
    )
    op.create_unique_constraint("uq_action_revision", "actions", [*SCOPE, "revision"])
    op.create_unique_constraint("uq_action_payload", "actions", [*SCOPE, "request_digest"])
    op.create_index(
        "one_current_revision",
        "actions",
        SCOPE,
        unique=True,
        postgresql_where=sa.text("NOT superseded"),
    )
    op.execute("""
        CREATE TRIGGER freeze_revision BEFORE UPDATE OF revision
        ON actions FOR EACH ROW EXECUTE FUNCTION reject_intent_change()
    """)
    op.drop_constraint("actions_tenant_id_ndr_id_kind_key", "actions", type_="unique")
    op.drop_index("one_active_change", table_name="actions")
    op.create_index(
        "one_active_change",
        "actions",
        ["tenant_id", "shipment_id"],
        unique=True,
        postgresql_where=sa.text("NOT superseded AND " + ACTIVE),
    )


def downgrade() -> None:
    # Test uniqueness across all tenants via DDL. A SELECT could miss rows under forced RLS.
    op.execute("""
        DO $$ BEGIN
            ALTER TABLE actions ADD CONSTRAINT actions_tenant_id_ndr_id_kind_key
                UNIQUE (tenant_id, ndr_id, kind);
        EXCEPTION WHEN unique_violation THEN
            RAISE EXCEPTION 'Cannot downgrade to 0001 while action revisions exist';
        END $$
    """)
    op.drop_index("one_active_change", table_name="actions")
    op.create_index(
        "one_active_change",
        "actions",
        ["tenant_id", "shipment_id"],
        unique=True,
        postgresql_where=sa.text(ACTIVE),
    )
    op.execute("DROP TRIGGER freeze_revision ON actions")
    op.drop_index("one_current_revision", table_name="actions")
    op.drop_constraint("uq_action_payload", "actions", type_="unique")
    op.drop_constraint("uq_action_revision", "actions", type_="unique")
    op.drop_constraint("ck_superseded_outcome", "actions", type_="check")
    op.drop_constraint("ck_positive_revision", "actions", type_="check")
    op.drop_column("actions", "superseded")
    op.drop_column("actions", "revision")
