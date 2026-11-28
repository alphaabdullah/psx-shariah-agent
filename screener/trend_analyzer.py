"""Weekly trend, 4W/12W moving direction, sector rotation, and dividend calendar analyzer."""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from core.models import CorporateAnnouncement, Holding, PriceBar, WeeklyDigest


class TrendAnalyzer:
    """Computes weekly & multi-week trend digests across KMI-30, holdings, and watchlist."""

    @staticmethod
    def _period_return(bars: list[PriceBar], trading_days: int) -> float | None:
        if len(bars) < 2:
            return None
        ordered = sorted(bars, key=lambda b: b.trade_date)
        latest = ordered[-1].close
        lookback_idx = max(0, len(ordered) - 1 - trading_days)
        prior = ordered[lookback_idx].close
        if prior <= 0:
            return None
        return ((latest - prior) / prior) * 100.0

    @staticmethod
    def _classify_trend(ret_pct: float | None) -> str:
        if ret_pct is None:
            return "INSUFFICIENT_DATA"
        if ret_pct >= 2.0:
            return f"UPTREND ({ret_pct:+.2f}%)"
        if ret_pct <= -2.0:
            return f"DOWNTREND ({ret_pct:+.2f}%)"
        return f"SIDEWAYS ({ret_pct:+.2f}%)"

    def build_weekly_digest(
        self,
        week_ending: date,
        kmi30_bars: list[PriceBar],
        watchlist_bars: dict[str, list[PriceBar]],
        ticker_sectors: dict[str, str],
        holdings: list[Holding],
        announcements: list[CorporateAnnouncement],
    ) -> WeeklyDigest:
        """Aggregate weekly closes into a WeeklyDigest row for the Weekly_Trends tab."""
        kmi_weekly = self._period_return(kmi30_bars, 5) or 0.0

        weekly_returns: dict[str, float] = {}
        returns_4w: list[float] = []
        returns_12w: list[float] = []
        sector_returns: dict[str, list[float]] = defaultdict(list)

        for ticker, bars in watchlist_bars.items():
            r1w = self._period_return(bars, 5)
            r4w = self._period_return(bars, 20)
            r12w = self._period_return(bars, 60)
            if r1w is not None:
                weekly_returns[ticker] = r1w
                sector = ticker_sectors.get(ticker, "Other")
                sector_returns[sector].append(r1w)
            if r4w is not None:
                returns_4w.append(r4w)
            if r12w is not None:
                returns_12w.append(r12w)

        # Portfolio weighted weekly return
        total_mv = sum(h.market_value_pkr for h in holdings if h.market_value_pkr > 0)
        if total_mv > 0:
            port_weekly = sum(
                (h.market_value_pkr / total_mv) * weekly_returns.get(h.ticker, 0.0)
                for h in holdings
            )
        else:
            port_weekly = 0.0

        sorted_movers = sorted(weekly_returns.items(), key=lambda kv: kv[1], reverse=True)
        top_gainers = [f"{sym} ({ret:+.2f}%)" for sym, ret in sorted_movers[:3]]
        top_losers = [f"{sym} ({ret:+.2f}%)" for sym, ret in sorted_movers[-3:][::-1]]

        avg_4w = (sum(returns_4w) / len(returns_4w)) if returns_4w else None
        avg_12w = (sum(returns_12w) / len(returns_12w)) if returns_12w else None

        # Sector relative strength vs KMI-30
        sector_avgs = {
            sec: sum(vals) / len(vals) for sec, vals in sector_returns.items() if vals
        }
        sorted_sectors = sorted(sector_avgs.items(), key=lambda kv: kv[1], reverse=True)
        if sorted_sectors:
            leaders = ", ".join(f"{s} ({v:+.2f}%)" for s, v in sorted_sectors[:2])
            laggards = ", ".join(f"{s} ({v:+.2f}%)" for s, v in sorted_sectors[-2:])
            sector_notes = (
                f"Leading sectors vs KMI-30 ({kmi_weekly:+.2f}%): {leaders}. "
                f"Lagging sectors: {laggards}."
            )
        else:
            sector_notes = "Insufficient multi-sector price history for rotation analysis."

        upcoming_divs: list[str] = []
        for ann in announcements:
            target_dt = ann.ex_date or ann.book_closure_start
            if target_dt and target_dt >= week_ending:
                div_info = f"{ann.dividend_pct:.0f}% div" if ann.dividend_pct else "Corporate action"
                upcoming_divs.append(f"{ann.ticker}: {div_info} (Ex/BC {target_dt.isoformat()})")
            elif ann.dividend_pct and ann.dividend_pct > 0:
                upcoming_divs.append(f"{ann.ticker}: {ann.dividend_pct:.0f}% cash dividend announced")

        return WeeklyDigest(
            week_ending_date=week_ending.isoformat(),
            kmi30_weekly_change_pct=round(kmi_weekly, 2),
            portfolio_weekly_change_pct=round(port_weekly, 2),
            top_gainers=top_gainers,
            top_losers=top_losers,
            trend_4w_direction=self._classify_trend(avg_4w),
            trend_12w_direction=self._classify_trend(avg_12w),
            sector_rotation_notes=sector_notes,
            upcoming_dividend_dates=upcoming_divs[:8],
        )
