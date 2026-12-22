"""EMA trend-following strategy for the AQE Strategy Engine."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.market_data.models import MarketCandle

from ..core.base import (
    BaseStrategy,
    StrategyConfig,
    StrategyDefinition,
)
from ..core.enums import (
    OrderType,
    SignalDirection,
    SignalType,
    Timeframe,
)
from ..core.exceptions import StrategyConfigurationError
from ..core.registry import register_strategy
from ..core.signal import TradingSignal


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


@dataclass(slots=True)
class _IndicatorState:
    """Indicator state for one symbol/timeframe pair."""

    previous_ema_fast: float | None = None
    previous_ema_slow: float | None = None

    ema_fast: float | None = None
    ema_slow: float | None = None

    atr: float | None = None
    previous_atr: float | None = None
    previous_close: float | None = None

    adx: _ADX | None = None
    latest_adx: float | None = None

    slow_ema_history: list[float] = field(default_factory=list)

    initialized: bool = False


@register_strategy("ema_trend")
class EMATrendStrategy(BaseStrategy):
    """
    EMA crossover trend-following strategy with market-condition filters.

    LONG:
        previous EMA fast <= previous EMA slow
        current EMA fast > current EMA slow
        current close > current EMA slow
        ADX >= minimum ADX
        slow EMA slope is positive over the configured lookback

    SHORT:
        previous EMA fast >= previous EMA slow
        current EMA fast < current EMA slow
        current close < current EMA slow
        ADX >= minimum ADX
        slow EMA slope is negative over the configured lookback

    Risk levels use ATR from the preceding completed candle:

        LONG:
            stop_loss   = entry - previous_ATR * stop_loss_atr
            take_profit = entry + previous_ATR * take_profit_atr

        SHORT:
            stop_loss   = entry + previous_ATR * stop_loss_atr
            take_profit = entry - previous_ATR * take_profit_atr

    The strategy generates trading intent only. Risk approval,
    position sizing, and order execution are handled downstream.
    """

    definition = StrategyDefinition(
        name="ema_trend",
        version="1.2.0",
        description=(
            "EMA crossover trend-following strategy with "
            "Wilder ADX trend-strength filtering, directional "
            "slow-EMA slope confirmation, and ATR-based exits."
        ),
        author="AQE",
        tags=(
            "trend",
            "ema",
            "adx",
            "atr",
            "crossover",
            "market-regime",
        ),
    )

    DEFAULT_FAST_PERIOD = 20
    DEFAULT_SLOW_PERIOD = 50
    DEFAULT_ATR_PERIOD = 14
    DEFAULT_STOP_LOSS_ATR = 1.5
    DEFAULT_TAKE_PROFIT_ATR = 3.0
    DEFAULT_CONFIDENCE = 0.70

    DEFAULT_ADX_PERIOD = 14
    DEFAULT_MIN_ADX = 20.0
    DEFAULT_SLOPE_LOOKBACK = 5

    def __init__(
        self,
        config: StrategyConfig,
        context,
    ) -> None:
        """Create the EMA trend strategy."""

        super().__init__(
            config=config,
            context=context,
        )

        self.fast_period = self._positive_int_parameter(
            "fast_period",
            self.DEFAULT_FAST_PERIOD,
        )

        self.slow_period = self._positive_int_parameter(
            "slow_period",
            self.DEFAULT_SLOW_PERIOD,
        )

        self.atr_period = self._positive_int_parameter(
            "atr_period",
            self.DEFAULT_ATR_PERIOD,
        )

        self.stop_loss_atr = self._positive_float_parameter(
            "stop_loss_atr",
            self.DEFAULT_STOP_LOSS_ATR,
        )

        self.take_profit_atr = self._positive_float_parameter(
            "take_profit_atr",
            self.DEFAULT_TAKE_PROFIT_ATR,
        )

        self.confidence = self._confidence_parameter(
            "confidence",
            self.DEFAULT_CONFIDENCE,
        )

        self.adx_period = self._positive_int_parameter(
            "adx_period",
            self.DEFAULT_ADX_PERIOD,
        )

        self.min_adx = self._positive_float_parameter(
            "min_adx",
            self.DEFAULT_MIN_ADX,
        )

        self.slope_lookback = self._positive_int_parameter(
            "slope_lookback",
            self.DEFAULT_SLOPE_LOOKBACK,
        )

        if self.fast_period >= self.slow_period:
            raise StrategyConfigurationError(
                "fast_period must be smaller than slow_period."
            )

        if not math.isfinite(self.min_adx) or self.min_adx > 100:
            raise StrategyConfigurationError(
                "min_adx must be finite and no greater than 100."
            )

        self._states: dict[
            tuple[str, str],
            _IndicatorState,
        ] = {}

        self._last_signal_candle: dict[
            tuple[str, str],
            int,
        ] = {}

    async def on_initialize(self) -> None:
        """
        Warm up indicator state from historical market data.

        Historical data is accessed only through StrategyContext.
        """

        for symbol in self.symbols:
            for timeframe in self.timeframes:
                if timeframe == "TICK":
                    continue

                await self._warm_up(
                    symbol=symbol,
                    timeframe=timeframe,
                )

    async def on_start(self) -> None:
        """Start the strategy."""

        return None

    async def on_stop(self) -> None:
        """Clear runtime indicator state."""

        self._states.clear()
        self._last_signal_candle.clear()

    async def on_shutdown(self) -> None:
        """Release strategy state."""

        self._states.clear()
        self._last_signal_candle.clear()

    async def on_candle(
        self,
        candle: MarketCandle,
    ) -> TradingSignal | None:
        """Process one normalized market candle."""

        if not self.supports_candle(
            symbol=candle.symbol,
            timeframe=candle.timeframe,
        ):
            return None

        timeframe = str(candle.timeframe).strip().upper()

        if timeframe == "TICK":
            return None

        key = (
            candle.symbol,
            timeframe,
        )

        state = self._states.setdefault(
            key,
            _IndicatorState(),
        )

        candle_open = float(candle.open)
        candle_high = float(candle.high)
        candle_low = float(candle.low)
        candle_close = float(candle.close)

        if candle_open <= 0:
            return None

        if candle_high <= 0 or candle_low <= 0:
            return None

        if candle_close <= 0:
            return None

        if candle_high < candle_low:
            return None

        # Capture the previous completed indicator state BEFORE
        # processing the current candle.
        previous_ema_fast = state.ema_fast
        previous_ema_slow = state.ema_slow
        previous_atr = state.atr

        self._update_indicators(
            state=state,
            high=candle_high,
            low=candle_low,
            close=candle_close,
        )

        if (
            previous_ema_fast is None
            or previous_ema_slow is None
            or state.ema_fast is None
            or state.ema_slow is None
        ):
            return None

        # The trade must use ATR from the previous completed candle.
        if previous_atr is None or previous_atr <= 0:
            return None

        # Do not generate signals until all indicators have enough
        # historical data to produce valid readings.
        if not state.initialized:
            indicators_ready = (
                state.latest_adx is not None
                and math.isfinite(state.latest_adx)
                and len(state.slow_ema_history) > self.slope_lookback
            )

            if not indicators_ready:
                return None

            # Avoid generating an artificial crossover on the first
            # candle after the indicator warm-up becomes complete.
            state.initialized = True
            return None

        direction = self._detect_crossover(
            previous_ema_fast=previous_ema_fast,
            previous_ema_slow=previous_ema_slow,
            current_ema_fast=state.ema_fast,
            current_ema_slow=state.ema_slow,
            close=candle_close,
        )

        if direction is None:
            return None

        # --------------------------------------------------------------
        # ADX trend-strength filter
        # --------------------------------------------------------------

        current_adx = state.latest_adx

        if (
            current_adx is None
            or not math.isfinite(current_adx)
            or current_adx < self.min_adx
        ):
            return None

        # --------------------------------------------------------------
        # Directional slow EMA slope confirmation
        # --------------------------------------------------------------

        required_history = self.slope_lookback + 1

        if len(state.slow_ema_history) < required_history:
            return None

        reference_slow_ema = state.slow_ema_history[-(self.slope_lookback + 1)]

        # Average slow EMA movement per candle over the lookback.
        slow_ema_slope = (state.ema_slow - reference_slow_ema) / self.slope_lookback

        if not math.isfinite(slow_ema_slope):
            return None

        if direction is SignalDirection.LONG and slow_ema_slope <= 0:
            return None

        if direction is SignalDirection.SHORT and slow_ema_slope >= 0:
            return None

        candle_timestamp = int(candle.timestamp)

        if self._last_signal_candle.get(key) == candle_timestamp:
            return None

        signal = self._build_signal(
            candle=candle,
            direction=direction,
            atr=previous_atr,
            adx=current_adx,
            slow_ema_slope=slow_ema_slope,
        )

        self._last_signal_candle[key] = candle_timestamp

        return signal

    async def _warm_up(
        self,
        *,
        symbol: str,
        timeframe: str,
    ) -> None:
        """Load historical candles and initialize indicators."""

        candles = await self.context.get_candles(
            symbol=symbol,
            timeframe=timeframe,
            count=self._warmup_count(),
        )

        if not candles:
            return

        ordered_candles = sorted(
            candles,
            key=lambda candle: candle.timestamp,
        )

        state = _IndicatorState()

        for candle in ordered_candles:
            high = float(candle.high)
            low = float(candle.low)
            close = float(candle.close)

            if high <= 0 or low <= 0 or close <= 0:
                continue

            if high < low:
                continue

            self._update_indicators(
                state=state,
                high=high,
                low=low,
                close=close,
            )

        if (
            state.ema_fast is not None
            and state.ema_slow is not None
            and state.atr is not None
            and state.latest_adx is not None
            and math.isfinite(state.latest_adx)
            and len(state.slow_ema_history) > self.slope_lookback
        ):
            state.initialized = True

        self._states[
            (
                symbol,
                timeframe.upper(),
            )
        ] = state

    def _update_indicators(
        self,
        *,
        state: _IndicatorState,
        high: float,
        low: float,
        close: float,
    ) -> None:
        """Update EMA, ATR, ADX, and slope history."""

        previous_close = state.previous_close

        if previous_close is None:
            true_range = high - low
        else:
            true_range = max(
                high - low,
                abs(high - previous_close),
                abs(low - previous_close),
            )

        # --------------------------------------------------------------
        # Fast EMA
        # --------------------------------------------------------------

        if state.ema_fast is None:
            state.ema_fast = close
        else:
            fast_alpha = 2.0 / (self.fast_period + 1.0)

            state.ema_fast = close * fast_alpha + state.ema_fast * (1.0 - fast_alpha)

        # --------------------------------------------------------------
        # Slow EMA
        # --------------------------------------------------------------

        if state.ema_slow is None:
            state.ema_slow = close
        else:
            slow_alpha = 2.0 / (self.slow_period + 1.0)

            state.ema_slow = close * slow_alpha + state.ema_slow * (1.0 - slow_alpha)

        # --------------------------------------------------------------
        # ATR
        # --------------------------------------------------------------

        if state.atr is None:
            state.atr = true_range
        else:
            atr_alpha = 1.0 / self.atr_period

            state.atr = state.atr * (1.0 - atr_alpha) + true_range * atr_alpha

        # --------------------------------------------------------------
        # ADX
        # --------------------------------------------------------------

        if state.adx is None:
            state.adx = _ADX(self.adx_period)

        adx_value = state.adx.update(
            high,
            low,
            close,
        )

        if adx_value is not None and math.isfinite(adx_value):
            state.latest_adx = adx_value

        # --------------------------------------------------------------
        # Slow EMA slope history
        # --------------------------------------------------------------

        if state.ema_slow is not None:
            state.slow_ema_history.append(state.ema_slow)

            max_history = self.slope_lookback + 1

            if len(state.slow_ema_history) > max_history:
                del state.slow_ema_history[:-max_history]

        state.previous_close = close

    @staticmethod
    def _detect_crossover(
        *,
        previous_ema_fast: float,
        previous_ema_slow: float,
        current_ema_fast: float,
        current_ema_slow: float,
        close: float,
    ) -> SignalDirection | None:
        """Detect a confirmed bullish or bearish EMA crossover."""

        bullish_cross = (
            previous_ema_fast <= previous_ema_slow
            and current_ema_fast > current_ema_slow
        )

        if bullish_cross and close > current_ema_slow:
            return SignalDirection.LONG

        bearish_cross = (
            previous_ema_fast >= previous_ema_slow
            and current_ema_fast < current_ema_slow
        )

        if bearish_cross and close < current_ema_slow:
            return SignalDirection.SHORT

        return None

    def _build_signal(
        self,
        *,
        candle: MarketCandle,
        direction: SignalDirection,
        atr: float,
        adx: float,
        slow_ema_slope: float,
    ) -> TradingSignal:
        """Create the normalized AQE trading signal."""

        entry_price = float(candle.close)

        stop_distance = atr * self.stop_loss_atr

        take_profit_distance = atr * self.take_profit_atr

        if stop_distance <= 0 or take_profit_distance <= 0:
            raise StrategyConfigurationError(
                "ATR-derived risk distances must be greater than zero."
            )

        if direction is SignalDirection.LONG:
            stop_loss = entry_price - stop_distance

            take_profit = entry_price + take_profit_distance

            reason = (
                f"Bullish EMA crossover on "
                f"{candle.symbol} {candle.timeframe}; "
                f"ADX {adx:.2f} and positive slow EMA slope."
            )

        else:
            stop_loss = entry_price + stop_distance

            take_profit = entry_price - take_profit_distance

            reason = (
                f"Bearish EMA crossover on "
                f"{candle.symbol} {candle.timeframe}; "
                f"ADX {adx:.2f} and negative slow EMA slope."
            )

        reward_risk = take_profit_distance / stop_distance

        return TradingSignal(
            strategy_id=self.strategy_id,
            strategy_name=self.strategy_name,
            symbol=candle.symbol,
            timeframe=Timeframe(str(candle.timeframe).strip().upper()),
            signal_type=SignalType.ENTRY,
            direction=direction,
            order_type=OrderType.MARKET,
            timestamp=candle.datetime,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            confidence=self.confidence,
            reason=reason,
            metadata={
                "strategy_mode": self.mode.value,
                "fast_period": self.fast_period,
                "slow_period": self.slow_period,
                "atr_period": self.atr_period,
                "atr": atr,
                "stop_loss_atr": self.stop_loss_atr,
                "take_profit_atr": self.take_profit_atr,
                "reward_risk": reward_risk,
                "adx_period": self.adx_period,
                "adx": adx,
                "min_adx": self.min_adx,
                "slope_lookback": self.slope_lookback,
                "slow_ema_slope": slow_ema_slope,
                "trend_direction_confirmed": True,
            },
        )

    def _warmup_count(self) -> int:
        """Return the historical candle count required for warm-up."""

        return max(
            self.slow_period * 3,
            self.atr_period * 3,
            self.adx_period * 4,
            self.slow_period + self.slope_lookback + 1,
            100,
        )

    def _positive_int_parameter(
        self,
        name: str,
        default: int,
    ) -> int:
        """Read a positive integer strategy parameter."""

        value = self.context.parameter(
            name,
            default,
        )

        try:
            value = int(value)

        except (TypeError, ValueError) as exc:
            raise StrategyConfigurationError(
                f"Strategy parameter '{name}' must be an integer."
            ) from exc

        if value <= 0:
            raise StrategyConfigurationError(
                f"Strategy parameter '{name}' must be greater than zero."
            )

        return value

    def _positive_float_parameter(
        self,
        name: str,
        default: float,
    ) -> float:
        """Read a positive floating-point strategy parameter."""

        value = self.context.parameter(
            name,
            default,
        )

        try:
            value = float(value)

        except (TypeError, ValueError) as exc:
            raise StrategyConfigurationError(
                f"Strategy parameter '{name}' must be numeric."
            ) from exc

        if value <= 0:
            raise StrategyConfigurationError(
                f"Strategy parameter '{name}' must be greater than zero."
            )

        return value

    def _confidence_parameter(
        self,
        name: str,
        default: float,
    ) -> float:
        """Read and validate signal confidence."""

        value = self.context.parameter(
            name,
            default,
        )

        try:
            value = float(value)

        except (TypeError, ValueError) as exc:
            raise StrategyConfigurationError(
                f"Strategy parameter '{name}' must be numeric."
            ) from exc

        if not 0.0 <= value <= 1.0:
            raise StrategyConfigurationError(
                f"Strategy parameter '{name}' must be between 0 and 1."
            )

        return value


__all__ = [
    "EMATrendStrategy",
]
