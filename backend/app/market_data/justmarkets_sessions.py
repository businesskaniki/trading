"""JustMarkets MT5 trading-session provider."""

from __future__ import annotations

import logging

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import pandas_market_calendars as mcal

from .session_calendar import (
    BrokerSessionProvider,
    InstrumentSessionContext,
    SessionAvailability,
    register_session_provider,
)

logger = logging.getLogger(__name__)

UTC = timezone.utc
NEW_YORK = ZoneInfo("America/New_York")

REOPEN_GRACE = timedelta(hours=6)
MIN_SCHEDULED_CLOSURE = timedelta(minutes=5)


@dataclass(frozen=True, slots=True)
class _InstrumentRule:
    """Resolved session rule for one instrument."""

    windows: tuple[tuple[int, int], ...]
    holiday_calendar: str | None = None


@lru_cache(maxsize=8)
def _market_calendar(name: str):
    """Return a cached exchange holiday calendar."""

    return mcal.get_calendar(name)


class JustMarketsSessionProvider(BrokerSessionProvider):
    """
    JustMarkets MT5 session provider.

    Schedule times are expressed in broker server time.

    The historical server offset is modelled using the US daylight-saving
    clock relationship, consistent with the broker's published seasonal
    server-time changes.

    Unknown instruments are never assigned an assumed schedule.
    """

    provider_id = "JUSTMARKETS"

    # ==============================================================
    # ACCOUNT MATCHING
    # ==============================================================

    def supports(
        self,
        *,
        broker: str | None,
        server: str | None,
    ) -> bool:
        normalized_broker = str(broker or "").strip().upper()
        normalized_server = str(server or "").strip().upper()

        return normalized_broker == "MT5" and "JUSTMARKETS" in normalized_server

    # ==============================================================
    # SESSION ASSESSMENT
    # ==============================================================

    def assess_interval(
        self,
        *,
        start: datetime,
        end: datetime,
        instrument: InstrumentSessionContext,
    ) -> SessionAvailability:

        start_utc = self._as_utc(start)
        end_utc = self._as_utc(end)

        if start_utc >= end_utc:
            return SessionAvailability.UNKNOWN

        rule = self._resolve_rule(instrument)

        if rule is None:
            return SessionAvailability.UNKNOWN

        sessions = self._build_sessions(
            start=start_utc,
            end=end_utc,
            instrument=instrument,
            rule=rule,
        )

        if not sessions:
            return SessionAvailability.UNKNOWN

        # A missing interval beginning inside a scheduled trading
        # session is a data gap, not a scheduled closure.
        if any(
            session_open <= start_utc < session_close
            for session_open, session_close in sessions
        ):
            return SessionAvailability.OPEN

        previous_closes = [
            session_close for _, session_close in sessions if session_close <= start_utc
        ]

        next_opens = [
            session_open for session_open, _ in sessions if session_open > start_utc
        ]

        if not previous_closes or not next_opens:
            return SessionAvailability.UNKNOWN

        previous_close = max(previous_closes)
        next_open = min(next_opens)

        scheduled_closure = next_open - previous_close

        if scheduled_closure < MIN_SCHEDULED_CLOSURE:
            return SessionAvailability.OPEN

        # Allow only a documented scheduled closure followed by
        # reopening within the bounded broker reopen grace.
        if end_utc <= next_open + REOPEN_GRACE:
            return SessionAvailability.CLOSED

        return SessionAvailability.OPEN

    # ==============================================================
    # INSTRUMENT RULES
    # ==============================================================

    @classmethod
    def _resolve_rule(
        cls,
        instrument: InstrumentSessionContext,
    ) -> _InstrumentRule | None:

        symbol = str(instrument.symbol or "").strip().upper()

        asset_class = (
            str(
                getattr(
                    instrument.asset_class,
                    "value",
                    instrument.asset_class,
                )
                or ""
            )
            .strip()
            .upper()
        )

        path = str(instrument.broker_path or "").replace("/", "\\")

        folder = path.split("\\", 1)[0].strip().upper()

        # ----------------------------------------------------------
        # FOREX
        # ----------------------------------------------------------

        if folder in {"FOREX M", "FOREX EXOTIC M"}:
            if asset_class != "FOREX":
                return None

            return _InstrumentRule(
                windows=(),
            )

        # ----------------------------------------------------------
        # METALS
        # ----------------------------------------------------------

        if folder == "METALS M":
            if asset_class != "METALS":
                return None

            supported_metals = {
                "XAUUSD",
                "XAUAUD",
                "XAUEUR",
                "XAGUSD",
                "XAGEUR",
                "XPDUSD",
                "XPTUSD",
            }

            if symbol not in supported_metals:
                return None

            return _InstrumentRule(
                windows=(),
            )

        # ----------------------------------------------------------
        # ENERGIES
        # ----------------------------------------------------------

        if folder == "OIL M":
            if symbol not in {"WTI", "XNGUSD", "BRENT"}:
                return None

            return _InstrumentRule(
                windows=(),
            )

        # ----------------------------------------------------------
        # CONVENTIONAL INDICES
        # ----------------------------------------------------------

        if folder == "INDICES M":
            if asset_class != "INDICES":
                return None

            supported_indices = {
                "AU200",
                "DE40",
                "EU50",
                "FR40",
                "HK50",
                "JP225",
                "UK100",
                "US100",
                "US30",
                "US500",
                "CHA50",
            }

            if symbol == "ES35" or symbol in supported_indices:
                holiday_calendar = {
                    "US100": "NASDAQ",
                    "US30": "NYSE",
                    "US500": "NYSE",
                }.get(symbol)

                return _InstrumentRule(
                    windows=(),
                    holiday_calendar=holiday_calendar,
                )

            return None

        # ----------------------------------------------------------
        # CRYPTO
        # ----------------------------------------------------------

        if folder == "CRYPTO M":
            if asset_class != "CRYPTO":
                return None

            supported_crypto = {
                "BTCUSD",
                "BTCEUR",
                "BTCGBP",
                "BCHUSD",
                "ETHUSD",
                "LTCUSD",
                "XRPUSD",
            }

            if symbol in supported_crypto:
                return _InstrumentRule(
                    windows=(),
                )

            return None

        # Shares, synthetic instruments and baskets deliberately
        # remain unresolved until their exact schedules are verified.
        return None

    # ==============================================================
    # WEEKLY SCHEDULES
    # ==============================================================

    @classmethod
    def _windows_for_day(
        cls,
        *,
        day: date,
        instrument: InstrumentSessionContext,
    ) -> tuple[tuple[int, int], ...] | None:

        symbol = str(instrument.symbol or "").strip().upper()

        asset_class = (
            str(
                getattr(
                    instrument.asset_class,
                    "value",
                    instrument.asset_class,
                )
                or ""
            )
            .strip()
            .upper()
        )

        path = str(instrument.broker_path or "").replace("/", "\\")
        folder = path.split("\\", 1)[0].strip().upper()

        weekday = day.weekday()

        # ----------------------------------------------------------
        # FOREX
        # ----------------------------------------------------------

        if folder in {"FOREX M", "FOREX EXOTIC M"}:
            if weekday >= 5:
                return ()

            opening = 2 if weekday == 0 else 0
            closing = 1439 if weekday == 4 else 1440

            return ((opening, closing),)

        # ----------------------------------------------------------
        # METALS
        # ----------------------------------------------------------

        if folder == "METALS M":
            if weekday >= 5:
                return ()

            if symbol == "XAUUSD":
                opening = 61 if weekday == 0 else 60
            else:
                opening = 62 if weekday == 0 else 61

            return ((opening, 1438),)

        # ----------------------------------------------------------
        # ENERGIES
        # ----------------------------------------------------------

        if folder == "OIL M":
            if weekday >= 5:
                return ()

            opening = 182 if symbol == "BRENT" else 62

            return ((opening, 1439),)

        # ----------------------------------------------------------
        # INDICES
        # ----------------------------------------------------------

        if folder == "INDICES M":
            if weekday >= 5:
                return ()

            if symbol == "ES35":
                return ((542, 1259),)

            # MT5 quote sessions for US100 are 01:00-23:58
            # from Monday through Friday. Use quote hours here
            # because this provider validates historical candles.
            if symbol == "US100":
                return ((60, 1438),)

            return ((62, 1439),)

        # ----------------------------------------------------------
        # CRYPTO
        # ----------------------------------------------------------

        if folder == "CRYPTO M":
            if symbol == "BTCUSD":
                if weekday == 6:
                    return (
                        (0, 9),
                        (19, 1440),
                    )

                return ((0, 1440),)

            if symbol in {
                "BTCEUR",
                "BTCGBP",
                "BCHUSD",
                "ETHUSD",
                "LTCUSD",
                "XRPUSD",
            }:
                if symbol == "BTCGBP" and weekday == 5:
                    return (
                        (5, 775),
                        (845, 1440),
                    )

                return ((5, 1440),)

        return None

    # ==============================================================
    # UTC CONVERSION
    # ==============================================================

    @staticmethod
    def _server_offset_for_date(
        server_date: date,
    ) -> timedelta:
        """
        Resolve JustMarkets server UTC offset for a historical date.

        The broker documents GMT+2/GMT+3 server time and its November
        2026 schedule notice links the shift to the US clock change.

        Server offset = UTC offset of New York + seven hours.
        """

        reference = datetime.combine(
            server_date,
            time(12, 0),
            tzinfo=UTC,
        )

        new_york_offset = reference.astimezone(
            NEW_YORK,
        ).utcoffset()

        if new_york_offset is None:
            raise ValueError(
                "Unable to resolve New York UTC offset.",
            )

        return timedelta(hours=7) + new_york_offset

    @classmethod
    def _local_minutes_to_utc(
        cls,
        *,
        server_date: date,
        minute: int,
    ) -> datetime:

        local_value = datetime.combine(
            server_date,
            time.min,
        ) + timedelta(minutes=minute)

        offset = cls._server_offset_for_date(
            server_date,
        )

        return (local_value - offset).replace(
            tzinfo=UTC,
        )

    # ==============================================================
    # HOLIDAY CALENDARS
    # ==============================================================

    @staticmethod
    def _calendar_has_session(
        calendar_name: str,
        day: date,
    ) -> bool:

        calendar = _market_calendar(
            calendar_name,
        )

        schedule = calendar.schedule(
            start_date=day.isoformat(),
            end_date=day.isoformat(),
        )

        return not schedule.empty

    # ==============================================================
    # SESSION GENERATION
    # ==============================================================

    @classmethod
    def _build_sessions(
        cls,
        *,
        start: datetime,
        end: datetime,
        instrument: InstrumentSessionContext,
        rule: _InstrumentRule,
    ) -> list[tuple[datetime, datetime]]:

        sessions: list[tuple[datetime, datetime]] = []

        first_day = start.date() - timedelta(days=7)
        last_day = end.date() + timedelta(days=7)

        day = first_day

        while day <= last_day:

            windows = cls._windows_for_day(
                day=day,
                instrument=instrument,
            )

            if windows is None:
                return []

            if rule.holiday_calendar is not None:
                if not cls._calendar_has_session(
                    rule.holiday_calendar,
                    day,
                ):
                    day += timedelta(days=1)
                    continue

            for opening_minute, closing_minute in windows:
                session_open = cls._local_minutes_to_utc(
                    server_date=day,
                    minute=opening_minute,
                )

                session_close = cls._local_minutes_to_utc(
                    server_date=day,
                    minute=closing_minute,
                )

                if session_open < session_close:
                    sessions.append(
                        (
                            session_open,
                            session_close,
                        ),
                    )

            day += timedelta(days=1)

        sessions.sort(
            key=lambda session: session[0],
        )

        return sessions

    # ==============================================================
    # DATETIME
    # ==============================================================

    @staticmethod
    def _as_utc(value: datetime) -> datetime:

        if value.tzinfo is None:
            return value.replace(
                tzinfo=UTC,
            )

        return value.astimezone(UTC)


def register_justmarkets_session_provider() -> None:
    """Register the JustMarkets provider."""

    register_session_provider(
        JustMarketsSessionProvider(),
    )