"""Financial interval, rollback, lineage and historical controls on isolated SQLite."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3

import pytest

import cargo_network
import cargo_revenue as revenue
from tools.cargo_revenue_impact import inspect


def open_db(path):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    return con


def terms(sid, *, cents=100_001, root="root", weight=1000):
    return dict(shipment_id=sid, root_id=root, model="tariff", origin="ORIG", destination="DEST",
                basis_nm=100, rate=2, chargeable_kg=500, weight_lbs=weight, maximum_cents=cents,
                provenance="native_order")


def plan(lo, hi, *, contract=None):
    t = contract or terms("proof")
    return dict(tariff=2, lines=[dict(id=t["shipment_id"], awb="synthetic", weight_lbs=t["weight_lbs"],
                                    kind="unpaid", terms=t, lower=lo, upper=hi)])


def settle(path, op, quote, *, multiplier=1, payload_lbs=None):
    with closing(open_db(path)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        return revenue.settle(con, op, quote, multiplier=multiplier, payload_lbs=payload_lbs)["revenue_cents"]


def test_sectors_reverse_retry_and_concurrency(tmp_path):
    path = tmp_path / "logbook.db"
    with closing(open_db(path)) as con, con:
        revenue.migrate(con)
        revenue.migrate(con)
    first = settle(path, "PIREP:1", plan(0, 300_000))
    assert first == 30_000
    assert settle(path, "OTTO:out-of-order", plan(700_000, 1_000_000)) == 30_000
    assert settle(path, "PIREP:wrong-direction", plan(700_000, 200_000)) == 0
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda op: settle(path, op, plan(200_000, 800_000)),
                                ("OTTO:normal", "PIREP:next")))
    assert sorted(results) == [0, 40_001]
    assert settle(path, "OTTO:normal", plan(200_000, 800_000)) == results[0]
    with closing(open_db(path)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        revenue.void(con, "PIREP:1", "Authorized review")
    assert settle(path, "PIREP:1", plan(0, 300_000)) == first
    with closing(open_db(path)) as con:
        active = con.execute("SELECT SUM(amount_cents) FROM cargo_commercial_effects WHERE voided_at IS NULL").fetchone()[0]
        assert active == 100_001
        assert con.execute("SELECT COUNT(*) FROM cargo_commercial_effects WHERE voided_at IS NOT NULL").fetchone()[0] == 1


def test_split_recovery_partial_and_interrupted_settlement(tmp_path):
    path = tmp_path / "logbook.db"
    with closing(open_db(path)) as con, con:
        revenue.migrate(con)
    parent, fragment = terms("parent", cents=70_001, weight=700), terms("child", cents=30_000, weight=300)
    assert settle(path, "PIREP:first", plan(0, 1_000_000, contract=parent), payload_lbs=350) == 35_000
    with pytest.raises(RuntimeError, match="interrupt"):
        with closing(open_db(path)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            revenue.settle(con, "OTTO:restart", plan(0, 1_000_000, contract=fragment))
            raise RuntimeError("interrupt after financial writes")
    assert settle(path, "OTTO:restart", plan(0, 1_000_000, contract=fragment)) == 30_000
    assert settle(path, "PIREP:remaining", plan(0, 1_000_000, contract=parent)) == 35_001
    assert settle(path, "OTTO:again", plan(0, 1_000_000, contract=fragment)) == 0
    with pytest.raises(ValueError, match="Frozen cargo"):
        settle(path, "PIREP:tampered", plan(0, 1_000_000, contract={**parent, "maximum_cents": 700_000}))
    with closing(open_db(path)) as con:
        assert con.execute("SELECT SUM(amount_cents) FROM cargo_commercial_effects").fetchone()[0] == 100_001


def test_historical_report_uses_readonly_snapshot(tmp_path):
    path = tmp_path / "legacy.db"
    with closing(open_db(path)) as con, con:
        cargo_network.migrate(con)
        con.execute("""CREATE TABLE pireps(id INTEGER PRIMARY KEY,dep,arr,filed_at,status,detail,
            payload_lbs,revenue,cost,review_status,demo)""")
        dispatch = {"shipments": [{"awb": "SYNTHETIC", "shipment_id": "stock", "transfer": True,
                                  "weight_lbs": 1000, "awb_doc": {"vol_m3": 2}}]}
        detail = json.dumps({"dispatch": dispatch, "economics": {"freight_rate": 2}})
        con.execute("INSERT INTO pireps VALUES (1,'KCVG','KCLT',2,'Delivered',?,1000,0,500,'Accepted',0)", (detail,))
        con.execute("""INSERT INTO cargo_shipments VALUES ('stock','SYNTHETIC','ORDER:stock','source','KCVG','KCLT',
            'KCLT','DELIVERED','a','b','c',1,1000,453.6,'GENERAL','[]',NULL,NULL,NULL,'{}',1,2,NULL,NULL)""")
        con.execute("""INSERT INTO cargo_movements (shipment_id,event_key,event_type,event_time,to_station,status,details)
            VALUES ('stock','source','ORDER_RECEIVED',1,'KCVG','AT_STATION','{}')""")
        con.execute("""INSERT INTO cargo_movements (shipment_id,event_key,event_type,event_time,from_station,to_station,pirep_id,status,details)
            VALUES ('stock','pirep:1','FLIGHT_ARRIVAL',2,'KCVG','KCLT',1,'DELIVERED','{}')""")
    before = path.read_bytes()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        result = inspect(con, 1, 3)
    assert result["classifications"]["first_pickup"] == 1
    assert result["candidate_direct_tariff_cents"] == 90_719
    assert result["candidate_share_cents"] == 2036
    assert path.read_bytes() == before


def test_retained_aboard_at_commercial_destination_and_pending_review():
    quote = plan(0, revenue.SCALE)
    movement = dict(shipment_id="proof", from_station="ORIG", to_station="DEST", status="AT_STATION",
                    details=json.dumps({"otto_routing": {"technical_stop": True}}))

    def distance(origin, destination):
        return 100 if origin == "ORIG" else 40

    deferred = revenue.project(revenue.actual(quote, [movement], distance))
    assert deferred["deferred_awbs"] == 1 and deferred["unresolved_awbs"] == 0
    assert deferred["shipments"][0]["amount_cents"] is None and deferred["items"] == []
    onward = dict(movement, from_station="DEST", to_station="OTHER", details="{}")
    result = revenue.project(revenue.actual(quote, [onward], distance, continued_from={"proof": "ORIG"}))
    assert result["revenue_cents"] == 60_001
    projected = revenue.project(quote)
    pending = revenue.unposted(projected, "pending_review")
    assert pending["revenue_cents"] == 0 and pending["deferred_awbs"] == 1
    assert pending["shipments"][0]["reason"] == "pending_review" and pending["shipments"][0]["amount_cents"] is None
    assert projected["shipments"][0]["amount_cents"] == 100_001
