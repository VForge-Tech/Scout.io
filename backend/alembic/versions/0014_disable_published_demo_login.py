"""Disable the demo account whose password was published

Earlier releases created demo@scout.io with a password that stands in the public
repository. Accounts that still have it are deactivated; any other is left alone.

Revision ID: 0014
Revises: 0013
"""

import bcrypt
import sqlalchemy as sa

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

EMAIL = "demo@scout.io"
PUBLISHED = b"DemoPass123!"


def upgrade() -> None:
    connection = op.get_bind()
    row = connection.execute(
        sa.text("SELECT hashed_password FROM users WHERE email = :email"), {"email": EMAIL}
    ).first()
    if row is None:
        return
    try:
        published = bcrypt.checkpw(PUBLISHED, row[0].encode())
    except ValueError:  # not a bcrypt hash, so nobody can sign in with it
        return
    if published:
        connection.execute(
            sa.text("UPDATE users SET is_active = :no WHERE email = :email"),
            {"no": False, "email": EMAIL},
        )


def downgrade() -> None:
    """Nothing to undo: the account stays off."""
