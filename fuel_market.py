"""Private EIA cache. Only the watcher and an explicit staff refresh perform I/O."""

import json
import logging
import math
import os
import time
from contextlib import closing
from datetime import date, datetime, timezone
from http.client import HTTPSConnection
from urllib.parse import urlencode
import worker_health

log = logging.getLogger(__name__)
SERIES = "EER_EPJK_PF4_RGC_DPG"
INTERVAL = 86400
COOLDOWN = 60
TIMEOUT = 8
MAX_BYTES = 65536


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS fuel_market (
        id INTEGER PRIMARY KEY CHECK(id=1), provider TEXT, series TEXT, currency TEXT, units TEXT,
        observation_date TEXT, benchmark REAL, retrieved_at REAL, attempted_at REAL,
        status TEXT NOT NULL, error TEXT)""")
    con.execute("INSERT OR IGNORE INTO fuel_market(id,status) VALUES (1,'never')")


def today():
    return datetime.now(timezone.utc).date()


def valid_date(value):
    try:
        day = date.fromisoformat(value)
        return day if day.isoformat() == value and day <= today() else None
    except (ValueError, TypeError):
        return None


def price(value):
    if type(value) not in (str, float, int):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and 0 < number <= 1000 else None


def read(con):
    row = dict(con.execute("SELECT * FROM fuel_market WHERE id=1").fetchone())
    day = valid_date(row["observation_date"])
    if (
        not day
        or not price(row["benchmark"])
        or row["provider"] != "EIA"
        or row["series"] != SERIES
        or row["currency"] != "USD"
        or row["units"] != "US gal"
    ):
        row.update(benchmark=None, observation_date=None, freshness="unavailable")
    else:
        age = (today() - day).days
        row["freshness"] = "critically stale" if age > 30 else "stale" if age > 7 else "fresh"
    if row["status"] == "refreshing" and time.time() - row["attempted_at"] >= COOLDOWN:
        row.update(status="failed", error="Refresh interrupted.")
    return row


def latest(payload):
    response = payload.get("response") if isinstance(payload, dict) and not payload.get("error") else None
    if not isinstance(response, dict) or response.get("frequency", "daily") != "daily":
        return None
    rows = response.get("data")
    if not isinstance(rows, list):
        return None
    best = None
    for row in rows:
        if (
            not isinstance(row, dict)
            or row.get("series") != SERIES
            or row.get("currency", "USD") != "USD"
            or row.get("units") not in ("$/GAL", "$/gal", "Dollars per Gallon", "USD per US gallon")
        ):
            continue
        day, value = valid_date(row.get("period")), price(row.get("value"))
        if day and value and (not best or day.isoformat() > best[0]):
            best = day.isoformat(), value
    return best


def configured():
    return bool(os.environ.get("EIA_API_KEY", "").strip())


def fetch():
    """No redirects, untrusted URLs, response bodies or exception text in diagnostics."""
    key = os.environ.get("EIA_API_KEY", "").strip()
    if not key:
        return None, "EIA credential missing."
    query = urlencode(
        {
            "api_key": key,
            "frequency": "daily",
            "data[0]": "value",
            "facets[series][]": SERIES,
            "sort[0][column]": "period",
            "sort[0][direction]": "desc",
            "offset": 0,
            "length": 14,
        }
    )
    try:
        with closing(HTTPSConnection("api.eia.gov", timeout=TIMEOUT)) as conn:
            conn.request("GET", "/v2/petroleum/pri/spt/data/?" + query)
            response = conn.getresponse()
            if response.status in (401, 403):
                return None, "EIA rejected the credential."
            if response.status == 429:
                return None, "EIA rate limit reached."
            if response.status != 200:
                return None, "EIA unavailable."
            data = response.read(MAX_BYTES + 1)
            result = latest(json.loads(data)) if len(data) <= MAX_BYTES else None
            return (result, None) if result else (None, "No valid daily observation.")
    except TimeoutError:
        return None, "EIA request timed out."
    except Exception:  # noqa: BLE001 - provider exceptions may contain the full URL and key.
        return None, "Unable to read EIA response."


def enabled(settings):
    from fuel_pricing import uses_market_benchmark

    return uses_market_benchmark((settings().get("fuel_economy") or {}).get("mode"))


def claim(db, settings, *, manual=False):
    """A single conditional write is the cross-worker lease. Never wait on EIA under a DB lock."""
    if not enabled(settings):
        return None
    now = time.time()
    cutoff = now - (COOLDOWN if manual else INTERVAL)
    with closing(db()) as con, con:
        last = con.execute("SELECT attempted_at FROM fuel_market WHERE id=1").fetchone()[0]
        if last is not None and last > cutoff:
            return None
        updated = con.execute(
            """UPDATE fuel_market SET attempted_at=?, status='refreshing', error=NULL
            WHERE id=1 AND (attempted_at IS NULL OR attempted_at<=?)""",
            (now, cutoff),
        )
        return now if updated.rowcount else None


def refresh(db, settings, attempt):
    if not enabled(settings):
        result, error = None, "Manual pricing selected."
    else:
        result, error = fetch()
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        old = read(con)
        if old["attempted_at"] != attempt or old["status"] != "refreshing":
            return worker_health.IDLE
        if result and result[0] < (old["observation_date"] or ""):
            result, error = None, "Older observation ignored."
        if not result:
            con.execute("UPDATE fuel_market SET status='failed', error=? WHERE id=1", (error,))
            return worker_health.Outcome("failed", "Fuel benchmark refresh failed. See the fuel market status.")
        status = "updated"
        if result[0] == old["observation_date"]:
            status = "unchanged" if result[1] == old["benchmark"] else "corrected"
        con.execute(
            """UPDATE fuel_market SET provider='EIA', series=?, currency='USD', units='US gal',
            observation_date=?, benchmark=?, retrieved_at=?, status=?, error=NULL WHERE id=1""",
            (SERIES, *result, time.time(), status),
        )


def watcher(db, settings):
    def poll():
        attempt = claim(db, settings)
        return refresh(db, settings, attempt) if attempt else worker_health.IDLE

    worker_health.periodic("fuel", "EIA fuel benchmark", poll, COOLDOWN, COOLDOWN, log, clock=time)
