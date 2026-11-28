"""Secondary PSX fundamental & price cross-check scraper for scstrade.com."""

from __future__ import annotations

import logging
import re
from typing import Any

from bs4 import BeautifulSoup

from core.market_calendar import now_pkt
from core.models import FinancialMetrics, StockQuote
from scrapers.base import PaywalledOrRateLimitedError, ResilientHttpClient
from scrapers.psx_portal import _safe_float, _safe_int

logger = logging.getLogger(__name__)

_SCS_BASE = "https://www.scstrade.com"


class SCSTradeScraper:
    """Scrapes scstrade.com company snapshots, multi-year ratios, and Shariah lists."""

    def __init__(
        self,
        http_client: ResilientHttpClient,
        quote_ttl_minutes: int = 15,
        fundamentals_ttl_minutes: int = 720,
    ) -> None:
        self.http = http_client
        self.quote_ttl = quote_ttl_minutes
        self.fundamentals_ttl = fundamentals_ttl_minutes

    def fetch_quote(self, ticker: str) -> StockQuote | None:
        symbol = ticker.upper().strip()
        url = f"{_SCS_BASE}/stockscreening/SS_CompanySnapShot.aspx?symbol={symbol}"
        try:
            html = self.http.get_text(url, cache_ttl_minutes=self.quote_ttl)
            soup = BeautifulSoup(html, "lxml")
            parsed = self._parse_snapshot(soup)
            price = parsed.get("price")
            if price is None or price <= 0:
                return None
            return StockQuote(
                ticker=symbol,
                source="scstrade.com",
                price=price,
                prev_close=parsed.get("prev_close"),
                volume=parsed.get("volume"),
                week_52_high=parsed.get("week_52_high"),
                week_52_low=parsed.get("week_52_low"),
                sector=parsed.get("sector"),
                timestamp=now_pkt(),
            )
        except PaywalledOrRateLimitedError as exc:
            logger.warning("scstrade.com unavailable for %s: %s", symbol, exc)
            return None
        except Exception as exc:
            logger.debug("scstrade.com quote scrape failed for %s: %s", symbol, exc)
            return None

    def fetch_fundamentals(self, ticker: str) -> FinancialMetrics | None:
        symbol = ticker.upper().strip()
        url = f"{_SCS_BASE}/stockscreening/SS_CompanySnapShot.aspx?symbol={symbol}"
        try:
            html = self.http.get_text(url, cache_ttl_minutes=self.fundamentals_ttl)
            soup = BeautifulSoup(html, "lxml")
            parsed = self._parse_snapshot(soup)
            if not parsed:
                return None
            metrics = FinancialMetrics(
                ticker=symbol,
                source="scstrade.com",
                pe_ratio=parsed.get("pe_ratio"),
                historical_5y_pe=parsed.get("historical_5y_pe"),
                pb_ratio=parsed.get("pb_ratio"),
                roe_pct=parsed.get("roe_pct"),
                eps_growth_3y_pct=parsed.get("eps_growth_3y_pct"),
                eps_growth_5y_pct=parsed.get("eps_growth_5y_pct"),
                dividend_yield_pct=parsed.get("dividend_yield_pct"),
                dividend_payout_years=parsed.get("dividend_payout_years") or 0,
                debt_to_assets_pct=parsed.get("debt_to_assets_pct"),
                sector=str(parsed.get("sector") or ""),
            )
            metrics.compute_ratios()
            return metrics
        except PaywalledOrRateLimitedError as exc:
            logger.warning("scstrade.com fundamentals blocked for %s: %s", symbol, exc)
            return None
        except Exception as exc:
            logger.debug("scstrade.com fundamentals scrape failed for %s: %s", symbol, exc)
            return None

    def fetch_shariah_list(self) -> set[str]:
        """Fetch scstrade.com Shariah-compliant stock list for cross-verification."""
        url = f"{_SCS_BASE}/stockscreening/SS_Shariah.aspx"
        tickers: set[str] = set()
        try:
            html = self.http.get_text(url, cache_ttl_minutes=self.fundamentals_ttl)
            soup = BeautifulSoup(html, "lxml")
            for link in soup.select("a[href*='symbol=']"):
                match = re.search(r"symbol=([A-Z0-9\-]+)", str(link.get("href", "")), re.IGNORECASE)
                if match:
                    tickers.add(match.group(1).upper())
        except Exception as exc:
            logger.debug("scstrade.com Shariah list scrape failed: %s", exc)
        return tickers

    @staticmethod
    def _parse_snapshot(soup: BeautifulSoup) -> dict[str, Any]:
        data: dict[str, Any] = {}
        for row in soup.select("tr, .snapshot-row, .metric-card"):
            cells = [c.get_text(" ", strip=True) for c in row.find_all(["td", "th", "span", "div"])]
            text = " ".join(cells) if cells else row.get_text(" ", strip=True)
            lower = text.lower()
            nums = re.findall(r"-?[\d,]+(?:\.\d+)?", text)
            if not nums:
                continue
            val = _safe_float(nums[-1])
            if "last price" in lower or "current price" in lower or "close price" in lower:
                data["price"] = val
            elif "ldcp" in lower or "prev close" in lower:
                data["prev_close"] = val
            elif "52 week high" in lower or "52w high" in lower:
                data["week_52_high"] = val
            elif "52 week low" in lower or "52w low" in lower:
                data["week_52_low"] = val
            elif "p/e" in lower or "pe ratio" in lower:
                if "5y" in lower or "5-year" in lower or "avg" in lower:
                    data["historical_5y_pe"] = val
                else:
                    data["pe_ratio"] = val
            elif "p/b" in lower or "price to book" in lower:
                data["pb_ratio"] = val
            elif "roe" in lower or "return on equity" in lower:
                data["roe_pct"] = val
            elif "eps growth" in lower:
                if "3y" in lower or "3-year" in lower:
                    data["eps_growth_3y_pct"] = val
                else:
                    data["eps_growth_5y_pct"] = val
            elif "dividend yield" in lower:
                data["dividend_yield_pct"] = val
            elif "debt to asset" in lower or "debt/asset" in lower:
                data["debt_to_assets_pct"] = val
            elif "volume" in lower:
                data["volume"] = _safe_int(nums[-1])
        return data
