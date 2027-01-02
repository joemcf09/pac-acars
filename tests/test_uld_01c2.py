"""ULD-01C.2 catalogue generation and release evidence regressions."""

from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path

import pytest

import cargo_integrity_api
import cargo_manifest
import dispatch
import native_cargo
import uld_load
from tools.audit_native_cargo import Case, NOW, audit, catalogue, fixture_route, inspect, item_for, tender


FLEET = json.loads((Path(__file__).resolve().parents[1] / "data/fleet.json").read_text())


def test_all_catalogue_variants_and_channels_have_complete_native_evidence():
    result = audit()
    rows = result["cases"]
    assert len(rows) >= 650
    assert len({row["identifier"] for row in rows}) == len(rows)
    assert result["summary"].get("review", 0) == 0
    assert all(set(row["shc"]) <= uld_load.KNOWN_HANDLING
               for row in rows if row["category"] != "equipment_lane_only")
    assert all(row["model"]["source"] == native_cargo.SOURCE for row in rows if "model" in row)
    assert {row["channel"] for row in rows if "channel" in row} == {"daily", "manual", "strategic", "departure", "ordinary"}


@pytest.mark.parametrize("description,key,expected", [
    ("Wired displays and monitors", None, "none"),
    ("Battery-powered handsets", "rli", "contained_declared"),
    ("Equipment packed with separate batteries", "rli_pack", "packed_declared"),
    ("Standalone replacement batteries", "rli0", "standalone_declared"),
])
def test_electronics_declarations_and_notoc(description, key, expected):
    import app

    case = Case(description, description, ("Consumer electronics", ["GEN"], None), {})
    data, receipt = tender(case, FLEET)
    assert (data, receipt) == tender(case, FLEET)
    item = item_for(data)
    assert data["native_handling"]["battery"] == expected
    assert all(unit["native_handling"] == data["native_handling"] for unit in data["unit_details"])
    assert "DGR" not in data["shc"]
    assert cargo_manifest.problem(item) is None
    assert cargo_manifest.handling_document(data)["battery"] == expected
    route = dict(fixture_route(), unified_persistent_cargo=True)
    booking = dict(mission=route, aircraft="B748F", flight_number=route["id"], manifest_seed="uld-01c2",
                   requested_at=1798633800)
    manifest = app.build_dispatch_with_transfers(booking, [item], room_lbs=279_000)
    if key:
        unit, = data["unit_details"]
        entry, = manifest["dg"]
        assert entry["awb"] == data["awb"]
        assert entry["name"] == dispatch.DG[key]["name"]
        assert entry["un"] == dispatch.DG[key]["un"]
        assert native_cargo.battery_confirmed(data, unit)
        assert inspect(data)["reasons"] == ["dangerous_goods"]
        partner_item = dict(item, booking_key="INTERLINE:fixture")
        assert "unverified_handling" in uld_load.consolidation_status(partner_item)["reason_codes"]
        conflicting = deepcopy(data)
        conflicting["unit_details"][0]["dg_entry"]["name"] = "Conflicting declaration"
        assert "unverified_handling" in inspect(conflicting)["reasons"]
    else:
        assert not manifest["dg"]
        assert inspect(data)["category"] == "ordinary"


def test_existing_and_external_evidence_stays_conservative(tmp_path, monkeypatch):
    import app
    from tools.rjaa_uld_comparison import consignment, store_fixture

    monkeypatch.setattr(app, "DB_PATH", tmp_path / "inventory.sqlite")
    fresh_case = next(case for case in catalogue() if case.identifier == "profile:semis")
    data, _ = tender(fresh_case, FLEET)
    fresh = item_for(data)
    old = consignment(2, "Consumer electronics", 2690, 2, shc=("DGR",), origin="VHHH")
    old["current_station"] = "VHHH"
    old["data"]["electronics_classification"] = {"battery": "unknown"}
    partner = deepcopy(fresh)
    partner["id"], partner["awb"], partner["booking_key"] = "999", "901-19900000", "INTERLINE:999"
    partner["data"]["interline"] = {"from_va": "SYNTH"}
    assert uld_load.consolidation_status(fresh)["eligible"]
    assert uld_load.consolidation_status(old)["classification_review"]
    assert "external_custody" in uld_load.consolidation_status(partner)["reason_codes"]
    with closing(app.db()) as con, con:
        store_fixture(con, [old, fresh])
        statement = "SELECT id, data, handling FROM cargo_shipments ORDER BY id"
        original = con.execute(statement).fetchall()
        con.execute("PRAGMA query_only=ON")
        assessment = {row["awb"]: row for row in cargo_integrity_api.classification_rows(con, "VHHH")}
        assert assessment[old["awb"]]["classification"] == "Legacy restricted"
        assert assessment[fresh["awb"]]["classification"] == "Native fully classified"
        assert con.execute(statement).fetchall() == original


@pytest.mark.parametrize("code", sorted(uld_load.REFERENCE["aircraft"]))
def test_generated_crt_and_ordinary_loads_agree_on_every_aircraft(code):
    import app

    route = dict(fixture_route("KCVG", "KORD", aircraft=code), unified_persistent_cargo=True)
    cases = list(catalogue())
    stock = [item_for(tender(next(case for case in cases if case.identifier == "profile:" + key),
                             FLEET, route=route, seed=100 + i, weight=300)[0])
             for i, key in enumerate(("semis", "semis", "electronics", "electronics"))]
    booking = dict(mission=route, aircraft=code, flight_number=route["id"], manifest_seed="native-matrix",
                   requested_at=1798633800)
    preliminary = app.build_dispatch_with_transfers(dict(booking), stock, room_lbs=5000, preliminary=True)
    final = app.build_dispatch_with_transfers(dict(booking), stock, room_lbs=5000)
    assert preliminary["positions"] == final["positions"]
    assert preliminary["totals"] == final["totals"]
    assert sorted(s["awb"] for s in final["shipments"]) == sorted(item["awb"] for item in stock)


@pytest.mark.parametrize("code", ["B748F", "B738F"])
def test_recorded_volume_trials_match_authoritative_cargo_selection(code, tmp_path, monkeypatch):
    import app

    monkeypatch.setattr(app, "DB_PATH", tmp_path / "packing.sqlite")
    route = dict(fixture_route("KCVG", "KORD", aircraft=code), unified_persistent_cargo=True)
    cases = {case.identifier: case for case in catalogue()}
    profiles = ("electronics", "semis", "medicines", "produce", "seafood", "general")
    available = []
    for number, profile in enumerate(profiles * 4):
        data, _ = tender(cases["profile:" + profile], FLEET, route=route, seed=294 + number, weight=1100)
        available.append(item_for(data))
    initial = available[:1]
    original = deepcopy(available)
    builds = []
    build = app.build_dispatch_with_transfers

    def record(*args, **kwargs):
        builds.append(len(args[1]))
        return build(*args, **kwargs)

    with closing(app.db()) as con:
        monkeypatch.setattr(app, "build_dispatch_with_transfers", record)
        trial_diagnostics = {}
        selected = app.automatic_cargo(con, route, code, room=17000, eligible=available,
                                        initial=initial, now=NOW, diagnostics=trial_diagnostics)
        assert builds == [1, len(selected)]
        full_diagnostics = {}
        reference = app.automatic_cargo(con, route, code, room=17000, eligible=available, initial=initial,
                                         now=NOW, diagnostics=full_diagnostics, check_manifest=lambda _: None)
    assert selected == reference
    assert selected[:1] == initial
    assert trial_diagnostics == full_diagnostics
    assert available == original
