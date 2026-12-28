"""Bridge v1 intake, append-only commercial decisions and model-specific census evidence."""

from contextlib import closing
import json
import sqlite3
import time

from otto_fixtures import dispatch_body, policy, stock, submit
from test_soc_operations import setup
from test_staff_schedules import json_ok


def partner(reference, lb=11_023, pcs=1, description="Express parcels", **fields):
    return dict(id="FIX-" + reference, from_va="FIX", ref=reference, gateway="KCVG", dest="KCLT",
                description=description, lb=lb, pcs=pcs, shc=[], handed_at="2026-01-01T00:00:00Z",
                status="waiting", carrier_va="", note="") | fields


def test_v1_intake_uses_packaging_evidence_and_retains_custody(tmp_path, monkeypatch):
    import app as A
    import bridge
    import cargo_revenue
    import otto

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "intake.sqlite")
    staff, pilot, *_ = setup(A, enforce_airframes=True, volumetric_loading=True, enforce_pilot_location=False)
    nonce = policy(staff, True, 20)
    now = time.time()
    frame, human_frame = stock(A, 2, now=now, origin="KCVG", destination="KCLT", aircraft="B738F")
    # The v1 records deliberately have no handling_form. The separately documented feed does.
    legacy = partner("LEGACY", shc=["COU"])
    packaged = partner("AGGREGATE", 11_023.25, description="Assorted cartons", handling_form="aggregate")
    intact = partner("INTACT", 4_000, description="Single machine crate", handling_form="indivisible")
    oversized = partner("OVERSIZED", description="Single engine crate", handling_form="indivisible")
    oversized_light = partner("OUTSIZED", 900, description="Out-of-gauge frame", shc=["BIG"])
    special = partner("SPECIAL", shc=["COL"], note="Single insulated shipper")
    oversize_unknown = partner("UNKNOWN", description="General cargo", note="Do not open")
    unsafe_dg = partner("DG", 10, shc=["RLI"])
    conflicting = partner("CONFLICT", handling_form="aggregate", note="Do not split")
    cargo = [legacy, packaged, intact, oversized, oversized_light, special, oversize_unknown, unsafe_dg, conflicting]
    claims, deliveries = [], []
    remote = {}
    drop = True

    def relay(method, path, body=None):
        nonlocal drop
        if path.endswith("/waiting"):
            return {"shipments": [piece for piece in cargo if piece["id"] not in remote]}
        identifier = path.split("/")[-2]
        if path.endswith("/claim"):
            if identifier not in remote:
                claims.append(identifier)
                piece = next(piece for piece in cargo if piece["id"] == identifier)
                remote[identifier] = dict(piece, status="claimed", carrier_va="PAC")
                if drop:
                    drop = False
                    raise RuntimeError("Fixture claim acknowledgement lost")
            return {"shipment": remote[identifier], "history": []}
        if path.endswith("/deliver"):
            deliveries.append(identifier)
            return {"shipment": dict(remote[identifier], status="delivered")}
        raise AssertionError(path)

    import pytest
    monkeypatch.setattr(bridge, "_call", relay)
    with closing(A.db()) as con:
        with pytest.raises(RuntimeError, match="acknowledgement lost"):
            bridge.take_inbound(con)
        assert bridge.take_inbound(con) == 3
        assert bridge.take_inbound(con) == 0
        assert claims == [legacy["id"], packaged["id"], intact["id"]]
        result = {row["bridge_id"]: dict(row) for row in con.execute("""SELECT b.bridge_id,s.* FROM bridge_inbound b
            JOIN cargo_shipments s ON s.id=b.shipment_id""")}
        for piece, count, method in ((legacy, 6, "legacy_packaged_freight"), (packaged, 6, "declared_aggregate"), (intact, 1, "intact")):
            shipment = result[piece["id"]]
            details = json.loads(shipment["data"])
            assert shipment["pieces"] == count and shipment["gross_weight_lbs"] == piece["lb"]
            assert details["interline"]["original_pieces"] == 1 and details["interline"]["partner_reference"] == piece["ref"]
            assert details["interline"]["handling_method"] == method
            assert cargo_revenue.diagnostic(con, shipment["id"])["terms"]["weight_lbs"] == piece["lb"]
        assert {item["id"] for item in bridge._meta(con, "intake_handling")["shipments"]} == {
            oversized["id"], oversized_light["id"], special["id"], oversize_unknown["id"], unsafe_dg["id"], conflicting["id"]}
    human_id = result[packaged["id"]]["id"]
    booking = json_ok(pilot.post("/api/booking", json=dict(mission_id="PAC1022", aircraft="B738F", airframe=human_frame[0],
        cargo_transfer_ids=[human_frame[1], human_id], ofp={"payload_lbs": 15_023.25})))
    assert {item["shipment_id"]: item["weight_lbs"] for item in booking["dispatch"]["shipments"]} == {
        human_frame[1]: 4000, human_id: 11_023.25}
    json_ok(pilot.delete("/api/booking", json={"requested_at": booking["requested_at"]}))
    otto_id = result[legacy["id"]]["id"]
    body = dict(dispatch_body("PAC1022", frame), cargo_ids=[frame[1], otto_id])
    flight, _, estimate = submit(staff, nonce, body)
    assert estimate["payload_lbs"] == 15_023
    assert otto.advance(A.db, A.app.logger, lambda: estimate["planned_in"] + 60) == (3, 0)
    assert otto.advance(A.db, A.app.logger, lambda: estimate["planned_in"] + 120) == (0, 0)
    with closing(A.db()) as con:
        assert bridge.settle_inbound(con) == 1 and bridge.settle_inbound(con) == 0
        assert deliveries == [legacy["id"]]
        assert con.execute("SELECT COUNT(*) FROM cargo_commercial_effects WHERE operation=?", ("OTTO:" + flight,)).fetchone()[0] == 2
        assert cargo_revenue.diagnostic(con, otto_id)["status"] == "DELIVERED"


def test_commercial_supersession_signed_comparison_history_and_effective_release(tmp_path, monkeypatch):
    import app as A
    import bridge
    import cargo_revenue

    monkeypatch.setattr(A, "DB_PATH", tmp_path / "review.sqlite")
    owner, pilot, *_ = setup(A, enforce_airframes=True, volumetric_loading=True, enforce_pilot_location=False)
    nonce = policy(owner, True, 20)
    now = time.time()
    frame, human = stock(A, 2, now=now, origin="KCVG", destination="KCLT", aircraft="B738F")
    with closing(A.db()) as con, con:
        ids = []
        for key in ("REVIEW", "ZERO", "PROTECTED", "RECOGNIZED"):
            bridge._record_intake(con, partner(key, lb=1800, pcs=3), now)
            sid = con.execute("SELECT shipment_id FROM bridge_inbound WHERE bridge_id=?", ("FIX-" + key,)).fetchone()[0]
            if key != "PROTECTED":
                con.execute("DELETE FROM cargo_commercial_terms WHERE shipment_id=?", (sid,))
            ids.append(sid)
        sid, zero, protected, recognized = ids
        cargo_revenue.record_review(con, sid, "unpaid", None, "Original partner invoice missing", "PAC0001")
        con.execute("""INSERT INTO cargo_commercial_effects
            (operation,shipment_id,lower_bound,upper_bound,amount_cents,recorded_at)
            VALUES ('PIREP:retained',?,0,500000,321,1)""", (recognized,))
    endpoint = lambda awb: f"/api/staff/cargo-commercial/{awb}"
    initial = json_ok(owner.get(endpoint(sid)))
    assert initial["disposition"] == "external_unresolved" and initial["recognized_cents"] is None
    headers = {"X-Cargo-Confirmation": initial["confirmation"]}

    def proposal(disposition, cents=None, reference="Dated partner invoice ABC-1"):
        return dict(action="preview", disposition=disposition, eligible_cents=cents,
                    reference=reference, reason="The signed supporting record was located")

    def preview(awb, payload):
        return json_ok(owner.post(endpoint(awb), headers=headers, json=payload))

    def approve(awb, token, status=200):
        return json_ok(owner.post(endpoint(awb), headers=headers, json=dict(action="approve", approval=token)), status)

    assert pilot.post(endpoint(sid), headers=headers, json=proposal("no_charge")).status_code == 403
    assert owner.post(endpoint(sid), json=proposal("no_charge")).status_code == 403
    assert owner.post(endpoint(protected), headers=headers, json=proposal("no_charge")).status_code == 409
    assert owner.post(endpoint(recognized), headers=headers, json=proposal("no_charge")).status_code == 409
    approved = preview(sid, proposal("approved_charge", 12345))
    stale = preview(sid, proposal("externally_settled", reference="Previous external agreement"))
    assert approved["comparison"]["previous"]["disposition"] == "unpaid"
    assert json_ok(owner.get(endpoint(sid)))["review_history"] == initial["review_history"]
    approve(zero, approved["approval"], 403)
    result = approve(sid, approved["approval"])
    assert approve(sid, approved["approval"])["review_history"] == result["review_history"]
    approve(sid, stale["approval"], 409)
    assert [item["disposition"] for item in result["review_history"]] == ["unpaid", "approved_charge"]
    assert result["remaining_cents"] == 12345
    zero_preview = preview(zero, proposal("no_charge", reference="Documented equipment waiver"))
    assert approve(zero, zero_preview["approval"])["remaining_cents"] == 0
    third = preview(zero, proposal("recognized_legacy", reference="Confirmed archived operator settlement"))
    with closing(A.db()) as con, con:
        con.execute("UPDATE cargo_shipments SET claimed_by='PAC0002',claimed_until=? WHERE id=?", (now+900, zero))
    approve(zero, third["approval"], 409)
    with closing(A.db()) as con, con:
        con.execute("UPDATE cargo_shipments SET claimed_by=NULL,claimed_until=NULL WHERE id=?", (zero,))
        assert con.execute("SELECT COUNT(*) FROM cargo_commercial_review_decisions").fetchone()[0] == 2
        assert con.execute("SELECT disposition FROM cargo_commercial_reviews WHERE shipment_id=?", (sid,)).fetchone()[0] == "unpaid"
        assert con.execute("SELECT COUNT(*) FROM cargo_commercial_effects").fetchone()[0] == 1
    _, otto = submit(owner, nonce, dict(dispatch_body("PAC1022", frame), cargo_ids=[sid, zero]), commit=False)
    assert {row["shipment_id"]: row["sector_revenue"]["amount_cents"] for row in otto["shipments"]} == {sid: 12345, zero: 0}
    booking = json_ok(pilot.post("/api/booking", json=dict(mission_id="PAC1022", aircraft="B738F", airframe=human[0],
        cargo_transfer_ids=[sid, zero], ofp={"payload_lbs": 3600})))
    with closing(A.db()) as con:
        stored = json.loads(con.execute("SELECT data FROM bookings WHERE pilot_id='PAC0002'").fetchone()[0])
        receipts = {item["shipment_id"]: item["amount_cents"] for item in cargo_revenue.project(stored["cargo_commercial"])["shipments"]}
        assert receipts == {sid: 12345, zero: 0}
    json_ok(pilot.delete("/api/booking", json={"requested_at": booking["requested_at"]}))


def test_census_and_diagnostic_apply_commercial_model_rules_read_only(tmp_path, monkeypatch):
    import app as A
    import cargo_reconciliation
    import cargo_revenue

    path = tmp_path / "census.sqlite"
    monkeypatch.setattr(A, "DB_PATH", path)
    now = time.time()
    names = ("sector_contract", "native", "agreed", "zero", "conflict", "prior", "unknown")
    fixtures = dict(zip(names, stock(A, len(names), now=now, origin="KCVG", destination="KCLT", aircraft="B738F")))
    with closing(A.db()) as con, con:
        for name, model, kg, cents, rate, provenance in (
            ("sector_contract", "sector_contract", 0, 0, None, "legacy_flight_price"),
            ("native", "tariff", 2000, 200000, 1, "native_order"),
            ("agreed", "agreed", 2000, 123, None, "staff_verified_remaining"),
            ("zero", "agreed", 0, 0, 0, "company_equipment"),
            ("conflict", "tariff", 2000, 200000, 1, "native_order"),
        ):
            sid = fixtures[name][1]
            if name == "agreed":
                cargo_revenue.record_review(con, sid, "approved_charge", 123, "Verified paper agreement", "PAC0001")
            cargo_revenue.remember(con, cargo_revenue.frozen_terms(sid, sid, model, "KCVG",
                "KJFK" if name == "sector_contract" else "KCLT", 0 if name == "sector_contract" else 100,
                rate, kg, 999 if name == "conflict" else 4000, cents, provenance))
        cargo_revenue.record_review(con, fixtures["prior"][1], "recognized_legacy", None, "Verified earlier flight sale", "PAC0001")
        con.execute("UPDATE cargo_shipments SET booking_key='INTERLINE:unresolved' WHERE id=?", (fixtures["unknown"][1],))
    before = path.read_bytes()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        rows = {item["shipment_id"]: item for item in cargo_reconciliation.inspect(con, now)["rows"]}
        for name in names:
            sid = fixtures[name][1]
            row, diagnostic = rows[sid], cargo_revenue.diagnostic(con, sid)
            assert ("frozen_terms_conflict" in row["findings"]) is (name == "conflict"), (name, row["findings"])
            assert row["commercial_disposition"] == diagnostic["disposition"]
            assert row["recognized_cents"] == diagnostic["recognized_cents"]
            assert row["remaining_cents"] == diagnostic["remaining_cents"]
        assert rows[fixtures["sector_contract"][1]]["recognized_cents"] is None
        assert not rows[fixtures["sector_contract"][1]]["findings"]
        assert rows[fixtures["zero"][1]]["remaining_cents"] == rows[fixtures["zero"][1]]["recognized_cents"] == 0
        assert rows[fixtures["prior"][1]]["recognized_cents"] is None
        assert rows[fixtures["unknown"][1]]["commercial_disposition"] == "external_unresolved"
    assert path.read_bytes() == before
