"""Planning service credentials and website administration. Only verifiers are stored."""

from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from ipaddress import ip_address, ip_network
import json
import re
import secrets
import sqlite3
import time
from uuid import uuid4

from flask import Blueprint, jsonify, request, send_file, session
from werkzeug.exceptions import HTTPException

import auth
from database_maintenance import connect

TOKEN_PREFIX = "pacp_"
TOKEN = re.compile(r"pacp_[A-Za-z0-9_-]{43}")
MAX_ACTIVE_KEYS = 100
AUDIT_LIMIT = 1000
PRIVATE = {"Cache-Control": "private, no-store"}
KEY_FIELDS = """id,name,description,scopes,created_at,expires_at,enabled,revoked_at,
                rotated_at,last_used_at,last_source,version"""


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS planning_api_config (
        id INTEGER PRIMARY KEY CHECK(id=1), installation_id TEXT NOT NULL,
        enabled INTEGER NOT NULL, generation INTEGER NOT NULL)""")
    if not con.execute("SELECT 1 FROM planning_api_config WHERE id=1").fetchone():
        con.execute("INSERT INTO planning_api_config VALUES (1,?,0,1)", (uuid4().hex,))
    con.execute("""CREATE TABLE IF NOT EXISTS planning_api_keys (
        id TEXT PRIMARY KEY, verifier TEXT UNIQUE, name TEXT NOT NULL, description TEXT NOT NULL,
        scopes TEXT NOT NULL, created_at REAL NOT NULL, expires_at REAL, enabled INTEGER NOT NULL,
        revoked_at REAL, rotated_at REAL, last_used_at REAL, last_source TEXT, version INTEGER NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS planning_api_audit (
        id INTEGER PRIMARY KEY, at REAL NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
        credential_id TEXT, scopes TEXT)""")


def iso(value):
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def digest(token):
    return sha256(token.encode("ascii")).hexdigest()


def issue():
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def status(row, now):
    if row["revoked_at"] is not None:
        return "revoked"
    if row["expires_at"] is not None and row["expires_at"] <= now:
        return "expired"
    return "enabled" if row["enabled"] else "disabled"


def authenticate(con, header, now):
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not TOKEN.fullmatch(token):
        return None
    row = con.execute(f"SELECT {KEY_FIELDS} FROM planning_api_keys WHERE verifier=?", (digest(token),)).fetchone()
    return row if row and status(row, now) == "enabled" else None


def touch(database, actor, source, now):
    if actor["last_used_at"] is not None and now - actor["last_used_at"] < 60:
        return
    try:
        address = ip_address(source)
        network = str(ip_network((address, 24 if address.version == 4 else 56), strict=False))
    except ValueError:
        network = None
    try:
        with closing(connect(database, timeout=0)) as con, con:
            con.execute("""UPDATE planning_api_keys SET last_used_at=?,last_source=? WHERE id=? AND version=?
                AND (last_used_at IS NULL OR last_used_at<=?)""",
                        (now, network, actor["id"], actor["version"], now - 60))
    except sqlite3.OperationalError:
        # Optional usage metadata yields immediately to an operational writer.
        pass


def public_key(row, now):
    result = dict(row)
    for key in ("created_at", "expires_at", "revoked_at", "rotated_at", "last_used_at"):
        result[key] = iso(result[key])
    return {**result, "scopes": json.loads(row["scopes"]), "enabled": bool(row["enabled"]), "status": status(row, now)}


def metadata(body, scopes, now, *, prior_expiry=None):
    def label(name, maximum, required):
        value = body.get(name, "")
        if (not isinstance(value, str) or len(value) > maximum or
                (required and not value.strip()) or TOKEN.search(value)):
            raise ValueError("Enter valid credential metadata without any API keys.")
        return value.strip()

    assigned = body.get("scopes")
    if (not isinstance(assigned, list) or not assigned or len(assigned) > len(scopes)
            or any(not isinstance(scope, str) or scope not in scopes for scope in assigned)):
        raise ValueError("Choose one or more supported scopes.")
    expiry = body.get("expires_at")
    if expiry is not None:
        try:
            if not isinstance(expiry, str) or len(expiry) > 35 or "T" not in expiry:
                raise ValueError
            when = datetime.fromisoformat(expiry.replace("Z", "+00:00"))
            if when.tzinfo is None:
                raise ValueError
            expiry = when.timestamp()
            if (expiry <= now and iso(expiry) != iso(prior_expiry)) or expiry > now + 10 * 366 * 86400:
                raise ValueError
        except (ValueError, OverflowError, OSError):
            raise ValueError("Choose a future expiration within ten years, including its time zone.") from None
    enabled = body.get("enabled")
    if type(enabled) is not bool:
        raise ValueError("Specify whether the credential is enabled.")
    return label("name", 80, True), label("description", 500, False), json.dumps(sorted(set(assigned))), expiry, int(enabled)


def audit(con, actor, action, credential=None, scopes=None):
    con.execute("INSERT INTO planning_api_audit(at,actor,action,credential_id,scopes) VALUES (?,?,?,?,?)",
                (time.time(), actor, action, credential, scopes))
    con.execute("DELETE FROM planning_api_audit WHERE id <= (SELECT MAX(id)-? FROM planning_api_audit)", (AUDIT_LIMIT,))


def register(app, database, catalogue, metrics, transport_allowed, api_path, *,
             contract_path=None, version="1", invalidate=lambda _actor: None):
    bp = Blueprint("planning_admin", __name__, url_prefix="/api/staff/planning-api")

    def fail(message, code):
        return jsonify(error=message), code

    def actor(con):
        pilot = auth.session_pilot(con)
        return pilot["id"] if auth.scheduling_administrator(con, pilot) else None

    @bp.after_request
    def private(response):
        response.headers.update(PRIVATE)
        return response

    @bp.before_request
    def protect():
        if not session.get("pid"):
            return fail("Sign in on the PAC website.", 401)
        if not transport_allowed():
            return fail("HTTPS is required.", 403)
        if not auth.same_origin_browser_request(app):
            return fail("Use the same PAC website origin.", 403)
        if request.method not in ("GET", "HEAD") and (
            request.mimetype != "application/json" or request.content_length is None or request.content_length > 4096
        ):
            return fail("Send a JSON object of at most 4096 bytes.", 400)

    @bp.errorhandler(sqlite3.Error)
    @bp.errorhandler(OSError)
    def unavailable(_):
        return fail("Planning API administration is temporarily unavailable.", 503)

    @bp.get("")
    def overview():
        with closing(connect(database(), readonly=True)) as con, con:
            con.execute("BEGIN")
            if not actor(con):
                return fail("An active CEO or Site Administrator session is required.", 403)
            config = con.execute("SELECT enabled FROM planning_api_config WHERE id=1").fetchone()
            keys = con.execute(f"""SELECT {KEY_FIELDS} FROM planning_api_keys
                ORDER BY revoked_at IS NOT NULL,created_at DESC,id LIMIT 200""")
            now = time.time()
            credentials = [public_key(row, now) for row in keys]
            history = [dict(row, at=iso(row["at"]), scopes=json.loads(row["scopes"] or "null"))
                       for row in con.execute("""SELECT at,actor,action,credential_id,scopes
                           FROM planning_api_audit ORDER BY id DESC LIMIT 100""")]
        return jsonify(api_version=version, enabled=bool(config["enabled"]), base_path=api_path, catalogue=catalogue,
                       manifest_path=api_path + "/manifest", contract_path=bp.url_prefix + "/contract" if contract_path else None,
                       credentials=credentials, audit=history, request_summary=metrics())

    @bp.get("/contract")
    def documentation():
        with closing(connect(database(), readonly=True)) as con:
            if not actor(con):
                return fail("An active CEO or Site Administrator session is required.", 403)
        return send_file(contract_path, mimetype="application/json") if contract_path else fail("Contract unavailable.", 404)

    @bp.post("")
    @bp.patch("/config")
    @bp.patch("/keys/<key_id>")
    @bp.post("/keys/<key_id>/<action>")
    def manage(key_id=None, action=None):
        try:
            body = request.get_json()
        except HTTPException:
            return fail("Send a valid JSON object.", 400)
        if not isinstance(body, dict):
            return fail("Send a valid JSON object.", 400)
        now = time.time()
        with closing(connect(database())) as con, con:
            con.execute("BEGIN IMMEDIATE")
            principal = actor(con)
            if not principal:
                return fail("An active CEO or Site Administrator session is required.", 403)
            if key_id is None and request.method == "PATCH":
                enabled = body.get("enabled")
                if set(body) != {"enabled"} or type(enabled) is not bool:
                    return fail("Specify whether the Planning API is enabled.", 400)
                changed = con.execute("""UPDATE planning_api_config SET enabled=?,generation=generation+1
                    WHERE id=1 AND enabled!=?""", (int(enabled), int(enabled))).rowcount
                if changed:
                    audit(con, principal, "api_enabled" if enabled else "api_disabled")
                if changed:
                    con.commit()
                    invalidate(None)
                return jsonify(enabled=enabled)
            prior = (con.execute(f"SELECT {KEY_FIELDS} FROM planning_api_keys WHERE id=?", (key_id,)).fetchone()
                     if key_id else None)
            if key_id and not prior:
                return fail("Credential not found.", 404)
            if prior and (prior["revoked_at"] is not None or type(body.get("version")) is not int
                          or body["version"] != prior["version"]):
                return fail("Credential changed or was revoked. Reload the list.", 409)
            token = None
            if action == "revoke":
                con.execute("""UPDATE planning_api_keys SET revoked_at=?,verifier=NULL,enabled=0,version=version+1
                    WHERE id=?""", (now, key_id))
            elif action == "rotate":
                if status(prior, now) == "expired":
                    return fail("Set a future expiration before rotating this credential.", 409)
                token = issue()
                con.execute("""UPDATE planning_api_keys SET verifier=?,rotated_at=?,last_used_at=NULL,last_source=NULL,
                    version=version+1 WHERE id=?""", (digest(token), now, key_id))
            elif action:
                return fail("Unknown credential action.", 404)
            else:
                if set(body) - {"name", "description", "scopes", "expires_at", "enabled", "version"}:
                    return fail("Unknown credential field.", 400)
                try:
                    fields = metadata(body, {row["scope"] for row in catalogue}, now,
                                      prior_expiry=prior["expires_at"] if prior else None)
                except ValueError as exc:
                    return fail(str(exc), 400)
                if prior:
                    action = "edit"
                    con.execute("""UPDATE planning_api_keys SET name=?,description=?,scopes=?,expires_at=?,enabled=?,
                        version=version+1 WHERE id=?""", (*fields, key_id))
                else:
                    if con.execute("SELECT COUNT(*) FROM planning_api_keys WHERE revoked_at IS NULL").fetchone()[0] >= MAX_ACTIVE_KEYS:
                        return fail("Revoke an existing credential before issuing another.", 409)
                    key_id, token, action = uuid4().hex, issue(), "create"
                    con.execute("""INSERT INTO planning_api_keys
                        (id,verifier,name,description,scopes,expires_at,enabled,created_at,version)
                        VALUES (?,?,?,?,?,?,?,?,1)""", (key_id, digest(token), *fields, now))
            row = con.execute(f"SELECT {KEY_FIELDS} FROM planning_api_keys WHERE id=?", (key_id,)).fetchone()
            audit(con, principal, action, key_id, row["scopes"])
        if prior:
            invalidate(key_id)
        result = {"credential": public_key(row, now)}
        if token:
            result["token"] = token
        return jsonify(result), 201 if action == "create" else 200

    app.register_blueprint(bp)
