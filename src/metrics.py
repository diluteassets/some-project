"""Metrics layer: performance statistics for monthly backtest return series.

Phase 3 provides the point statistics the engine and notebook need (annualized
Sharpe, max drawdown, CAGR, equity curve). Phase 5 adds the statistical-rigor
machinery: a Carhart 6-factor regression with HAC standard errors, the
deflated Sharpe ratio (Bailey & Lopez de Prado 2014), and a block-bootstrap
Sharpe confidence interval.

Reproducibility (CLAUDE.md pinned convention): every stochastic procedure in
this project uses BOOTSTRAP_SEED below — fixed, named, defined ONCE here. The
Phase 5 block bootstrap is the only stochastic procedure in the project and
must reseed from here, not define its own seed.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.stats import norm
from statsmodels.regression.linear_model import OLS
from statsmodels.tools import add_constant

PERIODS_PER_YEAR = 12  # monthly strategy returns throughout this project

# Fixed, named seed for ALL stochastic procedures (the Phase 5 block bootstrap).
# The value is arbitrary but frozen — do not reseed elsewhere.
BOOTSTRAP_SEED = 19930331

# Block length for the Phase 5 block bootstrap, in months. Chosen up front
# (not tuned against the result) as "a few months": long enough to preserve
# the strategy's own monthly-rebalance autocorrelation structure (the 12-1
# formation window means adjacent months' signals overlap by 10 of 11
# lookback months), short enough that a ~100-month OOS window still yields
# many distinct blocks. The notebook reports the sample autocorrelation of
# the OOS return series alongside this choice so it can be checked, not just
# asserted.
DEFAULT_BLOCK_LENGTH = 3


def annualized_sharpe(returns: pd.Series, rf_per_period: float | pd.Series = 0.0) -> float:
    """Annualized Sharpe of a monthly return series: mean/std of excess × √12.

    ``rf_per_period`` defaults to 0 for the engine's trials-log entry (labelled
    ``sharpe_net_rf0`` there for exactly this reason). REPORTED Sharpes in
    Phases 4-5 must pass the Ken French monthly RF series instead — the pinned
    risk-free convention in CLAUDE.md.

    When ``rf_per_period`` is a Series it must share ``returns``' exact index:
    ``returns - rf_per_period`` otherwise auto-aligns on the index UNION and
    silently drops any non-overlapping months from the mean/std via pandas'
    skipna reduction, rather than raising the way ``factor_regression`` and the
    paired bootstrap do on the same class of misalignment.

    Uses the sample std (ddof=1). Returns NaN for fewer than 2 observations or
    zero variance rather than raising, so degenerate runs still get logged.
    """
    if isinstance(rf_per_period, pd.Series) and not returns.index.equals(rf_per_period.index):
        raise ValueError(
            "returns and rf_per_period must share an identical index; "
            "align/intersect explicitly before calling annualized_sharpe"
        )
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


def max_drawdown(returns: pd.Series, initial: float = 1.0) -> float:
    """Maximum peak-to-trough drawdown of the compounded curve (≤ 0).

    The STARTING CAPITAL is itself the first peak. Seeding the running maximum
    at ``initial`` matters whenever the series opens with a loss: plain
    ``curve.cummax()`` would take the already-depressed first value as the
    first peak and report a 0% drawdown at a point where the investor is
    genuinely down, understating the drawdown for as long as the curve stays
    below where it started. ``quantstats`` — this project's independent
    cross-check — prepends the same baseline, so without this the two
    libraries silently disagree on exactly that class of series (CLAUDE.md:
    a disagreement is a bug to find, not a number to pick).
    """
    if len(returns) == 0:
        return float("nan")
    curve = equity_curve(returns, initial=initial)
    peak = curve.cummax().clip(lower=initial)
    return float((curve / peak - 1.0).min())


def cagr(returns: pd.Series, periods_per_year: int = PERIODS_PER_YEAR) -> float:
    """Compound annual growth rate implied by a per-period return series."""
    n = len(returns)
    if n == 0:
        return float("nan")
    total = float((1.0 + returns).prod())
    if total <= 0:
        return float("nan")
    return total ** (periods_per_year / n) - 1.0


# ---------------------------------------------------------------------------
# Phase 5 — factor regression (Carhart 6-factor, HAC standard errors)
# ---------------------------------------------------------------------------

CARHART6_FACTORS = ("Mkt-RF", "SMB", "HML", "RMW", "CMA", "UMD")


@dataclass(frozen=True)
class FactorRegressionResult:
    """Carhart 6-factor OLS of strategy excess returns, HAC (Newey-West) SEs."""

    alpha: float  # per-period (monthly) intercept, decimal
    alpha_annualized: float  # (1+alpha)**12 - 1
    alpha_tstat: float
    alpha_pvalue: float
    r_squared: float
    n_obs: int
    hac_lags: int
    betas: pd.Series  # factor loadings, indexed by factor name
    betas_tstat: pd.Series
    summary_text: str  # full statsmodels summary, for the write-up appendix


def _newey_west_lags(n_obs: int) -> int:
    """Newey-West style rule-of-thumb lag count: floor(4*(T/100)**(2/9)).

    This is the common FIXED rule of thumb often attributed to Newey & West
    (1994), not their data-dependent automatic bandwidth procedure (which
    estimates the optimal lag from the data's own AR structure). Using the
    fixed rule, chosen before looking at the regression output, keeps the lag
    count from being a hidden researcher degree of freedom that could be
    tuned to move the alpha t-stat. Floored at 1 lag so HAC is never silently
    equivalent to plain OLS for a short sample.
    """
    return max(1, int(np.floor(4.0 * (n_obs / 100.0) ** (2.0 / 9.0))))


def factor_regression(
    excess_returns: pd.Series,
    factors: pd.DataFrame,
    factor_cols: tuple[str, ...] = CARHART6_FACTORS,
) -> FactorRegressionResult:
    """Regress ``excess_returns`` (strategy return minus the Ken French RF,
    same period index) on the Carhart 6 factors, with Newey-West HAC standard
    errors (monthly strategy returns are autocorrelated; plain OLS SEs would
    overstate alpha's significance).

    ``excess_returns`` and ``factors`` must share an exact index (both
    Period[M]) — this function does not silently forward-fill or intersect,
    since a silent misalignment here would misattribute one month's return to
    another month's factor realization.
    """
    if not excess_returns.index.equals(factors.index):
        raise ValueError(
            "excess_returns and factors must share an identical index; "
            "align/intersect explicitly before calling factor_regression"
        )
    n = len(excess_returns)
    if n < len(factor_cols) + 2:
        raise ValueError(f"too few observations ({n}) for a {len(factor_cols)}-factor regression")

    X = add_constant(factors[list(factor_cols)], has_constant="add")
    hac_lags = _newey_west_lags(n)
    fit = OLS(excess_returns.to_numpy(), X.to_numpy(), missing="raise").fit(
        cov_type="HAC", cov_kwds={"maxlags": hac_lags, "use_correction": True}
    )
    params = pd.Series(fit.params, index=X.columns)
    tvalues = pd.Series(fit.tvalues, index=X.columns)
    pvalues = pd.Series(fit.pvalues, index=X.columns)

    alpha = float(params["const"])
    return FactorRegressionResult(
        alpha=alpha,
        alpha_annualized=float((1.0 + alpha) ** PERIODS_PER_YEAR - 1.0),
        alpha_tstat=float(tvalues["const"]),
        alpha_pvalue=float(pvalues["const"]),
        r_squared=float(fit.rsquared),
        n_obs=n,
        hac_lags=hac_lags,
        betas=params.drop("const"),
        betas_tstat=tvalues.drop("const"),
        summary_text=fit.summary(xname=list(X.columns)).as_text(),
    )


# ---------------------------------------------------------------------------
# Phase 5 — deflated Sharpe ratio (Bailey & Lopez de Prado, 2014)
# ---------------------------------------------------------------------------

_EULER_MASCHERONI = 0.5772156649015329


@dataclass(frozen=True)
class DeflatedSharpeResult:
    """Bailey & Lopez de Prado (2014) deflated Sharpe ratio."""

    sharpe_observed: float  # per-period (non-annualized) sample Sharpe
    sharpe_annualized: float
    sharpe_benchmark: float  # expected max Sharpe under the null of n_trials
    n_trials: int
    n_obs: int
    skew: float
    kurtosis: float  # Pearson convention (normal = 3), not pandas' excess
    dsr: float  # probability the TRUE Sharpe exceeds sharpe_benchmark


def expected_max_sharpe(sharpe_std: float, n_trials: int) -> float:
    """E[max of n_trials Sharpe ratios] under the null of zero true skill,
    via the Bailey & Lopez de Prado extreme-value approximation.

    n_trials <= 1 returns 0.0 by definition: with a single trial there is no
    multiple-comparisons inflation to correct for, so the null benchmark is
    just "a Sharpe ratio of zero," not an extreme-value estimate (the
    approximation's own (1 - 1/n_trials) term is undefined at n_trials=1).
    """
    if n_trials <= 1:
        return 0.0
    z1 = norm.ppf(1.0 - 1.0 / n_trials)
    z2 = norm.ppf(1.0 - 1.0 / (n_trials * np.e))
    return float(sharpe_std * ((1.0 - _EULER_MASCHERONI) * z1 + _EULER_MASCHERONI * z2))


def deflated_sharpe_ratio(
    returns: pd.Series,
    n_trials: int,
    sharpe_std: float | None = None,
    periods_per_year: int = PERIODS_PER_YEAR,
) -> DeflatedSharpeResult:
    """Deflated Sharpe ratio of ``returns`` (a per-period EXCESS return
    series — already net of the Ken French RF) against ``n_trials``
    effectively independent configurations tried.

    ``n_trials`` must come from ``research/trials_log.csv`` filtered to
    ``is_signal_trial == True`` (cost-grid re-runs of the same signal are not
    a search over signal parameters — CLAUDE.md) AND, per the Phase 4 note in
    ROADMAP.md, further filtered to ``end_date <= data.IN_SAMPLE_END`` (the
    Phase 4 full-history unfreezing run is a confirmatory run, not a search
    trial, and must not inflate the count). Callers computing that count
    belong in the notebook, not here — this function trusts the integer it's
    given.

    ``sharpe_std`` is the cross-trial standard deviation of Sharpe ratios,
    required only when ``n_trials > 1``; with this project's ``n_trials ==
    1`` it is unused (see ``expected_max_sharpe``).

    Formula (Bailey & Lopez de Prado 2014, eq. 7-8):
        DSR = Z[ (SR - SR0) * sqrt(T-1) / sqrt(1 - skew*SR + ((kurt-1)/4)*SR^2) ]
    where SR is the observed per-period Sharpe, SR0 is the null benchmark
    from ``expected_max_sharpe``, T is the observation count, and skew/kurt
    are the sample skewness and (Pearson, not excess) kurtosis of ``returns``
    — the correction for non-normal return distributions the plain Sharpe
    ratio ignores.
    """
    n = len(returns)
    if n < 4:
        raise ValueError("need at least 4 observations for a skew/kurtosis-adjusted DSR")
    if n_trials < 1:
        raise ValueError(f"n_trials must be >= 1, got {n_trials}")
    if n_trials > 1 and sharpe_std is None:
        raise ValueError("sharpe_std is required when n_trials > 1")

    mean, sd = float(returns.mean()), float(returns.std(ddof=1))
    if sd == 0.0 or np.isnan(sd):
        raise ValueError("degenerate return series (zero or undefined variance)")
    sr = mean / sd
    skew = float(returns.skew())
    kurt = float(returns.kurt()) + 3.0  # pandas' kurt() is excess; formula wants Pearson kurtosis

    sr0 = expected_max_sharpe(sharpe_std or 0.0, n_trials)
    denom = np.sqrt(max(1.0 - skew * sr + ((kurt - 1.0) / 4.0) * sr**2, 1e-12))
    z = (sr - sr0) * np.sqrt(n - 1) / denom
    dsr = float(norm.cdf(z))

    return DeflatedSharpeResult(
        sharpe_observed=sr,
        sharpe_annualized=sr * float(np.sqrt(periods_per_year)),
        sharpe_benchmark=sr0,
        n_trials=n_trials,
        n_obs=n,
        skew=skew,
        kurtosis=kurt,
        dsr=dsr,
    )


# ---------------------------------------------------------------------------
# Phase 5 — block bootstrap confidence interval on the Sharpe ratio
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BootstrapSharpeResult:
    """Circular block-bootstrap confidence interval on the annualized Sharpe."""

    point_estimate: float
    ci_low: float
    ci_high: float
    ci_level: float
    n_draws: int
    block_length: int
    seed: int
    draws: np.ndarray  # the full bootstrap distribution, for plotting/diagnostics


def _circular_block_draw(
    n: int, block_length: int, n_blocks: int, rng: np.random.Generator
) -> np.ndarray:
    """One circular-block-bootstrap resample of positional indices into [0, n).

    Shared by ``block_bootstrap_sharpe_ci`` and
    ``paired_block_bootstrap_sharpe_diff`` so both draw from the exact same
    resampling scheme — required for the paired function, where two series
    must be resampled with the SAME block starts on each draw to preserve
    their joint (correlated) structure, not just resampled independently.
    """
    starts = rng.integers(0, n, size=n_blocks)
    idx = (starts[:, None] + np.arange(block_length)[None, :]) % n  # circular wrap
    return idx.ravel()[:n]


def block_bootstrap_sharpe_ci(
    returns: pd.Series,
    block_length: int = DEFAULT_BLOCK_LENGTH,
    n_draws: int = 1000,
    ci_level: float = 0.95,
    seed: int = BOOTSTRAP_SEED,
    periods_per_year: int = PERIODS_PER_YEAR,
) -> BootstrapSharpeResult:
    """Circular block bootstrap on ``returns`` (a per-period EXCESS return
    series — already net of the Ken French RF), returning a CI on the
    annualized Sharpe ratio.

    A BLOCK bootstrap, not IID: plain IID resampling treats each month as
    exchangeable and destroys whatever autocorrelation is actually present —
    the same dependence the factor regression's HAC correction exists to
    account for. Ignoring it biases the CI width in whichever direction the
    autocorrelation's sign implies (understating it under the more textbook
    case of positive serial correlation; a series with negative
    autocorrelation, like this project's own OOS excess returns, would instead
    have its IID width overstated). The point is not "wider is more correct"
    but "an IID resample doesn't reflect the dependence structure the rest of
    this project's methodology (HAC) says is there," which the block bootstrap
    does regardless of sign. The circular variant (Politis & Romano) samples
    fixed-length blocks with
    wraparound at the series boundary, so every draw is achievable regardless
    of start point, then concatenates blocks until the resampled series
    reaches the original length. Fixed seed (``metrics.BOOTSTRAP_SEED``, per
    CLAUDE.md) makes this reproducible bit-for-bit.
    """
    n = len(returns)
    if n < 2:
        raise ValueError("need at least 2 observations to bootstrap")
    if not 1 <= block_length <= n:
        raise ValueError(f"block_length must be in [1, {n}], got {block_length}")

    values = returns.to_numpy()
    rng = np.random.default_rng(seed)
    n_blocks = int(np.ceil(n / block_length))

    draws = np.empty(n_draws)
    for i in range(n_draws):
        idx = _circular_block_draw(n, block_length, n_blocks, rng)
        sample = values[idx]
        sd = sample.std(ddof=1)
        draws[i] = np.nan if sd == 0.0 else sample.mean() / sd * np.sqrt(periods_per_year)

    # Degenerate (zero-variance) draws are vanishingly rare with real return
    # data; dropped rather than letting a NaN silently bias the CI.
    valid = draws[~np.isnan(draws)]
    alpha = 1.0 - ci_level
    lo, hi = np.quantile(valid, [alpha / 2.0, 1.0 - alpha / 2.0])
    point = annualized_sharpe(returns)

    return BootstrapSharpeResult(
        point_estimate=point,
        ci_low=float(lo),
        ci_high=float(hi),
        ci_level=ci_level,
        n_draws=len(valid),
        block_length=block_length,
        seed=seed,
        draws=valid,
    )


# ---------------------------------------------------------------------------
# Post-review addition — paired block bootstrap on a SHARPE DIFFERENCE
# ---------------------------------------------------------------------------
#
# ``block_bootstrap_sharpe_ci`` above answers "is this series' Sharpe
# distinguishable from zero." Comparing two such CIs (or a CI against a second
# series' point estimate) to ask "is A distinguishable from B" is a different,
# weaker test: whenever A and B are correlated -- as a momentum strategy and
# a buy-and-hold benchmark on the same underlying universe generally are --
# their MARGINAL Sharpe CIs overlap far more often than the paired DIFFERENCE
# actually varies, understating how precisely the comparison is known. The
# fix is to resample A and B TOGETHER, using the same block start positions
# on every draw (via ``_circular_block_draw``), so each draw's difference
# preserves whatever correlation the two series actually share -- this is the
# same logic as a paired t-test versus an unpaired one, extended to a
# block-bootstrap Sharpe-ratio setting.


@dataclass(frozen=True)
class PairedBootstrapDiffResult:
    """Paired circular-block-bootstrap CI on an annualized Sharpe DIFFERENCE."""

    point_estimate: float  # Sharpe(a) - Sharpe(b) on the actual data
    ci_low: float
    ci_high: float
    ci_level: float
    # SHARE OF BOOTSTRAP DRAWS in which the resampled Sharpe difference is
    # strictly positive — a descriptive property of the resampling distribution
    # of the ESTIMATOR, not P(true Sharpe of a > true Sharpe of b). Read it as
    # "this fraction of draws favored a", never as a probability that a is
    # genuinely better; the CI is what carries the inferential claim. (Ties
    # count as not-greater, so two identical series report 0.0, not 0.5.)
    prob_a_greater: float
    n_draws: int
    block_length: int
    seed: int
    draws: np.ndarray


def paired_block_bootstrap_sharpe_diff(
    returns_a: pd.Series,
    returns_b: pd.Series,
    block_length: int = DEFAULT_BLOCK_LENGTH,
    n_draws: int = 1000,
    ci_level: float = 0.95,
    seed: int = BOOTSTRAP_SEED,
    periods_per_year: int = PERIODS_PER_YEAR,
) -> PairedBootstrapDiffResult:
    """Paired circular block bootstrap CI on Sharpe(``returns_a``) minus
    Sharpe(``returns_b``) -- e.g. strategy minus benchmark, both as per-period
    EXCESS return series already net of the Ken French RF, on the SAME
    holding-month index.

    ``returns_a`` and ``returns_b`` must share an exact index -- this function
    does not silently align them, since a silent misalignment here would pair
    one series' month to the wrong month of the other, defeating the entire
    point of a paired resample.

    Each draw resamples both series with IDENTICAL block start positions
    (``_circular_block_draw``, shared with ``block_bootstrap_sharpe_ci``), so
    the correlation between ``returns_a`` and ``returns_b`` is preserved in
    every draw rather than averaged away -- the same reasoning that makes a
    paired t-test more powerful than an unpaired one when the two samples are
    correlated. Fixed seed (``metrics.BOOTSTRAP_SEED`` by default, per
    CLAUDE.md) makes this reproducible bit-for-bit.
    """
    if not returns_a.index.equals(returns_b.index):
        raise ValueError(
            "returns_a and returns_b must share an identical index; "
            "align/intersect explicitly before calling paired_block_bootstrap_sharpe_diff"
        )
    n = len(returns_a)
    if n < 2:
        raise ValueError("need at least 2 observations to bootstrap")
    if not 1 <= block_length <= n:
        raise ValueError(f"block_length must be in [1, {n}], got {block_length}")

    a = returns_a.to_numpy()
    b = returns_b.to_numpy()
    rng = np.random.default_rng(seed)
    n_blocks = int(np.ceil(n / block_length))

    def _sharpe(sample: np.ndarray) -> float:
        sd = sample.std(ddof=1)
        return np.nan if sd == 0.0 else sample.mean() / sd * np.sqrt(periods_per_year)

    draws = np.empty(n_draws)
    for i in range(n_draws):
        idx = _circular_block_draw(n, block_length, n_blocks, rng)  # SAME idx for both series
        draws[i] = _sharpe(a[idx]) - _sharpe(b[idx])

    valid = draws[~np.isnan(draws)]
    alpha = 1.0 - ci_level
    lo, hi = np.quantile(valid, [alpha / 2.0, 1.0 - alpha / 2.0])
    point = annualized_sharpe(returns_a) - annualized_sharpe(returns_b)

    return PairedBootstrapDiffResult(
        point_estimate=point,
        ci_low=float(lo),
        ci_high=float(hi),
        ci_level=ci_level,
        prob_a_greater=float((valid > 0).mean()),
        n_draws=len(valid),
        block_length=block_length,
        seed=seed,
        draws=valid,
    )
