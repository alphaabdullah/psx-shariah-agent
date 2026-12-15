"""Strict PSX-KMI Shariah Compliance Engine (including 2026 <33% debt revision)."""

from __future__ import annotations

from typing import Any

from core.models import FinancialMetrics, ShariahResult, ShariahStatus

DEFAULT_EXCLUDED_SECTORS: tuple[str, ...] = (
    "commercial banks",
    "conventional banks",
    "investment banks",
    "insurance",
    "leasing companies",
    "tobacco",
    "distilleries",
    "alcohol",
    "gambling",
    "adult entertainment",
    "conventional modaraba",
)

DEFAULT_EXCLUDED_KEYWORDS: tuple[str, ...] = (
    "conventional bank",
    "conventional insurance",
    "conventional leasing",
    "alcohol",
    "brewery",
    "distillery",
    "tobacco",
    "cigarette",
    "gambling",
    "casino",
    "adult entertainment",
    "pornography",
    "weapons",
)


class ShariahComplianceEngine:
    """Enforces 100% Shariah compliance using PSX-KMI All Share + 6 quantitative/qualitative screens."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        cfg = config or {}
        self.require_kmi_all_share: bool = bool(cfg.get("require_kmi_all_share", True))
        self.max_debt_to_assets_pct: float = float(cfg.get("max_debt_to_assets_pct", 33.0))
        self.max_non_compliant_investments_pct: float = float(
            cfg.get("max_non_compliant_investments_to_assets_pct", 33.0)
        )
        self.max_non_compliant_income_pct: float = float(
            cfg.get("max_non_compliant_income_to_revenue_pct", 5.0)
        )
        self.min_illiquid_assets_pct: float = float(
            cfg.get("min_illiquid_assets_to_assets_pct", 25.0)
        )
        self.require_price_gte_nla: bool = bool(
            cfg.get("require_price_gte_net_liquid_assets", True)
        )
        self.excluded_sectors = tuple(
            s.lower().strip() for s in cfg.get("excluded_sectors", DEFAULT_EXCLUDED_SECTORS)
        )
        self.excluded_keywords = tuple(
            k.lower().strip() for k in cfg.get("excluded_keywords", DEFAULT_EXCLUDED_KEYWORDS)
        )

    def evaluate(
        self,
        ticker: str,
        metrics: FinancialMetrics,
        current_price: float,
        kmi_all_share_tickers: set[str],
        kmi_30_tickers: set[str] | None = None,
        sector_override: str = "",
        official_status: str | None = None,
        official_source: str = "",
    ) -> ShariahResult:
        """Evaluate all 6 PSX-KMI screens + official KMI All-Share index membership.

        When ``official_status`` is given (from the PSX notice imported on the website) it decides
        the outcome, because that notice is the published authority and includes exceptions PSX
        grants to particular companies. The agent still runs its own screens, and any place where
        its stricter rules disagree is recorded in ``disagreements`` so nothing is hidden.
        ``official_status`` is PSX's wording: "Compliant", "Non-Compliant" or "No opinion".
        """
        symbol = ticker.upper().strip()
        metrics.compute_ratios()
        reasons: list[str] = []

        in_kmi_all = symbol in {t.upper() for t in kmi_all_share_tickers}
        in_kmi_30 = symbol in {t.upper() for t in (kmi_30_tickers or set())}
        if self.require_kmi_all_share and not in_kmi_all:
            reasons.append("Not listed in the latest PSX-KMI All Share Islamic Index.")

        # 1. Core Business Activity
        sector_text = (sector_override or metrics.sector or "").lower().strip()
        desc_text = (metrics.business_description or "").lower().strip()
        combined_text = f"{sector_text} {desc_text}".strip()

        passed_core = True
        if any(excl in sector_text for excl in self.excluded_sectors if sector_text):
            passed_core = False
            reasons.append(f"Excluded non-halal sector: '{sector_override or metrics.sector}'.")
        elif any(kw in combined_text for kw in self.excluded_keywords if combined_text):
            passed_core = False
            reasons.append("Core business description contains excluded non-halal activity.")

        # 2. Interest-Bearing Debt / Total Assets < 33%
        debt_pct = metrics.debt_to_assets_pct
        if debt_pct is None:
            passed_debt = False
            reasons.append("Interest-bearing debt to total assets ratio is unavailable.")
        elif debt_pct >= self.max_debt_to_assets_pct:
            passed_debt = False
            reasons.append(
                f"Interest-bearing debt/assets {debt_pct:.2f}% >= {self.max_debt_to_assets_pct:.1f}% limit."
            )
        else:
            passed_debt = True

        # 3. Non-Compliant Investments / Total Assets < 33%
        nc_inv_pct = metrics.non_compliant_investments_pct
        if nc_inv_pct is None:
            passed_nc_inv = False
            reasons.append("Non-compliant investments to total assets ratio is unavailable.")
        elif nc_inv_pct >= self.max_non_compliant_investments_pct:
            passed_nc_inv = False
            reasons.append(
                f"Non-compliant investments/assets {nc_inv_pct:.2f}% >= "
                f"{self.max_non_compliant_investments_pct:.1f}% limit."
            )
        else:
            passed_nc_inv = True

        # 4. Non-Compliant Income / Total Revenue < 5%
        nc_inc_pct = metrics.non_compliant_income_pct
        if nc_inc_pct is None:
            passed_nc_inc = False
            reasons.append("Non-compliant income to total revenue ratio is unavailable.")
        elif nc_inc_pct >= self.max_non_compliant_income_pct:
            passed_nc_inc = False
            reasons.append(
                f"Non-compliant income/revenue {nc_inc_pct:.2f}% >= "
                f"{self.max_non_compliant_income_pct:.1f}% limit."
            )
        else:
            passed_nc_inc = True

        # 5. Illiquid Assets / Total Assets >= 25%
        illiquid_pct = metrics.illiquid_assets_pct
        if illiquid_pct is None:
            passed_illiquid = False
            reasons.append("Illiquid assets to total assets ratio is unavailable.")
        elif illiquid_pct < self.min_illiquid_assets_pct:
            passed_illiquid = False
            reasons.append(
                f"Illiquid assets/assets {illiquid_pct:.2f}% < "
                f"{self.min_illiquid_assets_pct:.1f}% minimum."
            )
        else:
            passed_illiquid = True

        # 6. Market Price >= Net Liquid Assets per Share
        nla = metrics.net_liquid_assets_per_share
        if not self.require_price_gte_nla:
            passed_nla = True
        elif nla is None:
            passed_nla = False
            reasons.append("Net liquid assets per share is unavailable.")
        elif current_price < nla:
            passed_nla = False
            reasons.append(
                f"Market price PKR {current_price:.2f} < Net Liquid Assets/share PKR {nla:.2f}."
            )
        else:
            passed_nla = True

        all_six_passed = (
            passed_core
            and passed_debt
            and passed_nc_inv
            and passed_nc_inc
            and passed_illiquid
            and passed_nla
        )
        is_compliant = all_six_passed and (in_kmi_all or not self.require_kmi_all_share)

        if is_compliant:
            status = ShariahStatus.COMPLIANT
        elif in_kmi_all and passed_core and (
            debt_pct is None or nc_inv_pct is None or nc_inc_pct is None or illiquid_pct is None or nla is None
        ) and not (
            (debt_pct is not None and debt_pct >= self.max_debt_to_assets_pct)
            or (nc_inv_pct is not None and nc_inv_pct >= self.max_non_compliant_investments_pct)
            or (nc_inc_pct is not None and nc_inc_pct >= self.max_non_compliant_income_pct)
            or (illiquid_pct is not None and illiquid_pct < self.min_illiquid_assets_pct)
            or (nla is not None and current_price < nla)
        ):
            # Listed on KMI All-Share, no threshold breached, but incomplete filing ratios -> review needed
            status = ShariahStatus.REVIEW_NEEDED
        else:
            status = ShariahStatus.NON_COMPLIANT

        purification_ratio = round(max(0.0, nc_inc_pct or 0.0), 4)

        # PSX's published verdict decides. Keep a note of wherever our own rules would differ.
        verdict_source = "computed"
        disagreements: list[str] = []
        official = (official_status or "").strip().lower()
        if official:
            verdict_source = official_source or "PSX notice"
            own_status = status
            if official == "compliant":
                is_compliant, status = True, ShariahStatus.COMPLIANT
            elif official in {"non-compliant", "noncompliant"}:
                is_compliant, status = False, ShariahStatus.NON_COMPLIANT
            elif official in {"no opinion", "unknown"}:
                is_compliant, status = False, ShariahStatus.REVIEW_NEEDED
                reasons.append("The PSX notice gives no Shariah opinion for this company.")
            else:
                verdict_source = "computed"

            if verdict_source != "computed" and own_status != status:
                breaches = [r for r in reasons if "limit" in r or "unavailable" in r]
                detail = f" Our rules said {own_status.value}" + (
                    f": {breaches[0]}" if breaches else "."
                )
                disagreements.append(
                    f"{verdict_source} says {official_status}, which is being followed.{detail}"
                )

        return ShariahResult(
            ticker=symbol,
            is_compliant=is_compliant,
            status=status,
            in_kmi_all_share=in_kmi_all,
            in_kmi_30=in_kmi_30,
            passed_core_business=passed_core,
            passed_debt_ratio=passed_debt,
            passed_non_compliant_investments=passed_nc_inv,
            passed_non_compliant_income=passed_nc_inc,
            passed_illiquid_assets=passed_illiquid,
            passed_net_liquid_assets=passed_nla,
            debt_to_assets_pct=round(debt_pct, 2) if debt_pct is not None else None,
            non_compliant_investments_pct=round(nc_inv_pct, 2) if nc_inv_pct is not None else None,
            non_compliant_income_pct=round(nc_inc_pct, 2) if nc_inc_pct is not None else None,
            illiquid_assets_pct=round(illiquid_pct, 2) if illiquid_pct is not None else None,
            purification_ratio_pct=purification_ratio,
            source=verdict_source,
            disagreements=disagreements,
            failure_reasons=reasons,
        )
