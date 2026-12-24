"""PAC website speed-up: a short server-side cache for the heavy start-up data, and browser caching for files that
don't change. The droplet has one CPU, so the home page's requests used to queue behind each other.

- GET /api/bootstrap, /api/va/home, /api/va/board: the answer is kept for a few seconds per visitor (60 s for
  visitors who aren't signed in, 10 s for pilots). Any change on the site (any POST, PUT or DELETE, such as a
  booking or a filed PIREP; not the ACARS position updates sent every few seconds) clears the cache at once, so nobody sees their own change late.
- Fonts, versioned files (?v=...) and resized images get browser caching, so repeat visits don't download them again.
Turn it off without undoing anything: set PAC_SPEEDUP=0 in the service and restart."""
import os
import threading
import time

from flask import g, request, session

CACHED = {"/api/bootstrap", "/api/va/home", "/api/va/board"}
# ACARS sends these every few seconds while someone flies; they don't change bookings or pages, so they don't clear the cache
LIVE = {"/api/acars/app/live", "/api/acars/app/checkpoint", "/api/acars/app/sayintentions",
        "/api/plan/scheduled-demand",  # signs an existing offer without changing any stored state
        "/api/usage"}   # the anonymous page-view count sent on every page change: it changes nothing anyone sees
TTL_GUEST, TTL_PILOT = 60, 10
BOOTSTRAP = "/api/bootstrap"
_store, _lock = {}, threading.Lock()


def verified_scope(principal):
    """Use the account accepted by the route's authentication layer."""
    had_session = bool(session.get("pid"))
    pilot = principal() if principal else None
    if pilot:
        return pilot["id"], bool(pilot.get("staff"))
    if not had_session:
        return None, False


def init(app, bootstrap_stamp=None, *, principal=None):
    @app.after_request
    def _bootstrap_privacy(response):
        if request.path == BOOTSTRAP:
            response.cache_control.private = True
            response.cache_control.no_store = True
        return response

    if os.environ.get("PAC_SPEEDUP", "1") == "0":
        print("  speedup: off (PAC_SPEEDUP=0)")
        return

    @app.before_request
    def _speedup_hit():
        if request.method != "GET" or request.path not in CACHED or "Authorization" in request.headers:
            return None
        scope = verified_scope(principal)
        if scope is None:
            return None
        pid, staff = scope
        key = (request.path, request.query_string, pid, staff)
        if request.path == BOOTSTRAP and bootstrap_stamp:
            # Bootstrap includes current role-derived navigation. Include the
            # role revisions so revocation cannot reuse an earlier cached response.
            from contextlib import closing
            import auth, company
            try:
                roles = ()
                if pid:
                    with closing(auth.C["db"]()) as con:
                        roles = company.role_stamp(con, pid)
            except Exception:
                return None
            key += (bootstrap_stamp(pid), roles)
        g.pac_speedup_key = (key, bool(pid))
        with _lock:
            hit = _store.get(key)
        if hit and hit[0] > time.time():
            resp = app.response_class(hit[1], status=200, mimetype="application/json")
            resp.headers["X-PAC-Cache"] = "hit"
            return resp
        return None

    @app.after_request
    def _speedup_store(resp):
        p = request.path
        if (request.method in ("POST", "PUT", "PATCH", "DELETE") and p not in LIVE
                and request.endpoint != "staff_finance.scenario"):
            with _lock:
                _store.clear()                      # something changed: everyone gets fresh data
            return resp
        partition = g.get("pac_speedup_key")
        if (partition and resp.status_code == 200 and resp.mimetype == "application/json"
                and not session.modified and "Set-Cookie" not in resp.headers and not resp.cache_control.no_store
                and resp.headers.get("X-PAC-Cache") != "hit" and not resp.headers.get("X-PAC-No-Cache")):
            key, pilot = partition
            with _lock:
                if len(_store) > 500:
                    _store.clear()
                _store[key] = (time.time() + (TTL_PILOT if pilot else TTL_GUEST), resp.get_data())
            resp.headers["X-PAC-Cache"] = "miss"
        # browser caching for files that don't change under the same address
        if request.method == "GET" and resp.status_code == 200 and "max-age" not in resp.headers.get("Cache-Control", ""):
            ext = p.rsplit(".", 1)[-1].lower() if "." in p else ""
            if p.startswith("/static/") and ext in ("woff2", "woff", "ttf"):
                resp.headers["Cache-Control"] = "public, max-age=2592000"            # fonts: 30 days
            elif p.startswith("/media/image") and "v=" in request.query_string.decode(errors="ignore"):
                resp.headers["Cache-Control"] = "public, max-age=2592000"            # resized photo, versioned address
            elif p.startswith("/media/image") or (p.startswith("/static/") and ext in ("png", "jpg", "jpeg", "webp", "svg", "gif")):
                resp.headers["Cache-Control"] = "public, max-age=86400"              # other images: a day
            elif p.startswith("/static/") and ext in ("css", "js") and request.args.get("v") \
                    and resp.headers.get("Cache-Control") != "no-cache":
                resp.headers["Cache-Control"] = "public, max-age=2592000"            # versioned css/js
        return resp

    print("  speedup: on (start-up data cached briefly, browser caching for fonts and images)")
