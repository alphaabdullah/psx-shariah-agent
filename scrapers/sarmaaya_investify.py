"""Secondary fundamentals & Shariah metrics scraper for investify.pk and sarmaaya.pk."""

from __future__ import annotations

import logging
import re
from typing import Any

from bs4 import BeautifulSoup

from core.market_calendar import now_pkt
from core.models import FinancialMetrics, StockQuote
from scrapers.base import PaywalledOrRateLimitedError, ResilientHttpClient
from scrapers.psx_portal import _safe_float

logger = logging.getLogger(__name__)

_INVESTIFY_BASE = "https://www.investify.pk"
_SARMAAYA_BASE = "https://sarmaaya.pk"


def _looks_paywalled(html: str) -> bool:
    lower = html.lower()
    markers = ("upgrade to pro", "premium members only", "subscribe to unlock", "paywall")
    return any(m in lower for m in markers) and len(html) < 8000


class SarmaayaInvestifyScraper:
    """Fetches public insights & Shariah metrics from investify.pk and sarmaaya.pk with safe fallback."""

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
        """Try investify.pk first, then sarmaaya.pk public stock page for quote cross-check."""
        symbol = ticker.upper().strip()
        for source, url in (
            ("investify.pk", f"{_INVESTIFY_BASE}/psx/stocks/{symbol}"),
            ("sarmaaya.pk", f"{_SARMAAYA_BASE}/psx/company/{symbol}"),
        ):
            try:
                html = self.http.get_text(url, cache_ttl_minutes=self.quote_ttl)
                if _looks_paywalled(html):
                    logger.info("%s returned paywalled content for %s; falling back.", source, symbol)
                    continue
                parsed = self._parse_metrics_html(BeautifulSoup(html, "lxml"))
                price = parsed.get("price")
                if price and price > 0:
                    return StockQuote(
                        ticker=symbol,
                        source=source,
                        price=price,
                        week_52_high=parsed.get("week_52_high"),
                        week_52_low=parsed.get("week_52_low"),
                        timestamp=now_pkt(),
                    )
            except PaywalledOrRateLimitedError as exc:
                logger.info("%s paywalled/rate-limited for %s (%s); falling back.", source, symbol, exc)
            except Exception as exc:
                logger.debug("%s quote failed for %s: %s", source, symbol, exc)
        return None

    def fetch_shariah_and_fundamentals(self, ticker: str) -> FinancialMetrics | None:
        """Fetch Shariah ratios, purification ratio, and valuation history with clean fallback."""
        symbol = ticker.upper().strip()
        merged: dict[str, Any] = {}
        sources_used: list[str] = []

        endpoints = (
            ("investify.pk", f"{_INVESTIFY_BASE}/psx/stocks/{symbol}"),
            ("investify.pk", f"{_INVESTIFY_BASE}/shariah-compliance-checker?symbol={symbol}"),
            ("sarmaaya.pk", f"{_SARMAAYA_BASE}/psx/company/{symbol}"),
        )
        for source, url in endpoints:
            try:
                html = self.http.get_text(url, cache_ttl_minutes=self.fundamentals_ttl)
                if _looks_paywalled(html):
                    logger.info("%s endpoint paywalled (%s); skipping.", source, url)
                    continue
                parsed = self._parse_metrics_html(BeautifulSoup(html, "lxml"))
                if parsed:
                    for k, v in parsed.items():
                        if k not in merged or merged[k] is None:
                            merged[k] = v
                    if source not in sources_used:
                        sources_used.append(source)
            except PaywalledOrRateLimitedError as exc:
                logger.info("%s rate-limited/paywalled on %s (%s).", source, symbol, exc)
            except Exception as exc:
                logger.debug("%s scrape failed on %s: %s", source, url, exc)

        if not merged:
            return None

        metrics = FinancialMetrics(
            ticker=symbol,
            source="+".join(sources_used) if sources_used else "investify/sarmaaya",
            pe_ratio=merged.get("pe_ratio"),
            historical_5y_pe=merged.get("historical_5y_pe"),
            pb_ratio=merged.get("pb_ratio"),
            roe_pct=merged.get("roe_pct"),
            eps_growth_3y_pct=merged.get("eps_growth_3y_pct"),
            eps_growth_5y_pct=merged.get("eps_growth_5y_pct"),
            dividend_yield_pct=merged.get("dividend_yield_pct"),
            debt_to_assets_pct=merged.get("debt_to_assets_pct"),
            non_compliant_investments_pct=merged.get("non_compliant_investments_pct"),
            non_compliant_income_pct=merged.get("non_compliant_income_pct"),
            illiquid_assets_pct=merged.get("illiquid_assets_pct"),
            net_liquid_assets_per_share=merged.get("net_liquid_assets_per_share"),
            business_description=str(merged.get("business_description") or ""),
            sector=str(merged.get("sector") or ""),
        )
        metrics.compute_ratios()
        return metrics

    @staticmethod
    def _parse_metrics_html(soup: BeautifulSoup) -> dict[str, Any]:
        data: dict[str, Any] = {}
        for row in soup.select("tr, .metric, .ratio-row, .stat-box, .card"):
            text = row.get_text(" ", strip=True)
            lower = text.lower()
            nums = re.findall(r"-?[\d,]+(?:\.\d+)?", text)
            if not nums:
                continue
            val = _safe_float(nums[-1])
            if ("current price" in lower or "market price" in lower or "share price" in lower) and "price" not in data:
                data["price"] = val
            elif "52w high" in lower or "52-week high" in lower:
                data["week_52_high"] = val
            elif "52w low" in lower or "52-week low" in lower:
                data["week_52_low"] = val
            elif "interest bearing debt" in lower or "debt to total assets" in lower or "debt / assets" in lower:
                data["debt_to_assets_pct"] = val
            elif "non-compliant investment" in lower or "non compliant investment" in lower:
                data["non_compliant_investments_pct"] = val
            elif "non-compliant income" in lower or "non compliant income" in lower or "purification" in lower:
                data["non_compliant_income_pct"] = val
            elif "illiquid asset" in lower:
                data["illiquid_assets_pct"] = val
            elif "net liquid asset" in lower:
                data["net_liquid_assets_per_share"] = val
            elif "5y avg p/e" in lower or "5-year p/e" in lower or "historical p/e" in lower:
                data["historical_5y_pe"] = val
            elif "p/e" in lower:
                data["pe_ratio"] = val
            elif "p/b" in lower:
                data["pb_ratio"] = val
            elif "roe" in lower:
                data["roe_pct"] = val
            elif "5y eps growth" in lower or "eps growth (5y)" in lower:
                data["eps_growth_5y_pct"] = val
            elif "3y eps growth" in lower or "eps growth (3y)" in lower:
                data["eps_growth_3y_pct"] = val
            elif "dividend yield" in lower:
                data["dividend_yield_pct"] = val
        return data
