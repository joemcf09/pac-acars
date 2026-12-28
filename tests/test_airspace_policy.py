"""AIRSPACE-01 offline, temporal and release-policy acceptance fixtures."""

from contextlib import closing
from datetime import datetime, timezone
import json
from threading import Event, Thread
from pathlib import Path
import sqlite3
import time

import pytest

import airspace_geometry
import airspace_policy
import airspace_reference
import conflict_zones
from otto_fixtures import dispatch_body, policy, stock, submit
from test_soc_operations import setup

DATA = Path(__file__).resolve().parents[1] / "data"
SETTINGS = {"conflict_zones_enabled": True}
# Isolated simulation fixture. The recorded notice never becomes a production seed.
FAA_NOTICE = "https://www.faa.gov/air_traffic/publications/us_restrictions/KICZ_NOTAM_A0060_26_MUFH.pdf"
START = datetime(2026, 12, 28, 14, 35, tzinfo=timezone.utc).timestamp()
END = datetime(2026, 12, 29, 14, 0, tzinfo=timezone.utc).timestamp()


def catalogue(**fields):
    return dict(id="fixture", name="Fixture", state="published", revision=1, note="", prefixes=[],
                effective=START, expires=None, level="restricted", pct=0, **fields)


def rectangle(west, south, east, north):
    return [[west,south],[east,south],[east,north],[west,north],[west,south]]


def assess(points, zones, at=START, **options):
    return conflict_zones.assess(None, None, points, SETTINGS, DATA, at=at, catalogue=zones, **options)


def test_geographic_intersection():
    shape = {"type":"Polygon","coordinates":[rectangle(178,1,-178,4), rectangle(179,2,-179,3)]}
    geometry = airspace_geometry.normalize([shape])
    zone = catalogue(geometry=geometry)
    assert not assess([[2.5,179.4],[2.5,-179.4]], [zone])
    assert assess([[1.5,177],[1.5,-177]], [zone])["restricted_crossing"]
    assert not assess([[2.5,0],[2.5,4]], [zone])
    tiny = catalogue(geometry=airspace_geometry.normalize([
        {"type":"Polygon","coordinates":[rectangle(.051,-.01,.053,.01)]}]))
    assert assess([[0,0],[0,.15]], [tiny])["level"] == "restricted"
    caution = dict(tiny, id="caution", level="caution", pct=20)
    assert assess([[0,0],[0,.15]], [caution, tiny])["pct"] == 0
    assert assess([[0,0],[0,.15]], [dict(caution,id="lower",pct=10),caution])["pct"] == 20
    bounded = dict(tiny, lower_ft=28000, upper_ft=32000, expires=START+600)
    assert assess([[0,0],[0,.15]], [bounded])["altitude_uncertain"] == ["fixture"]
    assert not assess([[0,0],[0,.15]], [bounded], altitude_ft=34000)
    airport = dict(icao="TEST", lat=0, lon=.052, elev_ft=100)
    assert not conflict_zones.airport_matches(airport, [bounded], conflict_zones.index_for([bounded]))
    assert conflict_zones.airport_matches(dict(airport, elev_ft=None), [bounded],
                                          conflict_zones.index_for([bounded]))

    assert not assess([[0,0],[0,.15]], [bounded], at=START+600)
    assert assess([[0,0],[0,.15]], [dict(bounded, expiry_mode="hold")], at=START+600)
    assert assess([[0,0,29000,START],[0,.15,31000,START+60]], [bounded],
                  end_at=START+60, recorded=True)
    assert not assess([[0,0,10000,START],[0,.15,11000,START+60]], [bounded],
                      end_at=START+60, recorded=True)


def test_habana_fir_offline(tmp_path):
    refs = airspace_reference.library(tmp_path, DATA, {})
    assert sum(item["kind"] == "country" for item in refs.values()) >= 260
    assert refs["sector:ADR"]["kind"] == "sector"
    assert any(item["source_components"] > 1 for item in refs.values() if "source_components" in item)
    habana = refs["fir:MUFH"]
    assert habana["license"] == "CC BY-SA 4.0"
    zone = dict(catalogue(geometry=habana["geometry"], source_url=FAA_NOTICE), expires=END)
    # No Cuban airport or land polygon is involved. The route crosses the western oceanic area.
    assert assess([[22.2,-88],[23.3,-84.3]], [zone])["restricted_crossing"]
    assert not assess([[27,-85],[28,-79]], [zone])
    assert not assess([[22.2,-88],[23.3,-84.3]], [zone], at=END)
    assert not assess([[22.2,-88],[23.3,-84.3]], [zone], at=START-1)


def test_revision_migration_and_backup(tmp_path):
    file = tmp_path/"live.db"
    legacy = conflict_zones.legacy_zones(dict(SETTINGS, conflict_zone_overrides={"haiti":{"pct":32}}))
    with closing(sqlite3.connect(file)) as con, con:
        for _ in range(2):
            airspace_policy.migrate(con, legacy, conflict_zones.legacy_geometry(str(DATA)))
        assert len(airspace_policy.history(con)) == 21
        assert airspace_policy.history(con, "haiti")[0]["pct"] == 32
        for effective, expiry in [(START,START+300), (START+200,START+600)]:
            airspace_policy.append(con, dict(catalogue(airports=["MUFH"]), effective=effective, expires=expiry),
                                   "published","test","publish")
        active = airspace_policy.revisions(None, con)
        assert any(zone["id"] == "fixture" for zone, _, _ in airspace_policy.intervals(active, START+500, START+500))
        assert not any(zone["id"] == "fixture" for zone, _, _ in airspace_policy.intervals(active, START+600, START+600))
        con.commit()
        with closing(sqlite3.connect(tmp_path/"backup.db")) as backup:
            con.backup(backup)
            assert airspace_policy.history(backup, "fixture") == airspace_policy.history(con, "fixture")


def test_staff_publish_blocks_stale_otto_release():
    import app

    staff, *_ = setup(app, enforce_airframes=True)
    studio = "/api/staff/airspace"
    headers = {"X-Otto-Confirmation": policy(staff, True, 20)}
    assert staff.post(studio+"/enforcement", json={"enabled":True}).status_code == 200
    assert staff.get(studio+"?library=MUFH").json["entries"][0]["id"] == "fir:MUFH"
    routing = "1" * 32
    with closing(app.db()) as con, con:
        con.execute("""INSERT INTO otto_preferred_route
            (id,origin,destination,types,data,status,is_default,version,created,updated,validated,actor)
            VALUES (?,'VHHH','PANC','[]',?,'active',0,1,0,0,0,'PAC0001')""",
            (routing, json.dumps(dict(name="Synthetic route", fixes=[], route=""))))
    reg = stock(app, 1, now=int(time.time()))[0]
    body = dispatch_body("PAC7001", reg)
    _, reviewed = submit(staff, headers["X-Otto-Confirmation"], body, commit=False)
    response = staff.post(studio+"/prepare", json=dict(name="Isolated VHHH check", level="restricted",
                                                        airports=["VHHH"], source_reference="Test only"))
    assert response.status_code == 200, response.json
    draft = response.json
    assert staff.post(studio+"/publish", json=draft).status_code == 400
    response = staff.get(studio+f"?impact={draft['id']}&revision={draft['revision']}")
    assert response.status_code == 200, response.json
    assert "VHHH" in response.json["impact"]["airports"]
    # Hold the same write lock that serializes publication and dispatch release.
    # Start the real release while a new revision is written but uncommitted.
    dispatched, result = Event(), {}
    cookies = staff.get_cookie(app.app.config["SESSION_COOKIE_NAME"])

    def attempt_release():
        with app.app.test_client() as dispatcher:
            dispatcher.set_cookie(cookies.key, cookies.value)
            dispatched.set()
            result["release"] = dispatcher.post(
                "/api/staff/otto/dispatch", headers=headers,
                json=dict(body, action="commit", review=reviewed["review"], request_key="airspace-test"))

    with closing(app.db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        latest = airspace_policy.history(con, draft["id"])[0]
        airspace_policy.append(con, dict(latest, effective=time.time()), "published", "test", "publish")
        thread = Thread(target=attempt_release)
        thread.start()
        assert dispatched.wait(5)
    thread.join(15)
    assert not thread.is_alive()
    release = result["release"]
    assert release.status_code == 409, release.json
    assert "restricted" in str(release.json).lower()
    preferred = staff.get("/api/staff/otto/routings?airspace=" + routing)
    assert preferred.status_code == 200, preferred.json
    assert preferred.json["assessments"][routing]["restricted_airport"]
    assert staff.post(studio+"/refresh", json={"source":"fir","dataset":{"metadata":{}}}).status_code == 400
    assert staff.get(studio+"?library=MUFH").json["entries"][0]["id"] == "fir:MUFH"
    with closing(app.db()) as con:
        assert con.execute("SELECT COUNT(*) FROM otto_flights").fetchone()[0] == 0

    # Exercise normal reviewed publication without introducing live/production data.
    result = staff.post(studio+"/prepare", json=dict(name="Historical fixture", level="caution",
                                                      boundaries=["fir:MUFH"], pct=10))
    assert result.status_code == 200, result.json
    draft = result.json
    result = staff.get(studio+f"?impact={draft['id']}&revision={draft['revision']}")
    assert result.status_code == 200, result.json
    result = staff.post(studio+"/publish", json={**draft,"approval":result.json["approval"]})
    assert result.status_code == 200, result.json
