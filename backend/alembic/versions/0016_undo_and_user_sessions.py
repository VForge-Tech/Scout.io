"""Deletions that can be undone, and sign-in sessions that can be revoked

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-26

Only adds things. While the previous release still runs it shows rows that this
one has marked as deleted, until they are removed.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

CONTEXT = "NULLIF(current_setting('app.current_org_id', true), '')::uuid"
PLATFORM = "current_setting('app.is_platform_admin', true) = 'true'"
UNDOABLE = ("chatbots", "knowledge_sources", "policies")
UUID = postgresql.UUID(as_uuid=True)
TIME = sa.DateTime(timezone=True)


def upgrade() -> None:
    for table in UNDOABLE:
        op.add_column(table, sa.Column("deletion_id", UUID, nullable=True))

    op.create_table(
        "user_sessions",
        sa.Column("id", UUID, primary_key=True),
        sa.Column(
            "organization_id",
            UUID,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_id", UUID, nullable=False),
        sa.Column("previous_token_id", UUID, nullable=True),
        sa.Column("rotated_at", TIME, nullable=True),
        sa.Column("created_at", TIME, server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", TIME, nullable=False),
        sa.Column("revoked_at", TIME, nullable=True),
    )
    for column in ("organization_id", "user_id", "expires_at"):
        op.create_index(f"ix_user_sessions_{column}", "user_sessions", [column])

    if op.get_bind().dialect.name != "postgresql":
        return
    for policy, condition in (
        ("org_isolation_policy", f"organization_id = {CONTEXT}"),
        ("platform_admin_bypass", PLATFORM),
    ):
        op.execute(
            f"CREATE POLICY {policy} ON user_sessions FOR ALL "
            f"USING ({condition}) WITH CHECK ({condition})"
        )
    op.execute("ALTER TABLE user_sessions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE user_sessions FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    """Rows that were deleted but not yet removed become visible again."""
    op.drop_table("user_sessions")
    for table in UNDOABLE:
        op.drop_column(table, "deletion_id")
