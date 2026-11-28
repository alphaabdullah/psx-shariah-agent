"""Long-term fundamental valuation scorer and watchlist review cadence tracker."""

from __future__ import annotations

from datetime import date
from typing import Any

from core.models import (
    FinancialMetrics,
    ShariahResult,
    StockQuote,
    WatchlistEntry,
    WatchlistEvaluation,
    WatchlistSignal,
)


class FundamentalScorer:
    """Scores Shariah-compliant PSX compounders on a 1-100 scale for 3-5+ year accumulation."""

    def __init__(self, strategy_config: dict[str, Any] | None = None) -> None:
        cfg = strategy_config or {}
        self.watchlist_review_days: int = int(cfg.get("watchlist_review_days", 60))
        self.min_pullback_pct: float = float(cfg.get("min_pullback_from_52w_high_pct", 10.0))
        self.min_eps_growth_pct: float = float(cfg.get("min_3y_5y_eps_growth_pct", 0.0))
        self.min_roe_pct: float = float(cfg.get("min_roe_pct", 12.0))
        self.min_score_accumulate: float = float(
            cfg.get("min_valuation_score_for_accumulate", 60.0)
        )

    def is_watchlist_review_due(
        self, last_review_date: str | None, today: date
    ) -> bool:
        """Return True every 60 days (or when no prior review date exists) to refresh watchlist."""
        if not last_review_date:
            return True
        try:
            last_dt = date.fromisoformat(last_review_date[:10])
        except ValueError:
            return True
        return (today - last_dt).days >= self.watchlist_review_days

    def evaluate_stock(
        self,
        entry: WatchlistEntry,
        quote: StockQuote,
        metrics: FinancialMetrics,
        shariah: ShariahResult,
    ) -> WatchlistEvaluation:
        """Compute 1-100 valuation score and WatchlistSignal for a curated compounder."""
        price = quote.price
        high_52w = quote.week_52_high
        pct_below_52w: float | None = None
        if high_52w and high_52w > 0:
            pct_below_52w = max(0.0, ((high_52w - price) / high_52w) * 100.0)

        pe = metrics.pe_ratio
        avg_pe_5y = metrics.historical_5y_pe
        below_5y_avg_pe = bool(pe is not None and avg_pe_5y is not None and pe > 0 and pe < avg_pe_5y)

        eps_growth = (
            metrics.eps_growth_5y_pct
            if metrics.eps_growth_5y_pct is not None
            else metrics.eps_growth_3y_pct
        )
        positive_earnings = eps_growth is not None and eps_growth > self.min_eps_growth_pct
        consistent_dividend_or_high_roe = (
            (metrics.dividend_payout_years >= 3 and (metrics.dividend_yield_pct or 0.0) > 0)
            or ((metrics.roe_pct or 0.0) >= self.min_roe_pct)
        )
        passes_earnings_and_payout = positive_earnings and consistent_dividend_or_high_roe

        # Score breakdown (1-100):
        # 1) Pullback from 52W High (0-25 pts)
        pullback_pts = 0.0
        if pct_below_52w is not None:
            pullback_pts = min(25.0, (pct_below_52w / 25.0) * 25.0)

        # 2) P/E discount vs 5Y average (0-25 pts)
        pe_pts = 10.0
        if pe is not None and pe > 0 and avg_pe_5y is not None and avg_pe_5y > 0:
            discount_ratio = (avg_pe_5y - pe) / avg_pe_5y
            pe_pts = max(0.0, min(25.0, 12.5 + discount_ratio * 50.0))
        elif pe is not None and 0 < pe <= 10.0:
            pe_pts = 20.0

        # 3) 3Y/5Y EPS Growth (0-20 pts)
        eps_pts = 5.0
        if eps_growth is not None:
            eps_pts = max(0.0, min(20.0, 5.0 + eps_growth * 0.75))

        # 4) ROE & Capital Efficiency (0-15 pts)
        roe_pts = 5.0
        if metrics.roe_pct is not None:
            roe_pts = max(0.0, min(15.0, (metrics.roe_pct / 25.0) * 15.0))

        # 5) Dividend Yield & Payout Consistency (0-15 pts)
        div_pts = 0.0
        if metrics.dividend_yield_pct is not None and metrics.dividend_yield_pct > 0:
            div_pts += min(10.0, metrics.dividend_yield_pct)
        div_pts += min(5.0, float(metrics.dividend_payout_years))

        raw_score = pullback_pts + pe_pts + eps_pts + roe_pts + div_pts
        valuation_score = round(max(1.0, min(100.0, raw_score)), 1)

        kmi_label = (
            "KMI-30"
            if shariah.in_kmi_30
            else ("KMI-ALL" if shariah.in_kmi_all_share else "OUTSIDE_KMI")
        )

        notes: list[str] = []
        if not shariah.is_compliant:
            signal = WatchlistSignal.EXCLUDED
            notes.append("; ".join(shariah.failure_reasons) or "Failed Shariah compliance.")
        else:
            entry_trigger = (
                (pct_below_52w is not None and pct_below_52w >= self.min_pullback_pct)
                or below_5y_avg_pe
            )
            if entry_trigger and passes_earnings_and_payout and valuation_score >= self.min_score_accumulate:
                signal = WatchlistSignal.ACCUMULATE
                if pct_below_52w is not None and pct_below_52w >= self.min_pullback_pct:
                    notes.append(f"{pct_below_52w:.1f}% below 52W high")
                if below_5y_avg_pe and pe is not None and avg_pe_5y is not None:
                    notes.append(f"P/E {pe:.1f}x < 5Y avg {avg_pe_5y:.1f}x")
            elif (
                pe is not None
                and avg_pe_5y is not None
                and avg_pe_5y > 0
                and pe > avg_pe_5y * 1.25
                and valuation_score < 50.0
            ):
                signal = WatchlistSignal.OVERVALUED
                notes.append(f"P/E {pe:.1f}x > 25% above 5Y avg {avg_pe_5y:.1f}x")
            else:
                signal = WatchlistSignal.WATCH
                notes.append("Holding/monitoring valuation within fair band")

        return WatchlistEvaluation(
            ticker=entry.ticker,
            company_name=entry.name,
            sector=entry.sector,
            kmi_status=kmi_label,
            debt_to_assets_pct=shariah.debt_to_assets_pct,
            non_compliant_income_pct=shariah.non_compliant_income_pct,
            current_price=round(price, 2),
            week_52_high=round(high_52w, 2) if high_52w else None,
            pct_below_52w_high=round(pct_below_52w, 2) if pct_below_52w is not None else None,
            pe_ratio=round(pe, 2) if pe is not None else None,
            dividend_yield_pct=round(metrics.dividend_yield_pct, 2)
            if metrics.dividend_yield_pct is not None
            else None,
            eps_growth_5y_pct=round(eps_growth, 2) if eps_growth is not None else None,
            valuation_score=valuation_score,
            signal=signal,
            below_5y_avg_pe=below_5y_avg_pe,
            passes_earnings_and_payout=passes_earnings_and_payout,
            shariah_result=shariah,
            notes="; ".join(notes),
        )
