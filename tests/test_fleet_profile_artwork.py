"""Fleet profile illustration lifecycle, separate from legacy photographs."""
from contextlib import closing
from io import BytesIO
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sqlite3
import sys
from zipfile import ZipFile
import tarfile

from PIL import Image
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def picture(color=(217, 17, 45, 255), *, size=(1536, 1024), opaque=False, fmt="PNG"):
    im = Image.new("RGB" if opaque else "RGBA", size, (35, 45, 55) if opaque else (0, 0, 0, 0))
    w, h = size
    im.paste(color[:3] if opaque else color, (w//4, h//4, 3*w//4, 3*h//4))
    result = BytesIO()
    im.save(result, fmt)
    result.seek(0)
    return result


def test_normalization_preserves_canvas():
    import fleet_profile_art as art
    opaque, data = art.normalize(picture())
    assert not opaque and set(data) == set(art.SIZES)
    for variant, size in art.SIZES.items():
        with Image.open(BytesIO(data[variant])) as im:
            assert im.size == size
            assert im.mode == "RGBA"
            assert im.getpixel((0, 0))[3] == 0
            assert im.getpixel((size[0]//2, size[1]//2))[3] == 255
            if variant == "master.png":
                assert im.getchannel("A").getbbox() == (384, 256, 1152, 768)
    opaque, data = art.normalize(picture(size=(800, 800), opaque=True, fmt="JPEG"))
    assert opaque
    with Image.open(BytesIO(data["master.png"])) as im:
        assert im.getchannel("A").getbbox() == (256, 0, 1280, 1024)
    with pytest.raises(ValueError):
        art.normalize(BytesIO(b"not an image"))
    with pytest.raises(ValueError):
        art.normalize(picture(), 10)
    with pytest.raises(ValueError):
        art.normalize(picture(size=(4097, 1)))
    with pytest.raises(ValueError):
        art.normalize(BytesIO(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>"))


def test_profile_lifecycle_and_backup(tmp_path):
    import app as A
    import auth
    import company
    import fleet_profile_art as art

    password = "Fleet-Profile-Tests-2027!"
    owner = A.app.test_client()
    assert owner.post("/api/auth/setup", json={"password": password}).status_code == 200
    with closing(A.db()) as con, con:
        for pid in ("PAC0002", "PAC0003", "PAC0004"):
            con.execute("INSERT INTO pilots(id,name,status,checkride) VALUES(?,?,'Active','Passed')", (pid, pid))
        company.assign(con, "PAC0002", "fleet_mgr")
        company.assign(con, "PAC0003", "staff_observer")
    def login(pid):
        auth._set_password(pid, password)
        c = A.app.test_client()
        assert c.post("/api/auth/login", json={"pilot_id": pid, "password": password}).status_code == 200
        return c
    manager, observer, ordinary = [login(p) for p in ("PAC0002", "PAC0003", "PAC0004")]
    anonymous = A.app.test_client()
    def endpoint(code):
        return f"/api/staff/fleet-types/{code}/profile-artwork"
    def meta(client, code):
        res = client.get(endpoint(code))
        assert res.status_code == 200, res.data
        return res.json
    def action(client, code, info, file=None, action="upload", mode="single", headers=None):
        fields = {"action": action, "revision": info["revision"] or "", "mode": mode}
        if file is not None:
            fields["image"] = (file, code + ".png")
        return client.post(endpoint(code), data=fields, content_type="multipart/form-data",
                           headers=headers if headers is not None else {"X-Artwork-Confirmation": info["confirmation"]})
    manifest = json.loads((A.BASE / "static/fleet/profiles/manifest.json").read_text())["profiles"]
    profiles = anonymous.get("/api/fleet").json["profile_artwork"]
    assert all(profiles[code]["source"] == "Packaged Default" for code in manifest)
    default = meta(owner, "B738F")
    assert default["source"] == "Packaged Default"
    for client in (anonymous, ordinary, observer):
        assert client.get(endpoint("B738F")).status_code in (401,403)
        assert action(client, "B738F", default, picture()).status_code in (401,403)
    assert action(owner, "B738F", default, picture(), headers={}).status_code == 403
    assert action(owner, "B738F", default, picture(), headers={"X-Artwork-Confirmation": default["confirmation"],"Origin":"https://evil.invalid"}).status_code == 403
    assert action(owner, "B738F", default, BytesIO(b"fake")).status_code == 400
    info = meta(manager, "B738F")
    source_photo = A.programme_fleet()["B738F"].get("photo")
    response = action(manager, "B738F", info, picture(), mode="bulk")
    assert response.status_code == 200, response.data
    custom = response.json
    assert custom["source"] == "Custom Upload" and custom["actor"] == "PAC0002"
    assert A.programme_fleet()["B738F"].get("photo") == source_photo
    assert action(manager, "B738F", info, picture((50,100,150,255))).status_code == 409
    assert action(manager, "B738F", custom, BytesIO(b"invalid")).status_code == 400
    assert meta(owner, "B738F")["revision"] == custom["revision"]
    public = anonymous.get("/api/fleet").json["profile_artwork"]["B738F"]
    assert "actor" not in public and "revision" not in public
    for key, dims in (("master",(1536,1024)), ("small",(480,320)), ("medium",(960,640))):
        result = anonymous.get(public["effective"][key])
        assert result.status_code == 200 and "immutable" in result.headers["Cache-Control"]
        with Image.open(BytesIO(result.data)) as im:
            assert im.size == dims and im.getpixel((0,0))[3] == 0
    assert anonymous.get("/media/fleet-profile/B738F/" + "a"*64 + "/master.png").status_code == 404
    assert anonymous.get("/media/fleet-profile/B733F/" + custom["revision"] + "/master.png").status_code == 404
    # Same code applies to heritage aircraft and newly created custom types.
    legacy = meta(owner, "B722F")
    result = action(owner, "B722F", legacy, picture((1,2,3,255)))
    assert result.status_code == 200, result.data
    assert anonymous.get("/api/fleet").json["profile_artwork"]["B722F"]["source"] == "Custom Upload"
    new_type = owner.post("/api/staff/fleet-types", json={"code":"ZZ99F","name":"Synthetic freighter",
        "icao":"ZZ99","simbrief_type":"ZZ99","max_payload_lbs":20000,"mtow_lbs":100000,"range_nm":1500,
        "min_rwy_ft":6000,"cruise_ktas":450})
    assert new_type.status_code == 200, new_type.data
    empty = meta(owner, "ZZ99F")
    assert not empty["default"] and empty["source"] == "No Artwork"
    result = action(owner, "ZZ99F", empty, picture())
    assert result.status_code == 200, result.data
    assert action(owner, "ZZ99F", result.json, action="restore").json["source"] == "No Artwork"
    # Verify asset corruption fallback and repair via the same previously uploaded bytes.
    root = A.DATA / art.DIRECTORY
    path = art.path_for(root, custom["revision"], "960.webp")
    path.write_bytes(b"invalid")
    assert anonymous.get(public["effective"]["medium"]).status_code == 302
    assert anonymous.get(public["effective"]["master"]).status_code == 302
    assert anonymous.get("/api/fleet").json["profile_artwork"]["B738F"]["source"] == "Packaged Default"
    assert meta(owner,"B738F")["source"] == "Packaged Default"
    repaired = action(owner, "B738F", meta(owner, "B738F"), picture())
    assert repaired.status_code == 200 and repaired.json["source"] == "Custom Upload"
    # Actual application-generated full archive references the same complete asset set.
    archive = tmp_path / "fleet-art.zip"
    A.full_backup_zip(archive)
    restored = tmp_path / "restored-assets"
    with ZipFile(archive) as z:
        dbfile = tmp_path / "restored.db"
        dbfile.write_bytes(z.read("logbook.db"))
        with closing(sqlite3.connect(dbfile)) as con:
            con.row_factory = sqlite3.Row
            assert art.restore_members(z, con, restored) == 6
            assert len(list(art.snapshot_members(con, restored))) == 6
    safety = A.backup_data("fleet-art-test")
    assert (safety / art.DIRECTORY / art.filename(custom["revision"], "master.png")).is_file()
    final = action(owner, "B738F", meta(owner,"B738F"), action="restore")
    assert final.status_code == 200 and final.json["source"] == "Packaged Default"
    assert anonymous.get(public["effective"]["master"]).status_code == 404
    with closing(A.db()) as con:
        audit = [x[0] for x in con.execute("SELECT action FROM staff_role_audit WHERE action LIKE 'fleet_profile_artwork_%'")]
    assert "fleet_profile_artwork_bulk_upload" in audit and "fleet_profile_artwork_restore" in audit and "fleet_profile_artwork_remove" in audit

    # Full restore through the actual authorized Staff endpoint, including a missing
    # referenced image; a malformed archive must be rejected before DB replacement.
    damaged = tmp_path / "damaged.zip"
    with ZipFile(archive) as source, ZipFile(damaged, "w") as target:
        for name in source.namelist():
            target.writestr(name, b"wrong bytes" if name.endswith(custom["revision"] + "-master.png") else source.read(name))
    with damaged.open("rb") as backup:
        rejected = owner.post("/api/staff/backup/restore", data={"backup": (backup, "damaged.zip")})
    assert rejected.status_code == 400, rejected.json
    assert meta(owner, "B738F")["source"] == "Packaged Default"
    for variant in art.SIZES:
        art.path_for(root, custom["revision"], variant).unlink(missing_ok=True)
    with archive.open("rb") as backup:
        restored_response = owner.post("/api/staff/backup/restore", data={"backup": (backup, "fleet-art.zip")})
    assert restored_response.status_code == 200, restored_response.json
    assert meta(owner, "B738F")["revision"] == custom["revision"]
    assert anonymous.get(public["effective"]["master"]).status_code == 200
    if sys.platform.startswith("linux"):
        out = tmp_path / "nightly"
        out.mkdir()
        result = subprocess.run(["bash", str(ROOT / "deploy/backup.sh")],
                                env=dict(os.environ, PAC_DATA_DIR=str(A.DATA), PAC_BACKUP_DIR=str(out)),
                                capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, result.stdout + result.stderr
        with tarfile.open(next(out.glob("*.tar.gz"))) as backup:
            members = [m for m in backup.getnames() if m.startswith("fleet_artwork/")]
            assert len(members) == 6, members
