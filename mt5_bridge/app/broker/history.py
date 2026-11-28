import MetaTrader5 as mt5
from datetime import datetime

from app.broker.errors import (
    MT5ConnectionError,
    is_mt5_connection_error,
)


class HistoryBroker:

    @staticmethod
    def _raise_history_error(operation: str) -> None:
        """Raise the appropriate exception for a failed MT5 history request."""

        error = mt5.last_error()

        if is_mt5_connection_error(error):
            raise MT5ConnectionError(
                operation=operation,
                mt5_error=error,
            )

        raise RuntimeError(
            f"Failed to retrieve MT5 {operation}. "
            f"MT5 error: {error}"
        )

    # ==========================================================
    # ORDER HISTORY
    # ==========================================================

    @staticmethod
    def orders(
        start: datetime,
        end: datetime,
    ):
        result = mt5.history_orders_get(start, end)

        if result is None:
            HistoryBroker._raise_history_error("order history")

        return result

    # ==========================================================
    # DEAL HISTORY
    # ==========================================================

    @staticmethod
    def deals(
        start: datetime,
        end: datetime,
    ):
        result = mt5.history_deals_get(start, end)

        if result is None:
            HistoryBroker._raise_history_error("deal history")

        return result

    # ==========================================================
    # DEALS BY POSITION
    # ==========================================================

    @staticmethod
    def deals_by_position(
        position_id: int,
    ):
        """
        Return all historical deals belonging to a position.
        """

        result = mt5.history_deals_get(position=position_id)

        if result is None:
            HistoryBroker._raise_history_error(
                f"deals for position {position_id}"
            )

        return result