"""Informational Staff permission catalogue. Never used to authorize requests.

The group labels and handler-level qualifications are editorial; route access
comes from reviewed capability operations, persisted grants and observer_access.
Columns represent one role in isolation, or the staff flag without a role.
"""
import company
import observer_access as observer
from staff_capabilities import CATALOGUE, otto_operation

# Group first path segments by the actual Staff navigation and scoped desks.
# A route that does not match a group is surfaced in Other rather than omitted.
GROUPS = (
    ("Company", (
        ("CEO desk and growth", "ceo growth", "Hub decisions, visits and letters require both Site Administrator and CEO."),
        ("Fleet market", "market", "Purchases, leases, returns and approval of recommendations require Site Administrator and CEO."),
        ("Roles and account authority", "roles", "Role changes and account authority require an eligible CEO with Site Administrator authority."),
        ("Complaints, accounts and lanes", "complaints accounts lanes", "Complaint responses require CEO or Commercial, including for Site Administrator."),
        ("ACMI Contracts", "acmi", "When enabled, role grants control ACMI access and each commercial action. Observer can inspect the catalogue and history. Grant inspection with any ACMI mutation grant."),
        ("Financial statements", "statements", "Observer can inspect statements, not change finances."),
    )),
    ("Finance", (
        ("Finance Center", "finance", "Scoped read-only finance grants apply per report. Observer receives aggregate areas; export, ledger, commercial and scenarios require distinct authorization."),
    )),
    ("Pilots", (
        ("Roster, applications and pilot support", "overview roster roster.csv applications pilots pilot-support ratings wallet letter", "Observer sees projected roster and applications, not private contact details, invitations or roster export."),
        ("Pilot flight audit", "personnel", "Observer can inspect read-only personnel sections. The audit grant gives directory and historical flight access. Wallet transactions, contact details and account administration remain Site Administrator."),
        ("PIREP reviews and flight incidents", "reviews flight-incidents", "Observer sees reviews and evidence, not acceptance, waiver or incident decisions."),
        ("Transfer hours, activity and engagement", "transfers activity engagement weekly-recap vatsim-flights.csv", "Observer cannot approve transfers or send nudges."),
    )),
    ("Operations", (
        ("Otto Cargo Flights", "otto", "Dispatch and expedited arrival can be delegated separately."),
        ("Flight support and releases", "flight-ops booking", "Intervention and forced booking release require Site Administrator."),
        ("Communications Center", "hoppie", "Dispatcher can read traffic/stations and send or review messages; station policy, logon and configuration require Site Administrator. Sending depends on enabled service and station policy."),
        ("Exception desk", "ops-exceptions", "Operations may record decisions, not approve PIREPs or directly confirm cargo movement."),
        ("Health, network, usage and reports", "operations-health network-dashboard usage problem-reports", "Observer can inspect operational data, not resolve reports."),
        ("Scheduled Operations Center", "schedules", "Observer sessions inspect published services and the timetable. Separate scheduling grants control drafts, import, export, publication and withdrawal."),
        ("Events", "events", "Event management is scoped to Operations; group-flight setup is separate."),
        ("News and NOTAMs", "news", "Shared by Operations and Creative / Media."),
        ("Group flights", "group group-flight", "Site Administrator manages group flights; Observer sees only projected connection status."),
    )),
    ("Cargo", (
        ("Cargo campaigns and relief", "cargo-campaigns relief", "Operations manages campaigns and reviews relief drafts."),
        ("Featured shipments", "featured-shipments", "Commercial manages featured shipments."),
        ("Cargo stock and notes", "cargo-stock cargo", "Restocking and cargo note removal require Site Administrator."),
    )),
    ("Fleet", (
        ("Airframes, types and maintenance", "airframes fleet-types maintenance", "Fleet Manager can edit fleet records, rename registrations and rectify maintenance; booked aircraft and open AOG cases restrict deletion. Shop naming rights are separate."),
        ("Aircraft offers and recommendations", "fleet-recs fleet-catalog", "Fleet Manager may browse offers and submit recommendations, not approve or execute purchases; Site Administrator also needs CEO or Fleet Manager to use recommendations."),
        ("Automated Operations and station stands", "automated-operations stations", "Observer can inspect automation, not configure stands."),
        ("Partner photos", "partner-photos", "Creative can manage photos; Observer cannot browse external sources or request previews."),
    )),
    ("Settings", (
        ("Site, rules and branding", "site conflict-zones network-logo", "Observer sees public site fields and rules, not protected settings."),
        ("Otto policy", "otto-policy", "CEO and Site Administrator can manage the Otto switch and commitment limit."),
        ("Operational feature settings", "features", "Site Administrators can manage eligible settings from a website session. Controlled workflows retain their own authority."),
        ("Fuel economy", "fuel", "Observer can inspect saved prices and the inventory settlement setting. Policy edits, previews, market refreshes and changes to inventory settlement require Site Administrator. Market prices depend on provider configuration."),
        ("Shop and aircraft naming rights", "shop", "Observer gets catalogue/history without write tokens; management, artwork and name removal require Site Administrator."),
        ("Tours & Rotations", "programmes", "Observer sees programmes without write tokens; publish and modify require Site Administrator."),
        ("Integrations and external messaging", "bridge mail discord discord-bot pra-pass unicom", "Observer sees sanitized connection status; secrets, tests and synchronization remain Site Administrator. Available actions depend on configuration."),
        ("Backups, downloads and reports", "backup backups downloads monthly-report", "Full backup export and restore require CEO and Site Administrator. Observer sees backup metadata only. Sending reports requires Site Administrator."),
        ("ACARS software releases", "acars", "Publication, replacement and removal require a CEO Site Administrator website session. The latest published version is selected for pilots and ACARS updates."),
    )),
    ("Other scoped management", (
        ("Livery library", "liveries", "Livery Manager publishes and removes liveries; ordinary library browsing is not a staff grant."),
        ("Academy", "academy", "Academy Director publishes lessons and attachments; Observer cannot retrieve privileged staff attachments."),
    )),
)

# Extra checks inside handlers, after the generic gate.
HANDLER_CHECK = {"ceo": "ceo_desk", "growth": "ceo_desk", "market": "fleet_market",
                 "complaints": "complaints", "accounts": "accounts", "lanes": "accounts",
                 "fleet-recs": "fleet_recs", "fleet-catalog": "fleet_recs"}
CEO_BACKUPS = {"/api/staff/backup/download", "/api/staff/backup/restore"}


def _head(rule):
    return rule.removeprefix("/api/staff/").split("/", 1)[0]


def _access(routes, role, grants):
    """Summarize the existing gates, not the permissions of a particular pilot."""
    allowed = []
    conditional = False
    for method, rule in routes:
        head = _head(rule)
        check = HANDLER_CHECK.get(head)
        if head == "roles" and (method != "GET" or rule != "/api/staff/roles"):
            check = "roles"
        if rule in CEO_BACKUPS or head == "acars" or rule.startswith("/api/staff/finance/publications"):
            check = "ceo_admin"
        cap = company.capability_for(rule, method)
        scoped = cap in grants and set(CATALOGUE[cap].prerequisites) <= grants
        if role == "ceo" and ((head == "finance" and not check) or otto_operation(rule, method)):
            grant = True
        elif role == "staff_observer":
            grant = observer.observer_read_allowed(rule, method)
        elif role == "full_staff":
            grant = not check
            conditional |= bool(check)
        else:
            grant = scoped and (not check or role == "ceo" or company.HANDLER_GRANTS.get(check) in grants)
            # CEO and Site Administrator are independent. A CEO title alone cannot
            # enter the Staff panel or pass an unscoped route's gate.
            conditional |= bool(check and role == "ceo" and not scoped)
        if grant:
            allowed.append((method, rule))
    if not allowed:
        return "conditional" if conditional else "none"
    if role == "staff_observer":
        return "read"
    if conditional or len(allowed) < len(routes):
        return "conditional"
    return "manage" if any((m != "GET" and observer.classification(m, r) != "calculation") or observer.classification(m, r) == "external_effect"
                           for m, r in allowed) else "read"


def metadata(url_map, definitions):
    by_role = {r["key"]: r for r in definitions}
    roles = [*by_role, "full_staff"]
    grants = {r["key"]: set(r["grants"]) for r in definitions if r["status"] == "active"}

    def row_for(title, note, matches):
        return {"title": title, "note": note,
                "access": {role: _access(matches, role, grants.get(role, ())) for role in roles}}

    routes = {(m, r.rule) for r in url_map.iter_rules() if r.rule.startswith("/api/staff/")
              for m in r.methods - {"HEAD", "OPTIONS"}}
    assigned = set()
    groups = []
    for group, entries in GROUPS:
        rows = []
        for title, heads, note in entries:
            matches = {pair for pair in routes if _head(pair[1]) in heads.split()}
            if not matches:
                continue
            assigned |= matches
            # Some Staff tabs read their data from the common overview rather
            # than a GET on their own mutation endpoint (e.g. PIREP review).
            # Reuse its classification for those views, not for their writes.
            if any(h in heads.split() for h in ("reviews", "site")):
                matches |= {pair for pair in routes if pair == ("GET", "/api/staff/overview")}
            rows.append(row_for(title, note, matches))
        groups.append({"title": group, "rows": rows})
    for head in sorted({_head(rule) for _, rule in routes - assigned}):
        matches = {pair for pair in routes - assigned if _head(pair[1]) == head}
        groups[-1]["rows"].append(row_for(head.replace("-", " ").capitalize(),
                                             "Subject to existing route and feature checks.", matches))
    by_group = {g["title"]: g["rows"] for g in groups}
    for cap in CATALOGUE.values():
        if not any(row["title"] == cap.title for row in by_group[cap.group]):
            by_group[cap.group].append(row_for(cap.title, f"{cap.access}. {cap.note}", cap.operations))
    market_approval = {(m, r) for m, r in routes if r.startswith("/api/staff/market/rec/")}
    market_execution = {(m, r) for m, r in routes if _head(r) == "market" and m != "GET"} - market_approval
    for title, operations in (("Fleet acquisition approval", market_approval), ("Fleet purchase and lease execution", market_execution)):
        if operations:
            by_group["Fleet"].append(row_for(title, "Reserved to CEO with Site Administrator.", operations))
    return {"groups": groups, "columns": [{"key": key, "title": by_role[key]["title"],
                                           "status": by_role[key]["status"], "protected": bool(by_role[key]["protected"])}
                                          if key in by_role else {"key": key, "title": "Site Administrator (account authority)"} for key in roles]}
