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


def test_annualized_sharpe_rf_series_aligned_index_matches_scalar():
    idx = pd.period_range("2020-01", periods=3, freq="M")
    r = pd.Series([0.01, 0.02, 0.03], index=idx)
    rf = pd.Series([0.01, 0.01, 0.01], index=idx)
    assert metrics.annualized_sharpe(r, rf) == pytest.approx(np.sqrt(12.0))


def test_annualized_sharpe_rf_series_misaligned_index_raises():
    # A misaligned rf Series must not silently auto-align on the index union
    # and drop non-overlapping months — it must raise, the same way
    # factor_regression and the paired bootstrap do on index mismatch.
    r = pd.Series([0.01, 0.02, 0.03], index=pd.period_range("2020-01", periods=3, freq="M"))
    rf = pd.Series([0.01, 0.01, 0.01], index=pd.period_range("2020-02", periods=3, freq="M"))
    with pytest.raises(ValueError, match="identical index"):
        metrics.annualized_sharpe(r, rf)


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


def test_max_drawdown_counts_a_loss_from_the_starting_capital():
    """A series that opens with a loss is already in drawdown at month 1.

    Regression test: seeding the running peak at the first OBSERVED value
    instead of the starting capital reports 0.0 here, because -50% then +100%
    never makes a new high above its own first point. The investor was down
    50% of their money; that is the max drawdown.
    """
    assert metrics.max_drawdown(pd.Series([-0.50, 1.00])) == pytest.approx(-0.50)


def test_max_drawdown_deepest_point_is_before_any_new_high():
    # curve: 0.80, 0.72, 1.08 — trough 0.72 against the starting capital 1.0.
    assert metrics.max_drawdown(pd.Series([-0.20, -0.10, 0.50])) == pytest.approx(-0.28)


def test_max_drawdown_intra_series_peak_still_wins_when_deeper():
    # curve: 1.10, 0.55, 0.66 — the 1.10 peak gives -50%, deeper than the
    # -0% measured from the starting capital, so the intra-series peak governs.
    assert metrics.max_drawdown(pd.Series([0.10, -0.50, 0.20])) == pytest.approx(-0.5)


def test_max_drawdown_empty_is_nan():
    assert np.isnan(metrics.max_drawdown(pd.Series([], dtype=float)))


def test_cagr_hand_computed():
    # 12 months of exactly 1% -> annual growth 1.01**12 - 1
    r = pd.Series([0.01] * 12)
    assert metrics.cagr(r) == pytest.approx(1.01**12 - 1.0)


def test_cagr_two_years():
    # 24 months of 1%: total (1.01**24), annualized back to 1.01**12 - 1
    r = pd.Series([0.01] * 24)
    assert metrics.cagr(r) == pytest.approx(1.01**12 - 1.0)


# ---------------------------------------------------------------------------
# Phase 5 — factor regression
# ---------------------------------------------------------------------------


def test_newey_west_lags_hand_computed():
    # floor(4*(100/100)**(2/9)) = floor(4*1) = 4
    assert metrics._newey_west_lags(100) == 4
    # floor(4*(300/100)**(2/9)) = floor(4 * 3**(2/9)) = floor(5.106...) = 5
    assert metrics._newey_west_lags(300) == 5
    # floored at 1 lag even for a tiny sample
    assert metrics._newey_west_lags(1) == 1


def test_factor_regression_recovers_exact_zero_noise_coefficients():
    # Zero-residual construction: y is an EXACT linear combination of the six
    # factors plus a known alpha, so OLS must recover both exactly (up to
    # floating point) regardless of the HAC covariance correction, which only
    # affects standard errors, not point estimates.
    n = 100
    idx = pd.period_range("2000-01", periods=n, freq="M")
    rng_vals = np.linspace(-0.03, 0.03, n)
    factors = pd.DataFrame(
        {
            "Mkt-RF": rng_vals,
            "SMB": np.roll(rng_vals, 7) * 0.5,
            "HML": np.roll(rng_vals, 13) * -0.3,
            "RMW": np.roll(rng_vals, 29) * 0.2,
            "CMA": np.roll(rng_vals, 41) * -0.1,
            "UMD": np.roll(rng_vals, 53) * 0.4,
        },
        index=idx,
    )
    true_alpha = 0.0015
    true_betas = {"Mkt-RF": 1.0, "SMB": 0.2, "HML": -0.1, "RMW": 0.05, "CMA": -0.05, "UMD": 0.3}
    y = pd.Series(true_alpha + sum(factors[c] * b for c, b in true_betas.items()), index=idx)

    res = metrics.factor_regression(y, factors)

    assert res.alpha == pytest.approx(true_alpha, abs=1e-10)
    assert res.r_squared == pytest.approx(1.0, abs=1e-8)
    assert res.n_obs == n
    assert res.hac_lags == metrics._newey_west_lags(n)
    for name, beta in true_betas.items():
        assert res.betas[name] == pytest.approx(beta, abs=1e-8)


def test_factor_regression_requires_matching_index():
    idx = pd.period_range("2000-01", periods=10, freq="M")
    y = pd.Series(np.zeros(10), index=idx)
    factors = pd.DataFrame(
        {c: np.zeros(10) for c in metrics.CARHART6_FACTORS},
        index=pd.period_range("2001-01", periods=10, freq="M"),
    )
    with pytest.raises(ValueError, match="identical index"):
        metrics.factor_regression(y, factors)


# ---------------------------------------------------------------------------
# Phase 5 — deflated Sharpe ratio
# ---------------------------------------------------------------------------


def test_expected_max_sharpe_single_trial_is_zero():
    # A single trial has no multiple-testing correction to apply.
    assert metrics.expected_max_sharpe(sharpe_std=0.5, n_trials=1) == 0.0
    assert metrics.expected_max_sharpe(sharpe_std=0.5, n_trials=0) == 0.0


def test_expected_max_sharpe_hand_computed():
    from scipy.stats import norm

    n_trials, sharpe_std = 10, 0.4
    gamma = 0.5772156649015329
    expected = sharpe_std * (
        (1 - gamma) * norm.ppf(1 - 1.0 / n_trials) + gamma * norm.ppf(1 - 1.0 / (n_trials * np.e))
    )
    assert metrics.expected_max_sharpe(sharpe_std, n_trials) == pytest.approx(expected)


def test_deflated_sharpe_ratio_hand_computed_single_trial():
    from scipy.stats import norm

    r = pd.Series([0.01, 0.02, -0.01, 0.03, 0.00, 0.02, -0.02, 0.015])
    n = len(r)
    mean, sd = r.mean(), r.std(ddof=1)
    sr = mean / sd
    skew = r.skew()
    kurt = r.kurt() + 3.0
    denom = np.sqrt(1 - skew * sr + ((kurt - 1) / 4.0) * sr**2)
    expected_dsr = norm.cdf(sr * np.sqrt(n - 1) / denom)  # sr0 = 0 for n_trials=1

    res = metrics.deflated_sharpe_ratio(r, n_trials=1)

    assert res.sharpe_benchmark == 0.0
    assert res.sharpe_observed == pytest.approx(sr)
    assert res.dsr == pytest.approx(expected_dsr)


def test_deflated_sharpe_ratio_more_trials_is_more_conservative():
    r = pd.Series(np.linspace(-0.02, 0.04, 60))
    dsr_1_trial = metrics.deflated_sharpe_ratio(r, n_trials=1).dsr
    dsr_many_trials = metrics.deflated_sharpe_ratio(r, n_trials=100, sharpe_std=0.3).dsr
    assert dsr_many_trials < dsr_1_trial


def test_deflated_sharpe_ratio_requires_sharpe_std_when_multiple_trials():
    r = pd.Series(np.linspace(-0.02, 0.04, 60))
    with pytest.raises(ValueError, match="sharpe_std"):
        metrics.deflated_sharpe_ratio(r, n_trials=5)


# ---------------------------------------------------------------------------
# Phase 5 — block bootstrap Sharpe CI
# ---------------------------------------------------------------------------


def test_block_bootstrap_full_length_block_is_a_pure_rotation():
    # block_length == n_obs makes every bootstrap draw a cyclic rotation of
    # the SAME n values, so mean/std (and therefore Sharpe) are identical
    # across all draws regardless of rotation start: the CI collapses to a
    # point exactly equal to the point estimate. A clean hand-computable case.
    r = pd.Series([0.01, -0.02, 0.03, 0.015, -0.005, 0.02])
    res = metrics.block_bootstrap_sharpe_ci(r, block_length=len(r), n_draws=200)
    assert res.ci_low == pytest.approx(res.point_estimate, abs=1e-10)
    assert res.ci_high == pytest.approx(res.point_estimate, abs=1e-10)
    assert res.point_estimate == pytest.approx(metrics.annualized_sharpe(r))


def test_block_bootstrap_reproducible_with_fixed_seed():
    r = pd.Series(np.linspace(-0.02, 0.04, 50))
    seed = metrics.BOOTSTRAP_SEED
    res1 = metrics.block_bootstrap_sharpe_ci(r, block_length=3, n_draws=500, seed=seed)
    res2 = metrics.block_bootstrap_sharpe_ci(r, block_length=3, n_draws=500, seed=seed)
    assert np.array_equal(res1.draws, res2.draws)
    assert res1.ci_low == res2.ci_low
    assert res1.ci_high == res2.ci_high


def test_block_bootstrap_rejects_invalid_block_length():
    r = pd.Series(np.linspace(-0.02, 0.04, 10))
    with pytest.raises(ValueError, match="block_length"):
        metrics.block_bootstrap_sharpe_ci(r, block_length=0)
    with pytest.raises(ValueError, match="block_length"):
        metrics.block_bootstrap_sharpe_ci(r, block_length=11)


# ---------------------------------------------------------------------------
# Post-review addition — paired block bootstrap Sharpe DIFFERENCE
# ---------------------------------------------------------------------------


def test_paired_bootstrap_identical_series_collapses_to_zero():
    # The entire point of pairing is that resampling two IDENTICAL series with
    # the SAME block starts must reproduce identical values on every draw --
    # so the Sharpe difference is exactly zero for every draw, not just on
    # average. An independent (unpaired) resample of the same two series would
    # NOT collapse to zero, since each series would get its own random starts.
    # This is the hand-computable proof that the pairing is actually wired in.
    idx = pd.period_range("2020-01", periods=24, freq="M")
    r = pd.Series(np.linspace(-0.02, 0.05, 24), index=idx)
    res = metrics.paired_block_bootstrap_sharpe_diff(r, r.copy(), block_length=4, n_draws=300)
    assert np.all(res.draws == 0.0)
    assert res.ci_low == 0.0
    assert res.ci_high == 0.0
    assert res.point_estimate == pytest.approx(0.0, abs=1e-10)
    assert res.prob_a_greater == 0.0


def test_paired_bootstrap_full_length_block_is_a_pure_rotation():
    idx = pd.period_range("2020-01", periods=6, freq="M")
    a = pd.Series([0.01, -0.02, 0.03, 0.015, -0.005, 0.02], index=idx)
    b = pd.Series([0.00, 0.01, -0.01, 0.02, 0.005, -0.015], index=idx)
    res = metrics.paired_block_bootstrap_sharpe_diff(a, b, block_length=len(a), n_draws=200)
    expected = metrics.annualized_sharpe(a) - metrics.annualized_sharpe(b)
    assert res.ci_low == pytest.approx(expected, abs=1e-10)
    assert res.ci_high == pytest.approx(expected, abs=1e-10)
    assert res.point_estimate == pytest.approx(expected)


def test_paired_bootstrap_reproducible_with_fixed_seed():
    idx = pd.period_range("2020-01", periods=50, freq="M")
    a = pd.Series(np.linspace(-0.02, 0.04, 50), index=idx)
    b = pd.Series(np.linspace(0.01, -0.03, 50), index=idx)
    seed = metrics.BOOTSTRAP_SEED
    res1 = metrics.paired_block_bootstrap_sharpe_diff(a, b, block_length=3, n_draws=500, seed=seed)
    res2 = metrics.paired_block_bootstrap_sharpe_diff(a, b, block_length=3, n_draws=500, seed=seed)
    assert np.array_equal(res1.draws, res2.draws)
    assert res1.ci_low == res2.ci_low
    assert res1.ci_high == res2.ci_high


def test_paired_bootstrap_requires_matching_index():
    a = pd.Series([0.01, 0.02, 0.03], index=pd.period_range("2020-01", periods=3, freq="M"))
    b = pd.Series([0.01, 0.02, 0.03], index=pd.period_range("2020-02", periods=3, freq="M"))
    with pytest.raises(ValueError, match="identical index"):
        metrics.paired_block_bootstrap_sharpe_diff(a, b)


def test_paired_bootstrap_rejects_invalid_block_length():
    idx = pd.period_range("2020-01", periods=10, freq="M")
    a = pd.Series(np.linspace(-0.02, 0.04, 10), index=idx)
    b = pd.Series(np.linspace(0.01, -0.02, 10), index=idx)
    with pytest.raises(ValueError, match="block_length"):
        metrics.paired_block_bootstrap_sharpe_diff(a, b, block_length=0)
    with pytest.raises(ValueError, match="block_length"):
        metrics.paired_block_bootstrap_sharpe_diff(a, b, block_length=11)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
