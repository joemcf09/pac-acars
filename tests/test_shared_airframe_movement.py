"""Airborne accrual, maintenance provenance and preservation of the last human pilot."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
with tempfile.TemporaryDirectory(prefix="pac-shared-movement-") as data:
    os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
    shutil.copy2(ROOT / "data" / "runways.json", data)
    import app
    import heavy_check
    import va

    now = time.time()
    with app.db() as con:
        con.execute("""UPDATE airframes SET hours=10,cycles=7,hours_since_check=499,
                      hours_since_heavy=2999,last_flight='HUMAN1',last_pilot='PAC0001',stand='A1'
                      WHERE reg='N738PC'""")
        before = con.execute("SELECT * FROM airframes WHERE reg='N738PC'").fetchone()
        result = va.apply_airframe_movement(con, before, "KMIA", 60, "AF-TEST", now, system_flight_id="system-fixture")
        assert result["status"] == "A-check due"
        row = con.execute("""SELECT location,hours,cycles,hours_since_check,hours_since_heavy,last_flight,last_pilot,stand
                             FROM airframes WHERE reg='N738PC'""").fetchone()
        assert tuple(row) == ("KMIA", 11, 8, 500, 3000, "HUMAN1", "PAC0001", None)
        item = con.execute("SELECT source,reported_by,pirep_id,system_flight_id FROM maint WHERE reg='N738PC'").fetchone()
        assert tuple(item) == ("system", None, None, "system-fixture")
        near = dict(before, hours_since_check=1, hours_since_heavy=5999)
        heavy = va.movement_projection(near, "KCVG", 60, now)
        assert heavy["status"] == heavy_check.IN_CHECK and heavy["heavy_until"] > now
        assert va.movement_projection(near, "KMIA", 60, now)["status"] == heavy_check.DUE
        assert va.movement_projection(near, "KCVG", 60, now, "Inspection", "Fixture")["note"] == "Fixture"
print("Shared airframe movement and maintenance checks passed.")
