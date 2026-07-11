"""Unit tests for the data-quality gate in src/data.py.

All fixtures are SYNTHETIC frames built in-memory — nothing here touches the
network or the data/raw/ cache, and nothing synthetic is ever written there.
"""

import numpy as np
import pandas as pd
import pytest

from src import data


def make_panel(n_days: int = 260, tickers: tuple[str, ...] = ("AAA", "BBB")) -> pd.DataFrame:
    """A clean synthetic panel: internally consistent OHLCV on business days."""
    rng = np.random.default_rng(42)
    idx = pd.bdate_range("2015-01-05", periods=n_days)
    frames = {}
    for i, t in enumerate(tickers):
        close = (
            pd.Series(50.0 + i * 10, index=idx)
            * (1 + pd.Series(rng.normal(0, 0.01, n_days), index=idx)).cumprod()
        )
        open_ = close.shift(1).fillna(close.iloc[0]) * (1 + rng.normal(0, 0.002, n_days))
        high = pd.concat([open_, close], axis=1).max(axis=1) * (1 + abs(rng.normal(0, 0.003)))
        low = pd.concat([open_, close], axis=1).min(axis=1) * (1 - abs(rng.normal(0, 0.003)))
        vol = pd.Series(rng.integers(1_000, 100_000, n_days), index=idx).astype(float)
        frames[t] = pd.DataFrame(
            {"Open": open_, "High": high, "Low": low, "Close": close, "Volume": vol}
        )
    return data.build_panel(frames)


def all_passed(report: dict) -> bool:
    return all(ok for ok, _ in report.values())


def test_clean_panel_passes():
    panel = make_panel()
    report = data.data_quality_report(panel)
    failed = {k: v for k, (ok, v) in report.items() if not ok}
    assert all_passed(report), f"clean panel should pass, failed: {failed}"


def test_mixed_raw_and_adjusted_open_fails():
    # Simulate the yfinance default-mode bug: adjusted Close next to a raw Open.
    # A 1.5x cumulative adjustment factor pushes Open far above the adjusted High.
    panel = make_panel()
    panel.loc[:, ("Open", "AAA")] = panel[("Open", "AAA")] * 1.5
    ok, detail = data.data_quality_report(panel)["ohlc_internal_consistency"]
    assert not ok, detail


def test_negative_price_fails():
    panel = make_panel()
    panel.iloc[5, panel.columns.get_loc(("Close", "BBB"))] = -1.0
    report = data.data_quality_report(panel)
    assert not report["positive_prices"][0]


def test_missing_ticker_day_fails():
    panel = make_panel()
    panel.iloc[10, panel.columns.get_loc(("Close", "AAA"))] = np.nan
    report = data.data_quality_report(panel)
    assert not report["no_nans"][0]
    assert not report["rectangular_panel"][0]


def test_calendar_hole_fails():
    panel = make_panel()
    # Drop 20 consecutive trading days — far beyond any year's holiday budget.
    panel = panel.drop(panel.index[30:50])
    ok, detail = data.data_quality_report(panel)["calendar_gaps"]
    assert not ok, detail


def test_adj_close_field_fails():
    panel = make_panel()
    extra = panel["Close"].copy()
    extra.columns = pd.MultiIndex.from_product(
        [["Adj Close"], extra.columns], names=["Field", "Ticker"]
    )
    panel = pd.concat([panel, extra], axis=1)
    assert not data.data_quality_report(panel)["fields_are_adjusted_ohlcv"][0]


def test_adjustment_applied_detects_adjusted_series():
    idx = pd.bdate_range("1999-01-04", periods=50)
    raw = pd.Series(30.0, index=idx)
    adjusted = raw * 0.55  # decades of dividends discount early history heavily
    ok, detail = data.check_adjustment_applied("XLK", adjusted, raw_close=raw)
    assert ok, detail


def test_adjustment_applied_detects_unadjusted_series():
    idx = pd.bdate_range("1999-01-04", periods=50)
    raw = pd.Series(30.0, index=idx)
    ok, detail = data.check_adjustment_applied("XLK", raw.copy(), raw_close=raw)
    assert not ok, detail


# ---------------------------------------------------------------------------
# Ken French RF alignment (Phase 4) — rf injected, no network
# ---------------------------------------------------------------------------


def make_rf(last: str = "2026-05") -> pd.Series:
    idx = pd.period_range("2017-01", last, freq="M")
    return pd.Series(0.003, index=idx)


def test_rf_exact_coverage_fills_nothing():
    months = pd.period_range("2018-01", "2026-05", freq="M")
    aligned, n_filled = data.ff_rf_for_months(months, rf=make_rf())
    assert n_filled == 0
    assert len(aligned) == len(months)
    assert (aligned == 0.003).all()


def test_rf_trailing_lag_is_forward_filled_and_counted():
    # Strategy runs to 2026-06 but the published file stops at 2026-05.
    months = pd.period_range("2018-01", "2026-07", freq="M")
    rf = make_rf("2026-05")
    rf.iloc[-1] = 0.0042  # last published value is what must be carried forward
    aligned, n_filled = data.ff_rf_for_months(months, rf=rf)
    assert n_filled == 2
    assert aligned.loc[pd.Period("2026-06", "M")] == pytest.approx(0.0042)
    assert aligned.loc[pd.Period("2026-07", "M")] == pytest.approx(0.0042)


def test_rf_interior_gap_raises():
    rf = make_rf().drop(pd.Period("2020-03", "M"))  # hole inside the series
    months = pd.period_range("2019-01", "2021-01", freq="M")
    with pytest.raises(ValueError, match="broken factor file"):
        data.ff_rf_for_months(months, rf=rf)


def test_rf_missing_history_raises():
    months = pd.period_range("2015-01", "2018-01", freq="M")  # before rf starts
    with pytest.raises(ValueError, match="start of the strategy window"):
        data.ff_rf_for_months(months, rf=make_rf())


def test_split_dates_are_frozen_and_consistent():
    # The split is a constant, not a computation — guard against accidental edits.
    assert data.OOS_START == "2018-01-01"
    assert data.IN_SAMPLE_END == "2017-12-31"
    assert pd.Timestamp(data.IN_SAMPLE_END) < pd.Timestamp(data.OOS_START)


def test_in_sample_slice_never_crosses_split():
    idx = pd.bdate_range("2017-12-20", "2018-01-10")
    frames = {
        "AAA": pd.DataFrame(
            {f: pd.Series(10.0, index=idx) for f in ("Open", "High", "Low", "Close", "Volume")}
        )
    }
    panel = data.build_panel(frames)
    assert data.in_sample(panel).index.max() <= pd.Timestamp(data.IN_SAMPLE_END)
    assert data.out_of_sample(panel).index.min() >= pd.Timestamp(data.OOS_START)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
