"""Staff review and publication of fleet profile artwork."""

from base64 import b64encode
from contextlib import closing
from hashlib import sha256
import json
import os
import re
import sqlite3
from tempfile import TemporaryFile
import time
from uuid import uuid4

from flask import Blueprint, abort, jsonify, redirect, request, send_file, session
from itsdangerous import BadData, URLSafeTimedSerializer

import auth
import company
import fleet_profiles as profiles
from maintenance_lock import Busy, hold

GRANT = "fleet.types.manage"
MAX_FILES = 16
MIB = 1024 * 1024
MAX_BATCH = 80 * MIB


def limit():
    return max(1, min(32, int(os.environ.get("PAC_FLEET_ARTWORK_MAX_MB", "10")))) * MIB


def _source(upload):
    raw = upload.stream.read(limit() + 1)
    if len(raw) > limit():
        raise ValueError(f"Each image must be {limit() // MIB} MB or smaller.")
    return raw


def _filename(upload):
    return re.split(r"[/\\]", upload.filename or "")[-1][:160]


def _current(con):
    return {code: asset for code, asset in con.execute("SELECT code,asset FROM fleet_profile_artwork")}


def register(app, db, database, root, folder, manifest, fleet):
    bp = Blueprint("fleet_profile_admin", __name__, url_prefix="/api/staff/fleet-types/artwork")

    def actor(con):
        pilot = auth.session_pilot(con)
        if not pilot:
            abort(401, "Sign in on the PAC website.")
        if not auth.scheduling_administrator(con, pilot) and GRANT not in company.grants_of(con, pilot["id"]):
            abort(403, "Fleet Types management permission is required.")
        return pilot["id"]

    def signer():
        return URLSafeTimedSerializer(app.secret_key, salt="pac-fleet-profile-preview-v1")

    @bp.before_request
    def authorize():
        with closing(db()) as con:
            actor(con)
        if request.method == "POST":
            csrf = request.headers.get("X-Fleet-Art-CSRF", "")
            scope = session.get("hoppie_csrf_scope")
            try:
                valid = scope and len(csrf) < 512 and signer().loads(csrf, max_age=3600) == ["csrf", scope]
            except BadData:
                valid = False
            if not valid or not auth.same_origin_browser_request(app):
                abort(403, "Reopen Fleet Types and try again.")
            cap = min(MAX_BATCH, MAX_FILES * limit()) + 256 * 1024
            if request.content_length is None or request.content_length > cap:
                abort(413, "This artwork request is too large. Select a smaller batch.")

    @bp.after_request
    def private(response):
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @bp.errorhandler(400)
    @bp.errorhandler(401)
    @bp.errorhandler(403)
    @bp.errorhandler(409)
    @bp.errorhandler(413)
    def http_error(exc):
        return jsonify(error=exc.description), exc.code

    @bp.errorhandler(ValueError)
    def bad_input(exc):
        return jsonify(error=str(exc)), 400

    @bp.errorhandler(Busy)
    def maintenance_busy(exc):
        return jsonify(error="PAC is finishing a backup or another artwork change. Try again."), 409

    @bp.errorhandler(sqlite3.OperationalError)
    def database_busy(exc):
        if getattr(exc, "sqlite_errorcode", 0) & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return jsonify(error="Fleet artwork is busy. Try again."), 409
        raise exc

    @bp.get("")
    def workspace():
        if not auth.same_origin_browser_request(app):
            abort(403, "Open Fleet Types on the PAC website.")
        csrf = signer().dumps(["csrf", auth.ensure_website_csrf_scope()])
        with closing(db()) as con:
            types = fleet()
            artwork = profiles.profiles(con, root, folder, manifest, types, staff=True)
        return jsonify(csrf=csrf, file_limit=limit(), batch_limit=min(MAX_BATCH, MAX_FILES * limit()),
                       max_files=MAX_FILES, types={code: dict(artwork[code], name=record["name"])
                                                   for code, record in types.items()})

    @bp.post("/preview")
    def preview():
        types = fleet()
        fixed = request.form.get("code", "")
        files = request.files.getlist("images")
        if not 1 <= len(files) <= MAX_FILES or (fixed and (fixed not in types or len(files) != 1)):
            raise ValueError("Choose a valid aircraft type and image, or select up to 16 images.")
        with closing(db()) as con:
            current = _current(con)
            artwork = profiles.profiles(con, root, folder, manifest, types, staff=True)
        rows, fingerprints = [], []
        for index, upload in enumerate(files):
            name = _filename(upload)
            stem = name.rsplit(".", 1)[0].upper()
            row = dict(index=index, filename=name, match=fixed or (stem if stem in types else ""))
            try:
                raw = _source(upload)
                size, opaque, variants = profiles.normalize(raw, preview=True)
                row.update(source_size=size, opaque=opaque, preview=b64encode(variants["small"]).decode("ascii"))
                fingerprint = sha256(raw).hexdigest()
            except ValueError as exc:
                row["error"] = str(exc)
                fingerprint = None
            rows.append(row)
            fingerprints.append(fingerprint)
        token = signer().dumps([session["hoppie_csrf_scope"], fixed, fingerprints, {code: current.get(code) for code in types}])
        return jsonify(rows=rows, token=token, types={code: dict(artwork[code], name=record["name"])
                                                     for code, record in types.items()})

    @bp.post("/apply")
    def apply():
        if request.form.get("confirmed") != "1":
            raise ValueError("Confirm the reviewed artwork before applying it.")
        token = request.form.get("token", "")
        try:
            scope, fixed, fingerprints, expected = signer().loads(token, max_age=1800)
            if scope != session.get("hoppie_csrf_scope"):
                raise BadData("scope")
        except (BadData, ValueError):
            abort(409, "Review the selected artwork again before applying it.")
        try:
            assignments = json.loads(request.form.get("assignments", ""))
        except ValueError:
            raise ValueError("Confirm the aircraft assignments first.") from None
        if (not isinstance(assignments, list) or not 1 <= len(assignments) <= MAX_FILES
                or any(not isinstance(row, list) or len(row) != 2 or type(row[0]) is not int
                       or not 0 <= row[0] < len(fingerprints) or not fingerprints[row[0]]
                       or not isinstance(row[1], str) or not profiles.CODE.fullmatch(row[1])
                       or row[1] not in expected or fixed and row[1] != fixed for row in assignments)):
            raise ValueError("Confirm valid aircraft assignments from the reviewed images.")
        if (len({row[0] for row in assignments}) != len(assignments)
                or len({row[1] for row in assignments}) != len(assignments)):
            raise ValueError("Assign each source and aircraft type only once.")
        if set(request.files) != {f"image_{index}" for index, _ in assignments} or any(
                len(values) != 1 for _, values in request.files.lists()):
            raise ValueError("Supply the reviewed images for the selected aircraft types.")

        with TemporaryFile(dir=root.parent) as staged:
            prepared, results = {}, {}
            for index, code in assignments:
                upload = request.files[f"image_{index}"]
                results[index] = dict(index=index, code=code, filename=_filename(upload))
                try:
                    raw = _source(upload)
                    if sha256(raw).hexdigest() != fingerprints[index]:
                        raise ValueError("The source image changed. Run the preview again.")
                    _, _, variants = profiles.normalize(raw)
                except ValueError as exc:
                    results[index]["error"] = str(exc)
                    continue
                hashes, locations = {}, {}
                for name, content in variants.items():
                    hashes[name] = sha256(content).hexdigest()
                    locations[name] = staged.tell(), len(content)
                    staged.write(content)
                prepared[index] = hashes, locations

            def content(variant):
                offset, size = locations[variant]
                staged.seek(offset)
                return staged.read(size)

            batch = uuid4().hex if not fixed else None
            reused = set()
            with hold(database), closing(db()) as con:
                with con:
                    con.execute("BEGIN IMMEDIATE")
                    staff = actor(con)
                    current, types = _current(con), fleet()
                    at = time.time()
                    for index, code in assignments:
                        result = results[index]
                        if index not in prepared:
                            continue
                        if code not in types:
                            result["error"] = "This aircraft type is no longer available."
                            continue
                        previous = current.get(code)
                        if previous != expected[code]:
                            result["error"] = "Current artwork changed. Run the preview again."
                            continue
                        hashes, locations = prepared[index]
                        asset = profiles.identity(hashes)
                        reused.update(value for value in (previous, asset) if value)
                        try:
                            profiles.install(root, asset, content, hashes)
                        except (OSError, ValueError):
                            app.logger.exception("Could not install fleet profile artwork for %s", code)
                            result["error"] = "The new artwork could not be saved. The current artwork was kept."
                            continue
                        con.execute("""INSERT OR REPLACE INTO fleet_profile_artwork
                            VALUES(?,?,?,?,?,?)""", (code, asset, json.dumps(hashes), locations["master"][1], at, staff))
                        profiles.audit(con, "replace" if previous else "upload", code, asset, staff, at, batch,
                                       {"previous": previous})
                        result["revision"] = asset
                    if batch:
                        profiles.audit(con, "bulk", None, None, staff, at, batch, {
                            "applied": sum("revision" in result for result in results.values()),
                            "failed": sum("error" in result for result in results.values())})
                profiles.collect(con, root, reused)
        return jsonify(results=list(results.values()))

    @bp.post("/restore")
    def restore():
        body = request.get_json(silent=True)
        code = body.get("code") if isinstance(body, dict) else None
        if not isinstance(code, str) or not profiles.CODE.fullmatch(code) or code not in fleet():
            raise ValueError("Choose an existing aircraft type.")
        with hold(database), closing(db()) as con:
            with con:
                con.execute("BEGIN IMMEDIATE")
                staff = actor(con)
                previous = _current(con).get(code)
                if not previous or body.get("expected") != previous:
                    abort(409, "Current artwork changed. Reopen the artwork manager.")
                at = time.time()
                action = "restore" if profiles.packaged(folder, manifest, code) else "remove"
                con.execute("INSERT OR REPLACE INTO fleet_profile_artwork VALUES(?,NULL,NULL,NULL,?,?)",
                            (code, at, staff))
                profiles.audit(con, action, code, previous, staff, at)
            profiles.collect(con, root, {previous})
        return jsonify(action=action)

    @app.get("/media/fleet-profiles/<code>/<asset>/<name>")
    def fleet_profile_asset(code, asset, name):
        if not profiles.CODE.fullmatch(code) or not profiles.ASSET.fullmatch(asset) or code not in fleet():
            abort(404)
        variant = next((key for key, entry in profiles.VARIANTS.items() if entry[0] == name), None)
        if not variant:
            abort(404)
        with closing(db()) as con:
            row = con.execute("SELECT hashes FROM fleet_profile_artwork WHERE code=? AND asset=?", (code, asset)).fetchone()
        if not row:
            abort(404)
        if profiles.valid(root, asset, json.loads(row[0] or "null")):
            try:
                mimetype = "image/png" if variant == "master" else "image/webp"
                response = send_file(root / asset / name, mimetype=mimetype, max_age=86400, etag=asset)
            except FileNotFoundError:
                pass
            else:
                response.headers["Cache-Control"] = "public, max-age=86400, immutable"
                return response
        default = profiles.packaged(folder, manifest, code)
        if not default:
            abort(404)
        response = redirect(default[variant] or default["master"])
        response.cache_control.no_store = True
        return response

    app.register_blueprint(bp)
