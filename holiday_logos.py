"""Stored holiday logos and their schedule, included in the normal logbook backup."""

import io
import json
from uuid import uuid4

from PIL import Image, UnidentifiedImageError


MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 8_000_000


def migrate(con):
    con.execute("""CREATE TABLE IF NOT EXISTS holiday_logos (
        id TEXT PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE,
        image BLOB NOT NULL, revision INTEGER NOT NULL DEFAULT 1
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS holiday_schedule (
        id INTEGER PRIMARY KEY CHECK (id = 1), entries TEXT NOT NULL
    )""")


def assets(con):
    return {
        row["id"]: (row["name"], f'/media/holiday-logo/{row["id"]}?v={row["revision"]}')
        for row in con.execute("SELECT id, name, revision FROM holiday_logos ORDER BY name, id")
    }


def schedule(con):
    row = con.execute("SELECT entries FROM holiday_schedule WHERE id=1").fetchone()
    return json.loads(row["entries"]) if row else None


def save_schedule(con, rows):
    con.execute("""INSERT INTO holiday_schedule (id, entries) VALUES (1, ?)
                ON CONFLICT (id) DO UPDATE SET entries=excluded.entries""", (json.dumps(rows),))


def decode(stream):
    data = stream.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("Choose a logo under 5 MB.")
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "WEBP")) as source:
            if source.width * source.height > MAX_PIXELS:
                raise ValueError("Choose a logo with at most 8 million pixels.")
            if getattr(source, "is_animated", False):
                raise ValueError("Choose a still image.")
            logo = source.convert("RGBA")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError("Choose a valid PNG or WebP image.") from None
    low, high = logo.getchannel("A").getextrema()
    if low == 255 or high == 0:
        raise ValueError("Choose a visible logo with a transparent background.")
    logo.thumbnail((720, 360), Image.Resampling.LANCZOS)
    logo.info.clear()
    png = io.BytesIO()
    logo.save(png, "PNG")
    return png.getvalue()


def upload(con, logo_id, name, image):
    if logo_id is None:
        logo_id = uuid4().hex
        con.execute("INSERT INTO holiday_logos (id, name, image) VALUES (?, ?, ?)", (logo_id, name, image))
        return True
    return con.execute("""UPDATE holiday_logos SET name=?, image=?, revision=revision+1
                       WHERE id=?""", (name, image, logo_id)).rowcount > 0
