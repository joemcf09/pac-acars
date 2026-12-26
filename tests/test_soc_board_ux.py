"""UTC discovery windows and global SQL sort order across dated result pages."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from unittest.mock import Mock, patch

from test_soc_discovery import NETWORK, seed_soc01
from test_soc_operations import setup, switch
from test_staff_schedules import json_ok

ROOT = Path(__file__).resolve().parents[1]
TODAY = datetime(2026, 12, 22, tzinfo=timezone.utc)
DURATION_DAY = TODAY + timedelta(days=5, hours=12)
DURATION_MINUTES = (119,120,239,240,300,301,419,420,599,600)


def seed_departures(app, published):
    fixtures = [
        (1, TODAY - timedelta(hours=10), "KCVG", "PANC"),
        (9, TODAY - timedelta(minutes=1), "KCVG", "PANC"),
        (23, TODAY, "KCVG", "PANC"),
        (103, TODAY + timedelta(hours=5), "KCVG", "PANC"),
        (900, TODAY + timedelta(days=1), "KCVG", "PANC"),
        (901, TODAY + timedelta(days=2), "KJFK", "PANC"),
        (902, TODAY + timedelta(days=3), "KCVG", "LIMC"),
        (903, TODAY + timedelta(days=6, hours=23), "KCVG", "PANC"),
        (904, TODAY + timedelta(days=7), "KCVG", "PANC"),
    ]
    fixtures.extend((n, TODAY + timedelta(hours=6, minutes=160-n), "KJFK" if n%2 else "KCVG", "LIMC" if n%3 else "PANC")
                    for n in range(105,170))
    duration_by_number = dict(enumerate(DURATION_MINUTES,810))
    fixtures.extend((n, DURATION_DAY+timedelta(minutes=n-810), "KCVG", "PANC") for n in duration_by_number)
    with closing(app.db()) as con, con:
        for i,(number,departure,origin,destination) in enumerate(fixtures,1):
            service = f"{i:032x}"
            anchor = departure.date().isoformat()
            dep = int(departure.timestamp())
            block = duration_by_number.get(number,100+i)
            arr = dep+block*60
            revision = dict(con.execute("SELECT * FROM soc_revision WHERE service=?", (published["service"],)).fetchone())
            terms = json.loads(revision["terms"])
            aircraft = "B77F" if destination == "LIMC" else "B763F"
            terms.update(name=f"Dated flight {number}", start=anchor, end=anchor,
                         numbers={str(departure.weekday()): number}, aircraft_assignment="restricted")
            terms["legs"][0].update(origin=origin, destination=destination, block=block, types=[aircraft])
            release = json.loads(revision["release"])
            release["eligible"] = [[aircraft]]
            con.execute("INSERT INTO soc_service VALUES(?,2,NULL,?,'PAC0001')", (service,dep))
            con.execute("INSERT INTO soc_revision VALUES(?,1,?,?,'published',?,?,'PAC0001',?,'Fixture')",
                        (service,anchor,anchor,json.dumps(terms),json.dumps(release),dep))
            con.execute("""INSERT INTO soc_sector VALUES(?,?,?,1,1,'PAC',?,?,?,?,?,NULL,NULL,?,'planned')""",
                        (f"{service}:{anchor}:1",service,anchor,number,origin,destination,dep,arr,json.dumps([aircraft])))


def exercise(app, published):
    staff, pilot, *_ = setup(app)
    seed_departures(app, published)
    clock = Mock(wraps=time)
    clock.time.return_value = (TODAY + timedelta(hours=2)).timestamp()
    with patch.object(app,"time",clock):
        switch(staff,"soc", source=())

        def browse(**opts):
            flights, cursor = [], None
            while True:
                query = dict(opts, **({"after":cursor} if cursor else {}))
                data = json_ok(pilot.get(NETWORK,query_string=query))
                assert len(data["flights"]) <= int(opts.get("limit",app.dated.PAGE_SIZE))
                flights.extend(data["flights"])
                cursor = data["next"]
                if not cursor:
                    assert len({flight["id"] for flight in flights}) == len(flights)
                    if "limit" in opts:
                        assert len(flights) == data["total"]
                    return flights

        def numbers(flights):
            return [f["soc"]["number"] for f in flights]

        assert "PAC9" in numbers(browse(operational="1"))
        assert "PAC1" not in numbers(browse(operational="1"))  # exactly twelve hours old
        assert "PAC900" not in numbers(browse(operational="1"))
        clock.time.return_value = (TODAY + timedelta(hours=12)).timestamp()
        assert "PAC900" in numbers(browse(operational="1"))
        assert "PAC900" not in numbers(browse(range="today"))
        clock.time.return_value = (TODAY + timedelta(hours=2)).timestamp()
        assert "PAC23" in numbers(browse(range="today")) and "PAC9" not in numbers(browse(range="today"))
        assert numbers(browse(range="tomorrow")) == ["PAC900"]
        assert "PAC901" in numbers(browse(range="next3")) and "PAC902" not in numbers(browse(range="next3"))
        assert "PAC903" in numbers(browse(range="next7")) and "PAC904" not in numbers(browse(range="next7"))
        assert numbers(browse(start="2026-12-25",end="2026-12-25")) == ["PAC902"]
        assert numbers(browse(start="2026-12-25",end="2026-12-25",q="Milan")) == ["PAC902"]
        for opts in ({"start":"2026-12-24","end":"2026-12-23"},{"start":"bogus","end":"2026-12-23"},
                     {"start":"2026-12-22","end":"2027-02-01"},{"range":"week"},{"sort":"bad"},
                     {"sort":"number","after":"123,old-cursor"}):
            assert pilot.get(NETWORK,query_string=opts).status_code == 400, opts

        for sort, key in {
            "earliest":lambda f:f["soc"]["dep"],
            "latest":lambda f:-f["soc"]["dep"],
            "number":lambda f:int(f["soc"]["number"][3:]),
            "origin":lambda f:f["origin"]["icao"],
            "destination":lambda f:f["destination"]["icao"],
            "short":lambda f:f["target_block_min"],
            "long":lambda f:-f["target_block_min"],
            "pay":lambda f:-f["target_block_min"],
            "points":lambda f:-f["reward"],
            "suggested":lambda f:-4 if f["origin"]["icao"] == "KCVG" else 0,
        }.items():
            flights = browse(sort=sort,range="today")
            assert len(flights) > app.dated.PAGE_SIZE
            def expected(f):
                return key(f), f["soc"]["dep"], f["soc"]["id"]
            assert flights == sorted(flights,key=expected), sort
        assert numbers(browse(sort="number",operational="1"))[:3] == ["PAC9","PAC23","PAC103"]
        expected = numbers(browse(sort="latest",range="today"))
        for count in (6,9,12,18,24,48):
            assert numbers(browse(sort="latest",range="today",limit=count)) == expected
        assert pilot.get(NETWORK,query_string={"limit":49}).status_code == 400

        date = DURATION_DAY.date().isoformat()
        for length, expected_minutes in {
            "under-2h":[119], "2-4h":[120,239], "4-7h":[240,300,301,419], "7-10h":[420,599], "10h-plus":[600],
            "short":[119], "medium":[120,239,240,300], "long":[301,419,420,599,600],
        }.items():
            matches = browse(length=length,start=date,end=date,sort="earliest",limit=1)
            assert [f["target_block_min"] for f in matches] == expected_minutes, length

        filters = dict(range="next7",length="7-10h",origin="KCVG",destination="PANC",
                       aircraft="B763F",division="PAC Mainline",sim="X-Plane",q="Dated flight 81",sort="latest",limit=1)
        assert numbers(browse(**filters)) == ["PAC818","PAC817"]
        assert not browse(**(filters | {"aircraft":"B738F"}))
        assert not browse(**(filters | {"sim":"MSFS"}))

        clock.time.return_value = (TODAY + timedelta(days=1)).timestamp()
        assert numbers(browse(range="today")) == ["PAC900"]
        assert numbers(browse(range="tomorrow")) == ["PAC901","PAC103"]  # includes the preserved SOC-01 fixture
        legacy = json_ok(pilot.get(NETWORK,query_string={"date":"2026-12-23"}))
        assert set(legacy).issuperset({"mode","flights","next"}) and numbers(legacy["flights"]) == ["PAC900"]
        switch(staff,"legacy")
        assert json_ok(pilot.get(NETWORK,query_string={"operational":"1"})) == {"mode":"legacy","flights":[],"next":None}
    print("ok UTC boundaries, grace, presets, custom validation, ranking and stable pagination on every sort")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc-board-") as folder:
        data = Path(folder)
        os.environ["PAC_DATA_DIR"] = folder
        shutil.copy2(ROOT/"data/runways.json",data)
        published = seed_soc01(data/"logbook.db")
        import app
        exercise(app,published)
