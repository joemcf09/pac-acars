"""Scenario inputs and retained chain measurements for isolated DC-04F replays."""
from collections import defaultdict
from datetime import datetime, timezone
import json
import math
import random

import cargo_demand
import cargo_markets
import cargo_orders
import economics

DAY = 86400
PACIFIC = {
    "VHHH": ("PAC7001", "PAC7014", "B77F", 0, 75_000, 30_000, 85, 5),
    "ZSPD": ("PAC7005", "PAC7019", "B748F", 1, 75_000, 25_000, 90, 0),
    "ZGGG": ("PAC7006", "PAC1468", "B748F", 3, 75_000, 25_000, 85, 5),
    "RKSI": ("PAC7003", "PAC7017", "MD11F", 4, 60_000, 20_000, 90, 0),
}
BANDS = ("baseline", "low", "moderate", "high")
STRESSES = ("reference", "empty-return", "lower-yield", "light-feeders", "otto-outage", "more-feeders")
DISTRIBUTION = ("diversified", "north-america")
FEEDERS = {"PAC7008", "PAC1469", "PAC1001", "PAC1024", "PAC1014", "PAC1022"}
# Publish only existing catalogue services in the scratch SOC database.
CONNECTIONS = ("PAC6001", "PAC5018", "PAC7007", "PAC7009", "PAC7010", "PAC7011", "PAC1009")


class Trial:
    def __init__(self, band, distribution, frequency, stress, require_fin03):
        self.band = band
        self.distribution = distribution
        self.frequency = frequency
        self.stress = stress
        self.require_fin03 = require_fin03
        self.fin03 = None
        self.unavailable = []
        self.trunks = frozenset(route for forward, back, *_ in PACIFIC.values() for route in (forward, back)) | {
            "PAC1474", "PAC7015"
        }
        self.returns = {back for _, back, *_ in PACIFIC.values()} | {"PAC7015"}

    def overrides(self, original):
        result = {icao: dict(row) for icao, row in original.items()}
        for source, (_, _, _, _, moderate, low, north, middle_east) in PACIFIC.items():
            row = result.setdefault(source, {})
            row["capacity_lbs"] = 1_000_000
            if self.band == "baseline":
                continue
            target = {"low": low, "moderate": moderate, "high": round(moderate * 1.4)}[self.band]
            shares = dict.fromkeys(cargo_markets.REGION_NAMES, 0) | {"NA": 100}
            if self.distribution == "diversified":
                shares.update(NA=north, EU=100-north-middle_east, ME=middle_east)
            row.update(organic_export_enabled=True, organic_export_lbs_day=target,
                       organic_export_distribution=shares, organic_export_gateways=["PANC", "KCVG", "KLAX"],
                       reason="Isolated DC-04F trial")
        return result

    def rotations(self, app, con, existing, at):
        available = {route["id"]: route["aircraft"] for route in app.commercial_connectivity(con, at)}
        rows = [row for row in existing if row[0] not in self.trunks]
        tick_minutes = cargo_orders.TICK_S // 60
        for forward, back, aircraft, weekday, *_ in PACIFIC.values():
            days = str(weekday)
            if self.frequency == 2:
                days += str((weekday + 3) % 7)
            turn = math.ceil((app.ROUTES[forward]["target_block_min"] + 150) / tick_minutes) * tick_minutes
            rows.append((forward, back, aircraft, days, "00:00", turn))
        rows.append(("PAC1474", "PAC7015", "B77F", "6", "02:00", 870))
        if self.stress == "more-feeders":
            rows.extend((("PAC7008", "PAC1469", "B763F", "0123456", "15:00", 540),
                         ("PAC1024", "PAC1045", "B763F", "0123456", "08:00", 360)))
        self.unavailable = [dict(outbound=forward, inbound=back, aircraft=aircraft)
                            for forward, back, aircraft, *_ in rows if forward in self.trunks
                            and any(aircraft not in available.get(route, ()) for route in (forward, back))]
        excluded = {item["outbound"] for item in self.unavailable}
        return tuple(row for row in rows if row[0] not in excluded)

    def operational(self, schedule, start, seed):
        removed = set()
        for items in schedule.values():
            for item in items:
                day = (item.time-start)//DAY
                if self.stress == "otto-outage" and 8 <= day < 19 and item.route in self.trunks:
                    removed.add(item.rotation)
                if self.stress == "light-feeders" and item.route in FEEDERS and item.operator == "human":
                    if random.Random(f"export-feeder/{seed}/{item.rotation}").random() < .65:
                        removed.add(item.rotation)
        return {when: [item for item in items if item.rotation not in removed] for when, items in schedule.items()}

    def quote(self, original):
        def stressed(service, origin, destination, distance):
            rate, source = original(service, origin, destination, distance)
            if cargo_demand.market_region(origin) == "AS" and cargo_demand.market_region(destination) == "NA":
                return round(rate * .8, 4), source
            return rate, source
        return stressed

    def initialize_finance(self, con, app, frames, begin):
        try:
            import fleet_economics
        except ModuleNotFoundError:
            if self.require_fin03:
                raise RuntimeError("This trial requires the FIN-03 integration snapshot.") from None
            return
        import fleet_market
        import staff_roles

        base = fleet_economics.initial()
        state = fleet_economics.amend(con, base, {"action": "reference"}, app.FLEET)
        staff_roles.audit(con, "CAL", fleet_economics.ACTION, fleet_economics.ROLE,
                          {"configuration": base}, {"configuration": state, "reason": "Isolated DC-04F trial"})
        self.fin03 = fleet_economics.current(con)
        for index, (tail, (aircraft, _)) in enumerate(sorted(frames.items())):
            rate = fleet_market.PRICES.get(aircraft, {}).get("lease") if index % 4 == 0 else None
            con.execute("""UPDATE airframes SET ownership=?, lease_rate=?, next_payment=?, owner_company=?
                WHERE reg=?""", ("leased" if rate else "owned", rate, begin+30*DAY if rate else None,
                                 "Isolated replay lessor" if rate else None, tail))

    def start_day(self, con, now):
        if self.fin03:
            import fleet_market

            fleet_market.tick(con, lambda *_: None, now)

    def operating_terms(self, app, booking, frame):
        if self.fin03:
            import fleet_economics

            revision, state = self.fin03
            code = booking["aircraft"]
            booking["operating_terms"] = fleet_economics.terms(state, revision, code, app.FLEET[code], dict(frame))

    def result(self, con, flights, start, end):
        import finance_reporting
        from finance_periods import Period

        a, b = (datetime.fromtimestamp(timestamp, timezone.utc) for timestamp in (start, end))
        finance = finance_reporting.summary(con, Period(a, b, b, "Isolated DC-04F"), None,
                                            economics.DEFAULT_START_CAPITAL, end)
        sources = {}
        rows = con.execute("""SELECT id,origin,destination,status,gross_weight_lbs,data FROM cargo_shipments
            WHERE created_at>=? AND created_at<? AND origin IN (SELECT value FROM json_each(?))
            AND booking_key LIKE 'ORDER:%'""", (start, end, json.dumps(list(PACIFIC))))
        for row in rows:
            data = json.loads(row["data"])
            if any(data.get(key) for key in ("non_commercial", "interline", "recovery")):
                continue
            region = cargo_demand.market_region(row["destination"])
            if not region:
                continue
            table = sources.setdefault(row["origin"], {})
            values = table.setdefault(region, dict(generated_lbs=0, supplemental_lbs=0, flown_lbs=0,
                landed_na_lbs=0, final_lbs=0, outstanding_lbs=0, expired_lbs=0))
            weight = row["gross_weight_lbs"]
            values["generated_lbs"] += weight
            values["supplemental_lbs"] += weight * bool(data.get("organic_export_path"))
            flight = con.execute("""SELECT to_station,status,details FROM cargo_movements
                WHERE shipment_id=? AND event_type='FLIGHT_ARRIVAL' AND event_time<?""", (row["id"], end)).fetchall()
            values["flown_lbs"] += weight * bool(flight)
            discharged = any(cargo_demand.market_region(event["to_station"] or "") == "NA"
                and (event["status"] == "AT_STATION" or (event["status"] or "").startswith("DELIVERED"))
                and not (json.loads(event["details"] or "{}").get("otto_routing") or {}).get("technical_stop")
                for event in flight)
            values["landed_na_lbs"] += weight * discharged
            if row["status"].startswith("DELIVERED"):
                values["final_lbs"] += weight
            elif row["status"] == "WITHDRAWN":
                values["expired_lbs"] += weight
            else:
                values["outstanding_lbs"] += weight

        by_rotation = defaultdict(list)
        for row in flights:
            by_rotation[row["rotation"]].append(row)
        rotations = []
        for key, rows in sorted(by_rotation.items()):
            if not any(row["route"] in self.trunks for row in rows):
                continue
            rows.sort(key=lambda row: row["time"])
            closed = rows[0]["origin"] == rows[-1]["destination"] and all(
                previous["destination"] == following["origin"] for previous, following in zip(rows, rows[1:]))
            views = [row.get("allocated_economics") for row in rows]
            complete = closed and all(view and view["fully_allocated_contribution"] is not None for view in views)
            rotations.append(dict(rotation=key, closed=closed, sectors=[row["sector"] for row in rows],
                loads=[row["payload_lbs"] for row in rows], allowances=[row["room_lbs"] for row in rows],
                recognized_usd=sum(row["known_awb_cents"] for row in rows)/100,
                recorded_contribution=sum(row["contribution"] for row in rows),
                allocated_contribution=sum(view["fully_allocated_contribution"] for view in views) if complete else None))

        return dict(band=self.band, distribution=self.distribution, rotations_per_week=self.frequency,
                    stress=self.stress, fin03_revision=self.fin03[0] if self.fin03 else None,
                    unavailable_rotations=self.unavailable,
                    sources=sources, trunk_rotations=rotations, treasury=finance["treasury"],
                    company_postings=finance["company_ledger"])
