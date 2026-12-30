"""Verify passive Otto inspection, capture, idempotent dispatch and durable worker recovery."""
from argparse import ArgumentParser
from contextlib import closing, redirect_stdout
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time


def worker(app, at):
    import otto

    transitions = []
    for stamp in (at, at + 86400, at + 86400, at + 86400):
        metrics = {}
        done, errors = otto.advance(app.db, app.app.logger, lambda: stamp, context=vars(app), metrics=metrics)
        assert errors == 0
        transitions.append(dict(completed=done, **metrics))
    assert sum(row["completed"] for row in transitions) == 3 and transitions[-1]["completed"] == 0
    return transitions


def dispatch(app, args, directory):
    from otto_fixtures import policy, submit
    from test_soc_operations import setup
    from test_staff_schedules import json_ok

    staff, pilot, _, _, _ = setup(app)
    app.save_json(app.SETTINGS_PATH, app.settings() | dict(unified_persistent_cargo=True,
                  departure_backed_cargo=True, volumetric_loading=True,
                  **{app.commodity_catalog.SETTING: True, app.cargo_tariffs.SETTING: True}))
    confirm = policy(staff, True, 10)
    headers = {"X-Otto-Confirmation": confirm}
    with closing(app.db()) as con, con:
        frame = con.execute("SELECT reg FROM airframes WHERE type='B752F' ORDER BY reg LIMIT 1").fetchone()["reg"]
        con.execute("UPDATE airframes SET location='KCVG',status='Available' WHERE reg=?", (frame,))
        con.execute("UPDATE mx_control SET enabled=1")

    def awards():
        with closing(app.db()) as con:
            return [dict(row) for row in con.execute("SELECT * FROM cargo_departure_opportunities ORDER BY opportunity")]

    route = dict(network="legacy", source_id="PAC1094", registration=frame)
    json_ok(staff.get("/api/staff/otto/schedules?ready=1&freight=1"))
    json_ok(staff.get("/api/staff/otto/options", query_string=route | {"automatic": "1"}))
    assert awards() == []
    cold = json_ok(staff.post("/api/staff/otto/loadsheet", headers=headers, json=route | {"cargo_ids": None}))
    first, = awards()
    assert first["awbs"] and len(cold["cargo_ids"]) == first["awbs"]
    human = json_ok(pilot.post("/api/plan/loadsheet", json=dict(mission_id="PAC1094", aircraft="B752F", airframe=frame)))
    assert set(cold["cargo_ids"]) == set(human["cargo_transfer_ids"])
    assert awards() == [first]
    at = int(time.time()) + 900
    departure = datetime.fromtimestamp(at, timezone.utc).isoformat()
    identifier, release, _ = submit(staff, confirm, route | {"cargo_ids": cold["cargo_ids"], "departure": departure})
    again = json_ok(staff.post("/api/staff/otto/dispatch", headers=headers, json=release))
    assert again["id"] == identifier

    # Disable generation while the approved operation is waiting for its scheduled departure.
    app.save_json(app.SETTINGS_PATH, app.settings() | {"departure_backed_cargo": False})
    with closing(app.db()) as con, con:
        spare = con.execute("SELECT reg FROM airframes WHERE type='B752F' AND reg<>? ORDER BY reg LIMIT 1", (frame,)).fetchone()["reg"]
        con.execute("UPDATE airframes SET location='KCVG',status='Available' WHERE reg=?", (spare,))
    json_ok(pilot.post("/api/plan/loadsheet", json=dict(mission_id="PAC1004", aircraft="B752F", airframe=spare)))
    assert awards() == [first]

    result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--checkout", str(args.checkout),
                             "--scratch", str(directory), "--advance", str(at)], capture_output=True, text=True, check=True)
    transitions = json.loads(result.stdout)
    with closing(app.db()) as con:
        row = dict(con.execute("SELECT status,revenue,cost,payload_lbs FROM otto_flights WHERE id=?", (identifier,)).fetchone())
        moves = dict(con.execute("""SELECT COUNT(*) movements,COUNT(DISTINCT shipment_id) awbs FROM cargo_movements
                     WHERE event_type='FLIGHT_ARRIVAL' AND json_extract(details,'$.otto_id')=?""", (identifier,)).fetchone())
        effects = dict(con.execute("""SELECT COUNT(*) effects,COALESCE(SUM(amount_cents),0) cents
                      FROM cargo_commercial_effects WHERE operation=? AND voided_at IS NULL""", (f"OTTO:{identifier}",)).fetchone())
    assert row["status"] == "Completed" and row["revenue"] > 0
    assert moves["movements"] == moves["awbs"] == first["awbs"]
    assert effects["effects"] and effects["cents"] > 0 and awards() == [first]
    return dict(inspection_awards=0, award=first, booked=row, arrival=moves, commercial_effects=effects,
                duplicate_commit_same_id=True, feature_disabled_before_execution=True, fresh_worker=transitions)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--advance", type=int)
    args = parser.parse_args()
    sys.path[:0] = [str(args.checkout.resolve()), str(args.checkout.resolve() / "tests")]
    if args.advance:
        with redirect_stdout(sys.stderr):
            os.environ.update(PAC_DATA_DIR=str(args.scratch), PAC_STAGING="1")
            import app
            result = worker(app, args.advance)
        print(json.dumps(result, allow_nan=False))
        return
    with TemporaryDirectory(prefix="dc06-otto-restart-", dir=args.scratch) as data, redirect_stdout(sys.stderr):
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        import app
        result = dispatch(app, args, Path(data))
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()
