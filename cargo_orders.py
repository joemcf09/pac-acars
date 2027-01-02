"""Customer orders: freight that exists before any pilot books a flight.

PAC's hubs and busiest stations keep a stock of real-company consignments waiting for their next leg, the way a
cargo airline's warehouse always has freight booked by forwarders. Orders are built by the same paperwork engine
as a booked flight (units, handling codes, dangerous goods, air waybill), stored as persistent shipments at the
station, and loaded onto a flight like any other waiting freight.

Each order has a deadline. One nobody picks up is rolled to "another carrier" a day after its deadline: the box
still gets delivered, just not by PAC. The cost is realistic rather than a fake penalty: PAC loses the revenue it
could have flown (reported for the record, no cash leaves the treasury) and the shipper's account standing drops,
so it tenders less freight to PAC afterwards. Pilots are never penalized. In Unified Persistent Cargo mode the common
timetable worker runs stocking. Legacy stocking follows the existing cargo page cadence.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import math
import random
import time
import uuid

import aircraft_performance
import cargo_demand
import cargo_markets
import cargo_management
import warehouse_pressure
import cargo_manifest
import cargo_network
import cargo_supply
import cargo_tariffs
import cargo_themes
import commodity_catalog
import companies
import charter_customers
import dispatch
import economics
import lanes as lane_rep
import accounts
import seasons
import warehouses
import shipments
import native_cargo
import volume
from sim_sources import gc_distance_nm

ORDER_PILOT = "PAC-OPS"
TICK_S = 30 * 60
SETTING = "unified_persistent_cargo"
STATIONS_PER_TICK = 32
TENDERS_PER_ORIGIN = 12
LEGACY_EXPORT_TENDERS_PER_VISIT = 3


def enabled(st):
    return st.get(SETTING) is True


def scheduled(mission):
    sector = mission.get("soc") or mission.get("soc_basic") or {}
    return (mission.get("category") == "Scheduled" and not sector.get("contract_id")
            and cargo_demand.market_freight(mission))


def empty_offer(mission):
    result = {**mission, "payload_lbs": 0, SETTING: True,
              "briefing": "Load available warehouse shipments through the load sheet."}
    for key in ("scheduled_demand", "cargo_density", "volume_cap", "weight_cap", "load_estimate"):
        result.pop(key, None)
    return result

HUBS = ("KCVG", "KMIA", "LIMC", "OMDW", "VHHH", "PANC")
SERVICE_HOURS = {"EXPRESS": 36, "PRIORITY": 48, "TEMP CONTROLLED": 48, "TEMP CONTROLLED FROZEN": 48, "LIVE ANIMALS": 36,
                 "DANGEROUS GOODS": 96, "VALUABLES": 48, "AOG": 24, "HUMANITARIAN": 72}


def policy(st, config=None):
    def num(k, d, lo, hi):
        try:
            return max(lo, min(hi, int(float(st.get(k, d)))))
        except (TypeError, ValueError):
            return d
    result = {"enabled": st.get("cargo_orders_enabled", True) is not False,
              "hub_target": num("cargo_orders_hub_target", 6, 0, 40),
              "station_target": num("cargo_orders_station_target", 2, 0, 20),
              "stations": num("cargo_orders_stations", 12, 0, 60)}
    return result | config.get("legacy", {}) if config else result


def stations(routes, n):
    """The hubs, then the stations with the most scheduled departures."""
    dep = {}
    for r in routes:
        if r.get("category") == "Scheduled":
            o = (r.get("origin") or {}).get("icao")
            dep[o] = dep.get(o, 0) + 1
    busy = [s for s, _ in sorted(dep.items(), key=lambda kv: -kv[1]) if s not in HUBS]
    return [h for h in HUBS if h in dep] + busy[:n]


def _waiting(con, station):
    return con.execute("""SELECT COUNT(*) FROM cargo_shipments WHERE current_station=? AND status IN ('AT_STATION','HELD_AT_STATION')
        AND reserved_booking_key IS NULL""", (station,)).fetchone()[0]


def payload_ceiling(route, code, profile):
    if route.get("rotation_path"):
        from schedule_rotations import path_payload

        return path_payload(route, code, lambda leg, kind: payload_ceiling(leg, kind, profile))
    if not profile or profile.get("retired"):
        return 0
    origin, dest = route["origin"], route["destination"]
    if not route.get("gravel_kit") and any(a.get("rwy_ft") and a["rwy_ft"] < profile.get("min_rwy_ft", 0) for a in (origin, dest)):
        return 0
    distance = route.get("distance_nm")
    if not distance and all(a.get(key) is not None for a in (origin, dest) for key in ("lat", "lon")):
        distance = gc_distance_nm(origin["lat"], origin["lon"], dest["lat"], dest["lon"])
    return (aircraft_performance.estimated_payload(code, profile, distance) or 0) if distance else 0


def order_capacity(route, code, fleet, payload_limit=None):
    """The usable payload shared by tender selection, paperwork and admission."""
    profile = fleet.get(code)
    if not profile or profile.get("retired"):
        return 0
    if payload_limit and route.get("rotation_path"):
        return payload_limit(route, code)
    ceiling = payload_ceiling(route, code, profile)
    return min(ceiling, payload_limit(route, code)) if ceiling and payload_limit else ceiling


def order_transit_minutes(route, code, fleet, onward, distribution, road, payload_limit):
    """Minimum feasible journey from first departure to commercial delivery."""
    def block(leg, aircraft):
        return (leg.get("target_block_min") or economics.planned_block(fleet[aircraft], leg.get("distance_nm") or 0))

    def elapsed(offer, aircraft):
        if not offer.get("rotation_path"):
            return block(offer, aircraft)
        paths = offer.get("rotation_paths") or [offer["rotation_path"]]
        return min((sum(block(leg, aircraft) + leg.get("ground_before_min", 0) for leg in path)
                    for path in paths if all(aircraft in leg["aircraft"] and
                    order_capacity(leg, aircraft, fleet, payload_limit) for leg in path)), default=0)

    minutes = elapsed(route, code)
    for connection in (onward, distribution):
        if connection:
            # Reuse the existing transfer allowance for each change of aircraft.
            minutes += 12 * 60 + min((elapsed(connection, aircraft) for aircraft in connection["aircraft"]
                                      if order_capacity(connection, aircraft, fleet, payload_limit)), default=0)
    return minutes + (12 * 60 if road else 0)


_net = {"airports": [], "routes": []}
TRUCK_SHARE = 0.3


def learn(routes):
    routes = list(routes)
    _net.update(routes=routes, airports=sorted(({(r.get("destination") or {}).get("icao") for r in routes} |
                                               {(r.get("origin") or {}).get("icao") for r in routes}) - {None}))


def _truck_final(route, rng):
    """Sometimes a forwarder books freight for a town near the route's destination: PAC flies it in and the last
    leg (up to 300 nm) goes by truck. Only airports PAC can't fly on to from the destination."""
    dest = route["destination"]["icao"]
    if rng.random() >= TRUCK_SHARE:
        return None
    near = [a for a in _net["airports"] if a not in (dest, route["origin"]["icao"]) and cargo_network.nearby(dest, a)
            and not cargo_network.has_route(_net["routes"], dest, a)]
    return rng.choice(sorted(near)) if near else None


def make_order(con, route, fleet, pilot, rng, now, season=None, *, admission=None, onward=None, customer=None, truck_final=None, target_weight=None, config=None, commodity_mix=False, revised_tariff=False,
               distribution=None, organic_export=False, strategic_native=False, manual_stock=None, maximum_lbs=None,
               payload_limit=None, revised_allocation=False, prepared=None, departure=None, individual=False,
               deterministic=False, shipper_rates=None):
    """One or two consignments from a full paperwork run on this route, stored as waiting freight at its origin."""
    capacities = {code: room for code in route.get("aircraft") or []
                  if (room := order_capacity(route, code, fleet, payload_limit))}
    if not capacities:
        return []
    code = rng.choice(list(capacities))
    seed = f"order-{rng.getrandbits(64):016x}" if admission else f"order-{uuid.uuid4().hex[:12]}"
    if season:
        route = dict(route, cargo=season["cargo"])      # the dispatcher builds that season's freight
    origin, dest = route["origin"]["icao"], route["destination"]["icao"]
    path = (dest,)
    if onward or truck_final:
        path += (onward["destination"]["icao"] if onward else truck_final,)
    if distribution:
        path += (distribution["destination"]["icao"],)
    if commodity_mix:
        key, text = commodity_catalog.choose(route.get("cargo") or "General cargo", origin, path[-1], path,
                                            datetime.fromtimestamp(now, timezone.utc).month, seed)
        route = dict(route, cargo=text, commodity_catalogue_version=commodity_catalog.VERSION)
        if key:
            profile = commodity_catalog.PROFILES[key]
            item = commodity_catalog.item(key)
            pack = commodity_catalog.pack(key, random.Random(f"{seed}|pack"))
            route.update(cargo=item[0], commodity_profile=key,
                         cargo_density=dict(kg_m3=pack["kg_m3"], items={item[0]: pack}))
            if key == "empty_uld":
                route.update(payload_lbs=420, empty_uld_reposition=True)
    fake = {"mission": route, "aircraft": code, "ofp": None, "flight_number": route["id"], "requested_at": now,
            "airframe": None, "manifest_seed": seed, "cargo_room_lbs": capacities[code]}
    if individual:
        weight = math.floor(min(target_weight, maximum_lbs, capacities[code] / 2))
        if weight <= 0 or route.get("empty_uld_reposition"):
            return []
        d = dispatch.warehouse_tender(route, code, fleet[code], weight, seed, now)
    else:
        d = dispatch.generate(fake, fleet, pilot)
    if d.get("ferry") or not d.get("shipments"):
        return []
    if not admission:
        shipments.enrich(d)
    final = truck_final if admission else None if season else _truck_final(route, rng)
    last = distribution or onward
    terminal = last["destination"] if last else {"icao": final, "city": None} if final else route["destination"]
    legacy_lbs = None
    if not admission and config and config["overrides"].get(origin, {}).get("capacity_lbs") is not None:
        legacy_lbs = warehouses.legacy_shelf_inventory(con, origin).get(origin, (0, 0))[1]
        legacy_limit = warehouses.capacity(origin, config)*warehouses.LEGACY_ADMISSION
    small_cap = min(capacities.values())
    pool = [s for s in d["shipments"] if (s.get("weight_lbs") or 0) <= small_cap * 0.5 and (s.get("destination") or {}).get("icao") in (None, dest)]
    rng.shuffle(pool)
    made = []
    if maximum_lbs is not None:
        pool = [item for item in pool if item["weight_lbs"] <= maximum_lbs]
    if target_weight is not None:
        pool.sort(key=lambda item: abs(item["weight_lbs"] - target_weight))
        pool = pool[:3]
    else:
        pool = pool[:rng.choice((1, 1, 2))]
    transit_minutes = (order_transit_minutes(route, code, fleet, onward, distribution, final, payload_limit)
                       if revised_allocation and pool and admission else 0)
    authored = bool(cargo_themes.theme_key(route))
    for s in pool:
        units = [{**p, "dg_entry": next((g for g in d.get("dg") or [] if g.get("pos") == p.get("pos") and g.get("awb") == s["awb"]), None)}
                 for p in d.get("positions") or [] if p.get("awb") == s["awb"]]
        if not units:
            continue
        if shipments.classify_warehouse_order(s, units, route, authored=authored) and not admission:
            s.pop("awb_doc", None)
            shipments.enrich(dict(d, shipments=[s]))
        if customer:
            s["shipper"] = {**s["shipper"], "name": customer["name"]}
        if admission:
            if onward or final:
                shipments.reroute_consignment(s, terminal, dest, rng)
                forwarder = companies.forwarder(s["sector"], rng, (shipments.region(origin), shipments.region(terminal["icao"])))
                s["agent"] = forwarder if forwarder and not s["shipper"]["name"].startswith(forwarder) else None
            else:
                s["destination"] = terminal
            s.pop("awb_doc", None)
            shipments.enrich(dict(d, shipments=[s]))
            doc = s["awb_doc"]
            doc["track"] = [event for event in doc["track"] if event["code"] in ("BKD", "RCS")]
        if (not individual or organic_export) and not s.get("non_commercial") and not accounts.keeps_order(s["shipper"]["name"], rng, shipper_rates):
            continue        # an unhappy account booked this one with another carrier
        if admission and not admission(s, units, onward):
            continue
        if legacy_lbs is not None:
            weight = s.get("weight_lbs") or 0
            if legacy_lbs+weight >= legacy_limit:
                continue
            legacy_lbs += weight
        sid = (uuid.uuid5(uuid.NAMESPACE_URL, f"PAC stock|{now}|{origin}|{path}|{seed}|{s['awb']}").hex
               if deterministic else uuid.uuid4().hex)
        hours = SERVICE_HOURS.get(s.get("service"), 72) + rng.choice((0, 12, 24))
        promise_seconds = hours * 3600 + (12 * 3600 if final or onward else 0)
        deadline = now + max(promise_seconds, transit_minutes * 60)
        data = dict(s, cargo_source_awb=s["awb"], shipment_id=sid, unit_details=units, order=True,
                    deadline=deadline,
                    destination=terminal,
                    **({SETTING: True, "origin": route["origin"],
                        "packaging_state": "equipment" if s.get("non_commercial") else "repackable"} if admission else {}),
                    **({"customer_ref": customer["ref"]} if customer else {}),
                    **({"connection": dest} if onward else {}),
                    **({"organic_export_path": path} if organic_export else {}),
                    **({"strategic_export_path": path} if manual_stock and manual_stock["strategic"] else {}),
                    **({"manual_stock": manual_stock} if manual_stock else {}),
                    **({"truck_from": dest} if final else {}),
                    **({"departure_cargo": departure} if departure else {}),
                    **({"season": season["id"], "season_name": season["name"]} if season else {}))
        # These are newly built orders. Complete handling after sizing,
        # admission and commercial paperwork, before either writer saves them.
        native_cargo.complete(data, units, f"{seed}|{s['awb']}", authored=authored, description=route.get("cargo") or "")
        if problem := cargo_manifest.problem({"id": sid, "awb": s["awb"], "data": data}):
            raise ValueError(problem)
        if admission:
            if revised_tariff and not data.get("commodity_id"):
                key = commodity_catalog.classify(data["contents"])
                if key and commodity_catalog.PROFILES[key]["valuation"] != "non_commercial":
                    data.update(commodity_id=key, commodity_group=commodity_catalog.PROFILES[key]["group"],
                                commodity_version=commodity_catalog.VERSION)
        receipt = {"deadline": deadline, "service": s.get("service"), "forwarder": s.get("agent"),
                   "weight_lbs": s["weight_lbs"], "pieces": s["pieces"],
                   **({"organic_export_lbs": s["weight_lbs"],
                       "organic_export_region": cargo_demand.market_region(terminal["icao"])} if organic_export else {}),
                   **({"strategic_native": True} if strategic_native and not s.get("non_commercial") else {}),
                   **({"manual_stock": manual_stock} if manual_stock else {}),
                   **({"departure_cargo": departure} if departure else {}),
                   **({"truck_from": dest} if final else {}),
                   **({"season": season["name"]} if season else {})}
        if organic_export:
            data["generation_source"] = "strategic_export"
        if prepared is None:
            made.append(receive_order(con, origin, data, receipt, now, revised_tariff=revised_tariff))
        else:
            prepared.append((data, receipt))
        if target_weight is not None:
            break
    return made


def receive_order(con, origin, data, receipt, now, *, revised_tariff=False, awb=None):
    """Persist an accepted tender with its permanent AWB and intake event."""
    awb = awb or cargo_network._next_awb(con, set())
    source = data["cargo_source_awb"]
    sid = data["shipment_id"]
    cargo_network._rewrite_awbs(data, {source: awb})
    terminal = data["destination"]["icao"]
    if data.get(SETTING):
        cargo_tariffs.freeze(con, data, origin, terminal, revised=revised_tariff)
    doc = data.get("awb_doc") or {}
    con.execute("""INSERT INTO cargo_shipments (id, awb, booking_key, source_awb, origin, destination, current_station, status,
        shipper, consignee, commodity, pieces, gross_weight_lbs, chargeable_weight_kg, priority, handling, security_status,
        reserved_booking_key, reserved_previous_status, data, created_at, updated_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (sid, awb, f"ORDER:{sid}", source, origin, terminal, origin, "AT_STATION", data["shipper"]["name"],
         data["consignee"]["name"], data.get("contents") or "", int(data.get("pieces") or 0),
         float(data.get("weight_lbs") or 0), doc.get("chg_kg"), data.get("service"),
         json.dumps(data.get("handling") or []), (doc.get("screen") or {}).get("status"), None, None,
         json.dumps(data, separators=(",", ":"), ensure_ascii=False), now, now))
    con.execute("""INSERT INTO cargo_movements (shipment_id, event_key, event_type, event_time, from_station, to_station,
        pilot_id, flight_number, status, details) VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (sid, f"order:{sid}", "ORDER_RECEIVED", now, None, origin,
         (receipt.get("manual_stock") or {}).get("actor", ORDER_PILOT), None, "AT_STATION",
         json.dumps(receipt, separators=(",", ":"))))
    return awb


# Real freighter operators a forwarder might re-book onto. Named for immersion only; no affiliation or
# endorsement is implied, and nothing here reflects on the real carriers.
CARRIERS = ("Cargolux", "Atlas Air", "Kalitta Air", "Nippon Cargo Airlines", "Silk Way West",
            "Cathay Cargo", "Emirates SkyCargo", "Qatar Airways Cargo", "China Airlines Cargo", "ABX Air")


def _forfeit(service, chg_kg, gross_lbs):
    """What PAC leaves on the table when a waiting shipment rolls to another carrier: the freight charge it
    would have earned, from the chargeable weight and the per-kg rate for that service (shipments.RATE)."""
    name = service.upper() if isinstance(service, str) else ""
    lo, hi, _cls = shipments.RATE.get(name, shipments.DEFAULT_RATE)
    kg = chg_kg or (gross_lbs or 0) / 2.20462
    return round(max(0.0, kg) * (lo + hi) / 2)


def _roll_news(con, n, lost, now):
    try:
        s = "" if n == 1 else "s"
        them = "it" if n == 1 else "them"
        con.execute("INSERT INTO news (time, kind, title, body, important, expires, author) VALUES (?,?,?,?,?,?,?)",
            (now, "news", f"{n} shipment{s} rolled to another carrier",
             f"{n} consignment{s} sat past deadline, so the forwarders moved {them} to other carriers. The freight still gets "
             f"delivered, just not by us: PAC lost about ${lost:,.0f} of revenue it could have flown, and those shippers now "
             f"think twice before tendering to PAC again. Clear the backlog on the Cargo inventory to keep the freight, and "
             f"the accounts, ours.",
             0, now + 7 * 86400, "PAC Operations"))
    except Exception as e:      # no news table in a bare test database: the rollover still happens
        print("roll news:", e)


ROLLOVER_GRACE_S = 86400
INTERMEDIATE_BATCH = 12
_INTERMEDIATE_SERVICES = {"GENERAL", "EXPRESS", "PRIORITY"}
_INTERMEDIATE_SHC = {"GEN", "EAP", "EAW", "XPS"}


def rollover_candidates(con, now, *, intermediate_only=False, shipment_ids=None):
    """Yield qualifying orders with current, separately protected intermediate custody."""
    clause = "AND s.current_station!=s.origin" if intermediate_only else ""
    if shipment_ids is not None:
        clause += " AND s.id IN (SELECT value FROM json_each(:shipments))"
    # Skip fresh receipts and orders with no recorded deadline. The Python check
    # handles ambiguous deadlines and values within SQLite's timestamp rounding margin.
    rows = con.execute("""WITH waiting AS (
        SELECT s.id,s.awb,s.current_station,s.origin,s.destination,s.chargeable_weight_kg,
            s.gross_weight_lbs,s.pieces,s.priority,s.data,s.claimed_by,s.claimed_until,s.status,
            receipt.details AS receipt
        FROM cargo_shipments s
        LEFT JOIN cargo_movements receipt ON receipt.id=(
            SELECT m.id FROM cargo_movements m WHERE m.shipment_id=s.id AND m.event_type='ORDER_RECEIVED'
            ORDER BY m.event_time,m.id LIMIT 1)
        WHERE s.booking_key LIKE 'ORDER:%'
        AND (s.status='AT_STATION' OR (s.status='HELD_AT_STATION'
         AND CASE WHEN json_valid(s.data) THEN json_extract(s.data,'$.unified_persistent_cargo')=1 END))
        AND s.reserved_booking_key IS NULL """ + clause + """
        )
        SELECT * FROM waiting WHERE (
            SELECT CASE WHEN COUNT(*)=0 THEN CASE
                WHEN (waiting.receipt IS NULL OR json_valid(waiting.receipt)) AND json_valid(waiting.data) THEN (
                    SELECT COUNT(*)=0 OR (COUNT(*)=1 AND MAX(type IN ('integer','real') AND atom>0 AND atom<:limit AND atom+:grace>:fresh))
                    FROM json_each(waiting.data) WHERE key='deadline'
                ) ELSE 0 END
                ELSE COUNT(*)=1 AND MAX(type IN ('integer','real') AND atom>0 AND atom<:limit AND atom+:grace>:fresh) END
            FROM json_each(CASE WHEN json_valid(waiting.receipt) THEN waiting.receipt END)
            WHERE key='deadline'
        ) IS NOT TRUE""", {"limit": cargo_network.DEADLINE_LIMIT, "grace": ROLLOVER_GRACE_S, "fresh": now + .001,
                            "shipments": json.dumps(shipment_ids) if shipment_ids is not None else None})
    manifests = None
    bridge_table = bool(con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bridge_inbound'").fetchone())
    pireps = bool(con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pireps'").fetchone())
    otto = bool(con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='otto_flights'").fetchone())
    for row in rows:
        data = cargo_network.shipment_data(row["data"])
        receipt_due = cargo_network.shipment_data(row["receipt"]).get("deadline")
        deadline = receipt_due if cargo_network.valid_deadline(receipt_due) else data.get("deadline")
        if not (cargo_network.valid_deadline(deadline) and now > deadline + ROLLOVER_GRACE_S):
            continue
        if (data.get("interline") or data.get("recovery") or data.get("contract") or data.get("contract_id")
                or (bridge_table and con.execute("SELECT 1 FROM bridge_inbound WHERE shipment_id=? LIMIT 1",
                                                  (row["id"],)).fetchone())):
            continue
        if manifests is None:
            manifests = cargo_network.current_manifest_refs(con)
        if row["id"] in manifests[0] or row["awb"] in manifests[1]:
            continue
        if data.get(SETTING) and row["claimed_by"] and (row["claimed_until"] or 0) >= now:
            continue
        if row["current_station"] == row["origin"]:
            yield row, data, deadline, "origin"
            continue
        service, shc = data.get("service") or row["priority"], data.get("shc") or []
        if (not all(cargo_network.station_code(row[k]) for k in ("current_station", "origin", "destination"))
                or row["current_station"] == row["destination"]
                or row["gross_weight_lbs"] <= 0 or row["pieces"] <= 0
                or (row["claimed_by"] and (row["claimed_until"] or 0) >= now)
                or (not data.get(SETTING) and (not isinstance(service, str) or service not in _INTERMEDIATE_SERVICES
                    or not isinstance(shc, list) or any(not isinstance(c, str) or c not in _INTERMEDIATE_SHC for c in shc)))):
            continue
        movement = con.execute("""SELECT event_type,event_key,status,to_station,pirep_id,details FROM cargo_movements
            WHERE shipment_id=? AND event_type IN
            ('FLIGHT_ARRIVAL','FLIGHT_REJECTED','FLIGHT_REINSTATED','FLIGHT_NOT_CREDITED')
            ORDER BY event_time DESC,id DESC LIMIT 1""", (row["id"],)).fetchone()
        if not (movement and movement["event_type"] == "FLIGHT_ARRIVAL"
                and movement["status"] == row["status"] and movement["to_station"] == row["current_station"]
                and (data.get(SETTING) or
                     cargo_network.shipment_data(movement["details"]).get("native_intermediate_arrival") is True)):
            yield row, data, deadline, "historical_intermediate"
            continue
        accepted = pireps and con.execute("""SELECT 1 FROM pireps WHERE id=? AND review_status='Accepted'
                                              AND COALESCE(demo,0)=0""", (movement["pirep_id"],)).fetchone()
        if otto and movement["event_key"].startswith("OTTO:"):
            operation = movement["event_key"].split(":", 2)[1]
            accepted = con.execute("""SELECT 1 FROM otto_flights
                WHERE id=? AND status='Completed' AND arr=?""", (operation, row["current_station"])).fetchone()
        yield row, data, deadline, "intermediate" if accepted else "unconfirmed_intermediate"


def intermediate_rollover_report(con, now):
    out = {name: {"shipments": 0, "weight_lbs": 0} for name in
           ("historical_intermediate", "unconfirmed_intermediate", "intermediate")}
    for row, _, _, disposition in rollover_candidates(con, now, intermediate_only=True):
        out[disposition]["shipments"] += 1
        out[disposition]["weight_lbs"] += row["gross_weight_lbs"]
    return out


def withdraw_stale(con, now, *, intermediate_enabled=True, shipment_ids=None, writer_deadline=None, check_writer=None):
    """Use the original promise and grace. New intermediate custody requires an accepted arrival."""
    gone, commercial, lost, onward = 0, 0, 0, 0
    if shipment_ids == []:
        return gone
    for row, data, deadline, disposition in rollover_candidates(con, now, shipment_ids=shipment_ids):
        if check_writer is not None:
            check_writer()
        if writer_deadline is not None and time.monotonic() >= writer_deadline:
            break
        if disposition == "intermediate":
            if not intermediate_enabled or onward >= INTERMEDIATE_BATCH:
                continue
        elif disposition != "origin":
            continue
        sid = row["id"]
        event_key = f"withdrawn:{sid}"
        doc = data.get("awb_doc") or {}
        if data.get("non_commercial"):
            revenue, carrier = 0, None
        else:
            revenue = (doc["freight"] if doc.get("tariff_reference") else
                       _forfeit(data.get("service") or row["priority"], row["chargeable_weight_kg"], row["gross_weight_lbs"]))
            carrier = random.Random(f"roll|{sid}").choice(CARRIERS)
        forwarder = data.get("agent") or data.get("forwarder") or "the forwarder"
        reason = ("Missed its delivery deadline while waiting for onward carriage." if disposition == "intermediate"
                  else "Not picked up before its deadline.")
        details = {"reason": (f"{reason} {forwarder} rolled it to {carrier}." if carrier else
                                    "Company equipment movement expired."), "carrier": carrier,
                         "lost_revenue": revenue, "deadline": deadline, "remaining_lbs": row["gross_weight_lbs"],
                         "pieces": row["pieces"], "previous_status": row["status"], "disposition": disposition}
        if not withdraw_order(con, row, now, ORDER_PILOT, "ORDER_WITHDRAWN", event_key, details):
            continue
        gone += 1
        commercial += carrier is not None
        lost += revenue
        onward += disposition == "intermediate"
    if commercial:
        _roll_news(con, commercial, lost, now)
    return gone


def withdraw_order(con, row, now, actor, event, event_key, details):
    """Retire a selected AWB from available stock while preserving its history."""
    moved = con.execute("""UPDATE cargo_shipments SET status='WITHDRAWN', updated_at=? WHERE id=?
        AND status=? AND reserved_booking_key IS NULL AND current_station=?
        AND NOT EXISTS (SELECT 1 FROM cargo_movements WHERE event_key=?)""",
                        (now, row["id"], row["status"], row["current_station"], event_key)).rowcount
    if moved:
        con.execute("""INSERT INTO cargo_movements (shipment_id,event_key,event_type,event_time,from_station,to_station,
            pilot_id,status,details) VALUES (?,?,?,?,?,?,?,?,?)""",
            (row["id"], event_key, event, now, row["current_station"], None, actor, "WITHDRAWN", json.dumps(details)))
    return bool(moved)


def can_load_order(route, fleet, pilot, now, shipment, units, payload_limit, *, templates=None, stored_item=None):
    if stored_item is not None and shipment.get("stock_fit_reference"):
        shipment, units = native_cargo.stock_fit(shipment, units)
        stored_item = dict(stored_item, handling=shipment.get("handling"))
    weight = shipment["weight_lbs"]
    cube = (shipment.get("awb_doc") or {}).get("vol_m3")
    fake = {"mission": empty_offer(route), "ofp": None, "flight_number": route["id"],
            "requested_at": now, "manifest_seed": "stock-capacity"}
    item = dict(stored_item or {"id": "stock", "awb": shipment["awb"], "destination": shipment["destination"]["icao"]},
                data=dict(shipment, unit_details=units), preserve_admission_envelope=True)
    if templates is not None and stored_item is None:
        item["data"].setdefault("packaging_state", "repackable")
    for code in route["aircraft"]:
        ceiling = order_capacity(route, code, fleet, payload_limit)
        if not ceiling or weight > ceiling:
            continue
        capacity = volume.effective_capacity_m3(fleet[code])
        if capacity and isinstance(cube, (int, float)) and cube > capacity:
            continue
        booking = dict(fake, aircraft=code, cargo_room_lbs=ceiling)
        try:
            if templates is None:
                sheet = dispatch.generate(booking, fleet, pilot)
            else:
                key = (route["id"], route["origin"]["icao"], route["destination"]["icao"], code, ceiling)
                if key not in templates:
                    templates[key] = dispatch.generate(booking, fleet, pilot)
                sheet = dispatch.copy_empty_transfer_sheet(templates[key])
            dispatch.attach_transfers(sheet, [item], booking)
        except ValueError:
            continue
        return True
    return False


def stock_tender(con, market, demand, target, network, fleet, pilot, rng, now, customer, admission, *, settings=None,
                 organic_export=False, strategic_native=False, manual_stock=None, maximum_lbs=None, payload_limit=None,
                 individual=False, prepared=None, shipper_rates=None):
    if market.customer_ref and not customer:
        return [], False
    profile = market.profile
    cargo, season = profile.get("cargo"), None
    settings = settings or {}
    if commodity_catalog.enabled(settings) and market.path == (market.final,) and not market.customer_ref:
        authored = market.first.get("cargo") or ""
        if (commodity_catalog.commercial_description(authored).casefold() in commodity_catalog.MARKET_GENERIC
                or commodity_catalog.EQUIPMENT.search(authored)):
            cargo = authored
    if market.customer_ref and market.customer_ref.startswith("charter:"):
        key = market.customer_ref.partition(":")[2]
        catalogue = next(c for c in charter_customers.CUSTOMERS if c["id"] == key)
        cargo = rng.choice(catalogue["shipments"])["cargo"]
    elif demand.seasons and rng.random() < (demand.seasonal_factor - 1) / demand.seasonal_factor:
        # The seasonal increment has already increased the market score. Use
        # its share of the tenders for the matching commodity.
        season = seasons.BY_ID[rng.choice(demand.seasons)]
    dest = network.airports[market.final]
    prepared_lbs = target * rng.uniform(1.8, 2.7)
    if maximum_lbs is not None:
        prepared_lbs = min(prepared_lbs, maximum_lbs * rng.uniform(.75, 1.20))
    route = dict(market.first, cargo=cargo or "General freight", priority=profile.get("priority", "Standard"),
                 title=f"{market.first['origin']['icao']} to {dest['icao']}",
                 payload_lbs=max(500, round(prepared_lbs)))
    public = cargo_supply.public_native_market(market)
    eligible = public and not season
    if prepared is not None:
        start = len(prepared)
    made = make_order(con, route, fleet, pilot, rng, now, season, admission=admission, onward=market.onward,
                      customer=customer, truck_final=market.final if market.truck else None, target_weight=target,
                      commodity_mix=eligible and commodity_catalog.enabled(settings),
                      revised_tariff=eligible and cargo_tariffs.enabled(settings),
                      **({"revised_allocation": True} if cargo_supply.allocation_enabled(settings) else {}),
                      **({"payload_limit": lambda _, code: payload_limit(market.first, code)} if payload_limit else {}),
                      **({"manual_stock": manual_stock, "distribution": market.distribution} if manual_stock else {}),
                      **({"strategic_native": True} if strategic_native and public else {}),
                      **({"distribution": market.distribution, "organic_export": True} if organic_export else {}),
                      individual=individual, maximum_lbs=maximum_lbs, prepared=prepared, deterministic=prepared is not None, shipper_rates=shipper_rates)
    if prepared is not None:
        made = [data["shipment_id"] for data, _ in prepared[start:]]
    return made, season is not None


def strategic_tender_limit(choices, frequencies, budget, regional, visit_days, queue_load):
    if queue_load is None:
        return LEGACY_EXPORT_TENDERS_PER_VISIT
    first_legs = {}
    for market, _, _, _ in choices:
        route = market.first
        first_legs[route["origin"]["icao"], route["destination"]["icao"]] = route
    capacity = math.fsum(queue_load(route) for route in first_legs.values()) * visit_days
    regions = {demand.destination.region for _, demand, _, _ in choices}
    remaining = min(budget, math.fsum(regional.get(region, 0) for region in regions))
    attempts = math.fsum(frequencies)
    if not attempts or not capacity or remaining <= 0:
        return 0
    # Bound work in whole tenders using the same weights as the existing draw.
    pounds = math.fsum(rate * target for (_, _, target, _), rate in zip(choices, frequencies))
    return min(TENDERS_PER_ORIGIN, math.ceil(min(capacity, remaining) * attempts / pounds))


def unified_stock(con, routes, fleet, pilot, config, reps, rng, now, payload_limit, published, *, settings=None,
                  daily_markets=None, daily_network=None, admission_plan=None, requirements_only=False):
    """Draw whole tenders from bounded commercial markets inside the stock transaction."""
    import cargo_daily
    import schedule_planning

    fields = config["fields"]
    curve = warehouse_pressure.active_curve(config)
    model = cargo_markets.DemandModel(config["participation"], datetime.fromtimestamp(now, timezone.utc).date(),
                                     season_factor=1 + fields["season_pct"] / 100)
    result = {"created": 0, "embargoed": [], "season": 0, "stations_visited": 0}
    daily_mode = cargo_daily.enabled(settings or {})
    ordinary = not daily_mode and (settings or {}).get(cargo_daily.ORDINARY, True)
    strategic = (settings or {}).get(cargo_daily.STRATEGIC, True)
    if model.excluded or not fields["global_pct"] or (not ordinary and not strategic):
        return result
    if not ordinary and not any(cargo_supply.export_target(config, origin, HUBS) for origin in config["overrides"]):
        return result
    network = daily_network or cargo_supply.network(routes,
        recurring=frozenset() if daily_mode else cargo_supply.recurring_legs(reps, published, now, fields),
        revised_allocation=cargo_supply.allocation_enabled(settings))
    route_limits = {}

    def dispatch_limit(route, code):
        key = id(route), code
        if key not in route_limits:
            route_limits[key] = payload_limit(route, code)
        return route_limits[key]

    load_limit = dispatch_limit if payload_limit else None
    feasible_routes = {}

    def feasible(route):
        key = id(route)
        if key not in feasible_routes:
            if daily_mode and daily_markets is not None:
                lane = daily_markets.get((route["origin"]["icao"], route["destination"]["icao"]))
                feasible_routes[key] = bool(lane and lane.reference and set(route["aircraft"]).intersection(lane.capacities))
            else:
                feasible_routes[key] = any(order_capacity(route, code, fleet, load_limit) > 0 for code in route["aircraft"])
        return feasible_routes[key]

    queue_load = (cargo_daily.queue_reference(daily_markets or {}) if daily_mode else
                  cargo_supply.achievable_queue_load(network, fleet, load_limit, reps, published, now, fields))
    queue_options = {"queue_load": queue_load} if queue_load else {}
    stations = sorted(network.edges)
    if not stations:
        return result
    occupied = (admission_plan.strategic_occupancy() if admission_plan is not None
                else warehouses.admission_inventory(con))
    waiting = {} if daily_mode else cargo_supply.waiting_by_sector(con)
    if daily_mode:
        stations = [origin for origin in stations if cargo_supply.export_target(config, origin, HUBS)]
    if not stations:
        return result
    visits = len(stations) if daily_mode else min(STATIONS_PER_TICK, len(stations))
    result["stations_visited"] = visits
    visit_days = len(stations) / visits * TICK_S / 86400
    offset = (int(now // TICK_S) * visits) % len(stations)
    customers = {}
    templates = {} if daily_mode else None

    def visit(origin, choices, pressure, randomizer, *, budget=None, regional=None, frequencies=None,
              strategic_native=False, tender_outcomes=None):
        count, lbs = occupied.get(origin, (0, 0))
        cap = warehouses.native_ceiling(origin, config, curve)
        organic = budget is not None
        if frequencies is None:
            frequencies = cargo_supply.shared_frequencies(choices)
        maximum = (strategic_tender_limit(choices, frequencies, budget, regional, visit_days, queue_load)
                   if organic else TENDERS_PER_ORIGIN)
        expected = min(maximum, math.fsum(frequencies) * visit_days * pressure)
        attempts = math.ceil(expected) if organic and daily_mode else int(expected) + (randomizer.random() < expected % 1)
        if not attempts:
            return budget
        draws = randomizer.choices(choices, weights=frequencies, k=attempts)
        for market, demand, target, _ in draws:
            ref = market.customer_ref
            region = demand.destination.region
            outcome = tender_outcomes[region] if tender_outcomes is not None else None
            if ref and ref not in customers:
                customers[ref] = schedule_planning.customer(con, ref)

            def reject(reason):
                if outcome is not None:
                    outcome["rejected"][reason] += 1
                return False

            def admit(shipment, units, onward):
                nonlocal count, lbs, budget
                weight = shipment["weight_lbs"]
                if organic and shipment.get("non_commercial"):
                    return reject("Non-commercial equipment")
                if organic and (weight > budget or weight > regional.get(region, 0)):
                    return reject("Remaining allowance cannot fit AWB")
                if lbs + weight > cap:
                    return reject("Origin warehouse cannot fit AWB")
                if not all(can_load_order(leg, fleet, pilot, now, shipment, units, load_limit, templates=templates)
                           for leg in market.legs):
                    return reject("Sector packing or payload")
                if organic:
                    budget -= weight
                    regional[region] -= weight
                lbs += weight
                count += 1
                occupied[origin] = count, lbs
                return True

            individual = daily_mode and organic
            maximum_lbs = min(budget, regional.get(region, 0), cap-lbs) if individual else None
            if individual and maximum_lbs < cargo_daily.MIN_WHOLE_AWB_LBS:
                reject("Headroom or allowance below whole-AWB minimum")
                continue
            before = lbs
            prior_rejections = sum(outcome["rejected"].values()) if outcome is not None else 0
            made, seasonal = stock_tender(con, market, demand, target, network, fleet, pilot, randomizer, now,
                                          customers.get(ref), admit, settings=settings, organic_export=organic,
                                          strategic_native=strategic_native, payload_limit=load_limit,
                                          individual=individual, maximum_lbs=maximum_lbs,
                                          **({"prepared": admission_plan.strategic, "shipper_rates": admission_plan.shipper_rates}
                                             if admission_plan is not None else {}))
            if outcome is not None:
                outcome["attempts"] += 1
                outcome["accepted_awbs"] += len(made)
                admitted = lbs - before
                outcome["admitted_lbs"] += admitted
                if admitted:
                    # The stock transaction owns this queue snapshot. Later strategic sources
                    # may use this same sector as a connecting leg.
                    first = market.first["destination"]["icao"]
                    sector = origin, first
                    waiting[sector] = waiting.get(sector, 0) + admitted
                elif sum(outcome["rejected"].values()) == prior_rejections:
                    reject("Tender preparation yielded no whole AWB")
            result["created"] += len(made)
            result["season"] += len(made) if seasonal else 0
        return budget

    sources = {}
    for origin in (stations[offset:] + stations[:offset])[:visits]:
        pressure = cargo_supply.pressure(origin, occupied.get(origin, (0, 0))[1], config)
        if not pressure:
            result["embargoed"].append(origin)
            if not daily_mode:
                continue
        choices = [] if daily_mode else cargo_supply.tender_choices(network, model, origin, reps, occupied, now,
                                              fleet, published, waiting, config, HUBS, feasible=feasible, **queue_options)
        target = cargo_supply.export_target(config, origin, HUBS) if strategic else 0
        rates = None
        if target:
            reference = [] if daily_mode else cargo_supply.tender_choices(network, model, origin, reps, {}, now, fleet, published, {}, config,
                                                    HUBS, feasible=feasible, **queue_options)
            sources[origin] = target, choices, reference
            strategy = config["overrides"][origin]
            if strategy.get("organic_export_apply_standard"):
                rates, _, _ = cargo_supply.standard_export_rates(network, choices, reference, strategy, feasible)
        if ordinary:
            visit(origin, choices, pressure, rng, frequencies=rates, strategic_native=rates is not None)
    if not sources:
        return result

    # A separate random stream and durable intake events keep these draws restart-safe.
    day = int(now // cargo_supply.DAY) * cargo_supply.DAY
    credited = {origin: {} for origin in sources}
    for row in con.execute("""SELECT to_station origin, json_extract(details,'$.organic_export_region') region,
            SUM(json_extract(details,'$.organic_export_lbs')) pounds FROM cargo_movements
        WHERE event_type='ORDER_RECEIVED' AND event_time>=? AND event_time<?
          AND to_station IN (SELECT value FROM json_each(?))
          AND CASE WHEN json_valid(details) THEN json_type(details,'$.organic_export_lbs') IS NOT NULL END
        GROUP BY to_station,region""", (day, day+cargo_supply.DAY, json.dumps(list(sources)))):
        credited[row["origin"]][row["region"]] = row["pounds"]
    standard_received = defaultdict(dict)
    carryover = defaultdict(dict)
    additional_origins = [origin for origin in sources if config["overrides"][origin].get("organic_export_additional")]
    if additional_origins:
        for row in con.execute("""SELECT origin,destination,SUM(gross_weight_lbs) pounds FROM cargo_shipments
            WHERE origin IN (SELECT value FROM json_each(?)) AND current_station=origin AND created_at<?
              AND status IN ('AT_STATION','HELD_AT_STATION','BOOKED') AND booking_key='ORDER:'||id
              AND CASE WHEN json_valid(data) THEN (
                    json_extract(data,'$.generation_source')='strategic_export'
                    OR json_type(data,'$.organic_export_path')='array') END
            GROUP BY origin,destination""", (json.dumps(additional_origins), day)):
            carryover[row["origin"]][row["destination"]] = row["pounds"]
    revised_credit = getattr(network, "schedule_independent", False) or cargo_daily.enabled(settings or {})
    if revised_credit:
        for row in con.execute("""SELECT s.origin,s.destination,SUM(s.gross_weight_lbs) pounds
            FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
            WHERE m.event_type='ORDER_RECEIVED' AND m.event_time>=? AND m.event_time<?
            AND m.to_station IN (SELECT value FROM json_each(?)) AND s.origin=m.to_station
            AND s.booking_key LIKE 'ORDER:%' AND CASE WHEN json_valid(s.data) THEN
            COALESCE(json_extract(s.data,'$.non_commercial'),0)=0
            AND json_extract(s.data,'$.customer_ref') IS NULL
            AND json_extract(s.data,'$.season') IS NULL
            AND json_extract(s.data,'$.manual_stock') IS NULL
            AND json_extract(s.data,'$.organic_export_path') IS NULL END
            GROUP BY s.origin,s.destination""", (day, day+cargo_supply.DAY, json.dumps(list(sources)))):
            standard_received[row["origin"]][row["destination"]] = row["pounds"]
    if daily_mode:
        queue_stations = set(sources)
        for origin in sources:
            queue_stations.update(network.export_gateways(config["overrides"][origin].get("organic_export_gateways", ())))
        if admission_plan is not None:
            admission_plan.dependencies.update(queue_stations)
        waiting = cargo_supply.waiting_by_sector(con, stations=queue_stations)
    else:
        waiting = cargo_supply.waiting_by_sector(con)
    if admission_plan is not None:
        for lane, pounds in admission_plan.ordinary_credits.items():
            origin, destination = lane
            if origin in sources:
                standard_received[origin][destination] = standard_received[origin].get(destination, 0) + pounds
        for lane, pounds in admission_plan.ordinary_queue.items():
            if lane[0] in queue_stations:
                waiting[lane] = waiting.get(lane, 0) + pounds

    result["organic_export_lbs"] = {}
    if daily_mode:
        result["strategic_allowances"] = {}
    for origin, (target, ordinary, reference) in sources.items():
        opening = admission_plan.opening.get(origin) if admission_plan is not None else None
        opening_lbs = opening[1] if opening is not None else None
        pressure = cargo_supply.pressure(origin, occupied.get(origin, (0, 0))[1]
                                         if opening_lbs is None else opening_lbs, config)
        budget = target - sum(credited[origin].values())
        if not daily_mode and (pressure <= 0 or budget <= 0):
            continue
        credit = {}
        if revised_credit and not daily_mode:
            # Ordinary admissions changed the queues since the first draw.
            ordinary = cargo_supply.tender_choices(network, model, origin, reps, occupied, now,
                                                   fleet, published, waiting, config, HUBS, feasible=feasible, **queue_options)
            strategy = config["overrides"][origin]
            rates, _, _ = cargo_supply.standard_export_rates(network, ordinary, reference, strategy, feasible)
            credit["ordinary_credit"] = cargo_supply.ordinary_export_credit(
                ordinary, rates, standard_received[origin], visit_days=visit_days, visit_limit=TENDERS_PER_ORIGIN,
                shed=pressure, remaining=(day+cargo_supply.DAY-now)/cargo_supply.DAY, feasible=feasible)
        if cargo_daily.enabled(settings or {}):
            credit["ordinary_credit"] = defaultdict(float, standard_received[origin])
        if config["overrides"][origin].get("organic_export_additional"):
            credit["ordinary_credit"] = defaultdict(float, carryover[origin])
        plan = cargo_supply.strategic_plan(network, model, origin, occupied, waiting, config, fleet,
                                            target, ordinary, reference, feasible, **credit, **queue_options,
                                            **({"opening_lbs": opening_lbs} if opening_lbs is not None else {}))
        regional = {region: share - credited[origin].get(region, 0)
                    for region, share in plan.supplemental_lbs_by_region.items()}
        if curve:
            regional = {region: max(0, detail["expected_supplemental_lbs_day"] - credited[origin].get(region, 0))
                        for region, detail in plan.report["distribution"].items()}
        outcomes = defaultdict(lambda: {"attempts": 0, "accepted_awbs": 0, "admitted_lbs": 0,
                                       "rejected": Counter()}) if daily_mode else None
        eligible = [row for row in plan.choices if regional.get(row[1].destination.region, 0) > 0]
        feasible_regions = {row[1].destination.region for row in eligible}
        requirement = (max(0, min(budget, math.fsum(regional[region] for region in sorted(feasible_regions)
                                                  if regional[region] >= cargo_daily.MIN_WHOLE_AWB_LBS)))
                       if daily_mode and pressure > 0 else 0)
        if not requirements_only and eligible and pressure > 0 and budget > 0:
            randomizer = random.Random(f"organic-export|{origin}|{int(now // TICK_S)}")
            # The soft strategic ceiling already includes origin and commercial transfer pressure.
            available = visit(origin, eligible, 1 if curve else pressure, randomizer, budget=budget,
                              regional=regional, tender_outcomes=outcomes)
            result["organic_export_lbs"][origin] = round(budget - available)
        if daily_mode:
            ceiling = warehouses.native_ceiling(origin, config, curve)
            result["strategic_allowances"][origin] = dict(credited_lbs=credited[origin], remaining_lbs=regional,
                already_on_hand_lbs=carryover[origin], outcomes=outcomes,
                mode="additional" if config["overrides"][origin].get("organic_export_additional") else "floor",
                origin_headroom_lbs=max(0, ceiling-occupied.get(origin, (0, 0))[1]),
                **({"eligible_requirement_lbs": requirement} if admission_plan is not None else {}), **plan.report)
    return result


def _table(con, name):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()


def _stock_clock(con):
    if not _table(con, "cargo_orders_state"):
        return 0, False
    columns = {row[1] for row in con.execute("PRAGMA table_info(cargo_orders_state)")}
    producer = "unified" if "unified" in columns else "0"
    row = con.execute(f"SELECT last, {producer} FROM cargo_orders_state WHERE id=1").fetchone()
    return (row[0], bool(row[1])) if row else (0, False)


def last_stock_result(con):
    if not _table(con, "cargo_orders_state"):
        return None
    if "last_result" not in {row[1] for row in con.execute("PRAGMA table_info(cargo_orders_state)")}:
        return None
    row = con.execute("SELECT last_result FROM cargo_orders_state WHERE id=1").fetchone()
    return json.loads(row[0]) if row and row[0] else None


def _record_stock(con, now, unified, result):
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_orders_state
        (id INTEGER PRIMARY KEY CHECK(id=1), last REAL NOT NULL, unified INTEGER NOT NULL DEFAULT 0,
         last_result TEXT)""")
    columns = {row[1] for row in con.execute("PRAGMA table_info(cargo_orders_state)")}
    if "unified" not in columns:
        con.execute("ALTER TABLE cargo_orders_state ADD COLUMN unified INTEGER NOT NULL DEFAULT 0")
    if "last_result" not in columns:
        con.execute("ALTER TABLE cargo_orders_state ADD COLUMN last_result TEXT")
    con.execute("""INSERT INTO cargo_orders_state (id,last,unified,last_result) VALUES (1,?,?,?)
        ON CONFLICT(id) DO UPDATE SET last=excluded.last, unified=excluded.unified,last_result=excluded.last_result""",
        (now, unified, json.dumps(result)))


def _recent_mode_change(con, now, last=0):
    # The Staff control writes its existing audit within the same SQLite writer
    # transaction used by stock and route top-ups.
    since = min(now, last) - TICK_S if last and now - last < TICK_S else now - TICK_S
    return _table(con, "staff_role_audit") and con.execute("""SELECT 1 FROM staff_role_audit
        WHERE action='staff_feature_setting' AND role_id=? AND timestamp>=? AND timestamp<=? LIMIT 1""",
        (SETTING, since, now)).fetchone() is not None


def due(con, now, *, unified=False, force=False):
    last, last_unified = _stock_clock(con)
    guarded = unified or last_unified or _recent_mode_change(con, now, last)
    if guarded and _table(con, "cargo_orders_route"):
        route_last = con.execute("SELECT MAX(last) FROM cargo_orders_route").fetchone()[0]
        last = max(last, route_last or 0)
    return (force and not guarded) or not last or now - last >= TICK_S


def lane_reputation(con, now, unified, config, *, rotation_history=True):
    return lane_rep.compute(con, now, include_otto=unified, rotation_history=rotation_history,
                            service_days=config["fields"]["history_days"] if unified else 14)


def stock_airport_filter(con, settings, now):
    """Freeze current airport eligibility for one stocking or preview pass."""
    import conflict_zones

    if not conflict_zones.enabled(settings):
        return None
    restrictions = conflict_zones.zones(settings, at=now, con=con)
    eligible = {}

    def allowed(code):
        if not code:
            return True
        if code not in eligible:
            zone = conflict_zones.airport_zone(code, restrictions)
            eligible[code] = not zone or zone["level"] != "restricted"
        return eligible[code]

    return allowed


def airspace_eligible_routes(con, routes, settings, now):
    allowed = stock_airport_filter(con, settings, now)
    if allowed is None:
        return list(routes)
    return [route for route in routes if all(allowed((route.get(key) or {}).get("icao"))
                                             for key in ("origin", "destination"))]


def tick(con, routes, fleet, pilot, st, now=None, force=False, *, payload_limit=None, published=None, config=None,
         reputation=None, daily_markets=None, daily_work=None, daily_network=None, daily_withdrawals=None,
         before_checkpoint=lambda: None):
    """Top up each station's waiting freight to its target. Returns how many orders were created and withdrawn."""
    now = now or time.time()
    pol = policy(st, config)
    out = {"created": 0, "withdrawn": 0}
    unified = enabled(st)
    if not unified and not pol["enabled"]:
        return out
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")
    if not due(con, now, unified=unified, force=force):
        return out
    intermediate = st.get("cargo_intermediate_rollover_enabled", True) is True
    if daily_withdrawals is None:
        out["withdrawn"] = withdraw_stale(con, now, intermediate_enabled=intermediate)
    routes = airspace_eligible_routes(con, routes, st, now)
    learn(routes)
    rng = random.Random(f"orders|{int(now // TICK_S)}")
    if config is None:
        config, _ = cargo_management.inherited(st, pol)
    try:
        from cargo_daily import enabled as daily_enabled

        reps = {} if daily_enabled(st) else lane_reputation(con, now, unified, config) if reputation is None else reputation
        if daily_withdrawals is None:
            accounts.refresh(con, now)
    except Exception as e:            # reputation shapes demand; it must never stop stocking
        print("lane reputation:", e)
        reps = {}
    if unified:
        import cargo_daily

        if cargo_daily.enabled(st) and st.get(cargo_daily.ORDINARY, True):
            daily = cargo_daily.replenish(con, daily_markets or {}, routes, fleet, pilot, st, config, now, work=daily_work)
        else:
            daily = {"created": 0, "markets_visited": 0}
        out.update(unified_stock(con, routes, fleet, pilot, config, reps, rng, now, payload_limit, published or {},
                                 settings=st, daily_markets=daily_markets, daily_network=daily_network))
        out["created"] += daily["created"]
        if cargo_daily.enabled(st):
            out["daily_markets_visited"] = daily["markets_visited"]
            out["daily_markets_budget_deferred"] = daily.get("markets_budget_deferred", 0)
        if daily_withdrawals is not None:
            out["withdrawn"] = withdraw_stale(con, now, intermediate_enabled=intermediate,
                shipment_ids=daily_withdrawals, writer_deadline=time.monotonic()+1)
        before_checkpoint()
        _record_stock(con, now, unified, out)
        return out
    out["embargoed"] = []
    visited = stations(routes, pol["stations"])
    out["stations_visited"] = len(visited)
    for station in visited:
        target = pol["hub_target"] if station in HUBS else pol["station_target"]
        need = target - _waiting(con, station)
        if need > 0 and warehouses.embargoed(con, station, config=config):
            out["embargoed"].append(station)      # the shed is congested: no new orders until pilots fly some out
            continue
        out_routes = [r for r in routes if r.get("category") == "Scheduled" and (r.get("origin") or {}).get("icao") == station
                      and (r.get("destination") or {}).get("icao") != station]
        tries = 0
        while need > 0 and out_routes and tries < target * 3:
            tries += 1
            if warehouses.embargoed(con, station, config=config):
                out["embargoed"].append(station)
                break
            pick = rng.choices(out_routes, weights=[lane_rep.weight(reps, station, (r.get("destination") or {}).get("icao"))
                                                    for r in out_routes])[0]
            made = make_order(con, pick, fleet, pilot, rng, now, config=config)
            need -= len(made)
            out["created"] += len(made)
    out["season"] = stock_seasons(con, routes, fleet, pilot, rng, now, pol, config=config)
    before_checkpoint()
    _record_stock(con, now, unified, out)
    return out


SEASON_TARGET = 6          # waiting orders per active season, across its lanes


def stock_seasons(con, routes, fleet, pilot, rng, now, pol, *, config=None):
    """While a real cargo season runs, forwarders book its freight on PAC's matching routes."""
    made = 0
    day = __import__("datetime").datetime.utcfromtimestamp(now).date()
    for season in seasons.active(day):
        lanes = [r for r in seasons.routes_for(season, routes) if not warehouses.embargoed(con, (r.get("origin") or {}).get("icao"), config=config)]
        if not lanes:
            continue
        have = con.execute("""SELECT COUNT(*) FROM cargo_shipments WHERE booking_key LIKE 'ORDER:%' AND status='AT_STATION'
            AND json_extract(data,'$.season')=?""", (season["id"],)).fetchone()[0]
        tries = 0
        while have < SEASON_TARGET and tries < SEASON_TARGET * 3:
            tries += 1
            lane = rng.choice(lanes)
            if warehouses.embargoed(con, (lane.get("origin") or {}).get("icao"), config=config):
                continue
            n = len(make_order(con, lane, fleet, pilot, rng, now, season=season, config=config))
            have += n
            made += n
        announce(con, season, day, now)
    return made


def announce(con, season, day, now):
    """One news post per season per year, when it opens."""
    con.execute("CREATE TABLE IF NOT EXISTS cargo_seasons_announced (id TEXT NOT NULL, year INTEGER NOT NULL, PRIMARY KEY (id, year))")
    start = seasons.starts(season, day)
    if con.execute("SELECT 1 FROM cargo_seasons_announced WHERE id=? AND year=?", (season["id"], start.year)).fetchone():
        return
    con.execute("INSERT INTO cargo_seasons_announced (id, year) VALUES (?,?)", (season["id"], start.year))
    try:
        end = __import__("datetime").date(start.year + (1 if season["window"][1] < season["window"][0] else 0), *season["window"][1])
        con.execute("INSERT INTO news (time, kind, title, body, important, expires, author) VALUES (?,?,?,?,?,?,?)",
                    (now, "event", f"Cargo season: {season['name']}",
                     f"{season['blurb']} Until {end.strftime('%B')} {end.day}, extra freight ({season['cargo']}) is waiting on PAC's routes. "
                     "Find it on the Cargo inventory.", 0, now + 14 * 86400, "PAC Operations"))
    except Exception as e:      # no news table in a bare test database: the season still runs
        print("season news:", e)


ROUTE_TOPUP_S = 2 * 3600


def ensure_route(con, route, fleet, pilot, aircraft, st, now=None, routes=None, config=None):
    """When a pilot plans a scheduled flight, make sure there's customer freight waiting for that exact leg: at least
    two shipments, or a fifth of the chosen aircraft's payload, whichever comes first. At most once every two hours per
    route, so reopening the load sheet doesn't keep adding freight. Returns how many orders were added."""
    now = now or time.time()
    if enabled(st) or not policy(st, config)["enabled"] or route.get("category") != "Scheduled" or route.get("charter"):
        return 0
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")
    if not airspace_eligible_routes(con, (route,), st, now):
        return 0
    last, last_unified = _stock_clock(con)
    if _recent_mode_change(con, now, last) or (last_unified and now - last < TICK_S):
        return 0
    origin, dest = (route.get("origin") or {}).get("icao"), (route.get("destination") or {}).get("icao")
    if not origin or not dest or origin == dest:
        return 0
    if routes is not None and not _net["routes"]:
        learn(routes)
    if warehouses.embargoed(con, origin, config=config):
        return 0
    cap = payload_ceiling(route, aircraft, fleet.get(aircraft))
    if not cap:
        return 0
    con.execute("CREATE TABLE IF NOT EXISTS cargo_orders_route (route_id TEXT PRIMARY KEY, last REAL NOT NULL)")
    last = con.execute("SELECT last FROM cargo_orders_route WHERE route_id=?", (route["id"],)).fetchone()
    if last and now - last[0] < ROUTE_TOPUP_S:
        return 0
    con.execute("INSERT INTO cargo_orders_route (route_id, last) VALUES (?, ?) ON CONFLICT(route_id) DO UPDATE SET last=excluded.last",
                (route["id"], now))
    n, w = con.execute("""SELECT COUNT(*), COALESCE(SUM(gross_weight_lbs),0) FROM cargo_shipments WHERE current_station=? AND destination=?
        AND status IN ('AT_STATION','HELD_AT_STATION') AND reserved_booking_key IS NULL""", (origin, dest)).fetchone()
    rng = random.Random(f"route|{route['id']}|{int(now // ROUTE_TOPUP_S)}")

    made, tries = 0, 0
    while n < 2 and w < cap * 0.2 and tries < 4:
        tries += 1
        try:
            new = make_order(con, route, fleet, pilot, rng, now, config=config)
        except Exception as e:
            print("cargo order (route):", route.get("id"), e)
            break
        for awb in new:
            w += con.execute("SELECT gross_weight_lbs FROM cargo_shipments WHERE awb=?", (awb,)).fetchone()[0] or 0
        n += len(new)
        made += len(new)
    return made
