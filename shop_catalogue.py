"""Persistent PAC shop definitions and immutable purchase intervals.

The caller owns the SQLite transaction. The original dictionaries are used
only on installation. Legacy stock remains the quantity/expiry projection.
"""
import json
import logging
import re
import time
from uuid import uuid4

import shop_art


PASS_LIMITS = {"ferry_discount_pass": 3, "jumpseat_pass": 5, "hard_landing_pass": 3}


class Conflict(ValueError):
    pass


def migrate(con, groups):
    con.execute("CREATE TABLE IF NOT EXISTS shop_schema(version INTEGER PRIMARY KEY)")
    version = con.execute("SELECT max(version) FROM shop_schema").fetchone()[0]
    if version == 1:
        con.execute("CREATE INDEX IF NOT EXISTS shop_former_pilot ON shop_subject(former_id)")
        shop_art.migrate(con)
        return
    if version is not None:
        raise ValueError("Unsupported shop schema version")

    con.execute("""CREATE TABLE shop_product(
        id TEXT PRIMARY KEY NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('gear','timed','perk','patch','frame','collectible','service')),
        seed_order INTEGER NOT NULL,
        seeded INTEGER NOT NULL DEFAULT 0)""")
    con.execute("""CREATE TABLE shop_revision(
        item TEXT NOT NULL REFERENCES shop_product(id), revision INTEGER NOT NULL CHECK(revision>0),
        state TEXT NOT NULL CHECK(state IN ('active','disabled','retired','deleted','draft')),
        position INTEGER NOT NULL, terms TEXT NOT NULL CHECK(json_valid(terms)),
        PRIMARY KEY(item, revision))""")
    con.execute("""CREATE TABLE shop_subject(
        subject TEXT PRIMARY KEY NOT NULL, pilot_id TEXT UNIQUE, former_id TEXT, archived_prefs TEXT)""")
    con.execute("""CREATE TABLE shop_purchase(
        subject TEXT NOT NULL REFERENCES shop_subject(subject), request_key TEXT NOT NULL,
        item TEXT NOT NULL, revision INTEGER NOT NULL, detail TEXT NOT NULL,
        purchased REAL, price INTEGER, wallet_id INTEGER, starts REAL, expires REAL,
        source TEXT NOT NULL CHECK(source IN ('opening','purchase')),
        PRIMARY KEY(subject, request_key),
        FOREIGN KEY(item,revision) REFERENCES shop_revision(item,revision))""")
    con.execute("CREATE INDEX shop_intervals ON shop_purchase(subject,item,expires)")
    for table in ("shop_revision", "shop_purchase"):
        for action in ("UPDATE", "DELETE"):
            con.execute(f"""CREATE TRIGGER {table}_no_{action} BEFORE {action} ON {table}
                BEGIN SELECT RAISE(ABORT,'Immutable shop history'); END""")
    con.execute("""CREATE TRIGGER shop_purchase_reference BEFORE INSERT ON shop_purchase
        WHEN EXISTS(SELECT 1 FROM shop_purchase WHERE subject=NEW.subject AND request_key=NEW.request_key)
          OR EXISTS(SELECT 1 FROM shop_purchase WHERE wallet_id=NEW.wallet_id)
          OR NOT EXISTS(SELECT 1 FROM shop_subject WHERE subject=NEW.subject)
          OR NOT EXISTS(SELECT 1 FROM shop_revision WHERE item=NEW.item AND revision=NEW.revision)
          OR (NEW.source='purchase' AND NOT EXISTS(
              SELECT 1 FROM wallet w JOIN shop_subject s ON s.pilot_id=w.pilot_id
              WHERE s.subject=NEW.subject AND w.id=NEW.wallet_id AND w.kind='shop' AND w.amount=-NEW.price))
        BEGIN SELECT RAISE(ABORT,'Invalid shop receipt'); END""")
    con.execute("""CREATE UNIQUE INDEX shop_wallet_link ON shop_purchase(wallet_id)""")
    con.execute("""CREATE TABLE shop_unresolved(
        pilot_id TEXT, item TEXT, reason TEXT NOT NULL, reg TEXT)""")
    con.execute("""CREATE TRIGGER shop_reserve_id BEFORE INSERT ON shop_product
        WHEN EXISTS(SELECT 1 FROM shop_product WHERE id=NEW.id)
          OR EXISTS(SELECT 1 FROM shop_unresolved WHERE item=NEW.id)
        BEGIN SELECT RAISE(ABORT,'Reserved shop identity'); END""")
    con.execute("""CREATE TRIGGER shop_fixed_identity BEFORE UPDATE ON shop_product
        BEGIN SELECT RAISE(ABORT,'Immutable shop identity'); END""")
    con.execute("""CREATE TRIGGER shop_keep_identity BEFORE DELETE ON shop_product
        BEGIN SELECT RAISE(ABORT,'Reserved shop identity'); END""")
    con.execute("""CREATE TRIGGER shop_valid_revision BEFORE INSERT ON shop_revision
        WHEN NOT EXISTS(SELECT 1 FROM shop_product WHERE id=NEW.item)
          OR NEW.revision != COALESCE((SELECT max(revision) FROM shop_revision WHERE item=NEW.item),0)+1
          OR EXISTS(SELECT 1 FROM shop_revision WHERE item=NEW.item AND state='deleted')
        BEGIN SELECT RAISE(ABORT,'Invalid shop revision'); END""")

    for kind, definitions in groups.items():
        for index, (item, terms) in enumerate(definitions.items()):
            con.execute("INSERT INTO shop_product VALUES(?,?,?,1)", (item, kind, index))
            con.execute("INSERT INTO shop_revision VALUES(?,1,'active',?,?)",
                        (item, index, json.dumps(terms, allow_nan=False)))

    # Callsigns may be reused. Keep historical stock under a reserved
    # non-pilot identifier and leave the name on the aircraft for moderation.
    con.execute("""INSERT INTO shop_subject(subject,pilot_id)
                   SELECT lower(hex(randomblob(16))),id FROM pilots""")
    con.execute("""CREATE TABLE shop_archived_names(
        subject TEXT NOT NULL, reg TEXT NOT NULL, name TEXT, PRIMARY KEY(subject,reg))""")
    con.execute("""CREATE TRIGGER shop_enrol AFTER INSERT ON pilots
        BEGIN INSERT INTO shop_subject(subject,pilot_id) VALUES(lower(hex(randomblob(16))),NEW.id); END""")
    con.execute("""CREATE TRIGGER shop_archive BEFORE DELETE ON pilots BEGIN
        UPDATE shop_owned SET pilot_id='archived:'||(SELECT subject FROM shop_subject WHERE pilot_id=OLD.id)
            WHERE pilot_id=OLD.id;
        INSERT INTO shop_archived_names SELECT s.subject,a.reg,a.name FROM airframes a
            JOIN shop_subject s ON a.named_by=s.pilot_id WHERE s.pilot_id=OLD.id;
        UPDATE airframes SET named_by=NULL WHERE named_by=OLD.id;
        UPDATE shop_subject SET former_id=OLD.id, pilot_id=NULL,
            archived_prefs=CASE WHEN json_valid(OLD.prefs) THEN json_object(
                'frame',json_extract(OLD.prefs,'$.frame'),'shelf',json_extract(OLD.prefs,'$.shelf'),
                'featured_patches',json_extract(OLD.prefs,'$.featured_patches')) END
            WHERE pilot_id=OLD.id;
        END""")
    con.execute("""INSERT INTO shop_unresolved
        SELECT o.pilot_id,o.item,CASE WHEN p.id IS NULL THEN 'missing pilot'
            WHEN o.bought<p.joined THEN 'predates pilot' ELSE 'unknown item' END,NULL
        FROM shop_owned o LEFT JOIN pilots p ON p.id=o.pilot_id
        LEFT JOIN shop_product d ON d.id=o.item
        WHERE p.id IS NULL OR o.bought<p.joined OR d.id IS NULL""")
    con.execute("""INSERT INTO shop_unresolved
        SELECT named_by,NULL,'missing namer',reg FROM airframes
        WHERE named_by IS NOT NULL AND NOT EXISTS(SELECT 1 FROM pilots WHERE id=named_by)""")
    for pid, item, reason, reg in con.execute("SELECT * FROM shop_unresolved"):
        logging.warning("Shop migration: unresolved %s for %r (%r)", reason, pid, item or reg)
        if reg:
            con.execute("UPDATE airframes SET named_by=NULL WHERE reg=?", (reg,))
        elif reason != "unknown item":
            con.execute("UPDATE shop_owned SET pilot_id=? WHERE pilot_id=? AND item=?",
                        ("unresolved:" + pid, pid, item))
    # A kept former flight proves this callsign was recycled. Naming has
    # no timestamp, so leave ambiguous names in place for staff review.
    con.execute("""INSERT INTO shop_unresolved
        SELECT named_by,NULL,'possible prior namer',reg FROM airframes a
        WHERE named_by IN (SELECT pilot_id FROM shop_subject)
        AND (EXISTS(SELECT 1 FROM pireps WHERE pilot_id='EX-'||a.named_by)
             OR EXISTS(SELECT 1 FROM shop_unresolved u WHERE u.pilot_id=a.named_by
                       AND u.reason='predates pilot'))""")
    con.execute("""UPDATE airframes SET named_by=NULL
        WHERE reg IN (SELECT reg FROM shop_unresolved WHERE reason='possible prior namer')""")
    # Opening balances carry no invented purchase date, price or wallet link.
    now = time.time()
    con.execute("""INSERT INTO shop_purchase(subject,request_key,item,revision,detail,starts,expires,source)
        SELECT s.subject,'opening:'||o.item,o.item,1,json_object('qty',o.qty,'recorded_bought',o.bought),
               ?,o.expires,'opening'
        FROM shop_owned o JOIN shop_subject s ON s.pilot_id=o.pilot_id
        JOIN shop_product p ON p.id=o.item WHERE o.qty>0 AND (COALESCE(o.expires,0)=0 OR o.expires>?)""", (now, now))
    con.execute("CREATE INDEX shop_former_pilot ON shop_subject(former_id)")
    con.execute("INSERT INTO shop_schema VALUES(1)")
    shop_art.migrate(con)


def subject(con, pid):
    row = con.execute("SELECT subject FROM shop_subject WHERE pilot_id=?", (pid,)).fetchone()
    if not row:
        raise ValueError("This pilot account is unavailable.")
    return row[0]


def resolve(con, item=None):
    """One published projection, grouped by kind, with historical owner access."""
    sql = """SELECT p.id,p.kind,p.seed_order,p.seeded,r.revision,r.state,r.terms
             FROM shop_product p JOIN shop_revision r ON r.item=p.id
             WHERE r.revision=(SELECT max(revision) FROM shop_revision WHERE item=p.id AND state!='draft')
             AND r.state!='deleted'"""
    params = ()
    if item is not None:
        sql += " AND p.id=?"
        params = (item,)
    result = {kind: {} for kind in ("patch", "frame", "perk", "timed", "gear", "collectible", "service")}
    for key, kind, order, seeded, revision, state, terms in con.execute(sql + " ORDER BY r.position,p.id", params):
        result[kind][key] = dict(json.loads(terms), revision=revision, state=state,
                                 seed_order=order, seeded=bool(seeded))
    return result


def available(product, now):
    return (product["state"] == "active"
            and (not product.get("until") or time.strftime("%Y-%m-%d", time.gmtime(now)) <= product["until"])
            and (product.get("start") is None or product["start"] <= now)
            and (product.get("end") is None or now < product["end"]))


def publish(con, item, expected, terms, state="active"):
    """Append a validated version of an existing definition under a writer lock."""
    current = resolve(con, item)
    kind = next((k for k, rows in current.items() if item in rows), None)
    if not kind or current[kind][item]["revision"] != expected:
        raise Conflict("Shop definition changed. Refresh and try again.")
    if not con.in_transaction:
        raise ValueError("Publishing requires a transaction.")
    if state not in ("active", "retired", "disabled"):
        raise ValueError("Invalid shop state.")
    old, position = con.execute("SELECT terms,position FROM shop_revision WHERE item=? AND revision=?",
                                (item, expected)).fetchone()
    old = json.loads(old)
    if not isinstance(terms, dict) or terms.keys() != old.keys():
        raise ValueError("Invalid shop fields.")
    bounds = {"price": (0, 40000) if item == "naming" else (1, 1_000_000), "days": (1, 30 if kind == "timed" else 365),
              "bonus": (1, 5), "max": (1, 5 if item == "jumpseat_pass" else 3),
              "base": (0, 100), "per_nm": (0, .20)}
    for field, value in terms.items():
        if field in bounds:
            lo, hi = bounds[field]
            allowed_types = (float, int) if field == "per_nm" else (int,)
            if type(value) not in allowed_types or not lo <= value <= hi:
                raise ValueError("Invalid shop " + field)
        elif field in ("name", "blurb"):
            if not isinstance(value, str) or not value.strip() or len(value) > (80 if field == "name" else 500):
                raise ValueError("Invalid shop text.")
        elif value != old[field]:
            raise ValueError("Unsupported shop field change.")
    con.execute("INSERT INTO shop_revision VALUES(?,?,?,?,?)",
                (item, expected + 1, state, position, json.dumps(terms, allow_nan=False)))


def confirmation(con, pid, item, body, detail=""):
    owner = subject(con, pid)
    revision = body.get("revision")
    key = body.get("request_key")
    if "revision" not in body and "request_key" not in body:
        # Pre-upgrade clients only know the immutable first seed.
        return owner, uuid4().hex, 1, False
    if type(revision) is not int or not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", key):
        raise Conflict("Refresh the shop and confirm your purchase again.")
    row = con.execute("SELECT item,revision,detail FROM shop_purchase WHERE subject=? AND request_key=?",
                      (owner, key)).fetchone()
    if row and tuple(row) != (item, revision, detail):
        raise Conflict("This confirmation belongs to a different purchase.")
    return owner, key, revision, bool(row)


def check(product, revision, body):
    if product["revision"] != revision or (not product["seeded"] and "revision" not in body):
        raise Conflict("Shop terms have changed. Refresh the shop and confirm again.")
    if not available(product, time.time()):
        raise ValueError("This item is no longer on sale.")


def record(con, owner, key, item, revision, price, wallet, detail="", start=None, end=None):
    con.execute("""INSERT INTO shop_purchase(subject,request_key,item,revision,detail,purchased,price,
                   wallet_id,starts,expires,source) VALUES(?,?,?,?,?,?,?,?,?,?,'purchase')""",
                (owner, key, item, revision, detail, time.time(), price, wallet, start, end))
