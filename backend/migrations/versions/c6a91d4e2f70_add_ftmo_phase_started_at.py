"""add FTMO phase start timestamp and active phase account

Revision ID: c6a91d4e2f70
Revises: b5d2e9a7c341
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "c6a91d4e2f70"
down_revision = "b5d2e9a7c341"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add phase tracking timestamp and active phase account reference."""

    op.add_column(
        "ftmo_challenge_states",
        sa.Column(
            "phase_started_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )

    op.add_column(
        "ftmo_challenge_states",
        sa.Column(
            "phase_account_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )

    # Existing challenges retain their original account as the active
    # account for their first tracked phase.
    op.execute(
        sa.text(
            "UPDATE ftmo_challenge_states "
            "SET phase_account_id = account_id "
            "WHERE phase_account_id IS NULL"
        )
    )

    # Existing challenges begin their first tracked phase when configured.
    op.execute(
        sa.text(
            "UPDATE ftmo_challenge_states "
            "SET phase_started_at = created_at "
            "WHERE phase_started_at IS NULL"
        )
    )

    op.alter_column(
        "ftmo_challenge_states",
        "phase_started_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )

    op.alter_column(
        "ftmo_challenge_states",
        "phase_account_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )

    op.create_foreign_key(
        "fk_ftmo_challenge_states_phase_account_id_trading_accounts",
        "ftmo_challenge_states",
        "trading_accounts",
        ["phase_account_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.create_unique_constraint(
        "uq_ftmo_challenge_states_phase_account_id",
        "ftmo_challenge_states",
        ["phase_account_id"],
    )


def downgrade() -> None:
    """Remove the active phase account and phase start timestamp."""

    op.drop_constraint(
        "uq_ftmo_challenge_states_phase_account_id",
        "ftmo_challenge_states",
        type_="unique",
    )

    op.drop_constraint(
        "fk_ftmo_challenge_states_phase_account_id_trading_accounts",
        "ftmo_challenge_states",
        type_="foreignkey",
    )

    op.drop_column(
        "ftmo_challenge_states",
        "phase_account_id",
    )

    op.drop_column(
        "ftmo_challenge_states",
        "phase_started_at",
    )