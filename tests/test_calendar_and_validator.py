"""Unit tests for PSXMarketCalendar and DataIntegrityValidator."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from core.market_calendar import PKT, PSXMarketCalendar
from core.models import CorporateAnnouncement, StockQuote
from scrapers.validator import DataIntegrityValidator


def test_market_calendar_trading_and_holidays() -> None:
    cal = PSXMarketCalendar(holidays=["2026-08-14"])
    # Friday 2026-08-14 is Independence Day -> holiday
    ok, reason = cal.is_trading_day(date(2026, 8, 14))
    assert not ok
    assert "holiday" in reason.lower()

    # Thursday 2026-08-13 -> trading day
    ok, _ = cal.is_trading_day(date(2026, 8, 13))
    assert ok

    # Saturday 2026-08-15 -> weekend & weekly digest day
    ok, reason = cal.is_trading_day(date(2026, 8, 15))
    assert not ok
    assert "weekend" in reason.lower()
    assert cal.is_weekly_digest_day(date(2026, 8, 15))


def test_validator_passes_when_two_sources_agree() -> None:
    now = datetime(2026, 11, 26, 16, 45, tzinfo=PKT)
    validator = DataIntegrityValidator(max_price_discrepancy_pct=1.5)
    res = validator.validate_ticker(
        "EFERT",
        quotes=[
            StockQuote("EFERT", "dps.psx.com.pk", price=160.0, prev_close=158.0, timestamp=now),
            StockQuote("EFERT", "scstrade.com", price=161.2, prev_close=158.0, timestamp=now),
        ],
        reference_time=now,
    )
    assert res.passed
    assert res.status_flag == "PASS"
    assert res.consensus_price == 160.6


def test_validator_flags_discrepancy_over_1_5_pct() -> None:
    now = datetime(2026, 11, 26, 16, 45, tzinfo=PKT)
    validator = DataIntegrityValidator(max_price_discrepancy_pct=1.5)
    res = validator.validate_ticker(
        "LUCK",
        quotes=[
            StockQuote("LUCK", "dps.psx.com.pk", price=800.0, timestamp=now),
            StockQuote("LUCK", "scstrade.com", price=830.0, timestamp=now),
        ],
        reference_time=now,
    )
    assert not res.passed
    assert res.status_flag == "DATA_INTEGRITY_WARNING"
    assert any("discrepancy" in r.lower() for r in res.reasons)


def test_validator_flags_stale_and_unverified_large_move() -> None:
    now = datetime(2026, 11, 26, 16, 45, tzinfo=PKT)
    stale_ts = now - timedelta(hours=96)
    validator = DataIntegrityValidator(max_unverified_daily_move_pct=20.0, max_quote_age_hours=72)

    # Without corporate announcement -> warning
    res = validator.validate_ticker(
        "SYS",
        quotes=[
            StockQuote("SYS", "dps.psx.com.pk", price=125.0, prev_close=100.0, timestamp=stale_ts),
            StockQuote("SYS", "investify.pk", price=125.2, prev_close=100.0, timestamp=now),
        ],
        announcements=[],
        reference_time=now,
    )
    assert not res.passed
    assert res.status_flag == "DATA_INTEGRITY_WARNING"
    assert len(res.reasons) == 2

    # Fresh quotes + verified corporate action -> PASS
    res_ok = validator.validate_ticker(
        "SYS",
        quotes=[
            StockQuote("SYS", "dps.psx.com.pk", price=125.0, prev_close=100.0, timestamp=now),
            StockQuote("SYS", "investify.pk", price=125.2, prev_close=100.0, timestamp=now),
        ],
        announcements=[
            CorporateAnnouncement(
                ticker="SYS",
                title="100% Bonus & Stock Split Announcement",
                announced_at=now,
                explains_large_move=True,
            )
        ],
        reference_time=now,
    )
    assert res_ok.passed
