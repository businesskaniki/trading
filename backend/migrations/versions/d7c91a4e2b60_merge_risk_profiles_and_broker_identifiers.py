"""merge risk profiles and broker identifier migration branches"""

revision = "d7c91a4e2b60"
down_revision = (
    "a91f2d6c7e40",
    "f91c2d7a6b4e",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Merge the two migration branches."""
    pass


def downgrade() -> None:
    """No schema changes are introduced by this merge."""
    pass
