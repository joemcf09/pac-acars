"""Operational rotations over existing SOC releases and their execution state."""

from collections import defaultdict
import json

import acmi_fleet
import schedule_calendar as cal
import schedule_operations as dated
import schedules as store


PREFIX = "ROT:"


INSTANCE_TERMS = """
    id TEXT PRIMARY KEY, rotation TEXT REFERENCES soc_rotation(id),
    service_day TEXT NOT NULL, version INTEGER NOT NULL, plan TEXT NOT NULL CHECK(json_valid(plan)),
    asset TEXT NOT NULL, aircraft TEXT NOT NULL, pilot TEXT,
    status TEXT NOT NULL CHECK(status IN ('active','review','completed','interrupted')),
    updated INTEGER NOT NULL, UNIQUE(rotation,service_day),
    CHECK(rotation IS NOT NULL OR json_type(plan,'$.legacy_source.id') IS 'text')
"""


def migrate(con):
    con.execute(f"CREATE TABLE IF NOT EXISTS soc_rotation_instance({INSTANCE_TERMS})")
    if any(row[1] == "rotation" and row[3] for row in con.execute("PRAGMA table_info(soc_rotation_instance)")):
        # PAC's backup/startup migration holds a write transaction with SQLite's
        # default FK mode. Copy parent rows without renaming existing child references.
        con.execute(f"CREATE TABLE soc_rotation_instance_source({INSTANCE_TERMS})")
        con.execute("INSERT INTO soc_rotation_instance_source SELECT * FROM soc_rotation_instance")
        con.execute("DROP TABLE soc_rotation_instance")
        con.execute("ALTER TABLE soc_rotation_instance_source RENAME TO soc_rotation_instance")
    con.execute("""CREATE INDEX IF NOT EXISTS legacy_rotation_instance_source ON soc_rotation_instance(
        json_extract(plan,'$.legacy_source.id'),service_day) WHERE rotation IS NULL""")
    con.execute("""CREATE TABLE IF NOT EXISTS legacy_rotation_review(
        programme TEXT PRIMARY KEY REFERENCES operational_programme(id),
        revision INTEGER NOT NULL, terms TEXT NOT NULL CHECK(json_valid(terms)),
        actor TEXT NOT NULL, updated REAL NOT NULL)""")
    con.execute("""CREATE UNIQUE INDEX IF NOT EXISTS soc_rotation_live_asset
        ON soc_rotation_instance(asset) WHERE status IN ('active','review')""")
    con.execute("""CREATE TABLE IF NOT EXISTS soc_rotation_execution(
        instance TEXT NOT NULL REFERENCES soc_rotation_instance(id), sector INTEGER NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('waiting','booked','review','completed','interrupted')),
        booking TEXT UNIQUE, report INTEGER UNIQUE, arrived INTEGER, payload INTEGER,
        PRIMARY KEY(instance,sector)) WITHOUT ROWID""")
    con.execute("""CREATE INDEX IF NOT EXISTS soc_rotation_completed_arrival ON soc_rotation_execution(arrived,instance)
        WHERE status='completed'""")
    con.execute("""CREATE TABLE IF NOT EXISTS soc_rotation_automated_execution(
        instance TEXT NOT NULL, sector INTEGER NOT NULL, operation TEXT NOT NULL UNIQUE,
        PRIMARY KEY(instance,sector),
        FOREIGN KEY(instance,sector) REFERENCES soc_rotation_execution(instance,sector)) WITHOUT ROWID""")
    con.execute("""CREATE TABLE IF NOT EXISTS soc_rotation_accounted_sector(
        id TEXT PRIMARY KEY, departure INTEGER NOT NULL) WITHOUT ROWID""")


def status(terms):
    return terms.get("status", "archived" if terms.get("retired") else "planning")


def revision_rows(con, definitions):
    return store._revisions(con, {leg["service"] for terms in definitions for leg in terms["legs"]})


def sector_for(releases, reference, day, con, fleet, resolve):
    service, index = reference["service"], reference["leg"]
    key = day.isoformat()
    revision = store._active(releases.get(service, ()), key)
    if not revision or revision["state"] != "published":
        return None
    terms = revision["terms"]
    if (terms.get("contract_id") or len(terms["legs"]) < index
            or terms.get("start") and key < terms["start"]
            or terms.get("end") and key > terms["end"]
            or any(item["start"] <= key <= item["end"] for item in terms.get("suspensions", ()))):
        return None
    leg = terms["legs"][index - 1]
    release = revision["release"]
    model = cal.model(terms)
    types = release["eligible"][index - 1]
    problem = None
    if resolve:
        types, problem = resolve(con, revision, index, reference["stop"])
    types = [code for code in types if code in fleet and not fleet[code].get("retired")]
    number = terms["numbers"].get("basic" if model == "basic" else str(day.weekday()))
    if number is None:
        return None
    result = dict(service=service, leg=index, rev=revision["rev"], service_day=key, id=f"{service}:{key}:{index}",
                  model=model, namespace=terms["namespace"], number=number, types=types, block=leg["block"],
                  origin=leg["origin"], destination=leg["destination"], route=leg["route"],
                  customer_ref=terms.get("customer_ref"), turn=reference["turn"], stop=reference["stop"],
                  dep=None, arr=None, title=terms["name"], problem=problem)
    if model == "advanced":
        sectors, errors = cal.calendar(terms, release["zones"], release["eligible"], first=day, last=day)
        if errors or len(sectors) < index or con.execute("SELECT 1 FROM soc_cancellation WHERE id=?", (result["id"],)).fetchone():
            return None
        result.update({name: sectors[index-1][name] for name in ("dep", "arr", "dep_local", "arr_local")})
    return result


def occurrence(con, terms, day, fleet, resolve=None, *, releases=None, cache=None):
    if day.weekday() not in terms["weekdays"] or not terms["start"] <= day.isoformat() <= terms["end"]:
        return None, []
    if releases is None:
        releases = revision_rows(con, (terms,))
    if cache is None:
        cache = {}
    chosen = []
    for reference in terms["legs"]:
        service_day = day + cal.DAY * reference["offset"]
        key = reference["service"], reference["leg"], service_day, reference["stop"]
        if key not in cache:
            cache[key] = sector_for(releases, reference, service_day, con, fleet, resolve)
        sector = cache[key]
        if sector is None:
            return None, [f"Sector {len(chosen)+1} has no eligible published service on {service_day}."]
        chosen.append(dict(sector, turn=reference["turn"], stop=reference["stop"]))
    problems = [row["problem"] for row in chosen if row["problem"]]
    common = set.intersection(*(set(row["types"]) for row in chosen))
    if terms.get("aircraft_types"):
        common &= set(terms["aircraft_types"])
    if terms["aircraft"]:
        common &= {terms["aircraft"]}
    if terms["asset"]:
        tail = con.execute("SELECT type FROM airframes WHERE asset_id=?", (terms["asset"],)).fetchone()
        common &= {tail["type"]} if tail and not acmi_fleet.committed(con, terms["asset"]) else set()
    if not common:
        problems.append("No eligible aircraft type across the selected sectors. Check equipment, payload and airport restrictions.")
    customers = {row["customer_ref"] for row in chosen}
    if len(customers) > 1:
        problems.append("Selected services must serve the same customer or all be open to general freight.")
    for before, after in zip(chosen, chosen[1:]):
        if before["destination"] != after["origin"]:
            problems.append(f"Positioning gap {before['destination']} to {after['origin']}.")
    timed, timing_problems = align_times(chosen)
    problems.extend(timing_problems)
    if timed:
        for row in chosen:
            if row["model"] == "basic" and store.today(row["dep"]).isoformat() != row["service_day"]:
                problems.append(f"Basic departure from {row['origin']} falls outside its selected UTC service day.")
    describe_chain(chosen, day, timed=timed)
    models = {row["model"] for row in chosen}
    plan = dict(sectors=chosen, aircraft=sorted(common), asset=terms["asset"], name=terms["name"],
                mode=next(iter(models)) if len(models) == 1 else "mixed", service_day=day.isoformat(),
                block=sum(row["block"] for row in chosen), ground=sum(row["ground"] or 0 for row in chosen),
                routing=[chosen[0]["origin"], *(row["destination"] for row in chosen)])
    return plan, problems


def align_times(sectors):
    """Place flexible sectors around the first timed anchor using the ground minima."""
    anchor = next((i for i, row in enumerate(sectors) if row["dep"] is not None), None)
    if anchor is None:
        return False, []
    problems = []
    for i in range(anchor - 1, -1, -1):
        row, after = sectors[i], sectors[i+1]
        row["arr"] = after["dep"] - after["turn"] * 60
        row["dep"] = row["arr"] - row["block"] * 60
    for before, after in zip(sectors, sectors[1:]):
        earliest = before["arr"] + after["turn"] * 60
        if after["dep"] is None:
            after["dep"], after["arr"] = earliest, earliest + after["block"] * 60
        elif after["dep"] < earliest:
            problems.append(f"Allow {after['turn']} ground minutes before {after['origin']} departure.")
    return True, problems


def describe_chain(sectors, day, *, timed=False):
    """Attach the commercial span to each physical sector."""
    commercial_origin = 0
    for i, row in enumerate(sectors):
        row["ground"] = (None if not i else row["turn"] if not timed else (row["dep"] - sectors[i-1]["arr"]) // 60)
        row["rotation_date"] = day.isoformat()
        row["unload"] = next(after["destination"] for after in sectors[i:] if after["stop"] == "commercial")
        row["technical_origin"] = i > 0 and sectors[i-1]["stop"] == "technical"
        row["itinerary_origin"] = sectors[commercial_origin]["origin"]
        row["load_sector"] = commercial_origin
        if row["stop"] == "commercial":
            commercial_origin = i + 1


def commercial_spans(plan):
    first = 0
    for i, row in enumerate(plan["sectors"]):
        if row["stop"] == "commercial":
            yield plan["sectors"][first:i+1]
            first = i+1



def commercial_reports(con, start, end):
    """Map rotation reports to commercial endpoints, with no market for intermediate legs."""
    return {("OTTO:" + row["operation"] if row["operation"] else row["report"]):
            (row["dep"], row["arr"]) if row["stop"] == "commercial" and row["status"] == "completed" else (None, None)
            for row in con.execute("""SELECT e.report,e.status,a.operation,
                json_extract(i.plan,'$.sectors[' || e.sector || '].itinerary_origin') AS dep,
                json_extract(i.plan,'$.sectors[' || e.sector || '].destination') AS arr,
                json_extract(i.plan,'$.sectors[' || e.sector || '].stop') AS stop
                FROM soc_rotation_execution e JOIN soc_rotation_instance i ON i.id=e.instance
                LEFT JOIN soc_rotation_automated_execution a ON a.instance=e.instance AND a.sector=e.sector
                WHERE e.arrived BETWEEN ? AND ? AND e.report IS NOT NULL""", (start, end))}


def path_payload(route, code, sector_payload):
    """Return the best compatible path's limiting physical sector payload."""
    paths = route.get("rotation_paths") or [route["rotation_path"]]
    return max((min(sector_payload(leg, code) for leg in path)
                for path in paths if all(code in leg["aircraft"] for leg in path)), default=0)


def commercial_completions(con, start, end):
    """One service for each completed span between commercial airports."""
    return con.execute("""SELECT json_extract(i.plan,'$.sectors[' || e.sector || '].itinerary_origin') AS dep,
            json_extract(i.plan,'$.sectors[' || e.sector || '].destination') AS arr,
            COUNT(*) AS flights,MAX(e.arrived) AS last
        FROM soc_rotation_execution e JOIN soc_rotation_instance i ON i.id=e.instance
        WHERE e.status='completed' AND e.arrived BETWEEN ? AND ?
          AND json_extract(i.plan,'$.sectors[' || e.sector || '].stop')='commercial'
          AND NOT EXISTS (SELECT 1 FROM soc_rotation_execution prior WHERE prior.instance=e.instance
                          AND prior.sector>=json_extract(i.plan,'$.sectors[' || e.sector || '].load_sector')
                          AND prior.sector<e.sector AND prior.status!='completed')
        GROUP BY dep,arr HAVING dep!=arr""", (start, end))

def report(con, terms, fleet, resolve=None, *, payload=None):
    start, end = (cal.local_date(terms[key]) for key in ("start", "end"))
    cache, releases = {}, revision_rows(con, (terms,))
    plans, warnings = [], []
    for day in cal.dates(start, end):
        plan, errors = occurrence(con, terms, day, fleet, resolve, releases=releases, cache=cache)
        warnings.extend(f"{day}: {error}" for error in errors)
        if plan and not errors:
            plans.append(plan)
    sectors = [row for plan in plans for row in plan["sectors"]]
    first = plans[0] if plans else {}
    types = sorted({code for plan in plans for code in plan["aircraft"]})
    markets = sorted({(legs[0]["origin"], legs[-1]["destination"]) for plan in plans for legs in commercial_spans(plan)})
    estimates = {}
    for plan in plans:
        for span in commercial_spans(plan):
            for code in plan["aircraft"]:
                key = code, tuple((row["origin"], row["destination"], row["block"]) for row in span)
                if key not in estimates:
                    estimates[key] = min(payload(row, code) for row in span) if payload else fleet[code].get("max_payload_lbs", 0)
    return dict(sectors=sectors, days=len(plans), warnings=warnings, warning_count=len(warnings), eligible=types,
                routing=first.get("routing", []), scheduling_model=first.get("mode"),
                markets=markets, estimated_payload_lbs=max(estimates.values(), default=0),
                metrics=dict(sectors=len(sectors), block=sum(plan["block"] for plan in plans),
                             ground=sum(plan["ground"] for plan in plans),
                             elapsed=sum(plan["block"]+plan["ground"] for plan in plans),
                             operating_days=len(plans), calendar_days=(end-start).days+1,
                             from_utc=start.isoformat(), through_utc=end.isoformat(),
                             block_hours_per_day=round(sum(plan["block"] for plan in plans)/60/((end-start).days+1), 2)))


def definitions(con, first, last):
    return [dict(row, terms=json.loads(row["terms"])) for row in con.execute("""SELECT id,version,terms
        FROM soc_rotation WHERE json_extract(terms,'$.status')='published'
          AND json_extract(terms,'$.start')<=? AND json_extract(terms,'$.end')>=? ORDER BY id""",
        (last.isoformat(), first.isoformat()))]


def opportunities(con, first, last, fleet, resolve=None, *, allocations=False):
    if dated.mode(con)["mode"] != "soc":
        return
    selected = definitions(con, first, last)
    releases = revision_rows(con, (row["terms"] for row in selected))
    cache = {}
    held = {(row["rotation"], row["service_day"]): row for row in con.execute(
        "SELECT * FROM soc_rotation_instance WHERE rotation IS NOT NULL AND service_day BETWEEN ? AND ?", (first.isoformat(), last.isoformat()))}
    live = {}
    if allocations and held:
        live = {row["id"]: dict(asset=row["asset"], aircraft=row["aircraft"], next_sector=row["next_sector"])
                for row in con.execute("""SELECT i.id,i.asset,i.aircraft,MIN(e.sector) AS next_sector
                    FROM soc_rotation_instance i JOIN soc_rotation_execution e ON e.instance=i.id
                    WHERE i.service_day BETWEEN ? AND ? AND i.status='active'
                      AND e.status IN ('waiting','booked')
                      AND NOT EXISTS (SELECT 1 FROM otto_rotation_dispatch j
                          WHERE j.instance=i.id AND j.status='hold')
                    GROUP BY i.id""", (first.isoformat(), last.isoformat()))}
    included = set()
    for item in selected:
        terms = item["terms"]
        for day in cal.dates(max(first, cal.local_date(terms["start"])), min(last, cal.local_date(terms["end"]))):
            identity = f"{item['id']}:{day}"
            instance = held.get((item["id"], day.isoformat()))
            if instance:
                plan = json.loads(instance["plan"])
            else:
                plan, errors = occurrence(con, terms, day, fleet, resolve, releases=releases, cache=cache)
                if not plan or errors:
                    continue
            included.add(identity)
            yield dict(plan, id=identity, rotation=item["id"], version=instance["version"] if instance else item["version"],
                       instance_status=instance["status"] if instance else None, allocation=live.get(identity),
                       published=True)
    if allocations:
        for row in held.values():
            if row["id"] not in included and row["status"] in ("active", "review"):
                yield dict(json.loads(row["plan"]), id=row["id"], rotation=row["rotation"], version=row["version"],
                           instance_status=row["status"], allocation=live.get(row["id"]), published=False)


def instance(con, identity):
    return con.execute("SELECT * FROM soc_rotation_instance WHERE id=?", (identity,)).fetchone()


def asset_problem(con, asset, identity=None):
    row = con.execute("""SELECT id,plan FROM soc_rotation_instance
        WHERE asset=? AND status IN ('active','review')""", (asset,)).fetchone()
    if row and row["id"] != identity:
        return f"Aircraft is assigned to the active rotation {json.loads(row['plan'])['name']}."
    return None


def read_opportunity(con, identity, fleet, resolve=None):
    try:
        rid, value = identity.split(":")
        day = cal.local_date(value)
    except (AttributeError, ValueError):
        raise ValueError("Choose a valid rotation and service date.") from None
    row = instance(con, identity)
    if row and row["rotation"] is not None:
        return dict(json.loads(row["plan"]), id=identity, rotation=rid, version=row["version"], instance_status=row["status"])
    if dated.mode(con)["mode"] != "soc":
        raise ValueError("Operational rotations require the SOC operating mode.")
    found = con.execute("SELECT version,terms FROM soc_rotation WHERE id=?", (rid,)).fetchone()
    if not found or status(terms := json.loads(found["terms"])) != "published":
        raise ValueError("This rotation is no longer published.")
    plan, problems = occurrence(con, terms, day, fleet, resolve)
    if not plan or problems:
        raise ValueError(problems[0] if problems else "This rotation does not operate on that date.")
    return dict(plan, id=identity, rotation=rid, version=found["version"], instance_status=None)


def next_sector(con, plan, now, config, *, pilot=None, bookable=True):
    current = instance(con, plan["id"])
    if current:
        if current["status"] != "active" or current["pilot"] is not None and current["pilot"] != pilot:
            raise ValueError("This rotation is reserved or cannot continue.")
        step = con.execute("""SELECT * FROM soc_rotation_execution
             WHERE instance=? AND status!='completed' ORDER BY sector LIMIT 1""", (plan["id"],)).fetchone()
        if not step or step["status"] != "waiting":
            raise ValueError("This rotation already has an active sector.")
        i = step["sector"]
    else:
        i = 0
    row = plan["sectors"][i]
    ready = 0
    if i:
        ready = con.execute("SELECT arrived FROM soc_rotation_execution WHERE instance=? AND sector=?",
                            (plan["id"], i-1)).fetchone()[0] + row["turn"] * 60
    if bookable and ready > now:
        raise ValueError("This aircraft is still in its minimum ground stop.")
    if row["dep"] is not None:
        expiry = row["dep"] + config.late_hours * 3600
        if ready >= expiry or now >= expiry or bookable and row["dep"] > config.booking_limit(now):
            raise ValueError("This sector is outside its timed booking window.")
    elif (not current and store.today(now).isoformat() != plan["service_day"]):
        raise ValueError("This Basic rotation is available on its UTC operating date.")
    return i, row


def reserve(con, plan, step, asset, aircraft, pilot, booking, now, *, whole=False):
    identity = plan["id"]
    current = instance(con, identity)
    if asset is None or aircraft not in plan["aircraft"] or plan["asset"] not in (None, asset):
        raise ValueError("Choose an eligible aircraft for this rotation.")
    if problem := asset_problem(con, asset, identity):
        raise ValueError(problem)
    if current:
        if (current["asset"], current["aircraft"]) != (asset, aircraft):
            raise ValueError("Continue with the airframe assigned to this rotation.")
        if current["status"] != "active" or current["pilot"] not in (None, pilot):
            raise ValueError("This rotation is already reserved or cannot continue.")
        previous = con.execute("""SELECT status,arrived FROM soc_rotation_execution
              WHERE instance=? AND sector=?""", (identity, step-1)).fetchone() if step else None
        if step and (not previous or previous["status"] != "completed" or
                     previous["arrived"] + plan["sectors"][step]["turn"]*60 > now):
            raise ValueError("Complete the previous sector and its ground stop before making this reservation.")
    elif step != 0:
        raise ValueError("Start with the first sector of this rotation.")
    if not current:
        con.execute("INSERT INTO soc_rotation_instance VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (identity, plan.get("rotation"), plan["service_day"], plan["version"], store.encode(plan),
                     asset, aircraft, pilot if whole else None, "active", now))
        con.executemany("INSERT INTO soc_rotation_execution(instance,sector,status) VALUES(?,?,'waiting')",
                        ((identity, i) for i in range(len(plan["sectors"]))))
    if not con.execute("""UPDATE soc_rotation_execution SET booking=?,status='booked'
                WHERE instance=? AND sector=? AND status='waiting'""", (booking, identity, step)).rowcount:
        raise ValueError("This rotation sector already has a reservation.")


def aboard_key(identity):
    return PREFIX + identity


def interrupt(con, identity, now):
    con.execute("UPDATE soc_rotation_instance SET status='interrupted',updated=? WHERE id=? AND status IN ('active','review')",
                (now, identity))
    con.execute("UPDATE soc_rotation_execution SET status='interrupted' WHERE instance=? AND status IN ('waiting','booked','review')",
                (identity,))
    owner = aboard_key(identity)
    con.execute("""INSERT OR IGNORE INTO cargo_movements
        (shipment_id,event_key,event_type,event_time,from_station,to_station,status,details)
        SELECT id,? || ':' || id,'ROTATION_OFFLOADED',?,current_station,current_station,'HELD_AT_STATION',?
        FROM cargo_shipments WHERE reserved_booking_key=?""",
        (owner, now, store.encode({"soc_rotation": identity}), owner))
    con.execute("""UPDATE cargo_shipments SET status='HELD_AT_STATION',reserved_booking_key=NULL,
        reserved_previous_status=NULL,updated_at=? WHERE reserved_booking_key=?""", (now, owner))


def settle(con, identity, step, report, outcome, now, *, payload=0, automated_operation=None):
    """Apply a physical sector outcome in the filing or adjudication transaction."""
    current = instance(con, identity)
    row = con.execute("SELECT status,report FROM soc_rotation_execution WHERE instance=? AND sector=?",
                      (identity, step)).fetchone()
    if not current or not row or row["status"] not in ("booked", "review") or row["report"] not in (None, report):
        return
    if automated_operation:
        con.execute("INSERT INTO soc_rotation_automated_execution VALUES(?,?,?)", (identity, step, automated_operation))
    con.execute("UPDATE soc_rotation_execution SET status=?,report=?,arrived=COALESCE(arrived,?),payload=? WHERE instance=? AND sector=?",
                (outcome, report, now, payload, identity, step))
    if outcome == "interrupted":
        interrupt(con, identity, now)
        return
    complete = step == len(json.loads(current["plan"])["sectors"]) - 1
    state = "review" if outcome == "review" else "completed" if complete else "active"
    con.execute("UPDATE soc_rotation_instance SET status=?,updated=? WHERE id=?", (state, now, identity))


def review(con, report, accepted, now):
    row = con.execute("SELECT * FROM soc_rotation_execution WHERE report=?", (report,)).fetchone()
    if row and not accepted and row["status"] == "completed":
        interrupt(con, row["instance"], now)
    if row and row["status"] == "review":
        settle(con, row["instance"], row["sector"], report, "completed" if accepted else "interrupted",
               now, payload=row["payload"])


def check_publication(con, identity, terms, fleet, resolve):
    first, last = (cal.local_date(terms[key]) for key in ("start", "end"))
    for other in definitions(con, first, last):
        if other["id"] == identity:
            continue
        saved = other["terms"]
        same_asset = terms["asset"] and terms["asset"] == saved["asset"]
        same_routing = [(r["service"], r["leg"], r["offset"]) for r in terms["legs"]] == [
            (r["service"], r["leg"], r["offset"]) for r in saved["legs"]]
        if not same_asset and (not same_routing or terms["asset"] and saved["asset"]):
            continue
        releases = revision_rows(con, (terms, saved))
        cache = {}
        for day in cal.dates(first, last):
            plan, problems = occurrence(con, terms, day, fleet, resolve, releases=releases, cache=cache)
            if not plan or problems:
                continue
            for other_day in (day-cal.DAY, day, day+cal.DAY) if same_asset else (day,):
                candidate, errors = occurrence(con, saved, other_day, fleet, resolve, releases=releases, cache=cache)
                if not candidate or errors:
                    continue
                if same_routing and other_day == day:
                    raise ValueError(f"{saved['name']} already offers the same sectors on {day}.")
                a, b = plan["sectors"], candidate["sectors"]
                if same_asset and (a[0]["dep"] is None or b[0]["dep"] is None
                                   or a[0]["dep"] < b[-1]["arr"] and b[0]["dep"] < a[-1]["arr"]):
                    raise ValueError(f"The assigned airframe overlaps {saved['name']} on {day}.")


def covering(con, service, leg, service_day, fleet, resolve=None):
    """Find valid occurrences that account for this schedule sector's lift."""
    day = cal.local_date(service_day)
    first, last = day - 7*cal.DAY, day + 2*cal.DAY
    if dated.mode(con)["mode"] != "soc":
        return False
    candidates = con.execute("""SELECT id,terms FROM soc_rotation p
        WHERE json_extract(p.terms,'$.status')='published'
          AND json_extract(p.terms,'$.start')<=? AND json_extract(p.terms,'$.end')>=?
          AND EXISTS (SELECT 1 FROM json_each(p.terms,'$.legs') l
              WHERE json_extract(l.value,'$.service')=? AND json_extract(l.value,'$.leg')=?)""",
        (last.isoformat(), first.isoformat(), service, leg))
    for item in candidates:
        terms = json.loads(item["terms"])
        for offset in {r["offset"] for r in terms["legs"] if (r["service"], r["leg"]) == (service, leg)}:
            anchor = day - offset*cal.DAY
            plan, problems = occurrence(con, terms, anchor, fleet, resolve)
            if plan and not problems:
                return True
    return con.execute("""SELECT 1 FROM soc_rotation_instance i,json_each(i.plan,'$.sectors') s
        WHERE i.service_day BETWEEN ? AND ? AND json_extract(s.value,'$.id')=? LIMIT 1""",
        (first.isoformat(), last.isoformat(), f"{service}:{service_day}:{leg}")).fetchone() is not None


def projection(con, routes, now, fleet, airports, distance, resolve=None, *, days=14, airport_allowed=None):
    """Commercial edges plus service opportunities, distinct from actual fleet movements."""
    first = store.today(now)
    last = first + (days-1)*cal.DAY
    today, through = first.isoformat(), last.isoformat()
    # Offset legs can cover today's schedule even when the rotation started earlier.
    plans = [plan for plan in opportunities(con, first - 7*cal.DAY, last, fleet, resolve, allocations=True)
             if any(today <= row["service_day"] <= through for row in plan["sectors"])]
    if not plans:
        return routes
    consumed = {r["id"] for p in plans for r in p["sectors"]}
    used = {(r["service"], r["leg"]) for p in plans for r in p["sectors"]}
    retained = []
    for route in routes:
        ref = route.get("soc_ref")
        if not ref or ref not in used:
            retained.append(route)
            continue
        service, leg = ref
        if route.get("soc_basic"):
            available = f"{service}:{today}:{leg}" not in consumed
        else:
            available = any(row["id"] not in consumed for row in con.execute("""SELECT s.id
                FROM soc_sector s WHERE s.service=? AND s.leg=? AND s.service_day BETWEEN ? AND ?
                AND s.state='planned' AND """ + dated.current_advanced_clause(), (service, leg, today, through)))
        if available:
            retained.append(route)
    source = {route["soc_ref"]: route for route in routes if route.get("soc_ref")}
    markets = defaultdict(list)

    def commitment(span, plan):
        allocation = plan["allocation"]
        if (allocation and span[0]["service_day"] == today and span[0]["load_sector"] >= allocation["next_sector"]):
            return allocation
        return None

    for plan in plans:
        for span in commercial_spans(plan):
            a, b = span[0]["origin"], span[-1]["destination"]
            if a == b or not today <= span[0]["service_day"] <= through:
                continue
            if airport_allowed and any(not airport_allowed(sector[key]) for sector in span
                                       for key in ("origin", "destination")):
                continue
            if plan["published"]:
                markets[a, b, span[0]["customer_ref"]].append((span, plan))
            elif allocation := commitment(span, plan):
                markets[a, b, span[0]["customer_ref"]].append((span, dict(plan, aircraft=[allocation["aircraft"]])))
    def physical_path(span, types):
        results = []
        for index, row in enumerate(span):
            origin, dest = airports[row["origin"]], airports[row["destination"]]
            results.append(dict(source.get((row["service"], row["leg"]), {}), origin=origin, destination=dest,
                                id=row["route"] or f"SOC-LANE:{row['service']}:{row['leg']}",
                                aircraft=types, target_block_min=row["block"],
                                ground_before_min=(row["ground"] or row["turn"]) if index else 0,
                                distance_nm=round(distance(origin["lat"], origin["lon"], dest["lat"], dest["lon"]))))
        return results

    for (a, b, customer), choices in markets.items():
        span, plan = min(choices, key=lambda pair: (len(pair[0]), pair[1]["id"]))
        physical = physical_path(span, plan["aircraft"])
        variants = {}
        for legs, candidate in choices:
            signature = tuple((leg["service"], leg["leg"], leg["rev"]) for leg in legs), tuple(candidate["aircraft"])
            if signature not in variants:
                variants[signature] = physical_path(legs, candidate["aircraft"])
        opportunities_data = []
        for legs, candidate in choices:
            allocation = commitment(legs, candidate)
            asset = allocation["asset"] if allocation else candidate.get("asset")
            assigned = allocation["aircraft"] if allocation else candidate["aircraft"][0] if asset else None
            opportunities_data.append(dict(id=candidate["id"], day=legs[0]["service_day"], mode=candidate["mode"],
                types=candidate["aircraft"], assigned=assigned, asset=asset,
                path=[r["destination"] for r in legs], sectors=[r["id"] for r in legs],
                departure=legs[0]["dep"], allocation_state=candidate["instance_status"], published=candidate["published"]))
        commitments = {}
        for legs, candidate in choices:
            if allocation := commitment(legs, candidate):
                code = allocation["aircraft"]
                commitments[allocation["asset"]] = dict(aircraft=code, instance=candidate["id"],
                                                        sectors=physical_path(legs, [code]))
        first_leg = physical[0]
        aircraft = sorted({code for choice in opportunities_data for code in choice["types"]})
        retained.append(dict(first_leg, id=f"ROT-LANE:{a}:{b}:{customer or ''}", category="Scheduled",
                             origin=airports[a], destination=airports[b], customer_ref=customer, aircraft=aircraft,
                             target_block_min=sum(r["target_block_min"] for r in physical),
                             distance_nm=sum(r["distance_nm"] for r in physical), rotation_path=physical,
                             rotation_paths=list(variants.values()),
                             rotation_opportunities=opportunities_data,
                             rotation_daily_available=any(p["published"] and p["mode"] == "basic" and legs[0]["service_day"] == today
                                                          for legs, p in choices),
                             rotation_commitments=commitments,
                             rotation_frequency=len({p["id"] for _, p in choices if p["published"] and p["mode"] != "basic"}) / days))
    return retained


def sector_current(con, row):
    """A frozen instance must still point at the same published source revision."""
    revision = con.execute("""SELECT rev,state FROM soc_revision WHERE service=? AND effective<=?
         ORDER BY rev DESC LIMIT 1""", (row["service"], row["service_day"])).fetchone()
    if not revision or revision["rev"] != row["rev"] or revision["state"] != "published":
        raise ValueError("The underlying SOC service changed. Ask Staff to review this rotation.")
    if row["model"] != "advanced":
        return None
    source = con.execute(dated.SELECT + f""" WHERE s.id=? AND s.state='planned'
        AND NOT EXISTS(SELECT 1 FROM soc_cancellation c WHERE c.id=s.id)
        AND NOT EXISTS(SELECT 1 FROM bookings b WHERE {dated.BOOKED_SECTOR}=s.id)
        AND NOT EXISTS(SELECT 1 FROM otto_flights WHERE source_id=s.id AND {dated.SOC_HELD})
        AND NOT EXISTS(SELECT 1 FROM pireps p WHERE p.mission_id=? || s.id AND COALESCE(p.demo,0)=0)""",
        (row["id"], dated.PREFIX)).fetchone()
    if not source or (source["rev"], source["dep"], source["arr"]) != (row["rev"], row["dep"], row["arr"]):
        raise ValueError("The dated source sector is unavailable or has an existing allocation.")
    return source


def cancel_sector(con, identity, step, booking, now):
    if not con.execute("""UPDATE soc_rotation_execution SET status='waiting',booking=NULL
        WHERE instance=? AND sector=? AND booking=? AND status='booked'""", (identity, step, booking)).rowcount:
        return
    if step == 0:
        con.execute("DELETE FROM soc_rotation_execution WHERE instance=? AND report IS NULL", (identity,))
        con.execute("DELETE FROM soc_rotation_instance WHERE id=?", (identity,))
    else:
        con.execute("UPDATE soc_rotation_instance SET updated=? WHERE id=?", (now, identity))


def report_outcome(booking, report, planned):
    if report.get("demo") or report.get("arr") != planned or report.get("status") not in ("Delivered", "Delivered late"):
        return "interrupted"
    review = report.get("review_status", "Accepted")
    return "review" if review == "Pending" else "completed" if review == "Accepted" else "interrupted"


def pilot_holds(con, row, pilot):
    if row["pilot"] is not None:
        return row["pilot"] == pilot
    last = con.execute("""SELECT p.pilot_id FROM soc_rotation_execution e JOIN pireps p ON p.id=e.report
        WHERE e.instance=? ORDER BY e.sector DESC LIMIT 1""", (row["id"],)).fetchone()
    return bool(last and last[0] == pilot)


def expire_waiting(con, now, config, idle_seconds):
    """Free a tail after a missed connection or an abandoned on-demand duty."""
    def expired():
        rows = con.execute("""SELECT i.id,i.updated,i.plan,MIN(e.sector) AS next
            FROM soc_rotation_instance i JOIN soc_rotation_execution e ON e.instance=i.id
            WHERE i.status='active' AND e.status='waiting' AND (i.pilot IS NULL OR i.pilot NOT LIKE 'OTTO:%') AND NOT EXISTS (
                SELECT 1 FROM soc_rotation_execution b WHERE b.instance=i.id AND b.status='booked')
            GROUP BY i.id""")
        for row in rows:
            sector = json.loads(row["plan"])["sectors"][row["next"]]
            expires = (sector["dep"] + config.late_hours*3600 if sector["dep"] is not None
                       else row["updated"] + idle_seconds)
            if expires <= now:
                yield row["id"]

    if not con.in_transaction:
        if next(expired(), None) is None:
            return
        con.execute("BEGIN IMMEDIATE")
    for identity in list(expired()):
        interrupt(con, identity, now)
