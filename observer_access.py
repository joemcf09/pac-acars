"""Explicit Staff Observer route policy and response projections.

Each Staff operation is classified by its route rule and method. A new route is
denied to observers until it is reviewed and added here. The route inventory
test also makes additions visible during development.
"""
from __future__ import annotations

from flask import jsonify, request

from staff_capabilities import FINANCE_OBSERVER


def _rules(value):
    return frozenset(value.split())


# These handlers only inspect operational state. See the inventory test before
# adding a route; HTTP GET alone is not evidence that a handler is safe.
SAFE_READ = _rules("""
/api/staff/cargo-campaign-art/<key> /api/staff/cargo-campaign-art/<key>/<version>
/api/staff/relief-art/<key> /api/staff/relief-art/<key>/<version>
/api/staff/programme-art/<key> /api/staff/programme-art/<key>/<version>
/api/staff/academy
/api/staff/acmi /api/staff/acmi/contracts/<key> /api/staff/acmi/customers/<key>/logo/<asset>
/api/staff/accounts /api/staff/activity /api/staff/airframes /api/staff/airspace
/api/staff/automated-operations /api/staff/automated-operations/analytics
/api/staff/cargo-campaigns /api/staff/cargo-campaigns/history /api/staff/cargo-campaigns/<int:cid>/analytics
/api/staff/cargo-demand /api/staff/cargo-demand/management /api/staff/cargo-demand/status /api/staff/cargo-demand/preview
/api/staff/cargo-demand/performance /api/staff/cargo-demand/integrity /api/staff/cargo-demand/recommendations /api/staff/cargo-demand/recommendations/forecast /api/staff/cargo-demand/airport/<code> /api/staff/cargo-stock /api/staff/ceo
/api/staff/ceo/travel /api/staff/complaints /api/staff/conflict-zones
/api/staff/discord-bot /api/staff/engagement/roster /api/staff/events
/api/staff/featured-shipments /api/staff/fleet-catalog /api/staff/fleet-recs
/api/staff/fleet-types /api/staff/flight-incidents/<int:iid>/evidence
/api/staff/flight-ops /api/staff/flight-ops/<pid>/booking /api/staff/growth /api/staff/hoppie
/api/staff/hoppie/audit /api/staff/hoppie/stations /api/staff/lanes
/api/staff/maintenance/<int:iid>/context
/api/staff/market /api/staff/market/positioning /api/staff/network-dashboard
/api/staff/news /api/staff/operations-health /api/staff/ops-exceptions /api/staff/otto /api/staff/otto/<flight_id> /api/staff/otto/priorities /api/staff/otto/fleet-locations /api/staff/otto/rotations /api/staff/otto/routings /api/staff/otto/navigation
/api/staff/notifications
/api/staff/personnel/directory /api/staff/personnel/links /api/staff/personnel/record/<subject>
/api/staff/personnel/record/<subject>/<section> /api/staff/personnel/record/<subject>/flights/<int:report_id>
/api/staff/pilot-support/<pid>
/api/staff/pilots/<pid>/footprint /api/staff/problem-reports
/api/staff/relief /api/staff/roles /api/staff/shop/artwork/<asset>/<variant>
/api/staff/shop/history /api/staff/statements /api/staff/transfers
/api/staff/schedules /api/staff/schedules/service/<service> /api/staff/schedules/timetable
/api/staff/schedules/rotations
/api/staff/scheduled-mode
/api/staff/usage /api/staff/vatsim-flights.csv /api/staff/weekly-recap
""") | frozenset("/api/staff/finance/" + report for report in FINANCE_OBSERVER)

# These handlers return useful read-only data, but their normal response has
# credentials, contact details, local paths, or session-bound write tokens.
REDACTED_READ = _rules("""
/api/staff/overview /api/staff/backups /api/staff/bridge
/api/staff/discord /api/staff/fuel /api/staff/group /api/staff/mail
/api/staff/pra-pass /api/staff/shop/products /api/staff/programmes
""")

# Privileged reads cannot be safely turned into an observer view. The letter
# route creates a sign-in invitation, backup/download creates a full export,
# monthly preview includes an unsubscribe token, and the self-test reaches an
# external service. Photo browse/preview may make external requests.
PRIVILEGED_READ = _rules("""
/api/staff/fleet-types/economics
/api/staff/fleet-types/artwork
/api/staff/site-updates
/api/staff/mx
/api/staff/mx/activation
/api/staff/mx/aircraft/<asset>
/api/staff/mx/history
/api/staff/mx/planning
/api/staff/mx/programs
/api/staff/mx/recommend
/api/staff/finance/publications /api/staff/finance/publications/<key> /api/staff/finance/enterprise
/api/staff/finance/commercial /api/staff/finance/ledger /api/staff/finance/ledger/<source>/<entry> /api/staff/finance/export
/api/staff/diagnostic-backups /api/staff/diagnostic-backups/progress /api/staff/database-maintenance
/api/staff/planning-api /api/staff/planning-api/contract
/api/staff/backup/download /api/staff/acars/build /api/staff/letter/<kind>/<pid>
/api/staff/letter/rejected /api/staff/monthly-report/preview
/api/staff/academy/attachments/<int:attachment_id>
/api/staff/roster.csv /api/staff/features /api/staff/booking-expiration
/api/staff/roles/access/<pid> /api/staff/roles/audit /api/staff/roles/authority
/api/staff/cargo-commercial/<shipment_id> /api/staff/cargo-demand/airport/<code>/inventory
/api/staff/cargo-demand/integrity/classification
/api/staff/acmi/settings
/api/staff/otto-policy /api/staff/otto/options /api/staff/otto/schedules /api/staff/otto/queue
/api/staff/hoppie/flights /api/staff/hoppie/conversations /api/staff/hoppie/templates
/api/staff/hoppie/flight-context /api/staff/hoppie/flight-release
/api/staff/schedules/workspace /api/staff/schedules/catalogue /api/staff/schedules/export /api/staff/schedules/template
/api/staff/schedules/network-health
""")
SIDE_EFFECT_GET = _rules("""
/api/staff/monthly-report/send-test /api/staff/unicom/atc-selftest
""")


def observer_read_allowed(rule, method):
    return method == "GET" and rule in SAFE_READ | REDACTED_READ


_ROSTER_FIELDS = _rules("""
id name hub status joined staff country location checkride rank rank_override
hours flights avg_score balance transfer_hours pra vatsim_cid ivao_vid
""")
_APPLICATION_FIELDS = _rules("""
id name status submitted pilot_id on_roster hub country simulator source
""")


def project(rule, data):
    """Return an explicit observer projection for a sensitive JSON response."""
    if rule == "/api/staff/overview":
        out = dict(data)
        out["roster"] = [{k: p[k] for k in _ROSTER_FIELDS if k in p} for p in data.get("roster", [])]
        out["applications"] = [{k: a[k] for k in _APPLICATION_FIELDS if k in a}
                               for a in data.get("applications", [])]
        site_fields = ("tagline", "intro", "story", "recruiting", "public_url",
                       "contact_email", "letters_from", "discord_invite",
                       "discord_widget", "interline_badge")
        out["site"] = {k: data["site"][k] for k in site_fields if k in data.get("site", {})}
        return out
    if rule == "/api/staff/backups":
        return {"keep": data.get("keep"), "backups": [
            {k: b[k] for k in ("name", "size_kb") if k in b} for b in data.get("backups", [])]}
    if rule == "/api/staff/bridge":
        keys = ("enabled", "url", "has_key", "counts", "recent", "inbound",
                "inbound_recent", "partners", "gateway", "gateways")
        status = data.get("status") or {}
        return {**{k: data[k] for k in keys if k in data},
                "status": {"last_ok": status.get("last_ok"), "last_try": status.get("last_try"),
                           "sent": status.get("sent"), "error_present": bool(status.get("last_error"))}}
    if rule == "/api/staff/discord":
        return {k: data[k] for k in ("webhook_set", "departures", "arrivals") if k in data}
    if rule == "/api/staff/mail":
        fields = ("mail_from", "mail_from_name", "mail_reply_to", "smtp_host",
                  "smtp_port", "smtp_security", "smtp_user", "password_set", "ready",
                  "auto_welcome", "auto_decline")
        return {k: data[k] for k in fields if k in data}
    if rule == "/api/staff/group":
        return {"enabled": data.get("enabled"), "url": data.get("url"),
                "hub_url": data.get("hub_url"), "key_configured": bool(data.get("key_configured") or data.get("key"))}
    if rule == "/api/staff/pra-pass":
        return {"enabled": data.get("enabled"), "pra_url": data.get("pra_url"),
                "secret_configured": bool(data.get("secret_configured") or data.get("secret"))}
    if rule == "/api/staff/fuel":
        if "icao" in request.args:
            fields = ("airport", "region", "mode", "price", "fallback", "rule", "algorithm",
                      "persistent_pct", "temporary_pct", "period_start", "period_days", "provider",
                      "observation_date", "freshness", "adjustment", "multiplier", "premium")
        else:
            fields = ("policy", "modes", "manual", "market", "configured", "airports", "regions",
                      "fuel_inventory_accounting_enabled")
        return {k: data[k] for k in fields if k in data}
    if rule == "/api/staff/programmes":
        return {"programmes": data["programmes"]}
    if rule == "/api/staff/shop/products":
        return {k: data[k] for k in ("products", "choices", "defaults", "effects", "enabled") if k in data}
    raise ValueError(f"No observer projection for {rule}")


def sanitize_response(response):
    """Called after the route, before bytes can leave the server."""
    if request.method != "GET":
        return response
    rule = request.url_rule.rule if request.url_rule else ""
    response.headers["Cache-Control"] = "private, no-store"
    if response.status_code != 200 or not response.is_json:
        return response
    data = response.get_json(silent=True)
    if not isinstance(data, dict):
        return response
    if rule in REDACTED_READ:
        response.set_data(jsonify(project(rule, data)).get_data())
    elif rule == "/api/staff/hoppie/stations":
        # Dispatchers need the station token for their independently authorized
        # send/review actions. An observer without that role has no use for it.
        import auth
        import company
        from contextlib import closing
        with closing(auth.C["db"]()) as con:
            if "operations.hoppie.communicate" not in company.grants_of(con, auth.current_id()):
                data.pop("csrf_token", None)
                response.set_data(jsonify(data).get_data())
    return response


# Frozen inventory of all Staff write routes. Keep it in sync with the actual
# route map; the regression test fails when a new route is unclassified.
MUTATIONS = frozenset({
    ("POST", "/api/staff/cargo-demand/airport/<code>/inventory"),
    ("POST", "/api/staff/mx/activation"),
    ("POST", "/api/staff/mx/aircraft/<asset>/adjust"),
    ("POST", "/api/staff/mx/facilities"),
    ("POST", "/api/staff/mx/orders"),
    ("POST", "/api/staff/mx/orders/<identity>/approve"),
    ("POST", "/api/staff/mx/orders/<identity>/plan"),
    ("POST", "/api/staff/mx/orders/<identity>/work"),
    ("POST", "/api/staff/mx/programs"),
    ("POST", "/api/staff/mx/providers"),
    ('POST', '/api/staff/cargo-campaign-art/<key>'),
    ('POST', '/api/staff/relief-art/<key>'),
    ('POST', '/api/staff/programme-art/<key>'),
    ('POST', '/api/staff/cargo-commercial/<shipment_id>'),
    ('POST', '/api/staff/features'),
    ('POST', '/api/staff/airspace/archive'),
    ('POST', '/api/staff/airspace/boundary'),
    ('POST', '/api/staff/airspace/disable'),
    ('POST', '/api/staff/airspace/duplicate'),
    ('POST', '/api/staff/airspace/enforcement'),
    ('POST', '/api/staff/airspace/prepare'),
    ('POST', '/api/staff/airspace/publish'),
    ('POST', '/api/staff/airspace/refresh'),
    ('POST', '/api/staff/otto-policy'),
    ('POST', '/api/staff/otto/dispatch'),
    ('POST', '/api/staff/otto/queue'),
    ('POST', '/api/staff/otto/loadsheet'),
    ('POST', '/api/staff/otto/plan'),
    ('POST', '/api/staff/otto/rotations'),
    ('POST', '/api/staff/otto/routings'),
    ('POST', '/api/staff/otto/navigation'),
    ('POST', '/api/staff/otto/<flight_id>/recovery'),
    ('POST', '/api/staff/otto/<flight_id>/expedite'),
    ('POST', '/api/staff/otto/<flight_id>/turnaround'),
    ('POST', '/api/staff/acmi/customers'),
    ('POST', '/api/staff/acmi/drafts'),
    ('POST', '/api/staff/acmi/contracts/<key>/aircraft'),
    ('POST', '/api/staff/acmi/contracts/<key>/numbers'),
    ('POST', '/api/staff/acmi/contracts/<key>/operations'),
    ('POST', '/api/staff/acmi/contracts/<key>/operations/approve'),
    ('POST', '/api/staff/acmi/contracts/<key>/operations/withdraw'),
    ('POST', '/api/staff/acmi/contracts/<key>/lifecycle'),
    ('POST', '/api/staff/acmi/contracts/<key>/award'),
    ('POST', '/api/staff/acmi/contracts/<key>/discard'),
    ('POST', '/api/staff/acmi/contracts/<key>/tier'),
    ('DELETE', '/api/staff/academy/<int:item_id>'),
    ('DELETE', '/api/staff/academy/attachments/<int:attachment_id>'),
    ('DELETE', '/api/staff/acars/build/<path:name>'),
    ('POST', '/api/staff/acmi/settings'),
    ('DELETE', '/api/staff/airframes/<reg>'),
    ('DELETE', '/api/staff/applications/<int:aid>'),
    ('DELETE', '/api/staff/cargo/notes/<int:nid>'),
    ('DELETE', '/api/staff/downloads/<int:fid>'),
    ('DELETE', '/api/staff/events/<eid>'),
    ('DELETE', '/api/staff/fleet-types/<code>'),
    ('DELETE', '/api/staff/holiday-logos/<logo_id>'),
    ('DELETE', '/api/staff/liveries/<lid>'),
    ('DELETE', '/api/staff/network-logo'),
    ('DELETE', '/api/staff/news/<int:nid>'),
    ('DELETE', '/api/staff/pilots/<pid>'),
    ('POST', '/api/staff/academy'),
    ('POST', '/api/staff/academy/<int:item_id>/attachments'),
    ('POST', '/api/staff/academy/<int:item_id>/file'),
    ('POST', '/api/staff/acars/build'),
    ('POST', '/api/staff/airframes'),
    ('POST', '/api/staff/airframes/economics'),
    ('POST', '/api/staff/airframes/ownership'),
    ('POST', '/api/staff/airframes/<reg>/rename'),
    ('POST', '/api/staff/applications/<int:aid>'),
    ('POST', '/api/staff/applications/clear-old'),
    ('POST', '/api/staff/backup/restore'),
    ('POST', '/api/staff/backups'),
    ('POST', '/api/staff/database-maintenance'),
    ('POST', '/api/staff/planning-api'),
    ('PATCH', '/api/staff/planning-api/config'),
    ('PATCH', '/api/staff/planning-api/keys/<key_id>'),
    ('POST', '/api/staff/planning-api/keys/<key_id>/<action>'),
    ('POST', '/api/staff/diagnostic-backups/analysis'),
    ('POST', '/api/staff/diagnostic-backups/download'),
    ('POST', '/api/staff/booking/release'),
    ('POST', '/api/staff/bridge'),
    ('POST', '/api/staff/bridge/sync'),
    ('POST', '/api/staff/cargo-campaigns'),
    ('POST', '/api/staff/cargo-campaigns/<int:cid>'),
    ('POST', '/api/staff/cargo-stock/restock'),
    ('POST', '/api/staff/cargo-demand'),
    ('POST', '/api/staff/cargo-demand/management'),
    ('POST', '/api/staff/cargo-demand/integrity/scan'),
    ('POST', '/api/staff/cargo-demand/integrity/repair'),
    ('GET', '/api/staff/cargo-demand/integrity/history'),
    ('GET', '/api/staff/cargo-demand/integrity/bulk'),
    ('GET', '/api/staff/cargo-demand/integrity/bulk/<operation>'),
    ('POST', '/api/staff/cargo-demand/integrity/bulk/verify'),
    ('POST', '/api/staff/cargo-demand/integrity/bulk/<operation>/<action>'),
    ('POST', '/api/staff/ceo/hub'),
    ('POST', '/api/staff/ceo/letter'),
    ('POST', '/api/staff/ceo/travel'),
    ('POST', '/api/staff/complaints/<int:cid>'),
    ('POST', '/api/staff/conflict-zones'),
    ('POST', '/api/staff/discord'),
    ('POST', '/api/staff/discord/test'),
    ('POST', '/api/staff/downloads'),
    ('POST', '/api/staff/downloads/<int:fid>'),
    ('POST', '/api/staff/engagement/nudge'),
    ('POST', '/api/staff/engagement/send-test'),
    ('POST', '/api/staff/events'),
    ('POST', '/api/staff/featured-shipments'),
    ('POST', '/api/staff/featured-shipments/<int:fid>'),
    ('POST', '/api/staff/fleet-recs'),
    ('POST', '/api/staff/fleet-types'),
    ('POST', '/api/staff/fleet-types/artwork/apply'),
    ('POST', '/api/staff/fleet-types/artwork/restore'),
    ('POST', '/api/staff/fleet-types/economics'),
    ('POST', '/api/staff/fleet-types/<code>/heritage'),
    ('POST', '/api/staff/fleet-types/<code>/retire'),
    ('POST', '/api/staff/flight-incidents'),
    ('POST', '/api/staff/flight-incidents/<int:iid>/close'),
    ('POST', '/api/staff/flight-incidents/<int:iid>/goodwill'),
    ('POST', '/api/staff/booking-expiration'),
    ('POST', '/api/staff/flight-ops/<pid>/extend'),
    ('POST', '/api/staff/flight-ops/<pid>/intervene'),
    ('POST', '/api/staff/fuel'),
    ('POST', '/api/staff/fuel/preview'),
    ('POST', '/api/staff/fuel/refresh'),
    ('POST', '/api/staff/group'),
    ('POST', '/api/staff/group-flight'),
    ('POST', '/api/staff/group-flight/discord'),
    ('POST', '/api/staff/growth/<action>'),
    ('POST', '/api/staff/hoppie'),
    ('POST', '/api/staff/hoppie/review'),
    ('POST', '/api/staff/hoppie/send'),
    ('POST', '/api/staff/hoppie/templates'),
    ('POST', '/api/staff/hoppie/stations/<station>'),
    ('POST', '/api/staff/letter/send'),
    ('POST', '/api/staff/liveries'),
    ('POST', '/api/staff/liveries/<lid>'),
    ('POST', '/api/staff/mail'),
    ('POST', '/api/staff/mail/diagnose'),
    ('POST', '/api/staff/mail/test'),
    ('POST', '/api/staff/maintenance/<int:iid>'),
    ('POST', '/api/staff/market/order'),
    ('POST', '/api/staff/market/rec/<int:rid>'),
    ('POST', '/api/staff/market/return/<reg>'),
    ('POST', '/api/staff/network-logo'),
    ('POST', '/api/staff/holiday-logos'),
    ("POST", "/api/staff/finance/publications/<key>"),
    ("POST", "/api/staff/finance/enterprise/<action>"),
    ('POST', '/api/staff/news'),
    ('POST', '/api/staff/site-updates'),
    ('POST', '/api/staff/ops-exceptions/<case_key>/decision'),
    ('POST', '/api/staff/pilots/<pid>/signin-link'),
    ('POST', '/api/staff/pra-pass'),
    ('POST', '/api/staff/programmes'),
    ('POST', '/api/staff/problem-reports/<int:rid>'),
    ('POST', '/api/staff/ratings/<pid>'),
    ('POST', '/api/staff/relief/<path:did>/<action>'),
    ('POST', '/api/staff/reviews/<int:pid>'),
    ('POST', '/api/staff/reviews/<int:pid>/waive'),
    ('POST', '/api/staff/roles'),
    ('POST', '/api/staff/roles/authority'),
    ('POST', '/api/staff/roles/catalogue'),
    ('POST', '/api/staff/roster/<pid>'),
    ('POST', '/api/staff/schedules/bulk-apply'),
    ('POST', '/api/staff/schedules/convert'),
    ('POST', '/api/staff/schedules/legacy-migration'),
    ('POST', '/api/staff/schedules/copy'),
    ('POST', '/api/staff/schedules/discard'),
    ('POST', '/api/staff/schedules/drafts'),
    ('POST', '/api/staff/schedules/editor-check'),
    ('POST', '/api/staff/schedules/editor-number'),
    ('POST', '/api/staff/schedules/edits'),
    ('POST', '/api/staff/schedules/extend'),
    ('POST', '/api/staff/schedules/import'),
    ('POST', '/api/staff/schedules/numbers'),
    ('POST', '/api/staff/schedules/pair'),
    ('POST', '/api/staff/schedules/policy'),
    ('POST', '/api/staff/schedules/publication-preview'),
    ('POST', '/api/staff/schedules/publish'),
    ('POST', '/api/staff/schedules/rotation'),
    ('POST', '/api/staff/schedules/validate'),
    ('POST', '/api/staff/schedules/withdraw'),
    ('POST', '/api/staff/schedules/withdrawal-preview'),
    ('POST', '/api/staff/scheduled-mode'),
    ('POST', '/api/staff/shop/artwork'),
    ('POST', '/api/staff/shop/artwork/cleanup'),
    ('POST', '/api/staff/shop/name'),
    ('POST', '/api/staff/shop/products'),
    ('POST', '/api/staff/site'),
    ('POST', '/api/staff/stations/<icao>/stands'),
    ('POST', '/api/staff/transfers/<int:rid>'),
    ('POST', '/api/staff/wallet/<pid>'),
})

# POST requests that communicate externally or invoke integration work are
# distinguished from ordinary administrative writes. None is observer-safe.
EXTERNAL_MUTATIONS = frozenset({
    ('POST', '/api/staff/features'),
    ("POST", "/api/staff/bridge/sync"),
    ("POST", "/api/staff/discord/test"),
    ("POST", "/api/staff/engagement/nudge"),
    ("POST", "/api/staff/engagement/send-test"),
    ("POST", "/api/staff/hoppie/send"),
    ("POST", "/api/staff/letter/send"),
    ("POST", "/api/staff/mail/test"),
    ("POST", "/api/staff/mail/diagnose"),
})
PRIVILEGED_OPERATIONS = frozenset({
    ("POST", "/api/staff/fleet-types/artwork/preview"),
    ("POST", "/api/staff/fuel/preview"),
    ("POST", "/api/staff/hoppie/preview"),
    ("POST", "/api/staff/schedules/bulk-selection"),
    ("POST", "/api/staff/schedules/bulk-preview"),
    ("POST", "/api/staff/schedules/bulk-export"),
})


def classification(method, rule):
    """Classify a Staff route for review; None means it needs classification."""
    if method == "GET":
        if rule in SAFE_READ:
            return "read"
        if rule in REDACTED_READ:
            return "redacted_read"
        if rule in SIDE_EFFECT_GET:
            return "external_effect"
        if rule in PRIVILEGED_READ:
            return "privileged_read"
    if (method, rule) == ("POST", "/api/staff/finance/scenario"):
        return "calculation"
    if (method, rule) in EXTERNAL_MUTATIONS:
        return "external_effect"
    if (method, rule) in PRIVILEGED_OPERATIONS:
        return "privileged_read"
    if (method, rule) == ("POST", "/api/staff/cargo-demand/preview"):
        return "privileged_read"
    if (method, rule) in MUTATIONS:
        return "mutation"
    return None
