"""Signal layer: 12-1 cross-sectional momentum on monthly closes.

Convention (grounded in research/literature_notes.md — read that first)
-----------------------------------------------------------------------
Ranking happens on the last trading day of month T. The momentum score is

    score_T = Close(end of month T - SKIP) / Close(end of month T - LOOKBACK) - 1

With LOOKBACK=12 and SKIP=1 this is the standard "12-1" signal: the trailing
12-month window with the most recent month excluded, i.e. eleven monthly returns
covering months T-11 .. T-1. The skip exists because the most recent month
exhibits short-term REVERSAL (Jegadeesh 1990; Lehmann 1990); including it mixes a
reversal signal into a momentum signal. This window matches the Ken French /
Carhart (2,12) momentum construction once you note our holding month is T+1.

Lookahead properties (deliberate — do not "fix"):
- With SKIP >= 1 the month-T close never enters score_T at all; the signal is
  fully knowable before the ranking date. A unit test perturbs the month-T close
  and asserts the score is unchanged.
- Entry happens at the T+1 open (Phase 3), never at the close used for ranking.

Bucket sizing (per ROADMAP Phase 2): sized to the ACTUAL universe. With 9 sector
ETFs, quintiles would put ~2 names in a bucket — a coin flip — so we use
TERCILES: top 3 / middle 3 / bottom 3.

In-sample discipline: these are pure transforms with no dates baked in. Callers
in Phases 2-3 must pass data already sliced with `data.in_sample()` — never the
full panel.
"""

from __future__ import annotations

import pandas as pd

LOOKBACK_MONTHS = 12
SKIP_MONTHS = 1
N_BUCKETS = 3  # terciles — sized to the 9-ETF universe, see module docstring


def month_end_close(close: pd.DataFrame) -> pd.DataFrame:
    """Close on the LAST TRADING DAY of each month (rows labelled by calendar
    month-end; the underlying observation is the final trading day, so a month
    ending on a weekend/holiday uses the preceding trading day's close).

    Deliberately NOT ``close.resample("ME").last()``: that reduction skips NaN,
    so a ticker missing its month-end close is silently ranked on an EARLIER
    day's price while the rest of the cross-section uses the true month-end —
    a stale-price rank at a rebalance date, with nothing raised anywhere. It
    also makes ``assign_buckets``' "partial cross-section is a data error"
    guard structurally unreachable for that class of hole, because the hole is
    erased before any score is computed. (This is not hypothetical: a truncated
    cached pull left XLY missing 2026-07-31 — a month-end ranking date — and
    the whole pipeline ran to completion on it without complaint.)

    Instead: take the row at each month's last available panel date, NaN and
    all, then reindex onto the complete calendar-month grid so ``shift(k)`` in
    ``momentum_score`` still means k CALENDAR months even if a month were
    absent from the panel entirely. A missing month-end close now propagates
    as NaN into the scores, where ``assign_buckets`` voids the whole month and
    the engine's consecutive-holding-month check raises.
    """
    period = close.index.to_period("M")
    last_day = pd.Series(close.index, index=period).groupby(level=0).max()
    monthly = close.loc[last_day.to_numpy()]
    monthly.index = last_day.index.to_timestamp(how="end").normalize()
    grid = pd.period_range(period.min(), period.max(), freq="M")
    return monthly.reindex(grid.to_timestamp(how="end").normalize())


def momentum_score(
    monthly_close: pd.DataFrame,
    lookback: int = LOOKBACK_MONTHS,
    skip: int = SKIP_MONTHS,
) -> pd.DataFrame:
    """score_T = P(T-skip) / P(T-lookback) - 1 on month-end closes.

    Rows with insufficient history (the first `lookback` months) are NaN.
    """
    if not 0 < skip < lookback:
        raise ValueError(f"need 0 < skip < lookback, got skip={skip}, lookback={lookback}")
    return monthly_close.shift(skip) / monthly_close.shift(lookback) - 1.0


def assign_buckets(scores: pd.DataFrame, n_buckets: int = N_BUCKETS) -> pd.DataFrame:
    """Cross-sectional bucket assignment per month: +1 top bucket, -1 bottom
    bucket, 0 middle, NaN where the month has no valid cross-section.

    Bucket size = n_assets // n_buckets (9 ETFs, terciles -> exactly 3/3/3).
    The universe is fixed and the Phase 1 panel is rectangular, so a month where
    only SOME scores are NaN is a data error upstream — those rows are emitted
    as all-NaN rather than silently ranked on a partial cross-section.

    Ties are broken deterministically by column order (tickers sort
    alphabetically in the panel); real-valued returns make ties measure-zero in
    practice, but tests need determinism.
    """
    if n_buckets < 2:
        # With one bucket, bucket_size == n_assets, so the "top" mask and the
        # "bottom" mask both cover the whole cross-section and the second one
        # wins: every asset would be labelled -1 (and the long-only engine
        # would then hold nothing, silently, forever). For n_buckets >= 2 the
        # masks cannot overlap, since 2 * (n_assets // n_buckets) <= n_assets.
        raise ValueError(f"n_buckets must be >= 2 to separate top from bottom, got {n_buckets}")
    n_assets = scores.shape[1]
    bucket_size = n_assets // n_buckets
    if bucket_size < 1:
        raise ValueError(f"{n_assets} assets cannot fill {n_buckets} buckets")

    complete = scores.notna().all(axis=1)
    # rank 1 = best score; method="first" breaks ties by column order
    ranks = scores.rank(axis=1, method="first", ascending=False)

    buckets = pd.DataFrame(0.0, index=scores.index, columns=scores.columns)
    buckets = buckets.mask(ranks <= bucket_size, 1.0)
    buckets = buckets.mask(ranks > n_assets - bucket_size, -1.0)
    buckets.loc[~complete] = float("nan")
    return buckets


def build_signal(
    daily_close: pd.DataFrame,
    lookback: int = LOOKBACK_MONTHS,
    skip: int = SKIP_MONTHS,
    n_buckets: int = N_BUCKETS,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Daily closes -> (monthly momentum scores, monthly bucket assignments).

    `daily_close` must already be in-sample-sliced by the caller (Phases 2-3).
    """
    monthly = month_end_close(daily_close)
    scores = momentum_score(monthly, lookback=lookback, skip=skip)
    return scores, assign_buckets(scores, n_buckets=n_buckets)
