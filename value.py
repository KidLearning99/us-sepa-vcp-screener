"""
value.py - Graham valuation, Buffett quality checks and the Buffett Indicator.

Shared by the US, ASX, India and commodity stock screeners and the ETF screener
(keep the copies identical). Everything here is best-effort: any input that is
missing or untrustworthy becomes None and the dashboard shows "n/a" with the
reason, rather than a made-up number.

Per stock
  Graham Number      sqrt(22.5 x EPS x book value per share)
                     22.5 = Graham's ceiling of P/E 15 x P/B 1.5.
  Graham formula     V = EPS x (8.5 + 2g) x 4.4 / Y   (revised, 1974)
                     8.5 = fair P/E of a no-growth company, g = expected annual
                     EPS growth (%), 4.4 = AAA yield when Graham wrote it,
                     Y = today's AAA corporate bond yield (%).
  Buffett checks     ROE, debt/equity, gross margin, net margin, free cash flow,
                     4-year earnings record, interest cover.

Per market
  Buffett Indicator  total stock market value / GDP, compared with the
                     country's own long-run history.
"""
import io, math, os, time
from datetime import date

import pandas as pd
import requests

FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="

# Growth used in the Graham formula is capped: Graham warned against projecting
# high growth, and the formula overstates value badly once g gets large.
G_CAP = 15.0

# ── Buffett checklist thresholds (shown on the dashboard) ─────────────────────
B_ROE = 15.0          # return on equity, %
B_DE = 0.5            # total debt / equity
B_GM = 40.0           # gross margin, % - pricing power / durable advantage
B_NM = 10.0           # net margin, %
B_COVER = 5.0         # EBIT / interest expense


def _f(v):
    """float or None (rejects NaN, inf, strings like 'Infinity')."""
    try:
        v = float(v)
        return v if math.isfinite(v) else None
    except Exception:
        return None


# ── FRED ──────────────────────────────────────────────────────────────────────
_FRED_CACHE = {}
_SNAPSHOT = None
SNAPSHOT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "macro.json")


def _snapshot():
    global _SNAPSHOT
    if _SNAPSHOT is None:
        try:
            import json
            with open(SNAPSHOT_FILE, encoding="utf-8") as fh:
                _SNAPSHOT = json.load(fh)
        except Exception as e:
            print(f"value: no macro snapshot ({e})")
            _SNAPSHOT = {}
    return _SNAPSHOT


def fred(series_id, live=True):
    """
    A FRED series as a float Series indexed by date. FRED often refuses or
    times out on cloud runners, so: one quick live try, then the committed
    snapshot in data/macro.json (refresh it with `python value.py refresh`).
    The series gets .attrs["src"] = "live" or "snapshot <date>".
    """
    if series_id in _FRED_CACHE:
        return _FRED_CACHE[series_id]
    s = None
    if live and not os.environ.get("FRED_OFFLINE"):
        try:
            r = requests.get(FRED + series_id, timeout=10,
                             headers={"User-Agent": "Mozilla/5.0 (screener; value.py)"})
            r.raise_for_status()
            if r.text.lstrip().startswith("<"):
                raise ValueError("FRED returned HTML (rate limited)")
            df = pd.read_csv(io.StringIO(r.text))
            s = pd.to_numeric(df.iloc[:, 1], errors="coerce")
            s.index = pd.to_datetime(df.iloc[:, 0])
            s = s.dropna()
            s.attrs["src"] = "live"
        except Exception as e:
            print(f"value: FRED {series_id} live fetch failed ({type(e).__name__}), using snapshot")
            s = None
    if s is None or s.empty:
        snap = _snapshot().get("series", {}).get(series_id)
        if not snap:
            raise RuntimeError(f"FRED {series_id}: no live data and no snapshot")
        s = pd.Series([v for _, v in snap], index=pd.to_datetime([d for d, _ in snap]), dtype=float)
        s.attrs["src"] = f"snapshot {_snapshot().get('saved', '')}"
    _FRED_CACHE[series_id] = s
    return s


SNAPSHOT_SERIES = {   # series id -> how many latest observations to keep (None = all)
    "DAAA": 30, "DGS10": 30, "IRLTLT01AUM156N": 24, "INDIRLTLT01STM": 24,
    "NCBEILQ027S": None, "GDP": None, "NGDPSAXDCAUQ": 8, "NGDPNSAXDCINQ": 8,
    "DDDM01AUA156NWDB": None, "DDDM01INA156NWDB": None,
}


def refresh_snapshot(path=SNAPSHOT_FILE):
    """Download every series live and rewrite data/macro.json. Keeps old data for any that fail."""
    import json
    old = _snapshot().get("series", {})
    out = {}
    for sid, keep in SNAPSHOT_SERIES.items():
        try:
            _FRED_CACHE.pop(sid, None)
            s = fred(sid)
            if s.attrs.get("src") != "live":
                raise RuntimeError("live fetch failed")
            s = s if keep is None else s.iloc[-keep:]
            out[sid] = [[str(d.date()), round(float(v), 4)] for d, v in s.items()]
            print(f"  {sid}: {len(out[sid])} obs to {out[sid][-1][0]}")
        except Exception as e:
            print(f"  {sid}: kept old snapshot ({e})")
            if sid in old:
                out[sid] = old[sid]
        time.sleep(2)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"saved": str(date.today()), "source": "FRED, Federal Reserve Bank of St. Louis",
                   "series": out}, fh, separators=(",", ":"))
    print(f"wrote {path}")


def _src(*series):
    """'' when all live, else ' (FRED snapshot <date>)'."""
    snaps = [x.attrs.get("src") for x in series if x.attrs.get("src", "live") != "live"]
    return f" (FRED {snaps[0]})" if snaps else ""


def us_10y_live():
    """Today's US 10-year Treasury yield (%) from Yahoo (^TNX), or None."""
    try:
        import yfinance as yf
        h = yf.download("^TNX", period="10d", progress=False, auto_adjust=False)
        c = h["Close"]
        if hasattr(c, "columns"):
            c = c.iloc[:, 0]
        v = _f(c.dropna().iloc[-1])
        return (v, str(c.dropna().index[-1].date())) if v and 0.5 < v < 20 else None
    except Exception as e:
        print(f"value: ^TNX unavailable ({e})")
        return None


# ── AAA bond yield (Y in the Graham formula) ──────────────────────────────────
# US: Moody's seasoned Aaa corporate yield (FRED DAAA).
# Australia and India have no free daily AAA corporate series, so Y = local
# 10-year government yield + today's US Aaa-over-Treasury spread.
LOCAL_10Y = {"AU": ("IRLTLT01AUM156N", "Australian 10-year government bond"),
             "IN": ("INDIRLTLT01STM", "Indian 10-year government bond")}

def aaa_yield(market):
    """{"y": %, "label": text, "asOf": date} or {"y": None, "label": why}."""
    ov = _f(os.environ.get("GRAHAM_AAA_YIELD"))
    if ov:
        return {"y": round(ov, 2), "label": "set by GRAHAM_AAA_YIELD", "asOf": None}
    try:
        daaa, ust = fred("DAAA"), fred("DGS10")
        spread = float(daaa.iloc[-1]) - float(ust.reindex(daaa.index).ffill().iloc[-1])
        spread = max(0.0, min(spread, 2.5))
        if market == "US":
            if daaa.attrs.get("src") == "live":
                return {"y": round(float(daaa.iloc[-1]), 2), "asOf": str(daaa.index[-1].date()),
                        "label": "Moody's Aaa corporate bond yield"}
            tnx = us_10y_live()
            if tnx:     # today's Treasury yield + the Aaa spread from the snapshot
                return {"y": round(tnx[0] + spread, 2), "asOf": tnx[1],
                        "label": f"US 10-year Treasury {tnx[0]:.2f}% + Moody's Aaa spread {spread:.2f}%{_src(daaa)}"}
            return {"y": round(float(daaa.iloc[-1]), 2), "asOf": str(daaa.index[-1].date()),
                    "label": f"Moody's Aaa corporate bond yield{_src(daaa)}"}
        sid, name = LOCAL_10Y[market]
        loc = fred(sid)
        y = float(loc.iloc[-1]) + spread
        return {"y": round(y, 2), "asOf": str(loc.index[-1].date()),
                "label": f"{name} {loc.iloc[-1]:.2f}% ({loc.index[-1]:%b %Y}) + US Aaa spread {spread:.2f}%{_src(loc, daaa)}"}
    except Exception as e:
        print(f"value.aaa_yield({market}) unavailable: {e}")
        return {"y": None, "label": "bond yield unavailable"}


# ── FX (financial-statement currency -> trading currency) ────────────────────
_FX = {}

def fx_rate(frm, to):
    """How many `to` per 1 `frm`, or None."""
    if not frm or not to or frm == to:
        return 1.0
    k = (frm, to)
    if k in _FX:
        return _FX[k]
    rate = None
    try:
        import yfinance as yf
        for sym, inv in ((f"{frm}{to}=X", False), (f"{to}{frm}=X", True)):
            h = yf.download(sym, period="10d", progress=False, auto_adjust=False)
            if h is not None and not h.empty:
                c = h["Close"]
                if hasattr(c, "columns"):
                    c = c.iloc[:, 0]
                v = _f(c.dropna().iloc[-1])
                if v and v > 0:
                    rate = 1 / v if inv else v
                    break
    except Exception as e:
        print(f"value.fx_rate {frm}->{to}: {e}")
    _FX[k] = rate
    return rate


# ── Annual income statement helpers ──────────────────────────────────────────
def _row(df, *names):
    """Oldest -> newest list of floats for the first matching row, or []."""
    try:
        if df is None or df.empty:
            return []
        for n in names:
            if n in df.index:
                s = df.loc[n]
                s = s[[c for c in sorted(s.index)]]
                return [v for v in (_f(x) for x in s.values) if v is not None]
    except Exception:
        pass
    return []


# ── Per-stock valuation ──────────────────────────────────────────────────────
def stock_value(info, income_annual, price, y_info, fx=fx_rate):
    """
    info           yfinance Ticker.info dict
    income_annual  yfinance Ticker.income_stmt (annual DataFrame) or None
    price          last price in the trading currency
    y_info         aaa_yield() result for this market
    Returns {"graham": {...}, "buffett": {...}} - every number may be None.
    """
    info = info or {}
    price = _f(price)
    cur = info.get("currency") or ""
    fin = info.get("financialCurrency") or cur
    rate = fx(fin, cur) if fin != cur else 1.0

    eps_hist = _row(income_annual, "Diluted EPS", "Basic EPS")
    shares = _f(info.get("sharesOutstanding")) or _f(info.get("impliedSharesOutstanding"))
    ni_hist = _row(income_annual, "Net Income", "Net Income Common Stockholders")
    ebit_hist = _row(income_annual, "EBIT", "Operating Income")
    int_hist = _row(income_annual, "Interest Expense", "Interest Expense Non Operating")

    # ---- EPS and book value in the trading currency
    te = _f(info.get("trailingEps"))
    bv = _f(info.get("bookValue"))
    eps = bvps = None
    note = None
    if fin == cur:
        eps, bvps = te, bv
    elif rate is None:
        note = f"reports in {fin}, exchange rate unavailable"
    else:
        # Yahoo is inconsistent about which currency trailingEps is in for
        # foreign reporters. Pick the reading closest to the last annual EPS
        # converted at today's rate; if neither is close (ADRs, where one
        # share is several ordinary shares), refuse rather than guess.
        target = eps_hist[-1] * rate if eps_hist else None
        if target is None and ni_hist and shares:
            target = ni_hist[-1] / shares * rate     # Yahoo often omits EPS rows: use profit / shares
        if te is not None and target and target > 0 and te > 0:
            cands = [(abs(math.log(te / target)), te), (abs(math.log(te * rate / target)), te * rate)]
            dist, eps = min(cands)
            if dist > math.log(1.6):
                eps, note = None, f"reports in {fin}; per-share figures don't reconcile (ADR or share-class mismatch)"
            elif bv is not None:
                bvps = bv * rate
        elif te is not None and te <= 0:
            eps = te * rate        # sign is all that matters for "no earnings"
        else:
            note = f"reports in {fin}; no annual EPS to reconcile against"

    # ---- growth g for the Graham formula
    g = g_src = None
    hist, what = (eps_hist, "EPS") if len(eps_hist) >= 3 else (ni_hist, "net profit")
    if len(hist) >= 3 and hist[0] > 0 and hist[-1] > 0:
        yrs = len(hist) - 1
        g = ((hist[-1] / hist[0]) ** (1 / yrs) - 1) * 100
        g_src = f"{yrs}-year {what} growth rate"
    else:
        fe = _f(info.get("forwardEps"))
        if te and te > 0 and fe is not None:
            g = (fe / te - 1) * 100
            g_src = "analysts' next-year EPS forecast"
    g_raw = g
    if g is not None:
        g = max(0.0, min(G_CAP, g))

    y = (y_info or {}).get("y")
    gr = {"eps": _r(eps, 3), "bvps": _r(bvps, 3), "g": _r(g, 1), "gRaw": _r(g_raw, 1),
          "gSrc": g_src, "y": y, "note": note}
    if eps is not None and eps > 0:
        if bvps is not None and bvps > 0:
            gn = math.sqrt(22.5 * eps * bvps)
            gr["number"] = _r(gn, 2)
            gr["pe"] = _r(price / eps, 1) if price else None
            gr["pb"] = _r(price / bvps, 2) if price else None
        if y and y > 0:
            gg = g if g is not None else 0.0
            v = eps * (8.5 + 2 * gg) * 4.4 / y
            gr["value"] = _r(v, 2)
            if g is None:
                gr["gSrc"] = "no growth data - 0% used"
        if price:
            gr["earnYield"] = _r(eps / price * 100, 2)
            if gr.get("value"):
                gr["ratio"] = _r(price / gr["value"], 2)          # <1 = below value
                gr["mos"] = _r((1 - price / gr["value"]) * 100, 1)
            if gr.get("number"):
                gr["numRatio"] = _r(price / gr["number"], 2)
    elif eps is not None:
        gr["note"] = "no earnings (EPS is negative) - Graham's methods need profits"

    # ---- Buffett quality checklist
    roe = _f(info.get("returnOnEquity"))
    de = _f(info.get("debtToEquity"))           # Yahoo gives this in percent
    gm = _f(info.get("grossMargins"))
    nm = _f(info.get("profitMargins"))
    fcf = _f(info.get("freeCashflow"))
    mcap = _f(info.get("marketCap"))
    checks = []

    def chk(key, label, val, ok, rule):
        checks.append({"k": key, "l": label, "v": val, "ok": ok, "rule": rule})

    chk("roe", "Return on equity", _r(roe * 100, 1) if roe is not None else None,
        None if roe is None else roe * 100 >= B_ROE, f">= {B_ROE:g}%")
    chk("de", "Debt / equity", _r(de / 100, 2) if de is not None else None,
        None if de is None else de / 100 <= B_DE, f"<= {B_DE:g}")
    chk("gm", "Gross margin", _r(gm * 100, 1) if gm else None,
        None if not gm else gm * 100 >= B_GM, f">= {B_GM:g}%")
    chk("nm", "Net margin", _r(nm * 100, 1) if nm is not None else None,
        None if nm is None else nm * 100 >= B_NM, f">= {B_NM:g}%")
    chk("fcf", "Free cash flow", "positive" if (fcf or 0) > 0 else ("negative" if fcf is not None else None),
        None if fcf is None else fcf > 0, "> 0")
    if len(ni_hist) >= 3:
        steady = all(v > 0 for v in ni_hist) and ni_hist[-1] >= ni_hist[0]
        chk("earn", f"Profit every year ({len(ni_hist)}y)", "yes" if steady else "no", steady,
            "profit each year, latest >= first")
    else:
        chk("earn", "Profit every year", None, None, "profit each year, latest >= first")
    cov = None
    if ebit_hist:
        ie = abs(int_hist[-1]) if int_hist else 0.0
        cov = 999.0 if ie < 1 else ebit_hist[-1] / ie
    chk("cover", "Interest cover", (">99x" if cov and cov >= 99 else _r(cov, 1)) if cov is not None else None,
        None if cov is None else cov >= B_COVER, f">= {B_COVER:g}x")

    have = [c for c in checks if c["ok"] is not None]
    passed = sum(1 for c in have if c["ok"])
    bq = {"checks": checks, "pass": passed, "of": len(have),
          "score": _r(passed / len(have) * 100, 0) if len(have) >= 4 else None}
    if bq["score"] is not None:
        bq["label"] = "Strong" if bq["score"] >= 80 else "Mixed" if bq["score"] >= 55 else "Weak"
    if fcf is not None and mcap and rate:
        bq["ownerYield"] = _r(fcf * rate / mcap * 100, 2)   # free cash flow yield
    return {"graham": gr, "buffett": bq}


def _r(v, n):
    v = _f(v)
    return None if v is None else round(v, n)


# ── Buffett Indicator ─────────────────────────────────────────────────────────
def _rating(ratio_to_avg):
    r = ratio_to_avg
    if r is None:
        return None, None
    if r < 0.8:  return "Undervalued", "#00d084"
    if r < 1.15: return "Fair value", "#8bc34a"
    if r < 1.5:  return "Modestly overvalued", "#ff9f43"
    if r < 2.0:  return "Overvalued", "#ff6b35"
    return "Significantly overvalued", "#ff4757"


def _pack(country, value, avg, hist, basis, gdp_label, as_of, hist_label):
    pct = round(float((hist < value).mean() * 100), 0) if hist is not None and len(hist) else None
    lab, col = _rating(value / avg if avg else None)
    return {"country": country, "value": round(value, 1), "avg": round(avg, 1) if avg else None,
            "ratio": round(value / avg, 2) if avg else None, "pct": pct, "label": lab, "color": col,
            "basis": basis, "gdp": gdp_label, "asOf": as_of, "history": hist_label}


def buffett_us(bench_close=None):
    """
    Market value of US corporate equities (Fed Z.1, FRED NCBEILQ027S) / GDP.
    The Fed figure is quarterly and ~2.5 months old, so it is rolled forward
    to today with the S&P 500 (SPY) move since that quarter ended.
    """
    try:
        eq, gdp = fred("NCBEILQ027S"), fred("GDP")
        hist = (eq / 1000 / gdp * 100).dropna()
        q = hist.index[-1]
        q_end = (q + pd.DateOffset(months=3) - pd.Timedelta(days=1)).normalize()
        val, as_of, basis = float(hist.iloc[-1]), str(q_end.date()), "Fed Z.1 quarter-end"
        if bench_close is not None and len(bench_close):
            bc = bench_close.copy()
            bc.index = pd.to_datetime(bc.index).tz_localize(None)
            before = bc[bc.index <= q_end]
            if len(before) and bc.index[-1] > q_end:
                val *= float(bc.iloc[-1]) / float(before.iloc[-1])
                as_of = str(bc.index[-1].date())
                basis = f"Fed Z.1 at {q_end.date()} rolled forward with the S&P 500"
        return _pack("United States", val, float(hist.mean()), hist,
                     basis + _src(eq, gdp), f"US GDP {gdp.index[-1].year} Q{(gdp.index[-1].month - 1)//3 + 1} (annualised)",
                     as_of, f"{hist.index[0].year}-{hist.index[-1].year} quarterly")
    except Exception as e:
        print(f"value.buffett_us unavailable: {e}")
        return None


# Long-run history: World Bank 'stock market capitalisation to GDP' (via FRED).
_LOCAL = {
    "AU": ("Australia", "NGDPSAXDCAUQ", "DDDM01AUA156NWDB", "A$"),
    "IN": ("India", "NGDPNSAXDCINQ", "DDDM01INA156NWDB", "Rs "),
}

def buffett_local(market, total_mcap, basis):
    """total_mcap in local currency units; GDP = last four quarters (FRED, millions)."""
    try:
        if not total_mcap or total_mcap <= 0:
            return None
        country, gdp_id, hist_id, _ = _LOCAL[market]
        gq = fred(gdp_id)
        last4 = gq.iloc[-4:]
        gdp = float(last4.sum()) * 1e6
        hist = fred(hist_id)
        val = total_mcap / gdp * 100
        q = last4.index[-1]
        return _pack(country, val, float(hist.mean()), hist, basis,
                     f"{country} GDP, 4 quarters to {q.year} Q{(q.month - 1)//3 + 1}{_src(gq)}",
                     str(date.today()), f"World Bank {hist.index[0].year}-{hist.index[-1].year} yearly")
    except Exception as e:
        print(f"value.buffett_local({market}) unavailable: {e}")
        return None


# ASX directory lists foreign companies (CDIs) at their whole-company value,
# e.g. Newmont, Glencore, Block. The World Bank history counts domestic
# companies only, so foreign-incorporated names are left out of the total.
import re as _re
_FOREIGN = _re.compile(r"(\bINC\.?|\bPLC|\bN\.?V\.?|\bCORP\.?|\bCORPORATION|\bS\.?A\.?|\bSE|\bAG|\bLLC|\bL\.?P\.?)\s*$")

def is_foreign_name(name):
    n = str(name or "").upper().strip()
    return bool(_FOREIGN.search(n)) and "BANKING CORPORATION" not in n


# ── Dashboard banner (shared) ─────────────────────────────────────────────────
def banner_html(meta, what="Open any stock for its Graham value and Buffett quality check."):
    """Market-level Buffett Indicator and the Graham bond yield, as one banner."""
    meta = meta or {}
    b, y = meta.get("buffett") or {}, meta.get("valueY") or {}
    if not b and not y:
        return ""
    rows = []
    if b.get("value"):
        pct = b.get("pct")
        if pct is None:
            ptxt = ""
        elif pct >= 99.5:
            ptxt = ", the highest reading in that history"
        else:
            ptxt = f", higher than {pct:.0f}% of past readings"
        local = b.get("country") != "United States"
        rows.append(
            f'<b style="color:{b["color"]}">Buffett Indicator ({b["country"]}): {b["value"]:.0f}% of GDP &mdash; {b["label"]}</b>. '
            f'Long-run average {b["avg"]:.0f}% ({b["history"]}), so the market is {b["ratio"]:.1f}x its average{ptxt}. '
            '<span title="Warren Buffett has described total market value to GDP as perhaps the best single gauge of how expensive a stock market is. '
            'Well above its long-run average means shares are priced richly against the economy and future returns tend to be lower. '
            'It says little about the next few weeks, so use it to size risk, not to time trades.">&#x2139;&#xFE0F;</span>'
            f'<br><span style="font-size:10.5px;opacity:.75">Market value: {b["basis"]}. GDP: {b["gdp"]}. As of {b["asOf"]}.'
            + (' Today\'s figure is built from the exchange listing, the history from the World Bank, so compare the two loosely.' if local else '')
            + '</span>')
    elif "buffett" in meta:
        rows.append('Buffett Indicator unavailable today (data source did not respond).')
    if y.get("y"):
        rows.append(f'Graham formula bond yield (Y): <b>{y["y"]:.2f}%</b> &mdash; {y["label"]}. '
                    + what)
    elif y:
        rows.append('Graham values unavailable today: the AAA bond yield could not be fetched.')
    col = b.get("color") or "#8aa4c0"
    return ('<div style="margin:10px auto 0;max-width:820px;font-size:12px;color:var(--muted);line-height:1.7;'
            f'border:1px solid {col}55;background:{col}10;border-radius:8px;padding:9px 14px">'
            + "<br>".join(rows) + '</div>')


# ── Whole-market totals for screeners that don't load a stock universe (ETF) ─
def asx_total_cap():
    """Sum of every domestic ASX company's market cap (A$), from the ASX directory."""
    try:
        url = ("https://asx.api.markitdigital.com/asx-research/1.0/companies/directory/file"
               "?access_token=83ff96335c2d45a094df02a206a39ff4")
        r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        if r.text.lstrip()[:1] == "<":
            raise ValueError("ASX directory returned HTML")
        df = pd.read_csv(io.StringIO(r.text))
        cap = next(c for c in df.columns if "market cap" in c.lower())
        name = next(c for c in df.columns if "name" in c.lower())
        caps = pd.to_numeric(df[cap], errors="coerce").fillna(0)
        dom = ~df[name].apply(is_foreign_name)
        return float(caps[dom].sum())
    except Exception as e:
        print(f"value.asx_total_cap unavailable: {e}")
        return 0.0


def india_total_cap(min_cap=10_000_000_000):
    """Sum of NSE-listed companies' market caps (Rs) at or above min_cap (Rs 1,000 crore)."""
    try:
        import yfinance as yf
        from yfinance import EquityQuery as Q
        q = Q("and", [Q("eq", ["region", "in"]), Q("is-in", ["exchange", "NSI"]),
                      Q("gte", ["intradaymarketcap", min_cap])])
        seen, off = {}, 0
        while off <= 6000:
            res = yf.screen(q, size=250, offset=off, sortField="intradaymarketcap", sortAsc=False)
            quotes = res.get("quotes") or []
            for x in quotes:
                if x.get("quoteType") == "EQUITY":
                    seen[x.get("symbol")] = float(x.get("marketCap") or 0)
            off += 250
            if not quotes or off >= (res.get("total") or 0):
                break
            time.sleep(1)
        return sum(seen.values()) if len(seen) >= 500 else 0.0
    except Exception as e:
        print(f"value.india_total_cap unavailable: {e}")
        return 0.0


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["refresh"]:
        refresh_snapshot()
    else:
        print("usage: python value.py refresh   # re-download the FRED snapshot into data/macro.json")
