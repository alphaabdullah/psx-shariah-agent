"""Primary official PSX scraper using psxdata and dps.psx.com.pk / psx.com.pk."""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from typing import Any

from bs4 import BeautifulSoup

from core.market_calendar import PKT, now_pkt
from core.models import CorporateAnnouncement, FinancialMetrics, PriceBar, StockQuote
from scrapers.base import ResilientHttpClient

logger = logging.getLogger(__name__)

_DPS_BASE = "https://dps.psx.com.pk"
_PSX_BASE = "https://www.psx.com.pk"

_LARGE_MOVE_KEYWORDS = (
    "dividend",
    "bonus",
    "right share",
    "rights issue",
    "stock split",
    "merger",
    "acquisition",
    "amalgamation",
    "financial results",
    "material information",
    "buyback",
)


def _safe_float(raw: Any) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    cleaned = re.sub(r"[^0-9.\-]", "", str(raw).replace(",", ""))
    if not cleaned or cleaned in ("-", "."):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _safe_int(raw: Any) -> int | None:
    val = _safe_float(raw)
    return int(val) if val is not None else None


class PSXPortalScraper:
    """Official PSX market data, KMI constituent lists, announcements, and EOD history."""

    def __init__(
        self,
        http_client: ResilientHttpClient,
        quote_ttl_minutes: int = 15,
        kmi_ttl_minutes: int = 1440,
        announcements_ttl_minutes: int = 60,
    ) -> None:
        self.http = http_client
        self.quote_ttl = quote_ttl_minutes
        self.kmi_ttl = kmi_ttl_minutes
        self.announcements_ttl = announcements_ttl_minutes

    def fetch_quote(self, ticker: str) -> StockQuote | None:
        """Fetch latest quote via psxdata first, falling back to dps.psx.com.pk."""
        symbol = ticker.upper().strip()
        quote = self._fetch_quote_psxdata(symbol)
        if quote is not None:
            return quote
        return self._fetch_quote_dps(symbol)

    def _fetch_quote_psxdata(self, symbol: str) -> StockQuote | None:
        try:
            import psxdata  # type: ignore
        except ImportError:
            return None

        try:
            raw = psxdata.quote(symbol)
            if isinstance(raw, dict) and raw:
                price = _safe_float(
                    raw.get("current") or raw.get("close") or raw.get("ldcp") or raw.get("price")
                )
                if price and price > 0:
                    return StockQuote(
                        ticker=symbol,
                        source="psxdata",
                        price=price,
                        open_price=_safe_float(raw.get("open")),
                        high=_safe_float(raw.get("high")),
                        low=_safe_float(raw.get("low")),
                        prev_close=_safe_float(raw.get("ldcp") or raw.get("prev_close")),
                        volume=_safe_int(raw.get("volume")),
                        market_cap_pkr=_safe_float(raw.get("market_cap")),
                        week_52_high=_safe_float(raw.get("week_52_high") or raw.get("high_52w")),
                        week_52_low=_safe_float(raw.get("week_52_low") or raw.get("low_52w")),
                        sector=str(raw.get("sector") or "").strip() or None,
                        timestamp=now_pkt(),
                    )
        except Exception as exc:
            logger.debug("psxdata.quote(%s) failed: %s", symbol, exc)
        return None

    def _fetch_quote_dps(self, symbol: str) -> StockQuote | None:
        """Fetch company page + EOD timeseries from dps.psx.com.pk."""
        price: float | None = None
        prev_close: float | None = None
        open_price: float | None = None
        high: float | None = None
        low: float | None = None
        volume: int | None = None
        week_52_high: float | None = None
        week_52_low: float | None = None
        market_cap: float | None = None
        sector: str | None = None
        quote_ts: datetime | None = None

        # 1) Try EOD timeseries JSON for latest close/prev_close/52W range
        try:
            payload = self.http.get_json(
                f"{_DPS_BASE}/timeseries/eod/{symbol}",
                cache_ttl_minutes=self.quote_ttl,
            )
            records = payload.get("data", []) if isinstance(payload, dict) else []
            if records:
                # PSX timeseries records: [timestamp_sec, close, volume, open?] or dicts
                parsed_bars = self._parse_eod_records(records)
                if parsed_bars:
                    latest = parsed_bars[-1]
                    price = latest.close
                    open_price = latest.open_price
                    high = latest.high
                    low = latest.low
                    volume = latest.volume
                    quote_ts = datetime.combine(latest.trade_date, datetime.min.time(), tzinfo=PKT)
                    if len(parsed_bars) >= 2:
                        prev_close = parsed_bars[-2].close
                    trailing_year = parsed_bars[-252:]
                    week_52_high = max(b.high for b in trailing_year)
                    week_52_low = min(b.low for b in trailing_year)
        except Exception as exc:
            logger.debug("dps timeseries EOD failed for %s: %s", symbol, exc)

        # 2) Enrich from dps.psx.com.pk/company/{symbol}
        try:
            html = self.http.get_text(
                f"{_DPS_BASE}/company/{symbol}",
                cache_ttl_minutes=self.quote_ttl,
            )
            soup = BeautifulSoup(html, "lxml")
            parsed = self._parse_company_html(soup)
            price = parsed.get("price") or price
            prev_close = parsed.get("prev_close") or prev_close
            open_price = parsed.get("open_price") or open_price
            high = parsed.get("high") or high
            low = parsed.get("low") or low
            volume = parsed.get("volume") or volume
            week_52_high = parsed.get("week_52_high") or week_52_high
            week_52_low = parsed.get("week_52_low") or week_52_low
            market_cap = parsed.get("market_cap") or market_cap
            sector = parsed.get("sector") or sector
            if price and quote_ts is None:
                quote_ts = now_pkt()
        except Exception as exc:
            logger.debug("dps company HTML failed for %s: %s", symbol, exc)

        if price is None or price <= 0:
            return None

        return StockQuote(
            ticker=symbol,
            source="dps.psx.com.pk",
            price=price,
            open_price=open_price,
            high=high,
            low=low,
            prev_close=prev_close,
            volume=volume,
            market_cap_pkr=market_cap,
            week_52_high=week_52_high,
            week_52_low=week_52_low,
            sector=sector,
            timestamp=quote_ts or now_pkt(),
        )

    def fetch_historical_bars(self, ticker: str, days: int = 260) -> list[PriceBar]:
        """Fetch historical daily OHLCV bars from psxdata or dps.psx.com.pk."""
        symbol = ticker.upper().strip()
        try:
            import psxdata  # type: ignore

            df = psxdata.stocks(symbol)
            if df is not None and not df.empty:
                bars: list[PriceBar] = []
                for idx, row in df.tail(days).iterrows():
                    trade_dt = idx.date() if hasattr(idx, "date") else date.fromisoformat(str(idx)[:10])
                    close = _safe_float(row.get("Close") or row.get("close"))
                    if close is None:
                        continue
                    bars.append(
                        PriceBar(
                            trade_date=trade_dt,
                            open_price=_safe_float(row.get("Open") or row.get("open")) or close,
                            high=_safe_float(row.get("High") or row.get("high")) or close,
                            low=_safe_float(row.get("Low") or row.get("low")) or close,
                            close=close,
                            volume=_safe_int(row.get("Volume") or row.get("volume")) or 0,
                        )
                    )
                if bars:
                    return bars
        except Exception as exc:
            logger.debug("psxdata.stocks(%s) fallback to dps JSON: %s", symbol, exc)

        try:
            payload = self.http.get_json(
                f"{_DPS_BASE}/timeseries/eod/{symbol}",
                cache_ttl_minutes=self.quote_ttl,
            )
            records = payload.get("data", []) if isinstance(payload, dict) else []
            return self._parse_eod_records(records)[-days:]
        except Exception as exc:
            logger.debug("dps historical EOD failed for %s: %s", symbol, exc)
            return []

    def fetch_kmi_constituents(self) -> tuple[set[str], set[str]]:
        """Return (kmi_all_share_tickers, kmi_30_tickers) from PSX portals."""
        kmi_all = self._scrape_index_constituents("KMIALLSHR")
        kmi_30 = self._scrape_index_constituents("KMI30")
        # Every KMI-30 member is part of the broader KMI All Share Islamic universe
        if kmi_30 and not kmi_all:
            kmi_all = set(kmi_30)
        return kmi_all, kmi_30

    def _scrape_index_constituents(self, index_code: str) -> set[str]:
        tickers: set[str] = set()
        # 1) Try psxdata.indices if available
        try:
            import psxdata  # type: ignore

            data = psxdata.indices(index_code)
            if data is not None:
                if hasattr(data, "empty") and not data.empty:
                    for col in ("SYMBOL", "Symbol", "symbol", "TICKER", "Ticker"):
                        if col in data.columns:
                            tickers.update(str(v).strip().upper() for v in data[col].dropna())
                elif isinstance(data, (list, set, tuple)):
                    tickers.update(str(v).strip().upper() for v in data)
            if tickers:
                return tickers
        except Exception as exc:
            logger.debug("psxdata.indices(%s) fallback: %s", index_code, exc)

        # 2) Scrape dps.psx.com.pk/indices and psx.com.pk
        urls = [
            f"{_DPS_BASE}/indices/{index_code}",
            f"{_DPS_BASE}/indices",
            f"{_PSX_BASE}/psx/product-and-services/indices/{index_code.lower()}",
        ]
        for url in urls:
            try:
                html = self.http.get_text(url, cache_ttl_minutes=self.kmi_ttl)
                soup = BeautifulSoup(html, "lxml")
                for link in soup.select("a[href*='/company/']"):
                    href = str(link.get("href", ""))
                    match = re.search(r"/company/([A-Z0-9\-]+)", href, re.IGNORECASE)
                    if match:
                        tickers.add(match.group(1).upper())
                if tickers:
                    return tickers
            except Exception as exc:
                logger.debug("Index scrape failed on %s: %s", url, exc)
        return tickers

    def fetch_announcements(self, ticker: str | None = None) -> list[CorporateAnnouncement]:
        """Scrape corporate announcements, book closures, and KMI notices from dps.psx.com.pk."""
        url = f"{_DPS_BASE}/company/{ticker.upper()}" if ticker else f"{_DPS_BASE}/announcements"
        announcements: list[CorporateAnnouncement] = []
        try:
            html = self.http.get_text(url, cache_ttl_minutes=self.announcements_ttl)
            soup = BeautifulSoup(html, "lxml")
            for row in soup.select("table tbody tr"):
                cells = [c.get_text(" ", strip=True) for c in row.find_all("td")]
                if len(cells) < 2:
                    continue
                row_text = " | ".join(cells)
                sym = (ticker or "").upper()
                if not sym:
                    match = re.search(r"\b([A-Z]{2,8})\b", cells[0])
                    sym = match.group(1) if match else ""
                if not sym:
                    continue
                title = max(cells, key=len)
                lower = title.lower()
                is_kmi = "kmi" in lower or "shariah" in lower or "recomposition" in lower
                explains_move = any(k in lower for k in _LARGE_MOVE_KEYWORDS)
                div_match = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:cash\s*)?dividend", lower)
                bonus_match = re.search(r"(\d+(?:\.\d+)?)\s*%\s*bonus", lower)
                announcements.append(
                    CorporateAnnouncement(
                        ticker=sym,
                        title=title,
                        announced_at=now_pkt(),
                        category="KMI_NOTICE" if is_kmi else "CORPORATE_ACTION" if explains_move else "GENERAL",
                        dividend_pct=float(div_match.group(1)) if div_match else None,
                        bonus_pct=float(bonus_match.group(1)) if bonus_match else None,
                        is_kmi_notice=is_kmi,
                        explains_large_move=explains_move,
                    )
                )
        except Exception as exc:
            logger.debug("Announcements scrape failed for %s: %s", url, exc)
        return announcements

    def fetch_fundamentals_fallback(self, ticker: str) -> FinancialMetrics | None:
        """Extract basic valuation/sector metrics from dps.psx.com.pk/company/{ticker}."""
        symbol = ticker.upper().strip()
        try:
            html = self.http.get_text(f"{_DPS_BASE}/company/{symbol}", cache_ttl_minutes=self.kmi_ttl)
            soup = BeautifulSoup(html, "lxml")
            parsed = self._parse_company_html(soup)
            if not parsed:
                return None
            return FinancialMetrics(
                ticker=symbol,
                source="dps.psx.com.pk",
                pe_ratio=_safe_float(parsed.get("pe_ratio")),
                sector=str(parsed.get("sector") or ""),
            )
        except Exception as exc:
            logger.debug("DPS fundamentals fallback failed for %s: %s", symbol, exc)
            return None

    @staticmethod
    def _parse_eod_records(records: list[Any]) -> list[PriceBar]:
        bars: list[PriceBar] = []
        for rec in records:
            if isinstance(rec, (list, tuple)) and len(rec) >= 3:
                ts_val = _safe_float(rec[0])
                close = _safe_float(rec[1])
                vol = _safe_int(rec[2]) or 0
                if ts_val is None or close is None:
                    continue
                # Timestamp may be seconds or milliseconds
                ts_sec = ts_val / 1000.0 if ts_val > 1e11 else ts_val
                trade_dt = datetime.fromtimestamp(ts_sec, tz=PKT).date()
                open_p = _safe_float(rec[3]) if len(rec) > 3 else close
                high_p = _safe_float(rec[4]) if len(rec) > 4 else max(close, open_p or close)
                low_p = _safe_float(rec[5]) if len(rec) > 5 else min(close, open_p or close)
                bars.append(
                    PriceBar(
                        trade_date=trade_dt,
                        open_price=open_p or close,
                        high=high_p or close,
                        low=low_p or close,
                        close=close,
                        volume=vol,
                    )
                )
            elif isinstance(rec, dict):
                close = _safe_float(rec.get("close") or rec.get("c"))
                if close is None:
                    continue
                raw_dt = str(rec.get("date") or rec.get("t") or "")[:10]
                try:
                    trade_dt = date.fromisoformat(raw_dt)
                except ValueError:
                    continue
                bars.append(
                    PriceBar(
                        trade_date=trade_dt,
                        open_price=_safe_float(rec.get("open") or rec.get("o")) or close,
                        high=_safe_float(rec.get("high") or rec.get("h")) or close,
                        low=_safe_float(rec.get("low") or rec.get("l")) or close,
                        close=close,
                        volume=_safe_int(rec.get("volume") or rec.get("v")) or 0,
                    )
                )
        bars.sort(key=lambda b: b.trade_date)
        return bars

    @staticmethod
    def _parse_company_html(soup: BeautifulSoup) -> dict[str, Any]:
        result: dict[str, Any] = {}
        price_el = soup.select_one(".quote__close, .quote__price, [data-quote-price]")
        if price_el:
            result["price"] = _safe_float(price_el.get_text(strip=True))

        sector_el = soup.select_one(".quote__sector, .company__sector")
        if sector_el:
            result["sector"] = sector_el.get_text(" ", strip=True)

        # Scan key-value stat items commonly used in dps.psx.com.pk stats grids
        for item in soup.select(".stats_item, .company__stat, tr"):
            text = item.get_text(" | ", strip=True)
            lower = text.lower()
            nums = re.findall(r"[\d,]+(?:\.\d+)?", text)
            if not nums:
                continue
            if "52-week" in lower or "52 week" in lower:
                if len(nums) >= 2:
                    v1, v2 = _safe_float(nums[0]), _safe_float(nums[1])
                    if v1 is not None and v2 is not None:
                        result["week_52_low"] = min(v1, v2)
                        result["week_52_high"] = max(v1, v2)
            elif "ldcp" in lower or "prev" in lower:
                result["prev_close"] = _safe_float(nums[-1])
            elif "open" in lower:
                result["open_price"] = _safe_float(nums[-1])
            elif "volume" in lower:
                result["volume"] = _safe_int(nums[-1])
            elif "market cap" in lower:
                result["market_cap"] = _safe_float(nums[-1])
            elif "p/e" in lower or "pe ratio" in lower:
                result["pe_ratio"] = _safe_float(nums[-1])
        return result
