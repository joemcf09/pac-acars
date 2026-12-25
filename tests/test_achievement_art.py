"""Exercise shared media and scope boundaries on disposable PAC data."""
from contextlib import closing
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-achievement-art-") as data:
        shutil.copy2(ROOT / "data/runways.json", Path(data) / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import cargo_experience
import company
import shop_art
import staff_roles
import va

PASSWORD = "Synthetic-Artwork-Lifecycle-2026"
owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
now = time.time()
with closing(A.db()) as con, con:
    for i in range(2, 7):
        con.execute("INSERT INTO pilots(id,name,status,checkride) VALUES(?,?,'Active','Passed')",
                    (f"PAC{i:04}", f"Synthetic Artwork {i}"))
    company.assign(con, "PAC0002", "staff_observer")
    campaign_role = staff_roles.role_change(con, "PAC0001", {"operation": "create", "title": "Campaign art",
        "grants": ["cargo.campaigns.manage"]})["role_id"]
    relief_role = staff_roles.role_change(con, "PAC0001", {"operation": "create", "title": "Relief art",
        "grants": ["cargo.relief.manage"]})["role_id"]
    company.assign(con, "PAC0003", campaign_role)
    company.assign(con, "PAC0004", relief_role)
    for state, launch in [("draft", None), ("draft", now + 365 * 86400), ("published", None), ("archived", None)]:
        con.execute("""INSERT INTO cargo_campaigns
            (title,description,starts,ends,target_lbs,destinations,state,created_at,created_by,launch_at,archived_at)
            VALUES('Synthetic cargo campaign','Simulated freight',?,?,100,'["KSEA"]',?,?,'PAC0001',?,?)""",
                    (now - 86400, now + 3600, state, now, launch, now - 100 if state == "archived" else None))
    for key, state, mission in (("FL-test-1", "draft", None), ("FL-test-2", "closed", "PAC9876")):
        con.execute("INSERT INTO relief_drafts VALUES(?,?,?, ?,?,NULL,?)",
                    (key, '{"label":"Synthetic supply mission"}', state, now, now, mission))
    tour = con.execute("SELECT id FROM operational_programme WHERE kind='tour' ORDER BY id").fetchone()[0]
    con.execute("""INSERT INTO operational_programme_revision
        SELECT ?,max(revision)+1,'draft',0,'{"name":"Synthetic private title"}','PAC0001',?
        FROM operational_programme_revision WHERE programme_id=?""", (tour, now, tour))
    con.execute("""INSERT INTO operational_programme(id,kind,created,created_by,reserved_series)
        VALUES('synthetic_draft_tour','tour',?,'PAC0001',9990)""", (now,))
    con.execute("""INSERT INTO operational_programme_revision VALUES(
        'synthetic_draft_tour',1,'draft',0,'{"name":"Synthetic tour"}','PAC0001',?)""", (now,))
    con.executemany("""INSERT INTO pireps(pilot_id,filed_at,category,payload_lbs,dep,arr,status,review_status,demo,block_min,aircraft,registration,score,grade)
                    VALUES('PAC0005',?,'Medical',500,'KCVG','KSEA','Delivered','Accepted',0,60,'B738F','N-TEST',90,'A')""",
                    [(now - 200 - n,) for n in range(10)])
for i in range(2, 7):
    auth._set_password(f"PAC{i:04}", PASSWORD)


def signin(number):
    client = A.app.test_client()
    assert client.post("/api/auth/login", json={"pilot_id": f"PAC{number:04}", "password": PASSWORD}).status_code == 200
    return client


def image(color):
    out = BytesIO()
    Image.new("RGBA", (102, 108), color).save(out, "PNG")
    out.seek(0)
    return out


def art(client, path):
    response = client.get(path)
    assert response.status_code == 200, (path, response.status_code)
    assert response.headers["Cache-Control"] == "private, no-store"
    return response.json


def command(client, path, meta, action, content=None, headers=None, extra=None):
    fields = {"action": action, "revision": meta["revision"] or "", **(extra or {})}
    if content is not None:
        fields["image"] = (content, "test-image.png")
    return client.post(path, data=fields, content_type="multipart/form-data",
                       headers=headers if headers is not None else {"X-Artwork-Confirmation": meta["confirmation"]})


def snapshot():
    with closing(A.db()) as con:
        return {table: [tuple(r) for r in con.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                for table in ("cargo_campaigns", "cargo_campaign_wrapups", "relief_drafts",
                              "operational_programme", "operational_programme_revision", "pireps", "wallet")}


states = snapshot()
campaign, relief, tour_path = "/api/staff/cargo-campaign-art/3", "/api/staff/relief-art/FL-test-2", f"/api/staff/programme-art/{tour}"
observer, cargo_staff, relief_staff, pilot = [signin(i) for i in (2, 3, 4, 5)]
assert b"Synthetic private title" in owner.get(tour_path + "/generated").data
published_tour = pilot.get(f"/media/achievement/tour/{tour}/current")
assert published_tour.mimetype == "image/svg+xml" and b"Synthetic private title" not in published_tour.data
for path in (campaign, relief, tour_path):
    assert art(observer, path)["can_manage"] is False
    assert art(observer, path)["confirmation"] is None
    assert observer.post(path, data={}).status_code == 403
    assert pilot.get(path).status_code == 403
    assert pilot.get(path + "/generated").status_code == 403
assert cargo_staff.get(relief).status_code == 403 and relief_staff.get(campaign).status_code == 403
assert cargo_staff.get(tour_path).status_code == 403 and relief_staff.get(tour_path).status_code == 403
assert owner.get("/api/staff/cargo-campaign-art/%2e%2e").status_code == 404

paths = [("/api/staff/cargo-campaign-art/1", "campaign", "1", False, cargo_staff),
         ("/api/staff/cargo-campaign-art/2", "campaign", "2", False, cargo_staff),
         (campaign, "campaign", "3", True, cargo_staff),
         ("/api/staff/cargo-campaign-art/4", "campaign", "4", True, cargo_staff),
         ("/api/staff/relief-art/FL-test-1", "relief", "FL-test-1", False, relief_staff),
         (relief, "relief", "FL-test-2", True, relief_staff),
         ("/api/staff/relief-art/badge:relief_10", "relief", "badge:relief_10", True, relief_staff),
         (tour_path, "tour", tour, True, owner),
         ("/api/staff/programme-art/synthetic_draft_tour", "tour", "synthetic_draft_tour", False, owner),
         ("/api/staff/programme-art/badge:rotation", "tour", "badge:rotation", True, owner),
         ("/api/staff/programme-art/badge:rotations_5", "tour", "badge:rotations_5", True, owner)]

for path, kind, key, published, editor in paths:
    base = art(editor, path)
    assert base["source"] == "Generated"
    svg = editor.get(base["generated"] + "?download=1")
    assert svg.status_code == 200 and svg.mimetype == "image/svg+xml" and "attachment" in svg.headers["Content-Disposition"]
    assert command(editor, path, base, "upload", image("blue"), headers={}).status_code == 403
    assert command(editor, path, base, "upload", BytesIO(b"<html>synthetic rejection</html>")).status_code == 400
    assert command(editor, path, base, "upload", image("blue"), extra={"reward_cash": 9000}).status_code == 400
    changed = command(editor, path, base, "upload", image((20, 60, 120, 120)))
    assert changed.status_code == 200, (path, changed.json)
    first = changed.json
    url = f"/media/achievement/{kind}/{key}/{first['revision']}"
    assert A.app.test_client().get(url).status_code == (200 if published else 404)
    effective_url = f"/media/achievement/{kind}/{key}/current"
    assert A.app.test_client().get(effective_url).status_code == (200 if published else 404)
    assert editor.get(first["current"]).data == editor.get(first["custom"]).data
    assert editor.get(first["custom"]).mimetype == "image/webp"
    assert editor.get(first["generated"]).data == svg.data
    assert command(editor, path, base, "restore").status_code == 409
    second = command(editor, path, first, "upload", image("green")).json
    assert second["revision"] != first["revision"]
    assert editor.get(first["custom"]).status_code == 200
    restored = command(editor, path, second, "restore")
    assert restored.status_code == 200 and restored.json["source"] == "Generated"
    assert editor.get(restored.json["current"]).data == svg.data

meta = command(cargo_staff, campaign, art(cargo_staff, campaign), "upload", image("gold")).json
assert command(cargo_staff, campaign, meta, "upload", BytesIO(b"a" * (shop_art.MAX_BYTES + 1))).status_code in (400, 413)
assert art(cargo_staff, campaign)["revision"] == meta["revision"]
with closing(A.db()) as con:
    award = next(x for x in cargo_experience.awards(con, "PAC0005") if x["id"] == 3)
    assert award["custom_patch"].endswith(meta["revision"])
    assert award["artwork"] == "/media/achievement/campaign/3/current"
stored = A.DATA / shop_art.DIRECTORY / shop_art.filename(meta["revision"], "medium")
stored.write_bytes(b"unreadable derivative")
response = A.app.test_client().get(award["custom_patch"])
assert response.mimetype == "image/svg+xml"
assert A.app.test_client().get(award["artwork"]).data == response.data
assert art(cargo_staff, campaign)["source"] == "Generated"
command(cargo_staff, campaign, meta, "upload", image("gold"))
assert stored.read_bytes() != b"unreadable derivative"
relief_badge = "/api/staff/relief-art/badge:relief_10"
saved = command(relief_staff, relief_badge, art(relief_staff, relief_badge), "upload", image("red")).json
earned_url = next(b for b in va.badges("PAC0005", include_art=True) if b["id"] == "relief_10")["artwork"]
assert A.app.test_client().get(earned_url).data == relief_staff.get(saved["custom"]).data
profile = pilot.get("/api/pilots/PAC0005")
assert profile.status_code == 200, profile.json
assert next(b for b in profile.json["awards"] if b["id"] == "relief_10")["artwork"] == earned_url
assert A.app.test_client().get(va.badge_artwork({"rotation"})["rotation"]).mimetype == "image/svg+xml"
assert snapshot() == states

# Archived campaigns retain legacy artwork, including when the custom derivative goes missing.
archive_path = "/api/staff/cargo-campaign-art/4"
legacy = "/static/patches/valentine-bloom.png"
with closing(A.db()) as con, con:
    con.execute("UPDATE cargo_campaigns SET patch=? WHERE id=4", (legacy,))
original = art(cargo_staff, archive_path)
assert original["source"] == "Existing artwork"
assert cargo_staff.get(original["current"]).location == legacy
active = command(cargo_staff, archive_path, original, "upload", image("plum")).json
current_url = "/media/achievement/campaign/4/current"
assert pilot.get(current_url).mimetype == "image/webp"
assert cargo_staff.post("/api/staff/cargo-campaigns/4", json={
    "action": "extras", "patch": "", "reward_cash": 44, "baseline_lbs": 12}).status_code == 200
assert pilot.get(current_url).data == cargo_staff.get(active["current"]).data
missing = A.DATA / shop_art.DIRECTORY / shop_art.filename(active["revision"], "medium")
missing.unlink()
assert pilot.get(current_url).location == legacy
assert art(cargo_staff, archive_path)["source"] == "Existing artwork"
restored = command(cargo_staff, archive_path, active, "restore").json
assert restored["source"] == "Existing artwork"
assert pilot.get(current_url).location == legacy
with closing(A.db()) as con, con:
    con.execute("UPDATE cargo_campaigns SET patch='/static/patches/synthetic-absent.png' WHERE id=4")
assert art(cargo_staff, archive_path)["source"] == "Generated"
assert pilot.get(current_url).mimetype == "image/svg+xml"
backup = owner.get("/api/staff/backup/download")
assert backup.status_code == 200
with ZipFile(BytesIO(backup.data)) as export:
    assert f"{shop_art.DIRECTORY}/{shop_art.filename(meta['revision'], 'master')}" in export.namelist()
    assert f"{shop_art.DIRECTORY}/{shop_art.filename(saved['revision'], 'master')}" in export.namelist()
with closing(A.db()) as con, con:
    con.execute("UPDATE shop_asset SET created=0")
    shop_art.collect(con, A.DATA / shop_art.DIRECTORY, now)
    assert con.execute("SELECT 1 FROM shop_asset WHERE id=?", (meta["revision"],)).fetchone()
    assert con.execute("SELECT 1 FROM staff_role_audit WHERE action='achievement_artwork_upload'").fetchone()
subprocess.run([sys.executable, "-c",
                "import app; assert app.app.test_client().get(" + repr(award["custom_patch"]) + ").mimetype == 'image/webp'"],
               check=True, cwd=ROOT)
print("ok  Shared achievement artwork across campaign, relief, tours and rotation badge workflows")
