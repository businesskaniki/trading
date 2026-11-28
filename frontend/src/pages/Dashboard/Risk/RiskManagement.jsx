import { useEffect, useState } from "react";
import { useDispatch, useSelector } from "react-redux";
import { FaShieldAlt, FaSave } from "react-icons/fa";

import { fetchAccounts } from "../../../redux/dashboard/accounts/accountsThunks";
import {
  fetchRiskProfile,
  updateRiskProfile,
} from "../../../redux/dashboard/riskThunks";

import "../../../css/risk.css";

const numericFields = [
  {
    key: "risk_per_trade",
    label: "Risk per trade (%)",
    percentage: true,
    min: "0.01",
    max: "100",
    step: "0.01",
  },
  {
    key: "max_risk_per_trade",
    label: "Maximum risk per trade (%)",
    percentage: true,
    min: "0.01",
    max: "100",
    step: "0.01",
  },
  {
    key: "max_portfolio_risk",
    label: "Maximum portfolio risk (%)",
    percentage: true,
    min: "0.01",
    max: "100",
    step: "0.01",
  },
  {
    key: "max_daily_loss",
    label: "Maximum daily loss (%)",
    percentage: true,
    min: "0.01",
    max: "100",
    step: "0.01",
  },
  {
    key: "max_drawdown",
    label: "Maximum drawdown (%)",
    percentage: true,
    min: "0.01",
    max: "100",
    step: "0.01",
  },
  {
    key: "max_open_positions",
    label: "Maximum open positions",
    min: "1",
    step: "1",
  },
  {
    key: "max_positions_per_symbol",
    label: "Maximum positions per symbol",
    min: "1",
    step: "1",
  },
  {
    key: "min_position_size",
    label: "Minimum position size",
    min: "0.00000001",
    step: "0.01",
  },
  {
    key: "max_position_size",
    label: "Maximum position size",
    min: "0.00000001",
    step: "0.01",
  },
  {
    key: "max_portfolio_exposure",
    label: "Maximum portfolio exposure (× equity)",
    min: "0.01",
    step: "0.1",
  },
  {
    key: "max_symbol_exposure",
    label: "Maximum symbol exposure (× equity)",
    min: "0.01",
    step: "0.1",
  },
  {
    key: "max_strategy_exposure",
    label: "Maximum strategy exposure (× equity)",
    min: "0.01",
    step: "0.1",
  },
  {
    key: "min_risk_reward",
    label: "Minimum risk/reward ratio",
    min: "0.01",
    step: "0.1",
  },
];

const booleanFields = [
  {
    key: "enforce_daily_loss_limit",
    label: "Enforce daily loss limit",
  },
  {
    key: "enforce_drawdown_limit",
    label: "Enforce maximum drawdown limit",
  },
  {
    key: "require_stop_loss",
    label: "Require a stop loss for every trade",
  },
];

const createFormFromProfile = (profile) => {
  const values = {};

  numericFields.forEach((field) => {
    const value = Number(profile[field.key]);

    values[field.key] = String(field.percentage ? value * 100 : value);
  });

  booleanFields.forEach((field) => {
    values[field.key] = Boolean(profile[field.key]);
  });

  return values;
};

const RiskManagement = () => {
  const dispatch = useDispatch();

  const { accounts = [] } = useSelector((state) => state.accounts);

  const { profile, loading, saving, saved, error } = useSelector(
    (state) => state.risk,
  );

  const [accountId, setAccountId] = useState("");
  const [form, setForm] = useState({});

  useEffect(() => {
    dispatch(fetchAccounts());
  }, [dispatch]);

  useEffect(() => {
    if (!accountId && accounts.length > 0) {
      setAccountId(accounts[0].id);
    }
  }, [accounts, accountId]);

  useEffect(() => {
    if (accountId) {
      dispatch(fetchRiskProfile(accountId));
    }
  }, [dispatch, accountId]);

  useEffect(() => {
    if (profile) {
      setForm(createFormFromProfile(profile));
    }
  }, [profile]);

  const updateField = (key, value) => {
    setForm((current) => ({
      ...current,
      [key]: value,
    }));
  };

  const submit = (event) => {
    event.preventDefault();

    if (!accountId || !profile) {
      return;
    }

    const data = {};

    for (const field of numericFields) {
      const enteredValue = Number(form[field.key]);

      if (!Number.isFinite(enteredValue) || enteredValue < Number(field.min)) {
        return;
      }

      data[field.key] = field.percentage ? enteredValue / 100 : enteredValue;
    }

    for (const field of booleanFields) {
      data[field.key] = Boolean(form[field.key]);
    }

    dispatch(
      updateRiskProfile({
        accountId,
        data,
      }),
    );
  };

  return (
    <main className="risk-page">
      <header className="risk-page__header">
        <div>
          <span className="dashboard-eyebrow">RISK ENGINE</span>

          <h1>Risk Management</h1>

          <p>
            Configure the limits evaluated before automated trades are approved
            for execution.
          </p>
        </div>

        <FaShieldAlt />
      </header>

      <div className="risk-page__toolbar">
        <label>
          Trading account
          <select
            value={accountId}
            onChange={(event) => setAccountId(event.target.value)}
          >
            <option value="">Select account</option>

            {accounts.map((account) => (
              <option key={account.id} value={account.id}>
                {account.account_name ||
                  account.account_number ||
                  account.login ||
                  account.id}
              </option>
            ))}
          </select>
        </label>
      </div>

      {error && <div className="dashboard-error">{error}</div>}

      {loading && <div className="risk-empty">Loading risk profile...</div>}

      {!accountId && !loading && (
        <div className="risk-empty">
          Select a trading account to configure its risk limits.
        </div>
      )}

      {!loading && profile && accountId && (
        <form className="risk-form" onSubmit={submit}>
          <section>
            <h2>Trade and portfolio risk</h2>

            <div className="risk-form__grid">
              {numericFields
                .filter((field) =>
                  [
                    "risk_per_trade",
                    "max_risk_per_trade",
                    "max_portfolio_risk",
                  ].includes(field.key),
                )
                .map((field) => (
                  <label key={field.key}>
                    {field.label}

                    <input
                      type="number"
                      required
                      min={field.min}
                      max={field.max}
                      step={field.step}
                      value={form[field.key] ?? ""}
                      disabled={saving}
                      onChange={(event) =>
                        updateField(field.key, event.target.value)
                      }
                    />
                  </label>
                ))}
            </div>
          </section>

          <section>
            <h2>Loss and drawdown protection</h2>

            <div className="risk-form__grid">
              {numericFields
                .filter((field) =>
                  ["max_daily_loss", "max_drawdown"].includes(field.key),
                )
                .map((field) => (
                  <label key={field.key}>
                    {field.label}

                    <input
                      type="number"
                      required
                      min={field.min}
                      max={field.max}
                      step={field.step}
                      value={form[field.key] ?? ""}
                      disabled={saving}
                      onChange={(event) =>
                        updateField(field.key, event.target.value)
                      }
                    />
                  </label>
                ))}
            </div>

            <div className="risk-form__toggles">
              {booleanFields
                .filter((field) =>
                  [
                    "enforce_daily_loss_limit",
                    "enforce_drawdown_limit",
                  ].includes(field.key),
                )
                .map((field) => (
                  <label className="risk-toggle" key={field.key}>
                    <input
                      type="checkbox"
                      checked={Boolean(form[field.key])}
                      disabled={saving}
                      onChange={(event) =>
                        updateField(field.key, event.target.checked)
                      }
                    />

                    {field.label}
                  </label>
                ))}
            </div>
          </section>

          <section>
            <h2>Position limits and sizing</h2>

            <div className="risk-form__grid">
              {numericFields
                .filter((field) =>
                  [
                    "max_open_positions",
                    "max_positions_per_symbol",
                    "min_position_size",
                    "max_position_size",
                  ].includes(field.key),
                )
                .map((field) => (
                  <label key={field.key}>
                    {field.label}

                    <input
                      type="number"
                      required
                      min={field.min}
                      step={field.step}
                      value={form[field.key] ?? ""}
                      disabled={saving}
                      onChange={(event) =>
                        updateField(field.key, event.target.value)
                      }
                    />
                  </label>
                ))}
            </div>
          </section>

          <section>
            <h2>Exposure limits</h2>

            <p>
              Exposure limits are multiples of account equity, not percentages
              of trade risk.
            </p>

            <div className="risk-form__grid">
              {numericFields
                .filter((field) =>
                  [
                    "max_portfolio_exposure",
                    "max_symbol_exposure",
                    "max_strategy_exposure",
                  ].includes(field.key),
                )
                .map((field) => (
                  <label key={field.key}>
                    {field.label}

                    <input
                      type="number"
                      required
                      min={field.min}
                      step={field.step}
                      value={form[field.key] ?? ""}
                      disabled={saving}
                      onChange={(event) =>
                        updateField(field.key, event.target.value)
                      }
                    />
                  </label>
                ))}
            </div>
          </section>

          <section>
            <h2>Trade protection</h2>

            <div className="risk-form__grid">
              {numericFields
                .filter((field) => field.key === "min_risk_reward")
                .map((field) => (
                  <label key={field.key}>
                    {field.label}

                    <input
                      type="number"
                      required
                      min={field.min}
                      step={field.step}
                      value={form[field.key] ?? ""}
                      disabled={saving}
                      onChange={(event) =>
                        updateField(field.key, event.target.value)
                      }
                    />
                  </label>
                ))}
            </div>

            <div className="risk-form__toggles">
              <label className="risk-toggle">
                <input
                  type="checkbox"
                  checked={Boolean(form.require_stop_loss)}
                  disabled={saving}
                  onChange={(event) =>
                    updateField("require_stop_loss", event.target.checked)
                  }
                />
                Require a stop loss for every trade
              </label>
            </div>
          </section>

          <div className="risk-form__footer">
            <span>
              {saved
                ? "Risk profile saved."
                : "Changes apply to subsequent risk evaluations."}
            </span>

            <button type="submit" disabled={saving || loading}>
              <FaSave />

              {saving ? "Saving..." : "Save risk settings"}
            </button>
          </div>
        </form>
      )}

      {!loading && !profile && accountId && !error && (
        <div className="risk-empty">The risk profile has not been loaded.</div>
      )}
    </main>
  );
};

export default RiskManagement;
