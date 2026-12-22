from __future__ import annotations

import logging
import math
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

import MetaTrader5 as mt5

from app.broker.errors import MT5ConnectionError
from app.broker.mt5_lock import mt5_synchronized
from app.core.logging import logger


_diagnostic_logger = logging.getLogger("mt5_bridge.btc_history_diagnostic")

if not _diagnostic_logger.handlers:
    _diagnostic_logger.setLevel(logging.INFO)
    _diagnostic_logger.propagate = False

    diagnostic_path = (
        Path(__file__).resolve().parents[2] / "data" / "btc_historical_diagnostic.log"
    )

    diagnostic_path.parent.mkdir(parents=True, exist_ok=True)

    diagnostic_handler = logging.FileHandler(
        diagnostic_path,
        encoding="utf-8",
    )

    diagnostic_handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    )

    _diagnostic_logger.addHandler(diagnostic_handler)


class _NormalizedMT5Tick:
    """Preserve the MT5 tick _asdict() interface after timestamp normalization."""

    __slots__ = ("_data",)

    def __init__(self, data: dict[str, Any]) -> None:
        self._data = dict(data)

    def _asdict(self) -> dict[str, Any]:
        return dict(self._data)


class MarketDataBroker:
    """
    Low-level broker responsible for retrieving market data
    directly from MetaTrader 5.

    Authentication and connection recovery belong to the connection
    layer. HTTP response handling belongs to the API route layer.

    Return semantics for candle retrieval:

        None:
            The request could not be completed because the terminal
            is unavailable, the symbol or parameters are invalid,
            or MT5 reported a retrieval failure.

        Empty NumPy array:
            MT5 accepted the request but returned no valid candles
            for the requested interval.

        Non-empty NumPy array:
            Historical candles were retrieved successfully.

    All complete tick and candle retrieval operations are protected
    by the process-wide MT5 API lock.
    """

    CONNECTION_ERROR_CODES = {
        -10001,
        -10002,
        -10003,
        -10004,
        -10005,
    }

    # =========================================================
    # ERROR HELPERS
    # =========================================================

    @staticmethod
    def _last_error() -> Any:
        """Capture the latest MT5 error defensively."""
        try:
            return mt5.last_error()
        except Exception:
            return None

    @classmethod
    def _is_connection_error(cls, error: Any) -> bool:
        """Identify common MT5 IPC and internal connection errors."""
        if isinstance(error, (tuple, list)) and error:
            try:
                if int(error[0]) in cls.CONNECTION_ERROR_CODES:
                    return True
            except (TypeError, ValueError, OverflowError):
                pass

        message = str(error).lower()

        indicators = (
            "no ipc connection",
            "ipc connection",
            "internal fail connect",
            "internal fail send",
            "internal fail receive",
            "internal fail timeout",
        )

        return any(indicator in message for indicator in indicators)

    @classmethod
    def _raise_if_connection_error(
        cls,
        operation: str,
        error: Any = None,
    ) -> None:
        """Propagate MT5 IPC failures to the API exception handler."""

        if error is None:
            error = cls._last_error()

        if cls._is_connection_error(error):
            raise MT5ConnectionError(
                operation=operation,
                mt5_error=error,
            )

    @classmethod
    def _terminal_ready(cls) -> bool:
        """
        Check whether the MT5 terminal is available and connected.

        Connection failures propagate to the API layer.
        No reconnection is performed here.
        """

        try:
            terminal = mt5.terminal_info()

            if terminal is None:
                error = cls._last_error()

                raise MT5ConnectionError(
                    operation="terminal readiness check",
                    mt5_error=error,
                )

            if not bool(getattr(terminal, "connected", False)):
                error = cls._last_error()

                raise MT5ConnectionError(
                    operation="terminal connection check",
                    mt5_error=(
                        error
                        if cls._is_connection_error(error)
                        else "MT5 terminal reports connected=False"
                    ),
                )

            return True

        except MT5ConnectionError:
            raise

        except Exception:
            error = cls._last_error()

            cls._raise_if_connection_error(
                "terminal readiness check",
                error,
            )

            logger.exception("Failed to inspect MT5 terminal readiness.")
            return False

    # =========================================================
    # SYMBOL SELECTION
    # =========================================================

    @staticmethod
    def _ensure_symbol_selected(symbol: str) -> bool:
        """
        Ensure the MT5 symbol exists and is visible.

        The caller must hold MT5_API_LOCK for the complete operation.
        """
        try:
            info = mt5.symbol_info(symbol)

        except Exception:
            MarketDataBroker._raise_if_connection_error(
                f"symbol lookup for {symbol}"
            )

            logger.exception(
                "MT5 symbol lookup raised an exception | "
                "symbol=%s | last_error=%s",
                symbol,
                MarketDataBroker._last_error(),
            )
            return False

        if info is None:
            error = MarketDataBroker._last_error()

            MarketDataBroker._raise_if_connection_error(
                f"symbol lookup for {symbol}",
                error,
            )

            logger.warning(
                "MT5 symbol lookup failed | symbol=%s | last_error=%s",
                symbol,
                error,
            )
            return False

        if not info.visible:
            try:
                selected = mt5.symbol_select(symbol, True)

            except Exception:
                logger.exception(
                    "MT5 symbol selection raised an exception | "
                    "symbol=%s | last_error=%s",
                    symbol,
                    MarketDataBroker._last_error(),
                )
                return False

            if not selected:
                logger.error(
                    "Failed to select MT5 symbol | "
                    "symbol=%s | last_error=%s",
                    symbol,
                    MarketDataBroker._last_error(),
                )
                return False

            logger.info("Selected MT5 symbol: %s", symbol)

        return True

    # =========================================================
    # DATETIME HELPERS
    # =========================================================

    @staticmethod
    def _normalize_utc(
        value: datetime | None,
    ) -> datetime | None:
        """
        Normalize a datetime to an explicit UTC-aware datetime.

        AQE stores and requests historical data in UTC.
        """
        if value is None:
            return None

        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)

        return value.astimezone(timezone.utc)

    @staticmethod
    def _timestamp_to_utc(
        timestamp: Any,
    ) -> datetime | None:
        """Convert an MT5 Unix timestamp into a UTC datetime."""
        try:
            timestamp_value = int(timestamp)
        except (TypeError, ValueError, OverflowError):
            return None

        if timestamp_value <= 0:
            return None

        try:
            return datetime.fromtimestamp(
                timestamp_value,
                tz=timezone.utc,
            )
        except (OverflowError, OSError, ValueError):
            return None

    @staticmethod
    def _active_broker_server() -> str | None:
        """Return the server identity maintained by ConnectionService."""
        try:
            from app.services.connection_service import connection_service

            server = connection_service.server
        except Exception:
            logger.exception("Unable to resolve the active MT5 broker server.")
            return None

        return server.strip() if isinstance(server, str) and server.strip() else None

    @staticmethod
    def _is_justmarkets_server(broker_server: str | None) -> bool:
        return (
            isinstance(broker_server, str)
            and "JUSTMARKETS" in broker_server.upper()
        )

    @staticmethod
    def _justmarkets_server_offset(server_date) -> timedelta:
        """
        Resolve the historical JustMarkets server UTC offset.

        Server offset = New York UTC offset + seven hours.
        """
        from zoneinfo import ZoneInfo

        reference = datetime.combine(
            server_date,
            time(12, 0),
            tzinfo=timezone.utc,
        )

        new_york_offset = reference.astimezone(
            ZoneInfo("America/New_York"),
        ).utcoffset()

        if new_york_offset is None:
            raise ValueError("Unable to resolve New York UTC offset.")

        return timedelta(hours=7) + new_york_offset

    @classmethod
    def _utc_to_mt5_server_datetime(
        cls,
        value: datetime,
        *,
        broker_server: str | None,
    ) -> datetime:
        """
        Convert an AQE UTC request boundary to the JustMarkets
        broker-server wall-clock representation expected by MT5.

        The returned datetime remains timezone-aware so its numeric
        timestamp represents the shifted server-clock value.
        """
        value = cls._normalize_utc(value)

        if value is None:
            raise ValueError("Historical request datetime cannot be None.")

        if not cls._is_justmarkets_server(broker_server):
            return value

        offset = cls._justmarkets_server_offset(value.date())

        return value + offset

    @classmethod
    def _normalize_mt5_timestamp(
        cls,
        timestamp: Any,
        *,
        broker_server: str | None,
    ) -> int:
        """
        Convert a JustMarkets broker-server wall-clock timestamp to UTC.

        MT5 historical timestamps for this connection are interpreted
        using the broker server clock. The server offset is removed
        before timestamps enter AQE.
        """
        timestamp_value = int(timestamp)

        if timestamp_value <= 0 or not cls._is_justmarkets_server(
            broker_server,
        ):
            return timestamp_value

        server_wall_time = datetime.fromtimestamp(
            timestamp_value,
            tz=timezone.utc,
        ).replace(tzinfo=None)

        offset = cls._justmarkets_server_offset(
            server_wall_time.date(),
        )

        utc_value = (server_wall_time - offset).replace(
            tzinfo=timezone.utc,
        )

        return int(utc_value.timestamp())

    @classmethod
    def _normalize_mt5_rates(
        cls,
        rates: Any,
        *,
        broker_server: str | None,
    ) -> Any | None:
        """
        Convert JustMarkets historical candle timestamps from
        broker-server time to UTC.

        A copy is returned so the original MT5 result is not mutated.
        """
        if rates is None or not cls._is_justmarkets_server(broker_server):
            return rates

        try:
            dtype_names = getattr(
                getattr(rates, "dtype", None),
                "names",
                None,
            )

            if not dtype_names or "time" not in dtype_names:
                logger.error(
                    "Cannot normalize JustMarkets historical candles: "
                    "missing time field | server=%s",
                    broker_server,
                )
                return None

            normalized_rates = rates.copy()

            normalized_rates["time"] = [
                cls._normalize_mt5_timestamp(
                    timestamp,
                    broker_server=broker_server,
                )
                for timestamp in rates["time"]
            ]

            return normalized_rates

        except Exception:
            logger.exception(
                "Failed to normalize JustMarkets historical candles | "
                "server=%s",
                broker_server,
            )
            return None

    @classmethod
    def _normalize_mt5_tick(
        cls,
        tick: Any,
        *,
        broker_server: str | None,
    ) -> Any | None:
        """Normalize a live JustMarkets tick without changing its prices."""
        if tick is None or not cls._is_justmarkets_server(broker_server):
            return tick

        try:
            data = tick._asdict()

            if not isinstance(data, dict) or "time" not in data:
                raise ValueError("MT5 tick has no usable time field.")

            raw_time = int(data["time"])

            normalized_time = cls._normalize_mt5_timestamp(
                raw_time,
                broker_server=broker_server,
            )

            data["time"] = normalized_time

            if "time_msc" in data:
                raw_time_msc = int(data["time_msc"])

                if raw_time_msc > 0 and raw_time > 0:
                    data["time_msc"] = (
                        raw_time_msc
                        - (raw_time - normalized_time) * 1000
                    )

            return _NormalizedMT5Tick(data)

        except Exception:
            logger.exception(
                "Failed to normalize JustMarkets live tick. "
                "Rejecting the tick | server=%s",
                broker_server,
            )
            return None

    # =========================================================
    # CANDLE VALIDATION
    # =========================================================

    @staticmethod
    def _filter_rates_to_requested_range(
        *,
        symbol: str,
        timeframe: int,
        requested_start: datetime,
        requested_end: datetime,
        rates: Any,
        last_error: Any,
    ) -> Any | None:
        """
        Validate and filter a structured MT5 candle array.

        The requested interval is half-open:

            requested_start <= candle_timestamp < requested_end

        This method receives normalized UTC candle timestamps.
        """
        try:
            dtype_names = getattr(
                getattr(rates, "dtype", None),
                "names",
                None,
            )

            if not dtype_names or "time" not in dtype_names:
                logger.error(
                    "MT5 returned candles without a usable time field; "
                    "rejecting the response | "
                    "symbol=%s | timeframe=%s | "
                    "requested_start=%s | requested_end=%s | "
                    "last_error=%s",
                    symbol,
                    timeframe,
                    requested_start.isoformat(),
                    requested_end.isoformat(),
                    last_error,
                )
                return None

            original_count = len(rates)

            if original_count == 0:
                return rates

            timestamps = rates["time"]

            start_epoch = requested_start.timestamp()
            end_epoch = requested_end.timestamp()

            valid_mask = (
                (timestamps >= start_epoch)
                & (timestamps < end_epoch)
                & (timestamps > 0)
            )

            valid_count = int(valid_mask.sum())
            rejected_count = original_count - valid_count

            if rejected_count:
                try:
                    first_original = MarketDataBroker._describe_candle(rates[0])
                    last_original = MarketDataBroker._describe_candle(rates[-1])
                except (IndexError, TypeError, ValueError):
                    first_original = None
                    last_original = None

                logger.error(
                    "MT5 returned candles outside the requested "
                    "historical range; filtering invalid candles | "
                    "symbol=%s | timeframe=%s | "
                    "requested_start=%s | requested_end=%s | "
                    "received=%s | accepted=%s | rejected=%s | "
                    "original_first=%s | original_last=%s | "
                    "last_error=%s",
                    symbol,
                    timeframe,
                    requested_start.isoformat(),
                    requested_end.isoformat(),
                    original_count,
                    valid_count,
                    rejected_count,
                    first_original,
                    last_original,
                    last_error,
                )

            filtered_rates = rates[valid_mask]

            if len(filtered_rates) == 0 and original_count > 0:
                logger.error(
                    "No MT5 candles remain inside the requested "
                    "historical range | "
                    "symbol=%s | timeframe=%s | "
                    "requested_start=%s | requested_end=%s | "
                    "original_count=%s | rejected_count=%s | "
                    "last_error=%s",
                    symbol,
                    timeframe,
                    requested_start.isoformat(),
                    requested_end.isoformat(),
                    original_count,
                    rejected_count,
                    last_error,
                )

            return filtered_rates

        except (
            AttributeError,
            IndexError,
            KeyError,
            TypeError,
            ValueError,
            OverflowError,
        ):
            logger.exception(
                "Could not validate MT5 candle timestamps; "
                "rejecting the response | "
                "symbol=%s | timeframe=%s | "
                "requested_start=%s | requested_end=%s | "
                "last_error=%s",
                symbol,
                timeframe,
                requested_start.isoformat(),
                requested_end.isoformat(),
                last_error,
            )
            return None

    # =========================================================
    # CANDLE DIAGNOSTICS
    # =========================================================

    @staticmethod
    def _describe_candle(
        rate: Any,
    ) -> dict[str, Any]:
        """Extract diagnostic information from an MT5 NumPy candle."""
        try:
            timestamp = rate["time"]
        except (KeyError, IndexError, TypeError, ValueError):
            timestamp = None

        timestamp_utc = MarketDataBroker._timestamp_to_utc(
            timestamp,
        )

        description: dict[str, Any] = {
            "timestamp": (
                int(timestamp)
                if timestamp is not None
                else None
            ),
            "timestamp_utc": (
                timestamp_utc.isoformat()
                if timestamp_utc is not None
                else None
            ),
        }

        for field in (
            "open",
            "high",
            "low",
            "close",
            "tick_volume",
            "real_volume",
            "spread",
        ):
            try:
                value = rate[field]
            except (KeyError, IndexError, TypeError, ValueError):
                continue

            try:
                if hasattr(value, "item"):
                    value = value.item()
            except Exception:
                pass

            description[field] = value

        return description

    @staticmethod
    def _log_range_result(
        *,
        symbol: str,
        timeframe: int,
        requested_start: datetime,
        requested_end: datetime,
        rates: Any,
        last_error: Any,
    ) -> None:
        """
        Log diagnostics for a historical range response.

        Includes returned candle count, first and last timestamps,
        returned timespan and sparse-range warnings.
        """
        try:
            rate_count = len(rates)

        except (TypeError, ValueError):
            logger.error(
                "Unable to inspect MT5 historical result | "
                "symbol=%s | timeframe=%s | result=%r | "
                "last_error=%s",
                symbol,
                timeframe,
                rates,
                last_error,
            )
            return

        if rate_count == 0:
            logger.warning(
                "MT5 historical range returned zero candles | "
                "symbol=%s | timeframe=%s | "
                "requested_start=%s | requested_end=%s | "
                "last_error=%s",
                symbol,
                timeframe,
                requested_start.isoformat(),
                requested_end.isoformat(),
                last_error,
            )
            return

        first_candle = MarketDataBroker._describe_candle(rates[0])
        last_candle = MarketDataBroker._describe_candle(rates[-1])

        first_datetime = MarketDataBroker._timestamp_to_utc(
            first_candle.get("timestamp"),
        )
        last_datetime = MarketDataBroker._timestamp_to_utc(
            last_candle.get("timestamp"),
        )

        returned_span_seconds: float | None = None

        if first_datetime is not None and last_datetime is not None:
            returned_span_seconds = (
                last_datetime - first_datetime
            ).total_seconds()

        requested_span_seconds = (
            requested_end - requested_start
        ).total_seconds()

        logger.info(
            "MT5 historical range diagnostics | "
            "symbol=%s | timeframe=%s | "
            "requested_start=%s | requested_end=%s | "
            "requested_span_seconds=%s | returned_count=%s | "
            "first_timestamp=%s | first_timestamp_utc=%s | "
            "last_timestamp=%s | last_timestamp_utc=%s | "
            "returned_span_seconds=%s | last_error=%s",
            symbol,
            timeframe,
            requested_start.isoformat(),
            requested_end.isoformat(),
            requested_span_seconds,
            rate_count,
            first_candle.get("timestamp"),
            first_candle.get("timestamp_utc"),
            last_candle.get("timestamp"),
            last_candle.get("timestamp_utc"),
            returned_span_seconds,
            last_error,
        )

        logger.info(
            "MT5 first historical candle | "
            "symbol=%s | timeframe=%s | candle=%s",
            symbol,
            timeframe,
            first_candle,
        )

        logger.info(
            "MT5 last historical candle | "
            "symbol=%s | timeframe=%s | candle=%s",
            symbol,
            timeframe,
            last_candle,
        )

        if rate_count == 1:
            logger.warning(
                "MT5 returned ONLY ONE candle for a historical range | "
                "symbol=%s | timeframe=%s | "
                "requested_start=%s | requested_end=%s | "
                "returned_candle=%s | last_error=%s",
                symbol,
                timeframe,
                requested_start.isoformat(),
                requested_end.isoformat(),
                first_candle,
                last_error,
            )

        elif (
            first_datetime is not None
            and last_datetime is not None
            and requested_span_seconds > 0
            and returned_span_seconds is not None
            and returned_span_seconds < requested_span_seconds * 0.01
        ):
            logger.warning(
                "MT5 returned unusually sparse historical data | "
                "symbol=%s | timeframe=%s | "
                "requested_span_seconds=%s | "
                "returned_span_seconds=%s | returned_count=%s | "
                "first=%s | last=%s | last_error=%s",
                symbol,
                timeframe,
                requested_span_seconds,
                returned_span_seconds,
                rate_count,
                first_candle.get("timestamp_utc"),
                last_candle.get("timestamp_utc"),
                last_error,
            )

    # =========================================================
    # TICK VALIDATION
    # =========================================================

    @staticmethod
    def _validate_tick(
        symbol: str,
        tick: Any,
    ) -> bool:
        """
        Reject invalid ticks before they enter the AQE data pipeline.

        This method is called from get_tick(), while the shared lock
        remains held.
        """
        if tick is None:
            MarketDataBroker._raise_if_connection_error(
                f"tick retrieval for {symbol}"
            )

            logger.warning(
                "MT5 returned no tick | "
                "symbol=%s | last_error=%s",
                symbol,
                MarketDataBroker._last_error(),
            )
            return False

        try:
            data = tick._asdict()

        except (AttributeError, TypeError):
            logger.error(
                "Invalid MT5 tick object | symbol=%s | tick=%r",
                symbol,
                tick,
            )
            return False

        try:
            timestamp_value = int(data.get("time") or 0)
            bid_value = float(data.get("bid") or 0.0)
            ask_value = float(data.get("ask") or 0.0)

        except (TypeError, ValueError, OverflowError):
            logger.error(
                "Invalid MT5 tick values | "
                "symbol=%s | tick=%r | last_error=%s",
                symbol,
                data,
                MarketDataBroker._last_error(),
            )
            return False

        if timestamp_value <= 0:
            logger.warning(
                "Rejected MT5 tick: invalid timestamp | "
                "symbol=%s | timestamp=%r | tick=%r | "
                "last_error=%s",
                symbol,
                data.get("time"),
                data,
                MarketDataBroker._last_error(),
            )
            return False

        if not math.isfinite(bid_value) or bid_value <= 0:
            logger.warning(
                "Rejected MT5 tick: invalid bid | "
                "symbol=%s | bid=%r | tick=%r | last_error=%s",
                symbol,
                data.get("bid"),
                data,
                MarketDataBroker._last_error(),
            )
            return False

        if not math.isfinite(ask_value) or ask_value <= 0:
            logger.warning(
                "Rejected MT5 tick: invalid ask | "
                "symbol=%s | ask=%r | tick=%r | last_error=%s",
                symbol,
                data.get("ask"),
                data,
                MarketDataBroker._last_error(),
            )
            return False

        if ask_value < bid_value:
            logger.warning(
                "Rejected MT5 tick: ask is below bid | "
                "symbol=%s | bid=%s | ask=%s | tick=%r | "
                "last_error=%s",
                symbol,
                bid_value,
                ask_value,
                data,
                MarketDataBroker._last_error(),
            )
            return False

        return True

    # =========================================================
    # TICK RETRIEVAL
    # =========================================================

    @staticmethod
    @mt5_synchronized
    def get_tick(symbol: str):
        """
        Retrieve the latest valid tick.

        The shared MT5 lock covers terminal checking, symbol selection,
        tick retrieval and tick validation.
        """
        symbol = symbol.strip()

        if not symbol:
            logger.warning("Cannot retrieve tick: empty symbol.")
            return None

        if not MarketDataBroker._terminal_ready():
            logger.error(
                "Cannot retrieve tick: MT5 terminal unavailable | "
                "symbol=%s | last_error=%s",
                symbol,
                MarketDataBroker._last_error(),
            )
            return None

        broker_server = MarketDataBroker._active_broker_server()

        if not MarketDataBroker._ensure_symbol_selected(symbol):
            return None

        try:
            tick = mt5.symbol_info_tick(symbol)

        except Exception:
            MarketDataBroker._raise_if_connection_error(
                f"tick retrieval for {symbol}"
            )

            logger.exception(
                "MT5 tick retrieval raised an exception | "
                "symbol=%s | last_error=%s",
                symbol,
                MarketDataBroker._last_error(),
            )
            return None

        tick = MarketDataBroker._normalize_mt5_tick(
            tick,
            broker_server=broker_server,
        )

        if not MarketDataBroker._validate_tick(symbol, tick):
            return None

        return tick

    # =========================================================
    # CANDLE RETRIEVAL
    # =========================================================

    @staticmethod
    @mt5_synchronized
    def get_candles(
        symbol: str,
        timeframe: int,
        count: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ):
        """
        Retrieve historical OHLCV candles from MT5.

        Range mode:
            AQE supplies UTC boundaries.
            JustMarkets boundaries are converted to broker-server time
            before copy_rates_range().
            Returned JustMarkets candle timestamps are converted back
            to UTC before validation and return.

        Latest-N mode:
            If neither start nor end is supplied, use
            copy_rates_from_pos() and normalize returned timestamps.

        Returns:
            Non-empty NumPy structured array for valid candles.
            Empty NumPy structured array for a valid empty result.
            None for an unavailable terminal, invalid request or
            failed retrieval.

        The shared lock covers the entire operation, including symbol
        selection, date normalization, retrieval and diagnostics.
        """
        if not isinstance(symbol, str):
            logger.warning(
                "Cannot retrieve candles: symbol must be a string | "
                "symbol=%r",
                symbol,
            )
            return None

        symbol = symbol.strip()

        if not symbol:
            logger.warning("Cannot retrieve candles: empty symbol.")
            return None

        if not isinstance(timeframe, int) or isinstance(timeframe, bool):
            logger.warning(
                "Invalid MT5 timeframe | symbol=%s | timeframe=%r",
                symbol,
                timeframe,
            )
            return None

        # ---------------------------------------------------------
        # Verify terminal availability.
        # ---------------------------------------------------------

        if not MarketDataBroker._terminal_ready():
            logger.error(
                "MT5 terminal information unavailable or disconnected "
                "while retrieving candles | symbol=%s | last_error=%s",
                symbol,
                MarketDataBroker._last_error(),
            )
            return None

        broker_server = MarketDataBroker._active_broker_server()

        # ---------------------------------------------------------
        # Ensure the symbol is available.
        # ---------------------------------------------------------

        if not MarketDataBroker._ensure_symbol_selected(symbol):
            return None

        try:
            symbol_info = mt5.symbol_info(symbol)

        except Exception:
            logger.exception(
                "MT5 symbol verification raised an exception | "
                "symbol=%s | last_error=%s",
                symbol,
                MarketDataBroker._last_error(),
            )
            return None

        if symbol_info is None:
            MarketDataBroker._raise_if_connection_error(
                f"symbol information retrieval for {symbol}"
            )

            logger.error(
                "MT5 symbol information unavailable | "
                "symbol=%s | last_error=%s",
                symbol,
                MarketDataBroker._last_error(),
            )
            return None

        # ---------------------------------------------------------
        # Normalize dates and validate the requested interval.
        # ---------------------------------------------------------

        start = MarketDataBroker._normalize_utc(start)
        end = MarketDataBroker._normalize_utc(end)

        if start is not None and end is not None and start >= end:
            logger.warning(
                "Invalid or empty candle range | "
                "symbol=%s | start=%s | end=%s",
                symbol,
                start.isoformat(),
                end.isoformat(),
            )
            return None

        # =========================================================
        # RANGE-BASED RETRIEVAL
        # =========================================================

        if start is not None or end is not None:
            if start is None:
                start = end

            if end is None:
                end = datetime.now(timezone.utc)

            requested_start = start
            requested_end = end

            if requested_start is None or requested_end is None:
                logger.error(
                    "Could not establish historical candle range | "
                    "symbol=%s | start=%s | end=%s",
                    symbol,
                    requested_start,
                    requested_end,
                )
                return None

            if requested_start >= requested_end:
                logger.warning(
                    "Invalid or empty candle range | "
                    "symbol=%s | start=%s | end=%s",
                    symbol,
                    requested_start.isoformat(),
                    requested_end.isoformat(),
                )
                return None

            if count is not None:
                if (
                    not isinstance(count, int)
                    or isinstance(count, bool)
                    or count < 1
                ):
                    logger.warning(
                        "Invalid candle count | symbol=%s | count=%r",
                        symbol,
                        count,
                    )
                    return None

            # Convert only the MT5 request boundaries.
            # AQE's requested_start/requested_end remain UTC.
            try:
                mt5_start = MarketDataBroker._utc_to_mt5_server_datetime(
                    requested_start,
                    broker_server=broker_server,
                )

                mt5_end = MarketDataBroker._utc_to_mt5_server_datetime(
                    requested_end,
                    broker_server=broker_server,
                )

            except Exception:
                logger.exception(
                    "Failed to convert historical request boundaries | "
                    "symbol=%s | server=%s | start=%s | end=%s",
                    symbol,
                    broker_server,
                    requested_start.isoformat(),
                    requested_end.isoformat(),
                )
                return None

            logger.info(
                "Requesting MT5 historical candles | "
                "symbol=%s | timeframe=%s | "
                "requested_start_utc=%s | requested_end_utc=%s | "
                "mt5_start=%s | mt5_end=%s | server=%s",
                symbol,
                timeframe,
                requested_start.isoformat(),
                requested_end.isoformat(),
                mt5_start.isoformat(),
                mt5_end.isoformat(),
                broker_server,
            )

            try:
                rates = mt5.copy_rates_range(
                    symbol,
                    timeframe,
                    mt5_start,
                    mt5_end,
                )

            except Exception:
                MarketDataBroker._raise_if_connection_error(
                    f"historical candle retrieval for {symbol}"
                )

                logger.exception(
                    "MT5 copy_rates_range raised an exception | "
                    "symbol=%s | timeframe=%s | "
                    "requested_start_utc=%s | requested_end_utc=%s | "
                    "mt5_start=%s | mt5_end=%s | last_error=%s",
                    symbol,
                    timeframe,
                    requested_start.isoformat(),
                    requested_end.isoformat(),
                    mt5_start.isoformat(),
                    mt5_end.isoformat(),
                    MarketDataBroker._last_error(),
                )
                return None

            # Capture the error immediately after the original MT5 call.
            last_error = MarketDataBroker._last_error()

            # -----------------------------------------------------
            # TEMPORARY: compare MT5 historical retrieval methods
            # for the known US100 daily break.
            #
            # The request is specified in AQE UTC.
            # Every MT5 call uses converted server-clock boundaries.
            # Diagnostic results are normalized before comparison.
            # -----------------------------------------------------

            diagnostic_start = datetime(
                2026,
                1,
                6,
                23,
                30,
                tzinfo=timezone.utc,
            )

            diagnostic_end = datetime(
                2026,
                1,
                7,
                1,
                15,
                tzinfo=timezone.utc,
            )

            if (
                symbol == "US100.std"
                and requested_start <= diagnostic_start
                and requested_end >= diagnostic_end
            ):
                logger.warning(
                    "US100 JAN 2026 DIAGNOSTIC ENTERED | "
                    "symbol=%s | requested_start_utc=%s | "
                    "requested_end_utc=%s | mt5_start=%s | mt5_end=%s",
                    symbol,
                    requested_start.isoformat(),
                    requested_end.isoformat(),
                    mt5_start.isoformat(),
                    mt5_end.isoformat(),
                )

                try:
                    alternative_rates = mt5.copy_rates_from(
                        symbol,
                        timeframe,
                        mt5_end,
                        100,
                    )

                    alternative_error = MarketDataBroker._last_error()

                    if alternative_rates is None:
                        logger.warning(
                            "MT5 COPY_RATES_FROM DIAGNOSTIC | "
                            "symbol=%s | result=None | error=%s",
                            symbol,
                            alternative_error,
                        )

                    else:
                        alternative_rates = (
                            MarketDataBroker._normalize_mt5_rates(
                                alternative_rates,
                                broker_server=broker_server,
                            )
                        )

                        if alternative_rates is None:
                            logger.warning(
                                "MT5 COPY_RATES_FROM DIAGNOSTIC | "
                                "symbol=%s | normalization failed",
                                symbol,
                            )
                        else:
                            alternative_times = sorted(
                                int(value)
                                for value in alternative_rates["time"]
                                if diagnostic_start.timestamp()
                                <= int(value)
                                < diagnostic_end.timestamp()
                            )

                            logger.warning(
                                "MT5 COPY_RATES_FROM DIAGNOSTIC | "
                                "symbol=%s | returned_count=%s | "
                                "in_range_count=%s | timestamps_utc=%s | "
                                "error=%s",
                                symbol,
                                len(alternative_rates),
                                len(alternative_times),
                                [
                                    datetime.fromtimestamp(
                                        value,
                                        tz=timezone.utc,
                                    ).isoformat()
                                    for value in alternative_times
                                ],
                                alternative_error,
                            )

                    # Test historical tick retrieval one M15 interval
                    # at a time. Each UTC boundary is converted to
                    # server time before calling MT5.
                    bucket_start_utc = diagnostic_start

                    while bucket_start_utc < diagnostic_end:
                        bucket_end_utc = min(
                            bucket_start_utc + timedelta(minutes=15),
                            diagnostic_end,
                        )

                        mt5_bucket_start = (
                            MarketDataBroker._utc_to_mt5_server_datetime(
                                bucket_start_utc,
                                broker_server=broker_server,
                            )
                        )

                        mt5_bucket_end = (
                            MarketDataBroker._utc_to_mt5_server_datetime(
                                bucket_end_utc,
                                broker_server=broker_server,
                            )
                        )

                        try:
                            ticks = mt5.copy_ticks_range(
                                symbol,
                                mt5_bucket_start,
                                mt5_bucket_end,
                                mt5.COPY_TICKS_ALL,
                            )

                            ticks_error = MarketDataBroker._last_error()

                        except Exception:
                            ticks_error = MarketDataBroker._last_error()

                            logger.exception(
                                "MT5 TICK WINDOW DIAGNOSTIC raised an exception | "
                                "symbol=%s | start_utc=%s | end_utc=%s | "
                                "mt5_start=%s | mt5_end=%s | error=%s",
                                symbol,
                                bucket_start_utc.isoformat(),
                                bucket_end_utc.isoformat(),
                                mt5_bucket_start.isoformat(),
                                mt5_bucket_end.isoformat(),
                                ticks_error,
                            )

                            bucket_start_utc = bucket_end_utc
                            continue

                        if ticks is None:
                            logger.warning(
                                "MT5 TICK WINDOW DIAGNOSTIC | "
                                "symbol=%s | start_utc=%s | end_utc=%s | "
                                "result=None | error=%s",
                                symbol,
                                bucket_start_utc.isoformat(),
                                bucket_end_utc.isoformat(),
                                ticks_error,
                            )

                        else:
                            returned_count = len(ticks)

                            start_ms = int(
                                bucket_start_utc.timestamp() * 1000
                            )

                            end_ms = int(
                                bucket_end_utc.timestamp() * 1000
                            )

                            tick_times = []

                            names = (
                                getattr(
                                    getattr(ticks, "dtype", None),
                                    "names",
                                    None,
                                )
                                or ()
                            )

                            if "time_msc" in names or "time" in names:
                                for tick in ticks:
                                    try:
                                        if "time_msc" in names:
                                            timestamp_ms = int(
                                                tick["time_msc"]
                                            )
                                        else:
                                            timestamp_ms = (
                                                int(tick["time"]) * 1000
                                            )

                                        raw_seconds = timestamp_ms // 1000

                                        normalized_seconds = (
                                            MarketDataBroker._normalize_mt5_timestamp(
                                                raw_seconds,
                                                broker_server=broker_server,
                                            )
                                        )

                                        normalized_timestamp_ms = (
                                            timestamp_ms
                                            - (
                                                raw_seconds
                                                - normalized_seconds
                                            ) * 1000
                                        )

                                    except (
                                        KeyError,
                                        TypeError,
                                        ValueError,
                                        OverflowError,
                                    ):
                                        continue

                                    if (
                                        start_ms
                                        <= normalized_timestamp_ms
                                        < end_ms
                                    ):
                                        tick_times.append(
                                            normalized_timestamp_ms
                                        )

                            first_tick = (
                                datetime.fromtimestamp(
                                    min(tick_times) / 1000,
                                    tz=timezone.utc,
                                ).isoformat()
                                if tick_times
                                else None
                            )

                            last_tick = (
                                datetime.fromtimestamp(
                                    max(tick_times) / 1000,
                                    tz=timezone.utc,
                                ).isoformat()
                                if tick_times
                                else None
                            )

                            logger.warning(
                                "MT5 TICK WINDOW DIAGNOSTIC | "
                                "symbol=%s | start_utc=%s | end_utc=%s | "
                                "returned_count=%s | in_window_count=%s | "
                                "first_tick_utc=%s | last_tick_utc=%s | "
                                "error=%s",
                                symbol,
                                bucket_start_utc.isoformat(),
                                bucket_end_utc.isoformat(),
                                returned_count,
                                len(tick_times),
                                first_tick,
                                last_tick,
                                ticks_error,
                            )

                        bucket_start_utc = bucket_end_utc

                except Exception:
                    logger.exception(
                        "MT5 alternative historical retrieval diagnostic failed | "
                        "symbol=%s | timeframe=%s",
                        symbol,
                        timeframe,
                    )

            if rates is None:
                MarketDataBroker._raise_if_connection_error(
                    f"historical candle retrieval for {symbol}",
                    last_error,
                )

            # -----------------------------------------------------
            # RAW JUSTMARKETS TIMESTAMP DIAGNOSTIC
            #
            # MT5 returns server-clock timestamp values.
            # Log both their raw representation and normalized UTC.
            # -----------------------------------------------------

            if (
                rates is not None
                and MarketDataBroker._is_justmarkets_server(broker_server)
            ):
                try:
                    raw_times = rates["time"]

                    if len(raw_times):
                        raw_first = int(raw_times[0])
                        raw_last = int(raw_times[-1])

                        raw_first_server_time = datetime.fromtimestamp(
                            raw_first,
                            tz=timezone.utc,
                        ).replace(tzinfo=None)

                        raw_last_server_time = datetime.fromtimestamp(
                            raw_last,
                            tz=timezone.utc,
                        ).replace(tzinfo=None)

                        normalized_first = (
                            MarketDataBroker._normalize_mt5_timestamp(
                                raw_first,
                                broker_server=broker_server,
                            )
                        )

                        normalized_last = (
                            MarketDataBroker._normalize_mt5_timestamp(
                                raw_last,
                                broker_server=broker_server,
                            )
                        )

                        logger.info(
                            "JUSTMARKETS RAW MT5 TIMESTAMP DIAGNOSTIC | "
                            "symbol=%s | server=%s | "
                            "requested_start_utc=%s | requested_end_utc=%s | "
                            "mt5_start=%s | mt5_end=%s | "
                            "raw_first_epoch=%s | raw_first_server_time=%s | "
                            "normalized_first_utc=%s | "
                            "raw_last_epoch=%s | raw_last_server_time=%s | "
                            "normalized_last_utc=%s",
                            symbol,
                            broker_server,
                            requested_start.isoformat(),
                            requested_end.isoformat(),
                            mt5_start.isoformat(),
                            mt5_end.isoformat(),
                            raw_first,
                            raw_first_server_time.isoformat(),
                            datetime.fromtimestamp(
                                normalized_first,
                                tz=timezone.utc,
                            ).isoformat(),
                            raw_last,
                            raw_last_server_time.isoformat(),
                            datetime.fromtimestamp(
                                normalized_last,
                                tz=timezone.utc,
                            ).isoformat(),
                        )

                except Exception:
                    logger.exception(
                        "Unable to capture raw JustMarkets historical timestamps. "
                        "symbol=%s server=%s",
                        symbol,
                        broker_server,
                    )

            # -----------------------------------------------------
            # Normalize historical candles before coverage filtering.
            # -----------------------------------------------------

            if rates is not None:
                rates = MarketDataBroker._normalize_mt5_rates(
                    rates,
                    broker_server=broker_server,
                )

                if rates is None:
                    return None

            # -----------------------------------------------------
            # BTC HISTORICAL DIAGNOSTIC (file-logged)
            #
            # Diagnostic-only. The alternative retrieval is never
            # returned to AQE and never bypasses range validation.
            # -----------------------------------------------------

            if (
                symbol.upper().startswith("BTCUSD")
                and requested_start.date() == datetime(2022, 12, 31).date()
                and timeframe == mt5.TIMEFRAME_M15
            ):
                try:
                    terminal_metadata = mt5.terminal_info()
                    terminal_metadata_error = MarketDataBroker._last_error()

                    terminal_details = (
                        terminal_metadata._asdict()
                        if terminal_metadata is not None
                        else None
                    )

                    _diagnostic_logger.info(
                        "TERMINAL METADATA | details=%s | error=%s",
                        terminal_details,
                        terminal_metadata_error,
                    )

                    symbol_metadata = mt5.symbol_info(symbol)
                    symbol_metadata_error = MarketDataBroker._last_error()

                    symbol_details = (
                        symbol_metadata._asdict()
                        if symbol_metadata is not None
                        else None
                    )

                    _diagnostic_logger.info(
                        "SYMBOL METADATA | symbol=%s | details=%s | error=%s",
                        symbol,
                        symbol_details,
                        symbol_metadata_error,
                    )

                    range_count = len(rates) if rates is not None else None

                    first_range = (
                        MarketDataBroker._describe_candle(rates[0])
                        if range_count
                        else None
                    )

                    last_range = (
                        MarketDataBroker._describe_candle(rates[-1])
                        if range_count
                        else None
                    )

                    _diagnostic_logger.info(
                        "RANGE RESULT | symbol=%s | timeframe=%s | "
                        "start=%s | end=%s | count=%s | "
                        "first=%s | last=%s | error=%s",
                        symbol,
                        timeframe,
                        requested_start.isoformat(),
                        requested_end.isoformat(),
                        range_count,
                        first_range,
                        last_range,
                        last_error,
                    )

                    alternative_rates = mt5.copy_rates_from(
                        symbol,
                        timeframe,
                        mt5_end,
                        5000,
                    )

                    alternative_error = MarketDataBroker._last_error()

                    if alternative_rates is not None:
                        alternative_rates = (
                            MarketDataBroker._normalize_mt5_rates(
                                alternative_rates,
                                broker_server=broker_server,
                            )
                        )

                    alternative_count = (
                        len(alternative_rates)
                        if alternative_rates is not None
                        else None
                    )

                    in_range_count = 0
                    first_alternative = None
                    last_alternative = None

                    if alternative_rates is not None and alternative_count:
                        first_alternative = MarketDataBroker._describe_candle(
                            alternative_rates[0]
                        )

                        last_alternative = MarketDataBroker._describe_candle(
                            alternative_rates[-1]
                        )

                        alternative_dtype_names = getattr(
                            getattr(alternative_rates, "dtype", None),
                            "names",
                            None,
                        )

                        if (
                            alternative_dtype_names
                            and "time" in alternative_dtype_names
                        ):
                            alternative_timestamps = alternative_rates["time"]

                            alternative_mask = (
                                (
                                    alternative_timestamps
                                    >= requested_start.timestamp()
                                )
                                & (
                                    alternative_timestamps
                                    < requested_end.timestamp()
                                )
                                & (alternative_timestamps > 0)
                            )

                            in_range_count = int(alternative_mask.sum())

                    _diagnostic_logger.info(
                        "ALTERNATIVE RESULT | symbol=%s | timeframe=%s | "
                        "requested_start=%s | requested_end=%s | "
                        "requested_count=%s | returned_count=%s | "
                        "in_range_count=%s | first=%s | last=%s | "
                        "error=%s",
                        symbol,
                        timeframe,
                        requested_start.isoformat(),
                        requested_end.isoformat(),
                        5000,
                        alternative_count,
                        in_range_count,
                        first_alternative,
                        last_alternative,
                        alternative_error,
                    )

                except Exception:
                    _diagnostic_logger.exception(
                        "BTC historical diagnostic failed | "
                        "symbol=%s | timeframe=%s | start=%s | end=%s",
                        symbol,
                        timeframe,
                        requested_start.isoformat(),
                        requested_end.isoformat(),
                    )

            # -----------------------------------------------------
            # TEMPORARY DIAGNOSTIC ONLY
            #
            # Compare copy_rates_range() with copy_rates_from() for
            # the known BTCUSD.s March 3, 2023 failure.
            #
            # The alternative result is logged only. It is never
            # returned to AQE and never bypasses range validation.
            # -----------------------------------------------------

            if (
                symbol == "BTCUSD.s"
                and requested_start.date() == datetime(2023, 3, 3).date()
            ):
                diagnostic_count = 500

                try:
                    alternative_rates = mt5.copy_rates_from(
                        symbol,
                        timeframe,
                        mt5_end,
                        diagnostic_count,
                    )

                    alternative_error = MarketDataBroker._last_error()

                    if alternative_rates is None:
                        logger.warning(
                            "MT5 alternative historical diagnostic "
                            "returned None | "
                            "symbol=%s | timeframe=%s | "
                            "requested_start=%s | requested_end=%s | "
                            "requested_count=%s | error=%s",
                            symbol,
                            timeframe,
                            requested_start.isoformat(),
                            requested_end.isoformat(),
                            diagnostic_count,
                            alternative_error,
                        )

                    else:
                        alternative_rates = (
                            MarketDataBroker._normalize_mt5_rates(
                                alternative_rates,
                                broker_server=broker_server,
                            )
                        )

                        if alternative_rates is None:
                            logger.warning(
                                "MT5 alternative historical diagnostic "
                                "normalization failed | symbol=%s",
                                symbol,
                            )
                        else:
                            alternative_count = len(alternative_rates)

                            first_alternative = None
                            last_alternative = None
                            in_range_count = 0

                            if alternative_count:
                                first_alternative = (
                                    MarketDataBroker._describe_candle(
                                        alternative_rates[0]
                                    )
                                )

                                last_alternative = (
                                    MarketDataBroker._describe_candle(
                                        alternative_rates[-1]
                                    )
                                )

                                dtype_names = getattr(
                                    getattr(alternative_rates, "dtype", None),
                                    "names",
                                    None,
                                )

                                if dtype_names and "time" in dtype_names:
                                    alternative_timestamps = (
                                        alternative_rates["time"]
                                    )

                                    start_epoch = requested_start.timestamp()
                                    end_epoch = requested_end.timestamp()

                                    alternative_mask = (
                                        (alternative_timestamps >= start_epoch)
                                        & (alternative_timestamps < end_epoch)
                                        & (alternative_timestamps > 0)
                                    )

                                    in_range_count = int(
                                        alternative_mask.sum()
                                    )

                            logger.warning(
                                "MT5 alternative historical diagnostic | "
                                "symbol=%s | timeframe=%s | "
                                "requested_start=%s | requested_end=%s | "
                                "requested_count=%s | returned_count=%s | "
                                "in_range_count=%s | first=%s | last=%s | "
                                "error=%s",
                                symbol,
                                timeframe,
                                requested_start.isoformat(),
                                requested_end.isoformat(),
                                diagnostic_count,
                                alternative_count,
                                in_range_count,
                                first_alternative,
                                last_alternative,
                                alternative_error,
                            )

                except Exception:
                    logger.exception(
                        "MT5 alternative historical diagnostic failed | "
                        "symbol=%s | timeframe=%s | "
                        "requested_start=%s | requested_end=%s",
                        symbol,
                        timeframe,
                        requested_start.isoformat(),
                        requested_end.isoformat(),
                    )

            # -----------------------------------------------------
            # Continue with the original range-retrieval behavior.
            # All JustMarkets rates are now normalized to UTC.
            # -----------------------------------------------------

            if rates is None:
                if MarketDataBroker._is_connection_error(last_error):
                    logger.error(
                        "Historical retrieval failed because of an "
                        "MT5 IPC/connection error | "
                        "symbol=%s | timeframe=%s | "
                        "start=%s | end=%s | last_error=%s",
                        symbol,
                        timeframe,
                        requested_start.isoformat(),
                        requested_end.isoformat(),
                        last_error,
                    )
                else:
                    logger.error(
                        "MT5 copy_rates_range returned None | "
                        "symbol=%s | timeframe=%s | "
                        "start=%s | end=%s | last_error=%s",
                        symbol,
                        timeframe,
                        requested_start.isoformat(),
                        requested_end.isoformat(),
                        last_error,
                    )

                return None

            try:
                original_count = len(rates)

            except (TypeError, ValueError):
                logger.error(
                    "Unexpected MT5 candle result | "
                    "symbol=%s | timeframe=%s | result=%r | "
                    "last_error=%s",
                    symbol,
                    timeframe,
                    rates,
                    last_error,
                )
                return None

            if original_count == 0:
                MarketDataBroker._log_range_result(
                    symbol=symbol,
                    timeframe=timeframe,
                    requested_start=requested_start,
                    requested_end=requested_end,
                    rates=rates,
                    last_error=last_error,
                )
                return rates

            # -----------------------------------------------------
            # Validate actual UTC timestamps before returning data
            # or applying the optional count limit.
            # -----------------------------------------------------

            rates = MarketDataBroker._filter_rates_to_requested_range(
                symbol=symbol,
                timeframe=timeframe,
                requested_start=requested_start,
                requested_end=requested_end,
                rates=rates,
                last_error=last_error,
            )

            if rates is None:
                return None

            rate_count = len(rates)

            if rate_count == 0:
                logger.warning(
                    "MT5 historical response contained no valid "
                    "candles for the requested range | "
                    "symbol=%s | timeframe=%s | "
                    "start=%s | end=%s | "
                    "original_count=%s | last_error=%s",
                    symbol,
                    timeframe,
                    requested_start.isoformat(),
                    requested_end.isoformat(),
                    original_count,
                    last_error,
                )

                MarketDataBroker._log_range_result(
                    symbol=symbol,
                    timeframe=timeframe,
                    requested_start=requested_start,
                    requested_end=requested_end,
                    rates=rates,
                    last_error=last_error,
                )

                return rates

            MarketDataBroker._log_range_result(
                symbol=symbol,
                timeframe=timeframe,
                requested_start=requested_start,
                requested_end=requested_end,
                rates=rates,
                last_error=last_error,
            )

            # -----------------------------------------------------
            # Optional range-result limit.
            # -----------------------------------------------------

            if count is not None and rate_count > count:
                logger.debug(
                    "Limiting validated MT5 historical result | "
                    "symbol=%s | timeframe=%s | "
                    "original_count=%s | requested_count=%s",
                    symbol,
                    timeframe,
                    rate_count,
                    count,
                )

                rates = rates[-count:]

            logger.info(
                "MT5 historical candles retrieved and validated | "
                "symbol=%s | timeframe=%s | count=%s | "
                "start=%s | end=%s | last_error=%s",
                symbol,
                timeframe,
                len(rates),
                requested_start.isoformat(),
                requested_end.isoformat(),
                last_error,
            )

            return rates

        # =========================================================
        # LATEST-N RETRIEVAL
        # =========================================================

        if count is None:
            count = 100

        if (
            not isinstance(count, int)
            or isinstance(count, bool)
            or count < 1
        ):
            logger.warning(
                "Invalid candle count | symbol=%s | count=%r",
                symbol,
                count,
            )
            return None

        logger.info(
            "Requesting latest MT5 candles | "
            "symbol=%s | timeframe=%s | count=%s",
            symbol,
            timeframe,
            count,
        )

        try:
            rates = mt5.copy_rates_from_pos(
                symbol,
                timeframe,
                0,
                count,
            )

        except Exception:
            MarketDataBroker._raise_if_connection_error(
                f"latest candle retrieval for {symbol}"
            )

            logger.exception(
                "MT5 copy_rates_from_pos raised an exception | "
                "symbol=%s | timeframe=%s | count=%s | "
                "last_error=%s",
                symbol,
                timeframe,
                count,
                MarketDataBroker._last_error(),
            )
            return None

        last_error = MarketDataBroker._last_error()

        if rates is None:
            MarketDataBroker._raise_if_connection_error(
                f"latest candle retrieval for {symbol}",
                last_error,
            )

            if MarketDataBroker._is_connection_error(last_error):
                logger.error(
                    "Latest candle retrieval failed due to an MT5 "
                    "IPC/connection error | "
                    "symbol=%s | timeframe=%s | count=%s | "
                    "last_error=%s",
                    symbol,
                    timeframe,
                    count,
                    last_error,
                )
            else:
                logger.error(
                    "MT5 copy_rates_from_pos returned None | "
                    "symbol=%s | timeframe=%s | count=%s | "
                    "last_error=%s",
                    symbol,
                    timeframe,
                    count,
                    last_error,
                )

            return None

        try:
            rate_count = len(rates)

        except (TypeError, ValueError):
            logger.error(
                "Unexpected MT5 candle result | "
                "symbol=%s | timeframe=%s | result=%r | "
                "last_error=%s",
                symbol,
                timeframe,
                rates,
                last_error,
            )
            return None

        if rate_count == 0:
            logger.info(
                "MT5 returned zero latest candles for valid request | "
                "symbol=%s | timeframe=%s | count=%s | "
                "last_error=%s",
                symbol,
                timeframe,
                count,
                last_error,
            )
            return rates

        # Latest-N retrieval also returns broker-server timestamps.
        # Normalize them before exposing candles to AQE.
        rates = MarketDataBroker._normalize_mt5_rates(
            rates,
            broker_server=broker_server,
        )

        if rates is None:
            return None

        first_candle = MarketDataBroker._describe_candle(rates[0])
        last_candle = MarketDataBroker._describe_candle(rates[-1])

        logger.info(
            "Latest MT5 candles retrieved and normalized | "
            "symbol=%s | timeframe=%s | count=%s | "
            "first=%s | last=%s | last_error=%s",
            symbol,
            timeframe,
            rate_count,
            first_candle.get("timestamp_utc"),
            last_candle.get("timestamp_utc"),
            last_error,
        )

        return rates