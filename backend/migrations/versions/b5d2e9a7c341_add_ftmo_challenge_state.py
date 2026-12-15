"""add persistent FTMO challenge state

Revision ID: b5d2e9a7c341
Revises: a8f1d3c6e920
"""

from alembic import op
import sqlalchemy as sa

revision = "b5d2e9a7c341"
down_revision = "a8f1d3c6e920"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create persistent FTMO challenge state."""

    op.create_table(
        "ftmo_challenge_states",
        sa.Column(
            "id",
            sa.Uuid(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "account_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey(
                "trading_accounts.id",
                ondelete="CASCADE",
            ),
            nullable=False,
        ),
        sa.Column(
            "initial_capital",
            sa.Numeric(18, 2),
            nullable=False,
        ),
        sa.Column(
            "phase",
            sa.String(20),
            server_default=sa.text("'CHALLENGE'"),
            nullable=False,
        ),
        sa.Column(
            "challenge_status",
            sa.String(20),
            server_default=sa.text("'ACTIVE'"),
            nullable=False,
        ),
        sa.Column(
            "daily_reference_date",
            sa.Date(),
            nullable=True,
        ),
        sa.Column(
            "daily_start_balance",
            sa.Numeric(18, 2),
            nullable=True,
        ),
        sa.Column(
            "trading_days_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "last_trading_date",
            sa.Date(),
            nullable=True,
        ),
        sa.Column(
            "trading_locked",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "lock_reason",
            sa.Text(),
            nullable=True,
        ),
        sa.Column(
            "locked_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "account_id",
            name="uq_ftmo_challenge_states_account_id",
        ),
        sa.CheckConstraint(
            "initial_capital > 0",
            name="ck_ftmo_challenge_initial_capital_positive",
        ),
        sa.CheckConstraint(
            "phase IN ('CHALLENGE', 'VERIFICATION')",
            name="ck_ftmo_challenge_phase",
        ),
        sa.CheckConstraint(
            "challenge_status IN ('ACTIVE', 'PASSED', 'FAILED')",
            name="ck_ftmo_challenge_status",
        ),
        sa.CheckConstraint(
            "trading_days_count >= 0",
            name="ck_ftmo_challenge_trading_days_nonnegative",
        ),
    )


def downgrade() -> None:
    """Remove persistent FTMO challenge state."""

    op.drop_table("ftmo_challenge_states")
