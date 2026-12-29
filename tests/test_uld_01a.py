"""Matched dispatch, commodity and fleet regressions for partial ULD consolidation."""
from contextlib import closing, contextmanager
from decimal import Decimal
import json
import os
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch

import pytest

import cargo_manifest
import dispatch
from otto_fixtures import dispatch_body, policy, simbrief_document, submit
from test_otto_loadsheet import enable_unified_cargo
from test_soc_operations import setup
from test_staff_schedules import json_ok
from test_uld_destinations import metrics
from test_uld_lifecycle import stock_items
from tools.audit_uld_classification import prevalence
from tools.uld_packing_comparison import FLEET, awb_item, manifest
import uld_load

API = "/api/staff/otto"


@contextmanager
def strategy(name):
    token = uld_load.packing_strategy.set(name)
    try:
        yield
    finally:
        uld_load.packing_strategy.reset(token)


def parcel(index, weight, cube, *, origin="KJFK", destination="KLAX", pieces=20, **extra):
    item = awb_item(index, [weight], cube, origin=origin, destination=destination, **extra)
    item["pieces"] = item["data"]["pieces"] = item["data"]["unit_details"][0]["pieces"] = pieces
    return item


def check_quantities(items, load):
    assert len(load["shipments"]) == len(items)
    for item, row in zip(items, load["shipments"], strict=True):
        assert (row["awb"], row["destination"]["icao"], row["awb_doc"]["chg_kg"], row["awb_doc"]["vol_m3"]) == (
            item["awb"], item["destination"], item["data"]["awb_doc"]["chg_kg"], item["data"]["awb_doc"]["vol_m3"])
        assert not cargo_manifest.problem(dict(item, data=row))
        measured = sum(Decimal(str(p["volume_m3"])) for p in uld_load.awb_units(load["positions"], item["awb"]))
        assert measured == Decimal(str(row["awb_doc"]["vol_m3"]))
    weight_by_hold = {}
    limits = load["uld_position_limits"]
    for p in load["positions"]:
        hold = limits[p["pos"]]["compartment"]
        approved = limits[p["pos"]]["equipment"][p["uld"]]
        assert p["loaded_weight_lbs"] == cargo_manifest.total((p["weight_lbs"], p["tare_lbs"]))
        assert p["tare_lbs"] == approved["tare_lbs"]
        assert p["loaded_weight_lbs"] <= approved["gross_lbs"]
        assert p["volume_m3"] <= approved["cube_m3"]
        weight_by_hold.setdefault(hold, []).append(p["loaded_weight_lbs"])
    for hold, weights in weight_by_hold.items():
        assert cargo_manifest.total(weights) <= load["uld_compartment_limits"][hold]["gross_lbs"]
    assert cargo_manifest.total(p["tare_lbs"] for p in load["positions"]) == load["totals"]["uld_tare_lbs"]


@pytest.mark.parametrize("code", sorted(FLEET))
@pytest.mark.parametrize("limiter", ("weight", "volume"))
def test_fleet_whole_piece_partial_fills(code, limiter):
    layout = uld_load.profile(code)
    first, second = list(layout.values())[:2]
    first_gross, first_tare, cube_first = uld_load.group_limits(first, first["equipment"][0])
    second_gross, second_tare, cube_second = uld_load.group_limits(second, second["equipment"][0])
    if limiter == "volume":
        weights = [700] * 3
        cubes = [round(cube_first * .75, 5), round(cube_second * .50, 5), round(cube_second * .54, 5)]
    else:
        weights = [int((first_gross - first_tare) * .75), int((second_gross - second_tare) * .50),
                   int((second_gross - second_tare) * .54)]
        cubes = [.6] * 3
    items = [parcel(i, weight, cube) for i, (weight, cube) in enumerate(zip(weights, cubes, strict=True))]
    protected = parcel(4, 675, .5, shc=("ECC", "RMD"))
    protected["data"]["unit_details"][0]["dg_entry"] = dict(un="ID8000", imp="RMD", name="Consumer commodity")
    items.append(protected)
    result = {}
    for name in ("first_fit", "partial", "best_fit"):
        with strategy(name):
            result[name] = manifest(items, code=code)
        check_quantities(items, result[name])
        dg = result[name]["dg"]
        assert len(dg) == 1 and dg[0]["un"] == "ID8000"
        protected_position = next(p for p in result[name]["positions"] if p["pos"] == dg[0]["pos"])
        assert len(protected_position["allocations"]) == 1
        assert protected_position["consolidation_restriction"] == "dangerous_goods"
    assert len(result["partial"]["positions"]) < len(result["first_fit"]["positions"])
    assert len(result["best_fit"]["positions"]) <= len(result["partial"]["positions"])
    assert result["best_fit"]["totals"]["uld_tare_lbs"] <= result["first_fit"]["totals"]["uld_tare_lbs"]
    assert any(len(list(uld_load.awb_units(result["partial"]["positions"], item["awb"]))) > 1 for item in items[:3])


def test_special_and_legacy_eligibility():
    item = parcel(1, 400, 1)
    item["data"].update(order=True)
    item["security_status"] = "SCO"
    item["data"].pop("unified_persistent_cargo")
    item["data"].pop("packaging_state")
    source = item["data"]["unit_details"][0]
    assert uld_load.restriction(item, source) is None
    for flags, reason in (({"handling": ["ECC", "RMD"]}, "dangerous_goods"),
                          ({"acmi": {"provider": "Partner"}}, "external_custody"),
                          ({"packaging_state": "sealed"}, "sealed"), ({"shc": ["PIL"]}, "special_handling")):
        guarded = dict(item, data=dict(item["data"], **flags))
        assert uld_load.restriction(guarded, source) == reason
    assert uld_load.restriction(dict(item, booking_key="INTERLINE:local"), source) == "external_custody"
    assert uld_load.restriction(dict(item, claimed_by_me=True), source) == "pilot_hold"
    assert uld_load.restriction(dict(item, routing={"classification": "partner"}), source) == "external_custody"
    a = manifest([item, parcel(2, 600, .5)], code="B744F")
    assert len(a["positions"]) == 1
    for separation in ({"truck": True}, {"routing": {"unload_station": "KONT"}}):
        assert len(manifest([item, dict(parcel(2, 600, .5), **separation)], code="B744F")["positions"]) == 2
    assert dispatch.pool_for("E-commerce parcels", "Scheduled") == [("E-commerce parcels", ["ECC"], None)]
    assert all(item[0] != "E-commerce parcels" for item in dispatch.pool_for("Cross-border farm produce", "Scheduled"))
    assert any(row[2] == "paint" for row in dispatch.pool_for("E-commerce parcels and paints", "Scheduled"))
    assert dispatch.DG["id8000"]["imp"] == "RMD"


def test_legacy_booked_dg_survives_a_catalogue_change():
    import app

    route = dict(app.ROUTES["PAC7005"], payload_lbs=12_000)
    booking = dict(mission=route, aircraft="B744F", flight_number=route["id"], manifest_seed="legacy DG",
                   requested_at=1798512000)
    captain = dict(id="FIXTURE", name="Fixture")
    old_pool = [("E-commerce parcels", ["ECC"], "id8000")]
    with patch.object(dispatch, "pool_for", return_value=old_pool):
        previous = dispatch.generate(booking, FLEET, captain)
    assert previous["dg"] and all(entry["un"] == "ID8000" for entry in previous["dg"])
    amended = dict(booking, dispatch=previous, ofp=dict(payload_lbs=previous["weights"]["payload_lbs"],
                                                        request_id="matched-amendment"))
    updated = app.build_dispatch_with_transfers(amended, [], room_lbs=100_000, captain=captain)
    assert updated["ofp_id"] == "matched-amendment"
    for key in ("positions", "shipments", "dg", "totals"):
        assert updated[key] == previous[key]


def test_bounded_retry_frees_a_mixed_destination_position():
    inputs = ((900, 6.7, 9, "KONT"), (4900, 8.0, 2, "KLAX"), (5300, 3.7, 1, "KLAX"),
              (1900, 8.3, 2, "KONT"), (3000, 11.6, 3, "KONT"), (1600, 6.3, 7, "KONT"),
              (4800, 10.6, 1, "KLAX"))
    items = [parcel(i, weight, cube, pieces=pieces, destination=final)
             for i, (weight, cube, pieces, final) in enumerate(inputs, 1)]
    for name, expected in (("first_fit", 5), ("partial", 5), ("best_fit", 4)):
        with strategy(name):
            load = manifest(items, code="B763F")
        assert load["totals"]["units"] == expected
        check_quantities(items, load)


def shanghai_stock(generation):
    """Reconstruct aggregate totals with synthetic source groups and AWBs."""
    sizes = [3, 3, 3, 1, 5, 5, 5, 5, 5, 4]
    weights = [2500] * 6 + [2393] * 3 + [3260] + [2393] * 29
    weights[-1] += 94_849 - sum(weights)
    pieces = [12] * 39
    pieces[9] = 19
    for index in (0, 1, 2, 3, 4, 5, 6, 7, 8, 10):
        pieces[index] -= 1
    groups = iter(zip(weights, pieces, strict=True))
    awb_weights, awb_pieces = [], []
    for size in sizes:
        w, p = zip(*(next(groups) for _ in range(size)), strict=True)
        awb_weights.append(w)
        awb_pieces.append(p)
    assert sum(pieces) == 465
    other_cubes = uld_load.shares(226.07, [Decimal(sum(w)) for i, w in enumerate(awb_weights) if i not in (0, 1, 3)])
    other_cubes = iter(other_cubes)
    items = []
    for index, (w, p) in enumerate(zip(awb_weights, awb_pieces, strict=True)):
        cube = 33.45 if index < 2 else 11.53 if index == 3 else float(next(other_cubes))
        if index < 2:
            contents, codes, dg = "General cargo", ["GEN"], None
        elif index == 8:
            contents, codes, dg = "Declared consumer commodity", ["RMD"], "id8000"
        elif index == 9:
            contents, codes, dg = "Paint", ["RFL"], "paint"
        else:
            contents, codes, dg = dispatch.pool_for("E-commerce parcels", "Scheduled")[0]
            # A separate replay of newly generated freight under the former catalogue.
            dg = "id8000" if generation == "historical" else dg
        if dg:
            codes = [*codes, dispatch.DG[dg]["imp"]] if dispatch.DG[dg]["imp"] not in codes else codes
        item = awb_item(index, w, cube, origin="ZSPD", destination="PANC", shc=codes)
        item.update(pieces=sum(p))
        item["data"].update(pieces=sum(p), contents=contents)
        for unit, count in zip(item["data"]["unit_details"], p, strict=True):
            unit.update(pieces=count, contents=contents)
            if dg:
                entry = dispatch.DG[dg]
                unit.update(dg=entry["imp"], dg_entry={key: entry[key] for key in ("un", "name", "cls", "imp")}
                            | {"pieces": 2, "net": "10 kg", "cao": False})
        items.append(item)
    return items


def test_shanghai_replays_and_klax_dispatch(tmp_path):
    from datetime import datetime, timezone
    import sqlite3
    import app
    import otto

    now = datetime(2026, 12, 28, 15, tzinfo=timezone.utc).timestamp()
    learned = app.learned_dow

    def shanghai_dow(code, *args, **kwargs):
        if code == "B744F":
            return {"dow": dispatch.LIMITS[code][0] - FLEET[code]["max_payload_lbs"] + 11_300, "flights": 1}
        return learned(code, *args, **kwargs)

    with patch.object(app.time, "time", return_value=now), patch.object(app, "learned_dow", shanghai_dow):
        staff, pilot, *_ = setup(app, enforce_airframes=True, volumetric_loading=True)
        enable_unified_cargo(staff)
        headers = {"X-Otto-Confirmation": policy(staff, True, 20)}
        comparisons = {}
        for generation in ("historical", "corrected"):
            items = shanghai_stock(generation)
            records, _, _ = stock_items(app, now, items, "B744F")
            with closing(app.db()) as con, con:
                frame = records[0][0]
                con.execute("UPDATE airframes SET reg='N107PC' WHERE reg=?", (frame,))
                for item, (_, sid, _) in zip(items, records, strict=True):
                    con.execute("UPDATE cargo_shipments SET commodity=?, handling=? WHERE id=?",
                                (item["data"]["contents"], json.dumps(item["data"]["shc"]), sid))
            packet = dict(dispatch_body("PAC7005", ("N107PC", *records[0][1:])), cargo_ids=[r[1] for r in records])
            for packing in ("first_fit", "partial", "best_fit"):
                with strategy(packing):
                    observations = []
                    for _ in range(3):
                        began = perf_counter()
                        preliminary = json_ok(staff.post(API + "/loadsheet", json=packet, headers=headers))["loadsheet"]
                        observations.append((perf_counter() - began) * 1000)
                    quote = json_ok(staff.post(API + "/dispatch", json=dict(packet, action="preview"), headers=headers))
                assert preliminary == quote["loadsheet"]
                assert preliminary["totals"]["weight_lbs"] == 94_849
                assert preliminary["totals"]["pieces"] == 465
                assert preliminary["volume_m3"] == pytest.approx(304.5)
                assert preliminary["available_volume_m3"] == pytest.approx(663.760417)
                assert preliminary["room_lbs"] == 237_800
                assert [s["awb"] for s in preliminary["shipments"]] == [r[2] for r in records]
                assert preliminary["cargo_weights"]["chargeable_kg"] == pytest.approx(
                    sum(item["data"]["awb_doc"]["chg_kg"] for item in items), rel=.001)
                if (generation, packing) == ("historical", "first_fit"):
                    assert preliminary["totals"]["units"] == 39 and preliminary["totals"]["uld_tare_lbs"] == 10_324
                    tenth = next(p for p in preliminary["positions"] if p["pos"] == "M10")
                    assert (tenth["uld"], tenth["weight_lbs"], tenth["volume_m3"], tenth["pieces"]) == ("PMC", 3260, 11.53, 19)
                    assert preliminary["consolidation"]["positions"]["M10"]["restriction"] == uld_load.RESTRICTIONS["dangerous_goods"]
                comparisons[generation, packing] = dict(metrics(preliminary, quote), median_preview_ms=round(median(observations), 2),
                    usable_aircraft_m3=preliminary["available_volume_m3"], payload_room_lbs=preliminary["room_lbs"],
                    weight_utilization_pct=100 * preliminary["figures"]["payload"] / preliminary["room_lbs"],
                    volume_utilization_pct=100 * preliminary["volume_m3"] / preliminary["available_volume_m3"])
            with closing(app.db()) as con, con:
                con.execute("UPDATE airframes SET reg=? WHERE reg='N107PC'", (frame,))
                con.executemany("UPDATE cargo_shipments SET status='WITHDRAWN' WHERE id=?", [(r[1],) for r in records])
        backup = tmp_path / "classification.sqlite"
        with closing(app.db()) as source, closing(sqlite3.connect(backup)) as copy:
            source.backup(copy)
        audit = prevalence(backup)
        assert audit["origin"]["ZSPD"]["id8000"] == 8
        assert audit["origin_commodity"]["ZSPD / E-commerce parcels"]["id8000"] == 6
        assert audit["origin_commodity"]["ZSPD / E-commerce parcels"]["ecc_without_dg"] == 6
        assert audit["origin"]["ZSPD"]["other_dg"] == 2
        assert audit["origin_region"]["AS"]["awbs"] == 20
        baseline = comparisons["historical", "first_fit"]
        partial = comparisons["historical", "partial"]
        corrected = comparisons["corrected", "first_fit"]
        combined = comparisons["corrected", "best_fit"]
        assert combined["positions"] < min(corrected["positions"], partial["positions"]) < baseline["positions"]
        assert combined["tare_lbs"] < min(corrected["tare_lbs"], partial["tare_lbs"]) < baseline["tare_lbs"]

        route = dict(app.ROUTES["PAC1002"], id="PAC9892", title="Isolated transcontinental cargo",
                     origin=app.airport_obj("KJFK"), destination=app.airport_obj("KLAX"), aircraft=["B763F"],
                     target_block_min=340)
        items = [parcel(index, 1000, cube) for index, cube in enumerate((10.8, 7.2, 7.8, .9, .8))]
        # Two legacy orders have genuine measured cube and ordinary handling.
        for item in items[:2]:
            item["data"].pop("unified_persistent_cargo")
            item["data"].pop("packaging_state")
        records, _, _ = stock_items(app, now, items, "B763F")
        ids = [r[1] for r in records]
        packet = dispatch_body(route["id"], records[0])
        with patch.dict(app.ROUTES, {route["id"]: route}):
            counts = {}
            for packing in ("first_fit", "partial", "best_fit"):
                with strategy(packing):
                    prefixes = [json_ok(staff.post(API + "/loadsheet", headers=headers, json=dict(packet, cargo_ids=ids[:n])))["loadsheet"]
                                for n in range(1, len(ids) + 1)]
                    otto_auto = json_ok(staff.post(API + "/loadsheet", headers=headers, json=dict(packet, cargo_ids=None)))
                    human = dict(mission_id=route["id"], aircraft="B763F", airframe=records[0][0])
                    human_auto = json_ok(pilot.post("/api/plan/loadsheet", json=human))
                    human_manual = json_ok(pilot.post("/api/plan/loadsheet", json=dict(human, cargo_transfer_ids=ids)))
                assert otto_auto["cargo_ids"] == human_auto["cargo_transfer_ids"] == ids
                assert prefixes[-1] == otto_auto["loadsheet"]
                match = lambda sheet: [{k: p[k] for k in ("pos", "uld", "weight_lbs", "pieces", "allocations", "tare_lbs")}
                                       for p in sheet["positions"]]
                assert match(prefixes[-1]) == match(human_auto) == match(human_manual)
                counts[packing] = [sheet["totals"]["units"] for sheet in prefixes]
            assert counts["best_fit"] == [1, 2, 2, 2, 2]
            assert counts["first_fit"] == [1, 2, 3, 3, 3]
            unscheduled = dict(network="positioning", registration=records[0][0], destination="KLAX",
                               loading_mode="commercial", cargo_ids=ids, planning_method="estimated")
            planned = json_ok(staff.post(API + "/plan", headers=headers, json=dict(unscheduled, action="route")))
            assert len(planned["route"]["sectors"]) == 1
            unscheduled["route_token"] = planned["token"]
            unscheduled_load = json_ok(staff.post(API + "/loadsheet", headers=headers, json=unscheduled))["sectors"][0]["loadsheet"]
            assert match(unscheduled_load) == match(prefixes[-1])
            unscheduled_quote = json_ok(staff.post(API + "/dispatch", headers=headers, json=dict(unscheduled, action="preview")))
            assert unscheduled_quote["positioning"]["sectors"][0]["loadsheet"] == unscheduled_load
            flight, _, quote = submit(staff, headers["X-Otto-Confirmation"], dict(packet, cargo_ids=ids))
            assert quote["loadsheet"] == prefixes[-1]
            assert json_ok(staff.get(API + f"/{flight}"))["release"]["loadsheet"] == prefixes[-1]
            human_records, _, _ = stock_items(app, now, items, "B763F")
            human_ids = [r[1] for r in human_records]
            human = dict(mission_id=route["id"], aircraft="B763F", airframe=human_records[0][0],
                         cargo_transfer_ids=human_ids)
            planned_human = json_ok(pilot.post("/api/plan/loadsheet", json=human))
            booked = json_ok(pilot.post("/api/booking", json=dict(human, manifest_seed=planned_human["seed"])))
            assert booked["dispatch"]["positions"] == [
                {k: v for k, v in p.items() if k not in ("transfer", "key")} for p in planned_human["positions"]]
            raw = simbrief_document(app, route["id"], human_records[0][0], "B763F",
                                    booked["dispatch"]["weights"]["payload_lbs"], now)
            # A later OFP import must use the booked cargo even if the available
            # packing algorithm would now choose a different representation.
            with strategy("first_fit"):
                json_ok(pilot.post("/api/acars/app/ofp", json=dict(raw=json.dumps(raw))))
            saved = json_ok(pilot.get("/api/dispatch"))
            assert saved["positions"] == booked["dispatch"]["positions"]
            assert saved["shipments"] == booked["dispatch"]["shipments"]
            assert otto.advance(app.db, app.app.logger, lambda: quote["planned_in"] + 1) == (3, 0)
            direct_records, _, _ = stock_items(app, now, items, "B763F")
            direct = dict(unscheduled, registration=direct_records[0][0], cargo_ids=[r[1] for r in direct_records])
            direct.pop("route_token")
            route_plan = json_ok(staff.post(API + "/plan", headers=headers, json=dict(direct, action="route")))
            direct["route_token"] = route_plan["token"]
            direct_id, _, direct_quote = submit(staff, headers["X-Otto-Confirmation"], direct)
            direct_release = json_ok(staff.get(API + f"/{direct_id}"))["release"]
            assert direct_release["loadsheet"] == direct_quote["loadsheet"]
            assert direct_release["loadsheet"]["totals"] == prefixes[-1]["totals"]
            assert otto.advance(app.db, app.app.logger, lambda: direct_quote["planned_in"] + 1) == (3, 0)
    if output := os.environ.get("PAC_ULD_01A_REPORT"):
        Path(output).write_text(json.dumps(dict(klax=counts, shanghai={":".join(k): v for k, v in comparisons.items()}),
                                          indent=2, sort_keys=True) + "\n")
