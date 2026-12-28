"""Verify Network Health against an isolated SOC catalogue and optional PAC replay."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import platform
import shutil
import sqlite3
from statistics import median
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch

from test_soc_03b import schedule_api
from test_soc_operations import setup
from test_staff_schedules import URL, json_ok

ROOT = Path(__file__).resolve().parents[1]
AUDIT = URL + "/network-health"


def basic(number, origin, destination, code="B738F", **changes):
    return dict(dict(scheduling_model="basic", category="Scheduled", namespace="NET",
                     numbers={"basic": number}, aircraft_assignment="restricted",
                     legs=[dict(origin=origin, destination=destination, block=90, types=[code])]), **changes)


def advanced(number, start, *legs, **changes):
    return dict(dict(namespace="NET", category="Scheduled", aircraft_assignment="restricted", basis="utc",
                     validity="seasonal", start=start.isoformat(), end=(start + timedelta(days=8)).isoformat(),
                     numbers={str(start.weekday()): number},
                     legs=[dict(origin=origin, destination=destination, block=95, types=[code],
                                departure=departure, offset=offset) for origin, destination, code, departure, offset in legs]),
                **changes)


def publish(write, terms, when):
    items = [write("/drafts", {"terms": doc}, 201) for doc in terms]
    payload = dict(selection=items, effective=when, reason="Isolated network health fixture")
    preview = write("/publication-preview", payload)
    assert preview["token"], preview["errors"]
    write("/publish", dict(payload, token=preview["token"]))
    return items


def network_fixture(app, owner):
    write = schedule_api(app, owner)
    today = datetime.now(timezone.utc).date()
    first = today + timedelta(days=1)
    definitions = [
        basic(88001, "KCVG", "KORD", "B744F"),
        basic(88002, "KORD", "KCVG"),
        basic(88003, "KCVG", "KORD", "B744F"),
        basic(88004, "KATL", "KCVG"),
        basic(88005, "KSEA", "KPDX"),
        basic(88006, "KPDX", "KSEA"),
        advanced(88007, first, ("KORD", "KMIA", "B738F", "21:30", 0), ("KMIA", "KTPA", "B738F", "01:30", 1)),
    ]
    rows = publish(write, definitions, today.isoformat())
    return definitions, rows, write, first


def capture_snapshot(app):
    tables = ("soc_service", "soc_revision", "soc_sector", "soc_cancellation", "soc_audit", "soc_import_source",
              "soc_draft_generation", "soc_rotation", "soc_generation", "soc_command", "soc_operating_mode",
              "bookings", "pireps", "airframes", "otto_flights", "acmi_aircraft_commitments")
    with closing(app.db()) as con:
        return {table: [tuple(row) for row in con.execute(f"SELECT * FROM {table}")] for table in tables}


def exercise(app):
    import company
    import staff_capabilities

    owner, pilot, viewer, observer, _ = setup(app)
    definitions, entries, write, start = network_fixture(app, owner)
    today = (start - timedelta(days=1)).isoformat()
    day, future = start.isoformat(), (start + timedelta(days=1)).isoformat()

    def get(client=owner, **filters):
        return json_ok(client.get(AUDIT, query_string={"start": day, "days": 1} | filters))

    assert owner.get(AUDIT, query_string={"days": 32}).status_code == 400
    assert owner.get(AUDIT, query_string={"type": "UNKNOWN"}).status_code == 400
    assert app.app.test_client().get(AUDIT).status_code == 401
    assert pilot.get(AUDIT).status_code == observer.get(AUDIT).status_code == 403
    assert company.capability_for(AUDIT, "GET") == staff_capabilities.SCHEDULE_VIEW
    with closing(app.db()) as con, con:
        company.assign(con, "PAC0003", "scheduler")

    before = capture_snapshot(app)
    result = get()
    assert result["scope"] == "published"
    assert result["summary"] == dict(airports=7, connections=7, services=7, scheduled_sectors=8, both=5,
        no_entry=1, no_exit=1, limited=7, aircraft_exceptions=3, aircraft_type_pairs=3,
        isolated_components=1, directional_isolation=2), result
    assert result["isolated_components"] == [["KPDX", "KSEA"]]
    exceptions = {row["airport"]: row for row in result["exceptions"]}
    assert exceptions["KORD"]["types"] == ["B744F"]
    assert exceptions["KORD"]["inbound"] == 1  # Two flight numbers, one inbound connection.
    assert exceptions["KCVG"]["types"] == ["B738F"]
    assert "no_entry" in exceptions["KATL"]["advisories"]
    assert "no_exit" in exceptions["KTPA"]["advisories"]
    assert "directional_isolation" in exceptions["KMIA"]["advisories"]
    assert "directional_isolation" not in exceptions["KATL"]["advisories"]
    assert get(viewer) == result
    assert capture_snapshot(app) == before

    basic_only = get(scheduling_model="basic")["summary"]
    dated = get(scheduling_model="advanced")
    assert basic_only["connections"] == 5
    assert dated["summary"]["connections"] == dated["summary"]["scheduled_sectors"] == 2
    assert {row["airport"] for row in dated["exceptions"]} == {"KORD", "KMIA", "KTPA"}
    assert get(scheduling_model="advanced", start=future)["summary"]["connections"] == 0
    assert get(scheduling_model="advanced", days=8)["summary"]["scheduled_sectors"] == 4
    assert get(scheduling_model="advanced", start=(start + timedelta(days=14)).isoformat())["summary"]["connections"] == 0
    assert get(type="B744F", division="PAC Heavy")["summary"]["connections"] == 1
    assert get(division="PAC Feeder")["summary"]["connections"] == 6
    assert get(type="B744F", division="PAC Feeder")["summary"]["connections"] == 0

    # Overlay an existing release with a future suspension at the right boundary.
    # A second draft is new. A third is incomplete and leaves its release visible.
    def choice(row):
        current = json_ok(owner.get(URL + "/service/" + row["id"]))
        return dict(id=current["id"], version=current["version"])

    write("/edits", dict(selection=[choice(entries[5])], terms=dict(definitions[5], start=future,
                                                            suspensions=[dict(start=future, end=future)])))
    write("/edits", dict(selection=[choice(entries[1])], terms=dict(definitions[1], numbers={})))
    write("/drafts", dict(terms=basic(88030, "KMIA", "KCVG")), 201)
    assert get()["summary"] == result["summary"]
    proposal = get(scope="proposed")
    assert proposal["omitted_drafts"] == 1 and proposal["summary"]["connections"] == 8
    assert get(start=future, scope="published")["summary"]["connections"] == 5
    assert get(start=future, scope="proposed")["summary"]["connections"] == 5
    assert get(days=2, scope="proposed")["summary"]["connections"] == 8
    assert "no_entry" in next(r["advisories"] for r in get(start=future, scope="proposed")["exceptions"] if r["airport"] == "KSEA")

    # Protect independent commercial planning and use the same Staff permissions.
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO acmi_customers(id,code,name) VALUES('net','NET','Audit customer')")
        con.execute("""INSERT INTO acmi_contracts(id,customer_id,name,starts_at,ends_at,base)
                    VALUES('registered','net','Audit contract',100,200,'KCVG')""")
    write("/drafts", dict(terms=basic(88033, "KDEN", "KMEM", contract_id="registered", customer_ref="acmi:net")), 201)
    assert get(scope="proposed") == proposal
    assert get(viewer, scope="proposed") == proposal

    # Both a dated skip and the cancellation ledger remove occurrences; the
    # second sector's service anchor stays the same even with an overnight offset.
    with closing(app.db()) as con, con:
        sector = con.execute("SELECT * FROM soc_sector WHERE service=? AND service_day=? AND leg=2",
                             (entries[-1]["id"], day)).fetchone()
        import schedule_operations
        schedule_operations.record_cancellation(con, dict(sector, pilot_id=None), sector["dep"])
    assert get(scheduling_model="advanced")["summary"]["connections"] == 1
    skipped = advanced(88031, start, ("KLAX", "KPHX", "B738F", "08:00", 0),
                       exceptions=[dict(date=day, action="skip")])
    publish(write, [skipped], today)
    assert get(scheduling_model="advanced")["summary"]["connections"] == 1
    assert get(start=(start + timedelta(days=7)).isoformat(), scheduling_model="advanced")["summary"]["connections"] == 3

    seasonal = basic(88032, "KATL", "KMEM", start=future, end=future)
    release, = publish(write, [seasonal], today)
    assert get()["summary"]["connections"] == 6
    assert get(start=future)["summary"]["connections"] == 6
    assert get(start=(start + timedelta(days=2)).isoformat())["summary"]["connections"] == 5
    write("/edits", dict(selection=[choice(release)], terms=dict(seasonal, notes="Retained draft")))
    retire = dict(selection=[choice(release)],
                  effective=future, reason="Inactive fixture", action="retire")
    preview = write("/withdrawal-preview", retire)
    assert preview["token"], preview["errors"]
    write("/withdraw", dict(retire, token=preview["token"]))
    assert get(start=future)["summary"]["connections"] == 5
    assert get(start=future, scope="proposed")["summary"]["connections"] == 5
    with patch.dict(app.FLEET["B744F"], retired=True):
        assert owner.get(AUDIT, query_string={"type": "B744F"}).status_code == 400
        assert get()["summary"]["connections"] == 5

    # Exercise a topology larger than Python's recursion limit.
    import schedule_network_health
    linked = {(origin, destination): {"B744F"} for origin in "ABC" for destination in "ABC" if origin != destination}
    assert schedule_network_health._report(linked, [], 6)["exceptions"] == []
    linked.update({edge: {"B744F"} for edge in [("C", "D"), ("D", "E"), ("E", "D"), ("F", "C")]})
    report = schedule_network_health._report(linked, [], 10)
    assert {r["airport"] for r in report["exceptions"] if "directional_isolation" in r["advisories"]} == {"D", "E"}
    report = schedule_network_health._report({(f"P{i:04}", f"P{i+1:04}"): {"B738F"} for i in range(1500)}, [], 1500)
    assert report["summary"]["airports"] == 1501
    assert report["summary"]["directional_isolation"] == 1500
    print("ok Network Health: directed paths, duplicate frequencies, multi-sector, isolated networks, type eligibility, draft overlays, validity, cancellations, retirement and Staff access")


def catalogue(app, output):
    owner, *_ = setup(app)
    write = schedule_api(app, owner)
    plan = write("/legacy-migration", dict(action="preview"))
    assert plan["total"] == len(app.ROUTES) == 1078
    prepared = write("/legacy-migration", dict(action="apply", token=plan["token"]))
    assert prepared["count"] == plan["total"], plan["counts"]
    reason = "Isolated Network Health catalogue replay"
    review = write("/legacy-migration", dict(action="validate_publication", reason=reason))
    assert review["count"] == plan["total"] and review["token"], review
    write("/legacy-migration", dict(action="publish_all", token=review["token"], reason=reason, confirmed=True))
    prior = capture_snapshot(app)
    timing = []
    for _ in range(12):
        tick = perf_counter()
        report = json_ok(owner.get(AUDIT))
        timing.append(round((perf_counter() - tick) * 1000, 2))
    assert report["scope"] == "published" and capture_snapshot(app) == prior
    assert report["summary"]["services"] == 1078, report["summary"]
    for scope in ("published", "proposed"):
        duration = []
        for _ in range(12):
            tick = perf_counter()
            compared = json_ok(owner.get(AUDIT, query_string={"scope": scope, "days": 31}))
            duration.append(round((perf_counter() - tick) * 1000, 2))
        assert compared["summary"] == report["summary"]
        report.setdefault("benchmarks_ms", {})[scope + "_31_days"] = duration
    report["benchmarks_ms"]["published_7_days"] = timing
    report["runtime"] = dict(python=platform.python_version(), sqlite=sqlite3.sqlite_version, machine=platform.machine())
    report["catalogue_routes"] = len(app.ROUTES)
    report["filtered"] = {value: json_ok(owner.get(AUDIT, query_string={key: value})) for key, value in (
        ("type", "B738F"), ("type", "B744F"), ("division", "PAC Heritage"))}
    Path(output).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(f"ok {report['summary']['connections']} connections across {report['summary']['airports']} airports, median {median(timing):.2f} ms")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc-network-health-") as folder:
        os.environ["PAC_DATA_DIR"] = folder
        shutil.copy2(ROOT / "data/runways.json", folder)
        import app
        if len(sys.argv) == 3 and sys.argv[1] == "--catalogue":
            catalogue(app, sys.argv[2])
        else:
            exercise(app)
