"""Exercise native cargo through real human filing and Otto release and arrival entry points."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import time
from unittest.mock import patch

from otto_fixtures import dispatch_body, policy, stock, submit
from test_staff_schedules import PASSWORD, json_ok


def test_operating_parity_and_handoffs():
    import analysis
    import app as A
    import cargo_revenue
    import company
    import otto
    import va
    from flightgen import fly
    from finance_periods import Period
    from finance_reporting import transaction_ledger
    from tracker import FlightRecorder

    client = A.app.test_client()
    json_ok(client.post("/api/auth/setup", json={"password": PASSWORD}))
    json_ok(client.post("/api/settings", json={
        "volumetric_loading": True, "cargo_orders_enabled": False, "directional_cargo_demand": False,
        "enforce_airframes": True, "enforce_pilot_location": False, "enforce_ranks": False,
        "require_type_ratings": False, "require_release_signature": False, "fuel_price_gal": 3.25,
    }))
    nonce = policy(client, True, 20)
    headers = {"X-Otto-Confirmation": nonce}
    now = int(time.time())
    runways = analysis.runways(A.DATA)
    stamp = datetime.now(timezone.utc).date()
    campaign = json_ok(client.post("/api/staff/cargo-campaigns", json={
        "title":"Onward pilot deliveries", "start_date":stamp.isoformat(),
        "end_date":(stamp+timedelta(days=2)).isoformat(), "target_lbs":1,
        "destinations":["KCVG"], "rules":{"origins":["PANC"],"aircraft":["B77F"],
            "operations":["Scheduled"],"revenue_only":True,"min_cargo_lbs":1,"min_distance_nm":100},
    }),201)["id"]
    campaign_url = f"/api/staff/cargo-campaigns/{campaign}"
    json_ok(client.post(campaign_url,json={"action":"publish"}))

    def campaign_deliveries():
        return json_ok(client.get(campaign_url+"/analytics"))["summary"]["flights"]

    def human(route, frame, ids, model=None):
        with closing(A.db()) as con, con:
            code = con.execute("SELECT type FROM airframes WHERE reg=?", (frame,)).fetchone()[0]
            pounds = sum(con.execute("SELECT gross_weight_lbs FROM cargo_shipments WHERE id=?", (sid,)).fetchone()[0]
                         for sid in ids)
        booking = json_ok(client.post("/api/booking", json={"mission_id": route, "aircraft": code,
            "airframe": frame, "ofp": {"payload_lbs": pounds, **({"est_block_min": model["block_min"]} if model else {})},
            "cargo_transfer_ids": ids}))
        dep, arr = (booking["mission"][key]["icao"] for key in ("origin", "destination"))
        json_ok(client.post("/api/acars/app/start", json={"source": "MSFS", "requested_at": booking["requested_at"]}))
        recorder = FlightRecorder(booking)
        zfw = round(A.FLEET[code]["mtow_lbs"]*.55)
        for sample in fly(dep, runways[dep][0][0], arr, runways[arr][0][0], zfw=zfw,
                          fuel0=model["fuel"]["block"] if model else 120_000):
            recorder.update(sample)
        if model:
            # Match the observation inputs, leaving human filing, fuel, fleet and pay code in place.
            in_at = int(time.time()) - 2
            out_at = in_at - round(model["block_min"] * 60)
            off_at = out_at + 15*60
            recorder.oooi.update(out=out_at, off=off_at, on=off_at+round(model["flight_min"]*60), **{"in":in_at})
            ramp, burn, taxi = model["fuel"]["block"], model["fuel_used_lbs"], model["fuel"]["taxi"]
            recorder.fuel.update(out=ramp, off=ramp-taxi, on=ramp-burn, **{"in":ramp-burn})
        json_ok(client.post("/api/acars/app/complete", json={"source": "MSFS", "record": recorder.export(),
                                                            "requested_at": booking["requested_at"]}))
        report = json_ok(client.post("/api/pirep", json={}))
        if report["review_status"] == "Pending":
            json_ok(client.post(f"/api/staff/reviews/{report['id']}", json={"action": "accept"}))
        with closing(A.db()) as con:
            row = con.execute("SELECT * FROM pireps WHERE id=?", (report["id"],)).fetchone()
            assert row["review_status"] == "Accepted" and row["status"] == "Delivered", report.get("flags")
            return "PIREP:" + str(report["id"]), dict(row)

    def auto(route, frame, expect_positive=True, *, expedited=False, fail=False, ids=None):
        out_at = int(time.time()) + 180
        departure = None if expedited else datetime.fromtimestamp(out_at, timezone.utc).isoformat()
        body = dispatch_body(route, frame, departure=departure)
        if ids is not None:
            body["cargo_ids"] = ids
        flight, _, preview = submit(client, nonce, body)
        assert (preview["revenue"] > 0) is expect_positive, preview
        operation = f"OTTO:{flight}"
        if expedited:
            assert otto.advance(A.db, A.app.logger) == (1, 0)
            json_ok(client.post(f"/api/staff/otto/{flight}/expedite", headers=headers,
                                json={"reason":"Synthetic arrival time compression","confirmed":True}), 202)
            processed_at = time.time() + 1
        else:
            assert otto.advance(A.db, A.app.logger, lambda: out_at) == (1, 0)
            processed_at = preview["planned_in"] + 1
        if fail:
            with patch.object(va, "apply_airframe_movement", side_effect=RuntimeError("Synthetic fault after recognition")):
                assert otto.advance(A.db, A.app.logger, lambda: processed_at) == (1, 1)
            with closing(A.db()) as con:
                assert con.execute("SELECT status FROM otto_flights WHERE id=?", (flight,)).fetchone()[0] == "Settling"
                assert con.execute("SELECT COUNT(*) FROM cargo_commercial_effects WHERE operation=?", (operation,)).fetchone()[0] == 0
                assert con.execute("SELECT COUNT(*) FROM cargo_commercial_operations WHERE operation=?", (operation,)).fetchone()[0] == 0
                assert con.execute("SELECT COUNT(*) FROM cargo_shipments WHERE reserved_booking_key=?", (operation,)).fetchone()[0] == len(body["cargo_ids"])
            assert otto.advance(A.db, A.app.logger, lambda: processed_at + 60) == (1, 0)
        else:
            assert otto.advance(A.db, A.app.logger, lambda: processed_at) == (2, 0)
        assert otto.advance(A.db, A.app.logger, lambda: processed_at + 120) == (0, 0)
        with closing(A.db()) as con:
            row = con.execute("SELECT * FROM otto_flights WHERE id=?", (flight,)).fetchone()
            assert row["status"] == "Completed"
            assert row["revenue"] == preview["revenue"], dict(row)
            return operation, dict(row), preview

    balances = []
    deliveries = 0
    for first_human, second_human in ((True,True), (False,False), (True,False), (False,True)):
        head = stock(A, 1, now=now, destination="KCVG")[0]
        second_tail = stock(A, 1, now=now, origin="PANC", destination="KCVG")[0]
        onward = second_tail[0], head[1], head[2]
        first = human("PAC7001", head[0], [head[1]]) if first_human else auto("PAC7001", head)
        with closing(A.db()) as con:
            entry = cargo_revenue.diagnostic(con, head[1])
            assert (entry["status"], entry["station"], entry["awb"]) == ("AT_STATION", "PANC", head[2])
            assert 0 < entry["recognized_cents"] < entry["terms"]["maximum_cents"]
            terms = entry["terms"]
        second = human("PAC7008", onward[0], [onward[1]]) if second_human else auto(
            "PAC7008", onward, expedited=not first_human, fail=not first_human)
        deliveries += int(second_human)
        assert campaign_deliveries() == deliveries, {
            key: second[1].get(key) for key in ("filed_at","dep","arr","payload_lbs","distance_nm","aircraft","category","revenue")
        }
        with closing(A.db()) as con:
            entry = cargo_revenue.diagnostic(con, head[1])
            assert (entry["status"], entry["station"], entry["awb"]) == ("DELIVERED", "KCVG", head[2])
            assert entry["terms"] == terms
            assert entry["remaining_cents"] == 0 and entry["recognized_cents"] == terms["maximum_cents"]
            assert tuple(effect["operation"] for effect in entry["effects"]) == (first[0], second[0])
            balances.append(tuple(effect["amount_cents"] for effect in entry["effects"]))
    assert len(set(balances)) == 1, balances
    print("VHHH–PANC–KCVG four operator sequences, AWB sector cents:", balances)

    for volumetric in (True, False):
        json_ok(client.post("/api/settings", json={"volumetric_loading": volumetric}))
        left = stock(A, 6, now=now, origin="KCVG", destination="KCLT", aircraft="B738F", weight_lbs=5000)
        right = stock(A, 6, now=now, origin="KCVG", destination="KCLT", aircraft="B738F", weight_lbs=5000)
        baseline = json_ok(client.get("/api/va/home"))["totals"]
        _, auto_row, preview = auto("PAC1022", left[0], ids=[item[1] for item in left])
        public = json_ok(client.get("/api/va/home"))["totals"]
        assert all(public[k] == baseline[k] for k in ("flights", "hours", "cargo", "distance"))
        _, pilot_row = human("PAC1022", right[0][0], [item[1] for item in right], preview)
        for metric in ("block_min", "flight_min", "fuel_used_lbs", "payload_lbs", "revenue", "cost"):
            assert auto_row[metric] == pilot_row[metric], (volumetric, metric, auto_row[metric], pilot_row[metric])
        assert auto_row["revenue"] - auto_row["cost"] == pilot_row["profit"]
        with closing(A.db()) as con:
            tails = [con.execute("SELECT * FROM airframes WHERE reg=?", (items[0][0],)).fetchone() for items in (left, right)]
            for metric in ("location", "cycles", "hours_since_check", "hours_since_heavy", "fuel_onboard_lbs"):
                assert tails[0][metric] == tails[1][metric], (metric, tails[0][metric], tails[1][metric])
            assert tails[0]["fuel_observation_otto_id"] == auto_row["id"]
            assert tails[1]["fuel_observation_pirep_id"] == pilot_row["id"]
            assert con.execute("SELECT SUM(amount) FROM wallet WHERE pirep_id=?", (pilot_row["id"],)).fetchone()[0] > 0
            assert con.execute("SELECT COUNT(*) FROM wallet WHERE pirep_id=?", (auto_row["id"],)).fetchone()[0] == 0
            amount = sum(row["revenue"] - row["cost"] for row in company.operating_rows(con))
            assert company.operating_profit(con) == amount
            stamp = datetime.fromtimestamp(auto_row["completed_at"], timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)
            end = stamp + timedelta(days=1)
            period = Period(stamp, end, end, "Synthetic day")
            tx = transaction_ledger(con, period, {}, detail=("otto", auto_row["id"]))["transaction"]
            assert tx["treasury_amount"] == auto_row["revenue"] - auto_row["cost"]
            assert tx["cargo_allocation"] == json.loads(auto_row["settlement"])["cargo_revenue"]
        print(f"Matched 30,000 lb direct {'tariff' if volumetric else 'cost-plus'}:", {
            key: auto_row[key] for key in ("block_min", "flight_min", "fuel_used_lbs", "revenue", "cost")})

    json_ok(client.post("/api/settings", json={"volumetric_loading": True}))
    direct = A.ROUTES["PAC1022"]
    onward_route = "PAC9901"
    synthetic = dict(direct, id=onward_route, origin=direct["destination"],
                     destination=A.ROUTES["PAC1024"]["destination"])
    with patch.dict(A.ROUTES, {onward_route: synthetic}):
        fixture = stock(A, 1, now=now, origin="KCVG", destination="KMIA", aircraft="B738F")[0]
        back = stock(A, 1, now=now, origin="KCLT", destination="KCVG", aircraft="B738F")[0]
        final = stock(A, 1, now=now, origin="KCLT", destination="KMIA", aircraft="B738F")[0]
        returned = stock(A, 1, now=now, origin="KCVG", destination="KCLT", aircraft="B738F")[0]
        auto("PAC1022", fixture)
        _, _, backward = auto("PAC1103", (back[0], *fixture[1:]), expect_positive=False)
        _, _, repeat = auto("PAC1022", (returned[0], *fixture[1:]), expect_positive=False)
        assert backward["shipments"][0]["sector_revenue"] == {"amount_cents": 0, "reason": "no_forward_progress"}
        assert repeat["shipments"][0]["sector_revenue"] == {"amount_cents": 0, "reason": "sector_covered"}
        auto(onward_route, (final[0], *fixture[1:]))
        with closing(A.db()) as con:
            audit = cargo_revenue.diagnostic(con, fixture[1])
            assert len(audit["effects"]) == 2 and audit["remaining_cents"] == 0

    native = stock(A, 1, now=now, origin="KCVG", destination="KRDU", aircraft="B738F")[0]
    prepaid, recognized, approved, external, unconfirmed, left_behind, equipment = stock(
        A, 7, now=now, origin="KCVG", destination="KCLT", aircraft="B738F")
    with closing(A.db()) as con, con:
        con.execute("UPDATE cargo_shipments SET booking_key=? WHERE id=?", ("RECOVERY:" + prepaid[1], prepaid[1]))
        cargo_revenue.record_review(con, recognized[1], "recognized_legacy", None, "Synthetic prior sale", "PAC0001")
        for fixture in (approved, external, unconfirmed):
            con.execute("UPDATE cargo_shipments SET booking_key=? WHERE id=?", ("INTERLINE:" + fixture[1], fixture[1]))
        for fixture in (approved, external):
            con.execute("""INSERT INTO bridge_inbound (bridge_id, shipment_id, awb, status, gateway, dest, taken_at)
                           VALUES (?,?,?,'taken','KCVG','KCLT',?)""", (fixture[1],fixture[1],fixture[2],now))
        cargo_revenue.record_review(con, approved[1], "approved_charge", 12_345, "Synthetic approved fee", "PAC0001")
        cargo_revenue.record_review(con, external[1], "unpaid", None, "Synthetic prior review without partner pricing", "PAC0001")
        cargo_revenue.record_review(con, equipment[1], "no_charge", None, "Synthetic approved empty ULD repositioning", "PAC0001")
    choices = json_ok(client.get("/api/staff/otto/options?network=legacy&source_id=PAC1022"))["cargo"]
    assert {approved[1], external[1]} <= {item["id"] for item in choices}
    assert unconfirmed[1] not in {item["id"] for item in choices}
    rejected = client.post("/api/staff/otto/dispatch", headers=headers,
                           json=dict(dispatch_body("PAC1022", unconfirmed), action="preview"))
    assert rejected.status_code == 409 and "confirmed local Interline custody" in rejected.json["error"]
    operation, row, preview = auto("PAC1022", native, ids=[x[1] for x in (native, prepaid, recognized, approved, external, equipment)])
    by_awb = {item["awb"]: item["sector_revenue"] for item in preview["shipments"]}
    assert by_awb[native[2]]["amount_cents"] > 0
    assert by_awb[approved[2]] == {"amount_cents": 12_345, "reason": "sector_revenue"}
    assert by_awb[equipment[2]] == {"amount_cents": 0, "reason": "no_charge"}
    for fixture, reason in ((prepaid, "prepaid_recovery"), (recognized, "recognized_legacy"),
                            (external, "external_unresolved")):
        assert by_awb[fixture[2]] == {"amount_cents": None if reason == "external_unresolved" else 0, "reason": reason}
    with closing(A.db()) as con:
        audit = cargo_revenue.diagnostic(con, native[1])
        assert (audit["station"], audit["status"], audit["remaining_cents"]) == ("KRDU", "DELIVERED", 0)
        assert cargo_revenue.diagnostic(con, approved[1])["recognized_cents"] == 12_345
        assert cargo_revenue.diagnostic(con, external[1])["recognized_cents"] is None
        zero = cargo_revenue.diagnostic(con, equipment[1])
        assert zero["recognized_cents"] == zero["remaining_cents"] == zero["terms"]["maximum_cents"] == 0
        for fixture in (prepaid, recognized, external):
            assert not cargo_revenue.diagnostic(con, fixture[1])["effects"]
        assert cargo_revenue.diagnostic(con, left_behind[1])["status"] == "AT_STATION"
        effects = json.loads(row["settlement"])["cargo_revenue"]
        assert effects == preview["cargo_revenue"]
        assert effects["unresolved_awbs"] == 1
        assert set(i["shipment_id"] for i in effects["items"]) == {native[1], approved[1], equipment[1]}
        assert con.execute("SELECT COUNT(*) FROM cargo_commercial_operations WHERE operation=?", (operation,)).fetchone()[0] == 1

    # Ready, independently traceable fragments from a previously frozen commercial split.
    fragments = stock(A, 2, now=now, origin="KCVG", destination="KCLT", aircraft="B738F", weight_lbs=2000)
    original_amounts = (20_001, 19_999)
    with closing(A.db()) as con, con:
        for fragment, cents in zip(fragments, original_amounts):
            cargo_revenue.remember(con, {
                "shipment_id": fragment[1], "root_id": fragments[0][1], "model": "tariff",
                "origin": "KCVG", "destination": "KCLT", "basis_nm": A._airport_nm("KCVG", "KCLT"),
                "rate": 2.5, "chargeable_kg": 900, "weight_lbs": 2000,
                "maximum_cents": cents, "provenance": "exact_offload",
            })
    auto("PAC1022", fragments[0])
    with closing(A.db()) as con:
        assert cargo_revenue.diagnostic(con, fragments[1][1])["remaining_cents"] == original_amounts[1]
    auto("PAC1022", fragments[1])
    with closing(A.db()) as con:
        assert sum(cargo_revenue.diagnostic(con, fragment[1])["recognized_cents"] for fragment in fragments) == sum(original_amounts)
