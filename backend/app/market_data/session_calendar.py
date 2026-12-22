"""Broker and exchange session calendars for historical market-data validation."""

from __future__ import annotations

import logging

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from functools import lru_cache
from typing import Any, Protocol

logger = logging.getLogger(__name__)

UTC = timezone.utc


# ======================================================================
# SESSION DOMAIN
# ======================================================================


class SessionAvailability(StrEnum):
    """Scheduled market availability for a historical interval."""

    OPEN = "OPEN"
    CLOSED = "CLOSED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class InstrumentSessionContext:
    """
    Instrument identity supplied to a broker session provider.

    Symbol identity is canonical AQE identity, while broker_symbol
    and broker_path describe the broker-specific instrument.
    """

    symbol: str
    broker_symbol: str | None = None
    broker_path: str | None = None
    asset_class: str | None = None


class BrokerSessionProvider(Protocol):
    """
    Contract implemented by each broker-specific session provider.

    Providers must distinguish scheduled closures from unresolved
    schedules. UNKNOWN must never be interpreted as CLOSED.
    """

    @property
    def provider_id(self) -> str:
        """Unique provider identifier."""

    def supports(
        self,
        *,
        broker: str | None,
        server: str | None,
    ) -> bool:
        """Return whether this provider supports the account."""

    def assess_interval(
        self,
        *,
        start: datetime,
        end: datetime,
        instrument: InstrumentSessionContext,
    ) -> SessionAvailability:
        """
        Assess scheduled availability over [start, end).

        OPEN:
            At least one scheduled trading session overlaps the interval.

        CLOSED:
            The complete interval is a known scheduled market closure.

        UNKNOWN:
            The applicable trading schedule cannot be established.
        """


# ======================================================================
# BROKER PROVIDER REGISTRY
# ======================================================================


_SESSION_PROVIDERS: dict[str, BrokerSessionProvider] = {}


def register_session_provider(
    provider: BrokerSessionProvider,
) -> None:
    """
    Register one broker-specific session provider.

    Duplicate provider IDs are rejected to avoid accidental changes
    to calendar behavior during application startup.
    """

    provider_id = getattr(
        provider,
        "provider_id",
        None,
    )

    if not isinstance(provider_id, str) or not provider_id.strip():
        raise ValueError(
            "Session provider must define a non-empty provider_id.",
        )

    if not callable(getattr(provider, "supports", None)):
        raise TypeError(
            f"Session provider '{provider_id}' must implement supports().",
        )

    if not callable(getattr(provider, "assess_interval", None)):
        raise TypeError(
            f"Session provider '{provider_id}' must implement assess_interval().",
        )

    normalized_id = provider_id.strip().upper()

    if normalized_id in _SESSION_PROVIDERS:
        raise ValueError(
            f"Session provider '{normalized_id}' is already registered.",
        )

    _SESSION_PROVIDERS[normalized_id] = provider

    logger.info(
        "Broker session provider registered: provider_id=%s",
        normalized_id,
    )


def resolve_session_provider(
    *,
    broker: str | None,
    server: str | None,
) -> BrokerSessionProvider | None:
    """
    Resolve a provider using the authenticated account identity.

    Broker identifies the platform/connector, such as MT5.
    Server identifies the actual brokerage server.

    Ambiguous matches fail closed.
    """

    normalized_broker = (
        str(broker or "").strip().upper() or None
    )

    normalized_server = (
        str(server or "").strip() or None
    )

    matches: list[BrokerSessionProvider] = []

    for provider in _SESSION_PROVIDERS.values():
        try:
            supported = provider.supports(
                broker=normalized_broker,
                server=normalized_server,
            )

        except Exception:
            logger.exception(
                "Session provider account matching failed: provider_id=%s",
                provider.provider_id,
            )
            continue

        if supported:
            matches.append(provider)

    if len(matches) > 1:
        logger.error(
            "Ambiguous broker session providers: broker=%s server=%s providers=%s",
            normalized_broker,
            normalized_server,
            tuple(provider.provider_id for provider in matches),
        )
        return None

    return matches[0] if matches else None

@lru_cache(maxsize=1)
def _load_builtin_session_providers() -> None:
    """Register built-in broker session providers once, on first use."""

    from .justmarkets_sessions import register_justmarkets_session_provider

    register_justmarkets_session_provider()

def assess_broker_session_interval(
    *,
    broker: str | None,
    server: str | None,
    start: datetime,
    end: datetime,
    instrument: InstrumentSessionContext,
) -> SessionAvailability:
    """
    Resolve the broker provider and assess one historical interval.

    Unregistered brokers, unsupported instruments, and provider
    failures return UNKNOWN. They never receive a market-closure
    exemption by default.
    """

    start_utc = _as_utc(start)
    end_utc = _as_utc(end)

    if start_utc >= end_utc:
        return SessionAvailability.UNKNOWN


    _load_builtin_session_providers()

    provider = resolve_session_provider(
        broker=broker,
        server=server,
    )

    provider = resolve_session_provider(
        broker=broker,
        server=server,
    )

    if provider is None:
        return SessionAvailability.UNKNOWN

    try:
        result = provider.assess_interval(
            start=start_utc,
            end=end_utc,
            instrument=instrument,
        )

    except Exception:
        logger.exception(
            "Broker session assessment failed: "
            "provider_id=%s symbol=%s start=%s end=%s",
            provider.provider_id,
            instrument.symbol,
            start_utc,
            end_utc,
        )
        return SessionAvailability.UNKNOWN

    if not isinstance(result, SessionAvailability):
        logger.error(
            "Broker session provider returned an invalid result: "
            "provider_id=%s symbol=%s result=%r",
            provider.provider_id,
            instrument.symbol,
            result,
        )
        return SessionAvailability.UNKNOWN

    return result


# ======================================================================
# COMMON DATETIME NORMALIZATION
# ======================================================================


def _as_utc(value: datetime) -> datetime:
    """Normalize a datetime or pandas Timestamp to UTC."""

    if not isinstance(value, datetime) and hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)

    return value.astimezone(UTC)


# ======================================================================
# LEGACY US EQUITY CALENDAR
# ======================================================================


def is_us_stocks_asset_class(asset_class: Any) -> bool:
    """Return whether the asset class is STOCKS."""

    value = getattr(asset_class, "value", asset_class)

    return str(value or "").strip().upper() == "STOCKS"


@lru_cache(maxsize=1)
def _us_equity_calendar():
    """Return the cached US equity exchange calendar."""

    import pandas_market_calendars as mcal

    # Retained for compatibility with existing callers.
    return mcal.get_calendar("NYSE")


def us_equity_session_overlaps(
    start: datetime,
    end: datetime,
) -> bool:
    """
    Return whether a US equity regular trading session overlaps [start, end).

    This identifies scheduled regular exchange sessions. It does not
    claim to model broker-specific CFD extended-hours trading.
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


# ======================================================================
# LEGACY REFERENCE CALENDARS
# ======================================================================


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
    reference-market closure.

    Retained for existing callers. New broker-specific validation
    should use the provider registry instead.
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

    if any(
        market_open <= start_utc < market_close
        for market_open, market_close in sessions
    ):
        return False

    previous_closes = [
        market_close for _, market_close in sessions if market_close <= start_utc
    ]

    next_opens = [
        market_open for market_open, _ in sessions if market_open > start_utc
    ]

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