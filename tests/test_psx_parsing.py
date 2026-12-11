"""Regression tests for PSX page/psxdata parsing, built from the real dps.psx.com.pk page structure."""
from datetime import datetime

import pandas as pd
from bs4 import BeautifulSoup

from core.market_calendar import PKT
from scrapers.psx_portal import PSXPortalScraper, _safe_float

COMPANY_HTML = """
<div class="quote__details">
  <div class="quote__name">Engro Fertilizers Limited</div>
  <div class="quote__sector">FERTILIZER</div>
  <div class="quote__price">
    <div class="quote__close">Rs.220.94</div>
    <div class="quote__change change__text--pos"><div>3.41</div><div>(1.57%)</div></div>
  </div>
  <div class="quote__chart"><div class="quote__date">^ As of Fri, Dec 4, 2026 4:49 PM</div></div>
</div>
<div class="stats stats--noborder">
  <div class="stats_item"><div class="stats_label">Open</div><div class="stats_value">217.54</div></div>
  <div class="stats_item"><div class="stats_label">High</div><div class="stats_value">223.90</div></div>
  <div class="stats_item"><div class="stats_label">Low</div><div class="stats_value">216.01</div></div>
  <div class="stats_item"><div class="stats_label">Volume</div><div class="stats_value">3,103,624</div></div>
</div>
<div class="stats company__quote__rangeStats">
  <div class="stats_item"><div class="stats_label">CIRCUIT BREAKER</div><div class="stats_value">195.78 — 239.28</div></div>
  <div class="stats_item"><div class="stats_label">DAY RANGE</div><div class="stats_value">216.01 — 223.90</div></div>
  <div class="stats_item"><div class="stats_label">52-WEEK RANGE ^</div><div class="stats_value">180.01 — 263.30</div></div>
</div>
<div class="stats">
  <div class="stats_item"><div class="stats_label">Ask Price</div><div class="stats_value">0.00</div></div>
  <div class="stats_item"><div class="stats_label">Ask Volume</div><div class="stats_value">0</div></div>
  <div class="stats_item"><div class="stats_label">Bid Price</div><div class="stats_value">0.00</div></div>
  <div class="stats_item"><div class="stats_label">Bid Volume</div><div class="stats_value">0</div></div>
</div>
<div class="stats">
  <div class="stats_item"><div class="stats_label">LDCP</div><div class="stats_value">217.53</div></div>
  <div class="stats_item"><div class="stats_label">P/E Ratio (TTM) **</div><div class="stats_value">11.99</div></div>
</div>
"""


def test_safe_float_handles_currency_prefix_and_nan():
    assert _safe_float("Rs.220.94") == 220.94
    assert _safe_float("3,103,624") == 3103624.0
    assert _safe_float("-2.39%") == -2.39
    assert _safe_float(float("nan")) is None
    assert _safe_float("n/a") is None


def test_company_page_parsing_matches_real_page():
    parsed = PSXPortalScraper._parse_company_html(BeautifulSoup(COMPANY_HTML, "lxml"))
    assert parsed["price"] == 220.94
    assert parsed["sector"] == "FERTILIZER"
    assert parsed["open_price"] == 217.54
    assert parsed["high"] == 223.90
    assert parsed["low"] == 216.01
    assert parsed["volume"] == 3103624  # Ask/Bid volume (0) must not overwrite it
    assert parsed["prev_close"] == 217.53
    assert parsed["week_52_low"] == 180.01
    assert parsed["week_52_high"] == 263.30
    assert parsed["pe_ratio"] == 11.99
    assert parsed["change"] == 3.41 and parsed["change_pct"] == 1.57
    assert parsed["as_of"] == datetime(2026, 12, 4, 16, 49, tzinfo=PKT)


def test_psxdata_dataframe_is_accepted(monkeypatch):
    import psxdata

    frame = pd.DataFrame(
        [{"symbol": "EFERT", "sector": 809.0, "listed_in": "KMI30", "market_cap": 1.0,
          "price": 220.94, "pe_ratio": 11.99, "dividend_yield": 9.0, "free_float": float("nan"),
          "volume_avg_30d": 2066066.0, "change_1y_pct": 1.35}]
    )
    monkeypatch.setattr(psxdata, "quote", lambda symbol, **kw: frame)
    quote = PSXPortalScraper(None)._fetch_quote_psxdata("EFERT")
    assert quote is not None
    assert quote.price == 220.94
    assert quote.source == "psxdata"
    assert quote.sector is None  # numeric sector code is not a sector name


def test_psxdata_empty_frame_returns_none(monkeypatch):
    import psxdata

    monkeypatch.setattr(psxdata, "quote", lambda symbol, **kw: pd.DataFrame())
    assert PSXPortalScraper(None)._fetch_quote_psxdata("NOPE") is None


def test_historical_bars_from_psxdata_date_column(monkeypatch):
    import psxdata

    frame = pd.DataFrame(
        {
            "date": ["2026-12-03", "2026-12-01", "2026-12-02", "2026-12-02", "2026-12-04"],
            "open": [10, 9, 9.5, 9.6, 10],
            "high": [11, 10, 10.5, 10.6, 11],
            "low": [9, 8, 9, 9, 9],
            "close": [10.5, 9.5, 10.0, 10.1, 10.9],
            "volume": [100, 90, 95, 96, 110],
            "is_anomaly": [False, False, False, False, True],
        }
    )
    monkeypatch.setattr(psxdata, "stocks", lambda symbol, **kw: frame)
    bars = PSXPortalScraper(None).fetch_historical_bars("EFERT", days=90)
    dates = [b.trade_date.isoformat() for b in bars]
    assert dates == ["2026-12-01", "2026-12-02", "2026-12-03"]  # sorted, deduped, anomaly dropped
    assert bars[1].close == 10.1  # last duplicate kept
