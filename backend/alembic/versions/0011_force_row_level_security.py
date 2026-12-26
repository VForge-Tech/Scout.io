"""Force row-level security and cover the tables that had no policy

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-26

Before this, policies were not forced, so the table owner (the role the
application used) ignored them, and a missing context raised an error instead of
returning no rows. See docs/decisions/0003-row-level-security.md.

The previous release sets no context for logins. If it connects as a plain table
owner, its logins stop working once this has run, so deploy the new release
directly afterwards. A superuser connection is not affected.
"""
from collections.abc import Sequence

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONTEXT = "NULLIF(current_setting('app.current_org_id', true), '')::uuid"
PLATFORM = "current_setting('app.is_platform_admin', true) = 'true'"

BY_ORGANIZATION = f"organization_id = {CONTEXT}"
CONDITIONS = {
    **{
        table: BY_ORGANIZATION
        for table in (
            "users",
            "chatbots",
            "policies",
            "knowledge_sources",
            "sessions",
            "api_keys",
            "audit_logs",
            "analytics_events",
            "daily_analytics",
            "llm_usage",
            "webhooks",
            "usage_billing_records",
        )
    },
    "organizations": f"id = {CONTEXT}",
    "messages": (
        "EXISTS (SELECT 1 FROM sessions s "
        f"WHERE s.id = messages.session_id AND s.organization_id = {CONTEXT})"
    ),
}
NEW_TABLES = ("organizations", "usage_billing_records")


def _replace_policies(table: str, condition: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS org_isolation_policy ON {table}")
    op.execute(f"DROP POLICY IF EXISTS platform_admin_bypass ON {table}")
    op.execute(
        f"CREATE POLICY org_isolation_policy ON {table} FOR ALL "
        f"USING ({condition}) WITH CHECK ({condition})"
    )
    op.execute(
        f"CREATE POLICY platform_admin_bypass ON {table} FOR ALL "
        f"USING ({PLATFORM}) WITH CHECK ({PLATFORM})"
    )


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for table, condition in CONDITIONS.items():
        _replace_policies(table, condition)
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for table in CONDITIONS:
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    for table in NEW_TABLES:
        op.execute(f"DROP POLICY IF EXISTS org_isolation_policy ON {table}")
        op.execute(f"DROP POLICY IF EXISTS platform_admin_bypass ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    # The remaining policies keep the tolerant condition; it is stricter in no
    # case the earlier release relied on.
