"""Versioned, PIREP-owned dispatch and OFP evidence in the operational logbook."""

import json

import pirep_telemetry as codec

MARKER = "_pac_document_components"
COMPONENTS = ("dispatch", "ofp")
OFP_FIELDS = frozenset(("zfw_lbs", "payload_lbs"))
# Keep all operational dispatch members inline, including unknown legacy members.
# The signed packet has distinct historical readers from the original manifest.
DISPATCH_EVIDENCE = frozenset(("signed_snapshot",))
MIN_SAVING = 512
MAX_RECORD_BYTES = codec.MAX_BYTES


class Unreadable(ValueError):
    """A report refers to evidence that failed validation."""


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS pirep_documents (
        pirep_id INTEGER NOT NULL REFERENCES pireps(id) ON DELETE CASCADE,
        component TEXT NOT NULL CHECK (component IN ('dispatch','ofp')),
        version INTEGER NOT NULL, encoding TEXT NOT NULL, raw_bytes INTEGER NOT NULL,
        compressed_bytes INTEGER NOT NULL, digest BLOB NOT NULL, payload BLOB NOT NULL,
        PRIMARY KEY (pirep_id, component))""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS pirep_documents_cleanup
        AFTER DELETE ON pireps BEGIN DELETE FROM pirep_documents WHERE pirep_id=OLD.id; END""")
    con.execute("""CREATE TABLE IF NOT EXISTS pirep_document_control (
        id INTEGER PRIMARY KEY CHECK (id=1), enabled INTEGER NOT NULL CHECK (enabled IN (0,1)))""")
    if not con.execute("SELECT 1 FROM pirep_document_control WHERE id=1").fetchone():
        con.execute("INSERT INTO pirep_document_control(id,enabled) VALUES(1,0)")
    con.execute("""CREATE TABLE IF NOT EXISTS pirep_document_migration (
        id INTEGER PRIMARY KEY CHECK (id=1), state TEXT NOT NULL, last_id INTEGER NOT NULL, end_id INTEGER NOT NULL,
        moved INTEGER NOT NULL, skipped INTEGER NOT NULL, generation INTEGER NOT NULL,
        processed INTEGER NOT NULL DEFAULT 0, before_bytes INTEGER NOT NULL DEFAULT 0, after_bytes INTEGER NOT NULL DEFAULT 0)""")
    con.execute("""CREATE TABLE IF NOT EXISTS pirep_document_skips (
        generation INTEGER NOT NULL, pirep_id INTEGER NOT NULL, reason TEXT NOT NULL,
        PRIMARY KEY (generation,pirep_id))""")


def enabled(con):
    return bool(con.execute("SELECT enabled FROM pirep_document_control WHERE id=1").fetchone()[0])


def pack(fields, *, level=3):
    """Prepare verified payloads before entering a SQLite write transaction."""
    if MARKER in fields:
        return fields, {}
    core, payloads = dict(fields), {}
    total = 0
    for component in COMPONENTS:
        token = fields.get(component, "")
        if not isinstance(token, str) or not token.startswith("{") or len(token) < MIN_SAVING:
            continue
        try:
            members = codec.members(token)
            if component == "dispatch":
                selected = {key: value for key, value in members.items() if key in DISPATCH_EVIDENCE}
                if not selected:
                    continue
                original = codec.document(selected)
                projected = codec.document({key: value for key, value in members.items() if key not in selected})
            else:
                original = token
                projected = codec.document({key: value for key, value in members.items() if key in OFP_FIELDS})
            size = len(original.encode("utf-8"))
            if total + size > MAX_RECORD_BYTES:
                continue
            encoded = codec.encode(original, level=level)
            if codec.decode(*encoded) != original:
                raise Unreadable("PIREP document did not round trip")
            saved = len(token.encode("utf-8")) - len(projected.encode("utf-8")) - len(encoded[-1])
            if saved < MIN_SAVING:
                continue
        except (ValueError, RecursionError):
            # Preserve oversized, malformed and ambiguous legacy values inline.
            continue
        total += size
        payloads[component] = encoded
        core[component] = projected
    if payloads:
        core[MARKER] = json.dumps(list(payloads))
    return core, payloads


def prepare_filing(detail):
    # Existing JSON settings and nonstandard recorder flows retain their behavior.
    fields = {}
    for key in COMPONENTS:
        if isinstance(detail.get(key), dict):
            try:
                fields[key] = json.dumps(detail[key], separators=(",", ":"), allow_nan=False)
            except (ValueError, TypeError, RecursionError):
                continue
    projected, payloads = pack(fields)
    return {key: json.loads(projected[key]) for key in (*payloads, MARKER)} if payloads else {}, payloads


def store(con, pirep_id, payloads):
    for component, (version, encoding, raw_bytes, digest, blob) in payloads.items():
        con.execute("""INSERT INTO pirep_documents
            (pirep_id,component,version,encoding,raw_bytes,compressed_bytes,digest,payload)
            VALUES (?,?,?,?,?,?,?,?)""", (pirep_id, component, version, encoding, raw_bytes, len(blob), digest, blob))


def rows(con, pirep_id):
    return con.execute("""SELECT component,version,encoding,raw_bytes,compressed_bytes,digest,length(payload) AS stored_bytes,
        CASE WHEN length(payload)<=? THEN payload END AS payload
        FROM pirep_documents WHERE pirep_id=? ORDER BY component""", (MAX_RECORD_BYTES, pirep_id)).fetchall()


def restore_fields(fields, records):
    marker = fields.get(MARKER)
    try:
        expected = json.loads(marker) if marker is not None else []
        if (not isinstance(expected, list) or not all(isinstance(key, str) and key in COMPONENTS for key in expected)
                or len(expected) != len(set(expected)) or set(expected) != {record["component"] for record in records}
                or len(expected) != len(records) or (marker is not None and not expected)
                or sum(record["raw_bytes"] for record in records) > MAX_RECORD_BYTES):
            raise Unreadable("PIREP document references do not match")
        result = dict(fields)
        result.pop(MARKER, None)
        for record in records:
            key, payload = record["component"], record["payload"]
            if not isinstance(payload, bytes) or record["compressed_bytes"] != len(payload):
                raise Unreadable("PIREP document length does not match")
            original = codec.decode(record["version"], record["encoding"], record["raw_bytes"], record["digest"], payload)
            members = codec.members(original)
            projection = codec.members(fields[key])
            if key == "dispatch":
                if not members or members.keys() - DISPATCH_EVIDENCE or members.keys() & projection.keys():
                    raise Unreadable("Conflicting signed release evidence")
                result[key] = codec.document(projection | members)
            else:
                expected_values = {name: json.loads(value) for name, value in members.items() if name in OFP_FIELDS}
                actual_values = {name: json.loads(value) for name, value in projection.items()}
                if json.dumps(actual_values, sort_keys=True) != json.dumps(expected_values, sort_keys=True):
                    raise Unreadable("PIREP OFP projection does not match")
                result[key] = original
        return result
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise Unreadable("Historical PIREP documents failed integrity verification.") from exc


def hydrate(con, pirep_id, detail, raw):
    """Restore evidence into a detail response from the caller's read transaction."""
    records = rows(con, pirep_id)
    if not records and (not isinstance(detail, dict) or MARKER not in detail):
        return detail
    try:
        fields = restore_fields(codec.members(raw), records)
    except (TypeError, ValueError, RecursionError) as exc:
        raise Unreadable("Historical PIREP documents failed integrity verification.") from exc
    result = {key: value for key, value in detail.items() if key != MARKER}
    for record in records:
        key = record["component"]
        result[key] = json.loads(fields[key])
    return result


def metrics(con):
    return [dict(row) for row in con.execute("""SELECT component, COUNT(*) AS documents,
        SUM(raw_bytes) AS logical_bytes, SUM(length(payload)) AS compressed_bytes
        FROM pirep_documents GROUP BY component ORDER BY component""")]


def verify(con):
    if con.execute("""SELECT 1 FROM pirep_documents d LEFT JOIN pireps p ON p.id=d.pirep_id
        WHERE p.id IS NULL LIMIT 1""").fetchone():
        raise Unreadable("An orphaned PIREP document requires recovery")
    rows_to_verify = con.execute("""SELECT id,detail FROM pireps WHERE
        EXISTS (SELECT 1 FROM pirep_documents d WHERE d.pirep_id=pireps.id) OR
        CASE WHEN instr(detail, '"_pac_document_components"') THEN
            CASE WHEN json_valid(detail) THEN json_type(detail,'$._pac_document_components') IS NOT NULL ELSE 1 END
        ELSE 0 END""")
    verified = 0
    for row in rows_to_verify:
        try:
            fields = codec.members(row["detail"])
        except (TypeError, ValueError, RecursionError) as exc:
            raise Unreadable("A PIREP linked to historical evidence has unreadable detail") from exc
        restore_fields(fields, rows(con, row["id"]))
        verified += 1
    return verified


def progress(con):
    row = con.execute("SELECT * FROM pirep_document_migration WHERE id=1").fetchone()
    return dict(row) if row else {"state": "not started"}


def conversion_pending(con):
    table = con.execute("SELECT 1 FROM sqlite_schema WHERE name='pirep_document_migration'").fetchone()
    return bool(table and progress(con)["state"] in ("migrating", "restoring"))
