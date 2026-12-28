"""Evidence-backed transfer regressions and authorization on an isolated PAC database."""

from contextlib import closing
import json
import sqlite3
import time
from uuid import uuid4

import pytest

from test_soc_operations import setup


def test_otto_dispatch_reads_weight_history_on_its_transaction(tmp_path, monkeypatch):
    import app as A
    from otto_fixtures import dispatch_body, policy, stock, submit

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "otto.sqlite")
    monkeypatch.setattr(A, "_DOW_CACHE", {})
    staff, *_ = setup(A)
    confirmation = policy(staff, True, 3)
    frame, = stock(A, 1, now=time.time(), origin="KCVG", destination="KCLT", aircraft="B738F")
    lookup = A._learned_dow
    checked = set()

    def read_weight(code, pilot, *, con=None):
        assert con is not None and con.in_transaction
        checked.add(pilot)
        return lookup(code, pilot, con=con)

    monkeypatch.setattr(A, "_learned_dow", read_weight)
    submit(staff, confirmation, dispatch_body("PAC1022", frame))
    assert checked == {"PAC0001", ""}


def warehouse(con, sid, awb, units, *, gross=41_299, metadata=None, status="AT_STATION", source=None):
    source = source or "ORDER:" + sid
    data = {"shipment_id": sid, "awb": awb, "cargo_source_awb": sid,
            "contents": "Express parcels", "service": "GENERAL", "pieces": 381,
            "weight_lbs": gross if metadata is None else metadata, "unit_details": units,
            "destination": {"icao": "PANC"}, "shipper": {"name": "Fixture"},
            "consignee": {"name": "Fixture"}, "shc": ["GEN"], "deliver_h": 6,
            "awb_doc": {"vol_m3": 30}}
    con.execute("""INSERT INTO cargo_shipments(id,awb,source_awb,booking_key,origin,destination,current_station,status,
        shipper,consignee,commodity,pieces,gross_weight_lbs,handling,data,created_at,updated_at)
        VALUES (?,?,?,?,'KDFW','PANC','KDFW',?,'Fixture','Fixture','Express parcels',381,?,'[]',?,1,1)""",
        (sid, awb, sid, source, status, gross, json.dumps(data)))
    con.execute("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,to_station,status,details)
        VALUES (?,?,'ORDER_RECEIVED',1,'KDFW','AT_STATION',?)""",
        (sid, "order:" + sid, json.dumps({"weight_lbs": gross, "pieces": 381})))
    return dict(con.execute("SELECT * FROM cargo_shipments WHERE id=?", (sid,)).fetchone(), data=data)


def pieces(weights):
    return [{"weight_lbs": weight, "pieces": count, "unit": f"PMC{index}",
             "pos": f"M{index+1}"} for index, (weight, count) in enumerate(zip(weights, (180, 201)))]


def test_exact_pac1471_equivalent_human_and_otto():
    import app as A
    import cargo_network
    import cargo_orders
    import dispatch
    import otto_cargo

    awb = "901-29148254"
    mission = dict(A.ROUTES["PAC1471"], **{cargo_orders.SETTING: True})
    mission = cargo_orders.empty_offer(mission)
    now = time.time()
    booking = dict(mission=mission, aircraft="B763F", flight_number="PAC1471", requested_at=now,
                   manifest_seed="manifest-reconciles", ofp=None)
    captain = {"id": "PAC0001", "name": "Synthetic"}
    with closing(A.db()) as con, con:
        valid = warehouse(con, "1" * 32, awb, pieces([20_000.5, 21_298.5]))
        invalid = warehouse(con, "2" * 32, "901-29148265", pieces([20_000, 21_298]))
        duplicate = warehouse(con, "3" * 32, "901-29148276", pieces([20_000, 21_299]))
        duplicate["data"]["unit_details"][1]["unit"] = "PMC0"
        con.execute("UPDATE cargo_shipments SET data=? WHERE id=?", (json.dumps(duplicate["data"]), duplicate["id"]))
        routes = list(A.ROUTES.values())
        human_excluded, otto_excluded = [], []
        human = cargo_network.transfer_options(con, "KDFW", "PANC", routes, now=now, mission=mission, blocked=human_excluded)
        otto = otto_cargo.shipments(con, "KDFW", "PANC", routes, now, otto_cargo.ROUTE_COMPATIBLE,
                                  mission=mission, blocked=otto_excluded)
        assert [item["id"] for item in human] == [item["id"] for item in otto] == ["1" * 32]
        assert human_excluded == otto_excluded
        for selection in (human, otto, A.automatic_cargo(con, mission, "B763F", room=111000, now=now)):
            data = A.build_dispatch_with_transfers(dict(booking), selection, room_lbs=111000, captain=captain)
            shipment, = data["shipments"]
            assert shipment["awb"] == awb and shipment["pieces"] == 381
            assert data["totals"]["weight_lbs"] == shipment["weight_lbs"] == 41_299
            assert sum(unit["weight_lbs"] for unit in shipment["unit_details"]) == 41_299
            assert len(shipment["unit_details"]) > len(valid["data"]["unit_details"])
        with pytest.raises(ValueError, match=r"901-29148265.*recorded 41299.*stored 41298"):
            cargo_network.selected_transfers(con, ["2" * 32], "KDFW", "PANC", routes, mission=mission)
        with pytest.raises(ValueError, match=r"901-29148276.*duplicate"):
            otto_cargo.shipments(con, "KDFW", "PANC", routes, now, otto_cargo.ROUTE_COMPATIBLE,
                                 shipment_ids=["3" * 32], mission=mission)
        with pytest.raises(ValueError, match="missing|no stored"):
            dispatch.attach_transfers({}, [dict(valid, data=dict(valid["data"], unit_details=[]))], booking)


def test_audit_manifest_repair_atomic_and_reversible(tmp_path, monkeypatch):
    import app as A
    import cargo_reconciliation as R

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "repair.sqlite")
    staff, pilot, *_ = setup(A)
    endpoint = "/api/staff/cargo-demand/integrity"
    assert pilot.get(endpoint).status_code == 403
    names = ["901-29148254", "901-29148265"]
    values = pieces([20_000.5, 21_298.5])
    with closing(A.db()) as con, con:
        for index, awb in enumerate(names):
            warehouse(con, str(index), awb, values, metadata=40_000)
        warehouse(con, "protected", "901-29148276", values, metadata=40_000, status="BOOKED")
        warehouse(con, "closed", "901-29148280", values, metadata=40_000, status="DELIVERED")
        warehouse(con, "empty", "901-29148291", [])
        before = list(con.iterdump())
        assert R.inspect(con, time.time())["summary"]["classifications"] == {
            "Repairable": 2, "Protected": 1, "Historical": 1, "Incomplete": 1}
        assert before == list(con.iterdump())
        archive = {"awb": "901-49999991", "weight_lbs": 125.5, "pieces": 2}
        con.execute("INSERT INTO pireps(filed_at,status,detail) VALUES (1,'Delivered',?)",
                    (json.dumps({"dispatch": {"origin": {"icao": "KDFW"}, "shipments": [archive],
                        "positions": [dict(archive, pos="M1")]}}),))
        report = R.inspect(con, time.time())
        assert report["summary"]["archive_only_awbs"] == 1
        retained = next(row for row in report["rows"] if row["awb"] == archive["awb"])
        assert retained["classification"] == "Historical"
        assert retained["archive_references"][0]["unit_weight_lbs"] == 125.5
    first = staff.get(endpoint).get_json()
    assert first["summary"] is None
    headers = {"X-Cargo-Confirmation": first["confirmation"]}
    assert staff.post(endpoint + "/scan", headers=headers).status_code == 200
    assert staff.get(endpoint + "?classification=Repairable").get_json()["count"] == 2
    assert staff.get(endpoint + "?format=csv").data.count(b"901-") >= 5

    repair = endpoint + "/repair"
    assert staff.post(repair, json={"awbs": names}).status_code == 403
    preview = staff.post(repair, headers=headers, json={"awbs": names}).get_json()
    comparison = preview["comparison"]
    assert comparison[0]["before"] == {"weight_lbs": 40_000}
    assert comparison[0]["after"] == {"weight_lbs": 41_299}
    operation = preview["operation"]
    approval = dict(apply=True, operation=operation, approved=comparison, preview=preview["preview"],
                    confirmed=True, reason="Verify against the synthetic intake receipt")
    with closing(A.db()) as con, con:
        con.execute("""CREATE TRIGGER synthetic_repair_abort BEFORE UPDATE OF data ON cargo_shipments
            WHEN NEW.id='1' BEGIN SELECT RAISE(ABORT,'simulated write failure'); END""")
    with closing(A.db()) as con:
        with pytest.raises(sqlite3.IntegrityError, match="simulated write failure"):
            with con:
                con.execute("BEGIN IMMEDIATE")
                R.apply(con, operation, "PAC0001", comparison, time.time())
        assert R.repair_plan(con, names, time.time()) == comparison
        assert con.execute("SELECT COUNT(*) FROM cargo_manifest_repairs").fetchone()[0] == 0
        with con:
            con.execute("DROP TRIGGER synthetic_repair_abort")
    applied = staff.post(repair, headers=headers, json=approval)
    assert applied.status_code == 200, applied.get_json()
    assert staff.post(repair, headers=headers, json=approval).get_json() == applied.get_json()
    reversed_ = staff.post(repair, headers=headers, json={"reverse": operation}).get_json()
    assert staff.post(repair, headers=headers, json=dict(apply=True, reverse=operation,
        operation=reversed_["operation"], approved=reversed_["comparison"], preview=reversed_["preview"],
        confirmed=True, reason="Verify the synthetic reversal")).status_code == 200
    with closing(A.db()) as con:
        assert [entry["before"] for entry in R.repair_plan(con, names, time.time())] == [comparison[0]["before"]] * 2
        assert con.execute("SELECT COUNT(*) FROM cargo_manifest_repairs").fetchone()[0] == 2


def test_bridge_intake_preserves_fractional_pounds_and_frozen_weight():
    import app as A
    import bridge
    import cargo_revenue
    import volume

    with closing(A.db()) as con, con:
        bridge._record_intake(con, {"id": "SYNTHETIC", "gateway": "KDFW", "dest": "PANC", "from_va": "FAE",
                                    "lb": 4000.25, "pcs": 1, "handling_form": "aggregate"}, time.time())
        row = con.execute("SELECT * FROM cargo_shipments WHERE booking_key='INTERLINE:SYNTHETIC'").fetchone()
        data = json.loads(row["data"])
        assert row["gross_weight_lbs"] == data["unit_details"][0]["weight_lbs"] == 4000.25
        assert row["pieces"] == data["unit_details"][0]["pieces"] == 3
        assert data["interline"]["original_pieces"] == 1
        assert cargo_revenue.diagnostic(con, row["id"])["terms"]["weight_lbs"] == 4000.25
        assert cargo_revenue.chargeable_kg(data, {}) >= 4000.25 / volume.LB_PER_KG
        with pytest.raises(ValueError, match="invalid weight or piece count"):
            bridge._record_intake(con, {"id": "INVALID", "gateway": "KDFW", "dest": "PANC", "lb": 0, "pcs": 1}, time.time())
