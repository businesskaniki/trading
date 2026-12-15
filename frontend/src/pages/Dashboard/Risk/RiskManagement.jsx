import { useEffect, useState } from "react";
import { useDispatch, useSelector } from "react-redux";
import { FaShieldAlt, FaSave } from "react-icons/fa";

import { fetchAccounts } from "../../../redux/dashboard/accounts/accountsThunks";
import {
  fetchRiskProfile,
  updateRiskProfile,
  fetchFtmoChallenge,
  configureFtmoChallenge,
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

  values.ftmo_protection_enabled = Boolean(profile.ftmo_protection_enabled);

  return values;
};

const RiskManagement = () => {
  const dispatch = useDispatch();

  const { accounts = [], selectedAccount } = useSelector(
    (state) => state.accounts,
  );

  const {
    profile,
    loading,
    saving,
    saved,
    error,
    ftmoChallenge,
    ftmoChallengeAccountId,
    ftmoChallengeLoading,
    ftmoChallengeSaving,
    ftmoChallengeError,
    ftmoChallengeSaved,
  } = useSelector((state) => state.risk);

  const [accountId, setAccountId] = useState("");
  const [form, setForm] = useState({});
  const [ftmoInitialCapital, setFtmoInitialCapital] = useState("");
  const [ftmoPhase, setFtmoPhase] = useState("CHALLENGE");

  const selectedTradingAccount = accounts.find(
    (account) => String(account.id) === String(accountId),
  );

  const challengeBelongsToSelectedAccount =
    Boolean(accountId) && String(ftmoChallengeAccountId) === String(accountId);

  const challengeConfigured =
    challengeBelongsToSelectedAccount && Boolean(ftmoChallenge);

  // ----------------------------------------------------------
  // Load accounts
  // ----------------------------------------------------------

  useEffect(() => {
    dispatch(fetchAccounts());
  }, [dispatch]);

  // ----------------------------------------------------------
  // Default to the globally selected account.
  // Otherwise prefer a connected account.
  // ----------------------------------------------------------

  useEffect(() => {
    if (!accountId && accounts.length > 0) {
      const preferredAccount =
        accounts.find(
          (account) => String(account.id) === String(selectedAccount?.id),
        ) ||
        accounts.find((account) => account.status === "CONNECTED") ||
        accounts[0];

      setAccountId(preferredAccount.id);
    }
  }, [accounts, selectedAccount, accountId]);

  // ----------------------------------------------------------
  // Load account-specific risk and FTMO configuration
  // ----------------------------------------------------------

  useEffect(() => {
    if (accountId) {
      dispatch(fetchRiskProfile(accountId));
      dispatch(fetchFtmoChallenge(accountId));

      setFtmoInitialCapital("");
      setFtmoPhase("CHALLENGE");
    }
  }, [dispatch, accountId]);

  // ----------------------------------------------------------
  // Populate general risk form
  // ----------------------------------------------------------

  useEffect(() => {
    if (profile) {
      setForm(createFormFromProfile(profile));
    }
  }, [profile]);

  // ----------------------------------------------------------
  // Populate FTMO setup fields from saved configuration
  // ----------------------------------------------------------

  useEffect(() => {
    if (!challengeBelongsToSelectedAccount || !ftmoChallenge) {
      return;
    }

    setFtmoInitialCapital(String(ftmoChallenge.initial_capital ?? ""));
    setFtmoPhase(ftmoChallenge.phase || "CHALLENGE");
  }, [challengeBelongsToSelectedAccount, ftmoChallenge]);

  // ----------------------------------------------------------
  // Update general risk form fields
  // ----------------------------------------------------------

  const updateField = (key, value) => {
    setForm((current) => ({
      ...current,
      [key]: value,
    }));
  };

  // ----------------------------------------------------------
  // FTMO protection toggle with immediate persistence
  // ----------------------------------------------------------

  const handleFtmoProtectionChange = async (enabled) => {
    if (!accountId || !profile || saving) {
      return;
    }

    const previousValue = Boolean(form.ftmo_protection_enabled);

    updateField("ftmo_protection_enabled", enabled);

    try {
      await dispatch(
        updateRiskProfile({
          accountId,
          data: {
            ftmo_protection_enabled: enabled,
          },
        }),
      ).unwrap();
    } catch {
      updateField("ftmo_protection_enabled", previousValue);
    }
  };

  // ----------------------------------------------------------
  // Save general risk settings
  // ----------------------------------------------------------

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

    data.ftmo_protection_enabled = Boolean(form.ftmo_protection_enabled);

    dispatch(
      updateRiskProfile({
        accountId,
        data,
      }),
    );
  };

  // ----------------------------------------------------------
  // Configure FTMO challenge baseline
  // ----------------------------------------------------------

  const submitFtmoChallenge = () => {
    if (!accountId || challengeConfigured || ftmoChallengeSaving) {
      return;
    }

    const initialCapital = Number(ftmoInitialCapital);

    if (!Number.isFinite(initialCapital) || initialCapital <= 0) {
      return;
    }

    if (!["CHALLENGE", "VERIFICATION"].includes(ftmoPhase)) {
      return;
    }

    dispatch(
      configureFtmoChallenge({
        accountId,
        data: {
          initial_capital: initialCapital,
          phase: ftmoPhase,
        },
      }),
    );
  };

  const formatCapital = (value) => {
    const currency =
      selectedTradingAccount?.currency ||
      selectedTradingAccount?.currency_code ||
      "";

    const amount = Number(value);

    if (!Number.isFinite(amount)) {
      return String(value ?? "");
    }

    return `${currency ? `${currency} ` : ""}${amount.toLocaleString(
      undefined,
      {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      },
    )}`;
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

          {/* FTMO CHALLENGE SETUP */}

          <section>
            <h2>FTMO Challenge Setup</h2>

            <p>
              Configure the original capital and current phase of this FTMO
              2-Step Swing account. The original capital is stored as a
              permanent baseline and is not inferred from the current account
              balance.
            </p>

            {ftmoChallengeLoading && (
              <div className="risk-empty">
                Loading FTMO challenge configuration...
              </div>
            )}

            {ftmoChallengeError && (
              <div className="dashboard-error">{ftmoChallengeError}</div>
            )}

            {!ftmoChallengeLoading &&
              challengeBelongsToSelectedAccount &&
              !ftmoChallenge && (
                <div className="risk-form__grid">
                  <label>
                    Original challenge capital
                    <input
                      type="number"
                      required
                      min="0.01"
                      step="0.01"
                      value={ftmoInitialCapital}
                      disabled={ftmoChallengeSaving}
                      placeholder="e.g. 50000"
                      onChange={(event) =>
                        setFtmoInitialCapital(event.target.value)
                      }
                    />
                  </label>

                  <label>
                    Challenge phase
                    <select
                      value={ftmoPhase}
                      disabled={ftmoChallengeSaving}
                      onChange={(event) => setFtmoPhase(event.target.value)}
                    >
                      <option value="CHALLENGE">Challenge</option>
                      <option value="VERIFICATION">Verification</option>
                    </select>
                  </label>

                  <div>
                    <button
                      type="button"
                      disabled={
                        ftmoChallengeSaving ||
                        !Number.isFinite(Number(ftmoInitialCapital)) ||
                        Number(ftmoInitialCapital) <= 0
                      }
                      onClick={submitFtmoChallenge}
                    >
                      {ftmoChallengeSaving
                        ? "Saving challenge..."
                        : "Save challenge configuration"}
                    </button>
                  </div>
                </div>
              )}

            {challengeConfigured && (
              <div className="risk-form__grid">
                <label>
                  Original challenge capital
                  <input
                    type="text"
                    value={formatCapital(ftmoChallenge.initial_capital)}
                    disabled
                    readOnly
                  />
                </label>

                <label>
                  Challenge phase
                  <input
                    type="text"
                    value={ftmoChallenge.phase}
                    disabled
                    readOnly
                  />
                </label>

                <label>
                  Challenge status
                  <input
                    type="text"
                    value={ftmoChallenge.challenge_status}
                    disabled
                    readOnly
                  />
                </label>

                <label>
                  Trading days completed
                  <input
                    type="text"
                    value={String(ftmoChallenge.trading_days_count ?? 0)}
                    disabled
                    readOnly
                  />
                </label>

                <label>
                  Protection lock status
                  <input
                    type="text"
                    value={
                      ftmoChallenge.trading_locked ? "LOCKED" : "NOT LOCKED"
                    }
                    disabled
                    readOnly
                  />
                </label>
              </div>
            )}

            {ftmoChallengeSaved && (
              <p className="risk-form__hint">
                FTMO challenge configuration saved.
              </p>
            )}

            {challengeConfigured && (
              <p className="risk-form__hint">
                The original capital and initial phase are fixed for this
                challenge. They cannot be overwritten through this setup form.
              </p>
            )}

            {!ftmoChallengeLoading && !challengeBelongsToSelectedAccount && (
              <p className="risk-form__hint">
                Waiting for the selected account's FTMO configuration.
              </p>
            )}
          </section>

          {/* FTMO CHALLENGE PROTECTION */}

          <section>
            <h2>FTMO Challenge Protection</h2>

            <p>
              Optional account-specific protection for the FTMO 2-Step Swing
              challenge. This setting operates independently of general AQE risk
              management.
            </p>

            <div className="risk-form__toggles">
              <label className="risk-toggle">
                <input
                  type="checkbox"
                  checked={Boolean(form.ftmo_protection_enabled)}
                  disabled={
                    saving ||
                    ftmoChallengeLoading ||
                    (!challengeConfigured && !form.ftmo_protection_enabled)
                  }
                  onChange={(event) =>
                    handleFtmoProtectionChange(event.target.checked)
                  }
                />
                Enable FTMO 2-Step Swing protection
              </label>
            </div>

            {!challengeConfigured && (
              <p className="risk-form__hint">
                Configure the original challenge capital and phase before
                enabling FTMO protection.
              </p>
            )}

            <p className="risk-form__hint">
              The setting is saved per trading account. Live FTMO execution
              enforcement is still being implemented; enabling this setting does
              not yet activate execution protection.
            </p>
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