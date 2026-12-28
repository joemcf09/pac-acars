"""Offline filing, a preferred substitution and authenticated prices across mode changes."""

import json
import os
import shutil
import tempfile
from contextlib import closing
from datetime import timedelta
from unittest.mock import patch
from test_multi_leg_ferry import ferry_tank_limit


from test_fuel_variability import MONDAY, ROOT, fuel, fuel_market, human_filing, policy


def exercise(A):
    import va

    client = A.app.test_client()
    assert client.post("/api/auth/setup", json={"password": "Synthetic-Offline-123"}).status_code == 200
    va.add_tx("PAC0001", "adjustment", 30000, "Fixture")
    url = "/api/staff/fuel"
    headers = {"X-Fuel-CSRF": client.get(url).json["csrf"]}
    rules = dict(policy(), mode=fuel.MANUAL_REGIONAL)

    def save(manual):
        payload = {"manual": manual, "policy": rules, "confirmed_seed": "PAC"}
        assert client.post(url, json=payload, headers=headers).status_code == 200

    save(3)
    with closing(A.db()) as con, con:
        con.execute(
            "UPDATE airframes SET status='Available', location='KCVG', hours_since_check=10, hours_since_heavy=20 WHERE reg='N738PC'"
        )
        con.execute(
            "UPDATE fuel_market SET provider='EIA', series=?, currency='USD', units='US gal', observation_date='2026-10-01', benchmark=7, retrieved_at=1, status='updated'",
            (fuel_market.SERIES,),
        )
        cached = dict(con.execute("SELECT * FROM fuel_market").fetchone())
    assert client.get(url).json["market"]["benchmark"] == 7
    assert fuel_market.claim(A.db, A.settings, manual=True) is None
    filed = human_filing(A, client)
    assert filed["fuel_pricing"]["benchmark"] == 3
    stops = dict(A.settings()["technical_stop_policy"], airports=[{"icao": "KABQ", "classification": "preferred"}])
    assert (
        client.post("/api/settings", json={"technical_stop_policy": stops, "conflict_zones_enabled": False}).status_code
        == 200
    )
    airports = {k: A.AIRPORTS[k] for k in ("KCVG", "KDEN", "KCOS", "KABQ", "KSFO")}
    path = "/api/shop/reposition"
    with patch.dict(va.C, AIRPORTS=airports), ferry_tank_limit(A, 1300):
        q = client.post(path + "/quote", json={"reg": "N738PC", "destination": "KSFO"}).json
        ref = q["technical_stop_policy"]["reference"]
        assert ref["itinerary"][1] == "KCOS" and q["legs"][0]["to"] == "KABQ"
        assert all(leg["estimate"]["inputs"]["fuel_pricing"]["provider"] == "staff" for leg in q["legs"])
        save(4)
        with closing(A.db()) as con, con:
            assert dict(con.execute("SELECT * FROM fuel_market").fetchone()) == cached
            con.execute("UPDATE fuel_market SET benchmark=5")
        rules.update(mode=fuel.REGIONAL)
        rules["variability"].update(seed="changed", days=2)
        save(4)

        def pay():
            return client.post(path, json={"reg": "N738PC", "quote": q["token"]}).json

        with patch.object(fuel_market, "today", return_value=MONDAY + timedelta(days=8)):
            receipt = pay()
        assert receipt["estimate"] == q["estimate"] and receipt["technical_stop_policy"]["reference"] == ref
        assert pay() == receipt
        with closing(A.db()) as con:
            assert con.execute("SELECT sum(cost) FROM system_flights").fetchone()[0] == q["estimate"]["cost"]
            assert (
                json.loads(con.execute("SELECT detail FROM pireps WHERE pilot_id='PAC0001'").fetchone()[0])["economics"]
                == filed
            )
        print("ok  Locked preferred ferry", ref["cost"], q["estimate"]["cost"], q["cost"])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        os.environ.pop("EIA_API_KEY", None)
        os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1")
        shutil.copy2(ROOT / "data/runways.json", folder)
        import app

        with patch.object(fuel_market, "today", return_value=MONDAY), patch.object(fuel_market, "fetch") as fetch:
            exercise(app)
            fetch.assert_not_called()
