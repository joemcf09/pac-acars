"""Synthetic operational inputs shared by the PAC-OPT-01A exercises."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import time
from unittest.mock import patch


def check(response, expected=200):
    if response.status_code != expected:
        raise ValueError(f"{response.request.path} returned HTTP {response.status_code}, expected {expected}")
    return response.get_json()


def prepare_commercial(app, owner, now):
    """Publish a dated SOC service and assign a separate aircraft to an ACMI contract."""
    from test_acmi_admin import post as acmi_post, terms as contract_terms
    from test_staff_schedules import example

    day = datetime.fromtimestamp(now, timezone.utc).date() + timedelta(days=2)
    schedule = "/api/staff/schedules"
    csrf = {"X-Schedule-CSRF": check(owner.get(schedule + "/workspace"))["csrf"]}
    terms = dict(example("Synthetic recovery schedule", "REC", 410), start=day.isoformat(), end=day.isoformat(),
                 numbers={str(day.weekday()): 410})
    draft = check(owner.post(schedule + "/drafts", headers=csrf, json={"terms": terms}), 201)
    selection = {"selection": [draft], "effective": day.isoformat()}
    preview = check(owner.post(schedule + "/publication-preview", headers=csrf, json=selection))
    assert preview["token"], "Synthetic SOC draft did not validate"
    check(owner.post(schedule + "/publish", headers=csrf, json=selection | {"token": preview["token"]}))

    customer = acmi_post(owner, "/customers", dict(code="RECOVERY", name="Synthetic Recovery Customer", active=True))
    proposal = dict(contract_terms(customer["id"]), name="Synthetic staffed recovery contract",
                    starts_at=now + 86400, ends_at=now + 86400 * 30)
    entry = acmi_post(owner, "/drafts", {"action": "create", "proposal": proposal})
    contract = "/contracts/" + entry["id"]
    awarded = acmi_post(owner, contract + "/award", {"revision": entry["revision"], "confirmed": True,
                        "reason": "Synthetic commercial award."})
    with closing(app.db()) as con, con:
        con.execute("""INSERT INTO airframes(reg,type,location,status,ownership,hours_since_heavy)
                       VALUES ('REC-ACMI','A306F','EPWA','Available','owned',0)""")
        asset = con.execute("SELECT asset_id FROM airframes WHERE reg='REC-ACMI'").fetchone()[0]
    committed = acmi_post(owner, contract + "/aircraft", {"action": "assign", "asset_id": asset,
                          "revision": awarded["revision"], "confirmed": True, "reason": "Synthetic aircraft review."})
    assert committed["assignment_id"]
    return {"service": draft["id"], "contract": contract.split("/")[-1], "assignment": committed["assignment_id"]}


def partner_sync(index):
    import bridge

    piece = dict(id=f"RECOVERY-PARTNER-{index}", gateway="KCVG", dest="KCLT", lb=400, pcs=3,
                 from_va="FIXTURE", description="Synthetic parcel", shc=["GEN"])
    with patch.object(bridge, "_cfg", return_value=(True, "https://isolated.invalid", "synthetic")), patch.object(
            bridge, "_call", side_effect=lambda method, path, body=None:
            {"shipments": [piece]} if path.endswith("/waiting") else {"ok": True}):
        result = bridge.sync()
    error = result.get("error") or bridge.STATUS.get("last_error")
    if error or result.get("busy"):
        return {"ok": False, "reason": "database contention" if error and "locked" in error else "sync rejected"}
    with closing(bridge.C["db"]()) as con:
        taken = con.execute("SELECT status FROM bridge_inbound WHERE bridge_id=?", (piece["id"],)).fetchone()
    return {"ok": bool(taken and taken["status"] == "taken")}


def book_human(client, frame):
    registration, sid, _ = frame
    return check(client.post("/api/booking", json=dict(mission_id="PAC1022", aircraft="B738F",
                      airframe=registration, cargo_transfer_ids=[sid], ofp={"payload_lbs": 4000})))


def file_human(app, client, owner, frame, *, native=None):
    import analysis
    from flightgen import fly
    from tracker import FlightRecorder

    start = time.monotonic()
    booking = book_human(client, frame)
    launch = {"source": "MSFS", "requested_at": booking["requested_at"]}
    desktop, headers = native or (client, {})
    start_request = time.monotonic()
    check(desktop.post("/api/acars/app/start", json=launch, headers=headers))
    start_ms = round((time.monotonic()-start_request)*1000)
    runways = analysis.runways(app.DATA)
    recorder = FlightRecorder(booking)
    for sample in fly("KCVG", runways["KCVG"][0][0], "KCLT", runways["KCLT"][0][0],
                      zfw=round(app.FLEET["B738F"]["mtow_lbs"] * .55), fuel0=25000):
        recorder.update(sample)
    check(desktop.post("/api/acars/app/complete", json=launch | {"record": recorder.export()}, headers=headers))
    report = check(client.post("/api/pirep", json={}))
    if report["review_status"] == "Pending":
        check(owner.post(f"/api/staff/reviews/{report['id']}", json={"action": "accept"}))
    with closing(app.db()) as con:
        filed = con.execute("SELECT review_status,revenue,cost FROM pireps WHERE id=?", (report["id"],)).fetchone()
    assert filed["review_status"] == "Accepted"
    return {"accepted": 1, "revenue": filed["revenue"], "cost": filed["cost"], "acars_start_ms": start_ms,
            "elapsed_ms": round((time.monotonic()-start)*1000)}
