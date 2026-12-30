"""Run matched daily Pacific 747-8F duties through the Otto rotation APIs."""
from argparse import ArgumentParser
from contextlib import closing, nullcontext
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / "tests")]
from test_legacy_otto_rotations import enable, review_body, PROGRAMMES, ROTATIONS
from test_soc_operations import setup
from test_staff_schedules import json_ok
from replay_dc06_ablation import ARMS, conditions

HOUR = 3600
DAY = 24 * HOUR
start = datetime(2026, 12, 1, 3, tzinfo=timezone.utc).timestamp()
PACIFIC = ("PAC7001", "PAC7008", "PAC1469", "PAC7014")
RING = ("PAC1208", "PAC5001", "PAC6002", "PAC7001", "PAC7007")


def programme(app, routes, ring):
    import programme_seed

    if not ring:
        return nullcontext()
    catalogue = [app.ROUTES[key] for key in routes]
    original = programme_seed.rotations()
    tailored = dict(original[0],
                    name="Global ring replay",
                    legs=[catalogue[0]["origin"]["icao"], *(row["destination"]["icao"] for row in catalogue)],
                    cargo=[row["cargo"] for row in catalogue], types=["B748F"])
    return patch.object(programme_seed, "rotations", return_value=[tailored, *original[1:]])



def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ring", action="store_true", help="Test a commercial global ring from the tracked sectors.")
    parser.add_argument("--ablation", action="store_true", help="Run the controlled DC-06 demand arms.")
    parser.add_argument("--arm", choices=ARMS, action="append", help="Limit the ablation to these arms.")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output file.")
    results = []
    with TemporaryDirectory(prefix="dc06-747-", dir=args.scratch) as directory:
        os.environ.update(PAC_STAGING="1", PAC_DATA_DIR=directory)
        import app as A
        import cargo_departures as D
        import otto
        import commodity_catalog
        import cargo_tariffs

        routes = RING if args.ring else PACIFIC
        home = A.ROUTES[routes[0]]["origin"]["icao"]
        duty_days = range(0, 14, 3 if args.ring else 1)
        ablation = args.ablation or bool(args.arm)
        arms = (args.arm or ("A", "B-proxy")) if ablation else (False, True)
        for arm in arms:
            active = ARMS[arm][1] if ablation else arm
            db = Path(directory) / f"747-{arm}.db"
            with (patch.object(A, "DB_PATH", db), patch.object(A.time, "time", return_value=start) as clock,
                  conditions(arm) if ablation else nullcontext(),
                  programme(A, routes, args.ring), patch.object(A, "ROUTES", {key: A.ROUTES[key] for key in routes})):
                staff, _, _, _, _ = setup(A)
                headers = enable(A, staff)
                user_settings = A.settings() | {D.SETTING: active, commodity_catalog.SETTING: True, cargo_tariffs.SETTING: True}
                catalogue = json_ok(staff.get(PROGRAMMES))
                body = review_body("R1") | {"types": ["B748F"]}
                if args.ring:
                    body["stops"] = [dict(kind="commercial", minutes=120) for _ in routes[:-1]]
                json_ok(staff.post(PROGRAMMES, headers={"X-Programme-CSRF": catalogue["csrf"]}, json=body))
                with closing(A.db()) as con, con:
                    con.execute("UPDATE mx_control SET enabled=1")
                    aircraft = [row["reg"] for row in con.execute("SELECT reg FROM airframes WHERE type='B748F' ORDER BY reg LIMIT 3")]
                    assert len(aircraft) == 2, aircraft
                    con.execute("""UPDATE airframes SET location=?,status='Available',updated=?
                        WHERE reg IN (?,?)""", (home, start, *aircraft))
                planned, misses, worker_cycles = [], [], []
                min_turns = []

                def advance(until):
                    for _ in range(240):
                        with closing(A.db()) as con:
                            due = con.execute("""SELECT MIN(due_at) FROM (
                                SELECT next_at due_at FROM otto_flights WHERE status IN ('Committed','Enroute','Settling')
                                UNION ALL SELECT next_at FROM otto_rotation_dispatch WHERE status='ground')""").fetchone()[0]
                        if due is None or due > until:
                            clock.return_value = until
                            return
                        clock.return_value = max(due, clock.return_value)
                        timing = {}
                        count, errors = otto.advance(A.db, A.app.logger, clock, context=vars(A), metrics=timing)
                        worker_cycles.append(timing)
                        if errors or not count:
                            raise RuntimeError(f"Rotation worker failed to advance at {clock.return_value}")

                with patch.object(A, "settings", return_value=user_settings):
                    for day in duty_days:
                        depart = start + day * DAY
                        advance(depart)
                        A.stock_cargo_orders(background=True)
                        choices = json_ok(staff.get(ROTATIONS))["opportunities"]
                        duty = next((item for item in choices if item["legacy_source"]["id"] == "R1"), None)
                        if duty is None:
                            misses.append(dict(day=day, issue="No published duty available"))
                            continue
                        reasons = []
                        for registration in aircraft:
                            if registration not in {tail["reg"] for tail in duty["tails"]}:
                                with closing(A.db()) as con:
                                    frame = con.execute("SELECT location,status FROM airframes WHERE reg=?", (registration,)).fetchone()
                                    reasons.append(dict(registration=registration, **dict(frame)))
                                continue
                            release = dict(rotation=duty["id"], registration=registration, planning_method="estimated")
                            preview = staff.post(ROTATIONS, headers=headers, json=release | {"action": "review"})
                            if preview.status_code != 200:
                                reasons.append(dict(registration=registration, issue=preview.get_json()))
                                continue
                            committed = staff.post(ROTATIONS, headers=headers, json=release | {
                                "action": "dispatch", "review": preview.get_json()["review"], "confirmed": True,
                                "request_key": f"stage-747-{day}"})
                            if committed.status_code != 200:
                                reasons.append(dict(registration=registration, issue=committed.get_json()))
                                continue
                            planned.append(dict(day=day, duty=duty["id"], tail=registration))
                            break
                        else:
                            misses.append(dict(day=day, issue=reasons))
                    advance(start + 17 * DAY)
                with closing(A.db()) as con:
                    for p in planned:
                        movements = list(con.execute("""SELECT f.dep,f.arr,f.out_at,f.in_at,f.payload_lbs,
                                f.revenue,f.cost,f.status,f.registration,f.detail,f.settlement
                            FROM soc_rotation_automated_execution e JOIN otto_flights f ON f.id=e.operation
                            WHERE e.instance=? ORDER BY e.sector""", (p["duty"],)))
                        p["legs"] = [dict({key: row[key] for key in row.keys() if key not in ("detail", "settlement")},
                        gross_lbs=json.loads(row["detail"])["booking"]["dispatch"]["weights"]["payload_lbs"],
                        allowance_lbs=json.loads(row["detail"])["room_lbs"],
                            expense_basis=(json.loads(row["settlement"] or "{}").get("costs") or {}))
                            for row in movements]
                        assert all(leg["registration"] == p["tail"] for leg in p["legs"])
                        min_turns.extend((b["out_at"]-a["in_at"])/60 for a,b in zip(p["legs"],p["legs"][1:]))
                    intake = con.execute("""SELECT COUNT(*),COALESCE(SUM(gross_weight_lbs),0),SUM(status LIKE 'DELIVERED%')
                        FROM cargo_shipments WHERE json_extract(data,'$.departure_cargo') IS NOT NULL""").fetchone()
                    warehouse = dict(con.execute("""SELECT
                        COUNT(DISTINCT CASE WHEN m.event_type='FLIGHT_ARRIVAL' AND m.status LIKE 'DELIVERED%'
                            THEN m.shipment_id END) delivered,
                        COUNT(DISTINCT CASE WHEN m.event_type='ORDER_WITHDRAWN' THEN m.shipment_id END) expired,
                        COUNT(CASE WHEN m.event_type='FLIGHT_ARRIVAL' AND m.status='AT_STATION'
                            AND NOT COALESCE(json_extract(m.details,'$.retained_aboard'),0)
                            AND NOT COALESCE(json_extract(m.details,'$.otto_routing.technical_stop'),0) THEN 1 END) transfers
                        FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
                        WHERE NOT COALESCE(json_extract(s.data,'$.non_commercial'),0)""").fetchone())
                results.append(dict(enabled=active, ablation_arm=arm if ablation else None,
                    days=14, route_ids=routes, intended_duties=len(duty_days), duty=planned, no_dispatch=misses, warehouse=warehouse,
                    departure_awbs=intake[0], departure_lbs=intake[1], delivered_departure_awbs=intake[2],
                    maintenance_enabled=True, available_tails=aircraft, minimum_turn_min=min(min_turns, default=None),
                    unused_tail_allocation_included=False, worker_cycles=worker_cycles))
                print(arm, len(planned), len(misses), min(min_turns, default=None), flush=True)
    args.output.write_text(json.dumps(results, indent=2)+"\n")


if __name__ == "__main__":
    main()
