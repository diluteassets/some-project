# Cross-Sectional Momentum on the 9 Original SPDR Sector ETFs

[![CI](https://github.com/diluteassets/some-project/actions/workflows/ci.yml/badge.svg)](https://github.com/diluteassets/some-project/actions/workflows/ci.yml)

A personal, non-production quantitative research project: a long-only, 12-1
industry-momentum strategy, monthly rebalanced, on the nine original Select
Sector SPDR ETFs (XLB, XLE, XLF, XLI, XLK, XLP, XLU, XLV, XLY). This is a
backtest write-up for a public portfolio, not a live trading system and not a
recommendation.

**Prime directive of this project:** a correct, honest "this doesn't work" is a
successful outcome. A backtest that looks great because of a subtle bug or an
under-powered statistical test is a failed one, even if it ships. The result
below is reported exactly as found — see the verdict.

## Bottom line

**The strategy did not beat simply holding all nine sectors.** In-sample its
risk-adjusted return was *worse* (Sharpe 0.35 vs 0.42); out-of-sample it edged
ahead (0.75 vs 0.65), but a paired bootstrap puts the difference at
[-0.18, 0.36] — indistinguishable at this sample size. A Carhart six-factor
regression puts alpha at **-2.3%/year with t = -1.46**: no skill beyond market
beta (1.03) and a momentum tilt you can already buy off the shelf.

So the interesting part of this repo is not the strategy — it's the apparatus
built to reach that verdict without self-deception: an out-of-sample window the
engine *physically refused to read* until parameters were frozen, an
engine-written trial log feeding a deflated Sharpe ratio, hand-computed unit
tests on every non-trivial calculation, and four adversarial audits whose
findings are recorded here rather than quietly fixed.

**Jump to:** [Method](#method) · [Results](#results) ·
[Statistical rigor](#statistical-rigor) · [Limitations](#limitations) ·
[Reproducibility](#reproducibility)

## Hypothesis

Cross-sectional momentum (buying past winners) is one of the most replicated
anomalies in the equity literature (Jegadeesh & Titman 1993). Moskowitz &
Grinblatt (1999) show the same effect holds, and is arguably stronger, at the
**industry** level. This project asks a narrow, testable version of that claim:
does a long-only, 12-1 momentum tilt across the nine original US sector SPDRs
produce a better risk-adjusted return than simply holding all nine, net of
realistic trading costs — and if so, is that edge distinguishable from known
factor exposure and from noise?

Full literature grounding — including *why* long-only was chosen (it
structurally avoids most of the momentum-crash mechanism in Daniel & Moskowitz
2016, which lives almost entirely in the short leg) — is in
[`research/literature_notes.md`](research/literature_notes.md).

## Method

| Choice | Value | Why |
|---|---|---|
| Universe | The 9 *original* Select Sector SPDRs (XLB, XLE, XLF, XLI, XLK, XLP, XLU, XLV, XLY), live since Dec 1998 | Fixed, survivorship-clean, ~27 years of history — not the current 11 (XLRE/XLC have partial history and the 2018 GICS reshuffle changed sector definitions mid-sample) |
| Survivorship bias | Effectively clean at the instrument level | All nine were live in 1998 and none delisted; membership was knowable on every trade date. (Residual: the sample still inherits *market*-level survivorship — see Limitations) |
| Signal | 12-1 momentum: `Close(T-1) / Close(T-12) - 1`, i.e. trailing 12-month return skipping the most recent month | Standard convention (Jegadeesh & Titman 1993); the skip avoids mixing in short-term reversal |
| Buckets | Terciles, hold the top 3 of 9 | Quintiles would mean ~2 names/bucket on a 9-name universe — a coin flip |
| Weighting | Equal-weight within the held bucket | Simplicity, pinned once in `CLAUDE.md` |
| Direction | Long-only | Retail realism (no short infrastructure modeled) **and** structurally avoids the momentum-crash mechanism, which lives in the short leg |
| Rebalance timing | Rank on month-T's last close; enter at month T+1's first open | Ranking and entry never share a price — the single easiest lookahead bug to introduce silently |
| Price adjustment | `auto_adjust=True` for all OHLC fields | Never mixes adjusted close with raw open, which injects phantom returns at every split/dividend |
| Costs | `cost_bps × Σ\|Δweight\|` per rebalance (two-sided traded volume), 10 bps base case | One pinned convention, no ad-hoc reinterpretation — see `CLAUDE.md` |
| In-sample / out-of-sample split | IS ends 2017-12-31, OOS starts 2018-01-01 (frozen in Phase 1, before any signal code existed) | The OOS window (Jan 2018 – present) was touched exactly once, in Phase 4, with all parameters already frozen |

The backtest engine (`src/backtest.py`) is hand-rolled pandas/numpy, not a
backtesting library — the point of this project is demonstrating the mechanics,
not API usage. It physically refuses (raises) to read past the frozen
in-sample boundary until a Phase-4 unlock flag is flipped in source, and every
run — including discarded configurations — is appended to
[`research/trials_log.csv`](research/trials_log.csv) by the engine itself, not
by calling code.

## Results

**Every number below is net of a 10 bps two-sided transaction cost.** No
zero-cost metric appears anywhere in this project.

### Headline table (in-sample vs. out-of-sample vs. buy-and-hold)

| | n months | Sharpe (net, excess RF) | CAGR (net) | Max drawdown (net) | Win rate |
|---|---|---|---|---|---|
| Momentum, in-sample | 216 | 0.3548 | 5.91% | -41.11% | 62.96% |
| Momentum, out-of-sample | 102 | 0.7454 | 14.09% | -18.96% | 66.67% |
| Buy & hold, in-sample | 216 | 0.4192 | 6.69% | -48.24% | 65.28% |
| Buy & hold, out-of-sample | 102 | 0.6474 | 12.45% | -25.09% | 65.69% |

*Data vintage: pulled 2026-08-15, panel trimmed to the reported vintage
2026-06-30 (`REPORTED_VINTAGE` in `04_results.ipynb`). See
[Reproducibility](#reproducibility) for which of these numbers are stable
across pulls and which drift in the 4th decimal.*

Sharpe ratios use the Ken French monthly RF series as the excess-return
baseline — the same series used in the Phase 5 factor regression, per this
project's one pinned risk-free convention.

**Reading this honestly:** in-sample, the strategy did *not* beat buy-and-hold
on a risk-adjusted basis — its Sharpe is below simply holding the nine sectors,
with a similarly deep 2008-09 drawdown. Out-of-sample it lands modestly ahead
on Sharpe with a shallower max drawdown — but the statistics section below
shows this difference is not statistically distinguishable from noise at this
sample size. The honest one-line headline is "long-only sector momentum
roughly matched buy-and-hold, with a somewhat better out-of-sample drawdown
profile," not "found an edge."

### Cost-sensitivity grid (in-sample, net Sharpe at rf=0)

| Cost (bps, two-sided) | 5 | 10 | 20 | 50 |
|---|---|---|---|---|
| Net Sharpe (rf=0) | 0.480 | 0.461 | 0.423 | 0.308 |

Average two-sided turnover is roughly 0.4–0.5× portfolio value per month
(~5.7×/year). The absolute net Sharpe stays positive through 20 bps of cost
(0.480 → 0.423) — cost drag is a finding here, not the headline risk. This is
a statement about the sign of the net Sharpe, not a claim of "edge": the
statistics section below is the one that answers whether this Sharpe reflects
anything beyond known factor exposure, and its verdict is that it does not.

## Statistical rigor

This is the section that makes the rest credible, and the one most retail
backtests skip — skipping it is exactly how "found edge" turns into "found
noise." Point estimates alone are not sufficient, so five independent checks
were run against the in-sample and out-of-sample results:

**1. Factor regression** — in-sample monthly excess returns regressed on the
Carhart 6-factor set (Fama-French 5 + momentum/UMD), Newey-West HAC standard
errors (4 lags, monthly returns are autocorrelated because 12-1 formation
shares 10 of 11 lookback months month-to-month):

| Quantity | Value |
|---|---|
| n_obs | 216 |
| HAC lags (Newey-West) | 4 |
| alpha (monthly) | -0.001967 |
| alpha (annualized) | -2.34% |
| alpha t-stat | -1.4644 |
| alpha p-value | 0.1431 |
| R² | 0.7893 |

| Factor | beta | t-stat |
|---|---|---|
| Mkt-RF | 1.0315 | 26.253 |
| SMB | -0.0608 | -1.055 |
| HML | 0.0573 | 0.637 |
| RMW | 0.2319 | 3.093 |
| CMA | 0.1633 | 1.146 |
| UMD | 0.1953 | 4.293 |

Alpha is *negative* in point estimate and far from significant (p = 0.14) —
there is no evidence of skill beyond the six factors. The UMD loading is large
and highly significant (t = 4.29): this strategy has real, significant
exposure to the same momentum factor Carhart's model already prices, plus a
market beta of ~1.03 and a modest, significant RMW (profitability) tilt.
**This strategy replicates known momentum and profitability factor exposure —
it did not find something new.** That is a legitimate, reportable conclusion,
not a failure.

**2. Deflated Sharpe ratio (Bailey & López de Prado 2014)** — corrects the
in-sample Sharpe for the number of configurations actually searched, using
`research/trials_log.csv` (every run — including discarded ones — is logged by
the engine itself):

| Quantity | Value |
|---|---|
| n_obs | 216 |
| n_trials | 1 |
| observed Sharpe (annualized) | 0.3548 |
| skew | -0.4973 |
| kurtosis (Pearson, normal = 3) | 3.7283 |
| **DSR** | **0.9278** |

Only one signal configuration (12-1, terciles) was ever tried in-sample — the
literature-standard choice, not a search result — so `n_trials = 1` and the DSR
reduces to the skew/kurtosis-adjusted probabilistic Sharpe ratio against a null
of zero: **92.8% probability the true in-sample Sharpe is positive**, after
correcting for negative skew and fat tails. This says the Sharpe ratio is
statistically real, not an artifact of trying many parameter combinations —
it is a different, narrower question than the factor regression above, and
both are true simultaneously: the Sharpe is real, but it isn't novel. (Caveat
carried explicitly: this DSR corrects for *this project's own* search only,
not for momentum's status as an already-published, field-wide-searched
anomaly — the zero-alpha regression finding is the more appropriate answer to
that broader concern.)

**3. Block-bootstrap confidence interval on the out-of-sample Sharpe** —
circular block bootstrap (block length 3 months, fixed in `metrics.py` up
front — before inspecting the result — as "a few months," not tuned against
the OOS return series in any way; the series' own lag-1 autocorrelation of
-0.18 is reported below as a check on that pre-registered choice, not as the
basis for it), 1,000 draws, fixed seed (`metrics.BOOTSTRAP_SEED = 19930331`):

| Quantity | Value |
|---|---|
| Point estimate (annualized Sharpe) | 0.7454 |
| **95% CI** | **[0.1588, 1.3994]** |

The buy-and-hold out-of-sample Sharpe (0.6474) sits comfortably inside this
interval — confirming, via a method that respects the return series' actual
autocorrelation rather than assuming none, that **the out-of-sample window
cannot statistically distinguish the strategy from simply holding the
universe.** (This is a MARGINAL comparison — one series' CI against the
other's point estimate — and check 5 below shows it understates how precisely
the comparison is actually known, because it ignores the correlation between
the two series.)

**4. Independent cross-check** — Sharpe, max drawdown, and win rate recomputed
with `quantstats` on the identical return series used by `src/metrics.py`:
Sharpe on excess-of-RF returns (the pinned convention), max drawdown and win
rate on the same raw net returns the headline table above reports:

| Window | Metric | `metrics.py` | `quantstats` |
|---|---|---|---|
| In-sample | Sharpe (excess RF) | 0.3548 | 0.3548 |
| In-sample | Max drawdown (net) | -0.4111 | -0.4111 |
| In-sample | Win rate (net) | 0.6296 | 0.6296 |
| Out-of-sample | Sharpe (excess RF) | 0.7454 | 0.7454 |
| Out-of-sample | Max drawdown (net) | -0.1896 | -0.1896 |
| Out-of-sample | Win rate (net) | 0.6667 | 0.6667 |

Both methods agree exactly — no discrepancy to debug. (An earlier version of
this table cross-checked max drawdown and win rate on RF-subtracted excess
returns instead of raw net returns — a nonstandard quantity that produced
different numbers from the headline table above it, e.g. -41.56% vs -41.11% IS
max drawdown, without reconciling the two. Fixed post-review: both tables now
report the same raw-net convention for drawdown and win rate, matching
standard usage; only Sharpe uses excess-of-RF returns, per CLAUDE.md's one
pinned risk-free convention.)

**5. Paired block-bootstrap Sharpe-difference test** — check 3 tests whether
the strategy's own Sharpe is distinguishable from zero, then compares
buy-and-hold's Sharpe *point estimate* against that interval. That is a weaker
test than it looks: the strategy and buy-and-hold hold the same nine sectors,
so their monthly returns are strongly correlated (OOS excess-return
correlation: **0.907**), and comparing two separate marginal intervals throws
away that correlation — the same reason a paired t-test beats an unpaired one
on correlated samples. `metrics.paired_block_bootstrap_sharpe_diff` resamples
both series together, using identical block start positions on every draw, so
each draw's Sharpe difference preserves their real co-movement:

| Window | Point estimate (momentum − buy&hold) | 95% CI | Share of paired draws favoring momentum |
|---|---|---|---|
| In-sample | -0.0645 | [-0.2789, 0.1376] | 0.294 |
| Out-of-sample | 0.0980 | [-0.1821, 0.3607] | 0.739 |

That last column is the fraction of **bootstrap draws** in which the resampled
Sharpe difference came out positive — a descriptive property of the resampling
distribution of the estimator, *not* P(momentum's true Sharpe > buy-and-hold's).
The confidence interval is what carries the inferential claim; an earlier
version of this table labelled the column "P(momentum > buy&hold)", which reads
as a probability about the truth and overstates what a bootstrap draw share can
say.

The paired OOS interval is roughly half the width the marginal comparison in
check 3 implied, and leans toward the strategy (74% of draws favor momentum) —
but it still contains zero, so **the out-of-sample window still cannot reject
"no difference" at 95%.** This sharpens the verdict rather than overturning
it: the paired test rules out large differences in either direction more
precisely than the marginal comparison could, and what's left is consistent
with a small, uncertain edge this sample size cannot confirm. In-sample, the
same test confirms the headline finding that the strategy did not beat
buy-and-hold, again without reaching significance in either direction.

**Combined verdict, stated plainly:** the strategy's positive Sharpe ratio is
statistically real (DSR 92.8%, a single pre-registered trial, nothing to
correct for from an in-project search) but **not novel** — it is explained
almost entirely by market beta and known momentum/profitability factor
exposure (zero alpha, p = 0.14). The out-of-sample Sharpe remains statistically
indistinguishable from buy-and-hold at this sample size — now checked directly
with a paired test that exploits the two series' correlation rather than
comparing marginal intervals, and still inconclusive, though leaning positive
(74% of paired bootstrap draws favor the strategy). Long-only 12-1 sector
momentum on the nine original SPDRs behaves like a diversified,
momentum-tilted market exposure, **not a demonstrated independent source of
edge.**

## Limitations

**Lookahead risk.** Signal ranking uses only month-T's close; execution is at
month T+1's first open, never the same price. All OHLC fields are pulled with
`auto_adjust=True` so ranking and execution prices are consistently adjusted
(never adjusted-close-vs-raw-open). The backtest engine physically refuses to
read past the frozen in-sample boundary until a Phase-4 source-level unlock,
and every notebook was independently re-read hunting for lookahead bias before
being marked done, including one advisor-model consult specifically on the
factor-regression and deflated-Sharpe methodology. One disclosed, narrow
exception: `01_data.ipynb`'s data-quality plot shows a growth-of-$1 chart over
the *full* pulled history, so raw out-of-sample price paths were seen once
during data QA — no backtest, statistic, or parameter choice ever used them.
The honest claim is "untouched by any backtest or parameter choice," not
"never seen."

A second, narrower boundary disclosure, in the same spirit: holding periods run
open-to-open, so the last in-sample holding month (December 2017) is entered at
the 2017-12-01 open and *exited at the 2018-01-02 open* — one price from the
out-of-sample side of the frozen split. This is a property of the rebalance
convention, not a parameter choice: every month's exit price is the next
month's entry price, and the December 2017 signal was formed entirely from
in-sample closes. Its size is measurable and negligible — marking that month to
the 2017-12-29 close instead moves the in-sample Sharpe from 0.3548 to 0.3536,
and no other reported in-sample statistic to 4 decimal places. It is disclosed
here rather than silently absorbed, because "in-sample" should mean what it
says.

A third, purely definitional one: strategy months run **open-to-open** (first
open of month *M* to first open of *M+1*), while the Ken French factors and the
RF series are **calendar-month, close-to-close**. The two windows differ by one
overnight gap at each end, so the factor regression and the excess-return
Sharpe pair each strategy month against a factor month offset by roughly a day.
This is inherent to executing at the open rather than the close, not a fixable
bug — and it was checked rather than assumed: the strategy's in-sample
correlation with Mkt-RF is 0.835 unshifted against 0.039 and 0.108 at ∓1 month,
so the series are aligned on the correct month and the residual offset is
sub-monthly. The effect is real but small, and the regression's conclusion
(zero alpha) does not turn on it.

**Survivorship bias.** Effectively clean at the instrument level: the universe
is defined as the nine sector SPDRs that existed at end-1998, all still trade
today, and membership was never adjusted based on subsequent performance. Two
residual exposures remain. First, the 2018 GICS reshuffle moved large names
(Google, Meta) out of XLK's sector mid-out-of-sample, so "the technology
sector" doesn't mean one fixed thing across the whole sample, even though every
price used is exactly what a real ETF holder earned. Second, and subtler: the
test inherits *market*-level survivorship — validating a strategy only on US
large-cap sector vehicles borrows the optimism of history's most successful
surviving market, and this backtest says nothing about how the method would
have performed in a market that stagnated or ceased to exist.

**Regime dependency.** The out-of-sample window (Jan 2018 – present) contains
at least three decline-then-sharp-rebound episodes — the Q4 2018 fall and
V-shaped recovery, the Feb–Mar 2020 COVID crash and record rebound, and the
2022 bear market resolving into the 2023 recovery — exactly the environment
Daniel & Moskowitz (2016) identify as momentum's crash zone. The long-only
design avoids the short leg where crashes concentrate, but still pays the
milder long-leg cost of being slow to rotate into recovering sectors after a
drawdown. Separately, most of this window was dominated by one persistent
leadership theme (technology/mega-cap growth) with no sustained leadership
rotation, so this test says little about how the strategy behaves through one.

**Capacity.** Not a binding constraint at the retail scale this project
assumes — the nine sector SPDRs are among the most liquid instruments in the
world, and monthly rebalancing at ~0.4–0.5× turnover is noise against their
daily volume. Hypothetically scaled up, the cost model (a flat 10 bps ignoring
market impact) would break well before the underlying ETF creation/redemption
mechanism did. The more realistic constraint at any real scale: sector
momentum has been public research since 1999, so capacity deployed into it
competes against everyone who has read the same papers — the likely failure
mode is the edge being crowded away, not an execution limit.

**Statistical power of the out-of-sample window.** 102 monthly observations is
the binding constraint on how confidently anything above can be claimed. The
IID approximation (Lo 2002) alone puts the out-of-sample Sharpe's 95% CI at
roughly [0.07, 1.43] — spanning more than a full Sharpe unit — and the
autocorrelation-respecting block bootstrap gives [0.1588, 1.3994], which
comfortably contains the buy-and-hold benchmark. Pairing the resample against
buy-and-hold directly (statistics section, check 5) roughly halves that width
by exploiting the ~0.9 correlation between the two series, but the tighter
interval, [-0.18, 0.36] on the Sharpe difference, still contains zero — more
power changed the precision of the conclusion, not the conclusion itself. This
is a property of the data, not a flaw in the method: it is precisely why Phase
1 pulled the maximum available history (1998-12-22 onward) rather than a round
10 years — every extra year is 12 more monthly observations, and there was no
other way to get them. A future re-run with more elapsed calendar time will
have a longer, more powerful out-of-sample window without touching a single
frozen parameter.

## Reproducibility

- **Exact-pinned dependencies**, split by purpose (standard practice for a
  library-shaped repo) — [`requirements.txt`](requirements.txt): pandas,
  numpy, yfinance, curl_cffi (yfinance's TLS-impersonation backend, imported
  directly by `src/data.py:_download`), matplotlib, quantstats,
  statsmodels, scipy — everything `src/` imports or a notebook needs to
  reproduce a reported number; [`requirements-dev.txt`](requirements-dev.txt):
  pytest, ruff, black, jupyter — test/lint/format/notebook tooling only. Both pinned with
  `==`, recorded from the actually-installed environment. yfinance in
  particular breaks between versions; do not loosen these pins. Verified on
  Python 3.11.15.
- **Fixed, named seed** for every stochastic procedure: `metrics.BOOTSTRAP_SEED
  = 19930331`, defined once in `src/metrics.py` and reused everywhere the
  block bootstrap runs — reproducing a run reproduces the same draws.
- **Cached data**: `notebooks/01_data.ipynb` pulls the maximum available daily
  history from yfinance and Ken French's data library, caching raw pulls to
  `data/raw/` (gitignored). A fresh clone re-pulls from Yahoo/Dartmouth on the
  first notebook run; because `period="max"` always fetches through "today,"
  more calendar time means more out-of-sample data. The frozen in-sample split
  date does not move, and every **in-sample** statistic above reproduces
  exactly to the 4 decimal places reported, from an independently fresh pull.
- **Data vintage, and which numbers move.** `04_results.ipynb` derives the last
  complete calendar month in the pull (`available_through`) but reports against
  a pinned `REPORTED_VINTAGE = 2026-06-30`, so re-running reproduces the tables
  above rather than silently swapping in a longer out-of-sample window under
  the same headings; the notebook prints both dates and tells you how many
  extra complete months the current pull holds. Set `REPORTED_VINTAGE =
  available_through` to use them — every OOS statistic will then differ from
  the committed tables, by design, and that is the intended way to extend this
  work as calendar time accumulates.
- **Known non-bit-reproducibility source (disclosed, not fixed):**
  `research/trials_log.csv` shows the identical frozen in-sample configuration
  (12-1, terciles, 5 bps, 1998-12-22 .. 2017-12-29) logging `sharpe_net_rf0 =
  0.4802664992471632` on one pull and `0.480266753988872` on a later pull of
  the same tickers. This is not a bug in the engine or a sign the split was
  re-run with different parameters — Yahoo restates *historical* adjusted
  prices whenever a covered ticker posts a new dividend (the adjustment factor
  applied to every prior close changes), so even a fixed historical window's
  adjusted-price series is not perfectly stable across two pulls taken weeks
  apart. The drift is in the 6th significant digit of a raw price, and the
  in-sample statistics absorb it entirely — all of them reproduce to 4
  decimals. It is **not** invisible everywhere, though: an audit re-pull on
  2026-08-15 moved the out-of-sample Sharpe from 0.7452 to 0.7454,
  buy-and-hold's from 0.6473 to 0.6474, the alpha t-stat from -1.4643 to
  -1.4644 and the bootstrap CI from [0.1587, 1.3992] to [0.1588, 1.3994] on the
  *same* 2026-06-30 vintage. (This README previously claimed the drift "does
  not change any reported (4-decimal) statistic"; that was too strong, and the
  tables above now carry the re-verified values.) So "reproduce" here means
  "reproduce to ~3 decimals on out-of-sample and regression statistics, and
  exactly at 4 decimals in-sample" — only a pull from the exact same
  `data/raw/` cache is bit-for-bit identical.
  yfinance pulls use a TLS-impersonation fallback (`src/data.py:_download`)
  because some network paths (e.g. TLS-inspecting proxies) reset the default
  Chrome profile's encrypted-SNI handshake; this is expected, logged, harmless
  noise on first attempt, not a data-quality issue.
- **Notebooks run top to bottom, unmodified**, in order: `01_data.ipynb` →
  `02_signal.ipynb` → `03_backtest.ipynb` → `04_results.ipynb`. Each was
  executed fresh end-to-end to verify this before this README was written.
- Every parameter configuration ever tried — including discarded ones — is
  logged to `research/trials_log.csv` by the backtest engine itself (not by
  calling code), which is what makes the deflated Sharpe ratio's trial count
  auditable rather than asserted. **Reading that file:** it is append-only and
  has far more rows than trials, because every notebook re-execution logs its
  runs again. The engine sets `is_signal_trial` itself — `True` only the first
  time a given (universe, lookback, skip, buckets, window) combination is seen —
  so re-runs and cost-grid variants are `False` by construction. Filtering to
  `is_signal_trial == True` **and** `end_date <= 2017-12-31` (excluding the
  Phase 4 confirmatory full-history run) is what yields `N_TRIALS = 1`, and a
  unit test pins that so a schema change can never silently move it.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
pytest                    # 101 tests
ruff check .              # lint
black --check .           # formatting
jupyter nbconvert --to notebook --execute --inplace notebooks/01_data.ipynb
jupyter nbconvert --to notebook --execute --inplace notebooks/02_signal.ipynb
jupyter nbconvert --to notebook --execute --inplace notebooks/03_backtest.ipynb
jupyter nbconvert --to notebook --execute --inplace notebooks/04_results.ipynb
```

`requirements.txt` alone (pandas/numpy/yfinance/statsmodels/etc.) is enough to
`import src` and reproduce the reported statistics; `requirements-dev.txt`
adds test/lint/format/notebook tooling (pytest, ruff, black, jupyter) on top,
needed to run the checks above or execute the notebooks. `pyproject.toml` also declares a
minimal `[build-system]`/`[tool.setuptools]` so `pip install -e .` works as an
alternative to the notebooks' `sys.path.append("..")`, which is kept for
portability (it works whether or not the package is installed) rather than
removed now that installing is also an option. CI (`.github/workflows/ci.yml`)
runs `pytest`, `ruff check .` and `black --check .` on every push and PR — the
badge above reflects the actual state of the test suite, lint and formatting,
not just this README's claim about it.

## Repo layout

```
├── README.md              # this file — the write-up and the verdict
├── ROADMAP.md             # the build log: plan, progress notes, and four audit records
├── CLAUDE.md              # project conventions and non-negotiable rules
├── LICENSE                # MIT
├── pyproject.toml         # ruff/black/pytest config + packaging (pip install -e .)
├── requirements.txt       # exact-pinned runtime deps
├── requirements-dev.txt   # exact-pinned dev-only tooling (lint/format/notebooks)
├── .github/workflows/ci.yml  # pytest + ruff + black on every push/PR
├── .claude/settings.json  # model pairing used while building (executor + advisor)
├── data/raw/              # gitignored price + factor cache, re-pulled on first run
├── research/
│   ├── literature_notes.md   # Phase 2: academic grounding for every design choice
│   └── trials_log.csv        # every run the engine ever made; feeds the DSR check
├── src/
│   ├── data.py            # fetch + cache + quality gate; enforces auto_adjust=True
│   ├── signal.py          # 12-1 momentum score + tercile ranking
│   ├── backtest.py        # rebalance loop + costs + built-in trials_log append
│   └── metrics.py         # Sharpe, drawdown, factor regression, DSR, block bootstrap
├── notebooks/             # 01_data → 02_signal → 03_backtest → 04_results
└── tests/                 # 101 tests; hand-computed expectations, no network
```

Read in this order: **README** (the result) → `notebooks/04_results.ipynb` (the
statistics, executed with outputs) → `src/backtest.py` (the engine and its
timing/cost conventions) → **ROADMAP** (how it was built and audited).

## Stack

Python 3.11+, hand-rolled pandas/numpy for the backtest engine itself (no
backtesting library, to demonstrate the mechanics rather than API usage);
`statsmodels` for the factor regression and HAC standard errors;
`quantstats` as an independent cross-check only. Data from yfinance (prices)
and the Ken French Data Library (factors, risk-free rate) — no paid data
sources. Style enforced by `ruff` + `black`; every non-trivial calculation has
a unit test with a hand-computed expected value.
