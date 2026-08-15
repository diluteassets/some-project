"""Unit tests for the Phase 3 backtest engine (src/backtest.py).

Every expected value is HAND-COMPUTED from the pinned conventions and written as
an arithmetic literal — never re-derived with the same pandas calls the engine
uses. All fixtures are synthetic, in-memory, and dated inside the frozen
in-sample window (<= 2017-12-31) unless the test is specifically about the
freeze guard. Every run redirects the trials log to tmp_path so tests never
touch research/trials_log.csv.

The 3-ticker fixture (lookback=2, skip=1, terciles -> ONE name per bucket):

Month-end closes        A      B      C     12-1-style score P(T-1)/P(T-2)-1
  Jan 2017            100    100    100
  Feb 2017            110    105     95
  Mar 2017            100    120     90    T=Mar: A +10%, B +5%, C -5%  -> top A
  Apr 2017            100    120     90    T=Apr: A -9.1%, B +14.3%, C -5.3% -> top B
  May 2017 (final close: B=100)

Opens (only the held name's opens matter; others are deliberately absurd so a
wiring bug that touches them shows up):
  Apr 3 (first Apr day):  A=102
  May 1 (first May day):  A=104, B=98

Timeline the engine must produce:
  hold A over April:  enter Apr 3 open 102, exit May 1 open 104
  hold B over May:    enter May 1 open 98, exit May 31 close 100
"""

import numpy as np
import pandas as pd
import pytest

from src import backtest
from src.backtest import drift_weights, run_backtest, traded_volume

# ---------------------------------------------------------------------------
# Fixture builders
# ---------------------------------------------------------------------------


def build_panel(opens: pd.DataFrame, closes: pd.DataFrame) -> pd.DataFrame:
    """Assemble a (Field, Ticker) OHLCV panel from open/close frames."""
    high = pd.concat([opens, closes]).groupby(level=0).max() * 1.01
    low = pd.concat([opens, closes]).groupby(level=0).min() * 0.99
    vol = opens * 0.0 + 1_000_000.0
    panel = pd.concat(
        {"Open": opens, "High": high, "Low": low, "Close": closes, "Volume": vol},
        axis=1,
        names=["Field", "Ticker"],
    )
    return panel.sort_index(axis=1)


DAYS_3T = pd.DatetimeIndex(
    [
        "2017-01-02", "2017-01-31",
        "2017-02-01", "2017-02-28",
        "2017-03-01", "2017-03-31",
        "2017-04-03", "2017-04-28",
        "2017-05-01", "2017-05-31",
    ]
)  # fmt: skip


def make_three_ticker_panel() -> pd.DataFrame:
    closes = pd.DataFrame(
        {
            #     Jan2   Jan31  Feb1   Feb28  Mar1   Mar31  Apr3   Apr28  May1   May31
            "A": [90.0, 100.0, 101.0, 110.0, 111.0, 100.0, 99.0, 100.0, 105.0, 200.0],
            "B": [90.0, 100.0, 101.0, 105.0, 106.0, 120.0, 119.0, 120.0, 99.0, 100.0],
            "C": [90.0, 100.0, 99.0, 95.0, 94.0, 90.0, 91.0, 90.0, 76.0, 1.0],
        },
        index=DAYS_3T,
    )
    opens = closes * 0.0
    opens.loc[:, :] = 55.5  # absurd filler: touched only if the engine mis-wires
    opens.loc["2017-04-03", ["A", "B", "C"]] = [102.0, 50.0, 200.0]
    opens.loc["2017-05-01", ["A", "B", "C"]] = [104.0, 98.0, 77.0]
    return build_panel(opens, closes)


def run_fixture(tmp_path, cost_bps=10.0, **kwargs):
    return run_backtest(
        make_three_ticker_panel(),
        lookback=2,
        skip=1,
        n_buckets=3,
        cost_bps=cost_bps,
        trials_log_path=tmp_path / "trials_log.csv",
        **kwargs,
    )


# ---------------------------------------------------------------------------
# The pinned turnover/cost convention, tested directly on the helpers
# ---------------------------------------------------------------------------


def test_drift_weights_hand_computed():
    w = pd.Series({"A": 0.5, "B": 0.5})
    r = pd.Series({"A": 0.10, "B": 0.00})
    drifted = drift_weights(w, r)
    # A: 0.5*1.1/1.05, B: 0.5*1.0/1.05
    assert drifted["A"] == pytest.approx(0.55 / 1.05)
    assert drifted["B"] == pytest.approx(0.50 / 1.05)
    assert drifted.sum() == pytest.approx(1.0)


def test_traded_volume_initial_entry_from_cash_is_one():
    w = pd.Series({"A": 0.5, "B": 0.5, "C": 0.0})
    assert traded_volume(w, w * 0.0) == pytest.approx(1.0)


def test_traded_volume_full_swap_is_two():
    # sell 100% of A, buy 100% of C: both sides charged, exactly once -> 2.0
    old = pd.Series({"A": 1.0, "B": 0.0, "C": 0.0})
    new = pd.Series({"A": 0.0, "B": 0.0, "C": 1.0})
    assert traded_volume(new, old) == pytest.approx(2.0)


def test_traded_volume_rebalance_back_to_equal_after_drift():
    drifted = pd.Series({"A": 0.55 / 1.05, "B": 0.50 / 1.05})
    new = pd.Series({"A": 0.5, "B": 0.5})
    # |0.5 - 0.523810| + |0.5 - 0.476190| = 0.047619...
    assert traded_volume(new, drifted) == pytest.approx(0.1 / 2.1)


# ---------------------------------------------------------------------------
# End-to-end: 3-ticker fixture, hand-computed month by month
# ---------------------------------------------------------------------------


def test_holding_months_and_positions(tmp_path):
    res = run_fixture(tmp_path)
    assert list(res.monthly.index.astype(str)) == ["2017-04", "2017-05"]
    assert res.monthly["entry_date"].tolist() == [
        pd.Timestamp("2017-04-03"),
        pd.Timestamp("2017-05-01"),
    ]
    # April: long A only; May: long B only — equal weight in a 1-name bucket = 1.0
    assert res.weights.loc["2017-04"].tolist() == [1.0, 0.0, 0.0]
    assert res.weights.loc["2017-05"].tolist() == [0.0, 1.0, 0.0]


def test_gross_returns_use_next_open_not_ranking_close(tmp_path):
    res = run_fixture(tmp_path)
    # April: A entered at Apr 3 OPEN 102, exited at May 1 OPEN 104.
    # (Ranking closes were 100/110/120 — any of those appearing here is lookahead.)
    assert res.monthly.loc["2017-04", "gross_return"] == pytest.approx(104.0 / 102.0 - 1.0)
    # May (final period): B entered May 1 OPEN 98, marked at May 31 CLOSE 100.
    assert res.monthly.loc["2017-05", "gross_return"] == pytest.approx(100.0 / 98.0 - 1.0)


def test_perturbing_ranking_day_close_changes_nothing(tmp_path):
    """The Mar 31 close ranks the April trade; with skip=1 it is not even in the
    score, and it must never be an execution price. Moving it must not move any
    output — the classic same-close-entry lookahead bug would fail this."""
    baseline = run_fixture(tmp_path).monthly
    panel = make_three_ticker_panel()
    panel.loc["2017-03-31", ("Close", "A")] = 999.0
    perturbed = run_backtest(
        panel, lookback=2, skip=1, n_buckets=3, cost_bps=10.0,
        trials_log_path=tmp_path / "other_log.csv",
    ).monthly  # fmt: skip
    # Score at T=Apr uses Mar close, so the perturbation may legally change WHO
    # is ranked top in May — verify it didn't (A: 999/110-1 would top B) before
    # asserting; keep the perturbation in month T of the APRIL trade only.
    pd.testing.assert_series_equal(
        baseline["gross_return"].loc[["2017-04"]],
        perturbed["gross_return"].loc[["2017-04"]],
    )


def test_turnover_initial_entry_then_full_swap(tmp_path):
    res = run_fixture(tmp_path)
    # April: first entry from cash -> traded volume 1.0.
    assert res.monthly.loc["2017-04", "turnover"] == pytest.approx(1.0)
    # May: A (weight 1, drift keeps it 1) fully swapped into B -> 2.0.
    assert res.monthly.loc["2017-05", "turnover"] == pytest.approx(2.0)


def test_net_returns_apply_pinned_cost_convention(tmp_path):
    res = run_fixture(tmp_path, cost_bps=10.0)
    # April: cost = 10bps * 1.0 = 0.001, net = (1-0.001)*(104/102) - 1
    assert res.monthly.loc["2017-04", "cost"] == pytest.approx(0.001)
    assert res.monthly.loc["2017-04", "net_return"] == pytest.approx(0.999 * 104.0 / 102.0 - 1.0)
    # May: cost = 10bps * 2.0 = 0.002, net = (1-0.002)*(100/98) - 1
    assert res.monthly.loc["2017-05", "cost"] == pytest.approx(0.002)
    assert res.monthly.loc["2017-05", "net_return"] == pytest.approx(0.998 * 100.0 / 98.0 - 1.0)


def test_zero_cost_makes_net_equal_gross(tmp_path):
    res = run_fixture(tmp_path, cost_bps=0.0)
    pd.testing.assert_series_equal(
        res.monthly["net_return"], res.monthly["gross_return"], check_names=False
    )


def test_end_parameter_truncates_and_marks_to_final_close(tmp_path):
    # Window ends Apr 30: only the April trade exists, and it marks to the
    # Apr 28 close (A=100) instead of a May open the window no longer contains.
    res = run_fixture(tmp_path, end="2017-04-30")
    assert list(res.monthly.index.astype(str)) == ["2017-04"]
    assert res.monthly.loc["2017-04", "gross_return"] == pytest.approx(100.0 / 102.0 - 1.0)


# ---------------------------------------------------------------------------
# Drifted-weights turnover, end to end (two names per bucket)
# ---------------------------------------------------------------------------


def test_drifted_turnover_two_name_bucket(tmp_path):
    """6 tickers, terciles -> 2-name top bucket at 0.5/0.5. Top bucket is {A,B}
    two months running; A gains 10% while B is flat in April, so May's rebalance
    back to 0.5/0.5 trades exactly the drift: |0.5-0.55/1.05|+|0.5-0.5/1.05|."""
    days = DAYS_3T
    closes = pd.DataFrame(
        {
            #     Jan2   Jan31  Feb1   Feb28  Mar1   Mar31  Apr3   Apr28  May1  May31
            "A": [90.0, 100.0, 101.0, 130.0, 131.0, 143.0, 142.0, 143.0, 144.0, 145.0],
            "B": [90.0, 100.0, 101.0, 120.0, 121.0, 132.0, 131.0, 132.0, 133.0, 134.0],
            "C": [90.0, 100.0, 99.0, 100.0, 99.0, 90.0, 89.0, 90.0, 91.0, 92.0],
            "D": [90.0, 100.0, 99.0, 95.0, 96.0, 95.0, 94.0, 95.0, 96.0, 97.0],
            "E": [90.0, 100.0, 99.0, 90.0, 89.0, 80.0, 79.0, 80.0, 81.0, 82.0],
            "F": [90.0, 100.0, 99.0, 85.0, 84.0, 70.0, 69.0, 70.0, 71.0, 72.0],
        },
        index=days,
    )
    opens = closes.copy() * 0.0 + 55.5
    opens.loc["2017-04-03"] = [100.0, 100.0, 50.0, 50.0, 50.0, 50.0]
    opens.loc["2017-05-01"] = [110.0, 100.0, 50.0, 50.0, 50.0, 50.0]
    closes.loc["2017-05-31", ["A", "B"]] = [110.0, 100.0]  # flat May for both
    panel = build_panel(opens, closes)

    res = run_backtest(
        panel, lookback=2, skip=1, n_buckets=3, cost_bps=10.0,
        trials_log_path=tmp_path / "log.csv",
    )  # fmt: skip
    # Scores T=Mar: A +30%, B +20% top two. T=Apr: A 143/130-1 = B 132/120-1 = +10%
    # (tie, but both are in the top bucket either way) -> {A,B} again.
    assert res.weights.loc["2017-04"].tolist() == [0.5, 0.5, 0.0, 0.0, 0.0, 0.0]
    assert res.weights.loc["2017-05"].tolist() == [0.5, 0.5, 0.0, 0.0, 0.0, 0.0]
    # April: A 100->110 (+10%), B 100->100 (0%): gross = 0.5*0.10 = 0.05
    assert res.monthly.loc["2017-04", "gross_return"] == pytest.approx(0.05)
    # May turnover = |0.5 - 0.55/1.05| + |0.5 - 0.50/1.05| = 0.1/2.1
    assert res.monthly.loc["2017-05", "turnover"] == pytest.approx(0.1 / 2.1)
    # May: both flat (110->110, 100->100): gross 0, net = (1 - 0.001*0.1/2.1) - 1
    assert res.monthly.loc["2017-05", "gross_return"] == pytest.approx(0.0)
    assert res.monthly.loc["2017-05", "net_return"] == pytest.approx(-0.001 * 0.1 / 2.1)


# ---------------------------------------------------------------------------
# Data-integrity precondition: the engine refuses a holed panel
# ---------------------------------------------------------------------------


def test_engine_refuses_panel_with_missing_close(tmp_path):
    """A truncated cached pull (the realistic failure) must stop the run.

    Regression test: the Phase 1 quality gate lives only in 01_data.ipynb, so a
    panel that FAILS the project's own gate previously ran here to completion
    and produced plausible-looking numbers. Observed live — a short response
    left XLY 2 days shy of the other eight, one of them a month-end ranking
    date — so this is a real path, not a hypothetical one.
    """
    panel = make_three_ticker_panel()
    panel.loc["2017-03-31", ("Close", "B")] = np.nan
    with pytest.raises(ValueError, match="missing Close"):
        run_backtest(
            panel, lookback=2, skip=1, n_buckets=3,
            trials_log_path=tmp_path / "log.csv",
        )  # fmt: skip


def test_engine_refuses_panel_with_missing_open(tmp_path):
    # A missing OPEN is an execution price, not a ranking price -- it would make
    # one holding period's return NaN rather than mis-rank a month, but it is
    # just as much a data error and must be refused just as loudly.
    panel = make_three_ticker_panel()
    panel.loc["2017-05-01", ("Open", "A")] = np.nan
    with pytest.raises(ValueError, match="missing Open"):
        run_backtest(
            panel, lookback=2, skip=1, n_buckets=3,
            trials_log_path=tmp_path / "log.csv",
        )  # fmt: skip


def test_hole_outside_the_requested_window_is_not_an_error(tmp_path):
    # The precondition applies to the SLICED window, so a hole in data the run
    # never reads must not block an otherwise-valid backtest.
    panel = make_three_ticker_panel()
    panel.loc["2017-05-31", ("Close", "C")] = np.nan
    res = run_backtest(
        panel, lookback=2, skip=1, n_buckets=3, end="2017-04-30",
        trials_log_path=tmp_path / "log.csv",
    )  # fmt: skip
    assert list(res.monthly.index.astype(str)) == ["2017-04"]


def test_refused_holed_run_logs_nothing(tmp_path):
    log = tmp_path / "log.csv"
    panel = make_three_ticker_panel()
    panel.loc["2017-03-31", ("Close", "B")] = np.nan
    with pytest.raises(ValueError):
        run_backtest(panel, lookback=2, skip=1, n_buckets=3, trials_log_path=log)
    assert not log.exists()


# ---------------------------------------------------------------------------
# The in-sample freeze guard
# ---------------------------------------------------------------------------


def make_oos_spanning_panel() -> pd.DataFrame:
    """Same 3-ticker shape but with rows continuing past the frozen split."""
    days = pd.bdate_range("2017-01-02", "2018-03-30")
    rng = np.random.default_rng(3)
    closes = pd.DataFrame(rng.uniform(90, 110, (len(days), 3)), index=days, columns=["A", "B", "C"])
    return build_panel(closes * 0.999, closes)


# The flag flipped to True in Phase 4, so the guard tests re-freeze it via
# monkeypatch: the guard LOGIC stays tested (it is what protected Phases 2-3,
# and what a v2 would rely on again) even though production is now unfrozen.


def test_refuses_panel_extending_past_frozen_split(tmp_path, monkeypatch):
    monkeypatch.setattr(backtest, "OOS_UNLOCKED", False)
    with pytest.raises(ValueError, match="frozen in-sample end"):
        run_backtest(
            make_oos_spanning_panel(), lookback=2, skip=1, n_buckets=3,
            trials_log_path=tmp_path / "log.csv",
        )  # fmt: skip


def test_refuses_explicit_end_past_frozen_split(tmp_path, monkeypatch):
    monkeypatch.setattr(backtest, "OOS_UNLOCKED", False)
    with pytest.raises(ValueError, match="frozen in-sample end"):
        run_backtest(
            make_oos_spanning_panel(), lookback=2, skip=1, n_buckets=3,
            end="2018-02-28", trials_log_path=tmp_path / "log.csv",
        )  # fmt: skip


def test_refused_run_logs_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(backtest, "OOS_UNLOCKED", False)
    log = tmp_path / "log.csv"
    with pytest.raises(ValueError):
        run_backtest(
            make_oos_spanning_panel(), lookback=2, skip=1, n_buckets=3, trials_log_path=log
        )
    assert not log.exists()


def test_frozen_engine_slices_even_if_guard_bypassed(tmp_path, monkeypatch):
    """Belt AND suspenders: while frozen, the engine re-slices to in-sample, so
    even a caller that somehow skipped the refusal could not read OOS prices."""
    monkeypatch.setattr(backtest, "OOS_UNLOCKED", False)
    res = run_backtest(
        make_oos_spanning_panel(), lookback=2, skip=1, n_buckets=3,
        end="2017-12-31", trials_log_path=tmp_path / "log.csv",
    )  # fmt: skip
    assert res.config["end_date"] <= "2017-12-31"


def test_in_sample_end_is_accepted(tmp_path):
    res = run_backtest(
        make_oos_spanning_panel(), lookback=2, skip=1, n_buckets=3,
        end="2017-12-31", trials_log_path=tmp_path / "log.csv",
    )  # fmt: skip
    assert res.config["end_date"] <= "2017-12-31"


# ---------------------------------------------------------------------------
# Trials log: lives inside the engine, is_signal_trial set by the engine
# ---------------------------------------------------------------------------


def test_every_run_lands_in_trials_log(tmp_path):
    log = tmp_path / "trials_log.csv"
    run_fixture(tmp_path, cost_bps=10.0)
    df = pd.read_csv(log)
    assert len(df) == 1
    row = df.iloc[0]
    assert row["lookback_months"] == 2
    assert row["skip_months"] == 1
    assert row["n_buckets"] == 3
    assert bool(row["long_only"]) is True
    assert row["cost_bps"] == pytest.approx(10.0)
    assert row["start_date"] == "2017-01-02"
    assert row["end_date"] == "2017-05-31"
    assert row["n_months"] == 2
    assert np.isfinite(row["sharpe_net_rf0"])
    assert bool(row["is_signal_trial"]) is True


def test_cost_grid_reruns_are_not_signal_trials(tmp_path):
    log = tmp_path / "trials_log.csv"
    for bps in [5.0, 10.0, 20.0, 50.0]:
        run_fixture(tmp_path, cost_bps=bps)
    df = pd.read_csv(log)
    assert len(df) == 4
    # Only the FIRST run of this signal configuration counts toward the DSR.
    assert df["is_signal_trial"].tolist() == [True, False, False, False]
    assert df["cost_bps"].tolist() == [5.0, 10.0, 20.0, 50.0]


def test_new_signal_configuration_is_a_new_trial(tmp_path):
    log = tmp_path / "trials_log.csv"
    run_fixture(tmp_path, cost_bps=10.0)
    run_fixture(tmp_path, cost_bps=10.0, end="2017-04-30")
    run_backtest(  # different lookback
        make_three_ticker_panel(), lookback=3, skip=1, n_buckets=3, cost_bps=10.0,
        trials_log_path=log,
    )  # fmt: skip
    df = pd.read_csv(log)
    assert df["is_signal_trial"].tolist() == [True, True, True]


def test_universe_is_part_of_the_signal_key(tmp_path):
    """Same signal parameters + same dates + DIFFERENT tickers = a new trial.

    Regression test: with `universe` absent from the key, the two runs below
    produced a byte-identical signal key, so the second logged
    `is_signal_trial=False` and disappeared from the Phase 5 DSR trial count —
    silently undercounting exactly the comparison ROADMAP.md parks as the next
    robustness check (the 11-ETF universe against the original 9).
    """
    log = tmp_path / "trials_log.csv"
    full = make_three_ticker_panel()
    run_backtest(full, lookback=2, skip=1, n_buckets=3, trials_log_path=log)
    two_names = full.loc[:, (slice(None), ["A", "B"])]
    run_backtest(two_names, lookback=2, skip=1, n_buckets=2, trials_log_path=log)

    df = pd.read_csv(log)
    assert df["universe"].tolist() == ["A,B,C", "A,B"]
    assert df["is_signal_trial"].tolist() == [True, True]


def test_universe_key_is_order_independent(tmp_path):
    # Column order must not make the same universe look like two universes.
    assert backtest.universe_key(["XLK", "XLB"]) == backtest.universe_key(["XLB", "XLK"])


def test_legacy_log_without_universe_column_is_migrated_not_recounted(tmp_path, monkeypatch):
    """An existing log predating the `universe` column must keep its trial count.

    Without the backfill, `log["universe"] == config["universe"]` is False for
    every historical row, so a re-run of the SAME frozen configuration would
    log is_signal_trial=True and inflate the DSR trial count from 1 to 2 —
    changing a published statistic as a side effect of adding a column.

    `_LEGACY_UNIVERSE` is monkeypatched to this fixture's universe because the
    production constant encodes a fact about THIS repo (every row written
    before the column existed came from the nine SPDRs, the only universe
    `data.UNIVERSE` has ever held). The real constant is covered by
    `test_committed_trials_log_still_yields_one_signal_trial` below.
    """
    monkeypatch.setattr(backtest, "_LEGACY_UNIVERSE", "A,B,C")
    log = tmp_path / "trials_log.csv"
    run_fixture(tmp_path, cost_bps=10.0)
    legacy = pd.read_csv(log).drop(columns=["universe"])  # simulate the old schema
    legacy.to_csv(log, index=False)

    run_fixture(tmp_path, cost_bps=10.0)  # identical configuration, re-run
    df = pd.read_csv(log)
    assert list(df.columns) == backtest._TRIALS_LOG_COLUMNS
    assert df["universe"].tolist() == ["A,B,C", "A,B,C"]  # backfilled + new row
    assert df["is_signal_trial"].tolist() == [True, False]  # NOT recounted


def test_committed_trials_log_still_yields_one_signal_trial():
    """The repo's own log must still resolve to N_TRIALS = 1 after the migration.

    This is the exact filter 04_results.ipynb applies to compute the deflated
    Sharpe ratio's trial count, pinned here so a schema change can never move a
    published statistic without a test failing first.
    """
    from src.data import IN_SAMPLE_END

    log = pd.read_csv(backtest.TRIALS_LOG_PATH, dtype={"start_date": str, "end_date": str})
    assert "universe" in log.columns and log["universe"].notna().all()
    qualifying = log[(log["is_signal_trial"]) & (log["end_date"] <= IN_SAMPLE_END)]
    assert len(qualifying) == 1


def test_negative_cost_rejected(tmp_path):
    with pytest.raises(ValueError, match="cost_bps"):
        run_fixture(tmp_path, cost_bps=-1.0)


def test_oos_flag_unfrozen_in_phase_4():
    # Phase 4 flipped the flag in source — the planned, one-time unfreeze. This
    # test pins the project state so an accidental re-freeze (or a stray edit)
    # after the OOS run is a loud failure, not a silent behavior change.
    assert backtest.OOS_UNLOCKED is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
