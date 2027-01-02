"""Freeze matched PAC fixture AWBs and compare isolated ULD-01C routes."""
import argparse
from contextlib import closing, redirect_stdout
from copy import deepcopy
from hashlib import sha256
import gzip
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory


VERSION = "uld-01c-v1"
EVIDENCE = "uld_compatibility"
ROOT = Path(__file__).resolve().parents[1]
NOW = 1798512000
CASES = (
    ("RCTP", "PANC", "B744F", ("room", "room", "legacy_room", "review_room", "ordinary")),
    ("VHHH", "PANC", "B748F", ("room", "room", "battery", "ordinary", "review_room")),
    ("ZSPD", "PANC", "B748F", ("room", "room", "battery", "ordinary", "legacy_room")),
    ("RJAA", "PANC", "B77F", ("ordinary", "ordinary", "physical", "physical", "heavy")),
    ("LIMC", "KJFK", "B77F", ("pharma", "chilled", "secured", "secured", "physical")),
    ("PHNL", "KLAX", "B77F", ("produce", "produce", "food", "food", "partner", "external")),
    ("PANC", "KORD", "B744F", ("room", "partner", "external", "sealed", "ordinary")),
    ("KCVG", "KMIA", "B738F", ("room", "room", "ordinary", "legacy_room")),
    ("KJFK", "KCVG", "B763F", ("room", "room", "pharma", "chilled")),
)
TEMPERATURE = {
    "room": ("room", (15, 25), "validated_room_carton"),
    "legacy_room": ("room", (15, 25), "validated_room_carton"),
    "review_room": ("room", (15, 25), "validated_room_carton"),
    "partner": ("room", (15, 25), "validated_room_carton"),
    "pharma": ("chilled", (2, 8), "qualified_passive_gel"),
    "chilled": ("chilled", (3, 7), "qualified_passive_gel"),
    "produce": ("produce", (2, 7), "ventilated_produce_pack"),
}
HANDLING = {
    "room": ("CRT",), "legacy_room": ("CRT",), "review_room": ("CRT", "DGR"), "partner": ("CRT",),
    "pharma": ("COL", "PIL"), "chilled": ("COL",), "produce": ("COL", "PER", "EAT"),
    "physical": ("HEA", "FRA"), "heavy": ("HEA", "BIG"), "secured": ("VAL",), "food": ("EAT",),
}
COMMODITIES = {
    "room": "Battery-free semiconductor devices in CRT cartons",
    "legacy_room": "Semiconductor devices with unverified co-load packaging",
    "review_room": "Semiconductor products with a retained DG review",
    "partner": "Battery-free electronic components for partner onward carriage",
    "external": "Partner-controlled electronic assemblies",
    "battery": "Declared lithium batteries in equipment",
    "pharma": "Generic medicines in qualified passive packs",
    "chilled": "Compatible pharmaceutical samples in passive packs",
    "produce": "Fresh produce in compatible chilled packaging",
    "physical": "Verified industrial and precision components on restrained skids",
    "heavy": "Verified outsized industrial machinery",
    "secured": "Declared valuables in controlled packaging",
    "food": "Shelf-stable food in closed cartons",
    "sealed": "Sealed ULD for intact transfer",
}


def model(item, kind, dest):
    import shipments

    data = item["data"]
    evidence = dict(version=VERSION, source="pac_reviewed_evidence")
    if kind in TEMPERATURE:
        name, bounds, packaging = TEMPERATURE[kind]
        evidence.update(temperature_profile=name, required_c=bounds, packaging=packaging,
                        active=False, refrigerant="none")
        if kind == "produce":
            evidence["food"] = "closed_food_only"
        if kind in ("room", "legacy_room", "review_room", "partner"):
            data["electronics_classification"] = dict(variant="semiconductors", battery="none")
    elif kind == "physical":
        evidence.update(physical="upright_uniform_distributed", restraint="independent")
    elif kind == "secured":
        evidence.update(security="shared_monitored_container", security_control="same_escort_and_seal_protocol")
    elif kind == "food":
        evidence.update(food="shelf_stable_closed", packaging="closed_dry_carton")
    if len(evidence) > 2 and kind != "legacy_room":
        data[EVIDENCE] = evidence
    if kind == "partner":
        item.update(onward_partner="FIXTURE", routing=dict(unload_station=dest, route_compatible=True))
    if kind == "external":
        item["booking_key"] = "INTERLINE:" + item["id"]
    if kind in HANDLING:
        instructions = [shipments.HANDLING[c] for c in HANDLING[kind] if c in shipments.HANDLING]
        data["handling"] = instructions
        item["handling"] = instructions
    return item


def route_stock(case):
    from tools.rjaa_uld_comparison import consignment

    origin, dest, _, kinds = case
    for index, kind in enumerate(kinds, 1):
        ordinary = "Automotive components and precision parts" if origin == "RJAA" else "Ordinary mixed freight"
        item = consignment(
            index, COMMODITIES.get(kind, ordinary), 2690 if index == 1 and origin == "RCTP" else 500 + index * 50,
            6.24 if index == 1 and origin == "RCTP" else .7 + index * .2,
            shc=HANDLING.get(kind, ("GEN",)), origin=origin, destination="EDDF" if kind == "partner" else dest,
            dg="rli" if kind == "battery" else None, pieces=1 if kind in ("physical", "heavy") else 15,
            verified=([[110, 80, 55]] if kind == "physical" else [[440, 220, 180]] if kind == "heavy" else None),
            packaging="sealed" if kind == "sealed" else "repackable")
        item["data"]["organic_export_path"] = [dest, item["destination"]] if kind == "partner" else [dest]
        item.update(current_station=origin, claimed_by_me=False, customer_deadline=NOW + 86400)
        yield model(item, kind, dest)


def benchmark_stock():
    from tools.verify_electronics_uld import fixture

    cases = {kind: list(fixture("VHHH", 640, mixed=kind == "mixed")) for kind in ("electronics", "mixed")}
    presets = {
        "temperature": ("room", "room", "legacy_room", "chilled", "pharma", "produce", "review_room"),
        "special": ("room", "pharma", "produce", "secured", "food", "ordinary", "ordinary"),
        "interline": ("room", "room", "external", "room", "food", "ordinary", "ordinary"),
    }
    for name, pattern in presets.items():
        rows = cases[name] = deepcopy(cases["mixed"])
        for n, item in enumerate(rows):
            if n % 4 == 0:
                continue  # Keep genuine DG and unresolved battery cases in every mix.
            kind = pattern[n % len(pattern)]
            codes = list(HANDLING.get(kind, ("GEN",)))
            data = item["data"]
            data.update(shc=codes, handling=codes)
            data.pop("electronics_classification", None)
            item.update(handling=codes, status="AT_STATION", security_status="SPX")
            for unit in data["unit_details"]:
                unit.update(shc=codes, dg=None, dg_entry=None)
                unit.pop("electronics_classification", None)
            model(item, kind, "PANC")
    return cases


def route_report(app, con, case):
    import dispatch
    import uld_load
    import volume

    origin, dest, code, _ = case
    mission = dict(id=f"ULD01C-{origin}-{dest}", title="Controlled route", origin={"icao": origin},
                   destination={"icao": dest}, payload_lbs=0, target_block_min=485, unified_persistent_cargo=True)
    room = app.FLEET[code]["max_payload_lbs"]
    booking = dict(mission=mission, aircraft=code, flight_number=mission["id"], manifest_seed="ULD01C",
                   requested_at=NOW, cargo_room_lbs=room)
    captain = {"id": "FIXTURE", "name": "ULD-01C controlled comparison"}
    items = list(route_stock(case))

    def build(selected, preliminary=False):
        return app.build_dispatch_with_transfers(dict(booking), selected, preliminary=preliminary,
                                                 room_lbs=room, captain=captain)

    selected, rejected = [], {}
    for item in items:
        try:
            build([*selected, item], preliminary=True)
        except dispatch.PackingError as exc:
            rejected[item["awb"]] = dict(code=exc.reason, detail=str(exc))
        else:
            selected.append(item)
    preliminary = build(selected, True)
    final = build(selected)
    assert preliminary["positions"] == final["positions"]
    assert preliminary["totals"] == final["totals"]
    diagnostics = {}
    auto = app.automatic_cargo(con, mission, code, room=room, now=NOW, eligible=items, diagnostics=diagnostics)
    automatic = build(auto)
    unselected = {}
    for item in items:
        if item not in auto:
            try:
                build([*auto, item], preliminary=True)
            except ValueError as exc:
                unselected[item["awb"]] = dict(code=getattr(exc, "reason", "release_validation"), detail=str(exc))
            else:
                unselected[item["awb"]] = dict(code="not_selected", detail="Fits with final selection in a separate manual trial.")
    summary = {}
    for name, sheet in (("manual", final), ("automatic", automatic)):
        envelopes = sheet["uld_position_limits"]
        pos = sheet["positions"]
        paper = dispatch.paperwork(sheet, app.FLEET, booking=booking)
        checks = dispatch.loadsheet_checks(paper["loadsheet"], paper["limits"])
        summary[name] = dict(awbs=sorted(s["awb"] for s in sheet["shipments"]), metrics=sheet["totals"],
                             payload_utilization=sheet["weights"]["payload_lbs"] / room,
                             volume_utilization=sum(p["volume_m3"] for p in pos) /
                             volume.effective_capacity_m3(app.FLEET[code]),
                             occupied=len(pos), main=sum(p["pos"] in sheet["deck"]["main"] for p in pos),
                             lower=sum(p["pos"] in sheet["deck"]["lower"] for p in pos),
                             deck_positions={name: len(sheet["deck"][name]) for name in ("main", "lower")},
                             position_limits_ok=all(p["loaded_weight_lbs"] <= p["gross_limit_lbs"]
                                 and p["volume_m3"] <= p["volume_limit_m3"]
                                 and p["uld"] in envelopes[p["pos"]]["equipment"] for p in pos),
                             checks=checks, notoc=sheet["dg"], positions=pos,
                             sharing=uld_load.consolidation_space(sheet, room, volume.effective_capacity_m3(app.FLEET[code])))
    return dict(aircraft=code, available={item["awb"]: dict(commodity=item["commodity"], final=item["destination"],
                         **uld_load.consolidation_status(item)) for item in items}, manual_rejections=rejected,
                automatic_rejection_counts=diagnostics, unselected_fit_against_final=unselected,
                preliminary_matches_final=True, **summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", default=ROOT, type=Path)
    parser.add_argument("--freeze", action="store_true")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    checkout = args.checkout.resolve()
    sys.path.insert(0, str(checkout))
    if args.freeze:
        with gzip.open(args.output, "xt") as stream:
            json.dump(benchmark_stock(), stream, sort_keys=True)
        return
    with TemporaryDirectory(dir=args.output.parent, prefix="uld01c-fixtures-") as folder, redirect_stdout(sys.stderr):
        os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1", PAC_PUBLIC="0")
        shutil.copyfile(checkout / "data/runways.json", Path(folder, "runways.json"))
        import app

        with closing(app.db()) as con:
            reports = {f"{case[0]}-{case[1]}": route_report(app, con, case) for case in CASES}
    evidence = Path(__file__).resolve()
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(dict(fixture_sha256=sha256(evidence.read_bytes()).hexdigest(), routes=reports),
                  stream, sort_keys=True, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
