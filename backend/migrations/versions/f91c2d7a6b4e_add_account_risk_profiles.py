"""add account risk profiles

Revision ID: f91c2d7a6b4e
Revises: e4a789dd5ab0
"""

from uuid import uuid4

from alembic import op
import sqlalchemy as sa

# Revision identifiers.
revision = "f91c2d7a6b4e"
down_revision = "e4a789dd5ab0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create account risk profiles and provision existing accounts."""

    op.create_table(
        "risk_profiles",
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
        # Trade risk
        sa.Column(
            "risk_per_trade",
            sa.Numeric(10, 6),
            server_default=sa.text("0.01"),
            nullable=False,
        ),
        sa.Column(
            "max_risk_per_trade",
            sa.Numeric(10, 6),
            server_default=sa.text("0.01"),
            nullable=False,
        ),
        sa.Column(
            "max_portfolio_risk",
            sa.Numeric(10, 6),
            server_default=sa.text("0.05"),
            nullable=False,
        ),
        # Daily loss and drawdown protection
        sa.Column(
            "max_daily_loss",
            sa.Numeric(10, 6),
            server_default=sa.text("0.03"),
            nullable=False,
        ),
        sa.Column(
            "max_drawdown",
            sa.Numeric(10, 6),
            server_default=sa.text("0.10"),
            nullable=False,
        ),
        sa.Column(
            "enforce_daily_loss_limit",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "enforce_drawdown_limit",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        # Position limits
        sa.Column(
            "max_open_positions",
            sa.Integer(),
            server_default=sa.text("10"),
            nullable=False,
        ),
        sa.Column(
            "max_positions_per_symbol",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        # Position sizing
        sa.Column(
            "min_position_size",
            sa.Numeric(18, 8),
            server_default=sa.text("0.01"),
            nullable=False,
        ),
        sa.Column(
            "max_position_size",
            sa.Numeric(18, 8),
            server_default=sa.text("100"),
            nullable=False,
        ),
        # Notional exposure limits (equity multiples)
        sa.Column(
            "max_portfolio_exposure",
            sa.Numeric(10, 4),
            server_default=sa.text("5"),
            nullable=False,
        ),
        sa.Column(
            "max_symbol_exposure",
            sa.Numeric(10, 4),
            server_default=sa.text("2"),
            nullable=False,
        ),
        sa.Column(
            "max_strategy_exposure",
            sa.Numeric(10, 4),
            server_default=sa.text("3"),
            nullable=False,
        ),
        # Trade protection
        sa.Column(
            "require_stop_loss",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "min_risk_reward",
            sa.Numeric(10, 4),
            server_default=sa.text("1"),
            nullable=False,
        ),
        # Timestamps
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
        # One risk profile per trading account.
        # PostgreSQL automatically creates the supporting unique index.
        sa.UniqueConstraint(
            "account_id",
            name="uq_risk_profiles_account_id",
        ),
    )

    # ----------------------------------------------------------
    # Backfill existing trading accounts.
    #
    # Server defaults populate all configuration fields.
    # Only the UUID and account relationship need to be supplied.
    # ----------------------------------------------------------

    connection = op.get_bind()

    account_ids = (
        connection.execute(sa.text("SELECT id FROM trading_accounts")).scalars().all()
    )

    if account_ids:
        profiles_table = sa.table(
            "risk_profiles",
            sa.column("id", sa.Uuid(as_uuid=True)),
            sa.column("account_id", sa.Uuid(as_uuid=True)),
        )

        op.bulk_insert(
            profiles_table,
            [
                {
                    "id": uuid4(),
                    "account_id": account_id,
                }
                for account_id in account_ids
            ],
        )


def downgrade() -> None:
    """Remove account risk profiles."""

    op.drop_table("risk_profiles")
