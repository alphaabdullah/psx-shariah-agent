"""Unit & integration tests for RuleEngine, CircuitBreaker, Purification, Sheets, and CLI."""

from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import MagicMock

import main as cli_main
from core.agent import PSXInvestmentAgent
from core.models import (
    ActionType,
    AgentStatus,
    CorporateAnnouncement,
    FinancialMetrics,
    Holding,
    PortfolioState,
    PriceBar,
    RunMode,
    ShariahResult,
    ShariahStatus,
    ValidationResult,
    WatchlistEvaluation,
    WatchlistSignal,
)
from portfolio.circuit_breaker import CircuitBreaker
from portfolio.purification import DividendPurifier
from portfolio.rule_engine import RuleEngine
from screener.trend_analyzer import TrendAnalyzer
from storage.google_sheets import GoogleSheetsLedger, InMemoryLedger, SheetStorageError


def test_purification_calculation() -> None:
    purifier = DividendPurifier()
    charity = purifier.calculate_charity_due(dividend_pkr=50000.0, non_compliant_income_ratio_pct=2.4)
    assert charity == 1200.0


def test_circuit_breaker_triggers_and_blocks_buys() -> None:
    cb = CircuitBreaker(max_drawdown_pct=25.0)
    state = PortfolioState(
        agent_status=AgentStatus.ACTIVE,
        last_run_timestamp="2026-11-26",
        run_type="MARKET_CLOSE",
        total_invested_pkr=1000000.0,
        current_portfolio_value_pkr=740000.0,
        all_time_peak_value_pkr=1000000.0,
        current_drawdown_pct=26.0,
        available_cash_pkr=100000.0,
        total_dividends_received_pkr=0.0,
        total_purification_charity_due_pkr=0.0,
    )
    res = cb.evaluate(state, 740000.0)
    assert res.triggered_now
    assert res.new_status == AgentStatus.PAUSED
    assert res.drawdown_pct == 26.0

    # RuleEngine must block BUY/ACCUMULATE when PAUSED
    state.agent_status = AgentStatus.PAUSED
    engine = RuleEngine()
    sh = ShariahResult(
        "LUCK", True, ShariahStatus.COMPLIANT, True, True, True, True, True, True, True, True,
        15.0, 5.0, 1.0, 60.0, 1.0,
    )
    ev = WatchlistEvaluation(
        "LUCK", "Lucky Cement", "Cement", "KMI-30", 15.0, 1.0, 800.0, 1000.0, 20.0, 7.0, 5.0, 15.0,
        85.0, WatchlistSignal.ACCUMULATE, below_5y_avg_pe=True, passes_earnings_and_payout=True,
        shariah_result=sh, notes="20% below 52W high",
    )
    recs = engine.generate_recommendations(
        date_str="2026-11-26",
        run_window="MARKET_CLOSE",
        portfolio_state=state,
        evaluations=[ev],
        validations={"LUCK": ValidationResult("LUCK", True, "PASS", 800.0, 0.2, -1.0)},
        shariah_results={"LUCK": sh},
        metrics_map={"LUCK": FinancialMetrics("LUCK", "test")},
    )
    assert all(r.action == ActionType.HOLD for r in recs)


def test_rule_engine_trim_and_mandatory_exit() -> None:
    engine = RuleEngine({"max_single_stock_weight_pct": 25.0, "trim_target_weight_pct": 20.0})
    state = PortfolioState(
        agent_status=AgentStatus.ACTIVE,
        last_run_timestamp="2026-11-26",
        run_type="MARKET_CLOSE",
        total_invested_pkr=800000.0,
        current_portfolio_value_pkr=1000000.0,
        all_time_peak_value_pkr=1000000.0,
        current_drawdown_pct=0.0,
        available_cash_pkr=200000.0,
        total_dividends_received_pkr=0.0,
        total_purification_charity_due_pkr=0.0,
        holdings=[
            Holding("EFERT", "Engro Fert", "Fertilizer", 1875, 140.0, 160.0, 300000.0, 30.0, 37500.0, 14.3, "2024-01-01"),
            Holding("BADCO", "Bad Co", "Other", 1000, 100.0, 100.0, 100000.0, 10.0, 0.0, 0.0, "2024-01-01"),
        ],
    )
    sh_ok = ShariahResult(
        "EFERT", True, ShariahStatus.COMPLIANT, True, True, True, True, True, True, True, True,
        18.0, 5.0, 1.2, 60.0, 1.2,
    )
    sh_bad = ShariahResult(
        "BADCO", False, ShariahStatus.NON_COMPLIANT, False, False, True, False, True, True, True, True,
        36.0, 5.0, 1.2, 60.0, 1.2, ["Not in KMI All-Share", "Debt 36% >= 33%"],
    )
    sh_rot = ShariahResult(
        "LUCK", True, ShariahStatus.COMPLIANT, True, True, True, True, True, True, True, True,
        15.0, 5.0, 1.0, 60.0, 1.0,
    )
    ev_rot = WatchlistEvaluation(
        "LUCK", "Lucky Cement", "Cement", "KMI-30", 15.0, 1.0, 800.0, 1000.0, 20.0, 7.0, 5.0, 15.0,
        85.0, WatchlistSignal.ACCUMULATE, below_5y_avg_pe=True, passes_earnings_and_payout=True,
        shariah_result=sh_rot, notes="20% below 52W high",
    )
    recs = engine.generate_recommendations(
        date_str="2026-11-26",
        run_window="MARKET_CLOSE",
        portfolio_state=state,
        evaluations=[ev_rot],
        validations={
            "EFERT": ValidationResult("EFERT", True, "PASS", 160.0, 0.1, 0.5),
            "BADCO": ValidationResult("BADCO", True, "PASS", 100.0, 0.1, 0.0),
            "LUCK": ValidationResult("LUCK", True, "PASS", 800.0, 0.2, -1.0),
        },
        shariah_results={"EFERT": sh_ok, "BADCO": sh_bad, "LUCK": sh_rot},
        metrics_map={
            "EFERT": FinancialMetrics("EFERT", "test"),
            "BADCO": FinancialMetrics("BADCO", "test"),
            "LUCK": FinancialMetrics("LUCK", "test"),
        },
    )
    actions = {r.ticker: r for r in recs}
    assert actions["BADCO"].action == ActionType.EXIT
    assert actions["EFERT"].action == ActionType.TRIM
    assert actions["EFERT"].rotation_target_ticker == "LUCK"
    assert actions["EFERT"].suggested_allocation_pkr == 100000.0


def test_trend_analyzer_digest() -> None:
    analyzer = TrendAnalyzer()
    today = date(2026, 11, 28)
    bars = [
        PriceBar(today - timedelta(days=70 - i), 100.0 + i, 101.0 + i, 99.0 + i, 100.0 + i, 10000)
        for i in range(65)
    ]
    digest = analyzer.build_weekly_digest(
        week_ending=today,
        kmi30_bars=bars,
        watchlist_bars={"EFERT": bars},
        ticker_sectors={"EFERT": "Fertilizer"},
        holdings=[
            Holding("EFERT", "EFERT", "Fertilizer", 100, 100.0, 164.0, 16400.0, 100.0, 6400.0, 64.0, "2024-01-01")
        ],
        announcements=[
            CorporateAnnouncement(
                ticker="EFERT",
                title="40% dividend",
                announced_at=cli_main.now_pkt(),
                ex_date=today + timedelta(days=4),
                dividend_pct=40.0,
            )
        ],
    )
    assert digest.kmi30_weekly_change_pct > 0
    assert "UPTREND" in digest.trend_4w_direction
    assert len(digest.upcoming_dividend_dates) == 1


def test_google_sheets_abort_on_read_failure() -> None:
    broken_client = MagicMock()
    broken_client.open_by_key.side_effect = RuntimeError("Network timeout")
    ledger = GoogleSheetsLedger(
        credentials_path="nonexistent.json",
        sheet_id="fake-id",
        client=broken_client,
    )
    config = {
        "market_calendar": {"trading_days": [0, 1, 2, 3, 4], "holidays": []},
        "watchlist": [{"ticker": "EFERT", "name": "Engro", "sector": "Fertilizer"}],
    }
    agent = PSXInvestmentAgent(config=config, ledger=ledger)
    summary = agent.run(mode=RunMode.OPEN, force=True)
    assert summary.aborted
    assert "Unable to connect/open Google Sheet" in (summary.abort_reason or "")


def test_google_sheets_auto_creates_six_tabs() -> None:
    worksheets: dict[str, MagicMock] = {}

    def get_ws(name: str) -> MagicMock:
        if name not in worksheets:
            raise KeyError(name)
        return worksheets[name]

    def add_ws(title: str, rows: int = 200, cols: int = 10) -> MagicMock:
        ws = MagicMock()
        ws.row_values.return_value = ["Header"]
        ws.get_all_values.return_value = [["Metric", "Value"]]
        worksheets[title] = ws
        return ws

    spreadsheet = MagicMock()
    spreadsheet.worksheet.side_effect = get_ws
    spreadsheet.add_worksheet.side_effect = add_ws

    client = MagicMock()
    client.open_by_key.return_value = spreadsheet

    ledger = GoogleSheetsLedger(credentials_path="unused.json", sheet_id="abc", client=client)
    ledger.ensure_initialized()
    assert set(worksheets.keys()) == {
        "Dashboard",
        "Holdings",
        "Watchlist_Screener",
        "Action_Recommendations",
        "Weekly_Trends",
        "Daily_Log",
    }


def test_cli_dry_run_test_mode() -> None:
    exit_code = cli_main.main(["--mode", "test"])
    assert exit_code == 0
