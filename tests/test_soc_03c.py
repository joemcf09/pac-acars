"""Full-catalogue SOC bulk editing, allocation and publication via the Staff API."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

from otto_fixtures import stock
from test_soc_03a import BLOCKS
from test_soc_03b import retired_fleet
from test_soc_operations import setup, switch
from test_staff_schedules import URL, json_ok


ROOT = Path(__file__).resolve().parents[1]


def exercise(app):
    import auth
    import company

    owner, pilot, scheduler, observer, frames = setup(app)
    with closing(app.db()) as con, con:
        con.execute("UPDATE pilots SET staff=1 WHERE id='PAC0004'")
        company.assign(con, "PAC0003", "scheduler")
        con.execute("INSERT INTO staff_role_permissions VALUES ('scheduler','schedules.flights.edit')")
        con.execute("INSERT INTO pilots(id,name,status,staff) VALUES ('PAC0005','Observer','Active',0)")
        company.assign(con, "PAC0005", "staff_observer")
        con.executemany("""INSERT INTO soc_number_block(namespace,first,last,reserved,parity,customer,label)
                            VALUES('PAC',?,?,?,?,?,?)""", BLOCKS)
        con.execute("""INSERT INTO soc_number_block(namespace,first,last,reserved,parity,customer,label)
                      VALUES('PAC',601,609,0,'odd','', 'Odd equipment test')""")
        domestic = con.execute("SELECT id FROM soc_number_block WHERE label='US Domestic'").fetchone()[0]
        odd = con.execute("SELECT id FROM soc_number_block WHERE label='Odd equipment test'").fetchone()[0]
    auth._set_password("PAC0005", "Observer-03C-only")
    readonly = app.app.test_client()
    json_ok(readonly.post("/api/auth/login", json=dict(pilot_id="PAC0005", password="Observer-03C-only")))
    clients = {client: {"X-Schedule-CSRF": json_ok(client.get(URL + "/workspace"))["csrf"]}
               for client in (owner, observer, scheduler)}
    day = datetime.now(timezone.utc).date()
    date = day.isoformat()

    def send(path, body, status=200, client=owner):
        return json_ok(client.post(URL + path, json=body, headers=clients.get(client, {})), status)

    def service(key):
        return json_ok(owner.get(URL + "/service/" + key))

    def selection(rows):
        return [dict(id=row["id"], version=row["version"]) for row in rows]

    def command(rows, changes=None, **fields):
        return dict(selection=selection(rows), changes=changes or {}, reason="Verified synthetic network edit",
                    effective=date, **fields)

    def edit(changes, rows, **fields):
        request = command(rows, changes, **fields)
        preview = send("/bulk-preview", request)
        assert preview["token"], preview["counts"]
        result = send("/bulk-apply", dict(request, token=preview["token"], confirmed=True))
        return preview, result

    def publish(rows, **fields):
        request = dict(selection=selection(rows), effective=fields.pop("effective", date),
                       reason="Synthetic network publication", **fields)
        preview = send("/publication-preview", request)
        assert preview["token"], preview["errors"][:5]
        return send("/publish", dict(request, token=preview["token"]))

    original_json = (ROOT / "data/routes.json").read_bytes()
    with retired_fleet(app):
        report = send("/legacy-migration", dict(action="preview"))
        assert report["total"] == 1078 and report["prepared"] == 1068
        send("/legacy-migration", dict(action="apply", token=report["token"]))
        first = json_ok(owner.get(URL + "?state=draft&scheduling_model=basic"))
        second = json_ok(owner.get(URL + "?state=draft&scheduling_model=basic&page=2"))
        assert len(first["services"]) == 25 and first["matching"] == 1068
        assert not {r["id"] for r in first["services"]} & {r["id"] for r in second["services"]}
        filters = dict(state="draft", scheduling_model="basic", migration="migrated")
        all_drafts = send("/bulk-selection", dict(filters=dict(filters, page=2)))["services"]
        assert len(all_drafts) == 1068
        assert all(row["migrated"] for row in all_drafts)
        assert send("/bulk-selection", dict(filters=filters), client=scheduler)["matching"] == 1068
        for user in (pilot, readonly):
            send("/bulk-selection", dict(filters=filters), 403, client=user)
        assert len(send("/bulk-selection", dict(filters=dict(filters, grandfathered="yes")))["services"]) == 1068
        assert send("/bulk-selection", dict(filters=dict(filters, assignment="restricted")))["matching"] == 0
        assert send("/bulk-selection", dict(filters=dict(filters, number_first=1021, number_last=1022)))["matching"] == 2

        started = perf_counter()
        req = command(all_drafts, dict(group=dict(action="set", value="  Regional Network  ")))
        plan = send("/bulk-preview", req, client=observer)
        planned = perf_counter() - started
        assert plan["counts"]["changed"] == 1068 and plan["token"]
        assert all(r["fields"] == ["group"] for r in plan["rows"])
        first_draft = all_drafts[0]
        assert service(first_draft["id"])["version"] == first_draft["version"]
        send("/bulk-apply", dict(req, confirmed=False, token=plan["token"]), 409, client=observer)
        # An injected second write failure rolls back versions, logs, drafts and receipt.
        real_save = app.schedules.save_draft
        hits = 0
        small = command(all_drafts[:2], req["changes"])
        staged = send("/bulk-preview", small)
        def fail_second(*args, **kwargs):
            nonlocal hits
            hits += 1
            if hits == 2:
                raise RuntimeError("Synthetic interruption")
            return real_save(*args, **kwargs)
        with patch.object(app.schedules, "save_draft", side_effect=fail_second), patch.object(app.app, "log_exception"):
            response = owner.post(URL + "/bulk-apply", json=dict(small, token=staged["token"], confirmed=True),
                                  headers=clients[owner])
            assert response.status_code == 500
        assert all(service(row["id"])["version"] == row["version"] for row in all_drafts[:2])

        started = perf_counter()
        packet = dict(req, confirmed=True, token=plan["token"])
        saved = send("/bulk-apply", packet, client=observer)
        confirmed = perf_counter() - started
        assert saved["updated"] == 1068 and send("/bulk-apply", packet, client=observer) == saved
        assert send("/bulk-preview", req, 409)["error"]
        print(f"1068 full-catalogue group edits: preview {planned:.2f}s, confirm {confirmed:.2f}s.")

        new = send("/bulk-selection", dict(filters=dict(filters, group="regional network")))["services"]
        reverse_route = next(key for key, row in app.ROUTES.items()
                             if row["origin"]["icao"] == "KATL" and row["destination"]["icao"] == "KCVG")
        pair = [r for r in new if r["terms"]["legs"][0]["route"] in {"PAC1021", reverse_route}]
        assert len(pair) == 2
        by_origin = {row["terms"]["legs"][0]["origin"]: row for row in pair}
        pair_options = dict(block=domestic, start=202, pair=True, order="route")
        capacity = send("/bulk-preview", command(pair, renumber=dict(pair_options, capacity_only=True)))
        assert capacity["capacity"]["required"] == 2 and capacity["capacity"]["assigned"] == 0 and not capacity["token"]
        request = command(pair, renumber=pair_options)
        proposal = send("/bulk-preview", request)
        again = send("/bulk-preview", request)
        assert proposal["rows"] == again["rows"]
        numbers = {r["after"]["numbers"]["basic"] for r in proposal["rows"]}
        assert numbers == {202, 203}, proposal
        assert proposal["capacity"]["required"] == 2 and proposal["capacity"]["shortfall"] == 0
        odd_request = command(pair, renumber=dict(block=odd, start=609, pair=True, order="route"))
        exhausted = send("/bulk-preview", odd_request)
        assert exhausted["capacity"]["shortfall"] == 1 and not exhausted["token"]
        odd_request["renumber"]["manual"] = {pair[0]["id"]: 608}
        assert any("parity" in " ".join(r["errors"]) for r in send("/bulk-preview", odd_request)["rows"])

        with closing(app.db()) as con, con:
            con.execute("INSERT INTO bookings(pilot_id,data,requested_at) VALUES (?,?,?)",
                        ("PAC0003", json.dumps(dict(flight_number="PAC202", mission=dict(category="Charter"))), 1))
        send("/bulk-apply", dict(request, token=proposal["token"], confirmed=True), 409)
        revised_options = dict(pair_options, manual={by_origin["KCVG"]["id"]: 210}, exclude=[by_origin["KATL"]["id"]])
        proposal, result = edit({}, pair, renumber=revised_options)
        assert result["updated"] == result["excluded"] == 1
        export = command([service(by_origin["KCVG"]["id"])], dict(group=dict(action="clear")))
        receipt = send("/bulk-preview", export)
        assert "PAC" in send("/bulk-export", dict(export, review=receipt["review"]))["csv"]
        assert sum(r.get("publishable", False) for r in send("/legacy-migration", dict(action="preview"))["rows"]) == 1068
        saved_drafts = send("/bulk-selection", dict(filters=filters))["services"]
        assert publish(saved_drafts, migration=True)["revisions"][by_origin["KCVG"]["id"]] == 1
        legacy = send("/legacy-migration", dict(action="preview"))
        assert legacy["prepared"] == 0 and legacy["uncovered"] == 10
        assert switch(owner,"soc",source=["PAC1021"])["mode"] == "soc"
        before = service(by_origin["KCVG"]["id"])
        assert before["revisions"][0]["terms"]["numbers"] == {"basic":210}
        offer = "BSC-" + before["id"]
        substitute = stock(app, 1, now=datetime.now(timezone.utc).timestamp(),
                           origin="KCVG", destination="KATL", aircraft="MD11F")[0]
        booking = json_ok(pilot.post("/api/booking", json=dict(mission_id=offer, soc_revision=1,
                                                               aircraft="MD11F", airframe=substitute[0])))
        assert booking["flight_number"] == "PAC210"
        options = dict(block=domestic, manual={before["id"]:222})
        # A pending draft from an earlier edit is also protected.
        edit(dict(group=dict(action="clear"), category=dict(action="set",value="Feeder"),
                  aircraft_assignment=dict(action="set",value="restricted")), [before], renumber=options)
        updated = service(before["id"])
        blocked = send("/bulk-preview", command([updated], dict(group=dict(action="set",value="Other"))))
        assert blocked["counts"]["blocked"] == 1
        publish([updated], effective=(day + timedelta(days=1)).isoformat())
        assert json_ok(pilot.get("/api/dispatch"))["flight"] == "PAC210"
        after = service(before["id"])
        assert [r["terms"]["numbers"]["basic"] for r in after["revisions"]] == [222, 210]
        assert after["revisions"][0]["terms"]["category"] == "Feeder" and not after["revisions"][0]["terms"]["group"]
        assert after["revisions"][0]["terms"]["aircraft_assignment"] == "restricted"
        assert switch(owner,"legacy")["mode"] == "legacy"
    assert (ROOT / "data/routes.json").read_bytes() == original_json

    # Keep a distinct Advanced weekday pattern and let compatible one-number
    # patterns use the same versioned draft workflow.
    advanced = dict(name="Through service", namespace="PAC", basis="utc", start=date,
                    validity="indefinite", numbers={"1":301,"4":304},
                    legs=[dict(origin="KCVG",destination="KATL",departure="23:40",block=90,types=["B738F"])])
    adv = send("/drafts",dict(terms=advanced),201)
    plan = send("/bulk-preview",command([adv],renumber=dict(block=domestic,start=299)))
    assert not plan["token"] and "weekday-number pattern" in plan["rows"][0]["errors"][0]
    _, changes = edit(dict(group=dict(action="set",value="REGIONAL NETWORK")), [adv],
                      renumber=dict(block=domestic,exclude=[adv["id"]]))
    adv_doc = service(adv["id"])["draft"]
    assert adv_doc["group"] == "Regional Network" and adv_doc["numbers"] == advanced["numbers"]
    assert changes["updated"] == 1
    common = send("/drafts",dict(terms=dict(advanced,name="Dated bulk number",numbers={"1":305,"4":305})),201)
    publish([common])
    previous = service(common["id"])
    edit({}, [previous], renumber=dict(block=domestic,manual={common["id"]:306}))
    pending = service(common["id"])
    assert pending["revisions"][0] == previous["revisions"][0]
    publish([pending], effective=(day + timedelta(days=1)).isoformat())
    final = service(common["id"])
    assert final["revisions"][0]["terms"]["numbers"] == {"1":306,"4":306}
    assert final["revisions"][0]["terms"]["legs"] == previous["revisions"][0]["terms"]["legs"]
    assert final["history"][0]["flight_number_change"]["previous"]["numbers"] == {"1":305,"4":305}

    base = dict(scheduling_model="basic", name="Synthetic scaling", namespace="NET", category="Mainline",
                start="", numbers={"basic":1}, legs=[dict(origin="KCVG",destination="KATL",block=90,types=["B738F"])])
    specimen = send("/drafts", dict(terms=base), 201)
    _, _ = edit(dict(types=dict(action="add",value=["B763F"]),
                     divisions=dict(action="add",value=["PAC Feeder","PAC Heavy"]),
                     start=dict(action="set",value=date),
                     end=dict(action="set",value=(day + timedelta(days=30)).isoformat())), [specimen])
    state = service(specimen["id"])
    assert state["draft"]["legs"][0]["types"] == ["B738F","B763F"]
    assert state["draft"]["legs"][0]["divisions"] == ["PAC Feeder","PAC Heavy"]
    assert state["draft"]["start"] == date
    edit(dict(types=dict(action="remove",value=["B763F"]),
              divisions=dict(action="remove",value=["PAC Heavy"])), [state])
    state = service(specimen["id"])
    assert state["draft"]["legs"][0]["types"] == ["B738F"] and state["draft"]["legs"][0]["divisions"] == ["PAC Feeder"]
    edit(dict(types=dict(action="replace",value=["B763F"]),
              divisions=dict(action="replace",value=["PAC Mainline"]),
              aircraft_assignment=dict(action="set",value="restricted")), [state])
    state = service(specimen["id"])
    assert state["draft"]["legs"][0]["types"] == ["B763F"] and state["draft"]["legs"][0]["divisions"] == ["PAC Mainline"]
    blocked = send("/bulk-preview", command([state],dict(types=dict(action="remove",value=["B763F"]))))
    assert blocked["counts"]["blocked"] == 1 and not blocked["token"]
    edit(dict(divisions=dict(action="clear"),start=dict(action="clear"),end=dict(action="clear")), [state])
    state = service(specimen["id"])
    assert state["draft"]["legs"][0]["divisions"] == [] and state["draft"]["start"] == "" and state["draft"]["end"] is None

    terms = app.schedules.encode(app.schedule_admin.cal.definition(base, app.AIRPORTS, app.ROUTES,
                                  app.schedule_fleet(), {d["name"] for d in app.DIVISIONS}))
    with closing(app.db()) as con, con:
        con.executemany("INSERT INTO soc_service VALUES (?,1,?,0,'PAC0001')", [
            (uuid4().hex, app.schedules.encode(dict(json.loads(terms), numbers={"basic":n}))) for n in range(2000, 3800)])
    synthetic = send("/bulk-selection",dict(filters=dict(namespace="NET")))["services"]
    synthetic = [row for row in synthetic if row["id"] != specimen["id"]]
    assert len(synthetic) == 1800
    started = perf_counter()
    _, changed = edit(dict(group=dict(action="set",value="Synthetic network")),synthetic)
    assert changed["updated"] == 1800
    print(f"1800 synthetic services: review and confirm {perf_counter()-started:.2f}s.")
    print("ok bulk selection, stale confirmation, rollback, parity, pairing, migration publication and live booking preservation")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc03c-") as folder:
        os.environ["PAC_DATA_DIR"] = folder
        shutil.copy2(ROOT / "data/runways.json", folder)
        import app
        exercise(app)
