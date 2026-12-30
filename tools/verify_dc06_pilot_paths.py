"""Exercise ordinary pilot loadsheet, booking, ACARS and settlement with isolated fixture freight."""
from argparse import ArgumentParser
from contextlib import closing, redirect_stdout
from datetime import datetime, timezone
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
CASES = (
    ("PAC1094", "B752F", "cold", 0),
    ("PAC1001", "B763F", "stocked", 24),
    ("PAC1004", "B738F", "limited", 2),
    ("PAC1024", "B763F", "explicit-road", 1),
    ("PAC1017", "B752F", "manual", 3),
    ("PAC1022", "B733F", "feeder", 1),
    ("PAC3023", "B77F", "international", 2),
    ("PAC1094", "B752F", "explicit-empty", 2),
)


def exercise(app, directory, index, case, fly, *, enabled):
    from otto_fixtures import stock
    from test_soc_operations import setup
    from test_staff_schedules import json_ok
    from tracker import FlightRecorder

    route_id, code, label, count = case
    route = app.ROUTES[route_id]
    origin, destination = route["origin"]["icao"], route["destination"]["icao"]
    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc).timestamp() + index * 86_400
    with patch.object(app, "DB_PATH", directory / f"case-{index}.db"), patch.object(app.time, "time", new=lambda: now):
        _, pilot, _, _, _ = setup(app)
        app.save_json(app.SETTINGS_PATH, app.settings() | dict(unified_persistent_cargo=True,
                      departure_backed_cargo=enabled, volumetric_loading=True,
                      **{app.commodity_catalog.SETTING: True, app.cargo_tariffs.SETTING: True}))
        with closing(app.db()) as con, con:
            tail = con.execute("SELECT reg FROM airframes WHERE type=? ORDER BY reg LIMIT 1", (code,)).fetchone()["reg"]
            con.execute("UPDATE airframes SET location=?,status='Available' WHERE reg=?", (origin, tail))
            con.execute("UPDATE mx_control SET enabled=1")
        seeded = [item[1] for item in stock(app, count, now=now, origin=origin, destination=destination, aircraft=code,
                                           weight_lbs=2600)]
        if label == "explicit-road":
            # A pre-existing road commitment has a commercial final distinct from the air unload.
            feeder = stock(app, 1, now=now, origin=origin, destination="KFLL", aircraft=code, weight_lbs=2400)[0][1]
            with closing(app.db()) as con, con:
                con.execute("UPDATE cargo_shipments SET data=json_set(data,'$.truck_from',?,'$.unified_persistent_cargo',json('true')) WHERE id=?",
                            (destination, feeder))
            seeded.append(feeder)
        body = dict(mission_id=route_id, aircraft=code, airframe=tail, zone_ack=True)
        if label == "manual":
            body["cargo_transfer_ids"] = seeded[:1]
        if label == "explicit-empty":
            body["cargo_transfer_ids"] = []
        first = json_ok(pilot.post("/api/plan/loadsheet", json=body))
        second = json_ok(pilot.post("/api/plan/loadsheet", json=body))
        assert set(first["cargo_transfer_ids"]) == set(second["cargo_transfer_ids"])
        selected = set(first["cargo_transfer_ids"])
        if "cargo_transfer_ids" in body:
            assert selected == set(body["cargo_transfer_ids"])
        else:
            assert set(seeded[:1]) <= selected
            assert bool(selected) == bool(enabled or seeded)
        request = body | dict(cargo_transfer_ids=first["cargo_transfer_ids"], manifest_seed=first["seed"])
        booked = json_ok(pilot.post("/api/booking", json=request))
        manifest = json_ok(pilot.get("/api/dispatch"))
        net, gross = manifest["totals"]["weight_lbs"], manifest["weights"]["payload_lbs"]
        assert gross == first["loadsheet"]["payload"] and gross >= net
        start = dict(source="MSFS", requested_at=booked["requested_at"])
        json_ok(pilot.post("/api/acars/app/start", json=start))
        runways = app.analysis.runways(app.RESOURCE_DATA)
        recorder = FlightRecorder(booked)
        for sample in fly(origin, runways[origin][0][0], destination, runways[destination][0][0], t0=now,
                          lof_pitch=6, continuous_track=True, fuel0=manifest.get("fuel", {}).get("block") or 20_000,
                          zfw=manifest["weights"].get("zfw_lbs") or 90_000,
                          burn_pph=app.FLEET[code].get("fuel_burn_pph") or 5000):
            recorder.update(sample)
        now = max(now + 900, recorder.export()["oooi"]["in"] or now)
        json_ok(pilot.post("/api/acars/app/complete", json=start | {"record": recorder.export()}))
        filed = json_ok(pilot.post("/api/pirep", json={"remarks": "Isolated DC-06 final validation"}))
        assert (filed["dep"], filed["arr"]) == (origin, destination)
        assert filed["review_status"] == "Accepted", filed["flags"]
        repeated_status = pilot.post("/api/pirep", json={}).status_code
        assert repeated_status >= 400
        with closing(app.db()) as con:
            cargo = [dict(row) for row in con.execute("""SELECT id, origin, destination, current_station, status,
                gross_weight_lbs, json_extract(data,'$.departure_cargo') IS NOT NULL spot
                FROM cargo_shipments WHERE id IN (SELECT value FROM json_each(?)) ORDER BY destination,id""",
                (json.dumps(sorted(selected)),))]
            counts = dict(con.execute("""SELECT COUNT(*) operations,COUNT(DISTINCT shipment_id) awbs
                 FROM cargo_movements WHERE event_type='FLIGHT_ARRIVAL' AND pirep_id=?""", (filed["id"],)).fetchone())
            opportunities = (con.execute("SELECT COUNT(*) FROM cargo_departure_opportunities").fetchone()[0]
                             if con.execute("SELECT 1 FROM sqlite_master WHERE name='cargo_departure_opportunities'").fetchone() else 0)
            finance = dict(con.execute("SELECT review_status,payload_lbs,revenue,cost,profit FROM pireps WHERE id=?",
                                       (filed["id"],)).fetchone())
            finance["pay"] = con.execute("SELECT COALESCE(SUM(amount),0) FROM wallet WHERE pirep_id=? AND kind='flight_pay'",
                                         (filed["id"],)).fetchone()[0]
            effects = [dict(row) for row in con.execute("SELECT * FROM cargo_commercial_effects WHERE shipment_id IN (SELECT value FROM json_each(?))",
                                                        (json.dumps(sorted(selected)),))]
        assert counts["operations"] == counts["awbs"] == len(selected)
        assert all(row["status"] in ("DELIVERED", "DELIVERED_LATE", "AT_STATION", "AWAITING_HANDOFF") for row in cargo)
        assert len({row["id"] for row in cargo}) == len(selected) and opportunities <= 1
        assert finance["review_status"] == "Accepted"
        if selected:
            assert finance["revenue"] > 0 and effects
            assert finance["payload_lbs"] == net
        if not enabled or label in ("manual", "explicit-empty"):
            assert opportunities == 0
        return dict(route=route_id, origin=origin, destination=destination, aircraft=code, case=label,
                    seeded_awbs=len(seeded), selected_awbs=len(selected), loaded_net_lbs=net, loaded_gross_lbs=gross,
                    settlement=dict(pirep=filed["id"], status=filed["status"], duplicate_pirep_status=repeated_status,
                                    filing_review_status=filed["review_status"], flags=filed["flags"], finance=finance,
                                    movements=counts, awbs=cargo, effects=effects), opportunities=opportunities)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--feature-off", action="store_true")
    args = parser.parse_args()
    sys.path[:0] = [str(args.checkout.resolve()), str(args.checkout.resolve() / "tests")]
    with TemporaryDirectory(prefix="dc06-pilot-", dir=args.scratch) as data, redirect_stdout(sys.stderr):
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        import app

        # Both pinned application revisions receive the same continuous fixture track.
        spec = spec_from_file_location("dc06_flightgen", ROOT / "tests" / "flightgen.py")
        fixture = module_from_spec(spec)
        spec.loader.exec_module(fixture)
        results = []
        for index, case in enumerate(CASES):
            result = exercise(app, Path(data), index, case, fixture.fly, enabled=not args.feature_off)
            results.append(result)
            print(f"Settled {result['route']} {result['case']}", flush=True)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(results, output, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()
