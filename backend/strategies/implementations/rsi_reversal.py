"""RSI mean-reversion strategy with ATR risk levels and trend filtering."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from app.market_data.models import MarketCandle

from strategies.core.base import (
    BaseStrategy,
    StrategyConfig,
    StrategyDefinition,
)
from strategies.core.context import StrategyContext
from strategies.core.enums import (
    OrderType,
    SignalDirection,
    SignalType,
    Timeframe,
)
from strategies.core.registry import register_strategy
from strategies.core.signal import TradingSignal
from strategies.indicators import ATR, RSI


class _ADX:
    """Wilder ADX implementation."""

    def __init__(self, period: int) -> None:
        if period < 1:
            raise ValueError("ADX period must be at least 1.")

        self._period = period
        self._prev_high: float | None = None
        self._prev_low: float | None = None
        self._prev_close: float | None = None

        self._count = 0
        self._tr = 0.0
        self._plus_dm = 0.0
        self._minus_dm = 0.0

        self._dx_values: list[float] = []
        self._adx: float | None = None

    def update(
        self,
        high: float,
        low: float,
        close: float,
    ) -> float | None:
        """Update ADX using one completed OHLC candle."""

        if not all(
            math.isfinite(value)
            for value in (high, low, close)
        ):
            raise ValueError("ADX input prices must be finite.")

        if high < low:
            raise ValueError("Candle high cannot be below candle low.")

        if self._prev_close is None:
            self._prev_high = high
            self._prev_low = low
            self._prev_close = close
            return None

        assert self._prev_high is not None
        assert self._prev_low is not None

        up_move = high - self._prev_high
        down_move = self._prev_low - low

        plus_dm = (
            up_move
            if up_move > down_move and up_move > 0
            else 0.0
        )

        minus_dm = (
            down_move
            if down_move > up_move and down_move > 0
            else 0.0
        )

        true_range = max(
            high - low,
            abs(high - self._prev_close),
            abs(low - self._prev_close),
        )

        self._prev_high = high
        self._prev_low = low
        self._prev_close = close

        self._count += 1
        period = self._period

        if self._count <= period:
            self._tr += true_range
            self._plus_dm += plus_dm
            self._minus_dm += minus_dm

            if self._count < period:
                return None

        else:
            self._tr = (
                self._tr
                - self._tr / period
                + true_range
            )

            self._plus_dm = (
                self._plus_dm
                - self._plus_dm / period
                + plus_dm
            )

            self._minus_dm = (
                self._minus_dm
                - self._minus_dm / period
                + minus_dm
            )

        if self._tr <= 0:
            dx = 0.0
        else:
            plus_di = 100.0 * self._plus_dm / self._tr
            minus_di = 100.0 * self._minus_dm / self._tr

            di_total = plus_di + minus_di

            dx = (
                100.0 * abs(plus_di - minus_di) / di_total
                if di_total > 0
                else 0.0
            )

        if self._adx is None:
            self._dx_values.append(dx)

            if len(self._dx_values) < period:
                return None

            self._adx = sum(self._dx_values) / period
            self._dx_values.clear()

        else:
            self._adx = (
                self._adx * (period - 1) + dx
            ) / period

        return self._adx


@dataclass
class _IndicatorState:
    """Independent indicator and signal state per symbol/timeframe."""

    rsi: RSI
    atr: ATR
    adx: _ADX

    previous_rsi: float | None = None
    previous_atr: float | None = None

    latest_adx: float | None = None

    trend_ema: float | None = None
    trend_ema_history: list[float] = field(default_factory=list)
    trend_observations: int = 0

    bars_processed: int = 0
    last_signal_bar_index: int | None = None
    last_signal_timestamp: datetime | None = None


@register_strategy("rsi_reversal")
class RSIReversalStrategy(BaseStrategy):
    """
    RSI reversal with EMA directional and ADX trend-strength filters.

    Long:
        RSI recovers above the oversold threshold.
        EMA slope is not falling beyond the configured ATR tolerance.
        ADX does not indicate an excessively strong trend.

    Short:
        RSI falls below the overbought threshold.
        EMA slope is not rising beyond the configured ATR tolerance.
        ADX does not indicate an excessively strong trend.

    Risk:
        Stop-loss and take-profit distances use ATR from the
        previous completed candle.

    Cooldown:
        Signals on the same symbol/timeframe are spaced apart by
        a configurable number of processed candles.
    """

    definition = StrategyDefinition(
        name="rsi_reversal",
        version="2.2.0",
        description=(
            "RSI mean-reversion strategy with ATR risk levels, "
            "EMA-slope filtering, ADX trend-strength filtering, "
            "and signal cooldown."
        ),
        author="AQE",
        tags=(
            "mean-reversion",
            "rsi",
            "atr",
            "adx",
            "trend-filter",
            "reversal",
        ),
    )

    DEFAULT_PARAMETERS = {
        "rsi_period": 14,
        "atr_period": 14,
        "oversold": 30.0,
        "overbought": 70.0,
        "stop_loss_atr": 1.0,
        "take_profit_atr": 1.5,
        "confidence": 0.70,

        # Existing EMA trend filter.
        "trend_filter_enabled": True,
        "trend_ema_period": 50,
        "trend_slope_lookback": 5,
        "trend_slope_tolerance_atr": 0.05,

        # ADX trend-strength filter.
        "adx_filter_enabled": False,
        "adx_period": 14,
        "max_adx": 30.0,

        # Signal spacing.
        "cooldown_bars": 4,
    }

    def __init__(
        self,
        config: StrategyConfig,
        context: StrategyContext,
    ) -> None:
        super().__init__(
            config=config,
            context=context,
        )

        parameters = {
            **self.DEFAULT_PARAMETERS,
            **(config.parameters or {}),
        }

        self._rsi_period = int(parameters["rsi_period"])
        self._atr_period = int(parameters["atr_period"])

        self._oversold = float(parameters["oversold"])
        self._overbought = float(parameters["overbought"])

        self._stop_loss_atr = float(
            parameters["stop_loss_atr"]
        )

        self._take_profit_atr = float(
            parameters["take_profit_atr"]
        )

        self._confidence = float(parameters["confidence"])

        self._trend_filter_enabled = parameters[
            "trend_filter_enabled"
        ]

        if not isinstance(self._trend_filter_enabled, bool):
            raise ValueError(
                "trend_filter_enabled must be a boolean."
            )

        self._trend_ema_period = int(
            parameters["trend_ema_period"]
        )

        self._trend_slope_lookback = int(
            parameters["trend_slope_lookback"]
        )

        self._trend_slope_tolerance_atr = float(
            parameters["trend_slope_tolerance_atr"]
        )

        self._adx_filter_enabled = parameters[
            "adx_filter_enabled"
        ]

        if not isinstance(self._adx_filter_enabled, bool):
            raise ValueError(
                "adx_filter_enabled must be a boolean."
            )

        self._adx_period = int(parameters["adx_period"])
        self._max_adx = float(parameters["max_adx"])

        self._cooldown_bars = int(parameters["cooldown_bars"])

        if self._rsi_period <= 0:
            raise ValueError(
                "rsi_period must be greater than zero."
            )

        if self._atr_period <= 0:
            raise ValueError(
                "atr_period must be greater than zero."
            )

        if not 0.0 <= self._oversold <= 100.0:
            raise ValueError(
                "oversold must be between 0 and 100."
            )

        if not 0.0 <= self._overbought <= 100.0:
            raise ValueError(
                "overbought must be between 0 and 100."
            )

        if self._oversold >= self._overbought:
            raise ValueError(
                "oversold must be smaller than overbought."
            )

        if self._stop_loss_atr <= 0:
            raise ValueError(
                "stop_loss_atr must be greater than zero."
            )

        if self._take_profit_atr <= 0:
            raise ValueError(
                "take_profit_atr must be greater than zero."
            )

        if not 0.0 <= self._confidence <= 1.0:
            raise ValueError(
                "confidence must be between 0 and 1."
            )

        if self._trend_ema_period <= 0:
            raise ValueError(
                "trend_ema_period must be greater than zero."
            )

        if self._trend_slope_lookback <= 0:
            raise ValueError(
                "trend_slope_lookback must be greater than zero."
            )

        if (
            not math.isfinite(self._trend_slope_tolerance_atr)
            or self._trend_slope_tolerance_atr < 0
        ):
            raise ValueError(
                "trend_slope_tolerance_atr must be finite "
                "and non-negative."
            )

        if self._adx_period <= 0:
            raise ValueError(
                "adx_period must be greater than zero."
            )

        if (
            not math.isfinite(self._max_adx)
            or not 0 < self._max_adx <= 100
        ):
            raise ValueError(
                "max_adx must be finite and between 0 and 100."
            )

        if self._cooldown_bars < 0:
            raise ValueError(
                "cooldown_bars cannot be negative."
            )

        self._states: dict[
            tuple[str, Timeframe],
            _IndicatorState,
        ] = {}

    async def on_initialize(self) -> None:
        """Initialize indicators from available historical candles."""

        for symbol in self.symbols:
            for timeframe_name in self.timeframes:
                timeframe = Timeframe(
                    timeframe_name.strip().upper()
                )

                state = self._get_state(
                    symbol,
                    timeframe,
                )

                candles = await self.context.get_candles(
                    symbol=symbol,
                    timeframe=timeframe.value,
                    count=max(
                        self._rsi_period * 3,
                        self._atr_period * 3,
                        self._adx_period * 4,
                        self._trend_ema_period
                        + self._trend_slope_lookback
                        + 10,
                        100,
                    ),
                )

                candles = sorted(
                    candles,
                    key=lambda candle: candle.datetime,
                )

                for candle in candles:
                    self._update_indicators(
                        state,
                        candle.high,
                        candle.low,
                        candle.close,
                    )

    async def on_start(self) -> None:
        """Start the strategy."""

        return None

    async def on_stop(self) -> None:
        """Stop the strategy."""

        return None

    async def on_shutdown(self) -> None:
        """Release indicator state."""

        self._states.clear()

    async def on_candle(
        self,
        candle: MarketCandle,
    ) -> TradingSignal | None:
        """Process a completed candle and optionally emit an entry."""

        symbol = candle.symbol

        timeframe = Timeframe(
            str(candle.timeframe).strip().upper()
        )

        state = self._get_state(
            symbol,
            timeframe,
        )

        # Preserve ATR from the previously processed candle.
        previous_atr = state.previous_atr

        current_rsi, current_atr, current_adx = (
            self._update_indicators(
                state,
                candle.high,
                candle.low,
                candle.close,
            )
        )

        previous_rsi = state.previous_rsi
        state.previous_rsi = current_rsi

        if previous_atr is None or previous_atr <= 0:
            return None

        if previous_rsi is None:
            return None

        if not math.isfinite(current_rsi):
            return None

        if not 0.0 <= current_rsi <= 100.0:
            return None

        timestamp = candle.datetime

        if state.last_signal_timestamp == timestamp:
            return None

        # --------------------------------------------------------------
        # RSI reversal detection
        # --------------------------------------------------------------

        direction: SignalDirection | None = None
        reason: str | None = None

        if (
            previous_rsi <= self._oversold
            and current_rsi > self._oversold
        ):
            direction = SignalDirection.LONG

            reason = (
                f"RSI recovered above oversold level "
                f"({self._oversold:.2f})"
            )

        elif (
            previous_rsi >= self._overbought
            and current_rsi < self._overbought
        ):
            direction = SignalDirection.SHORT

            reason = (
                f"RSI fell below overbought level "
                f"({self._overbought:.2f})"
            )

        if direction is None:
            return None

        # --------------------------------------------------------------
        # ADX trend-strength filter
        # --------------------------------------------------------------

        if self._adx_filter_enabled:
            if (
                current_adx is None
                or not math.isfinite(current_adx)
                or current_adx > self._max_adx
            ):
                return None

        # --------------------------------------------------------------
        # EMA directional trend filter
        # --------------------------------------------------------------

        trend_slope = self._get_trend_slope(state)

        if self._trend_filter_enabled:
            if not self._trend_allows(
                direction=direction,
                state=state,
                reference_atr=previous_atr,
            ):
                return None

        # --------------------------------------------------------------
        # Cooldown
        # --------------------------------------------------------------

        if (
            self._cooldown_bars > 0
            and state.last_signal_bar_index is not None
            and (
                state.bars_processed
                - state.last_signal_bar_index
            ) < self._cooldown_bars
        ):
            return None

        # --------------------------------------------------------------
        # ATR-based risk calculations
        # --------------------------------------------------------------

        entry_price = Decimal(str(candle.close))
        atr = Decimal(str(previous_atr))

        stop_distance = atr * Decimal(
            str(self._stop_loss_atr)
        )

        target_distance = atr * Decimal(
            str(self._take_profit_atr)
        )

        if (
            not stop_distance.is_finite()
            or not target_distance.is_finite()
            or stop_distance <= 0
            or target_distance <= 0
        ):
            return None

        if direction is SignalDirection.LONG:
            stop_loss = entry_price - stop_distance
            take_profit = entry_price + target_distance

        else:
            stop_loss = entry_price + stop_distance
            take_profit = entry_price - target_distance

        risk_distance = abs(
            entry_price - stop_loss
        )

        reward_distance = abs(
            take_profit - entry_price
        )

        if risk_distance <= 0:
            return None

        reward_risk = reward_distance / risk_distance

        state.last_signal_timestamp = timestamp
        state.last_signal_bar_index = state.bars_processed

        return TradingSignal(
            strategy_id=self.strategy_id,
            strategy_name=self.strategy_name,
            symbol=symbol,
            timeframe=timeframe,
            signal_type=SignalType.ENTRY,
            direction=direction,
            order_type=OrderType.MARKET,
            timestamp=timestamp,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            confidence=self._confidence,
            reason=reason,
            metadata={
                "strategy_mode": self.mode.value,
                "rsi": current_rsi,
                "previous_rsi": previous_rsi,
                "atr": current_atr,
                "trade_atr": previous_atr,
                "oversold": self._oversold,
                "overbought": self._overbought,
                "stop_loss_atr": self._stop_loss_atr,
                "take_profit_atr": self._take_profit_atr,
                "reward_risk": float(reward_risk),
                "trend_filter_enabled": self._trend_filter_enabled,
                "trend_ema_period": self._trend_ema_period,
                "trend_slope_lookback": self._trend_slope_lookback,
                "trend_slope_tolerance_atr": (
                    self._trend_slope_tolerance_atr
                ),
                "trend_ema": state.trend_ema,
                "trend_ema_slope": trend_slope,
                "adx_filter_enabled": self._adx_filter_enabled,
                "adx_period": self._adx_period,
                "adx": current_adx,
                "max_adx": (
                    self._max_adx
                    if self._adx_filter_enabled
                    else None
                ),
                "cooldown_bars": self._cooldown_bars,
            },
        )

    def _trend_allows(
        self,
        *,
        direction: SignalDirection,
        state: _IndicatorState,
        reference_atr: float,
    ) -> bool:
        """Return whether EMA slope is acceptable for the direction."""

        slope = self._get_trend_slope(state)

        if slope is None:
            return False

        tolerance = (
            reference_atr * self._trend_slope_tolerance_atr
        )

        if direction is SignalDirection.LONG:
            return slope >= -tolerance

        if direction is SignalDirection.SHORT:
            return slope <= tolerance

        return False

    def _get_trend_slope(
        self,
        state: _IndicatorState,
    ) -> float | None:
        """Return the EMA change across the configured lookback."""

        required_observations = self._trend_ema_period

        required_history = (
            self._trend_slope_lookback + 1
        )

        if state.trend_observations < required_observations:
            return None

        if len(state.trend_ema_history) < required_history:
            return None

        return (
            state.trend_ema_history[-1]
            - state.trend_ema_history[0]
        )

    def _get_state(
        self,
        symbol: str,
        timeframe: Timeframe,
    ) -> _IndicatorState:
        """Get or create isolated indicator state."""

        key = (
            symbol,
            timeframe,
        )

        state = self._states.get(key)

        if state is None:
            state = _IndicatorState(
                rsi=RSI(self._rsi_period),
                atr=ATR(self._atr_period),
                adx=_ADX(self._adx_period),
            )

            self._states[key] = state

        return state

    def _update_indicators(
        self,
        state: _IndicatorState,
        high: float | Decimal,
        low: float | Decimal,
        close: float | Decimal,
    ) -> tuple[float, float | None, float | None]:
        """Update RSI, ATR, ADX, and trend EMA from one candle."""

        high_value = float(high)
        low_value = float(low)
        close_value = float(close)

        if not all(
            math.isfinite(value)
            for value in (
                high_value,
                low_value,
                close_value,
            )
        ):
            raise ValueError(
                "Candle OHLC values must be finite."
            )

        if high_value < low_value:
            raise ValueError(
                "Candle high cannot be below candle low."
            )

        rsi_value = state.rsi.update(
            close_value
        )

        atr_value = state.atr.update(
            high=high_value,
            low=low_value,
            close=close_value,
        )

        if atr_value is not None:
            atr_float = float(atr_value)

            if (
                math.isfinite(atr_float)
                and atr_float >= 0
            ):
                state.previous_atr = atr_float

        # --------------------------------------------------------------
        # ADX
        # --------------------------------------------------------------

        adx_value = state.adx.update(
            high_value,
            low_value,
            close_value,
        )

        if (
            adx_value is not None
            and math.isfinite(adx_value)
        ):
            state.latest_adx = adx_value

        # --------------------------------------------------------------
        # Trend EMA
        # --------------------------------------------------------------

        alpha = 2.0 / (
            self._trend_ema_period + 1.0
        )

        if state.trend_ema is None:
            state.trend_ema = close_value

        else:
            state.trend_ema += alpha * (
                close_value - state.trend_ema
            )

        state.trend_observations += 1
        state.bars_processed += 1

        state.trend_ema_history.append(
            state.trend_ema
        )

        max_history = self._trend_slope_lookback + 1

        if len(state.trend_ema_history) > max_history:
            del state.trend_ema_history[:-max_history]

        return (
            rsi_value,
            atr_value,
            state.latest_adx,
        )


__all__ = [
    "RSIReversalStrategy",
]