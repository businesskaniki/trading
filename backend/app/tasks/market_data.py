import asyncio
import logging

from app.core.celery import celery_app
from app.market_data.history import record_history
from app.market_data.service import MarketDataError
from app.services.mt5_bridge_service import MT5BridgeError

logger = logging.getLogger(__name__)


def _is_bridge_connectivity_failure(exc: BaseException) -> bool:
    """
    Identify temporary bridge failures anywhere in the exception chain.

    MarketDataService wraps MT5BridgeError in MarketDataError,
    so inspect both the direct exception and its underlying cause.
    """

    current: BaseException | None = exc
    visited: set[int] = set()

    while current is not None and id(current) not in visited:
        visited.add(id(current))

        if isinstance(current, MT5BridgeError):
            return True

        current = current.__cause__ or current.__context__

    return False


@celery_app.task(
    bind=True,
    name="aqe.market_data.record_history",
    max_retries=None,
)
def record_market_history(
    self,
    symbol: str,
    count: int = 5000,
    canonical_symbol: str | None = None,
) -> int:
    """
    Fetch broker history and persist it under an AQE canonical symbol.

    Temporary MT5 bridge connectivity failures are retried with
    progressive delays. Other failures remain visible.
    """

    try:
        return asyncio.run(
            record_history(
                symbol,
                count=count,
                canonical_symbol=canonical_symbol,
            )
        )

    except (MarketDataError, MT5BridgeError) as exc:

        if not _is_bridge_connectivity_failure(exc):
            raise

        retry_number = self.request.retries

        retry_delay = min(
            60,
            5 * (2 ** min(retry_number, 4)),
        )

        logger.warning(
            "Market-data retrieval temporarily unavailable. "
            "symbol=%s canonical_symbol=%s retry=%d "
            "retry_in_seconds=%d reason=%s",
            symbol,
            canonical_symbol,
            retry_number + 1,
            retry_delay,
            str(exc),
        )

        raise self.retry(
            countdown=retry_delay,
            max_retries=None,
        )
