"""Targeted staff catalogue and pilot effect integration."""
from contextlib import closing
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PATH = "/api/staff/shop/products"


def exercise(app):
    import auth
    import va

    staff = app.app.test_client()
    pilot = app.app.test_client()
    password = "Fixture-Only-123"
    assert staff.post("/api/auth/setup", json={"password": password}).status_code == 200
    with closing(app.db()) as con, con:
        con.execute("INSERT INTO pilots(id,name,status) VALUES('PAC0088','Test Pilot','Active')")
    auth._set_password("PAC0088", password)
    assert pilot.post("/api/auth/login", json=dict(pilot_id="PAC0088", password=password)).status_code == 200
    va.add_tx("PAC0088", "adjustment", 90000, "Fixture funds")
    assert pilot.get(PATH).status_code == 403
    assert pilot.post(PATH,json={}).status_code == 403
    assert pilot.get("/api/staff/shop/history").status_code == 403
    assert app.app.test_client().get(PATH).status_code == 401
    assert staff.post(PATH,json={}).status_code == 403
    listing = staff.get(PATH).json
    assert len(listing["products"]) == 40 and staff.get(PATH).headers["Cache-Control"] == "private, no-store"

    def command(action, item, **fields):
        return staff.post(PATH, json=dict(action=action,id=item,**fields),
                          headers={"X-Shop-CSRF": listing["csrf"]})

    def buy(item, rev, key):
        return pilot.post("/api/shop/buy", json=dict(item=item, revision=rev, request_key=key))

    model = dict(name="747-200F desk model", blurb="Commemorative model", price=200, art="plane")
    patch = dict(name="Anniversary patch", blurb="First anniversary", price=80,
                 colour="#334466", accent="#eeccaa", mark="star")
    for item, kind, terms in (("test_model", "collectible", model), ("test_patch", "patch", patch)):
        assert command("create", item, kind=kind, position=4, terms=terms).status_code == 200
        assert item not in pilot.get("/api/shop").get_data(as_text=True)
        assert command("publish", item, expected=1, position=4, terms=terms).status_code == 200
    assert command("save", "test_patch", expected=2, position=0, terms={**patch, "price": 24}).status_code == 200
    assert command("publish", "test_patch", expected=2, position=0, terms=patch).status_code == 409
    assert buy("test_patch", 2, "live-while-draft").status_code == 200
    assert buy("test_model", 2, "model").status_code == 200
    assert pilot.post("/api/shop/shelf", json={"items":["test_model"]}).status_code == 200
    assert command("disable", "test_model", expected=2).status_code == 200
    assert buy("test_model", 3, "disabled").status_code == 400
    assert command("retire", "test_model", expected=3).status_code == 200
    owned = next(i for i in pilot.get("/api/shop").json["collectibles"] if i["id"] == "test_model")
    assert owned["owned"] == 1 and owned["displayed"] and not owned["on_sale"]
    assert command("delete", "test_model", expected=4).status_code == 400
    assert command("duplicate", "draft_model", source="test_model", expected=4).status_code == 200
    assert command("delete", "draft_model", expected=1).status_code == 200
    assert command("create", "draft_model", kind="collectible", position=4, terms=model).status_code == 409
    assert command("create", "bad_patch", kind="patch", position=4, terms={**patch,"colour":"wrong"}).status_code == 400
    assert command("create", "bad_dates", kind="patch", position=4, terms={**patch,"start":2,"end":1}).status_code == 400
    seeded = next(p for p in listing["products"] if p["id"] == "carbon")
    assert command("publish", "carbon", expected=1, position=1, terms={**seeded["terms"], "price": 5900}).status_code == 200
    assert buy("carbon", 1, "stale").status_code == 409
    assert buy("carbon", 2, "reconfirmed").status_code == 200

    for item, effect, cap in (("jump_alias", "jumpseat_pass", 5), ("landing_alias", "hard_landing_pass", 3),
                               ("ferry_alias", "ferry_discount_pass", 3)):
        terms = dict(name=item, blurb="Same operational effect", price=10, max=cap, icon="🎟️", effect=effect)
        assert command("create", item, kind="perk", position=1, terms=terms).status_code == 200
        assert command("publish", item, expected=1, position=1, terms=terms).status_code == 200
        assert buy(item,2,item).status_code == 200
        assert command("retire",item,expected=2).status_code == 200
    assert va._passes("PAC0088") == 1
    assert pilot.post("/api/pilot/jumpseat", json=dict(to="KMIA", kind="pass")).status_code == 200
    assert va._passes("PAC0088") == 0
    for index in range(2):
        assert buy("ferry_discount_pass",1,f"ferry-{index}").status_code == 200
    assert buy("ferry_discount_pass",1,"above-family-cap").status_code == 400
    with closing(app.db()) as con, con:
        hard = con.execute("""INSERT INTO pireps(pilot_id,filed_at,demo,review_status,aircraft,dep,arr,
            block_min,flight_number,profit,flags) VALUES ('PAC0088',?,0,'Rejected','B738F','KCVG','KMIA',
            120,'PAC7442',20000,'["Hard landing -700 fpm"]')""", (time.time(),)).lastrowid
        con.execute("UPDATE airframes SET status='Available',location='KCVG' WHERE reg='N738PC'")
    redeemed = pilot.post("/api/shop/use", json=dict(item="hard_landing_pass", pirep_id=hard))
    assert redeemed.status_code == 200, redeemed.json
    quote = pilot.post("/api/shop/reposition/quote", json=dict(reg="N738PC"))
    assert quote.status_code == 200 and quote.json["use_pass"], quote.json
    moved = pilot.post("/api/shop/reposition", json=dict(reg="N738PC", quote=quote.json["token"]))
    assert moved.status_code == 200, moved.json
    with closing(app.db()) as con:
        assert con.execute("SELECT review_status FROM pireps WHERE id=?", (hard,)).fetchone()[0] == "Accepted"
        assert con.execute("SELECT sum(qty) FROM shop_owned WHERE item IN ('landing_alias','ferry_alias')").fetchone()[0] == 0
    timed = dict(name="Fleet two weeks", blurb="Existing fleet access", price=500, days=14, icon="🗝️", effect="fleet")
    assert command("create","fleet14",kind="timed",position=2,terms=timed).status_code == 200
    assert command("publish","fleet14",expected=1,position=2,terms=timed).status_code == 200
    assert buy("fleet14",2,"timed").json["fleet_pass"]
    history = staff.get("/api/staff/shop/history?id=test_model").json["history"]
    assert [(r["action"],r["actor"]) for r in history] == [(a,"PAC0001") for a in ("retire","disable","publish","create")]
    assert history[0]["before_state"] == "disabled" and history[0]["state"] == "retired"
    print("ok staff authorization, draft/publish separation, lifecycle, audit, ownership, stale checkout and effect aliases")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as data:
        os.environ.update(PAC_DATA_DIR=data,PAC_STAGING="1")
        shutil.copy2(ROOT / "data/runways.json",data)
        import app
        exercise(app)
