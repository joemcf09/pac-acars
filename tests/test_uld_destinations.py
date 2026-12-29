"""Matched release and custody comparisons for destination-aware ULD packing."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from statistics import median
from time import process_time
from unittest.mock import patch

from otto_fixtures import dispatch_body, policy, stock, submit
from test_otto_loadsheet import enable_unified_cargo
from test_soc_operations import setup
from test_staff_schedules import URL, json_ok
from test_uld_lifecycle import stock_items
from tools.uld_packing_comparison import awb_item
import uld_load


@contextmanager
def destination_order(enabled):
    token = uld_load.destination_preference.set(enabled)
    strategy = uld_load.packing_strategy.set("first_fit")
    try:
        yield
    finally:
        uld_load.destination_preference.reset(token)
        uld_load.packing_strategy.reset(strategy)


def mixed_load(code, origin, unload, onward, *, technical=None):
    profile = uld_load.profile(code)
    first = [profile[name] for name in ("M01", "M02")]
    capacity = min(uld_load.group_limits(p, p["equipment"][0])[2] for p in first)
    items = []
    for index, (final, fraction) in enumerate(((unload, .60), (onward, .60), (onward, .25), (unload, .25)), 1):
        item = awb_item(index, [700], round(capacity * fraction, 5), origin=origin, destination=final)
        stops = ([technical] if technical else []) + [unload] + ([onward] if final != unload else [])
        item["data"]["organic_export_path"] = stops
        items.append(item)
    return items


def assignment(load):
    return [(p["pos"], tuple(a["awb"] for a in p["allocations"])) for p in load["positions"]]


def metrics(sheet, release=None):
    positions, totals = sheet["positions"], sheet["totals"]
    finals = {s["awb"]: s["destination"]["icao"] for s in sheet["shipments"]}
    grouped = [{finals[allocation["awb"]] for allocation in p["allocations"]} for p in positions]
    return dict(positions=len(positions), freight_lbs=totals["weight_lbs"],
                loaded_lbs=totals["loaded_payload_lbs"], tare_lbs=totals["uld_tare_lbs"],
                mean_position_weight_pct=sum(100 * p["loaded_weight_lbs"] / p["gross_limit_lbs"] for p in positions) / len(positions),
                mean_position_cube_pct=sum(100 * p["volume_m3"] / p["volume_limit_m3"] for p in positions) / len(positions),
                single_destination_ulds=sum(len(f) == 1 for f in grouped),
                mixed_destination_ulds=sum(len(f) > 1 for f in grouped),
                accepted_awbs=[s["awb"] for s in sheet["shipments"]],
                **(dict(estimated_sector_contribution=release["profit"], estimated_revenue=release["revenue"],
                        estimated_cost=release["cost"]) if release else {}))


def compare_pair(prior, candidate):
    for field in ("positions", "freight_lbs", "loaded_lbs", "tare_lbs", "accepted_awbs",
                  "estimated_sector_contribution", "estimated_revenue", "estimated_cost"):
        assert prior[field] == candidate[field], (field, prior, candidate)
    assert candidate["mixed_destination_ulds"] < prior["mixed_destination_ulds"]


def normal_releases(app, staff, pilot, headers, route, code, onward, now):
    source = app.ROUTES[route]
    origin, unload = source["origin"]["icao"], source["destination"]["icao"]
    items = mixed_load(code, origin, unload, onward)
    excluded = awb_item(7, [700], 1.25, origin=origin, destination=unload)
    excluded["data"]["unit_details"][0]["verified_piece_dimensions_cm"] = [[1500, 250, 130]]
    records, _, _ = stock_items(app, now, [*items, excluded], code)
    frame = records[0][0]
    awbs = [r[2] for r in records[:4]]
    ids = [r[1] for r in records[:4]]
    human = dict(mission_id=route, aircraft=code, airframe=frame)
    automatic = dict(dispatch_body(route, records[0]), cargo_ids=None)
    result = {}
    for label, enabled in (("first_fit", False), ("destination_aware", True)):
        with destination_order(enabled):
            samples = []
            for _ in range(5):
                began = process_time()
                auto = json_ok(pilot.post("/api/plan/loadsheet", json=human))
                samples.append((process_time() - began) * 1000)
            assert auto["cargo_transfer_ids"] == ids
            manual = json_ok(pilot.post("/api/plan/loadsheet", json=dict(human, cargo_transfer_ids=ids)))
            quote = json_ok(staff.post("/api/staff/otto/dispatch", headers=headers, json=dict(automatic, action="preview")))
            assert assignment(auto) == assignment(manual) == assignment(quote["loadsheet"])
            assert [s["awb"] for s in quote["loadsheet"]["shipments"]] == awbs
            rejected = staff.post("/api/staff/otto/loadsheet", headers=headers,
                                  json=dict(automatic, cargo_ids=[*ids, records[-1][1]]))
            assert rejected.status_code == 409 and "position_envelope" == rejected.json["loading"]["reason"]
            result[label] = dict(metrics(quote["loadsheet"], quote), median_human_preview_cpu_ms=round(median(samples), 2),
                                 rejected_awbs=rejected.json["loading"]["awbs"], rejection_reason=rejected.json["loading"]["reason"])
    compare_pair(result["first_fit"], result["destination_aware"])
    assert result["first_fit"]["rejected_awbs"] == result["destination_aware"]["rejected_awbs"] == [records[-1][2]]
    with closing(app.db()) as con, con:
        con.executemany("UPDATE cargo_shipments SET status='WITHDRAWN' WHERE id=?", [(r[1],) for r in records])
    return dict(route=f"{origin}–{unload}", aircraft=code, onward=onward, **result)


def publish_pacific(app, staff, day):
    from test_soc_rotations import definitions, services

    refs, headers = services(app, staff, day, "basic")
    feeders = {}
    for index, (route, code) in enumerate((("PAC1022", "B738F"), ("PAC1130", "B763F"))):
        source = app.ROUTES[route]
        terms = dict(name=source["title"], namespace="SOC", basis="utc", start=day.isoformat(),
                     scheduling_model="basic", aircraft_assignment="restricted", numbers={"basic":5600+index},
                     legs=[dict(route=route, origin=source["origin"]["icao"], destination=source["destination"]["icao"],
                                block=source["target_block_min"], types=[code])])
        service = json_ok(staff.post(URL + "/drafts", json=dict(terms=terms), headers=headers), 201)
        command = dict(selection=[service], effective=day.isoformat())
        preview = json_ok(staff.post(URL + "/publication-preview", json=command, headers=headers))
        json_ok(staff.post(URL + "/publish", json=dict(command, token=preview["token"]), headers=headers))
        feeders[source["origin"]["icao"]] = (service["id"], code)
    rotations = definitions(staff, refs, headers, day)
    return rotations, feeders


def through_rotation(app, staff, headers, clock, instance, unload, onward, feeder):
    import cargo_revenue
    import otto
    import schedule_basic

    code = "B77F"
    records, cents, _ = stock_items(app, clock.return_value,
                                    mixed_load(code, "VHHH", unload, onward, technical="PANC"), code)
    awbs = [r[2] for r in records]
    body = dict(rotation=instance, registration=records[0][0], planning_method="auto", confirmed=True, request_key=unload)
    path = "/api/staff/otto/rotations"
    comparison = {}
    for label, enabled in (("first_fit", False), ("destination_aware", True)):
        with destination_order(enabled):
            reviewed = json_ok(staff.post(path, headers=headers, json=dict(body, action="review")))
            sheet = reviewed["release"]["loadsheet"]
            assert sheet["commercial_unload"] == unload
            comparison[label] = metrics(sheet, reviewed["release"])
            assert comparison[label]["accepted_awbs"] == awbs
    compare_pair(comparison["first_fit"], comparison["destination_aware"])
    with destination_order(True):
        json_ok(staff.post(path, headers=headers, json=dict(body, action="dispatch", review=reviewed["review"])))
        otto.advance(app.db, app.app.logger, clock=clock, context=vars(app))

    def active_flight():
        with closing(app.db()) as con:
            return dict(con.execute("""SELECT f.* FROM otto_rotation_dispatch r JOIN otto_flights f ON r.flight=f.id
                WHERE r.instance=?""", (instance,)).fetchone())

    first = active_flight()
    clock.return_value = first["in_at"] + 1
    otto.advance(app.db, app.app.logger, clock=clock, context=vars(app))
    with closing(app.db()) as con:
        for _, sid, _ in records:
            entry = cargo_revenue.diagnostic(con, sid)
            assert (entry["station"], entry["status"], entry["recognized_cents"]) == ("PANC", "BOOKED", 0)
        next_at = con.execute("SELECT next_at FROM otto_rotation_dispatch WHERE instance=?", (instance,)).fetchone()[0]
    clock.return_value = next_at
    otto.advance(app.db, app.app.logger, clock=clock, context=vars(app))
    second = active_flight()
    assert second["id"] != first["id"]
    trunk, retained = (json.loads(leg["detail"])["booking"]["dispatch"] for leg in (first, second))
    assert retained["retained_buildup"]
    assert {p["pos"]:p for p in retained["positions"]} == {p["pos"]:p for p in trunk["positions"]}
    clock.return_value = second["in_at"] + 1
    otto.advance(app.db, app.app.logger, clock=clock, context=vars(app))
    onward_indices = {1, 2}
    with closing(app.db()) as con:
        for index, (_, sid, awb) in enumerate(records):
            entry = cargo_revenue.diagnostic(con, sid)
            assert (entry["station"], entry["awb"]) == (unload, awb)
            assert entry["status"] == ("AT_STATION" if index in onward_indices else "DELIVERED")
        sectors = [dict(con.execute("SELECT revenue,cost FROM otto_flights WHERE id=?", (leg["id"],)).fetchone())
                   for leg in (first, second)]
        assert sectors[0]["revenue"] == 0
    clock.return_value += 2
    service, feeder_code = feeder
    frame = stock(app, 1, now=clock.return_value, origin=unload, destination=onward, aircraft=feeder_code)[0]
    flight, _, quote = submit(staff, headers["X-Otto-Confirmation"],
        dict(dispatch_body(f"{schedule_basic.PREFIX}{service}", frame, network="soc"),
             cargo_ids=[records[i][1] for i in sorted(onward_indices)]))
    clock.return_value = quote["planned_out"] + 1
    otto.advance(app.db, app.app.logger, clock=clock, context=vars(app))
    clock.return_value = quote["planned_in"] + 1
    otto.advance(app.db, app.app.logger, clock=clock, context=vars(app))
    assert otto.advance(app.db, app.app.logger, clock=clock, context=vars(app)) == (0, 0)
    with closing(app.db()) as con:
        recognized = 0
        for index, (_, sid, awb) in enumerate(records):
            entry = cargo_revenue.diagnostic(con, sid)
            assert entry["awb"] == awb
            assert entry["station"] == (onward if index in onward_indices else unload)
            assert entry["status"] == "DELIVERED" and entry["remaining_cents"] == 0
            assert entry["recognized_cents"] == entry["terms"]["maximum_cents"]
            effects = [effect["operation"] for effect in entry["effects"]]
            assert effects == [f"OTTO:{second['id']}"] + ([f"OTTO:{flight}"] if index in onward_indices else [])
            recognized += entry["recognized_cents"]
        assert recognized == cents
        sectors.append(dict(con.execute("SELECT revenue,cost FROM otto_flights WHERE id=?", (flight,)).fetchone()))
    return dict(route=f"VHHH–PANC–{unload}", aircraft=code, onward=onward,
                recognized_awb_cents=recognized, completed_sectors=sectors, **comparison)


def test_destination_aware_mixed_network():
    import app

    day = datetime.now(timezone.utc).date()
    at = datetime.combine(day, datetime.min.time(), timezone.utc).timestamp() + 60
    with patch.object(app.time, "time", return_value=at) as clock:
        staff, pilot, *_ = setup(app, enforce_airframes=True, volumetric_loading=True)
        enable_unified_cargo(staff)
        headers = {"X-Otto-Confirmation": policy(staff, True, 20)}
        short = dict(app.ROUTES["PAC1022"], id="PAC9891", title="Synthetic Louisville feeder",
                     destination=app.airport_obj("KSDF"), target_block_min=65)
        fixtures = (("PAC1002", "B738F", "KAFW"), ("PAC1002", "B752F", "KAFW"), ("PAC1002", "B763F", "KAFW"),
                    ("PAC9891", "B738F", "KDEN"), ("PAC1086", "MD11F", "KCVG"), ("PAC7003", "MD11F", "KCVG"),
                    ("PAC7014", "B77F", "RKSI"))
        with patch.dict(app.ROUTES, PAC9891=short):
            direct = [normal_releases(app, staff, pilot, headers, route, code, onward, clock.return_value)
                      for route, code, onward in fixtures]
        rotations, feeders = publish_pacific(app, staff, day)
        through = [through_rotation(app, staff, headers, clock, f"{rotation['id']}:{day}", unload, onward, feeders[unload])
                   for (rotation, _), unload, onward in zip(rotations, ("KCVG", "KLAX"), ("KCLT", "KORD"), strict=True)]
    if output := os.environ.get("PAC_ULD_DESTINATION_REPORT"):
        Path(output).write_text(json.dumps(dict(releases=direct, rotations=through), indent=2, sort_keys=True) + "\n")
