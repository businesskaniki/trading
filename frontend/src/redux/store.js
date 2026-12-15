import { combineReducers, configureStore } from "@reduxjs/toolkit";

import authReducer, { clearAuthentication } from "./auth/authSlice";

import { loginUser, logoutUser, refreshAccessToken } from "./auth/authThunks";

import dashboardReducer from "./dashboard/dashboardSlice";

import accountsReducer from "./dashboard/accounts/accountsSlice";

import symbolsReducer from "./dashboard/symbols/symbolsSlice";

import ordersReducer from "./dashboard/orders/ordersSlice";

import positionsReducer from "./dashboard/positions/positionsSlice";

import tradesReducer from "./dashboard/trades/tradesSlice";

import riskReducer from "./dashboard/riskSlice";

import engineReducer from "./dashboard/engine/engineSlice";

import strategyRunsReducer from "./dashboard/strategyRuns/strategyRunsSlice";

import backtestingReducer from "./dashboard/backtesting/backtestingSlice";

// ==========================================================
// Application reducers
// ==========================================================

const appReducer = combineReducers({
  auth: authReducer,

  dashboard: dashboardReducer,

  accounts: accountsReducer,

  symbols: symbolsReducer,

  orders: ordersReducer,

  positions: positionsReducer,

  trades: tradesReducer,

  risk: riskReducer,

  // AQE runtime engine
  engine: engineReducer,

  // Strategy assignments / runs
  strategyRuns: strategyRunsReducer,

  // Backtesting
  backtesting: backtestingReducer,
});

// ==========================================================
// Reset user-scoped state on session boundaries
// ==========================================================

const rootReducer = (state, action) => {
  const shouldResetState =
    // Reset immediately when logout begins.
    logoutUser.pending.match(action) ||
    // Also reset after logout completes or fails.
    logoutUser.fulfilled.match(action) ||
    logoutUser.rejected.match(action) ||
    // Reset after successful login to a new session.
    loginUser.fulfilled.match(action) ||
    // Reset when authentication is explicitly invalidated.
    clearAuthentication.match(action) ||
    // Reset when the refresh session is rejected.
    refreshAccessToken.rejected.match(action);

  if (shouldResetState) {
    state = undefined;
  }

  return appReducer(state, action);
};

// ==========================================================
// Store
// ==========================================================

export const store = configureStore({
  reducer: rootReducer,

  middleware: (getDefaultMiddleware) =>
    getDefaultMiddleware({
      serializableCheck: false,
    }),

  devTools: import.meta.env.DEV,
});

export default store;
