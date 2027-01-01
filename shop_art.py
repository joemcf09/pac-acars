"""Normalized, revision-linked shop artwork in PAC's persistent data directory."""
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import tempfile
import time
import warnings

from flask import Blueprint, abort, send_file
from PIL import Image, ImageOps, UnidentifiedImageError

DIRECTORY = "shop_assets"
MAX_BYTES = 10 * 1024 * 1024
MAX_AXIS = 4096
MAX_PIXELS = 16_000_000
VARIANTS = {"small": 192, "medium": 480, "card": 960, "master": MAX_AXIS}
SLOTS = ("artwork", "badge_overlay", "portrait_overlay")
ID = r"[0-9a-f]{64}"
ASSET_FILE = re.compile(rf"({ID})-({'|'.join(VARIANTS)})\.webp")


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS shop_asset(
        id TEXT PRIMARY KEY, width INTEGER NOT NULL, height INTEGER NOT NULL,
        created REAL NOT NULL, hashes TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS achievement_artwork(
        kind TEXT NOT NULL, subject TEXT NOT NULL, asset TEXT NOT NULL REFERENCES shop_asset(id),
        PRIMARY KEY(kind,subject))""")
    con.execute("CREATE INDEX IF NOT EXISTS achievement_artwork_asset ON achievement_artwork(asset)")
    con.execute("""CREATE TABLE IF NOT EXISTS achievement_artwork_history(
        kind TEXT NOT NULL, subject TEXT NOT NULL, asset TEXT NOT NULL REFERENCES shop_asset(id),
        PRIMARY KEY(kind,subject,asset))""")
    for slot in SLOTS:
        con.execute(f"CREATE INDEX IF NOT EXISTS shop_asset_ref_{slot} ON shop_revision(json_extract(terms,'$.{slot}'))")


def valid_id(value):
    return isinstance(value, str) and re.fullmatch(ID, value) is not None


def decode_image(stream, max_bytes=MAX_BYTES):
    """Shared bounded decoder for untrusted, still website artwork."""
    raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"Images must be {max_bytes / (1024 * 1024):g} MB or smaller.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw), formats=["PNG", "WEBP", "JPEG"]) as original:
                w, h = original.size
                if max(w, h) > MAX_AXIS or w * h > MAX_PIXELS:
                    raise ValueError("Images must fit within 4096 pixels per side and 16 megapixels.")
                if getattr(original, "n_frames", 1) != 1:
                    raise ValueError("Upload a still image.")
                oriented = ImageOps.exif_transpose(original)
                # Rebuild pixels without EXIF, ICC profiles or other source metadata.
                mode = "RGBA" if "A" in oriented.getbands() or "transparency" in oriented.info else "RGB"
                image = Image.new(mode, oriented.size)
                image.paste(oriented.convert(mode))
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ValueError("Image exceeds the decoded size limit.") from None
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise ValueError("Upload a readable PNG, WebP or JPEG image.") from None
    return image


def normalize(stream, slot):
    if slot not in SLOTS:
        raise ValueError("Choose an artwork slot.")
    image = decode_image(stream)
    validate_overlay(image, slot)
    encoded = {}
    for variant, axis in VARIANTS.items():
        resized = image.copy()
        resized.thumbnail((axis, axis), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        resized.save(buffer, format="WEBP", quality=86, method=3, exact=True)
        encoded[variant] = buffer.getvalue()
    return image.size, encoded


def validate_overlay(image, slot):
    if slot == "artwork":
        return
    w, h = image.size
    target = 1 if slot == "portrait_overlay" else 260 / 400
    center = (w // 20, h // 20, w - w // 20, h - h // 20)
    if abs(w / h - target) > target * .05 or image.mode != "RGBA" or image.getchannel("A").crop(center).getbbox():
        shape = "square" if slot == "portrait_overlay" else "260:400"
        raise ValueError(f"Use a {shape} transparent frame with a clear centre and artwork in the outer 5%.")


def filename(asset, variant):
    return f"{asset}-{variant}.webp"


def install(root, name, data):
    root.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=root)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
        os.replace(temporary, root / name)
    finally:
        Path(temporary).unlink(missing_ok=True)


def save(con, root, size, variants):
    hashes = {name: sha256(data).hexdigest() for name, data in variants.items()}
    # Include the derivative pipeline in the identity so URLs never change bytes.
    asset = sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    existing = con.execute("SELECT 1 FROM shop_asset WHERE id=?", (asset,)).fetchone()
    for name, data in variants.items():
        path = root / filename(asset, name)
        if not existing or not path.is_file() or sha256(path.read_bytes()).hexdigest() != hashes[name]:
            install(root, path.name, data)
    con.execute("INSERT OR IGNORE INTO shop_asset VALUES(?,?,?,?,?)",
                (asset, *size, time.time(), json.dumps(hashes)))
    return asset


def descriptor(asset, private=False):
    if valid_id(asset):
        prefix = "/api/staff/shop/artwork" if private else "/media/shop"
        return f"{prefix}/{asset}"
    return None


def projections(terms, private=False):
    return {slot: descriptor(terms.get(slot), private) for slot in SLOTS if valid_id(terms.get(slot))}


def validate_reference(con, root, asset, slot):
    if not valid_id(asset) or not con.execute("SELECT 1 FROM shop_asset WHERE id=?", (asset,)).fetchone():
        raise ValueError("Select a valid uploaded image.")
    try:
        with Image.open(root / filename(asset, "master"), formats=["WEBP"]) as image:
            validate_overlay(image, slot)
            image.load()
    except OSError:
        raise ValueError("The selected image is unavailable. Upload it again or remove it.") from None


def referenced(con, asset, latest=False):
    for slot in SLOTS:
        sql = f"SELECT 1 FROM shop_revision r WHERE json_extract(r.terms,'$.{slot}')=?"
        if latest:
            sql += """ AND r.state NOT IN ('draft','deleted') AND r.revision=(
                SELECT max(revision) FROM shop_revision WHERE item=r.item AND state!='draft')"""
        if con.execute(sql + " LIMIT 1", (asset,)).fetchone():
            return True
    return False


def collect(con, root, now):
    """Caller holds the writer lock. Protect every revision, including historical drafts."""
    count = 0
    achievements = {row[0] for row in con.execute(
        "SELECT asset FROM achievement_artwork UNION SELECT asset FROM achievement_artwork_history")}
    for (asset,) in con.execute("SELECT id FROM shop_asset WHERE created<?", (now - 86400,)).fetchall():
        if not valid_id(asset) or asset in achievements or referenced(con, asset):
            continue
        for variant in VARIANTS:
            (root / filename(asset, variant)).unlink(missing_ok=True)
        con.execute("DELETE FROM shop_asset WHERE id=?", (asset,))
        count += 1
    # A crash between an atomic file install and its metadata commit may leave files.
    for path in root.iterdir() if root.exists() else ():
        match = ASSET_FILE.fullmatch(path.name)
        if (match and match[1] not in achievements and path.stat().st_mtime < now - 86400
                and not con.execute("SELECT 1 FROM shop_asset WHERE id=?", (match[1],)).fetchone()
                and not referenced(con, match[1])):
            path.unlink()
    return count


def deliver(con, root, asset, variant, private=False):
    if (not valid_id(asset) or variant not in VARIANTS
            or not con.execute("SELECT 1 FROM shop_asset WHERE id=?", (asset,)).fetchone()
            or not (private or referenced(con, asset, latest=True))):
        abort(404)
    path = root / filename(asset, variant)
    try:
        response = send_file(path, mimetype="image/webp", max_age=None if private else 86400)
    except FileNotFoundError:
        abort(404)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "private, no-store" if private else "public, max-age=86400, immutable"
    return response


def register(app, db, root):
    bp = Blueprint("shop_art", __name__)

    @bp.get("/media/shop/<asset>/<variant>")
    def published(asset, variant):
        with closing(db()) as con:
            return deliver(con, root, asset, variant)

    app.register_blueprint(bp)


def restore_members(archive, con, root):
    """Verify immutable shop files against the staged database before installing."""
    members = []
    for info in archive.infolist():
        if not info.filename.startswith(DIRECTORY + "/"):
            continue
        match = ASSET_FILE.fullmatch(info.filename.removeprefix(DIRECTORY + "/"))
        if not match or info.file_size > 32 * 1024 * 1024:
            raise ValueError("Invalid shop artwork member in backup.")
        asset, variant = match.groups()
        row = con.execute("SELECT hashes FROM shop_asset WHERE id=?", (asset,)).fetchone()
        if not row:
            continue
        if sha256(archive.read(info)).hexdigest() != json.loads(row[0]).get(variant):
            raise ValueError("A shop artwork file failed its backup integrity check.")
        members.append(info)
    for info in members:
        install(root, Path(info.filename).name, archive.read(info))
    return len(members)
