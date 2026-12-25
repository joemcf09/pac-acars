"""Flexible services share SOC publication, booking and Otto execution."""
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from unittest.mock import patch

from otto_fixtures import dispatch_body, policy, stock, submit
from test_soc_operations import change_policy, setup, switch
from test_staff_schedules import URL, json_ok


def exercise(app):
    import schedule_csv
    import speedup

    staff, first, second, observer, frames = setup(app)
    headers = {"X-Schedule-CSRF": json_ok(staff.get(URL + "/workspace"))["csrf"]}
    day = datetime.now(timezone.utc).date().isoformat()

    def write(path, body, code=200):
        return json_ok(staff.post(URL + path, json=body, headers=headers), code)

    def publish(draft, action="publish"):
        payload = dict(selection=[draft], effective=day, action=action, reason="Synthetic acceptance")
        preview = write("/withdrawal-preview" if action == "retire" else "/publication-preview", payload)
        assert preview["token"], preview
        return write("/withdraw" if action == "retire" else "/publish", dict(payload, token=preview["token"])), preview

    report = write("/legacy-migration", dict(action="preview"))
    assert report["total"] == len(app.ROUTES) == 1078
    assert sum(report["counts"].values()) == report["total"]
    assert report["uncovered"] > 1000 and report["counts"]["new"] > 1000, report["counts"]
    assert switch(staff, "soc", 409)["legacy_uncovered"] == report["uncovered"]
    print("complete legacy catalogue:", report["counts"])
    print("catalogue findings:", [(r["route"], r.get("detail")) for r in report["rows"] if r["status"] == "invalid"])
    start = time.perf_counter()
    migration = write("/legacy-migration", dict(action="apply", token=report["token"]))
    print(f"prepared {migration['count']} drafts in {time.perf_counter() - start:.3f}s")
    assert write("/legacy-migration", dict(action="apply", token=report["token"])) == migration
    report = write("/legacy-migration", dict(action="preview"))
    assert report["counts"].get("new", 0) == 0, report["counts"]
    disposable = next(r for r in migration["drafts"]
                      if r["id"] == next(row["service"] for row in report["rows"] if row["route"] == "PAC1001"))
    migrated = json_ok(staff.get(URL + "/service/" + disposable["id"]))["draft"]
    assert migrated["aircraft_assignment"] == "flexible"
    assert set(migrated["legs"][0]["types"]) == set(app.ROUTES["PAC1001"]["aircraft"])
    write("/discard", {"selection": [disposable], "confirmed": True})
    assert write("/legacy-migration", dict(action="preview"))["counts"].get("new", 0) == 0

    terms = dict(scheduling_model="basic", name="Flexible cargo", namespace="SOC",
                 category="Mainline", group="Test group", numbers={"basic": 412},
                 legs=[dict(origin="KCVG", destination="KCLT", block=95, types=["B733F"])])
    draft = write("/drafts", {"terms": terms}, 201)
    detail = json_ok(staff.get(URL + "/service/" + draft["id"]))
    normalized = detail["draft"]
    assert normalized["aircraft_assignment"] == "flexible"
    assert normalized["start"] == "" and normalized["end"] is None and not normalized["legs"][0]["departure"]
    csv_file = schedule_csv.write([(draft["id"], normalized)])
    csv_preview = write("/import", dict(action="preview", csv=csv_file))
    assert not csv_preview["errors"], csv_preview
    published, preview = publish(draft)
    assert preview["total"] == 0 and published["revisions"][draft["id"]] == 1
    with closing(app.db()) as con:
        assert con.execute("SELECT COUNT(*) FROM soc_sector").fetchone()[0] == 0
    assert json_ok(staff.get(URL + "?scheduling_model=basic&group=Test+group&flight=SOC412"))["services"][0]["id"] == draft["id"]
    change_policy(staff, default_scheduling_model="basic", allow_new_advanced=False)
    advanced = dict(terms, scheduling_model="advanced", start=day, validity="indefinite", basis="utc",
                    numbers={str(day_number): 412 for day_number in range(7)},
                    legs=[dict(terms["legs"][0], departure="23:59")])
    write("/drafts", {"terms": advanced}, 400)
    change_policy(staff, default_scheduling_model="basic", allow_new_advanced=True)

    # The full source remains in the Staff migration report. Exercise cutover
    # against an empty legacy catalogue to test Basic-only eligibility independently.
    with patch.object(app, "ROUTES", {}):
        assert switch(staff, "soc")["mode"] == "soc"
    url = "/api/scheduled-network"
    (mission,) = json_ok(first.get(url + "?scheduling_model=basic"))["flights"]
    assert mission["soc_basic"]["number"] == "SOC412" and not mission.get("soc")
    assert not json_ok(first.get(url + "?operational=1"))["flights"]
    assert not json_ok(first.get(url + "?scheduling_model=advanced"))["flights"]
    dated_terms = dict(advanced, name="Separate dated service",
                       numbers={key: 413 for key in advanced["numbers"]})
    dated_draft = write("/drafts", {"terms": dated_terms}, 201)
    publish(dated_draft)
    mixed = json_ok(first.get(url))["flights"]
    assert any(r.get("soc_basic") for r in mixed) and any(r.get("soc") for r in mixed)
    with closing(app.db()) as con:
        sector = next(r["soc"] for r in mixed if r.get("soc"))
        assert app.dated.automatic_dispatch_candidate(con, sector["id"], time.time(), app.dated.policy())
        assert app.dated.automatic_dispatch_candidate(con, mission["id"], time.time(), app.dated.policy()) is None
    assert json_ok(first.get(url + "?scheduling_model=basic&destinations=KJFK,KCLT"))["flights"]
    assert not json_ok(first.get(url + "?scheduling_model=basic&destinations=KJFK,KATL"))["flights"]
    campaign_url = "/api/staff/cargo-campaigns"
    valid_day = date.fromisoformat(day)
    campaign = json_ok(staff.post(campaign_url, json=dict(
        title="Human flexible lift", start_date=day, end_date=(valid_day + timedelta(days=1)).isoformat(),
        target_lbs=1, destinations=["KCLT"],
        rules=dict(origins=["KCVG"], aircraft=["B733F"], operations=["Scheduled"], min_cargo_lbs=1))), 201)["id"]
    campaign_url += f"/{campaign}"
    json_ok(staff.post(campaign_url, json={"action": "publish"}))
    human_freight, otto_freight, onward_freight = stock(
        app, 3, now=time.time(), origin="KCVG", destination="KCLT", aircraft="B733F")
    body = dict(mission_id=mission["id"], soc_revision=1, aircraft="B733F", airframe=frames[0])
    preflight = json_ok(first.get(url + "/basic/" + mission["id"]))
    assert preflight["soc_basic"]["rev"] == 1
    booking = json_ok(first.post("/api/booking", json=dict(body, cargo_transfer_ids=[human_freight[1]])))
    assert booking["flight_number"] == "SOC412"
    assert first.post("/api/booking", json=body).status_code == 409
    assert second.post("/api/booking", json=body).status_code >= 400
    other = json_ok(second.post("/api/booking", json=dict(body, airframe=frames[1])))
    assert other["requested_at"] != booking["requested_at"]
    assert json_ok(first.get("/api/acars/app/hello"))["booking"]["requested_at"] == booking["requested_at"]

    now = time.time()
    confirmation = policy(staff, True, 10)
    options = json_ok(staff.get("/api/staff/otto/schedules?flight=SOC412"))
    assert options["schedules"][0]["id"] == mission["id"]
    out = datetime.fromtimestamp(now, timezone.utc) + timedelta(minutes=5)
    release = dispatch_body(mission["id"], otto_freight, departure=out.isoformat(), network="soc")
    flight, replay, reviewed = submit(staff, confirmation, release)
    assert reviewed["payload_lbs"] > 0
    retried = json_ok(staff.post("/api/staff/otto/dispatch", json=replay,
                                headers={"X-Otto-Confirmation": confirmation}))
    assert retried["id"] == flight

    visitor = app.app.test_client()

    def public_board():
        speedup._store.clear()
        return json_ok(visitor.get("/api/va/board"))

    departures = public_board()["departures"]
    projected = [row for row in departures if row["flight"] == "SOC412"]
    assert len(projected) == 3 and all(row["status"] != "SCHEDULED" for row in projected)
    (public_otto,) = [row for row in projected if row["status"] == "OTTO · SCHEDULED"]
    assert public_otto["time"] == out.strftime("%H%M")
    assert not public_otto["tail"] and not public_otto["pilot"] and not public_otto["remark"]
    assert all(value not in json.dumps(public_otto) for value in (*otto_freight, flight))
    repeat = dispatch_body(mission["id"], onward_freight,
                           departure=(out + timedelta(minutes=1)).isoformat(), network="soc")
    second_flight, _, _ = submit(staff, confirmation, repeat)
    with closing(app.db()) as con:
        occurrences = {row["id"]: row["source_id"] for row in con.execute(
            "SELECT id, source_id FROM otto_flights WHERE status='Committed'")}
        assert occurrences == {key: f"{mission['id']}:{key}" for key in (flight, second_flight)}
        assert con.execute("SELECT COUNT(*) FROM soc_sector WHERE service=?", (draft["id"],)).fetchone()[0] == 0
    assert switch(staff, "legacy")["mode"] == "legacy"
    assert not json_ok(first.get(url))["flights"]
    assert json_ok(first.get("/api/dispatch"))["flight"] == "SOC412"
    assert public_otto in public_board()["departures"]
    assert app.otto.advance(app.db, app.app.logger, lambda: now + 86400)[1] == 0
    with closing(app.db()) as con:
        for key in (flight, second_flight):
            stored = con.execute("SELECT status,detail FROM otto_flights WHERE id=?", (key,)).fetchone()
            assert stored["status"] == "Completed", dict(stored)
            assert json.loads(stored["detail"])["booking"]["mission"]["soc_basic"] == mission["soc_basic"]
    assert any(row["flight"] == "SOC412" and row["status"] == "OTTO · ARRIVED" for row in public_board()["arrivals"])
    stats = json_ok(staff.get(campaign_url + "/analytics"))
    assert stats["summary"]["flights"] == stats["summary"]["cargo_lbs"] == 0
    assert not stats["contributors"]
    from flightgen import fly
    from tracker import FlightRecorder
    start = dict(requested_at=booking["requested_at"], source="MSFS")
    json_ok(first.post("/api/acars/app/start", json=start))
    json_ok(first.post("/api/acars/app/checkpoint", json=dict(requested_at=booking["requested_at"],
                      record=dict(phase="CRUISE", oooi=dict(out=now)))))
    recorder = FlightRecorder(booking)
    runways = app.analysis.runways(app.RESOURCE_DATA)
    for sample in fly("KCVG", runways["KCVG"][0][0], "KCLT", runways["KCLT"][0][0], t0=now):
        recorder.update(sample)
    app.SESSIONS["PAC0002"]["recorder"] = FlightRecorder.from_export(booking, recorder.export())
    report = json_ok(first.post("/api/pirep", json={}))
    assert report["soc_basic"] == mission["soc_basic"] and report["flight_number"] == "SOC412"
    if report["review_status"] == "Pending":
        json_ok(staff.post(f"/api/staff/reviews/{report['id']}", json=dict(action="accept", note="Synthetic flight")))
    stats = json_ok(staff.get(campaign_url + "/analytics"))
    assert stats["summary"]["flights"] == 1 and stats["summary"]["cargo_lbs"] == report["payload_lbs"] > 0
    assert [row["id"] for row in stats["contributors"]] == ["PAC0002"]
    json_ok(second.delete("/api/booking", json=dict(requested_at=other["requested_at"])))

    dated_booking = None
    for revision, document in ((2, advanced), (3, terms)):
        detail = json_ok(staff.get(URL + "/service/" + draft["id"]))
        edited = write("/edits", dict(selection=[dict(id=draft["id"], version=detail["version"])],
                                    terms=document))["schedules"][0]
        result, preview = publish(edited)
        assert result["revisions"][draft["id"]] == revision and preview["conversions"] == [draft["id"]]
        if dated_booking is None:
            switch(staff, "soc", source=())
            offered = json_ok(first.get(url + "?scheduling_model=advanced&number=SOC412"))["flights"]
            offer = next(row for row in offered if row["soc"]["dep"] > time.time())
            dated_booking = json_ok(first.post("/api/booking", json=dict(
                mission_id=offer["id"], soc_revision=offer["soc"]["rev"], aircraft="B733F", airframe=frames[1])))
        else:
            slot = dated_booking["mission"]["soc"]
            assert slot["id"] in {row["id"] for row in preview["retained"]}, preview
            assert json_ok(first.get("/api/acars/app/hello"))["booking"]["mission"]["soc"] == slot
            json_ok(first.delete("/api/booking", json=dict(requested_at=dated_booking["requested_at"])))
            assert first.get(url + "/sector/" + slot["id"]).status_code == 404
            rows = public_board()["departures"]
            assert not any(row["flight"] == "SOC412" and row["status"] == "SCHEDULED" for row in rows)
            assert any(row["flight"] == "SOC413" and row["status"] == "SCHEDULED" for row in rows)
            with closing(app.db()) as con:
                assert con.execute("SELECT rev FROM soc_sector WHERE id=?", (slot["id"],)).fetchone()[0] == slot["rev"]
                assert app.dated.automatic_dispatch_candidate(con, slot["id"], time.time(), app.dated.policy()) is None
    detail = json_ok(staff.get(URL + "/service/" + draft["id"]))
    publish(dict(id=draft["id"], version=detail["version"]), "retire")
    assert json_ok(staff.get(URL + "/service/" + draft["id"]))["revisions"][0]["state"] == "retired"
    assert observer.post(URL + "/legacy-migration", json={"action": "apply"}, headers=headers).status_code == 403
    print("ok Basic migration, publication, CSV, mixed policy, bookings, Otto settlement, rollback and model revisions")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc-basic-") as folder:
        os.environ["PAC_DATA_DIR"] = folder
        shutil.copy2(Path(__file__).resolve().parents[1] / "data/runways.json", folder)
        import app
        exercise(app)
