"""Unit tests for the 6-screen Shariah engine and FundamentalScorer."""

from __future__ import annotations

from datetime import date

from core.models import FinancialMetrics, ShariahStatus, StockQuote, WatchlistEntry, WatchlistSignal
from screener.fundamental_scorer import FundamentalScorer
from screener.shariah_filter import ShariahComplianceEngine


def _compliant_metrics(ticker: str = "EFERT") -> FinancialMetrics:
    return FinancialMetrics(
        ticker=ticker,
        source="test",
        pe_ratio=7.5,
        historical_5y_pe=10.0,
        roe_pct=24.0,
        eps_growth_5y_pct=15.0,
        dividend_yield_pct=8.5,
        dividend_payout_years=5,
        debt_to_assets_pct=22.0,
        non_compliant_investments_pct=8.0,
        non_compliant_income_pct=1.5,
        illiquid_assets_pct=65.0,
        net_liquid_assets_per_share=20.0,
        sector="Fertilizer",
    )


def test_shariah_passes_all_six_screens_and_kmi() -> None:
    engine = ShariahComplianceEngine()
    res = engine.evaluate(
        ticker="EFERT",
        metrics=_compliant_metrics("EFERT"),
        current_price=160.0,
        kmi_all_share_tickers={"EFERT", "LUCK"},
        kmi_30_tickers={"EFERT"},
    )
    assert res.is_compliant
    assert res.status == ShariahStatus.COMPLIANT
    assert res.in_kmi_30
    assert res.purification_ratio_pct == 1.5


def test_shariah_enforces_2026_under_33_pct_debt_and_other_screens() -> None:
    engine = ShariahComplianceEngine()

    # Debt == 33.0% fails strictly < 33%
    m_debt = _compliant_metrics("TEST1")
    m_debt.debt_to_assets_pct = 33.0
    res_debt = engine.evaluate("TEST1", m_debt, 100.0, {"TEST1"})
    assert not res_debt.is_compliant
    assert not res_debt.passed_debt_ratio
    assert res_debt.status == ShariahStatus.NON_COMPLIANT

    # Non-compliant income == 5.0% fails strictly < 5%
    m_inc = _compliant_metrics("TEST2")
    m_inc.non_compliant_income_pct = 5.0
    res_inc = engine.evaluate("TEST2", m_inc, 100.0, {"TEST2"})
    assert not res_inc.passed_non_compliant_income

    # Illiquid assets < 25% fails
    m_ill = _compliant_metrics("TEST3")
    m_ill.illiquid_assets_pct = 24.9
    res_ill = engine.evaluate("TEST3", m_ill, 100.0, {"TEST3"})
    assert not res_ill.passed_illiquid_assets

    # Price < Net Liquid Assets per share fails
    m_nla = _compliant_metrics("TEST4")
    m_nla.net_liquid_assets_per_share = 120.0
    res_nla = engine.evaluate("TEST4", m_nla, 100.0, {"TEST4"})
    assert not res_nla.passed_net_liquid_assets

    # Conventional banking sector fails core business screen
    m_bank = _compliant_metrics("HBL")
    m_bank.sector = "Commercial Banks"
    res_bank = engine.evaluate("HBL", m_bank, 100.0, {"HBL"})
    assert not res_bank.passed_core_business
    assert not res_bank.is_compliant

    # Dropped from KMI All-Share fails
    res_kmi = engine.evaluate("EFERT", _compliant_metrics("EFERT"), 160.0, set())
    assert not res_kmi.is_compliant
    assert not res_kmi.in_kmi_all_share


def test_fundamental_scorer_signals_and_60_day_review() -> None:
    scorer = FundamentalScorer({"watchlist_review_days": 60})
    assert scorer.is_watchlist_review_due("2026-09-01", date(2026, 11, 28))
    assert not scorer.is_watchlist_review_due("2026-10-15", date(2026, 11, 28))

    engine = ShariahComplianceEngine()
    metrics = _compliant_metrics("EFERT")
    sh = engine.evaluate("EFERT", metrics, 160.0, {"EFERT"}, {"EFERT"})
    quote = StockQuote("EFERT", "dps.psx.com.pk", price=160.0, week_52_high=200.0)
    ev = scorer.evaluate_stock(
        WatchlistEntry("EFERT", "Engro Fertilizers", "Fertilizer"),
        quote,
        metrics,
        sh,
    )
    assert ev.signal == WatchlistSignal.ACCUMULATE
    assert ev.pct_below_52w_high == 20.0
    assert ev.valuation_score >= 60.0
