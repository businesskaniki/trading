"""Exchange-session helpers for historical market-data validation."""

from __future__ import annotations

from datetime import datetime, timezone,timedelta
from functools import lru_cache
from typing import Any

UTC = timezone.utc


def is_us_stocks_asset_class(asset_class: Any) -> bool:
    """Return whether the asset class is STOCKS."""

    value = getattr(asset_class, "value", asset_class)

    return str(value or "").strip().upper() == "STOCKS"


def _as_utc(value: datetime) -> datetime:
    """Normalize a datetime or pandas Timestamp to UTC."""

    if not isinstance(value, datetime) and hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)

    return value.astimezone(UTC)


@lru_cache(maxsize=1)
def _us_equity_calendar():
    """Return the cached US equity exchange calendar."""

    import pandas_market_calendars as mcal

    # NYSE is used as the current US-equity holiday and regular-session
    # calendar for this universe, which includes AAPL and ABNB.
    return mcal.get_calendar("NYSE")


def us_equity_session_overlaps(
    start: datetime,
    end: datetime,
) -> bool:
    """
    Return whether a US equity regular trading session overlaps [start, end).

    The interval is start-inclusive and end-exclusive. This function
    identifies scheduled regular exchange sessions; it does not claim
    to model broker-specific CFD extended-hours trading.
    """

    start_utc = _as_utc(start)
    end_utc = _as_utc(end)

    if start_utc >= end_utc:
        return False

    calendar = _us_equity_calendar()

    schedule = calendar.schedule(
        start_date=start_utc.date().isoformat(),
        end_date=end_utc.date().isoformat(),
    )

    if schedule.empty:
        return False

    for market_open, market_close in schedule[
        ["market_open", "market_close"]
    ].itertuples(index=False, name=None):
        market_open_utc = _as_utc(market_open)
        market_close_utc = _as_utc(market_close)

        if market_open_utc < end_utc and market_close_utc > start_utc:
            return True

    return False


_ASSET_CLASS_CALENDARS = {
    "FOREX": "CME_FX",
    "METALS": "CMEGlobex_PreciousMetals",
    "INDICES": "CME_Equity",
}


def has_reference_session_calendar(asset_class: Any) -> bool:
    """Return whether an asset class has a configured reference calendar."""

    value = getattr(asset_class, "value", asset_class)
    normalized = str(value or "").strip().upper()

    return normalized in _ASSET_CLASS_CALENDARS


@lru_cache(maxsize=3)
def _asset_class_calendar(asset_class: str):
    """Return the cached reference calendar for an asset class."""

    import pandas_market_calendars as mcal

    calendar_name = _ASSET_CLASS_CALENDARS[asset_class]

    return mcal.get_calendar(calendar_name)


def is_extended_scheduled_market_closure(
    start: datetime,
    end: datetime,
    asset_class: Any,
    *,
    min_closure: timedelta,
    max_closure: timedelta,
    reopen_grace: timedelta,
) -> bool:
    """
    Return whether a missing interval matches an extended scheduled
    market closure followed by a broker reopening within the grace period.

    The reference calendar establishes the scheduled closure. The
    broker reopening grace accommodates differences between the
    reference exchange and the broker's instrument schedule.
    """

    value = getattr(asset_class, "value", asset_class)
    normalized = str(value or "").strip().upper()

    if normalized not in _ASSET_CLASS_CALENDARS:
        return False

    start_utc = _as_utc(start)
    end_utc = _as_utc(end)

    if start_utc >= end_utc:
        return False

    calendar = _asset_class_calendar(normalized)

    schedule = calendar.schedule(
        start_date=(start_utc.date() - timedelta(days=7)).isoformat(),
        end_date=(end_utc.date() + timedelta(days=1)).isoformat(),
    )

    if schedule.empty:
        return False

    sessions = [
        (
            _as_utc(market_open),
            _as_utc(market_close),
        )
        for market_open, market_close in schedule[
            ["market_open", "market_close"]
        ].itertuples(index=False, name=None)
    ]

    # A gap beginning during a scheduled trading session is not
    # an extended market closure.
    if any(
        market_open <= start_utc < market_close
        for market_open, market_close in sessions
    ):
        return False

    previous_closes = [
        market_close for _, market_close in sessions if market_close <= start_utc
    ]

    next_opens = [market_open for market_open, _ in sessions if market_open > start_utc]

    if not previous_closes or not next_opens:
        return False

    previous_close = max(previous_closes)
    next_open = min(next_opens)

    scheduled_closure = next_open - previous_close

    if scheduled_closure <= min_closure:
        return False

    if scheduled_closure > max_closure:
        return False

    broker_reopen_delay = end_utc - next_open

    if broker_reopen_delay < timedelta(0):
        return False

    if broker_reopen_delay > reopen_grace:
        return False

    return True
