"""Staff Observer authorization, redaction, role union, and route inventory."""
import os
import time
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if len(sys.argv) == 1:
    with tempfile.TemporaryDirectory(prefix="pac-observer-") as temp:
        data = Path(temp) / "data"
        data.mkdir()
        shutil.copy2(ROOT / "data" / "runways.json", data / "runways.json")
        sys.exit(subprocess.run([sys.executable, __file__, "--isolated"], cwd=ROOT,
                                env=dict(os.environ, PAC_DATA_DIR=str(data))).returncode)
sys.path.insert(0, str(ROOT))

import app as A  # noqa: E402
import auth  # noqa: E402
import company  # noqa: E402
import fuel_market  # noqa: E402
import observer_access as O  # noqa: E402
import payroll  # noqa: E402
import speedup  # noqa: E402
from test_fuel_economy import policy as fuel_policy  # noqa: E402

failures = []


def check(label, okay, detail=""):
    print(("  ok  " if okay else "  FAIL ") + label + ("" if okay else f" · {str(detail)[:500]}"))
    if not okay:
        failures.append(label)


founder = A.app.test_client()
check("founder setup", founder.post("/api/auth/setup", json={"password": "Founder-Pass-123"}).status_code == 200)
with A.db() as con:
    for n in range(2, 6):
        con.execute("INSERT INTO pilots (id,name,email,hub,joined,status,checkride,staff) VALUES (?,?,?,?,?,?,?,0)",
                    (f"PAC{n:04d}", f"Synthetic {n}", f"pilot{n}@example.invalid", "KCVG", 1767225600, "Active", "Passed"))
for n in range(2, 6):
    auth._set_password(f"PAC{n:04d}", f"Pilot-{n}-Pass-123")


def client(n):
    c = A.app.test_client()
    r = c.post("/api/auth/login", json={"pilot_id": f"PAC{n:04d}", "password": f"Pilot-{n}-Pass-123"})
    check(f"pilot {n} signs in", r.status_code == 200)
    return c


ordinary, observer, dispatcher, fleet = [client(n) for n in range(2, 6)]
role_headers = {"X-Role-CSRF": founder.get("/api/staff/roles").json["csrf_token"]}


def assign(pid, role, remove=False):
    return founder.post("/api/staff/roles", headers=role_headers, json={"pilot_id": pid, "role": role, "remove": remove})


print("Role policy and inventory")
check("observer is opt-in", not ordinary.get("/api/auth/me").get_json()["pilot"]["staff_observer"])
check("observer stipend is zero", payroll.ROLE_STIPEND["staff_observer"] == 0)
check("ordinary pilot cannot assign observer", ordinary.post("/api/staff/roles", json={"pilot_id": "PAC0002", "role": "staff_observer"}).status_code == 403)
check("founder can assign observer", assign("PAC0003", "staff_observer").status_code == 200)
check("role does not set full staff", observer.get("/api/auth/me").get_json()["pilot"]["staff"] is False)
speedup._store.clear()
observer.get("/api/bootstrap")
check("bootstrap can cache a stable role", observer.get("/api/bootstrap").headers.get("X-PAC-Cache") == "hit")
with A.db() as con:
    company.unassign(con, "PAC0003", "staff_observer")
check("role revocation bypasses a cached bootstrap", observer.get("/api/bootstrap").headers.get("X-PAC-Cache") != "hit")
with A.db() as con:
    company.assign(con, "PAC0003", "staff_observer")
actual = {(m, r.rule) for r in A.app.url_map.iter_rules() if r.rule.startswith("/api/staff/")
          for m in r.methods - {"HEAD", "OPTIONS"}}
unclassified = sorted((m, r) for m, r in actual if O.classification(m, r) is None)
stale = sorted((m, r) for m, r in O.MUTATIONS if (m, r) not in actual)
check("every Staff route is classified", not unclassified and not stale, (unclassified, stale))
check("dangerous GETs are privileged", O.classification("GET", "/api/staff/letter/<kind>/<pid>") == "privileged_read"
      and O.classification("GET", "/api/staff/backup/download") == "privileged_read")

print("Ordinary pilot and observer reads")
check("ordinary pilot has personal access", ordinary.get("/api/profile").status_code == 200)
check("ordinary pilot cannot see Staff", ordinary.get("/api/staff/overview").status_code == 403)
overview = observer.get("/api/staff/overview")
check("observer can load Staff overview", overview.status_code == 200, overview.status_code)
native = A.app.test_client()
token_response = native.post("/api/auth/token", json={"pilot_id": "PAC0003", "password": "Pilot-3-Pass-123"})
check("native API key is issued for the pilot", token_response.status_code == 200)
if token_response.status_code == 200:
    check("observer reads require a website session", native.get("/api/staff/overview", headers={
        "Authorization": "Bearer " + token_response.get_json()["token"]}).status_code == 403)
data = overview.get_json() or {}
check("observer sees operational Staff sections", {"reviews", "applications", "roster", "airframes", "events", "rules"} <= data.keys())
check("roster excludes credentials and contact", all("password_hash" not in p and "email" not in p and "prefs" not in p
                                                  for p in data.get("roster", [])))
check("applicants exclude private contact and motivation", all("email" not in a and "discord" not in a and "motivation" not in a
                                                         for a in data.get("applications", [])))
check("observer can inspect CEO desk", observer.get("/api/staff/ceo").status_code == 200)
check("observer can inspect Roles", observer.get("/api/staff/roles").status_code == 200)
permissions = founder.get("/api/staff/roles").get_json()["permissions"]
observer_permissions = observer.get("/api/staff/roles").get_json()["permissions"]
check("permission catalogue identical for founder and observer", permissions == observer_permissions)
check("every current role plus separate Site Administrator column", {c["key"] for c in permissions["columns"]} == set(company.ROLES) | {"full_staff", "scheduler"})
rows = {r["title"]: r["access"] for g in permissions["groups"] for r in g["rows"]}
check("Observer never gains a write grant", all(r["staff_observer"] in ("none", "read") for r in rows.values()))
check("Chief Pilot and Hub Manager have no scoped permissions", all(r[role] == "none" for r in rows.values() for role in ("chief_pilot", "hub_mgr")))
check("CEO and Site Administrator are distinct", rows["Roles and account authority"]["ceo"] == "conditional" and rows["Roles and account authority"]["full_staff"] == "conditional")
check("Fleet scope cannot execute market purchases", rows["Aircraft offers and recommendations"]["fleet_mgr"] == "manage" and rows["Fleet market"]["fleet_mgr"] == "none")
check("Dispatcher has conditional Hoppie scope", rows["Communications Center"]["dispatcher"] == "conditional")
check("Operations and Creative share notices", all(rows["News and NOTAMs"][role] == "manage" for role in ("dir_ops", "creative")))
check("ordinary pilot cannot access permission catalogue", ordinary.get("/api/staff/roles").status_code == 403)
check("CEO assignment survives metadata addition", assign("PAC0002", "ceo").status_code == 200)
check("CEO role alone does not grant Staff access", ordinary.get("/api/staff/roles").status_code == 403)
check("CEO revocation survives metadata addition", assign("PAC0002", "ceo", True).status_code == 200)
check("Fuel matrix separates projected inspection from administration",
      rows["Fuel economy"]["staff_observer"] == "read" and rows["Fuel economy"]["full_staff"] == "manage")

fuel_url = "/api/staff/fuel"
fuel_headers = {"X-Fuel-CSRF": founder.get(fuel_url).json["csrf"]}
fuel_modes = {
    "manual": {"market": False, "regional": False},
    "market_indexed": {"market": True, "regional": False},
    "regional_market_indexed": {"market": True, "regional": True},
    "manual_regional": {"market": False, "regional": True},
}
prior_settings = A.settings()
with A.db() as con:
    con.execute("""UPDATE fuel_market SET provider='EIA', series=?, currency='USD', units='US gal',
        benchmark=3, observation_date=?, retrieved_at=?, status='updated' WHERE id=1""",
        (fuel_market.SERIES, fuel_market.today().isoformat(), time.time()))
with patch.dict(os.environ, EIA_API_KEY="synthetic-fuel-credential"):
    for mode, metadata in fuel_modes.items():
        policy = fuel_policy()
        policy["mode"] = mode
        policy["variability"]["persistent"] = True
        saved = founder.post(fuel_url, headers=fuel_headers, json={"manual": 2.85, "policy": policy, "fuel_inventory_accounting_enabled": True})
        check(f"full Staff can save {mode}", saved.status_code == 200)
        response = observer.get(fuel_url)
        data = response.get_json() or {}
        expected = saved.get_json() or {}
        check(f"observer sees {mode} saved pricing and market status",
              response.status_code == 200 and data.get("modes") == fuel_modes
              and data.get("policy") == policy and data.get("manual") == 2.85
              and data.get("fuel_inventory_accounting_enabled") is True
              and data.get("market", {}).get("benchmark") == 3
              and data.get("market", {}).get("status") == "updated" and data.get("configured") is True
              and all(data.get(key) == expected.get(key) for key in ("market", "regions", "airports")))
        lookup = observer.get(fuel_url + "?icao=kcvg")
        price = lookup.get_json() or {}
        check(f"observer can look up saved {mode} price",
              lookup.status_code == 200 and price.get("mode") == mode
              and price.get("price") == (3.10 if metadata["regional"] else 3.15 if metadata["market"] else 2.85)
              and price == founder.get(fuel_url + "?icao=KCVG").json)
        check(f"observer fuel responses redact credentials for {mode}",
              all("csrf" not in result.json and "synthetic-fuel-credential" not in result.get_data(as_text=True)
                  for result in (response, lookup)))
    before_fuel_settings = A.settings()
    policy["variability"]["seed"] = "observer-change"
    policy["airports"] = {}
    change = {"manual": 9, "policy": policy, "confirmed_seed": "PAC", "fuel_inventory_accounting_enabled": False}
    for suffix, body in (("", change), ("/preview", change), ("/refresh", {})):
        check(f"observer cannot POST {fuel_url}{suffix}",
              observer.post(fuel_url + suffix, headers=fuel_headers, json=body).status_code == 403)
    check("observer fuel requests leave saved settings intact", A.settings() == before_fuel_settings)
A.save_json(A.SETTINGS_PATH, prior_settings)
check("observer can inspect Shop without CSRF", "csrf" not in (observer.get("/api/staff/shop/products").get_json() or {}))
check("group credential read does not provision one", "group_feed_key" not in A.settings()
      and "key" not in (observer.get("/api/staff/group").get_json() or {}) and "group_feed_key" not in A.settings())
check("PRA credential read does not provision one", "pra_pass_secret" not in A.settings()
      and "secret" not in (observer.get("/api/staff/pra-pass").get_json() or {}) and "pra_pass_secret" not in A.settings())
secrets = {"smtp_pass": "synthetic-smtp-password", "discord_webhook": "synthetic-discord-webhook",
           "group_feed_key": "synthetic-group-key", "pra_pass_secret": "synthetic-pra-secret",
           "bridge_key": "synthetic-bridge-key"}
A.save_json(A.SETTINGS_PATH, {**A.settings(), **secrets})
A.save_json(A.DATA / "site.json", {"tagline": "Synthetic home", "private_token": "synthetic-site-secret"})
safe_responses = [observer.get(path).get_data(as_text=True) for path in
                  ("/api/staff/overview", "/api/staff/mail", "/api/staff/discord", "/api/staff/group",
                   "/api/staff/pra-pass", "/api/staff/bridge")]
check("actual observer HTTP responses exclude credentials", not any(value in body for value in (*secrets.values(), "synthetic-site-secret")
                                                       for body in safe_responses))
check("full Staff keeps its existing overview fields", "synthetic-site-secret" in founder.get("/api/staff/overview").get_data(as_text=True))
check("observer sees credential status", observer.get("/api/staff/group").get_json().get("key_configured") is True
      and observer.get("/api/staff/pra-pass").get_json().get("secret_configured") is True)
def example_url(rule):
    return (rule.replace("<int:item_id>", "1").replace("<int:attachment_id>", "1")
            .replace("<int:iid>", "1").replace("<pid>", "PAC0002")
            .replace("<asset>", "missing").replace("<variant>", "medium"))

refused_reads = []
for rule in sorted(O.SAFE_READ | O.REDACTED_READ):
    code = observer.get(example_url(rule)).status_code
    if code == 403 or code >= 500:
        refused_reads.append((rule, code))
check("all classified observer reads avoid authorization and server errors", not refused_reads, refused_reads)
prior_settings = A.settings()
A.save_json(A.SETTINGS_PATH, {**prior_settings, "activity_rule_on": True, "activity_auto_inactive": True})
with A.db() as con:
    before_activity = con.execute("SELECT status,prefs FROM pilots WHERE id='PAC0002'").fetchone()
check("observer can inspect activity policy", observer.get("/api/staff/activity").status_code == 200)
with A.db() as con:
    after_activity = con.execute("SELECT status,prefs FROM pilots WHERE id='PAC0002'").fetchone()
check("observer activity read does not change pilot state", tuple(before_activity) == tuple(after_activity))
A.save_json(A.SETTINGS_PATH, prior_settings)
with A.db() as con:
    campaign_id = con.execute("""INSERT INTO cargo_campaigns
        (title,description,starts,ends,target_lbs,destinations,state,created_at,created_by,launch_at)
        VALUES (?,?,?,?,?,?,?,?,?,?)""",
        ("Synthetic observation", "Offline test", time.time() - 3600, time.time() + 86400,
         1000, '["KCVG"]', "draft", time.time(), "PAC0001", time.time() - 60)).lastrowid
    con.commit()
check("observer can inspect cargo campaigns", observer.get("/api/staff/cargo-campaigns").status_code == 200)
with A.db() as con:
    check("observer campaign read does not publish a draft",
          con.execute("SELECT state FROM cargo_campaigns WHERE id=?", (campaign_id,)).fetchone()[0] == "draft")
check("backup paths are omitted", "folder" not in (observer.get("/api/staff/backups").get_json() or {}))
check("observer cannot download full backup", observer.get("/api/staff/backup/download").status_code == 403)
with A.db() as con:
    before_invites = con.execute("SELECT COUNT(*) FROM invites").fetchone()[0]
check("observer cannot generate sign-in letter", observer.get("/api/staff/letter/reminder/PAC0002").status_code == 403)
with A.db() as con:
    check("refused letter created no invitation", con.execute("SELECT COUNT(*) FROM invites").fetchone()[0] == before_invites)

print("Mutations and additive roles")
write_paths = [("/api/staff/roles", {"pilot_id": "PAC0003", "role": "ceo"}),
               ("/api/staff/reviews/1", {"action": "accept"}),
               ("/api/staff/market/order", {"offer": "x"}),
               ("/api/staff/hoppie", {"logon": "fake"}),
               ("/api/staff/shop/products", {"action": "create"})]
otto_status = observer.get("/api/staff/otto")
check("observer can inspect Otto without a dispatch write token",
      otto_status.status_code == 200 and otto_status.json["can_dispatch"] is False
      and otto_status.json["confirmation"] is None)
check("observer cannot access Otto dispatch previews, commit or policy",
      observer.post("/api/staff/otto/dispatch", json={"action":"commit"}).status_code == 403
      and observer.post("/api/staff/otto/loadsheet", json={}).status_code == 403
      and observer.post("/api/staff/otto-policy", json={"enabled":True}).status_code == 403)
check("observer cannot mutate Staff", all(observer.post(path, json=body).status_code == 403 for path, body in write_paths))
check("observer cannot change airline rules", observer.post("/api/settings", json={"require_type_ratings": False}).status_code == 403)
with A.db() as con:
    check("observer did not acquire CEO role", "ceo" not in company.roles_of(con, "PAC0003"))
check("ordinary personal actions remain available", observer.post("/api/settings", json={"map_style": "satellite"}).status_code == 200)

check("assign dispatcher and fleet roles", assign("PAC0004", "staff_observer").status_code == 200
      and assign("PAC0004", "dispatcher").status_code == 200
      and assign("PAC0005", "staff_observer").status_code == 200
      and assign("PAC0005", "fleet_mgr").status_code == 200)
check("observer + dispatcher sees full Staff", dispatcher.get("/api/staff/overview").status_code == 200)
station = dispatcher.get("/api/staff/hoppie/stations").get_json() or {}
check("dispatcher retains Hoppie token", bool(station.get("csrf_token")))
check("observer alone has no Hoppie write token", "csrf_token" not in (observer.get("/api/staff/hoppie/stations").get_json() or {}))
check("dispatcher can reach review action", dispatcher.post("/api/staff/hoppie/review", json={}, headers={"X-Hoppie-CSRF": station.get("csrf_token", "")}).status_code != 403)
check("dispatcher can reach send action", dispatcher.post("/api/staff/hoppie/send", json={}, headers={"X-Hoppie-CSRF": station.get("csrf_token", "")}).status_code != 403)
check("dispatcher cannot configure Hoppie", dispatcher.post("/api/staff/hoppie", json={"logon": "fake"}).status_code == 403)
check("dispatcher cannot write unrelated airline data", dispatcher.post("/api/staff/market/order", json={}).status_code == 403)
check("observer + Fleet Manager sees full Staff", fleet.get("/api/staff/overview").status_code == 200)
fleet_add = fleet.post("/api/staff/airframes", json={"reg": "NOBS1", "type": "B738F", "location": "KCVG", "ownership": "owned"})
check("Fleet Manager retains fleet authority", fleet_add.status_code == 200, (fleet_add.status_code, fleet_add.get_json()))
check("Fleet Manager cannot purchase", fleet.post("/api/staff/market/order", json={}).status_code == 403)
check("multi-role permissions combine", assign("PAC0004", "fleet_mgr").status_code == 200
      and dispatcher.post("/api/staff/airframes", json={"reg": "NOBS2", "type": "B738F", "location": "KCVG"}).status_code != 403)
check("full Staff behavior remains", founder.get("/api/staff/overview").status_code == 200
      and bool((founder.get("/api/staff/shop/products").get_json() or {}).get("csrf")))
check("assign observer to full Staff", assign("PAC0001", "staff_observer").status_code == 200)
check("full Staff plus observer keeps full response and authority",
      "synthetic-site-secret" in founder.get("/api/staff/overview").get_data(as_text=True)
      and bool((founder.get("/api/staff/shop/products").get_json() or {}).get("csrf")))

print("Revocation and identity lifecycle")
check("revoke Dispatcher", assign("PAC0004", "dispatcher", True).status_code == 200)
check("Dispatcher write access disappears", dispatcher.post("/api/staff/hoppie/review", json={}).status_code == 403)
check("other fleet permission survives", dispatcher.post("/api/staff/airframes", json={"reg": "NOBS3", "type": "B738F", "location": "KCVG"}).status_code != 403)
check("revoke observer", assign("PAC0003", "staff_observer", True).status_code == 200)
check("observer access ends on next request", observer.get("/api/staff/overview").status_code == 403)
check("role flag refreshes immediately", observer.get("/api/auth/me").get_json()["pilot"]["staff_observer"] is False)
with A.db() as con:
    check("deleted account loses roles", (con.execute("DELETE FROM pilots WHERE id='PAC0005'"),
          not company.roles_of(con, "PAC0005"))[1])
    con.execute("INSERT INTO pilots (id,name,email,hub,joined,status,checkride,staff) VALUES ('PAC0005','Successor','successor@example.invalid','KCVG',1767225600,'Active','Passed',0)")
    check("recycled pilot ID inherits no role", not company.roles_of(con, "PAC0005"))

print("\n" + ("STAFF OBSERVER TEST PASSED" if not failures else f"{len(failures)} failed: {failures}"))
sys.exit(1 if failures else 0)
