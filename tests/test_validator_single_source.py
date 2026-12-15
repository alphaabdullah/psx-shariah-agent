"""PSX is the only working price source, so one answer must not raise a warning on every ticker."""

from __future__ import annotations

from datetime import datetime

from core.market_calendar import PKT
from core.models import StockQuote
from scrapers.validator import DataIntegrityValidator


def quote(source: str, price: float) -> StockQuote:
    return StockQuote(
        ticker="EFERT",
        price=price,
        source=source,
        prev_close=price * 0.995,   # daily_change_pct is worked out from this
        timestamp=datetime.now(tz=PKT),
    )


def test_one_source_is_accepted_when_that_is_all_we_use() -> None:
    result = DataIntegrityValidator(min_price_sources=1).validate_ticker(
        ticker="EFERT", quotes=[quote("psxdata", 180.0)],
    )
    assert result.passed is True
    assert result.status_flag == "PASS"
    assert result.reasons == []
    assert result.consensus_price == 180.0
    assert result.sources_checked == ["psxdata"]


def test_one_source_still_warns_when_two_are_expected() -> None:
    result = DataIntegrityValidator(min_price_sources=2).validate_ticker(
        ticker="EFERT", quotes=[quote("psxdata", 180.0)],
    )
    assert result.passed is False
    assert "at least 2 sources" in result.reasons[0]


def test_sources_that_disagree_still_warn_loudly() -> None:
    """Relaxing the count must not stop a genuine mismatch being caught."""
    result = DataIntegrityValidator(min_price_sources=1).validate_ticker(
        ticker="EFERT", quotes=[quote("psxdata", 180.0), quote("other", 220.0)],
    )
    assert result.passed is False
    assert any("discrepancy" in r for r in result.reasons)


def test_no_price_at_all_is_always_a_warning() -> None:
    result = DataIntegrityValidator(min_price_sources=1).validate_ticker(ticker="EFERT", quotes=[])
    assert result.passed is False
    assert result.consensus_price is None
    assert "No valid price quotes" in result.reasons[0]
