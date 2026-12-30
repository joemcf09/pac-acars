"""Pilot-scoped Interline projections over synthetic ledger and Bridge data."""
from concurrent.futures import ThreadPoolExecutor
import json
import time

from ux_04_fixtures import client_for, fixtures


MARKET = "/api/interline?workspace=marketplace"


def seed_marketplace(app, accounts, count=27):
    import bridge
    import group

    now = time.time()
    group.PARTNERS.update(at=now, members=[
        {"code":"ARC", "name":"Arctic Air", "gateways":{"KCVG":["KJFK"]}},
        {"code":"FAE", "name":"Florida Air Express", "gateways":{"PANC":["KLAX"]}},
        {"code":"EMPTY", "name":"No fixture inventory", "gateways":{}},
    ])
    own, other = accounts["pilot"], accounts["observer"]
    with app.db() as con:
        for index in range(count):
            bridge._record_intake(con, dict(id=f"ARC-UX04-{index}", gateway="KCVG", dest="KJFK", from_va="ARC",
                                          lb=700 + index, pcs=1, description=f"Fixture shipment {index:03}",
                                          deadline=now + (index + 1) * 3600, arrived_flight="ARC102"), now - index)
        samples = {}
        for ref, gateway, final, partner in [
            ("legacy", "PANC", "VHHH", "FAE"), ("transfer", "KCVG", "KLAX", "FAE"),
            ("inbound-delivered", "KVCV", "KJFK", "FAE"), ("private-history", "KDFW", "KLAX", "FAE"),
            ("reserved", "KCVG", "KLAX", "FAE"), ("known-unknown-partner", "PANC", "VHHH", "ZZTEST"),
        ]:
            bridge._record_intake(con, dict(id=ref, gateway=gateway, dest=final, from_va=partner, lb=600, pcs=2,
                                          description=ref.replace("-", " ").title()), now)
            samples[ref] = con.execute("SELECT shipment_id,awb FROM bridge_inbound WHERE bridge_id=?", (ref,)).fetchone()
        con.execute("UPDATE pilots SET location='KCVG' WHERE id=?", (own,))
        con.execute("UPDATE cargo_shipments SET current_station='KSEA',status='HELD_AT_STATION' WHERE id=?", (samples["transfer"][0],))
        con.execute("UPDATE bridge_inbound SET status='delivered',delivered_at=? WHERE bridge_id='inbound-delivered'", (now,))
        con.execute("UPDATE cargo_shipments SET status='DELIVERED',current_station='KJFK' WHERE id=?", (samples["inbound-delivered"][0],))
        con.execute("UPDATE bridge_inbound SET status='released' WHERE bridge_id='private-history'")
        con.execute("UPDATE cargo_shipments SET status='WITHDRAWN' WHERE id=?", (samples["private-history"][0],))
        con.execute("UPDATE cargo_shipments SET status='BOOKED',reserved_booking_key=? WHERE id=?",
                    (f"{other}:{now}", samples["reserved"][0]))
        con.execute("INSERT INTO bookings(pilot_id,requested_at,data) VALUES(?,?,?)",
                    (other, now, json.dumps({"flight_number":"PAC9866","requested_at":now})))
        con.executemany("""INSERT INTO cargo_movements(shipment_id,event_key,event_type,event_time,to_station,pilot_id,flight_number,status,details)
            VALUES(?,?,?,?,?,?,?,?,?)""", [
            (samples["private-history"][0], "UX-private", "TRANSFER_RELEASED", now-2, "KDFW", other, "PAC9901", "AT_STATION", '{"action":"idle"}'),
            (samples["private-history"][0], "UX-private-dated", "TRANSFER_CANCELLED", now-3, "KDFW", other, "PAC9903", "AT_STATION", '{"action":"expired"}'),
            (samples["private-history"][0], "UX-private-cancelled", "TRANSFER_CANCELLED", now-4, "KDFW", other, "PAC9904", "AT_STATION", '{"action":"cancelled"}'),
            (samples["transfer"][0], "UX-onward", "FLIGHT_ARRIVAL", now-1, "KSEA", own, "PAC9001", "HELD_AT_STATION", '{}'),
            (samples["inbound-delivered"][0], "UX-delivered", "FLIGHT_ARRIVAL", now, "KJFK", own, "PAC9002", "DELIVERED", '{}'),
        ])
    return samples


def test_interline_market_traffic_is_bounded_and_pilot_scoped(monkeypatch):
    import app as A
    import bridge

    accounts = fixtures(A)
    samples = seed_marketplace(A, accounts)
    pilot, other = (client_for(A, accounts[key]) for key in ("pilot","observer"))
    monkeypatch.setattr(bridge, "_call", lambda *args: (_ for _ in ()).throw(AssertionError("Unexpected Bridge request")))
    monkeypatch.setitem(bridge.STATUS, "last_error", "Synthetic Bridge error with private configuration")
    monkeypatch.setattr(bridge, "_cfg", lambda: (True, "https://example.test/bridge", "synthetic-api-secret"))
    assert A.app.test_client().get(MARKET).status_code == 401
    with A.db() as con:
        before = tuple(con.iterdump())
    response = pilot.get(MARKET + "&summary=1")
    assert response.headers["Cache-Control"] == "private, no-store"
    first = response.json
    assert first["location"] == "KCVG" and first["sync_problem"]
    assert "synthetic-api-secret" not in response.text and "private configuration" not in response.text
    assert first["total"] == first["stats"]["available"] == 30
    assert first["stats"]["available_lbs"] == sum(range(700,727)) + 1800
    assert first["stats"]["reservations"] == 0
    assert first["stations"] == [{"station":"KCVG","shipments":27}, {"station":"KSEA","shipments":1}, {"station":"PANC","shipments":2}]
    assert [row["code"] for row in first["partners"]] == ["ARC","FAE","ZZTEST"]
    assert len(first["rows"]) == 25 and first["rows"][0]["description"] == "Fixture shipment 000"
    second = pilot.get(MARKET + "&page=2").json
    assert len(second["rows"]) == 5 and second["stations"] == first["stations"]
    filtered = pilot.get(MARKET + "&partner=ARC&minimum=710&sort=weight").json
    assert filtered["total"] == 17 and filtered["rows"][0]["pounds"] == 726
    assert pilot.get(MARKET + "&q=shipment+012").json["total"] == 1
    assert pilot.get(MARKET + "&availability=intermediate").json["rows"][0]["station"] == "KSEA"
    assert pilot.get(MARKET + "&station=KVCV").json["total"] == 0

    reserved_id, _ = samples["reserved"]
    assert not pilot.get(MARKET + "&tab=reservations").json["rows"]
    assert other.get(MARKET + "&tab=reservations").json["rows"][0]["flight"] == "PAC9866"
    assert pilot.get(MARKET + "&shipment=" + reserved_id).json["shipment"]["flight"] is None
    private_id, _ = samples["private-history"]
    assert pilot.get(MARKET + "&shipment=" + private_id).status_code == 404
    assert other.get(MARKET + "&shipment=" + private_id).status_code == 200
    assert {row["phase"] for row in pilot.get(MARKET + "&tab=history").json["rows"]} == {"movement","delivered"}
    assert [item["phase"] for item in other.get(MARKET + "&tab=history").json["rows"]] == ["expired", "expired", "cancelled"]
    result = pilot.get(MARKET + "&shipment=" + samples["legacy"][0]).json
    assert result["shipment"]["deadline"] is None and result["movements"][0]["event_type"] == "INTERLINE_RECEIVED"
    with A.db() as con:
        assert tuple(con.iterdump()) == before

    claim = "/api/cargo/shipments/" + first["rows"][0]["id"] + "/claim"
    with ThreadPoolExecutor(2) as team:
        outcomes = list(team.map(lambda client: (client, client.post(claim).status_code), (pilot, other)))
    assert sorted(status for _, status in outcomes) == [200, 400]
    winner = next(client for client, status in outcomes if status == 200)
    loser = next(client for client, status in outcomes if status == 400)
    assert winner.get(MARKET + "&summary=1").json["stats"]["reservations"] >= 1
    assert loser.get(MARKET + "&shipment=" + first["rows"][0]["id"]).json["shipment"]["can_release"] is False
    assert loser.delete(claim).status_code == 200
    assert loser.post(claim).status_code == 400
    assert winner.delete(claim).status_code == 200
    assert loser.post(claim).status_code == 200
