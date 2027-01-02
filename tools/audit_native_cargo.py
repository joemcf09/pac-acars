"""Enumerate native warehouse tenders through the production paperwork path."""

import argparse
from collections import Counter
import json
from pathlib import Path
import random
import sys
from typing import NamedTuple
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
NOW = 1798633800
PILOT = {"id": "PACSTOCK", "name": "Catalogue fixture", "rank": "Dispatch"}


class Case(NamedTuple):
    identifier: str
    description: str
    item: tuple
    mission: dict


def catalogue():
    import cargo_themes
    import commodity_catalog
    import dispatch
    import electronics_classification

    for key in commodity_catalog.PROFILES:
        item = commodity_catalog.item(key)
        yield Case(f"profile:{key}", item[0], item, {"commodity_profile": key})
    for index, row in enumerate(dispatch.CATALOG):
        label, *fields = row["item"]
        # Macro templates carry the covered family description rather than a
        # literal placeholder. Unmatched authored prose is audited separately.
        label = label.replace("{cargo}", row["keys"][0].removesuffix("*").capitalize())
        yield Case(f"keyword:{index}", label, (label, *fields), {})
    for family, table, mission in (
            ("job", cargo_themes.JOB, lambda title: {"job_type": title}),
            ("urgent", cargo_themes.URGENT, lambda title: {"urgent_kind": title}),
            ("short", cargo_themes.SHORT, lambda title: {"short_heavy": True, "scenario": title})):
        for theme, definition in table.items():
            for index, item in enumerate(cargo_themes.pool(definition)):
                yield Case(f"{family}:{theme}:{index}", item[0], item, mission(theme))
    for index, item in enumerate(dispatch.GENERAL):
        yield Case(f"fallback:{index}", item[0], item, {})
    probes = {
        "handsets": "Handsets", "portable_computers": "Tablets and laptops", "gaming_devices": "Gaming devices",
        "cameras": "Cameras", "precision_instruments": "Precision instruments",
        "wired_accessories": "Wired cables and adapters", "wired_peripherals": "Wired peripherals",
        "mains_displays": "Mains-powered monitors", "mains_appliances": "Mains-powered appliances",
        "desktop_computers": "Desktop computers, batteries removed",
        "bare_components": "Electronic components", "wired_networking": "Wired network equipment",
        "installed_battery_review": "Equipment containing installed batteries",
        "packed_battery_review": "Equipment packed with separate batteries",
        "standalone_battery_review": "Replacement batteries and power banks",
        "assorted_devices": "Mixed consumer electronics with unknown battery configuration",
    }
    for variant, label in probes.items():
        assert variant in electronics_classification.VARIANTS
        yield Case(f"electronics:{variant}", label, ("Consumer electronics", ["GEN"], None), {})
    for variant, label, code, declaration in (
            ("semiconductors", "Semiconductor wafers", "CRT", None),
            ("rack_equipment", "Servers and storage arrays", "GEN", None),
            ("standalone_declared", "Lithium ion batteries", "RLI", "rli0")):
        yield Case(f"electronics:{variant}", label, (label, [code], declaration), {})


def fixture_route(origin="VHHH", destination="PANC", aircraft="B748F"):
    from shipments import airports

    return dict(id=f"ULD01C2-{origin}-{destination}", title="Controlled native cargo", category="Scheduled",
                origin=airports()[origin], destination=airports()[destination], aircraft=[aircraft],
                payload_lbs=12_000, target_block_min=480)


def tender(case, fleet, *, route=None, seed=113, weight=2800, channel="daily"):
    import cargo_orders
    import commodity_catalog
    import dispatch

    route = dict(route or fixture_route(), cargo=case.description, **case.mission)
    key = route.get("commodity_profile")
    if key:
        pack = commodity_catalog.pack(key, random.Random(f"{seed}|pack"))
        route.update(commodity_catalogue_version=commodity_catalog.VERSION,
                     cargo_density=dict(kg_m3=pack["kg_m3"], items={case.item[0]: pack}))
    flags = {
        "daily": {},
        "manual": {"manual_stock": {"actor": PILOT["id"], "strategic": False}},
        "strategic": {"organic_export": True, "strategic_native": True},
        "departure": {"departure": {"id": "controlled-departure"}},
        "ordinary": {},
    }[channel]
    prepared = []
    with (patch.object(dispatch, "warehouse_commodity_pool", return_value=[case.item]),
          patch.object(cargo_orders.accounts, "keeps_order", return_value=True)):
        cargo_orders.make_order(None, route, fleet, PILOT, random.Random(seed), NOW,
            admission=lambda *_: True, individual=True, target_weight=weight,
            maximum_lbs=weight, prepared=prepared, deterministic=True, **flags)
    return prepared[0] if prepared else None


def item_for(data):
    return dict(id=data["shipment_id"], awb=data["awb"], booking_key="ORDER:" + data["shipment_id"],
                origin=data["origin"]["icao"], current_station=data["origin"]["icao"],
                destination=data["destination"]["icao"], gross_weight_lbs=data["weight_lbs"],
                security_status=data["awb_doc"]["screen"]["status"], status="AT_STATION",
                pieces=data["pieces"], commodity=data["contents"], data=data, handling=data["handling"],
                customer_deadline=data["deadline"], claimed_by_me=False)


def inspect(data):
    import uld_load

    assessment = uld_load.selection_handling(item_for(data))["consolidation"]
    reasons = assessment["reason_codes"]
    native = data.get("native_handling")
    if any(reason in uld_load.EVIDENCE_REASONS for reason in reasons):
        category = "review"
    elif "dangerous_goods" in reasons or set(reasons) & {"controlled_handling", "fragile", "oversized", "heavy_piece"}:
        category = "dg_or_specialized"
    elif not assessment["eligible"]:
        category = "dedicated"
    elif assessment["compatible_with"]:
        category = "conditional"
    else:
        category = "ordinary"
    return dict(commodity=data["contents"], profile=data.get("commodity_id"), service=data["service"], shc=data["shc"],
                category=category, reasons=reasons, dimensions=data["awb_doc"]["dims"], model=native,
                dg=[unit["dg_entry"] for unit in data["unit_details"] if unit.get("dg_entry")],
                unit_codes=[unit["shc"] for unit in data["unit_details"]],
                pieces=data["pieces"], freight_lbs=data["weight_lbs"], cube=data["awb_doc"]["vol_m3"],
                chargeable_kg=data["awb_doc"]["chg_kg"], documentary_total=data["awb_doc"]["total"])


def audit():
    import dispatch

    fleet = json.loads(Path(dispatch.__file__).with_name("data").joinpath("fleet.json").read_text())
    rows = []
    for case in catalogue():
        result = tender(case, fleet, seed=113)
        if not result:
            rows.append(dict(identifier=case.identifier, template=case.item,
                             category="equipment_lane_only"))
            continue
        data, _ = result
        rows.append(dict(identifier=case.identifier, template=case.item, **inspect(data)))
    for channel in ("daily", "manual", "strategic", "departure", "ordinary"):
        for case in tuple(catalogue())[:48]:
            result = tender(case, fleet, seed=279, channel=channel)
            if result:
                data, _ = result
                rows.append(dict(identifier=f"{channel}:{case.identifier}", channel=channel, **inspect(data)))
    return dict(summary=dict(Counter(row["category"] for row in rows)), cases=rows)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--checkout", type=Path, default=ROOT)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    sys.path.insert(0, str(args.checkout.resolve()))
    import dispatch
    assert Path(dispatch.__file__).parent == args.checkout.resolve()
    args.output.write_text(json.dumps(audit(), ensure_ascii=False, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
