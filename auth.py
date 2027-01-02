"""Sign-in for the PAC website and the PAC ACARS app.

* Pilots sign in with their pilot ID and a password (stored only as a salted hash).
* The very first time, the founder chooses a password for their existing pilot record,
  so the logbook, career and settings stay exactly as they are.
* New pilots (and forgotten passwords) get a one-time link from staff to set a password.
* The ACARS app signs in once and keeps a key (only its hash is stored here).
* A gatekeeper checks every request: public pages for visitors, the rest for signed-in
  pilots, and Staff for staff accounts.
"""
from __future__ import annotations

from contextlib import closing
import hashlib
import secrets
import sqlite3
import time

from flask import Blueprint, current_app, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.wsgi import get_current_url

from client_ip import client_ip

bp = Blueprint("auth", __name__)
C = {}  # db, settings, founder_id: set by init()

MIN_PASSWORD = 8
SESSION_DAYS = 30
INVITE_DAYS = 7
API_KEY_USAGE_INTERVAL = 60

# Requests anyone may make (the public pages: Home, Fleet, Handbook, applying, downloading PAC ACARS)
PUBLIC_GET = ("/api/academy/", "/api/group/", "/api/conflict-zones", "/api/bootstrap", "/api/va/home", "/api/va/board", "/api/fleet", "/api/news", "/api/site-updates", "/api/gallery",
              "/api/profile/photo", "/api/acars/app/download", "/api/auth/", "/api/live",
              "/api/bot/",   # the Discord bot's own API checks its secret itself (botlink.py)
              "/api/partner-photos", "/api/partner-photo/", "/api/public/roster", "/api/public/group-flight", "/api/public/track/", "/api/public/network", "/healthz",
              "/api/group-flight.ics")   # credited Commons photos on landing cards
PUBLIC_POST = ("/api/applications", "/api/usage", "/api/auth/setup", "/api/auth/login", "/api/auth/accept", "/api/auth/token", "/api/auth/logout", "/api/auth/badge/tap", "/api/auth/badge/forget",
               "/api/bot/link", "/api/bot/unlink", "/api/bot/weekly/posted", "/api/bot/activity/reminded", "/api/bot/claim",
               "/api/bot/booking-expiry-dm")   # the bot API checks its own secret (botlink.py)
STAFF_PREFIXES = ("/api/staff/",)
STAFF_EXACT_POST = ("/api/fleet",)  # editing aircraft types and photos on the Fleet page

_attempts = {}  # sign-in attempts per address, to slow down password guessing


def init(ctx):
    C.update(ctx)
    C["db"]().close()  # opening the database prepares it (see migrate)


def migrate(con):
    """Sign-in columns and tables, added to any logbook that doesn't have them yet."""
    cols = {r[1] for r in con.execute("PRAGMA table_info(pilots)")}
    if cols and "password_hash" not in cols:
        con.execute("ALTER TABLE pilots ADD COLUMN password_hash TEXT")
    if cols and "password_set" not in cols:
        con.execute("ALTER TABLE pilots ADD COLUMN password_set REAL")
    con.execute("""CREATE TABLE IF NOT EXISTS invites (token_hash TEXT PRIMARY KEY, pilot_id TEXT, created REAL, expires REAL,
        used REAL, purpose TEXT)""")
    con.execute("""CREATE TABLE IF NOT EXISTS badge_tokens (token_hash TEXT PRIMARY KEY, pilot_id TEXT, created REAL,
        last_used REAL, agent TEXT)""")
    if "every_visit" not in {r[1] for r in con.execute("PRAGMA table_info(badge_tokens)")}:
        con.execute("ALTER TABLE badge_tokens ADD COLUMN every_visit INTEGER DEFAULT 0")
    con.execute("""CREATE TRIGGER IF NOT EXISTS auth_revoke_badges_on_pilot_delete
        AFTER DELETE ON pilots BEGIN DELETE FROM badge_tokens WHERE pilot_id=OLD.id; END""")
    con.execute("""CREATE TABLE IF NOT EXISTS api_keys (key_hash TEXT PRIMARY KEY, pilot_id TEXT, label TEXT, created REAL,
        last_used REAL)""")
    # Credentials are pilot-scoped.  Keep this invariant at the database boundary as
    # well as in the staff deletion route: maintenance scripts and legacy code may
    # remove a pilot row directly, and a recycled ID must not inherit credentials.
    con.execute("""CREATE TRIGGER IF NOT EXISTS auth_revoke_invites_on_pilot_delete
        AFTER DELETE ON pilots BEGIN DELETE FROM invites WHERE pilot_id=OLD.id; END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS auth_revoke_api_keys_on_pilot_delete
        AFTER DELETE ON pilots BEGIN DELETE FROM api_keys WHERE pilot_id=OLD.id; END""")


def _hash_token(t):
    return hashlib.sha256(t.encode()).hexdigest()


def founder_id():
    return C["settings"]().get("pilot_id") or "PAC0001"


def setup_needed():
    """No pilot has a password yet: the site is being secured for the first time."""
    with C["db"]() as con:
        return not con.execute("SELECT 1 FROM pilots WHERE password_hash IS NOT NULL LIMIT 1").fetchone()


def pilot_row(pid, con=None):
    if con is not None:
        r = con.execute("SELECT * FROM pilots WHERE id=?", (pid,)).fetchone()
        return dict(r) if r else None
    with C["db"]() as con:
        return pilot_row(pid, con)


def _session_pilot(pid, con=None):
    if con is None:
        with closing(C["db"]()) as db:
            return _session_pilot(pid, db)
    row = con.execute("""SELECT p.*, s.subject AS session_subject,
        EXISTS(SELECT 1 FROM shop_subject WHERE former_id=p.id) AS recycled
        FROM pilots p LEFT JOIN shop_subject s ON s.pilot_id=p.id WHERE p.id=?""", (pid,)).fetchone()
    return dict(row) if row else None


def session_pilot(con):
    """Recheck the active website account and session subject on the caller's connection."""
    pid = session.get("pid")
    pilot = _session_pilot(pid, con) if pid else None
    if not active_pilot(pilot):
        return None
    subject = session.get("pilot_subject")
    if (subject is None and pilot["recycled"]) or (subject is not None and subject != pilot["session_subject"]):
        return None
    return pilot


def request_authority():
    original = request.environ.get("werkzeug.proxy_fix.orig", {})
    return get_current_url({**request.environ, **original}, host_only=True).rstrip("/")


def same_origin(app, *, session_token=False):
    origin = request.headers.get("Origin")
    authority = request_authority()
    # Caddy preserves Host but can terminate TLS before the WSGI server.
    return (origin is None or origin == authority or
            (session_token and app.config["SESSION_COOKIE_SECURE"] and authority.startswith("http://")
             and origin == "https://" + authority.removeprefix("http://")))


def same_origin_browser_request(app):
    """Check requests from legacy forms and links with no session token header."""
    fetch_site = request.headers.get("Sec-Fetch-Site")
    if fetch_site in ("cross-site", "same-site") or request.headers.get("Origin") == "null":
        return False
    if fetch_site == "same-origin" and app.config["SESSION_COOKIE_SECURE"]:
        origin = request.headers.get("Origin")
        if origin == "https://" + request_authority().removeprefix("http://"):
            return True
    return same_origin(app)


def ensure_website_csrf_scope():
    """Restore the missing scope of a validated, same-origin website session."""
    scope = session.get("hoppie_csrf_scope")
    if not scope:
        scope = session["hoppie_csrf_scope"] = secrets.token_urlsafe(18)
    return scope


def public_pilot(r):
    import staff_capabilities

    grants = []
    observer = ceo = False
    try:
        import company
        with closing(C["db"]()) as con, con:
            con.execute("BEGIN")
            grants = company.grants_of(con, r["id"])
            observer = company.is_observer(con, r["id"])
            ceo = "ceo" in company.roles_of(con, r["id"])
    except Exception:
        grants = []
        observer = ceo = False
    return {"id": r["id"], "name": r["name"], "staff": bool(r.get("staff")), "staff_observer": observer, "staff_ceo": ceo,
            "status": r.get("status"), "staff_caps": staff_capabilities.sections(grants), "staff_grants": grants}


def active_pilot(pilot):
    return bool(pilot and pilot["password_hash"] and pilot["status"] not in ("Suspended", "Removed"))


def current():
    """The signed-in pilot for this request (from the session, or an ACARS app key), or None."""
    if "pilot" in g.__dict__:
        return g.pilot
    g.pilot = None
    pid = session.get("pid")
    auth = request.headers.get("Authorization", "")
    if not pid and auth.startswith("Bearer "):
        kh = _hash_token(auth[7:].strip())
        with closing(C["db"]()) as con:
            k = con.execute("SELECT pilot_id,last_used FROM api_keys WHERE key_hash=?", (kh,)).fetchone()
            if k:
                pid = k["pilot_id"]
                now = time.time()
                cutoff = now - API_KEY_USAGE_INTERVAL
                if k["last_used"] is None or k["last_used"] < cutoff:
                    # Last-used is telemetry. Verify the key on every request and
                    # give operational writers priority over this optional touch.
                    con.execute("PRAGMA busy_timeout=0")
                    try:
                        with con:
                            con.execute("""UPDATE api_keys SET last_used=? WHERE key_hash=?
                                           AND (last_used IS NULL OR last_used<?)""", (now, kh, cutoff))
                    except sqlite3.OperationalError as exc:
                        if ((getattr(exc, "sqlite_errorcode", 0) or 0) & 255) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                            raise
    if pid:
        session_pid = session.get("pid")
        r = _session_pilot(pid) if session_pid else pilot_row(pid)
        if active_pilot(r):
            if session_pid:
                signed_subject = session.get("pilot_subject")
                if (signed_subject is None and r["recycled"]) or (
                        signed_subject is not None and signed_subject != r["session_subject"]):
                    session.clear()
                    return None
            g.pilot = r
        elif pid == session.get("pid"):
            session.clear()
    return g.pilot


def current_id():
    p = current()
    return p["id"] if p else None


def is_staff():
    p = current()
    return bool(p and p.get("staff"))


def scheduling_administrator(con, pilot):
    """Scheduling policy is shared by active Site Administrators and the CEO."""
    import staff_roles
    return bool(active_pilot(pilot) and (pilot["staff"] or staff_roles.has_ceo(con, pilot["id"])))


def cargo_workspace_rule(rule):
    return rule in ("/api/staff/cargo-demand", "/api/staff/cargo-stock") or rule.startswith("/api/staff/cargo-demand/")


def may_staff_path(con, pilot, path, method):
    import company
    import observer_access
    from staff_capabilities import otto_operation
    import staff_roles

    pid = pilot["id"]
    rule = request.url_rule.rule if request.url_rule else path
    website_session = session.get("pid") == pid
    if website_session and method == "GET" and rule == "/api/staff/cargo-demand/integrity":
        from finance_api import report_access

        if report_access(con, pilot, "ledger"):
            return True
    if website_session and rule in ("/api/staff/site-updates", "/api/staff/booking-expiration"):
        return scheduling_administrator(con, pilot)
    if website_session and (rule == "/api/staff/airspace" or rule.startswith("/api/staff/airspace/")):
        if scheduling_administrator(con, pilot):
            return True
    if website_session and method == "GET" and rule == "/api/staff/fleet-types" and scheduling_administrator(con, pilot):
        return True
    return (bool(pilot["staff"]) or company.may_path(con, pid, rule, method)
            or (website_session and rule in ("/api/staff/diagnostic-backups", "/api/staff/diagnostic-backups/progress",
                "/api/staff/diagnostic-backups/analysis", "/api/staff/diagnostic-backups/download")
                and scheduling_administrator(con, pilot))
            or (website_session and (rule == "/api/staff/mx" or rule.startswith("/api/staff/mx/"))
                and scheduling_administrator(con, pilot))
            or (website_session and otto_operation(rule, method) and staff_roles.has_ceo(con, pid))
            or (website_session and (rule in ("/api/staff/features", "/api/staff/scheduled-mode", "/api/staff/schedules", "/api/staff/programmes")
                or rule.startswith(("/api/staff/schedules/", "/api/staff/cargo-commercial/"))
                or cargo_workspace_rule(rule)) and scheduling_administrator(con, pilot))
            or (website_session and company.is_observer(con, pid)
                and observer_access.observer_read_allowed(rule, method)))


def gatekeeper():
    """Runs before every request."""
    import company
    path, method = request.path, request.method
    if request.blueprint == "planning_api":
        return None  # the dedicated service credential is checked by the Planning API
    if path.startswith("/api/"):
        scheme, _, bearer = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() == "bearer" and bearer.startswith("pacp_"):
            return jsonify(error="Planning credentials are only accepted by the Planning API."), 401
    # Public handbook rules contain no pilot records or credentials.
    if path == "/api/va/config" and method == "GET":
        return None
    if not path.startswith("/api/") and path != "/dispatch":
        return None  # the pages and their files: the page itself asks visitors to sign in
    if path == "/dispatch":
        return None if current() else ("Sign in to see the dispatch release.", 401)
    if path.startswith("/api/group/") and method in ("GET", "OPTIONS"):
        return None  # the group hub feed checks its own key
    if path.startswith("/api/tablet/") and method in ("GET", "OPTIONS"):
        return None  # the cockpit tablet's release checks its own tablet key (tablet.py), never the session
    if method == "GET" and any(path == p or path.startswith(p.rstrip("/") + "/") or (p.endswith("/") and path.startswith(p))
                               for p in PUBLIC_GET):
        return None
    if method == "POST" and path in PUBLIC_POST:
        return None
    if (path == "/api/staff/diagnostic-backups" or path.startswith("/api/staff/diagnostic-backups/")) and not session.get("pid"):
        return jsonify(error="Sign in on the PAC website."), 401, {"Cache-Control": "private, no-store"}
    # These workspaces check the active web session and current grants themselves.
    # Do not resolve bearer keys or open a database connection on their behalf.
    if request.blueprint in ("staff_finance", "enterprise_expenses", "staff_earnings", "staff_notifications", "staff_personnel",
                             "database_maintenance", "planning_admin", "fleet_profile_admin"):
        return None
    p = current()
    if not p:
        return jsonify({"error": "Please sign in.", "signin": True}), 401
    staff_path = path.startswith(STAFF_PREFIXES)
    if staff_path or (method != "GET" and any(path == x or path.startswith(x + "/") for x in STAFF_EXACT_POST)):
        if not p.get("staff"):
            # Full admins fall through above. A role-holder may still reach the
            # narrow, non-sensitive /api/staff/ sections their roles are scoped
            # to in the capability catalogue. Everything else defaults to 403.
            if staff_path:
                try:
                    with closing(C["db"]()) as con, con:
                        if may_staff_path(con, p, path, method):
                            rule = request.url_rule.rule if request.url_rule else path
                            scheduling = rule in ("/api/staff/booking-expiration", "/api/staff/features", "/api/staff/scheduled-mode", "/api/staff/schedules", "/api/staff/programmes") or rule.startswith("/api/staff/schedules/") or cargo_workspace_rule(rule)
                            g.observer_access = company.is_observer(con, p["id"]) and not (
                                scheduling and scheduling_administrator(con, p))
                            return None
                except Exception:
                    pass
            return jsonify({"error": "That's for staff only."}), 403
    return None


def _set_password(pid, password):
    with C["db"]() as con:
        con.execute("UPDATE pilots SET password_hash=?, password_set=? WHERE id=?",
                    (generate_password_hash(password), time.time(), pid))


def _check_new_password(pw):
    if len(pw or "") < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters for your password."
    if pw.lower() in ("password", "12345678", "123456789", "qwertyui", "pagani123", "pacacars"):
        return "That password is too easy to guess. Choose another."
    return None


def _sign_in(pilot, remember):
    session.clear()
    session["pid"] = pilot["id"]
    session["pilot_subject"] = pilot["session_subject"]
    session["hoppie_csrf_scope"] = secrets.token_urlsafe(18)
    session.permanent = bool(remember)


def _too_many(key):
    now = time.time()
    tries = [t for t in _attempts.get(key, []) if now - t < 900]
    _attempts[key] = tries
    return len(tries) >= 10


# ---------------------------------------------------------------- routes
@bp.get("/api/auth/me")
def me():
    p = current()
    b = None if p else _badge_pilot()[0]
    setup = setup_needed()
    response = jsonify({"signed_in": bool(p), "pilot": public_pilot(p) if p else None, "setup_needed": setup,
                        "badge_every_visit": bool(b and b.get("every_visit")),
                        "founder_id": founder_id() if setup else None})
    response.cache_control.private = True
    response.cache_control.no_store = True
    return response


@bp.post("/api/auth/setup")
def setup():
    """First time only: the founder chooses a password for their existing pilot record."""
    if not setup_needed():
        return jsonify({"error": "The site already has sign-in set up. Sign in instead."}), 409
    b = request.json or {}
    err = _check_new_password(b.get("password"))
    if err:
        return jsonify({"error": err}), 400
    pid = founder_id()
    with C["db"]() as con:
        if not con.execute("SELECT 1 FROM pilots WHERE id=?", (pid,)).fetchone():
            return jsonify({"error": f"Pilot {pid} wasn't found in the logbook."}), 500
        con.execute("UPDATE pilots SET staff=1 WHERE id=?", (pid,))
    _set_password(pid, b["password"])
    _sign_in(_session_pilot(pid), True)
    return jsonify({"ok": True, "pilot": public_pilot(pilot_row(pid))})


@bp.post("/api/auth/login")
def login():
    b = request.json or {}
    key = client_ip()
    if _too_many(key):
        return jsonify({"error": "Too many attempts. Wait 15 minutes and try again."}), 429
    pid = str(b.get("pilot_id") or "").strip().upper()
    r = _session_pilot(pid)
    if not r or not r.get("password_hash") or not check_password_hash(r["password_hash"], str(b.get("password") or "")):
        _attempts.setdefault(key, []).append(time.time())
        return jsonify({"error": "That pilot ID and password don't match."}), 401
    if r.get("status") in ("Suspended", "Removed"):
        return jsonify({"error": "This account isn't active. Contact PAC staff."}), 403
    _attempts.pop(key, None)
    _sign_in(r, b.get("remember", True))
    return jsonify({"ok": True, "pilot": public_pilot(r)})


@bp.post("/api/auth/logout")
def logout():
    session.clear()
    return jsonify({"ok": True})


@bp.post("/api/auth/password")
def change_password():
    p = current()
    if not p:
        return jsonify({"error": "Please sign in."}), 401
    b = request.json or {}
    if not check_password_hash(p["password_hash"], str(b.get("current") or "")):
        return jsonify({"error": "Your current password isn't right."}), 400
    err = _check_new_password(b.get("new"))
    if err:
        return jsonify({"error": err}), 400
    _set_password(p["id"], b["new"])
    return jsonify({"ok": True})


def site_address(raw):
    """The website address for links in letters: always https for a real domain, since browsers and mail filters
    distrust plain http links. Addresses on this PC or the home network are left as they are."""
    url = str(raw or "").strip().rstrip("/")
    if not url:
        return ""
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    host = url.split("://", 1)[1].split("/", 1)[0].split(":", 1)[0].lower()
    local = (host in ("localhost", "127.0.0.1") or host.startswith(("192.168.", "10.", "169.254.")) or host.endswith(".local")
             or any(host.startswith(f"172.{n}.") for n in range(16, 32)))
    if url.lower().startswith("http://") and not local:
        url = "https://" + url[7:]
    return url


def matches_pilot_record(con, pid):
    """Bind a Pilot Record action to the account that originally opened it."""
    expected = request.headers.get("X-PAC-Pilot-Record")
    if expected is None:
        return True
    return bool(con.execute("SELECT 1 FROM shop_subject WHERE pilot_id=? AND subject=?", (pid, expected)).fetchone())


def make_invite(pid):
    """A one-time sign-in link for a pilot, valid for INVITE_DAYS. Returns (link, pilot row, purpose) or (None, None, None).
    The address comes from the site's public_url when staff have set one, so links work outside this computer."""
    import staff_roles

    actor = current_id()
    token = secrets.token_urlsafe(24)
    with C["db"]() as con:
        con.execute("BEGIN IMMEDIATE")
        r = pilot_row(pid, con)
        if not r or not matches_pilot_record(con, pid):
            return None, None, None
        protected = bool(r["staff"]) or staff_roles.has_ceo(con, pid)
        if protected and not staff_roles.can_administer(con, actor):
            raise PermissionError("Recovery for a CEO or Site Administrator requires CEO and Site Administrator authority.")
        if protected and not same_origin_browser_request(current_app):
            raise PermissionError("Use a same-origin request to generate a protected sign-in link.")
        purpose = "reset" if r.get("password_hash") else "welcome"
        stored_purpose = "protected_" + purpose if protected else purpose
        con.execute("UPDATE invites SET used=? WHERE pilot_id=? AND used IS NULL", (time.time(), pid))  # older links stop working
        con.execute("INSERT INTO invites (token_hash, pilot_id, created, expires, purpose) VALUES (?,?,?,?,?)",
                    (_hash_token(token), pid, time.time(), time.time() + INVITE_DAYS * 86400, stored_purpose))
    if protected:
        # A delegated administrator can edit the public recruitment URL. Links
        # carrying protected account credentials use the issuing site's address.
        base = request_authority()
        if current_app.config["SESSION_COOKIE_SECURE"] and base.startswith("http://"):
            base = "https://" + base.removeprefix("http://")
    else:
        public = site_address((C["load_json"](C["DATA"] / "site.json", {}) or {}).get("public_url", ""))
        base = public or request.host_url.rstrip("/")
    return f"{base}/#set-password={token}", r, purpose


def invite_link(pid):
    link, _r, _p = make_invite(pid)
    return link


@bp.post("/api/staff/pilots/<pid>/signin-link")
def invite(pid):
    """Staff: a one-time link for a pilot to set (or reset) their password. Valid for 7 days."""
    try:
        link, r, purpose = make_invite(pid)
    except PermissionError as exc:
        return jsonify(error=str(exc)), 403
    if not link:
        return jsonify({"error": "Pilot not found."}), 404
    return jsonify({"ok": True, "link": link, "pilot": public_pilot(r), "days": INVITE_DAYS, "purpose": purpose})


def active_invite(con, token_hash):
    import staff_roles

    i = con.execute("SELECT * FROM invites WHERE token_hash=?", (token_hash,)).fetchone()
    if not i or i["used"] or i["expires"] < time.time():
        return None, None
    p = _session_pilot(i["pilot_id"], con)
    if not p or p["status"] in ("Suspended", "Removed"):
        return None, None
    if (p["staff"] or staff_roles.has_ceo(con, p["id"])) and i["purpose"] not in ("protected_reset", "protected_welcome"):
        return None, None
    return i, p


def expired_invite():
    return jsonify(error="This link has expired or was already used. Ask PAC staff for a new one."), 410


@bp.get("/api/auth/invite/<token>")
def invite_info(token):
    with C["db"]() as con:
        con.execute("BEGIN")
        i, p = active_invite(con, _hash_token(token))
    if not i:
        return expired_invite()
    return jsonify({"pilot": public_pilot(p), "purpose": i["purpose"].removeprefix("protected_")})


@bp.post("/api/auth/accept")
def accept():
    b = request.json or {}
    th = _hash_token(str(b.get("token") or ""))
    with C["db"]() as con:
        con.execute("BEGIN")
        i, _ = active_invite(con, th)
    if not i:
        return expired_invite()
    err = _check_new_password(b.get("password"))
    if err:
        return jsonify({"error": err}), 400
    password_hash = generate_password_hash(b["password"])
    with C["db"]() as con:
        con.execute("BEGIN IMMEDIATE")
        i, p = active_invite(con, th)
        if not i:
            return expired_invite()
        now = time.time()
        con.execute("UPDATE pilots SET password_hash=?, password_set=? WHERE id=?", (password_hash, now, p["id"]))
        con.execute("UPDATE invites SET used=? WHERE token_hash=?", (now, th))
    _sign_in(p, True)
    return jsonify({"ok": True, "pilot": public_pilot(p)})


@bp.post("/api/auth/token")
def app_key():
    """The PAC ACARS app signs in once and receives a key it keeps (only a hash of it is stored here)."""
    b = request.json or {}
    key = client_ip()
    if _too_many(key):
        return jsonify({"error": "Too many attempts. Wait 15 minutes and try again."}), 429
    pid = str(b.get("pilot_id") or "").strip().upper()
    r = pilot_row(pid)
    if not r or not r.get("password_hash") or not check_password_hash(r["password_hash"], str(b.get("password") or "")):
        _attempts.setdefault(key, []).append(time.time())
        return jsonify({"error": "That pilot ID and password don't match."}), 401
    token = "pac_" + secrets.token_urlsafe(32)
    with C["db"]() as con:
        con.execute("INSERT INTO api_keys (key_hash, pilot_id, label, created) VALUES (?,?,?,?)",
                    (_hash_token(token), pid, str(b.get("label") or "PAC ACARS")[:60], time.time()))
    _attempts.pop(key, None)
    return jsonify({"ok": True, "token": token, "pilot": public_pilot(r)})


@bp.post("/api/auth/token/revoke")
def revoke_key():
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        with C["db"]() as con:
            con.execute("DELETE FROM api_keys WHERE key_hash=?", (_hash_token(auth[7:].strip()),))
    return jsonify({"ok": True})


# ---------------------------------------------------------------- badge sign-in (prototype, opt-in)
# The first sign-in on a computer is the normal password. The pilot can then have a badge "issued" to that browser:
# a random token kept in a private cookie (only its hash is stored here). Tapping the badge on the reader signs in
# with that token. Another computer, a cleared browser or "sign out completely" means the password again.
BADGE_COOKIE = "pac_badge"
BADGE_DAYS = 365


def _badge_pilot():
    tok = request.cookies.get(BADGE_COOKIE)
    if not tok:
        return None, None
    with C["db"]() as con:
        con.execute("BEGIN")
        r = con.execute("""SELECT b.pilot_id,b.every_visit FROM badge_tokens b JOIN pilots p ON p.id=b.pilot_id
            WHERE b.token_hash=? AND (p.joined IS NULL OR b.created>=p.joined)""", (_hash_token(tok),)).fetchone()
        if not r:
            return None, tok
        p = _session_pilot(r[0], con)
    if p:
        p = dict(p, every_visit=bool(r[1]))
    return p, tok


def _badge_card(r):
    return {"pilot_id": r["id"], "name": r.get("name"), "status": r.get("status") or "Active",
            "photo": f"/api/profile/photo?pilot={r['id']}", "every_visit": bool(r.get("every_visit"))}


@bp.get("/api/auth/badge")
def badge_status():
    r, _ = _badge_pilot()
    return jsonify({"badge": _badge_card(r) if r else None, "signed_in": bool(current())})


@bp.post("/api/auth/badge/issue")
def badge_issue():
    if not same_origin_browser_request(current_app):
        return jsonify(error="Use a same-origin request to issue a badge."), 403
    tok = secrets.token_urlsafe(32)
    with closing(C["db"]()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        p = session_pilot(con)
        if not p:
            return jsonify(error="Sign in to the website before issuing a badge."), 401
        con.execute("INSERT INTO badge_tokens (token_hash, pilot_id, created, agent) VALUES (?,?,?,?)",
                    (_hash_token(tok), p["id"], time.time(), (request.user_agent.string or "")[:200]))
    resp = jsonify({"ok": True, "badge": _badge_card(p)})
    resp.set_cookie(BADGE_COOKIE, tok, max_age=BADGE_DAYS * 86400, httponly=True, samesite="Lax", secure=request.is_secure)
    return resp


@bp.post("/api/auth/badge/tap")
def badge_tap():
    key = "badge|" + client_ip()
    if _too_many(key):
        return jsonify({"error": "Reader locked. Wait 15 minutes.", "light": "red"}), 429
    r, tok = _badge_pilot()
    if not r:
        _attempts.setdefault(key, []).append(time.time())
        resp = jsonify({"error": "Badge not recognized. Sign in with your password.", "light": "red"})
        resp.delete_cookie(BADGE_COOKIE)
        return resp, 401
    if r.get("status") in ("Suspended", "Removed"):
        return jsonify({"error": "Access denied. See PAC Operations.", "light": "red"}), 403
    with C["db"]() as con:
        con.execute("UPDATE badge_tokens SET last_used=? WHERE token_hash=?", (time.time(), _hash_token(tok)))
    _sign_in(r, not r.get("every_visit"))      # every visit: the session ends when the browser closes
    return jsonify({"ok": True, "light": "green", "pilot": public_pilot(r)})


@bp.post("/api/auth/badge/pref")
def badge_pref():
    r, tok = _badge_pilot()
    p = current()
    if not r or not p or p["id"] != r["id"]:
        return jsonify({"error": "Tap in with this badge first."}), 403
    on = bool((request.json or {}).get("every_visit"))
    with C["db"]() as con:
        con.execute("UPDATE badge_tokens SET every_visit=? WHERE token_hash=?", (int(on), _hash_token(tok)))
    session.permanent = not on
    return jsonify({"ok": True, "every_visit": on})


@bp.post("/api/auth/badge/forget")
def badge_forget():
    tok = request.cookies.get(BADGE_COOKIE)
    if tok:
        with C["db"]() as con:
            con.execute("DELETE FROM badge_tokens WHERE token_hash=?", (_hash_token(tok),))
    resp = jsonify({"ok": True})
    resp.delete_cookie(BADGE_COOKIE)
    return resp
