from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models.account_symbol import AccountSymbol
from app.database.models.historical_candle import HistoricalCandle
from app.database.models.symbol import Symbol
from app.database.models.trading_account import TradingAccount
from app.repositories.historical_candle_repository import (
    HistoricalCandleRepository,
)
from app.services.mt5_bridge_service import MT5BridgeService
from app.market_data.session_calendar import (
    is_us_stocks_asset_class,
    us_equity_session_overlaps,
)

logger = logging.getLogger(__name__)


def _get_bridge_unavailable_reason(exc: BaseException) -> str | None:
    """Identify expected MT5 bridge connectivity failures."""

    messages = []
    exception_types = set()
    current = exc
    visited = set()

    while current is not None and id(current) not in visited:
        visited.add(id(current))

        exception_types.add(type(current).__name__.lower())
        messages.append(str(current).lower())

        current = current.__cause__ or current.__context__

    message = " ".join(messages)

    if (
        "no ipc connection" in message
        or "ipc connection unavailable" in message
        or "mt5 connection unavailable" in message
    ):
        return "MT5 terminal disconnected or IPC connection unavailable."

    if (
        "readtimeout" in exception_types
        or "connecttimeout" in exception_types
        or "timed out" in message
    ):
        return "MT5 bridge request timed out. Check bridge and terminal connectivity."

    if (
        "connecterror" in exception_types
        or "connection refused" in message
        or "failed to establish a connection" in message
    ):
        return "MT5 bridge unreachable. Check whether the bridge service is running."

    return None


class HistoricalDataService:
    """
    Service responsible for synchronizing and retrieving historical
    market data for an account's selected trading universe.

    AccountSymbol.enabled is the source of truth for which symbols
    should receive historical data.

    Historical candles retain their canonical Symbol identity and
    also store the AccountSymbol source used to acquire them.

    There are two distinct synchronization modes:

    1. Incremental synchronization
       --------------------------
       Used by the normal background historical synchronizer.

    2. Historical backfill
       --------------------
       Used when a consumer such as the backtesting engine requires
       a specific historical range.

    Historical backfill remains strict:

        - successful candle responses are persisted;
        - malformed candle data is treated as a failure;
        - empty responses are tolerated only when the requested chunk
          contains no normal weekday trading period;
        - an empty response for a chunk that contains a weekday is
          treated as a failure;
        - failures are surfaced to the caller;
        - successful symbols are committed independently.

    This distinction is important because MT5 legitimately returns
    zero candles for markets that are closed during a requested
    weekend-only interval.

    The backfill implementation uses an independent database session
    for each AccountSymbol. This is deliberate:

        - a failed symbol can safely rollback without expiring ORM
          objects needed by subsequent symbols;
        - AccountSymbol.symbol is never implicitly lazy-loaded;
        - the canonical Symbol is explicitly loaded with await;
        - each successful symbol gets its own transaction.

    Each persisted candle is associated with the exact AccountSymbol
    used for the broker request. This prevents data from different
    broker accounts from being mixed.

    Every historical candle request also carries the expected MT5
    login and server. The bridge verifies that identity under its
    shared MT5 API lock immediately before retrieving the candles.
    """

    # ==================================================================
    # TIMEFRAME DEFINITIONS
    # ==================================================================

    TIMEFRAME_DELTAS: dict[str, timedelta] = {
        "M1": timedelta(minutes=1),
        "M5": timedelta(minutes=5),
        "M15": timedelta(minutes=15),
        "M30": timedelta(minutes=30),
        "H1": timedelta(hours=1),
        "H4": timedelta(hours=4),
        "D1": timedelta(days=1),
    }

    DEFAULT_BACKFILL_CHUNK_DAYS = 7

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        bridge_service: MT5BridgeService,
    ):
        self.session_factory = session_factory
        self.bridge_service = bridge_service

    # ==================================================================
    # MT5 ACCOUNT IDENTITY
    # ==================================================================

    async def _assert_bridge_account_matches(
        self,
        session: AsyncSession,
        account_id: UUID,
    ) -> tuple[int, str]:
        """
        Ensure the active MT5 bridge belongs to the requested account.

        Return the expected login and server from the TradingAccount.
        These values are passed with every historical candle request
        so the bridge can independently verify the active terminal.
        """

        account = await session.get(
            TradingAccount,
            account_id,
        )

        if account is None:
            raise ValueError(
                f"Trading account not found: {account_id}",
            )

        try:
            bridge_status = await self.bridge_service.status()

        except Exception as exc:
            reason = _get_bridge_unavailable_reason(exc)

            raise RuntimeError(
                "Historical data acquisition blocked because "
                "the MT5 bridge account identity could not be verified. "
                f"{reason or 'Bridge status unavailable.'}"
            ) from exc

        if not isinstance(bridge_status, dict):
            raise RuntimeError(
                "Historical data acquisition blocked: "
                "invalid MT5 bridge status response.",
            )

        if (
            bridge_status.get("connected") is not True
            or bridge_status.get("terminal_connected") is not True
        ):
            raise RuntimeError(
                "Historical data acquisition blocked: "
                "MT5 bridge is not connected to a verified terminal.",
            )

        actual_login = bridge_status.get("login")
        actual_server = bridge_status.get("server")

        if actual_login is None or not actual_server:
            raise RuntimeError(
                "Historical data acquisition blocked: "
                "MT5 bridge account identity is incomplete.",
            )

        login_matches = str(actual_login).strip() == str(account.login).strip()

        server_matches = (
            str(actual_server).strip().casefold()
            == str(account.server).strip().casefold()
        )

        if not login_matches or not server_matches:
            logger.error(
                "Historical data acquisition blocked because the "
                "active MT5 account does not match the requested "
                "trading account. account_id=%s",
                account_id,
            )

            raise RuntimeError(
                "Historical data acquisition blocked: "
                "MT5 bridge account does not match the requested "
                "TradingAccount. Verify the active account and server "
                "before retrying.",
            )

        return int(account.login), str(account.server).strip()

    # ==================================================================
    # PUBLIC SYNCHRONIZATION API
    # ==================================================================

    async def sync_selected_symbols(
        self,
        account_id: UUID,
        timeframe: str = "M15",
        count: int = 200,
    ) -> dict:
        """
        Synchronize historical candles for every enabled symbol.

        Initial synchronization retrieves the latest `count` candles.

        Incremental synchronization starts immediately after the latest
        persisted candle for the same AccountSymbol and continues
        through the current UTC time.
        """

        timeframe = self._normalize_timeframe(timeframe)

        if count <= 0:
            raise ValueError("count must be greater than zero.")

        async with self.session_factory() as session:
            expected_login, expected_server = await self._assert_bridge_account_matches(
                session=session,
                account_id=account_id,
            )

            account_symbols = await self._get_selected_symbols(
                session=session,
                account_id=account_id,
            )

            results: list[dict] = []

            for account_symbol in account_symbols:
                result = await self._sync_account_symbol(
                    session=session,
                    account_symbol=account_symbol,
                    timeframe=timeframe,
                    count=count,
                    expected_login=expected_login,
                    expected_server=expected_server,
                )

                results.append(result)

            await session.commit()

            successful = [result for result in results if result["status"] == "success"]

            failed = [result for result in results if result["status"] == "failed"]

            return {
                "account_id": account_id,
                "timeframe": timeframe,
                "requested_count": count,
                "symbols_selected": len(account_symbols),
                "symbols_synchronized": len(successful),
                "symbols_failed": len(failed),
                "results": results,
            }

    # ==================================================================
    # PUBLIC HISTORICAL BACKFILL API
    # ==================================================================

    async def backfill_selected_symbols(
        self,
        account_id: UUID,
        start: datetime,
        end: datetime,
        timeframe: str = "M15",
        chunk_days: int = DEFAULT_BACKFILL_CHUNK_DAYS,
    ) -> dict:
        """
        Backfill historical candles for every enabled account symbol.

        A selected symbol is successful when it either:

            1. returns usable historical candles, or
            2. has no market data anywhere in the requested range and
               every empty chunk is a known closure-only interval.

        Empty responses for chunks containing a normal weekday period
        remain failures because they may indicate missing historical
        data, an MT5 history problem, or an acquisition failure.

        Each AccountSymbol is processed using an independent database
        session and transaction.
        """

        timeframe = self._normalize_timeframe(timeframe)

        start = self._normalize_datetime(
            start,
            field_name="start",
        )

        end = self._normalize_datetime(
            end,
            field_name="end",
        )

        if start is None or end is None:
            raise ValueError(
                "Backfill start and end are required.",
            )

        if start >= end:
            raise ValueError(
                "Backfill start must be earlier than end.",
            )

        if chunk_days <= 0:
            raise ValueError(
                "chunk_days must be greater than zero.",
            )

        chunk_delta = timedelta(days=chunk_days)

        # --------------------------------------------------------------
        # First session is used ONLY to discover the selected universe.
        #
        # We immediately convert the ORM result into immutable scalar
        # identifiers before processing any symbols. The ORM objects are
        # never carried across transaction boundaries.
        # --------------------------------------------------------------

        async with self.session_factory() as session:
            expected_login, expected_server = await self._assert_bridge_account_matches(
                session=session,
                account_id=account_id,
            )

            account_symbols = await self._get_selected_symbols(
                session=session,
                account_id=account_id,
            )

            if not account_symbols:
                raise ValueError(
                    f"No enabled trading symbols are configured for "
                    f"account '{account_id}'.",
                )

            selected_symbol_ids = [
                account_symbol.id for account_symbol in account_symbols
            ]

        results: list[dict] = []

        # --------------------------------------------------------------
        # Every symbol gets its own AsyncSession.
        # --------------------------------------------------------------

        for account_symbol_id in selected_symbol_ids:
            async with self.session_factory() as session:
                try:
                    account_symbol = await self._get_selected_symbol_by_id(
                        session=session,
                        account_symbol_id=account_symbol_id,
                        account_id=account_id,
                    )

                    result = await self._backfill_account_symbol(
                        session=session,
                        account_symbol=account_symbol,
                        timeframe=timeframe,
                        start=start,
                        end=end,
                        chunk_delta=chunk_delta,
                        expected_login=expected_login,
                        expected_server=expected_server,
                    )

                    results.append(result)

                    if self._is_non_fatal_backfill_status(
                        result["status"],
                    ):
                        await session.commit()
                    else:
                        await session.rollback()

                except Exception as exc:
                    await session.rollback()

                    logger.exception(
                        "Unexpected historical backfill failure | "
                        "account_id=%s | account_symbol_id=%s",
                        account_id,
                        account_symbol_id,
                    )

                    results.append(
                        {
                            "status": "failed",
                            "account_symbol_id": account_symbol_id,
                            "symbol_id": None,
                            "symbol": None,
                            "broker_symbol": None,
                            "timeframe": timeframe,
                            "mode": "backfill",
                            "start": start,
                            "end": end,
                            "chunks_requested": 0,
                            "chunks_with_data": 0,
                            "chunks_without_data": 0,
                            "received": 0,
                            "new_candidates": 0,
                            "inserted": 0,
                            "earliest_timestamp": None,
                            "latest_timestamp": None,
                            "error": str(exc),
                        }
                    )

        successful = [
            result
            for result in results
            if self._is_non_fatal_backfill_status(
                result["status"],
            )
        ]

        failed = [result for result in results if result["status"] == "failed"]

        summary = {
            "account_id": account_id,
            "timeframe": timeframe,
            "start": start,
            "end": end,
            "chunk_days": chunk_days,
            "symbols_selected": len(selected_symbol_ids),
            "symbols_synchronized": len(successful),
            "symbols_failed": len(failed),
            "results": results,
        }

        logger.info(
            "Historical backfill completed | "
            "account_id=%s | timeframe=%s | "
            "selected=%s | successful=%s | failed=%s",
            account_id,
            timeframe,
            len(selected_symbol_ids),
            len(successful),
            len(failed),
        )

        if failed:
            failed_symbols = ", ".join(
                f"{result.get('broker_symbol') or result.get('symbol_id')}/"
                f"{result['timeframe']}"
                for result in failed
            )

            raise HistoricalBackfillError(
                "Historical backfill failed for "
                f"{len(failed)} symbol(s): {failed_symbols}. "
                f"account_id={account_id}.",
                results=results,
            )

        return summary

    async def backfill_symbol(
        self,
        account_id: UUID,
        symbol_id: UUID,
        start: datetime,
        end: datetime,
        timeframe: str = "M15",
        chunk_days: int = DEFAULT_BACKFILL_CHUNK_DAYS,
    ) -> dict:
        """
        Backfill one selected AccountSymbol over an explicit range.
        """

        timeframe = self._normalize_timeframe(timeframe)

        start = self._normalize_datetime(
            start,
            field_name="start",
        )

        end = self._normalize_datetime(
            end,
            field_name="end",
        )

        if start is None or end is None:
            raise ValueError(
                "Backfill start and end are required.",
            )

        if start >= end:
            raise ValueError(
                "Backfill start must be earlier than end.",
            )

        if chunk_days <= 0:
            raise ValueError(
                "chunk_days must be greater than zero.",
            )

        async with self.session_factory() as session:
            expected_login, expected_server = await self._assert_bridge_account_matches(
                session=session,
                account_id=account_id,
            )

            account_symbol = await self._get_selected_symbol_from_session(
                session=session,
                account_id=account_id,
                symbol_id=symbol_id,
            )

            result = await self._backfill_account_symbol(
                session=session,
                account_symbol=account_symbol,
                timeframe=timeframe,
                start=start,
                end=end,
                chunk_delta=timedelta(days=chunk_days),
                expected_login=expected_login,
                expected_server=expected_server,
            )

            if self._is_non_fatal_backfill_status(
                result["status"],
            ):
                await session.commit()
            else:
                await session.rollback()

            return result

    # ==================================================================
    # RANGE BACKFILL IMPLEMENTATION
    # ==================================================================

    async def _backfill_account_symbol(
        self,
        session: AsyncSession,
        account_symbol: AccountSymbol,
        timeframe: str,
        start: datetime,
        end: datetime,
        chunk_delta: timedelta,
        expected_login: int,
        expected_server: str,
    ) -> dict:
        """
        Backfill one enabled AccountSymbol.

        The canonical Symbol is explicitly loaded using an awaited
        database operation.

        Backfill ranges are half-open:

            [start, end)

        Empty bridge responses are tolerated only when the entire
        chunk contains no normal weekday trading period. This covers
        normal weekend-only intervals such as Saturday -> Sunday or
        Sunday -> Monday.

        Empty responses for chunks containing weekdays remain fatal.
        """

        symbol = await session.get(
            Symbol,
            account_symbol.symbol_id,
        )

        if symbol is None:
            raise HistoricalBackfillError(
                "Canonical symbol not found for AccountSymbol: "
                f"account_symbol_id={account_symbol.id}, "
                f"symbol_id={account_symbol.symbol_id}, "
                f"broker_symbol={account_symbol.broker_symbol}.",
            )

        repository = HistoricalCandleRepository(session)

        current_start = start

        total_received = 0
        total_candidates = 0
        total_inserted = 0
        chunks_requested = 0
        chunks_with_data = 0
        chunks_without_data = 0
        chunks_closed_market = 0

        earliest_timestamp: datetime | None = None
        latest_timestamp: datetime | None = None

        broker_symbol = (
            account_symbol.broker_symbol.strip() if account_symbol.broker_symbol else ""
        )

        try:
            if not broker_symbol:
                raise ValueError(
                    f"AccountSymbol '{account_symbol.id}' has no broker symbol.",
                )

            logger.info(
                "Starting historical backfill | "
                "symbol=%s | broker_symbol=%s | timeframe=%s | "
                "start=%s | end=%s",
                symbol.name,
                broker_symbol,
                timeframe,
                start.isoformat(),
                end.isoformat(),
            )

            while current_start < end:
                chunk_end = min(
                    current_start + chunk_delta,
                    end,
                )

                chunks_requested += 1

                logger.debug(
                    "Requesting historical candles | "
                    "symbol=%s | timeframe=%s | start=%s | end=%s",
                    broker_symbol,
                    timeframe,
                    current_start.isoformat(),
                    chunk_end.isoformat(),
                )

                candles = await self.bridge_service.get_candles(
                    symbol=broker_symbol,
                    timeframe=timeframe,
                    start=current_start,
                    end=chunk_end,
                    expected_login=expected_login,
                    expected_server=expected_server,
                )

                received = len(candles)

                total_received += received

                logger.info(
                    "Historical bridge response | "
                    "symbol=%s | timeframe=%s | "
                    "start=%s | end=%s | candles=%s",
                    broker_symbol,
                    timeframe,
                    current_start.isoformat(),
                    chunk_end.isoformat(),
                    received,
                )

                # ------------------------------------------------------
                # EMPTY RESPONSE
                # ------------------------------------------------------

                if not candles:
                    chunks_without_data += 1

                    if self._is_closure_only_window(
                        current_start,
                        chunk_end,
                        asset_class=symbol.asset_class,
                    ):
                        chunks_closed_market += 1

                        logger.info(
                            "Historical chunk returned no candles because "
                            "the requested interval contains no normal "
                            "weekday trading period | "
                            "symbol=%s | timeframe=%s | "
                            "start=%s | end=%s",
                            broker_symbol,
                            timeframe,
                            current_start.isoformat(),
                            chunk_end.isoformat(),
                        )
                    else:
                        raise HistoricalBackfillError(
                            "MT5 returned no historical candles for "
                            f"symbol={broker_symbol}, "
                            f"timeframe={timeframe}, "
                            f"range={current_start.isoformat()}.."
                            f"{chunk_end.isoformat()}. "
                            "The requested chunk contains a weekday "
                            "period, so the empty response is treated "
                            "as missing historical data.",
                        )

                else:
                    chunks_with_data += 1

                    normalized = self._normalize_candles(
                        candles=candles,
                        symbol_id=symbol.id,
                        account_symbol_id=account_symbol.id,
                        timeframe=timeframe,
                    )

                    chunk_candidates = [
                        candle
                        for candle in normalized
                        if (
                            candle["timestamp"] >= current_start
                            and candle["timestamp"] < chunk_end
                        )
                    ]

                    chunk_candidates.sort(
                        key=lambda candle: candle["timestamp"],
                    )

                    if not chunk_candidates:
                        raise HistoricalBackfillError(
                            "MT5 returned candles for "
                            f"{broker_symbol}, but none were usable "
                            "inside requested range "
                            f"[{current_start.isoformat()}, "
                            f"{chunk_end.isoformat()}).",
                        )

                    total_candidates += len(chunk_candidates)

                    inserted = await repository.upsert_many(
                        chunk_candidates,
                    )

                    total_inserted += inserted

                    first_timestamp = chunk_candidates[0]["timestamp"]
                    last_timestamp = chunk_candidates[-1]["timestamp"]

                    if (
                        earliest_timestamp is None
                        or first_timestamp < earliest_timestamp
                    ):
                        earliest_timestamp = first_timestamp

                    if latest_timestamp is None or last_timestamp > latest_timestamp:
                        latest_timestamp = last_timestamp

                    logger.info(
                        "Historical chunk persisted | "
                        "symbol=%s | timeframe=%s | "
                        "candidates=%s | inserted=%s | "
                        "first=%s | last=%s",
                        broker_symbol,
                        timeframe,
                        len(chunk_candidates),
                        inserted,
                        first_timestamp.isoformat(),
                        last_timestamp.isoformat(),
                    )

                if chunk_end >= end:
                    break

                next_start = chunk_end

                if next_start <= current_start:
                    raise RuntimeError(
                        "Historical backfill failed to advance its "
                        f"range cursor for {broker_symbol}.",
                    )

                current_start = next_start

            # ----------------------------------------------------------
            # FINAL RESULT
            # ----------------------------------------------------------

            if total_candidates == 0:
                if chunks_requested > 0 and chunks_closed_market == chunks_without_data:
                    logger.info(
                        "Historical backfill completed with no market "
                        "activity in requested range | "
                        "symbol=%s | timeframe=%s | "
                        "chunks=%s | empty_chunks=%s",
                        broker_symbol,
                        timeframe,
                        chunks_requested,
                        chunks_without_data,
                    )

                    return {
                        "status": "no_market_data",
                        "account_symbol_id": account_symbol.id,
                        "symbol_id": symbol.id,
                        "symbol": symbol.name,
                        "broker_symbol": broker_symbol,
                        "timeframe": timeframe,
                        "mode": "backfill",
                        "start": start,
                        "end": end,
                        "chunks_requested": chunks_requested,
                        "chunks_with_data": chunks_with_data,
                        "chunks_without_data": chunks_without_data,
                        "chunks_closed_market": chunks_closed_market,
                        "received": total_received,
                        "new_candidates": 0,
                        "inserted": total_inserted,
                        "earliest_timestamp": None,
                        "latest_timestamp": None,
                        "message": (
                            "No historical candles exist in the "
                            "requested range because the entire "
                            "range contained no normal weekday "
                            "trading period."
                        ),
                    }

                raise HistoricalBackfillError(
                    "Historical backfill produced zero usable candles "
                    f"for {broker_symbol}/{timeframe}.",
                )

            logger.info(
                "Historical backfill succeeded | "
                "symbol=%s | timeframe=%s | "
                "chunks=%s | data_chunks=%s | "
                "empty_chunks=%s | closed_chunks=%s | "
                "received=%s | candidates=%s | inserted=%s | "
                "first=%s | last=%s",
                broker_symbol,
                timeframe,
                chunks_requested,
                chunks_with_data,
                chunks_without_data,
                chunks_closed_market,
                total_received,
                total_candidates,
                total_inserted,
                (earliest_timestamp.isoformat() if earliest_timestamp else None),
                (latest_timestamp.isoformat() if latest_timestamp else None),
            )

            return {
                "status": "success",
                "account_symbol_id": account_symbol.id,
                "symbol_id": symbol.id,
                "symbol": symbol.name,
                "broker_symbol": broker_symbol,
                "timeframe": timeframe,
                "mode": "backfill",
                "start": start,
                "end": end,
                "chunks_requested": chunks_requested,
                "chunks_with_data": chunks_with_data,
                "chunks_without_data": chunks_without_data,
                "chunks_closed_market": chunks_closed_market,
                "received": total_received,
                "new_candidates": total_candidates,
                "inserted": total_inserted,
                "earliest_timestamp": earliest_timestamp,
                "latest_timestamp": latest_timestamp,
                "message": "Historical data backfill completed.",
            }

        except Exception as exc:
            logger.exception(
                "Historical backfill failed | "
                "symbol=%s | broker_symbol=%s | timeframe=%s | "
                "start=%s | end=%s",
                symbol.name,
                broker_symbol,
                timeframe,
                start.isoformat(),
                end.isoformat(),
            )

            return {
                "status": "failed",
                "account_symbol_id": account_symbol.id,
                "symbol_id": symbol.id,
                "symbol": symbol.name,
                "broker_symbol": broker_symbol,
                "timeframe": timeframe,
                "mode": "backfill",
                "start": start,
                "end": end,
                "chunks_requested": chunks_requested,
                "chunks_with_data": chunks_with_data,
                "chunks_without_data": chunks_without_data,
                "chunks_closed_market": chunks_closed_market,
                "received": total_received,
                "new_candidates": total_candidates,
                "inserted": total_inserted,
                "earliest_timestamp": earliest_timestamp,
                "latest_timestamp": latest_timestamp,
                "error": str(exc),
            }

    # ==================================================================
    # BACKFILL STATUS HELPERS
    # ==================================================================

    @staticmethod
    def _is_non_fatal_backfill_status(
        status: str,
    ) -> bool:
        """
        Return True when a backfill result is allowed to commit and
        does not cause the aggregate backfill to fail.
        """

        return status in {
            "success",
            "no_market_data",
        }

    @staticmethod
    def _is_closure_only_window(
        start: datetime,
        end: datetime,
        asset_class=None,
    ) -> bool:
        """
        Determine whether a requested interval contains no expected
        trading session for the supported calendar.

        US stocks use the US-equity exchange calendar so that exchange
        holidays and pre-market intervals are not mistaken for missing
        historical data.

        Other asset classes retain the existing conservative
        weekend-only rule.

        This helper is called only after a successful bridge request
        returned an empty candle list. Bridge and terminal errors must
        continue to propagate as failures.
        """

        start = HistoricalDataService._normalize_datetime(
            start,
            field_name="start",
        )

        end = HistoricalDataService._normalize_datetime(
            end,
            field_name="end",
        )

        if start is None or end is None or start >= end:
            return False

        if is_us_stocks_asset_class(asset_class):
            return not us_equity_session_overlaps(start, end)

        current_day = start.date()
        final_day = (end - timedelta(microseconds=1)).date()

        while current_day <= final_day:
            if current_day.weekday() < 5:
                return False

            current_day += timedelta(days=1)

        return True

    # ==================================================================
    # SYMBOL SYNCHRONIZATION
    # ==================================================================

    async def _sync_account_symbol(
        self,
        session: AsyncSession,
        account_symbol: AccountSymbol,
        timeframe: str,
        count: int,
        expected_login: int,
        expected_server: str,
    ) -> dict:
        """
        Synchronize historical data for one enabled AccountSymbol.

        The canonical Symbol is explicitly loaded rather than accessed
        through a lazy relationship.
        """

        symbol = await session.get(
            Symbol,
            account_symbol.symbol_id,
        )

        if symbol is None:
            raise ValueError(
                "Canonical symbol not found for AccountSymbol: "
                f"account_symbol_id={account_symbol.id}, "
                f"symbol_id={account_symbol.symbol_id}.",
            )

        repository = HistoricalCandleRepository(session)

        latest_candle: HistoricalCandle | None = None

        try:
            latest_candle = await self._get_latest_persisted_candle(
                repository=repository,
                symbol_id=symbol.id,
                timeframe=timeframe,
                account_symbol_id=account_symbol.id,
            )

            # ----------------------------------------------------------
            # INITIAL
            # ----------------------------------------------------------

            if latest_candle is None:
                candles = await self.bridge_service.get_candles(
                    symbol=account_symbol.broker_symbol,
                    timeframe=timeframe,
                    count=count,
                    expected_login=expected_login,
                    expected_server=expected_server,
                )

                if not candles:
                    raise ValueError(
                        "MT5 returned no historical candles for "
                        f"{account_symbol.broker_symbol}/{timeframe}.",
                    )

                normalized = self._normalize_candles(
                    candles=candles,
                    symbol_id=symbol.id,
                    account_symbol_id=account_symbol.id,
                    timeframe=timeframe,
                )

                normalized.sort(
                    key=lambda candle: candle["timestamp"],
                )

                inserted = await repository.upsert_many(
                    normalized,
                )

                latest_timestamp = normalized[-1]["timestamp"] if normalized else None

                return {
                    "status": "success",
                    "account_symbol_id": account_symbol.id,
                    "symbol_id": symbol.id,
                    "symbol": symbol.name,
                    "broker_symbol": account_symbol.broker_symbol,
                    "timeframe": timeframe,
                    "mode": "initial",
                    "requested": count,
                    "received": len(candles),
                    "new_candidates": len(normalized),
                    "inserted": inserted,
                    "existing_latest": None,
                    "latest_timestamp": latest_timestamp,
                    "start": None,
                    "end": None,
                    "message": "Historical data initialized.",
                }

            # ----------------------------------------------------------
            # INCREMENTAL
            # ----------------------------------------------------------

            next_timestamp = self._next_candle_timestamp(
                latest_timestamp=latest_candle.timestamp,
                timeframe=timeframe,
            )

            now = datetime.now(timezone.utc)

            if next_timestamp > now:
                return {
                    "status": "success",
                    "account_symbol_id": account_symbol.id,
                    "symbol_id": symbol.id,
                    "symbol": symbol.name,
                    "broker_symbol": account_symbol.broker_symbol,
                    "timeframe": timeframe,
                    "mode": "incremental",
                    "requested": 0,
                    "received": 0,
                    "new_candidates": 0,
                    "inserted": 0,
                    "existing_latest": latest_candle.timestamp,
                    "latest_timestamp": latest_candle.timestamp,
                    "start": next_timestamp,
                    "end": now,
                    "message": "Historical data is already up to date.",
                }

            candles = await self.bridge_service.get_candles(
                symbol=account_symbol.broker_symbol,
                timeframe=timeframe,
                start=next_timestamp,
                end=now,
                expected_login=expected_login,
                expected_server=expected_server,
            )

            if not candles:
                return {
                    "status": "success",
                    "account_symbol_id": account_symbol.id,
                    "symbol_id": symbol.id,
                    "symbol": symbol.name,
                    "broker_symbol": account_symbol.broker_symbol,
                    "timeframe": timeframe,
                    "mode": "incremental",
                    "requested": 0,
                    "received": 0,
                    "new_candidates": 0,
                    "inserted": 0,
                    "existing_latest": latest_candle.timestamp,
                    "latest_timestamp": latest_candle.timestamp,
                    "start": next_timestamp,
                    "end": now,
                    "message": "No new historical candles returned.",
                }

            normalized = self._normalize_candles(
                candles=candles,
                symbol_id=symbol.id,
                account_symbol_id=account_symbol.id,
                timeframe=timeframe,
            )

            normalized.sort(
                key=lambda candle: candle["timestamp"],
            )

            new_candidates = [
                candle
                for candle in normalized
                if (candle["timestamp"] >= next_timestamp and candle["timestamp"] < now)
            ]

            inserted = await repository.upsert_many(
                new_candidates,
            )

            latest_timestamp = (
                new_candidates[-1]["timestamp"]
                if new_candidates
                else latest_candle.timestamp
            )

            return {
                "status": "success",
                "account_symbol_id": account_symbol.id,
                "symbol_id": symbol.id,
                "symbol": symbol.name,
                "broker_symbol": account_symbol.broker_symbol,
                "timeframe": timeframe,
                "mode": "incremental",
                "requested": len(new_candidates),
                "received": len(candles),
                "new_candidates": len(new_candidates),
                "inserted": inserted,
                "existing_latest": latest_candle.timestamp,
                "latest_timestamp": latest_timestamp,
                "start": next_timestamp,
                "end": now,
                "message": "Historical data synchronized incrementally.",
            }

        except Exception as exc:
            unavailable_reason = _get_bridge_unavailable_reason(exc)

            if unavailable_reason:
                logger.warning(
                    "MT5 BRIDGE UNAVAILABLE | "
                    "symbol=%s | broker_symbol=%s | timeframe=%s | reason=%s",
                    symbol.name,
                    account_symbol.broker_symbol,
                    timeframe,
                    unavailable_reason,
                )
            else:
                logger.exception(
                    "Historical synchronization failed | "
                    "symbol=%s | broker_symbol=%s | timeframe=%s",
                    symbol.name,
                    account_symbol.broker_symbol,
                    timeframe,
                )

            return {
                "status": "failed",
                "account_symbol_id": account_symbol.id,
                "symbol_id": symbol.id,
                "symbol": symbol.name,
                "broker_symbol": account_symbol.broker_symbol,
                "timeframe": timeframe,
                "mode": ("initial" if latest_candle is None else "incremental"),
                "requested": count,
                "received": 0,
                "new_candidates": 0,
                "inserted": 0,
                "existing_latest": (
                    latest_candle.timestamp if latest_candle is not None else None
                ),
                "latest_timestamp": None,
                "start": None,
                "end": None,
                "error": unavailable_reason or str(exc),
            }

    # ==================================================================
    # LATEST PERSISTED CANDLE
    # ==================================================================

    async def _get_latest_persisted_candle(
        self,
        repository: HistoricalCandleRepository,
        symbol_id: UUID,
        timeframe: str,
        account_symbol_id: UUID,
    ) -> HistoricalCandle | None:
        """
        Retrieve the newest persisted candle for the exact account source.
        """

        candles = await repository.latest(
            symbol_id=symbol_id,
            timeframe=timeframe,
            limit=1,
            account_symbol_id=account_symbol_id,
        )

        if not candles:
            return None

        return candles[-1]

    # ==================================================================
    # NEXT CANDLE
    # ==================================================================

    @classmethod
    def _next_candle_timestamp(
        cls,
        latest_timestamp: datetime,
        timeframe: str,
    ) -> datetime:
        """
        Calculate the timestamp immediately following the latest
        persisted candle.
        """

        timeframe = cls._normalize_timeframe(timeframe)

        delta = cls.TIMEFRAME_DELTAS.get(timeframe)

        if delta is None:
            raise ValueError(
                f"Unsupported timeframe: {timeframe}",
            )

        if latest_timestamp.tzinfo is None:
            latest_timestamp = latest_timestamp.replace(
                tzinfo=timezone.utc,
            )
        else:
            latest_timestamp = latest_timestamp.astimezone(
                timezone.utc,
            )

        return latest_timestamp + delta

    # ==================================================================
    # TRADING UNIVERSE
    # ==================================================================

    async def _get_selected_symbols(
        self,
        session: AsyncSession,
        account_id: UUID,
    ) -> list[AccountSymbol]:
        """
        Return only enabled symbols for the account.

        No relationship loading is requested here. The service uses
        symbol_id and broker_symbol explicitly and loads Symbol with
        an awaited query when required.
        """

        result = await session.execute(
            select(AccountSymbol)
            .where(
                AccountSymbol.account_id == account_id,
                AccountSymbol.enabled.is_(True),
            )
            .order_by(
                AccountSymbol.broker_symbol.asc(),
            )
        )

        return list(
            result.scalars().all(),
        )

    async def _get_selected_symbol_by_id(
        self,
        session: AsyncSession,
        account_symbol_id: UUID,
        account_id: UUID,
    ) -> AccountSymbol:
        """
        Retrieve one enabled AccountSymbol by its primary key.
        """

        result = await session.execute(
            select(AccountSymbol).where(
                AccountSymbol.id == account_symbol_id,
                AccountSymbol.account_id == account_id,
                AccountSymbol.enabled.is_(True),
            )
        )

        account_symbol = result.scalar_one_or_none()

        if account_symbol is None:
            raise ValueError(
                "Selected trading symbol no longer exists or is disabled: "
                f"account_id={account_id}, "
                f"account_symbol_id={account_symbol_id}",
            )

        return account_symbol

    async def _get_selected_symbol_from_session(
        self,
        session: AsyncSession,
        account_id: UUID,
        symbol_id: UUID,
    ) -> AccountSymbol:
        """
        Retrieve one enabled AccountSymbol.
        """

        result = await session.execute(
            select(AccountSymbol).where(
                AccountSymbol.account_id == account_id,
                AccountSymbol.symbol_id == symbol_id,
                AccountSymbol.enabled.is_(True),
            )
        )

        account_symbol = result.scalar_one_or_none()

        if account_symbol is None:
            raise ValueError(
                "Selected trading symbol not found for account: "
                f"account_id={account_id}, "
                f"symbol_id={symbol_id}",
            )

        return account_symbol

    async def get_selected_symbol(
        self,
        account_id: UUID,
        symbol_id: UUID,
    ) -> AccountSymbol:
        """
        Return one enabled account symbol.
        """

        async with self.session_factory() as session:
            return await self._get_selected_symbol_from_session(
                session=session,
                account_id=account_id,
                symbol_id=symbol_id,
            )

    # ==================================================================
    # ACCOUNT-SCOPED HISTORICAL DATA READ API
    # ==================================================================

    @staticmethod
    async def _get_account_symbol_id(
        *,
        session: AsyncSession,
        account_id: UUID,
        symbol_id: UUID,
    ) -> UUID | None:
        """
        Resolve the account-specific source for a canonical symbol.

        Disabled mappings remain readable so existing historical data
        can still be retrieved. No other account's source is considered.
        """

        result = await session.execute(
            select(AccountSymbol.id).where(
                AccountSymbol.account_id == account_id,
                AccountSymbol.symbol_id == symbol_id,
            )
        )

        return result.scalar_one_or_none()

    async def get_candles(
        self,
        account_id: UUID,
        symbol_id: UUID,
        timeframe: str,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int | None = None,
    ) -> list[HistoricalCandle]:
        """
        Retrieve persisted historical candles for one account's source.
        """

        timeframe = self._normalize_timeframe(
            timeframe,
        )

        async with self.session_factory() as session:
            account_symbol_id = await self._get_account_symbol_id(
                session=session,
                account_id=account_id,
                symbol_id=symbol_id,
            )

            if account_symbol_id is None:
                return []

            repository = HistoricalCandleRepository(
                session,
            )

            return await repository.list_range(
                symbol_id=symbol_id,
                timeframe=timeframe,
                start=start,
                end=end,
                limit=limit,
                account_symbol_id=account_symbol_id,
            )

    async def get_latest_candles(
        self,
        account_id: UUID,
        symbol_id: UUID,
        timeframe: str,
        limit: int = 200,
    ) -> list[HistoricalCandle]:
        """
        Retrieve the latest persisted candles for one account's source.
        """

        timeframe = self._normalize_timeframe(
            timeframe,
        )

        async with self.session_factory() as session:
            account_symbol_id = await self._get_account_symbol_id(
                session=session,
                account_id=account_id,
                symbol_id=symbol_id,
            )

            if account_symbol_id is None:
                return []

            repository = HistoricalCandleRepository(
                session,
            )

            return await repository.latest(
                symbol_id=symbol_id,
                timeframe=timeframe,
                limit=limit,
                account_symbol_id=account_symbol_id,
            )

    async def get_symbol(
        self,
        symbol_id: UUID,
    ) -> Symbol:
        """
        Retrieve an active canonical symbol.
        """

        async with self.session_factory() as session:
            result = await session.execute(
                select(Symbol).where(
                    Symbol.id == symbol_id,
                    Symbol.active.is_(True),
                )
            )

            symbol = result.scalar_one_or_none()

            if symbol is None:
                raise ValueError(
                    f"Active symbol not found: {symbol_id}",
                )

            return symbol

    # ==================================================================
    # NORMALIZATION
    # ==================================================================

    @staticmethod
    def _normalize_candles(
        candles: list[dict],
        symbol_id: UUID,
        account_symbol_id: UUID,
        timeframe: str,
    ) -> list[dict]:
        """
        Convert MT5 Bridge candle payloads into the source-aware
        historical_candles representation.
        """

        normalized: list[dict] = []

        for candle in candles:
            if not isinstance(candle, dict):
                raise ValueError(
                    "Historical candle payload must be a dictionary.",
                )

            timestamp = candle.get("timestamp")

            if timestamp is None:
                timestamp = candle.get("time")

            if timestamp is None:
                raise ValueError(
                    "Historical candle is missing timestamp/time.",
                )

            timestamp = HistoricalDataService._normalize_timestamp(
                timestamp,
            )

            try:
                open_price = candle["open"]
                high_price = candle["high"]
                low_price = candle["low"]
                close_price = candle["close"]

            except KeyError as exc:
                raise ValueError(
                    "Historical candle is missing required field: " f"{exc}",
                ) from exc

            volume = candle.get("volume")

            if volume is None:
                volume = candle.get("tick_volume")

            if volume is None:
                volume = candle.get(
                    "real_volume",
                    0,
                )

            normalized.append(
                {
                    "symbol_id": symbol_id,
                    "account_symbol_id": account_symbol_id,
                    "timeframe": timeframe,
                    "timestamp": timestamp,
                    "open": open_price,
                    "high": high_price,
                    "low": low_price,
                    "close": close_price,
                    "volume": volume,
                    "spread": candle.get("spread"),
                }
            )

        return normalized

    # ==================================================================
    # TIMEFRAME
    # ==================================================================

    @classmethod
    def _normalize_timeframe(
        cls,
        timeframe: str,
    ) -> str:
        """
        Normalize and validate timeframe.
        """

        if not isinstance(
            timeframe,
            str,
        ):
            raise ValueError(
                "Timeframe must be a string.",
            )

        normalized = timeframe.upper().strip()

        if normalized not in cls.TIMEFRAME_DELTAS:
            raise ValueError(
                f"Unsupported timeframe: {timeframe}",
            )

        return normalized

    # ==================================================================
    # DATETIME
    # ==================================================================

    @staticmethod
    def _normalize_datetime(
        value: datetime | None,
        field_name: str,
    ) -> datetime | None:
        """
        Normalize a datetime to timezone-aware UTC.

        Naive datetimes are interpreted as UTC.
        """

        if value is None:
            return None

        if not isinstance(
            value,
            datetime,
        ):
            raise ValueError(
                f"{field_name} must be a datetime.",
            )

        if value.tzinfo is None:
            return value.replace(
                tzinfo=timezone.utc,
            )

        return value.astimezone(
            timezone.utc,
        )

    # ==================================================================
    # TIMESTAMP
    # ==================================================================

    @staticmethod
    def _normalize_timestamp(
        timestamp,
    ) -> datetime:
        """
        Normalize supported timestamp formats into UTC-aware
        datetimes.
        """

        if isinstance(
            timestamp,
            datetime,
        ):
            result = timestamp

        elif isinstance(
            timestamp,
            str,
        ):
            result = datetime.fromisoformat(
                timestamp.replace(
                    "Z",
                    "+00:00",
                )
            )

        elif isinstance(
            timestamp,
            (int, float),
        ):
            result = datetime.fromtimestamp(
                timestamp,
                tz=timezone.utc,
            )

        else:
            raise ValueError(
                "Unsupported historical candle timestamp type: "
                f"{type(timestamp).__name__}",
            )

        if result.tzinfo is None:
            result = result.replace(
                tzinfo=timezone.utc,
            )
        else:
            result = result.astimezone(
                timezone.utc,
            )

        return result


# ======================================================================
# EXCEPTIONS
# ======================================================================


class HistoricalBackfillError(RuntimeError):
    """
    Raised when historical data preparation cannot satisfy a requested
    backfill.

    ``results`` contains per-symbol diagnostics when available.
    """

    def __init__(
        self,
        message: str,
        *,
        results: list[dict] | None = None,
    ):
        super().__init__(message)
        self.results = results or []
