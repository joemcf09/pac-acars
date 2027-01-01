"""Lossless, separately loaded recorder data for filed PIREPs."""

from hashlib import sha256
import json
import re
import zlib

FIELDS = frozenset(("track", "profile", "timeline", "events"))
VERSION = 1
MAX_BYTES = 32 * 1024 * 1024

# Full detail readers use one statement so a migration cannot land between
# reading the core and reading its telemetry.
JOIN = "LEFT JOIN pirep_telemetry t ON t.pirep_id=p.id"
COLUMNS = "t.version, t.encoding, t.raw_bytes, t.digest, t.payload"
SPACE = re.compile(r"[ \t\r\n]*")
# Retain original value tokens during migration, including precision and
# nested duplicate keys. Decoding here only locates the end of each value.
def reject_constant(value):
    raise ValueError("Nonstandard PIREP JSON number")


DECODER = json.JSONDecoder(parse_int=str, parse_float=str, parse_constant=reject_constant)


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS pirep_telemetry (
        pirep_id INTEGER PRIMARY KEY REFERENCES pireps(id) ON DELETE CASCADE,
        version INTEGER NOT NULL, encoding TEXT NOT NULL, raw_bytes INTEGER NOT NULL,
        digest BLOB NOT NULL, payload BLOB NOT NULL)""")
    # Some PAC connections intentionally leave foreign key enforcement off.
    con.execute("""CREATE TRIGGER IF NOT EXISTS pirep_telemetry_cleanup
        AFTER DELETE ON pireps BEGIN
            DELETE FROM pirep_telemetry WHERE pirep_id=OLD.id;
        END""")
    con.execute("""CREATE TABLE IF NOT EXISTS pirep_telemetry_migration (
        id INTEGER PRIMARY KEY CHECK(id=1),
        state TEXT NOT NULL, last_id INTEGER NOT NULL, end_id INTEGER NOT NULL,
        moved INTEGER NOT NULL, skipped INTEGER NOT NULL)""")
    columns = {row[1] for row in con.execute("PRAGMA table_info(pirep_telemetry_migration)")}
    for name in ("processed", "before_bytes", "after_bytes", "generation"):
        if name not in columns:
            con.execute(f"ALTER TABLE pirep_telemetry_migration ADD COLUMN {name} INTEGER NOT NULL DEFAULT 0")
    if "processed" not in columns:
        con.execute("UPDATE pirep_telemetry_migration SET processed=moved+skipped")
    con.execute("""CREATE TABLE IF NOT EXISTS pirep_telemetry_skips (
        generation INTEGER NOT NULL, pirep_id INTEGER NOT NULL,
        reason TEXT NOT NULL, PRIMARY KEY (generation, pirep_id)) WITHOUT ROWID""")


def members(document):
    """Return top-level JSON members as untouched value tokens."""
    pos = SPACE.match(document).end()
    if document[pos:pos + 1] != "{":
        raise ValueError("PIREP detail is not an object")
    pos = SPACE.match(document, pos + 1).end()
    fields = {}
    if document[pos:pos + 1] != "}":
        while True:
            if document[pos:pos + 1] != '"':
                raise ValueError("Malformed PIREP detail key")
            key, end = DECODER.raw_decode(document, pos)
            colon = SPACE.match(document, end).end()
            if key in fields or document[colon:colon + 1] != ":":
                raise ValueError("Ambiguous PIREP detail member")
            start = SPACE.match(document, colon + 1).end()
            _, end = DECODER.raw_decode(document, start)
            fields[key] = document[start:end]
            pos = SPACE.match(document, end).end()
            if document[pos:pos + 1] != ",":
                break
            pos = SPACE.match(document, pos + 1).end()
    if document[pos:pos + 1] != "}" or SPACE.match(document, pos + 1).end() != len(document):
        raise ValueError("Malformed PIREP detail")
    return fields


def document(fields):
    return "{" + ",".join(f"{json.dumps(key)}:{value}" for key, value in fields.items()) + "}"


def encode(text, *, level=3):
    raw = text.encode("utf-8")
    if len(raw) > MAX_BYTES:
        raise ValueError("PIREP telemetry exceeds the supported size")
    return VERSION, "zlib", len(raw), sha256(raw).digest(), zlib.compress(raw, level=level)


def decode(version, encoding, size, digest, payload):
    if version != VERSION or encoding != "zlib" or not 0 < size <= MAX_BYTES:
        raise ValueError("Unsupported PIREP telemetry format")
    inflater = zlib.decompressobj()
    try:
        raw = inflater.decompress(payload, size + 1)
    except zlib.error as exc:
        raise ValueError("Unreadable PIREP telemetry") from exc
    if len(raw) != size or not inflater.eof or inflater.unused_data or sha256(raw).digest() != digest:
        raise ValueError("PIREP telemetry integrity check failed")
    return raw.decode("utf-8")


def serialize_detail(detail):
    """Use compact JSON with the same values and SQLite/reader compatibility."""
    return json.dumps(detail, separators=(",", ":"))


def split_filing(detail):
    """Move known recorder fields out of a new ACARS report before its write lock."""
    telemetry = {key: detail[key] for key in detail if key in FIELDS}
    if not telemetry:
        return None
    try:
        encoded = encode(json.dumps(telemetry, separators=(",", ":"), allow_nan=False))
    except (ValueError, RecursionError):
        # Retain unusual reports inline, with the same JSON behavior as before.
        return None
    for key in telemetry:
        del detail[key]
    return encoded


def store(con, pirep_id, encoded):
    if encoded is not None:
        con.execute("""INSERT INTO pirep_telemetry(pirep_id,version,encoding,raw_bytes,digest,payload)
            VALUES(?,?,?,?,?,?)""", (pirep_id, *encoded))


def unpack(row):
    return decode(*(row[key] for key in ("version", "encoding", "raw_bytes", "digest", "payload")))


def full_detail(row):
    core = json.loads(row["detail"] or "{}")
    if row["version"] is None:
        return core
    telemetry = json.loads(unpack(row))
    if core.keys() & telemetry.keys() or telemetry.keys() - FIELDS:
        raise ValueError("Conflicting PIREP telemetry")
    return core | telemetry


def status(con):
    state = con.execute("SELECT state,last_id,end_id,moved,skipped FROM pirep_telemetry_migration WHERE id=1").fetchone()
    separated = con.execute("SELECT COUNT(*) FROM pirep_telemetry").fetchone()[0]
    if not state:
        return {"state": "not started", "separated": separated}
    return dict(zip(("state", "last_id", "end_id", "moved", "skipped"), state), separated=separated)
