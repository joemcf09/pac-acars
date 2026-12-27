"""Prospective fleet economics configuration and frozen operating terms."""
from __future__ import annotations

import json
from pathlib import Path

import economics
import staff_roles
from volume import LB_PER_KG

ACTION = "fleet_economics_configuration"
ROLE = "fleet.types.manage"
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
