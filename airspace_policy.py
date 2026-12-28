"""Append-only operational airspace revisions in PAC's logbook database."""

from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
import json
import math
import re
import time
from urllib.parse import urlsplit
from uuid import uuid4

import airspace_geometry

MIN_TIME = -62135596800


def migrate(con, legacy, shapes):
    con.execute("""CREATE TABLE IF NOT EXISTS airspace_revisions (
        serial INTEGER PRIMARY KEY, restriction_id TEXT NOT NULL, state TEXT NOT NULL,
        effective REAL NOT NULL, recorded REAL NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
        document TEXT NOT NULL)""")
    con.execute("""CREATE INDEX IF NOT EXISTS airspace_revision_lookup
        ON airspace_revisions(restriction_id, effective, serial)""")
    con.execute("""CREATE TABLE IF NOT EXISTS airspace_audit (
        serial INTEGER PRIMARY KEY, recorded REAL NOT NULL, actor TEXT NOT NULL,
        action TEXT NOT NULL, detail TEXT NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS airspace_audit_action ON airspace_audit(action,serial)")
    con.execute("""CREATE TABLE IF NOT EXISTS airspace_boundaries (
        id TEXT PRIMARY KEY, document TEXT NOT NULL)""")
    if con.execute("SELECT 1 FROM airspace_audit WHERE action='legacy_migration'").fetchone():
        return
    for zone in legacy:
        geometry = shapes.get(zone["id"])
        payload = dict(zone, geometry=geometry, legacy=True, effective=MIN_TIME, expires=None)
        append(con, payload, "disabled" if zone["level"] == "off" else "published", "system", "migration")
    audit(con, "system", "legacy_migration", {"count": len(legacy)})


def audit(con, actor, action, detail):
    con.execute("INSERT INTO airspace_audit(recorded,actor,action,detail) VALUES(?,?,?,?)",
                (time.time(), actor, action, json.dumps(detail, allow_nan=False)))


def append(con, document, state, actor, action):
    cursor = con.execute("""INSERT INTO airspace_revisions
        (restriction_id,state,effective,recorded,actor,action,document) VALUES(?,?,?,?,?,?,?)""",
        (document["id"], state, document["effective"], time.time(), actor, action,
         json.dumps(document, separators=(",", ":"), allow_nan=False)))
    audit(con, actor, action, {"id": document["id"], "revision": cursor.lastrowid})
    return cursor.lastrowid


def decode(row):
    return dict(json.loads(row[7]), revision=row[0], state=row[2], recorded=row[4], actor=row[5], action=row[6])


def history(con, key=None):
    if key:
        return [decode(row) for row in con.execute(
            "SELECT * FROM airspace_revisions WHERE restriction_id=? ORDER BY serial DESC", (key,))]
    return [decode(row) for row in con.execute("""SELECT r.* FROM airspace_revisions r
        JOIN (SELECT MAX(serial) serial FROM airspace_revisions GROUP BY restriction_id) latest USING(serial)
        ORDER BY r.recorded DESC, r.serial DESC""")]


def timestamp(raw, label):
    if raw is None or raw == "":
        return None
    try:
        if not isinstance(raw, str):
            raise ValueError
        date = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if date.tzinfo is None or date.utcoffset() != timezone.utc.utcoffset(date):
            raise ValueError
        return date.timestamp()
    except (ValueError, OverflowError, OSError):
        raise ValueError(f"Enter {label} as a date and time in UTC.") from None


def validate(body, references, *, now):
    def text(key, limit, required=False):
        value = body.get(key, "")
        if not isinstance(value, str) or len(value.strip()) > limit or (required and not value.strip()):
            raise ValueError(f"Enter a valid {key.replace('_', ' ')}.")
        return value.strip()

    def integer(key, low, high, default=None):
        value = body.get(key, default)
        if value is None:
            return None
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{key.replace('_', ' ').capitalize()} must be an integer from {low} to {high}.")
        return value

    def codes(key, pattern):
        values = body.get(key, [])
        if not isinstance(values, list) or len(values) > 500:
            raise ValueError(f"Enter a list of {key.replace('_', ' ')}.")
        if any(not isinstance(value, str) or not re.fullmatch(pattern, value.upper()) for value in values):
            raise ValueError(f"Check the identifiers in {key.replace('_', ' ')}.")
        return sorted({value.upper() for value in values})

    level = body.get("level")
    if level not in ("restricted", "caution"):
        raise ValueError("Select restricted or caution.")
    expiry_mode = body.get("expiry_mode", "automatic")
    if expiry_mode not in ("automatic", "hold"):
        raise ValueError("Choose automatic expiry or hold for review.")
    effective = timestamp(body.get("effective"), "the effective time")
    effective = now if effective is None else effective
    expires = timestamp(body.get("expires"), "the expiration time")
    if expires is not None and expires <= effective:
        raise ValueError("Expiration must follow the effective time.")
    lower, upper = integer("lower_ft", -2000, 100000), integer("upper_ft", -2000, 100000)
    if lower is not None and upper is not None and lower > upper:
        raise ValueError("Lower altitude must be at or below upper altitude.")
    source_url = text("source_url", 1000)
    if source_url:
        url = urlsplit(source_url)
        if url.scheme not in ("https", "http") or not url.hostname or url.username is not None:
            raise ValueError("Enter an HTTP or HTTPS source URL.")
    selected = body.get("boundaries", [])
    if not isinstance(selected, list) or len(selected) > 40 or any(not isinstance(x, str) for x in selected):
        raise ValueError("Choose up to 40 boundary references.")
    documents, provenance = [], []
    airports = codes("airports", r"[A-Z0-9]{4}")
    prefixes = codes("prefixes", r"[A-Z][A-Z0-9]{0,2}")
    for key in sorted(set(selected)):
        feature = references.get(key)
        if feature is None:
            raise ValueError(f"Boundary reference {key} is unavailable.")
        if feature.get("geometry"):
            documents.append(feature["geometry"])
        airports.extend(feature.get("airports", []))
        prefixes.extend(feature.get("prefixes", []))
        provenance.append({name: feature[name] for name in ("id", "name", "source", "version", "coverage")})
    imported = body.get("geometry")
    if imported is not None:
        documents.append(imported)
    geometry = airspace_geometry.normalize(documents) if documents else None
    if not (airports or prefixes or geometry):
        raise ValueError("Choose at least one boundary, airport or airport prefix.")
    return dict(name=text("name", 120, True), note=text("note", 2000), level=level, pct=integer("pct", 0, 50, 0) or 0,
                effective=effective, expires=expires, expiry_mode=expiry_mode,
                lower_ft=lower, upper_ft=upper, authority=text("authority", 160),
                source_reference=text("source_reference", 250), source_url=source_url,
                operational_notes=text("operational_notes", 4000), geometry=geometry,
                airports=sorted(set(airports)), prefixes=sorted(set(prefixes)), references=provenance)


def boundaries(con):
    return {row[0]: json.loads(row[1]) for row in con.execute("SELECT id, document FROM airspace_boundaries")}


def save_boundary(con, body, actor):
    details = validate(dict(body, level="restricted"), {}, now=time.time())
    key = "custom:" + uuid4().hex
    document = {name: details[name] for name in ("name", "geometry", "airports", "prefixes")}
    document.update(id=key, kind="custom", source="PAC Staff", version="1", coverage="Staff-defined boundary")
    con.execute("INSERT INTO airspace_boundaries(id,document) VALUES(?,?)", (key, json.dumps(document)))
    audit(con, actor, "boundary_created", {"id": key, "name": document["name"]})
    return key


def save(con, body, references, *, now, actor, action):
    key = body.get("id")
    if key is not None and (not isinstance(key, str) or not re.fullmatch(r"[a-z0-9_]{1,64}", key)):
        raise ValueError("Choose an existing restriction identifier.")
    rows = history(con, key) if key else []
    if key and (not rows or rows[0]["revision"] != body.get("revision")):
        raise ValueError("This restriction changed. Reload it before saving.")
    previous = rows[0] if rows else None
    if action == "duplicate" and previous:
        document = dict(previous, id=uuid4().hex, name=previous["name"] + " (copy)")
        state = "draft"
    elif action == "prepare":
        document = dict(validate(body, references, now=now), id=key or uuid4().hex)
        if previous and previous.get("geometry") and body.get("geometry") == previous["geometry"]:
            document["references"] = previous.get("references", []) + document["references"]
            if previous.get("legacy"):
                document.update(legacy=True, default_level=previous["default_level"], default_pct=previous["default_pct"])
        state = "draft"
    elif action == "publish" and previous and previous["state"] == "draft":
        document = previous
        if document["effective"] < now:
            document = dict(document, effective=now)
        if document.get("expires") is not None and document["expires"] <= document["effective"]:
            raise ValueError("Review the expiration time before publishing.")
        state = "published"
    elif action in ("disable", "archive") and previous:
        # Retire scheduled revisions too. Their effective times remain in history.
        future = {row["effective"] for row in rows if row["state"] == "published" and row["effective"] > now}
        state = "disabled" if action == "disable" else "archived"
        for effective in sorted(future):
            append(con, dict(previous, effective=effective), state, actor, action)
        document = dict(previous, effective=now)
    else:
        raise ValueError("Choose an available restriction action.")
    return document["id"], append(con, document, state, actor, action)


@lru_cache(maxsize=4)
def decode_policy(rows):
    decoded = [decode(row) for row in rows]
    for item in decoded:
        item["_shape_key"] = json.dumps(item["geometry"], separators=(",", ":")) if item.get("geometry") else ""
    return tuple(decoded)


def revisions(db, con=None):
    if con is None:
        with closing(db()) as opened:
            return revisions(db, opened)
    rows = con.execute("""SELECT * FROM airspace_revisions
        WHERE state!='draft' ORDER BY restriction_id,effective,serial""")
    return decode_policy(tuple(tuple(row) for row in rows))


def activation_impacts(con, revisions_):
    if not revisions_:
        return []
    relevant = {zone["revision"] for zone in revisions_}
    impacts = []
    for row in con.execute("""SELECT detail FROM airspace_audit WHERE action='activation_impact'
                              ORDER BY serial DESC LIMIT 100"""):
        item = json.loads(row[0])
        if item["revision"] in relevant:
            impacts.append(item)
    return impacts


def public_record(zone):
    return {key: value for key, value in zone.items() if not key.startswith("_") and key != "geometry"}


def intervals(revisions_, start, end):
    """Yield selected revisions with the time interval in which they apply."""
    following = {}
    for zone in reversed(revisions_):
        key = zone["id"]
        effective = zone["effective"]
        until = following.get(key, math.inf)
        following[key] = effective
        expires = zone.get("expires")
        if expires is not None and zone.get("expiry_mode") != "hold":
            until = min(until, expires)
        if zone["state"] == "published" and effective < until and effective <= end and start < until:
            yield zone, max(start, effective), min(end, math.nextafter(until, -math.inf))
