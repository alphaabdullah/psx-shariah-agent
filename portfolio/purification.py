"""Dividend purification calculator for Shariah-compliant PSX holdings."""

from __future__ import annotations

from core.models import Holding, ShariahResult


class DividendPurifier:
    """Computes exact PKR charity purification due from non-compliant revenue ratios."""

    @staticmethod
    def calculate_charity_due(
        dividend_pkr: float,
        non_compliant_income_ratio_pct: float,
    ) -> float:
        """Return exact PKR purification amount = dividend * (non_compliant_income_pct / 100)."""
        if dividend_pkr <= 0 or non_compliant_income_ratio_pct <= 0:
            return 0.0
        return round(dividend_pkr * (non_compliant_income_ratio_pct / 100.0), 2)

    def refresh_holdings_purification(
        self,
        holdings: list[Holding],
        shariah_results: dict[str, ShariahResult],
    ) -> float:
        """Update each holding's purification ratio & charity due; return total charity due PKR."""
        total_charity = 0.0
        for h in holdings:
            res = shariah_results.get(h.ticker.upper())
            if res is not None:
                h.purification_ratio_pct = res.purification_ratio_pct
            if h.dividends_received_pkr > 0 and h.purification_ratio_pct > 0:
                h.charity_due_pkr = self.calculate_charity_due(
                    h.dividends_received_pkr,
                    h.purification_ratio_pct,
                )
            total_charity += max(0.0, h.charity_due_pkr)
        return round(total_charity, 2)
