
"""Shared exceptions for MetaTrader 5 broker operations."""

from typing import Any


MT5_CONNECTION_ERROR_CODES = frozenset({
    -10001,  # IPC send failure
    -10002,  # IPC receive failure
    -10003,  # IPC initialization failure
    -10004,  # No IPC connection
    -10005,  # IPC timeout
})

MT5_CONNECTION_ERROR_INDICATORS = (
    "no ipc connection",
    "ipc connection",
    "ipc timeout",
    "ipc send",
    "ipc receive",
    "ipc initialization",
    "internal fail connect",
    "internal fail send",
    "internal fail receive",
    "internal fail timeout",
)


def is_mt5_connection_error(error: Any) -> bool:
    """
    Identify MT5 IPC and terminal communication failures.

    Supports:
        - MT5 error tuples.
        - Lists containing MT5 error codes.
        - Exception instances.
        - String representations of MT5 errors.
    """

    if isinstance(error, (tuple, list)) and error:
        try:
            code = int(error[0])
            if code in MT5_CONNECTION_ERROR_CODES:
                return True
        except (TypeError, ValueError, OverflowError):
            pass

    message = str(error).casefold()

    if any(
        indicator in message
        for indicator in MT5_CONNECTION_ERROR_INDICATORS
    ):
        return True

    return any(
        str(code) in message
        for code in MT5_CONNECTION_ERROR_CODES
    )


class MT5ConnectionError(RuntimeError):
    """Raised when an MT5 operation fails because terminal IPC is unavailable."""

    def __init__(
        self,
        operation: str,
        mt5_error: Any = None,
    ) -> None:
        self.operation = operation
        self.mt5_error = mt5_error

        super().__init__(
            f"MT5 connection unavailable during {operation}. "
            f"MT5 error: {mt5_error!r}"
        )
