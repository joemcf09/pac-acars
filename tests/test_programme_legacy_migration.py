"""Compare a synthetic pre-feature database against PAC's original progress code."""
from contextlib import closing
import io
import os
from pathlib import Path
import runpy
import shutil
import sqlite3
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def exercise(app, scratch):
    import va
    import programme_seed
    from programme_catalogue import migrate

    staff = app.app.test_client()
    assert staff.post("/api/auth/setup", json={"password": "Fixture-Legacy-123"}).status_code == 200
    old_path = scratch / "legacy.db"
    with closing(app.db()) as live, closing(sqlite3.connect(old_path)) as old:
        live.backup(old)
    with closing(sqlite3.connect(old_path)) as old, old:
        old.row_factory = sqlite3.Row
        old.execute("DROP TRIGGER programme_generation")
        for suffix in ("_leg", "_audit", "_revision", "_schema", "_cache", ""):
            old.execute("DROP TABLE operational_programme" + suffix)
        old.executemany("INSERT INTO pilots(id,name,status) VALUES(?,?,'Active')",
                        [(pid, pid) for pid in ("PAC0011","PAC0012","PAC0013")])

        def seed(pid, mission, category, *, dep=None, arr=None, planned=None,
                 status="Delivered", review="Accepted", demo=0, time=None):
            old.execute("""INSERT INTO pireps
                (pilot_id,mission_id,category,dep,arr,planned_arr,status,review_status,demo,filed_at)
                VALUES(?,?,?,?,?,?,?,?,?,COALESCE(?,(SELECT COALESCE(max(id),0)+1 FROM pireps)))""",
                (pid, mission, category, dep, arr, planned, status, review, demo, time))

        # The first pilot completed ATW despite a diversion and an out-of-order import.
        tour = "PAC0011"
        seed(tour, "PAC9103", "Tour", time=1)
        seed(tour, "PAC9101", "Charter", dep="KCVG", arr="LFPG", status="Diverted")
        seed(tour, "PAC9102", None)
        seed(tour, "PAC9104", "Tour", review="Pending")
        seed(tour, "PAC9105", "Tour")
        # Partial CRB, with nonqualifying reports for the next leg.
        partial = "PAC0012"
        seed(partial, "PAC9201", "Tour", dep="KMIA", arr="MDSD", status="Diverted")
        seed(partial, "PAC9202", "Tour", review="Rejected")
        seed(partial, "PAC9202", "Tour", status="Failed")
        seed(partial, "PAC9202", "Tour", demo=1)
        seed(partial, "PAC9203", "Tour")

        rotation = "PAC0013"
        seed(rotation, "PAC9002", "Rotation", time=1)
        seed(rotation, "PAC9001", "Cargo")   # wrong category did not count
        for lap in range(2):
            seed(rotation, "PAC9001", "Rotation", dep="VHHH", arr="PAFA", status="Diverted")
            seed(rotation, "PAC9002", "Rotation")
            seed(rotation, "PAC9003", "Rotation", review="Pending")
            seed(rotation, "PAC9004", "Rotation")
        seed(rotation, "PAC9001", "Rotation")
        seed(rotation, "PAC9002", "Rotation", review="Rejected")

    legacy_zip = scratch / "legacy.zip"
    with zipfile.ZipFile(legacy_zip, "w") as archive:
        archive.write(old_path, "logbook.db")
        archive.writestr(app.BACKUP_MARK, "{}")

    def legacy_db():
        con = sqlite3.connect(old_path)
        con.row_factory = sqlite3.Row
        return con

    tours, rotations = programme_seed.tours(), programme_seed.rotations()
    old_badges = list(va.BASE_BADGES) + [(f"tour_{t['id']}", t["name"], f"Complete the {t['name']} tour.") for t in tours]
    reference = runpy.run_path(str(ROOT/"tests/fixtures/legacy_programme_progress.py"))
    scope = reference["badges"].__globals__
    scope.update(C={**va.C, "db":legacy_db}, TOURS=tours, ROTATIONS=rotations, BADGES=old_badges,
                 pilot_record=va.pilot_record)
    pilots = (tour, partial, rotation)

    def summarize(api, pid):
        return (api["tour_progress"](pid), api["rotation_progress"](pid),
                {b["id"]:b for b in api["badges"](pid)
                 if b["id"].startswith("tour_") or b["id"] in {"rotation", "rotations_5"}})

    expected = {pid:summarize(reference,pid) for pid in pilots}
    assert expected[tour][0]["ATW"]["completed"] == 5
    assert expected[partial][0]["CRB"]["completed"] == 1
    assert expected[rotation][1]["R1"] == {"completed":1,"total":4,"next":"PAC9002","laps":2}
    assert expected[tour][2]["tour_ATW"]["earned"] and expected[rotation][2]["rotation"]["earned"]

    def restore(path):
        response = staff.post("/api/staff/backup/restore", data={"backup":(io.BytesIO(path.read_bytes()),"backup.zip")})
        assert response.status_code == 200, response.json

    def exact_compare():
        assert {pid:summarize(vars(va),pid) for pid in pilots} == expected

    restore(legacy_zip)
    exact_compare()
    with closing(app.db()) as con, con:
        boundary = con.execute("SELECT legacy_pirep_max FROM operational_programme_cache").fetchone()[0]
        migrate(con)
        assert con.execute("SELECT legacy_pirep_max FROM operational_programme_cache").fetchone()[0] == boundary
    restore(app.full_backup_zip(scratch/"migrated.zip"))
    exact_compare()

    with closing(app.db()) as con, con:
        con.executemany("""INSERT INTO pireps(pilot_id,mission_id,category,dep,arr,planned_arr,
                        filed_at,demo,review_status,status) VALUES(?,?,?,?,?,?,99,0,'Accepted','Delivered')""", [
            (partial,"PAC9202","Cargo","MTPP","MDSD",None),
            (partial,"PAC9202","Tour","KMIA","MDSD",None),
            (partial,"PAC9202","Tour",None,None,None),
            (rotation,"PAC9002","Rotation","PANC",None,None),
        ])
        migrate(con)
    exact_compare()
    with closing(app.db()) as con, con:
        # Filing later with an older timestamp remains subject to the new rules.
        con.execute("""INSERT INTO pireps(pilot_id,mission_id,category,dep,arr,planned_arr,filed_at,
                    demo,review_status,status) VALUES(?,?,?,?,?,?,75,0,'Accepted','Diverted')""",
                    (partial,"PAC9202","Tour","MTPP","TJSJ","MDSD"))
        con.execute("UPDATE pireps SET review_status='Rejected' WHERE pilot_id=? AND mission_id='PAC9104'", (tour,))
    assert va.tour_progress(partial)["CRB"]["completed"] == 3
    assert va.tour_progress(tour)["ATW"]["next"] == "PAC9104"
    with closing(app.db()) as con, con:
        con.execute("UPDATE pireps SET review_status='Accepted' WHERE pilot_id=? AND mission_id='PAC9104'", (tour,))
    assert next(b for b in va.badges(tour) if b["id"]=="tour_ATW")["earned"]
    print("Exact field and award equality for every legacy programme across 3 pilots (66 progress records).")
    print("Diverted and missing-airport history, review changes, repeat laps, strict new legs, and both restores passed.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        scratch = Path(directory)
        data = scratch / "site"
        data.mkdir()
        os.environ.update(PAC_DATA_DIR=str(data), PAC_STAGING="1")
        shutil.copy2(ROOT/"data/runways.json", data)
        import app
        exercise(app, scratch)
