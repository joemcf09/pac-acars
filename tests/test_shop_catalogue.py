"""Phase 1 shop migration, settlement and account lifetime checks."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import shop
import shop_catalogue as store
import va


def snapshot(con):
    return {table: [tuple(row) for row in con.execute(f"SELECT * FROM {table} ORDER BY rowid")]
            for table in ("shop_owned", "wallet", "pilots", "airframes")}


def migration(app):
    now = time.time()
    with closing(sqlite3.connect(app.DATA / "legacy.db")) as con:
        con.row_factory = sqlite3.Row
        # Build the pre-catalogue fixture without claiming current-schema readiness.
        with patch.object(store, "migrate"), patch.object(app.database_schema, "require_ready_sqlite"):
            app.prepare_database(con)
        prefs = dict(frame="carbon", featured_patches=["night_cargo"], shelf=["model737"])
        con.execute("UPDATE pilots SET prefs=?, joined=?", (json.dumps(prefs), now - 100))
        con.execute("INSERT INTO wallet(pilot_id,amount,kind) VALUES('PAC0001',12345,'adjustment')")
        con.execute("INSERT INTO airframes(reg,name,named_by) VALUES('TEST01','Example','PAC0001')")
        for item in ("carbon", "night_cargo", "model737", "jumpseat_pass", "efb_tablet", "fleet_pass_7", "unknown"):
            expiry = now + 500 if item in ("efb_tablet", "fleet_pass_7") else None
            con.execute("INSERT INTO shop_owned VALUES('PAC0001',?,?,?,?)",
                        (item, 3 if item == "jumpseat_pass" else 1, now - 50, expiry))
        con.execute("INSERT INTO shop_owned VALUES('PAC0999','gold',1,?,NULL)", (now,))
        con.execute("INSERT INTO airframes(reg,name,named_by) VALUES('TEST02','Unresolved','PAC0999')")
        con.commit()
        before = snapshot(con)
        with patch.object(app, "_hoppie_inbox_init", side_effect=RuntimeError("interrupt")):
            try:
                app.prepare_database(con)
            except RuntimeError:
                pass
            else:
                raise AssertionError("Expected interrupted migration")
        assert not con.execute("SELECT 1 FROM sqlite_master WHERE name='shop_schema'").fetchone()
        app.prepare_database(con)
        app.prepare_database(con)
        after = snapshot(con)
        # Only the two orphaned references move out of the active namespace.
        assert after["shop_owned"][-1][0] == "unresolved:PAC0999"
        assert con.execute("SELECT named_by FROM airframes WHERE reg='TEST02'").fetchone()[0] is None
        assert con.execute("SELECT pilot_id FROM shop_unresolved WHERE reg='TEST02'").fetchone()[0] == "PAC0999"
        for table in ("shop_owned", "airframes"):
            assert before[table][:-1] == after[table][:-1]
        assert before["wallet"] == after["wallet"] and before["pilots"] == after["pilots"]
        assert shop.gear_rates("PAC0001", con) == {"efb_tablet": 2}
        assert shop.fleet_pass("PAC0001", con) == now + 500
        assert con.execute("SELECT item FROM shop_unresolved WHERE reason='unknown item'").fetchone()[0] == "unknown"
        assert con.execute("SELECT count(*) FROM shop_purchase WHERE price IS NULL AND wallet_id IS NULL").fetchone()[0] == 6
        con.execute("BEGIN IMMEDIATE")
        store.publish(con, "carbon", 1, shop.FRAMES["carbon"], "retired")
        con.execute("INSERT INTO shop_product VALUES('unused','patch',20,0)")
        con.execute("INSERT INTO shop_revision VALUES('unused',1,'deleted',20,'{}')")
        con.commit()
        app.prepare_database(con)
        products = store.resolve(con)
        assert products["frame"]["carbon"]["state"] == "retired" and "unused" not in products["patch"]
        assert not con.execute("PRAGMA foreign_key_check").fetchall()
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    print("ok  populated upgrade, interrupted migration, preserved rows and repeat initialization")


def settlement(app):
    pilot = "PAC0001"
    client = app.app.test_client()
    assert client.post("/api/auth/setup", json={"password": "Synthetic-Only-123"}).status_code == 200
    va.add_tx(pilot, "adjustment", 100000, "Fixture")
    with closing(app.db()) as con:
        rows = store.resolve(con)
        for kind, expected in (("patch", shop.PATCHES), ("frame", shop.FRAMES), ("perk", shop.PERKS),
                               ("timed", shop.TIMED), ("gear", shop.GEAR), ("collectible", shop.COLLECTIBLES)):
            assert list(rows[kind]) == list(expected)
            for key, terms in expected.items():
                assert terms.items() <= rows[kind][key].items()
        assert sum(map(len, rows.values())) == 40
        assert rows["service"]["naming"]["price"] == 40000
        assert shop.REPOSITION.items() <= rows["service"]["reposition"].items()
        founders = rows["patch"]["founders_era"]
        assert store.available(founders, 1798761599) and not store.available(founders, 1798761600)
    print("ok  fresh seed fields, order, pricing and UTC boundary")

    body = dict(item="efb_tablet", revision=1, request_key="same")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: shop.buy(pilot, body["item"], body), range(2)))
    assert all(r["balance"] == 94000 for r in results)
    end = shop.expiries(pilot)["efb_tablet"]
    with closing(app.db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        terms = dict(shop.GEAR["efb_tablet"], bonus=3, days=90, price=7000)
        store.publish(con, "efb_tablet", 1, terms)
        assert con.execute("SELECT count(*) FROM wallet WHERE kind='shop'").fetchone()[0] == 1
    def post(**changes):
        return client.post("/api/shop/buy", json={**body, **changes})

    assert post().status_code == 200
    assert post(item="carbon").status_code == 409
    assert post(request_key="stale").status_code == 409
    assert client.post("/api/shop/buy", json={"item": "efb_tablet"}).status_code == 409
    assert va.balance(pilot) == 94000
    assert post(revision=2, request_key="renewal").status_code == 200
    assert va.balance(pilot) == 87000 and shop.gear_bonus(pilot) == 2
    assert shop.expiries(pilot)["efb_tablet"] == end + 90 * 86400
    with patch.object(time, "time", return_value=end):
        assert shop.gear_bonus(pilot) == 3
    with closing(app.db()) as con:
        receipts = con.execute("""SELECT p.revision,p.price,w.amount FROM shop_purchase p
                                  JOIN wallet w ON w.id=p.wallet_id ORDER BY p.wallet_id""")
        assert [tuple(r) for r in receipts] == [(1, 6000, -6000), (2, 7000, -7000)]
        try:
            con.execute("UPDATE shop_revision SET terms='{}'")
        except sqlite3.IntegrityError:
            con.rollback()
        else:
            raise AssertionError("Revision history was mutable")
    for key in ("one", "one", "two"):
        assert post(item="jumpseat_pass", request_key=key).status_code == 200
    assert shop.owned(pilot)["jumpseat_pass"] == 2
    with patch.object(store, "record", side_effect=RuntimeError("interrupt")):
        try:
            shop.buy(pilot, "gold")
        except RuntimeError:
            pass
    assert va.balance(pilot) == 86400 and "gold" not in shop.owned(pilot)
    recycle(app)
    services(app, client)
    with closing(app.db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        store.publish(con, "jumpseat_pass", 1, dict(shop.PERKS["jumpseat_pass"], max=1), "disabled")
    assert post(item="jumpseat_pass", revision=2, request_key="blocked").status_code == 400
    assert va._passes(pilot) == 2
    with closing(app.db()) as con, con:
        assert shop.use_pass(con, pilot)
    assert va._passes(pilot) == 1
    print("ok  concurrent replay, stale terms, immutable receipts, prospective renewal and rollback")


def services(app, client):
    pilot = "PAC0001"
    va.set_location(pilot, "KMIA")
    with closing(app.db()) as con, con:
        con.execute("UPDATE airframes SET location='KCVG',status='Available' WHERE reg='N738PC'")
    quote = client.post("/api/shop/reposition/quote", json={"reg": "N738PC"}).get_json()
    with closing(app.db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        for item, field, value in (("reposition", "base", 99), ("naming", "price", 30000)):
            row = con.execute("SELECT terms FROM shop_revision WHERE item=?", (item,)).fetchone()
            terms = json.loads(row[0])
            terms[field] = value
            store.publish(con, item, 1, terms)
    balance = va.balance(pilot)
    request = {"reg": "N738PC", "quote": quote["token"]}
    assert client.post("/api/shop/reposition", json=request).status_code == 400
    name = dict(reg="N738PC", name="Blue Skies", revision=1, request_key="namer", renaming=False)
    assert client.post("/api/shop/name", json=name).status_code == 409
    assert va.balance(pilot) == balance
    name["revision"] = 2
    for _ in range(2):
        assert client.post("/api/shop/name", json=name).status_code == 200
    assert va.balance(pilot) == balance - 30000
    print("ok  stale ferry and naming terms rejected, new naming fee debited once")


def recycle(app):
    import auth

    pid = "PAC0033"
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO pilots(id,name) VALUES(?, 'First')", (pid,))
        va.add_tx(pid, "adjustment", 100000, "Fixture", con=con)
        reg = con.execute("SELECT reg FROM airframes WHERE reg!='N738PC' LIMIT 1").fetchone()[0]
        original = store.subject(con, pid)
    auth._set_password(pid, "First-Fixture-Password")
    prior = app.app.test_client()
    assert prior.post("/api/auth/login", json=dict(pilot_id=pid, password="First-Fixture-Password")).status_code == 200
    assert prior.post("/api/auth/badge/issue").status_code == 200
    api_key = prior.post("/api/auth/token", json={"pilot_id": pid, "password": "First-Fixture-Password",
                                                  "label": "recycle fixture"}).get_json()["token"]
    with app.app.test_request_context("/"):
        invite_link, _row, _purpose = auth.make_invite(pid)
    invite_token = invite_link.split("set-password=", 1)[1]
    for item in ("gold", "night_cargo", "model737", "fleet_pass_7", "jumpseat_pass", "efb_tablet"):
        shop.buy(pid, item, {"revision": 2 if item == "efb_tablet" else 1, "request_key": item})
    shop.set_shelf(pid, ["model737"])
    shop.set_featured_patches(pid, ["night_cargo"])
    shop.name_airframe(pid, reg, "Example")
    with closing(app.db()) as con, con:
        con.execute("DELETE FROM pilots WHERE id=?", (pid,))
        con.execute("INSERT INTO pilots(id,name) VALUES(?,'Second')", (pid,))
        assert store.subject(con, pid) != original
        assert con.execute("SELECT count(*) FROM shop_purchase WHERE subject=?", (original,)).fetchone()[0] == 7
        assert con.execute("SELECT count(*) FROM shop_owned WHERE pilot_id=?", ("archived:" + original,)).fetchone()[0] == 6
    auth._set_password(pid, "Second-Fixture-Password")
    assert prior.get("/api/shop").status_code == 401
    assert prior.post("/api/auth/badge/tap").status_code == 401
    assert prior.get("/api/shop", headers={"Authorization": "Bearer " + api_key}).status_code == 401
    successor = app.app.test_client()
    assert successor.get("/api/auth/invite/" + invite_token).status_code == 410
    assert successor.post("/api/auth/accept", json={"token": invite_token,
                                                     "password": "Former-Link-Must-Fail-123"}).status_code == 410
    assert successor.post("/api/auth/login", json=dict(pilot_id=pid, password="Second-Fixture-Password")).status_code == 200
    assert successor.post("/api/auth/badge/issue").status_code == 200
    assert successor.post("/api/auth/badge/tap").status_code == 200
    successor_key = successor.post("/api/auth/token", json={"pilot_id": pid, "password": "Second-Fixture-Password",
                                                            "label": "successor fixture"}).get_json()["token"]
    assert successor.get("/api/shop", headers={"Authorization": "Bearer " + successor_key}).status_code == 200
    with app.app.test_request_context("/"):
        successor_invite, _row, _purpose = auth.make_invite(pid)
    assert successor.get("/api/auth/invite/" + successor_invite.split("set-password=", 1)[1]).status_code == 200
    c = successor.get("/api/shop").json
    assert not shop.owned(pid) and not c["named"] and not c["gear_bonus"] and not c["fleet_pass"]
    assert not c["featured_patches"] and not c["shelf"] and not shop.flair(pid)["frame"]
    print("ok  recycled callsign cannot inherit inventory, benefits, preferences or naming rights")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as data:
        os.environ.update(PAC_DATA_DIR=data, PAC_STAGING="1")
        shutil.copy2(ROOT / "data/runways.json", data)
        import app
        migration(app)
        settlement(app)
