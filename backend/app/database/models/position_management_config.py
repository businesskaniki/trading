from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import Boolean
from sqlalchemy import ForeignKey
from sqlalchemy import Index
from sqlalchemy import UniqueConstraint
from sqlalchemy import text
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column
from sqlalchemy.orm import relationship

from app.database.base import Base
from app.database.base import TimestampMixin
from app.database.base import UUIDMixin

if TYPE_CHECKING:
    from .trading_account import TradingAccount


class PositionManagementConfig(UUIDMixin, TimestampMixin, Base):
    """
    Account-level Dynamic Position Management configuration.

    DPM is disabled by default. When enabled, the system manages
    eligible open positions belonging to this trading account.
    """

    __tablename__ = "position_management_configs"

    __table_args__ = (
        UniqueConstraint(
            "account_id",
            name="uq_position_management_configs_account_id",
        ),
        Index(
            "ix_position_management_configs_account_id",
            "account_id",
        ),
    )

    account_id: Mapped[UUID] = mapped_column(
        ForeignKey("trading_accounts.id", ondelete="CASCADE"),
        nullable=False,
    )

    account: Mapped["TradingAccount"] = relationship(
        "TradingAccount",
        back_populates="position_management_config",
    )

    enabled: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )

    def __repr__(self) -> str:
        return (
            f"<PositionManagementConfig("
            f"account_id={self.account_id}, "
            f"enabled={self.enabled})>"
        )