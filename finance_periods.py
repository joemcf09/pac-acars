"""UTC reporting boundaries shared by every Finance Center report."""
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import re

UTC = timezone.utc
DAY = timedelta(days=1)
EARLIEST = date(2000, 1, 1)


def midnight(day):
    return datetime.combine(day, datetime.min.time(), UTC)


def shift_month(value, months):
    year, month = divmod(value.year * 12 + value.month - 1 + months, 12)
    return value.replace(year=year, month=month + 1,
                         day=min(value.day, monthrange(year, month + 1)[1]))


def quarter_start(value):
    return value.replace(month=(value.month - 1) // 3 * 3 + 1, day=1)


@dataclass(frozen=True)
class Period:
    start: datetime
    end: datetime
    planned_end: datetime
    label: str

    @property
    def bounds(self):
        return (self.start.timestamp(), self.end.timestamp())

    @property
    def months(self):
        elapsed = 0
        cursor = self.start
        while cursor < self.end:
            first = cursor.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            following = shift_month(first, 1)
            stop = min(following, self.end)
            elapsed += (stop - cursor) / (following - first)
            cursor = stop
        return elapsed

    def metadata(self):
        return {"label": self.label, "start": self.start.isoformat(), "end": self.end.isoformat(),
                "planned_end": self.planned_end.isoformat(), "incomplete": self.end < self.planned_end,
                "months": self.months}


def quarter(start, now):
    end = shift_month(start, 3)
    return Period(start, max(start, min(end, now)), end, f"{start.year} Q{(start.month + 2) // 3}")


def requested(args, now):
    key = args.get("period", "quarter")
    start_arg, end_arg = args.get("start"), args.get("end")
    today = midnight(now.date())
    qstart = quarter_start(today)
    if key == "quarter":
        value = args.get("quarter", "")
        if value:
            match = re.fullmatch(r"(20\d{2})-Q([1-4])", value)
            if not match:
                raise ValueError("Choose a UTC quarter in YYYY-Qn format.")
            qstart = today.replace(year=int(match[1]), month=int(match[2]) * 3 - 2, day=1)
        period = quarter(qstart, now)
    elif key in ("year", "ytd"):
        year = str(now.year) if key == "ytd" else args.get("year", "")
        if not re.fullmatch(r"20\d{2}", year) or (key == "year" and int(year) >= now.year):
            raise ValueError("Choose a completed UTC year or use year to date.")
        start = midnight(date(int(year), 1, 1))
        end = shift_month(start, 12)
        period = Period(start, min(end, now), end, year + (" YTD" if key == "ytd" else ""))
    elif key == "ttm":
        period = Period(shift_month(now, -12), now, now, "Trailing twelve months")
    elif key == "custom":
        try:
            if not all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value or "") for value in (start_arg, end_arg)):
                raise ValueError
            start, end = midnight(date.fromisoformat(start_arg)), midnight(date.fromisoformat(end_arg) + DAY)
        except (ValueError, OverflowError):
            raise ValueError("Enter valid UTC start and end dates.") from None
        if end <= start or end > shift_month(start, 12) or end > today + DAY:
            raise ValueError("Use up to twelve months ending today or earlier.")
        period = Period(start, min(end, now), end, "Custom period")
    else:
        raise ValueError("Unknown reporting period.")
    if period.start.date() < EARLIEST or period.start > now:
        raise ValueError("Choose a period from 2000 to the present.")
    compare = args.get("compare", "yoy")
    if compare not in ("none", "qoq", "yoy", "qoq-full", "yoy-full"):
        raise ValueError("Unknown comparison.")
    if compare == "none":
        return period, None
    # Adjacent fiscal quarters apply to quarterly periods. Other periods compare
    # year over year or with an immediately preceding equal-duration interval.
    if compare.startswith("qoq") and key != "quarter":
        start = period.start - (period.end - period.start)
        return period, Period(start, period.start, period.start, "Preceding elapsed interval")
    months = -3 if compare.startswith("qoq") else -12
    past_start = shift_month(period.start, months)
    past_planned = shift_month(period.planned_end, months)
    past_end = past_planned
    if period.end < period.planned_end and not compare.endswith("-full"):
        past_end = min(past_planned, past_start + (period.end - period.start))
    label = "Previous quarter" if months == -3 else "Previous year"
    return period, Period(past_start, past_end, past_planned, label)


def trend_periods(period, now):
    # End at the quarter containing the final included instant of the selection.
    anchor = quarter_start(midnight((period.end - timedelta(microseconds=1)).date()))
    return [quarter(shift_month(anchor, offset), now) for offset in range(-21, 1, 3)]
