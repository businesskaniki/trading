from fastapi import APIRouter

from app.api.routes import (
    auth,
    orders,
    performance,
    positions,
    risk_snapshots,
    strategy_runs,
    symbols,
    trading_accounts,
    trades,
    broker,
    execution,
    analytics,
    stream,
    account_symbols,
    market_data,
    historical_data,
    engine,
    backtests,
    strategies,
    internal_bridge,
    risk_profiles,
    position_management,
    ftmo_challenge,
)

api_router = APIRouter()

api_router.include_router(auth.router)
api_router.include_router(symbols.router)
api_router.include_router(account_symbols.router)
api_router.include_router(trading_accounts.router)
api_router.include_router(orders.router)
api_router.include_router(positions.router)
api_router.include_router(trades.router)
api_router.include_router(strategy_runs.router)
api_router.include_router(performance.router)
api_router.include_router(risk_snapshots.router)
api_router.include_router(broker.router)
api_router.include_router(execution.router)
api_router.include_router(analytics.router)
api_router.include_router(stream.router)
api_router.include_router(market_data.router)
api_router.include_router(historical_data.router)
api_router.include_router(strategies.router)
api_router.include_router(engine.router)
api_router.include_router(backtests.router)
api_router.include_router(internal_bridge.router)
api_router.include_router(risk_profiles.router)
api_router.include_router(position_management.router)
api_router.include_router(ftmo_challenge.router)
