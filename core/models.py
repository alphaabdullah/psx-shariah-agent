"""Typed domain models for the PSX Shariah Long-Term Investment Agent."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
from typing import Any


class RunMode(str, Enum):
    OPEN = "open"
    CLOSE = "close"
    WEEKLY = "weekly"
    TEST = "test"


class RunType(str, Enum):
    MARKET_OPEN = "MARKET_OPEN"
    MARKET_CLOSE = "MARKET_CLOSE"
    WEEKLY_TREND = "WEEKLY_TREND"
    DRY_RUN_TEST = "DRY_RUN_TEST"


class AgentStatus(str, Enum):
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"


class ShariahStatus(str, Enum):
    COMPLIANT = "COMPLIANT"
    REVIEW_NEEDED = "REVIEW_NEEDED"
    NON_COMPLIANT = "NON_COMPLIANT"


class ActionType(str, Enum):
    STRONG_BUY = "STRONG BUY"
    BUY = "BUY"
    ACCUMULATE = "ACCUMULATE"
    HOLD = "HOLD / NO ACTION"
    TRIM = "TRIM"
    EXIT = "EXIT"


class WatchlistSignal(str, Enum):
    ACCUMULATE = "ACCUMULATE"
    WATCH = "WATCH"
    OVERVALUED = "OVERVALUED"
    EXCLUDED = "EXCLUDED"


@dataclass(slots=True)
class WatchlistEntry:
    ticker: str
    name: str
    sector: str


@dataclass(slots=True)
class StockQuote:
    ticker: str
    source: str
    price: float
    open_price: float | None = None
    high: float | None = None
    low: float | None = None
    prev_close: float | None = None
    volume: int | None = None
    market_cap_pkr: float | None = None
    week_52_high: float | None = None
    week_52_low: float | None = None
    sector: str | None = None
    timestamp: datetime | None = None

    @property
    def daily_change_pct(self) -> float | None:
        if self.prev_close and self.prev_close > 0:
            return ((self.price - self.prev_close) / self.prev_close) * 100.0
        return None


@dataclass(slots=True)
class FinancialMetrics:
    ticker: str
    source: str
    pe_ratio: float | None = None
    historical_5y_pe: float | None = None
    pb_ratio: float | None = None
    roe_pct: float | None = None
    eps_growth_3y_pct: float | None = None
    eps_growth_5y_pct: float | None = None
    dividend_yield_pct: float | None = None
    dividend_payout_years: int = 0
    consecutive_negative_quarters: int = 0
    # Balance-sheet / income fields for Shariah screening
    total_assets: float | None = None
    interest_bearing_debt: float | None = None
    non_compliant_investments: float | None = None
    illiquid_assets: float | None = None
    net_liquid_assets_per_share: float | None = None
    total_revenue: float | None = None
    non_compliant_income: float | None = None
    # Pre-computed ratios (used when portals expose percentage ratios directly)
    debt_to_assets_pct: float | None = None
    non_compliant_investments_pct: float | None = None
    non_compliant_income_pct: float | None = None
    illiquid_assets_pct: float | None = None
    business_description: str = ""
    sector: str = ""
    last_statement_date: date | None = None

    def compute_ratios(self) -> None:
        """Derive Shariah balance-sheet and income percentages when raw components exist."""
        if self.debt_to_assets_pct is None and self.total_assets and self.total_assets > 0:
            if self.interest_bearing_debt is not None:
                self.debt_to_assets_pct = (self.interest_bearing_debt / self.total_assets) * 100.0
        if (
            self.non_compliant_investments_pct is None
            and self.total_assets
            and self.total_assets > 0
            and self.non_compliant_investments is not None
        ):
            self.non_compliant_investments_pct = (
                self.non_compliant_investments / self.total_assets
            ) * 100.0
        if (
            self.illiquid_assets_pct is None
            and self.total_assets
            and self.total_assets > 0
            and self.illiquid_assets is not None
        ):
            self.illiquid_assets_pct = (self.illiquid_assets / self.total_assets) * 100.0
        if (
            self.non_compliant_income_pct is None
            and self.total_revenue
            and self.total_revenue > 0
            and self.non_compliant_income is not None
        ):
            self.non_compliant_income_pct = (
                self.non_compliant_income / self.total_revenue
            ) * 100.0


@dataclass(slots=True)
class CorporateAnnouncement:
    ticker: str
    title: str
    announced_at: datetime
    category: str = "GENERAL"
    book_closure_start: date | None = None
    book_closure_end: date | None = None
    ex_date: date | None = None
    dividend_pct: float | None = None
    bonus_pct: float | None = None
    right_pct: float | None = None
    is_kmi_notice: bool = False
    explains_large_move: bool = False


@dataclass(slots=True)
class PriceBar:
    trade_date: date
    open_price: float
    high: float
    low: float
    close: float
    volume: int


@dataclass(slots=True)
class ValidationResult:
    ticker: str
    passed: bool
    status_flag: str  # PASS | DATA_INTEGRITY_WARNING
    consensus_price: float | None
    discrepancy_pct: float | None
    daily_move_pct: float | None
    sources_checked: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ShariahResult:
    ticker: str
    is_compliant: bool
    status: ShariahStatus
    in_kmi_all_share: bool
    in_kmi_30: bool
    passed_core_business: bool
    passed_debt_ratio: bool
    passed_non_compliant_investments: bool
    passed_non_compliant_income: bool
    passed_illiquid_assets: bool
    passed_net_liquid_assets: bool
    debt_to_assets_pct: float | None
    non_compliant_investments_pct: float | None
    non_compliant_income_pct: float | None
    illiquid_assets_pct: float | None
    purification_ratio_pct: float
    failure_reasons: list[str] = field(default_factory=list)
    # Where the verdict came from: the PSX notice you imported, or the agent's own rules.
    source: str = "computed"
    # Lines describing where the agent's own rules disagree with PSX's published verdict.
    # PSX decides; these exist so a disagreement is visible rather than silently overruled.
    disagreements: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Holding:
    ticker: str
    company_name: str
    sector: str
    shares_held: float
    avg_buy_price: float
    current_price: float
    market_value_pkr: float
    weight_pct: float
    unrealized_pnl_pkr: float
    unrealized_pnl_pct: float
    holding_start_date: str
    shariah_status: ShariahStatus = ShariahStatus.COMPLIANT
    purification_ratio_pct: float = 0.0
    charity_due_pkr: float = 0.0
    dividends_received_pkr: float = 0.0


@dataclass(slots=True)
class PortfolioState:
    agent_status: AgentStatus
    last_run_timestamp: str
    run_type: str
    total_invested_pkr: float
    current_portfolio_value_pkr: float
    all_time_peak_value_pkr: float
    current_drawdown_pct: float
    available_cash_pkr: float
    total_dividends_received_pkr: float
    total_purification_charity_due_pkr: float
    last_watchlist_review_date: str | None = None
    holdings: list[Holding] = field(default_factory=list)


@dataclass(slots=True)
class WatchlistEvaluation:
    ticker: str
    company_name: str
    sector: str
    kmi_status: str
    debt_to_assets_pct: float | None
    non_compliant_income_pct: float | None
    current_price: float
    week_52_high: float | None
    pct_below_52w_high: float | None
    pe_ratio: float | None
    dividend_yield_pct: float | None
    eps_growth_5y_pct: float | None
    valuation_score: float
    signal: WatchlistSignal
    below_5y_avg_pe: bool = False
    passes_earnings_and_payout: bool = False
    shariah_result: ShariahResult | None = None
    notes: str = ""


@dataclass(slots=True)
class Recommendation:
    date_str: str
    run_window: str
    action: ActionType
    ticker: str
    suggested_allocation_pkr: float
    target_entry_zone: str
    shariah_verified: str  # "YES" or "NO"
    rationale: str
    rotation_target_ticker: str | None = None


@dataclass(slots=True)
class WeeklyDigest:
    week_ending_date: str
    kmi30_weekly_change_pct: float
    portfolio_weekly_change_pct: float
    top_gainers: list[str]
    top_losers: list[str]
    trend_4w_direction: str
    trend_12w_direction: str
    sector_rotation_notes: str
    upcoming_dividend_dates: list[str]


@dataclass(slots=True)
class DailyLogEntry:
    timestamp: str
    run_type: str
    data_verification_status: str  # PASS | FAIL
    rules_checked: str
    decisions_made: str
    detailed_reasoning: str


@dataclass(slots=True)
class RunSummary:
    run_type: RunType
    timestamp_pkt: str
    market_open_day: bool
    aborted: bool
    abort_reason: str | None = None
    agent_status: AgentStatus = AgentStatus.ACTIVE
    recommendations: list[Recommendation] = field(default_factory=list)
    integrity_warnings: list[ValidationResult] = field(default_factory=list)
    watchlist_evaluations: list[WatchlistEvaluation] = field(default_factory=list)
    weekly_digest: WeeklyDigest | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
