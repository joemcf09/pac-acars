"""Fleet profile authorization, processing, publication, recovery and update tests."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tarfile import open as open_tar
import tempfile
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image, ImageDraw, PngImagePlugin

ROOT = Path(__file__).resolve().parents[1]
URL = "/api/staff/fleet-types/artwork"
PASSWORD = "Synthetic-Profile-Art-0127!"


def login(app, pilot):
    client = app.app.test_client()
    assert client.post("/api/auth/login", json=dict(pilot_id=pilot, password=PASSWORD)).status_code == 200
    return client


def fixture(app):
    import auth
    import company
    import liveries

    owner = app.app.test_client()
    assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
    accounts = {"manager": "PAC9021", "pilot": "PAC9022", "observer": "PAC9023"}
    with closing(app.db()) as con, con:
        con.executemany("INSERT INTO pilots(id,name,status,location) VALUES(?,?,'Active','KCVG')",
                        [(pid, label.title()) for label, pid in accounts.items()])
        company.assign(con, accounts["manager"], "fleet_mgr")
        company.assign(con, accounts["observer"], "staff_observer")
        con.execute("INSERT INTO airframes(reg,type,location,status) VALUES('TEST-ART','X900','KCVG','Available')")
    for pilot in accounts.values():
        auth._set_password(pilot, PASSWORD)
    custom = dict(code="X900", name="Test Freighter 900", icao="B738", simbrief_type="B738",
                  max_payload_lbs=44000, mtow_lbs=174200, range_nm=2400, min_rwy_ft=7000, cruise_ktas=450)
    assert owner.post("/api/staff/fleet-types", json=custom).status_code == 200
    app.save_fleet_custom("B742F", {"retired": True, "heritage_for": ["B744F"]})
    liveries.save([dict(id="fleet-art-livery", type="B738F", sim="MSFS", model="Test 737", title="Fixture paint",
                        painter="Fixture", kind="link", url="https://example.com/fixture-paint", file="", preview="")])
    return owner, accounts


def picture(color="#ab161c", size=(1536, 1024), fmt="PNG", opaque=False):
    image = Image.new("RGB" if opaque or fmt == "JPEG" else "RGBA", size,
                      "#e9eef3" if opaque or fmt == "JPEG" else (0, 0, 0, 0))
    w, h = size
    points = [(w * x // 100, h * y // 100) for x, y in (
        (26, 56), (32, 51), (57, 51), (67, 38), (71, 38), (68, 51), (82, 51), (81, 54),
        (68, 57), (60, 58), (49, 65), (44, 65), (49, 58), (34, 58))]
    ImageDraw.Draw(image).polygon(points, fill=color)
    buffer = BytesIO()
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("FixtureMetadata", "Should not be present in output")
    image.save(buffer, fmt, **({"pnginfo": metadata} if fmt == "PNG" else {}))
    return buffer.getvalue()


def form_file(value, name):
    return BytesIO(value), name


def status(response, expected=200):
    assert response.status_code == expected, (response.status_code, response.get_data(as_text=True)[:500])
    return response.get_json()


def headers(client):
    return {"X-Fleet-Art-CSRF": status(client.get(URL))["csrf"]}


def preview(client, auth, images, code=""):
    return status(client.post(URL + "/preview", headers=auth,
                              data={"code": code, "images": [form_file(value, name) for name, value in images]}))


def apply(client, auth, plan, images, pairs, expected=200):
    files = {f"image_{index}": form_file(images[index][1], images[index][0]) for index, _ in pairs}
    return status(client.post(URL + "/apply", headers=auth,
                              data=dict(files, confirmed="1", assignments=json.dumps(pairs), token=plan["token"])), expected)


def image_from(client, route):
    reply = client.get(route)
    assert reply.status_code == 200, route
    image = Image.open(BytesIO(reply.data))
    image.load()
    return image


def artwork(app):
    return app.app.test_client().get("/api/fleet").json["profile_artwork"]


def active(client, code):
    return status(client.get(URL))["types"][code]


def recovery_check(app, folder, code, master_url, revision):
    env = dict(os.environ, PAC_DATA_DIR=str(folder), PAC_STAGING="1")
    subprocess.run([sys.executable, "-c", """
import sys
from contextlib import closing
import app
code, master, revision = sys.argv[1:]
client = app.app.test_client()
assert client.get('/api/fleet').json['profile_artwork'][code]['master'] == master
assert client.get(master).status_code == 200
with closing(app.db()) as con:
    assert con.execute('SELECT asset FROM fleet_profile_artwork WHERE code=?',(code,)).fetchone()[0] == revision
    assert con.execute('SELECT count(*) FROM fleet_profile_artwork_audit WHERE asset=?',(revision,)).fetchone()[0]
""", code, master_url, revision], cwd=ROOT, env=env, check=True, timeout=35)


def exercise(app, scratch):
    import fleet_profiles
    from deploy import recovery
    from tools import update

    owner, accounts = fixture(app)
    manager = login(app, accounts["manager"])
    ordinary = login(app, accounts["pilot"])
    observer = login(app, accounts["observer"])
    anonymous = app.app.test_client()
    scope = headers(manager)
    initial = artwork(app)
    assert len(initial) == 13
    legacy_artwork = {code: f"{code}.png" for code in initial}
    assert anonymous.get("/api/fleet").json["artwork"] == legacy_artwork
    for code, entry in initial.items():
        assert entry["source"] == "packaged"
        assert image_from(anonymous, entry["master"]).size == (1536, 1024)
        assert image_from(anonymous, entry["medium"]).size == (960, 640)
        assert image_from(anonymous, entry["small"]).size == (480, 320)
    assert anonymous.get(URL).status_code == 401
    for denied in (ordinary, observer):
        assert denied.get(URL).status_code == 403
        assert denied.post(URL + "/apply", headers=scope, data={"token":"irrelevant"}).status_code == 403
    assert manager.post(URL + "/preview", data={"code": "B738F"}).status_code == 403
    assert manager.post(URL + "/restore", headers=scope | {"Origin":"https://other.invalid"},
                        json={"code":"B738F"}).status_code == 403

    source = picture()
    assert owner.post("/api/fleet/B738F/photo", data={"photo": form_file(source, "legacy.png")}).status_code == 200
    photo = anonymous.get("/api/fleet/B738F/photo").data
    livery = anonymous.get("/api/fleet/liveries/fleet-art-livery/download")
    assert livery.status_code == 302 and livery.location == "https://example.com/fixture-paint"

    files = [("b738f.PNG", source), ("A306F.jpg", picture("#264e76", (800, 800), "JPEG", opaque=True)),
             ("B742F.webp", picture("#84321b", fmt="WEBP")), ("unmatched.png", picture("#c03137", (1000, 700))),
             ("bad.png", b"<svg onload='untrusted'/>")]
    plan = preview(manager, scope, files)
    assert [row["match"] for row in plan["rows"]] == ["B738F", "A306F", "B742F", "", ""]
    assert plan["rows"][1]["opaque"] and plan["rows"][4]["error"]
    assert manager.post(URL + "/apply", headers=scope, data={"token":plan["token"]}).status_code == 400
    assert artwork(app) == initial and not app.FLEET_PROFILE_ROOT.exists()
    assert apply(manager, scope, plan, files, [[0,"B738F"], [1,"B738F"]], 400)["error"]
    assert artwork(app) == initial
    pairs = [[0,"B738F"], [1,"A306F"], [2,"B742F"], [3,"X900"]]
    receipt = apply(manager, scope, plan, files, pairs)["results"]
    assert all(row["revision"] for row in receipt)
    updated = artwork(app)
    assert anonymous.get("/api/fleet").json["artwork"] == legacy_artwork
    assert updated["B738F"]["fallback"]["master"] == initial["B738F"]["master"]
    assert not updated["X900"]["fallback"]
    for code in ("B738F", "A306F", "B742F", "X900"):
        art = updated[code]
        assert art["source"] == "custom" and art["master"] != initial.get(code, {}).get("master")
        image = image_from(anonymous, art["master"])
        assert image.size == (1536, 1024) and image.mode == "RGBA"
        assert "FixtureMetadata" not in image.info
        assert image_from(ordinary, art["small"]).size == (480, 320)
        assert image_from(anonymous, art["medium"]).size == (960, 640)
        assert active(manager, code)["actor"] == accounts["manager"]
    original = Image.open(BytesIO(source))
    normalized = image_from(anonymous, updated["B738F"]["master"])
    assert normalized.tobytes() == original.tobytes()
    square = image_from(anonymous, updated["A306F"]["master"])
    assert square.getchannel("A").getbbox() == (256, 0, 1280, 1024)
    assert anonymous.get("/api/fleet/B738F/photo").data == photo
    assert anonymous.get("/api/fleet/liveries/fleet-art-livery/download").location == livery.location

    with patch.dict(os.environ, {"PAC_FLEET_ARTWORK_MAX_MB": "1"}):
        invalid = preview(manager, scope, [("too-big.png", b"x" * (1024 * 1024 + 1)),
                                          ("wide.png", picture(size=(4097, 2)))])
        assert "1 MB" in invalid["rows"][0]["error"] and "4096 pixels" in invalid["rows"][1]["error"]
    changed_files = [("B738F.png", picture("#5533aa"))]
    pending = preview(manager, scope, changed_files, "B738F")
    assert apply(manager, scope, pending, [("B738F.png", source)], [[0,"B738F"]])["results"][0]["error"]
    assert artwork(app) == updated
    before_install = set(app.FLEET_PROFILE_ROOT.iterdir())
    flush_file = fleet_profiles.database_maintenance.flush_file

    def interrupt(path):
        if path.name == "medium.webp":
            raise OSError("Isolated interruption after the new master was written")
        flush_file(path)

    with patch.object(fleet_profiles.database_maintenance, "flush_file", side_effect=interrupt):
        assert apply(manager, scope, pending, changed_files, [[0,"B738F"]])["results"][0]["error"]
    assert artwork(app) == updated and set(app.FLEET_PROFILE_ROOT.iterdir()) == before_install

    # Damage one derivative and check that direct URLs and catalogue cards
    # use the complete packaged set for the still-assigned revision.
    recorded = updated["B738F"]
    small = app.FLEET_PROFILE_ROOT / recorded["revision"] / "small.webp"
    original_small = small.read_bytes()
    small.write_bytes(b"broken")
    assert artwork(app)["B738F"]["master"] == initial["B738F"]["master"]
    for variant in ("master", "medium", "small"):
        fallback = anonymous.get(recorded[variant])
        assert fallback.status_code == 302 and fallback.location == initial["B738F"][variant]
        assert fallback.cache_control.no_store
    assert anonymous.get(recorded["master"].replace("master.png", "private.txt")).status_code == 404
    custom_small = app.FLEET_PROFILE_ROOT / updated["X900"]["revision"] / "small.webp"
    custom_bytes = custom_small.read_bytes()
    custom_small.write_bytes(b"broken")
    assert "X900" not in artwork(app)
    assert anonymous.get(updated["X900"]["master"]).status_code == 404
    custom_small.write_bytes(custom_bytes)
    small.write_bytes(original_small)
    assert artwork(app)["B738F"] == recorded

    # Staff backups capture metadata and immutable files from the same snapshot.
    archive = scratch / "fleet-staff.zip"
    backup = owner.get("/api/staff/backup/download")
    assert backup.status_code == 200
    archive.write_bytes(backup.data)
    backup.close()
    with ZipFile(archive) as z:
        saved = {name for name in z.namelist() if name.startswith("fleet_artwork/")}
        assert len(saved) == 12 and "logbook.db" in z.namelist()
    staged = app.backup_data("manual")
    assert len(list((staged / "fleet_artwork").glob("*/*"))) == 12
    recovery_check(app, app.DATA, "B738F", recorded["master"], recorded["revision"])

    # Confirm simultaneous reviewed replacements cannot silently replace work.
    other = login(app, accounts["manager"])
    other_scope = headers(other)
    another_files = [("B738F.png", picture("#1050bb"))]
    other_plan = preview(other, other_scope, another_files, "B738F")
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(client.post, URL + "/apply", headers=token, data={
            "confirmed": "1", "assignments": '[[0,"B738F"]]', "token": review["token"],
            "image_0": form_file(fileset[0][1], fileset[0][0])})
            for client, token, review, fileset in ((manager, scope, pending, changed_files),
                                                (other, other_scope, other_plan, another_files))]
        responses = [item.result() for item in futures]
    assert sum(res.status_code == 200 and "revision" in res.json["results"][0] for res in responses) == 1
    assert len([res for res in responses if res.status_code == 409 or
                (res.status_code == 200 and "error" in res.json["results"][0])]) == 1
    assert anonymous.get(recorded["master"]).status_code == 404
    assert not (app.FLEET_PROFILE_ROOT / recorded["revision"]).exists()

    for code, mode in (("B742F", "restore"), ("X900", "remove")):
        revision = active(manager, code)["custom_revision"]
        restored = status(manager.post(URL + "/restore", headers=scope, json=dict(code=code, expected=revision)))
        assert restored["action"] == mode
        assert active(manager, code)["actor"] == accounts["manager"]
    assert artwork(app)["B742F"]["master"] == initial["B742F"]["master"] and "X900" not in artwork(app)

    corrupt = BytesIO()
    with ZipFile(archive) as original_zip, ZipFile(corrupt, "w") as output:
        for name in original_zip.namelist():
            output.writestr(name, b"corrupt" if name == sorted(saved)[0] else original_zip.read(name))
    status(owner.post("/api/staff/backup/restore", data={"backup":form_file(corrupt.getvalue(), "corrupt.zip")}), 400)
    assert "X900" not in artwork(app)
    status(owner.post("/api/staff/backup/restore", data={"backup":form_file(archive.read_bytes(), "fleet.zip")}))
    assert artwork(app) == updated
    assert anonymous.get("/api/fleet/B738F/photo").data == photo
    with closing(app.db()) as con:
        rows = con.execute("SELECT action,actor,batch FROM fleet_profile_artwork_audit ORDER BY id").fetchall()
        assert [row["action"] for row in rows] == ["upload"] * 4 + ["bulk"]
        assert len({row["batch"] for row in rows}) == 1
        assert all(row["actor"] == accounts["manager"] for row in rows)

    if os.name == "posix" and shutil.which("flock"):
        nightly = scratch / "nightly"
        subprocess.run(["bash", str(ROOT / "deploy/backup.sh")], env=dict(os.environ, PAC_BACKUP_DIR=str(nightly)),
                       cwd=ROOT, check=True, timeout=30)
        extracted = scratch / "nightly-restored"
        with open_tar(next(nightly.glob("*.tar.gz"))) as tar:
            assert set(name for name in tar.getnames() if name.startswith("fleet_artwork/")) == saved
            tar.extractall(extracted, filter="data")
        next(extracted.glob("pac-logbook-*.db")).rename(extracted / "logbook.db")
        recovery_check(app, extracted, "B738F", recorded["master"], recorded["revision"])

    offline = scratch / "recovery.zip"
    recovery.capture(app.DATA, offline)
    recovered = scratch / "offline-restored"
    recovery.restore(offline, recovered)
    recovery_check(app, recovered, "B738F", recorded["master"], recorded["revision"])

    # Exercise the standalone updater against an external PAC_DATA_DIR and
    # ensure a package's data paths cannot replace this release's custom files.
    update_root = scratch / "standalone"
    update_root.mkdir()
    update_package = scratch / "update.zip"
    with ZipFile(update_package, "w") as output:
        output.writestr("pac-acars/app.py", "# Updated app")
        output.writestr("pac-acars/acars_client/client.py", "# Updated client")
        output.writestr("pac-acars/" + sorted(saved)[0].replace("fleet_artwork/", "data/fleet_artwork/", 1), "package bytes")
    with patch.multiple(update, ROOT=update_root, DATA=recovered), patch.object(update, "website_running", return_value=False), \
            patch.object(sys, "argv", ["update.py", str(update_package)]):
        assert update.main() == 0
    assert (update_root / "app.py").is_file() and not (update_root / "data").exists()
    pre_update = next((recovered / "backups").glob("*-before-update"))
    assert len(list((pre_update / "fleet_artwork").glob("*/*"))) >= 12
    recovery_check(app, recovered, "B738F", recorded["master"], recorded["revision"])
    assert all(sha256(anonymous.get(entry["master"]).data).hexdigest() == entry["revision"] for entry in initial.values())
    print("ok packaged defaults, scope, exact pixels, matching, concurrency, fallback, full recovery and standalone updates")


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="pac-fleet-art-") as temporary:
        scratch = Path(temporary)
        data = scratch / "data"
        data.mkdir()
        shutil.copy2(ROOT / "data/runways.json", data)
        os.environ.update(PAC_DATA_DIR=str(data), PAC_STAGING="1")
        import app

        exercise(app, scratch)
