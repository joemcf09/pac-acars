"""Bound unresolved inbound Hoppie receipts without stopping station polling."""

REVIEW_AGE = 7 * 86400
REVIEW_CAPACITY = 512
REVIEW_WARNING = 256
WARNING_INTERVAL = 3600
AGED_OUT = "Aged out after seven days without operator resolution"
CAPACITY_EXCEEDED = "Archived without operator resolution (inbound review storage limit reached)"

# Resolved inbound receipts have their own retention policy in the audit panel.
UNRESOLVED = """station=? AND status='review' AND NOT EXISTS (
    SELECT 1 FROM hoppie_review r WHERE r.source='inbox' AND r.ref=CAST(hoppie_inbox.id AS TEXT)
)"""


def migrate(con):
    # Separate from the two-column polling gate so prior releases can still write it.
    con.execute("""CREATE TABLE IF NOT EXISTS hoppie_inbox_warning (
        station TEXT PRIMARY KEY, warned_at REAL NOT NULL
    )""")


def count_reviews(con, station):
    return con.execute(f"SELECT COUNT(*) FROM hoppie_inbox WHERE {UNRESOLVED}", (station,)).fetchone()[0]


def maintain_reviews(con, now, station):
    """Expire and cap unresolved receipts. Return a backlog count only when a warning is due."""
    # Leave any recorded uncertainty intact and give the archived receipt a new terminal timestamp.
    archive = """UPDATE hoppie_inbox SET status='ignored',
                 detail=? || COALESCE(' · ' || NULLIF(detail,''),''), updated_at=?"""
    con.execute(f"{archive} WHERE {UNRESOLVED} AND received_at<=?", (AGED_OUT, now, station, now - REVIEW_AGE))
    con.execute(f"""{archive} WHERE id IN (SELECT id FROM hoppie_inbox WHERE {UNRESOLVED}
                    ORDER BY id DESC LIMIT -1 OFFSET ?)""", (CAPACITY_EXCEEDED, now, station, REVIEW_CAPACITY))

    count = count_reviews(con, station)
    if count < REVIEW_WARNING:
        return 0
    recorded = con.execute("""INSERT INTO hoppie_inbox_warning(station,warned_at) VALUES (?,?)
        ON CONFLICT(station) DO UPDATE SET warned_at=excluded.warned_at
        WHERE hoppie_inbox_warning.warned_at<=?""", (station, now, now - WARNING_INTERVAL))
    return count if recorded.rowcount else 0
