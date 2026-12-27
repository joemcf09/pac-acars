"""Relief recognition through booking, ACARS filing, PIREP review and backup restore."""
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
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-relief-recognition-") as data:
        shutil.copy2(ROOT / "data/runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

import app as A
import auth
import relief
import shop_art
import va
from flightgen import fly
from tracker import FlightRecorder

PASSWORD = "Synthetic-Relief-Test-2026"
FIRST, SECOND, DISABLED, LEGACY = ("gdacs:FL:1001", "gdacs:EQ:1001", "gdacs:FL:1002", "gdacs:FL:1003")
NOW = time.time()
CHECKS = {check: True for check in relief.CHECKS}


def draft(con, event, title, status="draft", mission_id=None):
    info = {"title": title, "label": title, "country": "United States", "start": NOW - 3600,
            "type_name": "Flood", "alert": "Red", "severity": "", "depot_city": "Cincinnati", "dest_city": "Charlotte",
            "origin": "KCVG", "destination": "KCLT", "aircraft": "B738F", "aircraft_options": ["B738F"],
            "distance_nm": 300, "payload_kg": 12000,
            "report_url": "https://www.gdacs.org/", "help": [["ReliefWeb", "https://reliefweb.int/"]],
            "cargo": [{"item": "Water purification units", "pieces": "12", "kg": 12000, "code": "HEA"}]}
    con.execute("INSERT INTO relief_drafts (id,data,status,created,updated,mission_id) VALUES(?,?,?,?,?,?)",
                (event, json.dumps(info), status, NOW, NOW, mission_id))


def pilot(pilot_id):
    auth._set_password(pilot_id, PASSWORD)
    client = A.app.test_client()
    assert client.post("/api/auth/login", json={"pilot_id": pilot_id, "password": PASSWORD}).status_code == 200
    return client


def publish(event):
    response = owner.post(f"/api/staff/relief/{event}/post", json={"checks": CHECKS})
    assert response.status_code == 200, response.json
    return response.json["mission"]


def book(client, mission):
    response = client.post("/api/booking", json={"mission_id": mission["id"], "aircraft": "B738F", "zone_ack": True})
    assert response.status_code == 200, response.json
    return response.json


def file(client, pilot_id, booking, *, source="SimConnect", review=None, status=None):
    recorder = FlightRecorder(booking)
    for sample in fly("KCVG", runways["KCVG"][0][0], "KCLT", runways["KCLT"][0][0]):
        recorder.update(sample)
    A.SESSIONS[pilot_id] = dict(A.SESSION_BLANK, recorder=recorder, source_name=source)

    def verdict(*args):
        p = enrich(*args)
        if review:
            p["review_status"] = review
        if status:
            p["status"] = status
        return p

    with patch.object(va, "enrich_pirep", verdict):
        response = client.post("/api/pirep", json={})
    assert response.status_code == 200, response.json
    return response.json


def awards(client, pilot_id):
    response = client.get(f"/api/pilots/{pilot_id}")
    assert response.status_code == 200, response.json
    return {row["id"]: row for row in response.json["awards"] if row.get("kind") == "relief"}


def review(report, action):
    response = owner.post(f"/api/staff/reviews/{report['id']}", json={"action": action, "note": "Synthetic review"})
    assert response.status_code == 200, response.json


def image(fmt, color):
    data = BytesIO()
    Image.new("RGB", (100, 100), color).save(data, fmt)
    data.seek(0)
    return data


def upload(client, event, extension, data, *, confirm=True):
    url = f"/api/staff/relief-art/{event}"
    meta = owner.get(url).json
    headers = {"X-Artwork-Confirmation": meta["confirmation"]} if confirm else {}
    return client.post(url, headers=headers, data={"action": "upload", "revision": meta["revision"] or "",
                                                    "image": (data, f"art.{extension}")})


owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
assert owner.post("/api/settings", json={
    "enforce_airframes": False, "enforce_ranks": False, "enforce_pilot_location": False,
    "require_type_ratings": False, "require_release_signature": False, "allow_ground_reposition": False,
}).status_code == 200
with closing(A.db()) as con, con:
    for index in (2, 3, 4):
        con.execute("INSERT INTO pilots(id,name,status,checkride) VALUES(?,?,'Active','Passed')",
                    (f"PAC{index:04}", f"Synthetic Pilot {index}"))
    for event, title in [(FIRST, "Synthetic First Flood"), (SECOND, "Synthetic Separate Earthquake"),
                         (DISABLED, "Synthetic Opt-Out Flood")]:
        draft(con, event, title)
    con.execute("INSERT OR REPLACE INTO relief_meta VALUES('fetched',?)", (str(NOW),))
    con.executemany("""INSERT INTO pireps (pilot_id,filed_at,category,review_status,status,demo,arr,planned_arr,detail,aircraft)
        VALUES ('PAC0001',?,?, 'Accepted','Delivered',0,'KCLT','KCLT','{}','B738F')""",
                    [(NOW - i * 10, "Medical" if i < 10 else "Urgent") for i in range(1, 11)])
expected_legacy_credit = 9

second_pilot = pilot("PAC0002")
third_pilot = pilot("PAC0003")
fourth_pilot = pilot("PAC0004")
enrich = va.enrich_pirep
runways = A.analysis.runways(ROOT / "data")

assert second_pilot.post(f"/api/staff/relief/{FIRST}/post", json={"checks": CHECKS}).status_code in (401, 403)
assert upload(second_pilot, FIRST, "png", image("PNG", "blue")).status_code == 403
assert upload(owner, FIRST, "png", image("PNG", "blue"), confirm=False).status_code == 403
assert upload(owner, FIRST, "png", BytesIO(b"Invalid image")).status_code == 400
art = upload(owner, FIRST, "webp", image("WEBP", "blue"))
assert art.status_code == 200, art.json
first_asset = art.json["revision"]
first_url = f"/media/achievement/relief/{FIRST}/current"
assert owner.get(first_url).status_code == 404

first = publish(FIRST)
assert next(b for b in va.badges("PAC0001") if b["id"] == "relief_10")["value"] == expected_legacy_credit
lead = book(owner, first)
wing = book(second_pilot, first)
cancelled = book(third_pilot, first)
assert third_pilot.delete("/api/booking", json={"requested_at": cancelled["requested_at"]}).status_code == 200
# A cancelled booking and an unrelated report with the same route/number cannot qualify.
with closing(A.db()) as con, con:
    con.execute("""INSERT INTO pireps(pilot_id,filed_at,booking_key,mission_id,flight_number,category,source,
        status,review_status,demo,arr,planned_arr,detail,aircraft) VALUES('PAC0003',?,?,?,?, 'Urgent','SimConnect',
        'Delivered','Accepted',0,'KCLT','KCLT','{}','B738F')""",
        (NOW, str(cancelled["requested_at"]), first["id"], first["id"]))

lead_report = file(owner, "PAC0001", lead)
first_id = relief.PATCH_PREFIX + FIRST
first_award = awards(owner, "PAC0001")[first_id]
assert first_award["flights"] == 1 and first_award["cargo_lbs"] == lead_report["payload_lbs"] > 0
assert first_award["region"] == "United States" and first_award["operation_date"] == NOW - 3600
assert next(b for b in va.badges("PAC0001") if b["id"] == "relief_10")["earned"]
wing_report = file(second_pilot, "PAC0002", wing, review="Pending")
assert awards(second_pilot, "PAC0002") == {}
assert second_pilot.post("/api/shop/featured-patches", json={"items": [first_id]}).status_code == 400
review(wing_report, "accept")
assert awards(second_pilot, "PAC0002")[first_id]["flights"] == 1
another = file(owner, "PAC0001", book(owner, first))
combined = awards(owner, "PAC0001")
assert set(combined) == {first_id} and combined[first_id]["flights"] == 2
assert combined[first_id]["first_earned"] == first_award["first_earned"]
assert combined[first_id]["cargo_lbs"] == lead_report["payload_lbs"] + another["payload_lbs"]
review(another, "reject")
assert awards(owner, "PAC0001")[first_id]["flights"] == 1
review(another, "accept")
review(another, "accept")
assert awards(owner, "PAC0001")[first_id]["first_earned"] == first_award["first_earned"]
assert owner.delete(f"/api/logbook/{another['id']}").status_code == 200
assert awards(owner, "PAC0001")[first_id]["flights"] == 1
with closing(A.db()) as con, con:
    con.execute("UPDATE pireps SET status='Failed',payload_lbs=200 WHERE id=?", (lead_report["id"],))
assert awards(owner, "PAC0001") == {}
with closing(A.db()) as con, con:
    con.execute("UPDATE pireps SET status='Delivered' WHERE id=?", (lead_report["id"],))
assert awards(owner, "PAC0001")[first_id]["cargo_lbs"] == 200

for source, review_status, status in [("Otto", "Accepted", "Delivered"), ("Demo", "Accepted", "Delivered"),
                                      ("SimConnect", "Rejected", "Delivered"), ("SimConnect", "Accepted", "Failed"),
                                      ("SimConnect", "Accepted", "Diverted")]:
    file(third_pilot, "PAC0003", book(third_pilot, first), source=source, review=review_status, status=status)
    assert awards(third_pilot, "PAC0003") == {}

# Reuse the same PAC number for a different disaster, including the same upstream event number with a different GDACS type.
with closing(A.db()) as con, con:
    con.execute("UPDATE urgent SET status='expired',created=? WHERE id=?", (NOW - 10 * 86400, first["id"]))
second = publish(SECOND)
assert second["id"] == first["id"]
assert owner.post(f"/api/staff/relief/{FIRST}/close").status_code == 200
held = book(owner, second)
file(owner, "PAC0001", held)
second_id = relief.PATCH_PREFIX + SECOND
assert set(awards(owner, "PAC0001")) == {first_id, second_id}
second_url = f"/media/achievement/relief/{SECOND}/current"
assert owner.get(second_url).mimetype == "image/svg+xml"
assert owner.get(second_url).data != owner.get(first_url.replace("/current", "/generated")).data
assert owner.post(f"/api/staff/relief/{DISABLED}/edit", json={"recognition_enabled": False}).status_code == 200
disabled = publish(DISABLED)
assert owner.post(f"/api/staff/relief/{DISABLED}/edit", json={"recognition_enabled": True}).status_code == 400
file(fourth_pilot, "PAC0004", book(fourth_pilot, disabled))
assert awards(fourth_pilot, "PAC0004") == {}
assert next(b for b in va.badges("PAC0004") if b["id"] == "relief_10")["value"] == 1

# Only the exact persistent booking proves an interrupted historical PIREP belonged to an older event.
with closing(A.db()) as con, con:
    draft(con, LEGACY, "Synthetic Archived Flood", "archived", first["id"])
    old = dict(mission=dict(first, relief={**first["relief"], "draft": LEGACY}),
               flight_number=first["id"], aircraft="B738F", requested_at=NOW - 70.1234567)
    A.persist_booking(con, old, "PAC0004")
    con.executemany("""INSERT INTO pireps(pilot_id,filed_at,booking_key,mission_id,flight_number,category,source,
        status,review_status,demo,arr,planned_arr,detail,payload_lbs,aircraft) VALUES('PAC0004',?,?,?,?, 'Urgent','SimConnect',
        'Delivered','Accepted',0,'KCLT','KCLT','{}',500,'B738F')""",
        [(NOW, str(old["requested_at"]), first["id"], first["id"]), (NOW - 1, None, first["id"], first["id"])])
    relief.migrate_recognition(con)
    relief.migrate_recognition(con)
    assert con.execute("SELECT COUNT(*) FROM relief_patch_earned WHERE event_id=?", (LEGACY,)).fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM pireps WHERE relief_event_id=?", (LEGACY,)).fetchone()[0] == 1
    assert A.remove_booking(con, "PAC0004", old) is None
assert awards(fourth_pilot, "PAC0004")[relief.PATCH_PREFIX + LEGACY]["flights"] == 1

stats = {d["id"]: d["participation"] for d in owner.get("/api/staff/relief").json["drafts"]}
assert stats[FIRST] == dict(id=FIRST, recognition_enabled=1, pilots=2, flights=2,
                            cargo_lbs=200 + wing_report["payload_lbs"], patches=2)
assert stats[DISABLED]["pilots"] == stats[DISABLED]["flights"] == 1 and stats[DISABLED]["patches"] == 0
assert owner.post("/api/shop/featured-patches", json={"items": [first_id, second_id]}).status_code == 200
assert [p["id"] for p in owner.get("/api/profile").json["profile"]["flair"]["patches"]] == [first_id, second_id]
assert all(p["id"] != first_id for p in owner.get("/api/shop").json["patches"])

old_bytes = owner.get(first_url).data
replacement = upload(owner, FIRST, "jpg", image("JPEG", "red"))
assert replacement.status_code == 200, replacement.json
replacement_bytes = owner.get(first_url).data
assert replacement_bytes != old_bytes
png = upload(owner, FIRST, "png", image("PNG", "green"))
assert png.status_code == 200, png.json
png_bytes = owner.get(first_url).data
assert png_bytes not in (replacement_bytes, old_bytes)
with closing(A.db()) as con, con:
    con.execute("UPDATE shop_asset SET created=0")
    shop_art.collect(con, A.DATA / shop_art.DIRECTORY, NOW)
    assert con.execute("SELECT COUNT(*) FROM staff_role_audit WHERE action='achievement_artwork_upload' AND role_id=?",
                       ("relief:" + FIRST,)).fetchone()[0] == 3
    con.execute("UPDATE relief_drafts SET status='archived' WHERE id=?", (FIRST,))
assert owner.get(first_url.replace("/current", "/" + first_asset)).data == old_bytes

backup = owner.get("/api/staff/backup/download")
assert backup.status_code == 200, backup.json
with ZipFile(BytesIO(backup.data)) as archive:
    assert f"{shop_art.DIRECTORY}/{shop_art.filename(first_asset, 'master')}" in archive.namelist()
medium = A.DATA / shop_art.DIRECTORY / shop_art.filename(png.json["revision"], "medium")
medium.unlink()
assert owner.get(first_url).mimetype == "image/svg+xml"
assert owner.delete(f"/api/logbook/{lead_report['id']}").status_code == 200
assert first_id not in awards(owner, "PAC0001")
assert [p["id"] for p in owner.get("/api/profile").json["profile"]["flair"]["patches"]] == [second_id]
restored = owner.post("/api/staff/backup/restore", data={"backup": (BytesIO(backup.data), "relief.zip")})
assert restored.status_code == 200, restored.json
assert awards(owner, "PAC0001")[first_id]["first_earned"] == first_award["first_earned"]
assert owner.get(first_url).data == png_bytes
assert owner.get(first_url.replace("/current", "/" + first_asset)).data == old_bytes

# Manual credit requires Staff to complete the exact held booking, with a departure after it was booked.
with closing(A.db()) as con, con:
    tail = con.execute("SELECT reg FROM airframes WHERE type='B738F' LIMIT 1").fetchone()[0]
    con.execute("UPDATE airframes SET location='KCVG',status='Booked' WHERE reg=?", (tail,))
    manual_booking = dict(mission=second, aircraft="B738F", flight_number=second["id"], airframe=tail, requested_at=NOW - 10800)
    manual_booking["dispatch"] = A.build_dispatch_with_transfers(manual_booking, [], captain="Synthetic Pilot 4")
    A.persist_booking(con, manual_booking, "PAC0004")
manual = fourth_pilot.post("/api/manual-pireps", json={
    "flight": second["id"], "aircraft": "B738F", "tail": tail, "dep": "KCVG", "arr": "KCLT",
    "departed": time.strftime("%Y-%m-%dT%H:%M", time.gmtime(NOW - 7200)), "minutes": 60,
    "reason": "Synthetic evidence for an ACARS outage.",
})
assert manual.status_code == 201, manual.json
assert second_id not in awards(fourth_pilot, "PAC0004")
accepted = owner.post(f"/api/staff/reviews/{manual.json['id']}", json={
    "action": "accept", "note": "Verified the departure and delivery.", "complete_flight": True,
})
assert accepted.status_code == 200, accepted.json
assert awards(fourth_pilot, "PAC0004")[second_id]["cargo_lbs"] > 0
assert fourth_pilot.get("/api/profile").status_code == 200
print("ok  Event awards, PIREP reconciliation, historical provenance, shared artwork and backup restore")
