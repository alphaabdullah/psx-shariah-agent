"""CLI entry point for the PSX Shariah Long-Term Investment & Screening Agent."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml

from core.agent import PSXInvestmentAgent
from core.market_calendar import now_pkt
from core.models import (
    CorporateAnnouncement,
    FinancialMetrics,
    PriceBar,
    RunMode,
    RunSummary,
    StockQuote,
)
from storage.google_sheets import GoogleSheetsLedger, InMemoryLedger, LedgerProtocol


def load_config(config_path: str | Path) -> dict[str, Any]:
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return data


def configure_logging(log_dir: str, level_name: str = "INFO") -> None:
    Path(log_dir).mkdir(parents=True, exist_ok=True)
    level = getattr(logging, level_name.upper(), logging.INFO)
    log_file = Path(log_dir) / "psx_agent.log"
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_file, encoding="utf-8"),
        ],
    )


class _DryRunPSXScraper:
    """Deterministic offline PSX scraper used for --mode test."""

    def __init__(self, watchlist: list[dict[str, str]]) -> None:
        self._tickers = {w["ticker"].upper() for w in watchlist}
        self._sectors = {w["ticker"].upper(): w.get("sector", "Other") for w in watchlist}

    def fetch_kmi_constituents(self) -> tuple[set[str], set[str]]:
        return set(self._tickers), set(list(self._tickers)[:15])

    def fetch_announcements(self, ticker: str | None = None) -> list[CorporateAnnouncement]:
        return [
            CorporateAnnouncement(
                ticker="EFERT",
                title="EFERT: 40% Interim Cash Dividend & Book Closure Notice",
                announced_at=now_pkt(),
                category="CORPORATE_ACTION",
                ex_date=now_pkt().date() + timedelta(days=5),
                dividend_pct=40.0,
                explains_large_move=True,
            )
        ]

    def fetch_quote(self, ticker: str) -> StockQuote | None:
        sym = ticker.upper()
        base_prices = {"EFERT": 160.0, "LUCK": 820.0, "SYS": 430.0, "FFC": 240.0, "OGDC": 165.0}
        price = base_prices.get(sym, 120.0)
        return StockQuote(
            ticker=sym,
            source="dps.psx.com.pk(dry-run)",
            price=price,
            prev_close=round(price * 0.99, 2),
            week_52_high=round(price * 1.18, 2),
            week_52_low=round(price * 0.78, 2),
            volume=450000,
            sector=self._sectors.get(sym, "Other"),
            timestamp=now_pkt(),
        )

    def fetch_historical_bars(self, ticker: str, days: int = 90) -> list[PriceBar]:
        today = now_pkt().date()
        base = 150.0 if ticker.upper() != "KMI30" else 110000.0
        bars: list[PriceBar] = []
        for idx in range(days):
            d = today - timedelta(days=days - idx)
            close = round(base * (1.0 + 0.0008 * idx), 2)
            bars.append(
                PriceBar(
                    trade_date=d,
                    open_price=close,
                    high=round(close * 1.01, 2),
                    low=round(close * 0.99, 2),
                    close=close,
                    volume=250000,
                )
            )
        return bars

    def fetch_fundamentals_fallback(self, ticker: str) -> FinancialMetrics | None:
        return None


class _DryRunSecondaryScraper:
    """Deterministic secondary scraper providing cross-check quotes and Shariah ratios."""

    def __init__(self, source_name: str, watchlist: list[dict[str, str]]) -> None:
        self.source_name = source_name
        self._sectors = {w["ticker"].upper(): w.get("sector", "Other") for w in watchlist}

    def fetch_quote(self, ticker: str) -> StockQuote | None:
        sym = ticker.upper()
        base_prices = {"EFERT": 160.4, "LUCK": 821.5, "SYS": 431.0, "FFC": 240.5, "OGDC": 165.2}
        price = base_prices.get(sym, 120.3)
        return StockQuote(
            ticker=sym,
            source=f"{self.source_name}(dry-run)",
            price=price,
            timestamp=now_pkt(),
        )

    def fetch_fundamentals(self, ticker: str) -> FinancialMetrics | None:
        return self.fetch_shariah_and_fundamentals(ticker)

    def fetch_shariah_and_fundamentals(self, ticker: str) -> FinancialMetrics | None:
        sym = ticker.upper()
        return FinancialMetrics(
            ticker=sym,
            source=self.source_name,
            pe_ratio=7.2 if sym in ("EFERT", "LUCK", "OGDC") else 11.5,
            historical_5y_pe=9.8 if sym in ("EFERT", "LUCK", "OGDC") else 11.0,
            pb_ratio=1.6,
            roe_pct=22.0,
            eps_growth_3y_pct=14.0,
            eps_growth_5y_pct=16.0,
            dividend_yield_pct=8.5,
            dividend_payout_years=5,
            debt_to_assets_pct=18.5,
            non_compliant_investments_pct=6.0,
            non_compliant_income_pct=1.2,
            illiquid_assets_pct=62.0,
            net_liquid_assets_per_share=25.0,
            sector=self._sectors.get(sym, "Other"),
        )


def format_summary_text(summary: RunSummary) -> str:
    lines = [
        f"=== PSX Shariah Agent Summary ({summary.run_type.value}) ===",
        f"Timestamp (PKT) : {summary.timestamp_pkt}",
        f"Market Open Day : {summary.market_open_day}",
        f"Agent Status    : {summary.agent_status.value}",
        f"Aborted         : {summary.aborted}",
    ]
    if summary.abort_reason:
        lines.append(f"Reason          : {summary.abort_reason}")
    if summary.metadata:
        lines.append(
            f"Portfolio Value : PKR {summary.metadata.get('portfolio_value_pkr', 0):,.2f} "
            f"(Peak: PKR {summary.metadata.get('all_time_peak_pkr', 0):,.2f}, "
            f"Drawdown: {summary.metadata.get('drawdown_pct', 0):.2f}%)"
        )
        lines.append(
            f"Charity Due     : PKR {summary.metadata.get('charity_due_pkr', 0):,.2f}"
        )
    if summary.integrity_warnings:
        lines.append(f"Data Warnings   : {len(summary.integrity_warnings)}")
        for w in summary.integrity_warnings:
            lines.append(f"  - [DATA_INTEGRITY_WARNING] {w.ticker}: {'; '.join(w.reasons)}")
    if summary.recommendations:
        lines.append(f"Recommendations ({len(summary.recommendations)}):")
        for r in summary.recommendations:
            lines.append(
                f"  - [{r.action.value}] {r.ticker} | Alloc: PKR {r.suggested_allocation_pkr:,.2f} | "
                f"Zone: {r.target_entry_zone} | Shariah: {r.shariah_verified} | {r.rationale}"
            )
    if summary.weekly_digest:
        d = summary.weekly_digest
        lines.append(
            f"Weekly Digest ({d.week_ending_date}): KMI-30 {d.kmi30_weekly_change_pct:+.2f}%, "
            f"Portfolio {d.portfolio_weekly_change_pct:+.2f}%, "
            f"4W: {d.trend_4w_direction}, 12W: {d.trend_12w_direction}"
        )
    return "\n".join(lines)


def build_agent(
    config: dict[str, Any],
    mode: RunMode,
    use_live_in_test: bool = False,
    use_sheets_in_test: bool = False,
) -> PSXInvestmentAgent:
    sheets_cfg = config.get("google_sheets", {})
    ledger: LedgerProtocol
    if mode == RunMode.TEST and not use_sheets_in_test:
        ledger = InMemoryLedger()
    else:
        ledger = GoogleSheetsLedger(
            credentials_path=str(sheets_cfg.get("credentials_path", "credentials/service_account.json")),
            sheet_name=str(sheets_cfg.get("sheet_name", "PSX_Shariah_LongTerm_Ledger")),
            sheet_id=str(sheets_cfg.get("sheet_id", "")),
        )

    if mode == RunMode.TEST and not use_live_in_test:
        watchlist = config.get("watchlist", [])
        # An offline dry run must give the same answer every time, so it uses the built-in
        # fixtures only and ignores whatever you have imported on the website. Add --live-scrape
        # to exercise the real path, including the KMI notice in web/data.
        config = {**config, "documents": {**config.get("documents", {}), "prefer_uploaded_kmi_notice": False}}
        return PSXInvestmentAgent(
            config=config,
            ledger=ledger,
            psx_scraper=_DryRunPSXScraper(watchlist),  # type: ignore[arg-type]
            scs_scraper=_DryRunSecondaryScraper("scstrade.com", watchlist),  # type: ignore[arg-type]
            sarmaaya_scraper=_DryRunSecondaryScraper("investify.pk", watchlist),  # type: ignore[arg-type]
        )

    return PSXInvestmentAgent(config=config, ledger=ledger)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="PSX Shariah Long-Term AI Investment & Screening Agent (Recommendation-Only Mode)"
    )
    parser.add_argument(
        "--mode",
        required=True,
        choices=[m.value for m in RunMode],
        help="Execution mode: open (09:35 PKT), close (16:45 PKT), weekly (Sat 10:00 PKT), or test.",
    )
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="Path to config.yaml (default: config.yaml).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force execution even on weekends/holidays.",
    )
    parser.add_argument(
        "--live-scrape",
        action="store_true",
        help="In --mode test, hit live PSX portals instead of deterministic offline fixtures.",
    )
    parser.add_argument(
        "--use-sheets",
        action="store_true",
        help="In --mode test, read/write the real Google Sheet instead of InMemoryLedger.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = load_config(args.config)
    app_cfg = config.get("app", {})
    log_dir = str(app_cfg.get("log_dir", "logs"))
    configure_logging(log_dir, str(app_cfg.get("log_level", "INFO")))

    mode = RunMode(args.mode)
    agent = build_agent(
        config=config,
        mode=mode,
        use_live_in_test=args.live_scrape,
        use_sheets_in_test=args.use_sheets,
    )
    summary = agent.run(mode=mode, force=args.force)

    report = format_summary_text(summary)
    print(report)

    summary_path = Path(log_dir) / "last_summary.json"
    summary_path.write_text(
        json.dumps(
            {
                "run_type": summary.run_type.value,
                "timestamp_pkt": summary.timestamp_pkt,
                "market_open_day": summary.market_open_day,
                "aborted": summary.aborted,
                "abort_reason": summary.abort_reason,
                "agent_status": summary.agent_status.value,
                "recommendations": [
                    {
                        "action": r.action.value,
                        "ticker": r.ticker,
                        "allocation_pkr": r.suggested_allocation_pkr,
                        "target_entry_zone": r.target_entry_zone,
                        "shariah_verified": r.shariah_verified,
                        "rationale": r.rationale,
                    }
                    for r in summary.recommendations
                ],
                "metadata": summary.metadata,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return 1 if summary.aborted else 0


if __name__ == "__main__":
    raise SystemExit(main())
