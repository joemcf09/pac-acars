"""Prospective fleet economics configuration and frozen operating terms."""
from __future__ import annotations

from hashlib import sha256
import json
from math import isfinite
from pathlib import Path

import economics
import staff_roles
from volume import LB_PER_KG

ACTION = "fleet_economics_configuration"
ROLE = "fleet.types.manage"
OWNERSHIP_ACTION = "fleet_airframe_ownership"
OWNERSHIP_ROLE = "fleet.airframes.manage"
OWNERSHIP_FIELDS = ("ownership", "owner_company", "lease_rate", "next_payment", "lease_until")
REFERENCE = json.loads((Path(__file__).resolve().parent / "data" / "fleet_economics.json").read_text(encoding="utf-8"))
FIELDS = ("owned", "leased", "maintenance", "crew")
TYPE_FIELDS = {"owned": "ownership_per_bh", "maintenance": "maint_per_bh", "crew": "crew_per_bh"}


def initial():
    return {"edition": None, "reference": {}, "types": {}, "tails": {}}


def current(con):
    row = con.execute("""SELECT audit_id,after_state FROM staff_role_audit WHERE action=? AND role_id=?
        ORDER BY audit_id DESC LIMIT 1""", (ACTION, ROLE)).fetchone()
    return (row["audit_id"], json.loads(row["after_state"])["configuration"]) if row else (0, initial())


def revision(con, value):
    if value == 0:
        return initial()
    row = con.execute("""SELECT after_state FROM staff_role_audit WHERE action=? AND role_id=? AND audit_id=?""",
                      (ACTION, ROLE, value)).fetchone()
    if not row:
        raise ValueError("Unknown fleet economics revision.")
    return json.loads(row["after_state"])["configuration"]


def history(con):
    return [dict(row) for row in con.execute(
        """SELECT audit_id AS revision,actor_pilot_id AS actor,timestamp,
                  json_extract(after_state,'$.reason') AS reason
           FROM staff_role_audit WHERE action=? AND role_id=? ORDER BY audit_id DESC LIMIT 20""", (ACTION, ROLE))]


def rate(value):
    if type(value) not in (int, float) or not 0 <= value <= 100_000:
        raise ValueError("Enter an hourly rate from 0 to 100,000 USD.")
    return round(value, 2)


def amend(con, state, body, fleet):
    action = body.get("action")
    if action == "restore":
        target = body.get("target")
        if type(target) is not int or target < 0:
            raise ValueError("Choose a saved revision.")
        return revision(con, target)
    if action == "reference":
        return {**state, "edition": REFERENCE["edition"],
                "reference": {code: {key: row[key] for key in FIELDS}
                              for code, row in REFERENCE["profiles"].items()}}
    if action == "type":
        code = body.get("code")
        changes = body.get("rates")
        if not isinstance(code, str) or code not in fleet or not isinstance(changes, dict) or set(changes) - set(FIELDS):
            raise ValueError("Choose a fleet type and supported rates.")
        types = dict(state["types"])
        values = dict(types.get(code, {}))
        for key, value in changes.items():
            if value is None:
                values.pop(key, None)
            else:
                values[key] = rate(value)
        if values:
            types[code] = values
        else:
            types.pop(code, None)
        return {**state, "types": types}
    if action == "tail":
        reg = body.get("reg")
        if not isinstance(reg, str):
            raise ValueError("Choose an airframe.")
        row = con.execute("SELECT asset_id,type,ownership FROM airframes WHERE reg=?", (reg,)).fetchone()
        if (not row or row["asset_id"] != body.get("asset_id") or row["ownership"] not in ("owned", "leased")):
            raise ValueError("The tail changed or has no supported ownership designation.")
        tails = dict(state["tails"])
        if body.get("rate") is None:
            tails.pop(row["asset_id"], None)
        else:
            tails[row["asset_id"]] = {"type": row["type"], "ownership": row["ownership"], "rate": rate(body["rate"])}
        return {**state, "tails": tails}
    raise ValueError("Choose an economics configuration action.")


def profile(state, code, aircraft, custom):
    defaults = state["reference"].get(code, {}) if state["edition"] else {}
    saved = state["types"].get(code, {})
    legacy = {
        "owned": aircraft.get("ownership_per_bh", 2000),
        "leased": 0,
        "maintenance": aircraft.get("maint_per_bh", 1500),
        "crew": economics.base_crew_rate(code, aircraft),
    }
    rates, sources = {}, {}
    for key in FIELDS:
        rates[key], sources[key] = legacy[key], "Existing"
        if key in defaults and TYPE_FIELDS.get(key) not in custom:
            rates[key], sources[key] = defaults[key], "Reference"
        elif TYPE_FIELDS.get(key) in custom:
            sources[key] = "Existing type override"
        if key in saved:
            rates[key], sources[key] = saved[key], "Type override"
    # A Staff-added type can opt in once its owned and lease rates have been set.
    active = bool(state["edition"] and (defaults or {"owned", "leased"} <= saved.keys()))
    return {"active": active, "rates": rates, "sources": sources, "previous": legacy,
            "fuel_burn_pph": aircraft.get("fuel_burn_pph"),
            "reference": REFERENCE["profiles"].get(code), "overrides": saved}


def scheduled_rent(frame):
    return all(type(frame.get(key)) in (int, float) and isfinite(frame[key]) and frame[key] > 0
               for key in ("lease_rate", "next_payment"))


def documented_lease(frame):
    return bool(frame["owner_company"] and scheduled_rent(dict(frame)))


def coverage(con, state, fleet, custom):
    profiles = {code: profile(state, code, aircraft, custom.get(code, {}))["active"]
                for code, aircraft in fleet.items()}
    counts = dict(total=0, owned=0, leased=0, unclassified=0, historical=0, retired=0, eligible=0, legacy=0, unresolved=0)
    fallback = []
    for frame in con.execute("SELECT * FROM airframes ORDER BY reg"):
        owner = frame["ownership"]
        counts["total"] += 1
        counts[owner if owner in ("owned", "leased") else "unclassified" if not owner else "historical"] += 1
        if frame["status"] == "Retired":
            counts["retired"] += 1
            continue
        active_type = profiles.get(frame["type"], False)
        unresolved = not owner or owner in ("owned", "leased") and (
            bool(state["edition"]) and not active_type or owner == "leased" and not documented_lease(frame))
        eligible = owner in ("owned", "leased") and active_type
        counts["unresolved"] += unresolved
        counts["eligible" if eligible else "legacy"] += 1
        if not eligible or unresolved:
            fallback.append(dict(reg=frame["reg"], asset_id=frame["asset_id"], type=frame["type"],
                                 ownership=owner, eligible=eligible, unresolved=unresolved))
    return {**counts, "exceptions": fallback}


def ownership_change(con, frame, choice, agreement, now, *, owner):
    before = {key: frame[key] for key in OWNERSHIP_FIELDS} if frame else {}
    if choice not in ("owned", "leased"):
        raise ValueError("Select Owned or Dry lease.")
    if before.get("ownership") == choice and (choice == "owned" or documented_lease(frame)):
        return before, before, None
    recorded_lease = before.get("ownership") == "leased"
    retained_schedule = scheduled_rent(before)
    retained_lease = choice == "leased" and retained_schedule and (recorded_lease or
                      not before.get("ownership") and before["next_payment"] >= now)
    if before.get("ownership") not in (None, "", "owned", "leased") or (recorded_lease and choice != "leased") or (
            not retained_lease and (before.get("next_payment") or before.get("lease_until"))):
        raise ValueError("Use the existing fleet contract workflow for an aircraft with recorded lease terms or historical ownership.")
    after = {**before, "ownership": choice}
    if choice == "owned":
        return before, after, None
    if not owner or not isinstance(agreement, dict) or agreement.get("confirmed") is not True:
        raise ValueError("The airline owner must confirm the existing dry-lease agreement before adding its payments.")
    if frame and frame["status"] == "Retired" and not retained_lease:
        raise ValueError("Review any dry-lease payments for retired airframes in Fleet Market.")
    reference = staff_roles.text(agreement.get("reference", ""), 80, "Agreement reference").casefold()
    if not reference:
        raise ValueError("Enter the existing agreement reference.")
    if con.execute("""SELECT 1 FROM staff_role_audit WHERE action=?
        AND json_extract(after_state,'$.agreement_reference')=? LIMIT 1""", (OWNERSHIP_ACTION, reference)).fetchone():
        raise ValueError("That airframe agreement is already recorded. Use a distinct reference for each contract and tail.")
    lessor = before.get("owner_company") if retained_lease else None
    lessor = lessor or staff_roles.text(agreement.get("lessor", ""), 80, "Lessor")
    if not lessor:
        raise ValueError("Enter the lessor from the existing agreement.")
    after["owner_company"] = lessor
    if not retained_lease:
        payment, next_due = agreement.get("monthly"), agreement.get("next_payment")
        if (type(payment) not in (float, int) or not 0.01 <= payment <= 10_000_000
                or type(next_due) is not int or not now <= next_due <= now + 366 * 86400):
            raise ValueError("Enter the lessor, monthly rent and next future unpaid due date.")
        after.update(lease_rate=round(payment, 2), next_payment=next_due)
    return before, after, reference


def ownership_fingerprint(actor, reason, changes):
    return sha256(json.dumps([actor, reason, changes], sort_keys=True, allow_nan=False).encode()).hexdigest()


def record_ownership(con, frame, before, after, agreement_reference, actor, reason):
    con.execute("""UPDATE airframes SET ownership=?,owner_company=?,lease_rate=?,next_payment=?,lease_until=?
        WHERE asset_id=?""", (*[after.get(key) for key in OWNERSHIP_FIELDS], frame["asset_id"]))
    identity = {"asset_id": frame["asset_id"], "reg": frame["reg"], "type": frame["type"]}
    staff_roles.audit(con, actor, OWNERSHIP_ACTION, OWNERSHIP_ROLE, {**identity, **before},
                      {**identity, **after, "reason": reason, "agreement_reference": agreement_reference})


def terms(state, rev, code, aircraft, frame=None, *, custom=()):
    ownership = frame.get("ownership") if frame else None
    result = economics.operating_terms(aircraft, ownership)
    if ownership not in ("owned", "leased"):
        return result
    selected = profile(state, code, aircraft, custom)
    if not selected["active"]:
        return result
    sources, rates = selected["sources"], selected["rates"]
    tail = state["tails"].get(frame.get("asset_id"))
    if tail and tail["type"] == frame.get("type", code) and tail["ownership"] == ownership:
        rates[ownership], sources[ownership] = tail["rate"], "Airframe override"
    result["aircraft"].update(maint_per_bh=rates["maintenance"], crew_per_bh=rates["crew"])
    result.update(version=2, revision=rev, edition=state["edition"], allocation_rate=rates[ownership],
                  allocation_source=sources[ownership])
    return result


def preview(state, rev, code, aircraft, custom, *, distance, plan, payload, fuel_price, frame=None):
    block = plan["est_block_min"]
    fuel = plan["trip"] + plan["taxi"]
    payload = round(aircraft.get("max_payload_lbs", 0) / 2) if payload is None else payload
    kg = payload / LB_PER_KG
    choices = ("owned", "leased") if frame is None else (frame.get("ownership"),)
    options = {}
    for ownership in choices:
        selected = terms(state, rev, code, aircraft, frame or {"ownership": ownership}, custom=custom)
        cost = economics.operation_costs(code, selected, distance, block, fuel, kg, fuel_price)
        old = economics.operation_costs(code, economics.operating_terms(aircraft, ownership),
                                        distance, block, fuel, kg, fuel_price)
        options[ownership or "unknown"] = dict(previous=sum(map(round, old.values())),
                                               direct=sum(map(round, cost.values())),
                                               fully_allocated=sum(map(round, cost.values())) +
                                               economics.aircraft_allocation(selected, block),
                                               allocation_rate=selected.get("allocation_rate"),
                                               allocation_source=selected.get("allocation_source"), costs=cost)
    range_nm = aircraft.get("range_nm")
    return dict(distance_nm=distance, block_min=block, fuel_lbs=round(fuel), fuel_price=fuel_price,
                beyond_range=bool(range_nm and distance * economics.PLANNED_ROUTE_FACTOR > range_nm),
                payload_lbs=payload, options=options)
