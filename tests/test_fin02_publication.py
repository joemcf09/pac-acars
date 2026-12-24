"""FIN-02 snapshot integrity, CEO authorization, isolation and pilot treasury parity."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from threading import Event
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-fin02-") as tmp:
        shutil.copy2(ROOT / "data" / "runways.json", tmp)
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env={**os.environ, "PAC_DATA_DIR": tmp}).returncode)
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))

import app as A
import auth
import company
import earnings_reports
import finance_reporting as finance
import investor_store
from fin02_data import seed

PASSWORD = "Synthetic-Investor-2026"
PUBLIC = "/investor-relations/"
ADMIN = "/api/staff/finance/publications"
Q = "2025-Q1"
Q2 = "2025-Q2"
owner = A.app.test_client()
assert owner.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
with closing(A.db()) as con, con:
    source = seed(con)
    company.assign(con, "PAC0003", "staff_observer")
    company.assign(con, "PAC0006", "ceo")
for i in range(2, 7):
    auth._set_password(f"PAC{i:04}", PASSWORD)
A.save_json(A.SETTINGS_PATH, {**A.settings(), "starting_capital": 100000})
roles = {"X-Role-CSRF": owner.get("/api/staff/roles").json["csrf_token"]}
created = owner.post("/api/staff/roles/catalogue", headers=roles,
                     json={"operation": "create", "title": "Synthetic CFO", "description": "", "watch": "",
                           "action": "", "stipend_cents": 0, "grants": ["finance.overview.view"]})
assert created.status_code == 200, created.json
assert owner.post("/api/staff/roles", headers=roles,
                  json={"role": created.json["role_id"], "pilot_id": "PAC0005"}).status_code == 200


def client(pid=None):
    c = A.app.test_client()
    if pid:
        assert c.post("/api/auth/login", json={"pilot_id": pid, "password": PASSWORD}).status_code == 200
    return c


def token(c=owner):
    r = c.get(ADMIN)
    assert r.status_code == 200, r.json
    assert "private" in r.headers["Cache-Control"] and "no-store" in r.headers["Cache-Control"]
    return {"X-PAC-Publication": r.json["csrf"]}


def action(key, data, status=200, *, c=owner, headers=None):
    r = c.post(f"{ADMIN}/{key}", headers=token(c) if headers is None else headers, json=data)
    assert r.status_code == status, (data["action"], key, r.status_code, r.json)
    return r.json


def generate(key, previous=None):
    return action(key, {"action": "generate", "token": previous})["draft"]


def publish(key, draft, revision=1):
    return action(key, {"action": "publish", "token": draft["token"], "confirm": key,
                        "revision": revision})["published"]


anon, pilot, observer, admin, cfo, ceo_only = [client()] + [client(f"PAC{i:04}") for i in range(2, 7)]
assert anon.get(PUBLIC).status_code == 200 and b"not published" in anon.get(PUBLIC).data
assert anon.get(PUBLIC + Q).status_code == 404
assert anon.get(PUBLIC + "%2e%2e%2finvestor_relations%2fmanifest.json").status_code == 404
assert not (A.DATA / investor_store.DIRECTORY).exists()
for actor in (pilot, observer, admin, cfo, ceo_only):
    assert actor.get(ADMIN).status_code == 403
    assert actor.get(f"{ADMIN}/{Q}?preview=1").status_code == 403
    action(Q, {"action": "generate", "token": None}, 403, c=actor, headers={})
assert anon.get(ADMIN).status_code == anon.get("/api/finance").status_code == 401
assert pilot.get("/api/staff/finance/overview").status_code == 403
assert cfo.get("/api/staff/finance/overview").status_code == 200
bearer = client()
issued = bearer.post("/api/auth/token", json={"pilot_id": "PAC0001", "password": PASSWORD})
assert issued.status_code == 200
assert bearer.get(ADMIN, headers={"Authorization": "Bearer " + issued.json["token"]}).status_code == 401
action(Q, {"action": "generate", "token": None}, 403, headers={})
action(Q, {"action": "generate", "token": None}, 403, headers={**token(), "Origin": "https://example.invalid"})
expiration_client = client("PAC0001")
expiring = token(expiration_client)
with patch("itsdangerous.timed.time.time", return_value=time.time() + 3700):
    expired = action(Q, {"action": "generate", "token": None}, 403, c=expiration_client, headers=expiring)
    assert expired["error"] == "Refresh Publications before submitting an action."
action("2099", {"action": "generate", "token": None}, 400)
action("2019-Q2", {"action": "generate", "token": None}, 400)
action(Q, {"action": "generate", "token": None, "metrics": ["treasury"]}, 400)

draft = generate(Q)
period = owner.get("/api/staff/finance/overview?quarter=" + Q).json
for metric in ("revenue", "operating_expense", "operating_result", "operating_margin", "block_hours"):
    assert draft["report"]["metrics"][metric] == period["metrics"][metric]
assert draft["report"]["metrics"]["load_factor"] == 50
assert draft["report"]["metrics"]["flights"] == 3
assert anon.get(PUBLIC + Q).status_code == 404
preview = owner.get(f"{ADMIN}/{Q}?preview=1")
assert preview.status_code == 200 and b"Unpublished draft" in preview.data and "no-store" in preview.headers["Cache-Control"]
safe_comment = "<strong>Simulated operational update</strong>"
draft = action(Q, {"action": "edit", "token": draft["token"], "metrics": ["revenue", "operating_expense", "operating_result",
                "operating_margin", "flights", "load_factor"], "commentary": safe_comment, "correction": ""})["draft"]
public = publish(Q, draft)
state = investor_store.Store(A.DATA / investor_store.DIRECTORY)
approved = state.active(state.manifest(), Q)
assert approved == public
assert sorted(approved["metrics"]) == sorted(["revenue", "operating_expense", "operating_result", "operating_margin", "flights", "load_factor"])
r = anon.get(PUBLIC + Q)
assert r.status_code == 200 and b"&lt;strong&gt;Simulated" in r.data and b"<strong>Simulated operational update</strong>" not in r.data
assert "&" in r.text and "must-revalidate" in r.headers["Cache-Control"]
original_html, tag = r.data, r.headers["ETag"]
assert anon.get(PUBLIC + Q, headers={"If-None-Match": tag}).status_code == 304
assert pilot.get(PUBLIC + Q).data == original_html
for sensitive in (b"PRIVATE_REF", b"PRIVATE_TAIL", b"PRIVATE_TRACK_MARKER", b"PAC0001", b"treasury_wallet", b"profit_share_paid"):
    assert sensitive not in original_html
action(Q, {"action": "publish", "token": draft["token"], "confirm": Q, "revision": 1}, 409)
with closing(A.db()) as con, con:
    con.execute("UPDATE pireps SET revenue=25000,profit=19000 WHERE id=?", (source,))
assert anon.get(PUBLIC + Q).data == original_html
second = generate(Q2)
assert second["report"]["metrics"]["revenue"] == 0
assert second["report"]["metrics"]["operating_margin"] is None
annual_draft = generate("2025")
single_second = datetime.fromisoformat(public["published_at"]).replace(microsecond=0) + timedelta(seconds=1)
with patch.object(investor_store, "datetime") as clock:
    clock.now.side_effect = [single_second, single_second + timedelta(microseconds=500)]
    publish(Q2, second)
    annual = publish("2025", annual_draft)
assert b"<h2 id=\"report-title\">2025 annual earnings report</h2>" in anon.get(PUBLIC).data
assert annual["metrics"]["revenue"] == 45500
assert annual["quarters"][0]["metrics"]["revenue"] == 33000
assert annual["quarters"][3]["metrics"]["revenue"] is None

# Revision is based on current source records, and an interrupted commit leaves the old manifest.
correct = generate(Q)
action(Q, {"action": "publish", "token": correct["token"], "confirm": Q, "revision": 2}, 400)
correct = action(Q, {"action": "edit", "token": correct["token"], "metrics": ["revenue", "operating_result"],
                      "commentary": "", "correction": "Later acceptance review."})["draft"]
write = investor_store.write_json


def stop_at_manifest(path, data):
    if path.name == "manifest.json":
        raise OSError("simulated interrupted publication")
    return write(path, data)


with patch.object(investor_store, "write_json", stop_at_manifest):
    action(Q, {"action": "publish", "token": correct["token"], "confirm": Q, "revision": 2}, 503)
assert state.active(state.manifest(), Q) == public
assert len(state.history(state.manifest())[0]) == 3
# Competing publishers get one committed revision and one conflict.
headers = token()
new = {"action": "publish", "token": correct["token"], "confirm": Q, "revision": 2}


def competing(_):
    c = client("PAC0001")
    return c.post(f"{ADMIN}/{Q}", headers=token(c), json=new).status_code


with ThreadPoolExecutor(2) as group:
    assert sorted(group.map(competing, range(2))) == [200, 409]
assert anon.get(PUBLIC + Q, headers={"If-None-Match": tag}).status_code == 200
assert b"Revised" in anon.get(PUBLIC + Q).data
history, _ = state.history(state.manifest())
old = next(event for event in history if event["key"] == Q and event["revision"] == 1)
assert owner.get(f"{ADMIN}/{Q}?revision=" + old["id"]).json["report"] == public
assert anon.get(PUBLIC + old["id"]).status_code == 404
action(Q, {"action": "withdraw", "confirm": Q, "revision": 2, "reason": "Superseded public archive."})
assert anon.get(PUBLIC + Q, headers={"If-None-Match": tag}).status_code == 404
assert state.active(state.manifest(), Q) is None
assert state.revision(state.manifest(), old["id"]) == public
assert anon.get(PUBLIC + "2025-Q1.json").status_code == 404
draft = generate("2025-Q3")
draft = generate("2025-Q3", draft["token"])
action("2025-Q3", {"action": "delete", "confirm": "2025-Q3", "token": draft["token"]})
assert "2025-Q3" not in state.drafts() and anon.get(PUBLIC + "2025-Q3").status_code == 404

# Public reads use the same artifact without any login, reporting or database calls.
with patch.object(sqlite3, "connect", side_effect=AssertionError("database on public route")), \
        patch.object(finance, "snapshot", side_effect=AssertionError("live Finance on public route")), \
        patch.object(auth, "current", side_effect=AssertionError("session lookup on public route")):
    for actor in (anon, pilot):
        assert actor.get(PUBLIC).status_code == 200
        assert actor.get(PUBLIC + "2025").status_code == 200
        assert actor.get(PUBLIC + Q).status_code == 404
        assert actor.head(PUBLIC).status_code == 200

# Standby store reload and backup/restore keep immutable revisions. Corruption fails closed.
with tempfile.TemporaryDirectory(prefix="pac-investor-backup-") as tmp:
    restored = investor_store.Store(shutil.copytree(state.root, Path(tmp) / "restored"))
    assert restored.active(restored.manifest(), "2025") == annual
    assert restored.revision(restored.manifest(), old["id"]) == public
    assert restored.active(restored.manifest(), Q) is None
entry = state.manifest()["reports"]["2025"]
artifact_file = state.root / "artifacts" / (entry["ref"] + ".json")
original = artifact_file.read_bytes()
artifact_file.write_text('{"private":"PRIVATE_MARKER"}')
bad = anon.get(PUBLIC + "2025")
assert bad.status_code == 503 and b"PRIVATE_MARKER" not in bad.data and "no-store" in bad.headers["Cache-Control"]
artifact_file.write_bytes(original)
assert anon.get(PUBLIC + "2025").status_code == 200

# Dated and undated pilot treasury share the same snapshot and sources.
def financial_records():
    with closing(A.db()) as con:
        return [tuple(tuple(row) for row in con.execute(f"SELECT * FROM {table} ORDER BY rowid"))
                for table in ("pireps", "system_flights", "wallet", "company_ledger")]


before_read = financial_records()
finance_pilot = pilot.get("/api/finance").json
assert financial_records() == before_read
cash = finance_pilot["cash"]
assert cash == owner.get("/api/staff/ceo").json["cash"]
assert cash == round(owner.get("/api/staff/finance/overview").json["treasury"]["current_legacy_treasury"])
assert finance_pilot["cash_exact"] == owner.get("/api/staff/finance/overview").json["treasury"]["current_legacy_treasury"]
assert finance_pilot["treasury_history"]["current_difference"] == 0
assert round(finance_pilot["treasury_history"]["points"][-1][1]) == cash
assert finance_pilot["profit_share_pct"] == A.va.PROFIT_SHARE * 100
assert finance_pilot["my_share_exact"] == 200.27
assert finance_pilot["profit_share_paid_exact"] == 325.27
assert observer.get("/api/finance?pilot_id=PAC0002").json["my_share_exact"] == 125
assert "by_type" not in finance_pilot and "ledger" not in finance_pilot
with closing(A.db()) as con, con:
    con.executemany("INSERT INTO company_ledger(time,kind,amount) VALUES(?,'insurance',?)",
                    [(None, 50), ("invalid-date", -20), (earnings_reports.dates("2090")[0], 12), (3735676800, 10)])
history = pilot.get("/api/finance").json["treasury_history"]
assert history["invalid_dates"] == 3 and history["future_dates"] == 1
assert history["current_difference"] == history["outside_movement"] == 52
assert round(history["points"][-1][1]) == cash
assert owner.get("/api/finance").status_code == 200

# An existing CSRF token cannot bypass authority revocation.
with closing(A.db()) as con, con:
    con.execute("UPDATE pilots SET staff=1 WHERE id='PAC0006'")
eligible = client("PAC0006")
revoked = token(eligible)
with closing(A.db()) as con, con:
    company.unassign(con, "PAC0006", "ceo")
action("2025-Q3", {"action": "generate", "token": None}, 403, c=eligible, headers=revoked)
print("ok — approved earnings only, coherent revisions and archive, zero public DB reads, treasury parity and delegated restrictions")
