"""A SOC-01 publication remains visible after upgrade under enforced qualification rules."""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
from unittest.mock import Mock, patch

from test_soc_operations import setup, switch
from test_staff_schedules import json_ok

ROOT = Path(__file__).resolve().parents[1]
NETWORK = "/api/scheduled-network"
CLOCK = datetime(2026, 12, 23, 8, tzinfo=timezone.utc).timestamp()


def seed_soc01(path):
    import schedules

    # These rows were published through SOC-01 Staff APIs at 435532a.
    records = json.loads((ROOT / "tests/fixtures/soc01_pac103.json").read_text(encoding="utf-8"))
    with closing(sqlite3.connect(path)) as con, con:
        schedules.migrate(con)
        for table, row in records.items():
            columns = ",".join(row)
            values = ",".join("?" for _ in row)
            con.execute(f"INSERT OR REPLACE INTO {table} ({columns}) VALUES ({values})", tuple(row.values()))
        assert not con.execute("SELECT 1 FROM sqlite_master WHERE name='soc_operating_mode'").fetchone()
    return records["soc_sector"]


def exercise(app, saved):
    staff, qualified, rank_locked, _, _ = setup(app, enforce_ranks=True, require_type_ratings=True,
        direct_entry_checkrides=True, enforce_pilot_location=True, enforce_airframes=True)
    with closing(app.db()) as con, con:
        con.execute("UPDATE pilots SET checkride='Waived',location='KCVG' WHERE id IN ('PAC0001','PAC0002')")
        app.va.grant_rating(con, "PAC0002", "B757/767", "staff")
        app.va.grant_rating(con, "PAC0003", "B757/767", "staff")
        tail = con.execute("SELECT reg FROM airframes WHERE type='B763F' LIMIT 1").fetchone()["reg"]
        con.execute("UPDATE airframes SET location='KCVG',status='Available' WHERE reg=?", (tail,))
        assert dict(con.execute("SELECT * FROM soc_sector WHERE id=?", (saved["id"],)).fetchone()) == saved
    assert "B763F" in app.va.career("PAC0001")["unlocked"]
    assert "B757/767" not in app.va.type_ratings("PAC0001")
    assert "B763F" in app.dated_pilot_types("PAC0002", app.settings(), app.schedule_fleet())
    assert any("B763F" in flight["aircraft"] for flight in json_ok(staff.get("/api/bootstrap"))["routes"])

    clock = Mock(wraps=time)
    clock.time.return_value = CLOCK
    assert app.schedules.maintain_timetable(app.db,clock.time)
    with patch.object(app, "time", clock):
        assert switch(staff,"soc", source=())["mode"] == "soc"
        query = "?origin=KCVG&number=PAC103&date=2026-12-24"
        (flight,) = json_ok(staff.get(NETWORK))["flights"]
        assert json_ok(staff.get(NETWORK + query))["flights"] == [flight]
        assert flight["aircraft"] == ["B763F"] and flight["qualified_aircraft"] == []
        assert not flight["bookable"] and flight["soc"]["id"] == saved["id"] and flight["soc"]["rev"] == saved["rev"]
        assert json_ok(staff.get(NETWORK + "?aircraft=B763F&division=PAC+Mainline"))["flights"] == [flight]
        assert not json_ok(staff.get(NETWORK + "?aircraft=B738F"))["flights"]
        assert not json_ok(staff.get(NETWORK + "?qualified=1"))["flights"]
        assert not json_ok(staff.get(NETWORK + "?ready=1"))["flights"]
        assert json_ok(staff.get(NETWORK + "?available=1"))["flights"] == [flight]
        assert json_ok(staff.get(NETWORK + "/sector/" + saved["id"]))["qualified_aircraft"] == []
        body = dict(mission_id=flight["id"], aircraft="B763F", airframe=tail, soc_revision=saved["rev"])
        rejected = json_ok(staff.post("/api/booking",json=body),400)
        assert "B757/767 type rating" in rejected["error"]

        json_ok(staff.post("/api/settings",json={"direct_entry_checkrides":False}))
        (restricted,) = json_ok(rank_locked.get(NETWORK))["flights"]
        assert restricted["aircraft"] == ["B763F"] and restricted["qualified_aircraft"] == []
        assert not restricted["bookable"]
        rejected = json_ok(rank_locked.post("/api/booking",json=body),400)
        assert "Pass your 737 checkride" in rejected["error"]
        json_ok(staff.post("/api/settings",json={"direct_entry_checkrides":True}))

        (ready,) = json_ok(qualified.get(NETWORK + query + "&qualified=1&ready=1"))["flights"]
        assert ready["qualified_aircraft"] == ["B763F"] and ready["bookable"]
        assert qualified.post("/api/booking",json=dict(body,aircraft="B738F")).status_code == 400
        with closing(app.db()) as con, con:
            con.execute("UPDATE airframes SET location='KCLT' WHERE location='KCVG' AND type='B763F'")
        assert not json_ok(qualified.get(NETWORK + "?available=1"))["flights"]
        assert json_ok(qualified.get(NETWORK + "?qualified=1"))["flights"][0]["bookable"] is False
        assert qualified.post("/api/booking",json=body).status_code == 400
        with closing(app.db()) as con, con:
            con.execute("UPDATE airframes SET location='KCVG' WHERE reg=?", (tail,))
        booking = json_ok(qualified.post("/api/booking",json=body))
        assert booking["flight_number"] == "PAC103" and booking["airframe"] == tail
        assert not json_ok(staff.get(NETWORK))["flights"]
        assert staff.get(NETWORK + "/sector/" + saved["id"]).status_code == 404
    print("ok pre-SOC-02 publication, discovery parity, filters, pilot qualifications and tail safeguards")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc-discovery-") as folder:
        data = Path(folder)
        os.environ["PAC_DATA_DIR"] = folder
        shutil.copy2(ROOT / "data/runways.json",data)
        saved = seed_soc01(data / "logbook.db")
        import app
        exercise(app,saved)
