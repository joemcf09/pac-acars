"""Reproduce the reported MD-11F aggregate load with a labeled synthetic manifest."""
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
import argparse
import json
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cargo_manifest
import dispatch
import uld_load
import volume

FLEET = json.loads(Path(__file__).resolve().parents[1].joinpath("data", "fleet.json").read_text())
ROOM = 197_500


@contextmanager
def packing(name):
    token = uld_load.mode.set(name)
    try:
        yield
    finally:
        uld_load.mode.reset(token)


def awb_item(index, weights, cube, *, origin="RKSI", destination="PANC", shc=("GEN",)):
    awb = f"901-{1000000 + index:07}{(1000000 + index) % 7}"
    units = [dict(awb=awb, weight_lbs=weight, pieces=4, pos=f"M{n:02}", shc=list(shc),
                  contents="General cargo", uld="PMC", unit=f"PMC{index:03}{n:02}PC")
             for n, weight in enumerate(weights, 1)]
    weight = sum(weights)
    data = dict(awb=awb, shipment_id=awb, weight_lbs=weight, pieces=4 * len(units),
                origin={"icao": origin}, destination={"icao": destination},
                units=[p["pos"] for p in units], unit_details=units, contents="General cargo",
                service="GENERAL", shc=list(shc), unified_persistent_cargo=True,
                packaging_state="repackable", awb_doc=dict(vol_m3=cube, chg_kg=round(max(weight * .45359237, cube * 166.67), 1)))
    return dict(id=awb, awb=awb, origin=origin, destination=destination, gross_weight_lbs=weight,
                pieces=data["pieces"], data=data, booking_key="ORDER:" + awb)


def fixture():
    # The only known details are report aggregates. Within them, plausible
    # weights vary, and underfilled position modules represent warehouse groups.
    raw = [2050 + (i * 197) % 540 for i in range(36)]
    raw[-1] += 83_220 - sum(raw)
    assert sum(raw) == 83_220
    cap = volume.capacity_m3(FLEET["MD11F"])
    target = round(cap * .31, 6)
    items = []
    for i in range(10):
        size = 4 if i < 6 else 3
        items.append(raw[:size])
        raw = raw[size:]
    cubes = uld_load.shares(target, [Decimal(sum(item)) for item in items])
    return [awb_item(i, item, float(cube)) for i, (item, cube) in enumerate(zip(items, cubes, strict=True))]


def manifest(items, mode="combined", code="MD11F", *, rotation=None, destination="PANC"):
    mission = dict(id="PAC-ULD", title="Controlled cargo", origin={"icao": "RKSI"}, destination={"icao": destination},
                   payload_lbs=0, target_block_min=485, unified_persistent_cargo=True)
    if rotation:
        mission["soc_rotation"] = rotation
    booking = dict(mission=mission, aircraft=code, flight_number="PAC-ULD", manifest_seed="ULD-reference",
                   requested_at=1798512000)
    with packing(mode):
        result = dispatch.generate(booking, FLEET, {"id": "CAL", "name": "Verification"})
        dispatch.attach_transfers(result, items, booking)
    return result


def fleet_limits():
    """Compare the physical position model independently of route demand and fuel."""
    rows = []
    for code, aircraft in FLEET.items():
        old_deck = dispatch.deck_layout(code, aircraft["max_payload_lbs"])
        old = dispatch.position_profiles(dict(aircraft=code, deck=old_deck))
        new = uld_load.snapshot(code)
        holds = uld_load.compartment_limits(code, new)
        positions = [next(iter(row["equipment"].values())) for row in new.values()]
        position_tare = sum(row["tare_lbs"] for row in positions)
        gross = min(sum(hold["gross_lbs"] for hold in holds.values()), aircraft["max_payload_lbs"])
        rows.append(dict(code=code, legacy_main=len(old_deck["main"]), legacy_lower=len(old_deck["lower"]),
                         legacy_nominal_position_lbs=sum(row[2] for row in old),
                         calibrated_main=sum(pos.startswith("M") for pos in new), calibrated_lower=sum(not pos.startswith("M") for pos in new),
                         calibrated_position_gross_lbs=sum(row["gross_lbs"] for row in positions),
                         calibrated_position_net_lbs=sum(row["gross_lbs"] - row["tare_lbs"] for row in positions),
                         calibrated_configured_tare_lbs=position_tare, fleet_gross_payload_cap_lbs=gross,
                         fleet_net_at_full_uld_tare_lbs=gross - position_tare,
                         legacy_aircraft_usable_m3=round(volume.effective_capacity_m3(aircraft), 3),
                         calibrated_position_cube_m3=round(sum(row["cube_m3"] for row in positions), 3),
                         calibrated_aircraft_envelope_m3=round(min(volume.effective_capacity_m3(aircraft),
                                                                   sum(row["cube_m3"] for row in positions)), 3)))
    return rows


def analyze(rounds):
    result = []
    items = fixture()
    for mode in uld_load.MODES:
        observations = []
        for _ in range(rounds):
            start = time.perf_counter()
            load = manifest(items, mode)
            observations.append((time.perf_counter() - start) * 1000)
        totals = load["totals"]
        weights, cube = volume.consignment(load)
        positions = load["positions"]
        if weights != 83220 or totals["pieces"] != 144 or len(load["shipments"]) != len(items):
            raise ValueError("The controlled AWB amounts did not reconcile.")
        for item, entry in zip(items, load["shipments"], strict=True):
            if cargo_manifest.problem(dict(item, data=entry)) or item["data"]["awb_doc"]["chg_kg"] != entry["awb_doc"]["chg_kg"]:
                raise ValueError("Packing changed a commercial AWB.")
        reference = uld_load.snapshot("MD11F") if mode in ("combined", "calibrated") else {}
        prior = {pos: weight for pos, _, weight in dispatch.position_profiles(load)}
        weights_used = [100 * p.get("loaded_weight_lbs", p["weight_lbs"]) /
                        p.get("gross_limit_lbs", prior[p["pos"]]) for p in positions]
        measured_cube = [100 * p["volume_m3"] / p["volume_limit_m3"] for p in positions if p.get("volume_limit_m3")]
        paper = dispatch.paperwork(load, FLEET)
        effective_cube = volume.effective_capacity_m3(FLEET["MD11F"])
        result.append(dict(mode=mode, awbs=len(items), pieces=totals["pieces"], net_lbs=weights, cargo_m3=cube,
                           baseline_aircraft_cube_pct=100 * cube / volume.capacity_m3(FLEET["MD11F"]),
                           remaining_cube_m3=effective_cube - cube, position_count=len(positions),
                           positions_freed=36 - len(positions), profile_positions=len(reference) or 36,
                           loaded_lbs=load["weights"]["payload_lbs"], tare_lbs=totals.get("uld_tare_lbs", 0),
                           remaining_payload_lbs=ROOM - load["weights"]["payload_lbs"],
                           median_ms=round(statistics.median(observations), 3),
                           mean_position_weight_pct=statistics.mean(weights_used),
                           mean_position_cube_pct=statistics.mean(measured_cube) if measured_cube else None,
                           balance=paper["balance"], mac_zfw=paper["loadsheet"]["mac_zfw"],
                           structural_checks=dispatch.loadsheet_checks(paper["loadsheet"], paper["limits"])))
    return dict(scenario="Synthetic RKSI–PANC MD-11F, 10 fixed AWBs, 83,220 lb",
                reference_version=uld_load.VERSION, results=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, choices=range(1, 1001), default=31)
    parser.add_argument("--fleet-limits", action="store_true", help="Compare position and aggregate envelopes for all fleet types.")
    args = parser.parse_args()
    print(json.dumps(fleet_limits() if args.fleet_limits else analyze(args.rounds), indent=2))
