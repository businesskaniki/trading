
"""Add account-specific source identity to historical candles."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "d7f3a91b2c45"
down_revision = "c6a91d4e2f70"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "historical_candles",
        sa.Column(
            "account_symbol_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )

    op.create_foreign_key(
        "fk_historical_candles_account_symbol_id_account_symbols",
        "historical_candles",
        "account_symbols",
        ["account_symbol_id"],
        ["id"],
        ondelete="CASCADE",
    )

    # Remove the old global uniqueness constraint.
    op.drop_constraint(
        "uq_historical_candle_symbol_timeframe_timestamp",
        "historical_candles",
        type_="unique",
    )

    # Each account-specific broker source can store its own candles.
    op.create_index(
        "uq_historical_candle_source_timeframe_timestamp",
        "historical_candles",
        ["account_symbol_id", "timeframe", "timestamp"],
        unique=True,
        postgresql_where=sa.text("account_symbol_id IS NOT NULL"),
    )

    # Preserve uniqueness for legacy candles whose source is unknown.
    op.create_index(
        "uq_historical_candle_legacy_symbol_timeframe_timestamp",
        "historical_candles",
        ["symbol_id", "timeframe", "timestamp"],
        unique=True,
        postgresql_where=sa.text("account_symbol_id IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_historical_candle_legacy_symbol_timeframe_timestamp",
        table_name="historical_candles",
    )

    op.drop_index(
        "uq_historical_candle_source_timeframe_timestamp",
        table_name="historical_candles",
    )

    op.create_unique_constraint(
        "uq_historical_candle_symbol_timeframe_timestamp",
        "historical_candles",
        ["symbol_id", "timeframe", "timestamp"],
    )

    op.drop_constraint(
        "fk_historical_candles_account_symbol_id_account_symbols",
        "historical_candles",
        type_="foreignkey",
    )

    op.drop_column(
        "historical_candles",
        "account_symbol_id",
    )
