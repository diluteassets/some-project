"""Unit tests for src/metrics.py — every expectation hand-computed."""

import numpy as np
import pandas as pd
import pytest

from src import metrics


def test_annualized_sharpe_hand_computed():
    # mean = 0.02, sample std = 0.01 -> sharpe = 2 * sqrt(12)
    r = pd.Series([0.01, 0.02, 0.03])
    assert metrics.annualized_sharpe(r) == pytest.approx(2.0 * np.sqrt(12.0))


def test_annualized_sharpe_with_risk_free():
    # excess = [0.00, 0.01, 0.02]: mean = 0.01, std = 0.01 -> sqrt(12)
    r = pd.Series([0.01, 0.02, 0.03])
    assert metrics.annualized_sharpe(r, rf_per_period=0.01) == pytest.approx(np.sqrt(12.0))


def test_annualized_sharpe_degenerate_inputs_are_nan():
    assert np.isnan(metrics.annualized_sharpe(pd.Series([0.05])))
    assert np.isnan(metrics.annualized_sharpe(pd.Series([0.02, 0.02, 0.02])))


def test_win_rate_hand_computed():
    # 3 positive months out of 5 (zero is NOT a win) -> 0.6
    r = pd.Series([0.02, -0.01, 0.00, 0.03, 0.01])
    assert metrics.win_rate(r) == pytest.approx(3.0 / 5.0)


def test_win_rate_empty_is_nan():
    assert np.isnan(metrics.win_rate(pd.Series([], dtype=float)))


def test_equity_curve_compounds():
    r = pd.Series([0.10, -0.50, 0.20])
    assert metrics.equity_curve(r).tolist() == pytest.approx([1.1, 0.55, 0.66])


def test_max_drawdown_hand_computed():
    # curve 1.1, 0.55, 0.66; peak 1.1 -> trough 0.55 is a -50% drawdown
    r = pd.Series([0.10, -0.50, 0.20])
    assert metrics.max_drawdown(r) == pytest.approx(-0.5)


def test_max_drawdown_monotone_series_is_zero():
    assert metrics.max_drawdown(pd.Series([0.01, 0.02, 0.03])) == pytest.approx(0.0)


def test_cagr_hand_computed():
    # 12 months of exactly 1% -> annual growth 1.01**12 - 1
    r = pd.Series([0.01] * 12)
    assert metrics.cagr(r) == pytest.approx(1.01**12 - 1.0)


def test_cagr_two_years():
    # 24 months of 1%: total (1.01**24), annualized back to 1.01**12 - 1
    r = pd.Series([0.01] * 24)
    assert metrics.cagr(r) == pytest.approx(1.01**12 - 1.0)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
