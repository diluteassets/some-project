# ROADMAP — Cross-Sectional Momentum Strategy

> **What this file is.** The working build log, kept as the project was built
> rather than written up afterwards — plan first, then checkboxes, then a dated
> note under each phase recording what was decided and what surprised us. It is
> deliberately not tidied into a narrative: the value of a build log is that it
> shows the wrong turns, not just the destination. If you want the finished
> result, read [`README.md`](README.md) instead; this is the audit trail behind
> it.
>
> **Status:** all six phases complete. Two items remain deliberately unchecked
> and are marked optional in their own Definition of Done (walk-forward
> re-validation in Phase 5, a blog-post version in Phase 6).
>
> **The four `Post-review addendum` blocks** at the ends of Phases 5 and 6 are
> the records of independent audits run against the finished repo. Each lists
> what was found, what was fixed, what was verified sound, and — where a
> previously published claim turned out to be wrong — the correction, in place,
> rather than a silent edit. Addendum #4 is the most recent (2026-08-15).

Status: check boxes as they're completed. Add a short note under a phase if a
judgment call was made — future sessions need to know *why*, not just *what*.

---

## Phase 0 — Setup
**Goal:** a working, empty project skeleton so every later phase has somewhere to go.

- [x] Create repo structure per CLAUDE.md layout
- [x] `requirements.txt`: pandas, numpy, yfinance, matplotlib, pytest, ruff, black,
      jupyter, statsmodels, quantstats, getFamaFrenchFactors — every entry pinned
      to an exact version (`==`), recorded from the actually-installed environment
      (`pip freeze` filtered to direct deps), not guessed
- [x] `pyproject.toml` with ruff + black config
- [x] `.gitignore`: `data/`, `.venv/`, `__pycache__/`, `.ipynb_checkpoints/`, `.env`
- [x] Confirm environment installs cleanly (`pip install -r requirements.txt`)

*Note: Python 3.11.15; pandas resolved to 3.0.3 and numpy to 2.4.6 (current as of
2026-07) — both pinned exactly. `settings.json` found at repo root was moved to
`.claude/settings.json` per the CLAUDE.md layout.*

**Definition of done:** `pytest` runs (even with zero tests) and `ruff check .` runs,
both with no errors.

---

## Phase 1 — Data
**Goal:** a reliable, cached, point-in-time-aware price dataset for a fixed universe,
with the in-sample / out-of-sample boundary fixed before any signal work exists.

- [x] Pick universe: WIG20 constituents *or* the SPDR sector ETFs — pick one,
      don't hedge between both for v1. Relevant trade-offs, decided here once:
      - **SPDR ETFs**: use the ORIGINAL 9 (XLB, XLE, XLF, XLI, XLK, XLP, XLU,
        XLV, XLY), all live since December 1998 — NOT the current 11. XLRE
        (2015) and XLC (2018) have partial history, and the 2018 GICS
        reshuffle that created XLC moved Google/Meta out of XLK, changing
        sector definitions mid-sample. The 9-ETF universe is genuinely fixed,
        survivorship-clean, and gives ~27 years of history instead of 10.
        Document the GICS-reshuffle caveat (XLK's composition still changed in
        2018 even though the ticker didn't) in code comments.
      - **WIG20**: today's constituent list is survivorship-biased and must be
        labelled as such; realistic WSE trading costs are well above 10bps
        (see Phase 3); returns are PLN against USD factor benchmarks (see
        Phase 5). All workable, but all three must be carried honestly.
- [x] Pull the MAXIMUM available daily OHLCV history for the chosen universe —
      not a round 10 years. Statistical power is the binding constraint on this
      whole project (see Phase 5); with monthly rebalancing, every extra year is
      12 more observations, and there is no other way to get them
- [x] Pull with `auto_adjust=True` (or the Stooq equivalent) so Open, High, Low,
      and Close are ALL adjusted consistently — never adjusted close alongside
      raw open. Add an automated check that fails loudly if a raw and adjusted
      field are ever mixed
- [x] **Fix the in-sample / out-of-sample split date NOW**, before any signal
      code exists: roughly the last ~30% of history is out-of-sample. Write the
      date as a constant in `src/data.py` with a comment marking it frozen.
      Choosing it requires no tuning — it's just a date — and fixing it this
      early is what makes "the out-of-sample period was never looked at" true
      rather than aspirational
- [x] Cache raw pulls to `data/raw/` so re-runs don't re-hit the API
- [x] Write a data-quality check: no missing trading days beyond known holidays,
      no zero/negative prices, splits/dividends handled, adjusted-field
      consistency confirmed
- [x] Explicitly document in code comments the survivorship status of the chosen
      universe (the 9 original SPDRs: effectively clean; today's WIG20 list:
      biased, say so)

*Phase 1 DONE (2026-07-11): universe = the original 9 SPDRs (user-confirmed).
Panel: 1998-12-22 .. 2026-07-10, 6,928 trading days × 9 tickers, no gaps. Split
frozen in `src/data.py`: in-sample ends 2017-12-31 (4,787 days), OOS starts
2018-01-01 (2,141 days, ~31% of history — includes the 2020 COVID
crash-and-rebound, relevant to Phase 4's regime check). Quality report fully
clean, including the adjusted-vs-raw check (early XLK adjusted/raw = 0.74, i.e.
adjustment confirmed applied to all OHLC fields) and the NYSE calendar budget
(2001's 13 missing weekdays = 9 holidays + the 4-day 9/11 closure). Judgment
calls: (1) yfinance's default TLS impersonation ("chrome", with ECH) is reset by
TLS-inspecting proxies such as this remote environment's — `_download()` falls
back to chrome110/safari profiles; harmless noise on the first attempt, data
identical. (2) `data/raw/` is gitignored, so a fresh clone re-pulls from Yahoo on
first notebook run; numbers could differ slightly if Yahoo restates adjustments —
acceptable for v1, noted for the Phase 6 reproducibility statement.*

**Definition of done:** `notebooks/01_data.ipynb` runs top to bottom and produces a
clean price panel plus a printed data-quality report (date range, row counts, gaps
found, adjustment-consistency check), and the frozen out-of-sample split date is in
`src/data.py`.

---

## Phase 2 — Signal
**Goal:** a monthly momentum score per asset, correctly excluding the most recent
month — grounded in the actual literature, not just convention-by-assumption.
**All work in this phase uses in-sample data only.**

- [x] Compute trailing 12-month return, skipping the most recent 1 month (the
      standard 12-1 convention)
- [x] Rank universe monthly; assign to top/bottom bucket — sized to the ACTUAL
      universe: with the 9 sector ETFs, quintiles would mean ~2 names per bucket
      (a coin flip), so use terciles (top/bottom 3); with WIG20's 20 names,
      terciles (~6-7 names) also make sense; quintiles only become reasonable
      somewhere above ~25 names. Note: an earlier version of this file had the
      small/large examples reversed — the ETF universe is the SMALLER one
- [x] Unit test: hand-compute the momentum score for 2-3 known dates/tickers and
      assert the function matches
- [x] **Literature grounding**: read enough of Jegadeesh & Titman (1993) to confirm
      the 12-1 convention and the rough magnitude of return it originally
      documented, so the implementation has something real to be checked against
- [x] **If the universe is the sector ETFs**: also read the core finding of
      Moskowitz & Grinblatt (1999), "Do Industries Explain Momentum?" — momentum
      across industry portfolios is its own documented effect, distinct from
      individual-stock momentum, and it is the actual thing a sector-ETF
      implementation tests. Citing J&T alone for a sector-level strategy is a
      subtle mismatch a careful reader would catch
- [x] **Momentum crash awareness**: read the core finding of Daniel & Moskowitz
      (2016), "Momentum Crashes" — the strategy's short leg is what blows up,
      specifically after a market decline followed by a sharp rebound, because
      past losers' betas spike in exactly that window. A long-only design
      (chosen in Phase 3) is structurally much less exposed to this. Write that
      down as the *reason*, not just "simpler to implement"
- [x] Write `research/literature_notes.md`: one paragraph each on the 12-1
      convention's origin, the momentum-crash mechanism, why long-only was
      chosen partly because of it, and (if sector ETFs) the industry-momentum
      finding and what it means for interpreting the result

**Definition of done:** `notebooks/02_signal.ipynb` shows the signal computed and
sanity-checked against at least one manually-verified data point — on in-sample
data only — and `research/literature_notes.md` exists with the paragraphs above.

**Phase 2 notes (2026-07-11):** terciles (top/bottom 3 of 9) per the roadmap's own
sizing rule. Kept the 12-1 window even though Moskowitz & Grinblatt find industry
momentum strong at 1-month horizons — comparability with the standard convention,
and avoiding a horizon search that would inflate Phase 5's trial count (caveat
recorded in the notes). Long-only *rationale* (crash mechanism + M&G's buy-side
finding) is written down now; the decision is formalized in Phase 3 as scheduled.
The notebook's manual spot-check caught an off-by-one in its own hand-picked date
(T−12 for Dec-2007 is Dec-2006, not Nov-2006) — the pipeline was right, the first
draft of the check was wrong; left documented in the notebook as a warning.


---

## Phase 3 — Backtest engine
**Goal:** a vectorized, monthly-rebalanced backtest with realistic costs and no
timing leakage between signal and execution.
**Every backtest in this phase runs on the in-sample window only.** Running even
one "just to see" full-history backtest here burns the out-of-sample period and
invalidates Phase 4's headline claim — this is now a non-negotiable in CLAUDE.md.

- [x] Build the rebalance loop by hand (pandas/numpy) — no backtesting library
      for this core piece. The engine takes a date range and must be physically
      incapable of reading past the in-sample end date until Phase 4 unfreezes it
- [x] Decide and document: long-only or long/short. Long-only is simpler, more
      realistic for a retail-scale writeup, *and* structurally avoids most of the
      momentum-crash risk documented in Phase 2 — record both reasons
- [x] Weighting within the bucket: equal-weight (pinned in CLAUDE.md) — document
      in code comments
- [x] Rank using month-T close; enter positions at the T+1 open (or next available
      price) — never the same close used to rank. Comment this explicitly in code
      so a future reader doesn't "fix" it into a lookahead bug. Both prices must
      come from the consistently-adjusted panel from Phase 1
- [x] Apply transaction costs using the pinned convention in CLAUDE.md:
      cost_bps × Σ|Δweight| per rebalance (two-sided traded volume) — flat 10bps
      to start. If the universe is WIG20, treat 10bps as optimistic for WSE
      spreads and expect the realistic base case to sit nearer the 50bps grid
      point than the 10bps one — plan the write-up's framing accordingly
- [x] **Cost sensitivity grid**: re-run the same backtest at 5bps, 10bps, 20bps,
      and 50bps and report all four. If the edge disappears by 20bps, that's the
      headline finding, not a footnote
- [x] Track and output: monthly returns, two-sided turnover, positions over time
- [x] The trials-log append lives INSIDE the backtest engine function (per
      CLAUDE.md), writing lookback, skip, bucket size, cost bps, date range, and
      resulting in-sample Sharpe to `research/trials_log.csv` on every run —
      every run, not just the ones that looked good. Include a boolean column
      `is_signal_trial`: cost-grid re-runs of an identical signal configuration
      are marked False, because varying the cost assumption is not a search over
      signal parameters and should not inflate the trial count in Phase 5's DSR

**Definition of done:** `notebooks/03_backtest.ipynb` produces an in-sample return
series with and without costs, side by side, across the full cost-sensitivity grid,
and `research/trials_log.csv` has one row per configuration actually run so far,
with `is_signal_trial` correctly set.

**Phase 3 notes (2026-07-11):** long-only, both reasons recorded in
`src/backtest.py`'s module docstring (retail realism + Daniel-Moskowitz crash risk
in the short leg). The freeze guard both *refuses* (ValueError) any window ending
past 2017-12-31 and re-slices the panel regardless, gated by an `OOS_UNLOCKED`
flag Phase 4 flips in source. `is_signal_trial` is set by the engine itself (a
run is a trial iff its signal config — lookback/skip/buckets/window — hasn't been
logged before), so a caller can't mis-tag cost-grid re-runs. Judgment call: the
final holding period marks to the last in-sample close (2017-12-29) instead of
the first OOS open, so no price past the freeze is ever needed — one open-vs-close
day out of 216 months. Trials-log Sharpes are labelled `sharpe_net_rf0` because
the Ken French RF series only enters in Phases 4-5. In-sample result: net Sharpe
(rf=0) 0.48/0.46/0.42/0.31 at 5/10/20/50 bps on ~5.7×/yr two-sided turnover — the
absolute net Sharpe stays positive through 20 bps; cost drag is a finding, not
the headline. *(Wording corrected post-Phase-5: "the edge survives 20 bps" is
not the right claim to make from a cost grid alone — Phase 5's factor
regression is what actually tests whether there is an "edge" here, and finds
zero alpha. This note originally used "edge" loosely to mean "the net Sharpe
stays positive," which is what the number above actually shows.)*

---

## Phase 4 — Core validation
**Goal:** an honest answer to "does this hold up on unseen data," not a flattering
one.

- [x] Confirm the out-of-sample split date frozen in Phase 1 was respected: grep
      the notebooks and `trials_log.csv` date ranges to verify nothing has
      touched the out-of-sample window yet. If anything has, say so in the
      write-up — an honest "the OOS window was contaminated by X" beats a quiet
      pretense that it wasn't
- [x] State exactly what's frozen — lookback, skip, bucket size, cost assumption,
      rebalance timing — all chosen on in-sample data only
- [x] Run the out-of-sample period exactly once, with parameters already frozen
- [x] Compute Sharpe ratio, max drawdown, win rate — both in- and out-of-sample —
      using the risk-free rate pinned in CLAUDE.md (the Ken French RF series)
- [x] Compare against buy-and-hold benchmark on the same universe/period
- [x] Acknowledge statistical power up front: an out-of-sample window of a few
      years is only ~36-90 monthly observations depending on the split, and the
      Phase 5 confidence interval on its Sharpe will be wide. That's a property
      of the data, not a flaw in the method — but it gets said explicitly in the
      write-up, not discovered with surprise in Phase 5. (This is also the
      reason Phase 1 pulls maximum history rather than 10 years.)
- [x] Re-read `backtest.py` and `signal.py` specifically hunting for lookahead
      bias — check every `.shift()`, every rolling window boundary, the
      rank-vs-entry timing from Phase 3, and the adjusted-field consistency
      from Phase 1
- [x] Before checking this phase done: "consult the advisor before you continue" —
      a second, stronger read specifically for lookahead bias is worth more here
      than anywhere else in the project
- [x] Write down, explicitly: survivorship bias exposure, regime dependency (does
      the out-of-sample window include a market-decline-then-rebound period,
      which Phase 2's literature notes flag as exactly when momentum is most
      fragile?), and capacity (would this break down past some AUM, even
      hypothetically)

**Definition of done:** a results table (in-sample vs out-of-sample vs benchmark)
plus a written paragraph on each of the three bias/limitation checks above — actual
sentences, not just a checked box.

> **Phase 4 notes (2026-07):** Verification came back clean — all pre-Phase-4
> trials-log rows end 2017-12-29 and notebooks 02/03 slice via `in_sample()`
> only. One disclosed exposure: `01_data.ipynb`'s growth-of-$1 QA plot spans the
> full history, so raw OOS price paths were *seen once* in Phase 1 (no backtest,
> no statistic, no parameter came from it — all frozen parameters are
> literature-standard and pre-declared here). Write-up wording is therefore
> "untouched by any backtest or parameter choice," never "never seen."
> Advisor consult (independent lookahead re-read of signal/backtest/data +
> tests): **no lookahead bug found**; action items applied — panel trimmed to
> the last complete month (2026-06-30) so no partial holding month enters
> monthly stats, and terminal-mark/no-exit-cost treatment disclosed
> symmetrically for strategy and benchmark.
> Judgment calls: single full-history engine run split at the frozen boundary
> (an OOS-only slice would burn the first 12 OOS months as signal warm-up); OOS
> reported at the frozen 10 bps only (cost grid stays in-sample); per-window
> equal-weight buy-and-hold benchmark bought at each window's first entry open;
> Ken French RF trailing publication lag forward-filled (1 month, disclosed).
> **Phase 5 must count DSR trials as trials_log rows with
> `end_date <= data.IN_SAMPLE_END`** — the Phase 4 confirmatory run logged one
> full-history row with `is_signal_trial=True` (new window) that is not a
> search trial and must not inflate the count.
> Result, honestly: in-sample the strategy did NOT beat buy-and-hold net of
> costs and excess of RF (Sharpe 0.35 vs 0.42); out-of-sample 0.75 vs 0.65 with
> a shallower max drawdown (-19% vs -25%), but the ~±0.68 CI half-width at 102
> OOS months makes the two statistically indistinguishable so far.

---

## Phase 5 — Statistical rigor
**Goal:** find out whether the result is actually real, or just one of many things
that were tried. This is the phase most retail backtests skip, and skipping it is
exactly how "found edge" turns into "found noise."

- [x] **Factor benchmark**: pull the actual published momentum factor (UMD/MOM)
      monthly returns from the Ken French Data Library (directly, or via the
      `getFamaFrenchFactors` package) and compare the strategy against it
      directly — not just against buy-and-hold. Use the RF series from the same
      file for all excess-return calculations, so Sharpe and regression use one
      consistent risk-free rate
- [x] **Factor regression**: regress the strategy's excess returns on the
      Fama-French 5 factors *plus* the momentum factor itself (a 6-factor/
      Carhart-style regression), using Newey-West HAC standard errors
      (`statsmodels`, `cov_type="HAC"`), since monthly strategy returns are
      autocorrelated and plain OLS standard errors overstate significance.
      Report alpha, its t-stat, and R². If alpha shrinks to near-zero once the
      momentum factor is included, the honest conclusion is "this replicates
      known momentum," not "this found something new" — that is still a
      legitimate, reportable result, not a failure
- [x] If the chosen universe is WIG20 (Phase 1): note explicitly that Ken
      French's factors are US/developed-market factors AND that strategy
      returns are PLN against USD-denominated factors and risk-free rate, so
      this regression is a directional sanity check, not a precise attribution.
      If the universe is the US sector ETFs, neither caveat applies and the
      regression is a clean test
- [x] **Deflated Sharpe Ratio**: using `research/trials_log.csv` from Phase 3,
      estimate how many effectively independent configurations were tried and
      compute the deflated Sharpe ratio (Bailey & López de Prado, 2014) on the
      in-sample result. Count only rows with `is_signal_trial = True` — the
      cost-grid re-runs vary an assumption, not the signal, and inflating the
      trial count with them would make the DSR misleadingly harsh in a way
      that's just as dishonest as making it misleadingly kind
- [x] **Block-bootstrap confidence interval**: resample the out-of-sample monthly
      returns (~1,000 draws) and report a confidence interval on the Sharpe
      ratio, not just the point estimate — using a BLOCK bootstrap (circular or
      stationary, block length of a few months), not an IID bootstrap. The
      whole reason the factor regression uses HAC errors is that monthly returns
      are autocorrelated; an IID bootstrap ignores exactly that autocorrelation
      and understates the CI width. The two choices must be consistent. Fixed
      seed per CLAUDE.md
- [x] **Independent cross-check**: compute Sharpe, max drawdown, and win rate a
      second way using `quantstats` on the same return series produced by
      `metrics.py`. If they disagree, there is a bug — find it before trusting
      either number
- [ ] *(Optional, not required for v1)* Walk-forward re-validation: re-run the
      already-frozen strategy (no re-tuning) across several rolling windows
      instead of the single static split, to see whether performance is stable
      across time rather than a single lucky or unlucky period. Combinatorial
      Purged Cross-Validation is the more rigorous version of this same idea,
      but full CPCV is disproportionate complexity for a project this size —
      walk-forward on frozen parameters is the pragmatic middle ground if
      pursued at all

- [x] Before writing up results: "consult the advisor before you continue" on the
      Deflated Sharpe Ratio and factor-regression setup specifically — these are
      the two calculations in the whole project where a subtle statistical
      mistake is both easiest to make and hardest to notice by re-reading your
      own code

**Definition of done:** a written statistics section with the factor regression
table (alpha, t-stat, R²), the deflated Sharpe ratio and what it implies about the
number of trials run, the block-bootstrap confidence interval (with the block
choice stated), and confirmation that the independent cross-check matched.

> **Phase 5 notes (2026-07):** Universe is the 9-ETF SPDR set (Phase 1), so the
> WIG20 currency/factor-mismatch caveat above does not apply — the regression is
> a clean test on the same US-market factors and instruments. Factor data source:
> hand-rolled fetchers in `src/data.py` (`fetch_ff5_factors`, `fetch_momentum_factor`,
> `fetch_carhart6_factors`) parsing the Ken French CSV-in-zip files directly,
> the same pattern as the existing FF3/RF fetcher — the `getFamaFrenchFactors`
> package was tried first and rejected: it executes a network call as a
> top-level import side effect and depends on `lxml`, which isn't installed and
> isn't in `requirements.txt`; reusing the project's own hand-rolled, testable
> parser was more consistent with CLAUDE.md's data-source conventions anyway.
> RF is reused from the existing FF3 fetcher (not re-derived from the FF5 file)
> with a cross-file consistency assertion, so Sharpe (Phase 4) and the
> regression (Phase 5) share exactly one risk-free series.
>
> **Results, in full:** in-sample (216 months) Carhart 6-factor regression, HAC
> (Newey-West rule-of-thumb, 4 lags): alpha = -0.001967/mo (-2.34% annualized),
> t = -1.464, p = 0.143, R² = 0.789. Mkt-RF beta 1.03 (t=26.3), UMD beta 0.195
> (t=4.29, significant), RMW beta 0.232 (t=3.09, significant); SMB, HML, CMA not
> significant. **No evidence of alpha beyond known factor exposure** — the
> honest conclusion is replication of momentum/profitability exposure, not a
> new finding.
>
> Deflated Sharpe Ratio: `N_TRIALS=1` (only the single literature-pinned 12-1/
> tercile configuration was ever run in-sample with `is_signal_trial=True` and
> `end_date <= IN_SAMPLE_END`; the Phase 4 full-history confirmatory row is
> correctly excluded by that filter). With one trial, `expected_max_sharpe`
> returns exactly 0 by definition (no multiple-testing correction applies to a
> single trial), so DSR reduces to the skew/kurtosis-adjusted PSR against a
> null of zero: observed monthly Sharpe 0.1024 (annualized 0.3548), skew
> -0.497, Pearson kurtosis 3.728, **DSR = 0.9278**. Caveat carried explicitly in
> the notebook: this corrects for this project's own search only, not for
> momentum's status as an already-published, field-wide-searched anomaly — the
> factor regression's zero-alpha finding is the more appropriate answer to that
> broader concern.
>
> Block-bootstrap OOS Sharpe CI: circular block bootstrap, block length 3
> months (fixed before inspecting the result), 1000 draws, seed 19930331
> (`metrics.BOOTSTRAP_SEED`). Point estimate 0.7452, **95% CI [0.1587,
> 1.3992]** — contains Phase 4's buy-and-hold OOS Sharpe (0.65) comfortably, so
> the out-of-sample window still cannot statistically distinguish the strategy
> from the benchmark, now confirmed with an autocorrelation-respecting method
> rather than Phase 4's IID approximation.
>
> quantstats cross-check matched `metrics.py` on Sharpe, max drawdown, and win
> rate for both windows on the first attempt — no debugging iteration needed
> (stated plainly rather than implying a fight that didn't happen). quantstats'
> `rf` parameter only accepts a scalar annualized rate and cannot represent the
> Ken French series' month-to-month variation, so both windows' RF was
> subtracted first and quantstats was called with `rf=0` on the resulting
> excess-return series — the only way to hand both libraries the identical
> series to check, rather than comparing two different ones.
>
> Advisor consult (Fable, independent review of the DSR and factor-regression
> methodology): overall verdict **sound, four wording fixes applied, no code
> changes needed**. Findings applied: (1) the block-bootstrap docstring and
> notebook claimed IID resampling "understates" CI width as a blanket
> statement, but this project's own OOS excess returns have *negative* lag-1
> autocorrelation (-0.18), which if anything means IID overstates the width
> here — the claim was made direction-agnostic and the Phase 4 paragraph making
> the original one-directional claim was corrected in place, since Phase 5
> discovered evidence contradicting it; (2) "the strategy's edge is real" was
> corrected to "the strategy's Sharpe is real" — DSR speaks to whether the
> Sharpe is noise, not to whether it constitutes skill beyond known factors,
> and the original wording blurred that distinction against the regression's
> own finding; (3) added the field-wide-search caveat above; (4) relabeled the
> Newey-West lag rule as a fixed rule-of-thumb rather than NW's data-dependent
> "automatic bandwidth" procedure, which it is not. One judgment call the
> advisor did not flag but is recorded here: while re-running the notebook to
> verify Phase 5, a bug was found in Phase 4's own "verify OOS untouched"
> assertion — it asserted zero post-in-sample rows in the append-only
> `trials_log.csv`, which can only ever be true on the notebook's first-ever
> execution, breaking the Phase 6 "runs top to bottom" requirement on every
> subsequent run. Fixed by checking that any post-IS rows match this run's own
> frozen full-history signal config (the only kind of repeat that's not
> contamination) rather than asserting there are none.
>
> **Phase 5 verdict, honestly:** the strategy's positive in-sample Sharpe is
> statistically real (DSR 92.8%, single trial, no in-project overfitting to
> correct for) but not novel — it is explained almost entirely by market beta
> and known momentum/profitability factor exposure (zero alpha, p=0.14). The
> out-of-sample Sharpe remains statistically indistinguishable from
> buy-and-hold at this sample size, now via an autocorrelation-aware interval
> rather than an approximation. Combined verdict: long-only 12-1 sector
> momentum on the nine original SPDRs behaves like a diversified,
> momentum-tilted market exposure, not an independent source of edge — the
> correct, publishable conclusion per this project's prime directive, not a
> disappointing one to soften.

> **Post-review addendum (2026-07-12):** an external review of the finished
> project (all 6 phases, 75/75 tests, README claims verified reproducible by
> cloning and running the suite) raised two findings. Both were independently
> verified against live-repulled data before acting on them, not taken on
> faith.
>
> **Finding 1 (bug, fixed):** `04_results.ipynb`'s quantstats cross-check
> (Phase 5 Step 4) computed max drawdown and win rate on the RF-subtracted
> EXCESS return series, while the headline results table (Phase 4 Step 4)
> reports those same two metrics on RAW NET returns — two different
> definitions produced two different numbers for the same window with no
> reconciliation note (IS max drawdown: -41.56% in the cross-check table vs
> -41.11% in the headline table). Sharpe correctly used excess returns in both
> places (the pinned RF convention only applies to Sharpe, not to drawdown or
> win rate — CLAUDE.md doesn't say otherwise, but a nonstandard "excess-return
> drawdown" is not a real quantity anyone could trade, and using it silently
> meant the cross-check was verifying different numbers than the ones printed
> above it, not actually checking the headline table at all). Fixed:
> `compare_against_quantstats` now checks Sharpe on excess returns and max
> drawdown/win rate on the same raw net returns `stat_row` uses, so both
> tables report identical numbers by construction. `src/metrics.py` itself was
> never wrong — `max_drawdown`/`win_rate` correctly compute whatever series
> they're given; the bug was in which series Phase 5's notebook cell handed
> them, one call site, not a design flaw in the metrics layer.
>
> **Finding 2 (genuine gap, addressed with a new check, not a re-run):** the
> "OOS Sharpe is indistinguishable from buy-and-hold" verdict (Phase 4/5) was
> established by checking whether buy-and-hold's OOS Sharpe *point estimate*
> falls inside the strategy's own block-bootstrap CI. That is a test of
> "strategy vs. zero," not "strategy vs. buy-and-hold" — the two return series
> are highly correlated (OOS excess-return correlation, computed from a fresh
> data pull: **0.907**), so their marginal CIs overlap far more readily than
> the actual difference between them varies, understating how precisely the
> comparison is known (the same reason a paired t-test beats an unpaired one
> on correlated samples). This does not touch the OOS-freeze rule: it is a new
> statistical LENS on the already-computed, already-frozen OOS return series,
> not a new backtest run, a new parameter, or a new look at previously-unseen
> data — no re-tuning occurred. Added `metrics.paired_block_bootstrap_sharpe_diff`
> (5 new unit tests, including a hand-computable proof that resampling two
> IDENTICAL series with shared block starts collapses the difference to
> exactly zero — the property that makes pairing more powerful than two
> independent resamples) and a new Phase 5 Step 5 in `04_results.ipynb`.
> Result: the paired OOS 95% CI on the Sharpe difference is **[-0.1821,
> 0.3607]** (point estimate +0.098, 73.9% of draws favor the strategy) —
> roughly half the width the marginal comparison implied, confirming the
> review's mechanism, but it still contains zero. **The verdict is sharpened,
> not overturned:** out-of-sample the strategy is still statistically
> indistinguishable from buy-and-hold at this sample size, now on a tighter,
> more defensible interval instead of an overlap of two wide marginal ranges.
> The in-sample paired test (point -0.0645, CI [-0.2789, 0.1376]) likewise
> confirms the existing "did not beat buy-and-hold, not significantly" finding
> with an actual CI instead of a bare point comparison.
>
> A third, minor point from the review (buy-and-hold is buy-once-and-drift,
> so a monthly-rebalanced equal-weight comparator would be a cleaner "hold the
> universe" benchmark) was read and left unimplemented — the reviewer itself
> flagged it as optional ("take or leave"), it doesn't change any conclusion
> above, and adding a second benchmark definition this late is more
> likely to invite exactly the kind of ambiguous-reinterpretation risk
> CLAUDE.md's pinned-conventions section exists to prevent. Noted here as a
> considered-and-declined idea, not a silently dropped one.
>
> All four notebooks re-executed fresh, top to bottom, after these changes
> (`01_data` → `04_results`); 80/80 tests pass (75 prior + 5 new,
> `test_paired_bootstrap_*`); `ruff check .` clean. The reproduced numbers in
> this addendum came from a live data pull in a fresh environment, not from
> the cached values already in this file — an independent confirmation that
> the project's reproducibility claim holds, not just an assertion of it.

---

## Phase 6 — Write-up
**Goal:** a repo a stranger — or an admissions committee, or a future employer —
could read and trust.

- [x] `README.md`: hypothesis, method, results (including the Phase 5 statistical
      rigor section, not just Sharpe/drawdown), and an explicit limitations
      section — lookahead, survivorship, regime dependency, capacity, AND the
      statistical power of the out-of-sample window. This section is what makes
      it credible, not the returns
- [x] Reproducibility statement in the README: exact-pinned `requirements.txt`,
      fixed seeds, and cached-data instructions, so "reproduce" means the same
      numbers, not similar ones
- [x] Clean up notebooks so each runs top to bottom with no manual intervention
- [ ] Optional: a short blog-post version of the same content for a wider audience
      (not attempted — optional per DoD)

**Definition of done:** everything in the "Definition of done (whole project)"
section of `CLAUDE.md` is satisfied.

**Phase 6 notes (2026-07-11):** all four notebooks (`01_data` → `04_results`)
were executed fresh, top to bottom, in order, with a clean `pip install -r
requirements.txt` venv — this is what "runs top to bottom, unmodified" was
actually verified against, not assumed. Two genuine bugs surfaced only by this
full reproduction (both were latent for anyone re-running the repo, not
artifacts of this session's environment): `research/trials_log.csv` is a
shared, append-only file the engine writes to on every phase's every run, and
two notebooks had assertions that silently assumed they were the *only* thing
ever appending to it. (1) `03_backtest.ipynb`'s trials-log guard asserted every
row in the *entire* file had `end_date <= IN_SAMPLE_END` — true before Phase 4
existed, false forever after, since Phase 4 legitimately appends a later
full-history confirmatory row. Fixed to scope the check to this run's own
appended grid rows only, mirroring the fix `04_results.ipynb`'s own Step-1
guard already used for the identical class of bug (noted in the Phase 5 entry
above). (2) `04_results.ipynb`'s Phase-3-reproduction check asserted exactly
one prior 10bps in-sample log row existed to compare against — true only on a
repo's first-ever execution of `03_backtest.ipynb`; every subsequent
legitimate re-run adds a duplicate. Fixed to compare against the most recent
matching row instead of asserting uniqueness. Both fixes preserve every
existing safety property (lookahead/contamination is still caught; only the
false "notebook has run exactly once, ever" assumption was removed) and both
are recorded here rather than only in the diff, since a stranger re-running
this repo in a year would hit the same two failures without this context.
Re-running after the fixes reproduced every Phase 5 statistic in this
ROADMAP's own notes exactly to the precision reported (alpha t-stat -1.4643,
R²=0.7893, DSR=0.9278, bootstrap CI [0.1587, 1.3992], quantstats cross-check
matched) — the frozen in-sample numbers are stable at 4 decimal places; only
out-of-sample-window-dependent numbers would shift on a much later re-pull, as
disclosed in the README's reproducibility section. *(Correction, post-review:
"bit-for-bit stable" as originally written here overstated it — see the
post-review addendum below. Yahoo restates historical adjusted prices when a
ticker posts a new dividend, so even a fixed in-sample window's raw inputs
drift in the 6th significant digit across pulls weeks apart; the 4-decimal
numbers above are unaffected, but literal bit-for-bit reproduction requires
reusing the same `data/raw/` cache, not an independently fresh pull.)*
`pytest` (75 tests) and `ruff check .` both clean throughout.

> **Post-review addendum #2 (2026-07-12):** a second external review, this time
> of the finished, six-phase repo's plumbing and prose rather than its
> statistics, raised five code-level bugs, two README/ROADMAP wording
> contradictions, and a set of "composure" gaps (no CI, no packaging, mixed
> runtime/dev dependencies). All were fixed; none required re-running any
> frozen backtest or touching the OOS window.
>
> **Code fixes:**
> 1. `metrics.annualized_sharpe` accepted a `rf_per_period` Series without
>    checking its index against `returns`' — `returns - rf_per_period` silently
>    auto-aligns on the index UNION, so a misaligned RF series would silently
>    drop non-overlapping months from the mean/std instead of raising, unlike
>    `factor_regression` and the paired bootstrap, which already raise on this
>    exact class of mismatch. Added the same `index.equals` guard.
> 2. `data.build_panel` enforced a common START across tickers but not a common
>    END, so mixed-age caches (one ticker force-refreshed, others stale)
>    produced NaN tails that the docstring's claimed "complete rectangle"
>    didn't actually guarantee. Now trims to `min(df.index.max())` too.
> 3. `04_results.ipynb`'s OOS-contamination assert matched prior confirmatory
>    trials-log rows on `end_date`, which advances every time
>    `LAST_COMPLETE_MONTH_END` is bumped forward — so every already-committed
>    confirmatory row would start failing the assert on the very next
>    calendar-driven rerun, a false positive screaming contamination that never
>    happened. Fixed to match on the full-history START date (fixed, since the
>    panel always starts at the same common date) plus signal config instead,
>    which still catches genuine contamination (a different signal
>    configuration, or a different start date indicating an OOS-only slice).
> 4. `data._download`'s per-profile retry loop used `except Exception: continue`,
>    discarding the real exception — a typo'd ticker that yfinance rejects
>    outright surfaced as an indistinguishable "all TLS profiles tried" instead
>    of the actual cause. Now keeps the last profile's exception and raises
>    `RuntimeError(...) from last_exc`.
> 5. `backtest.py`'s cost docstring said costs charge "both sides of every
>    trade exactly once," but the final holding period's exit is never
>    costed (there is no rebalance after it to measure traded volume
>    against) — true of every period except the last one held. Symmetric
>    with the buy-and-hold benchmark's own uncosted final mark (already
>    disclosed in `04_results.ipynb`), so the strategy-vs-benchmark
>    comparison is unbiased, but the docstring's absolute claim was corrected
>    to say so explicitly rather than leave a reader to assume otherwise.
>
> **Wording fixes (README.md, ROADMAP.md Phase 3 note):** "the edge survives
> 20 bps" was corrected to "the absolute net Sharpe stays positive through
> 20 bps" — Phase 5's own factor regression concludes this strategy is **not**
> a demonstrated independent source of edge (zero alpha), so "edge survives"
> directly contradicted the project's own headline verdict; the cost-grid
> result is a statement about the sign of the net Sharpe, not a claim about
> edge. Separately, the README described the block-bootstrap's 3-month block
> length as "chosen from the OOS lag-1 autocorrelation of -0.18" — `metrics.py`
> and the notebook are unambiguous that the block length is fixed *before*
> inspecting the result and the autocorrelation is reported afterward only as
> a check on that choice; the README's phrasing implied exactly the
> data-dependent, result-informed parameter choice this project's
> pre-registration discipline exists to prevent, so it was corrected to match
> the code's actual (defensible) story.
>
> **Composure (not bugs, but cheap credibility for a public repo):** added
> `.github/workflows/ci.yml` (pytest + ruff on every push/PR) and a status
> badge in the README, so the "80 passing tests" and "ruff clean" claims are
> independently checked rather than only asserted. Added a minimal
> `[build-system]`/`[tool.setuptools]` to `pyproject.toml` so `pip install -e .`
> now works (verified in a fresh venv); the notebooks' `sys.path.append("..")`
> is kept anyway, since it works whether or not the package is installed and
> removing it would add a hard dependency on the editable install. Split
> `requirements.txt` into runtime deps and a new `requirements-dev.txt`
> (ruff, black, jupyter) — standard practice, and it means `pip install -r
> requirements.txt` alone is enough to `import src` and reproduce the reported
> statistics without pulling in lint/notebook tooling.
>
> **Disclosed, not fixed:** `research/trials_log.csv` shows the identical
> frozen in-sample configuration logging `sharpe_net_rf0 = 0.4802664992471632`
> on one pull and `0.480266753988872` on a later one — Yahoo restates
> historical adjusted prices whenever a ticker posts a new dividend, so even a
> fixed historical window's adjusted-price series isn't perfectly stable
> across pulls taken weeks apart. This is not a bug (no parameter or code
> changed between the two logged runs) and doesn't move any reported
> (4-decimal) statistic, but it is the concrete reason "reproduce" in this
> project's Reproducibility section means "to reported precision," not
> bit-for-bit identical raw prices from an independently fresh pull — now
> stated as such in the README (see the correction to the Phase 6 note above,
> which had overstated this as "bit-for-bit stable").
>
> All fixes verified: 84/84 tests pass (80 prior + 4 new — an RF-index-mismatch
> guard test, a build_panel common-end-trim test, and a `_download`
> exception-chaining test), `ruff check .` and `black --check` both clean.
> The notebook fix (#3 above) was verified by a standalone simulation of the
> exact false-positive scenario (a prior confirmatory row plus a later
> `LAST_COMPLETE_MONTH_END`) rather than a live end-to-end notebook re-run,
> since this fix only changes an assertion's matching logic and does not touch
> any frozen parameter, backtest, or the OOS window itself.

> **Post-review addendum #3 — full-repo audit (2026-07-24):** a third pass over
> the finished repo, this time driven by actually *executing* the pipeline
> against a fresh data pull rather than reading it. Every number in the
> README's results section reproduced exactly (headline table, cost grid,
> factor regression to 4 decimals, DSR 0.9278, bootstrap CI [0.1587, 1.3992],
> paired-bootstrap CIs, quantstats cross-check). Three genuine code bugs were
> found and fixed; **none of them changed a single reported statistic**, which
> is why all three had survived two prior reviews.
>
> **Bugs fixed:**
> 1. `metrics.max_drawdown` seeded its running peak at the first *observed*
>    equity value instead of the starting capital, so a series already under
>    water at month 1 reported 0% drawdown until it first exceeded its own
>    opening point. `max_drawdown([-0.50, +1.00])` returned `0.0` instead of
>    `-0.50`. This is exactly the convention `quantstats` uses (it prepends a
>    phantom baseline), so the Phase 5 "independent cross-check" would have
>    silently disagreed on any series whose deepest trough precedes its first
>    new high — the disagreement CLAUDE.md says is a bug to find, not a number
>    to pick. It stayed dormant here only by luck: the in-sample curve *does*
>    open down (-5.79% in month 1, curve 0.9421) but recovers above 1.0 long
>    before the 2008-09 trough that sets the reported -41.11%. Fixed, plus four
>    regression tests; IS/OOS max drawdowns are unchanged at -0.4111 / -0.1896.
> 2. `data._parse_ff_monthly_text` masked only `-99.0` as Ken French's
>    missing-data sentinel. The files' own header reads "Missing data are
>    indicated by **-99.99 or -999**" — neither of which was caught, so a
>    genuinely missing month would have become a -99.99% or -999% factor
>    return, scaled and fed straight into the regression. The unit test had
>    baked in the same wrong sentinel (`-99.00`, a code the files never emit),
>    so it passed while testing nothing. Now masks on a threshold (`<= -99`)
>    with both real sentinels and a "don't swallow a legitimate -30%" test.
>    Verified latent, not active: all three live factor files were re-parsed
>    and contain zero sentinel rows, so no reported number was affected.
> 3. `signal.assign_buckets` with `n_buckets=1` labelled the *entire*
>    cross-section `-1`: `bucket_size` equals `n_assets`, so the top and bottom
>    masks both cover everything and the bottom mask, applied second, wins. The
>    long-only engine would then hold nothing and report flat 0% months
>    forever, with no error raised anywhere. Now rejected explicitly (the masks
>    provably cannot overlap for `n_buckets >= 2`).
>
> **Verified sound (no change needed):** the engine is genuinely lookahead-free
> under two adversarial probes on the *real* panel, not just the synthetic
> fixtures — truncating the data at 2015-12-31 reproduces every prior month's
> gross/net/turnover/cost bit-for-bit, and scaling every price after 2015-12-31
> by 3× leaves every earlier month's returns and weights byte-identical. No
> entry open ever equals the close it was ranked on (0/318 months). Weights sum
> to 1, hold exactly 3 names, are never negative; turnover stays in [0, 2];
> cost is never negative and net never exceeds gross; holding months are
> strictly consecutive.
>
> **Tooling/consistency fixes:** CI now runs `black --check .` — `black` was
> configured in `pyproject.toml` and claimed in the README but never actually
> enforced, so formatting drift could land unnoticed. `[tool.black]` gained an
> `extend-exclude` mirroring ruff's, because `black --check .` checks `.ipynb`
> files only when black's optional `[jupyter]` extra happens to be installed —
> a CI gate that passed or failed on transitive-dependency luck (verified both
> ways). `pytest` moved from `requirements.txt` to `requirements-dev.txt`: it
> is a test runner, and leaving it in the runtime file contradicted that file's
> own stated split and the README's claim that runtime deps are "everything
> `src/` imports or a notebook needs." README test count corrected (80 → 91).
>
> **Newly disclosed in the README (not a bug — a boundary property):** holding
> periods run open-to-open, so the last in-sample holding month (Dec 2017) is
> entered at the 2017-12-01 open and *exits at the 2018-01-02 open* — one price
> from the out-of-sample side of the frozen split. The December signal is
> formed entirely from in-sample closes, and the effect is measurable and
> negligible (marking that month to the 2017-12-29 close instead moves the IS
> Sharpe 0.3548 → 0.3536, and no other reported IS statistic at 4 decimals).
> Disclosed rather than absorbed, since "in-sample" should mean what it says.
>
> All fixes verified: 91/91 tests pass (84 prior + 7 new), `ruff check .` and
> `black --check .` clean, and the full README results section re-reproduced
> unchanged after the fixes.

> **Post-review addendum #4 — algorithm audit (2026-08-15):** a fourth pass,
> scoped to "verify every algorithm" rather than the prose. Driven by executing
> the pipeline against a **fresh, independent data pull** (not the committed
> cache) and by adversarial probes on the real panel. Four genuine code defects
> were found and fixed, plus three documentation errors. **No fix changed any
> in-sample statistic**; the out-of-sample numbers moved in the 4th decimal for
> a reason unrelated to the fixes (see "Reported-number changes" below).
>
> **Verified sound (re-confirmed, no change needed).** Truncating the panel at
> 2015-12-31 reproduces all 191 prior months' gross/net/turnover/cost
> bit-for-bit; scaling every price after 2015-12-31 by 3× leaves all 191
> earlier months byte-identical; no entry open equals the close it was ranked
> on, nor the ranking month's month-end close (0/318 on both); weights sum to
> 1, hold exactly 3 names, are never negative; turnover stays in [0, 2]; cost
> is never negative, net never exceeds gross; holding months are strictly
> consecutive and every entry is the first trading day of its holding month.
> The 12-1 construction matches the Ken French (2,12) convention exactly
> (score for holding month *t* spans *t-12*..*t-2*), the Bailey–López de Prado
> DSR and expected-max-Sharpe formulas match the paper, the circular block
> bootstrap and its paired variant are correctly specified, and the Lo (2002)
> standard error is correctly annualized.
>
> **Bugs fixed:**
> 1. `signal.month_end_close` used `close.resample("ME").last()`, which SKIPS
>    NaN. A ticker missing its month-end close was therefore silently ranked on
>    an *earlier* day's price while the other eight used the true month-end —
>    a stale-price rank at a rebalance date, raised nowhere. It also made
>    `assign_buckets`' documented "partial cross-section is a data error" guard
>    structurally unreachable for this class of hole, because the hole was
>    erased before any score was computed. **Not hypothetical:** the fresh pull
>    that started this audit left XLY two days short of the other eight, one of
>    them 2026-07-31 — a month-end ranking date — and the entire pipeline ran to
>    completion on it without complaint. Now selects each month's last available
>    panel row (NaN and all) and reindexes onto the complete calendar-month grid,
>    so `shift(k)` still means k calendar months; verified byte-identical to the
>    old implementation on a clean panel.
> 2. `backtest.run_backtest` had no data-integrity precondition. The Phase 1
>    quality gate lives only in `01_data.ipynb`, so a panel that FAILS the
>    project's own gate still backtested to completion and produced
>    plausible-looking numbers. Root cause of the XLY hole above was not a bad
>    Yahoo response but `fetch_prices` caching a *truncated* one: a short
>    response is cached as though complete, and a re-fetch returned all 6,953
>    rows. Added `_require_complete_prices`, which refuses a window with missing
>    Open/Close and names the offending tickers, dates, and the fix. The gate is
>    now also asserted at the top of `04_results.ipynb`.
> 3. The trials-log signal key omitted the universe, so the same 12-1/tercile
>    signal over the same dates on a DIFFERENT ticker set produced a
>    byte-identical key — the second run logged `is_signal_trial=False` and
>    vanished from the DSR trial count. Demonstrated live: a 7-ticker and a
>    9-ticker in-sample run (Sharpe 0.3778 vs 0.4612) collided on one key. This
>    would silently undercount exactly the comparison this file parks below as
>    the next robustness check (the 11-ETF universe against the original 9).
>    `universe` is now a logged column and part of `_SIGNAL_KEY`, with a
>    documented backfill for rows predating the column — without the backfill,
>    adding the column would itself have inflated `N_TRIALS` from 1 to 2 and
>    moved a published statistic. `research/trials_log.csv` was migrated in
>    place; a test pins the repo's own log at `N_TRIALS == 1`.
> 4. `04_results.ipynb` Step 1 printed "Latest pre-Phase-4 end date" from
>    `log["end_date"].max()` — the whole log, including the full-history
>    confirmatory row — so it printed `2026-06-30` directly beneath the
>    assertion that every pre-Phase-4 row ends on or before 2017-12-31. The one
>    cell whose job is to demonstrate the OOS window was untouched appeared to
>    refute itself. Now scoped to `pre_phase4`; prints `2017-12-29`.
>
> **Documentation errors fixed:**
> 5. `LAST_COMPLETE_MONTH_END` was HARDCODED to `"2026-06-30"` in
>    `04_results.ipynb`, which flatly contradicted the README's claim that "a
>    future re-run with more elapsed calendar time will have a longer, more
>    powerful out-of-sample window without touching a single frozen parameter" —
>    a re-run would silently discard every new month. Replaced with a derived
>    `available_through` (end of the month before the panel's final, necessarily
>    partial month) plus an explicitly pinned `REPORTED_VINTAGE`, so re-running
>    reproduces the *published* tables while the notebook prints how many extra
>    complete months the current pull holds and how to use them.
> 6. `04_results.ipynb` still said "the in-sample edge survives 20 bps" — the
>    exact wording addendum #2 corrected in the README and this file's Phase 3
>    note, because it contradicts the project's own zero-alpha verdict. The
>    notebook copy was missed by that pass; corrected now.
> 7. The paired bootstrap's draw share was labelled "P(momentum > buy&hold)" in
>    the notebook and README. It is the fraction of bootstrap draws in which the
>    resampled Sharpe difference was positive — a property of the resampling
>    distribution of the estimator, not a probability about the truth. Relabelled
>    everywhere, with the distinction stated in `PairedBootstrapDiffResult`.
>
> **Newly disclosed (not a bug — a definitional property).** Strategy months run
> open-to-open while the Ken French factors and RF are calendar-month
> close-to-close, so each pairing in the regression and the excess-return Sharpe
> is offset by one overnight gap at each end. Checked rather than assumed: the
> in-sample correlation with Mkt-RF is 0.835 unshifted versus 0.039 / 0.108 at
> ∓1 month, so the alignment is on the correct month and the residual offset is
> sub-monthly. Recorded in the README's Limitations.
>
> **Reported-number changes.** Every in-sample statistic reproduced EXACTLY at 4
> decimals (Sharpe 0.3548, MDD -0.4111, win 0.6296, R² 0.7893, DSR 0.927831,
> cost grid 0.480/0.461/0.423/0.308). Four out-of-sample/regression numbers
> moved in the 4th decimal on the fresh pull — OOS Sharpe 0.7452→0.7454,
> buy-and-hold OOS 0.6473→0.6474, alpha t -1.4643→-1.4644, bootstrap CI
> [0.1587, 1.3992]→[0.1588, 1.3994] — on the *same* 2026-06-30 vintage. This is
> the Yahoo adjusted-price restatement already disclosed in addendum #2, but it
> falsifies that addendum's claim that the drift "does not change any reported
> (4-decimal) statistic". The README now carries the re-verified values and a
> corrected precision claim. **No conclusion moves.**
>
> All fixes verified: 101/101 tests pass (91 prior + 10 new), `ruff check .` and
> `black --check .` clean, and `04_results.ipynb` re-executed top to bottom
> against the fresh pull with zero cell errors.

---

## Future extensions (explicitly out of scope for v1 — don't build these yet)
- **NLP sentiment signal** from filings/news as an additional factor. If pursued:
  an LLM used to score historical text is itself a look-ahead-bias risk — the
  model may already "know" what happened after the news date from its own
  training data, which silently inflates the backtest. Verify the model's
  training cutoff predates the earliest scored date, or treat any such signal's
  backtest results as unreliable by default. This is an active, current research
  problem, not a hypothetical concern
- **Small-cap/illiquid factor variant** — a capacity advantage retail actually has
  over funds, worth exploring once v1 is solid
- **The 11-ETF modern universe** (adding XLRE/XLC with explicit entry-date
  handling) as a robustness check against the original-9 result — only after v1

Park ideas here instead of letting them creep into v1 scope. Revisit only after
Phase 6 is fully done.
