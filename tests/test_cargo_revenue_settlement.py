"""End-to-end PAC cargo recognition using an isolated temporary logbook.

Uses a fresh temporary PAC_DATA_DIR and Flask's test client. AWB origin
records come from make_order. Their dimensions and units are normalized
to a fixed synthetic manifest so every direct comparison carries 30,000 lb.
"""
import copy
import json
import os
import random
import shutil
import socket
import sys
import tempfile
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
assert (ROOT / "cargo_orders.py").is_file()
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
CODE = "B738F"
PAYLOAD = 30_000
HALF = PAYLOAD // 2


def main(data_dir):
    os.environ["PAC_DATA_DIR"] = str(data_dir)
    shutil.copyfile(ROOT / "data/runways.json", data_dir / "runways.json")
    import analysis
    import app as A
    import bridge
    import cargo_network
    import cargo_orders
    import cargo_revenue
    import company
    import finance_reporting
    import va
    import volume
    from finance_periods import Period
    from flightgen import fly
    from tracker import FlightRecorder

    def result(response):
        assert response.status_code == 200, (response.status_code, response.get_json())
        return response.get_json()

    client = A.app.test_client()
    result(client.post("/api/auth/setup", json={"password": "Synthetic-DC-FIN-01-test"}))
    common_rules = {
        "enforce_pilot_location": False, "enforce_airframes": False, "enforce_ranks": False,
        "require_type_ratings": False, "require_release_signature": False,
        "directional_cargo_demand": False, "fuel_price_gal": 3.25,
    }
    def price_mode(tariff):
        result(client.post("/api/settings", json={**common_rules, "volumetric_loading": tariff}))
        assert volume.enabled(A.settings()) == tariff

    first = A.ROUTES["PAC1022"] = {**A.ROUTES["PAC1022"], "payload_lbs": PAYLOAD, "aircraft": [CODE]}
    miami = next(route["destination"] for route in A.ROUTES.values()
                 if route["destination"]["icao"] == "KMIA")
    onward = {**first, "id": "PAC9901", "title": "Synthetic Charlotte to Miami",
              "origin": first["destination"], "destination": miami, "target_block_min": 160}
    begin = datetime.now(timezone.utc) - timedelta(seconds=1)
    runways = analysis.runways(A.DATA)

    def shipment_row(con, ship_id):
        return con.execute("SELECT * FROM cargo_shipments WHERE id=?", (ship_id,)).fetchone()

    def stock(mission, *, final=None, recovery_for=None, count=2):
        now = time.time()
        ids = []
        stock_mission = {**mission, "destination": final or mission["destination"]}
        with closing(A.db()) as con, con:
            for i in range(count):
                awbs = cargo_orders.make_order(
                    con, stock_mission, A.FLEET, {"name": "Synthetic", "id": "PAC0001"},
                    random.Random(620 + i), now, season={"id": "test", "name": "Synthetic", "cargo": mission["cargo"]},
                )
                assert awbs
                source = con.execute("SELECT * FROM cargo_shipments WHERE awb=?", (awbs[0],)).fetchone()
                data = json.loads(source["data"])
                unit = {"weight_lbs": 5000, "pieces": 10, "contents": data["contents"], "shc": ["GEN"]}
                kg = HALF / volume.LB_PER_KG
                data.update(weight_lbs=HALF, pieces=30, shc=["GEN"], unit_details=[unit.copy() for _ in range(3)])
                doc = data["awb_doc"]
                doc.update(vol_m3=round(kg / 260, 3), chg_kg=round(kg, 1))
                doc["freight"] = round(doc["rate"] * kg, 2)
                doc["others"] = [{"code": "SCC", "what": "SECURITY SURCHARGE", "amt": round(kg * 0.15, 2)}]
                doc["total"] = round(doc["freight"] + doc["others"][0]["amt"], 2)
                if recovery_for is not None:
                    data.pop("order", None)
                    pid, original = recovery_for
                    awb = cargo_network._save_recovery(
                        con, original, f"RECOVERY:synthetic:{pid}", pid, "PAC0001", data, data["unit_details"],
                        [s["awb"] for s in original["dispatch"]["shipments"]], f"SYNTHETIC:{i}",
                    )
                    source = con.execute("SELECT * FROM cargo_shipments WHERE awb=?", (awb,)).fetchone()
                else:
                    con.execute("""UPDATE cargo_shipments SET pieces=30, gross_weight_lbs=?,
                                chargeable_weight_kg=?, data=? WHERE id=?""",
                                (HALF, doc["chg_kg"], json.dumps(data), source["id"]))
                ids.append(source["id"])
            evidence = [{"origin_key": shipment_row(con, sid)["booking_key"].split(":")[0],
                         "document_total": json.loads(shipment_row(con, sid)["data"])["awb_doc"]["total"],
                         "terms": json.loads(shipment_row(con, sid)["data"])["awb_doc"]["terms"]}
                        for sid in ids]
        return ids, evidence

    def fly_case(label, mission, ids=(), *, decision=None):
        request = {"mission_id": mission["id"], "aircraft": CODE, "cargo_transfer_ids": list(ids),
                   "manifest_seed": "PRE|DC-FIN-01", "zone_ack": True,
                   "ofp": {"payload_lbs": PAYLOAD}}
        est = result(client.post("/api/economics/estimate", json=request))
        booking = result(client.post("/api/booking", json=request))
        listed = booking["dispatch"]["shipments"]
        own = sum(s["weight_lbs"] for s in listed if not s.get("transfer"))
        transfer = sum(s["weight_lbs"] for s in listed if s.get("transfer"))
        assert own + transfer == PAYLOAD and transfer == HALF * len(ids), (label, own, transfer)
        origin, dest = mission["origin"]["icao"], mission["destination"]["icao"]
        result(client.post("/api/acars/app/start", json={"source": "MSFS", "requested_at": booking["requested_at"]}))
        rec = FlightRecorder(booking)
        for sample in fly(origin, runways[origin][0][0], dest, runways[dest][0][0], zfw=120_000):
            rec.update(sample)
        result(client.post("/api/acars/app/complete", json={
            "record": rec.export(), "requested_at": booking["requested_at"], "source": "MSFS"}))
        if decision:
            build_pirep = A.build_pirep
            with patch.object(A, "build_pirep", side_effect=lambda *args: {**build_pirep(*args), "review_status": "Pending"}):
                report = result(client.post("/api/pirep", json={"remarks": label}))
            with closing(A.db()) as con:
                assert con.execute("SELECT COUNT(*) FROM wallet WHERE pirep_id=?", (report["id"],)).fetchone()[0] == 0
                assert report["id"] not in {row["id"] for row in company.operating_rows(con)}
            result(client.post(f"/api/staff/reviews/{report['id']}", json={
                "action": decision, "note": "Synthetic review control", "keep_cargo": True}))
        else:
            report = result(client.post("/api/pirep", json={"remarks": label}))
        with closing(A.db()) as con:
            keys = ("id", "review_status", "status", "payload_lbs", "block_min", "distance_nm",
                    "fuel_used_lbs", "revenue", "cost", "profit")
            row = dict(con.execute(f"SELECT {','.join(keys)} FROM pireps WHERE id=?", (report["id"],)).fetchone())
            row["flight_pay"] = sum(r[0] for r in con.execute(
                "SELECT amount FROM wallet WHERE pirep_id=? AND kind='flight_pay'", (report["id"],)))
            row["profit_share"] = sum(r[0] for r in con.execute(
                "SELECT amount FROM wallet WHERE pirep_id=? AND kind='profit_share'", (report["id"],)))
            row["cargo_status"] = [shipment_row(con, sid)["status"] for sid in ids]
            row["report_included"] = any(f["id"] == report["id"] for f in company.operating_rows(con))
        assert row["review_status"] == ("Rejected" if decision == "reject" else "Accepted"), report.get("flags")
        assert row["payload_lbs"] == PAYLOAD and row["status"] == "Delivered", row
        assert row["report_included"] == (decision != "reject"), row
        economy = report["economics"]
        row.update(case=label, route=f"{origin}-{dest}", own_lbs=own, transfer_lbs=transfer,
                   frozen_rate=booking.get("freight_rate"), estimate=est["revenue"],
                   cost_lines=economy["costs"], fuel_price=economy["fuel_price"],
                   document_total=round(sum(s["awb_doc"]["total"] for s in listed), 2))
        return row, booking

    def stock_partner(prefix="unresolved", *, legacy=True):
        shipments = [
            {"id": f"synthetic-partner-{prefix}-{i}", "lb": HALF, "pcs": 30, "gateway": "KCVG",
             "dest": "KCLT", "from_va": "TEST", "description": "Synthetic partner cartons",
             "handed_at": begin.isoformat()}
            for i in range(2)
        ]
        with closing(A.db()) as con, patch.object(bridge, "_call", side_effect=[
            {"shipments": shipments}, {}, {},
        ]):
            assert bridge.take_inbound(con) == len(shipments)
            ids = [row[0] for row in con.execute(
                "SELECT shipment_id FROM bridge_inbound WHERE bridge_id LIKE ? ORDER BY bridge_id",
                (f"synthetic-partner-{prefix}-%",))]
            # Model a legacy intake whose commercial terms predate the new policy.
            if legacy:
                with con:
                    con.executemany("DELETE FROM cargo_commercial_terms WHERE shipment_id=?", ((sid,) for sid in ids))
            return ids

    out = []
    for tariff in (True, False):
        A.ROUTES.pop(onward["id"], None)
        price_mode(tariff)
        mode = "tariff" if tariff else "cost_plus"
        generic, booked = fly_case(f"{mode}:generic", first)
        native_ids, document = stock(first)
        native, _ = fly_case(f"{mode}:first_pickup", first, native_ids)
        native["stocked_awbs"] = document
        mixed_ids, _ = stock(first, count=1)
        mixed, _ = fly_case(f"{mode}:mixed", first, mixed_ids)
        recovery_ids, _ = stock(first, recovery_for=(generic["id"], booked))
        recovery, _ = fly_case(f"{mode}:recovery_only", first, recovery_ids)
        assert len({r["cost"] for r in (generic, native, mixed, recovery)}) == 1
        assert native["cargo_status"] == ["DELIVERED", "DELIVERED"], native
        if tariff:
            assert generic["revenue"] == 27_781 and native["revenue"] == 26_670, (generic, native)
            assert mixed["revenue"] == 27_226, mixed
            assert mixed["profit_share"] == 966.35 and native["profit_share"] == 938.55, (mixed, native)
            assert recovery["revenue"] == 0
        else:
            assert generic["revenue"] == native["revenue"] == mixed["revenue"] > recovery["revenue"] == 0
            assert recovery["estimate"] == 0
        assert all(row["estimate"] == row["revenue"] for row in (generic, native, mixed, recovery))
        out.extend((generic, native, mixed, recovery))

        A.ROUTES[onward["id"]] = onward
        chain_ids, _ = stock(first, final=onward["destination"])
        a, _ = fly_case(f"{mode}:native_intermediate", first, chain_ids)
        assert a["cargo_status"] == ["AT_STATION", "AT_STATION"], a
        b, _ = fly_case(f"{mode}:native_final", onward, chain_ids)
        assert b["cargo_status"] == ["DELIVERED", "DELIVERED"], b
        assert a["revenue"] > 0 and b["revenue"] > 0
        assert a["revenue"] == a["estimate"] and b["revenue"] == b["estimate"]
        with closing(A.db()) as con:
            if tariff:
                for sid in chain_ids:
                    evidence = cargo_revenue.diagnostic(con, sid)
                    assert evidence["remaining_cents"] == 0
                    assert len(evidence["effects"]) == 2
            b["same_awb_history"] = [
                [list(r) for r in con.execute("""SELECT m.from_station,m.to_station,m.status,p.revenue
                   FROM cargo_movements m JOIN pireps p ON p.id=m.pirep_id
                   WHERE m.shipment_id=? AND m.event_type='FLIGHT_ARRIVAL' ORDER BY m.id""", (sid,))]
                for sid in chain_ids
            ]
        out.extend((a, b))

    price_mode(True)
    partner_ids = stock_partner()
    partner, partner_booking = fly_case("tariff:partner_only", first, partner_ids)
    assert partner["revenue"] == 0 and partner["cargo_status"] == ["DELIVERED", "DELIVERED"]
    with closing(A.db()) as con, con:
        replay_count = con.execute("SELECT COUNT(*) FROM cargo_movements WHERE pirep_id=?", (partner["id"],)).fetchone()[0]
        cargo_network.record_flight(con, partner_booking, {}, partner["id"], "PAC0001")
        assert con.execute("SELECT COUNT(*) FROM cargo_movements WHERE pirep_id=?", (partner["id"],)).fetchone()[0] == replay_count
    assert va._pay_pirep(partner["id"]) is None
    out.append(partner)
    agreed = stock_partner("agreed")
    for sid in agreed:
        endpoint = f"/api/staff/cargo-commercial/{sid}"
        headers = {"Origin": "http://localhost", "X-Cargo-Confirmation": client.get(endpoint).json["confirmation"]}
        preview = client.post(endpoint, headers=headers, json=dict(action="preview", disposition="approved_charge",
            eligible_cents=500_000, reference="Synthetic carrier fee agreement", reason="Verified the retained fee"))
        assert preview.status_code == 200, preview.get_json()
        review = client.post(endpoint, headers=headers, json=dict(action="approve", approval=preview.json["approval"]))
        assert review.status_code == 200, review.get_json()
    agreed_flight, _ = fly_case("tariff:verified_partner_fee", first, agreed)
    assert agreed_flight["revenue"] == agreed_flight["estimate"] == 10_000
    out.append(agreed_flight)
    held, _ = stock(first)
    rejected, _ = fly_case("tariff:rejected_keep_cargo", first, held, decision="reject")
    landed, _ = stock(first)
    accepted, _ = fly_case("tariff:accepted_after_review", first, landed, decision="accept")
    out.extend((rejected, accepted))
    assert rejected["revenue"] == 0 and accepted["revenue"] == 26_670, (rejected, accepted)
    with closing(A.db()) as con:
        accepted_id = accepted["id"]
        assert sum(cargo_revenue.diagnostic(con, sid)["recognized_cents"] for sid in landed) // 100 == 26_669
    for action in ("reject", "accept", "accept"):
        result(client.post(f"/api/staff/reviews/{accepted_id}", json={"action": action, "keep_cargo": True}))
    with closing(A.db()) as con:
        assert len(cargo_revenue.diagnostic(con, landed[0])["effects"]) == 2
        wallet = con.execute("SELECT SUM(amount) FROM wallet WHERE pirep_id=? AND kind='profit_share'",
                             (accepted_id,)).fetchone()[0]
        assert wallet == accepted["profit_share"]

    automatic = stock_partner("standard-human", legacy=False)
    human, _ = fly_case("tariff:internal_interline", first, automatic, decision="accept")
    out.append(human)
    with closing(A.db()) as con:
        cents = sum(cargo_revenue.diagnostic(con, sid)["terms"]["maximum_cents"] for sid in automatic)
        detail = json.loads(con.execute("SELECT detail FROM pireps WHERE id=?", (human["id"],)).fetchone()[0])
        assert detail["economics"]["cargo_revenue"]["interline_revenue_cents"] == cents
        assert human["revenue"] == round(cents / 100) and human["flight_pay"] > 0 and human["profit_share"] > 0
    with closing(A.db()) as con:
        finance_end = datetime.now(timezone.utc) + timedelta(seconds=1)
        period = Period(begin, finance_end, finance_end, "synthetic reproduction")
        finance = finance_reporting.report_metrics(finance_reporting.flight_summary(con, period))
        operating_rows = company.operating_rows(con)
        assert sum(row["revenue"] for row in operating_rows) == finance["revenue"]
        assert len(operating_rows) == sum(row["report_included"] for row in out)
        assert not con.execute("SELECT COUNT(*) FROM company_ledger").fetchone()[0]
    print(json.dumps({"results": out, "reported": finance}, indent=2))


if __name__ == "__main__":
    def reject_network(*args, **kwargs):
        raise OSError("Network disabled for this reproduction")

    with tempfile.TemporaryDirectory(prefix="pac-dc-fin-01-") as sandbox, patch.object(socket, "create_connection", reject_network), patch.object(socket.socket, "connect", reject_network):
        main(Path(sandbox))
