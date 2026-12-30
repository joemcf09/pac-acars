"""Exercise station operations through authenticated APIs in isolated PAC databases."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from threading import Event
import json
import time

import pytest

from otto_fixtures import dispatch_body, policy, stock, submit
from test_staff_schedules import PASSWORD, json_ok

BASE = "/api/staff/cargo-demand"
REASON = "Isolated warehouse acceptance"


class Staff:
    def __init__(self, client):
        self.client = client

    def preview(self, code, **action):
        return json_ok(self.post(code, action))

    def execute(self, code, reviewed):
        return self.post(code, {"preview": reviewed["token"], "reason": REASON, "confirmed": True})

    def current(self):
        return json_ok(self.client.get(BASE+"/management"))

    def post(self, code, data):
        return self.client.post(f"{BASE}/airport/{code}/inventory", json=data,
                                headers={"X-Cargo-Confirmation": self.current()["confirmation"]})

    def inspect(self, code):
        return json_ok(self.client.get(f"{BASE}/airport/{code}/inventory"))

    def save(self, overrides):
        previous = self.current()
        return json_ok(self.client.post(BASE+"/management",
            headers={"X-Cargo-Confirmation": previous["confirmation"]},
            json=dict(action="save", revision=previous["revision"], edits={"overrides": overrides})))


@pytest.fixture
def station(tmp_path, monkeypatch):
    import app
    import cargo_markets
    import cargo_orders
    import cargo_tariffs
    import commodity_catalog

    monkeypatch.setattr(app, "DB_PATH", tmp_path/"station.sqlite")
    options = dict(app.DEFAULT_SETTINGS, volumetric_loading=True, enforce_airframes=True,
                   enforce_pilot_location=False, enforce_ranks=False, require_type_ratings=False,
                   require_release_signature=False, **{cargo_orders.SETTING:True, commodity_catalog.SETTING:True,
                                                        cargo_tariffs.SETTING:True})
    monkeypatch.setattr(app, "SETTINGS_PATH", tmp_path/"settings.json")
    app.SETTINGS_PATH.write_text(json.dumps(options))
    owner = Staff(app.app.test_client())
    json_ok(owner.client.post("/api/auth/setup", json={"password":PASSWORD}))
    shares = dict.fromkeys(cargo_markets.REGION_NAMES, 0) | {"NA":70, "EU":20, "AS":10}
    profile = {"capacity_lbs":200_000, "organic_export_enabled":True, "organic_export_lbs_day":75_000,
               "organic_export_distribution":shares, "organic_export_gateways":["PANC"],
               "organic_export_justification":REASON}
    return app, owner, options, profile


def restrict_network(app, monkeypatch, *keys):
    allowed = set(keys)
    connectivity = app.commercial_connectivity
    monkeypatch.setattr(app, "commercial_connectivity", lambda con, now: [row for row in connectivity(con, now)
                                                                          if row["id"] in allowed])


def test_vhhh_stock_to_half_and_ceiling(station, monkeypatch):
    import cargo_network
    import cargo_orders
    import cargo_track

    app, owner, _, profile = station
    restrict_network(app, monkeypatch, "PAC7001", "PAC6003", "PAC1419", "PAC1022")
    owner.save({"VHHH":profile})
    now = time.time()
    stock(app, 4, now=now, weight_lbs=8_000)
    with closing(app.db()) as con:
        clock = cargo_orders._stock_clock(con)
    half = owner.preview("VHHH", action="stock")
    preview = half["preview"]
    assert preview["inventory"]["occupancy_pct"] == 16
    assert preview["requested_lbs"] == 100_000 and preview["maximum_additional_lbs"] == 68_000
    assert set(preview["destination_lbs"]) == {"NA","EU","AS"}, preview
    filled = json_ok(owner.execute("VHHH", half))["result"]
    assert 95_000 <= filled["after"]["physical_lbs"] <= 100_000, json.dumps(filled)
    assert set(filled["regions"]) == {"NA","EU","AS"}
    assert sum(filled["regions"].values()) == filled["lbs"]
    assert json_ok(owner.execute("VHHH", half))["replayed"]
    ceiling = owner.preview("VHHH", action="stock", mode="ceiling")
    assert ceiling["preview"]["requested_lbs"] == 170_000
    result = json_ok(owner.execute("VHHH", ceiling))["result"]
    assert 165_000 <= result["after"]["physical_lbs"] <= 170_000, json.dumps(result)
    assert result["shortfall_lbs"] >= 0
    # One pound of space cannot admit a complete commercial shipment.
    tiny = owner.preview("VHHH", action="stock", mode="pounds",
                         target=int(result["after"]["physical_lbs"])+1)
    assert json_ok(owner.execute("VHHH", tiny))["result"]["awbs"] == 0
    with closing(app.db()) as con:
        assert cargo_orders._stock_clock(con) == clock
        assert not con.execute("SELECT 1 FROM cargo_commercial_effects").fetchone()
        rows = con.execute("""SELECT s.*,t.provenance,json_extract(m.details,'$.manual_stock.operation') operation,
            json_extract(m.details,'$.organic_export_lbs') organic
            FROM cargo_shipments s JOIN cargo_movements m ON m.shipment_id=s.id
            LEFT JOIN cargo_commercial_terms t ON t.shipment_id=s.id WHERE json_type(s.data,'$.manual_stock')='object'""").fetchall()
        assert len(rows) == filled["awbs"]+result["awbs"]
        assert any(row["provenance"] for row in rows)
        for row in rows:
            data = json.loads(row["data"])
            assert data["manual_stock"]["actor"] == "PAC0001" and row["operation"] == data["manual_stock"]["operation"]
            assert row["organic"] is None and "organic_export_path" not in data
            assert row["destination"] in {"PANC","LIMC","RKSI"}
            assert data["strategic_export_path"][-1] == row["destination"]
            assert cargo_network.eligible_sector(app.ROUTES.values(), "VHHH", row["destination"], row["destination"], data)[0]
    blocked = owner.preview("ZHCC", action="stock", mode="pounds", target=50_000)
    assert blocked["preview"]["eligible_destinations"] == 0
    assert json_ok(owner.execute("ZHCC", blocked))["result"]["awbs"] == 0
    stock(app, 1, now=now, origin="VHHH", weight_lbs=8_000)
    full = owner.preview("VHHH", action="stock", mode="ceiling")
    assert full["preview"]["maximum_additional_lbs"] == 0
    assert json_ok(owner.execute("VHHH", full))["result"]["awbs"] == 0
    print("VHHH inventory", 32_000, filled["after"]["physical_lbs"], result["after"]["physical_lbs"])

    clearing = owner.preview("VHHH", action="clear")
    observed = json_ok(owner.execute("VHHH", clearing))["result"]
    assert observed["after"]["physical_lbs"] == 0 and observed["awbs"] > 4
    with closing(app.db()) as con:
        assert cargo_orders._stock_clock(con) == clock
        shipment = cargo_track.lookup(con, rows[0]["awb"])
        assert shipment["status_text"] == "Withdrawn from PAC station inventory"
        assert all(REASON not in event["note"] for event in shipment["events"])
    owner.save({"VHHH":profile | {"organic_export_distribution":dict.fromkeys(profile["organic_export_distribution"], 0)
                                  | {"AS":100}}})
    restock = json_ok(owner.execute("VHHH", owner.preview(
        "VHHH", action="stock", mode="pounds", target=24_000)))["result"]
    assert restock["awbs"] and set(restock["regions"]) == {"AS"}


def test_clear_protects_existing_custody_and_records(station):
    app, owner, _, _ = station
    now = time.time()
    native = [item[1] for item in stock(app, 9, now=now, origin="KCVG", destination="KLAX", aircraft="B738F")]
    transfers = [item[1] for item in stock(app, 3, now=now, origin="VHHH", destination="KLAX")]
    unrelated = stock(app, 1, now=now, origin="PANC")[0][1]
    with closing(app.db()) as con, con:
        con.execute("UPDATE cargo_shipments SET status='BOOKED',reserved_booking_key='booking' WHERE id=?", (native[1],))
        con.execute("UPDATE cargo_shipments SET claimed_by='PAC0001',claimed_until=? WHERE id=?", (now+3600,native[2]))
        for sid, flag in zip(native[3:8], ("interline","contract_id","recovery","campaign_id","humanitarian")):
            if flag == "interline":
                con.execute("UPDATE cargo_shipments SET booking_key='INTERLINE:test' WHERE id=?", (sid,))
            else:
                con.execute("UPDATE cargo_shipments SET data=json_set(data,?,1) WHERE id=?", ("$."+flag, sid))
        pirep = con.execute("""INSERT INTO pireps(pilot_id,dep,arr,filed_at,category,status,payload_lbs,review_status,demo)
            VALUES ('PAC0001','VHHH','KCVG',?,'Scheduled','Delivered',4000,'Accepted',0)""",(now,)).lastrowid
        con.execute("INSERT INTO cargo_commercial_operations VALUES (?,'settled','{}')", ("PIREP:"+str(pirep),))
        con.executemany("UPDATE cargo_shipments SET current_station='KCVG' WHERE id=?", [(sid,) for sid in transfers])
        for sid in transfers[:2]:
            con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,from_station,to_station,
                pirep_id,status,details) VALUES (?,?,'FLIGHT_ARRIVAL',?,'VHHH','KCVG',?,'AT_STATION','{}')""",
                (sid, "fixture-arr:"+sid, now+1, pirep))
        con.execute("""INSERT INTO cargo_commercial_effects(operation,shipment_id,lower_bound,upper_bound,amount_cents,recorded_at)
            VALUES (?,?,0,500000,15000,?)""", ("PIREP:"+str(pirep),transfers[1],now))
        initial = con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0]
        effects = con.execute("SELECT * FROM cargo_commercial_effects").fetchall()

    reviewed = owner.preview("KCVG", action="clear")
    assert reviewed["preview"]["selected"]["awbs"] == 2
    assert reviewed["preview"]["inventory"]["eligible_transfer"]["awbs"] == 1
    assert owner.execute("KLAX", reviewed).status_code == 403
    # A booking after preview must invalidate the selection inside the writer.
    with closing(app.db()) as con, con:
        con.execute("UPDATE cargo_shipments SET reserved_booking_key='new booking',status='BOOKED' WHERE id=?", (native[8],))
    assert owner.execute("KCVG", reviewed).status_code == 409
    one = json_ok(owner.execute("KCVG", owner.preview("KCVG", action="clear")))
    assert one["result"]["awbs"] == 1
    assert owner.inspect("KCVG")["eligible_transfer"]["awbs"] == 1
    reviewed = owner.preview("KCVG", action="clear", include_transfers=True)
    assert reviewed["preview"]["transfer"]["awbs"] == 1
    two = json_ok(owner.execute("KCVG", reviewed))
    assert two["result"]["awbs"] == 1 and two["result"]["protected"]["awbs"] == 10
    assert json_ok(owner.execute("KCVG", reviewed))["replayed"]
    with closing(app.db()) as con:
        assert con.execute("SELECT COUNT(*) FROM cargo_shipments").fetchone()[0] == initial
        assert con.execute("SELECT * FROM cargo_commercial_effects").fetchall() == effects
        assert {row[0] for row in con.execute("SELECT id FROM cargo_shipments WHERE status='WITHDRAWN'")} == {native[0],transfers[0]}
        assert con.execute("SELECT status FROM cargo_shipments WHERE id=?", (unrelated,)).fetchone()[0] == "AT_STATION"
        assert con.execute("SELECT COUNT(*) FROM cargo_movements WHERE event_type='ORDER_ADMIN_WITHDRAWN'").fetchone()[0] == 2
        assert con.execute("SELECT COUNT(*) FROM cargo_movements WHERE event_type='ORDER_WITHDRAWN'").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM staff_role_audit WHERE action='cargo_station_inventory'").fetchone()[0] == 2
    retained = json_ok(owner.client.get(BASE+"/performance?days=7"))
    assert retained["administrative_withdrawn"]["awbs"] == 2 and retained["expired"]["awbs"] == 0


def test_authority_and_concurrent_stock(station, monkeypatch):
    import auth
    import company

    app, owner, options, _ = station
    restrict_network(app, monkeypatch, "PAC1022")
    with closing(app.db()) as con, con:
        for suffix, role in enumerate((None, "ceo", "scheduler", "staff_observer", "commercial", None), 2):
            pid = f"PAC{suffix:04d}"
            con.execute("INSERT INTO pilots(id,name,status,staff) VALUES (?,?,'Active',?)", (pid,pid,int(suffix==2)))
            if role:
                company.assign(con, pid, role)
        con.execute("INSERT INTO staff_role_permissions VALUES ('commercial','cargo.demand.manage')")
    for suffix in range(2,8):
        auth._set_password(f"PAC{suffix:04d}", PASSWORD)

    def sign(suffix):
        user = Staff(app.app.test_client())
        json_ok(user.client.post("/api/auth/login", json={"pilot_id":f"PAC{suffix:04d}","password":PASSWORD}))
        return user

    for suffix in (2,3):
        assert sign(suffix).inspect("KCVG")["icao"] == "KCVG"
    path = BASE+"/airport/KCVG/inventory"
    for suffix in range(4,8):
        client = sign(suffix).client
        assert client.get(path).status_code == 403
        with client.session_transaction() as session:
            session["hoppie_csrf_scope"] = "synthetic"
        assert client.post(path, headers={"X-Cargo-Confirmation":"synthetic"}, json={"action":"clear"}).status_code == 403
    assert owner.client.post(path,json={"action":"clear"}).status_code == 403

    first = owner.preview("KCVG", action="stock", mode="pounds", target=30_000)
    other = sign(3)
    second = other.preview("KCVG", action="stock", mode="pounds", target=30_000)

    def execute(user, plan):
        response = user.execute("KCVG", plan)
        return response.status_code, response.get_json()

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(execute, user, plan) for user,plan in ((owner,first),(other,second))]
        codes = [future.result()[0] for future in futures]
    assert sorted(codes) == [200,409]
    inventory = owner.inspect("KCVG")
    assert 0 < inventory["physical_lbs"] <= 30_000
    with closing(app.db()) as con:
        assert con.execute("SELECT COUNT(*) FROM staff_role_audit WHERE action='cargo_station_inventory'").fetchone()[0] == 1
    options["unified_persistent_cargo"] = False
    app.SETTINGS_PATH.write_text(json.dumps(options))
    assert owner.client.get(path).status_code == 409


def test_manually_stocked_awbs_fly_and_settle_once(station, monkeypatch):
    import analysis
    import cargo_revenue
    import otto
    from flightgen import fly
    from tracker import FlightRecorder

    app, owner, _, _ = station
    restrict_network(app, monkeypatch, "PAC1022")
    result = json_ok(owner.execute("KCVG", owner.preview(
        "KCVG", action="stock", mode="pounds", target=27_000)))["result"]
    assert result["awbs"] >= 2
    tails = ("TEST-DC04G-H", "TEST-DC04G-O")
    with closing(app.db()) as con, con:
        records = con.execute("""SELECT id,awb,gross_weight_lbs,pieces,data FROM cargo_shipments
            WHERE origin='KCVG' AND destination='KCLT' AND json_type(data,'$.manual_stock')='object'
            ORDER BY gross_weight_lbs,id LIMIT 2""").fetchall()
        assert len(records) == 2
        for row in records:
            entry = cargo_revenue.diagnostic(con, row["id"])
            assert json.loads(row["data"])["awb_doc"]["freight"] > 0
            assert entry["recognized_cents"] in (0, None)
        con.executemany("INSERT INTO airframes(reg,type,location,status) VALUES (?,'B738F','KCVG','Available')",
                        [(tail,) for tail in tails])
        assert con.execute("SELECT COUNT(*) FROM cargo_commercial_effects").fetchone()[0] == 0

    client = owner.client
    human, automatic = records
    selection = {"mission_id": "PAC1022", "aircraft": "B738F", "airframe": tails[0],
                 "cargo_transfer_ids": [human["id"]]}
    loadsheet = json_ok(client.post("/api/plan/loadsheet", json=selection))
    assert loadsheet["totals"]["weight_lbs"] == human["gross_weight_lbs"]
    booking = json_ok(client.post("/api/booking", json={**selection,
        "ofp": {"payload_lbs": loadsheet["loadsheet"]["payload"]}}))
    json_ok(client.post("/api/acars/app/start", json={"source":"MSFS","requested_at":booking["requested_at"]}))
    recorder = FlightRecorder(booking)
    runways = analysis.runways(app.DATA)
    for sample in fly("KCVG", runways["KCVG"][0][0], "KCLT", runways["KCLT"][0][0],
                      zfw=round(app.FLEET["B738F"]["mtow_lbs"]*.55), fuel0=15_000):
        recorder.update(sample)
    json_ok(client.post("/api/acars/app/complete", json={"source":"MSFS","record":recorder.export(),
                                                       "requested_at":booking["requested_at"]}))
    filed = json_ok(client.post("/api/pirep", json={}))
    if filed["review_status"] == "Pending":
        json_ok(client.post(f"/api/staff/reviews/{filed['id']}", json={"action":"accept"}))

    nonce = policy(client, True, 20)
    out_at = int(time.time()) + 180
    release_body = dispatch_body("PAC1022", (tails[1], automatic["id"], automatic["awb"]),
                                 departure=datetime.fromtimestamp(out_at, timezone.utc).isoformat())
    release, _, preview = submit(client, nonce, release_body)
    assert otto.advance(app.db, app.app.logger, lambda: out_at) == (1, 0)
    assert otto.advance(app.db, app.app.logger, lambda: preview["planned_in"]+1) == (2, 0)
    assert otto.advance(app.db, app.app.logger, lambda: preview["planned_in"]+60) == (0, 0)
    with closing(app.db()) as con:
        for row, operation in zip(records, (f"PIREP:{filed['id']}", f"OTTO:{release}")):
            entry = cargo_revenue.diagnostic(con, row["id"])
            assert (entry["awb"], entry["station"], entry["status"]) == (row["awb"], "KCLT", "DELIVERED")
            assert entry["recognized_cents"] == entry["terms"]["maximum_cents"] and entry["remaining_cents"] == 0
            assert [effect["operation"] for effect in entry["effects"]] == [operation]
            assert tuple(con.execute("SELECT gross_weight_lbs,pieces FROM cargo_shipments WHERE id=?",
                                     (row["id"],)).fetchone()) == (row["gross_weight_lbs"],row["pieces"])
    print("Manual DC-04G AWBs delivered and settled by human ACARS and Otto:", [row["awb"] for row in records])


def test_worker_and_arrival_own_the_writer(station, monkeypatch):
    import cargo_orders
    import cargo_revenue
    import otto

    app, owner, _, _ = station
    restrict_network(app, monkeypatch, "PAC1022")
    # Exercise the real worker holding its transaction while a confirmation arrives.
    reviewed = owner.preview("KCVG", action="stock", mode="pounds", target=50_000)
    running = Event()
    release_writer = Event()
    tick = cargo_orders.tick

    def pause_tick(*args, **kwargs):
        running.set()
        assert release_writer.wait(8)
        return tick(*args, **kwargs)

    with monkeypatch.context() as patch, ThreadPoolExecutor(1) as pool:
        patch.setattr(cargo_orders,"tick",pause_tick)
        worker = pool.submit(app.stock_cargo_orders, background=True, force=True, release_reservations=False)
        try:
            assert running.wait(5)
            assert owner.execute("KCVG",reviewed).status_code == 503
        finally:
            release_writer.set()
        assert worker.result()["created"] >= 0

    with closing(app.db()) as con:
        clock = cargo_orders._stock_clock(con)
    assert clock[0] > 0
    target = stock(app,1,now=time.time(),origin="KCVG",destination="KCLT",aircraft="B738F")[0]
    nonce = policy(owner.client,True,20)
    out_at = int(time.time())+180
    body = dispatch_body("PAC1022",target,departure=datetime.fromtimestamp(out_at,timezone.utc).isoformat())
    _, _, dispatch = submit(owner.client,nonce,body)
    assert otto.advance(app.db,app.app.logger,lambda:out_at) == (1,0)
    before_arrival = owner.preview("KCLT",action="clear",include_transfers=True)
    running.clear()
    release_writer.clear()
    original = cargo_revenue.settle_completion

    def pause_settlement(*args, **kwargs):
        running.set()
        assert release_writer.wait(8)
        return original(*args, **kwargs)

    with monkeypatch.context() as patch, ThreadPoolExecutor(1) as pool:
        patch.setattr(cargo_revenue,"settle_completion",pause_settlement)
        arrival = pool.submit(otto.advance,app.db,app.app.logger,lambda:dispatch["planned_in"]+1)
        try:
            assert running.wait(5)
            assert owner.execute("KCLT",before_arrival).status_code == 503
        finally:
            release_writer.set()
        assert arrival.result() == (2,0)
    with closing(app.db()) as con:
        assert cargo_orders._stock_clock(con) == clock
        row = con.execute("SELECT status,current_station FROM cargo_shipments WHERE id=?",(target[1],)).fetchone()
        assert tuple(row) == ("DELIVERED","KCLT")
        assert con.execute("SELECT COUNT(*) FROM staff_role_audit WHERE action='cargo_station_inventory'").fetchone()[0] == 0



def test_saved_gateway_and_unavailable_allocation(station, monkeypatch):
    import cargo_network
    import cargo_supply

    app, owner, _, profile = station
    restrict_network(app, monkeypatch, "PAC7001", "PAC7008")
    owner.save({"VHHH":profile})
    first = owner.preview("VHHH", action="stock", mode="pounds", target=50_000)
    assert first["preview"]["destination_lbs"] == {"NA":35_000}
    assert first["preview"]["inventory"]["strategic"]["preferred_gateways"] == ["PANC"]

    owner.save({"VHHH":profile | {"organic_export_redistribute":True}})
    assert owner.execute("VHHH", first).status_code == 409
    updated = owner.preview("VHHH", action="stock", mode="pounds", target=50_000)
    assert updated["preview"]["destination_lbs"] == {"NA":50_000}
    generated = json_ok(owner.execute("VHHH", updated))["result"]
    assert 48_000 <= generated["after"]["physical_lbs"] <= 50_000
    assert set(generated["regions"]) == {"NA"}
    with closing(app.db()) as con:
        through = con.execute("""SELECT * FROM cargo_shipments WHERE origin='VHHH' AND destination='KCVG'
            AND json_type(data,'$.manual_stock')='object'""").fetchall()
        assert through
        for row in through:
            data = json.loads(row["data"])
            assert data["strategic_export_path"] == ["PANC","KCVG"]
            assert cargo_network.eligible_sector(app.ROUTES.values(), "VHHH", "PANC", "KCVG", data)[0]
        assert cargo_supply.waiting_by_sector(con)["VHHH","PANC"] == generated["lbs"]


def test_haab_filtered_station_counts_and_distinct_awbs(station):
    app, owner, _, _ = station
    now = time.time()
    loads = stock(app, 23, now=now, origin="HAAB", destination="LIMC", weight_lbs=36_890)
    with closing(app.db()) as con, con:
        con.execute("UPDATE cargo_shipments SET reserved_booking_key='unresolved-reservation' WHERE id=?", (loads[2][1],))
        con.execute("UPDATE cargo_shipments SET claimed_by='PAC0002',claimed_until=? WHERE id=?", (now+3600, loads[3][1]))
        con.executemany("UPDATE cargo_shipments SET status='DELIVERED',updated_at=? WHERE id=?",
                        ((now if n==4 else now-8*86400, load[1]) for n, load in enumerate(loads[4:], 4)))
        con.execute("""INSERT INTO cargo_movements (shipment_id,event_key,event_type,event_time,to_station,status,details)
            VALUES (?,'haab-multiple-movements','FLIGHT_ARRIVAL',?,'HAAB','AT_STATION','{}')""", (loads[0][1], now))
    old = json_ok(owner.client.get("/api/cargo/stations"))
    assert next(r for r in old if r["icao"]=="HAAB")["shipments"]==23

    def list_at(view, **options):
        return json_ok(owner.client.get("/api/cargo/shipments", query_string=dict(
            station="HAAB", station_counts="1", view=view, **options)))

    available = list_at("opportunities")
    assert available["total"] == 2 and available["total_weight_lbs"] == 73_780
    assert next(row for row in available["station_counts"] if row["icao"] == "HAAB")["shipments"] == 2
    assert all(row["shipments"] > 0 and row["icao"] != "VHHH" for row in available["station_counts"])
    assert available["can_manage_inventory"]
    assert list_at("opportunities", availability="all")["total"] == 4
    assert list_at("delivered")["total"] == 1
    older = list_at("delivered", all="1", page=2, size=10)
    assert older["total"] == 19 and older["page"] == 2 and len(older["shipments"]) == 9
    assert next(row for row in older["station_counts"] if row["icao"] == "HAAB")["shipments"] == 19
    assert list_at("opportunities", destination="PANC")["total"] == 0

    diagnostic = owner.inspect("HAAB")
    categories = diagnostic["custody"]["categories"]
    assert categories["historical"]["awbs"] == 19 and categories["historical"]["physical_lbs"] == 0
    assert categories["claimed"]["awbs"] == categories["unresolved"]["awbs"] == 1
    assert sum(item["physical_lbs"] for item in categories.values()) == diagnostic["physical_lbs"]
    assert [row["id"] for row in diagnostic["custody"]["rows"]] == [load[1] for load in loads[:2]]
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO pilots(id,name,status,location) VALUES('PAC0002','Synthetic Observer','Active','HAAB')")
        app.company.assign(con, "PAC0002", "staff_observer")
    app.auth._set_password("PAC0002", PASSWORD)
    observer = app.app.test_client()
    json_ok(observer.post("/api/auth/login", json=dict(pilot_id="PAC0002", password=PASSWORD)))
    access = json_ok(observer.get("/api/cargo/shipments?view=opportunities&station=HAAB&station_counts=1"))
    assert not access["can_manage_inventory"] and access["total"] == 3
    assert observer.get(BASE+"/airport/HAAB/inventory").status_code == 403


def test_opportunity_stations_follow_full_filtered_inventory(station):
    app, owner, _, _ = station
    now = time.time()
    stock(app, 27, now=now, origin="HAAB", destination="LIMC")
    (_, reserved, _), = stock(app, 1, now=now, origin="KCVG", destination="LIMC")
    (_, transfer, _), = stock(app, 1, now=now, origin="PANC", destination="LIMC")
    (_, interline, awb), = stock(app, 1, now=now, origin="VHHH", destination="LIMC")
    (_, delivered, _), = stock(app, 1, now=now, origin="KJFK", destination="LIMC")
    (_, partner, _), = stock(app, 1, now=now, origin="KDFW", destination="LIMC")
    with closing(app.db()) as con, con:
        con.execute("UPDATE cargo_shipments SET reserved_booking_key='ux04-reservation' WHERE id=?", (reserved,))
        con.execute("UPDATE cargo_shipments SET current_station='KLAX',status='HELD_AT_STATION' WHERE id=?", (transfer,))
        con.execute("UPDATE cargo_shipments SET booking_key='INTERLINE:UX04' WHERE id=?", (interline,))
        con.execute("INSERT INTO bridge_inbound(bridge_id,shipment_id,awb,status,taken_at) VALUES ('UX04-INTERLINE',?,?,'taken',?)",
                    (interline, awb, now))
        con.execute("UPDATE cargo_shipments SET status='DELIVERED' WHERE id=?", (delivered,))
        con.execute("UPDATE cargo_shipments SET status='AWAITING_PARTNER' WHERE id=?", (partner,))

    root = "/api/cargo/shipments?view=opportunities&station_counts=1&size=10"
    first = json_ok(owner.client.get(root + "&page=1"))
    second = json_ok(owner.client.get(root + "&page=2"))
    all_stock = json_ok(owner.client.get(root + "&availability=all&page=3"))
    assert first["total"] == second["total"] == 29 and all_stock["total"] == 30
    assert len(first["shipments"]) == len(second["shipments"]) == 10
    assert first["station_counts"] == second["station_counts"] == [
        {"icao": "HAAB", "shipments": 27}, {"icao": "KLAX", "shipments": 1}, {"icao": "VHHH", "shipments": 1},
    ]
    assert all_stock["station_counts"] == [first["station_counts"][0], {"icao": "KCVG", "shipments": 1}, *first["station_counts"][1:]]
    assert json_ok(owner.client.get(root + "&page=1&station=KCVG"))["total"] == 0
    assert owner.inspect("KSEA")["physical_lbs"] == 0


def test_custody_distinguishes_observed_airborne_from_aged_and_orphaned_reservations(station, monkeypatch):
    app, owner, _, _ = station
    now = int(time.time())
    _, booked, booked_awb = stock(app, 1, now=now, origin="LIMC", destination="KONT", weight_lbs=7_000)[0]
    _, airborne, airborne_awb = stock(app, 1, now=now, origin="LIMC", destination="KONT", weight_lbs=9_000)[0]
    _, orphan, _ = stock(app, 1, now=now, origin="LIMC", destination="KONT", weight_lbs=5_000)[0]
    _, partner, _ = stock(app, 1, now=now, origin="LIMC", destination="KONT", weight_lbs=4_000)[0]
    at = now-4*86400
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO bookings(pilot_id,requested_at,data) VALUES('PAC0001',?,?)",
                    (at, json.dumps(dict(requested_at=at, dispatch={"shipments":[
                        dict(shipment_id=booked, awb=booked_awb),dict(shipment_id=airborne, awb=airborne_awb)]}))))
        owner_key = app.cargo_network.booking_cargo_key(dict(requested_at=at), "PAC0001")
        con.execute("UPDATE cargo_shipments SET status='BOOKED',reserved_booking_key=? WHERE id IN (?,?)", (owner_key, booked, airborne))
        con.execute("UPDATE cargo_shipments SET status='BOOKED',reserved_booking_key='orphan' WHERE id=?", (orphan,))
        con.execute("UPDATE cargo_shipments SET status='AWAITING_PARTNER' WHERE id=?", (partner,))
    monkeypatch.setattr(app, "cargo_airborne_shipments", lambda con, now: {airborne})
    payload = json_ok(owner.client.get(BASE+"/airport/LIMC/inventory?category=booked"))
    assert payload["physical_lbs"] == 16_000 and payload["admission_used_lbs"] == 25_000
    custody = payload["custody"]
    assert custody["categories"]["transit"]["lbs"] == 9_000
    assert custody["categories"]["unresolved"]["physical_lbs"] == 5_000
    assert custody["categories"]["partner"]["physical_lbs"] == 4_000
    assert custody["rows"][0]["id"] == booked and "aged booking" in custody["rows"][0]["note"]
    assert not owner.preview("LIMC", action="clear")["preview"]["selected"]["awbs"]
    with closing(app.db()) as con:
        assert con.execute("SELECT reserved_booking_key FROM cargo_shipments WHERE id=?", (booked,)).fetchone()[0] == owner_key
