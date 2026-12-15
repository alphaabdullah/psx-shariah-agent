"""Tests for reading the documents confirmed on the website (web/data)."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import pytest

from storage.documents import DocumentStoreError, load_kmi_list

REAL_NOTICE = Path(__file__).resolve().parents[1] / "web" / "data" / "kmi.json"


def _write(tmp_path: Path, payload: object) -> Path:
    target = tmp_path / "kmi.json"
    target.write_text(json.dumps(payload), encoding="utf-8")
    return target


def _notice(**overrides) -> dict:
    payload = {
        "meta": {
            "noticeNo": "PSX/N-1483",
            "effective": "December 01, 2026",
            "accountsPeriod": "June 30, 2026",
            "kind": "KMI All Share",
            "statedConstituents": 2,
        },
        "rows": [
            {"ticker": "EFERT", "name": "Engro Fertilizers", "kind": "Company", "status": "Compliant",
             "debtToAssetsPct": 5.62, "nonCompliantIncomePct": 0.96, "illiquidAssetsPct": 79.3,
             "netLiquidAssetsPerShare": -98.51, "provisionalPurification": True, "ratingStars": 4},
            {"ticker": "hubc", "name": "Hub Power", "kind": "Company", "status": "Compliant",
             "debtToAssetsPct": 17.76, "nonCompliantIncomePct": 7.79, "hasExceptionNote": True},
            {"ticker": "CONV", "name": "A Conventional Bank", "kind": "Company", "status": "Non-Compliant",
             "debtToAssetsPct": 60.0},
            {"ticker": "NOFIG", "name": "No Ratios Ltd", "kind": "Company", "status": "No opinion"},
            {"ticker": "MIIETF", "name": "Mahaana Islamic Index ETF", "kind": "ETF", "status": "Compliant"},
        ],
        "kmi30": ["EFERT"],
        "savedAt": "2026-12-13T08:00:25.140Z",
    }
    payload.update(overrides)
    return payload


def test_missing_file_is_not_an_error(tmp_path: Path) -> None:
    # Nothing imported on the website yet is a normal state, not a failure.
    assert load_kmi_list(tmp_path / "kmi.json") is None


def test_reads_companies_ratios_and_meta(tmp_path: Path) -> None:
    kmi = load_kmi_list(_write(tmp_path, _notice()))
    assert kmi is not None
    assert kmi.notice_no == "PSX/N-1483"
    assert kmi.accounts_period == "June 30, 2026"
    assert len(kmi.companies) == 5

    efert = kmi.get("efert")                      # lookup ignores case
    assert efert.status == "Compliant"
    assert efert.is_compliant
    assert efert.debt_to_assets_pct == 5.62
    assert efert.net_liquid_assets_per_share == -98.51
    assert efert.purification_rate_pct == 0.96
    assert efert.provisional_purification is True
    assert efert.rating_stars == 4

    assert kmi.get("HUBC").has_exception_note is True   # ticker was lowercase in the file
    assert kmi.get("NOFIG").is_compliant is False       # "No opinion" is not compliance
    assert kmi.get("NOTLISTED") is None


def test_etfs_count_for_compliance_but_not_as_index_members(tmp_path: Path) -> None:
    kmi = load_kmi_list(_write(tmp_path, _notice()))
    assert "MIIETF" in kmi.compliant_tickers          # you may hold it, and it is halal
    assert "MIIETF" not in kmi.index_constituents     # but it is not a constituent company
    assert kmi.index_constituents == {"EFERT", "HUBC"}
    assert len(kmi.index_constituents) == kmi.stated_constituents
    assert kmi.kmi_30 == {"EFERT"}


def test_age_and_staleness(tmp_path: Path) -> None:
    kmi = load_kmi_list(_write(tmp_path, _notice()))
    assert kmi.saved_at == datetime(2026, 12, 13, 8, 0, 25, 140000)
    assert kmi.age_days(date(2026, 12, 14)) == 1
    assert kmi.is_stale(months=7, today=date(2026, 12, 14)) is False
    assert kmi.is_stale(months=7, today=date(2027, 9, 1)) is True

    undated = load_kmi_list(_write(tmp_path, _notice(savedAt=None)))
    assert undated.age_days() is None
    assert undated.is_stale() is False               # unknown age must not raise a false alarm


def test_damaged_files_say_so_rather_than_returning_nothing(tmp_path: Path) -> None:
    broken = tmp_path / "kmi.json"
    broken.write_text("{ not json", encoding="utf-8")
    with pytest.raises(DocumentStoreError, match="not readable JSON"):
        load_kmi_list(broken)

    with pytest.raises(DocumentStoreError, match="no company rows"):
        load_kmi_list(_write(tmp_path, _notice(rows=[])))

    with pytest.raises(DocumentStoreError, match="none had a ticker"):
        load_kmi_list(_write(tmp_path, _notice(rows=[{"name": "Nameless"}])))


def test_odd_values_do_not_crash_the_reader(tmp_path: Path) -> None:
    kmi = load_kmi_list(_write(tmp_path, _notice(rows=[
        {"ticker": "ODD", "status": "Compliant", "debtToAssetsPct": "not a number",
         "nonCompliantIncomePct": None, "ratingStars": "NR", "sharePrice": "0.00"},
        "a string where a row should be",
    ])))
    odd = kmi.get("ODD")
    assert odd.debt_to_assets_pct is None
    assert odd.rating_stars is None
    assert odd.share_price == 0.0
    assert odd.name == ""
    assert len(kmi.companies) == 1


@pytest.mark.skipif(not REAL_NOTICE.is_file(), reason="no notice imported on this machine yet")
def test_the_notice_actually_imported_on_this_machine() -> None:
    """Runs against your real web/data/kmi.json when it exists."""
    kmi = load_kmi_list(REAL_NOTICE)
    assert kmi is not None
    assert len(kmi.companies) > 100, "a full notice should hold hundreds of companies"
    # PSX states how many constituents the index has; our count of compliant non-ETFs must match.
    if kmi.stated_constituents:
        assert len(kmi.index_constituents) == kmi.stated_constituents


# --------------------------------------------------------------------------------------------
# Company dossiers
# --------------------------------------------------------------------------------------------

from storage.documents import load_dossier, load_dossiers  # noqa: E402

DOSSIER_DIR = Path(__file__).resolve().parents[1] / "web" / "data" / "dossiers"


def _figure(current: float, confirmation: str = "cross-checked", **extra) -> dict:
    return {"current": current, "currentPkr": current, "unit": "rupees",
            "confirmation": confirmation, **extra}


def _dossier(tmp_path: Path, **overrides) -> Path:
    payload = {
        "ticker": "EFERT",
        "documents": [
            {"id": "a1", "kind": "annual", "period": "FY2025", "scope": "standalone",
             "added": "2026-01-02T10:00:00.000Z",
             "metrics": {
                 "totalAssets": _figure(500.0, prior=450.0, priorPkr=450.0),
                 "revenue": _figure(200.0, "reviewed"),
                 "cash": _figure(25.0, "unchecked"),
             }},
            {"id": "a2", "kind": "annual", "period": "FY2026",
             "added": "2026-12-01T10:00:00.000Z",
             "metrics": {"totalAssets": _figure(600.0), "eps": _figure(10.5, "exact-match")}},
            {"id": "q1", "kind": "quarterly", "period": "Q1 FY2027",
             "added": "2026-12-10T10:00:00.000Z",
             "metrics": {"revenue": _figure(80.0, "reviewed")}},
        ],
        "position": {"shares": 1000, "avgPrice": 16.4},
    }
    payload.update(overrides)
    target = tmp_path / "EFERT.json"
    target.write_text(json.dumps(payload), encoding="utf-8")
    return target


def test_reads_position_and_documents(tmp_path: Path) -> None:
    dossier = load_dossier(_dossier(tmp_path))
    assert dossier.ticker == "EFERT"
    assert dossier.shares == 1000
    assert dossier.avg_price == 16.4
    assert len(dossier.documents) == 3


def test_latest_report_wins_and_quarterly_overlays_annual(tmp_path: Path) -> None:
    dossier = load_dossier(_dossier(tmp_path))
    assert dossier.latest("annual").period == "FY2026"
    assert dossier.latest("quarterly").period == "Q1 FY2027"

    figures = dossier.confirmed_figures()
    assert figures["totalAssets"].value == 600.0          # FY2026, not FY2025
    assert figures["revenue"].value == 80.0               # the quarterly overlays the annual
    assert figures["eps"].value == 10.5


def test_only_confirmed_figures_reach_the_agent(tmp_path: Path) -> None:
    payload_path = _dossier(tmp_path, documents=[
        {"id": "a1", "kind": "annual", "period": "FY2026", "metrics": {
            "totalAssets": _figure(500.0, "cross-checked"),
            "totalEquity": _figure(300.0, "reviewed"),
            "revenue": _figure(200.0, "exact-match"),
            "cash": _figure(25.0, "unchecked"),
            "eps": _figure(10.5, ""),                      # no confirmation recorded at all
        }},
    ])
    dossier = load_dossier(payload_path)
    assert sorted(dossier.confirmed_figures()) == ["revenue", "totalAssets", "totalEquity"]
    assert dossier.unchecked_count() == 2
    assert dossier.has_confirmed_figures is True


def test_growth_is_worked_out_from_the_two_years(tmp_path: Path) -> None:
    figure = load_dossier(_dossier(tmp_path)).documents[0].figures["totalAssets"]
    assert round(figure.growth_pct, 2) == round((500 - 450) / 450 * 100, 2)
    assert load_dossier(_dossier(tmp_path)).documents[1].figures["totalAssets"].growth_pct is None


def test_missing_and_damaged_dossiers(tmp_path: Path) -> None:
    assert load_dossier(tmp_path / "NOPE.json") is None
    assert load_dossiers(tmp_path / "no-such-folder") == {}
    broken = tmp_path / "BAD.json"
    broken.write_text("{oops", encoding="utf-8")
    with pytest.raises(DocumentStoreError):
        load_dossier(broken)


def test_loads_a_whole_folder(tmp_path: Path) -> None:
    _dossier(tmp_path)
    (tmp_path / "ABOT.json").write_text(json.dumps({"ticker": "ABOT", "documents": []}), encoding="utf-8")
    everything = load_dossiers(tmp_path)
    assert sorted(everything) == ["ABOT", "EFERT"]
    assert everything["ABOT"].has_confirmed_figures is False


@pytest.mark.skipif(not DOSSIER_DIR.is_dir(), reason="no company saved on this machine yet")
def test_the_dossiers_actually_saved_on_this_machine() -> None:
    for ticker, dossier in load_dossiers(DOSSIER_DIR).items():
        assert ticker == ticker.upper()
        for document in dossier.documents:
            assert document.kind in {"annual", "quarterly"}
            for figure in document.figures.values():
                assert figure.value is not None
