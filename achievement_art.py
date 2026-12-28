"""Artwork overrides for existing PAC activities and achievement identities."""
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from html import escape
from io import BytesIO
import json
from pathlib import Path
import re
import time
from urllib.parse import quote, unquote, urlsplit

from flask import Blueprint, Response, abort, jsonify, redirect, request, session

import auth
import company
import shop_art
import staff_roles


ACTIVITIES = {
    "campaign": ("/api/staff/cargo-campaign-art", "cargo.campaigns.manage"),
    "relief": ("/api/staff/relief-art", "cargo.relief.manage"),
    "tour": ("/api/staff/programme-art", None),
}
KEY = re.compile(r"[A-Za-z0-9_:.~-]{1,100}")
LEGACY = re.compile(r"(/static/[\w./-]+|https://[\w./%-]+)\.(png|jpg|jpeg|svg|webp)", re.I)
SHARED_BADGES = {"badge:relief_10": ("relief", "Relief pilot"), "badge:rotation": ("tour", "Rotation"),
                 "badge:rotations_5": ("tour", "Line pilot")}


@dataclass(frozen=True)
class Subject:
    title: str
    published: bool
    year: str = ""
    legacy: str = ""


def subject(con, kind, key, *, public=False):
    shared = SHARED_BADGES.get(key)
    if shared and shared[0] == kind:
        return Subject(shared[1], True)
    if kind == "campaign" and key.isascii() and key.isdecimal() and len(key) <= 18:
        row = con.execute("""SELECT title,starts,state,patch FROM cargo_campaigns
                             WHERE id=? AND state!='discarded'""", (int(key),)).fetchone()
        if row:
            return Subject(row["title"], row["state"] in ("published", "archived"),
                           time.strftime("%Y", time.gmtime(row["starts"])), row["patch"] or "")
    if kind == "relief":
        event = con.execute("SELECT name,operation_date FROM relief_events WHERE id=?", (key,)).fetchone()
        if event:
            return Subject(event["name"], True, time.strftime("%Y", time.gmtime(event["operation_date"])))
        row = con.execute("SELECT data,status,created,mission_id FROM relief_drafts WHERE id=?", (key,)).fetchone()
        if row:
            info = json.loads(row["data"])
            return Subject(info.get("title") or info.get("label") or "Relief mission",
                           row["status"] in ("posted", "closed") and bool(row["mission_id"]),
                           time.strftime("%Y", time.gmtime(row["created"])))
    if kind == "tour":
        row = con.execute("""SELECT p.current_revision, r.terms FROM operational_programme p
            JOIN operational_programme_revision r ON p.id=r.programme_id
            WHERE p.kind='tour' AND p.id=? AND (NOT ? OR r.revision=p.current_revision)
            ORDER BY r.revision DESC LIMIT 1""", (key, public)).fetchone()
        if row:
            return Subject(json.loads(row["terms"]).get("name") or "Tour", row["current_revision"] is not None)
    return None


def stored_assets(con, kind, keys):
    keys = tuple(dict.fromkeys(map(str, keys)))
    if not keys:
        return {}
    marks = ",".join("?" for _ in keys)
    return {row["subject"]: (row["asset"], json.loads(row["hashes"])) for row in con.execute(
        f"""SELECT a.subject, a.asset, s.hashes FROM achievement_artwork a
            JOIN shop_asset s ON s.id=a.asset WHERE a.kind=? AND a.subject IN ({marks})""", (kind, *keys))}


def public_url(kind, key, asset):
    if shop_art.valid_id(asset):
        return image_url(kind, key, version=asset)
    return None


def image_url(kind, key, *, staff=False, version="current"):
    base = ACTIVITIES[kind][0] if staff else f"/media/achievement/{kind}"
    return f"{base}/{quote(str(key), safe='')}/{version}"


def render_generated(kind, key, item):
    colors = ("#173c52", "#7d202b", "#285342", "#493b66")
    color = colors[int(key) % len(colors)] if kind == "campaign" else colors[0]
    year = f"{item.year} · {int(key)}" if kind == "campaign" else (
        "RELIEF" if kind == "relief" else "ROTATION" if key in SHARED_BADGES else "TOUR")
    if kind == "relief" and key.startswith("gdacs:"):
        code = sha256(key.encode()).hexdigest()
        color = colors[int(code[0], 16) % len(colors)]
        year = f"{item.year} · {code[:5].upper()}"
        label = f"RELIEF · {key.split(':')[1]}"
    else:
        label = "PAC"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120" role="img">'
            f'<title>{escape(item.title)}</title>'
            f'<circle cx="60" cy="60" r="55" fill="{color}" stroke="#d9ba6e" stroke-width="5"/>'
            '<circle cx="60" cy="60" r="48" fill="none" stroke="#d9ba6e" stroke-dasharray="2 3"/>'
            f'<text x="60" y="33" text-anchor="middle" fill="white" font-size="{12 if label != "PAC" else 17}" '
            f'font-weight="800">{escape(label)}</text>'
            '<path d="M60 44l8 15 28 5-28 7-8 15-8-15-28-7 28-5z" fill="#d9ba6e"/>'
            f'<text x="60" y="101" text-anchor="middle" fill="white" font-size="10">{escape(year)}</text></svg>')


def legacy_target(value):
    if LEGACY.fullmatch(value) and ".." not in unquote(urlsplit(value).path).split("/"):
        return value
    return None


def asset_for(con, kind, key):
    return stored_assets(con, kind, (key,)).get(key, (None, {}))


def verified_variant(root, asset, hashes, variant):
    if not shop_art.valid_id(asset):
        return None
    path = root / shop_art.filename(asset, variant)
    try:
        payload = path.read_bytes()
    except OSError:
        return None
    return payload if sha256(payload).hexdigest() == hashes.get(variant) else None


@dataclass(frozen=True)
class Artwork:
    source: str
    image: bytes | None = None
    legacy: str | None = None


def resolve(root, static_root, legacy, stored=None):
    """Resolve the display derivative first. Downloads use the same effective source."""
    if stored:
        payload = verified_variant(root, *stored, "medium")
        if payload:
            return Artwork("Custom", image=payload)
    legacy = legacy_target(legacy or "")
    if legacy and legacy.startswith("/static/"):
        local = (static_root / legacy.removeprefix("/static/")).resolve()
        if not local.is_relative_to(static_root) or not local.is_file():
            legacy = None
    # Remote legacy references are loaded by the browser, which can fall back to the generated image.
    return Artwork("Existing artwork", legacy=legacy) if legacy else Artwork("Generated")


def register(app, db, root):
    from flask import send_file

    bp = Blueprint("achievement_art", __name__)
    static_root = Path(app.static_folder).resolve()

    def authorized(con, kind, write=False):
        pilot = auth.session_pilot(con)
        if not pilot:
            return None, False
        capability = ACTIVITIES[kind][1]
        manage = pilot["staff"] or (capability and capability in company.grants_of(con, pilot["id"]))
        return pilot, bool(manage or (not write and company.is_observer(con, pilot["id"])))

    def card(con, kind, key, item, can_manage):
        stored = asset_for(con, kind, key)
        asset = stored[0]
        effective = resolve(root, static_root, item.legacy, stored)
        generated = image_url(kind, key, staff=True, version="generated")
        current = image_url(kind, key, staff=True)
        custom = image_url(kind, key, staff=True, version="custom") + "?v=" + asset if effective.image else None
        return {"title": item.title, "generated": generated, "custom": custom,
                "current": current + "?v=" + (asset if effective.image else "original"),
                "revision": asset, "can_manage": can_manage, "published": item.published,
                "confirmation": session.get("hoppie_csrf_scope") if can_manage else None,
                "source": effective.source}

    def staff_art(key, kind):
        if not KEY.fullmatch(key):
            abort(404)
        write = request.method == "POST"
        with closing(db()) as con:
            pilot, allowed = authorized(con, kind, write)
            if not allowed:
                return jsonify(error="Use an authorized Staff website session."), 403
            item = subject(con, kind, key)
            if not item:
                abort(404)
            if not write:
                return jsonify(card(con, kind, key, item, authorized(con, kind, True)[1]))

        scope = session.get("hoppie_csrf_scope")
        if not scope or not auth.same_origin_browser_request(app) or request.headers.get("X-Artwork-Confirmation") != scope:
            return jsonify(error="Reopen the artwork editor and try again."), 403
        if request.content_length is None or request.content_length > shop_art.MAX_BYTES + 64 * 1024:
            return jsonify(error="Images must be 10 MB or smaller."), 413
        if request.mimetype != "multipart/form-data":
            return jsonify(error="Submit the artwork form as multipart data."), 400
        form, files = request.form, request.files
        action, expected = form.get("action"), form.get("revision")
        if (set(form) != {"action", "revision"} or
                action not in ("upload", "restore") or (expected and not shop_art.valid_id(expected)) or
                set(files) != ({"image"} if action == "upload" else set())):
            return jsonify(error="Select an image upload or restore the original artwork."), 400
        try:
            normalized = shop_art.normalize(files["image"].stream, "artwork") if action == "upload" else None
            with closing(db()) as con, con:
                con.execute("BEGIN IMMEDIATE")
                pilot, allowed = authorized(con, kind, True)
                if not allowed:
                    return jsonify(error="Artwork authority has changed."), 403
                item = subject(con, kind, key)
                if not item:
                    abort(404)
                old, _ = asset_for(con, kind, key)
                if (old or "") != expected:
                    return jsonify(error="Artwork changed. Reopen the editor to review the current image."), 409
                asset = shop_art.save(con, root, *normalized) if normalized else None
                if asset != old:
                    if old and kind == "relief" and con.execute(
                            "SELECT 1 FROM relief_patch_earned WHERE event_id=? LIMIT 1", (key,)).fetchone():
                        con.execute("INSERT OR IGNORE INTO achievement_artwork_history VALUES(?,?,?)", (kind, key, old))
                    if asset:
                        con.execute("""INSERT INTO achievement_artwork(kind,subject,asset) VALUES(?,?,?)
                            ON CONFLICT(kind,subject) DO UPDATE SET asset=excluded.asset""", (kind, key, asset))
                    else:
                        con.execute("DELETE FROM achievement_artwork WHERE kind=? AND subject=?", (kind, key))
                    staff_roles.audit(con, pilot["id"], "achievement_artwork_" + action, f"{kind}:{key}",
                                      {"source": "custom" if old else "original", "asset": old},
                                      {"source": "custom" if asset else "original", "asset": asset})
                return jsonify(card(con, kind, key, item, True))
        except ValueError as error:
            return jsonify(error=str(error)), 400
        except OSError:
            app.logger.exception("Achievement artwork publication failed")
            return jsonify(error="The artwork could not be saved."), 503

    def deliver(con, item, kind, key, version):
        attachment = request.args.get("download") == "1"
        if version != "generated":
            stored = asset_for(con, kind, key)
            if version not in ("custom", "current", stored[0]):
                historic = con.execute("""SELECT s.hashes FROM achievement_artwork_history a
                    JOIN shop_asset s ON s.id=a.asset WHERE a.kind=? AND a.subject=? AND a.asset=?""",
                                       (kind, key, version)).fetchone()
                if not historic:
                    abort(404)
                stored = (version, json.loads(historic["hashes"]))
            effective = resolve(root, static_root, "" if version == "custom" else item.legacy, stored)
            if effective.image:
                payload = (verified_variant(root, *stored, "master") if attachment else None) or effective.image
                return send_file(BytesIO(payload), mimetype="image/webp", as_attachment=attachment,
                                 download_name="pac-artwork.webp", max_age=None)
            if effective.legacy:
                return redirect(effective.legacy)
        response = Response(render_generated(kind, key, item), mimetype="image/svg+xml")
        response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        if attachment:
            response.headers["Content-Disposition"] = 'attachment; filename="pac-generated-artwork.svg"'
        return response

    def staff_image(key, version, kind):
        if version not in ("custom", "current", "generated") or not KEY.fullmatch(key):
            abort(404)
        with closing(db()) as con:
            _, allowed = authorized(con, kind)
            if not allowed:
                abort(403)
            item = subject(con, kind, key)
            if not item:
                abort(404)
            return deliver(con, item, kind, key, version)

    @bp.get("/media/achievement/<kind>/<key>/<version>")
    def published(kind, key, version):
        if kind not in ACTIVITIES or not KEY.fullmatch(key):
            abort(404)
        with closing(db()) as con:
            item = subject(con, kind, key, public=True)
            if not item or not item.published:
                abort(404)
            return deliver(con, item, kind, key, version)

    for kind, (base, _) in ACTIVITIES.items():
        bp.add_url_rule(base + "/<key>", kind, staff_art,
                        defaults={"kind": kind}, methods=["GET", "POST"])
        bp.add_url_rule(base + "/<key>/<version>", kind + "_image", staff_image, defaults={"kind": kind})

    @bp.after_request
    def response_headers(response):
        # A project may restore the generated image or hide a previously published
        # activity. Always revalidate the subject's publication before serving.
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    app.register_blueprint(bp)
