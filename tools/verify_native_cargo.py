"""Matched native warehouse fixtures and whole-AWB loadsheet comparison."""

import argparse
from collections import Counter
from contextlib import closing, redirect_stdout
import gzip
import json
import os
from pathlib import Path
from random import Random
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from audit_native_cargo import Case, NOW, PILOT, catalogue, fixture_route, item_for, tender


ROOT = Path(__file__).resolve().parents[1]
ROUTES = {
    "VHHH-PANC": ("B748F", ("electronics", "electronics", "electronics", "electronics",
                           "express", "ecommerce", "semis", "electronics", "electronics")),
    "RCTP-PANC": ("B744F", ("semis", "semis", "electronics", "fab_tools", "general")),
    "ZSPD-PANC": ("B748F", ("electronics", "semis", "fab_tools", "telecom", "electronics")),
    "RJAA-PANC": ("B77F", ("automotive", "tooling", "aerospace", "machinery", "medical_devices")),
    "LIMC-KJFK": ("B77F", ("medicines", "vaccines", "biologics", "luxury", "valuables")),
    "PHNL-KLAX": ("B77F", ("produce", "produce", "specialty_food", "seafood", "consumer")),
    "PANC-KORD": ("B744F", ("produce", "general", "mail", "medical_devices", "aerospace")),
}
CONTROLS = {
    "mixed": ("general", "consumer", "express", "ecommerce", "mail", "medical_devices"),
    "electronics": ROUTES["VHHH-PANC"][1],
    "special": ("produce", "medicines", "biologics", "wine", "seafood", "electronics", "general"),
    "interline": ("electronics", "semis", "general", "produce", "beverages", "electronics"),
}


def generated_inventory(fleet, route, keys, weights):
    profiles = {case.identifier.removeprefix("profile:"): case for case in catalogue()
                if case.identifier.startswith("profile:")}
    for i, weight in enumerate(weights):
        case = profiles[keys[i % len(keys)]]
        data, _ = tender(case, fleet, route=route, seed=24917 + i, weight=weight)
        yield item_for(data)


def frozen_general(fleet):
    rng = Random(292)
    weights = [rng.randint(1250, 8500) for _ in range(640)]
    route = fixture_route()
    mixes = {mix: list(generated_inventory(fleet, route, keys, weights)) for mix, keys in CONTROLS.items()}
    from tools.rjaa_uld_comparison import consignment

    # External custody comes from identical synthetic incoming records in
    # each arm. Only the newly generated native records vary with the revision.
    for i in range(6, 640, 7):
        item = consignment(2000 + i, "Partner-supplied freight", weights[i], 5,
                           shc=("GEN",), origin="VHHH", destination="PANC", pieces=5)
        item.update(origin="VHHH", current_station="VHHH", booking_key=f"INTERLINE:fixture-{i}")
        item["customer_deadline"] = NOW + 86400
        item["data"].update(interline={"from_va": "SYNTH"}, deadline=item["customer_deadline"])
        mixes["interline"][i] = item
    return mixes


def fixtures(fleet):
    rng = Random(138)
    reference = [rng.randint(4500, 12500) for _ in range(138)]
    weights = [round(w * 1_198_289 / sum(reference)) for w in reference]
    weights[-1] += 1_198_289 - sum(weights)
    result = {}
    for label, (aircraft, keys) in ROUTES.items():
        origin, destination = label.split("-")
        route = fixture_route(origin, destination, aircraft)
        items = list(generated_inventory(fleet, route, keys, weights if origin == "VHHH" else [2400] * 10))
        if origin == "PHNL":
            items[1].update(destination="PHTO", onward_partner="SYNTH",
                            routing=dict(classification="partner", partner="SYNTH", route_compatible=True))
            items[1]["data"]["destination"] = {"icao": "PHTO"}
        if label == "PANC-KORD":
            items[-1]["booking_key"] = "INTERLINE:fixture"
            for field in ("native_handling", "uld_compatibility", "stock_fit_reference"):
                items[-1]["data"].pop(field, None)
                for unit in items[-1]["data"]["unit_details"]:
                    unit.pop(field, None)
            items[-1]["data"]["interline"] = {"from_va": "SYNTH"}
            items[1].update(destination="KJFK", routing={"unload_station": "KORD"})
            items[1]["data"]["destination"] = {"icao": "KJFK"}
        result[label] = items
    # Stock created from an unresolved generic electronics advertisement was
    # previously forced into dedicated positions. Keep the early, smaller AWBs
    # ahead of the later cargo in both arms to exercise position exhaustion.
    case = next(case for case in catalogue() if case.identifier == "electronics:assorted_devices")
    route = fixture_route()
    early = [rng.randint(4100, 4550) for _ in range(64)]
    later = [rng.randint(10500, 14400) for _ in range(74)]
    later[-1] += 1_198_289 - sum(early) - sum(later)
    position_fixture = []
    for index, weight in enumerate(early + later):
        data, _ = tender(case, fleet, route=route, seed=33927+index, weight=weight)
        entry = item_for(data)
        entry["customer_deadline"] = NOW + 86400 + index * 600
        position_fixture.append(entry)
    result["VHHH-PANC-positions"] = position_fixture
    return result


def compare(app, con, label, stock):
    import cargo_manifest
    import dispatch
    import uld_load
    import volume

    origin, destination = label.split("-")[:2]
    aircraft = ROUTES[f"{origin}-{destination}"][0]
    room = min(279_000, app.FLEET[aircraft]["max_payload_lbs"])
    route = dict(fixture_route(origin, destination, aircraft), unified_persistent_cargo=True)
    booking = dict(mission=route, aircraft=aircraft, flight_number=route["id"], manifest_seed="ULD01C2", requested_at=NOW)
    cube = volume.effective_capacity_m3(app.FLEET[aircraft])

    def build(items, preliminary=False):
        return app.build_dispatch_with_transfers(dict(booking), items, preliminary=preliminary, room_lbs=room,
                                                 captain=PILOT)

    diagnostics = {}
    selected = app.automatic_cargo(con, route, aircraft, room=room, eligible=stock, now=NOW, diagnostics=diagnostics)
    final = build(selected)
    assert build(selected, True)["positions"] == final["positions"]
    initial = selected[:1]
    filled = app.automatic_cargo(con, route, aircraft, room=room, eligible=stock, now=NOW, initial=initial)
    assert filled[:len(initial)] == initial
    selected_awbs = {item["awb"] for item in selected}
    excluded, details = Counter(), {}
    for item in stock:
        if item["awb"] in selected_awbs:
            continue
        status = uld_load.consolidation_status(item)
        try:
            build([*selected, item], True)
        except ValueError as error:
            reason = getattr(error, "reason", str(error))
        else:
            reason = "Fits separately in this final prefix"
        excluded[reason] += 1
        details[item["awb"]] = dict(problem=reason, consolidation=status["reason_codes"])
    statuses = [uld_load.consolidation_status(item) for item in stock]
    consolidation = uld_load.consolidation_space(final, room, cube)
    for p in final["positions"]:
        assert p["loaded_weight_lbs"] <= p["gross_limit_lbs"]
        assert p["volume_limit_m3"] is None or p["volume_m3"] <= p["volume_limit_m3"]
    paper = dispatch.paperwork(final, app.FLEET, booking=booking)
    checks = dispatch.loadsheet_checks(paper["loadsheet"], paper["limits"])
    return dict(available=len(stock), available_lbs=cargo_manifest.total(item["gross_weight_lbs"] for item in stock),
                selected=len(selected), awbs=sorted(selected_awbs), positions=len(final["positions"]),
                position_count=len(final["uld_position_limits"]), totals=final["totals"], room=room,
                payload_utilization=final["weights"]["payload_lbs"] / room, cube=final["usable_cube"],
                checks=checks, notoc=final["dg"], occupied_space=consolidation,
                review=sum(bool(s["classification_review"]) if "classification_review" in s else
                           "review" in s["restriction_kinds"] for s in statuses),
                dedicated=sum("dedicated" in s["restriction_kinds"] for s in statuses),
                rejected=excluded, rejection_by_awb=details, trial_rejections=diagnostics,
                preliminary_agrees=True, manual_selection_preserved=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--checkout", type=Path, default=ROOT)
    cli.add_argument("--warehouse", type=Path)
    cli.add_argument("--baseline", type=Path)
    cli.add_argument("--freeze", action="store_true")
    cli.add_argument("--performance-fixture", action="store_true")
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    root = args.checkout.resolve()
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(root))
    with TemporaryDirectory(dir=args.output.parent, prefix="uld01c2-") as folder, redirect_stdout(sys.stderr):
        os.environ.update(PAC_DATA_DIR=folder, PAC_STAGING="1", PAC_PUBLIC="0")
        shutil.copy2(root / "data/runways.json", Path(folder, "runways.json"))
        import app
        assert Path(app.__file__).parent == root
        if args.freeze:
            with gzip.open(args.output, "wt") as handle:
                json.dump(frozen_general(app.FLEET) if args.performance_fixture else fixtures(app.FLEET), handle)
            return
        with gzip.open(args.warehouse, "rt") as handle:
            stock = json.load(handle)
        if args.baseline:
            with gzip.open(args.baseline, "rt") as handle:
                old = json.load(handle)["VHHH-PANC"]
            stock["VHHH-PANC-mixed"] = [old[i] if i % 3 == 0 else item
                                       for i, item in enumerate(stock["VHHH-PANC"])]
        with closing(app.db()) as con:
            results = {label: compare(app, con, label, inventory) for label, inventory in stock.items()}
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    args.output.write_text(json.dumps(dict(revision=head, routes=results), indent=2) + "\n")


if __name__ == "__main__":
    main()
