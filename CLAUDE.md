# Momentum Strategy Research — CLAUDE.md

## What this project is
A personal, non-production quantitative research project: a cross-sectional momentum
strategy (12-1 month formation, monthly rebalance) tested on a single fixed equity
universe. Goal is a rigorous, honest backtest suitable for a public GitHub portfolio
piece — not a live trading system, not a hedge fund pipeline.

The person building this is not a quant firm, has no execution infrastructure, and no
proprietary data. Every decision should assume retail-scale constraints.

See `ROADMAP.md` for the phase-by-phase build plan and current progress (checkboxes).
Read it at the start of every session before doing any work — it is the source of
truth for what phase we're in and what's already done.

## Prime directive
A correct, honest "this doesn't work" result is a successful outcome. A backtest that
looks great because of a subtle bug, an overfit parameter, or an under-powered
statistical test is a failed outcome, even if it ships. Optimize for being right, not
for the Sharpe ratio being high.

## Non-negotiable rules (never violate these)
- NEVER report a performance metric (Sharpe, CAGR, drawdown) without transaction costs
  applied. Zero-cost backtests do not get shown, even as a draft.
- NEVER touch the out-of-sample period before Phase 4. The in-sample /
  out-of-sample split date is fixed in Phase 1 (it's just a date — no tuning is
  needed to pick it), and Phases 2 and 3 run on in-sample data ONLY. If a
  full-history backtest has been looked at even once before Phase 4, the
  out-of-sample period is contaminated and the "unseen data" claim is false.
  The out-of-sample period is run exactly once, in Phase 4, with all parameters
  already frozen.
- NEVER let the out-of-sample period influence any parameter choice. Signal lookback,
  bucket cutoffs, and rebalance frequency are all fixed using in-sample data only.
- NEVER use a data field that wasn't actually knowable on the trade date. If
  point-in-time data isn't available for something, say so explicitly in the
  write-up instead of quietly using look-ahead data.
- NEVER enter a position using the same closing price that was used to compute the
  signal. Rank on month-T close, trade at the T+1 open (or the next available
  price). Same-close entry is a lookahead bug that's easy to miss because it looks
  correct at a glance.
- NEVER mix adjusted and unadjusted price fields. yfinance's default returns an
  adjusted Close but a raw Open — ranking on adjusted close and executing at raw
  open injects phantom returns at every split and dividend, while still
  technically satisfying the rank/entry rule above. Use `auto_adjust=True` so
  ALL OHLC fields are consistently adjusted, and assert in the data-quality
  check that this is the case.
- ALWAYS use the one definition of turnover and cost defined below ("Cost and
  turnover convention") — never an ad-hoc reinterpretation. An ambiguous
  turnover definition makes the cost number, and therefore every net-of-cost
  metric, unfalsifiable.
- ALWAYS state whether the universe is survivorship-biased (e.g. "today's WIG20
  constituents" vs a true historical index membership list) in both code comments
  and the final write-up.
- ALWAYS re-read the backtest loop specifically hunting for lookahead bias before
  marking a phase as done — check every place a future value could leak backward.
- ALWAYS log every parameter configuration tried — including discarded ones — to
  `research/trials_log.csv`. This is required input for the overfitting check in
  Phase 5, not an optional nicety. The log append lives INSIDE the backtest
  engine function itself, not in calling code, so a notebook one-off cannot
  bypass it.

## Pinned conventions (decided once, here — not re-decided mid-build)
- **Cost and turnover convention:** at each rebalance, traded volume
  = Σᵢ |w_new,ᵢ − w_old,ᵢ| (weights drifted to pre-rebalance values, i.e. the
  actual amount bought plus the actual amount sold, as a fraction of portfolio
  value). Cost applied = cost_bps × traded volume. This charges both sides of
  every trade exactly once and has no factor-of-2 ambiguity. When reporting
  "turnover" as a standalone statistic, report this same quantity and label it
  "two-sided turnover".
- **Weighting within a bucket:** equal-weight. Say so in code comments and the
  write-up.
- **Rebalance calendar:** rank on the last trading day's close of month T; enter
  at the first trading day's open of month T+1.
- **Risk-free rate:** the RF series from the Ken French factor file itself, so
  the excess returns used in the factor regression and the Sharpe ratio use the
  same rate. If the universe is WIG20, note explicitly that strategy returns
  are PLN while RF and the factors are USD — a currency mismatch on top of the
  market mismatch — and treat the regression as directional only.
- **Randomness:** every stochastic procedure (bootstrap) uses a fixed, named
  seed defined in one place in `metrics.py`. Reproducibility is a project goal,
  not a nicety.

## Stack & conventions
- Python 3.11+, pandas/numpy for the core backtest logic — hand-rolled, not a
  black-box backtesting library, at least for v1. The point of this project is
  demonstrating understanding of the mechanics, not API usage.
- Data: yfinance / Stooq for prices, the Ken French Data Library (or the
  `getFamaFrenchFactors` package) for factor benchmarks. No paid data sources.
- `requirements.txt` pins EXACT versions (`==`), not floors. yfinance in
  particular breaks between versions; an unpinned requirements file is the
  single most likely reason the notebooks won't run for a stranger in a year,
  which fails the project's own definition of done.
- The "hand-roll it" rule applies to the backtest simulation engine only. For the
  statistical validation layer (factor regression, significance testing), use
  `statsmodels` — reimplementing OLS and HAC standard errors from scratch adds risk
  of a subtle stats bug without adding anything to the portfolio story.
- `quantstats` may be used as an independent cross-check on hand-rolled Sharpe/
  drawdown numbers — if the two disagree, that's a bug to find, not a number to
  pick.
- Style/lint: ruff + black, configured via `pyproject.toml`. Don't hand-write style
  rules here — if a convention matters, it should be an enforced linter rule, not a
  sentence in this file.
- Tests: pytest. Every non-trivial calculation (signal construction, cost
  application, rebalance logic) gets a unit test with a hand-computed expected
  value — this project lives or dies on the backtest being correct, not on
  feature count.
- Model pairing: Sonnet 5 as executor, Fable 5 as advisor, via
  `.claude/settings.json` (`{"model": "sonnet", "advisorModel": "fable"}`) — same
  pattern as WycenTo, but here for the whole build, not a narrow production call.
  Lighter than a multi-agent setup: one session, escalating to Fable automatically
  only at genuinely ambiguous decision points (or on request: "consult the advisor
  before you continue"), not persistent separate subagent roles. Requires
  `claude update` to v2.1.197+ — older versions resolve `sonnet` to Sonnet 4.6
  instead of Sonnet 5, silently, with no error. Check the actual resolved model
  with `/status` if unsure.
- Known gotchas: the VS Code extension panel doesn't always read project-level
  `.claude/settings.json` reliably — verify with `/status`, and if it isn't
  loaded, use the integrated terminal or `claude --model sonnet --advisor fable`
  directly. Also, `model` is only read at session startup (restart to pick up a
  change); `advisorModel` reloads live.

## Repo layout
```
├── .claude/
│   └── settings.json      # Sonnet 5 executor + Fable 5 advisor pairing
├── CLAUDE.md
├── ROADMAP.md
├── README.md              # written last, in Phase 6
├── pyproject.toml         # also declares [build-system]/[tool.setuptools] (pip install -e .)
├── requirements.txt       # exact-pinned runtime deps
├── requirements-dev.txt   # exact-pinned dev-only tooling (ruff, black, jupyter)
├── .github/workflows/ci.yml  # pytest + ruff on every push/PR
├── data/                  # gitignored — cached price + factor pulls
│   └── raw/
├── research/
│   ├── literature_notes.md   # Phase 2: grounding in the academic literature
│   └── trials_log.csv        # every configuration tried, feeds the DSR check
├── src/
│   ├── data.py            # fetch + cache; enforces auto_adjust=True
│   ├── signal.py          # momentum score + ranking
│   ├── backtest.py        # rebalance loop + costs + built-in trials_log append
│   └── metrics.py         # Sharpe, drawdown, factor regression, DSR, block bootstrap
├── notebooks/
│   ├── 01_data.ipynb
│   ├── 02_signal.ipynb
│   ├── 03_backtest.ipynb
│   └── 04_results.ipynb
└── tests/
```

## Workflow
1. Start of session: read `ROADMAP.md` and find the first unchecked box. Completed
   phases don't need re-reading in depth — just confirm they're checked — but read
   the active phase and its Definition of Done in full before starting work.
2. Work one phase at a time. Don't start Phase N+1 work while Phase N boxes are
   still unchecked.
3. When a phase's definition of done is met, check its boxes in `ROADMAP.md` and
   write one or two lines under it noting anything surprising or any judgment call
   made (e.g. "used top tercile not quintile because universe is only 9 names").
4. If a design choice has more than one defensible answer (e.g. long-only vs
   long/short), stop and ask rather than picking silently.
5. Commit after each phase's definition of done is met, not mid-phase.

## Definition of done (whole project)
- `README.md` a stranger could read and reproduce the result from — including
  exact-pinned dependencies and fixed seeds, so "reproduce" means bit-for-bit,
  not approximately.
- One notebook per stage, each runnable top to bottom without manual steps.
- A results/write-up section with Sharpe, max drawdown, win rate, and a
  buy-and-hold *and* Ken French momentum-factor benchmark comparison.
- Statistical rigor section: factor regression with a t-stat on alpha, a deflated
  Sharpe ratio, and a block-bootstrap confidence interval — point estimates alone
  are not sufficient.
- An explicit, named limitations section (lookahead risk, survivorship risk,
  regime dependency, capacity, and statistical power of the out-of-sample
  window).
- All tests passing; `ruff check` clean.
