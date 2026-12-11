# PSX Shariah Long-Term AI Investment & Screening Agent

A production-grade, local Python screening and portfolio-governance agent for the **Pakistan Stock Exchange (PSX)** built for a **3–5+ year long-term compounding horizon**.

> **Recommendation-Only Mode:** This agent never places automated trades or connects to broker order APIs. All outputs are written to a persistent **Google Sheets** ledger (`PSX_Shariah_LongTerm_Ledger`) for disciplined human review.

---

## Key Capabilities

1. **Goal -> Decide -> Act -> Remember Loop (`core/agent.py`):**
   - Verifies PSX trading days (Monday–Friday, excluding configured Pakistan public/bank holidays in PKT `UTC+5`).
   - Reads current portfolio state, peak value, active status, and holdings from Google Sheets **before** analysis (aborts immediately on read/write failure).
   - Scrapes and cross-validates market prices, corporate announcements, and fundamentals across official/local PSX sources.
   - Evaluates strict Shariah, valuation, rebalancing, and drawdown circuit-breaker rules.
   - Updates Google Sheets and appends an immutable `Daily_Log` audit trail.
2. **Multi-Source Scrapers & Data Integrity Guardrail (`scrapers/`):**
   - **Primary:** `dps.psx.com.pk`, `psx.com.pk`, and `psxdata` (OHLCV, 52-week high/low, announcements, KMI All-Share & KMI-30 constituents).
   - **Secondary & Fallbacks:** `scstrade.com`, `investify.pk`, and `sarmaaya.pk` (with retries, exponential backoff, rate limiting, user-agent rotation, disk TTL caching, Playwright fallback, and clean fallbacks for paywalled/rate-limited endpoints).
   - **Cross-Verification:** Flags `DATA_INTEGRITY_WARNING` and halts recommendations for any ticker with `> 1.5%` cross-source price discrepancy, stale quotes, or `> 20%` single-day moves without a verified corporate announcement.
3. **Strict 100% Shariah-Compliance Engine (`screener/shariah_filter.py`):**
   - Verifies membership in the **PSX-KMI All Share Islamic Index**.
   - Enforces all 6 quantitative & qualitative screens including the **2026 `< 33%` debt-to-assets revision**, `< 33%` non-compliant investments, `< 5%` non-compliant income, `>= 25%` illiquid assets, `Market Price >= Net Liquid Assets/share`, and halal core business filtering.
   - Computes per-holding **Dividend Purification** charity amounts (`portfolio/purification.py`).
4. **Long-Term Compounding & Circuit Breaker (`portfolio/`):**
   - Curated 30-stock diversified Shariah watchlist reviewed every **60 days**.
   - `STRONG BUY` / `ACCUMULATE` on `>= 10%` pullbacks from 52W high or below 5Y average P/E with positive earnings and payout/ROE strength.
   - Default `HOLD / NO ACTION` discipline to prevent churn.
   - `TRIM` above `25%` single-stock weight back to `~20%` with rotation suggestion; mandatory `EXIT` on KMI exclusion, threshold breach, or multi-quarter structural deterioration.
   - **25% Portfolio Drawdown Circuit Breaker:** Automatically sets Dashboard `Agent Status` to `PAUSED` and blocks all new buys until manually reset.

---

## Project Structure

```text
psx-shariah-agent/
├── main.py                        # CLI entry point (--mode open|close|weekly|test)
├── config.yaml                    # Watchlist, Shariah thresholds, holidays, capital rules
├── sheets_sync.py                 # Re-export alias for storage.google_sheets
├── core/
│   ├── agent.py                   # 5-step Goal -> Decide -> Act -> Remember orchestrator
│   ├── market_calendar.py         # PKT (UTC+5) & Pakistan holiday calendar
│   └── models.py                  # Typed domain dataclasses and enums
├── scrapers/
│   ├── base.py                    # Resilient HTTP client, disk cache, rate limiter, Playwright
│   ├── psx_portal.py              # psxdata + dps.psx.com.pk + KMI index scrapers
│   ├── scs_scraper.py             # scstrade.com quote & fundamental scraper
│   ├── sarmaaya_investify.py      # investify.pk & sarmaaya.pk scraper with paywall fallback
│   └── validator.py               # Cross-source price & corporate action integrity guardrail
├── screener/
│   ├── shariah_filter.py          # 6-screen PSX-KMI Shariah compliance engine
│   ├── shariah.py                 # Alias for screener.shariah_filter
│   ├── fundamental_scorer.py      # 1-100 valuation scoring & 60-day watchlist review
│   └── trend_analyzer.py          # Weekly, 4W/12W trends, sector rotation, dividend dates
├── portfolio/
│   ├── rule_engine.py             # Recommendation-only decision engine
│   ├── circuit_breaker.py         # 25% peak drawdown circuit breaker
│   └── purification.py            # Dividend charity purification calculator
├── storage/
│   └── google_sheets.py           # Auto-created 6-tab Google Sheets ledger + InMemoryLedger
├── scheduler/
│   ├── setup_windows_task.ps1     # Windows Task Scheduler registration (PKT)
│   └── crontab.example            # Linux/macOS cron entries (PKT)
└── tests/                         # Pytest unit & integration test suite
```

---

## Step-by-Step Setup Guide

### 1. Create a Python Virtual Environment & Install Dependencies
Requires **Python 3.11+**.

```powershell
# Windows PowerShell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Install Playwright Chromium (used only when HTTP fallback encounters JS/403 pages)
playwright install chromium
```

```bash
# Linux / macOS
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

### 2. Create a Google Cloud Service Account
1. Open the [Google Cloud Console](https://console.cloud.google.com/) and create (or select) a project.
2. Enable both APIs under **APIs & Services -> Library**:
   - **Google Sheets API**
   - **Google Drive API**
3. Go to **IAM & Admin -> Service Accounts** and click **Create Service Account** (e.g., `psx-shariah-agent`).
4. Open the created service account -> **Keys -> Add Key -> Create new key -> JSON**.
5. Save the downloaded JSON key file as:
   ```text
   credentials/service_account.json
   ```
   *(This path is already ignored in `.gitignore` — never commit credentials.)*

### 3. Create & Share the Google Sheet
1. Create a new Google Sheet in Google Drive named **`PSX_Shariah_LongTerm_Ledger`** (or let the agent auto-create it if Drive permissions allow).
2. Open `credentials/service_account.json`, copy the `client_email` address (e.g., `psx-shariah-agent@your-project.iam.gserviceaccount.com`).
3. Click **Share** on the Google Sheet, paste that `client_email`, grant **Editor** access, and uncheck notify.
4. Copy the Spreadsheet ID from the URL (`https://docs.google.com/spreadsheets/d/<SHEET_ID>/edit`) and paste it into `config.yaml` under `google_sheets.sheet_id`.

On first run, the agent automatically creates and formats all 6 tabs:
- `Dashboard`
- `Holdings`
- `Watchlist_Screener`
- `Action_Recommendations`
- `Weekly_Trends`
- `Daily_Log`

### 4. Configure `config.yaml`
Review `config.yaml` and customize:
- `google_sheets.sheet_id` and `google_sheets.credentials_path`
- `market_calendar.holidays` (update lunar Eid/Ashura dates at the start of each year)
- `watchlist` (30 diversified PSX Shariah-compliant compounders included by default)
- `strategy` capital limits (`max_single_allocation_pkr`, `min_cash_reserve_pct`, etc.)

### 5. Run a Dry-Run Test (`--mode test`)
Run an offline dry-run test first (uses deterministic fixtures and an in-memory ledger — no Google credentials or live network required):

```bash
python main.py --mode test
```

To test live PSX scraping against your configured Google Sheet (bypassing calendar checks if needed):

```bash
python main.py --mode test --live-scrape --use-sheets
```

To run the test suite:

```bash
pytest -v
```

---

## Automated Scheduling (PKT / UTC+5)

| Run Window | Schedule (PKT) | Command |
| :--- | :--- | :--- |
| **Morning Open** | Mon–Fri `09:35 AM` | `python main.py --mode open` |
| **Evening Close** | Mon–Fri `04:45 PM` | `python main.py --mode close` |
| **Weekly Trend** | Saturday `10:00 AM` | `python main.py --mode weekly` |

- **Windows:** Run PowerShell as Administrator and execute:
  ```powershell
  .\scheduler\setup_windows_task.ps1 -PythonExe "C:\path\to\.venv\Scripts\python.exe"
  ```
- **Linux/macOS:** Copy entries from `scheduler/crontab.example` into `crontab -e`.

## Web App: PSX Research Desk (`web/`)

A separate website (MERN: MongoDB, Express, React, Node.js) for researching one company at a time from documents you trust. The Python agent above is unchanged and does not depend on it.

- Import a PSX "Re-composition of KMI" notice PDF to get the official Shariah status and ratios for every listed company.
- Add a company's annual or quarterly report PDF. The site suggests the key figures, you confirm them, and it gives a BUY / HOLD / SELL / WAIT checklist with every number shown.
- Shariah status is a gate: a non-compliant company is never a BUY.

Quick try (no database needed; data is lost when you stop it):

```bash
cd web
npm run install:all
npm run demo        # then open http://localhost:5000
```

For real use you need MongoDB (local or Atlas). See [`web/README.md`](web/README.md) for setup, how the code is organised, and the list of API endpoints. Requires Node 22.13 or newer.

This is a research checklist, not financial or Shariah advice.
