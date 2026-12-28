"""Retirement boundary for the former mission-board partner crew offers."""

RETIRED = "Legacy partner crew offers have been retired."


def offer(mission):
    return mission.get("job_kind") == "contract" or (
        mission.get("job") and mission.get("contract") and mission.get("operator"))


def migrate(con):
    # This runs under the application schema writer lock. Keep the source
    # rows intact for audit and for protected bookings and reports.
    con.execute("""CREATE TABLE IF NOT EXISTS legacy_partner_withdrawal (
        offer_id TEXT PRIMARY KEY, withdrawn_at INTEGER NOT NULL,
        previous_status TEXT NOT NULL, reason TEXT NOT NULL) WITHOUT ROWID""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS legacy_partner_withdraw
        AFTER UPDATE OF status ON jobs
        WHEN OLD.kind='contract' AND OLD.status IN ('open','booked') AND NEW.status='retired'
        BEGIN INSERT OR IGNORE INTO legacy_partner_withdrawal VALUES
            (OLD.id,CAST(strftime('%s','now') AS INTEGER),OLD.status,
             CASE OLD.status WHEN 'open' THEN 'Programme retired' ELSE 'Protected booking released' END);
        END""")
    con.execute("UPDATE jobs SET status='retired' WHERE kind='contract' AND status='open'")
    con.execute("""CREATE TRIGGER IF NOT EXISTS legacy_partner_no_offer
        BEFORE INSERT ON jobs WHEN NEW.kind='contract' AND NEW.status='open'
        BEGIN SELECT RAISE(ABORT,'Legacy partner programme retired'); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS legacy_partner_no_reopen
        BEFORE UPDATE ON jobs WHEN NEW.kind='contract' AND
            (NEW.status='open' OR (NEW.status='booked' AND OLD.status<>'booked'))
        BEGIN SELECT RAISE(ABORT,'Legacy partner programme retired'); END""")
