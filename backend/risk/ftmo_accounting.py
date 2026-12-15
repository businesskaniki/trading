"""Accounting helpers for FTMO challenge protection."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping, Sequence


def _decimal_value(
    value: Any,
    field_name: str,
) -> Decimal:
    """Convert a broker financial value into a finite Decimal."""

    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"Invalid broker deal value for {field_name}.") from exc

    if not result.is_finite():
        raise ValueError(f"Broker deal value for {field_name} must be finite.")

    return result


def _utc_datetime(value: datetime, field_name: str) -> datetime:
    """Validate and normalize an aware datetime to UTC."""

    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError(f"{field_name} must be a timezone-aware datetime.")

    return value.astimezone(timezone.utc)


def _deal_timestamp(deal: Mapping[str, Any]) -> datetime:
    """Resolve an MT5 deal timestamp, preferring millisecond precision."""

    time_msc = deal.get("time_msc")

    try:
        if time_msc is not None:
            milliseconds = _decimal_value(
                time_msc,
                "time_msc",
            )

            if milliseconds > Decimal("0"):
                return datetime.fromtimestamp(
                    float(milliseconds / Decimal("1000")),
                    tz=timezone.utc,
                )

        timestamp = _decimal_value(
            deal.get("time"),
            "time",
        )

        return datetime.fromtimestamp(
            float(timestamp),
            tz=timezone.utc,
        )

    except (ValueError, TypeError, OverflowError, OSError) as exc:
        raise ValueError("MT5 deal contains an invalid timestamp.") from exc


def reconstruct_daily_start_balance(
    *,
    current_balance: Decimal | int | float | str,
    deals: Sequence[Mapping[str, Any]],
    day_start: datetime,
    as_of: datetime,
) -> Decimal:
    """
    Reconstruct account balance at the beginning of a trading day.

    Formula:

        daily_start_balance =
            current_balance
            - sum(
                profit
                + commission
                + swap
                + fee
              )

    Only deals occurring between day_start and as_of are included.

    MT5 deal financial values are applied with their original signs.
    For example, a negative commission reduces account balance.

    The caller must supply complete MT5 deal history for this period.
    """

    balance = _decimal_value(
        current_balance,
        "current_balance",
    )

    if balance < Decimal("0"):
        raise ValueError("Current broker balance cannot be negative.")

    start_utc = _utc_datetime(
        day_start,
        "day_start",
    )

    end_utc = _utc_datetime(
        as_of,
        "as_of",
    )

    if end_utc < start_utc:
        raise ValueError("The accounting end time cannot precede the start time.")

    if not isinstance(deals, (list, tuple)):
        raise ValueError("MT5 deal history must be a list or tuple.")

    net_deal_movements = Decimal("0")

    for index, deal in enumerate(deals):
        if not isinstance(deal, Mapping):
            raise ValueError(f"MT5 deal at index {index} is not a mapping.")

        deal_time = _deal_timestamp(deal)

        if deal_time < start_utc or deal_time > end_utc:
            continue

        required_fields = (
            "profit",
            "commission",
            "swap",
        )

        for field_name in required_fields:
            if field_name not in deal:
                raise ValueError(
                    f"MT5 deal at index {index} is missing "
                    f"the required '{field_name}' field."
                )

        profit = _decimal_value(
            deal["profit"],
            "profit",
        )

        commission = _decimal_value(
            deal["commission"],
            "commission",
        )

        swap = _decimal_value(
            deal["swap"],
            "swap",
        )

        fee = _decimal_value(
            deal.get("fee", 0),
            "fee",
        )

        net_deal_movements += profit + commission + swap + fee

    daily_start_balance = balance - net_deal_movements

    if not daily_start_balance.is_finite():
        raise ValueError("Reconstructed daily balance is not finite.")

    return daily_start_balance
