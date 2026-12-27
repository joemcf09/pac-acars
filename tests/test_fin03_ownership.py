"""Audited classification, prospective coverage and registered dry-lease obligations."""
import subprocess
import sys
import time

from test_fin03_fleet_economics import PATH, change
from test_staff_schedules import PASSWORD, json_ok


def test_fin03_ownership_readiness_and_contracts():
    import app as A
    import auth
    import company
    import fleet_economics
    import fleet_market

    owner = A.app.test_client()
    json_ok(owner.post("/api/auth/setup", json={"password": PASSWORD}))
    manager = A.app.test_client()
    with A.db() as con:
        con.execute("INSERT INTO pilots(id,name,status) VALUES ('PAC0312','Fleet Manager','Active')")
        company.assign(con, "PAC0312", "fleet_mgr")
    auth._set_password("PAC0312", PASSWORD)
    json_ok(manager.post("/api/auth/login", json={"pilot_id":"PAC0312","password":PASSWORD}))
    action = {"revision":0, "action":"reference", "reason":"Synthetic review"}
    preview = json_ok(owner.post(PATH, json=action))
    assert preview["coverage"]["unclassified"] == preview["coverage"]["total"] > 0
    assert preview["coverage"]["eligible"] == 0
    zero = owner.post(PATH, json={**action, "preview":preview["preview"], "apply":True, "accept_coverage":True})
    assert zero.status_code == 400 and "at least one eligible" in zero.json["error"]
    roster = json_ok(manager.get("/api/staff/airframes"))["airframes"]
    select = lambda frame: {key:frame[key] for key in ("reg", "asset_id")}
    path = "/api/staff/airframes/ownership"
    owned = {"ownership":"owned", "reason":"Isolated balance sheet inventory", "airframes":[select(x) for x in roster[:2]]}
    assert A.app.test_client().post(path, json=owned).status_code in (401, 403)
    assert manager.post(path, json={**owned, "preview":"stale", "apply":True}).status_code == 409
    change(manager, owned, path)
    dormant = json_ok(owner.get(PATH))["coverage"]
    assert dormant["owned"] == 2 and dormant["unresolved"] == dormant["unclassified"]
    pending = json_ok(owner.post(PATH, json=action))
    assert pending["coverage"]["eligible"] == 2 and pending["coverage"]["legacy"] > 0
    assert owner.post(PATH,json={**action, "preview":pending["preview"], "apply":True}).status_code == 400
    change(owner, {**action, "accept_coverage":True})

    add = {"reg":"FIN-MANUAL", "type":"MD11F", "location":"KCVG"}
    assert owner.post("/api/staff/airframes", json=add).status_code == 400
    json_ok(owner.post("/api/staff/airframes", json={**add,"ownership":"owned"}))
    due = int(time.time()) + 3600
    agreement = {"reference":"TEST-AGREEMENT-001", "lessor":"Synthetic lessor", "monthly":98765,
                 "next_payment":due, "confirmed":True}
    dry = {"ownership":"leased", "reason":"Isolated signed contract reviewed", "airframes":[{**select(roster[2]),"agreement":agreement}]}
    assert manager.post(path, json=dry).status_code == 400
    assert owner.post(path, json={**dry,"airframes":[select(roster[2])]}).status_code == 400
    change(owner, dry, path)
    assert owner.post(path, json={**dry,"airframes":[{**select(roster[3]),"agreement":agreement}]}).status_code == 400
    with A.db() as con:
        con.execute("UPDATE airframes SET ownership='leased',lease_rate=80500,next_payment=? WHERE asset_id=?",
                    (due + 86400, roster[3]["asset_id"]))
    repair = {**agreement, "reference":"TEST-AGREEMENT-002"}
    retained = change(owner, {**dry, "airframes":[{**select(roster[3]), "agreement":repair}]}, path)["changes"][0]
    assert retained["after"]["lease_rate"] == 80500 and retained["after"]["next_payment"] == due + 86400
    fresh = subprocess.check_output([sys.executable, "-c", "import app; print(app.db().execute("
        "'SELECT ownership FROM airframes WHERE reg=?', ('FIN-MANUAL',)).fetchone()[0])"], text=True)
    assert fresh.splitlines()[-1] == "owned"
    with A.db() as con:
        assert con.execute("SELECT COUNT(*) FROM company_ledger WHERE kind IN ('lease','aircraft_purchase')").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM staff_role_audit WHERE action=?", (fleet_economics.OWNERSHIP_ACTION,)).fetchone()[0] == 5
        fleet_market.tick(con, lambda *_:None, due + 1)
        fleet_market.tick(con, lambda *_:None, due + 1)
        assert [r[0] for r in con.execute("SELECT amount FROM company_ledger WHERE kind='lease'")] == [-98765]
