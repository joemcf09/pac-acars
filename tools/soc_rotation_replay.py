"""Publish the DC-04 replay roster as real SOC rotation definitions."""

from collections import defaultdict
from dataclasses import replace
import json

import cargo_network
import schedule_calendar as cal
import schedule_rotations as rotations
import schedules

EXTRA = (("PAC7009", "B77F", [2], "13:30"), ("PAC1470", "B77F", [2], "22:30"))


def with_shared_sector(schedule):
    """Add Los Angeles using the very same published departure to Anchorage."""
    technical = defaultdict(list)
    for rows in schedule.values():
        for row in rows:
            if row.tail == "CALTECH":
                technical[row.rotation].append(row)
    for legs in technical.values():
        legs.sort(key=lambda row: row.time)
        if len(legs) != 4:
            continue
        start, _, _, back = legs
        for i, (source, seconds) in enumerate(((start, 0), (start, 13*3600), (start, 22*3600), (back, 0))):
            route = (start.route, "PAC7009", "PAC1470", back.route)[i]
            row = replace(source, time=source.time+seconds, route=route, tail="CALTECHL",
                          rotation=start.rotation.replace("CALTECH", "CALTECHL"),
                          activity=("technical_start", "technical_continue", "commercial", "positioning")[i])
            schedule[row.time].append(row)
    for when, rows in schedule.items():
        schedule[when] = [row for row in rows if row.route not in ("PAC7009", "PAC1470") or row.tail == "CALTECHL"]


def publish(con, app, roster, now):
    types = app.schedule_fleet()
    resolve = app.rotation_equipment(types)
    dated, basic = {}, {}
    for row in con.execute("""SELECT s.id,s.service,s.leg,s.service_day,s.dep,s.types,
        json_extract(r.terms,'$.legs[0].route') AS route FROM soc_sector s
        JOIN soc_revision r ON r.service=s.service AND r.rev=s.rev"""):
        for code in json.loads(row["types"]):
            dated[row["route"], code, row["dep"]] = row
    for row in con.execute("""SELECT service,terms,release FROM soc_revision
        WHERE json_extract(terms,'$.scheduling_model')='basic' AND state='published'"""):
        terms, release = json.loads(row["terms"]), json.loads(row["release"])
        for code in release["eligible"][0]:
            basic[terms["legs"][0]["route"], code] = row["service"]

    duties = defaultdict(list)
    for legs in roster.values():
        for leg in legs:
            if not leg.customer:
                duties[leg.rotation].append(leg)
    patterns = defaultdict(list)
    for name, legs in duties.items():
        legs.sort(key=lambda row: row.time)
        if len(legs) < 2:
            continue
        day = schedules.today(legs[0].time)
        refs = []
        for i, leg in enumerate(legs):
            source = dated.get((leg.route, leg.code, leg.time))
            if not source and (leg.route, leg.code) not in basic:
                break
            ref = source["service"] if source else basic[leg.route, leg.code]
            offset = (schedules.today(leg.time)-day).days
            refs.append((ref, offset, "technical" if leg.activity == "technical_start" else "commercial",
                         0 if not i else 90 if legs[i-1].activity == "technical_start" else 20))
        if len(refs) == len(legs):
            patterns[tuple(refs), legs[0].code].append((day, name, legs))

    bindings, records = {}, []
    for sequence, ((refs, code), rows) in enumerate(patterns.items(), 1):
        first, last = min(row[0] for row in rows), max(row[0] for row in rows)
        weekday = sorted({row[0].weekday() for row in rows})
        for start in cal.dates(first, last):
            if (start-first).days % cal.ROTATION_DAYS:
                continue
            end = min(last, start+(cal.ROTATION_DAYS-1)*cal.DAY)
            name = rows[0][2][0].route + " " + rows[0][2][-1].route + " replay"
            terms = schedules.rotation_terms(con, dict(name=name, start=start.isoformat(), end=end.isoformat(),
                weekdays=weekday, aircraft=code, tail="", legs=[
                    dict(service=service, leg=1, offset=offset, stop=stop, turn=turn)
                    for service, offset, stop, turn in refs]), types, operational=True)
            validation = rotations.report(con, terms, types, resolve)
            # The fixed replay can include thin or irregular one-off duties.
            # Publish only validated recurring operations and retain the originals.
            if not validation["days"] or validation["warnings"]:
                continue
            identity = f"replay-{sequence:04d}-{start.isoformat()}"
            terms["status"] = "published"
            con.execute("INSERT INTO soc_rotation VALUES(?,1,?,'CAL',?)", (identity, schedules.encode(terms), now))
            schedules.audit(con, None, "CAL", now, "rotation_publish", dict(id=identity, version=1))
            records.append(dict(id=identity, markets=validation["markets"], occurrences=validation["days"]))
            for day, name, legs in rows:
                if not start <= day <= end:
                    continue
                plan = rotations.read_opportunity(con, f"{identity}:{day}", types, resolve)
                bindings[name] = plan
    schedules.changed(con)
    assert any(("VHHH", "KCVG") in row["markets"] for row in records)
    assert any(("VHHH", "KLAX") in row["markets"] for row in records)
    return bindings, records


def mission(route, plan, step):
    sector = plan["sectors"][step]
    return dict(route, direct_cargo=True, soc_rotation=dict(id=plan["id"], index=step, stop=sector["stop"],
        unload=sector["unload"], itinerary_origin=sector["itinerary_origin"], load_sector=sector["load_sector"],
        technical_origin=sector["technical_origin"]))


def cargo(con, app, route, code, room, now, network):
    options = cargo_network.transfer_options(con, route["origin"]["icao"], route["destination"]["icao"], network,
                                             now=now, mission=route, release_fields=True)
    selected = (options if route["soc_rotation"]["technical_origin"] else
                app.automatic_cargo(con, route, code, room=room, now=now, eligible=options))
    return selected, sum(item["gross_weight_lbs"] for item in options)
