"""Backtest engine: hand-rolled monthly rebalance loop, realistic costs, frozen IS guard.

Strategy design decisions (Phase 3, recorded per ROADMAP — not re-decided later)
--------------------------------------------------------------------------------
LONG-ONLY, top tercile. Two distinct reasons, both load-bearing:
1. Realism at retail scale: shorting sector ETFs requires a margin account,
   borrow availability, and financing costs this project has no data to model
   honestly; a long-only book is the strategy a retail account could actually run.
2. Momentum-crash risk (Daniel & Moskowitz 2016 — see research/literature_notes.md):
   momentum's catastrophic drawdowns live in the SHORT leg, whose betas spike after
   a market decline followed by a sharp rebound. A long-only design is structurally
   much less exposed to that failure mode. This is a reason, not a convenience.

WEIGHTING within the bucket: equal-weight (pinned in CLAUDE.md) — each of the
``bucket_size`` top-bucket names gets weight 1/bucket_size; the portfolio is fully
invested, no cash sleeve.

Timing — the lookahead guard (deliberate; do NOT "fix" this into a bug)
-----------------------------------------------------------------------
Rank on the month-T close; ENTER at the first trading day of month T+1, at the
OPEN. The close used to rank is never the price traded. Both prices come from the
SAME consistently-adjusted panel (Phase 1 pulls with auto_adjust=True), so this is
adjusted-close-to-adjusted-open — never adjusted close against a raw open, which
would inject phantom returns at every split/dividend while still technically
satisfying the rank/entry rule. Holding-period returns are open-to-open between
consecutive rebalances; the final period marks to the last in-window close.

Cost & turnover convention (pinned in CLAUDE.md — the ONE definition)
---------------------------------------------------------------------
At each rebalance, traded volume = Σᵢ |w_new,ᵢ − w_drifted,ᵢ|, where w_drifted are
the previous target weights drifted by holding-period returns to their
pre-rebalance values — the actual amount bought plus the actual amount sold, as a
fraction of portfolio value. Cost applied = (cost_bps / 10⁴) × traded volume,
multiplicatively at the rebalance: net = (1 − cost) × (1 + gross) − 1. This
charges both sides of every trade exactly once, with no factor-of-2 ambiguity.
The initial entry from cash is a real trade: traded volume = 1.0, and it is
charged. The FINAL exit is not: the last holding period marks to a close/open
price with no closing trade costed, since there is no rebalance after it to
measure a traded volume against — this is symmetric with the buy-and-hold
benchmark's own uncosted final mark, so the strategy-vs-benchmark comparison
is unbiased, but it means "both sides of every trade" is charged for every
trade except the very last one held. When "turnover" is reported standalone,
it is this same quantity,
labelled two-sided turnover.

In-sample freeze
----------------
``OOS_UNLOCKED`` is False until Phase 4. While frozen, run_backtest REFUSES any
request whose data window ends after data.IN_SAMPLE_END (raises ValueError before
touching a single price), and additionally re-slices the panel to the in-sample
window so it is physically incapable of reading past the split even if the guard
were bypassed. Phase 4 flips the flag in source, once, with parameters frozen.

Trials log
----------
The append to research/trials_log.csv lives INSIDE run_backtest (CLAUDE.md), so a
notebook one-off cannot bypass it: every run — good, bad, or discarded — lands in
the log. ``is_signal_trial`` is decided by the engine, not the caller: a run is a
signal trial iff no earlier logged run used the same signal configuration
(universe, lookback, skip, n_buckets, data window). Cost-grid re-runs of an identical
signal configuration therefore log False automatically — varying the cost
assumption is not a search over signal parameters and must not inflate the
Phase 5 DSR trial count.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from src import metrics
from src.data import IN_SAMPLE_END
from src.signal import LOOKBACK_MONTHS, N_BUCKETS, SKIP_MONTHS, build_signal

# Flipped to True exactly once, HERE, in Phase 4, with all parameters already
# frozen on in-sample data (lookback/skip/buckets in signal.py, long-only
# equal-weight and the 10bps base cost in this module, the split date in
# data.py). The full-history run in notebooks/04_results.ipynb is the first and
# only unfreezing event; nothing may be re-tuned after this flip.
OOS_UNLOCKED = True

TRIALS_LOG_PATH = Path(__file__).resolve().parents[1] / "research" / "trials_log.csv"

_TRIALS_LOG_COLUMNS = [
    "timestamp_utc",
    "universe",
    "lookback_months",
    "skip_months",
    "n_buckets",
    "long_only",
    "cost_bps",
    "start_date",
    "end_date",
    "n_months",
    "sharpe_net_rf0",
    "is_signal_trial",
]

# The columns that define a SIGNAL configuration. cost_bps is deliberately
# absent: two runs differing only in cost assumption are the same signal trial.
#
# ``universe`` IS part of the key. Without it, running the same 12-1/tercile
# signal over the same dates on a DIFFERENT set of tickers produced a byte-
# identical key, so the second run logged is_signal_trial=False and vanished
# from the Phase 5 DSR trial count — a silent undercount of exactly the
# comparison ROADMAP.md parks as the next robustness check ("the 11-ETF modern
# universe ... as a robustness check against the original-9 result").
_SIGNAL_KEY = [
    "universe",
    "lookback_months",
    "skip_months",
    "n_buckets",
    "start_date",
    "end_date",
]

# Rows written before ``universe`` existed all came from the only universe this
# repo has ever run; backfilling them with it keeps them comparable instead of
# making every historical row look like a brand-new signal trial (which would
# silently inflate the DSR trial count on the next run).
_LEGACY_UNIVERSE = "XLB,XLE,XLF,XLI,XLK,XLP,XLU,XLV,XLY"


def universe_key(tickers) -> str:
    """Order-independent fingerprint of the traded universe for the trials log."""
    return ",".join(sorted(tickers))


def _require_complete_prices(close: pd.DataFrame, open_: pd.DataFrame) -> None:
    """Refuse to backtest a panel with holes in the two fields the engine reads.

    The Phase 1 quality gate (``data.data_quality_report``) lives in
    ``notebooks/01_data.ipynb`` and was never enforced at the engine boundary,
    so a panel that FAILS the project's own gate still ran here to completion
    and produced plausible-looking numbers. The realistic way that happens is
    not a corrupt file but a truncated pull: ``data.fetch_prices`` caches
    whatever the first successful response contained, and a short response
    (rate limit, reset mid-transfer) is cached as though complete — observed
    live, with XLY 2 days short of the other eight, one of them a month-end
    ranking date.

    A hole is never silently survivable here: a missing entry/exit OPEN would
    make one holding period's return NaN, and a missing month-end CLOSE would
    void that month's ranking. Both are data errors, so this raises and names
    the offenders rather than letting the run continue.
    """
    for field, block in (("Close", close), ("Open", open_)):
        holes = block.isna().sum()
        bad = holes[holes > 0]
        if not bad.empty:
            first = block.index[block.isna().any(axis=1).to_numpy()][0].date()
            raise ValueError(
                f"panel has missing {field} values and cannot be backtested: "
                f"{bad.to_dict()} (first offending date {first}). This usually "
                "means a truncated cached pull — re-fetch with "
                "data.fetch_prices(force_refresh=True) and re-run "
                "data.data_quality_report before backtesting."
            )


def drift_weights(weights: pd.Series, asset_returns: pd.Series) -> pd.Series:
    """Portfolio weights after a holding period's returns, before rebalancing.

    w_drifted,ᵢ = wᵢ(1+rᵢ) / Σⱼ wⱼ(1+rⱼ) — the pre-rebalance weights the pinned
    turnover convention measures trades against.
    """
    grown = weights * (1.0 + asset_returns)
    total = float(grown.sum())
    if total <= 0.0:
        raise ValueError("portfolio value non-positive after drift — bad input returns")
    return grown / total


def traded_volume(new_weights: pd.Series, drifted_old: pd.Series) -> float:
    """Two-sided traded volume Σᵢ|Δwᵢ| — THE pinned turnover definition (CLAUDE.md)."""
    return float((new_weights - drifted_old).abs().sum())


@dataclass(frozen=True)
class BacktestResult:
    """Everything Phase 3's DoD asks the engine to track and output."""

    monthly: pd.DataFrame  # index: holding month (Period[M]); columns: entry_date,
    #                        gross_return, net_return, turnover, cost
    weights: pd.DataFrame  # index: holding month; target weights held that month
    config: dict  # the exact parameters this run used
    sharpe_net_rf0: float  # annualized Sharpe of net returns at rf=0 (log value)


def run_backtest(
    panel: pd.DataFrame,
    *,
    lookback: int = LOOKBACK_MONTHS,
    skip: int = SKIP_MONTHS,
    n_buckets: int = N_BUCKETS,
    cost_bps: float = 10.0,
    start: str | pd.Timestamp | None = None,
    end: str | pd.Timestamp | None = None,
    trials_log_path: Path | str | None = None,
) -> BacktestResult:
    """Run the monthly-rebalanced long-only momentum backtest on ``panel``.

    ``panel`` is the Phase 1 (Field, Ticker) daily panel — consistently adjusted
    OHLCV. ``start``/``end`` optionally narrow the data window. While the OOS
    freeze is active (OOS_UNLOCKED=False), any window ending after
    data.IN_SAMPLE_END is refused with ValueError before any price is read;
    callers should pass ``data.in_sample(panel)`` or an explicit in-sample ``end``.

    ``trials_log_path`` exists so unit tests can redirect the append to a temp
    file — production callers must leave it at the default. The append itself
    always happens; there is no flag to disable it.
    """
    if cost_bps < 0:
        raise ValueError(f"cost_bps must be >= 0, got {cost_bps}")

    # ---- In-sample freeze guard: refuse first, then slice (belt AND suspenders).
    in_sample_end = pd.Timestamp(IN_SAMPLE_END)
    requested_end = pd.Timestamp(end) if end is not None else panel.index.max()
    if not OOS_UNLOCKED and requested_end > in_sample_end:
        raise ValueError(
            f"Refusing to read past the frozen in-sample end {IN_SAMPLE_END}: "
            f"requested window ends {requested_end.date()}. Pass data.in_sample(panel) "
            f"or an in-sample `end`. The OOS window is Phase 4 only (OOS_UNLOCKED)."
        )
    panel = panel.loc[start:end]
    if not OOS_UNLOCKED:
        panel = panel.loc[:in_sample_end]  # physically incapable of reading past it
    if panel.empty:
        raise ValueError("empty data window after slicing")

    close = panel["Close"]
    open_ = panel["Open"]
    _require_complete_prices(close, open_)
    tickers = list(close.columns)
    bucket_size = len(tickers) // n_buckets

    # ---- Signal: rank on month-T close (skip>=1 keeps month T itself out of the score).
    _, buckets = build_signal(close, lookback=lookback, skip=skip, n_buckets=n_buckets)
    valid = buckets.notna().all(axis=1)
    # Long-only: equal weight on the top bucket, zero elsewhere (see module docstring).
    targets = buckets.eq(1.0).astype(float).div(bucket_size)

    # ---- Rebalance schedule: signal at month-T close -> trade at first open of T+1.
    month_of_day = panel.index.to_period("M")
    first_day_of_month = pd.Series(panel.index, index=month_of_day).groupby(level=0).first()

    exec_dates: list[pd.Timestamp] = []
    weight_rows: list[pd.Series] = []
    for ts, row in targets[valid].iterrows():
        exec_month = ts.to_period("M") + 1
        if exec_month in first_day_of_month.index:  # signal in the final month has no
            exec_dates.append(first_day_of_month[exec_month])  # in-window T+1 open: dropped
            weight_rows.append(row)
    if not exec_dates:
        raise ValueError(
            f"window too short: no month has both {lookback} months of signal history "
            f"and a following month to trade in"
        )

    holding_months = pd.PeriodIndex([d.to_period("M") for d in exec_dates], freq="M")
    if not bool(np.all(holding_months[1:] == holding_months[:-1] + 1)):
        raise ValueError("non-consecutive holding months — hole in the signal or data upstream")

    # ---- Simulation: open-to-open holding periods; final period marks to last close.
    last_date = panel.index[-1]
    records = []
    drifted_prev = pd.Series(0.0, index=tickers)  # month 0 enters from 100% cash
    cost_rate = cost_bps / 10_000.0
    for k, (entry_date, w) in enumerate(zip(exec_dates, weight_rows, strict=True)):
        p_entry = open_.loc[entry_date]
        p_exit = open_.loc[exec_dates[k + 1]] if k + 1 < len(exec_dates) else close.loc[last_date]
        asset_ret = p_exit / p_entry - 1.0
        gross = float((w * asset_ret).sum())
        volume = traded_volume(w, drifted_prev)
        cost = cost_rate * volume
        net = (1.0 - cost) * (1.0 + gross) - 1.0
        records.append((entry_date, gross, net, volume, cost))
        drifted_prev = drift_weights(w, asset_ret)

    monthly = pd.DataFrame(
        records,
        index=holding_months,
        columns=["entry_date", "gross_return", "net_return", "turnover", "cost"],
    )
    monthly.index.name = "holding_month"
    weights = pd.DataFrame(weight_rows, index=holding_months)
    weights.index.name = "holding_month"

    sharpe_net_rf0 = metrics.annualized_sharpe(monthly["net_return"])
    config = {
        "universe": universe_key(tickers),
        "lookback_months": lookback,
        "skip_months": skip,
        "n_buckets": n_buckets,
        "long_only": True,
        "cost_bps": float(cost_bps),
        "start_date": str(panel.index[0].date()),
        "end_date": str(panel.index[-1].date()),
        "n_months": len(monthly),
    }

    # ---- Trials log: inside the engine, on every run, no opt-out (CLAUDE.md).
    _append_trials_log(
        Path(trials_log_path) if trials_log_path is not None else TRIALS_LOG_PATH,
        config,
        sharpe_net_rf0,
    )

    return BacktestResult(
        monthly=monthly, weights=weights, config=config, sharpe_net_rf0=sharpe_net_rf0
    )


def _append_trials_log(path: Path, config: dict, sharpe_net_rf0: float) -> None:
    """Append one row per run; the engine (not the caller) sets is_signal_trial."""
    if path.exists():
        log = pd.read_csv(path, dtype={"start_date": str, "end_date": str})
        if "universe" not in log.columns:
            log["universe"] = _LEGACY_UNIVERSE  # one-time migration, see above
    else:
        log = pd.DataFrame(columns=_TRIALS_LOG_COLUMNS)

    seen_before = bool(
        np.all([log[k] == config[k] for k in _SIGNAL_KEY], axis=0).any() if len(log) else False
    )
    row = {
        "timestamp_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        **{k: config[k] for k in _TRIALS_LOG_COLUMNS if k in config},
        "sharpe_net_rf0": sharpe_net_rf0,
        "is_signal_trial": not seen_before,
    }
    log = pd.concat([log, pd.DataFrame([row])], ignore_index=True)[_TRIALS_LOG_COLUMNS]
    path.parent.mkdir(parents=True, exist_ok=True)
    log.to_csv(path, index=False)
