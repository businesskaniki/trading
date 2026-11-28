from __future__ import annotations

from typing import Any

import MetaTrader5 as mt5

from app.broker.errors import (
    MT5ConnectionError,
    is_mt5_connection_error,
)


class OrderBroker:
    """
    Low-level MetaTrader 5 order broker.

    Responsibilities:
        - Call the MT5 Python API.
        - Return raw MT5 results.
        - Expose basic MT5 order/account error information.
        - Expose symbol information required by the order service.

    Business rules and order lifecycle management belong to OrderService.
    """

    @staticmethod
    def _raise_if_connection_error(operation: str) -> None:
        """
        Raise MT5ConnectionError only for terminal IPC failures.

        Other MT5 errors retain their existing return-value behaviour.
        """

        error = mt5.last_error()

        if is_mt5_connection_error(error):
            raise MT5ConnectionError(
                operation=operation,
                mt5_error=error,
            )

    @staticmethod
    def send(
        request: dict[str, Any],
    ) -> Any:
        """Submit an MT5 trade request."""

        result = mt5.order_send(request)

        if result is None:
            OrderBroker._raise_if_connection_error("order submission")

        return result

    @staticmethod
    def check(
        request: dict[str, Any],
    ) -> Any:
        """Validate an MT5 trade request without submitting it."""

        result = mt5.order_check(request)

        if result is None:
            OrderBroker._raise_if_connection_error("order validation")

        return result

    @staticmethod
    def orders() -> Any:
        """Retrieve all currently active/pending MT5 orders."""

        result = mt5.orders_get()

        if result is None:
            OrderBroker._raise_if_connection_error("active order retrieval")

        return result

    @staticmethod
    def order(
        ticket: int,
    ) -> Any:
        """Retrieve an active/pending MT5 order by broker order ticket."""

        result = mt5.orders_get(ticket=ticket)

        if result is None:
            OrderBroker._raise_if_connection_error(
                f"order retrieval for ticket {ticket}"
            )

        return result

    @staticmethod
    def symbol_info(
        symbol: str,
    ) -> Any:
        """Retrieve MT5 symbol metadata."""

        result = mt5.symbol_info(symbol)

        if result is None:
            OrderBroker._raise_if_connection_error(
                f"symbol information retrieval for {symbol}"
            )

        return result

    @staticmethod
    def symbol_info_tick(
        symbol: str,
    ) -> Any:
        """Retrieve the latest MT5 Bid/Ask tick for a symbol."""

        result = mt5.symbol_info_tick(symbol)

        if result is None:
            OrderBroker._raise_if_connection_error(f"tick retrieval for {symbol}")

        return result

    @staticmethod
    def symbol_select(
        symbol: str,
        select: bool = True,
    ) -> bool:
        """
        Enable or disable a symbol in the MT5 terminal's
        Market Watch.
        """

        result = mt5.symbol_select(
            symbol,
            select,
        )

        if not result:
            OrderBroker._raise_if_connection_error(f"symbol selection for {symbol}")

        return bool(result)

    @staticmethod
    def last_error() -> Any:
        """Return the latest MT5 terminal error."""
        return mt5.last_error()

    def pending(
        self,
        symbol: str,
        volume: float,
        order_type: int,
        price: float,
        sl: float | None = None,
        tp: float | None = None,
        deviation: int = 20,
        magic: int = 0,
        comment: str = "",
    ) -> Any:
        """
        Submit a pending-order request to MT5.

        Pending orders use ORDER_FILLING_RETURN according to
        the MT5 execution model.
        """

        order_filling_return = getattr(
            mt5,
            "ORDER_FILLING_RETURN",
            2,
        )

        request: dict[str, Any] = {
            "action": mt5.TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": volume,
            "type": order_type,
            "price": price,
            "deviation": deviation,
            "magic": magic,
            "comment": str(comment)[:31],
            "type_filling": order_filling_return,
        }

        if sl is not None:
            request["sl"] = sl

        if tp is not None:
            request["tp"] = tp

        return self.send(request)
