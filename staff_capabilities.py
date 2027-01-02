"""Reviewed Staff operations. Unlisted route/method pairs stay outside role delegation."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Capability:
    key: str
    title: str
    group: str
    access: str
    note: str
    section: str
    operations: frozenset
    prerequisites: tuple = ()


def capability(key, title, group, access, note, section, operations, prerequisites=()):
    return Capability(key, title, group, access, note, section, frozenset(
        (method, rule if rule.startswith("/") else "/api/staff/" + rule)
        for method, rule in (line.split() for line in operations.strip().splitlines())
    ), prerequisites)


ACMI_VIEW = "company.acmi.view"
ACMI_DRAFT = "company.acmi.drafts.manage"
ACMI_CUSTOMERS = "company.acmi.customers.manage"
ACMI_DISCARD = "company.acmi.drafts.discard"
ACMI_AWARD = "company.acmi.contracts.award"
ACMI_TIERS = "company.acmi.tiers.manage"
ACMI_AIRCRAFT = "company.acmi.aircraft.manage"
ACMI_PREPARE = "company.acmi.operations.prepare"
ACMI_APPROVE = "company.acmi.operations.approve"
ACMI_LIFECYCLE = "company.acmi.contracts.lifecycle"
ACMI_NUMBERS = "company.acmi.numbers.manage"
ACMI_MUTATIONS = (ACMI_DRAFT, ACMI_CUSTOMERS, ACMI_DISCARD, ACMI_AWARD, ACMI_TIERS, ACMI_AIRCRAFT,
                  ACMI_PREPARE, ACMI_APPROVE, ACMI_NUMBERS, ACMI_LIFECYCLE)
SCHEDULE_VIEW = "schedules.flights.view"
AIRSPACE_VIEW = "operations.airspace.view"
AIRSPACE_PREPARE = "operations.airspace.prepare"
AIRSPACE_APPROVE = "operations.airspace.approve"
OTTO_VIEW = "operations.otto.view"
OTTO_DISPATCH = "operations.otto.dispatch"
OTTO_TURNAROUND = "operations.otto.turnaround"
OTTO_EXPEDITE = "operations.otto.expedite"
OTTO_POLICY_PATH = "/api/staff/otto-policy"

FINANCE_REPORTS = {
    "overview": "Executive overview", "statements": "Statements and financial position",
    "fleet": "Fleet economics", "network": "Network and cargo economics",
    "commercial": "ACMI and commercial performance", "costs": "Cost analysis",
    "trends": "Historical trends", "ledger": "Transaction ledger",
}
FINANCE_OBSERVER = frozenset({"overview", "statements", "fleet", "network", "costs", "trends"})
FINANCE_SCENARIOS = "finance.scenarios.use"
ENTERPRISE_VIEW = "finance.enterprise.view"
ENTERPRISE_STATION = "finance.enterprise.station"
ENTERPRISE_APPROVE = "finance.enterprise.approve"
ENTERPRISE_STATION_APPROVE = "finance.enterprise.station.approve"
FINANCE_EXPORT = "finance.export"
PERSONNEL_AUDIT = "personnel.pireps.audit"


def finance_grant(report):
    return f"finance.{report}.view"



CATALOGUE = {cap.key: cap for cap in (
    capability(PERSONNEL_AUDIT, "Pilot flight audit", "Pilots", "View",
               "Read pilot directory and historical flight evidence. Contact details, wallet, review notes and account actions are restricted.", "personnel", """
GET personnel/directory
GET personnel/links
GET personnel/record/<subject>
GET personnel/record/<subject>/<section>
GET personnel/record/<subject>/flights/<int:report_id>
"""),
    *(capability(finance_grant(report), title, "Finance", "View",
                 "Read retained company reporting records for this area. Trends also require a financial baseline grant."
                 if report == "trends" else "Read this Finance Center area.", "finance",
                 f"GET finance/{report}" + ("\nGET finance/ledger/<source>/<entry>" if report == "ledger" else ""))
      for report, title in FINANCE_REPORTS.items()),
    capability(ENTERPRISE_STATION, "Station operating expenses", "Finance", "View",
               "Read expense evidence for explicitly assigned cost centers. Requires the Hub Manager role.", "finance", ""),
    capability(ENTERPRISE_VIEW, "Operating expenses", "Finance", "View",
               "Read enterprise operating costs, commitments and workforce decisions.", "finance", "GET finance/enterprise"),
    capability(ENTERPRISE_APPROVE, "Approve enterprise decisions", "Finance", "Approve",
               "Resolve eligible workforce recommendations within approved authority.", "finance", "",
               (ENTERPRISE_VIEW,)),
    capability(ENTERPRISE_STATION_APPROVE, "Approve station workforce decisions", "Finance", "Approve",
               "Resolve eligible workforce recommendations within assigned station scope.", "finance", "",
               (ENTERPRISE_STATION,)),
    capability(FINANCE_EXPORT, "Export Finance reports", "Finance", "Export",
               "Download approved CSV fields only for report areas you can view.", "", "GET finance/export"),
    capability(FINANCE_SCENARIOS, "Run management scenarios", "Finance", "Use",
               "Calculate a hypothetical result. Requires Overview or Statements, plus Costs for recorded cost sensitivities.",
               "", "POST finance/scenario"),
    capability(ACMI_VIEW, "Inspect ACMI contracts", "Company", "View",
               "Inspect customers, proposals, commercial terms and administrative history.", "acmi", """
GET acmi
GET acmi/contracts/<key>
GET acmi/customers/<key>/logo/<asset>
"""),
    capability(ACMI_DRAFT, "Prepare ACMI contract drafts", "Company", "Manage",
               "Create, edit, duplicate and validate proposals. Requires the ACMI inspection grant.", "acmi", """
POST acmi/drafts
""", (ACMI_VIEW,)),
    capability(ACMI_CUSTOMERS, "Manage ACMI customers", "Company", "Manage",
               "Create customer identities and edit branding and availability.", "acmi", """
POST acmi/customers
""", (ACMI_VIEW,)),
    capability(ACMI_DISCARD, "Delete ACMI drafts", "Company", "Discard",
               "Permanently discard an unawarded draft and its draft-only history.", "acmi", """
POST acmi/contracts/<key>/discard
""", (ACMI_VIEW,)),
    capability(ACMI_AWARD, "Award ACMI contracts", "Company", "Award",
               "Validate and award a draft as an immutable commercial agreement.", "acmi", """
POST acmi/contracts/<key>/award
""", (ACMI_VIEW,)),
    capability(ACMI_TIERS, "Manage ACMI service tiers", "Company", "Manage",
               "Record a tier change for an awarded contract under its established terms.", "acmi", """
POST acmi/contracts/<key>/tier
""", (ACMI_VIEW,)),
    capability(ACMI_AIRCRAFT, "Manage ACMI aircraft commitments", "Company", "Manage",
               "Assign, substitute and release dedicated aircraft on established contracts.", "acmi", """
POST acmi/contracts/<key>/aircraft
""", (ACMI_VIEW,)),
    capability(ACMI_PREPARE, "Prepare ACMI operations", "Company", "Prepare",
               "Validate and retain staff-only operational proposals.", "acmi",
               "POST acmi/contracts/<key>/operations", (ACMI_VIEW,)),
    capability(ACMI_APPROVE, "Approve ACMI operational preparation", "Company", "Approve",
               "Approve staff-only preparation after revalidating the commercial and operational references.", "acmi",
               "POST acmi/contracts/<key>/operations/approve\nPOST acmi/contracts/<key>/operations/withdraw", (ACMI_VIEW,)),
    capability(ACMI_LIFECYCLE, "Manage ACMI agreement lifecycle", "Company", "Manage",
               "Change lifecycle status and prepare explicitly linked successor proposals.", "acmi",
               "POST acmi/contracts/<key>/lifecycle", (ACMI_VIEW,)),
    capability(ACMI_NUMBERS, "Allocate ACMI flight-number blocks", "Operations", "Manage",
               "Manage exclusive SOC number reservations for awarded contracts.", "acmi",
               "POST acmi/contracts/<key>/numbers", (ACMI_VIEW, "schedules.policy.manage")),
    capability("company.accounts.view", "Shipper accounts and lanes", "Company", "View",
               "View account standing and lane performance.", "commercial", """
GET accounts
GET lanes
"""),
    capability("company.complaints.manage", "Customer complaints", "Company", "Manage",
               "Read and respond to complaints, including the existing goodwill options and their costs.", "commercial", """
GET complaints
POST complaints/<int:cid>
"""),
    capability("operations.events.manage", "Events", "Operations", "Manage",
               "Read, publish, change and remove events. Group-flight setup is separate.", "operations", """
GET events
POST events
DELETE events/<eid>
"""),
    capability("operations.exceptions.manage", "Exception desk", "Operations", "Manage",
               "Inspect cases and record recovery decisions. PIREP acceptance and cargo confirmation remain separate.", "operations", """
GET ops-exceptions
POST ops-exceptions/<case_key>/decision
"""),
    capability(AIRSPACE_VIEW, "Inspect airspace policy", "Operations", "View",
               "Inspect effective restrictions, reference boundaries, impact and audit history.", "airspace",
               "GET airspace", ()),
    capability(AIRSPACE_PREPARE, "Prepare airspace restrictions", "Operations", "Prepare",
               "Create or duplicate drafts and save reusable boundaries.", "airspace",
               "POST airspace/prepare\nPOST airspace/duplicate\nPOST airspace/boundary", (AIRSPACE_VIEW,)),
    capability(AIRSPACE_APPROVE, "Approve airspace policy", "Operations", "Approve",
               "Publish, retire and archive restrictions and refresh geographic references.", "airspace",
               "POST airspace/publish\nPOST airspace/disable\nPOST airspace/archive\nPOST airspace/refresh\nPOST airspace/enforcement",
               (AIRSPACE_VIEW,)),
    capability(OTTO_VIEW, "Inspect Otto flights", "Operations", "View",
               "Inspect Staff-dispatched automated flight status and history.", "otto", "GET otto\nGET otto/<flight_id>\nGET otto/priorities\nGET otto/fleet-locations\nGET otto/rotations\nGET otto/routings\nGET otto/navigation"),
    capability(OTTO_DISPATCH, "Dispatch and recover Otto flights", "Operations", "Manage",
               "Prepare, release, cancel and retry eligible automated scheduled cargo flights.", "otto", """
GET otto/schedules
GET otto/options
GET otto/queue
POST otto/queue
POST otto/dispatch
POST otto/loadsheet
POST otto/plan
POST otto/rotations
POST otto/routings
POST otto/<flight_id>/recovery
""", (OTTO_VIEW,)),
    capability(OTTO_EXPEDITE, "Expedite Otto arrivals", "Operations", "Manage",
               "Request early arrival of an eligible enroute flight. Requires Otto inspection.", "otto",
               "POST otto/<flight_id>/expedite", (OTTO_VIEW,)),
    capability(OTTO_TURNAROUND, "Complete Otto ground turnaround", "Operations", "Manage",
               "Release the postflight ground turnaround restriction with an audited reason.", "otto",
               "POST otto/<flight_id>/turnaround", (OTTO_VIEW,)),
    capability(SCHEDULE_VIEW, "View the Scheduled Operations Center", "Operations", "View",
               "Inspect schedule drafts, released services, rotations and timetable history.", "operations", """
GET schedules
GET schedules/service/<service>
GET schedules/timetable
GET schedules/workspace
GET schedules/network-health
GET schedules/rotations
GET schedules/catalogue
POST schedules/editor-check
POST schedules/editor-number
"""),
    capability("schedules.flights.create", "Create schedule drafts", "Operations", "Create",
               "Create, copy, reverse and seasonally clone drafts.", "operations", """
POST schedules/drafts
POST schedules/copy
POST schedules/pair
POST schedules/convert
POST schedules/legacy-migration
""", (SCHEDULE_VIEW,)),
    capability("schedules.flights.edit", "Edit and validate schedules", "Operations", "Edit",
               "Edit drafts, preview numbers, validate conflicts and manage rotation definitions.", "operations", """
POST schedules/edits
POST schedules/bulk-selection
POST schedules/bulk-preview
POST schedules/bulk-apply
POST schedules/validate
POST schedules/numbers
POST schedules/rotation
""", (SCHEDULE_VIEW,)),
    capability("schedules.flights.discard", "Discard unpublished schedules", "Operations", "Discard",
               "Discard drafts and unpublished revisions while retaining published schedules and audit.", "operations", """
POST schedules/discard
""", (SCHEDULE_VIEW,)),
    capability("schedules.flights.publish", "Publish schedules", "Operations", "Publish",
               "Validate and publish dated services, restore retired services and extend the timetable.", "operations", """
POST schedules/publication-preview
POST schedules/publish
POST schedules/extend
""", (SCHEDULE_VIEW,)),
    capability("schedules.flights.retire", "Withdraw scheduled services", "Operations", "Withdraw",
               "Preview and retire future service with revision history.", "operations", """
POST schedules/withdrawal-preview
POST schedules/withdraw
""", (SCHEDULE_VIEW,)),
    capability("schedules.flights.import", "Import schedule drafts", "Operations", "Import",
               "Dry-run or apply a CSV draft import. Draft creation permission also applies.", "operations", """
GET schedules/template
POST schedules/import
""", (SCHEDULE_VIEW, "schedules.flights.create")),
    capability("schedules.flights.export", "Export schedules", "Operations", "Export",
               "Download a filtered schedule or timetable page.", "operations", """
GET schedules/export
POST schedules/bulk-export
""", (SCHEDULE_VIEW,)),
    capability("schedules.policy.manage", "Manage scheduling policy", "Operations", "Manage",
               "Maintain IANA airport clock mappings and flight-number blocks.", "operations", """
POST schedules/policy
""", (SCHEDULE_VIEW,)),
    capability("operations.hoppie.communicate", "Company communications", "Operations", "Manage",
               "View traffic and stations, send and review messages. Station policy, credentials and service changes require Site Administrator.", "hoppie_comms", """
GET hoppie/audit
GET hoppie/stations
GET hoppie/templates
GET hoppie/flights
GET hoppie/conversations
GET hoppie/flight-context
GET hoppie/flight-release
POST hoppie/preview
POST hoppie/send
POST hoppie/templates
POST hoppie/review
"""),
    capability("cargo.demand.manage", "Cargo demand management", "Cargo", "Manage",
               "Manage native commercial demand, presets and airport overrides. Feature activation retains separate authority.", "cargo_demand", """
GET cargo-demand
GET cargo-demand/management
GET cargo-demand/status
GET cargo-demand/airport/<code>
POST cargo-demand/management
POST cargo-demand
GET cargo-demand/preview
POST cargo-demand/preview
GET cargo-demand/performance
GET cargo-demand/integrity
GET cargo-demand/integrity/classification
POST cargo-demand/integrity/scan
GET cargo-demand/recommendations
GET cargo-demand/recommendations/forecast
GET cargo-stock
"""),
    capability("cargo.campaigns.manage", "Cargo campaigns", "Cargo", "Manage",
               "View campaign analytics and manage campaigns.", "operations", """
GET cargo-campaigns
GET cargo-campaigns/history
GET cargo-campaigns/<int:cid>/analytics
POST cargo-campaigns
POST cargo-campaigns/<int:cid>
GET cargo-campaign-art/<key>
GET cargo-campaign-art/<key>/<version>
POST cargo-campaign-art/<key>
"""),
    capability("cargo.relief.manage", "Relief drafts", "Cargo", "Manage",
               "Review relief drafts and take the actions allowed by the relief workflow.", "operations", """
GET relief
POST relief/<path:did>/<action>
GET relief-art/<key>
GET relief-art/<key>/<version>
POST relief-art/<key>
"""),
    capability("cargo.featured.manage", "Featured shipments", "Cargo", "Manage",
               "Read, publish and manage featured shipments.", "commercial", """
GET featured-shipments
POST featured-shipments
POST featured-shipments/<int:fid>
"""),
    capability("fleet.types.manage", "Fleet types", "Fleet", "Manage",
               "Manage types, profile artwork, retirement and heritage status. Aircraft purchases are separate.", "fleet", """
GET fleet-types
POST fleet-types
GET fleet-types/artwork
POST fleet-types/artwork/preview
POST fleet-types/artwork/apply
POST fleet-types/artwork/restore
GET fleet-types/economics
POST fleet-types/economics
POST fleet-types/<code>/retire
POST fleet-types/<code>/heritage
DELETE fleet-types/<code>
"""),
    capability("fleet.airframes.manage", "Airframes", "Fleet", "Manage",
               "Manage and rename registrations. Booked aircraft and open AOG cases restrict deletion. Paid naming rights are separate.", "fleet", """
GET airframes
POST airframes
POST airframes/economics
POST airframes/ownership
POST airframes/<reg>/rename
DELETE airframes/<reg>
"""),
    capability("fleet.maintenance.manage", "Maintenance", "Fleet", "Manage",
               "Read write-up evidence and record rectification under existing maintenance rules.", "fleet", """
GET maintenance/<int:iid>/context
POST maintenance/<int:iid>
"""),
    capability("fleet.mx.view", "Maintenance inspection", "Fleet", "View",
               "Inspect forecasts, facility slots, maintenance work and aircraft history.", "fleet", """
GET mx
GET mx/aircraft/<asset>
GET mx/history
GET mx/planning
GET mx/programs
GET mx/recommend
"""),
    capability("fleet.mx.program", "Maintenance programs", "Fleet", "Manage",
               "Revise the applicable check intervals, scope and downtime.", "fleet", "POST mx/programs", ("fleet.mx.view",)),
    capability("fleet.mx.registry", "Maintenance facilities and providers", "Fleet", "Manage",
               "Manage support, bays and estimating assumptions.", "fleet", """
POST mx/providers
POST mx/facilities
""", ("fleet.mx.view",)),
    capability("fleet.mx.plan", "Maintenance reservations", "Fleet", "Manage",
               "Plan, reserve, reschedule and cancel maintenance slots.", "fleet", "POST mx/orders/<identity>/plan", ("fleet.mx.view",)),
    capability("fleet.mx.work", "Maintenance work orders", "Fleet", "Manage",
               "Draft, induct and record work scope for an aircraft.", "fleet", """
POST mx/orders
POST mx/orders/<identity>/work
""", ("fleet.mx.view",)),
    capability("fleet.mx.approve", "Maintenance return to service", "Fleet", "Approve",
               "Approve maintenance completion and release the bay.", "fleet", "POST mx/orders/<identity>/approve", ("fleet.mx.view",)),
    capability("fleet.mx.adjust", "Maintenance counter adjustments", "Fleet", "Override",
               "Correct individual check baselines with a permanent reason and audit record.", "fleet",
               "POST mx/aircraft/<asset>/adjust", ("fleet.mx.view",)),
    capability("fleet.system_requests.view", "System flight requesters", "Fleet", "View",
               "View the requester on a system flight. Wallet amounts are still private.", "", """
GET /api/system-flights/<flight_id>
"""),
    capability("fleet.acquisition.recommend", "Aircraft acquisition recommendations", "Fleet", "Recommend",
               "Browse offers and submit recommendations. Approval, purchases and leases require Site Administrator and CEO.", "fleet", """
GET fleet-catalog
GET fleet-recs
POST fleet-recs
"""),
    capability("media.notices.manage", "Announcements and NOTAMs", "Operations", "Manage",
               "Read, publish and remove company notices, including existing Discord publication.", "notices", """
GET news
POST news
DELETE news/<int:nid>
"""),
    capability("liveries.manage", "Livery library", "Other scoped management", "Manage",
               "Publish and remove liveries. The ordinary library is already available to pilots.", "liveries", """
POST liveries
POST liveries/<lid>
DELETE liveries/<lid>
"""),
    capability("academy.manage", "Academy content", "Other scoped management", "Manage",
               "Publish training and attachments. Checkride and rating decisions are separate.", "academy", """
GET academy
GET academy/attachments/<int:attachment_id>
POST academy
POST academy/<int:item_id>/attachments
POST academy/<int:item_id>/file
DELETE academy/<int:item_id>
DELETE academy/attachments/<int:attachment_id>
"""),
)}

OPERATIONS = {operation: key for key, cap in CATALOGUE.items() for operation in cap.operations}


def otto_operation(rule, method):
    """CEO's Otto authority is limited to the operational and policy routes."""
    method = "GET" if method == "HEAD" else method
    return (OPERATIONS.get((method, rule)) in (OTTO_VIEW, OTTO_DISPATCH, OTTO_EXPEDITE, OTTO_TURNAROUND)
            or (rule in (OTTO_POLICY_PATH, "/api/staff/otto/navigation") and method in ("GET", "POST")))


# Migration v1 is explicit. Adding a capability to the catalogue must never seed it into a restored v1 database.
DEFAULT_GRANTS_V1 = {
    "academy_director": ("academy.manage",),
    "commercial": ("company.accounts.view", "company.complaints.manage", "cargo.featured.manage"),
    "creative": ("media.notices.manage",),
    "dir_ops": ("operations.events.manage", "operations.exceptions.manage", "cargo.campaigns.manage",
                "cargo.relief.manage", "media.notices.manage"),
    "dispatcher": ("operations.hoppie.communicate",),
    "fleet_mgr": ("fleet.types.manage", "fleet.airframes.manage", "fleet.maintenance.manage", "fleet.acquisition.recommend",
                  "fleet.system_requests.view"),
    "livery_mgr": ("liveries.manage",),
}

RESTRICTED = (
    ("Company", "Role administration", "Manage", "Requires CEO and Site Administrator on the same active account."),
    ("Company", "Fleet acquisition approval", "Approve", "Requires CEO and Site Administrator. Approval places the order."),
    ("Company", "Fleet purchases and leases", "Execute", "Requires CEO and Site Administrator to commit company funds."),
    ("Company", "Financial adjustments", "Execute", "Retain their existing Site Administrator and workflow checks."),
    ("Pilots", "Site Administrator account authority", "Manage", "Requires CEO and Site Administrator on the same active account. Functional roles cannot set it."),
    ("Pilots", "PIREP approval and checkrides", "Approve", "Existing administrative checks apply. There is no scoped grant."),
    ("Operations", "Dispatch and flight intervention", "Execute", "Existing Site Administrator checks apply."),
    ("Operations", "Otto policy", "Manage", "Requires CEO or Site Administrator."),
    ("Operations", "Staff Observer access", "View", "Protected role with an explicit read allowlist and sensitive data projections."),
    ("Settings", "Full backup export and restore", "Execute", "Requires CEO and Site Administrator on the same active account."),
    ("Settings", "Database maintenance", "Execute", "Requires an active CEO or Site Administrator website session."),
    ("Settings", "Sanitized diagnostic snapshots and storage", "Execute", "Requires an active CEO or Site Administrator website session."),
    ("Settings", "ACARS software releases", "Manage", "Requires a CEO Site Administrator website session to publish, replace or remove a release."),
    ("Settings", "Server settings, integration credentials and API keys", "Manage", "Existing administrative checks apply."),
)


def sections(grants, *, creative=False):
    visible = {CATALOGUE[key].section for key in grants if key in CATALOGUE and CATALOGUE[key].section}
    # A notice-only role needs a desk. Existing Creative and Operations roles
    # already have one and keep their original navigation.
    if creative and "notices" in visible:
        visible.add("creative")
    if "notices" in visible and not visible.intersection({"creative", "operations"}):
        visible.add("operations")
    return sorted(visible)


def editor_catalogue():
    rows = [{"key": cap.key, "title": cap.title, "group": cap.group, "access": cap.access,
             "note": cap.note, "delegable": True, "prerequisites": cap.prerequisites,
             "operations": sorted(cap.operations)} for cap in CATALOGUE.values()]
    return rows + [{"title": title, "group": group, "access": access, "note": note, "delegable": False}
                   for group, title, access, note in RESTRICTED]
