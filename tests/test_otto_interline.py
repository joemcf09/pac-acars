"""Interline custody, internal tariffs and settled gateway handoffs through Otto."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from threading import Event
import time
from unittest.mock import patch

from otto_fixtures import dispatch_body, policy, stock, submit
from test_soc_operations import setup
from test_staff_schedules import json_ok


def test_otto_interline_policy_custody_and_bridge_retries():
    import app as A
    import bridge
    import cargo_revenue
    import group
    import interline_handoffs
    import otto

    staff, pilot, *_ = setup(A, enforce_airframes=True, volumetric_loading=False)
    nonce = policy(staff, True, 30)
    now = time.time()
    auth = {"X-Otto-Confirmation": nonce}
    settings = "/api/staff/bridge"
    api = "/api/staff/otto"
    calls = []
    waiting = []
    sent = {}
    remote_state = {}
    outage = set()
    destinations = {"PRA": "PAMC", "TEST": "PHTO"}
    relay_gates = {}

    def relay(method, path, body=None):
        calls.append((method, path, body))
        for suffix, (requested, planned) in relay_gates.items():
            if path.endswith(suffix):
                requested.set()
                assert planned.wait(30), "Human preview did not finish during the Bridge request"
        if path in outage:
            raise RuntimeError("Fixture Bridge timeout")
        if path.endswith("/waiting"):
            return {"shipments": waiting}
        if path.endswith("/claim") or path.endswith("/deliver"):
            return {"ok": True}
        if path == "/api/v1/shipments":
            result = {"accepted": [], "unchanged": []}
            for item in body["shipments"]:
                ref = "PAC-" + item["ref"]
                result["unchanged" if ref in sent else "accepted"].append(ref)
                sent[ref] = item
            return result
        if "/sent?" in path:
            return {"shipments": list(remote_state.values())}
        raise AssertionError((method, path, body))

    def concurrent_preview(suffix, operation, planning_stock):
        planning_frame, planning_id, planning_awb = planning_stock
        requested, planned = Event(), Event()
        relay_gates[suffix] = requested, planned

        def rebuild():
            assert requested.wait(30), "The mocked Bridge request did not start"
            try:
                body = dict(mission_id="PAC7003", aircraft="B77F", airframe=planning_frame,
                            cargo_transfer_ids=[planning_id])
                sheet = json_ok(pilot.post("/api/plan/loadsheet", json=body))
                assert any(row["awb"] == planning_awb for row in sheet["shipments"])
            finally:
                planned.set()

        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                result = pool.submit(rebuild)
                bridge_result = operation()
                result.result()
                return bridge_result
        finally:
            relay_gates.pop(suffix)

    def receive(code, destination="PANC"):
        waiting[:] = [dict(id=code, gateway="VHHH", dest=destination, from_va="ORIG", lb=4000, pcs=3,
                           due_at=now + 7 * 86400, description="Synthetic accepted partner freight")]
        with closing(A.db()) as con:
            assert bridge.take_inbound(con) == 1
            sid = con.execute("SELECT shipment_id FROM bridge_inbound WHERE bridge_id=?", (code,)).fetchone()[0]
            return sid, cargo_revenue.diagnostic(con, sid)

    def change(model, multiplier):
        confirmation = json_ok(staff.get(settings))["commercial_confirmation"]
        value = {"commercial": {"model": model, "multiplier": multiplier}}
        assert staff.post(settings, json=value).status_code == 403
        assert pilot.post(settings, json=value, headers={"X-Interline-Confirmation": confirmation}).status_code == 403
        json_ok(staff.post(settings, json=value, headers={"X-Interline-Confirmation": confirmation}))

    def flight(tail, sid, destination="PANC", *, unscheduled=False):
        body = dispatch_body("PAC7001", (tail, sid, "")) | {"cargo_scope": "all_available"}
        if unscheduled:
            body.update(network="positioning", destination=destination, loading_mode="commercial")
            route = json_ok(staff.post(api + "/plan", headers=auth, json=dict(body, action="route")))
            body["route_token"] = route["token"]
        return submit(staff, nonce, body)

    with patch.object(bridge, "_call", side_effect=relay), patch.dict(group.PARTNERS, members=[
        {"code": "TEST", "name": "Fixture Partner", "gateways": {"PANC": [destinations["TEST"]]}}
    ]):
        standard, first = receive("ORIG-FREIGHT-1")
        change("adjusted", 160)
        adjusted, second = receive("ORIG-FREIGHT-2")
        change("reciprocal", 100)
        reciprocal, third = receive("ORIG-FREIGHT-3")
        assert round(first["terms"]["maximum_cents"] * 1.60) == second["terms"]["maximum_cents"]
        assert third["terms"]["maximum_cents"] == 0
        assert first["terms"]["origin"] == "VHHH" and first["terms"]["destination"] == "PANC"
        with closing(A.db()) as con:
            assert cargo_revenue.diagnostic(con, standard)["terms"] == first["terms"]
            assert con.execute("SELECT COUNT(*) FROM staff_role_audit WHERE action='interline_commercial_policy'").fetchone()[0] == 2

        frames = stock(A, 5, now=now, aircraft="B77F")
        with closing(A.db()) as con, con:
            for dest, frame in zip(destinations.values(), frames[3:]):
                con.execute("UPDATE cargo_shipments SET destination=?,data=json_set(data,'$.destination.icao',?) WHERE id=?",
                            (dest, dest, frame[1]))
            con.execute("UPDATE bridge_inbound SET status='released' WHERE shipment_id=?", (reciprocal,))
        options = lambda: {row["id"]: row for row in json_ok(staff.get(api + "/options?network=legacy&source_id=PAC7001&cargo_scope=all_available"))["cargo"]}
        assert standard in options() and reciprocal not in options()
        assert options()[standard]["interline"]["from_va"] == "ORIG"
        assert options()[standard]["commercial"]["amount_cents"] == first["terms"]["maximum_cents"]
        with closing(A.db()) as con, con:
            con.execute("UPDATE bridge_inbound SET status='taken' WHERE shipment_id=?", (reciprocal,))

        released = [flight(frame[0], sid, unscheduled=i == 1)
                    for i, (frame, sid) in enumerate(zip(frames, (standard, adjusted, reciprocal, frames[3][1], frames[4][1])))]
        for idx, target in enumerate((first, second, third)):
            review = released[idx][2]
            assert review["cargo_revenue"]["interline_revenue_cents"] == target["terms"]["maximum_cents"]
            assert review["revenue"] == round(target["terms"]["maximum_cents"] / 100)
            assert review["cost"] > 0
        assert standard not in options()
        otto.advance(A.db, A.app.logger, lambda: now + 120)
        with closing(A.db()) as con:
            assert len(bridge.interline_view(con)["waiting"]) == 3
            assert sum(row["phase"] == "in_transit" for row in bridge.interline_view(con)["waiting"]) == 3
        assert not sent
        instance = now + 24 * 3600
        with patch.object(cargo_revenue, "settle_completion", side_effect=ValueError("Isolated settlement failure")):
            assert otto.advance(A.db, A.app.logger, lambda: instance)[1] > 0
        with closing(A.db()) as con:
            assert con.execute("SELECT COUNT(*) FROM bridge_handoffs").fetchone()[0] == 0
            assert all(cargo_revenue.diagnostic(con, sid)["recognized_cents"] == 0 for sid in (standard, adjusted, reciprocal))
        assert otto.advance(A.db, A.app.logger, lambda: instance + 120)[1] == 0
        with closing(A.db()) as con:
            assert con.execute("SELECT COUNT(*) FROM pireps").fetchone()[0] == 0
            assert con.execute("SELECT COUNT(*) FROM wallet WHERE kind IN ('flight_pay','profit_share')").fetchone()[0] == 0
            assert {row["partner"] for row in interline_handoffs.pending(con)} == set(destinations)
            assert [cargo_revenue.diagnostic(con, sid)["recognized_cents"] for sid in (standard, adjusted, reciprocal)] == [
                item["terms"]["maximum_cents"] for item in (first, second, third)]
        with closing(A.db()) as con:
            assert bridge.settle_inbound(con) == 3
            for code in ("ORIG-FREIGHT-1", "ORIG-FREIGHT-2", "ORIG-FREIGHT-3"):
                assert any(path == f"/api/v1/shipments/{code}/deliver" and body["pilot"] == "PAC OTTO"
                           for _, path, body in calls)
            outage.add("/api/v1/shipments")
            try:
                bridge.send_handoffs(con)
            except RuntimeError:
                assert {row["state"] for row in interline_handoffs.pending(con)} == {"sending"}
                assert all(row["status"] == "sync_pending" for row in bridge.interline_view(con)["outbound"])
            else:
                raise AssertionError("Expected the synthetic outbound outage.")
        outage.clear()
        planning_stock = stock(A, 1, now=time.time(), origin="RKSI", aircraft="B77F")[0]
        with closing(A.db()) as con:
            assert concurrent_preview("/api/v1/shipments", lambda: bridge.send_handoffs(con), planning_stock) == 2
            assert bridge.send_handoffs(con) == 0
            assert set(sent) == {"PAC-AWB-" + frame[2] for frame in frames[3:]}
            assert all(set(piece) == {"ref", "gateway", "dest", "dest_name", "description", "lb", "pcs", "shc",
                                       "shipper", "consignee", "note", "arrived_flight"} for piece in sent.values())
            assert len(group.gateway_handoffs(con, now - 1)) == 1
            for item in sent:
                interline_handoffs.apply_partner_status(con, item, "claimed", "TEST1", time.time())
                interline_handoffs.apply_partner_status(con, item, "delivered", "TEST1", time.time())
                interline_handoffs.apply_partner_status(con, item, "delivered", "TEST1", time.time())
            assert con.execute("SELECT COUNT(*) FROM cargo_movements WHERE event_type='INTERLINE_PARTNER_DELIVERED'").fetchone()[0] == 2
            assert con.execute("SELECT COUNT(*) FROM cargo_commercial_terms WHERE provenance LIKE 'interline_%'").fetchone()[0] == 3

        # A missing historical tariff stays unresolved even when an intake receipt exists.
        legacy, _ = concurrent_preview("/waiting", lambda: receive("ORIG-LEGACY"), planning_stock)
        with closing(A.db()) as con, con:
            con.execute("DELETE FROM cargo_commercial_terms WHERE shipment_id=?", (legacy,))
        change("standard", 100)
        assert options()[legacy]["commercial"] == {"amount_cents": None, "reason": "external_unresolved"}
        with closing(A.db()) as con:
            assert cargo_revenue.diagnostic(con, legacy)["terms"] is None
