"""Isolated upload, lifecycle, ownership and backup checks for shop artwork."""
from contextlib import closing
from io import BytesIO
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import shop_art


def image_file(size=(420, 260), color="#bb1029", format="PNG", overlay=False):
    image = Image.new("RGB" if format == "JPEG" else "RGBA", size)
    draw = ImageDraw.Draw(image)
    if overlay:
        draw.rectangle((0, 0, size[0] - 1, size[1] - 1), outline=color, width=5)
    else:
        draw.polygon([(25, 22), (size[0] - 22, 20), (size[0] // 2, size[1] - 20)], fill=color)
    stream = BytesIO()
    image.save(stream, format=format)
    stream.seek(0)
    return stream


def exercise(app):
    import auth
    import va
    staff, pilot, guest = [app.app.test_client() for _ in range(3)]
    password = "Synthetic-Art-Fixture-123"
    assert staff.post("/api/auth/setup", json={"password": password}).status_code == 200
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO pilots(id,name,status) VALUES ('PAC0088','Test Pilot','Active')")
    auth._set_password("PAC0088", password)
    assert pilot.post("/api/auth/login", json=dict(pilot_id="PAC0088", password=password)).status_code == 200
    va.add_tx("PAC0088", "adjustment", 2500, "Fixture")
    path = "/api/staff/shop"
    token = staff.get(path + "/products").json["csrf"]
    headers = {"X-Shop-CSRF": token}

    def upload(stream, client=staff, auth_headers=headers, slot="artwork"):
        return client.post(path + "/artwork", headers=auth_headers,
                           data={"image": (stream, "../../untrusted.png"), "slot": slot})

    assert upload(image_file(), pilot).status_code == 403
    assert upload(image_file(), auth_headers={}).status_code == 403
    assert upload(image_file(), auth_headers={**headers, "Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert upload(BytesIO(b"<svg/>")).status_code == 400
    assert upload(BytesIO(b"bad" * 3600000)).status_code == 413
    assert upload(image_file(size=(4097, 20))).status_code == 400
    assert upload(image_file(), slot="badge_overlay").status_code == 400
    assert upload(image_file((260, 400), overlay=True), slot="badge_overlay").status_code == 200
    assert upload(image_file(format="JPEG")).status_code == 200
    assert upload(image_file(format="WEBP")).status_code == 200

    def command(action, **fields):
        return staff.post(path + "/products", headers=headers, json=dict(action=action, id="fixture_art", **fields))

    first = upload(image_file())
    assert first.status_code == 200, first.json
    asset = first.json["id"]
    private = f"{path}/artwork/{asset}/small"
    public = f"/media/shop/{asset}/small"
    assert pilot.get(private).status_code == 403 and guest.get(public).status_code == 404
    result = staff.get(private)
    assert result.headers["Cache-Control"] == "private, no-store"
    with Image.open(BytesIO(result.data)) as im:
        assert im.format == "WEBP" and im.size == (192, 119) and im.mode == "RGBA"
        assert im.getpixel((0, 0))[-1] == 0
    terms = dict(name="Fixture patch", blurb="Artwork fixture", price=100, colour="#222222", accent="#cccccc", mark="star")
    assert command("create", kind="patch", terms={**terms, "artwork": asset}, position=3).status_code == 200
    assert guest.get(public).status_code == 404
    assert command("publish", terms={**terms, "artwork": asset}, expected=1, position=3).status_code == 200
    assert guest.get(public).status_code == 200
    assert "immutable" in guest.get(public).headers["Cache-Control"]
    assert pilot.post("/api/shop/buy", json=dict(item="fixture_art", revision=2, request_key="fixture")).status_code == 200
    replacement = upload(image_file(color="#305bab")).json["id"]
    alternative = f"/media/shop/{replacement}/card"
    assert command("save", terms={**terms, "artwork": replacement}, expected=2, position=3).status_code == 200
    assert guest.get(alternative).status_code == 404 and guest.get(public).status_code == 200
    assert command("publish", terms={**terms, "artwork": replacement}, expected=3, position=3).status_code == 200
    assert guest.get(alternative).status_code == 200
    assert command("retire", expected=4).status_code == 200 and guest.get(alternative).status_code == 200

    assert pilot.post("/api/shop/buy", json=dict(item="fleet_pass_7", revision=1, request_key="timed")).status_code == 200
    expiry = pilot.get("/api/shop").json["fleet_pass"]
    assert expiry > time.time()

    def records():
        with closing(app.db()) as con:
            return {table: [tuple(row) for row in con.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                    for table in ("shop_product", "shop_revision", "shop_purchase", "shop_owned",
                                  "shop_asset", "shop_admin_audit", "wallet")}

    before = records()
    archive = staff.get("/api/staff/backup/download")
    assert archive.status_code == 200
    root = app.DATA / shop_art.DIRECTORY
    safety = app.backup_data("art-test")
    assert (safety / shop_art.DIRECTORY / shop_art.filename(replacement, "card")).is_file()
    (root / shop_art.filename(replacement, "card")).unlink()
    assert guest.get(alternative).status_code == 404
    assert command("publish", terms=terms, expected=5, position=3).status_code == 200
    patch = next(row for row in pilot.get("/api/shop").json["patches"] if row["id"] == "fixture_art")
    assert "artwork" not in patch and patch["owned"] == 1 and va.balance("PAC0088") == 900

    restored = staff.post("/api/staff/backup/restore",
                          data={"backup": (BytesIO(archive.data), "fixture.zip")})
    assert restored.status_code == 200, restored.json
    assert records() == before
    assert guest.get(alternative).status_code == 200
    catalogue = pilot.get("/api/shop").json
    patch = next(row for row in catalogue["patches"] if row["id"] == "fixture_art")
    assert patch["artwork"] == f"/media/shop/{replacement}" and patch["owned"] == 1 and not patch["on_sale"]
    assert catalogue["balance"] == 900 and catalogue["fleet_pass"] == expiry
    with closing(app.db()) as con:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not con.execute("PRAGMA foreign_key_check").fetchall()
    orphan = upload(image_file(color="#004411")).json["id"]
    with closing(app.db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        assert shop_art.collect(con, root, time.time()) == 0
        assert shop_art.collect(con, root, time.time() + 86401) >= 1
        assert con.execute("SELECT 1 FROM shop_asset WHERE id=?", (asset,)).fetchone()
        assert not con.execute("SELECT 1 FROM shop_asset WHERE id=?", (orphan,)).fetchone()
    print("ok upload validation, authorization, draft isolation, retirement, replacement, ownership, backup and cleanup")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy2(ROOT / "data/runways.json", data)
        import app
        exercise(app)
