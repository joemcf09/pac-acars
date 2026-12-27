"""Name-only revisions and normalization on a copy of PAC's tracked network."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile
from time import perf_counter

from test_soc_03a import BLOCKS
from test_soc_03b import retired_fleet
from test_soc_operations import setup
from test_staff_schedules import URL, json_ok

ROOT = Path(__file__).resolve().parents[1]


def exercise(app):
    import schedule_csv

    owner, pilot, _, observer, _ = setup(app)
    headers = {"X-Schedule-CSRF": json_ok(owner.get(URL + "/workspace"))["csrf"]}
    start = datetime.now(timezone.utc).date() + timedelta(days=1)

    def post(path, body, status=200):
        return json_ok(owner.post(URL + path, json=body, headers=headers), status)

    def detail(row):
        return json_ok(owner.get(URL + "/service/" + row["id"]))

    def publish(row, effective):
        body = dict(selection=[row], effective=effective.isoformat())
        preview = post("/publication-preview", body)
        assert preview["token"], preview.get("errors")
        post("/publish", dict(body, token=preview["token"]))
        return preview

    def snapshots():
        tables = ("soc_legacy_migration", "soc_sector", "soc_rotation", "bookings", "otto_flights",
                  "cargo_reservations", "pireps", "company_ledger", "wallet")
        with closing(app.db()) as con:
            present = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return {table: list(map(tuple, con.execute(f"SELECT * FROM {table}")))
                    for table in tables if table in present}

    with closing(app.db()) as con, con:
        con.executemany("""INSERT INTO soc_number_block(namespace,first,last,reserved,parity,customer,label)
                            VALUES('PAC',?,?,?,?,?,?)""", BLOCKS)
        con.execute("""INSERT INTO soc_number_block(namespace,first,last,reserved,parity,customer,label)
                       VALUES('NAME',500,599,0,'any','','Name acceptance')""")

    with retired_fleet(app):
        report = post("/legacy-migration", dict(action="preview"))
        assert report["total"] == 1078 and report["prepared"] == 1078
        post("/legacy-migration", dict(action="apply", token=report["token"]))
        filters = dict(scheduling_model="basic", migration="migrated")
        selected = post("/bulk-selection", dict(filters=filters, for_names=True))["services"]
        assert len(selected) == 1078
        for client in (pilot, observer):
            assert client.post(URL + "/bulk-preview", json=dict(selection=selected, regenerate_names=True),
                               headers=headers).status_code == 403
        before = snapshots()
        tick = perf_counter()
        cmd = dict(selection=selected, regenerate_names=True)
        plan = post("/bulk-preview", cmd)
        assert plan["token"] and plan["counts"]["changed"] == 1078
        assert all(row["classification"] == "Automatic" for row in plan["rows"])
        post("/bulk-apply", dict(cmd, token=plan["token"], confirmed=False), 409)
        result = post("/bulk-apply", dict(cmd, token=plan["token"], confirmed=True))
        assert result["updated"] == 1078 and not result["failed"] and not result["skipped"]
        assert snapshots() == before
        assert {row["id"] for row in result["schedules"]} == {row["id"] for row in selected}
        renamed = detail(result["schedules"][0])["draft"]
        assert renamed["name"] == app.schedules.cal.route_name(renamed["legs"]) and renamed["name_mode"] == "auto"
        assert post("/bulk-preview", dict(cmd, selection=result["schedules"]))["counts"]["unchanged"] == 1078
        print(f"ok  1,078 regenerated drafts from 1,078 tracked routes in {perf_counter() - tick:.2f} s; associations retained")

    outbound = dict(origin="KCVG", destination="KCLT", departure="12:00", route="", offset=0,
                    block=90, turn=0, types=["B738F"], divisions=[])
    inbound = dict(outbound, origin="KCLT", destination="KCVG", departure="16:00")
    ending = dict(inbound, origin="KCLT", destination="KMIA", departure="16:00", block=135)
    base = dict(namespace="NAME", basis="utc", start=start.isoformat(), end=None, validity="indefinite",
                exceptions=[], suspensions=[], numbers={str(day): 511 for day in range(7)}, legs=[outbound])
    generated = post("/drafts", dict(terms=dict(base, legs=[outbound, ending])), 201)
    terms = detail(generated)["draft"]
    assert terms["name"] == "KCVG – KCLT – KMIA" and terms["name_mode"] == "auto"
    reversed_row = post("/copy", dict(selection=[generated], mode="reverse"), 201)
    assert detail(reversed_row)["draft"]["name"] == "KMIA – KCLT – KCVG"
    changed = post("/edits", dict(selection=[generated], terms=dict(terms, legs=[outbound])))["schedules"][0]
    assert detail(changed)["draft"]["name"] == "KCVG – KCLT"
    custom = post("/edits", dict(selection=[changed], terms=dict(base, name="Local network", name_mode="custom")))["schedules"][0]
    edited = post("/edits", dict(selection=[custom], terms=dict(detail(custom)["draft"], notes="Review")))["schedules"][0]
    assert detail(edited)["draft"]["name"] == "Local network"
    assert detail(edited)["draft"]["notes"] == "Review"
    ordinary_copy = post("/copy", dict(selection=[edited], mode="copy"), 201)
    assert detail(ordinary_copy)["draft"]["name"] == "Local network"
    reset = post("/edits", dict(selection=[edited], terms=dict(detail(edited)["draft"], name_mode="auto")))["schedules"][0]
    assert detail(reset)["draft"]["name"] == "KCVG – KCLT"

    pair = dict(action="create", offset=0, turn=60,
                outbound=dict(base, numbers={str(day): 520 for day in range(7)}),
                inbound=dict(base, numbers={str(day): 521 for day in range(7)}, legs=[inbound]))
    pair_result = post("/pair", pair, 201)
    assert [detail(row)["draft"]["name"] for row in pair_result["drafts"]] == ["KCVG – KCLT", "KCLT – KCVG"]
    basic = post("/drafts", dict(terms=dict(base, scheduling_model="basic", numbers={"basic": 533}, start="",
                                          legs=[dict(outbound, departure="")])), 201)
    assert detail(basic)["draft"]["name"] == "KCVG – KCLT"
    automatic_import = dict(base, name="", numbers={str(day): 530 for day in range(7)})
    custom_import = dict(base, name="Customer northbound", name_mode="custom",
                         numbers={str(day): 531 for day in range(7)}, legs=[inbound])
    csv = schedule_csv.write([("automatic", automatic_import), ("custom", custom_import)])
    preview = post("/import", dict(action="preview", csv=csv))
    assert preview["token"], preview["errors"]
    imported = post("/import", dict(action="apply", csv=csv, token=preview["token"]))
    assert [detail(row)["draft"]["name"] for row in imported["drafts"]] == ["KCVG – KCLT", "Customer northbound"]

    release = post("/drafts", dict(terms=dict(base, name="Previously named service", name_mode="custom",
                                             numbers={str(day): 545 for day in range(7)})), 201)
    publish(release, start - timedelta(days=1))
    released = detail(release)
    with closing(app.db()) as con, con:
        sector, rev = con.execute("SELECT id,rev FROM soc_sector WHERE service=? ORDER BY dep LIMIT 1",
                                  (release["id"],)).fetchone()
        con.execute("""INSERT INTO bookings(pilot_id,data,requested_at) VALUES('PAC0002',?,?)""",
                    (json.dumps(dict(mission=dict(soc=dict(service=release["id"], rev=rev, id=sector)),
                                     aircraft="B738F", airframe="N738PC")), app.time.time()))
        con.execute("INSERT INTO soc_rotation VALUES(?,?,?,?,?)",
                    ("a" * 32, 1, json.dumps({"legs": [{"service": release["id"], "leg": 1}]}),
                     "PAC0001", app.time.time()))
        # A retained contract-linked draft is protected even if its terms are from an older release.
        con.execute("UPDATE soc_service SET draft=json_set(draft,'$.contract_id','retained-contract') WHERE id=?",
                    (ordinary_copy["id"],))
    before = snapshots()
    choice = dict(id=release["id"], version=released["version"])
    cmd = dict(selection=[choice, ordinary_copy], regenerate_names=True)
    plan = post("/bulk-preview", cmd)
    assert plan["token"] is None and plan["counts"]["skipped"] == 2
    assert {row["classification"] for row in plan["rows"]} == {"Custom", "Contract protected"}
    plan = post("/bulk-preview", dict(cmd, approved_names=[choice["id"]]))
    assert plan["counts"]["changed"] == 1 and plan["counts"]["skipped"] == 1
    rename = post("/bulk-apply", dict(cmd, approved_names=[choice["id"]], token=plan["token"], confirmed=True))
    assert snapshots() == before
    assert detail(release)["revisions"][0]["terms"]["name"] == "Previously named service"
    preview = publish(rename["schedules"][0], start - timedelta(days=1))
    assert preview["counts"]["revise"] == 0 and snapshots() == before
    assert detail(release)["revisions"][0]["terms"]["name"] == "KCVG – KCLT"
    print("ok  directional and multi-sector names, copies, CSV, custom reset, authorization and retained dated release")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pac-soc-names-") as folder:
        os.environ["PAC_DATA_DIR"] = folder
        shutil.copy2(ROOT / "data/runways.json", folder)
        import app
        exercise(app)
