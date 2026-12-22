from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models.historical_candle import HistoricalCandle


class HistoricalCandleRepository:
    """
    Repository responsible for persistence and retrieval of historical
    market candles.
    """

    def __init__(self, session: AsyncSession):
        self.session = session

    async def upsert_many(
        self,
        candles: list[dict],
    ) -> int:
        """
        Insert historical candles while ignoring duplicates.

        Source-specific candles are uniquely identified by:

            account_symbol_id + timeframe + timestamp

        Legacy candles without a source retain their separate uniqueness
        rule based on:

            symbol_id + timeframe + timestamp
        """

        if not candles:
            return 0

        statement = insert(HistoricalCandle).values(candles)
        statement = statement.on_conflict_do_nothing()

        result = await self.session.execute(statement)

        return result.rowcount or 0

    async def get_by_timestamp(
        self,
        symbol_id: UUID,
        timeframe: str,
        timestamp: datetime,
        account_symbol_id: UUID | None = None,
    ) -> HistoricalCandle | None:
        """Retrieve a single candle by timestamp and optional source."""

        statement = select(HistoricalCandle).where(
            HistoricalCandle.symbol_id == symbol_id,
            HistoricalCandle.timeframe == timeframe,
            HistoricalCandle.timestamp == timestamp,
        )

        if account_symbol_id is not None:
            statement = statement.where(
                HistoricalCandle.account_symbol_id == account_symbol_id,
            )

        result = await self.session.execute(statement)

        return result.scalar_one_or_none()

    async def list_range(
        self,
        symbol_id: UUID,
        timeframe: str,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int | None = None,
        account_symbol_id: UUID | None = None,
    ) -> list[HistoricalCandle]:
        """Retrieve historical candles, optionally restricted by source."""

        statement = (
            select(HistoricalCandle)
            .where(
                HistoricalCandle.symbol_id == symbol_id,
                HistoricalCandle.timeframe == timeframe,
            )
            .order_by(HistoricalCandle.timestamp.asc())
        )

        if account_symbol_id is not None:
            statement = statement.where(
                HistoricalCandle.account_symbol_id == account_symbol_id,
            )

        if start is not None:
            statement = statement.where(HistoricalCandle.timestamp >= start)

        if end is not None:
            statement = statement.where(HistoricalCandle.timestamp <= end)

        if limit is not None:
            statement = statement.limit(limit)

        result = await self.session.execute(statement)

        return list(result.scalars().all())

    async def latest(
        self,
        symbol_id: UUID,
        timeframe: str,
        limit: int = 200,
        account_symbol_id: UUID | None = None,
    ) -> list[HistoricalCandle]:
        """Retrieve the most recent candles, optionally restricted by source."""

        statement = select(HistoricalCandle).where(
            HistoricalCandle.symbol_id == symbol_id,
            HistoricalCandle.timeframe == timeframe,
        )

        if account_symbol_id is not None:
            statement = statement.where(
                HistoricalCandle.account_symbol_id == account_symbol_id,
            )

        statement = statement.order_by(HistoricalCandle.timestamp.desc()).limit(limit)

        result = await self.session.execute(statement)

        candles = list(result.scalars().all())
        candles.reverse()

        return candles

    async def delete_range(
        self,
        symbol_id: UUID,
        timeframe: str,
        start: datetime | None = None,
        end: datetime | None = None,
        account_symbol_id: UUID | None = None,
    ) -> int:
        """Delete historical candles within an optional source and time range."""

        statement = delete(HistoricalCandle).where(
            HistoricalCandle.symbol_id == symbol_id,
            HistoricalCandle.timeframe == timeframe,
        )

        if account_symbol_id is not None:
            statement = statement.where(
                HistoricalCandle.account_symbol_id == account_symbol_id,
            )

        if start is not None:
            statement = statement.where(HistoricalCandle.timestamp >= start)

        if end is not None:
            statement = statement.where(HistoricalCandle.timestamp <= end)

        result = await self.session.execute(statement)

        return result.rowcount or 0
