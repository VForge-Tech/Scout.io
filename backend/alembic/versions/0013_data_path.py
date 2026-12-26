"""Indexes for the tenant queries, message counts, suspension

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-26

Only adds things, so the previous release keeps working. Building the indexes
blocks writes to a table until its index is ready; see docs/plan/STATUS.md for how
long that took on a million messages.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEXES = {
    "users": [("organization_id",)],
    "chatbots": [("organization_id", "created_at", "id")],
    "policies": [("organization_id", "created_at", "id"), ("chatbot_id",)],
    "knowledge_sources": [
        ("organization_id", "created_at", "id"),
        ("chatbot_id", "created_at", "id"),
    ],
    "sessions": [("organization_id", "started_at", "id"), ("chatbot_id", "started_at")],
    "messages": [("session_id", "created_at", "id")],
    "llm_usage": [
        ("organization_id", "timestamp"),
        ("chatbot_id", "timestamp"),
        ("timestamp",),
    ],
    "api_keys": [("organization_id", "created_at", "id"), ("user_id",)],
    "webhooks": [("organization_id", "created_at", "id")],
    "audit_logs": [("organization_id",), ("user_id",), ("timestamp",)],
    "analytics_events": [("chatbot_id",), ("source_id",)],
    "daily_analytics": [("source_id",)],
}
CONTEXT = "NULLIF(current_setting('app.current_org_id', true), '')::uuid"
PLATFORM = "current_setting('app.is_platform_admin', true) = 'true'"


def _name(table: str, columns: tuple[str, ...]) -> str:
    return f"ix_{table}_{'_'.join(columns)}"


def upgrade() -> None:
    for table, indexes in INDEXES.items():
        for columns in indexes:
            op.create_index(_name(table, columns), table, list(columns))

    op.create_table(
        "message_counts",
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("period", sa.String(7), primary_key=True),
        sa.Column("messages", sa.Integer(), nullable=False),
    )
    op.add_column(
        "organizations", sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True)
    )
    if op.get_bind().dialect.name != "postgresql":
        return

    # Until now "suspended" was a key in the configuration that nothing read.
    op.execute(
        "UPDATE organizations SET suspended_at = now() "
        "WHERE configuration ->> 'suspended' = 'true'"
    )
    for policy, condition in (
        ("org_isolation_policy", f"organization_id = {CONTEXT}"),
        ("platform_admin_bypass", PLATFORM),
    ):
        op.execute(
            f"CREATE POLICY {policy} ON message_counts FOR ALL "
            f"USING ({condition}) WITH CHECK ({condition})"
        )
    op.execute("ALTER TABLE message_counts ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE message_counts FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_column("organizations", "suspended_at")
    op.drop_table("message_counts")
    for table, indexes in INDEXES.items():
        for columns in indexes:
            op.drop_index(_name(table, columns), table_name=table)
