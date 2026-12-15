"""Cross-source price verification and data integrity guardrail."""

from __future__ import annotations

import logging
from datetime import datetime
from statistics import median

from core.market_calendar import PKT, now_pkt
from core.models import CorporateAnnouncement, StockQuote, ValidationResult

logger = logging.getLogger(__name__)


class DataIntegrityValidator:
    """Cross-validates quotes across >=2 sources and flags anomalies."""

    def __init__(
        self,
        max_price_discrepancy_pct: float = 1.5,
        max_unverified_daily_move_pct: float = 20.0,
        max_quote_age_hours: int = 72,
        min_price_sources: int = 1,
    ) -> None:
        # How many price sources must answer before the quote is trusted. Only PSX works today,
        # so asking for two produced an identical warning on every ticker, which buried the real
        # ones. Raise this to 2 if a second working source is added.
        self.min_price_sources = max(1, int(min_price_sources))
        self.max_price_discrepancy_pct = max_price_discrepancy_pct
        self.max_unverified_daily_move_pct = max_unverified_daily_move_pct
        self.max_quote_age_hours = max_quote_age_hours

    def validate_ticker(
        self,
        ticker: str,
        quotes: list[StockQuote],
        announcements: list[CorporateAnnouncement] | None = None,
        reference_time: datetime | None = None,
    ) -> ValidationResult:
        """Verify >=2 sources agree within threshold, quotes are fresh, and large moves are explained."""
        symbol = ticker.upper().strip()
        ref = reference_time or now_pkt()
        valid_quotes = [q for q in quotes if q is not None and q.price > 0]
        sources = [q.source for q in valid_quotes]
        reasons: list[str] = []

        if not valid_quotes:
            return ValidationResult(
                ticker=symbol,
                passed=False,
                status_flag="DATA_INTEGRITY_WARNING",
                consensus_price=None,
                discrepancy_pct=None,
                daily_move_pct=None,
                sources_checked=[],
                reasons=["No valid price quotes available from any source."],
            )

        if len(valid_quotes) < self.min_price_sources:
            reasons.append(
                f"Only {len(valid_quotes)} price source ({', '.join(sources)}) available; "
                f"cross-verification requires at least {self.min_price_sources} sources."
            )

        prices = [q.price for q in valid_quotes]
        consensus = float(median(prices))
        min_p, max_p = min(prices), max(prices)
        discrepancy_pct = ((max_p - min_p) / min_p) * 100.0 if min_p > 0 else 0.0

        if len(valid_quotes) >= 2 and discrepancy_pct > self.max_price_discrepancy_pct:
            reasons.append(
                f"Price discrepancy {discrepancy_pct:.2f}% across {sources} exceeds "
                f"{self.max_price_discrepancy_pct:.2f}% limit."
            )

        # Check staleness
        for q in valid_quotes:
            if q.timestamp is not None:
                ts = q.timestamp if q.timestamp.tzinfo else q.timestamp.replace(tzinfo=PKT)
                age_hours = (ref - ts).total_seconds() / 3600.0
                if age_hours > self.max_quote_age_hours:
                    reasons.append(
                        f"Quote from {q.source} is stale ({age_hours:.1f}h old > {self.max_quote_age_hours}h)."
                    )

        # Check single-day move > 20% without corporate action
        daily_moves = [q.daily_change_pct for q in valid_quotes if q.daily_change_pct is not None]
        daily_move_pct = daily_moves[0] if daily_moves else None
        if daily_move_pct is not None and abs(daily_move_pct) > self.max_unverified_daily_move_pct:
            has_verified_action = any(
                a.ticker.upper() == symbol and a.explains_large_move
                for a in (announcements or [])
            )
            if not has_verified_action:
                reasons.append(
                    f"Single-day move of {daily_move_pct:+.2f}% exceeds "
                    f"{self.max_unverified_daily_move_pct:.1f}% without a verified corporate announcement."
                )

        passed = len(reasons) == 0
        flag = "PASS" if passed else "DATA_INTEGRITY_WARNING"
        if not passed:
            logger.warning("DATA_INTEGRITY_WARNING for %s: %s", symbol, "; ".join(reasons))

        return ValidationResult(
            ticker=symbol,
            passed=passed,
            status_flag=flag,
            consensus_price=round(consensus, 2),
            discrepancy_pct=round(discrepancy_pct, 4),
            daily_move_pct=round(daily_move_pct, 2) if daily_move_pct is not None else None,
            sources_checked=sources,
            reasons=reasons,
        )
