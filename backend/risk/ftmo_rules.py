
"""FTMO 2-Step challenge rule evaluation.

This module is intentionally independent of the AQE RiskEngine,
broker adapters, database and execution pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import ClassVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class FTMOBreach(str, Enum):
    """Official FTMO challenge loss-limit violations."""

    DAILY_LOSS = "DAILY_LOSS"
    MAXIMUM_LOSS = "MAXIMUM_LOSS"


class FTMOProtectionTrigger(str, Enum):
    """AQE early intervention triggers."""

    EARLY_DAILY_LOSS = "EARLY_DAILY_LOSS"
    EARLY_MAXIMUM_LOSS = "EARLY_MAXIMUM_LOSS"


@dataclass(frozen=True, slots=True)
class FTMOEvaluation:
    """Immutable result of an FTMO challenge rule evaluation."""

    compliant: bool
    protection_required: bool

    protection_triggers: tuple[FTMOProtectionTrigger, ...]
    breaches: tuple[FTMOBreach, ...]

    equity: Decimal

    daily_protection_amount: Decimal
    daily_protection_equity_limit: Decimal

    daily_loss_amount: Decimal
    daily_equity_limit: Decimal

    maximum_protection_amount: Decimal
    maximum_protection_equity_limit: Decimal

    maximum_loss_amount: Decimal
    maximum_loss_limit: Decimal

    trading_days_count: int
    minimum_trading_days: int
    minimum_trading_days_met: bool


class FTMORulesEvaluator:
    """Evaluate FTMO 2-Step challenge and AQE safety limits."""

    TIMEZONE_NAME: ClassVar[str] = "Europe/Prague"

    # AQE early protection thresholds.
    DAILY_PROTECTION_PERCENT: ClassVar[Decimal] = Decimal("0.035")
    MAXIMUM_PROTECTION_PERCENT: ClassVar[Decimal] = Decimal("0.085")

    # Official FTMO 2-Step breach thresholds.
    DAILY_LOSS_PERCENT: ClassVar[Decimal] = Decimal("0.05")
    MAXIMUM_LOSS_PERCENT: ClassVar[Decimal] = Decimal("0.10")

    MINIMUM_TRADING_DAYS: ClassVar[int] = 4

    @staticmethod
    def _to_decimal(
        value: Decimal | int | float | str,
        field_name: str,
    ) -> Decimal:
        """Convert a numeric input to a finite Decimal."""

        try:
            result = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValueError(
                f"{field_name} must be a valid numeric value."
            ) from exc

        if not result.is_finite():
            raise ValueError(
                f"{field_name} must be finite."
            )

        return result

    @classmethod
    def evaluate(
        cls,
        *,
        initial_capital: Decimal | int | float | str,
        daily_start_balance: Decimal | int | float | str,
        equity: Decimal | int | float | str,
        trading_days_count: int = 0,
    ) -> FTMOEvaluation:
        """
        Evaluate AQE early protection and official FTMO loss limits.

        Early daily protection:
            Daily starting balance - 3.5% of initial capital

        Official daily breach:
            Daily starting balance - 5% of initial capital

        Early overall protection:
            Initial capital - 8.5% of initial capital

        Official maximum-loss breach:
            Initial capital - 10% of initial capital

        Both early protection and official breach checks use current
        equity, including floating P&L, commissions and swaps.

        daily_start_balance must be the actual balance recorded at
        00:00 Europe/Prague for the current trading day.

        This evaluator does not reconstruct that balance or execute
        protective actions.
        """

        capital = cls._to_decimal(
            initial_capital,
            "Initial capital",
        )

        daily_balance = cls._to_decimal(
            daily_start_balance,
            "Daily starting balance",
        )

        current_equity = cls._to_decimal(
            equity,
            "Account equity",
        )

        if capital <= Decimal("0"):
            raise ValueError(
                "Initial capital must be greater than zero."
            )

        if daily_balance < Decimal("0"):
            raise ValueError(
                "Daily starting balance cannot be negative."
            )

        if (
            isinstance(trading_days_count, bool)
            or not isinstance(trading_days_count, int)
            or trading_days_count < 0
        ):
            raise ValueError(
                "Trading days count must be a non-negative integer."
            )

        # ----------------------------------------------------------
        # Early AQE protection thresholds
        # ----------------------------------------------------------

        daily_protection_amount = (
            capital * cls.DAILY_PROTECTION_PERCENT
        )

        daily_protection_equity_limit = (
            daily_balance - daily_protection_amount
        )

        maximum_protection_amount = (
            capital * cls.MAXIMUM_PROTECTION_PERCENT
        )

        maximum_protection_equity_limit = (
            capital - maximum_protection_amount
        )

        # ----------------------------------------------------------
        # Official FTMO breach thresholds
        # ----------------------------------------------------------

        daily_loss_amount = (
            capital * cls.DAILY_LOSS_PERCENT
        )

        daily_equity_limit = (
            daily_balance - daily_loss_amount
        )

        maximum_loss_amount = (
            capital * cls.MAXIMUM_LOSS_PERCENT
        )

        maximum_loss_limit = (
            capital - maximum_loss_amount
        )

        # ----------------------------------------------------------
        # Determine early protection triggers
        # ----------------------------------------------------------

        protection_triggers: list[FTMOProtectionTrigger] = []

        if current_equity <= daily_protection_equity_limit:
            protection_triggers.append(
                FTMOProtectionTrigger.EARLY_DAILY_LOSS,
            )

        if current_equity <= maximum_protection_equity_limit:
            protection_triggers.append(
                FTMOProtectionTrigger.EARLY_MAXIMUM_LOSS,
            )

        # ----------------------------------------------------------
        # Determine official FTMO breaches
        # ----------------------------------------------------------

        breaches: list[FTMOBreach] = []

        if current_equity < daily_equity_limit:
            breaches.append(
                FTMOBreach.DAILY_LOSS,
            )

        if current_equity < maximum_loss_limit:
            breaches.append(
                FTMOBreach.MAXIMUM_LOSS,
            )

        return FTMOEvaluation(
            compliant=not breaches,
            protection_required=bool(
                protection_triggers or breaches
            ),
            protection_triggers=tuple(protection_triggers),
            breaches=tuple(breaches),
            equity=current_equity,
            daily_protection_amount=daily_protection_amount,
            daily_protection_equity_limit=daily_protection_equity_limit,
            daily_loss_amount=daily_loss_amount,
            daily_equity_limit=daily_equity_limit,
            maximum_protection_amount=maximum_protection_amount,
            maximum_protection_equity_limit=maximum_protection_equity_limit,
            maximum_loss_amount=maximum_loss_amount,
            maximum_loss_limit=maximum_loss_limit,
            trading_days_count=trading_days_count,
            minimum_trading_days=cls.MINIMUM_TRADING_DAYS,
            minimum_trading_days_met=(
                trading_days_count >= cls.MINIMUM_TRADING_DAYS
            ),
        )

    @classmethod
    def trading_date(
        cls,
        timestamp: datetime,
    ) -> date:
        """
        Convert a timestamp into the Europe/Prague trading date.

        Naive timestamps are interpreted as UTC.

        ZoneInfo automatically handles CET/CEST daylight-saving changes.
        """

        if not isinstance(timestamp, datetime):
            raise ValueError(
                "Trading timestamp must be a datetime."
            )

        try:
            trading_timezone = ZoneInfo(cls.TIMEZONE_NAME)
        except ZoneInfoNotFoundError as exc:
            raise RuntimeError(
                "Europe/Prague timezone data is unavailable. "
                "Install the tzdata package in the active Python environment."
            ) from exc

        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(
                tzinfo=timezone.utc,
            )

        return timestamp.astimezone(
            trading_timezone,
        ).date()
