"""Commercial cargo evidence. Cash and profit still come from the operating flight.

Callers hold the booking/flight write transaction when recording terms or
settling an operation. Previewing a flight is read-only.
"""
from __future__ import annotations

from collections import defaultdict
import json
import math
import time

import volume

VERSION = 1
SCALE = 1_000_000


def migrate(con):
    # execute() preserves the caller's migration transaction.
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_commercial_terms (
        shipment_id TEXT PRIMARY KEY, root_id TEXT NOT NULL, model TEXT NOT NULL,
        origin TEXT NOT NULL, destination TEXT NOT NULL, basis_nm REAL NOT NULL,
        rate REAL, chargeable_kg REAL NOT NULL, weight_lbs REAL NOT NULL,
        maximum_cents INTEGER NOT NULL CHECK(maximum_cents>=0),
        provenance TEXT NOT NULL, recorded_at REAL NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_cargo_commercial_root ON cargo_commercial_terms(root_id)")
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_commercial_effects (
        id INTEGER PRIMARY KEY, operation TEXT NOT NULL, shipment_id TEXT NOT NULL,
        lower_bound INTEGER NOT NULL, upper_bound INTEGER NOT NULL,
        amount_cents INTEGER NOT NULL CHECK(amount_cents>=0), recorded_at REAL NOT NULL,
        voided_at REAL, void_reason TEXT,
        CHECK(lower_bound>=0 AND upper_bound>lower_bound AND upper_bound<=1000000))""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_cargo_commercial_coverage
        ON cargo_commercial_effects(shipment_id, lower_bound) WHERE voided_at IS NULL""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_cargo_commercial_operation ON cargo_commercial_effects(operation)")
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_commercial_operations (
        operation TEXT PRIMARY KEY, state TEXT NOT NULL, result TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_commercial_reviews (
        shipment_id TEXT PRIMARY KEY, disposition TEXT NOT NULL,
        eligible_cents INTEGER, reference TEXT NOT NULL, reviewer TEXT NOT NULL,
        recorded_at REAL NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS cargo_commercial_review_decisions (
        sequence INTEGER PRIMARY KEY, operation TEXT NOT NULL UNIQUE, shipment_id TEXT NOT NULL,
        disposition TEXT NOT NULL, eligible_cents INTEGER, reference TEXT NOT NULL,
        reviewer TEXT NOT NULL, recorded_at REAL NOT NULL, reason TEXT NOT NULL, previous TEXT NOT NULL)""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_commercial_decision_awb
        ON cargo_commercial_review_decisions(shipment_id, sequence)""")
    con.execute("""CREATE VIEW IF NOT EXISTS cargo_effective_commercial_reviews AS
        SELECT r.*, NULL AS operation, NULL AS reason FROM cargo_commercial_reviews r
        WHERE NOT EXISTS (SELECT 1 FROM cargo_commercial_review_decisions d WHERE d.shipment_id=r.shipment_id)
        UNION ALL
        SELECT shipment_id,disposition,eligible_cents,reference,reviewer,recorded_at,operation,reason
        FROM cargo_commercial_review_decisions d
        WHERE d.sequence=(SELECT MAX(later.sequence) FROM cargo_commercial_review_decisions later
                          WHERE later.shipment_id=d.shipment_id)""")


def _quoted_ids(ids):
    # A flight has a bounded manifest. Skip queries for unregistered generic stock.
    if ids:
        return ",".join("?" for _ in ids)
    return "NULL"


def _distance(distance, dep, arr):
    if dep == arr:
        return 0.0
    return distance(dep, arr)


def tariff_basis(distance_nm):
    return 1.20 + 0.00057 * distance_nm + 0.00040 * max(0, distance_nm - 2500)


def service_tariff(service, distance_nm):
    import shipments

    low, high, _ = shipments.RATE.get(service, shipments.DEFAULT_RATE)
    return round(tariff_basis(distance_nm) * math.sqrt((low + high) / sum(shipments.DEFAULT_RATE[:2])), 4)


def chargeable_kg(shipment, mission):
    import shipments

    kg = (shipment.get("weight_lbs") or 0) / volume.LB_PER_KG
    cube = (shipment.get("awb_doc") or {}).get("vol_m3")
    if not cube:
        item = (mission.get("cargo_density") or {}).get("items", {}).get(shipment.get("contents")) or {}
        cube = kg / (item.get("kg_m3") or shipments._goods(shipment.get("contents"))[3])
    return volume.chargeable_kg(kg, cube)


def frozen_terms(sid, root, model, origin, final, basis, rate, kg, lbs, cents, provenance):
    return dict(shipment_id=sid, root_id=root, model=model, origin=origin, destination=final,
                basis_nm=basis, rate=rate, chargeable_kg=kg, weight_lbs=lbs,
                maximum_cents=cents, provenance=provenance)


def remember(con, terms):
    if terms and terms["shipment_id"]:
        con.execute("""INSERT OR IGNORE INTO cargo_commercial_terms
            (shipment_id,root_id,model,origin,destination,basis_nm,rate,chargeable_kg,
             weight_lbs,maximum_cents,provenance,recorded_at)
            VALUES (:shipment_id,:root_id,:model,:origin,:destination,:basis_nm,:rate,:chargeable_kg,
                    :weight_lbs,:maximum_cents,:provenance,:recorded_at)""",
                    {**terms, "recorded_at": time.time()})


def _coverage(con, ids):
    bounds = defaultdict(list)
    for row in con.execute(f"""SELECT shipment_id,lower_bound,upper_bound FROM cargo_commercial_effects
        WHERE shipment_id IN ({_quoted_ids(ids)}) AND voided_at IS NULL ORDER BY lower_bound""", ids):
        bounds[row[0]].append((row[1], row[2]))
    return bounds


def _uncovered(lower, upper, coverage):
    if lower >= upper:
        return
    for lo, hi in coverage:
        if hi <= lower:
            continue
        if lo >= upper:
            break
        if lo > lower:
            yield lower, lo
        lower = max(lower, hi)
    if lower < upper:
        yield lower, upper


def _fraction(distance, station, terms):
    if station == terms["origin"]:
        return 0
    if station == terms["destination"]:
        return SCALE
    remaining = _distance(distance, station, terms["destination"])
    if remaining is None or not terms["basis_nm"]:
        return None
    return round(SCALE * max(0, 1 - remaining / terms["basis_nm"]))


def _history(con, ids):
    evidence = defaultdict(list)
    for row in con.execute(f"""SELECT m.shipment_id,m.event_type,m.status,m.details,
                p.review_status, p.demo,p.revenue,
                CASE WHEN json_valid(p.detail) THEN json_extract(p.detail,'$.economics.freight_rate') END AS rate,
                CASE WHEN json_valid(p.detail) THEN EXISTS(
                    SELECT 1 FROM json_each(p.detail,'$.dispatch.shipments') s
                    WHERE json_extract(s.value,'$.shipment_id')=m.shipment_id
                      AND json_extract(s.value,'$.transfer')=1)
                    AND json_extract(p.detail,'$.cargo_settlement') IS NULL END AS legacy_tariff_transfer
            FROM cargo_movements m LEFT JOIN pireps p ON p.id=m.pirep_id
            WHERE m.shipment_id IN ({_quoted_ids(ids)})
              AND m.event_type IN ('ORDER_RECEIVED','FLIGHT_ARRIVAL','FLIGHT_NOT_CREDITED','FLIGHT_REJECTED',
                                  'FLIGHT_REINSTATED')""", ids):
        evidence[row["shipment_id"]].append(row)
    return evidence


def classification(row, shipment, history, review=None):
    key = row["booking_key"]
    external = key.startswith("INTERLINE:") or shipment.get("interline")
    if review:
        disposition = review["disposition"]
        if disposition in ("approved_charge", "partially_recognized") and not _verified_cents(review["eligible_cents"]):
            disposition = "unresolved"
        return "external_unresolved" if external and disposition in UNKNOWN_REASONS else disposition
    if key.startswith("RECOVERY:") or shipment.get("recovery_prepaid_lbs"):
        return "prepaid_recovery"
    if external:
        return "external_unresolved"
    arrivals = [m for m in history if m["event_type"] == "FLIGHT_ARRIVAL"]
    if key.startswith("ORDER:"):
        issued = any(m["event_type"] == "ORDER_RECEIVED" for m in history)
        if issued and not arrivals and row["current_station"] == row["origin"]:
            return "unpaid"
        if issued and arrivals and all(m["review_status"] == "Accepted" and not m["demo"]
                                       and m["rate"] is not None and m["legacy_tariff_transfer"] for m in arrivals):
            return "unpaid_legacy_onward"
    elif any(m["review_status"] == "Accepted" and not m["demo"] and (m["revenue"] or 0) > 0
             for m in arrivals):
        # Retained booking-origin sale. No unsupported AWB dollar allocation.
        return "recognized_legacy"
    return "unresolved"


def _approved_terms(row, shipment, mission, review, distance):
    origin, final, sid = row["current_station"], row["destination"], row["id"]
    cents = 0 if review["disposition"] == "no_charge" else review["eligible_cents"]
    return frozen_terms(sid, sid, "agreed", origin, final, _distance(distance, origin, final) or 0,
                        None, chargeable_kg(shipment, mission), shipment["weight_lbs"], cents,
                        "staff_verified_remaining")


def _eligibility(booking):
    mission = booking["mission"]
    return not (mission.get("contract") or mission.get("training") or mission.get("category") == "Ferry")


def prepare(con, booking, distance, *, road_delivery=None, ground_delivery_ids=None):
    """Build a frozen quote from authoritative custody and commercial history.

    The shipment-specific price and progress inputs travel with a release. This
    function may also be called with a provisional manifest before reservation.
    """
    if not _eligibility(booking):
        return None
    manifest, mission = booking.get("dispatch") or {}, booking["mission"]
    released = set(booking.get("cargo_released_ids") or [])
    active = [s for s in manifest.get("shipments", []) if s.get("shipment_id") not in released]
    if not active and not manifest.get("offloaded_cargo"):
        return None
    dep, arr = (mission[key]["icao"] for key in ("origin", "destination"))
    ids = tuple(s["shipment_id"] for s in active if s.get("shipment_id"))
    marks = _quoted_ids(ids)
    rows = {r["id"]: r for r in con.execute(f"""SELECT id,booking_key,origin,destination,current_station
        FROM cargo_shipments WHERE id IN ({marks})""", ids)}
    terms_by_id = {r["shipment_id"]: dict(r) for r in con.execute(
        f"SELECT * FROM cargo_commercial_terms WHERE shipment_id IN ({marks})", ids)}
    reviews = {r["shipment_id"]: r for r in con.execute(
        f"SELECT * FROM cargo_effective_commercial_reviews WHERE shipment_id IN ({marks})", ids)}
    history = _history(con, ids)
    coverage = _coverage(con, ids)
    tariff = booking.get("freight_rate")
    prior = {e["id"]: e for e in (booking.get("cargo_commercial") or {}).get("lines", []) if e["id"]}
    offloaded = {s["cargo_source_awb"]: s for s in manifest.get("offloaded_cargo", [])} if tariff is not None else {}
    splits = {}
    lines = []
    for shipment in active:
        sid = shipment.get("shipment_id")
        row = rows.get(sid)
        old = prior.get(sid, {}).get("terms")
        weight = shipment["weight_lbs"]
        source = shipment.get("cargo_source_awb") or shipment["awb"]
        final = (shipment.get("destination") or {}).get("icao") or arr
        review = reviews.get(sid)
        found = terms_by_id.get(sid)
        kind = found["model"] if found else "generic"
        terms = found
        if shipment.get("transfer") and not found:
            kind = classification(row, shipment, history[sid], review) if row else "unresolved"
            if old and old["model"] == "tariff" and kind in ("unpaid", "unpaid_legacy_onward"):
                terms = old
            elif shipment.get("unified_persistent_cargo") and kind in ("unpaid", "unpaid_legacy_onward"):
                origin, final = row["origin"], row["destination"]
                basis = _distance(distance, origin, final) or 0
                rate = service_tariff(shipment.get("service"), basis)
                kg = chargeable_kg(shipment, mission)
                terms = frozen_terms(sid, sid, "tariff", origin, final, basis, rate, kg, weight,
                               round(kg * rate * 100), "native_order")
            elif tariff is not None and kind in ("unpaid", "unpaid_legacy_onward"):
                origin, final = row["origin"], row["destination"]
                flown_nm = _distance(distance, dep, arr)
                basis = _distance(distance, origin, final)
                # Keep the existing service factor and price the commercial
                # origin-to-final lane once. Avoid a second tariff on the next leg.
                rate = round(tariff * tariff_basis(basis) / tariff_basis(flown_nm), 4) if basis and flown_nm else tariff
                kg = chargeable_kg(shipment, mission)
                terms = frozen_terms(sid, sid, "tariff", origin, final, basis or 0, rate, kg, weight,
                               round(kg * rate * 100), "native_order")
            elif kind in ("approved_charge", "partially_recognized", "no_charge") and review:
                terms = _approved_terms(row, shipment, mission, review, distance)
        if not shipment.get("transfer") and tariff is not None and not found:
            kg = chargeable_kg(shipment, mission)
            root = sid or source
            basis = _distance(distance, dep, final) or 0
            terms = frozen_terms(sid, root, "tariff", dep, final, basis, tariff, kg, weight,
                           round(kg * tariff * 100), "booking_origin")
            if leftover := offloaded.pop(source, None):
                left_kg = chargeable_kg(leftover, mission)
                # Round the original charge once. The last fragment inherits
                # the rounding residual of the original obligation.
                total = round((kg + left_kg) * tariff * 100)
                splits[source] = frozen_terms(None, root, "tariff", dep, final, basis, tariff, left_kg,
                                        leftover["weight_lbs"], total - terms["maximum_cents"], "exact_offload")
        line = dict(id=sid, awb=shipment["awb"], weight_lbs=weight, kind=kind, terms=terms, prepaid_lbs=shipment.get("recovery_prepaid_lbs") or 0)
        if review and review["operation"]:
            line["review_decision"] = {"operation": review["operation"], "disposition": review["disposition"]}
        routing = (booking.get("rotation_cargo_routing", booking.get("otto_cargo_routing")) or {}).get(sid) or {}
        if sid in (booking.get("discretionary_cargo") or {}) or routing.get("discretionary"):
            # Original AWB terms still govern progress and final delivery. An
            # advisory move must never fall back to a new flight-contract sale.
            line["discretionary_transfer"] = True
        if routing.get("technical_stop"):
            line["deferred"] = "retained_aboard"
        if terms and terms["model"] in ("tariff", "agreed"):
            line["lower"] = _fraction(distance, routing.get("itinerary_origin", dep), terms)
            feeder = (booking.get("cargo_road_feeders") or {}).get(sid) or {}
            line["upper"] = SCALE if arr == terms["destination"] or (
                (ground_delivery_ids is None or sid in ground_delivery_ids)
                and (feeder.get("via") == arr or shipment.get("truck_from") == arr or
                     road_delivery and road_delivery(arr, terms["destination"]))) else _fraction(distance, arr, terms)
            line["coverage"] = coverage[sid]
        lines.append(line)
    for source, leftover in offloaded.items():
        final = (leftover.get("destination") or {}).get("icao") or arr
        kg = chargeable_kg(leftover, mission)
        root = f"{booking.get('requested_at')}:{source}"
        splits[source] = frozen_terms(None, root, "tariff", dep, final, _distance(distance, dep, final) or 0,
                                tariff, kg, leftover["weight_lbs"], round(kg * tariff * 100), "exact_offload")
    return dict(version=VERSION, lines=lines, splits=splits, dep=dep, arr=arr, tariff=tariff)


def interline_treatment(terms):
    provenance = (terms or {}).get("provenance", "")
    if not provenance.startswith("interline_"):
        return None
    return provenance.split(":", 1)[0]


UNKNOWN_REASONS = {"external_unresolved", "unresolved", "unpaid", "unpaid_legacy_onward", "unverified_progress"}
DEFERRED_REASONS = {"retained_aboard", "pending_review"}


def unresolved_summary(manifest, estimate):
    """Calculate coverage from per-AWB dispositions, including older retained estimates."""
    accounting = (estimate or {}).get("cargo_revenue") or {}
    lines = {row["shipment_id"]: row for row in accounting.get("shipments", ()) if row["shipment_id"]}
    dispositions = [(item.get("sector_revenue") or lines.get(item.get("shipment_id"), {}), item) for item in manifest]
    unresolved = [item for row, item in dispositions if row.get("reason") in UNKNOWN_REASONS]
    from cargo_manifest import total

    return dict(unresolved_awbs=len(unresolved),
                unresolved_lbs=total(item["weight_lbs"] for item in unresolved),
                deferred_awbs=sum(row.get("reason") in DEFERRED_REASONS or row.get("movement") in DEFERRED_REASONS
                                  for row, _ in dispositions))



def display_estimate(estimate):
    """Represent unresolved entitlement as unknown without changing settlement arithmetic."""
    result = {key: estimate[key] for key in ("amount_cents", "reason", "treatment", "movement") if key in estimate}
    if result["reason"] in UNKNOWN_REASONS | DEFERRED_REASONS | {"sector_contract"}:
        result["amount_cents"] = None
    return result


def interline_estimates(con, items, dep, arr, distance):
    """Use the same immutable terms, distance intervals and overlap calculation as release review."""
    ids = [item["id"] for item in items if str(item["booking_key"]).startswith("INTERLINE:") or item["data"].get("interline")]
    if not ids:
        return {}
    rows = {row["shipment_id"]: dict(row) for row in con.execute("""SELECT * FROM cargo_commercial_terms
        WHERE shipment_id IN (SELECT value FROM json_each(?))""", (json.dumps(ids),))}
    reviews = {row["shipment_id"]: row for row in con.execute(
        "SELECT * FROM cargo_effective_commercial_reviews WHERE shipment_id IN (SELECT value FROM json_each(?))",
        (json.dumps(ids),))}
    included = set(ids)
    lines = []
    for item in items:
        sid = item["id"]
        if sid not in included:
            continue
        terms = rows.get(sid)
        review = reviews.get(sid)
        kind = classification(item, item["data"], (), review)
        if not terms and kind in ("approved_charge", "partially_recognized", "no_charge"):
            terms = _approved_terms(item, item["data"], {}, review, distance)
        if terms:
            upper = SCALE if arr == terms["destination"] or item["truck"] and item["destination"] == terms["destination"] else _fraction(distance, arr, terms)
            lines.append(dict(id=sid, awb=item["awb"], weight_lbs=item["gross_weight_lbs"],
                              kind=terms["model"], terms=terms, lower=_fraction(distance, dep, terms), upper=upper))
        else:
            lines.append(dict(id=sid, awb=item["awb"], weight_lbs=item["gross_weight_lbs"],
                              kind=kind, terms=None))
    coverage = _coverage(con, tuple(ids))
    projected = project({"lines": lines}, current_coverage=coverage)["shipments"]
    return {line["shipment_id"]: display_estimate(line) for line in projected}


def actual(plan, movements, distance, *, continued_from=None):
    """Resolve the same quote against recorded arrival evidence."""
    by_id = {m["shipment_id"]: m for m in movements}
    lines = []
    for original in plan["lines"]:
        line = dict(original)
        terms = line["terms"]
        movement = by_id.get(line["id"])
        line.pop("deferred", None)
        details = movement["details"] if movement and "details" in movement.keys() else None
        if movement and movement["status"] == "AT_STATION" and _retained_aboard(details):
            line["deferred"] = "retained_aboard"
        if terms and terms["model"] in ("tariff", "agreed"):
            line["lower"] = line["upper"] = None
            line["has_movement"] = bool(movement and movement["status"] != "EXCEPTION")
            if line["has_movement"]:
                evidence = json.loads(details or "{}") or {}
                lower_station = (continued_from or {}).get(line["id"],
                    evidence.get("continued_rotation_from") or movement["from_station"])
                line["lower"] = _fraction(distance, lower_station, terms)
                line["upper"] = (SCALE if movement["status"] in ("DELIVERED", "DELIVERED_LATE")
                                 else _fraction(distance, movement["to_station"], terms))
        lines.append(line)
    return {**plan, "lines": lines}


def _retained_aboard(details):
    return ((json.loads(details or "{}") or {}).get("otto_routing") or {}).get("technical_stop") is True


def _continuation_origins(con, arrival_key, movements):
    """Walk only the completed, contiguous custody chain on this itinerary and tail."""
    flight_id = arrival_key.removeprefix("OTTO:").removesuffix(":arrival")
    starts = {row["shipment_id"]: row["from_station"] for row in movements}
    ids = tuple(starts)
    prior = defaultdict(list)
    for row in con.execute(f"""WITH RECURSIVE previous(id,dep,arr,asset_id,source_id,sequence,hop) AS (
            SELECT id,dep,arr,asset_id,source_id,json_extract(detail,'$.positioning.sequence'),0
            FROM otto_flights WHERE id=? AND source_id LIKE 'positioning:%'
            UNION ALL
            SELECT p.id,p.dep,p.arr,p.asset_id,p.source_id,previous.sequence-1,previous.hop+1
            FROM previous JOIN otto_audit a ON a.flight_id=previous.id AND a.event='positioning_sector_committed'
            JOIN otto_flights p ON p.id=json_extract(a.detail,'$.previous_sector') AND p.status='Completed'
              AND p.asset_id=previous.asset_id AND p.source_id=previous.source_id AND p.arr=previous.dep
              AND json_extract(p.detail,'$.positioning.sequence')=previous.sequence-1
            WHERE previous.sequence>1
        ) SELECT m.shipment_id,m.from_station,m.to_station,m.details,p.hop
        FROM previous p JOIN cargo_movements m ON m.event_key='OTTO:' || p.id || ':arrival:' || m.shipment_id
        WHERE p.hop>0 AND m.shipment_id IN ({_quoted_ids(ids)})
          AND m.event_type='FLIGHT_ARRIVAL' AND m.status='AT_STATION'""", (flight_id, *ids)):
        prior[row["shipment_id"], row["hop"]].append(row)
    resolved = {}
    for sid, station in starts.items():
        hop = 1
        while records := prior.get((sid, hop)):
            if len(records) != 1 or records[0]["to_station"] != station or not _retained_aboard(records[0]["details"]):
                break
            station = records[0]["from_station"]
            hop += 1
        if hop > 1:
            resolved[sid] = station
    return resolved


def project(plan, *, multiplier=1, payload_lbs=None, current_coverage=None):
    """Value of newly served intervals, after overlap and service credits."""
    total_lbs = sum(line["weight_lbs"] for line in plan["lines"])
    fraction = min(1, max(0, payload_lbs) / total_lbs) if total_lbs and payload_lbs is not None else 1
    items, shipments, exceptions = [], [], defaultdict(int)
    deferred, unknown_weight = 0, []
    for line in plan["lines"]:
        terms = line["terms"]
        result = dict(shipment_id=line["id"], awb=line["awb"], amount_cents=0, reason=line["kind"])
        if "review_decision" in line:
            result["review_decision"] = line["review_decision"]
        if treatment := interline_treatment(terms):
            result["treatment"] = treatment
        shipments.append(result)
        if not terms and line["kind"] in ("unpaid", "unpaid_legacy_onward") and "tariff" in plan and plan["tariff"] is None:
            result["reason"] = "sector_contract"
        if not terms and result["reason"] in UNKNOWN_REASONS:
            result["amount_cents"] = None
            unknown_weight.append(line["weight_lbs"])
        if movement := line.get("deferred"):
            deferred += 1
            result["movement"] = movement
            if terms and terms["model"] != "sector_contract":
                result.update(reason=movement, amount_cents=None)
            exceptions[movement] += 1
            if result["reason"] != movement:
                exceptions[result["reason"]] += 1
            continue
        if not terms or terms["model"] == "sector_contract":
            if result["reason"] == "sector_contract":
                result["amount_cents"] = None
            exceptions[result["reason"]] += 1
            continue
        lo, hi = line.get("lower"), line.get("upper")
        if not multiplier or line.get("has_movement") is False:
            result["reason"] = "no_qualifying_movement"
            exceptions["no_qualifying_movement"] += 1
            continue
        if lo is None or hi is None:
            if terms["maximum_cents"] == 0:
                result["reason"] = "no_charge"
            else:
                result.update(reason="unverified_progress", amount_cents=None)
                exceptions["unverified_progress"] += 1
                unknown_weight.append(line["weight_lbs"])
            continue
        # ACARS provides the physical manifest. If only a lesser aggregate
        # quantity is known, do not claim the unconfirmed portion of the lane.
        if hi <= lo:
            result["reason"] = "no_forward_progress"
            continue
        hi = lo + round((hi - lo) * fraction)
        if hi == lo:
            result["reason"] = "no_carried_quantity"
            continue
        coverage = line.get("coverage", ()) if current_coverage is None else current_coverage.get(line["id"], ())
        cents = terms["maximum_cents"]
        result["reason"] = "no_charge" if cents == 0 else "sector_covered"
        for start, end in _uncovered(lo, hi, coverage):
            gross = round(cents * end / SCALE) - round(cents * start / SCALE)
            amount = round(gross * multiplier)
            items.append(dict(shipment_id=line["id"], awb=line["awb"], start=start, end=end,
                              amount_cents=amount, gross_cents=gross,
                              chargeable_kg=terms["chargeable_kg"] * (end - start) / SCALE))
            result["amount_cents"] += amount
            result["reason"] = ("sector_revenue" if result["amount_cents"] else
                                "zero_sector_charge" if cents else "no_charge")
    from cargo_manifest import total

    return dict(items=items, shipments=shipments, exceptions=dict(exceptions),
                unresolved_awbs=len(unknown_weight), unresolved_lbs=total(unknown_weight), deferred_awbs=deferred,
                revenue_cents=sum(i["amount_cents"] for i in items),
                **({"interline_revenue_cents": sum(row["amount_cents"] or 0 for row in shipments if row.get("treatment"))}
                   if any(row.get("treatment") for row in shipments) else {}))


def contract_excluded_lbs(line):
    """Weight served under a shipment charge or excluded from the flight contract."""
    if (line.get("discretionary_transfer") or (line["terms"] or {}).get("model") in ("tariff", "agreed")
            or line["kind"] in ("external_unresolved", "externally_settled", "recognized_legacy")):
        return line["weight_lbs"]
    return line["prepaid_lbs"]


def contract_exclusions(plan):
    return sum(contract_excluded_lbs(line) for line in plan["lines"])


def financial_adjustment(economy, projected, result):
    """Substitute the actual AWB settlement without changing operating costs."""
    from economics import operating_result

    old_revenue = economy["revenue"]
    revenue = round(economy.get("non_shipment_revenue", old_revenue) + result["revenue_cents"] / 100)
    profit = revenue - economy["total_cost"]
    return operating_result({**economy, "revenue": revenue, "profit": profit,
            "margin": round(profit / revenue * 100, 1) if revenue else None,
            "yield_per_kg": round(revenue / economy["physical_payload_kg"], 2) if economy["physical_payload_kg"] else None,
            "cargo_revenue": result, "cargo_estimate_difference": round((result["revenue_cents"] -
                                                                          projected["revenue_cents"]) / 100, 2)})


def outcome_multiplier(report, mission):
    status = report.get("status")
    if status == "Failed":
        return 0
    factor = 0.6 if status == "Diverted" else 1
    if status == "Delivered late" and mission.get("priority") in ("Critical", "High"):
        factor *= 0.85
    if mission.get("urgent") and report.get("urgent_on_time") is False:
        factor *= 0.5
    return factor


def settle(con, operation, plan, *, multiplier=1, payload_lbs=None):
    """Post supporting detail once, inside the caller's operation transaction."""
    if not con.in_transaction:
        raise ValueError("Cargo settlement requires an open operation transaction.")
    con.execute("INSERT OR IGNORE INTO cargo_commercial_operations VALUES (?,'preparing','{}')", (operation,))
    previous = con.execute("SELECT state,result FROM cargo_commercial_operations WHERE operation=?",
                           (operation,)).fetchone()
    if previous and previous["state"] == "settled":
        return json.loads(previous["result"])
    for line in plan["lines"]:
        terms = line["terms"]
        if not terms and plan["tariff"] is None and multiplier and line["kind"] in ("generic", "unpaid", "unpaid_legacy_onward"):
            sid = line["id"]
            terms = frozen_terms(sid, sid, "sector_contract", plan["dep"], plan["arr"], 0, None, 0,
                           line["weight_lbs"], 0, "legacy_flight_price")
        remember(con, terms)
    ids = tuple(line["id"] for line in plan["lines"] if line["id"])
    stored = {r["shipment_id"]: r for r in con.execute(
        f"SELECT * FROM cargo_commercial_terms WHERE shipment_id IN ({_quoted_ids(ids)})", ids)}
    for line in plan["lines"]:
        terms = line["terms"]
        if terms and terms["shipment_id"] and any(
                stored[terms["shipment_id"]][key] != terms[key]
                for key in ("root_id", "maximum_cents", "model", "origin", "destination", "basis_nm", "rate",
                            "weight_lbs", "chargeable_kg", "provenance")):
            raise ValueError("Frozen cargo terms changed. Refresh the operation's settlement inputs.")
    result = project(plan, multiplier=multiplier, payload_lbs=payload_lbs, current_coverage=_coverage(con, ids))
    if any(not item["shipment_id"] for item in result["items"]):
        raise ValueError("Cargo settlement requires durable shipment identities.")
    now = time.time()
    con.executemany("""INSERT INTO cargo_commercial_effects
        (operation,shipment_id,lower_bound,upper_bound,amount_cents,recorded_at) VALUES (?,?,?,?,?,?)""",
        ((operation, item["shipment_id"], item["start"], item["end"], item["amount_cents"], now)
         for item in result["items"] if item["shipment_id"]))
    con.execute("""INSERT INTO cargo_commercial_operations VALUES (?,'settled',?)
        ON CONFLICT(operation) DO UPDATE SET state=excluded.state,result=excluded.result""",
                (operation, json.dumps(result)))
    return result


def void(con, operation, reason):
    con.execute("""UPDATE cargo_commercial_effects SET voided_at=?,void_reason=?
                   WHERE operation=? AND voided_at IS NULL""", (time.time(), reason, operation))
    con.execute("UPDATE cargo_commercial_operations SET state='voided' WHERE operation=?", (operation,))


def _verified_cents(cents):
    return type(cents) is int and 0 <= cents <= 10_000_000_000


def _decision(disposition, cents, reference):
    allowed = {"unpaid", "recognized_legacy", "partially_recognized", "prepaid_recovery",
               "externally_settled", "approved_charge", "unresolved", "no_charge"}
    if not isinstance(disposition, str) or disposition not in allowed or not isinstance(reference, str) or not 5 <= len(reference.strip()) <= 500:
        raise ValueError("Choose a disposition and provide its commercial evidence reference.")
    charge = disposition in ("approved_charge", "partially_recognized")
    if (charge and not _verified_cents(cents)) or (not charge and cents is not None):
        raise ValueError("Supply verified remaining USD cents only for a charge or partial recognition.")
    return dict(disposition=disposition, eligible_cents=cents, reference=reference.strip())


def _reviewable(con, sid):
    from cargo_reconciliation import held_manifests, tables_in
    from cargo_network import shipment_data

    row = con.execute("""SELECT id,awb,status,current_station,updated_at,reserved_booking_key,claimed_by,claimed_until,data
        FROM cargo_shipments WHERE id=?""", (sid,)).fetchone()
    if not row or row["reserved_booking_key"] or row["status"] not in ("AT_STATION", "HELD_AT_STATION"):
        raise ValueError("Only unreserved warehouse freight can be reconciled here.")
    tables = tables_in(con)
    ids, awbs = held_manifests(con, tables)
    if sid in ids or row["awb"] in awbs or row["claimed_by"] and (row["claimed_until"] or 0) >= time.time():
        raise ValueError("The AWB is held on another commitment.")
    data = shipment_data(row["data"])
    if any(data.get(key) for key in ("customer_ref", "contract", "contract_id", "fixed_consignment")) or (
            "pireps" in tables and con.execute("""SELECT 1 FROM cargo_movements m JOIN pireps p ON p.id=m.pirep_id
                WHERE m.shipment_id=? AND m.event_type='FLIGHT_ARRIVAL' AND p.review_status='Pending'""", (sid,)).fetchone()):
        raise ValueError("The AWB has a customer or pending flight commitment.")
    if con.execute("SELECT 1 FROM cargo_commercial_terms WHERE shipment_id=?", (sid,)).fetchone():
        raise ValueError("This AWB already has frozen commercial terms.")
    if con.execute("SELECT 1 FROM cargo_commercial_effects WHERE shipment_id=?", (sid,)).fetchone():
        raise ValueError("This AWB has retained settlement effects. Reconcile it separately.")
    return {key: row[key] for key in ("awb", "status", "current_station", "updated_at")}


def effective_review(con, sid, *, legacy=False):
    source = "cargo_commercial_reviews" if legacy else "cargo_effective_commercial_reviews"
    row = con.execute(f"SELECT * FROM {source} WHERE shipment_id=?", (sid,)).fetchone()
    return dict(row) if row else None


def review_history(con, sid):
    original = effective_review(con, sid, legacy=True)
    return ([original] if original else []) + [dict(row) for row in con.execute("""SELECT
        shipment_id,operation,disposition,eligible_cents,reference,reviewer,recorded_at,reason
        FROM cargo_commercial_review_decisions WHERE shipment_id=? ORDER BY sequence""", (sid,))]


def record_review(con, sid, disposition, cents, reference, reviewer):
    decision = _decision(disposition, cents, reference)
    _reviewable(con, sid)
    if effective_review(con, sid):
        raise ValueError("This AWB already has a recorded reconciliation decision.")
    con.execute("INSERT INTO cargo_commercial_reviews VALUES (?,?,?,?,?,?)",
                (sid, disposition, cents, decision["reference"], reviewer, time.time()))


def review_comparison(con, sid, disposition, cents, reference, reason):
    proposed = _decision(disposition, cents, reference)
    if not isinstance(reason, str) or not 5 <= len(reason.strip()) <= 500:
        raise ValueError("Explain the reason for the commercial decision.")
    custody = _reviewable(con, sid)
    previous = effective_review(con, sid)
    if previous and all(previous[key] == value for key, value in proposed.items()):
        raise ValueError("The proposed decision matches the current commercial review.")
    last_movement = con.execute("SELECT MAX(id) FROM cargo_movements WHERE shipment_id=?", (sid,)).fetchone()[0]
    return dict(previous=previous, proposed={**proposed, "reason": reason.strip()},
                custody=custody, last_movement=last_movement)


def approve_review(con, sid, operation, comparison, reviewer):
    if not con.in_transaction:
        raise ValueError("Commercial approval requires an open operation transaction.")
    proposed = comparison["proposed"]
    existing = con.execute("SELECT * FROM cargo_commercial_review_decisions WHERE operation=?",
                           (operation,)).fetchone()
    if existing:
        if ((existing["shipment_id"], existing["reviewer"]) != (sid, reviewer)
                or any(existing[key] != value for key, value in proposed.items())
                or json.loads(existing["previous"]) != comparison["previous"]):
            raise ValueError("This approval was used for a different commercial decision.")
        return
    if comparison != review_comparison(con, sid, proposed["disposition"], proposed["eligible_cents"],
                                       proposed["reference"], proposed["reason"]):
        raise ValueError("The commercial evidence changed. Review the current decision again.")
    con.execute("""INSERT INTO cargo_commercial_review_decisions
        (operation,shipment_id,disposition,eligible_cents,reference,reviewer,recorded_at,reason,previous)
        VALUES (?,?,?,?,?,?,?,?,?)""", (operation, sid, proposed["disposition"], proposed["eligible_cents"],
        proposed["reference"], reviewer, time.time(), proposed["reason"], json.dumps(comparison["previous"])))


def remember_filing(con, pirep_id, booking, report, distance):
    plan = booking.get("cargo_commercial")
    if not plan or report.get("demo"):
        return None
    movements = con.execute("""SELECT shipment_id,from_station,to_station,status,details FROM cargo_movements
        WHERE pirep_id=? AND event_type='FLIGHT_ARRIVAL'""", (pirep_id,)).fetchall()
    for line in plan["lines"]:
        remember(con, line["terms"])
    return {
        "plan": actual(plan, movements, distance), "economy": report["economics"],
        "multiplier": outcome_multiplier(report, booking["mission"]), "payload_lbs": report["payload_lbs"],
    }


def unposted(projected, reason):
    shipments = []
    for line in projected.get("shipments", ()):
        row = {**line, **display_estimate(line)}
        if row["reason"] in ("sector_revenue", "zero_sector_charge", "sector_contract", "generic"):
            row.update(reason=reason, amount_cents=None if reason == "pending_review" else 0)
        shipments.append(row)
    return {**projected, "items": [], "shipments": shipments, "revenue_cents": 0,
            "deferred_awbs": sum(row["reason"] in DEFERRED_REASONS for row in shipments),
            **({"interline_revenue_cents": 0} if "interline_revenue_cents" in projected else {})}


def settle_pirep(con, pirep_id, detail, accepted):
    from economics import profit_share_basis
    from va import add_tx, flight_pay

    snapshot = detail.get("cargo_settlement")
    if not snapshot:
        return None
    operation = f"PIREP:{pirep_id}"
    economy = snapshot["economy"]
    projected = economy["cargo_revenue"]
    row = con.execute("SELECT pilot_id,block_min,flight_number,review_status FROM pireps WHERE id=?", (pirep_id,)).fetchone()
    if accepted:
        result = settle(con, operation, snapshot["plan"], multiplier=snapshot["multiplier"],
                        payload_lbs=snapshot["payload_lbs"])
        financial = financial_adjustment(economy, projected, result)
    else:
        void(con, operation, "PIREP rejected or pending")
        result = unposted(projected, "pending_review" if row["review_status"] == "Pending" else "not_accepted")
        financial = financial_adjustment({**economy, "non_shipment_revenue": 0}, projected, result)
    profit_share = flight_pay(row["block_min"], detail.get("pilot_rank"),
                             profit_share_basis(financial))["profit_share"]
    if isinstance(detail.get("pay"), dict):
        pay = detail["pay"]
        pay["total"] = round(pay["total"] - pay.get("profit_share", 0) + profit_share, 2)
        pay["profit_share"] = profit_share
    detail["economics"] = financial
    con.execute("UPDATE pireps SET revenue=?,profit=?,detail=? WHERE id=?",
                (financial["revenue"], financial["profit"], json.dumps(detail), pirep_id))
    # The ordinary pay routine handles first payment and its durable retry.
    # Staff re-review reconciles an already-paid profit share in this transaction.
    wallet = con.execute("""SELECT COUNT(CASE WHEN kind='flight_pay' THEN 1 END) hours,
            COALESCE(SUM(CASE WHEN kind='profit_share' THEN amount END),0) share
            FROM wallet WHERE pirep_id=? AND kind IN ('flight_pay','profit_share')""", (pirep_id,)).fetchone()
    if wallet["hours"]:
        difference = round((profit_share if accepted else 0) - wallet["share"], 2)
        if difference:
            add_tx(row["pilot_id"], "profit_share", difference, f"{row['flight_number']}: cargo settlement review",
                   pirep_id, con)
    return financial


def remove_pirep(con, pirep_id, reason):
    previous = con.execute("SELECT 1 FROM cargo_commercial_operations WHERE operation=?",
                           (f"PIREP:{pirep_id}",)).fetchone()
    if previous:
        from cargo_network import set_flight_outcome

        set_flight_outcome(con, pirep_id, accepted=False, keep_cargo=False)
        void(con, f"PIREP:{pirep_id}", reason)
        row = con.execute("""SELECT p.pilot_id,p.flight_number,COALESCE(SUM(w.amount),0) share FROM pireps p
            LEFT JOIN wallet w ON w.pirep_id=p.id AND w.kind='profit_share' WHERE p.id=? GROUP BY p.id""",
                          (pirep_id,)).fetchone()
        if row and row["share"]:
            from va import add_tx

            add_tx(row["pilot_id"], "profit_share", -row["share"], f"{row['flight_number']}: cargo settlement void",
                   pirep_id, con)


def terms_conflict(row, terms, review):
    """Validate a frozen record against the obligations its model makes."""
    from cargo_manifest import positive, weight

    if not positive(terms["weight_lbs"]) or weight(terms["weight_lbs"]) != weight(row["gross_weight_lbs"]):
        return True
    model, cents, kg, rate = (terms[key] for key in ("model", "maximum_cents", "chargeable_kg", "rate"))
    if model == "sector_contract":
        # These endpoints identify the priced flight, which may be an onward sector.
        return cents != 0 or rate is not None or kg != 0 or terms["basis_nm"] != 0
    if terms["destination"] != row["destination"] or not terms["provenance"]:
        return True
    if model == "tariff":
        if (terms["origin"] != row["origin"] or not positive(kg)
                or type(rate) not in (int, float) or not math.isfinite(rate) or rate < 0):
            return True
        if terms["provenance"] == "exact_offload":
            # A frozen child carries the parent's remaining obligation. It cannot be repriced from its own weight.
            return False
        gross = kg * rate * 100
        return not math.isfinite(gross) or abs(cents - round(gross)) > 1
    if model == "agreed":
        if terms["provenance"] == "staff_verified_remaining":
            if not review or review["disposition"] not in ("approved_charge", "partially_recognized", "no_charge"):
                return True
            if cents != (0 if review["disposition"] == "no_charge" else review["eligible_cents"]):
                return True
        return cents > 0 and not positive(kg)
    return True


def commercial_balance(terms, active, disposition, review=None, *, conflict=False):
    recognized = sum(r["amount_cents"] for r in active)
    intervals = sorted((r["lower_bound"], r["upper_bound"]) for r in active)
    unmatched = list(_uncovered(0, SCALE, intervals))
    overlap = sum(hi - lo for lo, hi in intervals) + sum(hi - lo for lo, hi in unmatched) > SCALE
    remaining = (sum(round(terms["maximum_cents"] * hi / SCALE) - round(terms["maximum_cents"] * lo / SCALE)
                     for lo, hi in unmatched) if terms and terms["model"] != "sector_contract" else None)
    covered = terms["maximum_cents"] - remaining if remaining is not None else 0
    if conflict or overlap or active and (not terms or terms["model"] == "sector_contract" or recognized > covered):
        disposition = "awaiting_reconciliation"
        remaining = None
    elif terms:
        if terms["model"] == "sector_contract":
            disposition = "sector_contract"
        elif terms["maximum_cents"] == 0:
            disposition = "no_charge"
        elif not covered:
            disposition = "unpaid"
        elif covered < terms["maximum_cents"]:
            disposition = "partially_recognized"
        else:
            disposition = "recognized"
    elif disposition == "no_charge":
        remaining = 0
    elif disposition in ("approved_charge", "partially_recognized") and review:
        remaining = review["eligible_cents"]
    unavailable = not active and (not terms and disposition in UNKNOWN_REASONS or disposition in {
        "recognized_legacy", "externally_settled", "sector_contract", "awaiting_reconciliation"}
        or not terms and disposition in ("prepaid_recovery", "partially_recognized"))
    return dict(disposition=disposition, recognized_cents=None if unavailable else recognized,
                service_credit_cents=None if unavailable or disposition == "awaiting_reconciliation" else covered - recognized,
                remaining_cents=remaining)


def diagnostic(con, sid):
    row = con.execute("""SELECT id,awb,booking_key,origin,destination,current_station,status,data,gross_weight_lbs
        FROM cargo_shipments WHERE id=?""", (sid,)).fetchone()
    if not row:
        return None
    from cargo_network import shipment_data

    review = effective_review(con, sid)
    terms = con.execute("SELECT * FROM cargo_commercial_terms WHERE shipment_id=?", (sid,)).fetchone()
    effects = [dict(r) for r in con.execute("""SELECT operation,amount_cents,lower_bound,upper_bound,
        recorded_at,voided_at,void_reason FROM cargo_commercial_effects WHERE shipment_id=? ORDER BY id""", (sid,))]
    active = [r for r in effects if r["voided_at"] is None]
    history = _history(con, (sid,))[sid]
    disposition = None if terms else classification(row, shipment_data(row["data"]), history, review)
    conflict = bool(terms and terms_conflict(row, terms, review) or effects and not terms)
    if active and not conflict:
        from cargo_reconciliation import flight_evidence, movements, recognition_findings, tables_in

        arrivals = movements(con, sid)
        flights = flight_evidence(con, arrivals, active, tables_in(con), sid=sid)
        conflict = bool(recognition_findings(row["awb"], arrivals, sorted(active, key=lambda item: item["lower_bound"]), flights))
    balance = commercial_balance(terms, active, disposition, review, conflict=conflict)
    movement = "pending_review" if any(event["review_status"] == "Pending" and event["event_type"] == "FLIGHT_ARRIVAL"
                                       for event in history) else None
    if row["status"] == "BOOKED":
        from warehouses import onboard_cargo

        if sid in onboard_cargo(con):
            movement = "retained_aboard"
    return dict(shipment_id=sid, awb=row["awb"], status=row["status"], station=row["current_station"],
                movement=movement,
                terms=dict(terms) if terms else None, review=review, review_history=review_history(con, sid),
                effects=effects, **balance)


def settle_completion(con, operation, arrival_key, booking, report, economy, distance):
    """Automated completion uses the same prices and claims as accepted PIREPs.

    The caller must write its actual arrival events and commit its existing
    operating flight record in this same transaction. Positioning has no plan.
    """
    plan = booking.get("cargo_commercial")
    if not plan:
        return economy
    keys = tuple(f"{arrival_key}:{line['id']}" for line in plan["lines"])
    movements = con.execute(f"""SELECT shipment_id,from_station,to_station,status,details FROM cargo_movements
        WHERE event_key IN ({_quoted_ids(keys)}) AND event_type='FLIGHT_ARRIVAL'""", keys).fetchall()
    if len(movements) != len(keys):
        raise ValueError("Commercial completion requires the committed cargo arrival evidence.")
    # Positioning transitions reconstruct their chain from persistent flight links.
    # SOC rotations establish the same-tail continuation when transferring the
    # reserved aboard manifest, and record the commercial origin on the arrival.
    continued = (None if booking["mission"].get("soc_rotation") else
                 _continuation_origins(con, arrival_key, movements))
    actual_plan = actual(plan, movements, distance, continued_from=continued)
    result = settle(con, operation, actual_plan, multiplier=outcome_multiplier(report, booking["mission"]),
                    payload_lbs=report["payload_lbs"])
    return financial_adjustment(economy, economy["cargo_revenue"], result)
