
"""add account-level position management configuration

Revision ID: c4e8a1b92f70
Revises: d7c91a4e2b60
"""

from uuid import uuid4

from alembic import op
import sqlalchemy as sa


revision = "c4e8a1b92f70"
down_revision = "d7c91a4e2b60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create DPM configurations and provision existing accounts."""

    op.create_table(
        "position_management_configs",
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
            "enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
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
            name="uq_position_management_configs_account_id",
        ),
    )

    op.create_index(
        "ix_position_management_configs_account_id",
        "position_management_configs",
        ["account_id"],
    )

    # Provision one disabled configuration for every existing account.
    connection = op.get_bind()

    account_ids = (
        connection.execute(
            sa.text("SELECT id FROM trading_accounts")
        ).scalars().all()
    )

    if account_ids:
        configs_table = sa.table(
            "position_management_configs",
            sa.column("id", sa.Uuid(as_uuid=True)),
            sa.column("account_id", sa.Uuid(as_uuid=True)),
        )

        op.bulk_insert(
            configs_table,
            [
                {
                    "id": uuid4(),
                    "account_id": account_id,
                }
                for account_id in account_ids
            ],
        )


def downgrade() -> None:
    """Remove account-level DPM configurations."""

    op.drop_index(
        "ix_position_management_configs_account_id",
        table_name="position_management_configs",
    )

    op.drop_table("position_management_configs")
