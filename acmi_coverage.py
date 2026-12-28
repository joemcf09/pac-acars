"""Bounded coverage and readiness projections for Staff contract inspection."""
from collections import defaultdict
from datetime import datetime
import json

import acmi_fleet
import acmi_operations as operations
import schedule_calendar as cal

PLAN_LIMIT = 100


def sector_counts():
    return {"sectors": 0, "minutes": 0, "unknown_minutes": 0}


def add_sector(counts, sector, kind):
    counts["sectors"] += 1
    if kind == "fixed_timetable":
        counts["minutes"] += (sector["arr"] - sector["dep"]) // 60
    elif sector.get("minutes") is None:
        counts["unknown_minutes"] += 1
    else:
        counts["minutes"] += sector["minutes"]


def active_plans(con, contract, start, end):
    return con.execute("""SELECT p.id,p.kind,p.window_start,p.window_end,p.tier,p.terms_version,
           json_extract(p.result,'$.revisions') AS revisions,
           json_extract(p.result,'$.warnings') AS warnings,
           json_extract(p.result,'$.coverage.commitment_id') AS commitment,
           a.approved,s.plan_id AS successor,w.plan_id IS NOT NULL AS withdrawn
        FROM acmi_operational_plan p
        LEFT JOIN acmi_plan_approval a ON a.plan_id=p.id
        LEFT JOIN acmi_plan_approval s ON s.replaces=p.id
        LEFT JOIN acmi_plan_withdrawal w ON w.plan_id=p.id
        WHERE p.contract_id=? AND p.window_end>? AND p.window_start<?
        ORDER BY p.window_start,p.id LIMIT ?""", (contract, start, end, PLAN_LIMIT + 1)).fetchall()


def sectors(con, plans):
    return con.execute("""SELECT plan_id,detail FROM acmi_prepared_sector
        WHERE plan_id IN (SELECT value FROM json_each(?)) ORDER BY plan_id,sector_id""",
        (json.dumps(list(plans)),))


def snapshot(con, contract, proposal, aircraft, planning, liveries, fleet, now, chosen_date=None):
    day = (cal.local_date(chosen_date, "Coverage date") if chosen_date else datetime.fromtimestamp(
        min(max(now, contract["starts_at"]), contract["ends_at"] - 1), cal.UTC).date())
    first, last = operations._period(day, "monthly")
    left, right = operations._midnight(first), operations._midnight(last)
    tier = next(t for t in proposal["tiers"] if t["ordinal"] == contract["current_tier"])
    model = proposal["service_model"]
    links = {r["route_id"]: r for r in tier["routes"]}
    for rule in tier.get("commitments", ()):
        links.update((key, {}) for key in rule["route_ids"])
    for route_id in links:
        links[route_id] = dict(links[route_id])
    by_route = {}
    for route in proposal["routes"]:
        key = route["route_id"]
        if key in links:
            by_route[key] = dict(route, required=None, prepared=sector_counts(), approved=sector_counts())
    left_valid, right_valid = max(left, contract["starts_at"]), min(right, contract["ends_at"])
    periods = {}
    if model == "fixed_timetable":
        for key, route in by_route.items():
            link = links[key]
            route["required"] = sum(link["frequency"] for d in cal.dates(first, last - cal.DAY)
                if link["operating_days"] & (1 << d.weekday())
                and max(left_valid, operations._midnight(d) + link["start_minute"] * 60)
                < min(right_valid, operations._midnight(d) + link["end_minute"] * 60))
    elif model == "flexible_frequency":
        for rule in tier["commitments"]:
            for d in cal.dates(first, last - cal.DAY):
                begin, end = operations._period(d, rule["period"])
                begin_ts, end_ts = operations._midnight(begin), operations._midnight(end)
                if max(left_valid, begin_ts) >= min(right_valid, end_ts):
                    continue
                key = (rule["commitment_id"], begin_ts)
                if key in periods:
                    continue
                periods[key] = dict(commitment_id=key[0], start=begin.isoformat(), end=end.isoformat(),
                                    unit=rule["unit"], required=rule["required_count"], prepared=0, approved=0)
                for route in rule["route_ids"]:
                    by_route[route]["required"] = (by_route[route]["required"] or 0) + rule["required_count"]
    found = active_plans(con, contract["id"], left, right)
    warnings, plans, counts = set(), {}, defaultdict(int)
    if len(found) > PLAN_LIMIT:
        warnings.add("This month exceeds the inspection limit. The displayed coverage is incomplete.")
    for row in found[:PLAN_LIMIT]:
        states = ("superseded" if row["successor"] else "expired" if row["window_end"] <= now else
                  "invalidated" if row["withdrawn"] or row["terms_version"] != contract["current_version"]
                  or row["tier"] != tier["ordinal"] else None)
        if states:
            counts[states] += 1
            # Expired preparations still count as historical planning during
            # their original month. They contribute no completion figures.
            if states != "expired" or row["withdrawn"] or row["tier"] != tier["ordinal"] or row["terms_version"] != contract["current_version"]:
                continue
        for revision in json.loads(row["revisions"] or "[]"):
            if revision.get("id"):
                current = con.execute("SELECT version,draft FROM soc_service WHERE id=?", (revision["id"],)).fetchone()
                if not current or not current["draft"] or current["version"] != revision["version"]:
                    warnings.add(f"SOC draft {revision.get('name') or revision['id']} changed. Reconcile its preparation.")
                    counts["stale_soc"] += 1
                    break
            if revision.get("rotation"):
                current = con.execute("SELECT version FROM soc_rotation WHERE id=?", (revision["rotation"],)).fetchone()
                if not current or current["version"] != revision["version"]:
                    warnings.add("An advisory SOC rotation changed. Reconcile its preparation.")
                    counts["stale_soc"] += 1
                    break
        else:
            plans[row["id"]] = row
            warnings.update(json.loads(row["warnings"] or "[]"))
    totals = {"prepared": sector_counts(), "approved": sector_counts()}
    seen = {"prepared": set(), "approved": set()}
    fulfillment = {"prepared": set(), "approved": set()}
    for plan_id, value in sectors(con, plans):
        entry = plans[plan_id]
        sector = json.loads(value)
        route = by_route.get(sector.get("route_id"))
        if not route or (entry["kind"] == "fixed_timetable" and not left <= sector["dep"] < right):
            continue
        for stage in ("prepared", "approved") if entry["approved"] else ("prepared",):
            if sector["id"] in seen[stage]:
                continue
            seen[stage].add(sector["id"])
            add_sector(totals[stage], sector, entry["kind"])
            add_sector(route[stage], sector, entry["kind"])
            if entry["kind"] == "flexible_frequency" and sector["obligation_id"] not in fulfillment[stage]:
                fulfillment[stage].add(sector["obligation_id"])
                period_left = operations._midnight(operations._period(
                    datetime.fromtimestamp(entry["window_start"], cal.UTC).date(),
                    next(rule["period"] for rule in tier["commitments"] if rule["commitment_id"] == entry["commitment"]))[0])
                if period := periods.get((entry["commitment"], period_left)):
                    period[stage] += 1
    for route in by_route.values():
        route["gap"] = max(0, route["required"] - route["approved"]["sectors"]) if route["required"] is not None else None
    # Monthly target is the recorded contractual target, without implied
    # proration. Show its gap only for an evaluation month inside validity.
    fully_covered_month = left == left_valid and right == right_valid
    block_gap = max(0, tier["target_minutes"] - totals["approved"]["minutes"]) if (
        fully_covered_month and not totals["approved"]["unknown_minutes"]) else None
    coverage = dict(month=first.isoformat(), end=last.isoformat(), tier=tier["name"], target_minutes=tier["target_minutes"],
                    block_gap=block_gap, routes=list(by_route.values()), periods=list(periods.values()),
                    excluded=dict(counts), warnings=sorted(warnings), published=0, completed=None, **totals)
    checks = []

    def check(label, state, message, target=None):
        checks.append(dict(label=label, state=state, message=message, target=target))

    check("Registered customer", "ready", "The awarded agreement retains its customer identity.", "customer")
    check("Awarded terms and routes", "ready" if by_route else "blocked", f"Tier {tier['name']} · {len(by_route)} authorized routes.", "terms")
    open_state = contract["status"] in acmi_fleet.OPEN_STATES and contract["ends_at"] > now
    check("Contract lifecycle", "blocked" if not open_state else "warning" if contract["starts_at"] > now else "ready",
          f"Recorded status {contract['status']}. Check the effective and exclusive end dates.", "terms")
    eligible = [code for code in proposal["eligible_types"] if code in fleet and not fleet[code].get("retired")]
    check("Aircraft type eligibility", "ready" if eligible else "blocked", ", ".join(eligible) or "No eligible fleet types remain.", "aircraft")
    if "current" in aircraft:
        ready = sum(bool(r.get("aircraft")) and not any(r["aircraft"].get(k) for k in ("positioning", "readiness", "restriction"))
                    for r in aircraft["current"])
        check("Dedicated aircraft and positioning", "blocked" if aircraft["remaining"] else "warning" if ready < aircraft["assigned"] else "ready",
              f"{ready} ready at base out of {aircraft['approved']} required. Review location, maintenance, grounding and lease restrictions.", "aircraft")
    else:
        total = sum(aircraft["counts"].values())
        check("Indicative Shared Fleet", "warning" if total else "blocked",
              f"{total} eligible aircraft currently available. Review exclusions and positioning.", "aircraft")
    check("Flight-number allocation", "ready" if planning["blocks"] else "blocked",
          f"{len(planning['blocks'])} allocated blocks. Review available capacity and SOC policy.", "planning")
    compatible = any(d["model"] == "advanced" for d in planning["drafts"])
    check("SOC scheduling model", "ready" if compatible else "blocked" if model == "fixed_timetable" else "ready",
          "Fixed Timetable requires a linked Advanced SOC draft." if model == "fixed_timetable" else
          "This service uses protected commercial preparation windows and identities.", "planning")
    gap = any(r["gap"] for r in by_route.values()) or bool(block_gap)
    check("Coverage and approvals", "warning" if gap or totals["prepared"] != totals["approved"] else "ready" if totals["approved"]["sectors"] else "not_applicable",
          f"{totals['approved']['sectors']} approved of {totals['prepared']['sectors']} prepared sectors in this evaluation month.", "coverage")
    check("Livery requirements", "blocked" if any(r["issue"] for r in liveries) else "ready" if liveries else "not_applicable",
          "Review unavailable or incompatible catalogue references." if any(r["issue"] for r in liveries) else
          "Selected catalogue records are compatible." if liveries else "No livery requirement is configured.", "terms")
    check("Planning conflicts and commercial revisions", "warning" if warnings or counts["invalidated"] else "ready",
          f"{len(warnings)} planning warnings and {counts['invalidated']} invalidated preparations in the evaluation month.", "coverage")
    check("Operational activation", "unavailable", "Activation and completed operational performance are deferred.", "planning")
    return coverage, checks
