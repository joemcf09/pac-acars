"""Full legacy catalogue reconciliation with the owner's supplied SOC number policy."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
from unittest.mock import patch

from otto_fixtures import dispatch_body, policy, stock, submit
from test_soc_operations import change_policy, publish as publish_advanced, setup, switch
from test_staff_schedules import PASSWORD, URL, json_ok


BLOCKS = [
    (101, 199, 0, "any", "", "International scheduled cargo"),
    (200, 499, 0, "any", "", "US Domestic"),
    (500, 699, 0, "any", "", "Intra-European"),
    (700, 799, 0, "any", "", "Asia/Oceania"),
    (801, 899, 0, "any", "DOD", "Government Contract"),
    (900, 999, 1, "any", "", "Staff Reserved"),
]


def exercise(app):
    import auth
    import company
    from flightgen import fly
    from tracker import FlightRecorder

    owner, pilot, scheduler, observer, frames = setup(app)
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO pilots(id,name,status,staff,location) VALUES ('PAC0005','Site administrator','Active',1,'KCVG')")
        con.execute("INSERT INTO pilots(id,name,status,staff,location) VALUES ('PAC0006','CEO','Active',0,'KCVG')")
        company.assign(con, "PAC0005", "staff_observer")
        company.assign(con, "PAC0005", "fleet_mgr")
        company.assign(con, "PAC0006", "ceo")
        company.assign(con, "PAC0003", "scheduler")
        con.executemany("""INSERT INTO soc_number_block(namespace,first,last,reserved,parity,customer,label)
                            VALUES('PAC',?,?,?,?,?,?)""", BLOCKS)
    site, ceo = app.app.test_client(), app.app.test_client()
    for client, pid in ((site, "PAC0005"), (ceo, "PAC0006")):
        auth._set_password(pid, PASSWORD)
        json_ok(client.post("/api/auth/login", json=dict(pilot_id=pid, password=PASSWORD)))

    day = datetime.now(timezone.utc).date()
    mode_url = "/api/staff/scheduled-mode"
    for admin in (owner, site, ceo):
        assert json_ok(admin.get(mode_url))["can_change"]
        result = change_policy(admin, default_scheduling_model="basic", allow_new_advanced=False)
        assert result["default_scheduling_model"] == "basic" and result["mode"] == "legacy"
        change_policy(admin, policy={"late_hours": 13})
        change_policy(admin, default_scheduling_model="advanced", allow_new_advanced=True)
    for account in (pilot, observer, scheduler):
        assert account.post(mode_url, json=dict(default_scheduling_model="basic", allow_new_advanced=False)).status_code == 403
    assert site.post(mode_url, json=dict(default_scheduling_model="basic", allow_new_advanced=False)).status_code == 403

    headers = {"X-Schedule-CSRF": json_ok(site.get(URL + "/workspace"))["csrf"]}

    def write(path, body, code=200):
        return json_ok(site.post(URL + path, json=body, headers=headers), code)

    def migration(action="preview", **fields):
        return write("/legacy-migration", dict(action=action, **fields))

    advanced, _ = publish_advanced(owner, day + timedelta(days=1))
    with closing(app.db()) as con:
        sectors_before = [tuple(r) for r in con.execute("SELECT * FROM soc_sector WHERE service=? ORDER BY id", (advanced,))]
    legacy = json_ok(pilot.post("/api/booking", json=dict(mission_id="PAC1021", aircraft="B733F", airframe=frames[0])))
    plan = migration()
    assert plan["total"] == 1078
    assert plan["counts"] == {"grandfathered": 1067, "invalid": 10, "linked_advanced": 1}, plan["counts"]
    assert {r["route"] for r in plan["rows"] if r["status"] == "linked_advanced"} == {"PAC1022"}
    assert all(r["detail"] and r["issue_kind"] and "alternatives" in r
               for r in plan["rows"] if r["status"] == "invalid")
    context = dict(routes=app.ROUTES, missions=app.MISSIONS, airports=app.AIRPORTS,
                   divisions={d["name"] for d in app.DIVISIONS}, distance=app.gc_distance_nm)
    with closing(app.db()) as con:
        blocks = app.schedules.policies(con)
        occupied = app.schedules.occupied_pac(con, context)
        for row in (r for r in plan["rows"] if r["status"] == "grandfathered"):
            terms = app.schedule_basic.source_terms(row["route"], app.ROUTES[row["route"]], context, app.schedule_fleet())
            assert app.schedules.number_problem(terms, terms["numbers"]["basic"], blocks, occupied) == (
                "is outside the allowed customer or parity blocks.")
    terms = app.schedule_basic.source_terms("PAC1014", app.ROUTES["PAC1014"], context, app.schedule_fleet())
    synthetic_acmi_block = dict(id=None, namespace="PAC", first=1014, last=1014, reserved=1,
                                parity="any", customer="", label="ACMI allocation")
    assert app.schedules.number_problem(terms, 1014, [synthetic_acmi_block], set(app.ROUTES), legacy=True) == (
        "is reserved by an ACMI allocation.")
    assert "distinct PAC mission" in app.schedules.number_problem(
        terms, 1014, [], set(app.ROUTES), legacy=True, other_pac={"PAC1014"})
    print("Reproduced staging policy outcome: 1067 legacy numbers outside allowed blocks, 10 invalid, 1 covered Advanced.")
    assert switch(site, "soc", 409)["legacy_uncovered"] == 1077

    # A differently formatted claim on another operation is a genuine conflict.
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO bookings(pilot_id,data,requested_at) VALUES (?,?,?)",
                    ("PAC0003", json.dumps(dict(flight_number="PAC 01014", mission=dict(id="OTHER", category="Charter"))), time.time()))
    conflict = next(r for r in migration()["rows"] if r["route"] == "PAC1014")
    assert conflict["status"] == "conflict" and "active booking" in conflict["detail"]
    with closing(app.db()) as con, con:
        con.execute("DELETE FROM bookings WHERE pilot_id='PAC0003'")

    before = time.perf_counter()
    prepared = migration("apply", token=plan["token"])
    assert prepared["count"] == 1067
    assert migration("apply", token=plan["token"]) == prepared
    print(f"Prepared 1067 grandfathered drafts in {time.perf_counter() - before:.3f}s.")
    drafts = migration()
    assert drafts["counts"] == {"draft": 1067, "invalid": 10, "linked_advanced": 1}
    assert drafts["publishable"] == 1067
    review = migration("validate_publication", reason="Verified legacy operating numbers")
    assert review["count"] == 1067 and review["token"], review
    request = dict(token=review["token"], reason="Verified legacy operating numbers", confirmed=True)
    write("/legacy-migration", dict(request, action="publish_all", confirmed=False), 409)
    before = time.perf_counter()
    published = migration("publish_all", **request)
    assert len(published["revisions"]) == 1067
    assert migration("publish_all", **request) == published
    print(f"Published 1067 Basic releases in {time.perf_counter() - before:.3f}s.")
    reconciled = migration()
    print("Reconciliation:", reconciled["counts"], "uncovered", reconciled["uncovered"])
    for row in reconciled["rows"]:
        if row["status"] == "invalid":
            print(row["route"], row["origin"], row["destination"], row["aircraft"], row["detail"], row["alternatives"])
    assert reconciled["counts"] == {"linked_basic": 1067, "linked_advanced": 1, "invalid": 10}
    assert sum(bool(r.get("grandfathered")) for r in reconciled["rows"]) == 1067
    assert reconciled["uncovered"] == 10
    with closing(app.db()) as source, closing(sqlite3.connect(":memory:")) as restored:
        source.backup(restored)
        restored.row_factory = sqlite3.Row
        app.prepare_database(restored)
        assert restored.execute("SELECT COUNT(DISTINCT service) FROM soc_legacy_migration").fetchone()[0] == 1067
        assert restored.execute("""SELECT COUNT(*) FROM soc_revision r JOIN soc_legacy_migration m ON m.service=r.service
            WHERE r.rev=1 AND json_extract(r.terms,'$.namespace') || json_extract(r.terms,'$.numbers.basic')=m.source
              AND json_extract(r.release,'$.legacy_number.source')=m.source""").fetchone()[0] == 1067
        assert [tuple(r) for r in restored.execute("SELECT * FROM soc_sector WHERE service=? ORDER BY id", (advanced,))] == sectors_before
    assert json_ok(pilot.get("/api/dispatch"))["flight"] == legacy["flight_number"]
    assert switch(site, "soc", 409)["legacy_uncovered"] == 10
    json_ok(pilot.delete("/api/booking", json={"requested_at": legacy["requested_at"]}))

    # None of the deployed fleet references can correct these long sectors.
    # Exercise repair against an explicitly synthetic alternative without
    # changing the production-equivalent reconciliation above.
    assert not any(r["alternatives"] for r in reconciled["rows"] if r["status"] == "invalid")
    with patch.dict(app.FLEET["B763F"], range_nm=5600, min_rwy_ft=5000):
        alternate_report = migration()
        correction = next(r for r in alternate_report["rows"] if r["status"] == "invalid" and "B763F" in r["alternatives"])
        corrected = migration("repair", token=alternate_report["token"], route=correction["route"], aircraft=["B763F"],
                              reason="Synthetic acceptance of a listed alternative")
        assert corrected["count"] == 1
        detail = json_ok(site.get(URL + "/service/" + corrected["drafts"][0]["id"]))
        terms = detail["draft"]
        assert terms["namespace"] + str(terms["numbers"]["basic"]) == correction["route"]
        assert terms["legs"][0]["route"] == correction["route"]

    # Exercise a Basic-only cutover with a covered subset of the source.
    detail = json_ok(site.get(URL + "/service/" + advanced))
    retire = dict(action="retire", selection=[dict(id=advanced, version=detail["version"])],
                  effective=day.isoformat(), reason="Isolated Basic-only fixture")
    preview = write("/withdrawal-preview", retire)
    write("/withdraw", dict(retire, token=preview["token"]))
    with patch.object(app, "ROUTES", {"PAC1021": app.ROUTES["PAC1021"]}):
        assert switch(site, "soc")["mode"] == "soc"
    offers = "/api/scheduled-network"
    (offer,) = json_ok(pilot.get(offers + "?scheduling_model=basic&number=PAC1021"))["flights"]
    source_id = offer["id"]
    service = offer["soc_basic"]["service"]
    legacy_doc = json_ok(site.get(URL + "/service/" + service))["revisions"][0]["terms"]

    def revise(terms, reason, effective=day.isoformat(), *, ok=True):
        detail = json_ok(site.get(URL + "/service/" + service))
        edited = write("/edits", dict(selection=[dict(id=service, version=detail["version"])], terms=terms))["schedules"][0]
        request = dict(selection=[edited], effective=effective, reason=reason)
        preview = write("/publication-preview", request)
        if ok:
            assert preview["token"], preview
            return write("/publish", dict(request, token=preview["token"]))["revisions"][service]
        assert not preview["token"], preview
        return preview

    rev = revise(dict(legacy_doc, notes="Reviewed after restart"), "Routine revision")
    booking = json_ok(pilot.post("/api/booking", json=dict(
        mission_id=source_id, soc_revision=rev, aircraft="B733F", airframe=frames[0])))
    otto_frame = stock(app, 1, now=time.time(), origin="KCVG", destination="KATL", aircraft="B733F")[0]
    token = policy(site, True, 10)
    flight, _, release = submit(site, token, dispatch_body(source_id, otto_frame, network="soc"))
    assert release["revenue"] > 0

    forbidden = revise(dict(legacy_doc, numbers={"basic": 999}), "Test reserved number", ok=False)
    assert any("reserved" in error["message"] for error in forbidden["errors"])
    assert any("reason" in error["message"] for error in revise(
        dict(legacy_doc, numbers={"basic": 250}), "", ok=False)["errors"])
    new_rev = revise(dict(legacy_doc, numbers={"basic": 250}), "Approved US domestic numbering")
    assert json_ok(pilot.get("/api/acars/app/hello"))["booking"]["flight_number"] == "PAC1021"
    assert json_ok(pilot.get("/api/dispatch"))["flight"] == "PAC1021"
    (renumbered,) = json_ok(scheduler.get(offers + "?scheduling_model=basic&number=PAC250"))["flights"]
    assert renumbered["id"] == source_id and renumbered["soc_basic"]["rev"] == new_rev
    assert not json_ok(scheduler.get(offers + "?scheduling_model=basic&number=PAC1021"))["flights"]

    second_booking = json_ok(scheduler.post("/api/booking", json=dict(
        mission_id=source_id, soc_revision=new_rev, aircraft="B733F", airframe=frames[1])))
    assert second_booking["flight_number"] == "PAC250"
    revise(dict(legacy_doc, numbers={"basic": 253}), "Second approved US domestic number")
    other = dict(scheduling_model="basic", name="Unrelated service", namespace="PAC", numbers={"basic": 250},
                 legs=[dict(origin="KCVG", destination="KCLT", block=90, types=["B733F"])])
    other_draft = write("/drafts", dict(terms=other), 201)
    protected = write("/publication-preview", dict(selection=[other_draft], effective=day.isoformat()))
    assert not protected["token"] and any("held by an active booking" in r["message"] for r in protected["errors"])
    assert switch(site, "legacy")["mode"] == "legacy"
    for client, pid, held in ((pilot, "PAC0002", booking), (scheduler, "PAC0003", second_booking)):
        now = time.time()
        json_ok(client.post("/api/acars/app/start", json=dict(requested_at=held["requested_at"], source="MSFS")))
        json_ok(client.post("/api/acars/app/checkpoint", json=dict(
            requested_at=held["requested_at"], record=dict(phase="CRUISE", oooi=dict(out=now)))))
        recorder = FlightRecorder(held)
        runways = app.analysis.runways(app.RESOURCE_DATA)
        for sample in fly("KCVG", runways["KCVG"][0][0], "KATL", runways["KATL"][0][0], t0=now):
            recorder.update(sample)
        app.SESSIONS[pid]["recorder"] = FlightRecorder.from_export(held, recorder.export())
        report = json_ok(client.post("/api/pirep", json={}))
        if report["review_status"] == "Pending":
            json_ok(owner.post(f"/api/staff/reviews/{report['id']}", json=dict(action="accept", note="Synthetic acceptance")))
        assert report["flight_number"] == held["flight_number"] and report["soc_basic"]["service"] == service
    assert app.otto.advance(app.db, app.app.logger, lambda: time.time() + 86400)[1] == 0
    with closing(app.db()) as con:
        assert tuple(con.execute("SELECT status,flight_number,revenue FROM otto_flights WHERE id=?", (flight,)).fetchone()) == (
            "Completed", "PAC1021", release["revenue"])
        assert con.execute("SELECT flight_number FROM flight_operations WHERE source='otto' AND id=?", (flight,)).fetchone()[0] == "PAC1021"
        assert {r[0] for r in con.execute("SELECT flight_number FROM flight_operations WHERE source='human'")} == {"PAC1021","PAC250"}
    detail = json_ok(site.get(URL + "/service/" + service))
    assert detail["revisions"][0]["terms"]["numbers"] == {"basic": 253}
    assert detail["revisions"][0]["actor"] == "PAC0005"
    assert detail["history"][0]["flight_number_change"]["previous"]["numbers"] == {"basic": 250}
    assert any(a["flight_number_change"] and a["flight_number_change"]["previous"]["numbers"] == {"basic":1021}
               for a in detail["history"])
    assert detail["operations"] == [dict(source="human", flight_number="PAC1021", flights=1),
                                    dict(source="human", flight_number="PAC250", flights=1),
                                    dict(source="otto", flight_number="PAC1021", flights=1)]
    row = next(r for r in migration()["rows"] if r["route"] == "PAC1021")
    assert row["covered"] and row["service"] == service
    assert not migration()["prepared"]

    # Advanced renumbering also preserves the exact dated sector and release
    # for committed flights, whilst scheduling uncommitted dates under the new number.
    change_policy(site, policy={"advance_hours": 96})
    date_effective = day + timedelta(days=1)
    advanced_terms = dict(name="Dated number continuity", namespace="PAC", basis="utc",
                          start=day.isoformat(), validity="indefinite",
                          numbers={str(i): 251 for i in range(7)},
                          legs=[dict(origin="KCVG", destination="KCLT", departure="23:58",
                                     block=90, types=["B733F"])])
    advanced_draft = write("/drafts", dict(terms=advanced_terms), 201)
    command = dict(selection=[advanced_draft], effective=day.isoformat(), reason="Initial timed service")
    preview = write("/publication-preview", command)
    write("/publish", dict(command, token=preview["token"]))
    with patch.object(app, "ROUTES", {"PAC1021": app.ROUTES["PAC1021"]}):
        assert switch(site, "soc")["mode"] == "soc"
    future = json_ok(pilot.get(offers + f"?number=PAC251&date={date_effective}"))["flights"][0]
    dated_frame, otto_dated_frame = stock(app, 2, now=time.time(), origin="KCVG", destination="KCLT", aircraft="B733F")
    prior_booking = json_ok(pilot.post("/api/booking", json=dict(
        mission_id=future["id"], soc_revision=future["soc"]["rev"], aircraft="B733F", airframe=dated_frame[0])))
    otto_day = date_effective + timedelta(days=1)
    otto_offer = json_ok(scheduler.get(offers + f"?number=PAC251&date={otto_day}"))["flights"][0]
    second_otto, _, old_release = submit(site, token, dispatch_body(otto_offer["soc"]["id"], otto_dated_frame, network="soc"))
    historic_sector = future["soc"]["id"]
    unheld_day = date_effective + timedelta(days=2)
    unheld = json_ok(scheduler.get(offers + f"?number=PAC251&date={unheld_day}"))["flights"][0]
    old_service = advanced_draft["id"]
    detail = json_ok(site.get(URL + "/service/" + old_service))
    edited = write("/edits", dict(selection=[dict(id=old_service, version=detail["version"])],
                                  terms=dict(advanced_terms, numbers={str(i):252 for i in range(7)})))["schedules"][0]
    cmd = dict(selection=[edited], effective=date_effective.isoformat(), reason="Future-effective dated renumber")
    preview = write("/publication-preview", cmd)
    assert preview["token"] and preview["counts"]["protected"] >= 2, preview
    write("/publish", dict(cmd, token=preview["token"]))
    assert json_ok(pilot.get("/api/dispatch"))["flight"] == prior_booking["flight_number"] == "PAC251"
    assert json_ok(pilot.get("/api/acars/app/hello"))["booking"]["mission"]["soc"]["id"] == historic_sector
    changed = json_ok(scheduler.get(offers + f"?number=PAC252&date={unheld_day}"))["flights"][0]
    assert changed["id"] == unheld["id"] and changed["soc"]["service"] == old_service
    with closing(app.db()) as con:
        assert tuple(con.execute("SELECT status,flight_number,source_id FROM otto_flights WHERE id=?", (second_otto,)).fetchone()) == (
            "Committed", "PAC251", otto_offer["soc"]["id"])
        assert con.execute("SELECT number FROM soc_sector WHERE id=?", (historic_sector,)).fetchone()[0] == 251
    assert app.otto.advance(app.db, app.app.logger, lambda: otto_offer["soc"]["arr"] + 3600)[1] == 0
    with closing(app.db()) as con:
        assert tuple(con.execute("SELECT status,flight_number,revenue FROM otto_flights WHERE id=?", (second_otto,)).fetchone()) == (
            "Completed", "PAC251", old_release["revenue"])
    print("Verified Site Administrator and CEO controls, fleet diagnostics, Basic/Advanced renumbering, ACARS and Otto settlement.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc03a-") as folder:
        os.environ["PAC_DATA_DIR"] = folder
        shutil.copy2(Path(__file__).resolve().parents[1] / "data/runways.json", folder)
        import app
        exercise(app)
