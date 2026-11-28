import api from "../../api/axios";

// =====================================================
// VALIDATION HELPERS
// =====================================================

const requireAccountId = (accountId) => {
  if (!accountId) {
    throw new Error("A trading account must be selected.");
  }

  return accountId;
};

const requireId = (id, label = "ID") => {
  if (!id) {
    throw new Error(`${label} is required.`);
  }

  return id;
};

const requireDateRange = (start, end) => {
  if (!start || !end) {
    throw new Error("Both start and end dates are required.");
  }

  const startTime = new Date(start).getTime();
  const endTime = new Date(end).getTime();

  if (!Number.isFinite(startTime) || !Number.isFinite(endTime)) {
    throw new Error("Start and end must be valid dates.");
  }

  if (endTime <= startTime) {
    throw new Error("The end date must be later than the start date.");
  }

  return { start, end };
};

const requireNonNegativeNumber = (value, label) => {
  const number = Number(value);

  if (!Number.isFinite(number) || number < 0) {
    throw new Error(`${label} must be a valid non-negative number.`);
  }

  return number;
};

const requirePositiveNumber = (value, label) => {
  const number = Number(value);

  if (!Number.isFinite(number) || number <= 0) {
    throw new Error(`${label} must be greater than zero.`);
  }

  return number;
};

const analyticsPath = (accountId) =>
  `/analytics/accounts/${requireAccountId(accountId)}`;

const dateRangePayload = (accountId, start, end) => {
  const range = requireDateRange(start, end);

  return {
    account_id: requireAccountId(accountId),
    start: range.start,
    end: range.end,
  };
};

// =====================================================
// DASHBOARD API
// =====================================================

const dashboardAPI = {
  // =====================================================
  // TRADING ACCOUNTS
  // =====================================================

  getAccounts: async () => {
    const response = await api.get("/trading-accounts/");
    return response.data;
  },

  getActiveAccounts: async () => {
    const response = await api.get("/trading-accounts/active");
    return response.data;
  },

  getDemoAccounts: async () => {
    const response = await api.get("/trading-accounts/demo");
    return response.data;
  },

  getLiveAccounts: async () => {
    const response = await api.get("/trading-accounts/live");
    return response.data;
  },

  // =====================================================
  // SYMBOLS
  // =====================================================

  getSymbols: async () => {
    const response = await api.get("/symbols/");
    return response.data;
  },

  // =====================================================
  // POSITIONS
  // =====================================================

  getPositions: async (accountId) => {
    const response = await api.get("/positions/", {
      params: {
        account_id: requireAccountId(accountId),
      },
    });

    return response.data;
  },

  // =====================================================
  // TRADES
  // =====================================================

  getTrades: async (accountId) => {
    const response = await api.get("/trades/", {
      params: {
        account_id: requireAccountId(accountId),
      },
    });

    return response.data;
  },

  getLatestTrade: async () => {
    const response = await api.get("/trades/latest");
    return response.data;
  },

  // =====================================================
  // STRATEGY RUNS
  // =====================================================

  getStrategyRuns: async (accountId) => {
    const response = await api.get("/strategy-runs", {
      params: {
        account_id: requireAccountId(accountId),
      },
    });

    return response.data;
  },

  getStrategyRun: async (strategyRunId) => {
    const response = await api.get(
      `/strategy-runs/${requireId(strategyRunId, "Strategy run ID")}`,
    );

    return response.data;
  },

  // =====================================================
  // PERFORMANCE SNAPSHOTS
  // =====================================================

  generatePerformance: async (payload) => {
    if (!payload || typeof payload !== "object") {
      throw new Error("Performance generation payload is required.");
    }

    requireAccountId(payload.account_id);
    requireId(payload.strategy_run_id, "Strategy run ID");
    requireDateRange(payload.start, payload.end);

    if (!payload.period) {
      throw new Error("Performance period is required.");
    }

    if (!payload.generated_at) {
      throw new Error("Generated-at timestamp is required.");
    }

    const requestPayload = {
      ...payload,
      starting_balance: requireNonNegativeNumber(
        payload.starting_balance,
        "Starting balance",
      ),
      ending_balance: requireNonNegativeNumber(
        payload.ending_balance,
        "Ending balance",
      ),
    };

    const response = await api.post("/performance/generate", requestPayload);

    return response.data;
  },

  getPerformanceRecords: async () => {
    const response = await api.get("/performance/");
    return response.data;
  },

  getLatestPerformance: async () => {
    const response = await api.get("/performance/latest");
    return response.data;
  },

  getPerformanceByStrategyRun: async (strategyRunId) => {
    const response = await api.get(
      `/performance/strategy/${requireId(strategyRunId, "Strategy run ID")}`,
    );

    return response.data;
  },

  getPerformanceByPeriod: async (period) => {
    if (!period) {
      throw new Error("A performance period must be selected.");
    }

    const response = await api.get(
      `/performance/period/${encodeURIComponent(period)}`,
    );

    return response.data;
  },

  getPerformanceById: async (performanceId) => {
    const response = await api.get(
      `/performance/${requireId(performanceId, "Performance ID")}`,
    );

    return response.data;
  },

  updatePerformance: async (performanceId, payload) => {
    const response = await api.patch(
      `/performance/${requireId(performanceId, "Performance ID")}`,
      payload,
    );

    return response.data;
  },

  deletePerformance: async (performanceId) => {
    const response = await api.delete(
      `/performance/${requireId(performanceId, "Performance ID")}`,
    );

    return response.data;
  },

  // =====================================================
  // BROKER
  // =====================================================

  getBrokerAccount: async (accountId) => {
    const response = await api.get("/broker/account", {
      params: accountId ? { account_id: accountId } : undefined,
    });

    return response.data;
  },

  // =====================================================
  // ACCOUNT ANALYTICS
  // =====================================================

  // -----------------------------------------------------
  // ACCOUNT SUMMARY
  // -----------------------------------------------------

  getAccountSummary: async (accountId) => {
    const response = await api.get(`${analyticsPath(accountId)}/summary`);

    return response.data;
  },

  // -----------------------------------------------------
  // EQUITY CURVE
  // Arguments: accountId, start, end, startingBalance
  // -----------------------------------------------------

  getAccountEquityCurve: async (accountId, start, end, startingBalance) => {
    const response = await api.post(`${analyticsPath(accountId)}/equity`, {
      ...dateRangePayload(accountId, start, end),
      starting_balance: requireNonNegativeNumber(
        startingBalance,
        "Starting balance",
      ),
    });

    return response.data;
  },

  // -----------------------------------------------------
  // DAILY P&L
  // Arguments: accountId, start, end
  // -----------------------------------------------------

  getDailyPnL: async (accountId, start, end) => {
    const response = await api.post(
      `${analyticsPath(accountId)}/pnl/daily`,
      dateRangePayload(accountId, start, end),
    );

    return response.data;
  },

  // -----------------------------------------------------
  // MONTHLY P&L
  // Arguments: accountId, start, end
  // -----------------------------------------------------

  getMonthlyPnL: async (accountId, start, end) => {
    const response = await api.post(
      `${analyticsPath(accountId)}/pnl/monthly`,
      dateRangePayload(accountId, start, end),
    );

    return response.data;
  },

  // -----------------------------------------------------
  // DRAWDOWN
  // Arguments: accountId, start, end, startingBalance
  // -----------------------------------------------------

  getDrawdown: async (accountId, start, end, startingBalance) => {
    const response = await api.post(`${analyticsPath(accountId)}/drawdown`, {
      ...dateRangePayload(accountId, start, end),
      starting_balance: requireNonNegativeNumber(
        startingBalance,
        "Starting balance",
      ),
    });

    return response.data;
  },

  // -----------------------------------------------------
  // STRATEGY PERFORMANCE
  // Account-wide.
  // -----------------------------------------------------

  getStrategyPerformance: async (accountId) => {
    const response = await api.get(`${analyticsPath(accountId)}/strategies`);

    return response.data;
  },

  // -----------------------------------------------------
  // STRATEGY COMPARISON
  // Account-wide.
  // -----------------------------------------------------

  getStrategyComparison: async (accountId) => {
    const response = await api.get(
      `${analyticsPath(accountId)}/strategies/comparison`,
    );

    return response.data;
  },

  // -----------------------------------------------------
  // SYMBOL PERFORMANCE
  // Account-wide.
  // -----------------------------------------------------

  getSymbolPerformance: async (accountId) => {
    const response = await api.get(`${analyticsPath(accountId)}/symbols`);

    return response.data;
  },

  // -----------------------------------------------------
  // SYMBOL COMPARISON
  // Account-wide.
  // -----------------------------------------------------

  getSymbolComparison: async (accountId) => {
    const response = await api.get(
      `${analyticsPath(accountId)}/symbols/comparison`,
    );

    return response.data;
  },

  // -----------------------------------------------------
  // DIRECTION PERFORMANCE
  // Account-wide.
  // -----------------------------------------------------

  getDirectionPerformance: async (accountId) => {
    const response = await api.get(`${analyticsPath(accountId)}/directions`);

    return response.data;
  },

  // -----------------------------------------------------
  // DIRECTION COMPARISON
  // Account-wide.
  // -----------------------------------------------------

  getDirectionComparison: async (accountId) => {
    const response = await api.get(
      `${analyticsPath(accountId)}/directions/comparison`,
    );

    return response.data;
  },

  // -----------------------------------------------------
  // TRADE STATISTICS
  // Arguments: accountId, start, end
  // -----------------------------------------------------

  getTradeStatistics: async (accountId, start, end) => {
    const response = await api.post(
      `${analyticsPath(accountId)}/trade-statistics`,
      dateRangePayload(accountId, start, end),
    );

    return response.data;
  },

  // -----------------------------------------------------
  // PROFIT DISTRIBUTION
  // Arguments: accountId, start, end, bucketSize
  // -----------------------------------------------------

  getProfitDistribution: async (accountId, start, end, bucketSize = 10) => {
    const response = await api.post(
      `${analyticsPath(accountId)}/profit-distribution`,
      dateRangePayload(accountId, start, end),
      {
        params: {
          bucket_size: requirePositiveNumber(
            bucketSize,
            "Profit distribution bucket size",
          ),
        },
      },
    );

    return response.data;
  },

  // =====================================================
  // RISK
  // =====================================================

  getRiskProfile: async (accountId) => {
    const response = await api.get(
      `/risk/accounts/${requireAccountId(accountId)}`,
    );

    return response.data;
  },

  getEffectiveRisk: async (accountId) => {
    const response = await api.get(
      `/risk/accounts/${requireAccountId(accountId)}/effective-risk`,
    );

    return response.data;
  },
};

export default dashboardAPI;
