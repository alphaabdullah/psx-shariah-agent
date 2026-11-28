"""Core Goal -> Decide -> Act -> Remember orchestrator for the PSX Shariah Agent."""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

from core.market_calendar import PSXMarketCalendar, now_pkt
from core.models import (
    AgentStatus,
    CorporateAnnouncement,
    DailyLogEntry,
    FinancialMetrics,
    PortfolioState,
    PriceBar,
    RunMode,
    RunSummary,
    RunType,
    ShariahResult,
    StockQuote,
    ValidationResult,
    WatchlistEntry,
    WatchlistEvaluation,
)
from portfolio.circuit_breaker import CircuitBreaker
from portfolio.purification import DividendPurifier
from portfolio.rule_engine import RuleEngine
from screener.fundamental_scorer import FundamentalScorer
from screener.shariah_filter import ShariahComplianceEngine
from screener.trend_analyzer import TrendAnalyzer
from scrapers.base import ResilientHttpClient
from scrapers.psx_portal import PSXPortalScraper
from scrapers.sarmaaya_investify import SarmaayaInvestifyScraper
from scrapers.scs_scraper import SCSTradeScraper
from scrapers.validator import DataIntegrityValidator
from storage.google_sheets import LedgerProtocol, SheetStorageError

logger = logging.getLogger(__name__)


def _merge_metrics(
    ticker: str,
    sector: str,
    primary: FinancialMetrics | None,
    secondary: FinancialMetrics | None,
    fallback: FinancialMetrics | None,
) -> FinancialMetrics:
    """Combine financial metrics cleanly across Sarmaaya/Investify, SCS, and DPS."""
    merged = FinancialMetrics(ticker=ticker, source="merged", sector=sector)
    candidates = [m for m in (primary, secondary, fallback) if m is not None]
    for field_name in (
        "pe_ratio",
        "historical_5y_pe",
        "pb_ratio",
        "roe_pct",
        "eps_growth_3y_pct",
        "eps_growth_5y_pct",
        "dividend_yield_pct",
        "total_assets",
        "interest_bearing_debt",
        "non_compliant_investments",
        "illiquid_assets",
        "net_liquid_assets_per_share",
        "total_revenue",
        "non_compliant_income",
        "debt_to_assets_pct",
        "non_compliant_investments_pct",
        "non_compliant_income_pct",
        "illiquid_assets_pct",
    ):
        for cand in candidates:
            val = getattr(cand, field_name)
            if val is not None:
                setattr(merged, field_name, val)
                break
    for cand in candidates:
        if cand.dividend_payout_years:
            merged.dividend_payout_years = cand.dividend_payout_years
            break
    for cand in candidates:
        if cand.consecutive_negative_quarters:
            merged.consecutive_negative_quarters = cand.consecutive_negative_quarters
            break
    for cand in candidates:
        if cand.business_description:
            merged.business_description = cand.business_description
            break
    merged.compute_ratios()
    return merged


class PSXInvestmentAgent:
    """Executes the 5-step Goal -> Decide -> Act -> Remember loop."""

    def __init__(
        self,
        config: dict[str, Any],
        ledger: LedgerProtocol,
        psx_scraper: PSXPortalScraper | None = None,
        scs_scraper: SCSTradeScraper | None = None,
        sarmaaya_scraper: SarmaayaInvestifyScraper | None = None,
    ) -> None:
        self.config = config
        self.ledger = ledger

        cal_cfg = config.get("market_calendar", {})
        self.calendar = PSXMarketCalendar(
            holidays=cal_cfg.get("holidays", []),
            trading_days=cal_cfg.get("trading_days", [0, 1, 2, 3, 4]),
            weekly_digest_day=int(cal_cfg.get("weekly_digest_day", 5)),
        )

        scrape_cfg = config.get("scraping", {})
        ttl_cfg = scrape_cfg.get("cache_ttl_minutes", {})
        if psx_scraper is None or scs_scraper is None or sarmaaya_scraper is None:
            http_client = ResilientHttpClient(
                cache_dir=scrape_cfg.get("cache_dir", ".cache/market_data"),
                timeout_seconds=int(scrape_cfg.get("request_timeout_seconds", 20)),
                max_retries=int(scrape_cfg.get("max_retries", 3)),
                retry_backoff_seconds=float(scrape_cfg.get("retry_backoff_seconds", 1.5)),
                min_request_interval_seconds=float(
                    scrape_cfg.get("min_request_interval_seconds", 0.75)
                ),
                use_playwright_fallback=bool(scrape_cfg.get("use_playwright_fallback", True)),
                playwright_headless=bool(scrape_cfg.get("playwright_headless", True)),
            )
            self.psx = psx_scraper or PSXPortalScraper(
                http_client,
                quote_ttl_minutes=int(ttl_cfg.get("quote", 15)),
                kmi_ttl_minutes=int(ttl_cfg.get("kmi_constituents", 1440)),
                announcements_ttl_minutes=int(ttl_cfg.get("announcements", 60)),
            )
            self.scs = scs_scraper or SCSTradeScraper(
                http_client,
                quote_ttl_minutes=int(ttl_cfg.get("quote", 15)),
                fundamentals_ttl_minutes=int(ttl_cfg.get("fundamentals", 720)),
            )
            self.sarmaaya = sarmaaya_scraper or SarmaayaInvestifyScraper(
                http_client,
                quote_ttl_minutes=int(ttl_cfg.get("quote", 15)),
                fundamentals_ttl_minutes=int(ttl_cfg.get("fundamentals", 720)),
            )
        else:
            self.psx = psx_scraper
            self.scs = scs_scraper
            self.sarmaaya = sarmaaya_scraper

        di_cfg = config.get("data_integrity", {})
        self.validator = DataIntegrityValidator(
            max_price_discrepancy_pct=float(di_cfg.get("max_price_discrepancy_pct", 1.5)),
            max_unverified_daily_move_pct=float(
                di_cfg.get("max_unverified_daily_move_pct", 20.0)
            ),
            max_quote_age_hours=int(di_cfg.get("max_quote_age_hours", 72)),
        )
        self.shariah_engine = ShariahComplianceEngine(config.get("shariah", {}))
        strat_cfg = config.get("strategy", {})
        self.scorer = FundamentalScorer(strat_cfg)
        self.rule_engine = RuleEngine(strat_cfg)
        self.circuit_breaker = CircuitBreaker(
            float(strat_cfg.get("portfolio_drawdown_circuit_breaker_pct", 25.0))
        )
        self.purifier = DividendPurifier()
        self.trend_analyzer = TrendAnalyzer()

        self.watchlist: list[WatchlistEntry] = [
            WatchlistEntry(
                ticker=str(item["ticker"]).upper().strip(),
                name=str(item.get("name", item["ticker"])).strip(),
                sector=str(item.get("sector", "Other")).strip(),
            )
            for item in config.get("watchlist", [])
        ]

    @staticmethod
    def _run_type_for_mode(mode: RunMode) -> RunType:
        return {
            RunMode.OPEN: RunType.MARKET_OPEN,
            RunMode.CLOSE: RunType.MARKET_CLOSE,
            RunMode.WEEKLY: RunType.WEEKLY_TREND,
            RunMode.TEST: RunType.DRY_RUN_TEST,
        }[mode]

    def run(
        self,
        mode: RunMode,
        run_dt: datetime | None = None,
        force: bool = False,
    ) -> RunSummary:
        """Execute the full Goal -> Decide -> Act -> Remember cycle."""
        current_dt = run_dt or now_pkt()
        today = current_dt.date()
        ts_str = current_dt.strftime("%Y-%m-%d %H:%M:%S PKT")
        run_type = self._run_type_for_mode(mode)

        # Step 1: Check Schedule & Market Calendar
        if mode in (RunMode.OPEN, RunMode.CLOSE):
            is_open_day, cal_reason = self.calendar.is_trading_day(today)
            if not is_open_day and not force:
                logger.info("Skipping %s run: %s", mode.value, cal_reason)
                return RunSummary(
                    run_type=run_type,
                    timestamp_pkt=ts_str,
                    market_open_day=False,
                    aborted=False,
                    abort_reason=cal_reason,
                )
        elif mode == RunMode.WEEKLY and not force:
            if not self.calendar.is_weekly_digest_day(today):
                msg = f"{today.isoformat()} is not the configured weekly digest day (Saturday)."
                logger.info("Skipping weekly run: %s", msg)
                return RunSummary(
                    run_type=run_type,
                    timestamp_pkt=ts_str,
                    market_open_day=False,
                    aborted=False,
                    abort_reason=msg,
                )

        # Step 2: Read Memory (Google Sheets) — abort immediately if unreadable
        try:
            state = self.ledger.read_portfolio_state()
        except SheetStorageError as exc:
            logger.error("ABORTING RUN — Google Sheets read failure: %s", exc)
            return RunSummary(
                run_type=run_type,
                timestamp_pkt=ts_str,
                market_open_day=True,
                aborted=True,
                abort_reason=str(exc),
            )

        # Step 3: Scrape & Cross-Validate Market Data
        kmi_all, kmi_30 = self.psx.fetch_kmi_constituents()
        announcements = self.psx.fetch_announcements()

        watchlist_map = {w.ticker: w for w in self.watchlist}
        all_tickers: list[str] = list(watchlist_map.keys())
        for h in state.holdings:
            if h.ticker.upper() not in watchlist_map:
                all_tickers.append(h.ticker.upper())

        validations: dict[str, ValidationResult] = {}
        metrics_map: dict[str, FinancialMetrics] = {}
        shariah_results: dict[str, ShariahResult] = {}
        evaluations: list[WatchlistEvaluation] = []
        integrity_warnings: list[ValidationResult] = []
        quotes_by_ticker: dict[str, StockQuote] = {}

        for ticker in all_tickers:
            q_psx = self.psx.fetch_quote(ticker)
            q_scs = self.scs.fetch_quote(ticker)
            q_sar = self.sarmaaya.fetch_quote(ticker)
            quotes = [q for q in (q_psx, q_scs, q_sar) if q is not None]

            val = self.validator.validate_ticker(
                ticker=ticker,
                quotes=quotes,
                announcements=announcements,
                reference_time=current_dt,
            )
            validations[ticker] = val
            if not val.passed:
                integrity_warnings.append(val)

            # Use consensus price (or fallback to best available quote) for valuation display
            best_quote = q_psx or q_scs or q_sar
            consensus_price = val.consensus_price or (best_quote.price if best_quote else 0.0)
            if best_quote is not None:
                best_quote.price = consensus_price
                quotes_by_ticker[ticker] = best_quote

            m_sar = self.sarmaaya.fetch_shariah_and_fundamentals(ticker)
            m_scs = self.scs.fetch_fundamentals(ticker)
            m_dps = self.psx.fetch_fundamentals_fallback(ticker)
            entry = watchlist_map.get(
                ticker,
                WatchlistEntry(ticker=ticker, name=ticker, sector=(best_quote.sector if best_quote and best_quote.sector else "")),
            )
            merged_metrics = _merge_metrics(ticker, entry.sector, m_sar, m_scs, m_dps)
            metrics_map[ticker] = merged_metrics

            sh_res = self.shariah_engine.evaluate(
                ticker=ticker,
                metrics=merged_metrics,
                current_price=consensus_price,
                kmi_all_share_tickers=kmi_all,
                kmi_30_tickers=kmi_30,
                sector_override=entry.sector,
            )
            shariah_results[ticker] = sh_res

            if ticker in watchlist_map and best_quote is not None and consensus_price > 0:
                evaluations.append(
                    self.scorer.evaluate_stock(entry, best_quote, merged_metrics, sh_res)
                )

        # Step 4: Evaluate Rules, Holdings Valuation, Purification & Circuit Breaker
        total_equity_mv = 0.0
        total_invested = 0.0
        total_dividends = 0.0
        for h in state.holdings:
            sym = h.ticker.upper()
            if sym in quotes_by_ticker and validations[sym].passed:
                h.current_price = quotes_by_ticker[sym].price
            h.market_value_pkr = round(h.shares_held * h.current_price, 2)
            cost_basis = h.shares_held * h.avg_buy_price
            h.unrealized_pnl_pkr = round(h.market_value_pkr - cost_basis, 2)
            h.unrealized_pnl_pct = (
                round((h.unrealized_pnl_pkr / cost_basis) * 100.0, 2) if cost_basis > 0 else 0.0
            )
            if sym in shariah_results:
                h.shariah_status = shariah_results[sym].status
            total_equity_mv += h.market_value_pkr
            total_invested += cost_basis
            total_dividends += h.dividends_received_pkr

        total_portfolio_value = round(total_equity_mv + state.available_cash_pkr, 2)
        for h in state.holdings:
            h.weight_pct = (
                round((h.market_value_pkr / total_portfolio_value) * 100.0, 2)
                if total_portfolio_value > 0
                else 0.0
            )

        total_charity = self.purifier.refresh_holdings_purification(state.holdings, shariah_results)
        cb_result = self.circuit_breaker.evaluate(state, total_portfolio_value)

        review_due = self.scorer.is_watchlist_review_due(state.last_watchlist_review_date, today)
        updated_review_date = (
            today.isoformat() if (review_due or mode == RunMode.TEST) else state.last_watchlist_review_date
        )

        updated_state = PortfolioState(
            agent_status=cb_result.new_status,
            last_run_timestamp=ts_str,
            run_type=run_type.value,
            total_invested_pkr=round(total_invested, 2),
            current_portfolio_value_pkr=total_portfolio_value,
            all_time_peak_value_pkr=cb_result.updated_peak_pkr,
            current_drawdown_pct=cb_result.drawdown_pct,
            available_cash_pkr=round(state.available_cash_pkr, 2),
            total_dividends_received_pkr=round(max(state.total_dividends_received_pkr, total_dividends), 2),
            total_purification_charity_due_pkr=total_charity,
            last_watchlist_review_date=updated_review_date,
            holdings=state.holdings,
        )

        recommendations = []
        weekly_digest = None
        if mode in (RunMode.OPEN, RunMode.CLOSE, RunMode.TEST):
            recommendations = self.rule_engine.generate_recommendations(
                date_str=today.isoformat(),
                run_window=run_type.value,
                portfolio_state=updated_state,
                evaluations=evaluations,
                validations=validations,
                shariah_results=shariah_results,
                metrics_map=metrics_map,
            )

        if mode in (RunMode.WEEKLY, RunMode.TEST):
            kmi30_bars = self.psx.fetch_historical_bars("KMI30", days=90)
            watchlist_bars: dict[str, list[PriceBar]] = {
                w.ticker: self.psx.fetch_historical_bars(w.ticker, days=90)
                for w in self.watchlist
            }
            ticker_sectors = {w.ticker: w.sector for w in self.watchlist}
            weekly_digest = self.trend_analyzer.build_weekly_digest(
                week_ending=today,
                kmi30_bars=kmi30_bars,
                watchlist_bars=watchlist_bars,
                ticker_sectors=ticker_sectors,
                holdings=updated_state.holdings,
                announcements=announcements,
            )

        # Step 5: Write Outputs & Update Ledger — abort immediately on write error
        verification_status = "PASS" if not integrity_warnings else "FAIL"
        rules_checked = (
            f"Calendar={today.isoformat()}, CrossVerify(<=1.5%), "
            f"Shariah(6-Screen+KMI-AllShare), CircuitBreaker(25%), Purification"
        )
        decisions_str = ", ".join(
            f"{r.action.value}:{r.ticker}" for r in recommendations
        ) or ("WEEKLY_DIGEST" if weekly_digest else "NO_ACTION")
        reasoning_parts = [
            cb_result.reason,
            f"Evaluated {len(evaluations)} watchlist compounders (60d review due={review_due}).",
        ]
        if integrity_warnings:
            warn_txt = "; ".join(f"{w.ticker}: {','.join(w.reasons)}" for w in integrity_warnings)
            reasoning_parts.append(f"DATA_INTEGRITY_WARNING -> {warn_txt}")

        daily_log = DailyLogEntry(
            timestamp=ts_str,
            run_type=run_type.value,
            data_verification_status=verification_status,
            rules_checked=rules_checked,
            decisions_made=decisions_str,
            detailed_reasoning=" | ".join(reasoning_parts),
        )

        try:
            self.ledger.write_portfolio_state(updated_state)
            if evaluations and (review_due or mode in (RunMode.CLOSE, RunMode.TEST)):
                self.ledger.write_watchlist_screener(evaluations)
            if recommendations:
                self.ledger.append_recommendations(recommendations)
            if weekly_digest is not None:
                self.ledger.append_weekly_trend(weekly_digest)
            self.ledger.append_daily_log(daily_log)
        except SheetStorageError as exc:
            logger.error("ABORTING RUN — Google Sheets write failure: %s", exc)
            return RunSummary(
                run_type=run_type,
                timestamp_pkt=ts_str,
                market_open_day=True,
                aborted=True,
                abort_reason=str(exc),
                agent_status=updated_state.agent_status,
            )

        return RunSummary(
            run_type=run_type,
            timestamp_pkt=ts_str,
            market_open_day=True,
            aborted=False,
            agent_status=updated_state.agent_status,
            recommendations=recommendations,
            integrity_warnings=integrity_warnings,
            watchlist_evaluations=evaluations,
            weekly_digest=weekly_digest,
            metadata={
                "portfolio_value_pkr": updated_state.current_portfolio_value_pkr,
                "all_time_peak_pkr": updated_state.all_time_peak_value_pkr,
                "drawdown_pct": updated_state.current_drawdown_pct,
                "charity_due_pkr": updated_state.total_purification_charity_due_pkr,
                "watchlist_review_due": review_due,
            },
        )
