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


def test_build_panel_trims_to_common_end():
    # Mixed-age caches: AAA refreshed today, BBB stale by 3 trading days. Without
    # trimming to the common end, BBB's tail would be NaN rather than absent.
    fields = ("Open", "High", "Low", "Close", "Volume")
    idx_long = pd.bdate_range("2015-01-05", periods=20)
    idx_short = idx_long[:-3]
    frames = {
        "AAA": pd.DataFrame({f: pd.Series(10.0, index=idx_long) for f in fields}),
        "BBB": pd.DataFrame({f: pd.Series(20.0, index=idx_short) for f in fields}),
    }
    panel = data.build_panel(frames)
    assert panel.index.max() == idx_short[-1]
    assert panel.isna().sum().sum() == 0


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


# ---------------------------------------------------------------------------
# Phase 5 — Ken French FF5 / momentum factor parsing (pure text, no network)
# ---------------------------------------------------------------------------

FF3_SAMPLE_TEXT = """This file was created by CMPT_ME_BEME_RETS using the 202605 CRSP database.

,Mkt-RF,SMB,HML,RF
196307,   -0.39,   -0.48,   -0.81,    0.27
196308,    5.08,   -0.80,    1.70,    0.25

  Annual Factors: January-December
"""

FF5_SAMPLE_TEXT = """This file was created using the 202605 CRSP database.

,Mkt-RF,SMB,HML,RMW,CMA,RF
196307,   -0.39,   -0.48,   -0.81,    0.64,   -1.15,    0.27
196308,    5.08,   -0.80,    1.70,    0.40,   -0.38,    0.25

  Annual Factors: January-December
"""

# Ken French's own file header reads: "Missing data are indicated by -99.99 or
# -999." Both real sentinels are exercised here — an earlier version of this
# fixture used -99.00, a code the files never actually emit, so it passed
# against a parser that only special-cased -99.0 and would have written a
# -99.99% (or -999%) monthly return straight into the factor series.
MOM_SAMPLE_TEXT = """This file was created using the 202605 CRSP database.

,Mom
192701,   0.57
192702,  -1.51
192703,  -99.99
192704, -999.00

  Annual Factors: January-December
"""


def test_parse_ff_monthly_text_hand_computed():
    df = data._parse_ff_monthly_text(FF3_SAMPLE_TEXT, ["Mkt-RF", "SMB", "HML", "RF"])
    assert list(df.index) == [pd.Period("1963-07", "M"), pd.Period("1963-08", "M")]
    assert df.loc["1963-07", "Mkt-RF"] == pytest.approx(-0.0039)
    assert df.loc["1963-07", "RF"] == pytest.approx(0.0027)
    assert df.loc["1963-08", "SMB"] == pytest.approx(-0.0080)


def test_parse_ff_monthly_text_stops_at_annual_block():
    df = data._parse_ff_monthly_text(FF3_SAMPLE_TEXT, ["Mkt-RF", "SMB", "HML", "RF"])
    assert len(df) == 2  # the "Annual Factors" block must not leak in


def test_parse_ff5_monthly_text_hand_computed():
    df = data._parse_ff_monthly_text(FF5_SAMPLE_TEXT, ["Mkt-RF", "SMB", "HML", "RMW", "CMA", "RF"])
    assert df.loc["1963-08", "RMW"] == pytest.approx(0.0040)
    assert df.loc["1963-08", "CMA"] == pytest.approx(-0.0038)


def test_parse_momentum_text_sentinels_become_nan():
    # Both documented missing codes (-99.99 and -999) are masked BEFORE the
    # /100 scaling, so neither can survive as a -0.9999 / -9.99 "return".
    df = data._parse_ff_monthly_text(MOM_SAMPLE_TEXT, ["Mom"])
    assert df.loc["1927-01", "Mom"] == pytest.approx(0.0057)
    assert df.loc["1927-02", "Mom"] == pytest.approx(-0.0151)
    assert np.isnan(df.loc["1927-03", "Mom"])  # -99.99
    assert np.isnan(df.loc["1927-04", "Mom"])  # -999


def test_parse_ff_monthly_text_keeps_large_but_legitimate_negatives():
    # The sentinel mask must not swallow real data: -30% is a plausible
    # monthly factor return and has to survive as -0.30, not become NaN.
    text = """preamble

,Mkt-RF
193309,  -30.00
"""
    df = data._parse_ff_monthly_text(text, ["Mkt-RF"])
    assert df.loc["1933-09", "Mkt-RF"] == pytest.approx(-0.30)


def test_fetch_carhart6_factors_rf_mismatch_raises(monkeypatch):
    idx = pd.period_range("2000-01", periods=5, freq="M")
    ff3 = pd.DataFrame({"Mkt-RF": 0.0, "SMB": 0.0, "HML": 0.0, "RF": 0.003}, index=idx)
    ff5 = pd.DataFrame(
        {"Mkt-RF": 0.0, "SMB": 0.0, "HML": 0.0, "RMW": 0.0, "CMA": 0.0, "RF": 0.009},
        index=idx,
    )
    mom = pd.DataFrame({"Mom": 0.0}, index=idx)
    monkeypatch.setattr(data, "fetch_ff_factors", lambda force_refresh=False: ff3)
    monkeypatch.setattr(data, "fetch_ff5_factors", lambda force_refresh=False: ff5)
    monkeypatch.setattr(data, "fetch_momentum_factor", lambda force_refresh=False: mom)
    with pytest.raises(RuntimeError, match="factor files inconsistent"):
        data.fetch_carhart6_factors()


def test_download_chains_last_exception_on_failure(monkeypatch):
    # Every TLS-impersonation profile fails with a REAL error (e.g. a ticker
    # typo yfinance rejects outright) -- the caller must be able to see that
    # error, not just "all TLS profiles tried", or a typo looks identical to a
    # proxy resetting every connection.
    import yfinance as yf

    data._working_profile = None  # do not let a prior test's success bias profile order
    errors = iter([ValueError("boom-1"), ValueError("boom-2"), ValueError("boom-3")])

    def fake_download(*args, **kwargs):
        raise next(errors)

    monkeypatch.setattr(yf, "download", fake_download)
    with pytest.raises(RuntimeError, match="all TLS profiles tried") as excinfo:
        data._download("BADTICKER")
    assert isinstance(excinfo.value.__cause__, ValueError)
    assert str(excinfo.value.__cause__) == "boom-3"  # the LAST profile's exception


def test_fetch_carhart6_factors_combines_sources(monkeypatch):
    idx = pd.period_range("2000-01", periods=5, freq="M")
    ff3 = pd.DataFrame({"Mkt-RF": 0.01, "SMB": 0.02, "HML": 0.03, "RF": 0.003}, index=idx)
    ff5 = pd.DataFrame(
        {"Mkt-RF": 0.01, "SMB": 0.02, "HML": 0.03, "RMW": 0.04, "CMA": 0.05, "RF": 0.003},
        index=idx,
    )
    mom = pd.DataFrame({"Mom": 0.06}, index=idx)
    monkeypatch.setattr(data, "fetch_ff_factors", lambda force_refresh=False: ff3)
    monkeypatch.setattr(data, "fetch_ff5_factors", lambda force_refresh=False: ff5)
    monkeypatch.setattr(data, "fetch_momentum_factor", lambda force_refresh=False: mom)
    out = data.fetch_carhart6_factors()
    assert list(out.columns) == ["Mkt-RF", "SMB", "HML", "RMW", "CMA", "UMD", "RF"]
    assert (out["UMD"] == 0.06).all()
    assert (out["RF"] == 0.003).all()  # the canonical FF3 RF, not FF5's


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
