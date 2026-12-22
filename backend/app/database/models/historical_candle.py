
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from app.database.models.symbol import Symbol


class HistoricalCandle(UUIDMixin, TimestampMixin, Base):
    """
    Persisted historical OHLCV candle.

    Each candle belongs to a canonical Symbol and, when its source is
    known, to the account-specific AccountSymbol used to acquire it.

    account_symbol_id is nullable to preserve legacy candles whose
    broker/account source cannot be reliably identified.
    """

    __tablename__ = "historical_candles"

    __table_args__ = (
        Index(
            "uq_historical_candle_source_timeframe_timestamp",
            "account_symbol_id",
            "timeframe",
            "timestamp",
            unique=True,
            postgresql_where=text("account_symbol_id IS NOT NULL"),
        ),
        Index(
            "uq_historical_candle_legacy_symbol_timeframe_timestamp",
            "symbol_id",
            "timeframe",
            "timestamp",
            unique=True,
            postgresql_where=text("account_symbol_id IS NULL"),
        ),
        Index(
            "ix_historical_candles_symbol_timeframe_timestamp",
            "symbol_id",
            "timeframe",
            "timestamp",
        ),
    )

    symbol_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "symbols.id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    account_symbol_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "account_symbols.id",
            ondelete="CASCADE",
        ),
        nullable=True,
    )

    timeframe: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
    )

    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    open: Mapped[Decimal] = mapped_column(
        Numeric(20, 10),
        nullable=False,
    )

    high: Mapped[Decimal] = mapped_column(
        Numeric(20, 10),
        nullable=False,
    )

    low: Mapped[Decimal] = mapped_column(
        Numeric(20, 10),
        nullable=False,
    )

    close: Mapped[Decimal] = mapped_column(
        Numeric(20, 10),
        nullable=False,
    )

    volume: Mapped[Decimal] = mapped_column(
        Numeric(30, 10),
        nullable=False,
    )

    spread: Mapped[Decimal | None] = mapped_column(
        Numeric(20, 10),
        nullable=True,
    )

    symbol: Mapped["Symbol"] = relationship(
        "Symbol",
        back_populates="historical_candles",
    )
