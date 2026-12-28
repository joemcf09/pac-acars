#!/usr/bin/env python3
"""Isolated tariff/expense comparisons using PAC's stock, movement and settlement paths."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import ExitStack
from datetime import date, datetime, time, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cargo_demand
import cargo_orders
import cargo_supply
import economics
import fleet_economics
import fleet_market
import staff_roles
import volume
from tools import cargo_calibrate as replay

ASIAN_EXPORTS = ("VHHH", "RJAA", "RKSI", "RCTP")
CORE = {"PAC1001", "PAC1022", "PAC1014", "PAC1058", "PAC7001", "PAC1469",
        "PAC2016", "PAC3023", "PAC4001", "PAC5001"}


def completed_rotations(flights, rotations):
    returns = {row[1]: row[0] for row in rotations}
    last, complete = {}, []
    for flight in sorted(flights, key=lambda row: row["out"]):
        previous = last.get(flight["tail"])
        last[flight["tail"]] = flight
        if (previous and returns.get(flight["flight_number"]) == previous["flight_number"]
                and 0 <= flight["out"] - previous["arrival"] <= 48 * 3600):
            complete.append({"route": previous["sector"], "start": previous["out"],
                             "profit": previous["fully_allocated"] + flight["fully_allocated"]})
    return {"completed": len(complete), "profitable": sum(row["profit"] > 0 for row in complete), "rows": complete}


class Experiment:
    def __init__(self, args):
        self.warmup, self.days = args.warmup, args.days
        self.mode, self.profile, self.case = args.mode, args.demand, args.case
        self.schedule, self.market = args.schedule, args.market
        self.legacy_seeded_tenure = args.legacy_seeded_tenure
        self.expiry_scale, self.organic = args.expiry_scale, args.organic
        self.organic_telemetry = Counter()
        self.rotations = tuple(row for row in replay.ROTATIONS if args.schedule == "full" or row[0] in CORE)
        self.discretionary = args.discretionary
        self.failures = Counter()
        self.settings = {}
        if args.case == "F":
            self.settings["fuel_price_gal"] = 4.89
        if args.market != "legacy":
            import cargo_tariffs
            import commodity_catalog
            self.settings.update({cargo_tariffs.SETTING: args.market in ("tariff", "both"),
                                  commodity_catalog.SETTING: args.market in ("mix", "both")})

    def ownership(self, code, serial):
        if self.case == "C" or self.case in ("D", "E", "F") and serial % 4 == 0 and fleet_market.PRICES[code]["lease"]:
            return "leased"
        return "owned"

    def initialize(self, con, app, routes, departures, begin):
        self.cube_room = {code: volume.effective_capacity_m3(frame) for code, frame in app.FLEET.items()}
        state = fleet_economics.initial()
        self.reference = fleet_economics.amend(con, state, {"action": "reference"}, app.FLEET)
        if self.case != "A":
            staff_roles.audit(con, "CAL", fleet_economics.ACTION, fleet_economics.ROLE, {"configuration": state},
                              {"configuration": self.reference, "reason": "Isolated replay"})
        if self.mode == "matched":
            return
        # The default PAC registrations belong to this empty scratch database.
        # Assign their scenario tenure explicitly before any release is prepared.
        seed_frames = [] if self.legacy_seeded_tenure else con.execute(
            "SELECT asset_id,type FROM airframes ORDER BY reg").fetchall()
        for serial, frame in enumerate(seed_frames, 1):
            owner = self.ownership(frame["type"], serial)
            monthly = (fleet_market.PRICES[frame["type"]]["lease"] or 70_000) if owner == "leased" else None
            con.execute("UPDATE airframes SET ownership=?,lease_rate=?,next_payment=?,owner_company=? WHERE asset_id=?",
                        (owner, monthly, begin + 30 * replay.DAY if monthly else None,
                         "Synthetic lessor" if monthly else None, frame["asset_id"]))
        initial = set()
        for flights in departures.values():
            for route, code, customer in flights:
                sector = routes[route, customer]
                initial.add((code, sector["origin"]["icao"]))
        for serial, (code, station) in enumerate(sorted(initial), len(seed_frames) + 1):
            owner = self.ownership(code, serial)
            monthly = (fleet_market.PRICES[code]["lease"] or 70_000) if owner == "leased" else None
            con.execute("""INSERT INTO airframes (reg,type,location,status,ownership,lease_rate,next_payment,updated,owner_company)
                VALUES (?,?,?,'Available',?,?,?,?,?)""",
                        (f"RC{serial:04d}", code, station, owner, monthly, begin + 30 * replay.DAY if monthly else None,
                         begin, "Synthetic lessor" if monthly else None))

    def airframe(self, con, code, dep, now):
        if self.mode == "matched":
            # No tail state is shared between the fixture legs; use identical manifests and timings.
            serial = con.execute("SELECT COUNT(*) FROM airframes").fetchone()[0] + 1
            reg = f"RC{serial:05d}"
            con.execute("""INSERT INTO airframes (reg,type,location,status,ownership,updated)
                VALUES (?,?,?,'Available',?,?)""", (reg, code, dep, self.ownership(code, serial), now))
            return dict(con.execute("SELECT * FROM airframes WHERE reg=?", (reg,)).fetchone())
        row = con.execute("""SELECT * FROM airframes WHERE type=? AND location=? AND status='Available'
            ORDER BY COALESCE(hours,0),reg LIMIT 1""", (code, dep)).fetchone()
        if row is None:
            self.failures["no_ready_airframe"] += 1
            return None
        return dict(row)

    def day_start(self, con, app, now):
        if self.mode == "operating":
            fleet_market.tick(con, lambda *_: None, now)

    def participates(self, index, automated):
        return self.case != "E" or automated or index % 3 == 0

    def dispatch(self, automated, value, payload):
        # In this isolated variant only, defer discretionary, negative-profit automated cargo sectors.
        if self.discretionary and self.mode == "operating" and automated and payload and economics.profit_share_basis(value) < 0:
            self.failures["manual_economic_deferrals"] += 1
            return False
        return True

    def capture(self, row, flight, value):
        arrived, _, booking, report, _, _, _, departed = flight
        dep, arr = report["dep"], report["arr"]
        terms = booking["operating_terms"]
        dispatch = booking["dispatch"]
        manifest = sorted((item.get("shipment_id") or "", item["weight_lbs"]) for item in dispatch["shipments"])
        _, loaded_cube = volume.consignment(dispatch)
        cube_room = self.cube_room[booking["aircraft"]]
        row.update(flight_number=booking["flight_number"], tail=booking["airframe"], out=departed, arrival=arrived,
                   direction=f"{cargo_demand.market_region(dep)}>{cargo_demand.market_region(arr)}",
                   ownership=terms["ownership"], expense_policy=terms["version"],
                   manifest_signature=sha256(json.dumps(manifest).encode()).hexdigest(),
                   category=booking["mission"]["category"], expenses=value["costs"],
                   block_min=report["block_min"], fuel_used_lbs=report["fuel_used_lbs"],
                   direct=value.get("direct_contribution", value["profit"] + value["costs"].get("ownership", 0)),
                   cargo_cube_m3=round(loaded_cube, 3), cube_room_m3=cube_room,
                   fully_allocated=economics.profit_share_basis(value),
                   aircraft_allocation=value.get("aircraft_allocation", 0))

    def report(self, con, app, flights, start, end):
        def totals(rows):
            revenue = sum(x["revenue"] for x in rows)
            profit = sum(x["fully_allocated"] for x in rows)
            capacity = sum(x["payload_limit_lbs"] for x in rows)
            cube_rows = [x for x in rows if x["cube_room_m3"]]
            cube = sum(x["cube_room_m3"] for x in cube_rows)
            direct = sum(x["direct"] for x in rows)
            return dict(flights=len(rows), profitable=sum(x["fully_allocated"] > 0 for x in rows), revenue=revenue,
                        direct=direct, direct_expenses=revenue-direct, allocated_profit=profit,
                        allocation=sum(x["aircraft_allocation"] for x in rows), loaded_lbs=sum(x["payload_lbs"] for x in rows),
                        empty_flights=sum(not x["payload_lbs"] for x in rows),
                        eligible_left_lbs=sum(max(0, x["available_lbs"]-x["payload_lbs"]) for x in rows),
                        volume_covered=len(cube_rows), volume_pct=round(100*sum(x["cargo_cube_m3"] for x in cube_rows)/cube, 2) if cube else None,
                        margin_pct=round(100*profit/revenue, 2) if revenue else None,
                        payload_pct=round(100*sum(x["payload_lbs"] for x in rows)/capacity, 2) if capacity else None)

        groups = {}
        for key in ("source", "aircraft", "sector", "direction", "ownership", "category"):
            grouped = defaultdict(list)
            for row in flights:
                grouped[row[key]].append(row)
            groups[key] = {k: totals(v) for k,v in sorted(grouped.items())}
        from finance_periods import Period
        import finance_reporting

        a, b = (datetime.fromtimestamp(ts, timezone.utc) for ts in (start, end))
        period = Period(a, b, b, "Isolated operating replay")
        summary = finance_reporting.summary(con, period, None, economics.DEFAULT_START_CAPITAL, end)
        revision, state = fleet_economics.current(con)
        expense_coverage = fleet_economics.coverage(con, state, app.programme_fleet(), app.load_json_file(app.FLEET_CUSTOM_PATH, {}))
        return dict(experiment=self.case, mode=self.mode, daily_profile=self.profile, measured_days=self.days,
                    result=totals(flights), breakdown=groups, cash=summary["treasury"],
                    commercial_state=self.market, schedule_profile=self.schedule,
                    legacy_seeded_tenure=self.legacy_seeded_tenure,
                    finance_revision=revision, coverage=expense_coverage,
                    expiry_scale=self.expiry_scale, organic=self.organic, organic_telemetry=dict(self.organic_telemetry),
                    company_postings=summary["company_ledger"],
                    delay_counts=dict(self.failures), tail_status=dict(con.execute("SELECT status,count(*) FROM airframes GROUP BY status")),
                    rotations=completed_rotations(flights, self.rotations),
                    flights=flights)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices="ABCDEF", required=True)
    parser.add_argument("--mode", choices=("matched","operating"), required=True)
    parser.add_argument("--demand", choices=("balanced","outstation","other-stations-150","expanded"), default="balanced")
    parser.add_argument("--market", choices=("legacy","mix","tariff","both"), default="legacy")
    parser.add_argument("--schedule", choices=("full","core"), default="full")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--warmup", type=int, default=7)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026,11,10))
    parser.add_argument("--discretionary", action="store_true")
    parser.add_argument("--organic", action="store_true", help="Use the isolated DC-04 Model E candidate generation.")
    parser.add_argument("--expiry-scale", type=float, default=1, help="Scale the native service hours in this isolated fixture.")
    parser.add_argument("--legacy-seeded-tenure", action="store_true",
                        help="Keep unclassified seed airframes for reproducing the initial operating evidence.")
    parser.add_argument("--scratch", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.days < 1 or args.warmup < 0 or args.output.exists():
        parser.error("Use positive measured days, nonnegative warm-up and a new output path.")
    if args.market != "legacy" and not (ROOT / "cargo_tariffs.py").is_file():
        parser.error("Use an isolated checkout with DC-04 to replay its commercial feature states.")
    if not 0.25 <= args.expiry_scale <= 1:
        parser.error("Choose an expiry scale from 0.25 to 1.")
    if args.organic and not (ROOT / "tools" / "cargo_demand_study.py").is_file():
        parser.error("Use an isolated checkout with the DC-04 demand study to replay its Model E candidate generation.")
    edits = {"fields": {}, "overrides": {}}
    if args.demand == "outstation":
        edits["overrides"] = {icao: {"origin_pct":150} for icao in ASIAN_EXPORTS}
    if args.demand == "other-stations-150":
        edits["fields"]["station_pct"] = 150
    if args.demand == "expanded":
        edits["fields"]["global_pct"] = 125
    if args.case == "F":
        edits["fields"]["global_pct"] = edits["fields"].get("global_pct", 100) * .75
        edits["overrides"].update({icao: {"origin_pct":75} for icao in ("PANC", "KCVG")})
    with TemporaryDirectory(prefix="fin03-replay-", dir=args.scratch) as data, ExitStack() as scope:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        import app

        start = datetime.combine(args.start, time(), timezone.utc).timestamp()
        source = replay.Inputs.load(None, ROOT / "data")
        experiment = Experiment(args)
        if args.expiry_scale != 1:
            scope.enter_context(patch.dict(cargo_orders.SERVICE_HOURS, {service: round(hours*args.expiry_scale)
                                                                      for service, hours in cargo_orders.SERVICE_HOURS.items()}))
        if args.organic:
            from tools import cargo_demand_study
            scope.enter_context(patch.object(cargo_supply, "tender_choices", cargo_demand_study.alternative_choices(
                cargo_supply.tender_choices, "E", 1, set(), experiment.organic_telemetry)))
        result = replay.simulate(app, edits, "balanced", args.seed, start, source, experiment=experiment)
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=2, sort_keys=True)
        out.write("\n")


if __name__ == "__main__":
    main()
