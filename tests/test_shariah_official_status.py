"""The PSX notice decides Shariah status; our own rules become a visible second opinion."""

from __future__ import annotations

from core.models import FinancialMetrics, ShariahStatus
from screener.shariah_filter import ShariahComplianceEngine


def hubc_metrics() -> FinancialMetrics:
    """HUBC's real ratios from notice PSX/N-1483.

    PSX marks it compliant under an exception it grants; our stricter limits would not.
    """
    return FinancialMetrics(
        ticker="HUBC",
        source="kmi notice",
        sector="Power Generation",
        debt_to_assets_pct=17.76,
        non_compliant_investments_pct=43.27,
        non_compliant_income_pct=7.79,
        illiquid_assets_pct=60.0,
        net_liquid_assets_per_share=5.0,
    )


def clean_metrics() -> FinancialMetrics:
    return FinancialMetrics(
        ticker="EFERT",
        source="kmi notice",
        sector="Fertilizer",
        debt_to_assets_pct=5.62,
        non_compliant_investments_pct=0.83,
        non_compliant_income_pct=0.96,
        illiquid_assets_pct=79.3,
        net_liquid_assets_per_share=-98.51,
    )


def test_without_a_notice_our_own_rules_decide() -> None:
    result = ShariahComplianceEngine({}).evaluate(
        ticker="HUBC", metrics=hubc_metrics(), current_price=200.0, kmi_all_share_tickers={"HUBC"},
    )
    assert result.status is ShariahStatus.NON_COMPLIANT
    assert result.source == "computed"
    assert result.disagreements == []


def test_psx_verdict_wins_and_the_disagreement_is_recorded() -> None:
    result = ShariahComplianceEngine({}).evaluate(
        ticker="HUBC", metrics=hubc_metrics(), current_price=200.0, kmi_all_share_tickers={"HUBC"},
        official_status="Compliant", official_source="PSX notice PSX/N-1483",
    )
    assert result.is_compliant is True
    assert result.status is ShariahStatus.COMPLIANT
    assert result.source == "PSX notice PSX/N-1483"
    assert len(result.disagreements) == 1
    note = result.disagreements[0]
    assert "PSX/N-1483" in note and "NON_COMPLIANT" in note and "43.27" in note
    # The purification rate still comes from the notice's own income ratio.
    assert result.purification_ratio_pct == 7.79


def test_no_disagreement_recorded_when_both_agree() -> None:
    result = ShariahComplianceEngine({}).evaluate(
        ticker="EFERT", metrics=clean_metrics(), current_price=180.0, kmi_all_share_tickers={"EFERT"},
        official_status="Compliant", official_source="PSX notice PSX/N-1483",
    )
    assert result.is_compliant is True
    assert result.disagreements == []
    assert result.source == "PSX notice PSX/N-1483"


def test_psx_can_also_overrule_in_the_strict_direction() -> None:
    result = ShariahComplianceEngine({}).evaluate(
        ticker="EFERT", metrics=clean_metrics(), current_price=180.0, kmi_all_share_tickers={"EFERT"},
        official_status="Non-Compliant", official_source="PSX notice PSX/N-1483",
    )
    assert result.is_compliant is False
    assert result.status is ShariahStatus.NON_COMPLIANT
    assert result.disagreements, "our rules passed it, so the override must be visible"


def test_no_opinion_is_not_treated_as_compliant() -> None:
    result = ShariahComplianceEngine({}).evaluate(
        ticker="NOFIG", metrics=clean_metrics(), current_price=50.0, kmi_all_share_tickers={"NOFIG"},
        official_status="No opinion", official_source="PSX notice PSX/N-1483",
    )
    assert result.is_compliant is False
    assert result.status is ShariahStatus.REVIEW_NEEDED
    assert any("no Shariah opinion" in r for r in result.failure_reasons)


def test_unrecognised_status_falls_back_to_our_own_rules() -> None:
    result = ShariahComplianceEngine({}).evaluate(
        ticker="HUBC", metrics=hubc_metrics(), current_price=200.0, kmi_all_share_tickers={"HUBC"},
        official_status="Mysterious", official_source="PSX notice",
    )
    assert result.source == "computed"
    assert result.status is ShariahStatus.NON_COMPLIANT
