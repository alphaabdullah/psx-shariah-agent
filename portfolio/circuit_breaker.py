"""Portfolio drawdown circuit breaker tracking All-Time Peak Value (PKR)."""

from __future__ import annotations

from dataclasses import dataclass

from core.models import AgentStatus, PortfolioState


@dataclass(slots=True)
class CircuitBreakerResult:
    new_status: AgentStatus
    updated_peak_pkr: float
    current_value_pkr: float
    drawdown_pct: float
    triggered_now: bool
    reason: str


class CircuitBreaker:
    """Tracks All-Time Peak PKR and pauses buying if drawdown reaches >= 25%."""

    def __init__(self, max_drawdown_pct: float = 25.0) -> None:
        self.max_drawdown_pct = max_drawdown_pct

    def evaluate(
        self,
        state: PortfolioState,
        current_portfolio_value_pkr: float,
    ) -> CircuitBreakerResult:
        """Update peak value, compute drawdown, and trip to PAUSED if drawdown >= threshold."""
        peak = max(state.all_time_peak_value_pkr, current_portfolio_value_pkr)
        if peak > 0:
            drawdown_pct = max(0.0, ((peak - current_portfolio_value_pkr) / peak) * 100.0)
        else:
            drawdown_pct = 0.0

        # If already PAUSED, stay PAUSED until user manually resets Dashboard status to ACTIVE.
        if state.agent_status == AgentStatus.PAUSED:
            return CircuitBreakerResult(
                new_status=AgentStatus.PAUSED,
                updated_peak_pkr=round(peak, 2),
                current_value_pkr=round(current_portfolio_value_pkr, 2),
                drawdown_pct=round(drawdown_pct, 2),
                triggered_now=False,
                reason="Agent is PAUSED (awaiting manual user reset in Dashboard).",
            )

        if peak > 0 and drawdown_pct >= self.max_drawdown_pct:
            return CircuitBreakerResult(
                new_status=AgentStatus.PAUSED,
                updated_peak_pkr=round(peak, 2),
                current_value_pkr=round(current_portfolio_value_pkr, 2),
                drawdown_pct=round(drawdown_pct, 2),
                triggered_now=True,
                reason=(
                    f"CIRCUIT BREAKER TRIGGERED: Portfolio drawdown {drawdown_pct:.2f}% "
                    f"from All-Time Peak PKR {peak:,.2f} reached >= {self.max_drawdown_pct:.1f}% limit. "
                    "All new BUY/ACCUMULATE recommendations blocked until manual reset."
                ),
            )

        return CircuitBreakerResult(
            new_status=AgentStatus.ACTIVE,
            updated_peak_pkr=round(peak, 2),
            current_value_pkr=round(current_portfolio_value_pkr, 2),
            drawdown_pct=round(drawdown_pct, 2),
            triggered_now=False,
            reason=f"Portfolio drawdown {drawdown_pct:.2f}% within {self.max_drawdown_pct:.1f}% limit.",
        )
