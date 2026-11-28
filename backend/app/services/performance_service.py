from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from app.core.constants import PerformancePeriod, TradeResult
from app.repositories.performance_repository import PerformanceRepository
from app.repositories.trade_repository import TradeRepository
from app.repositories.strategy_run_repository import StrategyRunRepository
from app.schemas.performance import (
    PerformanceCreate,
    PerformanceUpdate,
)

ZERO = Decimal("0")


class PerformanceService:
    """
    Calculates and manages performance snapshots derived from
    completed Trade records.

    A generated performance snapshot is associated with one
    StrategyRun and is protected by authenticated user ownership
    and trading-account ownership validation.

    IMPORTANT:
        The current TradeRepository query retrieves account trades
        by account and date range. It does not distinguish individual
        strategy runs. Consequently, generated metrics represent
        account-wide performance for the selected period, not
        strategy-specific performance.
    """

    def __init__(
        self,
        repository: PerformanceRepository,
        trade_repository: TradeRepository,
        strategy_run_repository: StrategyRunRepository | None = None,
    ) -> None:
        self.repository = repository
        self.trade_repository = trade_repository
        self.strategy_run_repository = strategy_run_repository

    # ==========================================================
    # HELPERS
    # ==========================================================

    @staticmethod
    def _to_decimal(value) -> Decimal:
        """
        Convert monetary values safely to Decimal.

        Database monetary values should normally already be Decimal.
        None is treated as zero for optional financial components.
        """

        if value is None:
            return ZERO

        if isinstance(value, Decimal):
            return value

        return Decimal(str(value))

    @staticmethod
    def _trade_sort_key(trade):
        """
        Return a timezone-consistent chronological sort key.

        Completed trades should have closed_at populated.
        Naive timestamps are treated as UTC.
        """

        closed_at = getattr(trade, "closed_at", None)

        if closed_at is None:
            opened_at = getattr(trade, "opened_at", None)

            if opened_at is None:
                return datetime.min.replace(tzinfo=timezone.utc)

            closed_at = opened_at

        if closed_at.tzinfo is None:
            return closed_at.replace(tzinfo=timezone.utc)

        return closed_at.astimezone(timezone.utc)

    @staticmethod
    def _validate_date_range(
        start: datetime,
        end: datetime,
    ) -> None:
        if end <= start:
            raise ValueError("End date must be later than start date.")

    # ==========================================================
    # CALCULATE PERFORMANCE
    # ==========================================================

    async def calculate_from_trades(
        self,
        trades,
        strategy_run_id: UUID,
        period: PerformancePeriod,
        generated_at: datetime,
        starting_balance: Decimal,
        ending_balance: Decimal,
        user_id: UUID | None = None,
    ) -> PerformanceCreate:
        """
        Calculate a performance snapshot from completed trades.

        Trades are processed chronologically so that peak equity,
        lowest equity and maximum drawdown reflect the actual
        realized trade sequence.
        """

        ordered_trades = sorted(
            trades,
            key=self._trade_sort_key,
        )

        total_trades = len(ordered_trades)

        # ------------------------------------------------------
        # Trade outcomes
        # ------------------------------------------------------

        winning_trades = sum(
            1 for trade in ordered_trades if trade.result == TradeResult.WIN
        )

        losing_trades = sum(
            1 for trade in ordered_trades if trade.result == TradeResult.LOSS
        )

        breakeven_trades = sum(
            1 for trade in ordered_trades if trade.result == TradeResult.BREAKEVEN
        )

        # ------------------------------------------------------
        # Profit
        # ------------------------------------------------------

        gross_profit = sum(
            (
                self._to_decimal(trade.gross_profit)
                for trade in ordered_trades
                if self._to_decimal(trade.gross_profit) > ZERO
            ),
            ZERO,
        )

        gross_loss = sum(
            (
                abs(self._to_decimal(trade.gross_profit))
                for trade in ordered_trades
                if self._to_decimal(trade.gross_profit) < ZERO
            ),
            ZERO,
        )

        net_profit = sum(
            (self._to_decimal(trade.net_profit) for trade in ordered_trades),
            ZERO,
        )

        total_commission = sum(
            (self._to_decimal(trade.commission) for trade in ordered_trades),
            ZERO,
        )

        total_swap = sum(
            (self._to_decimal(trade.swap) for trade in ordered_trades),
            ZERO,
        )

        total_fees = sum(
            (self._to_decimal(trade.fees) for trade in ordered_trades),
            ZERO,
        )

        # ------------------------------------------------------
        # Win rate
        # ------------------------------------------------------

        win_rate = ZERO

        if total_trades > 0:
            win_rate = (Decimal(winning_trades) / Decimal(total_trades)) * Decimal(
                "100"
            )

        # ------------------------------------------------------
        # Profit factor
        # ------------------------------------------------------

        profit_factor = self._calculate_profit_factor(
            gross_profit,
            gross_loss,
        )

        # ------------------------------------------------------
        # Average win
        # ------------------------------------------------------

        winning_profits = [
            self._to_decimal(trade.net_profit)
            for trade in ordered_trades
            if self._to_decimal(trade.net_profit) > ZERO
        ]

        average_win = ZERO

        if winning_profits:
            average_win = sum(winning_profits, ZERO) / Decimal(len(winning_profits))

        # ------------------------------------------------------
        # Average loss
        # ------------------------------------------------------

        losing_profits = [
            abs(self._to_decimal(trade.net_profit))
            for trade in ordered_trades
            if self._to_decimal(trade.net_profit) < ZERO
        ]

        average_loss = ZERO

        if losing_profits:
            average_loss = sum(losing_profits, ZERO) / Decimal(len(losing_profits))

        # ------------------------------------------------------
        # Payoff ratio
        # ------------------------------------------------------

        payoff_ratio = None

        if average_loss > ZERO:
            payoff_ratio = average_win / average_loss

        # ------------------------------------------------------
        # Expectancy
        # ------------------------------------------------------

        expectancy = ZERO

        if total_trades > 0:
            win_probability = Decimal(winning_trades) / Decimal(total_trades)

            loss_probability = Decimal(losing_trades) / Decimal(total_trades)

            expectancy = (win_probability * average_win) - (
                loss_probability * average_loss
            )

        # ------------------------------------------------------
        # Largest win / loss
        # ------------------------------------------------------

        largest_win = max(
            (
                self._to_decimal(trade.net_profit)
                for trade in ordered_trades
                if self._to_decimal(trade.net_profit) > ZERO
            ),
            default=ZERO,
        )

        largest_loss = max(
            (
                abs(self._to_decimal(trade.net_profit))
                for trade in ordered_trades
                if self._to_decimal(trade.net_profit) < ZERO
            ),
            default=ZERO,
        )

        # ------------------------------------------------------
        # Trade duration
        # ------------------------------------------------------

        durations = [int(trade.duration_seconds or 0) for trade in ordered_trades]

        average_duration = 0

        if durations:
            average_duration = int(sum(durations) / len(durations))

        # ------------------------------------------------------
        # Drawdown
        # ------------------------------------------------------

        starting_balance = self._to_decimal(starting_balance)
        ending_balance = self._to_decimal(ending_balance)

        peak_equity = starting_balance
        current_equity = starting_balance
        lowest_equity = starting_balance
        max_drawdown = ZERO

        for trade in ordered_trades:
            current_equity += self._to_decimal(trade.net_profit)

            if current_equity > peak_equity:
                peak_equity = current_equity

            if current_equity < lowest_equity:
                lowest_equity = current_equity

            drawdown = peak_equity - current_equity

            if drawdown > max_drawdown:
                max_drawdown = drawdown

        max_drawdown_percent = ZERO

        if peak_equity > ZERO:
            max_drawdown_percent = (max_drawdown / peak_equity) * Decimal("100")

        # ------------------------------------------------------
        # Recovery factor
        # ------------------------------------------------------

        recovery_factor = None

        if max_drawdown > ZERO:
            recovery_factor = net_profit / max_drawdown

        # ------------------------------------------------------
        # Build snapshot
        # ------------------------------------------------------

        return PerformanceCreate(
            strategy_run_id=strategy_run_id,
            period=period,
            generated_at=generated_at,
            total_trades=total_trades,
            winning_trades=winning_trades,
            losing_trades=losing_trades,
            breakeven_trades=breakeven_trades,
            gross_profit=gross_profit,
            gross_loss=gross_loss,
            net_profit=net_profit,
            total_commission=total_commission,
            total_swap=total_swap,
            total_fees=total_fees,
            win_rate=win_rate,
            profit_factor=profit_factor,
            expectancy=expectancy,
            sharpe_ratio=None,
            sortino_ratio=None,
            calmar_ratio=None,
            max_drawdown=max_drawdown,
            max_drawdown_percent=max_drawdown_percent,
            average_r_multiple=None,
            recovery_factor=recovery_factor,
            payoff_ratio=payoff_ratio,
            average_trade_duration_seconds=average_duration,
            average_win=average_win,
            average_loss=average_loss,
            largest_win=largest_win,
            largest_loss=largest_loss,
            starting_balance=starting_balance,
            ending_balance=ending_balance,
            peak_equity=peak_equity,
            lowest_equity=lowest_equity,
        )

    # ==========================================================
    # GENERATE ACCOUNT PERFORMANCE
    # ==========================================================

    async def generate_account_performance(
        self,
        account_id: UUID,
        strategy_run_id: UUID,
        period: PerformancePeriod,
        start: datetime,
        end: datetime,
        generated_at: datetime,
        starting_balance: Decimal,
        ending_balance: Decimal,
        user_id: UUID | None = None,
    ):
        """
        Generate or update a performance snapshot.

        Ownership rules:

            1. The strategy run must exist when its repository
               is available.
            2. The strategy run must belong to the requested
               trading account.
            3. When user_id is provided, the strategy run must
               belong to that authenticated user.
            4. Ownership validation cannot be skipped when
               authenticated user context is supplied.

        The current trade repository query retrieves all completed
        trades for the account and date range. Strategy-specific
        filtering requires a strategy-run association on Trade.
        """

        self._validate_date_range(start, end)

        account_id = UUID(str(account_id))
        strategy_run_id = UUID(str(strategy_run_id))

        if user_id is not None:
            user_id = UUID(str(user_id))

            if self.strategy_run_repository is None:
                raise RuntimeError(
                    "StrategyRunRepository is required for "
                    "performance ownership validation."
                )

        # ------------------------------------------------------
        # Validate strategy run
        # ------------------------------------------------------

        if self.strategy_run_repository is not None:
            strategy_run = await self.strategy_run_repository.get_by_id(
                strategy_run_id,
            )

            if strategy_run is None:
                raise ValueError("Strategy run not found.")

            if user_id is not None and strategy_run.user_id != user_id:
                raise ValueError("Strategy run not found.")

            if strategy_run.account_id != account_id:
                raise ValueError(
                    "Strategy run does not belong to the requested " "trading account."
                )

        # ------------------------------------------------------
        # Retrieve completed account trades
        # ------------------------------------------------------

        trades = await self.trade_repository.get_by_account_and_period(
            account_id,
            start,
            end,
        )

        # ------------------------------------------------------
        # Calculate metrics
        # ------------------------------------------------------

        data = await self.calculate_from_trades(
            trades=trades,
            strategy_run_id=strategy_run_id,
            period=period,
            generated_at=generated_at,
            starting_balance=starting_balance,
            ending_balance=ending_balance,
            user_id=user_id,
        )

        # ------------------------------------------------------
        # Upsert snapshot for this strategy run
        # ------------------------------------------------------

        existing = await self.repository.get_by_strategy_run(
            strategy_run_id,
        )

        if existing:
            return await self.repository.update(
                existing,
                **data.model_dump(
                    exclude={
                        "strategy_run_id",
                    }
                ),
            )

        return await self.repository.create(**data.model_dump())

    # ==========================================================
    # CREATE PERFORMANCE
    # ==========================================================

    async def create_performance(
        self,
        data: PerformanceCreate,
    ):
        existing = await self.repository.get_by_strategy_run(data.strategy_run_id)

        if existing:
            raise ValueError("Performance already exists for this strategy run.")

        return await self.repository.create(**data.model_dump())

    # ==========================================================
    # GET PERFORMANCE
    # ==========================================================

    async def get_performance(
        self,
        performance_id: UUID,
        user_id: UUID | None = None,
    ):
        performance = await self.repository.get_by_id(performance_id)

        if not performance:
            raise ValueError("Performance record not found.")

        if user_id is not None and performance.strategy_run.user_id != user_id:
            raise ValueError("Performance record not found.")

        return performance

    # ==========================================================
    # GET STRATEGY PERFORMANCE
    # ==========================================================

    async def get_strategy_performance(
        self,
        strategy_run_id: UUID,
        user_id: UUID | None = None,
    ):
        performance = await self.repository.get_by_strategy_run(strategy_run_id)

        if (
            performance is not None
            and user_id is not None
            and performance.strategy_run.user_id != user_id
        ):
            return None

        return performance

    # ==========================================================
    # GET ALL PERFORMANCE
    # ==========================================================

    async def get_all_performance(
        self,
        user_id: UUID | None = None,
    ):
        records = await self.repository.get_all()

        if user_id is not None:
            return [
                record for record in records if record.strategy_run.user_id == user_id
            ]

        return records

    # ==========================================================
    # GET BY PERIOD
    # ==========================================================

    async def get_by_period(
        self,
        period: PerformancePeriod,
        user_id: UUID | None = None,
    ):
        records = await self.repository.get_by_period(period)

        if user_id is not None:
            return [
                record for record in records if record.strategy_run.user_id == user_id
            ]

        return records

    # ==========================================================
    # GET LATEST
    # ==========================================================

    async def get_latest(
        self,
        user_id: UUID | None = None,
    ):
        record = await self.repository.get_latest()

        if (
            record is not None
            and user_id is not None
            and record.strategy_run.user_id != user_id
        ):
            return None

        return record

    # ==========================================================
    # UPDATE PERFORMANCE
    # ==========================================================

    async def update_performance(
        self,
        performance_id: UUID,
        data: PerformanceUpdate,
        user_id: UUID | None = None,
    ):
        performance = await self.get_performance(
            performance_id,
            user_id=user_id,
        )

        return await self.repository.update(
            performance,
            **data.model_dump(exclude_unset=True),
        )

    # ==========================================================
    # DELETE PERFORMANCE
    # ==========================================================

    async def delete_performance(
        self,
        performance_id: UUID,
        user_id: UUID | None = None,
    ):
        performance = await self.get_performance(
            performance_id,
            user_id=user_id,
        )

        await self.repository.delete(performance)

    # ==========================================================
    # PROFIT FACTOR
    # ==========================================================

    @staticmethod
    def _calculate_profit_factor(
        gross_profit: Decimal,
        gross_loss: Decimal,
    ) -> Decimal:
        """
        Calculate gross profit / absolute gross loss.

        PerformanceBase currently declares profit_factor as a
        non-nullable Decimal. Therefore, zero is used when there
        are no losses or no trades, rather than returning None.

        Consider making PerformanceBase.profit_factor optional
        if the UI should distinguish an undefined profit factor
        from an actual zero value.
        """

        if gross_loss > ZERO:
            return gross_profit / gross_loss

        return ZERO
