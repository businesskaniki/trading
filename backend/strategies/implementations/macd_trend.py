"""MACD trend-following strategy with ATR-based risk management."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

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
from strategies.indicators import ATR, MACD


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

        if not all(math.isfinite(value) for value in (high, low, close)):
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

        plus_dm = up_move if up_move > down_move and up_move > 0 else 0.0

        minus_dm = down_move if down_move > up_move and down_move > 0 else 0.0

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

        # Initial Wilder sums.
        if self._count <= period:
            self._tr += true_range
            self._plus_dm += plus_dm
            self._minus_dm += minus_dm

            if self._count < period:
                return None

        # Subsequent Wilder smoothing.
        else:
            self._tr = self._tr - self._tr / period + true_range

            self._plus_dm = self._plus_dm - self._plus_dm / period + plus_dm

            self._minus_dm = self._minus_dm - self._minus_dm / period + minus_dm

        if self._tr <= 0:
            dx = 0.0
        else:
            plus_di = 100.0 * self._plus_dm / self._tr
            minus_di = 100.0 * self._minus_dm / self._tr

            di_total = plus_di + minus_di

            dx = 100.0 * abs(plus_di - minus_di) / di_total if di_total > 0 else 0.0

        if self._adx is None:
            self._dx_values.append(dx)

            if len(self._dx_values) < period:
                return None

            self._adx = sum(self._dx_values) / period
            self._dx_values.clear()

        else:
            self._adx = (self._adx * (period - 1) + dx) / period

        return self._adx


@dataclass
class _IndicatorState:
    """Indicator and candle state for one symbol/timeframe pair."""

    macd: MACD
    atr: ATR
    adx: _ADX

    previous_macd: float | None = None
    previous_signal: float | None = None
    latest_atr: float | None = None
    latest_adx: float | None = None

    trend_ema: float | None = None
    trend_ema_history: list[float] = field(default_factory=list)

    last_candle_time: datetime | None = None
    last_signal_timestamp: datetime | None = None


@register_strategy("macd_trend")
class MACDTrendStrategy(BaseStrategy):
    """MACD trend-following strategy with market-condition filters.

    Long entries occur when MACD crosses above its signal line.

    Short entries occur when MACD crosses below its signal line.

    Additional entry conditions:

        - ADX must meet the configured minimum trend strength.
        - Long entries require price above a rising trend EMA.
        - Short entries require price below a falling trend EMA.

    Stop-loss and take-profit distances use ATR from the previous
    completed candle. Historical initialization is mode-aware so that
    replay does not load candles from outside its chronological feed.
    """

    definition = StrategyDefinition(
        name="macd_trend",
        version="1.2.0",
        description=(
            "MACD trend-following strategy with Wilder ADX "
            "trend-strength filtering, EMA directional confirmation, "
            "and ATR-based stop-loss and take-profit."
        ),
        author="AQE",
        tags=(
            "trend",
            "macd",
            "adx",
            "ema",
            "atr",
            "crossover",
            "market-regime",
        ),
    )

    DEFAULT_PARAMETERS = {
        "fast_period": 12,
        "slow_period": 26,
        "signal_period": 9,
        "atr_period": 14,
        "stop_loss_atr": 1.5,
        "take_profit_atr": 3.0,
        "confidence": 0.70,
        "adx_period": 14,
        "min_adx": 18.0,
        "trend_ema_period": 50,
        "slope_lookback": 5,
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

        configured_parameters = config.parameters or {}

        unknown = set(configured_parameters) - set(self.DEFAULT_PARAMETERS)

        if unknown:
            raise ValueError(f"Unknown macd_trend parameters: {sorted(unknown)}")

        parameters = {
            **self.DEFAULT_PARAMETERS,
            **configured_parameters,
        }

        self._fast_period = int(parameters["fast_period"])
        self._slow_period = int(parameters["slow_period"])
        self._signal_period = int(parameters["signal_period"])
        self._atr_period = int(parameters["atr_period"])

        self._stop_loss_atr = float(parameters["stop_loss_atr"])
        self._take_profit_atr = float(parameters["take_profit_atr"])
        self._confidence = float(parameters["confidence"])

        self._adx_period = int(parameters["adx_period"])
        self._min_adx = float(parameters["min_adx"])
        self._trend_ema_period = int(parameters["trend_ema_period"])
        self._slope_lookback = int(parameters["slope_lookback"])

        if self._fast_period <= 0:
            raise ValueError("fast_period must be greater than zero.")

        if self._slow_period <= 0:
            raise ValueError("slow_period must be greater than zero.")

        if self._signal_period <= 0:
            raise ValueError("signal_period must be greater than zero.")

        if self._atr_period <= 0:
            raise ValueError("atr_period must be greater than zero.")

        if self._fast_period >= self._slow_period:
            raise ValueError("fast_period must be smaller than slow_period.")

        if self._adx_period <= 0:
            raise ValueError("adx_period must be greater than zero.")

        if self._trend_ema_period <= 0:
            raise ValueError("trend_ema_period must be greater than zero.")

        if self._slope_lookback <= 0:
            raise ValueError("slope_lookback must be greater than zero.")

        finite_parameters = {
            "stop_loss_atr": self._stop_loss_atr,
            "take_profit_atr": self._take_profit_atr,
            "confidence": self._confidence,
            "min_adx": self._min_adx,
        }

        for name, value in finite_parameters.items():
            if not math.isfinite(value):
                raise ValueError(f"{name} must be finite.")

        if self._stop_loss_atr <= 0:
            raise ValueError("stop_loss_atr must be greater than zero.")

        if self._take_profit_atr <= 0:
            raise ValueError("take_profit_atr must be greater than zero.")

        if not 0.0 <= self._confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1.")

        if not 0 < self._min_adx <= 100:
            raise ValueError(
                "min_adx must be greater than zero and no greater than 100."
            )

        self._states: dict[
            tuple[str, Timeframe],
            _IndicatorState,
        ] = {}

    def _mode_name(self) -> str:
        """Resolve the configured strategy/runtime mode defensively."""

        mode = getattr(self.config, "mode", None)

        if mode is None:
            mode = getattr(self.context, "mode", None)

        if mode is None:
            # Prefer historical-safe behavior when the mode is unknown.
            return "BACKTEST"

        value = getattr(mode, "value", mode)

        return str(value).strip().upper().rsplit(".", 1)[-1]

    def _is_historical_mode(self) -> bool:
        """Return whether initialization must respect a historical timeline."""

        return self._mode_name() in {"BACKTEST", "REPLAY"}

    async def on_initialize(self) -> None:
        """Initialize indicator state without violating simulation chronology."""

        self._states.clear()
        mode = self._mode_name()

        for symbol in self.symbols:
            for timeframe_name in self.timeframes:
                timeframe = Timeframe(str(timeframe_name).strip().upper())

                state = self._get_state(
                    symbol,
                    timeframe,
                )

                # Replay must warm up from its own chronological candle feed.
                if mode == "REPLAY":
                    continue

                # In BACKTEST mode, the configured market-data view must
                # expose only candles strictly before the test start.
                candles = await self.context.get_candles(
                    symbol=symbol,
                    timeframe=timeframe.value,
                    count=self._warmup_count(),
                )

                for candle in sorted(
                    candles,
                    key=lambda item: item.datetime,
                ):
                    if (
                        state.last_candle_time is not None
                        and candle.datetime <= state.last_candle_time
                    ):
                        continue

                    macd_value, _ = self._update_indicators(
                        state,
                        candle.high,
                        candle.low,
                        candle.close,
                    )

                    state.last_candle_time = candle.datetime

                    if self._macd_value_is_valid(macd_value):
                        state.previous_macd = float(macd_value.macd)

                        state.previous_signal = float(macd_value.signal)

    async def on_start(self) -> None:
        """Start the strategy."""

        return None

    async def on_stop(self) -> None:
        """Stop the strategy."""

        return None

    async def on_shutdown(self) -> None:
        """Release per-symbol indicator state."""

        self._states.clear()

    async def on_candle(
        self,
        candle: MarketCandle,
    ) -> TradingSignal | None:
        """Process a completed candle and optionally emit a crossover signal."""

        symbol = candle.symbol

        timeframe = Timeframe(str(candle.timeframe).strip().upper())

        timestamp = candle.datetime

        state = self._get_state(
            symbol,
            timeframe,
        )

        # Duplicate or out-of-order candles must not advance indicators.
        if state.last_candle_time is not None and timestamp <= state.last_candle_time:
            return None

        state.last_candle_time = timestamp

        # Capture previous values before processing this candle.
        # ATR used for trade construction remains from the preceding candle.
        previous_macd = state.previous_macd
        previous_signal = state.previous_signal
        atr_before = state.latest_atr

        macd_value, current_atr = self._update_indicators(
            state,
            candle.high,
            candle.low,
            candle.close,
        )

        if not self._macd_value_is_valid(macd_value):
            return None

        current_macd = float(macd_value.macd)
        current_signal = float(macd_value.signal)

        # Advance the MACD baseline on every valid MACD candle.
        state.previous_macd = current_macd
        state.previous_signal = current_signal

        # The first valid MACD value establishes a baseline.
        if previous_macd is None or previous_signal is None:
            return None

        # Use ATR from the previous completed candle.
        if atr_before is None or not math.isfinite(atr_before) or atr_before <= 0:
            return None

        if (
            current_atr is None
            or not math.isfinite(float(current_atr))
            or float(current_atr) <= 0
        ):
            return None

        if state.last_signal_timestamp == timestamp:
            return None

        # --------------------------------------------------------------
        # MACD crossover detection
        # --------------------------------------------------------------

        direction: SignalDirection | None = None
        reason: str | None = None

        if previous_macd <= previous_signal and current_macd > current_signal:
            direction = SignalDirection.LONG
            reason = "MACD crossed above the signal line"

        elif previous_macd >= previous_signal and current_macd < current_signal:
            direction = SignalDirection.SHORT
            reason = "MACD crossed below the signal line"

        if direction is None:
            return None

        # --------------------------------------------------------------
        # ADX trend-strength filter
        # --------------------------------------------------------------

        current_adx = state.latest_adx

        if (
            current_adx is None
            or not math.isfinite(current_adx)
            or current_adx < self._min_adx
        ):
            return None

        # --------------------------------------------------------------
        # EMA trend confirmation
        # --------------------------------------------------------------

        current_trend_ema = state.trend_ema

        required_history = self._slope_lookback + 1

        if (
            current_trend_ema is None
            or not math.isfinite(current_trend_ema)
            or len(state.trend_ema_history) < required_history
        ):
            return None

        reference_trend_ema = state.trend_ema_history[-(self._slope_lookback + 1)]

        trend_ema_slope = (
            current_trend_ema - reference_trend_ema
        ) / self._slope_lookback

        if not math.isfinite(trend_ema_slope):
            return None

        candle_close = float(candle.close)

        if direction is SignalDirection.LONG:
            # Longs require price above a rising EMA.
            if candle_close <= current_trend_ema or trend_ema_slope <= 0:
                return None

            reason = (
                f"{reason}; ADX={current_adx:.2f}, " "price above rising trend EMA."
            )

        else:
            # Shorts require price below a falling EMA.
            if candle_close >= current_trend_ema or trend_ema_slope >= 0:
                return None

            reason = (
                f"{reason}; ADX={current_adx:.2f}, " "price below falling trend EMA."
            )

        # --------------------------------------------------------------
        # ATR-based risk calculations
        # --------------------------------------------------------------

        entry_price = Decimal(str(candle.close))
        atr = Decimal(str(atr_before))

        stop_distance = atr * Decimal(str(self._stop_loss_atr))

        target_distance = atr * Decimal(str(self._take_profit_atr))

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

        if not all(
            value.is_finite()
            for value in (
                entry_price,
                stop_loss,
                take_profit,
            )
        ):
            return None

        reward_distance = abs(take_profit - entry_price)

        risk_distance = abs(entry_price - stop_loss)

        if risk_distance <= 0:
            return None

        reward_risk = reward_distance / risk_distance

        state.last_signal_timestamp = timestamp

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
                "macd": current_macd,
                "signal": current_signal,
                "histogram": float(macd_value.histogram),
                "previous_macd": previous_macd,
                "previous_signal": previous_signal,
                "atr": float(current_atr),
                "trade_atr": atr_before,
                "fast_period": self._fast_period,
                "slow_period": self._slow_period,
                "signal_period": self._signal_period,
                "stop_loss_atr": self._stop_loss_atr,
                "take_profit_atr": self._take_profit_atr,
                "reward_risk": float(reward_risk),
                "adx_period": self._adx_period,
                "adx": current_adx,
                "min_adx": self._min_adx,
                "trend_ema_period": self._trend_ema_period,
                "trend_ema": current_trend_ema,
                "slope_lookback": self._slope_lookback,
                "trend_ema_slope": trend_ema_slope,
                "trend_direction_confirmed": True,
            },
        )

    def _get_state(
        self,
        symbol: str,
        timeframe: Timeframe,
    ) -> _IndicatorState:
        """Get or create isolated state for one symbol/timeframe pair."""

        key = (
            symbol,
            timeframe,
        )

        state = self._states.get(key)

        if state is None:
            state = _IndicatorState(
                macd=MACD(
                    fast_period=self._fast_period,
                    slow_period=self._slow_period,
                    signal_period=self._signal_period,
                ),
                atr=ATR(self._atr_period),
                adx=_ADX(self._adx_period),
            )

            self._states[key] = state

        return state

    @staticmethod
    def _macd_value_is_valid(value: Any) -> bool:
        """Return True only if MACD, signal, and histogram are finite."""

        if value is None:
            return False

        try:
            values = (
                float(value.macd),
                float(value.signal),
                float(value.histogram),
            )

        except (AttributeError, TypeError, ValueError):
            return False

        return all(math.isfinite(item) for item in values)

    def _update_indicators(
        self,
        state: _IndicatorState,
        high: float | Decimal,
        low: float | Decimal,
        close: float | Decimal,
    ) -> tuple[Any, float | None]:
        """Update MACD, ATR, ADX, and trend EMA."""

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
            raise ValueError("Candle OHLC values must be finite.")

        if high_value < low_value:
            raise ValueError("Candle high cannot be below candle low.")

        # --------------------------------------------------------------
        # MACD
        # --------------------------------------------------------------

        macd_value = state.macd.update(close_value)

        # --------------------------------------------------------------
        # ATR
        # --------------------------------------------------------------

        atr_value = state.atr.update(
            high=high_value,
            low=low_value,
            close=close_value,
        )

        if atr_value is not None:
            atr_float = float(atr_value)

            if math.isfinite(atr_float) and atr_float >= 0:
                state.latest_atr = atr_float

        # --------------------------------------------------------------
        # ADX
        # --------------------------------------------------------------

        adx_value = state.adx.update(
            high_value,
            low_value,
            close_value,
        )

        if adx_value is not None and math.isfinite(adx_value):
            state.latest_adx = adx_value

        # --------------------------------------------------------------
        # Trend EMA
        # --------------------------------------------------------------

        if state.trend_ema is None:
            state.trend_ema = close_value

        else:
            trend_alpha = 2.0 / (self._trend_ema_period + 1.0)

            state.trend_ema = close_value * trend_alpha + state.trend_ema * (
                1.0 - trend_alpha
            )

        state.trend_ema_history.append(state.trend_ema)

        max_history = self._slope_lookback + 1

        if len(state.trend_ema_history) > max_history:
            del state.trend_ema_history[:-max_history]

        return macd_value, state.latest_atr

    def _warmup_count(self) -> int:
        """Return sufficient history for all strategy indicators."""

        return max(
            self._slow_period * 3,
            self._signal_period * 3,
            self._atr_period * 3,
            self._adx_period * 4,
            self._trend_ema_period * 3,
            self._trend_ema_period + self._slope_lookback + 1,
            100,
        )


__all__ = ["MACDTrendStrategy"]
