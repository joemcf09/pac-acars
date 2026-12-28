"""Commercial administration, migration and unified SOC regression scenarios."""
from contextlib import closing
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__" and len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-acmi-04a-") as data:
        shutil.copy2(ROOT / "data/runways.json", data)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=data, PAC_STAGING="1")).returncode)
sys.path.insert(0, str(ROOT))

from PIL import Image
import legacy_partner
from test_acmi_operations import (
    A, END, FIXED, SCHED, WEEK, approve, awarded, blocks, csrf, expect,
    inspect, number, post, proposal, schedule, settings, staff_users, stamp,
)
from test_acmi_admin import URL
from test_acmi_schema import rejected
from flightgen import fly
from tracker import FlightRecorder
import analysis


def image(size, color):
    stream = BytesIO()
    Image.new("RGBA", size, color).save(stream, "PNG")
    stream.seek(0)
    return stream


def customer_branding(owner, observer, pilot):
    command = dict(code="SYN-DHL", name="DHL Express (synthetic)", active=True, branding="DHL Synthetic",
                   number_namespace="PAC", number_start=301)

    def upload(client, body, file):
        return client.post(URL + "/customers", headers=csrf(owner if client is observer else client),
                           data={"customer": json.dumps(body), "logo": (file, "logo.png")})

    first = expect(upload(owner, command, image((400, 100), "red")))["customer"]
    assert first["logo_url"]
    asset = owner.get(first["logo_url"])
    assert asset.status_code == 200 and Image.open(BytesIO(asset.data)).size == (192, 48)
    assert observer.get(first["logo_url"]).status_code == 200
    assert pilot.get(first["logo_url"]).status_code == 403
    edit = dict(command, id=first["id"], revision=first["revision"])
    expect(upload(observer, edit, image((100, 100), "blue")), 403)
    expect(upload(owner, edit, BytesIO(b"invalid image")), 400)
    second = expect(upload(owner, edit, image((100, 100), "blue")))["customer"]
    assert second["id"] == first["id"] and second["branding"] == first["branding"]
    assert second["logo_url"] != first["logo_url"] and owner.get(first["logo_url"]).status_code == 404
    cleared = post(owner, "/customers", dict(edit, revision=second["revision"], remove_logo=True))["customer"]
    assert cleared["logo_url"] is None and cleared["number_start"] == 301
    return cleared["id"]


def legacy_upgrade(owner):
    now = time.time()
    offer = dict(A.ROUTES["PAC1022"], id="FDX4321", job=True, job_kind="contract", contract=True,
                 contract_bonus=600, contract_rate_mult=1.5, expires=now + 86400,
                 operator={"key":"fedex", "name":"FedEx Express", "code":"FDX", "callsign":"FedEx"})
    booked = dict(offer, id="FDX4322")
    booking = dict(mission=booked, aircraft="B733F", flight_number=booked["id"], requested_at=now,
                   partner_reg="N123TEST", airframe=None)
    with closing(A.db()) as con, con:
        con.execute("DROP TRIGGER legacy_partner_no_offer")
        con.execute("DROP TRIGGER legacy_partner_no_reopen")
        con.execute("DROP TRIGGER legacy_partner_withdraw")
        con.executemany("INSERT INTO jobs VALUES (?,?,?,?,?,?,?)", [
            (offer["id"], "2026-01-01", "contract", json.dumps(offer), "open", None, now),
            (booked["id"], "2026-01-01", "contract", json.dumps(booked), "booked", "PAC0001", now),
        ])
        con.execute("INSERT INTO bookings VALUES (?,?,?)", ("PAC0001", json.dumps(booking), now))
        con.execute("""INSERT INTO pireps(pilot_id,mission_id,flight_number,category,review_status,points,filed_at)
                       VALUES ('PAC0001','FDX1111','FDX1111','Contract','Accepted',123,?)""", (now - 100,))
        prior = tuple(con.execute("SELECT * FROM pireps WHERE mission_id='FDX1111'").fetchone())
        ledgers = {table: [tuple(r) for r in con.execute(f"SELECT * FROM {table}")] for table in ("wallet", "company_ledger")}
    with closing(A.db()) as con:
        with patch.object(A, "_hoppie_inbox_init", side_effect=RuntimeError("Injected failure after withdrawal")):
            with rejected(RuntimeError):
                A.prepare_database(con)
        assert con.execute("SELECT status FROM jobs WHERE id=?", (offer["id"],)).fetchone()[0] == "open"
        assert con.execute("SELECT count(*) FROM legacy_partner_withdrawal").fetchone()[0] == 0
        A.prepare_database(con)
        A.prepare_database(con)
        assert [tuple(r) for r in con.execute("SELECT offer_id,previous_status FROM legacy_partner_withdrawal")] == [(offer["id"], "open")]
        assert con.execute("SELECT status FROM jobs WHERE id=?", (booked["id"],)).fetchone()[0] == "booked"
        assert tuple(con.execute("SELECT * FROM pireps WHERE mission_id='FDX1111'").fetchone()) == prior
        for table, before in ledgers.items():
            assert [tuple(r) for r in con.execute(f"SELECT * FROM {table}")] == before
        with closing(sqlite3.connect(":memory:")) as restored:
            con.backup(restored)
            restored.row_factory = sqlite3.Row
            A.prepare_database(restored)
            assert restored.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert restored.execute("SELECT count(*) FROM legacy_partner_withdrawal").fetchone()[0] == 1
    assert A.load_booking("PAC0001")["partner_reg"] == "N123TEST"
    expect(owner.delete("/api/booking"))
    denied = expect(owner.post("/api/booking", json={"mission_id": offer["id"], "aircraft": "B733F"}), 400)
    assert denied["error"] == legacy_partner.RETIRED
    assert not any(r.get("contract") for r in expect(owner.get("/api/jobs")))
    with closing(A.db()) as con, con:
        assert con.execute("SELECT status FROM jobs WHERE id=?", (booked["id"],)).fetchone()[0] == "retired"
        with rejected(sqlite3.IntegrityError):
            con.execute("UPDATE jobs SET status='booked' WHERE id=?", (offer["id"],))


def complete_legacy(owner):
    now = time.time()
    mission = dict(A.ROUTES["PAC1022"], id="FDX4323", job=True, job_kind="contract", contract=True,
                   category="Contract", contract_bonus=600, contract_rate_mult=1.5,
                   operator={"key":"fedex", "name":"FedEx Express", "code":"FDX", "callsign":"FedEx"})
    booking = dict(mission=mission, ofp=None, aircraft="B733F", flight_number=mission["id"],
                   requested_at=now, partner_reg="N123TEST", airframe=None)
    with closing(A.db()) as con, con:
        con.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?)",
                    (mission["id"], "2026-01-01", "contract", json.dumps(mission), "booked", "PAC0001", now))
        con.execute("INSERT INTO bookings VALUES (?,?,?)", ("PAC0001", json.dumps(booking), now))
    recorder = FlightRecorder(booking)
    runways = analysis.runways(ROOT / "data")
    for sample in fly("KCVG", runways["KCVG"][0][0], "KCLT", runways["KCLT"][0][0]):
        recorder.update(sample)
    A.SESSIONS["PAC0001"] = dict(A.SESSION_BLANK, recorder=recorder)
    filed = expect(owner.post("/api/pirep", json={}))
    with closing(A.db()) as con:
        row = con.execute("SELECT review_status,points,registration FROM pireps WHERE id=?", (filed["id"],)).fetchone()
        assert row["registration"] == "N123TEST"
        assert con.execute("SELECT status FROM jobs WHERE id=?", (mission["id"],)).fetchone()[0] == "completed"
    if row["review_status"] != "Accepted":
        expect(owner.post(f"/api/staff/reviews/{filed['id']}", json={"action":"accept"}))
    expect(owner.post(f"/api/staff/reviews/{filed['id']}", json={"action":"accept"}))
    with closing(A.db()) as con:
        assert con.execute("SELECT count(*) FROM wallet WHERE pirep_id=? AND kind='flight_pay'", (filed["id"],)).fetchone()[0] == 1
        assert con.execute("SELECT amount FROM wallet WHERE pirep_id=? AND kind='contract_bonus'", (filed["id"],)).fetchone()[0] == 600


def scheduling_matrix(owner, customer):
    for default_index, default in enumerate(("basic", "advanced")):
        with closing(A.db()) as con, con:
            con.execute("UPDATE soc_model_policy SET default_model=? WHERE id=1", (default,))
        for kind_index, kind in enumerate(("fixed_timetable", "flexible_frequency", "on_demand")):
            for fleet_index, fleet in enumerate(("dedicated", "shared_fleet")):
                path = awarded(owner, customer, kind, fleet)
                n = 21100 + 100 * default_index + 20 * kind_index + 5 * fleet_index
                blocks(owner, path, namespace="PAC", first=n, last=n+4)
                if kind == "fixed_timetable":
                    draft, _ = schedule(owner, path, customer, "Synthetic Advanced ACMI", numbers_by_day={str(FIXED.weekday()): n})
                    spec = dict(kind=kind, start=FIXED.isoformat(), services=[draft])
                elif kind == "flexible_frequency":
                    draft = basic_draft(owner, path, customer, n)
                    spec = dict(kind=kind, start=WEEK.isoformat(), commitment_id="daily",
                                numbers=[number(n)], services=[draft])
                else:
                    draft, _ = schedule(owner, path, customer, "Synthetic timed call-out", numbers_by_day={str(FIXED.weekday()): n})
                    spec = dict(kind=kind, start=FIXED.isoformat(), route_id="east", services=[draft], **number(n))
                saved = proposal(owner, path, spec, "scenario")
                approve(owner, path, saved)
                row = inspect(owner, path, saved)
                assert row["operational_planning"]["detail"]["approval"]
                assert row["operational_planning"]["detail"]["result"]["revisions"][0]["id"] == draft["id"]
                assert row["coverage"]["published"] == 0 and row["coverage"]["completed"] is None
                assert any(check["state"] == "unavailable" for check in row["readiness"])
                with closing(A.db()) as con, con:
                    con.execute("UPDATE soc_model_policy SET default_model=? WHERE id=1",
                                ("advanced" if default == "basic" else "basic",))
                assert proposal(owner, path, spec, "scenario") == saved
                with closing(A.db()) as con, con:
                    con.execute("UPDATE soc_model_policy SET default_model=? WHERE id=1", (default,))


def basic_draft(owner, path, customer, n):
    header = {"X-Schedule-CSRF": expect(owner.get(SCHED + "/workspace"))["csrf"]}
    terms = dict(name="Synthetic controlled Basic route", scheduling_model="basic", namespace="PAC",
                 customer_ref="acmi:" + customer, contract_id=path.split("/")[-1], numbers={"basic":n},
                 legs=[dict(origin="KCVG", destination="KCLT", block=90, types=["A306F"])])
    draft = expect(owner.post(SCHED + "/drafts", headers=header, json={"terms":terms}), 201)
    denied = expect(owner.post(SCHED + "/publication-preview", headers=header,
                               json=dict(selection=[draft], effective=FIXED.isoformat())), 400)
    assert "Managed ACMI" in denied["error"]
    return draft


def lifecycle_and_numbers(owner, observer, customer):
    path = awarded(owner, customer, "fixed_timetable", "shared_fleet", title="Polar Air Cargo (synthetic)")
    with closing(A.db()) as con, con:
        con.execute("""INSERT INTO soc_number_block(namespace,first,last,parity,reserved,customer,label)
            VALUES ('PAC',301,319,'odd',0,'','Synthetic three-digit policy')""")
    available = post(owner, path + "/numbers", dict(action="validate", operation="suggest", revision=inspect(owner,path)["revision"],
                                                     parity="odd", capacity=3))
    assert available["available"][0] == dict(namespace="PAC", first=301, last=305, parity="odd", capacity=3)
    blocks(owner, path, namespace="PAC", first=301, last=305, parity="odd")
    assert "dynamic" in blocks(owner, path, status=400, namespace="PAC", first=8400, last=8499)["error"]
    linked = basic_draft(owner, path, customer, 301)
    bad = proposal(owner, path, dict(kind="fixed_timetable", start=FIXED.isoformat(), services=[linked]), "basic", status=400)
    assert "Advanced SOC" in bad["error"]

    def change(action, status=200):
        return post(owner, path + "/lifecycle", dict(action=action, revision=inspect(owner,path)["revision"],
                                                     confirmed=True, reason="Synthetic lifecycle review"), status)

    prior = inspect(owner, path)["proposal"]
    change("suspend")
    assert inspect(observer, path)["status"] == "suspended"
    change("resume")
    assert inspect(observer, path)["status"] == "awarded"
    candidate = change("extension")
    next_path = "/contracts/" + candidate["id"]
    assert inspect(owner, next_path)["proposal"]["starts_at"] == stamp(END)
    post(owner, next_path + "/award", dict(revision=candidate["revision"], confirmed=True, reason="Approve extension"))
    assert inspect(owner, path)["proposal"] == prior
    assert inspect(owner, next_path)["commercial_links"][0]["id"] == path.split("/")[-1]
    change("terminate")
    assert inspect(owner,path)["operational_planning"]["blocks"]
    change("close", 400)


if __name__ == "__main__":
    settings(acmi_enabled=True, enforce_airframes=False, enforce_pilot_location=False, enforce_ranks=False)
    owner, observer, _, _, pilot, _ = staff_users()
    legacy_upgrade(owner)
    complete_legacy(owner)
    customer = customer_branding(owner, observer, pilot)
    scheduling_matrix(owner, customer)
    lifecycle_and_numbers(owner, observer, customer)
    assert not expect(owner.get("/api/scheduled-network"))["flights"]
    print("ok  Legacy partner withdrawal, branding, all ACMI/SOC model combinations, numbering and lifecycle")
