"""Website ACARS checkpoints, scoped to the pilot's current booking."""

import json
import logging

LEGACY_NAME = "flight_checkpoint.json"
LOG = logging.getLogger(__name__)


def migrate(con, legacy_path=None):
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='acars_checkpoints'").fetchone():
        return
    # A NULL payload marks tracking closed. Keep that marker until tracking
    # starts again so a late update cannot bring back a discarded checkpoint.
    con.execute("""CREATE TABLE acars_checkpoints (
        pilot_id TEXT PRIMARY KEY, booking_at REAL NOT NULL, data TEXT
    )""")
    con.execute("""CREATE TRIGGER acars_checkpoint_booking_deleted AFTER DELETE ON bookings
        BEGIN DELETE FROM acars_checkpoints WHERE pilot_id=OLD.pilot_id; END""")
    con.execute("""CREATE TRIGGER acars_checkpoint_booking_replaced AFTER UPDATE OF requested_at ON bookings
        WHEN OLD.requested_at IS NOT NEW.requested_at
        BEGIN DELETE FROM acars_checkpoints WHERE pilot_id=OLD.pilot_id; END""")
    con.execute("""CREATE TRIGGER acars_checkpoint_pilot_deleted AFTER DELETE ON pilots
        BEGIN DELETE FROM acars_checkpoints WHERE pilot_id=OLD.id; END""")
    if legacy_path is not None:
        _import_legacy(con, legacy_path)


def _import_legacy(con, path):
    try:
        checkpoint = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except (OSError, ValueError):
        LOG.warning("Could not read the legacy ACARS checkpoint; kept the original file.")
        return
    at = checkpoint.get("requested_at") if isinstance(checkpoint, dict) else None
    record = checkpoint.get("record") if isinstance(checkpoint, dict) else None
    if (type(at) not in (int, float) or not 0 < at < 2**63
            or not isinstance(record, dict) or not record or record.get("complete")):
        LOG.warning("Legacy ACARS checkpoint is not a valid in-progress record; kept the original file.")
        return
    matches = con.execute("""SELECT p.id, p.joined FROM bookings b
        LEFT JOIN pilots p ON p.id=b.pilot_id WHERE b.requested_at=? LIMIT 2""", (at,)).fetchall()
    if len(matches) != 1 or matches[0][0] is None or (matches[0][1] is not None and matches[0][1] > at):
        LOG.warning("Legacy ACARS checkpoint has no unique current booking; kept the original file.")
        return
    # Import once per database. Never read from this shared file at runtime:
    # doing so could resurrect a checkpoint after the pilot clears it.
    if save(con, matches[0][0], checkpoint):
        LOG.info("Imported the legacy ACARS checkpoint for its matching booking.")


def save(con, pid, checkpoint):
    """Recheck the booking and tracking state in the same statement as the write."""
    return bool(con.execute("""INSERT INTO acars_checkpoints (pilot_id, booking_at, data)
        SELECT b.pilot_id, b.requested_at, ? FROM bookings b JOIN pilots p ON p.id=b.pilot_id
        WHERE b.pilot_id=? AND b.requested_at=? AND (p.joined IS NULL OR p.joined <= b.requested_at)
        ON CONFLICT(pilot_id) DO UPDATE SET booking_at=excluded.booking_at, data=excluded.data
        WHERE acars_checkpoints.booking_at != excluded.booking_at OR acars_checkpoints.data IS NOT NULL""",
        (json.dumps(checkpoint), pid, checkpoint["requested_at"])).rowcount)


def load(con, pid, booking_at):
    row = con.execute("SELECT data FROM acars_checkpoints WHERE pilot_id=? AND booking_at=?",
                      (pid, booking_at)).fetchone()
    return json.loads(row[0]) if row and row[0] is not None else None


def close(con, pid, booking_at):
    con.execute("""INSERT INTO acars_checkpoints (pilot_id, booking_at, data)
        SELECT pilot_id, requested_at, NULL FROM bookings WHERE pilot_id=? AND requested_at=?
        ON CONFLICT(pilot_id) DO UPDATE SET booking_at=excluded.booking_at, data=NULL""", (pid, booking_at))


def reopen(con, pid, booking_at):
    con.execute("DELETE FROM acars_checkpoints WHERE pilot_id=? AND booking_at=? AND data IS NULL",
                (pid, booking_at))
