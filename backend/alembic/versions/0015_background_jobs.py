"""Background jobs, idempotency keys and inbound events

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-26

Only adds things, so the previous release keeps working.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

CONTEXT = "NULLIF(current_setting('app.current_org_id', true), '')::uuid"
PLATFORM = "current_setting('app.is_platform_admin', true) = 'true'"
TABLES = ("background_jobs", "idempotency_keys", "inbound_events")
JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
UUID = postgresql.UUID(as_uuid=True)
TIME = sa.DateTime(timezone=True)
UNFINISHED = {
    "postgresql_where": sa.text("finished_at IS NULL"),
    "sqlite_where": sa.text("finished_at IS NULL"),
}


def _organization(**options) -> sa.Column:
    return sa.Column(
        "organization_id", UUID, sa.ForeignKey("organizations.id", ondelete="CASCADE"), **options
    )


def upgrade() -> None:
    op.create_table(
        "background_jobs",
        sa.Column("id", UUID, primary_key=True),
        _organization(nullable=True),
        sa.Column("kind", sa.String(50), nullable=False),
        sa.Column("subject_id", UUID, nullable=True),
        sa.Column("payload", JSON, nullable=False),
        sa.Column("unique_key", sa.String(200), nullable=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("due_at", TIME, nullable=False),
        sa.Column("lease", UUID, nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", TIME, server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", TIME, nullable=True),
    )
    op.create_index("ix_background_jobs_due", "background_jobs", ["due_at"], **UNFINISHED)
    op.create_index(
        "uq_background_jobs_unfinished",
        "background_jobs",
        ["unique_key"],
        unique=True,
        **UNFINISHED,
    )
    op.create_index("ix_background_jobs_finished_at", "background_jobs", ["finished_at"])
    op.create_index("ix_background_jobs_organization_id", "background_jobs", ["organization_id"])
    op.create_index(
        "ix_background_jobs_subject_id_created_at_id",
        "background_jobs",
        ["subject_id", "created_at", "id"],
    )
    op.create_table(
        "idempotency_keys",
        _organization(primary_key=True),
        sa.Column("key", sa.String(255), primary_key=True),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("response", JSON, nullable=True),
        sa.Column("created_at", TIME, server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_idempotency_keys_created_at", "idempotency_keys", ["created_at"])
    op.create_table(
        "inbound_events",
        sa.Column("provider", sa.String(30), primary_key=True),
        sa.Column("event_id", sa.String(100), primary_key=True),
        _organization(nullable=True),
        sa.Column("received_at", TIME, server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_inbound_events_organization_id", "inbound_events", ["organization_id"])
    op.create_index("ix_inbound_events_received_at", "inbound_events", ["received_at"])

    op.add_column("knowledge_sources", sa.Column("sync_error", sa.String(500), nullable=True))
    op.add_column("organizations", sa.Column("billing_event_at", TIME, nullable=True))
    op.add_column("usage_billing_records", sa.Column("report_started_at", TIME, nullable=True))

    if op.get_bind().dialect.name != "postgresql":
        return
    for table in TABLES:
        for policy, condition in (
            ("org_isolation_policy", f"organization_id = {CONTEXT}"),
            ("platform_admin_bypass", PLATFORM),
        ):
            op.execute(
                f"CREATE POLICY {policy} ON {table} FOR ALL "
                f"USING ({condition}) WITH CHECK ({condition})"
            )
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_column("usage_billing_records", "report_started_at")
    op.drop_column("organizations", "billing_event_at")
    op.drop_column("knowledge_sources", "sync_error")
    for table in TABLES:
        op.drop_table(table)
