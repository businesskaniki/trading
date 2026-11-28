import { useEffect, useMemo, useRef, useState } from "react";
import { useDispatch, useSelector } from "react-redux";
import {
  FaChartLine,
  FaSyncAlt,
  FaTrash,
  FaSave,
  FaCalendarAlt,
} from "react-icons/fa";
import { createChart, HistogramSeries, LineSeries } from "lightweight-charts";

import { fetchAccounts } from "../../../redux/dashboard/accounts/accountsThunks";
import dashboardAPI from "../../../redux/dashboard/dashboardAPI";
import "../../../css/analytics.css";

const DAY_MS = 24 * 60 * 60 * 1000;
const DISTRIBUTION_BUCKET_SIZE = 10;

const localDateInput = (date) => {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
};

const initialDateRange = () => {
  const end = new Date();
  const start = new Date(end.getTime() - 90 * DAY_MS);
  return {
    startDate: localDateInput(start),
    endDate: localDateInput(end),
    startingBalance: "",
  };
};

const toApiDateTime = (date, endOfDay = false) => {
  const value = new Date(`${date}T${endOfDay ? "23:59:59.999" : "00:00:00"}`);
  return value.toISOString();
};

const asNumber = (value, fallback = 0) => {
  if (value === null || value === undefined || value === "") {
    return fallback;
  }
  const number = Number(value);
  return Number.isFinite(number) ? number : fallback;
};

const money = (value, currency = "USD") => {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: currency || "USD",
    maximumFractionDigits: 2,
  }).format(number);
};

const number = (value, digits = 2) => {
  if (value === null || value === undefined || value === "") return "—";
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "—";
  return new Intl.NumberFormat("en-US", {
    maximumFractionDigits: digits,
  }).format(parsed);
};

const percent = (value, digits = 2) => {
  if (value === null || value === undefined || value === "") return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? `${parsed.toFixed(digits)}%` : "—";
};

const formatDuration = (seconds) => {
  if (seconds === null || seconds === undefined) return "—";
  const total = Math.max(0, Math.floor(asNumber(seconds)));
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  if (days) return `${days}d ${hours}h`;
  if (hours) return `${hours}h ${minutes}m`;
  return `${minutes}m`;
};

const dateLabel = (value) => {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
};

const asArray = (value) => (Array.isArray(value) ? value : []);

const errorMessage = (error) => {
  const detail = error?.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((item) => item?.msg || "Invalid request").join("; ");
  }
  return error?.message || "Request failed.";
};

const chartTimestamp = (value) => {
  if (typeof value === "number") return value;
  if (!value) return null;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return null;
  return Math.floor(parsed.getTime() / 1000);
};

function FinancialChart({
  data,
  dateKey,
  valueKey,
  type = "line",
  color = "#38bdf8",
  height = 270,
  currency = "USD",
  valueFormat = "money",
}) {
  const containerRef = useRef(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return undefined;

    const chart = createChart(container, {
      width: container.clientWidth || 640,
      height,
      layout: {
        background: { color: "#0d121c" },
        textColor: "#94a3b8",
        fontFamily: "Inter, system-ui, sans-serif",
      },
      grid: {
        vertLines: { color: "#172033" },
        horzLines: { color: "#172033" },
      },
      rightPriceScale: {
        borderColor: "#263244",
      },
      timeScale: {
        borderColor: "#263244",
        timeVisible: true,
        secondsVisible: false,
      },
      crosshair: {
        vertLine: { color: "#475569", labelBackgroundColor: "#334155" },
        horzLine: { color: "#475569", labelBackgroundColor: "#334155" },
      },
      localization: {
        priceFormatter: (value) =>
          valueFormat === "percent"
            ? `${Number(value).toFixed(2)}%`
            : new Intl.NumberFormat("en-US", {
                style: "currency",
                currency: currency || "USD",
                maximumFractionDigits: 2,
              }).format(value),
      },
    });

    const series =
      type === "histogram"
        ? chart.addSeries(HistogramSeries, {
            priceLineVisible: false,
            lastValueVisible: true,
          })
        : chart.addSeries(LineSeries, {
            color,
            lineWidth: 2,
            priceLineVisible: false,
            lastValueVisible: true,
            crosshairMarkerRadius: 4,
          });

    const points = asArray(data)
      .map((item) => {
        const time = chartTimestamp(item?.[dateKey]);
        const value = Number(item?.[valueKey]);
        if (time === null || !Number.isFinite(value)) return null;
        return {
          time,
          value,
          ...(type === "histogram"
            ? { color: value >= 0 ? "#22c55e" : "#ef4444" }
            : {}),
        };
      })
      .filter(Boolean)
      .sort((a, b) => a.time - b.time);

    // Lightweight Charts requires strictly increasing timestamps.
    const uniquePoints = [
      ...new Map(points.map((point) => [point.time, point])).values(),
    ];
    series.setData(uniquePoints);
    if (uniquePoints.length) chart.timeScale().fitContent();

    const resizeObserver = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (entry?.contentRect?.width) {
        chart.applyOptions({ width: Math.floor(entry.contentRect.width) });
      }
    });
    resizeObserver.observe(container);

    return () => {
      resizeObserver.disconnect();
      chart.remove();
    };
  }, [data, dateKey, valueKey, type, color, height, currency, valueFormat]);

  return (
    <div className="analytics-chart" ref={containerRef} style={{ height }} />
  );
}

function Panel({
  title,
  eyebrow,
  description,
  action,
  children,
  className = "",
}) {
  return (
    <section className={`analytics-panel ${className}`}>
      <div className="analytics-panel__header">
        <div>
          {eyebrow && <span>{eyebrow}</span>}
          <h2>{title}</h2>
          {description && <p>{description}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

function EmptyState({ children }) {
  return <div className="analytics-empty">{children}</div>;
}

function MetricTable({
  columns,
  rows,
  rowKey,
  emptyText = "No data available.",
}) {
  if (!rows.length) return <EmptyState>{emptyText}</EmptyState>;

  return (
    <div className="analytics-table-wrap">
      <table className="analytics-table">
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.key}>{column.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={rowKey ? rowKey(row) : index}>
              {columns.map((column) => (
                <td key={column.key}>
                  {column.render
                    ? column.render(row)
                    : (row[column.key] ?? "—")}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RankingPanel({ title, rows, labelForRow, currency }) {
  const sorted = [...asArray(rows)].sort(
    (a, b) => asNumber(b.net_profit) - asNumber(a.net_profit),
  );
  const maxAbs = Math.max(
    1,
    ...sorted.map((row) => Math.abs(asNumber(row.net_profit))),
  );

  return (
    <Panel title={title} eyebrow="COMPARISON RANKING">
      {sorted.length ? (
        <div className="analytics-ranking-list">
          {sorted.map((row, index) => {
            const pnl = asNumber(row.net_profit);
            return (
              <div
                className="analytics-ranking-row"
                key={`${labelForRow(row)}-${index}`}
              >
                <div className="analytics-ranking-row__identity">
                  <strong>{labelForRow(row)}</strong>
                  <span>
                    {number(row.total_trades, 0)} trades ·{" "}
                    {percent(row.win_rate)}
                  </span>
                </div>
                <div className="analytics-ranking-row__bar-track">
                  <span
                    className={
                      pnl >= 0
                        ? "analytics-ranking-row__bar"
                        : "analytics-ranking-row__bar is-negative"
                    }
                    style={{ width: `${(Math.abs(pnl) / maxAbs) * 100}%` }}
                  />
                </div>
                <strong className={pnl >= 0 ? "positive" : "negative"}>
                  {money(pnl, currency)}
                </strong>
              </div>
            );
          })}
        </div>
      ) : (
        <EmptyState>No comparison data available.</EmptyState>
      )}
    </Panel>
  );
}

const Analytics = () => {
  const dispatch = useDispatch();
  const accountsState = useSelector((state) => state.accounts || {});
  const accounts = Array.isArray(accountsState.accounts)
    ? accountsState.accounts
    : [];

  const [accountId, setAccountId] = useState("");
  const [draftRange, setDraftRange] = useState(initialDateRange);
  const [appliedRange, setAppliedRange] = useState(initialDateRange);
  const [reload, setReload] = useState(0);
  const [loading, setLoading] = useState(false);
  const [errors, setErrors] = useState([]);
  const [data, setData] = useState({
    summary: null,
    equity: [],
    daily: [],
    monthly: [],
    drawdown: [],
    strategies: [],
    strategyComparison: [],
    symbols: [],
    symbolComparison: [],
    directions: [],
    directionComparison: [],
    tradeStatistics: null,
    profitDistribution: null,
  });
  const [strategyRuns, setStrategyRuns] = useState([]);
  const [performanceRecords, setPerformanceRecords] = useState([]);
  const [selectedRunId, setSelectedRunId] = useState("");
  const [snapshotPeriod, setSnapshotPeriod] = useState("LIVE");
  const [endingBalance, setEndingBalance] = useState("");
  const [snapshotBusy, setSnapshotBusy] = useState(false);
  const [snapshotError, setSnapshotError] = useState(null);
  const [snapshotMessage, setSnapshotMessage] = useState(null);
  const [deletingId, setDeletingId] = useState(null);

  const activeAccount = useMemo(
    () =>
      accounts.find((account) => String(account.id) === String(accountId)) ||
      null,
    [accounts, accountId],
  );
  const currency = activeAccount?.currency || "USD";

  useEffect(() => {
    dispatch(fetchAccounts());
  }, [dispatch]);

  useEffect(() => {
    if (!accountId && accounts.length) {
      const preferred =
        accounts.find((account) => account.active !== false) || accounts[0];
      if (preferred?.id) setAccountId(String(preferred.id));
    }
  }, [accounts, accountId]);

  useEffect(() => {
    setEndingBalance(
      activeAccount?.balance === null || activeAccount?.balance === undefined
        ? ""
        : String(activeAccount.balance),
    );
    setSelectedRunId("");
    setSnapshotError(null);
    setSnapshotMessage(null);
  }, [accountId, activeAccount?.balance]);

  useEffect(() => {
    if (!accountId) return undefined;

    let cancelled = false;
    setLoading(true);
    setErrors([]);
    setSnapshotError(null);
    setSnapshotMessage(null);

    const start = toApiDateTime(appliedRange.startDate);
    const end = toApiDateTime(appliedRange.endDate, true);
    const openingBalance = Number(appliedRange.startingBalance);
    const hasOpeningBalance =
      appliedRange.startingBalance !== "" &&
      Number.isFinite(openingBalance) &&
      openingBalance >= 0;

    const tasks = [
      [
        "summary",
        "Account summary",
        () => dashboardAPI.getAccountSummary(accountId),
      ],
      [
        "daily",
        "Daily P&L",
        () => dashboardAPI.getDailyPnL(accountId, start, end),
      ],
      [
        "monthly",
        "Monthly P&L",
        () => dashboardAPI.getMonthlyPnL(accountId, start, end),
      ],
      [
        "tradeStatistics",
        "Trade statistics",
        () => dashboardAPI.getTradeStatistics(accountId, start, end),
      ],
      [
        "profitDistribution",
        "Profit distribution",
        () =>
          dashboardAPI.getProfitDistribution(
            accountId,
            start,
            end,
            DISTRIBUTION_BUCKET_SIZE,
          ),
      ],
      [
        "strategies",
        "Strategy performance",
        () => dashboardAPI.getStrategyPerformance(accountId),
      ],
      [
        "strategyComparison",
        "Strategy comparison",
        () => dashboardAPI.getStrategyComparison(accountId),
      ],
      [
        "symbols",
        "Symbol performance",
        () => dashboardAPI.getSymbolPerformance(accountId),
      ],
      [
        "symbolComparison",
        "Symbol comparison",
        () => dashboardAPI.getSymbolComparison(accountId),
      ],
      [
        "directions",
        "Direction performance",
        () => dashboardAPI.getDirectionPerformance(accountId),
      ],
      [
        "directionComparison",
        "Direction comparison",
        () => dashboardAPI.getDirectionComparison(accountId),
      ],
      [
        "strategyRuns",
        "Strategy runs",
        () => dashboardAPI.getStrategyRuns(accountId),
      ],
      [
        "performanceRecords",
        "Saved performance",
        () => dashboardAPI.getPerformanceRecords(),
      ],
    ];

    if (hasOpeningBalance) {
      tasks.push(
        [
          "equity",
          "Equity curve",
          () =>
            dashboardAPI.getAccountEquityCurve(
              accountId,
              start,
              end,
              openingBalance,
            ),
        ],
        [
          "drawdown",
          "Drawdown",
          () => dashboardAPI.getDrawdown(accountId, start, end, openingBalance),
        ],
      );
    }

    Promise.all(
      tasks.map(async ([key, label, request]) => {
        try {
          return { key, label, status: "fulfilled", value: await request() };
        } catch (error) {
          return {
            key,
            label,
            status: "rejected",
            reason: errorMessage(error),
          };
        }
      }),
    ).then((results) => {
      if (cancelled) return;

      const nextData = {};
      const nextErrors = [];

      results.forEach((result) => {
        if (result.status === "fulfilled") {
          if (result.key === "strategyRuns") {
            setStrategyRuns(asArray(result.value));
          } else if (result.key === "performanceRecords") {
            setPerformanceRecords(asArray(result.value));
          } else if (result.key === "profitDistribution") {
            nextData[result.key] = result.value || null;
          } else if (
            result.key === "summary" ||
            result.key === "tradeStatistics"
          ) {
            nextData[result.key] = result.value || null;
          } else {
            nextData[result.key] = asArray(result.value);
          }
        } else {
          nextErrors.push(`${result.label}: ${result.reason}`);
        }
      });

      setData((current) => ({ ...current, ...nextData }));
      setErrors(nextErrors);
      setLoading(false);
    });

    return () => {
      cancelled = true;
    };
  }, [accountId, appliedRange, reload]);

  const applyFilters = (event) => {
    event.preventDefault();
    if (!draftRange.startDate || !draftRange.endDate) {
      setErrors(["Select both a start date and an end date."]);
      return;
    }
    if (draftRange.endDate < draftRange.startDate) {
      setErrors(["End date must be later than start date."]);
      return;
    }
    if (
      draftRange.startingBalance !== "" &&
      (!Number.isFinite(Number(draftRange.startingBalance)) ||
        Number(draftRange.startingBalance) < 0)
    ) {
      setErrors(["Starting balance must be a valid non-negative number."]);
      return;
    }
    setAppliedRange({ ...draftRange });
    setReload((value) => value + 1);
  };

  const generateSnapshot = async (event) => {
    event.preventDefault();
    if (!accountId || !selectedRunId) {
      setSnapshotError("Select a strategy run before generating a snapshot.");
      return;
    }

    const starting = Number(appliedRange.startingBalance);
    const ending = Number(endingBalance);
    if (
      appliedRange.startingBalance === "" ||
      endingBalance === "" ||
      !Number.isFinite(starting) ||
      !Number.isFinite(ending) ||
      starting < 0 ||
      ending < 0
    ) {
      setSnapshotError(
        "Enter valid starting and ending balances for this period.",
      );
      return;
    }

    setSnapshotBusy(true);
    setSnapshotError(null);
    setSnapshotMessage(null);

    try {
      const record = await dashboardAPI.generatePerformance({
        account_id: accountId,
        strategy_run_id: selectedRunId,
        period: snapshotPeriod,
        start: toApiDateTime(appliedRange.startDate),
        end: toApiDateTime(appliedRange.endDate, true),
        generated_at: new Date().toISOString(),
        starting_balance: starting,
        ending_balance: ending,
      });
      setPerformanceRecords((current) => [
        record,
        ...current.filter((item) => item.id !== record?.id),
      ]);
      setSnapshotMessage("Performance snapshot generated.");
    } catch (error) {
      setSnapshotError(errorMessage(error));
    } finally {
      setSnapshotBusy(false);
    }
  };

  const deleteSnapshot = async (performanceId) => {
    if (!window.confirm("Delete this saved performance snapshot?")) return;
    setDeletingId(performanceId);
    setSnapshotError(null);
    setSnapshotMessage(null);
    try {
      await dashboardAPI.deletePerformance(performanceId);
      setPerformanceRecords((current) =>
        current.filter((record) => record.id !== performanceId),
      );
      setSnapshotMessage("Performance snapshot deleted.");
    } catch (error) {
      setSnapshotError(errorMessage(error));
    } finally {
      setDeletingId(null);
    }
  };

  const runById = useMemo(
    () => new Map(strategyRuns.map((run) => [String(run.id), run])),
    [strategyRuns],
  );

  const accountPerformanceRecords = useMemo(
    () =>
      performanceRecords.filter((record) =>
        runById.has(String(record.strategy_run_id)),
      ),
    [performanceRecords, runById],
  );

  const metricCards = useMemo(() => {
    const summary = data.summary || {};
    return [
      {
        label: "Net profit",
        value: money(summary.net_profit, currency),
        raw: asNumber(summary.net_profit),
      },
      {
        label: "Win rate",
        value: percent(summary.win_rate),
        raw: asNumber(summary.win_rate),
      },
      { label: "Profit factor", value: summary.profit_factor ?? "—" },
      { label: "Total trades", value: number(summary.total_trades, 0) },
      {
        label: "Gross profit",
        value: money(summary.gross_profit, currency),
        raw: asNumber(summary.gross_profit),
      },
      { label: "Gross loss", value: money(summary.gross_loss, currency) },
      {
        label: "Expectancy",
        value: money(summary.expectancy, currency),
        raw: asNumber(summary.expectancy),
      },
      { label: "Breakeven trades", value: number(summary.breakeven_trades, 0) },
    ];
  }, [data.summary, currency]);

  const equityReady = appliedRange.startingBalance !== "";
  const distribution = data.profitDistribution || { buckets: [] };
  const distributionBuckets = asArray(distribution.buckets);
  const largestBucket = Math.max(
    1,
    ...distributionBuckets.map((bucket) => asNumber(bucket.trade_count)),
  );

  const selectedRun = runById.get(String(selectedRunId));

  return (
    <main className="analytics-page">
      <header className="analytics-header">
        <div>
          <span className="dashboard-eyebrow">PERFORMANCE INTELLIGENCE</span>
          <h1>Analytics</h1>
          <p>
            Analyse realized performance, equity, drawdown and the quality of
            strategies, symbols and trade directions.
          </p>
        </div>
        <FaChartLine className="analytics-header__icon" />
      </header>

      <form className="analytics-toolbar" onSubmit={applyFilters}>
        <label>
          Trading account
          <select
            value={accountId}
            onChange={(event) => setAccountId(event.target.value)}
          >
            <option value="">Select account</option>
            {accounts.map((account) => (
              <option key={account.id} value={account.id}>
                {account.account_name || account.login || account.id}
                {account.is_demo ? " · Demo" : " · Live"}
              </option>
            ))}
          </select>
        </label>

        <label>
          Start date
          <input
            type="date"
            value={draftRange.startDate}
            onChange={(event) =>
              setDraftRange((current) => ({
                ...current,
                startDate: event.target.value,
              }))
            }
          />
        </label>

        <label>
          End date
          <input
            type="date"
            value={draftRange.endDate}
            onChange={(event) =>
              setDraftRange((current) => ({
                ...current,
                endDate: event.target.value,
              }))
            }
          />
        </label>

        <label>
          Opening balance
          <input
            type="number"
            min="0"
            step="0.01"
            placeholder="Required for equity / drawdown"
            value={draftRange.startingBalance}
            onChange={(event) =>
              setDraftRange((current) => ({
                ...current,
                startingBalance: event.target.value,
              }))
            }
          />
        </label>

        <button type="submit" disabled={!accountId || loading}>
          <FaSyncAlt className={loading ? "analytics-spin" : ""} />
          {loading ? "Loading..." : "Apply filters"}
        </button>
      </form>

      <div className="analytics-toolbar-note">
        <FaCalendarAlt />
        <span>
          Date-filtered metrics use the selected period. Strategy, symbol and
          direction breakdowns are account-wide because those backend endpoints
          do not currently accept date filters.
        </span>
      </div>

      {!accountId && (
        <EmptyState>Select a trading account to view analytics.</EmptyState>
      )}

      {errors.length > 0 && (
        <div className="analytics-error">
          <strong>Some analytics could not be loaded.</strong>
          {errors.map((message) => (
            <p key={message}>{message}</p>
          ))}
        </div>
      )}

      {accountId && (
        <>
          <section className="analytics-metrics">
            {metricCards.map((metric) => (
              <article className="analytics-metric" key={metric.label}>
                <span>{metric.label}</span>
                <strong
                  className={
                    metric.raw === undefined
                      ? ""
                      : metric.raw > 0
                        ? "positive"
                        : metric.raw < 0
                          ? "negative"
                          : ""
                  }
                >
                  {metric.value}
                </strong>
              </article>
            ))}
          </section>

          <section className="analytics-chart-grid">
            <Panel
              title="Equity curve"
              eyebrow="ACCOUNT GROWTH"
              description="Cumulative realized P&L added to the opening balance."
            >
              {equityReady ? (
                data.equity.length ? (
                  <FinancialChart
                    data={data.equity}
                    dateKey="closed_at"
                    valueKey="equity"
                    currency={currency}
                  />
                ) : (
                  <EmptyState>No equity points in this date range.</EmptyState>
                )
              ) : (
                <EmptyState>
                  Enter the account balance at the start of the selected period,
                  then apply filters to calculate equity.
                </EmptyState>
              )}
            </Panel>

            <Panel
              title="Drawdown"
              eyebrow="RISK PROFILE"
              description="Peak-to-current equity decline across completed trades."
            >
              {equityReady ? (
                data.drawdown.length ? (
                  <FinancialChart
                    data={data.drawdown}
                    dateKey="closed_at"
                    valueKey="drawdown_percent"
                    color="#f97316"
                    valueFormat="percent"
                    currency={currency}
                  />
                ) : (
                  <EmptyState>
                    No drawdown points in this date range.
                  </EmptyState>
                )
              ) : (
                <EmptyState>
                  Opening balance is required to calculate drawdown.
                </EmptyState>
              )}
            </Panel>

            <Panel
              title="Daily net P&L"
              eyebrow="DAILY PERFORMANCE"
              description="Realized net profit grouped by trade close date."
            >
              {data.daily.length ? (
                <FinancialChart
                  data={data.daily}
                  dateKey="date"
                  valueKey="net_profit"
                  type="histogram"
                  currency={currency}
                />
              ) : (
                <EmptyState>No daily P&L data in this date range.</EmptyState>
              )}
            </Panel>

            <Panel
              title="Monthly cumulative P&L"
              eyebrow="MONTHLY PERFORMANCE"
              description="Cumulative realized net profit by month."
            >
              {data.monthly.length ? (
                <FinancialChart
                  data={data.monthly.map((point) => ({
                    ...point,
                    chart_month: `${point.month}-01`,
                  }))}
                  dateKey="chart_month"
                  valueKey="cumulative_pnl"
                  color="#a78bfa"
                  currency={currency}
                />
              ) : (
                <EmptyState>No monthly P&L data in this date range.</EmptyState>
              )}
            </Panel>
          </section>

          <Panel
            title="Trade statistics"
            eyebrow="SELECTED DATE RANGE"
            description={`${appliedRange.startDate} through ${appliedRange.endDate}`}
          >
            {data.tradeStatistics ? (
              <div className="analytics-detail-grid">
                <div>
                  <span>Winning trades</span>
                  <strong>
                    {number(data.tradeStatistics.winning_trades, 0)}
                  </strong>
                </div>
                <div>
                  <span>Losing trades</span>
                  <strong>
                    {number(data.tradeStatistics.losing_trades, 0)}
                  </strong>
                </div>
                <div>
                  <span>Breakeven trades</span>
                  <strong>
                    {number(data.tradeStatistics.breakeven_trades, 0)}
                  </strong>
                </div>
                <div>
                  <span>Average win</span>
                  <strong className="positive">
                    {money(data.tradeStatistics.average_win, currency)}
                  </strong>
                </div>
                <div>
                  <span>Average loss</span>
                  <strong className="negative">
                    {money(data.tradeStatistics.average_loss, currency)}
                  </strong>
                </div>
                <div>
                  <span>Largest win</span>
                  <strong className="positive">
                    {money(data.tradeStatistics.largest_win, currency)}
                  </strong>
                </div>
                <div>
                  <span>Largest loss</span>
                  <strong className="negative">
                    {money(data.tradeStatistics.largest_loss, currency)}
                  </strong>
                </div>
                <div>
                  <span>Total volume</span>
                  <strong>{number(data.tradeStatistics.total_volume)}</strong>
                </div>
                <div>
                  <span>Average volume</span>
                  <strong>{number(data.tradeStatistics.average_volume)}</strong>
                </div>
                <div>
                  <span>Average duration</span>
                  <strong>
                    {formatDuration(
                      data.tradeStatistics.average_duration_seconds,
                    )}
                  </strong>
                </div>
                <div>
                  <span>Longest duration</span>
                  <strong>
                    {formatDuration(
                      data.tradeStatistics.longest_duration_seconds,
                    )}
                  </strong>
                </div>
                <div>
                  <span>Shortest duration</span>
                  <strong>
                    {formatDuration(
                      data.tradeStatistics.shortest_duration_seconds,
                    )}
                  </strong>
                </div>
              </div>
            ) : (
              <EmptyState>
                Trade statistics are unavailable for this period.
              </EmptyState>
            )}
          </Panel>

          <Panel
            title="Profit distribution"
            eyebrow="TRADE OUTCOME DISTRIBUTION"
            description="Number of realized trades in each net-P&L bucket."
          >
            {data.profitDistribution ? (
              <>
                <div className="analytics-distribution-summary">
                  <span>
                    Profitable{" "}
                    <strong className="positive">
                      {number(distribution.profitable_trades, 0)}
                    </strong>
                  </span>
                  <span>
                    Losing{" "}
                    <strong className="negative">
                      {number(distribution.losing_trades, 0)}
                    </strong>
                  </span>
                  <span>
                    Breakeven{" "}
                    <strong>{number(distribution.breakeven_trades, 0)}</strong>
                  </span>
                  <span>
                    Total{" "}
                    <strong>{number(distribution.total_trades, 0)}</strong>
                  </span>
                </div>
                {distributionBuckets.length ? (
                  <div className="analytics-buckets">
                    {distributionBuckets.map((bucket) => {
                      const count = asNumber(bucket.trade_count);
                      const negative = asNumber(bucket.maximum) <= 0;
                      return (
                        <div
                          className="analytics-bucket"
                          key={`${bucket.minimum}-${bucket.maximum}`}
                        >
                          <span className="analytics-bucket__range">
                            {money(bucket.minimum, currency)} to{" "}
                            {money(bucket.maximum, currency)}
                          </span>
                          <div className="analytics-bucket__track">
                            <span
                              className={
                                negative
                                  ? "analytics-bucket__bar negative-bar"
                                  : "analytics-bucket__bar"
                              }
                              style={{
                                width: `${(count / largestBucket) * 100}%`,
                              }}
                            />
                          </div>
                          <strong>{count}</strong>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <EmptyState>
                    No distribution buckets were returned.
                  </EmptyState>
                )}
              </>
            ) : (
              <EmptyState>
                Profit distribution is unavailable for this period.
              </EmptyState>
            )}
          </Panel>

          <div className="analytics-section-heading">
            <div>
              <span>ACCOUNT-WIDE BREAKDOWNS</span>
              <h2>Where performance comes from</h2>
            </div>
          </div>

          <div className="analytics-ranking-grid">
            <RankingPanel
              title="Strategy comparison"
              rows={data.strategyComparison}
              labelForRow={(row) => row.strategy}
              currency={currency}
            />
            <RankingPanel
              title="Symbol comparison"
              rows={data.symbolComparison}
              labelForRow={(row) =>
                data.symbols.find(
                  (item) => String(item.symbol_id) === String(row.symbol_id),
                )?.symbol || String(row.symbol_id).slice(0, 8)
              }
              currency={currency}
            />
            <RankingPanel
              title="Direction comparison"
              rows={data.directionComparison}
              labelForRow={(row) => row.direction}
              currency={currency}
            />
          </div>

          <Panel
            title="Strategy performance"
            eyebrow="STRATEGY BREAKDOWN"
            description="All completed trades for this account, across the available history."
          >
            <MetricTable
              rowKey={(row) => row.strategy}
              rows={data.strategies}
              columns={[
                {
                  key: "strategy",
                  label: "Strategy",
                  render: (row) => <strong>{row.strategy}</strong>,
                },
                {
                  key: "total_trades",
                  label: "Trades",
                  render: (row) => number(row.total_trades, 0),
                },
                {
                  key: "win_rate",
                  label: "Win rate",
                  render: (row) => percent(row.win_rate),
                },
                {
                  key: "net_profit",
                  label: "Net profit",
                  render: (row) => (
                    <span
                      className={
                        asNumber(row.net_profit) >= 0 ? "positive" : "negative"
                      }
                    >
                      {money(row.net_profit, currency)}
                    </span>
                  ),
                },
                {
                  key: "profit_factor",
                  label: "Profit factor",
                  render: (row) => row.profit_factor ?? "—",
                },
                {
                  key: "expectancy",
                  label: "Expectancy",
                  render: (row) => money(row.expectancy, currency),
                },
                {
                  key: "average_win",
                  label: "Average win",
                  render: (row) => money(row.average_win, currency),
                },
                {
                  key: "average_loss",
                  label: "Average loss",
                  render: (row) => money(row.average_loss, currency),
                },
                {
                  key: "largest_win",
                  label: "Largest win",
                  render: (row) => money(row.largest_win, currency),
                },
                {
                  key: "largest_loss",
                  label: "Largest loss",
                  render: (row) => money(row.largest_loss, currency),
                },
              ]}
              emptyText="No completed strategy trades were found."
            />
          </Panel>

          <div className="analytics-two-column">
            <Panel title="Symbol performance" eyebrow="INSTRUMENT BREAKDOWN">
              <MetricTable
                rowKey={(row) => row.symbol_id}
                rows={data.symbols}
                columns={[
                  {
                    key: "symbol",
                    label: "Symbol",
                    render: (row) => (
                      <strong>{row.symbol || row.symbol_id}</strong>
                    ),
                  },
                  {
                    key: "total_trades",
                    label: "Trades",
                    render: (row) => number(row.total_trades, 0),
                  },
                  {
                    key: "win_rate",
                    label: "Win rate",
                    render: (row) => percent(row.win_rate),
                  },
                  {
                    key: "net_profit",
                    label: "Net P&L",
                    render: (row) => (
                      <span
                        className={
                          asNumber(row.net_profit) >= 0
                            ? "positive"
                            : "negative"
                        }
                      >
                        {money(row.net_profit, currency)}
                      </span>
                    ),
                  },
                  {
                    key: "profit_factor",
                    label: "PF",
                    render: (row) => row.profit_factor ?? "—",
                  },
                  {
                    key: "expectancy",
                    label: "Expectancy",
                    render: (row) => money(row.expectancy, currency),
                  },
                ]}
              />
            </Panel>

            <Panel title="Direction performance" eyebrow="BUY / SELL BREAKDOWN">
              <MetricTable
                rowKey={(row) => row.direction}
                rows={data.directions}
                columns={[
                  {
                    key: "direction",
                    label: "Direction",
                    render: (row) => <strong>{row.direction}</strong>,
                  },
                  {
                    key: "total_trades",
                    label: "Trades",
                    render: (row) => number(row.total_trades, 0),
                  },
                  {
                    key: "win_rate",
                    label: "Win rate",
                    render: (row) => percent(row.win_rate),
                  },
                  {
                    key: "net_profit",
                    label: "Net P&L",
                    render: (row) => (
                      <span
                        className={
                          asNumber(row.net_profit) >= 0
                            ? "positive"
                            : "negative"
                        }
                      >
                        {money(row.net_profit, currency)}
                      </span>
                    ),
                  },
                  {
                    key: "profit_factor",
                    label: "PF",
                    render: (row) => row.profit_factor ?? "—",
                  },
                  {
                    key: "expectancy",
                    label: "Expectancy",
                    render: (row) => money(row.expectancy, currency),
                  },
                ]}
              />
            </Panel>
          </div>

          <div className="analytics-section-heading">
            <div>
              <span>PERSISTED PERFORMANCE</span>
              <h2>Performance snapshots</h2>
            </div>
          </div>

          <Panel
            title="Generate performance snapshot"
            eyebrow="SAVE A PERFORMANCE RECORD"
            description="Creates a persisted performance record for the selected account and date range."
          >
            <form
              className="analytics-snapshot-form"
              onSubmit={generateSnapshot}
            >
              <label>
                Strategy run reference
                <select
                  value={selectedRunId}
                  onChange={(event) => setSelectedRunId(event.target.value)}
                >
                  <option value="">Select strategy run</option>
                  {strategyRuns.map((run) => (
                    <option key={run.id} value={run.id}>
                      {run.run_name || run.strategy_name || run.id}
                      {run.strategy_name ? ` · ${run.strategy_name}` : ""}
                      {run.run_type ? ` · ${run.run_type}` : ""}
                    </option>
                  ))}
                </select>
              </label>

              <label>
                Snapshot period
                <select
                  value={snapshotPeriod}
                  onChange={(event) => setSnapshotPeriod(event.target.value)}
                >
                  {[
                    "DAILY",
                    "WEEKLY",
                    "MONTHLY",
                    "YEARLY",
                    "BACKTEST",
                    "LIVE",
                  ].map((period) => (
                    <option key={period} value={period}>
                      {period}
                    </option>
                  ))}
                </select>
              </label>

              <label>
                Ending balance
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  value={endingBalance}
                  onChange={(event) => setEndingBalance(event.target.value)}
                  placeholder="Balance at period end"
                />
              </label>

              <button
                type="submit"
                disabled={
                  snapshotBusy ||
                  !selectedRunId ||
                  !appliedRange.startingBalance
                }
              >
                <FaSave />
                {snapshotBusy ? "Generating..." : "Generate snapshot"}
              </button>
            </form>

            <p className="analytics-warning">
              Backend behaviour note: the current generation service calculates
              from all completed trades for this account and date range. The
              selected strategy run is stored as the snapshot reference; it does
              not currently filter those trades to that individual run.
            </p>

            {snapshotError && (
              <div className="analytics-error">{snapshotError}</div>
            )}
            {snapshotMessage && (
              <div className="analytics-success">{snapshotMessage}</div>
            )}
            {selectedRun && (
              <div className="analytics-selected-run">
                Selected:{" "}
                <strong>
                  {selectedRun.run_name || selectedRun.strategy_name}
                </strong>
                {selectedRun.strategy_version
                  ? ` · ${selectedRun.strategy_version}`
                  : ""}
              </div>
            )}
          </Panel>

          <Panel
            title="Saved snapshots"
            eyebrow="PERFORMANCE HISTORY"
            description="Persisted performance records associated with strategy runs on this account."
          >
            <MetricTable
              rowKey={(row) => row.id}
              rows={accountPerformanceRecords}
              columns={[
                {
                  key: "run",
                  label: "Strategy run",
                  render: (row) => {
                    const run = runById.get(String(row.strategy_run_id));
                    return (
                      <strong>
                        {run?.run_name ||
                          run?.strategy_name ||
                          String(row.strategy_run_id).slice(0, 8)}
                      </strong>
                    );
                  },
                },
                { key: "period", label: "Period", render: (row) => row.period },
                {
                  key: "generated_at",
                  label: "Generated",
                  render: (row) => dateLabel(row.generated_at),
                },
                {
                  key: "total_trades",
                  label: "Trades",
                  render: (row) => number(row.total_trades, 0),
                },
                {
                  key: "net_profit",
                  label: "Net profit",
                  render: (row) => (
                    <span
                      className={
                        asNumber(row.net_profit) >= 0 ? "positive" : "negative"
                      }
                    >
                      {money(row.net_profit, currency)}
                    </span>
                  ),
                },
                {
                  key: "win_rate",
                  label: "Win rate",
                  render: (row) => percent(row.win_rate),
                },
                {
                  key: "profit_factor",
                  label: "Profit factor",
                  render: (row) => row.profit_factor ?? "—",
                },
                {
                  key: "max_drawdown_percent",
                  label: "Max drawdown",
                  render: (row) => percent(row.max_drawdown_percent),
                },
                {
                  key: "actions",
                  label: "Actions",
                  render: (row) => (
                    <button
                      type="button"
                      className="analytics-icon-button"
                      onClick={() => deleteSnapshot(row.id)}
                      disabled={deletingId === row.id}
                      aria-label="Delete performance snapshot"
                      title="Delete snapshot"
                    >
                      <FaTrash />
                    </button>
                  ),
                },
              ]}
              emptyText="No saved performance snapshots exist for this account."
            />
          </Panel>
        </>
      )}

      <footer className="analytics-footer">
        <span>
          Account: {activeAccount?.account_name || activeAccount?.login || "—"}
        </span>
        <span>Currency: {currency}</span>
        <span>
          {loading
            ? "Updating analytics..."
            : `Updated ${new Date().toLocaleTimeString()}`}
        </span>
        <button
          type="button"
          onClick={() => setReload((value) => value + 1)}
          disabled={!accountId || loading}
        >
          <FaSyncAlt className={loading ? "analytics-spin" : ""} /> Refresh data
        </button>
      </footer>
    </main>
  );
};

export default Analytics;
