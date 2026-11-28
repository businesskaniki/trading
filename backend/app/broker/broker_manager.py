from __future__ import annotations

from datetime import datetime
from typing import Any, Awaitable

from app.broker.base import BrokerAdapter

from app.broker.exceptions import (
    BrokerConnectionError,
    BrokerDataError,
    BrokerOrderError,
    BrokerPositionError,
    BrokerSymbolError,
    MT5BridgeUnavailableError,
)

from app.schemas.execution import (
    ExecutionOrder,
    ExecutionResult,
)


class BrokerManager:
    """
    High-level broker interface used by AQE.

    BrokerManager wraps the configured BrokerAdapter and provides a
    broker-agnostic interface to the rest of the system.

    Responsibilities:
        - expose a stable broker interface;
        - delegate broker operations to the configured adapter;
        - normalize unexpected adapter failures into AQE broker
          exceptions;
        - preserve temporary MT5 connectivity failures.

    BrokerManager does NOT:
        - contain MT5-specific logic;
        - map order types;
        - interpret broker retcodes;
        - perform risk evaluation;
        - generate signals;
        - persist AQE orders;
        - manage strategies;
        - decide whether an order is permitted.

    Important:
        MT5BridgeUnavailableError is always propagated unchanged.

        Order submission is never automatically retried here because
        a timeout does not establish whether the broker received the
        order.
    """

    def __init__(
        self,
        adapter: BrokerAdapter,
    ) -> None:
        self.adapter = adapter

    # ==================================================================
    # COMMON BROKER DELEGATION
    # ==================================================================

    async def _delegate(
        self,
        operation: Awaitable[Any],
        *,
        passthrough: tuple[type[Exception], ...],
        error_type: type[Exception],
        failure_message: str,
    ) -> Any:
        """
        Execute a broker operation and normalize its failures.

        Temporary bridge failures are never converted into generic
        broker errors. This allows downstream services to recognize
        connectivity loss and handle it appropriately.
        """

        try:
            return await operation

        except MT5BridgeUnavailableError:
            raise

        except passthrough:
            raise

        except Exception as exc:
            raise error_type(
                f"{failure_message}: {exc}",
            ) from exc

    # ==================================================================
    # CONNECTION
    # ==================================================================

    async def connect(
        self,
        credentials: dict[str, Any] | None = None,
    ) -> Any:

        return await self._delegate(
            self.adapter.connect(credentials),
            passthrough=(BrokerConnectionError,),
            error_type=BrokerConnectionError,
            failure_message="Failed to connect to broker",
        )

    async def disconnect(self) -> Any:

        return await self._delegate(
            self.adapter.disconnect(),
            passthrough=(BrokerConnectionError,),
            error_type=BrokerConnectionError,
            failure_message="Failed to disconnect from broker",
        )

    async def connection_status(self) -> Any:

        return await self._delegate(
            self.adapter.connection_status(),
            passthrough=(BrokerConnectionError,),
            error_type=BrokerConnectionError,
            failure_message="Failed to retrieve broker connection status",
        )

    # ==================================================================
    # ACCOUNT
    # ==================================================================

    async def get_account(self) -> Any:

        return await self._delegate(
            self.adapter.get_account(),
            passthrough=(
                BrokerDataError,
                BrokerConnectionError,
            ),
            error_type=BrokerDataError,
            failure_message="Failed to retrieve broker account",
        )

    # ==================================================================
    # SYMBOLS / MARKET DATA
    # ==================================================================

    async def get_symbols(self) -> Any:

        return await self._delegate(
            self.adapter.get_symbols(),
            passthrough=(
                BrokerSymbolError,
                BrokerDataError,
            ),
            error_type=BrokerSymbolError,
            failure_message="Failed to retrieve broker symbols",
        )

    async def get_symbol(
        self,
        symbol: str,
    ) -> Any:

        return await self._delegate(
            self.adapter.get_symbol(symbol),
            passthrough=(
                BrokerSymbolError,
                BrokerDataError,
            ),
            error_type=BrokerSymbolError,
            failure_message=f"Failed to retrieve symbol '{symbol}'",
        )

    async def get_tick(
        self,
        symbol: str,
    ) -> Any:

        return await self._delegate(
            self.adapter.get_tick(symbol),
            passthrough=(
                BrokerSymbolError,
                BrokerDataError,
            ),
            error_type=BrokerDataError,
            failure_message=f"Failed to retrieve tick for '{symbol}'",
        )

    async def get_candles(
        self,
        symbol: str,
        timeframe: str = "M15",
        count: int = 200,
    ) -> Any:

        return await self._delegate(
            self.adapter.get_candles(
                symbol,
                timeframe=timeframe,
                count=count,
            ),
            passthrough=(
                BrokerSymbolError,
                BrokerDataError,
            ),
            error_type=BrokerDataError,
            failure_message=f"Failed to retrieve candles for '{symbol}'",
        )

    # ==================================================================
    # ORDERS
    # ==================================================================

    async def get_orders(self) -> Any:

        return await self._delegate(
            self.adapter.get_orders(),
            passthrough=(
                BrokerOrderError,
                BrokerDataError,
            ),
            error_type=BrokerOrderError,
            failure_message="Failed to retrieve broker orders",
        )

    async def place_order(
        self,
        order: ExecutionOrder,
    ) -> ExecutionResult:
        """
        Submit an execution order.

        A connectivity timeout is propagated unchanged. This method
        never retries an order whose broker outcome may be unknown.
        """

        return await self._delegate(
            self.adapter.place_order(order),
            passthrough=(BrokerOrderError,),
            error_type=BrokerOrderError,
            failure_message="Failed to place order",
        )

    async def create_pending_order(
        self,
        order: ExecutionOrder,
    ) -> ExecutionResult:

        return await self._delegate(
            self.adapter.create_pending_order(order),
            passthrough=(BrokerOrderError,),
            error_type=BrokerOrderError,
            failure_message="Failed to create pending order",
        )

    # ==================================================================
    # POSITIONS
    # ==================================================================

    async def get_positions(self) -> Any:

        return await self._delegate(
            self.adapter.get_positions(),
            passthrough=(
                BrokerPositionError,
                BrokerDataError,
            ),
            error_type=BrokerPositionError,
            failure_message="Failed to retrieve positions",
        )

    async def get_position(
        self,
        position_id: int,
    ) -> Any:

        return await self._delegate(
            self.adapter.get_position(position_id),
            passthrough=(
                BrokerPositionError,
                BrokerDataError,
            ),
            error_type=BrokerPositionError,
            failure_message=f"Failed to retrieve position {position_id}",
        )

    async def modify_position(
        self,
        position_id: int,
        sl: float | None = None,
        tp: float | None = None,
    ) -> Any:

        return await self._delegate(
            self.adapter.modify_position(
                position_id=position_id,
                sl=sl,
                tp=tp,
            ),
            passthrough=(BrokerPositionError,),
            error_type=BrokerPositionError,
            failure_message=f"Failed to modify position {position_id}",
        )

    async def close_position(
        self,
        position_id: int,
    ) -> Any:

        return await self._delegate(
            self.adapter.close_position(position_id),
            passthrough=(BrokerPositionError,),
            error_type=BrokerPositionError,
            failure_message=f"Failed to close position {position_id}",
        )

    # ==================================================================
    # HISTORY
    # ==================================================================

    async def get_order_history(
        self,
        start: datetime,
        end: datetime,
    ) -> Any:

        return await self._delegate(
            self.adapter.get_order_history(
                start=start,
                end=end,
            ),
            passthrough=(
                BrokerOrderError,
                BrokerDataError,
            ),
            error_type=BrokerDataError,
            failure_message="Failed to retrieve order history",
        )

    async def get_deal_history(
        self,
        start: datetime,
        end: datetime,
    ) -> Any:

        return await self._delegate(
            self.adapter.get_deal_history(
                start=start,
                end=end,
            ),
            passthrough=(
                BrokerOrderError,
                BrokerDataError,
            ),
            error_type=BrokerDataError,
            failure_message="Failed to retrieve broker deals",
        )

    async def get_deals_by_position(
        self,
        position_id: int,
    ) -> Any:

        return await self._delegate(
            self.adapter.get_deals_by_position(position_id),
            passthrough=(
                BrokerOrderError,
                BrokerDataError,
            ),
            error_type=BrokerDataError,
            failure_message=f"Failed to retrieve deals for position {position_id}",
        )
