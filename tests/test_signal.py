"""Unit tests for the 12-1 momentum signal in src/signal.py.

Every expected value below is HAND-COMPUTED from the construction rule
score_T = P(end of month T-1) / P(end of month T-12) - 1 and written down as a
literal — the tests never re-derive the expectation with the same pandas calls
the implementation uses. All fixtures are synthetic and in-memory.
"""

import numpy as np
import pandas as pd
import pytest

from src import signal

MONTHS = pd.date_range("2015-01-31", periods=14, freq="ME")  # Jan 2015 .. Feb 2016


def make_monthly() -> pd.DataFrame:
    """Two tickers, 14 month-end closes, with hand-picked endpoint values.

    Only the window ENDPOINTS matter to the score; the months in between are
    noise (seeded) precisely so a wrong implementation that touches them fails.

    AAA: P(Jan2015)=100, P(Feb2015)=128, P(Dec2015)=150, P(Jan2016)=160, P(Feb2016)=170
    BBB: P(Jan2015)=50,  P(Feb2015)=64,  P(Dec2015)=40,  P(Jan2016)=48,  P(Feb2016)=45
    """
    rng = np.random.default_rng(7)
    aaa = pd.Series(rng.uniform(90, 110, 14), index=MONTHS)
    bbb = pd.Series(rng.uniform(40, 60, 14), index=MONTHS)
    aaa.loc["2015-01-31"], bbb.loc["2015-01-31"] = 100.0, 50.0
    aaa.loc["2015-02-28"], bbb.loc["2015-02-28"] = 128.0, 64.0
    aaa.loc["2015-12-31"], bbb.loc["2015-12-31"] = 150.0, 40.0
    aaa.loc["2016-01-31"], bbb.loc["2016-01-31"] = 160.0, 48.0
    aaa.loc["2016-02-29"], bbb.loc["2016-02-29"] = 170.0, 45.0
    return pd.DataFrame({"AAA": aaa, "BBB": bbb})


# ---------------------------------------------------------------------------
# Momentum score: hand-computed expectations at two dates for two tickers
# ---------------------------------------------------------------------------


def test_score_hand_computed_jan_2016():
    scores = signal.momentum_score(make_monthly())
    # T = Jan 2016: P(Dec 2015) / P(Jan 2015) - 1
    assert scores.loc["2016-01-31", "AAA"] == pytest.approx(150.0 / 100.0 - 1.0)  # +0.50
    assert scores.loc["2016-01-31", "BBB"] == pytest.approx(40.0 / 50.0 - 1.0)  # -0.20


def test_score_hand_computed_feb_2016():
    scores = signal.momentum_score(make_monthly())
    # T = Feb 2016: P(Jan 2016) / P(Feb 2015) - 1
    assert scores.loc["2016-02-29", "AAA"] == pytest.approx(160.0 / 128.0 - 1.0)  # +0.25
    assert scores.loc["2016-02-29", "BBB"] == pytest.approx(48.0 / 64.0 - 1.0)  # -0.25


def test_score_nan_until_lookback_filled():
    scores = signal.momentum_score(make_monthly())
    # Needs P(T-12): first defined at the 13th month (Jan 2016), NaN before.
    assert scores.iloc[:12].isna().all().all()
    assert scores.loc["2016-01-31"].notna().all()


def test_month_T_close_never_enters_the_score():
    """The skip month is a LOOKAHEAD GUARD: with skip=1, changing the ranking
    month's own close must not move the score at all."""
    monthly = make_monthly()
    before = signal.momentum_score(monthly).loc["2016-02-29", "AAA"]
    monthly.loc["2016-02-29", "AAA"] *= 10.0  # absurd month-T move
    after = signal.momentum_score(monthly).loc["2016-02-29", "AAA"]
    assert before == pytest.approx(after)


def test_score_validates_skip_and_lookback():
    with pytest.raises(ValueError):
        signal.momentum_score(make_monthly(), lookback=12, skip=0)
    with pytest.raises(ValueError):
        signal.momentum_score(make_monthly(), lookback=6, skip=6)


# ---------------------------------------------------------------------------
# Month-end sampling
# ---------------------------------------------------------------------------


def test_month_end_close_uses_last_trading_day():
    # Jan 31 2015 is a Saturday; the last trading day is Friday Jan 30.
    idx = pd.bdate_range("2015-01-05", "2015-02-27")
    close = pd.DataFrame({"AAA": np.arange(len(idx), dtype=float) + 1.0}, index=idx)
    monthly = signal.month_end_close(close)
    jan_30_value = close.loc["2015-01-30", "AAA"]
    assert monthly.loc["2015-01-31", "AAA"] == pytest.approx(jan_30_value)


def test_month_end_close_does_not_backfill_a_missing_month_end():
    """A hole ON the month-end date must survive as NaN, not be filled.

    Regression test: `close.resample("ME").last()` skips NaN, so a ticker
    missing its final trading day of the month was silently ranked on the
    PREVIOUS day's close while the rest of the cross-section used the true
    month-end — a stale-price rank at a rebalance date, raised nowhere. It
    also made `assign_buckets`' partial-cross-section guard unreachable for
    this class of hole, since the hole never reached the scores.
    """
    idx = pd.bdate_range("2015-01-05", "2015-02-27")
    close = pd.DataFrame({"AAA": np.arange(len(idx), dtype=float) + 1.0, "BBB": 100.0}, index=idx)
    close.loc["2015-01-30", "AAA"] = np.nan  # last trading day of January
    monthly = signal.month_end_close(close)
    assert np.isnan(monthly.loc["2015-01-31", "AAA"])
    assert monthly.loc["2015-01-31", "BBB"] == pytest.approx(100.0)  # peers unaffected
    # ...and the NaN must propagate all the way to a voided bucket row.
    assert signal.assign_buckets(monthly, n_buckets=2).loc["2015-01-31"].isna().all()


def test_month_end_close_keeps_one_row_per_calendar_month():
    """`shift(k)` in momentum_score must mean k CALENDAR months, so every month
    between the first and last panel date gets a row even if data were absent
    for a whole month (which would otherwise silently shorten the lookback)."""
    idx = pd.bdate_range("2015-01-05", "2015-04-30")
    idx = idx[(idx.month != 3)]  # delete all of March
    close = pd.DataFrame({"AAA": np.arange(len(idx), dtype=float) + 1.0}, index=idx)
    monthly = signal.month_end_close(close)
    assert [str(d.date()) for d in monthly.index] == [
        "2015-01-31", "2015-02-28", "2015-03-31", "2015-04-30",
    ]  # fmt: skip
    assert np.isnan(monthly.loc["2015-03-31", "AAA"])


# ---------------------------------------------------------------------------
# Tercile bucket assignment (9-asset universe -> exactly 3/3/3)
# ---------------------------------------------------------------------------


def test_terciles_on_nine_assets():
    tickers = list("ABCDEFGHI")
    scores = pd.DataFrame(
        [[0.9, 0.8, 0.7, 0.1, 0.0, -0.1, -0.5, -0.6, -0.7]],
        index=[MONTHS[-1]],
        columns=tickers,
    )
    buckets = signal.assign_buckets(scores)
    expected = [1.0, 1.0, 1.0, 0.0, 0.0, 0.0, -1.0, -1.0, -1.0]
    assert buckets.iloc[0].tolist() == expected


def test_bucket_membership_ignores_score_ordering_of_columns():
    tickers = list("ABCDEFGHI")
    values = [0.1, -0.7, 0.9, -0.1, 0.7, -0.6, 0.0, 0.8, -0.5]  # shuffled
    scores = pd.DataFrame([values], index=[MONTHS[-1]], columns=tickers)
    buckets = signal.assign_buckets(scores).iloc[0]
    assert set(buckets[buckets == 1.0].index) == {"C", "E", "H"}  # 0.9, 0.7, 0.8
    assert set(buckets[buckets == -1.0].index) == {"B", "F", "I"}  # -0.7, -0.6, -0.5


def test_partial_cross_section_is_all_nan_not_ranked():
    tickers = list("ABCDEFGHI")
    values = [0.9, 0.8, 0.7, 0.1, 0.0, -0.1, -0.5, -0.6, np.nan]
    scores = pd.DataFrame([values], index=[MONTHS[-1]], columns=tickers)
    assert signal.assign_buckets(scores).iloc[0].isna().all()


def test_bucket_ties_break_by_column_order():
    # bucket_size = 4 // 3 = 1; A and B tie for best -> A (earlier column) wins.
    scores = pd.DataFrame([[0.5, 0.5, 0.1, -0.2]], index=[MONTHS[-1]], columns=["A", "B", "C", "D"])
    buckets = signal.assign_buckets(scores).iloc[0]
    assert buckets.tolist() == [1.0, 0.0, 0.0, -1.0]


def test_buckets_reject_too_few_assets():
    scores = pd.DataFrame([[0.1, 0.2]], index=[MONTHS[-1]], columns=["A", "B"])
    with pytest.raises(ValueError):
        signal.assign_buckets(scores, n_buckets=3)


def test_buckets_reject_single_bucket():
    """n_buckets=1 makes the top and bottom masks cover the whole universe.

    Regression test: unguarded, the bottom mask is applied second and wins, so
    every asset comes back labelled -1 — the long-only engine then holds
    nothing and reports flat 0% months with no error anywhere.
    """
    tickers = list("ABCDEFGHI")
    scores = pd.DataFrame(
        [[0.9, 0.8, 0.7, 0.1, 0.0, -0.1, -0.5, -0.6, -0.7]],
        index=[MONTHS[-1]],
        columns=tickers,
    )
    with pytest.raises(ValueError, match="n_buckets must be >= 2"):
        signal.assign_buckets(scores, n_buckets=1)


def test_buckets_never_overlap_across_valid_bucket_counts():
    # The invariant the n_buckets>=2 guard rests on: no asset is ever in both
    # the top and the bottom bucket, for any legal (n_assets, n_buckets) pair.
    tickers = list("ABCDEFGHI")
    scores = pd.DataFrame(
        [[0.9, 0.8, 0.7, 0.1, 0.0, -0.1, -0.5, -0.6, -0.7]],
        index=[MONTHS[-1]],
        columns=tickers,
    )
    for n_buckets in range(2, 10):
        row = signal.assign_buckets(scores, n_buckets=n_buckets).iloc[0]
        size = len(tickers) // n_buckets
        assert (row == 1.0).sum() == size, n_buckets
        assert (row == -1.0).sum() == size, n_buckets


# ---------------------------------------------------------------------------
# End-to-end: daily closes -> scores + buckets, against the same hand values
# ---------------------------------------------------------------------------


def test_build_signal_end_to_end_hand_computed():
    """Daily panel whose month-end closes reproduce make_monthly()'s values:
    each month's close is flat at the designed value, so the resample must
    recover exactly those numbers and the Jan-2016 scores must match the
    hand-computed +0.50 / -0.20."""
    monthly = make_monthly()
    idx = pd.bdate_range("2015-01-01", "2016-02-29")
    daily = pd.DataFrame(index=idx, columns=["AAA", "BBB"], dtype=float)
    for ts, row in monthly.iterrows():
        in_month = (idx.year == ts.year) & (idx.month == ts.month)
        daily.loc[in_month, :] = row.values
    # 2 synthetic assets can't fill terciles (validated elsewhere) -> n_buckets=2
    scores, buckets = signal.build_signal(daily, n_buckets=2)
    assert scores.loc["2016-01-31", "AAA"] == pytest.approx(0.50)
    assert scores.loc["2016-01-31", "BBB"] == pytest.approx(-0.20)
    assert buckets.loc["2016-01-31", "AAA"] == 1.0
    assert buckets.loc["2016-01-31", "BBB"] == -1.0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
