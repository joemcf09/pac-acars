"""Reviewed routes and methods, default-deny boundaries and legacy navigation sections."""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import company
from staff_capabilities import CATALOGUE, OPERATIONS

con = sqlite3.connect(":memory:")
con.execute("CREATE TABLE pilots (id TEXT PRIMARY KEY, name TEXT, staff INT)")
profiles = {
    "PAC0001": ("ceo", []),
    "PAC0014": ("livery_mgr", ["liveries"]),
    "PAC0002": (None, []),
    "PAC0003": ("creative", ["creative", "notices"]),
    "PAC0004": ("commercial", ["commercial"]),
    "PAC0005": ("fleet_mgr", ["fleet"]),
    "PAC0006": ("dir_ops", ["notices", "operations"]),
    "PAC0007": ("academy_director", ["academy"]),
    "PAC0008": ("dispatcher", ["hoppie_comms"]),
}
for pid in profiles:
    con.execute("INSERT INTO pilots VALUES (?,?,?)", (pid, pid, pid == "PAC0001"))
company.migrate(con)
for pid, (role, _) in profiles.items():
    if role and pid != "PAC0001":
        company.assign(con, pid, role)
con.commit()

operations = (
    ("POST", "/api/staff/liveries", "liveries.manage", {"PAC0014"}),
    ("POST", "/api/staff/liveries/<lid>", "liveries.manage", {"PAC0014"}),
    ("DELETE", "/api/staff/liveries/<lid>", "liveries.manage", {"PAC0014"}),
    ("POST", "/api/staff/academy/<int:item_id>/file", "academy.manage", {"PAC0007"}),
    ("GET", "/api/staff/academy", "academy.manage", {"PAC0007"}),
    ("GET", "/api/staff/partner-photos", "media.partner_photos.manage", {"PAC0003"}),
    ("GET", "/api/staff/partner-photos/<key>/<ac>/browse", "media.partner_photos.manage", {"PAC0003"}),
    ("POST", "/api/staff/partner-photos/<key>/<ac>", "media.partner_photos.manage", {"PAC0003"}),
    ("GET", "/api/staff/news", "media.notices.manage", {"PAC0003", "PAC0006"}),
    ("POST", "/api/staff/news", "media.notices.manage", {"PAC0003", "PAC0006"}),
    ("DELETE", "/api/staff/news/<int:nid>", "media.notices.manage", {"PAC0003", "PAC0006"}),
    ("GET", "/api/staff/complaints", "company.complaints.manage", {"PAC0004"}),
    ("POST", "/api/staff/complaints/<int:cid>", "company.complaints.manage", {"PAC0004"}),
    ("GET", "/api/staff/accounts", "company.accounts.view", {"PAC0004"}),
    ("GET", "/api/staff/lanes", "company.accounts.view", {"PAC0004"}),
    ("GET", "/api/staff/featured-shipments", "cargo.featured.manage", {"PAC0004"}),
    ("POST", "/api/staff/featured-shipments/<int:fid>", "cargo.featured.manage", {"PAC0004"}),
    ("GET", "/api/staff/fleet-types", "fleet.types.manage", {"PAC0005"}),
    ("GET", "/api/staff/airframes", "fleet.airframes.manage", {"PAC0005"}),
    ("POST", "/api/staff/maintenance/<int:iid>", "fleet.maintenance.manage", {"PAC0005"}),
    ("GET", "/api/staff/maintenance/<int:iid>/context", "fleet.maintenance.manage", {"PAC0005"}),
    ("GET", "/api/staff/fleet-recs", "fleet.acquisition.recommend", {"PAC0005"}),
    ("GET", "/api/staff/fleet-catalog", "fleet.acquisition.recommend", {"PAC0005"}),
    ("GET", "/api/staff/cargo-campaigns", "cargo.campaigns.manage", {"PAC0006"}),
    ("GET", "/api/staff/events", "operations.events.manage", {"PAC0006"}),
    ("POST", "/api/staff/relief/<path:did>/<action>", "cargo.relief.manage", {"PAC0006"}),
    ("GET", "/api/staff/hoppie/audit", "operations.hoppie.communicate", {"PAC0008"}),
    ("POST", "/api/staff/hoppie/send", "operations.hoppie.communicate", {"PAC0008"}),
)
for method, rule, capability, allowed in operations:
    assert company.capability_for(rule, method) == capability, (method, rule)
    actual = {pid for pid in profiles if company.may_path(con, pid, rule, method)}
    assert actual == allowed, (method, rule, actual, allowed)
print("  ok  independent methods and reviewed routes for each default functional role")

protected = (
    ("POST", "/api/staff/liveriesX"),
    ("GET", "/api/staff/liveries/<lid>"),
    ("POST", "/api/staff/liveries/internal"),
    ("GET", "/api/staff/overview"),
    ("GET", "/api/staff/roster"),
    ("POST", "/api/staff/roster/<pid>"),
    ("POST", "/api/staff/wallet/<pid>"),
    ("DELETE", "/api/staff/pilots/<pid>"),
    ("GET", "/api/staff/ceo"),
    ("POST", "/api/staff/ceo/letter"),
    ("GET", "/api/staff/backup/download"),
    ("GET", "/api/staff/backups"),
    ("GET", "/api/staff/mail"),
    ("GET", "/api/staff/discord"),
    ("GET", "/api/staff/hoppie"),
    ("POST", "/api/staff/hoppie/stations"),
    ("POST", "/api/staff/roles"),
    ("POST", "/api/staff/roles/catalogue"),
    ("GET", "/api/staff/roles/audit"),
    ("GET", "/api/staff/roles/authority"),
    ("POST", "/api/staff/roles/authority"),
    ("POST", "/api/staff/site"),
    ("GET", "/api/staff/market"),
    ("POST", "/api/staff/market/order"),
    ("POST", "/api/staff/market/rec/<int:rid>"),
    ("GET", "/api/staff/statements"),
    ("GET", "/api/pilot/me"),
)
for method, rule in protected:
    assert company.capability_for(rule, method) is None, (method, rule)
    assert not any(company.may_path(con, pid, rule, method) for pid in profiles), (method, rule)
print("  ok  restricted endpoints, unreviewed route variants and mismatched methods stay outside role grants")

for pid, (_, caps) in profiles.items():
    assert company.caps_of(con, pid) == caps, (pid, caps)
assert not company.may(con, "PAC0005", "fleet_market")
assert company.may(con, "PAC0005", "fleet_recs")
assert not company.may(con, "PAC0002", "roles")
print("  ok  compatibility navigation and separate handler authority")

# Verify the exact gate for every registered operation, including capabilities
# that are available only through a CEO-defined role.
custom = "PAC0901"
con.execute("INSERT INTO pilots VALUES (?,?,0)", (custom, "Synthetic custom role inspector"))
for key in ("custom-first", "custom-second"):
    con.execute("""INSERT INTO staff_role_definitions VALUES (?,?,?,?,?,0,0,0,'active',1,0,0,0)""",
                (key, "Synthetic " + key, "", "", ""))
    company.assign(con, custom, key)

def prerequisites(key):
    return {key}.union(*(prerequisites(prerequisite) for prerequisite in CATALOGUE[key].prerequisites))


for key in CATALOGUE:
    grants = prerequisites(key)
    con.execute("DELETE FROM staff_role_permissions WHERE role_id IN ('custom-first','custom-second')")
    con.executemany("INSERT INTO staff_role_permissions VALUES ('custom-first',?)", [(k,) for k in grants])
    con.execute("INSERT INTO staff_role_permissions VALUES ('custom-first','unknown.permission')")
    assert set(company.grants_of(con, custom)) == grants
    for (method, rule), capability in OPERATIONS.items():
        assert company.may_path(con, custom, rule, method) == (capability in grants), (key, method, rule)
    for method, rule in protected:
        assert not company.may_path(con, custom, rule, method), (key, method, rule)

first, second = "liveries.manage", "academy.manage"
con.execute("DELETE FROM staff_role_permissions WHERE role_id='custom-first'")
con.executemany("INSERT INTO staff_role_permissions VALUES (?,?)", (("custom-first", first), ("custom-second", second)))
for removed in (None, "custom-first", "custom-second"):
    if removed:
        con.execute("UPDATE staff_role_definitions SET status='retired' WHERE role_id=?", (removed,))
    expected = {None: {first, second}, "custom-first": {second}, "custom-second": set()}[removed]
    assert set(company.grants_of(con, custom)) == expected
    for (method, rule), capability in OPERATIONS.items():
        assert company.may_path(con, custom, rule, method) == (capability in expected), (removed, method, rule)
print("  ok  every capability operation, custom grants, role combinations and retired grants at the route gate")
