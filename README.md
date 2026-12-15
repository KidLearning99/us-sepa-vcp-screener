# US SEPA+VCP Screener

Automated daily screener for US stocks (NYSE, NASDAQ, NYSE American) using Minervini's SEPA trend template, VCP scoring, stage classification and basic fundamentals. US sibling of [asx-sepa-vcp-screener](https://github.com/KidLearning99/asx-sepa-vcp-screener).

- **Universe:** US common stocks over US$5B market cap (from the Nasdaq screener API; preferreds, warrants, units and rights excluded). Change with the `MIN_MARKET_CAP` env var. `data/us_universe.txt` is a fallback snapshot.
- **Data:** Yahoo Finance via `yfinance`.
- **Schedule:** GitHub Actions, after the US close and mid-session, Mon-Fri. Output is deployed to the `gh-pages` branch.

Educational and research use only. Not financial advice. Prices in USD.

## Value checks: Graham and Buffett

`value.py` (identical in the US, ASX, India, commodity and ETF repos) adds a valuation and quality view next to the SEPA/VCP signals.

- **Graham formula value** — `EPS × (8.5 + 2g) × 4.4 / Y`. `g` is the 3-year annual EPS growth rate (from Yahoo's annual income statement), else analysts' next-year EPS forecast, kept between 0% and 15%. `Y` is the AAA corporate bond yield: Moody's Aaa (FRED `DAAA`) for US listings; for ASX and India, the local 10-year government yield (FRED `IRLTLT01AUM156N` / `INDIRLTLT01STM`) plus today's US Aaa-over-Treasury spread. Override with `GRAHAM_AAA_YIELD`.
- **Graham Number** — `√(22.5 × EPS × book value per share)`, plus the P/E × P/B ≤ 22.5 test and earnings yield vs the AAA yield.
- **Buffett quality check** — ROE ≥ 15%, debt/equity ≤ 0.5, gross margin ≥ 40%, net margin ≥ 10%, positive free cash flow, a profit in each of the last 4 years (latest ≥ first) and interest cover ≥ 5x. Strong = 80%+ of the checks with data, Mixed = 55-79%, Weak = under 55%; at least 4 checks need data.
- **Buffett Indicator** (market banner) — total market value ÷ GDP against the country's own history. US: Fed Z.1 corporate equities (FRED `NCBEILQ027S`) ÷ GDP, rolled forward to today with the S&P 500. ASX: every domestic company in the ASX directory (foreign-incorporated CDIs left out). India: NSE/BSE companies over ₹1,000 crore. GDP and the World Bank history come from FRED.

Per-share figures are only used when they reconcile: companies that report in another currency are converted at today's rate, and ADRs or share classes that don't reconcile show "n/a" instead of a wrong number. Loss-making companies get no Graham value. Dashboard: price-cell tag (`1.9x Graham`), sort by Price / Graham value or Buffett quality, filter buttons, and a Graham + Buffett panel in each stock's detail view.

**Data refresh:** FRED often refuses or times out on GitHub's runners, so each run tries FRED once and otherwise uses the committed snapshot `data/macro.json` (dated on the dashboard). For US listings, today's 10-year Treasury yield from Yahoo (`^TNX`) plus the snapshot's Aaa spread keeps Y current. Refresh the snapshot from any machine that can reach FRED with `python value.py refresh`, then commit `data/macro.json`.
