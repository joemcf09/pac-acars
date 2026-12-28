"""Stock and Staff-created Heritage overrides survive fresh processes and cross-worker reloads."""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "Synthetic-Heritage-Persistence-2026"
STOCK = "B733F"
CUSTOM = "ZZ733"
REPLACEMENTS = ["B738F", "B752F"]


def run(phase, data):
    subprocess.run([sys.executable, __file__, phase], cwd=ROOT, check=True, timeout=90,
                   env=dict(os.environ, PAC_DATA_DIR=str(data), PAC_STAGING="1"))


def staff_types(staff):
    response = staff.get("/api/staff/fleet-types")
    assert response.status_code == 200, response.get_json()
    return {entry["code"]: entry for entry in response.json["types"]}


def verify(fleet, replacements, retired):
    for code in (STOCK, CUSTOM):
        assert fleet[code]["heritage_for"] == replacements, (code, fleet[code])
        assert fleet[code]["retired"] is retired, (code, fleet[code])


def configure(staff, replacements):
    for code in (STOCK, CUSTOM):
        response = staff.post(f"/api/staff/fleet-types/{code}/heritage", json={"heritage_for": replacements})
        assert response.status_code == 200 and response.json["heritage_for"] == replacements, response.get_json()


def sign_in(module, pilot_id):
    client = module.app.test_client()
    response = client.post("/api/auth/login", json={"pilot_id": pilot_id, "password": PASSWORD})
    assert response.status_code == 200, response.get_json()
    return client


def verify_bookings(pilot, replacements):
    for code in (STOCK, CUSTOM):
        for tail, tail_type in (("N738PC", "B738F"), ("NTEST75", "B752F")):
            response = pilot.post("/api/booking", json={"mission_id": "PAC1029", "aircraft": code, "airframe": tail})
            if replacements:
                assert response.status_code == 200, response.get_json()
                flight = response.json
                assert flight["aircraft"] == code and flight["airframe"] == tail, flight
                assert flight["heritage"] == {"tail_type": tail_type}, flight
                assert pilot.delete("/api/booking").status_code == 200
            else:
                assert response.status_code == 400 and "retired" in response.json["error"], response.get_json()


def phase(name):
    sys.path.insert(0, str(ROOT))
    import app as pac
    import auth

    if name == "coordinator":
        owner = pac.app.test_client()
        assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
        assert owner.post("/api/settings", json={"enforce_ranks": False, "enforce_pilot_location": False,
                                                  "require_release_signature": False, "require_type_ratings": False}).status_code == 200
        with closing(pac.db()) as con, con:
            con.execute("""INSERT INTO pilots(id,name,status,staff,hub,checkride)
                VALUES('PAC0002','Synthetic Heritage Pilot','Active',0,'KCVG','Passed')""")
            con.execute("""INSERT INTO airframes(reg,type,location,status)
                VALUES('NTEST75','B752F','KCVG','Available')""")
        auth._set_password("PAC0002", PASSWORD)
        # Warm this worker before the child commits a fleet override.
        assert CUSTOM not in pac.programme_fleet()
        for commit, read, replacements, retired in (
            ("configure", "book", REPLACEMENTS, True),
            ("clear", "cleared", [], True),
            ("restore", "restored", [], False),
        ):
            run(commit, pac.DATA)
            verify(json.loads(pac.FLEET_CUSTOM_PATH.read_text()), replacements, retired)
            verify(pac.programme_fleet(), replacements, retired)
            verify(staff_types(owner), replacements, retired)
            run(read, pac.DATA)
        print("ok  stock and Staff-created Heritage: disk, fresh workers, cached worker, bookings, clear and restore")
        return

    staff = sign_in(pac, "PAC0001")
    if name == "configure":
        response = staff.post("/api/staff/fleet-types", json={
            "code": CUSTOM, "name": "Synthetic 737-300", "icao": "B733", "simbrief_type": "B733",
            "max_payload_lbs": 38000, "mtow_lbs": 138000, "range_nm": 1500,
            "min_rwy_ft": 6000, "cruise_ktas": 420, "usable_fuel_lbs": 36000
        })
        assert response.status_code == 200 and response.json["new"], response.get_json()
        configure(staff, REPLACEMENTS)
    elif name == "clear":
        configure(staff, [])
    elif name == "restore":
        configure(staff, REPLACEMENTS)
        for code in (STOCK, CUSTOM):
            response = staff.post(f"/api/staff/fleet-types/{code}/retire", json={"retired": False})
            assert response.status_code == 200 and not response.json["retired"], response.get_json()
    else:
        replacements = REPLACEMENTS if name == "book" else []
        for fleet in (pac.FLEET, pac.programme_fleet(), staff_types(staff)):
            verify(fleet, replacements, name != "restored")
        assert pac.FLEET[CUSTOM]["custom_type"]
        if name != "restored":
            verify_bookings(sign_in(pac, "PAC0002"), replacements)
        else:
            assert all(not pac.heritage_types(code) for code in (STOCK, CUSTOM))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        with tempfile.TemporaryDirectory(prefix="pac-heritage-persistence-") as folder:
            shutil.copy2(ROOT / "data/runways.json", folder)
            run("coordinator", folder)
    else:
        phase(sys.argv[1])
