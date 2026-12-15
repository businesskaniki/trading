"""add FTMO protection flag to risk profiles

Revision ID: a8f1d3c6e920
Revises: c4e8a1b92f70
"""

from alembic import op
import sqlalchemy as sa

revision = "a8f1d3c6e920"
down_revision = "c4e8a1b92f70"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add the persisted account-level FTMO protection switch."""

    op.add_column(
        "risk_profiles",
        sa.Column(
            "ftmo_protection_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Remove the account-level FTMO protection switch."""

    op.drop_column("risk_profiles", "ftmo_protection_enabled")

