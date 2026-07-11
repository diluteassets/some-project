# Literature notes — Phase 2 signal grounding

Written *before* the signal implementation (per ROADMAP Phase 2), so the code has
something real to be checked against rather than convention-by-assumption. The
universe is the 9 original SPDR sector ETFs (fixed in Phase 1), which makes this a
test of **industry momentum**, not individual-stock momentum — see the
Moskowitz & Grinblatt section for why that distinction matters.

## The 12-1 convention and its origin — Jegadeesh & Titman (1993)

Jegadeesh & Titman, "Returns to Buying Winners and Selling Losers: Implications for
Stock Market Efficiency" (*Journal of Finance* 48(1), 1993), is the founding
document of cross-sectional momentum. They sort NYSE/AMEX stocks on past J-month
returns (J = 3, 6, 9, 12) and hold winner-minus-loser decile portfolios for K
months (K = 3, 6, 9, 12). Every one of the 16 (J, K) combinations earns positive
average returns, roughly **0.9%–1.3% per month** on the zero-cost
winner-minus-loser portfolio; the most-studied 6/6 variant earns about 0.95% per
month, and 12-month formation with 3-month holding is the strongest at ~1.31% per
month. That ~1%/month gross, on a long/short *individual-stock* decile spread, is
the reference magnitude — a long-only tercile strategy on 9 sector ETFs should be
expected to capture materially less, and finding less is not by itself evidence of
a bug.

The "skip the most recent month" part of "12-1" is not in the headline J&T sorts
(they skip a week in some robustness specs to avoid bid-ask bounce); it became
standard because the most recent month exhibits *short-term reversal*
(Jegadeesh 1990; Lehmann 1990) — last month's winners tend to underperform next
month, so including month T in the formation window mixes a reversal signal into a
momentum signal. The convention was institutionalized by the Carhart (1997) /
Ken French momentum-factor construction, which ranks on cumulative returns over
months t−12 through t−2 relative to the holding month. Our implementation ranks at
the end of month T on **Close(end of T−1) / Close(end of T−12) − 1** — eleven
monthly returns, ending one month before the ranking date — which is exactly the
French (2,12) window once you note our holding month is T+1. This off-by-one is the
single easiest place in the whole signal to introduce a silent bug, hence the
hand-computed unit tests.

## Industry momentum — Moskowitz & Grinblatt (1999)

Moskowitz & Grinblatt, "Do Industries Explain Momentum?" (*Journal of Finance*
54(4), 1999), show that momentum in **industry portfolios** (20 value-weighted
industries from 2-digit SIC codes, July 1963–July 1995) is a strong, documented
effect in its own right — and that it accounts for much of the individual-stock
momentum anomaly: stock momentum weakens substantially once industry momentum is
controlled for, while industry momentum survives controls for size,
book-to-market, and individual-stock momentum. Two of their findings are directly
relevant here. First, buying the top few past-winner industries and shorting the
bottom few (their tests buy/sell the top/bottom three of twenty) is close in
spirit to what a top-3-of-9 sector-ETF strategy does — so **this project tests
industry momentum, and citing J&T alone would be a subtle mismatch**: the right
benchmark literature for the result is M&G, with J&T as the origin of the
convention. Second, industry momentum earns **more of its profit on the buy side
(winners) than the sell side**, the opposite of individual-stock momentum — which
independently supports a long-only design beyond the crash argument below. One
honest caveat in the other direction: M&G find industry momentum is strong even at
the 1-month horizon (where stock momentum reverses), so the 12-1 window chosen
here is a convention carried over from the stock-momentum literature, not the
horizon M&G found strongest; we use it anyway for comparability and to avoid a
horizon search that would inflate the Phase 5 trial count.

## The momentum-crash mechanism — Daniel & Moskowitz (2016)

Daniel & Moskowitz, "Momentum Crashes" (*Journal of Financial Economics* 122(2),
2016), document that momentum's strong average returns come with rare, violent,
persistent drawdowns that are partly forecastable: they occur in **panic states —
after a large market decline, when volatility is high — and are contemporaneous
with sharp market rebounds**. The mechanism lives almost entirely in the **short
leg**: after a bear market, past losers are beaten-down, high-leverage,
option-like stocks whose market betas spike (loser-decile up-market betas above 2,
and above 3 after major declines, versus down-market betas near 1.5), so when the
market snaps back the shorted losers rally explosively. Around 1932 the past-loser
decile returned ~232% while past winners gained ~32%; in March–May 2009 the loser
decile rose ~163% against ~8% for winners. A winner-minus-loser strategy is
crushed in exactly those windows; the *long* leg (the only leg this project holds)
merely lags.

## Why long-only (rationale recorded now, decision formalized in Phase 3)

The long/short vs long-only choice is made in Phase 3, but the reason is recorded
here because it comes from this literature, not from convenience: **a long-only
winner portfolio is structurally insulated from the momentum-crash mechanism**,
because the crash is a short-leg phenomenon — it is the shorted losers whose betas
spike into a rebound. Long-only forgoes the loser-leg premium and keeps market
beta, but it cannot be short a +163%-in-three-months portfolio. Supporting
reasons, in order of weight: (1) the crash mechanism above; (2) M&G's finding that
industry momentum is mostly a buy-side effect, so the forgone short leg is the
weaker half at the industry level anyway; (3) realism for a retail-scale write-up —
shorting ETFs involves borrow costs and margin mechanics this project has no
infrastructure to model honestly. "Simpler to implement" is true but is the least
of the three reasons, per ROADMAP.

## What this implies for interpreting the result

- The strategy is an **industry-momentum** test on 9 fixed sector portfolios,
  long-only, tercile buckets (top 3 of 9). The honest comparison in Phase 5 is
  therefore both the buy-and-hold benchmark *and* the published momentum factor —
  and if the factor regression shows the return is just momentum-factor loading,
  the conclusion is "replicates known industry momentum," which is a legitimate
  result.
- Expected magnitude: well under J&T's ~1%/month long/short decile spread —
  long-only, terciles-not-deciles, 9 assets not thousands, and industry-level
  cross-sectional dispersion is far smaller than stock-level.
- Regime dependency to check in Phase 4: whether the out-of-sample window
  (2018–present) contains a decline-then-sharp-rebound episode (it does: March
  2020), because that is precisely where D&M say momentum is most fragile — even
  long-only momentum lags badly in a rebound because it holds the pre-crash
  winners.

## Sources

- Jegadeesh & Titman (1993), [Journal of Finance](https://onlinelibrary.wiley.com/doi/abs/10.1111/j.1540-6261.1993.tb04702.x); [full text (U. Houston mirror)](https://www.bauer.uh.edu/rsusmel/phd/jegadeesh-titman93.pdf)
- Moskowitz & Grinblatt (1999), [Journal of Finance](https://onlinelibrary.wiley.com/doi/abs/10.1111/0022-1082.00146); [full text (Wharton mirror)](http://www-stat.wharton.upenn.edu/~steele/Courses/956/Resource/Momentum/MoskowitzGrinblatt99.pdf)
- Daniel & Moskowitz (2016), [Journal of Financial Economics](https://www.sciencedirect.com/science/article/pii/S0304405X16301490); [author's copy](https://www.kentdaniel.net/papers/published/jfe_16.pdf)
