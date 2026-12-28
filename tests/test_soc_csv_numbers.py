"""Review, publish and race CSV imports with real PAC number rules."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile
from threading import Barrier

from test_acmi_schema import draft as commercial_draft
from test_soc_operations import setup
from test_staff_schedules import URL, json_ok


def definition(app, namespace, number, *, name, origin="KCVG", destination="KCLT", start="", end=None, weekdays=None):
    leg = dict(origin=origin, destination=destination, block=540 if "EDDK" in (origin, destination) else 180,
               types=["B763F"])
    terms = dict(namespace=namespace, name=name, start=start, end=end, legs=[leg])
    if weekdays is None:
        terms.update(scheduling_model="basic", numbers={"basic": number})
    else:
        leg["departure"] = "12:00"
        terms.update(basis="utc", validity="seasonal" if end else "indefinite", numbers=weekdays)
    return app.schedule_calendar.definition(terms, app.AIRPORTS, app.ROUTES, app.FLEET, set())


def abx_fixture(app):
    """Representative synthetic converter batch, using the PAC221 mission collision."""
    import schedule_csv

    start = (datetime.now(timezone.utc).date() + timedelta(days=1)).isoformat()
    lanes = [(221, "EDDK", "KCVG"), (223, "KCVG", "KSEA"), (226, "KCVG", "EDDK")]
    lanes += [(number, origin, dest) for number, (origin, dest) in enumerate([
        ("KCVG", "KLAX"), ("KLAX", "KCVG"), ("KCVG", "KONT"), ("KONT", "KCVG"),
        ("KILN", "KMIA"), ("KMIA", "KILN"), ("KCVG", "KMIA"), ("KMIA", "KCVG"),
        ("KCVG", "KPHX"), ("KPHX", "KCVG"), ("KCVG", "KPDX"), ("KPDX", "KCVG"),
        ("KCVG", "KDEN"), ("KDEN", "KCVG"), ("KCVG", "KJFK"), ("KJFK", "KCVG"),
        ("KDFW", "KCVG"), ("KCVG", "KDFW"), ("KCVG", "KSFO"), ("KSFO", "KCVG"),
        ("KSEA", "KILN"), ("KILN", "KSEA"),
    ], 228)]
    rows = [(f"abx-{index:02}", definition(app, "PAC", number, name=f"ABX {origin} – {dest}", origin=origin,
                                           destination=dest, start=start,
                                           weekdays={str(day): number for day in range(7)} if index % 2 == 1 else None))
            for index, (number, origin, dest) in enumerate(lanes)]
    return schedule_csv.write(rows)


def block(con, namespace, first, last, *, reserved=False, parity="any"):
    con.execute("INSERT INTO soc_number_block(namespace,first,last,reserved,parity,customer,label) VALUES (?,?,?,?,?,'',?)",
                (namespace, first, last, int(reserved), parity, f"{namespace} fixture {first}"))


def prepare_abx(app, owner, headers):
    with closing(app.db()) as con, con:
        block(con, "PAC", 220, 260)
        block(con, "PAC", 220, 220, reserved=True)
        con.execute("INSERT INTO acmi_customers(id,code,name) VALUES ('customer','EX','Example Express')")
        commercial_draft(con, "fixture-acmi")
        con.execute("""INSERT INTO soc_acmi_block(id,contract_id,customer_id,namespace,first,last,parity,actor,created,reason)
                       VALUES ('commercial-number','fixture-acmi','customer','PAC',227,227,'any','PAC0001',1,'Fixture')""")
    return json_ok(owner.post(URL + "/drafts", json=dict(terms=definition(app, "PAC", 223, name="Existing dispatch draft")),
                              headers=headers), 201)


def exercise(app):
    import company
    import schedule_csv

    owner, _, other, _, _ = setup(app)
    today = datetime.now(timezone.utc).date()
    csrf = {"X-Schedule-CSRF": json_ok(owner.get(URL + "/workspace"))["csrf"]}
    existing = prepare_abx(app, owner, csrf)

    def post(path, body, status=200, *, client=owner, headers=csrf):
        return json_ok(client.post(URL + path, json=body, headers=headers), status)

    def preview(source, **options):
        return post("/import", dict(action="preview", csv=source, **options))

    def apply(source, review, status=200, **options):
        return post("/import", dict(action="apply", csv=source, token=review["token"], **options), status)

    def publish(drafts):
        action = dict(selection=drafts, effective=today.isoformat())
        plan = post("/publication-preview", action)
        assert plan["token"], plan["errors"]
        return post("/publish", dict(action, token=plan["token"]))

    published = post("/drafts", dict(terms=definition(app, "PAC", 222, name="Existing published service")), 201)
    publish([published])
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO bookings(pilot_id,data,requested_at) VALUES(?,?,1)", ("PAC0002", json.dumps(
            dict(flight_number="PAC 0224", mission=dict(id="fixture-booking", category="Charter")))))
        con.execute("INSERT INTO pireps(pilot_id,flight_number,aircraft,dep,arr) VALUES('PAC0002','PAC221','B763F','EDDK','KCVG')")
    roles = json_ok(owner.get("/api/staff/roles"))
    role = owner.post("/api/staff/roles/catalogue", headers={"X-Role-CSRF": roles["csrf_token"]}, json=dict(
        operation="create", title="CSV reviewer", stipend_cents=0,
        grants=["schedules.flights.view", "schedules.flights.create", "schedules.flights.import"]))
    assert role.status_code in (200, 201), role.data
    with closing(app.db()) as con, con:
        company.assign(con, "PAC0003", role.json["role_id"])

    def protected():
        with closing(app.db()) as con:
            return [list(map(tuple, con.execute(sql, args))) for sql, args in (
                ("SELECT * FROM soc_service WHERE id IN (?,?) ORDER BY id", (existing["id"], published["id"])),
                ("SELECT * FROM soc_revision WHERE service=?", (published["id"],)),
                ("SELECT * FROM bookings", ()), ("SELECT * FROM pireps", ()), ("SELECT * FROM soc_acmi_block", ()),
            )]

    before = protected()
    source = abx_fixture(app)
    strict = preview(source, resolve_conflicts=False)
    assert strict["summary"]["conflicting"] == 2 and strict["partial"]
    review = preview(source)
    assert review["token"] and review["count"] == 25 and review["summary"]["reassigned"] == 2 and not review["errors"]
    assert any(w["row"] == 2 and "3,708 NM" in w["message"] and "3,250 NM" in w["message"] for w in review["warnings"])
    flights = [r["numbers"][0] for r in review["rows"]]
    assert flights[0]["requested"] == "PAC221" and flights[0]["proposed"] == "PAC225" and "mission" in flights[0]["reason"]
    assert flights[1]["requested"] == "PAC223" and flights[1]["proposed"] == "PAC251" and "draft" in flights[1]["reason"]
    assert all(row["requested"] == row["proposed"] for row in flights[2:])
    assert len({row["proposed"] for row in flights}) == 25
    assert not {"PAC220", "PAC221", "PAC222", "PAC223", "PAC224", "PAC227"} & {row["proposed"] for row in flights}
    saved = apply(source, review)
    assert saved["count"] == 25 and apply(source, review) == saved
    drafts = preview(source)
    assert all(row["status"] == "identical_draft" for row in drafts["rows"])
    with closing(app.db()) as con:
        stored = dict(con.execute("SELECT source_key,s.draft FROM soc_import_source f JOIN soc_service s ON s.id=f.service"))
        for row in review["rows"]:
            terms = json.loads(stored[row["key"]])
            assert terms["namespace"] == "PAC"
            assert set(terms["numbers"].values()) == {int(row["numbers"][0]["proposed"][3:])}
    assert len(publish(saved["drafts"])["revisions"]) == 25
    repeated = preview(source)
    assert repeated["summary"]["reassigned"] == 0 and repeated["summary"]["unchanged"] == 25
    assert apply(source, repeated)["count"] == 0
    assert protected() == before
    print("ok  ABX CSV, 25 drafts and releases, PAC221 → PAC225, PAC223 → PAC251, 23 numbers kept and identities preserved")

    commercial = dict(definition(app, "PAC", 227, name="Protected commercial schedule", start=today.isoformat(),
                                 weekdays={str(today.weekday()): 227}), aircraft_assignment="restricted",
                      contract_id="fixture-acmi", customer_ref="acmi:customer")
    denied = preview(schedule_csv.write([("protected", commercial)]))
    assert not denied["token"] and "ACMI allocation" in denied["errors"][0]["message"]
    assert "controlled commercial workflow" in denied["errors"][0]["message"]

    with closing(app.db()) as con, con:
        block(con, "EDGE", 10, 11)
        block(con, "NUM", 120, 132, parity="even")
        block(con, "NUM", 124, 124, reserved=True)
        block(con, "RACE", 30, 34)
        block(con, "HOLD", 40, 46)
        block(con, "PAIR", 50, 55)
    post("/drafts", dict(terms=definition(app, "EDGE", 10, name="Exhaust one slot")), 201)
    limited = schedule_csv.write([("blocked", definition(app, "EDGE", 10, name="Unresolved")),
                                  ("kept", definition(app, "EDGE", 11, name="Reserved ahead of allocation"))])
    exhausted = preview(limited)
    assert exhausted["partial"] and exhausted["count"] == 1
    assert "No eligible replacement" in exhausted["errors"][0]["message"]
    assert "will be excluded" in apply(limited, exhausted, 409)["error"]
    partial = apply(limited, exhausted, skip_conflicts=True)
    assert partial["count"] == 1 and apply(limited, exhausted, skip_conflicts=True) == partial

    paired = schedule_csv.write([("pair-out", definition(app, "PAIR", 50, name="Outbound")),
                                 ("pair-back", definition(app, "PAIR", 51, name="Return", origin="KCLT", destination="KCVG")),
                                 ("incumbent-1", definition(app, "PAIR", 50, name="The first free request", destination="KSEA")),
                                 ("incumbent-2", definition(app, "PAIR", 51, name="The second free request", destination="KJFK"))])
    packet = preview(paired)
    assert [row["numbers"][0]["proposed"] for row in packet["rows"]] == ["PAIR50", "PAIR51", "PAIR52", "PAIR53"]

    monday = today + timedelta(days=(7 - today.weekday()))
    season = dict(start=monday.isoformat(), end=(monday + timedelta(days=6)).isoformat())
    timed = post("/drafts", dict(terms=definition(app, "NUM", None, name="Existing Monday", weekdays={"0": 120}, **season)), 201)
    publish([timed])
    advanced = schedule_csv.write([("advanced", definition(app, "NUM", None, name="Moved Monday with unchanged Wednesday",
                                                              weekdays={"0": 120, "2": 122}, **season))])
    packet = preview(advanced)
    assert [(n["days"], n["proposed"]) for n in packet["rows"][0]["numbers"]] == [(["Mon"], "NUM126"), (["Wed"], "NUM122")]
    publish(apply(advanced, packet)["drafts"])
    later = schedule_csv.write([("later", definition(app, "NUM", None, name="Non-overlapping later season", weekdays={"0": 120},
                         start=(monday + timedelta(days=21)).isoformat(), end=(monday + timedelta(days=24)).isoformat()))])
    assert preview(later)["rows"][0]["numbers"][0]["proposed"] == "NUM120"

    def colliding(namespace, key, number):
        return schedule_csv.write([(key, definition(app, namespace, number, name=key))])

    post("/drafts", dict(terms=definition(app, "HOLD", 40, name="Make an initial conflict")), 201)
    held_source = colliding("HOLD", "held-after-review", 40)
    held = preview(held_source)
    assert held["rows"][0]["numbers"][0]["proposed"] == "HOLD42"
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO bookings(pilot_id,data,requested_at) VALUES(?,?,1)", ("PAC0003", json.dumps(
            dict(flight_number="HOLD42", mission=dict(id="new-hold", category="Charter")))))
    assert "availability changed" in apply(held_source, held, 409)["error"]

    post("/drafts", dict(terms=definition(app, "RACE", 30, name="Racing imports incumbent")), 201)
    clients = [(owner, csrf), (other, {"X-Schedule-CSRF": json_ok(other.get(URL + "/workspace"))["csrf"]})]
    packets = []
    for index, (client, headers) in enumerate(clients):
        batch = colliding("RACE", f"race-{index}", 30)
        plan = post("/import", dict(action="preview", csv=batch), client=client, headers=headers)
        assert plan["rows"][0]["numbers"][0]["proposed"] == "RACE32"
        packets.append((client, headers, batch, plan["token"]))

    gate = Barrier(2)
    def confirm(entry):
        client, headers, batch, token = entry
        gate.wait()
        return client.post(URL + "/import", json=dict(action="apply", csv=batch, token=token), headers=headers)

    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(confirm, packets))
    assert sorted(result.status_code for result in results) == [200, 409]
    lost = next(entry for entry, result in zip(packets, results) if result.status_code == 409)
    fresh = preview(lost[2])
    assert fresh["rows"][0]["numbers"][0]["proposed"] == "RACE34"
    revisited = apply(lost[2], fresh)
    assert revisited["count"] == 1
    service = revisited["drafts"][0]
    post("/edits", dict(selection=[service], terms=definition(app, "OTHER", 10, name="Staff moved the imported draft")))
    modified = preview(lost[2])
    assert modified["rows"][0]["status"] == "modified" and modified["rows"][0]["existing"] == service["id"]
    assert apply(lost[2], modified)["count"] == 0
    print("ok  parity, operating-day reuse, protected ACMI and bookings, explicit partial import, and concurrent stale preview")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc-csv-numbers-") as folder:
        os.environ["PAC_DATA_DIR"] = folder
        shutil.copy2(Path(__file__).resolve().parents[1] / "data/runways.json", folder)
        import app
        exercise(app)
