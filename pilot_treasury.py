"""Bounded chart projection of the same treasury movements used by Staff Finance."""
from datetime import datetime, timezone
from math import isfinite

from finance_reporting import CASH_BRANCHES, money

DAY = 86400
UTC = timezone.utc


class History:
    def __init__(self, now, capital):
        self.now = now
        self.capital = capital
        self.as_of_day = (int(now) // DAY) * DAY
        self.recent = self.as_of_day - 89 * DAY
        self.buckets = {}
        self.invalid_count = 0
        self.future_count = 0
        self.outside_amount = 0

    def include_postings(self, con):
        # Legacy Finance already reads the accepted and completed flight rows
        # for its compatibility timeline. Query only the two remaining source
        # classes here, grouped in SQLite to keep memory bounded.
        sources = " UNION ALL ".join(f"SELECT {ts} ts,{amount} amount FROM {table} WHERE {scope}"
                                     for _, ts, amount, table, scope in CASH_BRANCHES[2:])
        sql = f"""SELECT bucket,COUNT(*) records,MAX(ts) last,SUM(amount) amount FROM (
            SELECT ts,amount,CASE
                WHEN typeof(ts) NOT IN ('integer','real') OR ts<0 THEN 'invalid'
                WHEN ts>=:now THEN 'future'
                WHEN ts>=:recent THEN date(ts,'unixepoch')
                ELSE date(ts,'unixepoch','start of month') END bucket
            FROM ({sources})
        ) GROUP BY bucket"""
        for row in con.execute(sql, {"now": self.now, "recent": self.recent}):
            bucket, records, last, amount = row
            if bucket == "invalid" or bucket is None:
                self.invalid_count += records
                self.outside_amount += amount or 0
            elif bucket == "future":
                self.future_count += records
                self.outside_amount += amount or 0
            else:
                self._add(bucket, last, amount or 0)

    def flight(self, ts, amount):
        if type(ts) not in (int, float) or not isfinite(ts) or ts < 0:
            self.invalid_count += 1
        elif ts >= self.now:
            self.future_count += 1
        else:
            dt = datetime.fromtimestamp(ts, UTC).date()
            key = dt.isoformat() if ts >= self.recent else dt.replace(day=1).isoformat()
            self._add(key, ts, amount)
            return
        self.outside_amount += amount

    def _add(self, key, last, amount):
        before, previous = self.buckets.get(key, (0, 0))
        self.buckets[key] = max(before, last), previous + amount

    def report(self, current):
        balance = self.capital
        points = []
        for key in sorted(self.buckets):
            last, movement = self.buckets[key]
            balance += movement
            points.append([last, money(balance), "day" if last >= self.recent and key == datetime.fromtimestamp(last, UTC).date().isoformat() else "month"])
        return {"basis": "retained_utc_movements_current_starting_capital", "points": points,
                "as_of_day": self.as_of_day, "reconstructed": money(balance),
                "current_difference": money(current - balance), "outside_movement": money(self.outside_amount),
                "invalid_dates": self.invalid_count, "future_dates": self.future_count}
