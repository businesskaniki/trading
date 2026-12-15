from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Boolean
from sqlalchemy import CheckConstraint
from sqlalchemy import Date
from sqlalchemy import DateTime
from sqlalchemy import ForeignKey
from sqlalchemy import Integer
from sqlalchemy import Numeric
from sqlalchemy import String
from sqlalchemy import Text
from sqlalchemy import UniqueConstraint
from sqlalchemy import text
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

from app.database.base import Base
from app.database.base import TimestampMixin
from app.database.base import UUIDMixin


class FTMOChallengeState(UUIDMixin, TimestampMixin, Base):
    """Persistent FTMO 2-Step Swing challenge state for one trading account."""

    __tablename__ = "ftmo_challenge_states"

    __table_args__ = (
        UniqueConstraint(
            "account_id",
            name="uq_ftmo_challenge_states_account_id",
        ),
        UniqueConstraint(
            "phase_account_id",
            name="uq_ftmo_challenge_states_phase_account_id",
        ),
        CheckConstraint(
            "initial_capital > 0",
            name="ck_ftmo_challenge_initial_capital_positive",
        ),
        CheckConstraint(
            "phase IN ('CHALLENGE', 'VERIFICATION')",
            name="ck_ftmo_challenge_phase",
        ),
        CheckConstraint(
            "challenge_status IN ('ACTIVE', 'PASSED', 'FAILED')",
            name="ck_ftmo_challenge_status",
        ),
        CheckConstraint(
            "trading_days_count >= 0",
            name="ck_ftmo_challenge_trading_days_nonnegative",
        ),
    )

    # Original trading account used for the Challenge.
    # This remains unchanged when Verification begins.
    account_id: Mapped[UUID] = mapped_column(
        ForeignKey("trading_accounts.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Account currently assigned to the active FTMO phase.
    # Initially this is the original Challenge account.
    # It changes when a new Verification account is assigned.
    phase_account_id: Mapped[UUID] = mapped_column(
        ForeignKey("trading_accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )

    # Original FTMO challenge configuration.
    initial_capital: Mapped[Decimal] = mapped_column(
        Numeric(18, 2),
        nullable=False,
    )

    phase: Mapped[str] = mapped_column(
        String(20),
        default="CHALLENGE",
        server_default=text("'CHALLENGE'"),
        nullable=False,
    )

    challenge_status: Mapped[str] = mapped_column(
        String(20),
        default="ACTIVE",
        server_default=text("'ACTIVE'"),
        nullable=False,
    )

    # The start timestamp is reset when Challenge advances to Verification.
    # Existing rows are backfilled from created_at by the Alembic migration.
    phase_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("now()"),
        nullable=False,
    )

    # Daily loss reference.
    daily_reference_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )

    daily_start_balance: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 2),
        nullable=True,
    )

    # Minimum trading-day tracking, scoped to phase_started_at.
    trading_days_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )

    last_trading_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )

    # Persistent protection lock.
    trading_locked: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )

    lock_reason: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    locked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    def __repr__(self) -> str:
        return (
            f"<FTMOChallengeState("
            f"account_id={self.account_id}, "
            f"phase_account_id={self.phase_account_id}, "
            f"phase={self.phase}, "
            f"status={self.challenge_status}, "
            f"locked={self.trading_locked})>"
        )