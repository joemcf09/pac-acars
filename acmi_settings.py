"""Site Administrator control of the file-backed ACMI administration flag."""
from contextlib import closing
import secrets
import sqlite3

from flask import Blueprint, jsonify, request, session
from itsdangerous import BadData, URLSafeTimedSerializer

import acmi
import auth
import staff_roles

SETTING = "acmi_enabled"
AUDIT_ACTION = "change_acmi_administration"


def register(app, db, load_stored_settings, save_settings):
    bp = Blueprint("acmi_settings", __name__, url_prefix="/api/staff/acmi/settings")

    def signer():
        return URLSafeTimedSerializer(app.secret_key, salt="pac-acmi-settings-v1")

    def token_scope():
        return [session.get("pid"), session.get("hoppie_csrf_scope")]

    def authorized_actor(con):
        pilot = auth.session_pilot(con)
        if pilot and staff_roles.can_administer(con, pilot["id"]):
            return pilot["id"]

    def denied():
        return jsonify(error="ACMI settings require a Site Administrator website session."), 403

    def stored_settings():
        stored = load_stored_settings()
        if not isinstance(stored, dict):
            raise OSError("The site settings must be a JSON object.")
        return stored

    @bp.after_request
    def no_cache(response):
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @bp.get("")
    def read():
        with closing(db()) as con, con:
            con.execute("BEGIN")
            if not auth.same_origin_browser_request(app) or not authorized_actor(con):
                return denied()
            if not session.get("hoppie_csrf_scope"):
                session["hoppie_csrf_scope"] = secrets.token_urlsafe(18)
            return jsonify(enabled=acmi.enabled(stored_settings()), csrf_token=signer().dumps(token_scope()))

    @bp.post("")
    def change():
        token = request.headers.get("X-ACMI-Settings-CSRF", "")
        if (not auth.same_origin(app, session_token=True)
                or request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site")
                or not session.get("hoppie_csrf_scope") or not 0 < len(token) <= 400 or not token.isascii()):
            return denied()
        try:
            if signer().loads(token, max_age=3600) != token_scope():
                return denied()
        except BadData:
            return denied()
        with closing(db()) as con, con:
            # Serialize with authority changes and ACMI administrative mutations.
            con.execute("BEGIN IMMEDIATE")
            actor = authorized_actor(con)
            if not actor:
                return denied()
            if not request.is_json or not 0 < (request.content_length or 0) <= 1024:
                return jsonify(error="Submit the confirmed ACMI setting as JSON."), 400
            body = request.get_json(silent=True)
            if (not isinstance(body, dict) or body.keys() != {"enabled", "previous", "confirmed"}
                    or type(body["enabled"]) is not bool or type(body["previous"]) is not bool
                    or body["confirmed"] is not True):
                return jsonify(error="Choose a Boolean setting and confirm the change."), 400

            stored = stored_settings()
            previous = acmi.enabled(stored)
            enabled = body["enabled"]
            if body["previous"] != previous:
                return jsonify(error="The ACMI setting changed. Refresh and confirm the current setting."), 409
            if previous != enabled:
                staff_roles.audit(con, actor, AUDIT_ACTION, SETTING, {SETTING: previous}, {SETTING: enabled})
                save_settings({**stored, SETTING: enabled})
                try:
                    con.commit()
                except sqlite3.Error:
                    try:
                        save_settings(stored)
                    except OSError:
                        app.logger.critical("ACMI settings rollback failed. Reconcile the setting and staff audit.",
                                            exc_info=True)
                    raise
        return jsonify(enabled=enabled)

    @bp.errorhandler(OSError)
    @bp.errorhandler(sqlite3.Error)
    def storage_error(exc):
        if (getattr(exc, "sqlite_errorcode", 0) & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return jsonify(error="ACMI settings are busy. Retry the operation."), 409
        app.logger.error("ACMI settings operation failed", exc_info=exc)
        return jsonify(error="The ACMI settings operation failed. Refresh to check the current setting."), 500

    app.register_blueprint(bp)
