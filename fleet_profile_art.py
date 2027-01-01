"""Persistent, type-scoped Fleet catalogue artwork (not legacy fleet photos).

Immutable content-addressed files are installed before publishing a small SQL
reference. Previous assets remain on disk so an in-progress backup or image
response can safely finish. Full backups include only their snapshot's references.
"""
from contextlib import closing
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import time

from flask import Blueprint, abort, jsonify, redirect, request, send_file
from PIL import Image

import auth
import company
import shop_art
import staff_roles

DIRECTORY = "fleet_artwork"
CAPABILITY = "fleet.types.manage"
CODE = re.compile(r"[A-Z0-9]{3,6}")
SIZES = {"master.png": (1536, 1024), "480.webp": (480, 320), "960.webp": (960, 640)}
MAX_BYTES = shop_art.MAX_BYTES
STAFF = "/api/staff/fleet-types"
STATIC = "/static/fleet/profiles/"
ASSET_FILE = re.compile(r"([0-9a-f]{64})-(master\.png|480\.webp|960\.webp)")


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS fleet_profile_artwork (
        code TEXT PRIMARY KEY, revision TEXT NOT NULL, hashes TEXT NOT NULL,
        bytes INTEGER NOT NULL, opaque INTEGER NOT NULL, modified REAL NOT NULL, actor TEXT NOT NULL)""")


def normalize(stream, limit=MAX_BYTES):
    image = shop_art.decode_image(stream, limit).convert("RGBA")
    opaque = image.getchannel("A").getextrema() == (255, 255)
    # Scale the entire source canvas, never its opaque bounding box. This
    # preserves the aircraft's relative size in common-scale profile sets.
    scale = min(1536 / image.width, 1024 / image.height)
    size = tuple(max(1, round(axis * scale)) for axis in image.size)
    resized = image.resize(size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", SIZES["master.png"])
    canvas.paste(resized, ((1536 - size[0]) // 2, (1024 - size[1]) // 2))
    encoded = {}
    for variant, target in SIZES.items():
        out = BytesIO()
        frame = canvas if variant == "master.png" else canvas.resize(target, Image.Resampling.LANCZOS)
        if variant == "master.png":
            frame.save(out, "PNG", optimize=True)
        else:
            frame.save(out, "WEBP", quality=90, method=3, exact=True)
        encoded[variant] = out.getvalue()
    return opaque, encoded


def revision_for(hashes):
    return sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def filename(revision, variant):
    if not shop_art.valid_id(revision) or variant not in SIZES:
        raise ValueError("Invalid profile artwork reference.")
    return f"{revision}-{variant}"


def path_for(root, revision, variant):
    return root / filename(revision, variant)


def verified(root, row, variant):
    try:
        path = path_for(root, row["revision"], variant)
        payload = path.read_bytes()
        return payload if sha256(payload).hexdigest() == json.loads(row["hashes"])[variant] else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def rows(con):
    return {row["code"]: dict(row) for row in con.execute("SELECT * FROM fleet_profile_artwork")}


def row_for(con, code):
    row = con.execute("SELECT * FROM fleet_profile_artwork WHERE code=?", (code,)).fetchone()
    return dict(row) if row else None


def packaged(static_root, code):
    if not CODE.fullmatch(code):
        return None
    folder = static_root / "fleet" / "profiles"
    master = folder / (code + ".png")
    if not master.is_file():
        return None
    urls = {"master": STATIC + master.name, "small": None, "medium": None}
    for label, size in (("small", 480), ("medium", 960)):
        name = f"{code}-{size}.webp"
        if (folder / name).is_file():
            urls[label] = STATIC + name
    return {**urls, "bytes": master.stat().st_size, "width": 1536, "height": 1024}


@lru_cache(maxsize=512)
def _file_matches(path, digest, size, modified, changed):
    try:
        return sha256(path.read_bytes()).hexdigest() == digest
    except OSError:
        return False


def assets_valid(root, row):
    try:
        hashes = json.loads(row["hashes"])
        if set(hashes) != set(SIZES) or revision_for(hashes) != row["revision"]:
            return False
        for variant, digest in hashes.items():
            path = path_for(root, row["revision"], variant)
            stat = path.stat()
            if not _file_matches(path, digest, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns):
                return False
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def describe(root, static_root, code, row=None):
    default = packaged(static_root, code)
    custom = bool(row and assets_valid(root, row))
    if custom:
        prefix = f"/media/fleet-profile/{code}/{row['revision']}/"
        effective = {"master": prefix + "master.png", "small": prefix + "480.webp",
                     "medium": prefix + "960.webp", "bytes": row["bytes"], "width": 1536, "height": 1024}
        source = "Custom Upload"
    else:
        effective = default
        source = "Packaged Default" if default else "No Artwork"
    return {"source": source, "effective": effective, "default": default,
            "revision": row["revision"] if row else None, "modified": row["modified"] if row else None,
            "actor": row["actor"] if row else None, "opaque": bool(row["opaque"]) if custom else False,
            "unavailable": bool(row and not custom)}


def public_profiles(con, root, static_root, fleet):
    current = rows(con)
    profiles = {code: describe(root, static_root, code, current.get(code)) for code in fleet}
    return {code: {key: result[key] for key in ("source", "effective", "default")}
            for code, result in profiles.items()}


def install(root, revision, encoded):
    """Install immutable bytes, then publish the SQL pointer in the caller's transaction."""
    for variant, payload in encoded.items():
        path = path_for(root, revision, variant)
        if not path.is_file() or sha256(path.read_bytes()).digest() != sha256(payload).digest():
            shop_art.install(root, path.name, payload)


def save(con, root, code, actor, normalized):
    opaque, encoded = normalized
    hashes = {variant: sha256(payload).hexdigest() for variant, payload in encoded.items()}
    revision = revision_for(hashes)
    prior = row_for(con, code)
    if prior and prior["revision"] == revision and all(verified(root, prior, v) is not None for v in SIZES):
        return revision
    created = [path_for(root, revision, v) for v in SIZES if not path_for(root, revision, v).exists()]
    try:
        install(root, revision, encoded)
    except OSError:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    con.execute("""INSERT INTO fleet_profile_artwork VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(code) DO UPDATE SET revision=excluded.revision,hashes=excluded.hashes,
        bytes=excluded.bytes,opaque=excluded.opaque,modified=excluded.modified,actor=excluded.actor""",
        (code, revision, json.dumps(hashes), len(encoded["master.png"]), int(opaque), time.time(), actor))
    return revision


def snapshot_members(con, root):
    """Yield only immutable files referenced by the already-created DB snapshot."""
    seen = set()
    for row in rows(con).values():
        hashes = json.loads(row["hashes"])
        if set(hashes) != set(SIZES) or revision_for(hashes) != row["revision"]:
            raise ValueError("Invalid fleet profile artwork reference in backup.")
        for variant in SIZES:
            name = filename(row["revision"], variant)
            if name in seen:
                continue
            payload = verified(root, row, variant)
            if payload is None:
                raise ValueError("Fleet profile artwork is missing or failed its backup integrity check.")
            seen.add(name)
            yield name, payload


def restore_members(archive, con, root):
    """Verify the entire referenced artwork set before installing any files."""
    referenced = {}
    for row in rows(con).values():
        hashes = json.loads(row["hashes"])
        if set(hashes) != set(SIZES) or revision_for(hashes) != row["revision"]:
            raise ValueError("Invalid fleet profile artwork reference in backup.")
        for variant in SIZES:
            referenced[filename(row["revision"], variant)] = hashes[variant]
    members = {}
    for info in archive.infolist():
        if not info.filename.startswith(DIRECTORY + "/"):
            continue
        name = info.filename.removeprefix(DIRECTORY + "/")
        if not ASSET_FILE.fullmatch(name) or info.file_size > 32 * 1024 * 1024 or name in members:
            raise ValueError("Invalid fleet profile artwork member in backup.")
        members[name] = info
    if not referenced.keys() <= members.keys():
        raise ValueError("The backup is missing referenced fleet profile artwork.")
    for name, digest in referenced.items():
        if sha256(archive.read(members[name])).hexdigest() != digest:
            raise ValueError("A fleet profile artwork file failed its backup integrity check.")
    for name in referenced:
        shop_art.install(root, name, archive.read(members[name]))
    return len(referenced)


def register(app, db, root, fleet):
    bp = Blueprint("fleet_profile_art", __name__)
    static_root = Path(app.static_folder)
    import os
    try:
        configured = max(1, min(25, int(os.environ.get("PAC_FLEET_PROFILE_MAX_MB", "10")))) * 1024 * 1024
    except ValueError:
        configured = MAX_BYTES
    app.config.setdefault("FLEET_PROFILE_MAX_BYTES", configured)

    def authorized(con):
        pilot = auth.session_pilot(con)
        return pilot if pilot and (pilot["staff"] or CAPABILITY in company.grants_of(con, pilot["id"])) else None

    def card(con, code):
        return {**describe(root, static_root, code, row_for(con, code)),
                "code": code, "title": fleet()[code]["name"],
                "max_bytes": app.config["FLEET_PROFILE_MAX_BYTES"],
                "confirmation": auth.ensure_website_csrf_scope() if auth.same_origin_browser_request(app) else None}

    @bp.route(STAFF + "/<code>/profile-artwork", methods=["GET", "POST"])
    def manage(code):
        if not CODE.fullmatch(code) or code not in fleet():
            abort(404)
        with closing(db()) as con:
            if not authorized(con):
                return jsonify(error="Use an authorized Fleet Types website session."), 403
            if request.method == "GET":
                return jsonify(card(con, code)), 200, {"Cache-Control": "private, no-store"}
        if (not auth.same_origin_browser_request(app) or not session_confirmation()):
            return jsonify(error="Reopen the profile artwork editor and try again."), 403
        limit = app.config["FLEET_PROFILE_MAX_BYTES"]
        if request.content_length is None or request.content_length > limit + 65536:
            return jsonify(error="Profile artwork exceeds the upload size limit."), 413
        if request.mimetype != "multipart/form-data":
            return jsonify(error="Submit a multipart artwork form."), 400
        form, files = request.form, request.files
        action, expected, mode = form.get("action"), form.get("revision"), form.get("mode", "single")
        if (set(form) - {"action", "revision", "mode"} or not {"action", "revision"} <= set(form)
                or any(len(form.getlist(k)) != 1 for k in form)
                or action not in ("upload", "restore") or mode not in ("single", "bulk")
                or (expected and not shop_art.valid_id(expected))
                or set(files) != ({"image"} if action == "upload" else set())
                or any(len(files.getlist(k)) != 1 for k in files)):
            return jsonify(error="Select a valid upload or restore action."), 400
        try:
            normalized = normalize(files["image"].stream, limit) if action == "upload" else None
            with closing(db()) as con, con:
                con.execute("BEGIN IMMEDIATE")
                pilot = authorized(con)
                if not pilot:
                    return jsonify(error="Fleet artwork authority has changed."), 403
                if code not in fleet():
                    abort(404)
                old = row_for(con, code)
                if (old["revision"] if old else "") != expected:
                    return jsonify(error="Artwork changed. Reopen the editor to review the current image."), 409
                repair = bool(old and not assets_valid(root, old))
                if normalized:
                    new = save(con, root, code, pilot["id"], normalized)
                else:
                    con.execute("DELETE FROM fleet_profile_artwork WHERE code=?", (code,))
                    new = None
                if new != (old["revision"] if old else None) or (repair and new):
                    operation = ("bulk_upload" if mode == "bulk" else "replace" if old else "upload") if new else (
                        "restore" if packaged(static_root, code) else "remove")
                    if repair and new == old["revision"]:
                        operation = "repair"
                    staff_roles.audit(con, pilot["id"], "fleet_profile_artwork_" + operation, CAPABILITY,
                                      {"code": code, "revision": old["revision"] if old else None},
                                      {"code": code, "revision": new})
                return jsonify(card(con, code)), 200, {"Cache-Control": "private, no-store"}
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except OSError:
            app.logger.exception("Fleet profile artwork publication failed")
            return jsonify(error="Artwork could not be saved. Existing artwork was retained."), 503

    @bp.get("/media/fleet-profile/<code>/<revision>/<variant>")
    def media(code, revision, variant):
        if not CODE.fullmatch(code) or code not in fleet() or not shop_art.valid_id(revision) or variant not in SIZES:
            abort(404)
        with closing(db()) as con:
            row = row_for(con, code)
        if not row or row["revision"] != revision:
            abort(404)
        payload = verified(root, row, variant) if assets_valid(root, row) else None
        if payload is None:
            default = packaged(static_root, code)
            key = {"master.png": "master", "480.webp": "small", "960.webp": "medium"}[variant]
            if default and (target := default.get(key) or default.get("master")):
                response = redirect(target)
                response.headers["Cache-Control"] = "no-store"
                return response
            abort(404)
        response = send_file(BytesIO(payload), mimetype="image/png" if variant.endswith(".png") else "image/webp",
                             download_name=f"{code}-{variant}", max_age=86400)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "public, max-age=86400, immutable"
        return response

    app.register_blueprint(bp)


def session_confirmation():
    from flask import session
    scope = session.get("hoppie_csrf_scope")
    return bool(scope and request.headers.get("X-Artwork-Confirmation") == scope)
