"""Operational SOC rotations through independent commercial opportunities."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import os
import shutil
import tempfile
from threading import Barrier
from time import perf_counter
from unittest.mock import patch

from test_soc_operations import setup
from test_staff_schedules import ROOT, URL, json_ok

UTC = timezone.utc


def services(app, staff, day, mode):
    import schedules

    headers = {"X-Schedule-CSRF": json_ok(staff.get(URL + "/workspace"))["csrf"]}
    # Use independently published SOC services. Both through routes share the
    # same VHHH–PANC service ID and the same dated sector when timed.
    selected = []
    for index, (route, dep) in enumerate((("PAC7001", "00:30"), ("PAC7008", "13:00"), ("PAC7009", "14:00"))):
        source = app.ROUTES[route]
        basic = mode == "basic" or mode == "mixed" and index == 2
        leg = dict(route=route, origin=source["origin"]["icao"], destination=source["destination"]["icao"],
                   block=source["target_block_min"], types=["B77F"])
        terms = dict(name=source["title"], namespace="SOC", basis="utc", start=day.isoformat(),
                     scheduling_model="basic" if basic else "advanced", aircraft_assignment="restricted", legs=[leg])
        if basic:
            terms["numbers"] = {"basic": 5100+index}
        else:
            leg["departure"] = dep
            terms["numbers"] = {str(day.weekday()): 5100+index}
            terms["end"] = day.isoformat()
        selected.append(json_ok(staff.post(URL + "/drafts", json={"terms": terms}, headers=headers), 201))
    command = dict(selection=selected, effective=day.isoformat())
    preview = json_ok(staff.post(URL + "/publication-preview", json=command, headers=headers))
    assert preview.get("token"), preview
    json_ok(staff.post(URL + "/publish", json=dict(command, token=preview["token"]), headers=headers))
    with closing(app.db()) as con, con:
        con.execute("UPDATE soc_operating_mode SET mode='soc',changed_at=?", (schedules.today(app.time.time()).toordinal(),))
    return [row["id"] for row in selected], headers


def definitions(staff, refs, headers, day):
    endpoint = URL + "/rotation"
    result = []
    for index, dest in enumerate(("KCVG", "KLAX"), 1):
        terms = dict(name=f"Hong Kong through Anchorage to {dest}", start=day.isoformat(),
                     end=day.isoformat(), weekdays=[day.weekday()], aircraft="B77F", tail="",
                     legs=[dict(service=refs[0], leg=1, offset=0, turn=0, stop="technical"),
                           dict(service=refs[index], leg=1, offset=0, turn=90, stop="commercial")])
        saved = json_ok(staff.post(endpoint, headers=headers, json=dict(action="save", operational=True, terms=terms)))
        assert saved["status"] == "draft" and not saved["warnings"], saved
        published = json_ok(staff.post(endpoint, headers=headers, json=dict(action="publish", terms=terms,
                            id=saved["id"], version=saved["version"])))
        assert published["markets"] == [["VHHH", dest]]
        assert published["eligible"] == ["B77F"]
        result.append((published, terms))
    return result


def exercise(app, mode):
    import cargo_supply
    import schedule_rotations as rot

    now = datetime.now(UTC)
    day = now.date()
    midnight = datetime.combine(day, datetime.min.time(), UTC).timestamp()
    at = midnight + 60
    with patch.object(app.time, "time", return_value=at):
        staff, first, second, observer, _ = setup(app)
        refs, headers = services(app, staff, day, mode)
        with closing(app.db()) as con, con:
            frames = [r[0] for r in con.execute("SELECT reg FROM airframes WHERE type='B77F' ORDER BY reg LIMIT 2")]
            assert len(frames) == 2
            con.executemany("UPDATE airframes SET status='Available',location='VHHH' WHERE reg=?", [(r,) for r in frames])
            source_count = con.execute("SELECT COUNT(*) FROM soc_service").fetchone()[0]
            sectors_count = con.execute("SELECT COUNT(*) FROM soc_sector").fetchone()[0]
        entries = definitions(staff, refs, headers, day)
        (a, terms_a), (b, _) = entries
        with closing(app.db()) as con, con:
            assert con.execute("SELECT COUNT(*) FROM soc_service").fetchone()[0] == source_count
            assert con.execute("SELECT COUNT(*) FROM soc_sector").fetchone()[0] == sectors_count
            assert con.execute("SELECT COUNT(*) FROM soc_rotation_instance").fetchone()[0] == 0
            start = perf_counter()
            routes = app.commercial_connectivity(con, at)
            print(f"{mode} projection {(perf_counter()-start)*1000:.1f} ms")
            graph = cargo_supply.network(routes)
            markets = graph.markets("VHHH")
            assert sorted(m.final for m in markets) == ["KCVG", "KLAX"], [m.final for m in markets]
            strategic = graph.export_markets("VHHH", preferred=("PANC",), regions={"NA"})
            assert sorted(m.final for m in strategic) == ["KCVG", "KLAX"]
            opportunities = [o for r in routes for o in r.get("rotation_opportunities", []) if r["origin"]["icao"] == "VHHH"]
            assert len(opportunities) == 2 and len({o["sectors"][0] for o in opportunities}) == 1
            assert all(o["allocation_state"] is None for o in opportunities)
            assert all(not r.get("rotation_commitments") for r in routes)
            assert all(r.get("rotation_frequency") == (0 if mode == "basic" else 1/14)
                       for r in routes if r.get("rotation_opportunities"))
            assert (("VHHH", "KCVG", None) in graph.daily) == (mode == "basic")
            timed = {("VHHH", dest, None): 1/14 for dest in ("KCVG", "KLAX")} if mode != "basic" else {}
            assert cargo_supply.published_frequencies(con, at, routes=routes) == timed
            con.execute("UPDATE soc_operating_mode SET mode='legacy'")
            assert not list(rot.opportunities(con, day, day, app.FLEET))
            assert all(not r.get("rotation_opportunities") for r in app.commercial_connectivity(con, at))
            con.execute("UPDATE soc_operating_mode SET mode='soc'")
        assert observer.post(URL + "/rotation", json=dict(action="archive", id=a["id"]), headers=headers).status_code == 403
        stale = staff.post(URL + "/rotation", json=dict(action="deactivate", id=a["id"], version=0), headers=headers)
        assert stale.status_code == 409
        impossible = dict(terms_a, legs=[terms_a["legs"][0], dict(terms_a["legs"][1], turn=1440)])
        if mode != "basic":
            invalid = json_ok(staff.post(URL + "/rotation", headers=headers,
                              json=dict(action="preview", operational=True, terms=impossible)))
            assert any("ground minutes" in warning for warning in invalid["warnings"])
        pair = []
        for client, (item, _), tail in zip((first, second), entries, frames):
            identity = f"{item['id']}:{day}:0"
            mission = json_ok(client.get("/api/scheduled-network/rotations/sector/" + identity))
            plan = dict(mission_id=mission["id"], aircraft="B77F", airframe=tail, rotation_version=item["version"],
                        soc_revision=(mission.get("soc") or mission["soc_basic"])["rev"], reserve_rotation=client is first)
            pair.append((client, plan))
        signal = Barrier(2)
        def book(args):
            client, body = args
            signal.wait(timeout=8)
            return json_ok(client.post("/api/booking", json=body))
        with ThreadPoolExecutor(2) as workers:
            bookings = list(workers.map(book, pair))
        assert len({bk["asset_id"] for bk in bookings}) == 2
        assert bookings[0]["mission"]["soc_rotation"]["stop"] == "technical"
        with closing(app.db()) as con:
            claims = con.execute("SELECT pilot,asset FROM soc_rotation_instance ORDER BY pilot IS NULL").fetchall()
            assert [row["pilot"] for row in claims] == ["PAC0002", None]
            assert not any(app.va.claim_airframe(con, reg, "B77F", "VHHH") for reg in frames)
            projected = app.commercial_connectivity(con, at)
            committed = {r["destination"]["icao"]: r["rotation_commitments"]
                         for r in projected if r.get("rotation_opportunities")}
            assert set(committed) == {"KCVG", "KLAX"}
            assert {dest: set(tails) for dest, tails in committed.items()} == {
                dest: {booking["asset_id"]} for dest, booking in zip(("KCVG", "KLAX"), bookings)}
            assert all(allocation["aircraft"] == "B77F"
                       for tails in committed.values() for allocation in tails.values())
            assert cargo_supply.published_frequencies(con, at, routes=projected) == timed
            assert not cargo_supply.published_frequencies(con, at+1440*60, routes=projected)
        deactivated = json_ok(staff.post(URL + "/rotation", headers=headers,
                                        json=dict(action="deactivate", id=a["id"], version=a["version"])))
        assert deactivated["status"] == "inactive"
        with closing(app.db()) as con:
            assert rot.instance(con, f"{a['id']}:{day}")["status"] == "active"
            remaining = app.commercial_connectivity(con, at)
            only_committed = next(r for r in remaining if r["id"] == "ROT-LANE:VHHH:KCVG:")
            assert set(only_committed["rotation_commitments"]) == {bookings[0]["asset_id"]}
            assert only_committed["rotation_frequency"] == 0
            assert not only_committed["rotation_daily_available"] and not only_committed["rotation_opportunities"][0]["published"]
            assert cargo_supply.published_frequencies(con, at, routes=remaining) == {
                lane: rate for lane, rate in timed.items() if lane[1] == "KLAX"}
        for client, booking in zip((first, second), bookings):
            json_ok(client.delete("/api/booking", json=dict(requested_at=booking["requested_at"])))
        with closing(app.db()) as con:
            assert con.execute("SELECT COUNT(*) FROM soc_rotation_instance").fetchone()[0] == 0
            assert not any(r.get("rotation_commitments") for r in app.commercial_connectivity(con, at))
        archived = json_ok(staff.post(URL + "/rotation", headers=headers, json=dict(action="archive",
                           id=a["id"], version=deactivated["version"])))
        assert archived["status"] == "archived"
        copied = json_ok(staff.post(URL + "/rotation", headers=headers, json=dict(action="duplicate",
                         id=a["id"], version=archived["version"], terms=terms_a)))
        assert copied["status"] == "draft" and copied["id"] != a["id"]
    print(f"ok {mode} rotations, independent claims, shared schedule, and legacy rollback")



def exercise_cargo(app):
    from flightgen import fly
    from otto_fixtures import stock
    from tracker import FlightRecorder
    import cargo_network
    import cargo_revenue
    import warehouses

    now = datetime.now(UTC)
    day = now.date()
    at = datetime.combine(day, datetime.min.time(), UTC).timestamp()+60
    with patch.object(app.time, "time", return_value=at) as clock:
        staff, pilot, other, _, _ = setup(app)
        endpoint = "/api/staff/features"
        state = json_ok(staff.get(endpoint))
        setting = next(item for item in state["features"] if item["id"] == "unified_persistent_cargo")
        json_ok(staff.post(endpoint, headers={"X-Staff-Feature-Confirmation":state["confirmation"]}, json=dict(
            id=setting["id"], revision=setting["revision"], enabled=True, confirmed=True, reason="Isolated rotation test")))
        refs, headers = services(app, staff, day, "basic")
        (defined, _), _ = definitions(staff, refs, headers, day)
        (tail, sid, awb), = stock(app, 1, now=at, destination="KCVG")
        stock(app, 1, now=at, origin="PANC", destination="KCVG")
        identity = f"{defined['id']}:{day}"

        def mission(step):
            return json_ok(pilot.get(f"/api/scheduled-network/rotations/sector/{identity}:{step}"))

        def book(step, ids):
            m = mission(step)
            return json_ok(pilot.post("/api/booking", json=dict(
                mission_id=m["id"], aircraft="B77F", airframe=tail, cargo_transfer_ids=ids,
                soc_revision=m["soc_basic"]["rev"], rotation_version=defined["version"], reserve_rotation=True)))

        def file(booking):
            json_ok(pilot.post("/api/acars/app/start", json=dict(source="MSFS", requested_at=booking["requested_at"])))
            dep = booking["mission"]["origin"]["icao"]
            arr = booking["mission"]["destination"]["icao"]
            runways = app.analysis.runways(app.RESOURCE_DATA)
            rec = FlightRecorder(booking)
            for sample in fly(dep, runways[dep][0][0], arr, runways[arr][0][0], t0=clock.return_value,
                              zfw=round(app.FLEET["B77F"]["mtow_lbs"]*.55), fuel0=200_000):
                rec.update(sample)
            clock.return_value = rec.last.t + 1
            json_ok(pilot.post("/api/acars/app/complete", json=dict(source="MSFS", record=rec.export(),
                                                                 requested_at=booking["requested_at"])))
            report = json_ok(pilot.post("/api/pirep", json={}))
            assert report["status"] in ("Delivered", "Delivered late"), report["status"]
            if report["review_status"] == "Pending":
                json_ok(staff.post(f"/api/staff/reviews/{report['id']}", json={"action":"accept"}))
            return report

        first = book(0, [sid])
        assert first["dispatch"]["shipments"][0]["awb"] == awb
        file(first)
        with closing(app.db()) as con, con:
            status = cargo_revenue.diagnostic(con, sid)
            assert status["station"] == "PANC" and status["awb"] == awb
            assert status["status"] == "BOOKED" and status["recognized_cents"] == 0
            deck = warehouses.onboard_cargo(con)
            assert deck[sid]["registration"] == tail
            assert not any(r["id"] == sid for r in cargo_network.waiting_transfers(con, "PANC", clock.return_value))
            con.execute("UPDATE soc_operating_mode SET mode='legacy'")
        assert json_ok(pilot.get("/api/bootstrap"))["soc_rotations_continuing"]
        assert pilot.get(f"/api/scheduled-network/rotations/sector/{identity}:1").status_code == 409
        clock.return_value += 90*60+2
        assert other.get(f"/api/scheduled-network/rotations/sector/{identity}:1").status_code == 409
        onward = book(1, [])
        assert [row["awb"] for row in onward["dispatch"]["shipments"]] == [awb]
        with closing(app.db()) as con:
            assert warehouses.onboard_cargo(con)[sid]["station"] == "PANC"
        def ulds(booking):
            return sorted((unit["unit"], unit["weight_lbs"], unit["pieces"]) for unit in booking["dispatch"]["positions"])
        assert ulds(onward) == ulds(first)
        json_ok(pilot.delete("/api/booking", json=dict(requested_at=onward["requested_at"])))
        onward = book(1, [])
        result = file(onward)
        with closing(app.db()) as con:
            status = cargo_revenue.diagnostic(con, sid)
            assert status["status"].startswith("DELIVERED")
            assert (status["station"], status["awb"], status["remaining_cents"]) == ("KCVG", awb, 0), status
            assert len(status["effects"]) == 1
            assert sid not in warehouses.onboard_cargo(con)
            assert con.execute("SELECT status FROM soc_rotation_instance WHERE id=?", (identity,)).fetchone()[0] == "completed"
            assert con.execute("SELECT payload FROM soc_rotation_execution WHERE report=?", (result["id"],)).fetchone()[0] == 4000
    print("ok human ACARS through freight, technical custody, reserve and retry, legacy rollback, final settlement")


def isolated(folder):
    os.environ["PAC_DATA_DIR"] = str(folder)
    os.environ["PAC_STAGING"] = "1"
    shutil.copy2(ROOT / "data/runways.json", folder)
    import app
    return app


if __name__ == "__main__":
    import subprocess
    import sys

    if len(sys.argv) > 1:
        with tempfile.TemporaryDirectory(prefix="pac-soc-rot-") as directory:
            app = isolated(Path(directory))
            exercise_cargo(app) if sys.argv[1] == "cargo" else exercise(app, sys.argv[1])
    else:
        for mode in ("basic", "advanced", "mixed", "cargo"):
            subprocess.run([sys.executable, __file__, mode], check=True)
