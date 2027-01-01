"""Staff personnel directory and read-only audit of retained pilot records."""
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from functools import wraps
import json
import re

from flask import Blueprint, jsonify, request

import auth
import company
import pirep_documents
import staff_capabilities
import staff_roles
import va

PILOT_ID = re.compile(r"PAC[0-9]{4,}")
SUBJECT = re.compile(r"[a-f0-9]{32}")
OPEN_ACCOUNT = "COALESCE(p.status,'Active') NOT IN ('Removed')"
ACTUAL_ACCOUNT = """CASE WHEN EXISTS(SELECT 1 FROM shop_subject old WHERE old.former_id=p.id)
    THEN COALESCE(NULLIF(p.joined,0),9e99) ELSE 0 END"""
BRIEF = """id,filed_at,flight_number,dep,arr,planned_arr,aircraft,airframe,registration,
    block_min,flight_min,payload_lbs,score,status,review_status,source"""
DETAIL_FIELDS = ("oooi", "events", "track", "timeline", "breakdown", "time_checks", "engine_review", "reported_delays",
                 "diversion", "fuel", "flight_configuration", "integrity", "landing_analysis", "takeoff_analysis")
OFP_FIELDS = ("route", "route_points", "origin", "destination", "alternate", "cruise_alt_ft", "est_block_min",
              "trip_fuel_lbs", "block_fuel_lbs", "reserve_fuel_lbs", "plan_fuel_lbs")
FINANCIAL_FIELDS = ("revenue", "cost", "costs", "total_cost", "profit", "cargo_revenue", "non_shipment_revenue",
                    "fuel_cost", "aircraft_cost", "operating_cost", "landing_fee", "handling_cost", "labor_cost")


def as_object(value):
    try:
        data = json.loads(value or "{}")
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def select_fields(data, fields):
    return {key: data[key] for key in fields if key in data} if isinstance(data, dict) else {}


def stats(con, pid=None):
    """Read only accepted production flight aggregates, without track or dispatch JSON."""
    predicate = "WHERE p.id=?" if pid else ""
    args = (pid,) if pid else ()
    return {row["pilot_id"]: row for row in con.execute(f"""
        WITH people AS (
            SELECT p.id,{ACTUAL_ACCOUNT} AS current_since FROM pilots p {predicate}
        ), filed AS (
            SELECT pilot_id,block_min,score,filed_at FROM people p
            JOIN pireps f INDEXED BY idx_pireps_personnel ON f.pilot_id=p.id
            WHERE demo=0 AND review_status='Accepted' AND (NOT p.current_since OR f.filed_at>=p.current_since)
        ), recent AS (
            SELECT pilot_id,score,ROW_NUMBER() OVER (PARTITION BY pilot_id ORDER BY filed_at DESC) AS seq
            FROM filed WHERE score IS NOT NULL
        ), totals AS (
            SELECT pilot_id,COUNT(*) AS flights,COALESCE(SUM(block_min),0)/60.0 AS flown,MAX(filed_at) AS last_flight
            FROM filed GROUP BY pilot_id
        ), scoring AS (
            SELECT pilot_id,COUNT(*) AS scored,SUM(score) AS score_total FROM recent WHERE seq<=? GROUP BY pilot_id
        )
        SELECT totals.*,scoring.scored,scoring.score_total FROM totals LEFT JOIN scoring USING(pilot_id)
        """, (*args, va.AVG_WINDOW))}


def summarize(pilot, totals):
    totals = dict(totals or {})
    flown = totals.get("flown", 0)
    hours = flown + (pilot["transfer_hours"] or 0)
    num = totals.get("scored") or 0
    avg = round(totals["score_total"] / num, 1) if num and num >= va.AVG_MIN_FLIGHTS else None
    idx, earned, appointed = va.career_rank(hours, avg, pilot["checkride"], pilot["rank_override"])
    prefs = as_object(pilot["prefs"])
    return {
        **{key: pilot[key] for key in ("id", "name", "hub", "staff", "subject")},
        "status": pilot["status"] or "Active", "hours": round(hours, 1), "pac_hours": round(flown, 1),
        "flights": totals.get("flights", 0), "avg_score": avg, "rank": va.RANKS[idx]["name"],
        "earned_rank": earned, "appointed_rank": appointed, "last_flight": totals.get("last_flight"),
        "vatsim_linked": bool(prefs.get("vatsim_cid")), "ivao_linked": bool(prefs.get("ivao_vid")),
    }


def page_args():
    try:
        size = int(request.args.get("size", "25"))
        page = max(1, min(1000000, int(request.args.get("page", "1"))))
    except ValueError:
        size, page = 25, 1
    return page, size if size in (25, 50, 100) else 25


def date_boundary(raw, end=False):
    day = date.fromisoformat(raw)
    if end:
        day += timedelta(days=1)
    return datetime.combine(day, time.min, tzinfo=timezone.utc).timestamp()


def history(con, pid, current_since):
    where = ["pilot_id=?", "demo=0"]
    args = [pid]
    if current_since:
        where.append("filed_at>=?")
        args.append(current_since)
    for param, column in (("flight", "flight_number"), ("dep", "dep"), ("arr", "arr"),
                          ("aircraft", "aircraft"), ("status", "review_status"), ("source", "source")):
        raw = request.args.get(param, "").strip()
        if raw:
            where.append(f"{column}=? COLLATE NOCASE")
            args.append(raw[:50])
    if reg := request.args.get("registration", "").strip():
        where.append("(registration=? COLLATE NOCASE OR airframe=? COLLATE NOCASE)")
        args.extend([reg[:20], reg[:20]])
    for param, operator in (("start", ">="), ("end", "<")):
        if raw := request.args.get(param):
            where.append(f"filed_at{operator}?")
            args.append(date_boundary(raw, param == "end"))
    for param, operator in (("min_score", ">="), ("max_score", "<=")):
        if raw := request.args.get(param):
            score = int(raw)
            if not 0 <= score <= 100:
                raise ValueError("Score must be between 0 and 100.")
            where.append(f"score{operator}?")
            args.append(score)
    order = {"filed_at": "filed_at", "flight_number": "flight_number", "score": "score",
             "block_min": "block_min", "aircraft": "aircraft", "review_status": "review_status"}
    column = order.get(request.args.get("sort"), "filed_at")
    direction = "ASC" if request.args.get("direction") == "asc" else "DESC"
    page, size = page_args()
    predicate = " AND ".join(where)
    total = con.execute("SELECT COUNT(*) FROM pireps WHERE " + predicate, args).fetchone()[0]
    page = min(page, max(1, (total + size - 1) // size))
    rows = con.execute(f"SELECT {BRIEF} FROM pireps WHERE {predicate} ORDER BY {column} {direction},id {direction} LIMIT ? OFFSET ?",
                       (*args, size, (page - 1) * size))
    return dict(rows=[dict(row) for row in rows], total=total, page=page, size=size)


def recorded_audit(con, pilot_id, report_id, current_since, finance, private_notes):
    row = con.execute("""SELECT * FROM pireps WHERE pilot_id=? AND id=? AND demo=0
        AND (NOT ? OR filed_at>=?)""", (pilot_id, report_id, current_since, current_since)).fetchone()
    if not row:
        return None
    detail = pirep_documents.hydrate(con, report_id, as_object(row["detail"]), row["detail"])
    fields = BRIEF.replace("\n", "").replace(" ", "").split(",")
    fields += ["fuel_used_lbs", "distance_nm", "grade", "landing_rate", "landing_g", "reviewed_at"]
    if private_notes:
        fields += ["review_note", "remarks"]
    flight = {name: row[name] for name in fields}
    try:
        flags = json.loads(row["flags"] or "[]")
    except (TypeError, ValueError):
        flags = []
    flight["flags"] = flags if isinstance(flags, list) else []
    flight["recorded"] = select_fields(detail, DETAIL_FIELDS)
    flight["plan"] = select_fields(detail.get("ofp"), OFP_FIELDS)
    if detail.get("route"):
        flight["plan"].setdefault("route", detail["route"])
    if row["source"] == "Manual":
        flight["manual"] = select_fields(detail.get("manual"), ("departed", "submitted", "has_screenshot"))
        if private_notes:
            flight["manual"].update(select_fields(detail.get("manual"), ("reviewer", "evidence_note", "reason")))
    if private_notes:
        flight["reviewer"] = detail.get("reviewed_by") or flight.get("manual", {}).get("reviewer")
    dispatch = detail.get("dispatch") if isinstance(detail.get("dispatch"), dict) else {}
    shipments = dispatch.get("shipments") or []
    manifest_fields = ("awb", "description", "desc", "commodity", "pieces", "pcs", "gross_weight_lbs", "lb", "origin", "destination")
    flight["manifest"] = [select_fields(shipment, manifest_fields) for shipment in shipments if isinstance(shipment, dict)]
    flight["movements"] = [dict(item) for item in con.execute("""SELECT s.awb,m.event_type,m.event_time,m.from_station,m.to_station,m.status
        FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
        WHERE m.pirep_id=? ORDER BY m.event_time,m.id""", (report_id,))]
    if finance:
        flight["financial"] = select_fields(detail.get("economics"), FINANCIAL_FIELDS)
        for key in ("revenue", "cost", "profit"):
            if key in row.keys() and row[key] is not None:
                flight["financial"][key] = row[key]
        flight["settlement"] = select_fields(detail.get("cargo_settlement"),
            ("projected_revenue", "recognized_revenue", "version", "status", "lines"))
        allocation = flight["financial"].get("cargo_revenue")
        if isinstance(allocation, dict):
            flight["cargo_allocation"] = {
                **select_fields(allocation, ("revenue_cents",)),
                "items": [select_fields(item, ("awb", "amount_cents", "status", "reason"))
                          for item in allocation.get("items", ()) if isinstance(item, dict)],
            }
            del flight["financial"]["cargo_revenue"]
        flight["compensation"] = [dict(item) for item in con.execute(
            """SELECT id,time,kind,amount,description FROM wallet WHERE pilot_id=? AND pirep_id=? ORDER BY time,id""",
            (pilot_id, report_id))]
    return flight


def register(app, db, secondary_base):
    bp = Blueprint("staff_personnel", __name__, url_prefix="/api/staff/personnel")

    def reader(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            if not auth.same_origin_browser_request(app):
                return jsonify(error="Open personnel records from the PAC website."), 403
            with closing(db()) as con, con:
                con.execute("PRAGMA query_only=ON")
                con.execute("BEGIN")
                pilot = auth.session_pilot(con)
                if not pilot:
                    return jsonify(error="Sign in on the PAC website.", signin=True), 401
                admin = bool(pilot["staff"])
                general = admin or company.is_observer(con, pilot["id"])
                if not general and staff_capabilities.PERSONNEL_AUDIT not in company.grants_of(con, pilot["id"]):
                    return jsonify(error="Pilot Record access required."), 403
                return fn(con, admin, general, *args, **kwargs)
        return wrapped

    @bp.after_request
    def private(response):
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @bp.get("/directory")
    @reader
    def directory(con, admin, general):
        totals = stats(con)
        assignments = {row[0] for row in con.execute(
            "SELECT DISTINCT r.pilot_id FROM roles r JOIN staff_role_definitions d ON d.role_id=r.role WHERE d.status='active'")}
        pilots = [summarize(row, totals.get(row["id"])) for row in con.execute(f"""
            SELECT p.id,p.name,p.hub,p.staff,p.status,p.transfer_hours,p.checkride,p.rank_override,p.prefs,
                CASE WHEN {OPEN_ACCOUNT} THEN s.subject END AS subject
            FROM pilots p LEFT JOIN shop_subject s ON s.pilot_id=p.id ORDER BY p.id
            """) if PILOT_ID.fullmatch(row["id"])]
        for row in pilots:
            row["staff_assignment"] = row["staff"] or row["id"] in assignments
        return jsonify(pilots=pilots, export=admin)

    @bp.get("/links")
    @reader
    def links(con, admin, general):
        references = {}
        for raw in request.args.getlist("id")[:150]:
            pid, _, stamp = raw.partition("@")
            if not PILOT_ID.fullmatch(pid) or len(raw) > 50:
                continue
            try:
                at = float(stamp) if stamp and stamp != "current" else None
            except ValueError:
                continue
            references[raw] = (pid, stamp == "current", at)
        ids = list(dict.fromkeys(pid for pid, _, _ in references.values()))
        if not ids:
            return jsonify(pilots={})
        keys = ",".join("?" for _ in ids)
        rows = {row["id"]: row for row in con.execute(f"""SELECT p.id,p.joined,s.subject,
            EXISTS(SELECT 1 FROM shop_subject old WHERE old.former_id=p.id) recycled
            FROM pilots p JOIN shop_subject s ON s.pilot_id=p.id
            WHERE {OPEN_ACCOUNT} AND p.id IN ({keys})""", ids)}
        resolved = {}
        for ref, (pid, current, at) in references.items():
            row = rows.get(pid)
            if row and (not row["recycled"] or current or (at and row["joined"] and row["joined"] <= at < float("inf"))):
                resolved[ref] = row["subject"]
        return jsonify(pilots=resolved)

    @bp.get("/record/<subject>")
    @bp.get("/record/<subject>/<section>")
    @reader
    def record(con, admin, general, subject, section="overview"):
        if not SUBJECT.fullmatch(subject):
            return jsonify(error="Pilot Record unavailable."), 404
        pilot = con.execute(f"""SELECT p.id,p.name,p.hub,p.staff,p.status,p.transfer_hours,p.checkride,p.rank_override,p.prefs,
            p.joined,p.location,p.email,p.pra,s.subject,{ACTUAL_ACCOUNT} AS current_since
            FROM pilots p JOIN shop_subject s ON s.pilot_id=p.id
            WHERE {OPEN_ACCOUNT} AND s.subject=?""", (subject,)).fetchone()
        if not pilot or not PILOT_ID.fullmatch(pilot["id"]):
            return jsonify(error="Pilot Record unavailable."), 404
        pid = pilot["id"]
        sections = ["overview", "flights"] + (["qualifications", "finance"] if general else []) + (["account"] if admin else [])
        if section not in sections:
            return jsonify(error="That section requires additional Staff authority."), 403
        if section == "flights":
            try:
                return jsonify(history(con, pid, pilot["current_since"]))
            except (ValueError, OverflowError):
                return jsonify(error="Choose valid flight dates and scores from 0 to 100."), 400
        if section == "finance":
            if not admin:
                return jsonify(balance=va.balance(pid, con), balance_only=True)
            page, size = page_args()
            total = con.execute("SELECT COUNT(*) FROM wallet WHERE pilot_id=?", (pid,)).fetchone()[0]
            page = min(page, max(1, (total + size - 1) // size))
            rows = [dict(row) for row in con.execute("""SELECT w.id,w.time,w.kind,w.amount,w.description,p.id AS pirep_id
                FROM wallet w LEFT JOIN pireps p ON p.id=w.pirep_id AND p.pilot_id=w.pilot_id AND p.demo=0
                WHERE w.pilot_id=? ORDER BY w.time DESC,w.id DESC LIMIT ? OFFSET ?""", (pid, size, (page - 1) * size))]
            return jsonify(balance=va.balance(pid, con), rows=rows, page=page, size=size, total=total)
        if section == "qualifications":
            data = {key: pilot[key] for key in ("checkride", "transfer_hours", "pra", "rank_override")}
            rank = summarize(pilot, stats(con, pid).get(pid))
            data.update({key: rank[key] for key in ("rank", "earned_rank", "appointed_rank")})
            data["ratings"] = va.type_ratings(pid, con) if admin else {}
            return jsonify(data)
        if section == "account":
            return jsonify(status=pilot["status"] or "Active", self_account=pid == auth.session_pilot(con)["id"])
        view = summarize(pilot, stats(con, pid).get(pid))
        if general:
            view.update({key: pilot[key] for key in ("joined", "location")})
            view["secondary_base"] = secondary_base(pid)
            view["appointments"] = [role["title"] for role in staff_roles.assigned_roles(con, pid)]
            view.update({key: as_object(pilot["prefs"]).get(key) for key in ("vatsim_cid", "ivao_vid")})
        if admin:
            view["email"] = pilot["email"]
        return jsonify(pilot=view, sections=sections, manage=admin, support=general)

    @bp.get("/record/<subject>/flights/<int:report_id>")
    @reader
    def audit(con, admin, general, subject, report_id):
        if not SUBJECT.fullmatch(subject):
            return jsonify(error="Flight report unavailable."), 404
        pilot = con.execute(f"""SELECT p.id,{ACTUAL_ACCOUNT} AS current_since
            FROM pilots p JOIN shop_subject s ON s.pilot_id=p.id
            WHERE {OPEN_ACCOUNT} AND s.subject=?""", (subject,)).fetchone()
        if not pilot or not PILOT_ID.fullmatch(pilot["id"]):
            return jsonify(error="Flight report unavailable."), 404
        try:
            report = recorded_audit(con, pilot["id"], report_id, pilot["current_since"], admin, admin)
        except pirep_documents.Unreadable as exc:
            return jsonify(error=str(exc)), 503
        return jsonify(report) if report else (jsonify(error="Flight report unavailable."), 404)

    app.register_blueprint(bp)
