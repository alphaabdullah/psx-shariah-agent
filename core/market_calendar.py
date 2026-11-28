"""PSX Market Calendar and PKT (Asia/Karachi, UTC+5) scheduling utilities."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def get_pkt_timezone() -> timezone | ZoneInfo:
    """Return Asia/Karachi ZoneInfo, falling back to fixed UTC+5 if tzdata is missing."""
    try:
        return ZoneInfo("Asia/Karachi")
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=5), name="PKT")


PKT = get_pkt_timezone()


def now_pkt() -> datetime:
    """Return current timezone-aware datetime in PKT (UTC+5)."""
    return datetime.now(tz=PKT)


class PSXMarketCalendar:
    """Validates PSX trading days (Monday-Friday excluding Pakistan public/bank holidays)."""

    def __init__(
        self,
        holidays: list[str] | set[str] | None = None,
        trading_days: list[int] | None = None,
        weekly_digest_day: int = 5,
    ) -> None:
        self.holidays: set[date] = set()
        for item in holidays or []:
            if isinstance(item, date):
                self.holidays.add(item)
            else:
                self.holidays.add(date.fromisoformat(str(item).strip()))
        self.trading_days = set(trading_days if trading_days is not None else [0, 1, 2, 3, 4])
        self.weekly_digest_day = weekly_digest_day

    def is_trading_day(self, check_date: date | datetime | None = None) -> tuple[bool, str]:
        """Return (True, reason) if check_date is a valid PSX trading day, else (False, reason)."""
        target = self._to_date(check_date)
        if target.weekday() not in self.trading_days:
            return False, f"{target.isoformat()} is a weekend ({target.strftime('%A')})."
        if target in self.holidays:
            return False, f"{target.isoformat()} is a Pakistan public/bank holiday."
        return True, f"{target.isoformat()} is a valid PSX trading day."

    def is_weekly_digest_day(self, check_date: date | datetime | None = None) -> bool:
        """Return True when check_date is the configured weekly digest day (Saturday by default)."""
        target = self._to_date(check_date)
        return target.weekday() == self.weekly_digest_day

    def last_trading_day(self, reference: date | datetime | None = None) -> date:
        """Return the most recent valid trading day on or before reference."""
        cursor = self._to_date(reference)
        for _ in range(14):
            ok, _ = self.is_trading_day(cursor)
            if ok:
                return cursor
            cursor -= timedelta(days=1)
        return cursor

    @staticmethod
    def _to_date(value: date | datetime | None) -> date:
        if value is None:
            return now_pkt().date()
        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.date()
            return value.astimezone(PKT).date()
        return value
