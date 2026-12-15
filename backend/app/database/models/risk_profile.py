from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import Boolean
from sqlalchemy import ForeignKey
from sqlalchemy import Index
from sqlalchemy import Integer
from sqlalchemy import Numeric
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


class RiskProfile(UUIDMixin, TimestampMixin, Base):
    """
    Persistent Risk Engine configuration for one trading account.

    Risk fractions are stored as fractions, not percentages:
        0.01 = 1%
        0.05 = 5%

    Exposure values are equity multiples:
        2 = 2x account equity
    """

    __tablename__ = "risk_profiles"

    __table_args__ = (
        UniqueConstraint(
            "account_id",
            name="uq_risk_profiles_account_id",
        ),
        Index(
            "ix_risk_profiles_account_id",
            "account_id",
        ),
    )

    account_id: Mapped[UUID] = mapped_column(
        ForeignKey("trading_accounts.id", ondelete="CASCADE"),
        nullable=False,
    )

    account: Mapped["TradingAccount"] = relationship(
        "TradingAccount",
        back_populates="risk_profile",
    )

    # Trade risk fractions
    risk_per_trade: Mapped[Decimal] = mapped_column(
        Numeric(10, 6),
        default=Decimal("0.01"),
        server_default=text("0.01"),
        nullable=False,
    )

    max_risk_per_trade: Mapped[Decimal] = mapped_column(
        Numeric(10, 6),
        default=Decimal("0.01"),
        server_default=text("0.01"),
        nullable=False,
    )

    max_portfolio_risk: Mapped[Decimal] = mapped_column(
        Numeric(10, 6),
        default=Decimal("0.05"),
        server_default=text("0.05"),
        nullable=False,
    )

    # Daily loss and drawdown
    max_daily_loss: Mapped[Decimal] = mapped_column(
        Numeric(10, 6),
        default=Decimal("0.03"),
        server_default=text("0.03"),
        nullable=False,
    )

    max_drawdown: Mapped[Decimal] = mapped_column(
        Numeric(10, 6),
        default=Decimal("0.10"),
        server_default=text("0.10"),
        nullable=False,
    )

    enforce_daily_loss_limit: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )

    enforce_drawdown_limit: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )

    # Position-count limits
    max_open_positions: Mapped[int] = mapped_column(
        Integer,
        default=10,
        server_default=text("10"),
        nullable=False,
    )

    max_positions_per_symbol: Mapped[int] = mapped_column(
        Integer,
        default=1,
        server_default=text("1"),
        nullable=False,
    )

    # Position-size limits
    min_position_size: Mapped[Decimal] = mapped_column(
        Numeric(18, 8),
        default=Decimal("0.01"),
        server_default=text("0.01"),
        nullable=False,
    )

    max_position_size: Mapped[Decimal] = mapped_column(
        Numeric(18, 8),
        default=Decimal("100"),
        server_default=text("100"),
        nullable=False,
    )

    # Notional exposure limits as multiples of account equity
    max_portfolio_exposure: Mapped[Decimal] = mapped_column(
        Numeric(10, 4),
        default=Decimal("5"),
        server_default=text("5"),
        nullable=False,
    )

    max_symbol_exposure: Mapped[Decimal] = mapped_column(
        Numeric(10, 4),
        default=Decimal("2"),
        server_default=text("2"),
        nullable=False,
    )

    max_strategy_exposure: Mapped[Decimal] = mapped_column(
        Numeric(10, 4),
        default=Decimal("3"),
        server_default=text("3"),
        nullable=False,
    )

        # Optional FTMO challenge protection
    ftmo_protection_enabled: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )

    # Trade protection
    require_stop_loss: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )

    min_risk_reward: Mapped[Decimal] = mapped_column(
        Numeric(10, 4),
        default=Decimal("1"),
        server_default=text("1"),
        nullable=False,
    )

    def __repr__(self) -> str:
        return (
            f"<RiskProfile("
            f"account_id={self.account_id}, "
            f"risk_per_trade={self.risk_per_trade}, "
            f"max_daily_loss={self.max_daily_loss})>"
        )
