"""Read-only dispatch release JSON for a cockpit tablet (an X-Plane or MSFS EFB, a phone on the glareshield).

    GET /api/tablet/release/current         the key owner's booked flight
    GET /api/tablet/release/<flight>        the key owner's latest release for that flight number (booked or filed)

Each pilot makes a personal tablet key on their profile (Profile > Cockpit tablet). It goes in the header
"Authorization: Bearer <key>", never in the address. PAC stores only its SHA-256 hash and shows the key once.

A tablet key opens these two addresses and nothing else. It lives in its own table, so the site's normal sign-in
(auth.current, which accepts PAC ACARS app keys) never sees it, and a PAC ACARS app key can't read these addresses.
A key reads only its own pilot's flights. The JSON is release_view.tablet() of the same release the printed
paperwork shows (app.release_document / app.archived_release)."""
import hashlib
import json
import re
import secrets
import threading
import time
from contextlib import closing

from flask import Blueprint, Response, jsonify, request

PREFIX = "pactab_"
KEY_RE = re.compile(r"^pactab_[A-Za-z0-9_-]{43}$")
FLIGHT_RE = re.compile(r"^[A-Z0-9]{2,12}$")
PER_KEY = (60, 60)        # 60 requests a minute per key: a tablet refreshing every few seconds is fine
BAD_KEY = (20, 600)       # 20 wrong keys in 10 minutes from one address, then wait
_hits, _lock = {}, threading.Lock()

bp = Blueprint("tablet", __name__)
C = {}


def init(ctx):
    """ctx: db, load_booking, release_document, archived_release, callsign (booking -> ATC callsign),
    release_callsign (dispatch -> ATC callsign), client_ip."""
    C.update(ctx)


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS tablet_keys (
        key_hash TEXT PRIMARY KEY, pilot_id TEXT NOT NULL, hint TEXT NOT NULL, created REAL NOT NULL, last_used REAL)""")
    con.execute("CREATE INDEX IF NOT EXISTS tablet_keys_pilot ON tablet_keys(pilot_id)")
    con.execute("""CREATE TRIGGER IF NOT EXISTS tablet_keys_revoke_on_pilot_delete
        AFTER DELETE ON pilots BEGIN DELETE FROM tablet_keys WHERE pilot_id=OLD.id; END""")


def _hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


def _limited(bucket, rule):
    limit, window = rule
    now = time.time()
    with _lock:
        if len(_hits) > 5000:
            for k in [k for k, v in _hits.items() if not v or now - v[-1] > 600]:
                _hits.pop(k, None)
        recent = [t for t in _hits.get(bucket, []) if now - t < window]
        if len(recent) >= limit:
            _hits[bucket] = recent
            return int(window - (now - recent[0])) + 1
        recent.append(now)
        _hits[bucket] = recent
    return 0


def _error(message, status, retry=None):
    resp = jsonify(error=message)
    resp.status_code = status
    if retry:
        resp.headers["Retry-After"] = str(retry)
    return _cors(resp)


def _cors(resp):
    # The key travels in a header, not a cookie, so a browser-based EFB on any origin may read its own pilot's release.
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Authorization"
    resp.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
    resp.headers["Access-Control-Max-Age"] = "600"
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _pilot_for_key():
    """(pilot_id, None) for a valid key, or (None, error response)."""
    ip = C["client_ip"]() if C.get("client_ip") else (request.remote_addr or "")
    header = request.headers.get("Authorization", "")
    key = header[7:].strip() if header[:7].lower() == "bearer " else ""
    if KEY_RE.match(key):
        with closing(C["db"]()) as con, con:
            row = con.execute("SELECT key_hash, pilot_id FROM tablet_keys WHERE key_hash=?", (_hash(key),)).fetchone()
            if row:
                pilot = con.execute("SELECT status FROM pilots WHERE id=?", (row["pilot_id"],)).fetchone()
                if pilot and pilot["status"] not in ("Suspended", "Removed"):
                    wait = _limited("key:" + row["key_hash"], PER_KEY)
                    if wait:
                        return None, _error("Too many requests. Slow down and try again shortly.", 429, wait)
                    con.execute("UPDATE tablet_keys SET last_used=? WHERE key_hash=?", (time.time(), row["key_hash"]))
                    return row["pilot_id"], None
    wait = _limited("bad:" + ip, BAD_KEY)
    if wait:
        return None, _error("Too many wrong keys. Wait a few minutes and try again.", 429, wait)
    return None, _error("Invalid or missing tablet key.", 401)


def _json(data):
    """The release in the documented field order (jsonify would sort the keys)."""
    return _cors(Response(json.dumps(data, ensure_ascii=False, separators=(",", ":")), mimetype="application/json"))


def _from_booking(pid, booking):
    d = C["release_document"](booking, pid)
    import release_view
    return release_view.tablet(d, callsign=C["callsign"](booking), edition=d.get("edition") or 1,
                               updated_at=d.get("updated_at"))


def _from_pirep(detail):
    d = C["archived_release"](detail)
    import release_view
    return release_view.tablet(d, callsign=C["release_callsign"](d), edition=d.get("edition") or 1,
                               updated_at=d.get("updated_at"))


@bp.after_request
def _tablet_cors(resp):
    # Flask answers a browser's OPTIONS preflight on its own; this adds the headers to that answer too.
    return _cors(resp) if request.path.startswith("/api/tablet/") else resp


@bp.get("/api/tablet/release/current")
def current_release():
    pid, err = _pilot_for_key()
    if err:
        return err
    booking = C["load_booking"](pid)
    if not booking or not booking.get("dispatch"):
        return _error("No release: you have no booked flight with a dispatch release yet.", 404)
    return _json(_from_booking(pid, booking))


@bp.get("/api/tablet/release/<flight>")
def flight_release(flight):
    pid, err = _pilot_for_key()
    if err:
        return err
    number = str(flight).strip().upper()
    if not FLIGHT_RE.match(number):
        return _error("No release for that flight number.", 404)
    booking = C["load_booking"](pid)
    if booking and booking.get("dispatch") and str(booking.get("flight_number") or "").upper() == number:
        return _json(_from_booking(pid, booking))
    import pirep_documents
    with closing(C["db"]()) as con, con:
        con.execute("BEGIN")
        row = con.execute("""SELECT id,detail FROM pireps WHERE pilot_id=? AND UPPER(flight_number)=?
                             AND json_extract(detail, '$.dispatch') IS NOT NULL
                             ORDER BY filed_at DESC, id DESC LIMIT 1""", (pid, number)).fetchone()
        if not row:
            return _error("No release for that flight number.", 404)
        try:
            detail = pirep_documents.hydrate(con, row["id"], json.loads(row["detail"]), row["detail"])
        except (TypeError, ValueError, RecursionError):
            return _error("Historical dispatch evidence failed integrity verification.", 503)
    return _json(_from_pirep(detail))


# ---------------------------------------------------------------- the pilot's own key (Profile > Cockpit tablet)
def _status(con, pid):
    row = con.execute("SELECT hint, created, last_used FROM tablet_keys WHERE pilot_id=? ORDER BY created DESC LIMIT 1",
                      (pid,)).fetchone()
    return {"key": {"hint": row["hint"], "created": row["created"], "last_used": row["last_used"]} if row else None}


@bp.get("/api/profile/tablet-key")
def key_status():
    pid = C["current_pilot_id"]()
    with closing(C["db"]()) as con:
        resp = jsonify(_status(con, pid))
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@bp.post("/api/profile/tablet-key")
def key_create():
    """Makes a new key and shows it once. A pilot has one key: making a new one revokes the old one."""
    pid = C["current_pilot_id"]()
    key = PREFIX + secrets.token_urlsafe(32)
    with closing(C["db"]()) as con, con:
        con.execute("DELETE FROM tablet_keys WHERE pilot_id=?", (pid,))
        con.execute("INSERT INTO tablet_keys (key_hash, pilot_id, hint, created) VALUES (?,?,?,?)",
                    (_hash(key), pid, key[-4:], time.time()))
        out = _status(con, pid)
    out["new_key"] = key
    resp = jsonify(out)
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@bp.delete("/api/profile/tablet-key")
def key_revoke():
    pid = C["current_pilot_id"]()
    with closing(C["db"]()) as con, con:
        con.execute("DELETE FROM tablet_keys WHERE pilot_id=?", (pid,))
    return jsonify({"key": None})
