"""Metrics layer: performance statistics for monthly backtest return series.

Phase 3 provides the point statistics the engine and notebook need (annualized
Sharpe, max drawdown, CAGR, equity curve). The statistical-rigor machinery —
factor regression, deflated Sharpe ratio, block bootstrap — is Phase 5 work and
lands in this module later.

Reproducibility (CLAUDE.md pinned convention): every stochastic procedure in
this project uses BOOTSTRAP_SEED below — fixed, named, defined ONCE here.
Nothing in Phase 3 is stochastic; the constant exists now so Phase 5 has no
excuse to define its own.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

PERIODS_PER_YEAR = 12  # monthly strategy returns throughout this project

# Fixed, named seed for ALL stochastic procedures (the Phase 5 block bootstrap).
# The value is arbitrary but frozen — do not reseed elsewhere.
BOOTSTRAP_SEED = 19930331


def annualized_sharpe(returns: pd.Series, rf_per_period: float | pd.Series = 0.0) -> float:
    """Annualized Sharpe of a monthly return series: mean/std of excess × √12.

    ``rf_per_period`` defaults to 0 for the engine's trials-log entry (labelled
    ``sharpe_net_rf0`` there for exactly this reason). REPORTED Sharpes in
    Phases 4-5 must pass the Ken French monthly RF series instead — the pinned
    risk-free convention in CLAUDE.md.

    Uses the sample std (ddof=1). Returns NaN for fewer than 2 observations or
    zero variance rather than raising, so degenerate runs still get logged.
    """
    excess = returns - rf_per_period
    if len(excess) < 2:
        return float("nan")
    sd = float(excess.std(ddof=1))
    if sd == 0.0 or np.isnan(sd):
        return float("nan")
    return float(excess.mean()) / sd * float(np.sqrt(PERIODS_PER_YEAR))


def win_rate(returns: pd.Series) -> float:
    """Fraction of periods with a strictly positive return (NaN if empty).

    Computed on NET returns when reported (CLAUDE.md: no zero-cost metrics).
    """
    if len(returns) == 0:
        return float("nan")
    return float((returns > 0).mean())


def equity_curve(returns: pd.Series, initial: float = 1.0) -> pd.Series:
    """Compound a per-period return series into an equity curve."""
    return initial * (1.0 + returns).cumprod()


def max_drawdown(returns: pd.Series) -> float:
    """Maximum peak-to-trough drawdown of the compounded curve (≤ 0)."""
    curve = equity_curve(returns)
    return float((curve / curve.cummax() - 1.0).min())


def cagr(returns: pd.Series, periods_per_year: int = PERIODS_PER_YEAR) -> float:
    """Compound annual growth rate implied by a per-period return series."""
    n = len(returns)
    if n == 0:
        return float("nan")
    total = float((1.0 + returns).prod())
    if total <= 0:
        return float("nan")
    return total ** (periods_per_year / n) - 1.0
