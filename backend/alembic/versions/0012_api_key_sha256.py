"""Look API keys up by an indexed SHA-256 hash

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-26

Existing keys keep their bcrypt hash and get the new one when they are next used.
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("api_keys") as table:
        table.add_column(sa.Column("key_sha256", sa.String(64), nullable=True))
        table.alter_column("key_hash", existing_type=sa.String(255), nullable=True)
        table.create_index("ix_api_keys_key_sha256", ["key_sha256"], unique=True)


def downgrade() -> None:
    # Keys without a bcrypt hash cannot work in the earlier release.
    op.execute("UPDATE api_keys SET key_hash = '', is_active = false WHERE key_hash IS NULL")
    with op.batch_alter_table("api_keys") as table:
        table.drop_index("ix_api_keys_key_sha256")
        table.alter_column("key_hash", existing_type=sa.String(255), nullable=False)
        table.drop_column("key_sha256")
