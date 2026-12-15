"""Reads the documents you confirmed on the PSX Research Desk website.

The website writes plain JSON files into web/data/ when you confirm a document:

    web/data/kmi.json               the PSX KMI re-composition notice you imported
    web/data/dossiers/<TICKER>.json the figures you confirmed from a company's reports

This module turns those files into Python objects for the agent. It is the handoff between the
two halves of the project: the website is the input desk, the agent is the brain.

Nothing here touches the network, and nothing here makes a judgement. It reads, validates shape,
and reports plainly when a file is missing, damaged or out of date. Deciding what to do about
that is the agent's job.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

__all__ = [
    "DocumentStoreError",
    "KmiCompany",
    "KmiList",
    "load_kmi_list",
]

# Statuses exactly as the website records them, from the notice itself.
STATUS_COMPLIANT = "Compliant"
STATUS_NON_COMPLIANT = "Non-Compliant"
STATUS_NO_OPINION = "No opinion"


class DocumentStoreError(RuntimeError):
    """A file in web/data exists but could not be understood."""


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # drop NaN


def _as_text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


@dataclass(frozen=True, slots=True)
class KmiCompany:
    """One company's row in the PSX notice, exactly as PSX published it."""

    ticker: str
    name: str
    kind: str                                  # Company / ETF / REIT / Islamic financial institution
    status: str                                # Compliant / Non-Compliant / No opinion / Unknown
    debt_to_assets_pct: float | None = None
    non_compliant_investments_pct: float | None = None
    non_compliant_income_pct: float | None = None
    illiquid_assets_pct: float | None = None
    net_liquid_assets_per_share: float | None = None
    share_price: float | None = None
    rating_stars: int | None = None
    provisional_purification: bool = False     # the ratio is provisional (a "*" in the notice)
    has_exception_note: bool = False           # PSX granted this company a specific exception

    @property
    def is_compliant(self) -> bool:
        return self.status == STATUS_COMPLIANT

    @property
    def is_fund(self) -> bool:
        """ETFs appear in the notice but are not index constituents."""
        return self.kind.upper() == "ETF"

    @property
    def purification_rate_pct(self) -> float | None:
        """Share of income to give away: the notice's non-compliant income ratio."""
        return self.non_compliant_income_pct


@dataclass(frozen=True, slots=True)
class KmiList:
    """A whole PSX KMI notice as imported and confirmed on the website."""

    companies: dict[str, KmiCompany]
    notice_no: str = ""
    effective: str = ""
    accounts_period: str = ""
    kind: str = ""
    stated_constituents: int | None = None
    saved_at: datetime | None = None
    source_path: Path | None = None
    kmi_30: frozenset[str] = field(default_factory=frozenset)

    def get(self, ticker: str) -> KmiCompany | None:
        return self.companies.get(ticker.upper().strip())

    @property
    def compliant_tickers(self) -> frozenset[str]:
        """Everything PSX marks compliant, funds included. This is the Shariah gate."""
        return frozenset(t for t, c in self.companies.items() if c.is_compliant)

    @property
    def index_constituents(self) -> frozenset[str]:
        """Compliant companies excluding ETFs, which are listed but are not index members."""
        return frozenset(t for t, c in self.companies.items() if c.is_compliant and not c.is_fund)

    def age_days(self, today: date | None = None) -> int | None:
        """How long ago the notice was imported. None when the file records no date."""
        if self.saved_at is None:
            return None
        return ((today or date.today()) - self.saved_at.date()).days

    def is_stale(self, months: float = 7.0, today: date | None = None) -> bool:
        """PSX re-composes roughly twice a year, so an old notice means stale Shariah status."""
        age = self.age_days(today)
        return age is not None and age > months * 30.44

    def summary(self) -> str:
        counts = {
            "compliant": len(self.compliant_tickers),
            "non-compliant": sum(1 for c in self.companies.values() if c.status == STATUS_NON_COMPLIANT),
            "no opinion": sum(1 for c in self.companies.values() if c.status == STATUS_NO_OPINION),
        }
        parts = ", ".join(f"{v} {k}" for k, v in counts.items())
        return f"{self.notice_no or 'KMI notice'} ({self.accounts_period or 'period unknown'}): {parts}"


def _parse_saved_at(raw: Any) -> datetime | None:
    text = _as_text(raw)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc).replace(tzinfo=None) if parsed.tzinfo else parsed


def _company_from_row(row: dict[str, Any]) -> KmiCompany | None:
    ticker = _as_text(row.get("ticker")).upper()
    if not ticker:
        return None
    stars = row.get("ratingStars")
    return KmiCompany(
        ticker=ticker,
        name=_as_text(row.get("name")),
        kind=_as_text(row.get("kind")) or "Company",
        status=_as_text(row.get("status")) or "Unknown",
        debt_to_assets_pct=_as_float(row.get("debtToAssetsPct")),
        non_compliant_investments_pct=_as_float(row.get("nonCompliantInvestmentsPct")),
        non_compliant_income_pct=_as_float(row.get("nonCompliantIncomePct")),
        illiquid_assets_pct=_as_float(row.get("illiquidAssetsPct")),
        net_liquid_assets_per_share=_as_float(row.get("netLiquidAssetsPerShare")),
        share_price=_as_float(row.get("sharePrice")),
        rating_stars=int(stars) if isinstance(stars, (int, float)) and not isinstance(stars, bool) else None,
        provisional_purification=bool(row.get("provisionalPurification")),
        has_exception_note=bool(row.get("hasExceptionNote")),
    )


def load_kmi_list(path: str | Path) -> KmiList | None:
    """Load web/data/kmi.json.

    Returns None when the file does not exist, which simply means nothing has been imported on
    the website yet. Raises DocumentStoreError when the file exists but cannot be understood,
    because silently carrying on with scraped data would hide a real problem.
    """
    file_path = Path(path)
    if not file_path.is_file():
        return None

    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DocumentStoreError(f"{file_path} is not readable JSON: {exc}") from exc
    except OSError as exc:
        raise DocumentStoreError(f"{file_path} could not be opened: {exc}") from exc

    if not isinstance(payload, dict):
        raise DocumentStoreError(f"{file_path} should hold an object, found {type(payload).__name__}.")

    rows = payload.get("rows")
    if not isinstance(rows, list) or not rows:
        raise DocumentStoreError(f"{file_path} holds no company rows. Re-import the notice on the website.")

    companies: dict[str, KmiCompany] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        company = _company_from_row(row)
        if company is not None:
            companies[company.ticker] = company

    if not companies:
        raise DocumentStoreError(f"{file_path} holds rows but none had a ticker.")

    meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
    stated = meta.get("statedConstituents")
    kmi30 = payload.get("kmi30")

    return KmiList(
        companies=companies,
        notice_no=_as_text(meta.get("noticeNo")),
        effective=_as_text(meta.get("effective")),
        accounts_period=_as_text(meta.get("accountsPeriod")),
        kind=_as_text(meta.get("kind")),
        stated_constituents=int(stated) if isinstance(stated, (int, float)) and not isinstance(stated, bool) else None,
        saved_at=_parse_saved_at(payload.get("savedAt")),
        source_path=file_path,
        kmi_30=frozenset(_as_text(t).upper() for t in kmi30 if _as_text(t)) if isinstance(kmi30, list) else frozenset(),
    )


# --------------------------------------------------------------------------------------------
# Company dossiers: the figures you confirmed from annual and quarterly reports.
# --------------------------------------------------------------------------------------------

# How a figure earned its place. Everything except "unchecked" was either proven by arithmetic,
# read from a text PDF where nothing could be misread, or looked at by you.
CONFIRMED_LEVELS = frozenset({"cross-checked", "exact-match", "reviewed"})
UNCHECKED = "unchecked"


@dataclass(frozen=True, slots=True)
class Figure:
    """One confirmed number from a report, in rupees."""

    metric: str
    label: str
    current: float
    prior: float | None = None
    current_pkr: float | None = None
    prior_pkr: float | None = None
    unit: str | None = None
    page: int | None = None
    line: str = ""
    scope: str = "standalone"
    confirmation: str = UNCHECKED
    confirmed_at: str = ""

    @property
    def is_confirmed(self) -> bool:
        """True when you checked it, or the arithmetic did."""
        return self.confirmation in CONFIRMED_LEVELS

    @property
    def value(self) -> float | None:
        """This year's figure in rupees."""
        return self.current_pkr if self.current_pkr is not None else self.current

    @property
    def prior_value(self) -> float | None:
        return self.prior_pkr if self.prior_pkr is not None else self.prior

    @property
    def growth_pct(self) -> float | None:
        now, before = self.value, self.prior_value
        if now is None or not before:
            return None
        return (now - before) / abs(before) * 100.0


@dataclass(frozen=True, slots=True)
class ReportDocument:
    """One annual or quarterly report you entered figures from."""

    id: str
    kind: str                      # "annual" or "quarterly"
    period: str                    # as you typed it, e.g. FY2026 or Q1 FY2027
    figures: dict[str, Figure]
    scope: str = "standalone"      # standalone or consolidated
    filename: str = ""
    added: datetime | None = None

    @property
    def period_year(self) -> int:
        """Best guess at the year, for ordering. 0 when the period has no year in it."""
        import re

        match = re.search(r"(20\d{2})", self.period or "")
        return int(match.group(1)) if match else 0

    def confirmed(self) -> dict[str, Figure]:
        return {name: fig for name, fig in self.figures.items() if fig.is_confirmed}

    def confirmation_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for fig in self.figures.values():
            counts[fig.confirmation] = counts.get(fig.confirmation, 0) + 1
        return counts


@dataclass(frozen=True, slots=True)
class Dossier:
    """Everything the website holds for one company."""

    ticker: str
    documents: list[ReportDocument] = field(default_factory=list)
    shares: float = 0.0
    avg_price: float | None = None
    source_path: Path | None = None

    def latest(self, kind: str = "annual") -> ReportDocument | None:
        """Most recent report of a kind, by the period you typed, then by when it was added."""
        matching = [d for d in self.documents if d.kind == kind]
        if not matching:
            return None
        return max(matching, key=lambda d: (d.period_year, d.added or datetime.min))

    def confirmed_figures(self) -> dict[str, Figure]:
        """Confirmed figures, the latest annual report overlaid with any newer quarterly one."""
        merged: dict[str, Figure] = {}
        annual = self.latest("annual")
        quarterly = self.latest("quarterly")
        for document in (annual, quarterly):
            if document is not None:
                merged.update(document.confirmed())
        return merged

    @property
    def has_confirmed_figures(self) -> bool:
        return bool(self.confirmed_figures())

    def unchecked_count(self) -> int:
        return sum(
            1
            for document in (self.latest("annual"), self.latest("quarterly"))
            if document is not None
            for fig in document.figures.values()
            if not fig.is_confirmed
        )


def _figure_from(name: str, raw: Any) -> Figure | None:
    if not isinstance(raw, dict):
        return None
    current = _as_float(raw.get("current"))
    if current is None:
        return None
    page = raw.get("page")
    return Figure(
        metric=_as_text(raw.get("metric")) or name,
        label=_as_text(raw.get("label")) or name,
        current=current,
        prior=_as_float(raw.get("prior")),
        current_pkr=_as_float(raw.get("currentPkr")),
        prior_pkr=_as_float(raw.get("priorPkr")),
        unit=_as_text(raw.get("unit")) or None,
        page=int(page) if isinstance(page, (int, float)) and not isinstance(page, bool) else None,
        line=_as_text(raw.get("line")),
        scope=_as_text(raw.get("scope")) or "standalone",
        confirmation=_as_text(raw.get("confirmation")) or UNCHECKED,
        confirmed_at=_as_text(raw.get("confirmedAt")),
    )


def load_dossier(path: str | Path) -> Dossier | None:
    """Load one web/data/dossiers/<TICKER>.json file."""
    file_path = Path(path)
    if not file_path.is_file():
        return None

    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DocumentStoreError(f"{file_path} is not readable JSON: {exc}") from exc
    except OSError as exc:
        raise DocumentStoreError(f"{file_path} could not be opened: {exc}") from exc

    if not isinstance(payload, dict):
        raise DocumentStoreError(f"{file_path} should hold an object, found {type(payload).__name__}.")

    ticker = _as_text(payload.get("ticker")).upper() or file_path.stem.upper()
    documents: list[ReportDocument] = []
    for raw in payload.get("documents") or []:
        if not isinstance(raw, dict):
            continue
        figures = {
            name: fig
            for name, value in (raw.get("metrics") or {}).items()
            if (fig := _figure_from(name, value)) is not None
        }
        documents.append(
            ReportDocument(
                id=_as_text(raw.get("id")),
                kind=_as_text(raw.get("kind")) or "annual",
                period=_as_text(raw.get("period")),
                figures=figures,
                scope=_as_text(raw.get("scope")) or "standalone",
                filename=_as_text(raw.get("filename")),
                added=_parse_saved_at(raw.get("added")),
            )
        )

    position = payload.get("position") if isinstance(payload.get("position"), dict) else {}
    return Dossier(
        ticker=ticker,
        documents=documents,
        shares=_as_float(position.get("shares")) or 0.0,
        avg_price=_as_float(position.get("avgPrice")),
        source_path=file_path,
    )


def load_dossiers(directory: str | Path) -> dict[str, Dossier]:
    """Load every company dossier in web/data/dossiers. Unreadable ones are skipped loudly."""
    folder = Path(directory)
    if not folder.is_dir():
        return {}
    found: dict[str, Dossier] = {}
    for file_path in sorted(folder.glob("*.json")):
        dossier = load_dossier(file_path)
        if dossier is not None:
            found[dossier.ticker] = dossier
    return found
