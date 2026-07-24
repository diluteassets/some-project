"""Data layer: fetch, cache, and quality-check daily OHLCV for the fixed universe.

Universe
--------
The 9 ORIGINAL SPDR Select Sector ETFs, all continuously listed since December
1998. This is NOT the current 11-sector lineup: XLRE (2015) and XLC (2018) are
deliberately excluded because their partial history would break the fixed-universe
assumption.

Survivorship-bias status: EFFECTIVELY CLEAN. The universe is defined as "the nine
sector ETFs that existed at the end of 1998", all of which still trade today, so
membership was knowable on every trade date and nothing was added or removed based
on subsequent performance. No delisted names are silently missing.

Known caveat (documented, not fixable): the 2018 GICS reshuffle that created XLC
moved large names (e.g. Google, Meta) out of XLK's sector, so XLK's underlying
composition changed in September 2018 even though the ticker and the fund did not.
The ETF price series is still exactly what a real investor holding XLK earned, so
this is a change in what "the tech sector" means mid-sample, not a data error.

Adjustment policy
-----------------
All pulls use auto_adjust=True so Open/High/Low/Close are ALL adjusted consistently
for splits and dividends. Never mix an adjusted close with a raw open — that injects
phantom returns at every distribution (see CLAUDE.md non-negotiables). The quality
gate checks this structurally (no "Adj Close" field, internal OHLC consistency) and,
when online, by comparing against a deliberately raw pull.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

UNIVERSE: tuple[str, ...] = ("XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY")

# First trading day of the original Select Sector SPDRs (inception December 1998).
HISTORY_START = "1998-12-22"

# ---------------------------------------------------------------------------
# FROZEN in-sample / out-of-sample split — set in Phase 1, BEFORE any signal
# code existed. Do not move this date for any reason (see CLAUDE.md).
#
# In-sample:      HISTORY_START .. 2017-12-31  (~19.0 years)
# Out-of-sample:  2018-01-01 .. present        (~8.5 years as of 2026-07,
#                                               ~31% of available history)
#
# The out-of-sample window is touched exactly once, in Phase 4, with all
# parameters already frozen. Phases 2 and 3 must slice with `in_sample()` and
# never look past IN_SAMPLE_END.
# ---------------------------------------------------------------------------
OOS_START = "2018-01-01"
IN_SAMPLE_END = "2017-12-31"

RAW_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"

FIELDS = ("Open", "High", "Low", "Close", "Volume")
PRICE_FIELDS = ("Open", "High", "Low", "Close")

# NYSE full-day closures beyond the regular holiday schedule, so the calendar
# check can tell "known closure" from "hole in the data".
SPECIAL_CLOSURES = {
    "2001-09-11": "September 11 attacks (markets closed 9/11-9/14)",
    "2001-09-12": "September 11 attacks",
    "2001-09-13": "September 11 attacks",
    "2001-09-14": "September 11 attacks",
    "2004-06-11": "Reagan day of mourning",
    "2007-01-02": "Ford day of mourning",
    "2012-10-29": "Hurricane Sandy",
    "2012-10-30": "Hurricane Sandy",
    "2018-12-05": "G.H.W. Bush day of mourning",
    "2025-01-09": "Carter day of mourning",
}
# Regular NYSE holidays are ~9/year; with a special closure year (4 days in
# 2001) the ceiling is 13. Anything above this many missing weekdays in a
# calendar year is treated as missing data, not holidays.
MAX_MISSING_WEEKDAYS_PER_YEAR = 14


def _cache_path(ticker: str) -> Path:
    return RAW_DIR / f"{ticker}.csv"


# yfinance's default session impersonates the newest Chrome, whose TLS hello
# uses ECH (encrypted SNI). TLS-inspecting egress proxies (e.g. in remote agent
# or CI sandboxes) must see the SNI and reset those connections, so on failure
# we fall back to older profiles that don't send ECH. Yahoo rate-limits
# non-impersonated clients, so plain requests is not an option.
_IMPERSONATE_PROFILES = ("chrome", "chrome110", "safari")
_working_profile: str | None = None  # remembered after the first success


def _download(ticker: str, **kwargs) -> pd.DataFrame:
    """yf.download with TLS-impersonation fallback; raises if all profiles fail.

    Keeps the LAST profile's exception and chains it onto the final failure
    (``raise ... from last_exc``) rather than swallowing it: without the
    chain, a real error (e.g. a typo'd ticker yfinance rejects outright) is
    indistinguishable from "every TLS profile was reset by a proxy," which
    made the actual cause invisible at the traceback.
    """
    global _working_profile
    import yfinance as yf
    from curl_cffi import requests as curl_requests

    profiles = list(_IMPERSONATE_PROFILES)
    if _working_profile in profiles:
        profiles.remove(_working_profile)
        profiles.insert(0, _working_profile)
    last_exc: Exception | None = None
    for profile in profiles:
        session = curl_requests.Session(impersonate=profile)
        try:
            df = yf.download(ticker, interval="1d", progress=False, session=session, **kwargs)
        except Exception as exc:
            last_exc = exc
            continue
        if df is not None and not df.empty:
            _working_profile = profile
            return df
    raise RuntimeError(
        f"yfinance returned no data for {ticker} (all TLS profiles tried)"
    ) from last_exc


def _fetch_one(ticker: str) -> pd.DataFrame:
    """Pull the maximum available daily history for one ticker, fully adjusted."""
    df = _download(
        ticker,
        period="max",
        auto_adjust=True,  # ALL OHLC fields adjusted consistently — non-negotiable
    )
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    if "Adj Close" in df.columns:
        # auto_adjust=True removes this column; its presence means the pull was raw.
        raise RuntimeError(f"{ticker}: 'Adj Close' present — auto_adjust was not applied")
    df = df.loc[:, list(FIELDS)]
    if df.index.tz is not None:
        df.index = df.index.tz_localize(None)
    df.index.name = "Date"
    return df


def fetch_prices(
    tickers: tuple[str, ...] = UNIVERSE, force_refresh: bool = False
) -> dict[str, pd.DataFrame]:
    """Return {ticker: OHLCV frame}, serving from data/raw/ cache when present."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    out: dict[str, pd.DataFrame] = {}
    for ticker in tickers:
        path = _cache_path(ticker)
        if path.exists() and not force_refresh:
            df = pd.read_csv(path, index_col="Date", parse_dates=["Date"])
        else:
            df = _fetch_one(ticker)
            df.to_csv(path)
        out[ticker] = df
    return out


def build_panel(prices: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Combine per-ticker frames into one panel with (Field, Ticker) columns.

    The panel starts at the latest first-valid date across tickers (all nine
    SPDRs share the same December 1998 start, so in practice this trims nothing
    or a day or two) and ENDS at the earliest last-valid date across tickers,
    so the result is a complete rectangle on both edges. Without the end trim,
    caches refreshed on different days (e.g. one ticker force-refreshed today,
    the rest last week) would silently produce NaN tails past the stalest
    ticker's last date — exactly the mixed-age-cache scenario this trim exists
    to prevent, rather than leaving it for the downstream quality gate to catch.
    """
    common_start = max(df.index.min() for df in prices.values())
    common_end = min(df.index.max() for df in prices.values())
    panel = pd.concat(
        {t: df.loc[common_start:common_end] for t, df in prices.items()},
        axis=1,
        names=["Ticker", "Field"],
    )
    panel = panel.swaplevel(axis=1).sort_index(axis=1)
    return panel


def in_sample(panel: pd.DataFrame) -> pd.DataFrame:
    """The only sanctioned way for Phases 2-3 to slice the panel."""
    return panel.loc[:IN_SAMPLE_END]


def out_of_sample(panel: pd.DataFrame) -> pd.DataFrame:
    """Phase 4 only — do not call before the in-sample work is frozen."""
    return panel.loc[OOS_START:]


# ---------------------------------------------------------------------------
# Ken French factor files (risk-free rate + Phase 5 regressors) — the pinned
# RF convention (CLAUDE.md)
# ---------------------------------------------------------------------------

FF_FACTORS_URL = (
    "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
    "F-F_Research_Data_Factors_CSV.zip"
)
FF_CACHE = RAW_DIR / "ff_factors_monthly.csv"

FF5_FACTORS_URL = (
    "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
    "F-F_Research_Data_5_Factors_2x3_CSV.zip"
)
FF5_CACHE = RAW_DIR / "ff5_factors_monthly.csv"

MOM_FACTOR_URL = (
    "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/" "F-F_Momentum_Factor_CSV.zip"
)
MOM_CACHE = RAW_DIR / "momentum_factor_monthly.csv"


# Ken French's file headers state verbatim: "Missing data are indicated by
# -99.99 or -999." Both sentinels are in PERCENT units (the files' native
# scale), so they must be masked BEFORE the /100 conversion — otherwise -99.99
# silently becomes a -99.99% monthly factor return and -999 becomes -999%.
# Masking on a threshold rather than exact equality catches both codes (and any
# future one) without depending on float equality against a decimal literal. No
# genuine monthly value in these files is anywhere near -99%.
FF_MISSING_THRESHOLD_PCT = -99.0


def _parse_ff_monthly_text(text: str, value_cols: list[str]) -> pd.DataFrame:
    """Pure parser for a Ken French monthly CSV's text (no network/cache I/O).

    Each file has a text preamble, a monthly block keyed by 6-digit yyyymm,
    then annual blocks (and, in the momentum file, missing-month sentinels) —
    only the monthly block is kept, and any sentinel at or below
    ``FF_MISSING_THRESHOLD_PCT`` becomes NaN before the percent-to-decimal
    scaling, so a missing month never turns into a catastrophic return.
    Returns a frame indexed by Period[M].
    """
    rows = []
    started = False
    n_cols = len(value_cols) + 1
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == n_cols and len(parts[0]) == 6 and parts[0].isdigit():
            started = True
            rows.append(parts)
        elif started:
            break  # end of the monthly block
    df = pd.DataFrame(rows, columns=["yyyymm", *value_cols])
    values = df[value_cols].astype(float)
    df[value_cols] = values.mask(values <= FF_MISSING_THRESHOLD_PCT) / 100.0
    df.index = pd.PeriodIndex(df["yyyymm"].astype(str), freq="M")
    return df.drop(columns=["yyyymm"])


def _fetch_ff_csv(
    url: str, cache: Path, value_cols: list[str], force_refresh: bool
) -> pd.DataFrame:
    """Download-or-cache wrapper around ``_parse_ff_monthly_text``."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if cache.exists() and not force_refresh:
        df = pd.read_csv(cache, dtype={"yyyymm": str})
        df.index = pd.PeriodIndex(df["yyyymm"].astype(str), freq="M")
        return df.drop(columns=["yyyymm"])

    import io
    import urllib.request
    import zipfile

    raw = urllib.request.urlopen(url, timeout=60).read()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        text = z.read(z.namelist()[0]).decode("latin-1")
    df = _parse_ff_monthly_text(text, value_cols)
    df.reset_index().rename(columns={"index": "yyyymm"}).assign(
        yyyymm=lambda d: d["yyyymm"].astype(str)
    ).to_csv(cache, index=False)
    return df


def fetch_ff_factors(force_refresh: bool = False) -> pd.DataFrame:
    """Monthly Fama-French 3-factor file (Mkt-RF, SMB, HML, RF) as DECIMAL
    returns, indexed by Period[M]. Cached to data/raw/ like the price pulls.

    This file's RF column is THE canonical risk-free series for the whole
    project (Phase 4's Sharpe ratios and Phase 5's factor regression both use
    it) — the pinned convention in CLAUDE.md. Phase 5's 5-factor and momentum
    files below are fetched only for their non-RF columns; see
    ``fetch_carhart6_factors``.
    """
    return _fetch_ff_csv(FF_FACTORS_URL, FF_CACHE, ["Mkt-RF", "SMB", "HML", "RF"], force_refresh)


def fetch_ff5_factors(force_refresh: bool = False) -> pd.DataFrame:
    """Monthly Fama-French 5-factor file (Mkt-RF, SMB, HML, RMW, CMA, RF)."""
    return _fetch_ff_csv(
        FF5_FACTORS_URL, FF5_CACHE, ["Mkt-RF", "SMB", "HML", "RMW", "CMA", "RF"], force_refresh
    )


def fetch_momentum_factor(force_refresh: bool = False) -> pd.DataFrame:
    """Monthly Ken French momentum factor (UMD, published as ``Mom``)."""
    return _fetch_ff_csv(MOM_FACTOR_URL, MOM_CACHE, ["Mom"], force_refresh)


def fetch_carhart6_factors(force_refresh: bool = False) -> pd.DataFrame:
    """Mkt-RF, SMB, HML, RMW, CMA, UMD, RF monthly, indexed by Period[M] —
    Phase 5's regressors for the Carhart-style 6-factor regression.

    RF is reused from ``fetch_ff_factors`` (the canonical series Phase 4's
    Sharpe already uses), NOT re-derived from the 5-factor file, so Sharpe
    and the regression share one risk-free rate (CLAUDE.md pinned
    convention). The 5-factor file's own RF column is still fetched and
    cross-checked against the canonical one as a data-quality guard — Ken
    French publishes both from the same T-bill series, so any material
    disagreement means a broken/misaligned pull, not a legitimate second RF.
    """
    ff3 = fetch_ff_factors(force_refresh=force_refresh)
    ff5 = fetch_ff5_factors(force_refresh=force_refresh)
    mom = fetch_momentum_factor(force_refresh=force_refresh)
    common = ff3.index.intersection(ff5.index).intersection(mom.index)
    if len(common) == 0:
        raise ValueError("no overlapping months across the FF3/FF5/momentum factor files")
    rf_mismatch = float((ff5.loc[common, "RF"] - ff3.loc[common, "RF"]).abs().max())
    if rf_mismatch > 1e-4:
        raise RuntimeError(
            f"FF5 file's RF disagrees with the canonical FF3 RF by {rf_mismatch:.6f} "
            "— factor files inconsistent, do not trust this pull"
        )
    return pd.DataFrame(
        {
            "Mkt-RF": ff5.loc[common, "Mkt-RF"],
            "SMB": ff5.loc[common, "SMB"],
            "HML": ff5.loc[common, "HML"],
            "RMW": ff5.loc[common, "RMW"],
            "CMA": ff5.loc[common, "CMA"],
            "UMD": mom.loc[common, "Mom"],
            "RF": ff3.loc[common, "RF"],
        }
    )


def ff_rf_for_months(months: pd.PeriodIndex, rf: pd.Series | None = None) -> tuple[pd.Series, int]:
    """Align the Ken French monthly RF to a strategy month index.

    The published file lags the market by a month or two; TRAILING months
    missing from it are forward-filled from the last published value (a
    T-bill rate — the error is basis points and uses only past information).
    Returns (aligned_rf, n_forward_filled) so callers can DISCLOSE the fill
    count rather than hide it. Gaps in the interior (not trailing) raise —
    those would mean a broken file, not publication lag.

    ``rf`` is injectable for tests; production callers leave it None.
    """
    if rf is None:
        rf = fetch_ff_factors()["RF"]
    aligned = rf.reindex(months)
    missing = aligned.isna()
    if missing.any():
        missing_months = aligned.index[missing]
        if (missing_months < rf.index.min()).any():
            raise ValueError("RF series does not cover the start of the strategy window")
        if not (missing_months > rf.index.max()).all():
            raise ValueError("interior gap in the RF series — broken factor file, not lag")
        aligned = aligned.ffill()  # publication lag only — all gaps are trailing
    return aligned, int(missing.sum())


# ---------------------------------------------------------------------------
# Data-quality checks
# ---------------------------------------------------------------------------


def _check_positive_prices(panel: pd.DataFrame) -> tuple[bool, str]:
    bad = 0
    for field in PRICE_FIELDS:
        block = panel[field]
        bad += int((block <= 0).sum().sum())
    return bad == 0, f"{bad} zero/negative price cells"


def _check_no_nans(panel: pd.DataFrame) -> tuple[bool, str]:
    n = int(panel.isna().sum().sum())
    return n == 0, f"{n} NaN cells after common start date"


def _check_ohlc_consistency(panel: pd.DataFrame) -> tuple[bool, str]:
    """Low <= Open/Close <= High everywhere (small tolerance for float rounding).

    This is the teeth of the mixed-adjustment check: if Close were adjusted but
    Open raw, the cumulative adjustment factor (large early in a dividend-paying
    ETF's history) would push Open far outside the adjusted Low..High range.
    """
    o, h, lo, c = (panel[f] for f in ("Open", "High", "Low", "Close"))
    tol = 1e-6
    viol = (o > h * (1 + tol)) | (o < lo * (1 - tol)) | (c > h * (1 + tol)) | (c < lo * (1 - tol))
    n = int(viol.sum().sum())
    detail = f"{n} rows violate Low <= Open,Close <= High"
    if n:
        first = viol.any(axis=1)
        detail += f"; first offending date: {panel.index[first.to_numpy()][0].date()}"
    return n == 0, detail


def _check_no_adj_close(panel: pd.DataFrame) -> tuple[bool, str]:
    fields = set(panel.columns.get_level_values("Field"))
    ok = "Adj Close" not in fields and fields == set(FIELDS)
    return ok, f"fields present: {sorted(fields)}"


def _check_rectangular(panel: pd.DataFrame) -> tuple[bool, str]:
    """Every ticker has a value on every panel date (no per-ticker holes)."""
    holes = panel["Close"].isna().sum()
    bad = holes[holes > 0]
    if bad.empty:
        return True, "every ticker present on every trading day"
    return False, f"per-ticker missing days: {bad.to_dict()}"


def _check_calendar(panel: pd.DataFrame) -> tuple[bool, str]:
    """Missing weekdays per calendar year must be explainable as NYSE holidays."""
    idx = panel.index
    problems = []
    lines = []
    for year in range(idx[0].year, idx[-1].year + 1):
        year_start = max(pd.Timestamp(year, 1, 1), idx[0])
        year_end = min(pd.Timestamp(year, 12, 31), idx[-1])
        weekdays = pd.bdate_range(year_start, year_end)
        missing = weekdays.difference(idx)
        n_special = sum(pd.Timestamp(d).year == year for d in SPECIAL_CLOSURES)
        lines.append(f"{year}: {len(missing)} missing weekdays")
        if len(missing) > MAX_MISSING_WEEKDAYS_PER_YEAR:
            problems.append(f"{year}: {len(missing)} missing weekdays (special: {n_special})")
    ok = not problems
    detail = "; ".join(problems) if problems else "all years within NYSE holiday budget"
    return ok, detail + " | per-year: " + ", ".join(lines)


def _check_volume(panel: pd.DataFrame) -> tuple[bool, str]:
    vol = panel["Volume"]
    neg = int((vol < 0).sum().sum())
    zero = int((vol == 0).sum().sum())
    # Zero-volume days are reported but not fatal — thin early ETF days happen.
    return neg == 0, f"{neg} negative-volume cells; {zero} zero-volume cells (informational)"


def check_adjustment_applied(
    ticker: str,
    adjusted_close: pd.Series,
    raw_close: pd.Series | None = None,
) -> tuple[bool, str]:
    """Confirm adjustment actually happened: early adjusted closes must sit
    materially BELOW raw closes (dividends only ever scale history down).

    Pulls a deliberately raw (auto_adjust=False) sample when raw_close is not
    injected, so this check needs the network; tests inject raw_close.
    """
    if raw_close is None:
        raw = _download(
            ticker,
            start=HISTORY_START,
            end="1999-06-30",
            auto_adjust=False,
        )
        if isinstance(raw.columns, pd.MultiIndex):
            raw.columns = raw.columns.get_level_values(0)
        if raw.index.tz is not None:
            raw.index = raw.index.tz_localize(None)
        raw_close = raw["Close"]
    common = adjusted_close.index.intersection(raw_close.index)
    if len(common) == 0:
        return False, f"{ticker}: no overlapping dates between adjusted and raw sample"
    ratio = (adjusted_close.loc[common] / raw_close.loc[common]).median()
    # ~27 years of dividends on a sector ETF compounds to a large discount; even
    # one year back the discount is > 1%. Require at least 2% to call it adjusted.
    ok = bool(ratio < 0.98)
    detail = f"{ticker}: median adjusted/raw close on early sample = {ratio:.4f} (must be < 0.98)"
    return ok, detail


def data_quality_report(
    panel: pd.DataFrame,
    adjustment_check: tuple[bool, str] | None = None,
) -> dict[str, tuple[bool, str]]:
    """Run every quality check; returns {check_name: (passed, detail)}.

    `adjustment_check` is the result of check_adjustment_applied() — passed in
    separately because it needs a network pull (or an injected raw series).
    """
    report = {
        "fields_are_adjusted_ohlcv": _check_no_adj_close(panel),
        "positive_prices": _check_positive_prices(panel),
        "no_nans": _check_no_nans(panel),
        "ohlc_internal_consistency": _check_ohlc_consistency(panel),
        "rectangular_panel": _check_rectangular(panel),
        "calendar_gaps": _check_calendar(panel),
        "volume_sane": _check_volume(panel),
    }
    if adjustment_check is not None:
        report["adjustment_actually_applied"] = adjustment_check
    return report


def print_quality_report(panel: pd.DataFrame, report: dict[str, tuple[bool, str]]) -> bool:
    """Pretty-print the report; returns True only if every check passed."""
    print(f"Date range : {panel.index[0].date()} .. {panel.index[-1].date()}")
    print(f"Rows       : {len(panel)} trading days")
    print(f"Tickers    : {', '.join(sorted(set(panel.columns.get_level_values('Ticker'))))}")
    print(f"IS/OOS     : in-sample ends {IN_SAMPLE_END}, out-of-sample starts {OOS_START} (frozen)")
    print("-" * 72)
    all_ok = True
    for name, (ok, detail) in report.items():
        status = "PASS" if ok else "FAIL"
        all_ok &= ok
        print(f"[{status}] {name}: {detail}")
    print("-" * 72)
    print("CLEAN" if all_ok else "NOT CLEAN — fix and re-run")
    return all_ok
