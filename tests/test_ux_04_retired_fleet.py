"""Only individual retirement removes a tail from operational location views."""
from ux_04_fixtures import OTTO, PILOT_LOCATIONS, client_for, fixtures

RETIRED = {"UX-VCV-1", "UX-VCV-2", "UX-VCV-3", "UX-CVG-OLD"}


def seed_retirement(app):
    app.save_fleet_custom("B742F", {"retired": True})
    with app.db() as con:
        con.executemany("INSERT INTO airframes(reg,type,location,status) VALUES (?,?,?,?)", [
            ("UX-VCV-1", "B738F", "KVCV", "Retired"),
            ("UX-VCV-2", "B738F", "KVCV", "Retired"),
            ("UX-VCV-3", "B738F", "KVCV", "Retired"),
            ("UX-CVG-OLD", "B738F", "KCVG", "Retired"),
            ("UX-CVG-MX", "B738F", "KCVG", "Maintenance"),
            ("UX-CVG-HERITAGE", "B742F", "KCVG", "Available"),
        ])


def test_retired_airframes_are_hidden_only_from_operational_locations():
    import app as A

    accounts = fixtures(A)
    seed_retirement(A)
    pilot, staff = client_for(A, accounts["pilot"]), client_for(A, accounts["site"])

    parked = pilot.get("/api/airframes?parked=1").json
    assert RETIRED.isdisjoint(row["reg"] for row in parked)
    assert all(row["location"] != "KVCV" for row in parked)
    assert {"UX-737B", "UX-CVG-MX", "UX-CVG-HERITAGE"} <= {row["reg"] for row in parked if row["location"] == "KCVG"}
    for kind in ("B738F", "B742F"):
        result = pilot.get(f"{PILOT_LOCATIONS}?type={kind}").json
        assert "KVCV" not in result["airports"] and RETIRED.isdisjoint(row["reg"] for row in result["aircraft"])
        if kind == "B742F":
            assert any(row["reg"] == "UX-CVG-HERITAGE" for row in result["aircraft"])
    locations = staff.get(OTTO + "/fleet-locations").json
    assert "KVCV" not in locations["airports"] and RETIRED.isdisjoint(row["reg"] for row in locations["aircraft"])
    active = {row["reg"]:row for row in locations["aircraft"]}
    assert active["UX-CVG-MX"]["availability"] == "maintenance"
    assert active["UX-CVG-HERITAGE"]["location"] == "KCVG"
    assert not active["UX-CVG-HERITAGE"]["dispatchable"]
    for query in ("network=positioning", "origins=scheduled"):
        options = staff.get(OTTO + "/options?" + query).json
        assert not any(station["icao"] == "KVCV" for station in options["origins"])
        frames = {row["reg"] for row in options["aircraft"]}
        assert RETIRED.isdisjoint(frames) and "UX-737B" in frames
        assert "UX-CVG-MX" not in frames and "UX-CVG-HERITAGE" not in frames

    inventory = staff.get("/api/staff/airframes").json["airframes"]
    assert {row["reg"] for row in inventory if row["status"] == "Retired"} >= RETIRED
    assert staff.get("/api/airframes/UX-VCV-1").status_code == 200
    with A.db() as con:
        assert con.execute("SELECT COUNT(*) FROM airframes WHERE status='Retired' AND location='KVCV'").fetchone()[0] == 3
