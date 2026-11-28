"""Rule-based long-term (3-5+ year) portfolio decision and recommendation engine."""

from __future__ import annotations

from typing import Any

from core.models import (
    ActionType,
    AgentStatus,
    FinancialMetrics,
    Holding,
    PortfolioState,
    Recommendation,
    ShariahResult,
    ShariahStatus,
    ValidationResult,
    WatchlistEvaluation,
    WatchlistSignal,
)


class RuleEngine:
    """Generates Recommendation-Only Mode actions without automated order execution."""

    def __init__(self, strategy_config: dict[str, Any] | None = None) -> None:
        cfg = strategy_config or {}
        self.max_single_stock_weight_pct: float = float(
            cfg.get("max_single_stock_weight_pct", 25.0)
        )
        self.trim_target_weight_pct: float = float(cfg.get("trim_target_weight_pct", 20.0))
        self.max_single_allocation_pkr: float = float(
            cfg.get("max_single_allocation_pkr", 250000.0)
        )
        self.min_cash_reserve_pct: float = float(cfg.get("min_cash_reserve_pct", 10.0))
        self.default_allocation_pct_of_cash: float = float(
            cfg.get("default_allocation_pct_of_cash", 20.0)
        )
        self.min_score_strong_buy: float = float(
            cfg.get("min_valuation_score_for_strong_buy", 75.0)
        )
        self.structural_deterioration_quarters: int = int(
            cfg.get("structural_deterioration_negative_quarters", 3)
        )

    def generate_recommendations(
        self,
        date_str: str,
        run_window: str,
        portfolio_state: PortfolioState,
        evaluations: list[WatchlistEvaluation],
        validations: dict[str, ValidationResult],
        shariah_results: dict[str, ShariahResult],
        metrics_map: dict[str, FinancialMetrics],
    ) -> list[Recommendation]:
        """Evaluate EXIT, TRIM, STRONG BUY / ACCUMULATE, and default HOLD / NO ACTION rules."""
        recommendations: list[Recommendation] = []
        eval_by_ticker = {e.ticker: e for e in evaluations}

        total_value = max(
            portfolio_state.current_portfolio_value_pkr,
            sum(h.market_value_pkr for h in portfolio_state.holdings)
            + portfolio_state.available_cash_pkr,
        )

        # Identify best undervalued Shariah-compliant candidate for TRIM rotation
        rotation_candidates = sorted(
            [
                e
                for e in evaluations
                if e.signal == WatchlistSignal.ACCUMULATE
                and e.shariah_result is not None
                and e.shariah_result.is_compliant
                and validations.get(e.ticker, ValidationResult(e.ticker, False, "", None, None, None)).passed
            ],
            key=lambda x: x.valuation_score,
            reverse=True,
        )
        best_rotation = rotation_candidates[0] if rotation_candidates else None

        # 1) Evaluate Existing Holdings (EXIT -> TRIM -> HOLD)
        held_tickers: set[str] = set()
        for holding in portfolio_state.holdings:
            sym = holding.ticker.upper()
            held_tickers.add(sym)
            val = validations.get(sym)
            if val is not None and not val.passed:
                continue  # Halted due to DATA_INTEGRITY_WARNING

            shariah = shariah_results.get(sym)
            metrics = metrics_map.get(sym)
            ev = eval_by_ticker.get(sym)

            exit_reasons: list[str] = []
            if shariah is not None:
                if not shariah.in_kmi_all_share:
                    exit_reasons.append("Dropped from PSX-KMI All-Share Islamic Index")
                if shariah.status == ShariahStatus.NON_COMPLIANT:
                    exit_reasons.extend(shariah.failure_reasons)

            if metrics is not None:
                if (
                    metrics.consecutive_negative_quarters
                    >= self.structural_deterioration_quarters
                ):
                    exit_reasons.append(
                        f"Multi-quarter structural deterioration ({metrics.consecutive_negative_quarters} consecutive negative quarters)"
                    )
                if (
                    metrics.eps_growth_3y_pct is not None
                    and metrics.eps_growth_3y_pct < -15.0
                    and (metrics.roe_pct is not None and metrics.roe_pct < 5.0)
                ):
                    exit_reasons.append(
                        f"Severe earnings & ROE collapse (3Y EPS {metrics.eps_growth_3y_pct:.1f}%, ROE {metrics.roe_pct:.1f}%)"
                    )

            if exit_reasons:
                recommendations.append(
                    Recommendation(
                        date_str=date_str,
                        run_window=run_window,
                        action=ActionType.EXIT,
                        ticker=sym,
                        suggested_allocation_pkr=round(holding.market_value_pkr, 2),
                        target_entry_zone=f"Exit at market (~PKR {holding.current_price:.2f})",
                        shariah_verified="NO" if (shariah and not shariah.is_compliant) else "YES",
                        rationale="MANDATORY EXIT: " + "; ".join(exit_reasons),
                    )
                )
                continue

            # Check concentration TRIM (>25% -> trim back to ~20%)
            if total_value > 0 and holding.weight_pct > self.max_single_stock_weight_pct:
                target_mv = total_value * (self.trim_target_weight_pct / 100.0)
                excess_pkr = max(0.0, holding.market_value_pkr - target_mv)
                rot_note = (
                    f" Rotate proceeds into {best_rotation.ticker} (score {best_rotation.valuation_score:.0f})."
                    if best_rotation and best_rotation.ticker != sym
                    else ""
                )
                recommendations.append(
                    Recommendation(
                        date_str=date_str,
                        run_window=run_window,
                        action=ActionType.TRIM,
                        ticker=sym,
                        suggested_allocation_pkr=round(excess_pkr, 2),
                        target_entry_zone=f"Trim near PKR {holding.current_price:.2f}",
                        shariah_verified="YES",
                        rationale=(
                            f"Position weight {holding.weight_pct:.1f}% exceeds "
                            f"{self.max_single_stock_weight_pct:.0f}% cap; trim back to "
                            f"~{self.trim_target_weight_pct:.0f}%.{rot_note}"
                        ),
                        rotation_target_ticker=(
                            best_rotation.ticker
                            if best_rotation and best_rotation.ticker != sym
                            else None
                        ),
                    )
                )
                continue

        # 2) Evaluate Watchlist Accumulation Signals (Blocked if PAUSED by circuit breaker)
        if portfolio_state.agent_status == AgentStatus.ACTIVE:
            min_cash_keep = total_value * (self.min_cash_reserve_pct / 100.0)
            deployable_cash = max(0.0, portfolio_state.available_cash_pkr - min_cash_keep)

            for ev in sorted(evaluations, key=lambda x: x.valuation_score, reverse=True):
                if deployable_cash <= 1000.0:
                    break
                val = validations.get(ev.ticker)
                if val is None or not val.passed:
                    continue
                if ev.shariah_result is None or not ev.shariah_result.is_compliant:
                    continue
                if ev.signal != WatchlistSignal.ACCUMULATE:
                    continue

                # Avoid breaching 25% single-stock cap on new purchases
                existing_mv = sum(
                    h.market_value_pkr for h in portfolio_state.holdings if h.ticker == ev.ticker
                )
                max_stock_mv = total_value * (self.max_single_stock_weight_pct / 100.0)
                headroom_pkr = max(0.0, max_stock_mv - existing_mv) if total_value > 0 else self.max_single_allocation_pkr
                if headroom_pkr <= 1000.0:
                    continue

                proposed = min(
                    deployable_cash * (self.default_allocation_pct_of_cash / 100.0)
                    if deployable_cash > 50000
                    else deployable_cash,
                    self.max_single_allocation_pkr,
                    headroom_pkr,
                    deployable_cash,
                )
                if proposed < 1000.0:
                    continue

                is_strong = (
                    ev.valuation_score >= self.min_score_strong_buy
                    and ev.below_5y_avg_pe
                    and (ev.pct_below_52w_high or 0.0) >= 10.0
                )
                action = ActionType.STRONG_BUY if is_strong else ActionType.ACCUMULATE
                zone_low = round(ev.current_price * 0.97, 2)
                zone_high = round(ev.current_price * 1.01, 2)
                recommendations.append(
                    Recommendation(
                        date_str=date_str,
                        run_window=run_window,
                        action=action,
                        ticker=ev.ticker,
                        suggested_allocation_pkr=round(proposed, 2),
                        target_entry_zone=f"PKR {zone_low:.2f} - {zone_high:.2f}",
                        shariah_verified="YES",
                        rationale=(
                            f"Long-term compounder passed all 6 Shariah screens ({ev.kmi_status}); "
                            f"Valuation Score {ev.valuation_score:.0f}/100 ({ev.notes})."
                        ),
                    )
                )
                deployable_cash -= proposed

        # 3) Hold Discipline: default when no action triggered
        if not recommendations:
            if portfolio_state.agent_status == AgentStatus.PAUSED:
                reason = (
                    "Portfolio Circuit Breaker is PAUSED (drawdown >= 25% from peak). "
                    "New BUY/ACCUMULATE orders blocked; holding existing compliant positions pending manual reset."
                )
            else:
                reason = (
                    "No exit, rebalance, or deep-value accumulation thresholds triggered today. "
                    "Default 3-5+ year compounding discipline: HOLD / NO ACTION."
                )
            recommendations.append(
                Recommendation(
                    date_str=date_str,
                    run_window=run_window,
                    action=ActionType.HOLD,
                    ticker="PORTFOLIO",
                    suggested_allocation_pkr=0.0,
                    target_entry_zone="N/A",
                    shariah_verified="YES",
                    rationale=reason,
                )
            )

        return recommendations
