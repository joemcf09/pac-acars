"""Review regressions for reservation identities, commercial permissions and handling evidence."""

from contextlib import closing
import csv
import io
import json
import time
from uuid import uuid4

import pytest

from test_dc03b_manifest import pieces, warehouse
from test_soc_operations import setup
from test_staff_schedules import PASSWORD


BASE = "/api/staff/cargo-demand/integrity"


def test_legacy_reserved_awb_keeps_original_identity(tmp_path, monkeypatch):
    import app as A
    import cargo_network as network
    import cargo_orders
    import cargo_revenue
    import otto_cargo

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "legacy.sqlite")
    staff, *_ = setup(A)
    sid = uuid4().hex
    now = time.time()
    pilot = {"id": "PAC0001", "name": "Legacy carrier"}
    booking = dict(mission=cargo_orders.empty_offer(A.ROUTES["PAC1471"]), aircraft="B763F", flight_number="PAC1471",
                   requested_at=now, manifest_seed="legacy", ofp=None)
    with closing(A.db()) as con, con:
        row = warehouse(con, sid, "901-29999110", pieces([20_000.5, 21_298.5]))
        data = row["data"]
        alias = "901-05500012"
        data.update(order=True, cargo_source_awb=alias)
        for unit in data["unit_details"]:
            unit["awb"] = alias
        con.execute("UPDATE cargo_shipments SET source_awb=?,data=? WHERE id=?", (alias, json.dumps(data), sid))
        routes = list(A.ROUTES.values())
        selected = network.selected_transfers(con, [sid], "KDFW", "PANC", routes, pilot_id=pilot["id"])
        options = otto_cargo.shipments(con, "KDFW", "PANC", routes, now, otto_cargo.ROUTE_COMPATIBLE)
        assert options[0]["source_awb"] == selected[0]["source_awb"] == alias
        booking["dispatch"] = A.build_dispatch_with_transfers(booking, selected, room_lbs=111_000, captain=pilot)
        network.register_booking(con, booking, pilot["id"])
        key = network.booking_cargo_key(booking, pilot["id"])
        reserved = network.selected_transfers(con, [sid], "KDFW", "PANC", routes, booking_key=key)
        revised = dict(booking, ofp={"payload_lbs": 41_299})
        revised["dispatch"] = A.build_dispatch_with_transfers(revised, reserved, room_lbs=111_000, captain=pilot)
        network.register_booking(con, revised, pilot["id"], amend=True)
        assert revised["dispatch"]["shipments"][0]["cargo_source_awb"] == alias
        assert con.execute("SELECT data FROM cargo_shipments WHERE id=?", (sid,)).fetchone()[0] == json.dumps(data)
        assert revised["dispatch"]["totals"]["weight_lbs"] == 41_299
        with con:
            retained = dict(booking, dispatch=None, airframe="N765PC")
            con.execute("INSERT INTO bookings(pilot_id,requested_at,data) VALUES(?,?,?)",
                        (pilot["id"], now, json.dumps(retained)))
    reconstructed = staff.get("/api/dispatch")
    assert reconstructed.status_code == 200, reconstructed.json
    assert reconstructed.json["shipments"][0]["awb"] == row["awb"]
    # Exercise the actual ACARS replacement handler with an isolated SimBrief response.
    monkeypatch.setattr(A, "parse_ofp", lambda _: {"payload_lbs": 41_299, "request_id": "review-replacement"})
    monkeypatch.setattr(A, "validate_ofp", lambda *_: ([], []))
    replacement = staff.post("/api/acars/app/ofp", json={"raw": "{}"})
    assert replacement.status_code == 200, replacement.json
    assert replacement.json["ofp"]["request_id"] == "review-replacement"
    with closing(A.db()) as con, con:
        bad = dict(data, unit_details=[dict(unit, awb="901-05500013") for unit in data["unit_details"]])
        con.execute("UPDATE cargo_shipments SET data=? WHERE id=?", (json.dumps(bad), sid))
        with pytest.raises(ValueError, match="unit awb"):
            network.selected_transfers(con, [sid], "KDFW", "PANC", routes, booking_key=key)

        con.execute("UPDATE cargo_shipments SET data=? WHERE id=?", (json.dumps(data), sid))
        active = json.loads(con.execute("SELECT data FROM bookings WHERE pilot_id=?", (pilot["id"],)).fetchone()[0])
        active.update(cargo_accounting_version=cargo_revenue.VERSION, freight_rate=1.0)
        A.prepare_cargo_commercial(con, active)
        network.record_arrival(con, active, active["dispatch"]["shipments"], {"arr": "PANC", "status": "Delivered"},
                               key, "pirep:1", now + 3600, pilot_id=pilot["id"], pirep_id=1)
        actual = cargo_revenue.actual(active["cargo_commercial"],
            con.execute("SELECT shipment_id,from_station,to_station,status FROM cargo_movements WHERE pirep_id=1"), A._airport_nm)
        settled = cargo_revenue.settle(con, "PIREP:1", actual)
        assert settled["revenue_cents"] > 0
        assert cargo_revenue.settle(con, "PIREP:1", actual) == settled
        final = con.execute("SELECT status,source_awb FROM cargo_shipments WHERE id=?", (sid,)).fetchone()
        assert tuple(final) == ("DELIVERED", alias)


def test_interline_legacy_aggregate_repair_preserves_partner_receipt_and_tariff(tmp_path, monkeypatch):
    import app as A
    import bridge
    import cargo_reconciliation as reconcile
    import cargo_network

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "partner.sqlite")
    staff, *_ = setup(A)
    now = time.time()
    with closing(A.db()) as con, con:
        bridge._record_intake(con, dict(id="AGGREGATE-001", gateway="KDFW", dest="PANC", from_va="FAE",
                                       lb=11023, pcs=1, description="Express parcels"), now)
        row = con.execute("SELECT * FROM cargo_shipments WHERE source_awb='AGGREGATE-001'").fetchone()
        sid, awb = row["id"], row["awb"]
        terms = tuple(con.execute("SELECT * FROM cargo_commercial_terms WHERE shipment_id=?", (sid,)).fetchone())
        receipt = tuple(con.execute("SELECT * FROM cargo_movements WHERE shipment_id=?", (sid,)).fetchone())
        report = reconcile.inspect(con, now)
        assert report["rows"][0]["findings"]["interline_handling_review"]
        selected = cargo_network.selected_transfers(con, [sid], "KDFW", "PANC", list(A.ROUTES.values()))
        booking = dict(mission=A.cargo_orders.empty_offer(A.ROUTES["PAC1471"]), aircraft="B738F",
                       flight_number="PAC1471", requested_at=now, manifest_seed="legacy-intake", ofp=None)
        with pytest.raises(ValueError, match="too heavy"):
            A.build_dispatch_with_transfers(booking, selected, room_lbs=44000, captain={"name": "Fixture"})
    comparison = {"reference": "Partner piece breakdown 001", "units": [
        {"weight_lbs": 6000, "pieces": 3}, {"weight_lbs": 5023, "pieces": 3}]}
    headers = {"X-Cargo-Confirmation": staff.get(BASE).json["confirmation"]}
    args = dict(awbs=[awb], handling_evidence={awb: comparison})
    plan = staff.post(BASE + "/repair", json=args, headers=headers)
    assert plan.status_code == 200, plan.json
    body = dict(apply=True, operation=plan.json["operation"], approved=plan.json["comparison"],
                preview=plan.json["preview"], confirmed=True, reason="Verified partner handling breakdown")
    assert staff.post(BASE + "/repair", json=body, headers=headers).status_code == 200
    assert staff.post(BASE + "/repair", json=body, headers=headers).status_code == 200
    with closing(A.db()) as con:
        selected = cargo_network.selected_transfers(con, [sid], "KDFW", "PANC", list(A.ROUTES.values()))
        assert selected[0]["data"]["interline"]["original_pieces"] == 1
        assert selected[0]["pieces"] == 6
        loaded = A.build_dispatch_with_transfers(booking, selected, room_lbs=44000, captain={"name": "Fixture"})
        assert loaded["totals"]["weight_lbs"] == 11023
        assert tuple(con.execute("SELECT * FROM cargo_commercial_terms WHERE shipment_id=?", (sid,)).fetchone()) == terms
        assert tuple(con.execute("SELECT * FROM cargo_movements WHERE shipment_id=?", (sid,)).fetchone()) == receipt
        with con:
            con.execute("UPDATE cargo_shipments SET reserved_booking_key='committed' WHERE id=?", (sid,))
    blocked = staff.post(BASE + "/repair", json={"reverse": body["operation"]}, headers=headers)
    assert blocked.status_code == 409
    with closing(A.db()) as con, con:
        con.execute("UPDATE cargo_shipments SET reserved_booking_key=NULL WHERE id=?", (sid,))
    undo = staff.post(BASE + "/repair", json={"reverse": body["operation"]}, headers=headers)
    assert undo.status_code == 200, undo.json
    reversed_ = dict(apply=True, operation=undo.json["operation"], reverse=body["operation"],
                     approved=undo.json["comparison"], preview=undo.json["preview"],
                     confirmed=True, reason="Verify the retained partner receipt can be restored")
    assert staff.post(BASE + "/repair", json=reversed_, headers=headers).status_code == 200
    with closing(A.db()) as con:
        assert con.execute("SELECT pieces FROM cargo_shipments WHERE id=?", (sid,)).fetchone()[0] == 1
        assert tuple(con.execute("SELECT * FROM cargo_commercial_terms WHERE shipment_id=?", (sid,)).fetchone()) == terms


def test_integrity_finance_authorization_matches_csv_and_screen(tmp_path, monkeypatch):
    import cargo_integrity_api
    import app as A
    import auth
    import company
    import staff_capabilities as caps

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "permissions.sqlite")
    owner, ordinary, ceo, observer, _ = setup(A)
    roles = {"cargo": ["cargo.demand.manage"], "ledger": [caps.finance_grant("ledger")],
             "finance": [caps.finance_grant("ledger"), caps.FINANCE_EXPORT]}
    clients = {}
    csrf = {"X-Role-CSRF": owner.get("/api/staff/roles").json["csrf_token"]}
    with closing(A.db()) as con, con:
        company.assign(con, "PAC0003", "ceo")
        for index, name in enumerate((*roles, "full"), start=11):
            con.execute("INSERT INTO pilots(id,name,status,staff) VALUES(?,?,'Active',?)",
                        (f"PAC{index:04}", name, name == "full"))
        warehouse(con, "ledger-awb", "901-31100111", pieces([20_000, 21_298]))
        con.execute("""INSERT INTO cargo_commercial_effects
            (operation,shipment_id,lower_bound,upper_bound,amount_cents,recorded_at)
            VALUES ('OTTO:fixture','ledger-awb',0,1000000,74329,1)""")
    for index, name in enumerate((*roles, "full"), start=11):
        pid = f"PAC{index:04}"
        auth._set_password(pid, PASSWORD)
        clients[name] = A.app.test_client()
        assert clients[name].post("/api/auth/login", json={"pilot_id": pid, "password": PASSWORD}).status_code == 200
        if name in roles:
            role = owner.post("/api/staff/roles/catalogue", json={"operation": "create", "title": f"Integrity {name}",
                "description": "Fixture for scoped access", "watch": "", "action": "", "stipend_cents": 0, "grants": roles[name]}, headers=csrf)
            assert role.status_code == 200, role.json
            assert owner.post("/api/staff/roles", json={"role": role.json["role_id"], "pilot_id": pid}, headers=csrf).status_code == 200
    headers = {"X-Cargo-Confirmation": owner.get(BASE).json["confirmation"]}
    assert owner.post(BASE + "/scan", headers=headers).status_code == 200
    saved = owner.get(BASE).json["summary"]
    with monkeypatch.context() as patch:
        def busy(*args):
            raise cargo_integrity_api.SnapshotBusy

        patch.setattr(cargo_integrity_api, "copy_snapshot", busy)
        assert owner.post(BASE + "/scan", headers=headers).status_code == 503
        assert owner.get(BASE).json["summary"] == saved
    assert ordinary.get(BASE).status_code == ordinary.get(BASE + "?format=csv").status_code == 403
    for client, finance, export, repair in ((clients["cargo"], False, False, False), (observer, False, False, False),
            (clients["ledger"], True, False, False), (clients["finance"], True, True, False),
            (clients["full"], True, True, True), (ceo, True, True, True), (owner, True, True, True)):
        screen = client.get(BASE)
        assert screen.status_code == 200, screen.json
        assert screen.json["can_repair"] is repair
        assert client.get(BASE + "/history").status_code == (200 if repair else 403)
        assert ("recognized_cents" in screen.json["findings"][0]) is finance
        raw = client.get(BASE + "?format=csv")
        assert raw.status_code == 200
        item = next(csv.DictReader(io.StringIO(raw.text)))
        assert ("recognized_cents" in item) is export
        assert ("74329" in raw.text) is export
        if not repair:
            assert client.post(BASE + "/repair", headers=headers, json={"awbs": ["901-31100111"]}).status_code == 403


def test_archive_requires_matching_pair_and_records_unsupported_recognition(tmp_path, monkeypatch):
    import app as A
    import cargo_reconciliation as R

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "archive.sqlite")
    with closing(A.db()) as con, con:
        first = warehouse(con, uuid4().hex, "901-32222359", pieces([20_000, 21_299]), status="DELIVERED")
        second = warehouse(con, uuid4().hex, "901-32222361", pieces([20_000, 21_299]), status="DELIVERED")
        bad = dict(first["data"], awb=second["awb"], weight_lbs=41_298)
        retained = json.dumps({"dispatch": {"origin": {"icao": "KDFW"}, "shipments": [bad, bad]}})
        con.execute("INSERT INTO pireps(filed_at,status,detail) VALUES(1,'Delivered',?)", (retained,))
        con.executemany("""INSERT INTO cargo_commercial_effects
            (operation,shipment_id,lower_bound,upper_bound,amount_cents,recorded_at)
            VALUES ('PIREP:999',?,0,1000000,100,1)""", [(first["id"],)] * 2)
        before = list(con.iterdump())
        rows = {row["awb"]: row for row in R.inspect(con, time.time())["rows"]}
        assert rows[first["awb"]]["classification"] == "Historical"
        assert {"archive_identity_conflict", "archive_duplicate_identity", "archive_arrival_missing",
                "archive_quantity_unverified", "duplicate_recognition", "unsupported_recognition"} <= rows[first["awb"]]["findings"].keys()
        assert rows[second["awb"]]["findings"]["archive_identity_conflict"]
        assert list(con.iterdump()) == before
