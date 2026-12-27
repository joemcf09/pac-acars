"""Verify retirement notices, published eligibility and historic SOC remediation."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

from otto_fixtures import dispatch_body, policy, stock, submit
from test_acmi_schema import draft as acmi_draft
from test_soc_03a import BLOCKS
from test_soc_operations import setup, switch
from test_staff_schedules import URL, json_ok


ROOT = Path(__file__).resolve().parents[1]
RETIRED = {"B722F", "B733F"}


def schedule_api(app, owner):
    with closing(app.db()) as con, con:
        con.executemany("""INSERT INTO soc_number_block(namespace,first,last,reserved,parity,customer,label)
                            VALUES('PAC',?,?,?,?,?,?)""", BLOCKS)
    headers = {"X-Schedule-CSRF": json_ok(owner.get(URL + "/workspace"))["csrf"]}

    def write(path, data, status=200):
        return json_ok(owner.post(URL + path, json=data, headers=headers), status)

    return write


def bulk_migrate(write, count):
    plan = write("/legacy-migration", dict(action="preview"))
    prepared = write("/legacy-migration", dict(action="apply", token=plan["token"]))
    assert prepared["count"] == count
    reason = "Synthetic bulk verification"
    preview = write("/legacy-migration", dict(action="validate_publication", reason=reason))
    assert preview["count"] == count and preview["token"], preview
    assert not any(code in str(preview["warnings"]) for code in RETIRED)
    return write("/legacy-migration", dict(action="publish_all", token=preview["token"], reason=reason, confirmed=True))


def full_catalogue(app):
    owner, *_ = setup(app)
    write = schedule_api(app, owner)
    original = (ROOT / "data/routes.json").read_bytes()
    loaded_routes = json.dumps(app.ROUTES, sort_keys=True)
    with retired_fleet(app):
        plan = write("/legacy-migration", dict(action="preview"))
        assert plan["total"] == 1078 and plan["counts"] == {"grandfathered": 1068, "invalid": 10}, plan["counts"]
        ready = {row["route"]: row for row in plan["rows"] if row["status"] == "grandfathered"}
        assert sum(bool(r["excluded_retired_aircraft"]) for r in ready.values()) == 734
        assert all("range" in r["detail"] and r["issue_kind"] == "operational_restriction"
                   for r in plan["rows"] if r["status"] == "invalid")
        bulk_migrate(write, 1068)
        with closing(app.db()) as con:
            records = con.execute("""SELECT m.source,r.terms,r.release,a.detail FROM soc_legacy_migration m
                JOIN soc_revision r ON r.service=m.service AND r.rev=1
                JOIN soc_audit a ON a.service=m.service AND a.action='publish'""").fetchall()
            assert len(records) == 1068
            for source, terms, release, detail in records:
                row = ready[source]
                expected = row["eligible"]
                assert expected and not RETIRED.intersection(expected), source
                # OTTO-01F publishes operational substitutes for Flexible services.
                # Only the still-eligible source preferences belong in the terms.
                assert json.loads(terms)["legs"][0]["types"] == sorted(set(expected) & set(row["aircraft"])), source
                assert json.loads(release)["eligible"][0] == expected, source
                assert row["excluded_retired_aircraft"] == sorted(RETIRED.intersection(row["aircraft"]))
                assert json.loads(detail).get("excluded_retired_aircraft", []) == row["excluded_retired_aircraft"], source
                assert not any(code in str(row["warnings"]) for code in RETIRED)
        report = write("/legacy-migration", dict(action="preview"))
        assert report["prepared"] == 0 and sum(bool(r.get("excluded_retired_aircraft")) for r in report["rows"]) == 734
        sample = app.ROUTES["PAC1021"]
        cases = {key: dict(sample, id=key, aircraft=types) for key, types in (
            ("PAC18881", ["B733F"]), ("PAC18882", ["B722F", "UNKNOWN"]), ("PAC18883", ["B733F", "B738F"]))}
        with patch.dict(app.ROUTES, cases, clear=True), patch.dict(app.FLEET["B738F"], min_rwy_ft=30000):
            checks = write("/legacy-migration", dict(action="preview"))
            assert checks["prepared"] == 0
            retirement, missing, runway = checks["rows"]
            assert retirement["issue_kind"] == "retired_aircraft" and retirement["excluded_retired_aircraft"] == ["B733F"]
            assert missing["issue_kind"] == "missing_reference" and missing["excluded_retired_aircraft"] == ["B722F"]
            assert runway["issue_kind"] == "operational_restriction" and "runway" in runway["detail"]
            assert "B733F" not in runway["detail"]
    assert (ROOT / "data/routes.json").read_bytes() == original and json.dumps(app.ROUTES, sort_keys=True) == loaded_routes
    print("ok 1,078 routes, 1,068 published Basic services, 734 retired-aircraft notices, 10 range failures")


def retired_fleet(app):
    return patch.dict(app.FLEET, {code: dict(app.FLEET[code], retired=True) for code in RETIRED})


def snapshot(con, migrated):
    operational = ("bookings", "pireps", "flight_operations", "company_ledger", "wallet",
                   "airframes", "otto_flights", "acmi_aircraft_commitments", "acmi_contract_terms",
                   "soc_legacy_migration", "soc_sector", "soc_operating_mode")
    return ({name: [tuple(row) for row in con.execute(f"SELECT * FROM {name}")] for name in operational},
            [tuple(row) for row in con.execute("SELECT * FROM soc_revision WHERE service<>? ORDER BY service,rev", (migrated,))],
            [tuple(row) for row in con.execute("SELECT * FROM soc_revision WHERE service=? AND rev<=2 ORDER BY rev", (migrated,))])


def remediate(app):
    import company

    owner, pilot, _, observer, frames = setup(app)
    write = schedule_api(app, owner)
    source = app.ROUTES["PAC1021"]
    catalogue = {key: app.ROUTES[key] for key in ("PAC1014", "PAC1021", "PAC1023")}
    catalogue["PAC18881"] = dict(source, id="PAC18881", aircraft=["B733F"])
    date = datetime.now(timezone.utc).date()
    day = date.isoformat()

    def publish(selection, reason, effective=day):
        request = dict(selection=[selection], effective=effective, reason=reason)
        preview = write("/publication-preview", request)
        assert preview["token"], preview
        return write("/publish", dict(request, token=preview["token"]))

    with patch.dict(app.ROUTES, catalogue, clear=True):
        old = bulk_migrate(write, 4)
        rows = write("/legacy-migration", dict(action="preview"))["rows"]
        services = {r["route"]: r["service"] for r in rows}
        service = services["PAC1021"]
        assert old["revisions"][service] == 1
        detail = json_ok(owner.get(f"{URL}/service/{service}"))
        revision = dict(detail["revisions"][0]["terms"], numbers=dict(basic=250))
        selected = dict(id=service, version=detail["version"])
        edited = write("/edits", dict(selection=[selected], terms=revision))["schedules"][0]
        assert publish(edited, "Synthetic renumbering")["revisions"][service] == 2
        independent_terms = dict(revision, name="Independent Basic service", numbers=dict(basic=252),
                                 legs=[dict(revision["legs"][0], route="", types=["B733F"])])
        independent = write("/drafts", dict(terms=independent_terms), 201)
        publish(independent, "Existing independent service")

        held_service = services["PAC1023"]
        held = json_ok(owner.get(f"{URL}/service/{held_service}"))
        write("/edits", dict(selection=[dict(id=held_service, version=held["version"])],
                             terms=dict(held["revisions"][0]["terms"], notes="Pending Staff edit")))
        future_service = services["PAC1014"]
        future = json_ok(owner.get(f"{URL}/service/{future_service}"))
        edited = write("/edits", dict(selection=[dict(id=future_service, version=future["version"])],
                                      terms=dict(future["revisions"][0]["terms"], notes="Future Staff revision")))
        publish(edited["schedules"][0], "Pending publication", (date + timedelta(days=1)).isoformat())
        assert switch(owner, "soc")["mode"] == "soc"
        identity = "BSC-" + service
        booking = json_ok(pilot.post("/api/booking", json=dict(mission_id=identity, soc_revision=2,
                                                              aircraft="B733F", airframe=frames[0])))
        frame = stock(app, 1, now=time.time(), origin="KCVG", destination="KATL", aircraft="B733F")[0]
        flight, _, release = submit(owner, policy(owner, True, 10), dispatch_body(identity, frame, network="soc"))
        assert booking["flight_number"] == "PAC250" and release["revenue"] > 0
        with closing(app.db()) as con, con:
            con.execute("""INSERT INTO pireps(pilot_id,mission_id,aircraft,flight_number,block_min,demo,review_status,
                revenue,cost,profit,filed_at) VALUES('PAC0002',?,'B733F','PAC1021',70,0,'Accepted',8000,4500,3500,?)""",
                (identity, time.time() - 3600))
            company.post(con, "other", -123.45, "Synthetic historical aircraft transaction")
            con.execute("INSERT INTO acmi_customers(id,code,name) VALUES('customer','UPGR','Synthetic customer')")
            acmi_draft(con, "separate-acmi")
            con.execute("UPDATE acmi_contracts SET status='awarded' WHERE id='separate-acmi'")
            registration, asset = con.execute("SELECT reg,asset_id FROM airframes WHERE type='A306F' LIMIT 1").fetchone()
            con.execute("INSERT INTO acmi_aircraft_identities(asset_id) VALUES(?)", (asset,))
            con.execute("""INSERT INTO acmi_aircraft_commitments(id,contract_id,version,asset_id,registration,
                assigned_at,assigned_by,assignment_reason)
                VALUES('hold','separate-acmi',1,?,?,?,'PAC0001','Synthetic ACMI commitment')""", (asset, registration, int(time.time())))
            before = snapshot(con, service)

        with retired_fleet(app):
            reason = "Remove obsolete Staff aircraft assignments"
            preview = write("/legacy-migration", dict(action="preview_remediation", reason=reason))
            assert preview["ready"] == 1 and preview["blocked"] == 3, preview
            assert any(r["service"] == held_service and "draft" in r["detail"] for r in preview["rows"])
            assert any(r["service"] == future_service and "future-effective" in r["detail"] for r in preview["rows"])
            assert any(r["route"] == "PAC18881" and "No previously approved active" in r["detail"] for r in preview["rows"])
            ready = next(r for r in preview["rows"] if r["service"] == service)
            assert ready["number"] == "PAC250" and ready["eligible"] == ["B732F", "B738F"], ready
            packet = dict(action="remediate", reason=reason, token=preview["token"], confirmed=True)
            assert observer.post(URL + "/legacy-migration", json=packet).status_code == 403
            write("/legacy-migration", dict(packet, confirmed=False), 409)
            write("/legacy-migration", dict(packet, reason="Unreviewed reason"), 409)
            assert write("/legacy-migration", packet)["revisions"] == {service: 3}
            assert write("/legacy-migration", packet)["revisions"] == {service: 3}
            assert not write("/legacy-migration", dict(action="preview_remediation", reason=reason))["token"]
            later = json_ok(owner.get(f"{URL}/service/{service}"))
            assert [r["rev"] for r in later["revisions"]] == [3, 2, 1]
            assert later["revisions"][0]["terms"]["numbers"] == {"basic": 250}
            assert later["revisions"][0]["terms"]["legs"][0]["types"] == ready["eligible"]
            assert later["history"][0]["excluded_retired_aircraft"] == sorted(RETIRED)
            assert json_ok(pilot.get("/api/dispatch"))["flight"] == "PAC250"
            with closing(app.db()) as con:
                assert snapshot(con, service) == before
                assert tuple(con.execute("SELECT status,flight_number FROM otto_flights WHERE id=?", (flight,)).fetchone()) == (
                    "Committed", "PAC250")
            assert write("/legacy-migration", dict(action="preview"))["prepared"] == 0
    print("ok idempotent remediation preserves renumbered service, previous releases, active pilot and Otto bookings, ACMI and financial history")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for case in ("catalogue", "remediate"):
            with tempfile.TemporaryDirectory(prefix="pac-soc03b-") as data:
                shutil.copy2(ROOT / "data/runways.json", data)
                subprocess.run([sys.executable, __file__, case], env=dict(os.environ, PAC_DATA_DIR=data), check=True)
    else:
        import app
        (full_catalogue if sys.argv[1] == "catalogue" else remediate)(app)
