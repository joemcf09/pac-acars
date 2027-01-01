"""Profile artwork resolution, image processing and immutable data-directory storage."""

from contextlib import closing
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import stat
from tempfile import TemporaryDirectory
import time

from PIL import Image

import database_maintenance
import database_provider
import shop_art

DIRECTORY = "fleet_artwork"
VARIANTS = {"master": ("master.png", (1536, 1024), "PNG"),
            "medium": ("medium.webp", (960, 640), "WEBP"),
            "small": ("small.webp", (480, 320), "WEBP")}
CODE = re.compile(r"[A-Z0-9]{3,6}")
ASSET = re.compile(r"[0-9a-f]{64}")
MAX_VARIANT = 8 * 1024 * 1024


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS fleet_profile_artwork (
        code TEXT PRIMARY KEY CHECK(length(code) BETWEEN 3 AND 6 AND code NOT GLOB '*[^A-Z0-9]*'),
        asset TEXT, hashes TEXT CHECK(hashes IS NULL OR json_valid(hashes)), bytes INTEGER,
        updated_at REAL NOT NULL, actor TEXT NOT NULL) WITHOUT ROWID""")
    con.execute("""CREATE INDEX IF NOT EXISTS fleet_profile_asset ON fleet_profile_artwork(asset)
        WHERE asset IS NOT NULL""")
    con.execute("""CREATE TABLE IF NOT EXISTS fleet_profile_artwork_audit (
        id INTEGER PRIMARY KEY, action TEXT NOT NULL, code TEXT, asset TEXT, actor TEXT NOT NULL,
        at REAL NOT NULL, batch TEXT, detail TEXT NOT NULL DEFAULT '{}')""")


def audit(con, action, code, asset, actor, at, batch=None, detail=None):
    con.execute("""INSERT INTO fleet_profile_artwork_audit(action,code,asset,actor,at,batch,detail)
        VALUES(?,?,?,?,?,?,?)""", (action, code, asset, actor, at, batch, json.dumps(detail or {})))


def normalize(raw, *, preview=False):
    image = shop_art.decode(raw, orient=False).convert("RGBA")
    source = image.size
    opaque = image.getchannel("A").getextrema()[0] == 255
    w, h = VARIANTS["master"][1]
    scale = min(w / image.width, h / image.height)
    fitted = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.Resampling.LANCZOS)
    master = Image.new("RGBA", (w, h))
    master.paste(fitted, ((w - fitted.width) // 2, (h - fitted.height) // 2))
    outputs = {}
    for variant, (_, size, kind) in VARIANTS.items():
        if preview and variant != "small":
            continue
        buffer = BytesIO()
        resized = master if size == master.size else master.resize(size, Image.Resampling.LANCZOS)
        options = {"lossless": True, "exact": True, "method": 2} if kind == "WEBP" else {}
        resized.save(buffer, format=kind, **options)
        outputs[variant] = buffer.getvalue()
    return source, opaque, outputs


def identity(hashes):
    return sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def packaged_artwork(folder):
    try:
        profiles = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["profiles"]
    except FileNotFoundError:
        return {}
    return {code: entry for code, entry in profiles.items() if CODE.fullmatch(code)
            and entry["master"] == f"{code}.png"
            and entry["webp"] == [f"{code}-480.webp", f"{code}-960.webp"]}


def packaged(folder, manifest, code):
    if code not in manifest:
        return None
    entry = manifest[code]
    name = entry["master"]
    try:
        size = (folder / name).stat().st_size
    except OSError:
        return None
    small, medium = (f"/static/fleet/profiles/{file}" if (folder / file).is_file() else None for file in entry["webp"])
    return dict(master=f"/static/fleet/profiles/{name}", small=small, medium=medium,
                width=1536, height=1024, bytes=size, revision=entry.get("sha256"))


@lru_cache(maxsize=512)
def _digest(path, fingerprint):
    return sha256(path.read_bytes()).hexdigest()


def _matches(path, expected):
    try:
        info = path.lstat()
        return (stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_VARIANT
                and _digest(path, (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)) == expected)
    except OSError:
        return False


def valid(root, asset, hashes):
    return (bool(asset and ASSET.fullmatch(asset)) and not (root / asset).is_symlink()
            and isinstance(hashes, dict) and hashes.keys() == VARIANTS.keys() and identity(hashes) == asset and all(
                _matches(root / asset / name, hashes[variant]) for variant, (name, _, _) in VARIANTS.items()))


def profiles(con, root, folder, manifest, codes, *, staff=False):
    rows = {row["code"]: row for row in con.execute(
        "SELECT * FROM fleet_profile_artwork" + ("" if staff else " WHERE asset IS NOT NULL"))}
    result = {}
    for code in codes:
        row = rows.get(code)
        default = packaged(folder, manifest, code)
        custom = None
        if row and row["asset"] and valid(root, row["asset"], json.loads(row["hashes"] or "null")):
            prefix = f"/media/fleet-profiles/{code}/{row['asset']}"
            custom = dict(**{key: f"{prefix}/{name}" for key, (name, _, _) in VARIANTS.items()},
                          width=1536, height=1024, bytes=row["bytes"], revision=row["asset"])
        effective = custom or default
        if staff:
            result[code] = dict(effective=effective, packaged=default,
                                source="custom" if custom else "packaged" if default else "missing",
                                custom_revision=row["asset"] if row else None,
                                updated_at=row["updated_at"] if row else None,
                                actor=row["actor"] if row else None)
        elif effective:
            result[code] = dict(effective, source="custom" if custom else "packaged", fallback=default if custom else None)
    return result


def install(root, asset, variants, hashes):
    """Make all three files durable before any database row can point at them."""
    if valid(root, asset, hashes):
        return
    root.mkdir(parents=True, exist_ok=True)
    database_maintenance.flush_directory(root.parent)
    target = root / asset
    with TemporaryDirectory(prefix=".pending-", dir=root) as temporary:
        prepared = Path(temporary) / "profile"
        prepared.mkdir()
        for variant, (name, _, _) in VARIANTS.items():
            content = variants(variant)
            if not 0 < len(content) <= MAX_VARIANT or sha256(content).hexdigest() != hashes[variant]:
                raise ValueError("A fleet profile file failed its integrity check.")
            path = prepared / name
            path.write_bytes(content)
            database_maintenance.flush_file(path)
        database_maintenance.flush_directory(prepared)
        if target.is_symlink():
            raise ValueError("The fleet artwork directory is unavailable.")
        if target.exists():
            # A matching content identity only repairs missing or corrupt bytes.
            for variant, (name, _, _) in VARIANTS.items():
                if not _matches(target / name, hashes[variant]):
                    os.replace(prepared / name, target / name)
            database_maintenance.flush_directory(target)
        else:
            os.replace(prepared, target)
        database_maintenance.flush_directory(root)


def collect(con, root, candidates=()):
    """Called after commit under the same lock as profile publication and online backups."""
    try:
        locations = list(root.iterdir())
    except OSError:
        return
    live = {row[0] for row in con.execute("SELECT DISTINCT asset FROM fleet_profile_artwork WHERE asset IS NOT NULL")}
    cutoff = time.time() - 86400
    for path in locations:
        try:
            if path.is_symlink() or not path.is_dir():
                continue
            if path.name.startswith(".pending-") and path.stat().st_mtime < cutoff:
                shutil.rmtree(path)
            elif ASSET.fullmatch(path.name) and path.name not in live and (
                    path.name in candidates or path.stat().st_mtime < cutoff):
                shutil.rmtree(path)
        except OSError:
            # A sharing violation (for example an open download on Windows)
            # leaves the unreferenced directory for the next successful change.
            continue


def backup_members(database, root):
    """Enumerate complete referenced bundles in a portable logbook snapshot."""
    with closing(database_provider.connect_readonly(database, timeout=2)) as con:
        if not con.execute("SELECT 1 FROM sqlite_schema WHERE name='fleet_profile_artwork'").fetchone():
            return
        assets = list(con.execute("SELECT DISTINCT asset,hashes FROM fleet_profile_artwork WHERE asset IS NOT NULL"))
    for asset, raw in assets:
        if valid(root, asset, json.loads(raw or "null")):
            for name, _, _ in VARIANTS.values():
                yield Path(DIRECTORY) / asset / name


def restore_members(archive, con, root):
    records = dict(con.execute("SELECT DISTINCT asset,hashes FROM fleet_profile_artwork WHERE asset IS NOT NULL"))
    members = {}
    allowed = {v[0] for v in VARIANTS.values()}
    for info in archive.infolist():
        if not info.filename.startswith(DIRECTORY + "/"):
            continue
        path = info.filename.split("/")
        if (len(path) != 3 or path[1] not in records or not ASSET.fullmatch(path[1]) or path[2] not in allowed
                or info.filename in members or not 0 < info.file_size <= MAX_VARIANT
                or stat.S_ISLNK(info.external_attr >> 16)):
            raise ValueError("Invalid fleet artwork member in backup.")
        members[info.filename] = info
    # Verify all supplied files before installing anything. An older or degraded
    # backup may have no bundle for a row, in which case normal fallback applies.
    complete = []
    for asset, raw in records.items():
        names = {variant: f"{DIRECTORY}/{asset}/{name}" for variant, (name, _, _) in VARIANTS.items()}
        present = [name for name in names.values() if name in members]
        if not present:
            continue
        hashes = json.loads(raw or "null")
        if (len(present) != len(names) or not isinstance(hashes, dict)
                or hashes.keys() != VARIANTS.keys() or identity(hashes) != asset):
            raise ValueError("A fleet artwork bundle failed its backup integrity check.")
        for variant, name in names.items():
            content = archive.read(members[name])
            _, size, kind = VARIANTS[variant]
            try:
                with Image.open(BytesIO(content), formats=[kind]) as image:
                    if image.size != size or sha256(content).hexdigest() != hashes[variant]:
                        raise ValueError("A fleet artwork file failed its backup integrity check.")
                    image.verify()
            except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
                raise ValueError("A fleet artwork file in the backup is unreadable.") from exc
        complete.append((asset, names, hashes))
    for asset, names, hashes in complete:
        install(root, asset, lambda variant: archive.read(members[names[variant]]), hashes)
    return len(complete) * len(VARIANTS)
