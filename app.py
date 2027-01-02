"""Pagani Air Cargo ACARS - local server.

Run:  python app.py      then open http://localhost:5050
"""
from __future__ import annotations

import atexit
import io
import json
import tarfile
import zlib
import math
import threading
import tempfile
import os
import re
import unicodedata
from collections import OrderedDict, defaultdict
from contextlib import closing, contextmanager, nullcontext
from copy import deepcopy
from datetime import date, datetime, timezone
from functools import lru_cache

import pickle
import sqlite3
import sys
import time
import hmac
import hashlib
from html import escape as html_escape
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from performance_import import import_briefing
from pathlib import Path
from uuid import uuid4

from flask import Flask, Response, abort, g, jsonify, request, send_file, send_from_directory
from flask import session as flask_session
from itsdangerous import BadData, URLSafeTimedSerializer

from sim_sources import KG_TO_LB, Telemetry, gc_distance_nm
from decimal import Decimal, InvalidOperation
from tracker import FlightRecorder, PHASES, zulu, expected_engines
import flight_timing
import volume
import va
import analysis
import aircraft_performance
from aircraft_performance import planning_fuel
import dispatch
import uld_load
import wb
import shipments  # noqa: E402  (air waybills, acceptance and tracking)
import cargo_manifest
import cargo_reconciliation
import cargo_integrity_bulk
import cargo_network
import cargo_revenue
import legacy_otto_rotations
import fleet_economics
import fleet_locations
import fleet_profiles
import aircraft_turnaround
import staff_roles
import relief
import acmi
import acmi_fleet
import acmi_numbers
import acmi_operations
import cargo_demand
import cargo_management
import cargo_daily
import cargo_admission
import cargo_worker
import stock_diagnostics
import otto_worker
import cargo_retention
import cargo_departures
import cargo_orders  # noqa: E402  (customer orders waiting at stations)
import cargo_supply
import cargo_tariffs
import commodity_catalog
import seasons  # noqa: E402  (real air cargo seasons)
import cargo_care  # noqa: E402  (what sensitive freight felt on the flight)
import lanes as lane_rep  # noqa: E402  (lane reputation)
import warehouse_pressure
import warehouses  # noqa: E402  (cargo sheds that fill up)
import debrief  # noqa: E402  (after-action review: planned vs actual, customer and dispatcher comments)
import paperwork_release as releases
import schedule_calendar
import scheduled_aircraft
import schedule_operations as dated
import worker_health
import booking_expiration
import pirep_telemetry
import pirep_documents
import database_maintenance
import database_provider
import database_schema
from maintenance_lock import Busy as MaintenanceBusy, hold as hold_maintenance
import release_view  # the release as the paperwork and the cockpit tablet both read it
import acars_artifacts
import acars_checkpoints
import maintenance as mx
import maintenance_planning
import discord_post  # noqa: E402  (flights to a Discord channel)
import mailer  # noqa: E402  (letters by email)
import online  # noqa: E402  (VATSIM and IVAO feeds)
import weather
import shutil
import economics
import aircraft_fuel
import fuel_market
import fuel_pricing
import fuel_admin
import holiday_logos
import system_flights
import otto
import ferry_routes
import technical_stops
import hoppie
import hoppie_retention
import communications
import occ_flight_context
import staff_hoppie
import acars_core
import airspace_policy
import conflict_zones  # noqa: E402  (restricted and caution airspace)

BASE = Path(__file__).parent
RESOURCE_DATA = BASE / "data"
DATA = Path(os.environ.get("PAC_DATA_DIR") or RESOURCE_DATA).expanduser().resolve()
DB_PATH = DATA / "logbook.db"
if __name__ == "__main__":
    service_lease = hold_maintenance(DB_PATH, service=True, shared=True)
    service_lease.__enter__()
    atexit.register(service_lease.__exit__, None, None, None)
database_maintenance.require_online(DB_PATH)
SETTINGS_PATH = DATA / "settings.json"
BOOKING_PATH = DATA / "booking.json"
FLIGHT_STATE_PATH = DATA / "flight_state.pkl"
PROFILE_PATH = DATA / "profile.json"
PHOTO_EXTS = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}

DEFAULT_PROFILE = {
    "rank": "Captain",
    "name": "Joseph Pagani",
    "title": "Founder, CEO and Senior Pilot",
    "pilot_id": "PAC0001",
    "callsign": "PAGANI",
    "base": "KCVG Cincinnati/Northern Kentucky (main hub)",
    "secondary_base": "LIMC Milan Malpensa",
    "member_since": "2026-01-01",
    "bio": "Founder of Pagani Air Cargo and the airline's senior line captain. Built the network around one idea: when a region needs relief, medicine or a critical part, a PAC freighter is already on its way. Flies the full fleet and personally checks out every new type before it enters service.",
    "photo": "/static/pilot-photo.jpg",
    "credentials": [
        {"label": "Pilot license", "value": "Airline Transport Pilot (ATPL / ATP)", "detail": "Multi-engine land, instrument", "expires": ""},
        {"label": "Medical", "value": "First class", "detail": "", "expires": ""},
        {"label": "Instrument rating", "value": "IR multi-engine, CAT IIIb", "detail": "Low-visibility operations approved", "expires": ""},
        {"label": "Long-range operations", "value": "ETOPS 180 / RVSM / NAT HLA", "detail": "Oceanic and polar routes", "expires": ""},
        {"label": "Dangerous goods", "value": "Category 10 (cargo aircraft)", "detail": "IATA DGR", "expires": ""},
        {"label": "Language proficiency", "value": "ICAO English level 6", "detail": "Italian native", "expires": ""},
        {"label": "Company role", "value": "Chief pilot and line check captain", "detail": "Type rating instructor, all fleets", "expires": ""},
    ],
    "type_ratings": [
        {"type": "B737", "fleet": "B738F", "name": "Boeing 737-800BCF / BDSF", "role": "Captain", "issued": "", "prior_hours": 0, "status": "Active", "notes": ""},
        {"type": "B727", "fleet": "B722F", "name": "Boeing 727-200F", "role": "Captain", "issued": "", "prior_hours": 0, "status": "Active", "notes": "Three-crew, flight engineer panel"},
        {"type": "A300", "fleet": "A306F", "name": "Airbus A300-600F", "role": "Captain", "issued": "", "prior_hours": 0, "status": "Active", "notes": ""},
        {"type": "B747", "fleet": "B748F", "name": "Boeing 747-8F", "role": "Captain", "issued": "", "prior_hours": 0, "status": "Active", "notes": "Nose-door outsized cargo"},
        {"type": "B777", "fleet": "B77F", "name": "Boeing 777F", "role": "Captain", "issued": "", "prior_hours": 0, "status": "Active", "notes": "ETOPS"},
        {"type": "MD11", "fleet": "MD11F", "name": "McDonnell Douglas MD-11F", "role": "Captain", "issued": "", "prior_hours": 0, "status": "Active", "notes": ""},
        {"type": "B737", "fleet": "B733F", "name": "Boeing 737-300SF", "role": "Captain", "issued": "", "prior_hours": 0, "status": "Active", "notes": "X-Plane, IXEG"},
        {"type": "B737", "fleet": "B732F", "name": "Boeing 737-200C Advanced", "role": "Captain", "issued": "", "prior_hours": 0, "status": "Active", "notes": "X-Plane, FlyJSim, gravel kit"},
        {"type": "B757", "fleet": "B752F", "name": "Boeing 757-200F", "role": "Captain", "issued": "", "prior_hours": 0, "status": "Active", "notes": "X-Plane"},
        {"type": "B767", "fleet": "B763F", "name": "Boeing 767-300F", "role": "Captain", "issued": "", "prior_hours": 0, "status": "Active", "notes": "X-Plane"},
        {"type": "B747", "fleet": "B742F", "name": "Boeing 747-200F", "role": "Captain", "issued": "", "prior_hours": 0, "status": "Active", "notes": "X-Plane, FELIS, three-crew"},
    ],
}

def load_json_file(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


app = Flask(__name__, static_folder=str(BASE / "static"), static_url_path="/static")

MISSIONS = {m["id"]: m for m in json.loads((RESOURCE_DATA / "missions.json").read_text(encoding="utf-8"))}
import legacy_partner
LEGACY_OPERATORS = load_json_file(RESOURCE_DATA / "legacy_crew_operators.json", {})
ROUTES = {r["id"]: r for r in load_json_file(RESOURCE_DATA / "routes.json", [])} if (RESOURCE_DATA / "routes.json").exists() else {}
for _r in ROUTES.values():
    if _r.get("gravel_kit"):
        _r["types_only"] = True   # unpaved gravel strip: only the gravel-kit aircraft listed can serve it
_ap = json.loads((RESOURCE_DATA / "airports.json").read_text(encoding="utf-8"))
AIRPORTS = {r[0]: dict(zip(_ap["fields"], r)) for r in _ap["rows"]}
del _ap
_ALTERNATE_AIRPORTS = AIRPORTS
_ALTERNATES_BY_LATITUDE = defaultdict(list)
for _icao, _airport in _ALTERNATE_AIRPORTS.items():
    if _airport.get("size") in ("L", "M"):
        _ALTERNATES_BY_LATITUDE[math.floor(_airport["lat"])].append((_icao, _airport))
CARGO_TYPES = ["General cargo", "Express parcels", "E-commerce parcels", "Mail", "Perishables", "Fresh flowers",
               "Seafood", "Pharmaceuticals (temperature controlled)", "Medical supplies", "Humanitarian relief",
               "Livestock", "Dangerous goods", "Automotive parts", "Aircraft spares (AOG)", "Electronics",
               "Oversized / heavy machinery", "Valuables", "Military logistics", "Ferry flight (no cargo)"]
_BASE_FLEET = json.loads((RESOURCE_DATA / "fleet.json").read_text(encoding="utf-8"))
FLEET_CUSTOM_PATH = DATA / "fleet_custom.json"   # your edits, kept apart so updates don't overwrite them
FLEET_PHOTO_DIR = DATA / "fleet_photos"
FLEET_TEXT = ("role", "division", "description", "engines", "crew", "main_deck", "sim", "sim_model", "name", "icao", "simbrief_type",
              "unlock_rank", "simbrief_airframe", "simbrief_airframe_xp", "volume_source")
FLEET_NUM = ("max_payload_lbs", "mtow_lbs", "range_nm", "min_rwy_ft", "cruise_ktas", "mach", "tailstrike_pitch", "fuel_burn_pph",
             "maint_per_bh", "ownership_per_bh", "entered_service", "cargo_volume_ft3", "usable_fuel_lbs")
FLEET_EDITABLE = FLEET_TEXT + FLEET_NUM + ("registrations", "photo", "thumb", "retired", "heritage_for", "volume_provisional")
FLEET_BASE_CODES = set(_BASE_FLEET)
TYPE_DEFAULTS = {"sim": "MSFS", "sim_model": "", "role": "", "division": "PAC", "description": "", "engines": "", "crew": "2 (Captain, First Officer)",
                 "main_deck": "", "mach": 0.8, "entered_service": None, "registrations": [], "photo": "/static/pac-logo.png",
                 "thumb": "/static/pac-logo.png", "tailstrike_pitch": 11.0, "retired": False,
                 "simbrief_airframe": "",    # a shared SimBrief custom airframe ID (e.g. 277074_1793915409207): plans use its weights
                 "simbrief_airframe_xp": ""}  # PAC's X-Plane airframe for a type flown in both sims (empty: the one above for both)
def _fleet_with_overrides():
    fleet = {code: dict(aircraft) for code, aircraft in _BASE_FLEET.items()}
    overrides = load_json_file(FLEET_CUSTOM_PATH, {})
    for code, edits in overrides.items():
        if edits.get("deleted"):
            fleet.pop(code, None)
        elif code in fleet:
            fleet[code].update({k: v for k, v in edits.items() if k in FLEET_EDITABLE})
        elif edits.get("custom_type"):
            fleet[code] = {**TYPE_DEFAULTS, **{k: v for k, v in edits.items() if k in FLEET_EDITABLE},
                           "custom_type": True}
    return {code: economics.calibrated_aircraft(code, ac, overrides.get(code, {})) for code, ac in fleet.items()}


def _fleet_file_stamp():
    try:
        stat = FLEET_CUSTOM_PATH.stat()
        return stat.st_ino, stat.st_mtime_ns, stat.st_size
    except FileNotFoundError:
        return None


_programme_fleet_lock = threading.RLock()
_local_fleet_stamp = _fleet_file_stamp()
_external_fleet = None
FLEET = _fleet_with_overrides()


def programme_fleet():
    """Use committed fleet overrides even when they were changed by another worker."""
    global _external_fleet
    with _programme_fleet_lock:
        stamp = _fleet_file_stamp()
        if stamp == _local_fleet_stamp:
            return {code: dict(aircraft) for code, aircraft in FLEET.items()}
        if _external_fleet is None or stamp != _external_fleet[0]:
            _external_fleet = stamp, _fleet_with_overrides()
        return _external_fleet[1]


def fleet_operating_terms(con, code, aircraft, frame=None):
    if not frame or frame.get("ownership") not in ("owned", "leased"):
        return economics.operating_terms(aircraft, frame.get("ownership") if frame else None)
    revision, configuration = fleet_economics.current(con)
    custom = load_json_file(FLEET_CUSTOM_PATH, {}) if configuration["edition"] else {}
    return fleet_economics.terms(configuration, revision, code, aircraft, frame, custom=custom.get(code, {}))


# PAC's fleet divisions: a label for each type, used on the fleet page, flights, logbook and stats. Staff can move a
# type by setting its Division to one of these names in Staff › Fleet types; anything else falls back to the default below.
DIVISIONS = [
    {"name": "PAC Feeder", "short": "Feeder", "blurb": "737 freighters on short and medium sectors around PAC's hubs. Where most pilots start."},
    {"name": "PAC Mainline", "short": "Mainline", "blurb": "Medium widebodies and the 757 on the core network: A300-600F, 757-200F and 767-300F."},
    {"name": "PAC Heavy", "short": "Heavy", "blurb": "Long-haul widebodies on intercontinental and outsize work: MD-11F, 777F and the 747s."},
    {"name": "PAC Heritage", "short": "Heritage", "blurb": "Classic jets kept flying for the work they still do best: the 727s, the 737-200 and the 747-200."},
]
DIVISION_DEFAULT = {"B733F": "PAC Feeder", "B738F": "PAC Feeder",
                    "A306F": "PAC Mainline", "A332F": "PAC Mainline", "B752F": "PAC Mainline", "B763F": "PAC Mainline",
                    "MD11F": "PAC Heavy", "B77F": "PAC Heavy", "B744F": "PAC Heavy", "B748F": "PAC Heavy",
                    "B722F": "PAC Heritage", "R722F": "PAC Heritage", "B732F": "PAC Heritage", "B742F": "PAC Heritage"}


def fleet_division(code, fleet=None):
    a = (FLEET if fleet is None else fleet).get(code) or {}
    d = str(a.get("division") or "").strip()
    if d in {x["name"] for x in DIVISIONS}:
        return d
    if code in DIVISION_DEFAULT:
        return DIVISION_DEFAULT[code]
    m = a.get("mtow_lbs") or 0           # a type staff added later: by size
    return "PAC Feeder" if m < 200_000 else "PAC Mainline" if m < 450_000 else "PAC Heavy"


def apply_divisions():
    for _k in FLEET:
        FLEET[_k]["division"] = fleet_division(_k)


apply_divisions()

DEFAULT_SETTINGS = {aircraft_fuel.ACCOUNTING_SETTING: False, "pilot_name": "", "pilot_id": "PAC0001", "simbrief_username": "", "simbrief_userid": "",
                    "source": "MSFS", "demo_speedup": 60, "xplane_host": "127.0.0.1", "map_style": "dark", "landing_headline": "fpm", "allow_ground_reposition": True,
                    "enforce_ranks": False, "enforce_airframes": True,
                    **acmi.DEFAULT_SETTINGS, cargo_orders.SETTING: False, cargo_daily.SETTING: False, cargo_daily.ORDINARY: True,
                    cargo_daily.STRATEGIC: True, warehouse_pressure.SETTING: False,
                    cargo_departures.SETTING: False, cargo_retention.SETTING: False,
                    commodity_catalog.SETTING: False, cargo_tariffs.SETTING: False, cargo_supply.AVAILABILITY_SETTING: False,
                    cargo_supply.ALLOCATION_SETTING: False, cargo_network.DISPATCH_SETTING: False,
                    "fuel_price_gal": economics.DEFAULT_FUEL_PRICE, "starting_capital": economics.DEFAULT_START_CAPITAL,
                    "charter_reservation_factor": economics.DEFAULT_CHARTER_RESERVATION_FACTOR,
                    "auto_ferry_enabled": True, "auto_ferry_cost_multiplier": 1.0,
                    "auto_ferry_max_legs": ferry_routes.DEFAULT_LEGS,
                    "technical_stop_policy": technical_stops.defaults(AIRPORTS),
                    dated.POLICY_SETTING: {},
                    "vatsim_cid": "", "ivao_vid": "", "enforce_pilot_location": True, "require_type_ratings": False, "direct_entry_checkrides": True, "volumetric_loading": False, "directional_cargo_demand": False, "require_release_signature": True,
                    "discord_webhook": "", "discord_departures": True, "discord_arrivals": True,
                    "mail_from": "", "mail_from_name": "Pagani Air Cargo", "mail_reply_to": "", "smtp_host": "", "smtp_port": 587,
                    "smtp_security": "starttls", "smtp_user": "", "smtp_pass": "", "mail_auto_welcome": True, "mail_auto_decline": False,
                    "reuse_pilot_ids": False, "shop_enabled": True,
                    "live_map_public": False, "discord_bot_enabled": False, "discord_bot_token": "", "discord_guild": "",
                    "discord_ch_flights": "flight-log", "discord_ch_news": "announcements", "discord_ch_welcome": "welcome",
                    "filing_icao": "PGI",
                    "holiday_themes": None,
                    "vatsim_partner_section": False, "ivao_partner_section": False,   # the VATSIM logo on the home page: only once VATSIM has accepted PAC     # the ICAO code pilots file under on VATSIM and IVAO (PAC belongs to Polar Air Cargo)
                    "discord_ch_dispatch": "dispatch", "discord_ch_notams": "notams", "discord_ch_honeypot": "do-not-post", "discord_ch_modlog": "", "conflict_zones_enabled": False, "conflict_zone_overrides": {}, "activity_rule_on": False, "cargo_intermediate_rollover_enabled": True, "cargo_orders_enabled": True, "cargo_orders_hub_target": 6, "cargo_orders_station_target": 2, "cargo_orders_stations": 12, "activity_days": 45, "activity_remind_days": 7, "leave_max_days": 60, "activity_auto_inactive": False, "discord_dispatch_missions": True,
                    "discord_dispatch_urgent": True, "discord_dispatch_per_hour": 4,
                    "discord_recap_enabled": True, "discord_ch_recap": "", "discord_recap_last": "", "discord_ch_butter": "butter-board", "discord_butter_fpm": 100,
                    "discord_pilot_role": "PAC Pilot", "discord_staff_role": "PAC Staff", "discord_rank_roles": True,
                    "si_enabled": False, "si_va_key": "", "si_coupon": "", "si_dispatcher_freq": "118.94", "si_notes": ""}

# Each pilot gets their own flight session, so several pilots can fly at once. state is this request's session;
# SESSIONS holds them all, keyed by pilot ID.
SESSIONS = {}
SESSION_BLANK = {"thread": None, "recorder": None, "source_name": None, "remote": None, "remote_status": None, "remote_seen": 0,
                 "ofp_watch": None, "discord_dep_for": None}


def session(pid=None):
    """The flight session for a pilot (this request's pilot by default)."""
    pid = pid or va.current_pilot_id()
    return SESSIONS.setdefault(pid, dict(SESSION_BLANK))


class _CurrentSession(dict):
    """`state` keeps working as before, but points at the session of whoever is making the request."""
    def _s(self):
        return session()

    def __getitem__(self, k):
        return self._s()[k]

    def __setitem__(self, k, v):
        self._s()[k] = v

    def __contains__(self, k):
        return k in self._s()

    def get(self, k, default=None):
        return self._s().get(k, default)

    def update(self, *a, **kw):
        self._s().update(*a, **kw)

    def pop(self, k, *a):
        return self._s().pop(k, *a)


state = _CurrentSession()
REMOTE_TIMEOUT = 45  # seconds without a live update before the website shows the ACARS app as disconnected


# ---------------------------------------------------------------- storage
def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, obj):
    data = json.dumps(obj, indent=2)
    if path not in (SETTINGS_PATH, FLEET_CUSTOM_PATH):
        path.write_text(data, encoding="utf-8")
        return
    # A concurrent worker must see complete settings and fleet overrides.
    import tempfile
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        staged = Path(file.name)
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
            file.close()
            os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)


def settings(*, strict=False):
    saved = load_json(SETTINGS_PATH, None if strict else {})
    if strict and saved is None and not SETTINGS_PATH.exists():
        saved = {}
    if strict and not isinstance(saved, dict):
        raise OSError("The saved PAC settings are not a JSON object.")
    merged = {**DEFAULT_SETTINGS, **saved}
    # An absent choice is off in production and still allows explicitly
    # isolated benchmark profiles. Unrelated settings saves keep it absent.
    if warehouse_pressure.SETTING not in saved:
        merged.pop(warehouse_pressure.SETTING)
    return merged


DEFAULT_WORDMARK = "/static/pac-wordmark-white.png"
HOLIDAY_THEMES = {
    "christmas": ("Christmas", "/static/pac-wordmark-christmas.png"),
    "new-year": ("New Year’s", "/static/pac-wordmark-new-year.png"),
}


def holiday_entry(value, themes):
    theme = value.get("theme") if isinstance(value, dict) else None
    if not isinstance(theme, str) or theme not in themes:
        raise ValueError("Choose an available holiday theme.")
    start, end = value.get("start"), value.get("end")
    if end == "":
        end = None
    for day in (start, start if end is None else end):
        if not isinstance(day, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
            raise ValueError("Enter a valid start date and leave the end date blank for one day.")
        try:
            date.fromisoformat(day)
        except ValueError:
            raise ValueError(f"{day} is not a valid calendar date.") from None
    if end and start > end:
        raise ValueError("The end date must be on or after the start date.")
    return {"theme": theme, "start": start, "end": end if end != start else None}


def holiday_schedule(value, themes):
    if not isinstance(value, list):
        raise ValueError("Submit a list of scheduled holidays.")
    rows, ranges = [], set()
    for number, entry in enumerate(value, 1):
        try:
            row = holiday_entry(entry, themes)
        except ValueError as e:
            raise ValueError(f"Holiday {number}: {e}") from None
        interval = (row["start"], row["end"] or row["start"])
        if interval in ranges:
            raise ValueError(f"Holiday {number}: another row already uses those dates.")
        ranges.add(interval)
        rows.append(row)
    return rows


def scheduled_holidays(con, st, themes):
    try:
        rows = holiday_logos.schedule(con)
        if rows is None:
            st = settings() if st is None else st
            rows = st.get("holiday_themes")
            if rows is None:
                previous = st.get("holiday_theme")
                rows = [previous] if previous else []
        return holiday_schedule(rows, themes)
    except ValueError:
        return []


def header_wordmark(rows, themes):
    today = datetime.now(timezone.utc).date().isoformat()
    active = (row for row in rows if row["start"] <= today <= (row["end"] or row["start"]))
    # The latest start wins. For the same start, the earlier end takes priority.
    row = max(active, key=lambda row: (row["start"], -date.fromisoformat(row["end"] or row["start"]).toordinal()), default=None)
    return themes[row["theme"]][1] if row else DEFAULT_WORDMARK


def holiday_preferences(st=None):
    with closing(db()) as con, con:
        con.execute("BEGIN")
        uploaded = holiday_logos.assets(con)
        themes = {**HOLIDAY_THEMES, **uploaded}
        rows = scheduled_holidays(con, st, themes)
    return {
        "holiday_themes": rows,
        "holiday_theme_options": {key: name for key, (name, _) in themes.items()},
        "holiday_logo_uploads": [{"id": key, "name": name, "url": url} for key, (name, url) in uploaded.items()],
        "header_wordmark": header_wordmark(rows, themes),
    }


SECRET_SETTINGS = ("discord_webhook", "smtp_pass", "si_va_key", "discord_bot_token", "group_feed_key", "bridge_key", "pra_pass_secret")  # never sent to the browser


# Settings each pilot keeps for themselves; everything else in settings.json is the airline's, changed by staff.
PERSONAL_SETTINGS = ("simbrief_username", "simbrief_userid", "vatsim_cid", "ivao_vid", "map_style",
                     "landing_headline")   # "fpm" or "g": which number leads on the pilot's landing debriefs (thunder175)
# ones that identify a person: another pilot never inherits the founder's
PERSONAL_IDS = ("simbrief_username", "simbrief_userid", "vatsim_cid", "ivao_vid")


def _pilot_prefs(pid, con=None):
    try:
        r = (con or db()).execute("SELECT simbrief, prefs FROM pilots WHERE id=?", (pid,)).fetchone()
    except Exception:
        return None, {}
    if not r:
        return None, {}
    try:
        prefs = json.loads(r["prefs"] or "{}")
    except (ValueError, TypeError):
        prefs = {}
    return (r["simbrief"] or "").strip(), prefs if isinstance(prefs, dict) else {}


def pilot_settings(st=None, pid=None):
    """Settings as one pilot sees them: the airline's, with their own SimBrief, VATSIM and IVAO details and map
    style. The founder's older single-pilot values still apply to the founder until changed."""
    st = dict(st or settings())
    pid = pid or va.current_pilot_id()
    simbrief, prefs = _pilot_prefs(pid)
    if pid != (st.get("pilot_id") or "PAC0001"):
        for k in PERSONAL_IDS:
            st[k] = ""
    for k in PERSONAL_SETTINGS:
        if k in prefs:
            st[k] = prefs[k]
    if simbrief:
        st["simbrief_username"], st["simbrief_userid"] = simbrief, ""
    saved = prefs.get("simbrief_airframes") if isinstance(prefs.get("simbrief_airframes"), dict) else {}
    st["simbrief_airframes"] = {k: _airframe_map(v) for k, v in saved.items()}      # {type: {"MSFS": id, "X-Plane": id}}
    return st


def public_settings(st=None):
    """Settings as the browser sees them: passwords and webhook addresses are secrets, so only whether they're set."""
    st = pilot_settings(st)
    st.update(holiday_preferences(st))
    for key in acmi.DEFAULT_SETTINGS:  # Internal configuration only.
        st.pop(key, None)
    st["discord_enabled"] = bool(st.get("discord_webhook"))
    st["mail_ready"] = mailer.config_ready(st)
    st["si_ready"] = bool(st.get("si_enabled") and (st.get("si_va_key") or "").strip())
    st["si_key_set"] = bool((st.get("si_va_key") or "").strip())
    st["discord_bot_token_set"] = bool((st.get("discord_bot_token") or "").strip())
    st["simbrief_api"] = bool(simbrief_api_key())
    st["hoppie"] = bool(__import__("hoppie").logon(DATA))   # one-click OFP generation (the key itself never leaves the server)
    st["staging"] = __import__("site_mode").staging()        # the test copy shows a banner and sends nothing out
    st.pop(aircraft_fuel.ACCOUNTING_SETTING, None)
    st.pop("fuel_economy", None)
    st.pop("fuel_variability", None)
    st.pop("technical_stop_policy", None)
    for k in SECRET_SETTINGS:
        st.pop(k, None)
    return st


def prepare_database(con, *, legacy_checkpoint=None):
    """Serialize schema changes across processes and commit before publishing readiness."""
    with con:
        con.execute("BEGIN IMMEDIATE")
        database_schema.require_supported_sqlite(con)
        con.execute("""CREATE TABLE IF NOT EXISTS pireps (
            id INTEGER PRIMARY KEY AUTOINCREMENT, filed_at REAL, mission_id TEXT, mission_title TEXT, category TEXT,
            flight_number TEXT, aircraft TEXT, registration TEXT, dep TEXT, arr TEXT, planned_arr TEXT,
            block_min REAL, flight_min REAL, distance_nm REAL, fuel_used_lbs REAL, payload_lbs REAL,
            landing_rate REAL, landing_g REAL, score INTEGER, grade TEXT, status TEXT, points INTEGER,
            demo INTEGER, source TEXT, remarks TEXT, detail TEXT)""")
        va.migrate(con)
        pirep_telemetry.migrate(con)
        pirep_documents.migrate(con)
        airspace_policy.migrate(con, conflict_zones.legacy_zones(settings(strict=True)),
                                conflict_zones.legacy_geometry(str(RESOURCE_DATA)))
        legacy_partner.migrate(con)
        holiday_logos.migrate(con)
        import shop
        shop.init_db(con)
        import shop_admin
        shop_admin.migrate(con)
        fleet_profiles.migrate(con)
        import programme_catalogue
        programme_catalogue.migrate(con)
        system_flights.migrate(con)
        aircraft_fuel.migrate(con)
        fuel_market.migrate(con)
        import tablet
        tablet.migrate(con)
        con.execute("""UPDATE bookings SET requested_at=COALESCE(
            CASE WHEN json_valid(data) THEN json_extract(data,'$.requested_at') END, ?) WHERE requested_at IS NULL""",
                    (time.time(),))
        acars_checkpoints.migrate(con, legacy_checkpoint)
        import aog
        aog.init(con)
        mx.migrate(con)
        # Legacy reports can carry inline telemetry. Date and pilot indexes also
        # keep queries bounded on logbooks whose recorder data has been separated.
        con.execute("CREATE INDEX IF NOT EXISTS idx_pireps_pilot ON pireps(pilot_id, demo, review_status, filed_at)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_pireps_feed ON pireps(demo, review_status, filed_at)")
        con.execute("""CREATE INDEX IF NOT EXISTS idx_pireps_dow_recent ON pireps(aircraft, filed_at DESC)
            WHERE demo=0 AND detail IS NOT NULL AND typeof(aircraft)='text'""")
        # Cover retained-history aggregates without reading each flight's recorder payload.
        con.execute("""CREATE INDEX IF NOT EXISTS idx_pireps_home_totals
            ON pireps(filed_at,id,block_min,payload_lbs,distance_nm,status)
            WHERE demo=0 AND review_status='Accepted'""")
        con.execute("""CREATE INDEX IF NOT EXISTS idx_pireps_personnel
            ON pireps(pilot_id,filed_at,id,block_min,score)
            WHERE demo=0 AND review_status='Accepted'""")
        import manual_pireps
        manual_pireps.migrate(con)
        import auth
        auth.migrate(con)
        import planning_credentials
        planning_credentials.migrate(con)
        import fleet_market
        fleet_market.migrate(con)
        import academy_content
        academy_content.migrate(con)
        import group
        import bridge
        group.migrate(con)
        bridge.migrate(con)
        import rotation_planner
        rotation_planner.migrate(con)
        import cargo_programs
        cargo_programs.migrate(con)
        relief.migrate(con)
        relief.migrate_recognition(con)
        import staff_flight_ops
        staff_flight_ops.migrate(con)
        import messaging
        import botlink
        messaging.migrate(con)
        botlink.migrate(con)
        booking_expiration.migrate(con)
        if not con.execute("SELECT 1 FROM booking_expiry_policy WHERE id=1").fetchone():
            con.execute("""INSERT OR IGNORE INTO booking_expiry(pilot_id,unknown_at)
                SELECT pilot_id,1 FROM bookings WHERE CASE WHEN json_valid(data)
                    THEN COALESCE(json_type(data,'$.requested_at'),'missing') NOT IN ('integer','real')
                         OR json_extract(data,'$.requested_at') IS NOT requested_at
                    ELSE 1 END""")
            con.execute("INSERT INTO booking_expiry_policy VALUES(1,'{}',0)")
        import ops_exception_desk
        ops_exception_desk.migrate(con)
        import ceo
        import transfers
        ceo.migrate(con)
        con.execute("""CREATE INDEX IF NOT EXISTS staff_role_audit_by_action
            ON staff_role_audit (action, role_id, audit_id)""")
        transfers.migrate(con)
        cargo_network.migrate(con)
        warehouses.migrate(con)
        cargo_daily.migrate(con)
        cargo_admission.migrate(con)
        cargo_retention.migrate(con)
        cargo_departures.migrate(con)
        cargo_revenue.migrate(con)
        cargo_reconciliation.migrate(con)
        cargo_integrity_bulk.migrate(con)
        con.execute("""CREATE INDEX IF NOT EXISTS idx_staff_cargo_configuration ON staff_role_audit(audit_id)
            WHERE action='cargo_demand_configuration' AND role_id='cargo_demand_management'""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_cargo_shipments_created ON cargo_shipments(created_at)")
        acmi.migrate(con)
        acmi_fleet.migrate(con)
        import schedules
        schedules.migrate(con)
        dated.migrate(con)
        rotations.migrate(con)
        acmi_numbers.migrate(con)
        acmi_operations.migrate(con)
        import acmi_lifecycle
        acmi_lifecycle.migrate(con)
        import finance_reporting
        finance_reporting.migrate(con)
        _hoppie_inbox_init(con)
        database_schema.require_ready_sqlite(con)



def database_identity(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino


def db():
    path = Path(DB_PATH).resolve()
    while True:
        try:
            identity = database_identity(path)
        except FileNotFoundError:
            identity = None
        con = database_provider.connect(path)
        try:
            opened = database_identity(path)
            if identity is not None and opened != identity:
                con.close()
                continue
            if _MIGRATED.get(path) != opened:
                prepare_database(con, legacy_checkpoint=DATA / acars_checkpoints.LEGACY_NAME)
                _MIGRATED[path] = opened
            return con
        except BaseException:
            con.close()
            raise


_MIGRATED = {}


def database_prepared():
    path = Path(DB_PATH).resolve()
    return _MIGRATED.get(path) == database_identity(path)


# ---------------------------------------------------------------- SimBrief
def xml_to_obj(el):
    children = list(el)
    if not children:
        return (el.text or "").strip()
    out = {}
    for c in children:
        v = xml_to_obj(c)
        if c.tag in out:
            if not isinstance(out[c.tag], list):
                out[c.tag] = [out[c.tag]]
            out[c.tag].append(v)
        else:
            out[c.tag] = v
    return out


def num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def first(v):
    return v[0] if isinstance(v, list) and v else v


def parse_ofp(raw: dict) -> dict:
    raw = raw.get("OFP", raw) if isinstance(raw, dict) else None
    if not isinstance(raw, dict):
        raise ValueError("Expected a SimBrief OFP document.")
    gen, fuel, wts = raw.get("general", {}), raw.get("fuel", {}), raw.get("weights", {})
    params = raw.get("params")
    aliases = {"lb": "lbs", "lbs": "lbs", "kg": "kgs", "kgs": "kgs"}
    def unit(value):
        return aliases.get(value.strip().lower()) if isinstance(value, str) else None
    units = unit(params.get("units")) if isinstance(params, dict) else None
    if not units:
        raise ValueError("The SimBrief OFP must declare LBS or KGS in its weight units. Export a fresh OFP with explicit units.")
    k = KG_TO_LB if units == "kgs" else 1.0

    def check_units(section):
        if not isinstance(section, dict):
            raise ValueError("The OFP contains a malformed weight or fuel section. Export it again from SimBrief.")
        if "units" in section and unit(section["units"]) != units:
            raise ValueError("The SimBrief OFP has conflicting weight units. Export a new OFP with consistent LBS or KGS.")

    def weight(section, key):
        value = section.get(key)
        if value is None or value == "":
            return 0
        pounds = num(value, float("nan")) * k
        if isinstance(value, bool) or not math.isfinite(pounds) or pounds < 0:
            raise ValueError(f"The SimBrief OFP contains an invalid weight ({key}). Export it again from SimBrief.")
        return round(pounds)

    for section in (wts, fuel):
        check_units(section)
    payload_lbs = weight(wts, "payload")
    zfw, tow, taxi = weight(wts, "est_zfw"), weight(wts, "est_tow"), weight(fuel, "taxi")
    payload_source = wts.get("payload")
    payload_reported, payload_tolerance = None, None
    if payload_source is not None and payload_source != "":
        try:
            amount = Decimal(str(payload_source))
        except InvalidOperation as exc:
            raise ValueError("The SimBrief OFP contains an invalid payload.") from exc
        payload_reported = float(amount) * k
        places = max(-6, min(0, amount.as_tuple().exponent))
        # Allow nearest whole-unit entry plus rounding to the OFP's printed precision.
        payload_tolerance = (0.5 + 0.5 * 10 ** places) * k

    def apt(a):
        a = first(a) or {}
        if not a or not a.get("icao_code"):
            return None
        return {"icao": a.get("icao_code"), "name": a.get("name", ""), "lat": num(a.get("pos_lat")),
                "lon": num(a.get("pos_long")), "runway": a.get("plan_rwy", ""), "elevation": num(a.get("elevation"))}

    navlog = raw.get("navlog")
    if isinstance(navlog, dict):
        check_units(navlog)
    fixes = navlog.get("fix", []) if isinstance(navlog, dict) else navlog
    if isinstance(fixes, dict):
        fixes = [fixes]
    route_pts = []
    if not isinstance(fixes, list):
        fixes = []
    for fix in fixes:
        check_units(fix)
        lat, lon = num(fix.get("pos_lat"), float("nan")), num(fix.get("pos_long"), float("nan"))
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            route_pts.append([lat, lon, fix.get("ident", "")])
    # planned fuel on board at each fix, for PAC ACARS's fuel checks (1.4.5): actual against plan at the same point
    fuel_plan = [[num(f.get("pos_lat")), num(f.get("pos_long")), weight(f, "fuel_plan_onboard")]
                 for f in fixes if f.get("pos_lat") not in (None, "") and f.get("fuel_plan_onboard") not in (None, "")]
    times = raw.get("times", {})
    ac = raw.get("aircraft", {})
    atc = raw.get("atc", {})
    return {
        "briefing": import_briefing(raw),
        "request_id": raw.get("params", {}).get("request_id", ""),
        "generated": raw.get("params", {}).get("time_generated", ""),
        "airline": gen.get("icao_airline", ""), "flight_number": gen.get("flight_number", ""),
        "callsign": atc.get("callsign", ""), "flight_rules": atc.get("flight_rules", ""),
        "flight_type": atc.get("flight_type", ""),
        "origin": apt(raw.get("origin")), "destination": apt(raw.get("destination")), "alternate": apt(raw.get("alternate")),
        "route": gen.get("route", ""), "cruise_ft": num(gen.get("initial_altitude")), "cost_index": gen.get("costindex", ""),
        "cruise_tas_kt": num(gen.get("cruise_tas")), "departure_time_utc": times.get("sched_out", ""),
        "distance_nm": num(gen.get("route_distance")) or num(gen.get("air_distance")),
        "aircraft_icao": ac.get("icaocode", ""), "aircraft_name": ac.get("name", ""), "registration": ac.get("reg", ""),
        "equipment": ac.get("equip", ""), "equipment_category": ac.get("equip_category", ""),
        "equipment_navigation": ac.get("equip_navigation", ""), "equipment_transponder": ac.get("equip_transponder", ""),
        "units": "lbs", "source_units": units,
        "fuel_plan": fuel_plan,
        "block_fuel_lbs": weight(fuel, "plan_ramp"), "trip_fuel_lbs": weight(fuel, "enroute_burn"),
        "reserve_fuel_lbs": weight(fuel, "reserve"), "taxi_fuel_lbs": taxi,
        "payload_lbs": payload_lbs, "cargo_lbs": weight(wts, "cargo"),
        "payload_reported_lbs": payload_reported, "payload_tolerance_lbs": payload_tolerance,
        "zfw_lbs": zfw, "tow_lbs": tow, "ldw_lbs": weight(wts, "est_ldw"),
        "ramp_weight_lbs": weight(wts, "est_ramp") or (tow + taxi if tow else 0),
        "dow_lbs": weight(wts, "dow") or max(0, zfw - payload_lbs),
        # the SimBrief airframe's own limits, as printed in the OFP: how PAC tells a cargo cap from a load that won't fit
        "oew_lbs": weight(wts, "oew"), "max_zfw_lbs": weight(wts, "max_zfw"),
        "max_tow_lbs": weight(wts, "max_tow"), "max_ldw_lbs": weight(wts, "max_ldw"),
        "max_ramp_weight_lbs": weight(wts, "max_ramp"),
        "airframe_id": str(ac.get("internal_id") or "") if AIRFRAME_ID_RE.fullmatch(str(ac.get("internal_id") or "")) else "",
        "est_block_min": round(num(times.get("est_block")) / 60), "est_enroute_min": round(num(times.get("est_time_enroute")) / 60),
        "route_points": route_pts,
        "prefile": ofp_prefile(raw),
    }


PREFILE_HOSTS = {"vatsim": ("my.vatsim.net",), "ivao": ("fpl.ivao.aero", "ivao.aero", "www.ivao.aero")}


def ofp_prefile(raw):
    """SimBrief's one-click network prefile links (they carry the OFP's route, times and remarks). Only links to the
    networks' own sites are kept."""
    out = {}
    pf = raw.get("prefile") if isinstance(raw.get("prefile"), dict) else {}
    for net, hosts in PREFILE_HOSTS.items():
        link = (pf.get(net) or {}).get("link") if isinstance(pf.get(net), dict) else None
        try:
            u = urllib.parse.urlparse(str(link or ""))
        except ValueError:
            continue
        if u.scheme == "https" and u.hostname in hosts:
            out[net] = str(link)
    return out


def fetch_simbrief(s) -> dict:
    if s.get("simbrief_userid"):
        q = {"userid": s["simbrief_userid"]}
    elif s.get("simbrief_username"):
        q = {"username": s["simbrief_username"]}
    else:
        raise ValueError("Add your SimBrief username or pilot ID in Settings first.")
    q["json"] = "1"
    url = "https://www.simbrief.com/api/xml.fetcher.php?" + urllib.parse.urlencode(q)
    req = urllib.request.Request(url, headers={"User-Agent": "PAC-ACARS/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8"))
            msg = body.get("fetch", {}).get("status", "")
        except Exception:
            msg = ""
        raise ValueError(msg or f"SimBrief returned HTTP {e.code}. Check your username or pilot ID.")
    except urllib.error.URLError as e:
        raise ValueError(f"Could not reach SimBrief: {e.reason}")


# ---------------------------------------------------------------- SimBrief API (generate an OFP from PAC)
# The airline's SimBrief API key lives in data/simbrief_api_key (or the PAC_SIMBRIEF_API_KEY environment variable).
# It is only ever used here to sign requests; it is never sent to a browser.
SB_OFP_ID = re.compile(r"^[0-9]{10}_[A-Za-z0-9]{10}$")


def simbrief_api_key():
    k = os.environ.get("PAC_SIMBRIEF_API_KEY", "").strip()
    if not k:
        try:
            k = (DATA / "simbrief_api_key").read_text(encoding="utf-8").strip()
        except OSError:
            k = ""
    return k


def fetch_simbrief_ofp_id(ofp_id) -> dict:
    """The OFP SimBrief generated through the API, by its id."""
    if not SB_OFP_ID.match(str(ofp_id or "")):
        raise ValueError("That isn't a SimBrief plan id.")
    url = f"https://www.simbrief.com/ofp/flightplans/xml/{ofp_id}.xml"
    req = urllib.request.Request(url, headers={"User-Agent": "PAC-ACARS/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return xml_to_obj(ET.fromstring(r.read()))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ValueError("SimBrief hasn't finished that plan. If you closed the SimBrief window early, generate it again.")
        raise ValueError(f"SimBrief returned HTTP {e.code}.")
    except urllib.error.URLError as e:
        raise ValueError(f"Could not reach SimBrief: {e.reason}")


def requested_ofp(body):
    if body.get("raw"):
        if not isinstance(body["raw"], str):
            raise ValueError("Paste the SimBrief OFP as JSON or XML text.")
        text = body["raw"].lstrip("\ufeff \t\r\n")
        raw = xml_to_obj(ET.fromstring(text)) if text.startswith("<") else json.loads(text)
    elif body.get("ofp_id"):
        raw = fetch_simbrief_ofp_id(body["ofp_id"])
    else:
        raw = fetch_simbrief(simbrief_settings())
    return parse_ofp(raw)


def payload_comparison(ofp, manifest):
    totals = manifest["totals"]
    loaded = manifest["weights"]["payload_lbs"]
    imported, tolerance = ofp_payload_precision(ofp)
    difference = imported - loaded if imported is not None else None
    return dict(net_freight_lbs=totals.get("weight_lbs", loaded), uld_tare_lbs=totals.get("uld_tare_lbs") or 0,
                loaded_payload_lbs=loaded, imported_payload_lbs=imported, difference_lbs=difference,
                tolerance_lbs=tolerance, matches=difference is not None and abs(difference) <= tolerance + 1e-8)


def ofp_payload_precision(ofp):
    imported = aircraft_performance.number(ofp.get("payload_lbs"))
    tolerance = 2.0  # Bookings and API clients that predate source precision metadata.
    if ofp.get("source_units") in ("lbs", "kgs"):
        imported = aircraft_performance.number(ofp.get("payload_reported_lbs"))
        tolerance = aircraft_performance.number(ofp.get("payload_tolerance_lbs")) or 0
        tolerance = min(tolerance, KG_TO_LB if ofp["source_units"] == "kgs" else 1.0)
    return imported, tolerance


def payload_mismatch(comparison):
    if comparison["matches"]:
        return None
    def both(lbs):
        return "missing" if lbs is None else f"{lbs:,.2f} lb ({lbs / KG_TO_LB:,.2f} kg)"
    net, tare, loaded, imported, difference = (both(comparison[key]) for key in (
        "net_freight_lbs", "uld_tare_lbs", "loaded_payload_lbs", "imported_payload_lbs", "difference_lbs"))
    return (f"The SimBrief payload must match the reviewed load including ULD equipment. Net freight {net}, ULD tare {tare}, "
            f"required loaded payload {loaded}, OFP payload {imported}, difference (OFP minus required) {difference}. "
            "Enter the required loaded payload as SimBrief cargo with zero passengers and the correct aircraft profile, "
            "then generate a new OFP. If the cargo needs to change, revise and review the load sheet first.")


def ofp_takeoff_weight_error(ofp):
    tow = num((ofp or {}).get("tow_lbs"))
    limit = num((ofp or {}).get("max_tow_lbs"))
    if limit > 0 and tow > limit:
        return (f"Your SimBrief plan is {tow - limit:,.0f} lb over its take-off weight limit "
                f"({tow:,.0f} lb planned, {limit:,.0f} lb allowed). Revise the load or fuel plan and generate a new OFP.")
    return None


def ofp_aircraft_problem(ofp, aircraft_code):
    ac = FLEET.get(aircraft_code)
    filed = (ofp or {}).get("aircraft_icao")
    if ac and filed and filed not in (ac["icao"], ac["simbrief_type"]):
        return (f"Your SimBrief plan is for a {filed}, but you selected the {ac['name']} ({ac['icao']}). "
                f"Generate a new OFP using a {ac['icao']} profile for this flight.")
    return None


def validate_ofp(ofp, mission, aircraft_code):
    errors, warnings = [], []
    if not ofp.get("origin") or not ofp.get("destination"):
        errors.append("This OFP has no origin or destination. Generate a full flight plan in SimBrief.")
        return errors, warnings
    if ofp["origin"]["icao"] != mission["origin"]["icao"]:
        errors.append(f"Your SimBrief plan departs {ofp['origin']['icao']}, but this flight departs {mission['origin']['icao']}. Plan it again with \"Open SimBrief with this mission\".")
    if ofp["destination"]["icao"] != mission["destination"]["icao"]:
        errors.append(f"Your SimBrief plan arrives at {ofp['destination']['icao']}, but this flight goes to {mission['destination']['icao']}. Plan it again with \"Open SimBrief with this mission\".")
    takeoff_error = ofp_takeoff_weight_error(ofp)
    if takeoff_error:
        errors.append(takeoff_error)
    if problem := ofp_aircraft_problem(ofp, aircraft_code):
        errors.append(problem)
    ac = FLEET.get(aircraft_code)
    if ac:
        if ofp.get("payload_lbs", 0) > ac["max_payload_lbs"]:
            errors.append(f"Your plan carries {ofp['payload_lbs']:,} lb, more than the {ac['name']}'s limit of {ac['max_payload_lbs']:,} lb. Check the aircraft picked in step 1, or lower the payload in SimBrief.")
        if mission.get("volume_cap") and ofp.get("payload_lbs", 0) > mission["payload_lbs"]:
            errors.append(f"Your plan carries {ofp['payload_lbs']:,} lb, but this freight fills the {ac['name']}'s hold at {mission['payload_lbs']:,} lb. Lower the payload in SimBrief.")
        if problem := ofp_performance_problem(ofp, aircraft_code):
            errors.append(problem)
        distance = ofp.get("distance_nm") or gc_distance_nm(
            mission["origin"]["lat"], mission["origin"]["lon"], mission["destination"]["lat"], mission["destination"]["lon"])
        if advisory := aircraft_performance.range_notice(aircraft_code, ac, distance):
            warnings.append(advisory)
    if ac and ac["max_payload_lbs"] < mission["payload_lbs"]:
        warnings.append(f"The {ac['name']} carries up to {ac['max_payload_lbs']:,} lb, so this is a partial load of the {mission['payload_lbs']:,} lb mission cargo.")
    elif ofp.get("payload_lbs") and ofp["payload_lbs"] < mission["payload_lbs"] * 0.9:
        warnings.append(f"OFP payload {ofp['payload_lbs']:,} lb is below the mission load of {mission['payload_lbs']:,} lb.")
    return errors, warnings


OFP_FUEL = ("block_fuel_lbs", "trip_fuel_lbs", "taxi_fuel_lbs", "reserve_fuel_lbs")


def complete_ofp(ofp):
    return (ofp.get("origin") and ofp.get("destination") and ofp.get("aircraft_icao")
            and all((aircraft_performance.number(ofp.get(key)) or 0) > 0 for key in
                    ("distance_nm", "zfw_lbs", "tow_lbs", "ldw_lbs"))
            and all(aircraft_performance.number(ofp.get(key)) is not None for key in (*OFP_FUEL, "payload_lbs")))


def ofp_performance_problem(ofp, code):
    profile = FLEET[code]
    if problem := aircraft_performance.ofp_weight_problem(ofp, code, profile):
        return problem
    ramp_limit = aircraft_performance.number(ofp.get("max_ramp_weight_lbs")) or 0
    if ramp_limit and (aircraft_performance.number(ofp.get("ramp_weight_lbs")) or 0) > ramp_limit:
        return "The OFP ramp weight exceeds the SimBrief airframe ramp weight limit."
    block = aircraft_performance.number(ofp.get("block_fuel_lbs")) or 0
    capacity = aircraft_performance.number(profile.get("usable_fuel_lbs")) or 0
    if block and capacity <= 0:
        return "The aircraft needs verified usable fuel capacity for release."
    if block > capacity:
        return "The OFP block fuel exceeds verified tank capacity."
    if not complete_ofp(ofp):
        return None
    block, trip, taxi, reserve = (aircraft_performance.number(ofp[key]) for key in OFP_FUEL)
    if reserve <= 0:
        return "The OFP must include planned reserve fuel."
    if problem := aircraft_performance.fuel_problem(profile, block, trip, taxi, reserve, tolerance=2):
        return problem
    zfw, tow, ldw, payload = (aircraft_performance.number(ofp[key]) for key in ("zfw_lbs", "tow_lbs", "ldw_lbs", "payload_lbs"))
    if not 0 <= payload < zfw or aircraft_performance.inconsistent_weights(zfw, tow, ldw, block, taxi, trip):
        return "The OFP weights disagree with its planned fuel or payload."
    return None


# ---------------------------------------------------------------- PIREP
def landing_weight_check(code, weight):
    """(landing weight, MLW) when both are known and the weight is believable; otherwise (None, None).
    MLW comes from the published limits PAC's paperwork uses; types without one aren't checked."""
    lim = dispatch.LIMITS.get(code)
    mtow = (FLEET.get(code) or {}).get("mtow_lbs") or 0
    try:
        w = float(weight or 0)
    except (TypeError, ValueError):
        return None, None
    if not lim or not mtow or not (mtow * 0.35 < w < mtow * 1.3):   # no data, or a sim that doesn't report weight sensibly
        return None, None
    return w, lim[1]


def single_engine_taxi_plausible(starts, expected):
    """Single-engine taxi means taxiing out on fewer engines and starting the rest later, on the way to the runway.
    When every engine was seen starting, that shows as an engine started during taxi-out well after the first one.
    Engines all started within a couple of minutes (the normal start at the gate or on pushback) can't be one,
    whatever a single telemetry sample said. Without a complete start record, keep what ACARS reported."""
    starts = [e for e in (starts or []) if e.get("t") is not None]
    if not expected or len(starts) < expected:
        return True
    starts = sorted(starts, key=lambda e: e["t"])
    late = [e for e in starts[1:] if e.get("phase") == "TAXI_OUT" and e["t"] - starts[0]["t"] >= 120]
    return bool(late)


def flight_configuration(rec):
    """Return recorded configuration for the pilot debrief, if this flight has any."""
    starts = getattr(rec, "eng_starts", None) or []
    departure = getattr(rec, "dep_config", None) or {}
    arrival = getattr(rec, "arr_config", None) or {}
    single_taxi = bool(getattr(rec, "single_eng_taxi", False))
    if single_taxi and not single_engine_taxi_plausible(starts, expected_engines(getattr(rec, "booking", None) or {})):
        single_taxi = False   # older ACARS flagged a single moment while the other engines were still coming up
    if not (starts or departure or arrival or single_taxi):
        return None  # older ACARS records have no configuration capture
    return {"eng_starts": starts, "single_eng_taxi": single_taxi,
            "dep_config": departure, "arr_config": arrival}


def economic_rules(rules, *, con=None):
    return dict(rules, _fuel_pricing=fuel_pricing.context(rules, AIRPORTS, db, con=con))


def prepare_cargo_commercial(con, booking):
    if booking.get("cargo_accounting_version") == cargo_revenue.VERSION:
        routing = cargo_network.rotation_routing(booking)
        ground_ids = None if routing is None else {sid for sid, line in routing.items()
            if line["classification"] == "ground" and not line.get("technical_stop")}
        booking["cargo_commercial"] = cargo_revenue.prepare(
            con, booking, _airport_nm, road_delivery=lambda dep, final: (
                cargo_network.nearby(dep, final) and not cargo_network.has_route(scheduled_connectivity(con), dep, final)),
            ground_delivery_ids=ground_ids)
    return booking


def build_pirep(booking, rec: FlightRecorder):
    m, ofp = booking["mission"], booking.get("ofp") or {}
    o, f = rec.oooi, rec.fuel
    block_min = ((o["in"] or rec.last.t) - (o["out"] or rec.start_t)) / 60
    flight_min = ((o["on"] - o["off"]) / 60) if (o["on"] and o["off"]) else 0
    fuel_used = (f["out"] or f["start"] or 0) - (f["in"] if f["in"] is not None else rec.last.fuel_lbs)
    trip_burn = (f["off"] - f["on"]) if (f["off"] is not None and f["on"] is not None) else None
    items = []  # (label, delta)

    for e in rec.events:
        if e["penalty"]:
            items.append((e["text"].title(), -e["penalty"]))

    land = rec.landing or {}
    rate = land.get("rate_fpm")
    crashed = False
    if rate is not None:
        if rate < -1000:
            crashed = True
            items.append((f"Landing {rate} fpm: structural damage", -100))
        elif rate < -600:
            items.append((f"Hard landing {rate} fpm: inspection required", -35))
        elif rate < -400:
            items.append((f"Heavy landing {rate} fpm", -15))
        elif rate < -250:
            items.append((f"Firm landing {rate} fpm", -5))
        elif rate >= -100:
            items.append((f"Butter landing {rate} fpm", 0))
        else:
            items.append((f"Smooth landing {rate} fpm", 0))
    g = land.get("g")
    if g and g > 2.5:
        items.append((f"Landing load {g} G", -20))
    elif g and g > 1.8:
        items.append((f"Landing load {g} G", -10))

    if trip_burn is not None and ofp.get("trip_fuel_lbs"):
        var = (trip_burn - ofp["trip_fuel_lbs"]) / ofp["trip_fuel_lbs"] * 100
        # only burning MORE than planned costs points: a shortcut from ATC or a better routing that saves fuel never does
        if var > 25:
            items.append((f"Trip fuel {var:+.0f}% against plan", -10))
        elif var > 15:
            items.append((f"Trip fuel {var:+.0f}% against plan", -5))
        elif var < -15:
            items.append((f"Trip fuel {var:+.0f}% against plan (fuel saved, e.g. a shortcut)", 0))
        else:
            items.append((f"Trip fuel {var:+.0f}% against plan", 0))
    if f["on"] is not None and ofp.get("reserve_fuel_lbs") and f["on"] < ofp["reserve_fuel_lbs"]:
        items.append(("Landed below final reserve fuel", -15))

    # landing weight against the type's maximum landing weight (the sim's gross weight at touchdown)
    ldw, mlw = landing_weight_check(booking["aircraft"], (getattr(rec, "weights", None) or {}).get("landing"))
    if ldw and mlw and ldw > mlw * 1.005:          # half a percent of grace for how sims round weights
        over = ldw - mlw
        items.append((f"Overweight landing: {over:,.0f} lb over the {mlw:,.0f} lb MLW, inspection required", -20 if over > mlw * 0.05 else -10))

    # arrival airport
    last = rec.last
    dest = rec.dest
    d_dest = gc_distance_nm(last.lat, last.lon, dest["lat"], dest["lon"])
    arr_icao, status = dest["icao"], "Delivered"
    dd = getattr(rec, "declared_diversion", None)
    dd_ap = AIRPORTS.get(dd["icao"]) if dd else None
    if d_dest > 5 and dd_ap and gc_distance_nm(last.lat, last.lon, dd_ap["lat"], dd_ap["lon"]) <= 5:
        arr_icao, status = dd_ap["icao"], "Diverted"
        items.append((f"Diverted to {dd_ap['icao']} ({dd['reason'].lower()}), declared to dispatch at {zulu(dd['t'])}", -10))
    elif d_dest > 5:
        alt = rec.alternate
        if alt and gc_distance_nm(last.lat, last.lon, alt["lat"], alt["lon"]) <= 5:
            arr_icao, status = alt["icao"], "Diverted"
            items.append((f"Diverted to alternate {alt['icao']}", -20))
        else:
            arr_icao, status = "UNKNOWN", "Failed"
            items.append((f"Parked {d_dest:.0f} nm from {dest['icao']}", -40))

    target = ofp.get("est_block_min") or m["target_block_min"]
    excused = sum(d["minutes"] for d in (getattr(rec, "reported_delays", None) or []) if d["reason"] in EXCUSED_DELAYS)
    if status == "Delivered" and target:
        ratio = max(0.0, block_min - excused) / target
        if excused and block_min / target > (1.25 if m["priority"] in ("Critical", "High") else 1.35) and ratio <= (1.25 if m["priority"] in ("Critical", "High") else 1.35):
            items.append((f"Late, but {excused} min of delay reported to dispatch ({', '.join(sorted({EXCUSED_DELAYS[d['reason']] for d in rec.reported_delays}))})", 0))
        urgent = m["priority"] in ("Critical", "High")
        if urgent and ratio <= 1.10:
            items.append(("On-time delivery bonus", 5))
        elif ratio > (1.25 if urgent else 1.35):
            items.append((f"Late delivery: {block_min - target:+.0f} min against plan", -10 if urgent else -5))
            status = "Delivered late"

    score = max(0, min(100, 100 + sum(d for _, d in items)))
    if crashed:
        status, score = "Failed", 0
    grade = "A" if score >= 90 else "B" if score >= 80 else "C" if score >= 70 else "D" if score >= 60 else "F"
    points = 0 if status == "Failed" else round(m["reward"] * score / 100)
    p = {
        "mission_id": m["id"], "mission_title": m["title"], "category": m["category"],
        "flight_number": booking["flight_number"], "aircraft": booking["aircraft"],
        "aircraft_name": FLEET.get(booking["aircraft"], {}).get("name", booking["aircraft"]),
        "registration": booking.get("partner_reg") or ofp.get("registration", ""), "dep": rec.origin["icao"], "arr": arr_icao,
        "planned_arr": dest["icao"], "block_min": round(block_min, 1), "flight_min": round(flight_min, 1),
        "target_block_min": target, "distance_nm": round(rec.distance_nm), "fuel_used_lbs": round(fuel_used),
        "trip_burn_lbs": round(trip_burn) if trip_burn is not None else None,
        "planned_trip_lbs": ofp.get("trip_fuel_lbs"),
        # Cargo delivered is the mission consignment (capped by what the aircraft can carry);
        # any extra planned in SimBrief is recorded as loaded but not counted as delivered.
        "payload_lbs": min(ofp.get("payload_lbs") or m["payload_lbs"], m["payload_lbs"],
                           FLEET.get(booking["aircraft"], {}).get("max_payload_lbs", m["payload_lbs"])),
        "loaded_lbs": ofp.get("payload_lbs") or None,
        "mission_payload_lbs": m["payload_lbs"],
        "landing_weight_lbs": round(ldw) if ldw else None, "mlw_lbs": mlw,
        "landing_rate": rate, "landing_g": g, "bounces": rec.bounces, "max_alt": round(rec.max_alt),
        "score": score, "grade": grade, "status": status, "points": points, "breakdown": items,
        "oooi": rec.oooi, "demo": state["source_name"] == "Demo", "source": state["source_name"],
        "airframe": booking.get("airframe"),
        "flight_configuration": flight_configuration(rec),
    }
    if booking.get("freight_rate") is not None or booking.get("cargo_commercial"):
        # The release includes every physical pound, including transfers, and omits units left behind.
        p["payload_lbs"] = economics.manifested_payload_lbs(booking, p["payload_lbs"])
    try:   # 1.2 review cards: informational only, and they must never stop a PIREP
        p["time_checks"] = flight_timing.time_checks(o, ofp, AIRPORTS.get(rec.origin["icao"], {}).get("size"),
                                                     AIRPORTS.get(arr_icao, {}).get("size"))
        p["engine_review"] = flight_timing.engine_review(getattr(rec, "eng_starts", None), expected_engines(booking))
    except Exception as e:
        app.logger.exception("flight timing review: %s", e)
        p["time_checks"], p["engine_review"] = None, None
    if booking.get("heritage"):   # flown as the heritage type on a real modern tail: the logbook says both
        tt = booking["heritage"]["tail_type"]
        p["heritage"] = {"type": booking["aircraft"], "name": p["aircraft_name"], "tail_type": tt,
                         "tail_name": FLEET.get(tt, {}).get("name", tt), "tail": booking.get("airframe")}
        p["aircraft_name"] = f"{p['heritage']['tail_name']} (Heritage: {p['heritage']['name']})"
        if booking.get("airframe"):
            p["registration"] = booking["airframe"]
    try:   # volumetric loading, stage 1: weight and volume load factor, informational only
        p["load_factors"] = volume.load_factors(booking.get("dispatch"), FLEET.get(booking["aircraft"], {}))
    except Exception as e:
        app.logger.exception("load factors: %s", e)
        p["load_factors"] = None
    series = getattr(rec, "landing_series", None)
    if series and rec.landing:
        near = va.nearest_airport(rec.landing["lat"], rec.landing["lon"], within=4)
        tries = [x for x in [dest["icao"], (rec.alternate or {}).get("icao"), near] if x]
        p["landing_analysis"] = analysis.analyze_landing(series, getattr(rec, "landing_touchdown_t", o["on"]), rate, g, tries, RESOURCE_DATA, gc_distance_nm)
    tseries = getattr(rec, "takeoff_series", None)
    if tseries:
        orig = rec.origin["icao"]
        near_o = va.nearest_airport(tseries[0][5], tseries[0][6], within=4)
        tl = FLEET.get(booking["aircraft"], {}).get("tailstrike_pitch")
        p["takeoff_analysis"] = analysis.analyze_takeoff(tseries, o["off"], [x for x in [orig, near_o] if x], RESOURCE_DATA, tl)
    lw = getattr(rec, "landing_wx", None)
    if lw:
        la = p.get("landing_analysis") or {}
        comp = weather.components(lw.get("wind"), la.get("runway_heading"))
        la["wind"] = {"station": lw["station"], "raw": lw["raw"], "text": weather.wind_text(lw.get("wind")), "category": lw.get("category"),
                      **(comp or {})}
        p["landing_analysis"] = la
    ta = p.get("takeoff_analysis") or {}
    if ta.get("tail_strike"):
        p["breakdown"].append((f"Tail strike: {ta['max_pitch_ground']}° pitch on the ground (limit {ta['tail_limit']}°)", -25))
        p["score"] = max(0, min(100, 100 + sum(x[1] for x in p["breakdown"])))
        p["grade"] = "A" if p["score"] >= 90 else "B" if p["score"] >= 80 else "C" if p["score"] >= 70 else "D" if p["score"] >= 60 else "F"
    p["integrity"] = {"paused_air_min": round(getattr(rec, "paused_air_s", 0) / 60, 1), "accel_s": round(getattr(rec, "accel_s", 0)),
                      "max_rate": getattr(rec, "max_rate", 1.0)}
    p = va.enrich_pirep(p, booking, rec)
    m_ = booking["mission"]
    dist = gc_distance_nm(m_["origin"]["lat"], m_["origin"]["lon"], m_["destination"]["lat"], m_["destination"]["lon"])

    if booking.get("cargo_accounting_version") == cargo_revenue.VERSION:
        with closing(db()) as con:
            booking = prepare_cargo_commercial(con, dict(booking))
    if not booking.get("cargo_released_ids"):
        p["cargo_weights"] = cargo_manifest.load_weights(booking.get("dispatch"), booking.get("cargo_commercial"))
    p["economics"] = economics.flight_economics(p, booking_with_operating_terms(booking), FLEET, economic_rules(settings()), dist)
    m_ = booking["mission"]
    rank_ = va.career(va.current_pilot_id())["rank"]
    if p.get("demo"):
        p["pay"] = None
    elif m_.get("training") and m_.get("category") in ("Checkride", "Type checkride"):
        p["pay"] = va.flight_pay(p.get("block_min"), rank_, 0)
    elif m_.get("training"):
        p["pay"] = None
    elif m_.get("contract"):
        p["pay"] = va.contract_pay(p.get("block_min"), rank_, m_.get("contract_bonus"), m_.get("contract_rate_mult") or va.CONTRACT_RATE_MULT)
    else:
        p["pay"] = va.flight_pay(p.get("block_min"), rank_, economics.profit_share_basis(p["economics"]))
        if m_.get("ferry_bonus"):
            p["pay"]["ferry_bonus"] = m_["ferry_bonus"]
            p["pay"]["total"] += m_["ferry_bonus"]
    if p.get("pay"):
        va.add_skill(p["pay"], p)
    if m_.get("job"):
        p["job"] = {k: m_.get(k) for k in ("job_kind", "contract", "contract_bonus", "contract_rate_mult", "ferry_bonus", "job_type")}
        if m_.get("operator"):
            p["job"]["operator_name"] = m_["operator"]["name"]
    if m_.get("training"):
        p['economics'] = economics._result(0, {}, ['Company-funded training: no commercial revenue or profit share.'], 0)
        p['payload_lbs'] = 0
        if m_['training']['mode'] == 'dedicated':
            p['registration'] = 'TRAINING'
    p = apply_conflict_zones(p, booking, rec)
    try:
        try:   # what happened to sensitive freight on this flight (cold chain, live animals, fragile)
            d_ = booking.get("dispatch") or {}
            p["cargo_care"] = cargo_care.assess(d_.get("shipments") or [], rec, {"g": p.get("landing_g")},
                                                AIRPORTS.get(p.get("dep")) and {**AIRPORTS[p["dep"]], "icao": p["dep"]},
                                                AIRPORTS.get(p.get("arr")) and {**AIRPORTS[p["arr"]], "icao": p["arr"]},
                                                d_.get("block_min") or p.get("target_block_min"))
        except Exception as e:     # never let this block a PIREP
            app.logger.exception("cargo care: %s", e)
        p["debrief"] = debrief.build(p, booking, rec, FLEET)   # planned vs actual, customer and dispatcher comments, cargo results
    except Exception as e:  # the debrief explains the flight; it must never stop a PIREP
        print("debrief failed:", e)
        p["debrief"] = None
    return p


# ---------------------------------------------------------------- logbook repair
LANDING_PREFIXES = ("Landing ", "Hard landing", "Heavy landing", "Firm landing", "Smooth landing", "Butter landing")


def landing_items(rate):
    if rate < -1000:
        return [(f"Landing {rate} fpm: structural damage", -100)]
    if rate < -600:
        return [(f"Hard landing {rate} fpm: inspection required", -35)]
    if rate < -400:
        return [(f"Heavy landing {rate} fpm", -15)]
    if rate < -250:
        return [(f"Firm landing {rate} fpm", -5)]
    if rate >= -100:
        return [(f"Butter landing {rate} fpm", 0)]
    return [(f"Smooth landing {rate} fpm", 0)]


def repair_logbook():
    """Fixes PIREPs filed by version 1, which had two telemetry bugs:
    MSFS vertical speed was multiplied by 60 (inflating landing rates), and failed
    SimConnect reads came through as 0 and were flagged as position jumps.
    A read glitch shows up as a pair of identical jumps (away and back); a real
    slew does not come back, so only paired jumps are removed."""
    import re
    with db() as con:
        rows = con.execute(f"""SELECT p.id,p.mission_id,p.source,p.landing_rate,p.status,p.detail,{pirep_telemetry.COLUMNS}
            FROM pireps p {pirep_telemetry.JOIN}
            WHERE CASE WHEN json_valid(p.detail) THEN COALESCE(json_extract(p.detail,'$.v'),1)<2 ELSE 1 END""").fetchall()
        for row in rows:
            try:
                d = pirep_telemetry.full_detail(row)
            except (TypeError, ValueError):
                continue  # no usable detail: nothing to repair, and never stop the website starting
            if not isinstance(d, dict) or not d:
                continue
            version = d.get("v", 1)
            if not isinstance(version, (int, float)) or not version < 2:
                continue
            breakdown, events = d.get("breakdown", []), d.get("events", [])
            if not isinstance(breakdown, list) or not isinstance(events, list):
                continue
            if any(not isinstance(item, (list, tuple)) or len(item) < 2 or not isinstance(item[0], str)
                   or not isinstance(item[1], (int, float)) for item in breakdown):
                continue
            if any(not isinstance(event, dict) for event in events):
                continue
            items = [list(item) for item in breakdown]
            notes = []
            rate = row["landing_rate"]
            if row["source"] == "MSFS" and rate is not None:
                rate = round(rate / 60)
                items = [x for x in items if not x[0].startswith(LANDING_PREFIXES)] + [list(x) for x in landing_items(rate)]
                if d.get("landing"):
                    d["landing"]["rate_fpm"] = rate
                notes.append("landing rate corrected")
            jumps = sorted([e for e in events if e.get("kind") == "slew" and "POSITION JUMP" in e.get("text", "")], key=lambda e: e["t"])
            dist = lambda e: float(re.findall(r"([\d.]+)NM", e["text"])[0])
            removed, i = 0, 0
            while i < len(jumps) - 1:
                a, b = jumps[i], jumps[i + 1]
                if b["t"] - a["t"] <= 10 and abs(dist(a) - dist(b)) <= max(2.0, dist(a) * 0.01):
                    a["penalty"] = b["penalty"] = 0
                    removed += 2
                    i += 2
                else:
                    i += 1
            for _ in range(removed):
                for x in items:
                    if x[0].startswith("Position Jump"):
                        items.remove(x)
                        break
            if removed:
                notes.append(f"{removed} false position-jump flags removed")
            status = "Delivered"
            labels = " ".join(x[0] for x in items)
            if "Late delivery" in labels:
                status = "Delivered late"
            if "Diverted to alternate" in labels:
                status = "Diverted"
            if any(x[0].startswith("Parked ") for x in items):
                status = "Failed"
            score = max(0, min(100, 100 + sum(x[1] for x in items)))
            if any("structural damage" in x[0] for x in items):
                status, score = "Failed", 0
            if notes:
                items.append([f"Corrected by ACARS update: {', '.join(notes)}", 0])
            grade = "A" if score >= 90 else "B" if score >= 80 else "C" if score >= 70 else "D" if score >= 60 else "F"
            reward = (MISSIONS.get(row["mission_id"]) or va.live_mission(row["mission_id"], True) or ROUTES.get(row["mission_id"]) or va.programme_snapshot().legs.get(row["mission_id"]) or {}).get("reward", 0)
            points = 0 if status == "Failed" else round(reward * score / 100)
            d["breakdown"], d["v"] = items, 2
            separated = row["version"] is not None
            telemetry = pirep_telemetry.split_filing(d) if separated else None
            changed = con.execute("""UPDATE pireps SET landing_rate=?,score=?,grade=?,status=?,points=?,detail=?
                WHERE id=? AND detail IS ? AND EXISTS(SELECT 1 FROM pirep_telemetry WHERE pirep_id=pireps.id)=?""",
                (rate, score, grade, status, points, json.dumps(d), row["id"], row["detail"], separated))
            if changed.rowcount and separated:
                con.execute("DELETE FROM pirep_telemetry WHERE pirep_id=?", (row["id"],))
                pirep_telemetry.store(con, row["id"], telemetry)


# ---------------------------------------------------------------- network and charters
STATION_CITY = {}
for _r in ROUTES.values():
    for _a in (_r["origin"], _r["destination"]):
        STATION_CITY[_a["icao"]] = _a["city"]


def airport_obj(icao):
    a = AIRPORTS.get((icao or "").strip().upper())
    if not a:
        return None
    return {"icao": a["icao"], "name": a["name"], "city": STATION_CITY.get(a["icao"], a["city"]), "country": a["country"], "lat": a["lat"],
            "lon": a["lon"], "rwy_ft": a["rwy_ft"], "elev_ft": a["elev_ft"]}


conflict_zones.configure(db, airport_obj)

_DAILY_OFFERS = OrderedDict()
_DAILY_OFFERS_LOCK = threading.Lock()
_PERSISTENT_CARGO_CONTEXT = (None, None, None)


def scheduled_fleet_revision():
    fields = ("retired", "range_nm", "min_rwy_ft", "max_payload_lbs", "cargo_volume_ft3", "mtow_lbs", "usable_fuel_lbs",
              "cruise_ktas", "fuel_burn_pph")
    return cargo_demand.revision({code: ([economics.legacy_cost_basis(ac).get(key) for key in fields], dispatch.LIMITS.get(code))
                                  for code, ac in FLEET.items()})


def scheduled_context(rules):
    if cargo_orders.enabled(rules):
        return _PERSISTENT_CARGO_CONTEXT
    policy = cargo_demand.load_policy() if cargo_demand.enabled(rules) else None
    return (cargo_demand.operating_day(), policy, scheduled_fleet_revision()) if policy else None


def bootstrap_cargo_stamp(pid):
    demand = None
    if pid:
        context = scheduled_context(settings())
        g.scheduled_demand = context
        if context:
            demand = cargo_orders.SETTING if context is _PERSISTENT_CARGO_CONTEXT else (context[0], context[1].revision, context[2])
    mode_stamp = None
    if pid:
        with db() as con:
            mode_stamp = (*dated.mode(con).values(), schedules.model_policy(con)["default_scheduling_model"])
    return demand, va.programme_snapshot().signature, mode_stamp


def scheduled_offer(route, context):
    if context is _PERSISTENT_CARGO_CONTEXT:
        return cargo_orders.empty_offer(route) if cargo_orders.scheduled(route) else route
    if not context:
        return route
    day, policy, fleet_revision = context
    key = (cargo_demand.revision(route), day, policy.revision, fleet_revision)
    with _DAILY_OFFERS_LOCK:
        if key in _DAILY_OFFERS:
            _DAILY_OFFERS.move_to_end(key)
            return _DAILY_OFFERS[key]
        offer = cargo_demand.scheduled_offer(route, policy, day, FLEET, AIRPORTS, scheduled_payload_limit)
        _DAILY_OFFERS[key] = offer
        if len(_DAILY_OFFERS) > 4096:
            _DAILY_OFFERS.popitem(last=False)
    return offer


def scheduled_plan_signer():
    return URLSafeTimedSerializer(app.secret_key, salt="pac-scheduled-cargo-plan-v1")


def pinned_scheduled_offer(route, token, rules):
    if cargo_orders.enabled(rules) and cargo_orders.scheduled(route):
        return cargo_orders.empty_offer(route)
    try:
        claim = scheduled_plan_signer().loads(token, max_age=cargo_demand.PLAN_MAX_AGE)
    except (BadData, TypeError):
        raise ValueError("This scheduled cargo plan expired or could not be verified. Reopen the route and review its current cargo.") from None
    if (claim["pilot"] != va.current_pilot_id() or claim["route"] != cargo_demand.revision(route)
            or claim["fleet"] != scheduled_fleet_revision() or not volume.enabled(rules)):
        raise ValueError("This scheduled cargo plan no longer matches the route or fleet rules. Reopen the route and review its current cargo.")
    return dict(route, **claim["offer"])


@app.post("/api/plan/scheduled-demand")
def start_scheduled_plan():
    body = request.json or {}
    identity = body.get("mission_id")
    booked = load_booking()
    if isinstance(identity, str) and identity.startswith(schedule_basic.PREFIX):
        route = booked["mission"] if booked and booked["mission"]["id"] == identity else basic_source(identity)
    else:
        route = ROUTES.get(identity)
    if not route:
        return jsonify({"error": "Choose a scheduled route."}), 400
    if not booked or booked["mission"]["id"] != route["id"]:
        try:
            with db() as con:
                dated.require_mode(con, route, route)
        except ValueError as exc:
            return jsonify(error=str(exc)), 409
    rules = settings()
    if booked and booked["mission"]["id"] == route["id"]:
        return jsonify(mission=booked["mission"], demand_plan=None, updated=False)
    token = None if cargo_orders.enabled(rules) else body.get("demand_plan")
    if token is not None:
        try:
            offer = pinned_scheduled_offer(route, token, rules)
        except ValueError as error:
            return jsonify({"error": str(error)}), 409
    else:
        context = scheduled_context(rules)
        offer = basic_daily_offer(route, context) if route.get("soc_basic") else scheduled_offer(route, context)
        if offer.get("scheduled_demand"):
            fields = {key: offer[key] for key in ("payload_lbs", "cargo_density", "briefing", "scheduled_demand")}
            token = scheduled_plan_signer().dumps({"pilot": va.current_pilot_id(), "route": cargo_demand.revision(route),
                                                    "fleet": context[2], "offer": fields})
    offer_id = (offer.get("scheduled_demand") or {}).get("id")
    response = jsonify({"mission": volume.with_mission_load_estimate(offer, rules), "demand_plan": token,
                        "updated": bool(body.get("offer_id") and body["offer_id"] != offer_id)})
    response.headers["Cache-Control"] = "private, no-store"
    return response


def resolve_mission(body):
    booked = load_booking()
    if booked and legacy_partner.offer(booked["mission"]) and body.get("mission_id") == booked["mission"]["id"]:
        return booked["mission"]
    if booked and booked['mission'].get('training') and body.get('mission_id') == booked['mission']['id']:
        return booked['mission']
    if body.get('training') is not None:
        return va.training.resolve(va, body['training'])
    if body.get("charter"):
        return build_charter(body["charter"])[0]
    if str(body.get("mission_id", "")).startswith("T2"):   # a trip-pairing leg (T2611-001-1)
        with db() as con_:
            m_ = trips.leg(con_, body["mission_id"], va.current_pilot_id())
        if m_:
            return m_
    mid = body.get("mission_id")
    if isinstance(mid, str) and mid.startswith(rotations.PREFIX):
        if booked and booked["mission"]["id"] == mid:
            return booked["mission"]
        with closing(db()) as con:
            return rotation_mission(con, mid, time.time(), va.current_pilot_id())
    if isinstance(mid, str) and mid.startswith(schedule_basic.PREFIX):
        if booked and booked["mission"]["id"] == mid:
            return booked["mission"]
        mission = basic_source(mid)
        if not mission:
            raise ValueError("This Basic service changed or is no longer available.")
        rules = settings()
        if body.get("demand_plan") is not None:
            return pinned_scheduled_offer(mission, body["demand_plan"], rules)
        return basic_daily_offer(mission, scheduled_context(rules))
    if isinstance(mid, str) and mid.startswith(dated.PREFIX):
        if booked and booked["mission"]["id"] == mid:
            return booked["mission"]
        with db() as con:
            if dated.mode(con)["mode"] != "soc":
                raise ValueError("Dated scheduled booking is unavailable in legacy mode.")
            now, config = time.time(), dated.policy(settings())
            row = dated.find(con, mid[len(dated.PREFIX):], now, config)
            if not row:
                upcoming = dated.find(con, mid[len(dated.PREFIX):], now, config, bookable=False)
                if upcoming and upcoming["dep"] > config.booking_limit(now):
                    raise ValueError(f"Reservations open {config.advance_hours} hours before scheduled departure.")
        if not row or not (mission := dated_mission(row, schedule_fleet())):
            raise ValueError("This dated sector changed or is no longer available.")
        return mission
    route = ROUTES.get(mid)
    token = body.get("demand_plan")
    if token is not None and not route:
        raise ValueError("This scheduled cargo plan does not match the selected mission.")
    m = va.live_mission(mid) or MISSIONS.get(mid)
    if not m and route:
        if booked and booked["mission"]["id"] == mid:
            return booked["mission"]
        with db() as con:
            dated.require_mode(con, route, route)
        rules = settings()
        return pinned_scheduled_offer(route, token, rules) if token is not None else scheduled_offer(route, scheduled_context(rules))
    if not m and mid:
        if booked and booked["mission"]["id"] == mid and (booked["mission"].get("tour") or booked["mission"].get("rotation")):
            return booked["mission"]
        m = va.programme_snapshot().legs.get(mid)
    if not m and str(body.get("mission_id", "")).startswith("TR-"):  # a type-rating checkride
        m = va.checkride_mission(va.current_pilot_id(), body.get("mission_id"))
    if not m and body.get("mission_id"):
        m, _st = va.urgent_by_id(body.get("mission_id"))
    if not m and body.get("mission_id"):
        m, _st = va.job_by_id(body.get("mission_id"))
        if m and legacy_partner.offer(m):
            if booked and booked["mission"]["id"] == mid:
                return booked["mission"]
            raise ValueError(legacy_partner.RETIRED)
    if not m:
        raise ValueError("Choose a mission, a scheduled route or build a charter first.")
    return m


_DISCOVERY_DEMAND_UNSET = object()


@lru_cache(maxsize=6)
def _scheduled_connectivity(mode_stamp, epoch, day, fleet_stamp):
    with closing(db()) as con:
        routes = schedule_basic.connectivity(con, day, ROUTES, FLEET, AIRPORTS, gc_distance_nm)
        at = int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())
        return rotations.projection(con, routes, at, FLEET, AIRPORTS, gc_distance_nm, rotation_equipment(FLEET))


def scheduled_connectivity(con=None):
    if con is None:
        with closing(db()) as database:
            return scheduled_connectivity(database)
    current = dated.mode(con)
    if current["mode"] == "legacy":
        return list(ROUTES.values())
    return _scheduled_connectivity(current["changed_at"], schedules.generation(con)[0],
                                   schedules.today(time.time()).isoformat(), scheduled_fleet_revision())


def basic_mission(row, fleet, *, resolve_equipment=True, estimate=None):
    terms = row["terms"]
    mode = schedule_calendar.assignment_policy(terms, migrated=row.get("legacy_migrated", False))
    mission = schedule_basic.mission(row, fleet, AIRPORTS, gc_distance_nm, allow_undesignated=mode == "flexible")
    if not mission:
        return None
    mission = scheduled_aircraft.with_equipment_rules(mission, terms["legs"][0], ROUTES, mode,
        separate_divisions=mode == "restricted" and not terms.get("aircraft_assignment"))
    return with_scheduled_equipment(mission, fleet, estimate) if resolve_equipment else mission


def with_scheduled_equipment(mission, fleet, estimate=None):
    context = globals()
    types = scheduled_aircraft.eligible_types(mission, fleet, context, estimate or scheduled_aircraft.estimator(context, fleet))
    return dict(mission, aircraft=types) if types else None


def basic_daily_offer(mission, demand):
    if demand is _PERSISTENT_CARGO_CONTEXT:
        return scheduled_offer(mission, demand)
    source = mission["soc_basic"]["legacy_route"]
    if not demand or not source:
        return mission
    # Preserve the established lane policy and daily consignment identity.
    return dict(scheduled_offer(dict(mission, id=source), demand), id=mission["id"])


def basic_source(identity):
    with closing(db()) as con:
        row = schedule_basic.find(con, identity, time.time())
    return basic_mission(row, schedule_fleet()) if row else None


def basic_network(con, now, fleet, types, location, ready, restricted, query, search_airports):
    args = request.args
    destinations = dated.discovery_destinations(args)
    legacy_cargo_filter = args.get("cargo_required") == "1" and not cargo_orders.enabled(settings())
    rows = []
    lengths = {"short": (0, 120), "medium": (120, 301), "long": (301, 1441),
               "under-2h": (0, 120), "2-4h": (120, 240), "4-7h": (240, 420),
               "7-10h": (420, 600), "10h-plus": (600, 1441)}
    limits = lengths.get(args.get("length"), (0, 1441))
    estimate = scheduled_aircraft.estimator(globals(), fleet)
    for row in schedule_basic.active(con, schedules.today(now).isoformat()):
        leg, terms = row["terms"]["legs"][0], row["terms"]
        origin, destination = leg["origin"], leg["destination"]
        number = f"{terms['namespace']}{terms['numbers']['basic']}"
        if (ready and location != origin
                or destinations and destination not in destinations
                or any(origin.startswith(p) or destination.startswith(p) for p in restricted)
                or not limits[0] <= leg["block"] < limits[1]
                or legacy_cargo_filter and not row["release"].get("legacy", {}).get("payload_lbs")
                or args.get("number") and args["number"].upper() != number
                or any(args.get(key) and args[key].upper() != value for key, value in
                       (("origin", origin), ("destination", destination), ("station", origin)))
                or query and origin not in search_airports and destination not in search_airports
                and not any(query in value.casefold() for value in (number, origin, destination, terms["name"]))):
            continue
        mission = basic_mission(row, fleet, estimate=estimate)
        if mission and types.intersection(mission["aircraft"]):
            rows.append(mission)
    return rows


def dated_mission(row, fleet, *, demand_context=_DISCOVERY_DEMAND_UNSET, resolve_equipment=True, estimate=None):
    mode = schedule_calendar.assignment_policy({"contract_id": row["contract_id"],
                                                "aircraft_assignment": row["aircraft_assignment"]})
    separate = mode == "restricted" and (not row["aircraft_assignment"] or bool(row["contract_id"]))
    types = dated.active_types(row, fleet) if separate else json.loads(row["types"])
    if not types and mode == "restricted":
        return None
    leg = json.loads(row["leg_terms"])
    source = ROUTES.get(leg["route"])
    origin, destination = airport_obj(row["origin"]), airport_obj(row["destination"])
    if not origin or not destination:
        return None
    distance = round(gc_distance_nm(origin["lat"], origin["lon"], destination["lat"], destination["lon"]))
    baseline = max(0, (source or {}).get("payload_lbs", 0))
    sector = dated.snapshot(row, leg, baseline)
    fields = ("cargo", "briefing", "payload_lbs", "region", "reward", "priority", "cargo_density")
    market = {k: source[k] for k in fields if k in source} if source and dated.ordinary_route(source) else {}
    market.update(id=leg["route"] or sector["number"], category="Scheduled", aircraft=types,
                  distance_nm=distance, origin=origin, destination=destination)
    if source and market.get("payload_lbs"):
        context = scheduled_context(settings()) if demand_context is _DISCOVERY_DEMAND_UNSET else demand_context
        # The published departure day owns the offer, even when booked in advance.
        if context and context is not _PERSISTENT_CARGO_CONTEXT:
            market = scheduled_offer(market, (schedules.today(row["dep"]).isoformat(), *context[1:]))
    mission = dict(cargo="General cargo", payload_lbs=0, region="", reward=0, priority="Standard",
                   briefing="Review the release and any eligible transfer cargo.")
    mission.update(market, id=dated.PREFIX+sector["id"], title=row["title"], types_only=True,
                   soc=sector, target_block_min=(row["arr"]-row["dep"])//60)
    mission = scheduled_aircraft.with_equipment_rules(mission, leg, ROUTES, mode, advanced=True,
                                                      separate_divisions=separate)
    if (demand_context is _PERSISTENT_CARGO_CONTEXT or
            demand_context is _DISCOVERY_DEMAND_UNSET and cargo_orders.enabled(settings())):
        mission = scheduled_offer(mission, _PERSISTENT_CARGO_CONTEXT)
    return with_scheduled_equipment(mission, fleet, estimate) if resolve_equipment else mission


def dated_equipment_resolver(fleet):
    estimate = scheduled_aircraft.estimator(globals(), fleet)

    @lru_cache(maxsize=2048)
    def resolve(published, leg_terms, assignment, contract):
        leg = json.loads(leg_terms)
        mission = {"aircraft": json.loads(published),
                   "origin": {"icao": leg["origin"]}, "destination": {"icao": leg["destination"]}}
        mode = schedule_calendar.assignment_policy({"aircraft_assignment": assignment, "contract_id": contract})
        mission = scheduled_aircraft.with_equipment_rules(mission, leg, ROUTES, mode, advanced=True,
            separate_divisions=mode == "restricted" and (not assignment or bool(contract)))
        return json.dumps(scheduled_aircraft.eligible_types(mission, fleet, globals(), estimate))

    return resolve



def rotation_equipment(fleet):
    estimate = scheduled_aircraft.estimator(globals(), fleet)
    advanced = dated_equipment_resolver(fleet)

    @lru_cache(maxsize=2048)
    def types(service, rev, index, terms_json, release_json):
        terms, release = json.loads(terms_json), json.loads(release_json)
        if schedule_calendar.model(terms) == "basic":
            row = dict(service=service, rev=rev, terms=terms, release=release,
                       legacy_migrated=bool(release.get("legacy")))
            return tuple((basic_mission(row, fleet, estimate=estimate) or {}).get("aircraft", ()))
        return tuple(json.loads(advanced(json.dumps(release["eligible"][index-1]), json.dumps(terms["legs"][index-1]),
                                         terms.get("aircraft_assignment"), terms.get("contract_id"))))

    stop_policy = settings()["technical_stop_policy"]["airports"]

    def resolve(con, revision, index, stop):
        airport = revision["terms"]["legs"][index-1]["destination"]
        if stop == "technical" and stop_policy.get(airport) == "prohibited":
            return (), f"{airport} is prohibited by the technical stop policy."
        return types(revision["service"], revision["rev"], index, schedules.encode(revision["terms"]),
                     schedules.encode(revision["release"])), None
    return resolve


def rotation_mission(con, identity, now, pilot, *, resolve_equipment=True, fleet=None):
    try:
        opportunity, index = identity[len(rotations.PREFIX):].rsplit(":", 1)
        index = int(index)
    except ValueError:
        raise ValueError("Choose a valid rotation sector.") from None
    fleet = schedule_fleet() if fleet is None else fleet
    config = dated.policy(settings())
    plan = rotations.read_opportunity(con, opportunity, fleet, rotation_equipment(fleet))
    step, sector = rotations.next_sector(con, plan, now, config, pilot=pilot)
    if step != index:
        raise ValueError("Only the next sector of this rotation can be booked.")
    source = rotations.sector_current(con, sector)
    if source:
        mission = dated_mission(source, fleet, demand_context=None, resolve_equipment=resolve_equipment)
    else:
        row = next(schedule_basic.active(con, sector["service_day"], sector["service"]), None)
        mission = basic_mission(row, fleet, resolve_equipment=resolve_equipment) if row else None
        if mission and sector["dep"] is not None:
            leg = row["terms"]["legs"][0]
            snapshot = dict(sector, id=sector["id"], leg_count=1, dep_local=None, arr_local=None,
                            customer=row["terms"]["customer"], contract_id=None)
            mission["soc"] = dated.snapshot(snapshot, leg, mission["soc_basic"]["baseline_payload"])
    if not mission:
        raise ValueError("This rotation sector has no eligible aircraft.")
    current = rotations.instance(con, opportunity)
    asset = current["asset"] if current else plan["asset"]
    reg = con.execute("SELECT reg FROM airframes WHERE asset_id=?", (asset,)).fetchone() if asset else None
    if sector["dep"] is not None:
        mission["soc"].update(id=identity[len(rotations.PREFIX):], source_id=sector["id"] if source else None)
    return apply_rotation_terms(mission, identity, plan, index, asset, reg["reg"] if reg else None,
                                [code for code in plan["aircraft"] if not current or code == current["aircraft"]])


def apply_rotation_terms(mission, identity, plan, index, asset, registration, aircraft):
    sector = plan["sectors"][index]
    opportunity = plan["id"]
    traffic = dict(id=opportunity, index=index, version=plan["version"], stop=sector["stop"], count=len(plan["sectors"]),
                   technical_origin=sector["technical_origin"], unload=sector["unload"],
                   itinerary_origin=sector["itinerary_origin"], load_sector=sector.get("load_sector", index), asset=asset, registration=registration)
    mission.update(id=identity, title=plan["name"], soc_rotation=traffic, direct_cargo=True,
                   fixed_airframe=traffic["registration"],
                   aircraft=aircraft)
    if sector["stop"] == "technical":
        following = []
        traffic["technical_stops"] = [sector["destination"]]
        for row in plan["sectors"][index+1:]:
            origin, dest = AIRPORTS[row["origin"]], AIRPORTS[row["destination"]]
            following.append(dict(origin=origin, destination=dest, target_block_min=row["block"],
                                  ground_before_min=row["ground"] or row["turn"],
                                  distance_nm=_airport_nm(row["origin"], row["destination"])))
            if row["stop"] == "commercial":
                break
            traffic["technical_stops"].append(row["destination"])
        mission["rotation_payload_sectors"] = following
    if cargo_orders.enabled(settings()):
        return cargo_orders.empty_offer(mission)
    return dict(mission, payload_lbs=0) if traffic["technical_origin"] or traffic["stop"] == "technical" else mission


@app.get("/api/scheduled-network/rotations")
def pilot_rotations():
    if not auth.current():
        return jsonify(error="Sign in to view operational rotations."), 401
    pilot = va.current_pilot_id()
    now = time.time()
    day = schedules.today(now)
    fleet = schedule_fleet()
    with closing(db()) as con:
        plans = {p["id"]: p for p in rotations.opportunities(con, day, day+6*schedule_calendar.DAY,
                                                               fleet, rotation_equipment(fleet))}
        for row in con.execute("SELECT id FROM soc_rotation_instance WHERE rotation IS NOT NULL AND status IN ('active','review')"):
            try:
                plans[row["id"]] = rotations.read_opportunity(con, row["id"], fleet, rotation_equipment(fleet))
            except ValueError:
                continue
        visible = []
        for plan in plans.values():
            current = rotations.instance(con, plan["id"])
            if current and current["pilot"] not in (None, pilot):
                continue
            item = {k: plan[k] for k in ("id", "name", "routing", "mode", "service_day", "instance_status")}
            try:
                step, row = rotations.next_sector(con, plan, now, dated.policy(settings()), pilot=pilot)
                if row["origin"] != va.pilot_location(pilot, con) and settings().get("enforce_pilot_location", True):
                    continue
                item["flight"] = rotation_mission(con, f"{rotations.PREFIX}{plan['id']}:{step}", now, pilot, fleet=fleet)
            except ValueError as exc:
                item["reason"] = str(exc)
            if current:
                item["can_release"] = current["status"] == "active" and rotations.pilot_holds(con, current, pilot)
                item["sectors"] = [dict(row) for row in con.execute("""SELECT sector,status,payload FROM soc_rotation_execution
                      WHERE instance=? ORDER BY sector""", (plan["id"],))]
            visible.append(item)
    return jsonify(rotations=visible)


@app.get("/api/scheduled-network/rotations/sector/<identity>")
def pilot_rotation_sector(identity):
    if not auth.current():
        return jsonify(error="Sign in to view operational rotations."), 401
    try:
        with closing(db()) as con:
            mission = rotation_mission(con, rotations.PREFIX + identity, time.time(), va.current_pilot_id())
    except ValueError as exc:
        return jsonify(error=str(exc)), 409
    return jsonify(mission)


@app.post("/api/scheduled-network/rotations/release")
def release_rotation():
    if not auth.current() or not auth.same_origin_browser_request(app):
        return jsonify(error="Reload the Schedule Network before releasing a rotation."), 403
    identity = (request.json or {}).get("id")
    if not isinstance(identity, str):
        return jsonify(error="Choose an active rotation."), 400
    pilot = va.current_pilot_id()
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        row = rotations.instance(con, identity)
        if not row or row["status"] != "active" or not rotations.pilot_holds(con, row, pilot):
            return jsonify(error="You do not hold this rotation."), 409
        if con.execute("SELECT 1 FROM soc_rotation_execution WHERE instance=? AND status='booked'", (identity,)).fetchone():
            return jsonify(error="Release the sector booking first."), 409
        rotations.interrupt(con, identity, time.time())
    return jsonify(ok=True)


def dated_pilot_types(pid, rules, fleet, con=None, *, include_basic=False):
    import shop
    ratings = va.type_ratings(pid, con)
    car = va.career(pid, con, ratings=ratings)
    fleet_pass = car["rank_index"] > 0 and bool(shop.fleet_pass(pid, con))
    rated = set(ratings) if rules.get("require_type_ratings") else set()
    direct = set(va.rated_types(pid, ratings=ratings)) if rules.get("enforce_ranks") else set()
    return {code for code, info in fleet.items() if not info.get("retired") and
            (include_basic or schedule_calendar.division_group(info.get("division")) in dated.DIVISIONS)
            and (not rules.get("require_type_ratings") or fleet_pass or va.rating_family(code) in rated)
            and (not rules.get("enforce_ranks") or ((car["rank_index"] > 0 or code in direct)
                 and (code in car["unlocked"] or fleet_pass)))}


@app.get("/api/scheduled-network")
def scheduled_network():
    pid = va.current_pilot_id()
    fleet, rules = schedule_fleet(), settings()
    now, config = time.time(), dated.policy(rules)
    # A pilot can browse published flights while working toward their qualifications.
    types = {code for code, info in fleet.items() if not info.get("retired")}
    advanced_types = {code for code in types if schedule_calendar.division_group(fleet[code].get("division")) in dated.DIVISIONS}
    if requested := request.args.get("aircraft"):
        types.intersection_update({requested})
    if division := request.args.get("division"):
        types = {code for code in types if fleet[code]["division"] == division}
    if sim := request.args.get("sim"):
        types = {code for code in types if sim in (fleet[code].get("sim") or "MSFS")}
    ready = request.args.get("ready") == "1"
    at_departure = ready or request.args.get("available") == "1"
    try:
        period = dated.discovery_dates(request.args, now)
        limit = schedule_calendar.bounded(request.args.get("limit", dated.PAGE_SIZE), 1, dated.PAGE_SIZE, "Flights per page")
        after = request.args.get("after", "")
        flexible_cursor = after.startswith("basic:")
        offset = schedule_calendar.bounded(after[6:], 0, 100000, "Basic catalogue offset") if flexible_cursor else 0
        query = schedule_calendar.text(request.args.get("q", ""), 100, "Flight search").casefold()
        search_airports, search_routes = schedule_search_keys(query) if query else ((), ())
        ranks = json.loads(schedule_calendar.text(request.args.get("account_ranks", "{}"), 2400, "Account destinations"))
        if not isinstance(ranks, dict) or any(not re.fullmatch(r"[A-Z0-9]{4}", key) or type(rank) is not int or not 0 <= rank <= 2
                                               for key,rank in ranks.items()):
            raise ValueError("Invalid account destinations.")
        restricted = ()
        cargo_routes = [key for key,route in ROUTES.items() if dated.ordinary_route(route) and route.get("payload_lbs",0)>0
                       ] if request.args.get("cargo_required")=="1" and not cargo_orders.enabled(rules) else None
        with closing(db()) as con:
            con.execute("BEGIN")
            if dated.mode(con)["mode"] != "soc":
                return jsonify(mode="legacy", flights=[], next=None)
            eligible = dated_pilot_types(pid, rules, fleet, con, include_basic=True)
            if ready or request.args.get("qualified") == "1":
                types.intersection_update(eligible)
            held = con.execute("SELECT 1 FROM bookings WHERE pilot_id=?", (pid,)).fetchone() is not None
            location = va.pilot_location(pid, con)
            if request.args.get("length") == "none" or ready and (held or not location):
                types.clear()
            model = request.args.get("scheduling_model", "")
            if model not in ("", "basic", "advanced"):
                raise ValueError("Choose All, Basic or Advanced scheduling.")
            rows, cursor, total = ([], None, 0) if model == "basic" or flexible_cursor else dated.browse(
                con, request.args, now, types & advanced_types, at_departure=at_departure, ready_origin=location if ready else None,
                fleet=fleet, qualified=eligible, station=location, search_airports=search_airports,
                search_routes=search_routes, account_ranks=ranks, restricted=restricted, cargo_routes=cargo_routes,
                rewards={key:route.get("reward",0) for key,route in ROUTES.items() if dated.ordinary_route(route)}
                        if request.args.get("sort") == "points" else None, config=config,
                type_resolver=dated_equipment_resolver(fleet))
            flexible = basic_network(con, now, fleet, types, location, ready, restricted, query, search_airports
                                     ) if model != "advanced" and request.args.get("operational") != "1" else []
            resolver = rotation_equipment(fleet)
            held_in_rotation = {row["id"] for row in rows if rotations.covering(
                con, row["service"], row["leg"], row["service_day"], fleet, resolver)}
            basic_in_rotation = {mission["id"] for mission in flexible if rotations.covering(
                con, mission["soc_basic"]["service"], 1, schedules.today(now).isoformat(), fleet, resolver)}
            next_change = None
            if request.args.get("operational") == "1":
                early = (config.advance_hours if config.early_hours is None else config.early_hours) * 3600
                cutover = (int(now)//schedule_calendar.DAY_SECONDS+1)*schedule_calendar.DAY_SECONDS
                next_departure = con.execute("""SELECT dep FROM soc_sector WHERE dep>=? AND dep>? AND state='planned'
                      ORDER BY dep LIMIT 1""", (cutover,now+early)).fetchone()
                if next_departure:
                    next_change = next_departure["dep"] - early
            frames = {(r["location"], r["type"]): r["ready"] for r in con.execute(f"""SELECT f.location,f.type,
                MIN(COALESCE((SELECT MAX(t.ready_at) FROM aircraft_turnarounds t WHERE t.asset_id=f.asset_id),0)) AS ready
                FROM airframes f WHERE {dated.ORDINARY_AVAILABLE_TAIL} GROUP BY f.location,f.type""", (now,))
                } if rows or flexible else {}
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    flights = []
    day = schedules.today(now)
    demand_context = scheduled_context(rules) if rows else None
    estimate = scheduled_aircraft.estimator(globals(), fleet)
    for row in rows:
        mission = dated_mission(row, fleet, demand_context=demand_context, estimate=estimate)
        if not mission:
            continue
        origin = row["origin"]
        available = [code for code in mission["aircraft"] if frames.get((origin, code), math.inf) <= max(now, row["dep"])]
        if not any(code in types and (not at_departure or code in available) for code in mission["aircraft"]):
            continue
        qualified = [code for code in mission["aircraft"] if code in eligible]
        if conflict_zones.enabled(rules):
            impact = flight_zone(mission, at=row["dep"], end_at=row["arr"])
            if impact and ready and impact.get("restricted_airport"):
                continue
            if impact:
                mission["conflict"] = impact
        mission["qualified_aircraft"] = qualified
        mission["available_aircraft"] = available
        mission["discovery_order"] = [row["sort_rank"], row["sort_key"], row["dep"], row["id"]]
        mission["overdue"] = row["dep"] < now
        mission["departure_window"] = dated.window_status(row["dep"], row["effective_expiry"], config, now)
        mission["booking_opens"] = row["dep"] - config.advance_hours * 3600
        mission["rotation_only"] = row["id"] in held_in_rotation
        mission["bookable"] = (not mission["rotation_only"] and row["dep"] <= config.booking_limit(now) and not held
                               and (not rules.get("enforce_pilot_location", True) or location == origin)
                               and any(code in types and code in available for code in qualified))
        flights.append(volume.with_mission_load_estimate(mission, rules))
    offers = []
    for mission in flexible:
        origin = mission["origin"]["icao"]
        available = [code for code in mission["aircraft"] if frames.get((origin, code), math.inf) <= now]
        if at_departure and not types.intersection(available):
            continue
        qualified = [code for code in mission["aircraft"] if code in eligible]
        mission["rotation_only"] = mission["id"] in basic_in_rotation
        mission.update(qualified_aircraft=qualified, available_aircraft=available,
                       bookable=not mission["rotation_only"] and not held and (not rules.get("enforce_pilot_location", True) or location == origin)
                       and bool(types.intersection(available, qualified)))
        offers.append(mission)
    sorts = {"origin": lambda m: m["origin"]["icao"], "destination": lambda m: m["destination"]["icao"],
             "short": lambda m: m["target_block_min"], "long": lambda m: -m["target_block_min"],
             "points": lambda m: -m["reward"]}
    sort = sorts.get(request.args.get("sort"), lambda m: 0)
    offers.sort(key=lambda m: (sort(m), dated.flight_order(m["soc_basic"]["number"]), m["id"]))
    total = (total or 0) + len(offers)
    if not cursor:
        stop = offset + max(0, limit - len(flights))
        page = offers[offset:stop]
        demand = scheduled_context(rules) if page else None
        for mission in page:
            if conflict_zones.enabled(rules):
                impact = flight_zone(mission, at=now)
                if impact and ready and impact.get("restricted_airport"):
                    continue
                if impact:
                    mission["conflict"] = impact
            flights.append(volume.with_mission_load_estimate(basic_daily_offer(mission, demand), rules))
        if stop < len(offers):
            cursor = f"basic:{stop}"
    response = jsonify(mode="soc", flights=flights, next=cursor, booking_hours=config.advance_hours,
                       early_hours=config.early_hours, grace_hours=config.late_hours, day=day.isoformat(),
                       next_change=next_change,
                       horizon_end=schedules.expected_coverage(now).isoformat(),
                       start=period[0].isoformat() if period else None, end=period[1].isoformat() if period else None,
                       **({"total":total} if request.args.get("limit") else {}))
    response.cache_control.no_store = True
    return response


@app.get("/api/scheduled-network/basic/<identity>")
def scheduled_basic_offer(identity):
    try:
        mission = resolve_mission({"mission_id": identity})
    except ValueError as exc:
        return jsonify(error=str(exc)), 404
    if not mission.get("soc_basic"):
        return jsonify(error="Choose a Basic service."), 404
    with closing(db()) as con:
        fleet = schedule_fleet()
        if rotations.covering(con, mission["soc_basic"]["service"], 1, schedules.today(time.time()).isoformat(),
                              fleet, rotation_equipment(fleet)):
            mission.update(bookable=False, rotation_only=True)
    return jsonify(volume.with_mission_load_estimate(mission, settings()))


@lru_cache(maxsize=128)
def schedule_search_keys(query):
    airports = tuple(code for code, info in AIRPORTS.items()
                     if any(query in str(info.get(field) or "").casefold() for field in ("icao","city","name")))
    routes = tuple(key for key, info in ROUTES.items() if dated.ordinary_route(info)
                   and query in str(info.get("cargo") or "").casefold())
    return airports, routes


def pilot_dated_offer(con, identity, pid, *, qualified_only=True):
    if dated.mode(con)["mode"] != "soc":
        return None
    fleet, rules = schedule_fleet(), settings()
    now, config = time.time(), dated.policy(rules)
    row = dated.find(con, identity, now, config, bookable=qualified_only)
    mission = dated_mission(row, fleet) if row else None
    if mission and rotations.covering(con, row["service"], row["leg"], row["service_day"], fleet, rotation_equipment(fleet)):
        mission.update(bookable=False, rotation_only=True)
        if qualified_only:
            return None
    if mission:
        eligible = dated_pilot_types(pid, rules, fleet, con)
        qualified = [code for code in mission["aircraft"] if code in eligible]
        mission["departure_window"] = dated.departure_window(con, mission["soc"], config, now)
        mission["booking_opens"] = row["dep"] - config.advance_hours * 3600
        if not qualified_only:
            mission["qualified_aircraft"] = qualified
            return mission
        if qualified:
            return dict(mission, aircraft=qualified)
    return None


@app.get("/api/scheduled-network/sector/<sector>")
def dated_sector_offer(sector):
    with db() as con:
        mission = pilot_dated_offer(con, sector, va.current_pilot_id(), qualified_only=False)
    if not mission:
        return jsonify(error="This dated sector is no longer available for you."), 404
    return jsonify(mission)


@app.get("/api/scheduled-network/continuation/<int:report>")
def dated_continuation(report):
    pid = va.current_pilot_id()
    with db() as con:
        row = con.execute("""SELECT detail,arr FROM pireps WHERE id=? AND pilot_id=? AND demo=0
                  AND review_status='Accepted' AND status IN ('Delivered','Delivered late')""", (report,pid)).fetchone()
        sector = json.loads(row["detail"] or "{}").get("soc") if row else None
        if (not sector or sector["leg"] >= sector["leg_count"] or row["arr"] != sector["destination"]
                or con.execute("SELECT 1 FROM bookings WHERE pilot_id=?", (pid,)).fetchone()):
            return jsonify(flight=None)
        identity = f"{sector['service']}:{sector['service_day']}:{sector['leg']+1}"
        next_flight = pilot_dated_offer(con, identity, pid)
        if (not next_flight or next_flight["origin"]["icao"] != row["arr"] or not con.execute(
                f"""SELECT 1 FROM airframes WHERE location=? AND status='Available'
                   AND type IN (SELECT value FROM json_each(?))
                   AND {acmi_fleet.ordinary_sql('airframes.asset_id')}
                   AND NOT EXISTS (SELECT 1 FROM maint WHERE maint.asset_id=airframes.asset_id AND status='open'
                         AND (severity='grounding' OR due<?)) LIMIT 1""",
                (row["arr"],json.dumps(next_flight["aircraft"]),time.time())).fetchone()):
            return jsonify(flight=None)
        return jsonify(flight=next_flight)


def scheduled_readiness(con, now):
    coverage = schedules.generation(con)[1]
    healthy = schedules.coverage_health(coverage, now, con)
    fleet = schedule_fleet()
    eligible = {code for code, frame in fleet.items() if not frame.get("retired")
                and schedule_calendar.division_group(frame.get("division")) in dated.DIVISIONS}
    # Activation requires at least one bookable class of published sector in the normal booking window.
    config = dated.policy(settings())
    rows, _, _ = dated.browse(con, {"start":schedules.today(now).isoformat(),
                                   "end":schedules.expected_coverage(now).isoformat()},
                              now, eligible, config=config, bookable_only=True,
                              type_resolver=dated_equipment_resolver(fleet))
    upcoming = any(row["dep"] > now for row in rows)
    blockers = []
    active_basic = list(schedule_basic.active(con, schedules.today(now).isoformat()))
    estimate = scheduled_aircraft.estimator(globals(), fleet)
    bookable_basic = any(eligible.intersection(mission["aircraft"]) for row in active_basic
                         if (mission := basic_mission(row, fleet, estimate=estimate)))
    if healthy["message"] and not bookable_basic:
        blockers.append(healthy["message"])
    if not upcoming and not bookable_basic:
        blockers.append(f"Publish an eligible Mainline or Feeder departure within the next {config.advance_hours} hours.")
    drafts = con.execute("SELECT COUNT(*) FROM soc_service WHERE draft IS NOT NULL").fetchone()[0]
    context = {"routes": ROUTES, "missions": MISSIONS, "airports": AIRPORTS, "divisions": {d["name"] for d in DIVISIONS},
               "distance": gc_distance_nm}
    migration, _ = schedule_basic.migration(con, context, fleet, now)
    active_bookings = con.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
    active_otto = con.execute(f"SELECT COUNT(*) FROM otto_flights WHERE {otto.ACTIVE}").fetchone()[0]
    advanced_services = con.execute("""SELECT COUNT(*) FROM soc_revision r
        WHERE state='published' AND COALESCE(json_extract(terms,'$.scheduling_model'),'advanced')='advanced'
        AND rev=(SELECT MAX(p.rev) FROM soc_revision p WHERE p.service=r.service)""").fetchone()[0]
    approved_acmi = con.execute("SELECT COUNT(*) FROM acmi_plan_approval a WHERE NOT EXISTS (SELECT 1 FROM acmi_plan_approval n WHERE n.replaces=a.plan_id)").fetchone()[0]
    return dict(coverage=coverage, blockers=blockers, drafts=drafts, basic_services=len(active_basic),
                advanced_services=advanced_services, approved_acmi=approved_acmi,
                legacy_uncovered=migration["uncovered"], migration_counts=migration["counts"],
                active_bookings=active_bookings, active_otto=active_otto)


@app.route("/api/staff/scheduled-mode", methods=["GET", "POST"])
def staff_scheduled_mode():
    import auth
    from flask import session as flask_session
    with db() as con:
        con.execute("BEGIN IMMEDIATE" if request.method == "POST" else "BEGIN")
        pilot = auth.session_pilot(con)
        if pilot is None:
            return jsonify(error="Use a signed-in Staff session."), 403
        pid = pilot["id"]
        current = dated.mode(con)
        can_change = auth.scheduling_administrator(con, pilot)
        if (request.method == "POST" and (not can_change or
                request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site") or
                not auth.same_origin(app, session_token=True) or not flask_session.get("hoppie_csrf_scope") or
                request.headers.get("X-Schedule-Mode-Confirmation") != flask_session["hoppie_csrf_scope"])):
            return jsonify(error="Only an authorized CEO or Site Administrator can change scheduled operations settings."), 403
        now = time.time()
        readiness = scheduled_readiness(con, now)
        def result():
            rules = settings()
            return jsonify(**dated.mode(con), **readiness, **schedules.model_policy(con), can_change=can_change,
                policy=dated.asdict(dated.policy(rules)), policy_defaults=dated.asdict(dated.DEFAULT_POLICY),
                policy_overrides=rules[dated.POLICY_SETTING], environment_advance=dated.environment_advance(),
                policy_limits={"advance":dated.MAX_BOOKING_HOURS,"departure":dated.MAX_DEPARTURE_HOURS},
                confirmation=auth.ensure_website_csrf_scope() if can_change and auth.same_origin_browser_request(app) else None)
        if request.method == "GET":
            return result()
        body = request.get_json(silent=True)
        if isinstance(body, dict) and "default_scheduling_model" in body:
            default = body["default_scheduling_model"]
            advanced = body.get("allow_new_advanced")
            if default not in ("basic", "advanced") or type(advanced) is not bool or default == "advanced" and not advanced:
                return jsonify(error="Choose an enabled default scheduling model."), 400
            previous = schedules.model_policy(con)
            if previous != dict(default_scheduling_model=default, allow_new_advanced=advanced):
                con.execute("UPDATE soc_model_policy SET default_model=?, allow_advanced=? WHERE id=1",
                            (default, advanced))
                schedules.changed(con)
                schedules.audit(con, None, pid, int(now), "scheduling_model_policy", dict(
                    previous=previous, current=schedules.model_policy(con)))
            return result()
        if isinstance(body, dict) and ("policy" in body or body.get("restore_policy_defaults") is True):
            try:
                updates = {} if body.get("restore_policy_defaults") is True else dated.validate_policy(body["policy"])
            except ValueError as exc:
                return jsonify(error=str(exc)), 400
            stored = load_json(SETTINGS_PATH, {})
            before = stored.get(dated.POLICY_SETTING, {})
            if not isinstance(before, dict):
                before = {}
            overrides = {} if body.get("restore_policy_defaults") is True else {**before, **updates}
            if before != overrides:
                if overrides:
                    stored[dated.POLICY_SETTING] = overrides
                else:
                    stored.pop(dated.POLICY_SETTING, None)
                schedules.audit(con, None, pid, int(now), "departure_policy", dict(previous=before, overrides=overrides))
                save_json(SETTINGS_PATH, stored)
                readiness = scheduled_readiness(con, now)
            return result()
        if not isinstance(body, dict) or body.get("mode") not in ("legacy", "soc") or body.get("confirmed") is not True:
            return jsonify(error="Review the effects and explicitly confirm the new mode."), 400
        if body.get("expected") != current["mode"] or body.get("expected_at") != current["changed_at"]:
            return jsonify(error="The active mode changed. Reload the Staff settings page."), 409
        target = body["mode"]
        if target != current["mode"]:
            try:
                reason = schedule_calendar.text(body.get("reason", ""), 300, "Catalogue change reason", required=True)
            except ValueError as exc:
                return jsonify(error=str(exc)), 400
            if target == "soc" and readiness["legacy_uncovered"]:
                return jsonify(error="Resolve uncovered legacy routes in the migration report before activation.", **readiness), 409
            if target == "soc" and readiness["blockers"]:
                return jsonify(error="Resolve the timetable readiness problems before activation.", **readiness), 409
            con.execute("UPDATE soc_operating_mode SET mode=?,changed_at=?,actor=? WHERE id=1", (target, now, pid))
            schedules.audit(con, None, pid, int(now), "operating_mode", dict(previous=current["mode"], mode=target, reason=reason))
        return result()


def build_charter(spec):
    o, d = airport_obj(spec.get("origin")), airport_obj(spec.get("destination"))
    if not o:
        raise ValueError("Choose a departure airport from the list.")
    if not d:
        raise ValueError("Choose an arrival airport from the list.")
    if o["icao"] == d["icao"]:
        raise ValueError("Departure and arrival must be different airports.")
    ac_code = spec.get("aircraft")
    ac = FLEET.get(ac_code)
    if not ac:
        raise ValueError("Choose an aircraft from the fleet.")
    payload = int(num(spec.get("payload_lbs")))
    ferry = str(spec.get("cargo") or "").startswith("Ferry")
    if ferry:
        payload = 0
    elif payload <= 0:
        raise ValueError("Enter the cargo weight in pounds, or choose a ferry flight.")
    if payload > ac["max_payload_lbs"]:
        raise ValueError(f"The {ac['name']} carries up to {ac['max_payload_lbs']:,} lb. Reduce the load or pick a bigger aircraft.")
    prio = spec.get("priority") if spec.get("priority") in ("Standard", "High", "Critical") else "Standard"
    fn = "".join(ch for ch in str(spec.get("flight_number") or "").upper() if ch.isalnum())[:7]
    if not fn:
        fn = f"PAC{8000 + int(time.time() * 1000) % 1000}"
    elif fn.isdigit():
        fn = "PAC" + fn
    cargo = clean_text(spec.get("cargo"), 80) or "General cargo"
    dist = gc_distance_nm(o["lat"], o["lon"], d["lat"], d["lon"])
    block = round(45 + dist / ac["cruise_ktas"] * 60 * 1.05)
    mult = {"Standard": 1.0, "High": 1.15, "Critical": 1.3}[prio]
    reward = int(round((dist * (0.05 if ferry else 0.14) + payload / 1000 * 1.2) * mult * 0.85 / 10) * 10)
    warnings = []
    if advisory := aircraft_performance.range_notice(ac_code, ac, dist):
        warnings.append(advisory)
    if dist < 100 and not ferry:
        warnings.append(f"{o['icao']} to {d['icao']} is only {dist:,.0f} nm. Real freight this short goes by truck (road feeder service), not by air.")
    for a in (o, d):
        if a["rwy_ft"] and a["rwy_ft"] < ac["min_rwy_ft"]:
            warnings.append(f"{a['icao']}'s longest runway is {a['rwy_ft']:,} ft; the {ac['name']} normally needs {ac['min_rwy_ft']:,} ft. Check performance.")
    spec_out = {"origin": o["icao"], "destination": d["icao"], "aircraft": ac_code, "payload_lbs": payload,
                "cargo": cargo, "priority": prio, "flight_number": fn}
    if not ferry and spec.get("dedicated_aircraft") is True:
        spec_out["dedicated_aircraft"] = True
    mission = {
        "id": fn, "title": f"{'Ferry' if ferry else 'Charter'} {o['city'] or o['icao']} to {d['city'] or d['icao']}", "category": "Ferry" if ferry else "Charter",
        "priority": prio, "origin": o, "destination": d, "aircraft": [ac_code], "cargo": cargo, "payload_lbs": payload,
        "target_block_min": block, "reward": reward, "distance_nm": round(dist), "charter": spec_out,
        "briefing": (f"Customer charter, {dist:,.0f} nm {o['icao']} to {d['icao']} on the {ac['name']}. "
                     f"{cargo}, {payload:,} lb. Runways: {o['icao']} {o['rwy_ft']:,} ft, {d['icao']} {d['rwy_ft']:,} ft."),
    }
    # Keep the customer's destination on new releases and use the stored
    # routing policy when an older booking is rebuilt.
    if spec_out.get("dedicated_aircraft"):
        mission["direct_cargo"] = True
    import charter_customers
    charter_customers.apply(mission, spec)
    return mission, warnings


@app.post("/api/charter/quote")
def charter_quote():
    try:
        m, warnings = build_charter(request.json or {})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"mission": volume.with_mission_load_estimate(m, settings()), "warnings": warnings})


@app.get("/api/airports/search")
def airport_search():
    q = (request.args.get("q") or "").strip().upper()
    if len(q) < 2:
        return jsonify([])
    exact, pre, other = [], [], []
    for a in AIRPORTS.values():
        if a["icao"] == q or a["iata"] == q:
            exact.append(a)
        elif a["icao"].startswith(q):
            pre.append(a)
        elif len(q) >= 3 and (q in a["name"].upper() or q in (a["city"] or "").upper()):
            other.append(a)
    size = {"L": 0, "M": 1, "S": 2}
    pre.sort(key=lambda a: (size[a["size"]], a["icao"]))
    other.sort(key=lambda a: (size[a["size"]], a["icao"]))
    res = (exact + pre + other)[:12]
    return jsonify([{k: a[k] for k in ("icao", "iata", "name", "city", "country", "rwy_ft", "size")} for a in res])


# ---------------------------------------------------------------- fleet
def fleet_stats():
    with db() as con:
        rows = con.execute("SELECT aircraft, COUNT(*) n, SUM(block_min) b, SUM(payload_lbs) c, AVG(landing_rate) l, MAX(filed_at) last "
                           "FROM pireps WHERE demo=0 AND review_status='Accepted' GROUP BY aircraft").fetchall()
    out = {code: {"flights": 0, "block_hours": 0.0, "cargo_lbs": 0, "avg_landing": None, "last_flown": None,
                  "routes": sum(1 for r in ROUTES.values() if code in r["aircraft"])} for code in FLEET}
    for r in rows:
        if r["aircraft"] in out:
            out[r["aircraft"]].update(flights=r["n"], block_hours=round((r["b"] or 0) / 60, 1), cargo_lbs=r["c"] or 0,
                                      avg_landing=round(r["l"]) if r["l"] is not None else None, last_flown=r["last"])
    return out


def serialize_aircraft(ac):
    """Include usable hold volume in API responses without changing the fleet specification."""
    capacity = volume.effective_capacity_m3(ac)
    private_fields = {"_legacy_costs", "maint_per_bh", "ownership_per_bh", "crew_per_bh"}
    return {**{k: v for k, v in ac.items() if k not in private_fields},
            "usable_cargo_m3": capacity if capacity and math.isfinite(capacity) else None}


def serialize_fleet():
    fleet = programme_fleet()
    return {code: dict(serialize_aircraft(ac), division=fleet_division(code, fleet)) for code, ac in fleet.items()}


def save_fleet_custom(code, edits):
    global _local_fleet_stamp
    with _programme_fleet_lock:
        previous_stamp = _fleet_file_stamp()
        current = programme_fleet().get(code)
        custom = load_json(FLEET_CUSTOM_PATH, {})
        saved = custom.setdefault(code, {})
        if code in economics.REPRESENTATIVE and current:
            # Carry forward the commercial inputs separately from future operating overrides.
            saved.setdefault("_legacy_costs", current["_legacy_costs"])
            edits = {key: value for key, value in edits.items()
                     if key not in economics.TYPE_COST_FIELDS or value != current.get(key)}
        saved.update(edits)
        save_json(FLEET_CUSTOM_PATH, custom)
        FLEET[code] = {**(current or TYPE_DEFAULTS), **edits}
        apply_divisions()
        if _local_fleet_stamp == previous_stamp:
            _local_fleet_stamp = _fleet_file_stamp()


def _type_counts():
    with db() as con:
        af = {r[0]: r[1] for r in con.execute("SELECT type, COUNT(*) FROM airframes GROUP BY type")}
        pr = {r[0]: r[1] for r in con.execute("SELECT aircraft, COUNT(*) FROM pireps GROUP BY aircraft")}
    return af, pr


@app.get("/api/staff/fleet-types")
def staff_fleet_types():
    af, pr = _type_counts()
    fleet = programme_fleet()
    with closing(db()) as con:
        artwork = fleet_profile_artwork(con, fleet)
    return jsonify({"types": [{"code": k, **serialize_aircraft(v), "airframes": af.get(k, 0), "pireps": pr.get(k, 0), "base": k in FLEET_BASE_CODES,
                               "profile_artwork": artwork.get(k),
                               "division": fleet_division(k, fleet),
                               "unlock_rank_effective": va.type_unlock_rank(k, fleet)} for k, v in fleet.items()],
                    "ranks": [r["name"] for r in va.RANKS], "text_fields": FLEET_TEXT, "num_fields": FLEET_NUM}), 200, {"Cache-Control": "private, no-store"}


@app.get("/api/staff/fleet-types/economics")
def staff_fleet_economics():
    fleet = programme_fleet()
    custom = load_json_file(FLEET_CUSTOM_PATH, {})
    with closing(db()) as con, con:
        con.execute("BEGIN")
        revision, state = fleet_economics.current(con)
        return jsonify(revision=revision, edition=state["edition"], reference=fleet_economics.REFERENCE["edition"],
                       fields=fleet_economics.FIELDS, history=fleet_economics.history(con),
                       coverage=fleet_economics.coverage(con, state, fleet, custom),
                       owner=auth.current_id() == company.OWNER,
                       types={code: fleet_economics.profile(state, code, aircraft, custom.get(code, {}))
                              for code, aircraft in fleet.items()})


@app.post("/api/staff/airframes/economics")
@app.post("/api/staff/fleet-types/economics")
def staff_fleet_economics_change():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Supply a fleet economics action."), 400
    action = body.get("action")
    tail_action = request.path.endswith("/airframes/economics")
    if (action == "tail") != tail_action:
        return jsonify(error="Use the Fleet Types or Airframes action for this change."), 400
    actor = auth.current_id()
    if body.get("apply") is True and action in ("reference", "restore") and actor != company.OWNER:
        return jsonify(error="Fleet-wide activation and rollback require the airline owner."), 403
    fleet = programme_fleet()
    custom = load_json_file(FLEET_CUSTOM_PATH, {})
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE" if body.get("apply") is True else "BEGIN")
        revision, state = fleet_economics.current(con)
        if type(body.get("revision")) is not int or body["revision"] != revision:
            return jsonify(error="Fleet economics changed. Refresh and review the current revision."), 409
        try:
            proposed = fleet_economics.amend(con, state, body, fleet) if action != "flight" else state
            frame = None
            code = body.get("code", "B763F")
            if tail_action:
                frame = dict(con.execute("SELECT * FROM airframes WHERE reg=?", (body["reg"],)).fetchone())
                code = frame["type"]
            if not isinstance(code, str) or code not in fleet:
                raise ValueError("Choose a current fleet type for the representative flight.")
            distance = cargo_management.number(body.get("distance_nm", 1000), 50, 10_000, "distance (nm)")
            payload = body.get("payload_lbs")
            if payload is not None:
                payload = cargo_management.number(payload, 0, fleet[code].get("max_payload_lbs", 0), "payload (lb)")
            fuel = cargo_management.number(body.get("fuel_price", 3.49), 0.01, 30, "fuel price (USD per US gallon)")
            revenue = body.get("revenue")
            if revenue is not None:
                revenue = cargo_management.number(revenue, 0, 10_000_000, "representative revenue (USD)")
            reason = staff_roles.text(body.get("reason", ""), 240, "Reason")
            options = dict(distance=distance, plan=planning_fuel(fleet[code], distance, 150),
                           payload=payload, fuel_price=fuel, frame=frame)
            before = fleet_economics.preview(state, revision, code, fleet[code], custom.get(code, {}), **options)
            after = fleet_economics.preview(proposed, revision, code, fleet[code], custom.get(code, {}), **options)
            changes = {}
            if action in ("reference", "restore", "type"):
                for item, aircraft in fleet.items():
                    old = fleet_economics.profile(state, item, aircraft, custom.get(item, {}))
                    new = fleet_economics.profile(proposed, item, aircraft, custom.get(item, {}))
                    if old["rates"] != new["rates"] or old["active"] != new["active"] or old["sources"] != new["sources"]:
                        changes[item] = {key: [old["rates"][key], new["rates"][key]] for key in fleet_economics.FIELDS}
            coverage = fleet_economics.coverage(con, proposed, fleet, custom) if action in ("reference", "restore") else None
            activating = bool(coverage and proposed["edition"])
            fingerprint = hashlib.sha256(json.dumps([revision, actor, action, reason, proposed, before, after, changes, revenue, coverage],
                                                    sort_keys=True, allow_nan=False).encode()).hexdigest()
            if body.get("apply") is True:
                if action == "flight" or state == proposed or not reason.strip():
                    raise ValueError("Preview a configuration change and enter a reason before applying.")
                if body.get("preview") != fingerprint:
                    return jsonify(error="The preview is stale. Review the current estimates before applying."), 409
                if activating and not coverage["eligible"]:
                    raise ValueError("Classify at least one eligible aircraft before activating fleet economics.")
                if activating and (coverage["legacy"] or coverage["unresolved"]) and body.get("accept_coverage") is not True:
                    raise ValueError("Explicitly accept the reviewed legacy fallback and unresolved fleet coverage before activating.")
                staff_roles.audit(con, actor, fleet_economics.ACTION, fleet_economics.ROLE,
                                  {"configuration": state}, {"configuration": proposed, "reason": reason.strip(),
                                  "coverage": coverage, "accepted_coverage": activating and body.get("accept_coverage") is True})
                revision, _ = fleet_economics.current(con)
            return jsonify(revision=revision, edition=proposed["edition"], before=before, after=after,
                           changed=state != proposed, preview=fingerprint, changes=changes, revenue=revenue,
                           coverage=coverage, activating=activating)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400


@app.post("/api/staff/fleet-types")
def staff_fleet_type_save():
    b = request.json or {}
    code = str(b.get("code") or "").strip().upper()
    is_new = code not in programme_fleet()
    if not re.fullmatch(r"[A-Z0-9]{3,6}", code):
        return jsonify({"error": "The type code needs 3 to 6 letters or digits, for example B744F."}), 400
    edits = {}
    for k in FLEET_TEXT:
        if k in b:
            edits[k] = clean_text(b[k], 1500 if k == "description" else 120)
    for k in FLEET_NUM:
        if k in b and str(b[k]).strip() != "":
            try:
                edits[k] = float(b[k]) if k in ("mach", "tailstrike_pitch") else int(float(b[k]))
            except (TypeError, ValueError):
                return jsonify({"error": f"{k.replace('_', ' ')} must be a number."}), 400
    if edits.get("unlock_rank") and edits["unlock_rank"] not in [r["name"] for r in va.RANKS]:
        edits["unlock_rank"] = ""
    if "cargo_volume_ft3" in edits:
        edits["volume_provisional"] = False   # staff entered the figure themselves
    if "usable_fuel_lbs" in edits and edits["usable_fuel_lbs"] <= 0:
        return jsonify(error="Usable fuel capacity must be greater than zero."), 400
    if is_new:
        missing = [k for k in ("name", "icao", "simbrief_type", "max_payload_lbs", "mtow_lbs", "range_nm", "min_rwy_ft", "cruise_ktas")
                   if not edits.get(k)]
        if missing:
            return jsonify({"error": "A new type needs: " + ", ".join(m.replace("_", " ") for m in missing) + "."}), 400
        pl = edits["max_payload_lbs"]
        edits.setdefault("fuel_burn_pph", round(4000 + pl * 0.07))
        edits.setdefault("maint_per_bh", round(1200 + pl * 0.012))
        edits.setdefault("ownership_per_bh", round(1000 + pl * 0.03))
        edits["custom_type"] = True
        edits["retired"] = False
    save_fleet_custom(code, edits)
    return jsonify({"ok": True, "code": code, "type": serialize_aircraft(FLEET[code]), "new": is_new})


@app.post("/api/staff/fleet-types/<code>/retire")
def staff_fleet_type_retire(code):
    retired = bool((request.json or {}).get("retired", True))
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        if code not in programme_fleet():
            return jsonify({"error": "Unknown aircraft type."}), 404
        if retired and acmi_fleet.type_committed(con, code):
            return jsonify(error=acmi_fleet.RESTRICTED), 409
        save_fleet_custom(code, {"retired": retired, **({} if retired else {"heritage_for": []})})
    return jsonify({"ok": True, "retired": retired})


@app.post("/api/staff/fleet-types/<code>/heritage")
def staff_fleet_type_heritage(code):
    """A heritage type: retired from the fleet, but a pilot may fly it in place of the modern types it stands in for.
    They book a real tail of the modern type (it gets the hours, wear and new position), and the flight is planned,
    loaded and logged as the heritage aircraft, within its own weight, fuel and runway limits. An empty list makes it
    an ordinary retired type again."""
    raw = (request.json or {}).get("heritage_for") or []
    if not isinstance(raw, list):
        return jsonify({"error": "List the types it stands in for."}), 400
    want = list(dict.fromkeys(str(t).strip().upper() for t in raw if str(t).strip()))
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        fleet = programme_fleet()
        if code not in fleet:
            return jsonify({"error": "Unknown aircraft type."}), 404
        bad = [t for t in want if t == code or t not in fleet or fleet[t].get("retired")]
        if bad:
            return jsonify({"error": f"A heritage type stands in for active fleet types only: {', '.join(bad)}."}), 400
        if acmi_fleet.type_committed(con, code):
            return jsonify(error=acmi_fleet.RESTRICTED), 409
        save_fleet_custom(code, {"retired": True, "heritage_for": want})
    return jsonify({"ok": True, "retired": True, "heritage_for": want})


def heritage_types(code):
    """The active types a heritage aircraft stands in for ([] for any other type)."""
    a = FLEET.get(code) or {}
    if not a.get("retired"):
        return []
    return [t for t in a.get("heritage_for") or [] if t in FLEET and not FLEET[t].get("retired")]


def tail_type(booking):
    """The type of the tail a booking uses: the heritage booking's real modern tail, else the booked type."""
    return (booking.get("heritage") or {}).get("tail_type") or booking["aircraft"]


HERITAGE_NOT_FOR = "Heritage aircraft fly normal line flights only, not {}."


def heritage_problem(m, code, tail):
    """Why this heritage aircraft can't stand in on this flight ('' when it can): only on ordinary line flying, in place
    of a type it stands in for, using its own runway and release performance limits."""
    a = FLEET[code]
    kind = ("checkrides" if m.get("type_checkride") or m.get("category") == "Checkride" else
            "training flights" if m.get("training") else "charters" if m.get("charter") else
            "partner contracts" if m.get("contract") else "tours" if m.get("tour") else
            "rotations" if m.get("rotation") else "ferry flights" if m.get("category") == "Ferry" or m.get("job_kind") == "ferry" else
            "gravel strips" if m.get("gravel_kit") else "flights for one type" if m.get("types_only") else "")
    if kind:
        return HERITAGE_NOT_FOR.format(kind)
    if tail not in heritage_types(code):
        names = " or ".join(FLEET[t]["name"] for t in heritage_types(code)) or "an active type"
        return f"The {a['name']} flies in place of the {names}: pick one of those tails."
    for end in (m["origin"], m["destination"]):
        rwy = (airport_obj(end["icao"]) or {}).get("rwy_ft") or end.get("rwy_ft")
        if rwy and (a.get("min_rwy_ft") or 0) > rwy:
            return f"{end['icao']}'s longest runway ({rwy:,} ft) is too short for the {a['name']} ({a['min_rwy_ft']:,} ft)."
    return ""


@app.delete("/api/staff/fleet-types/<code>")
def staff_fleet_type_delete(code):
    if code not in programme_fleet():
        return jsonify({"error": "Unknown aircraft type."}), 404
    af, pr = _type_counts()
    if af.get(code):
        return jsonify({"error": f"Remove its {af[code]} airframes in Staff › Airframes first, or retire the type instead."}), 409
    if pr.get(code):
        return jsonify({"error": f"{pr[code]} logbook flights use this type, so it can't be deleted. Retire it instead: it stays in the logbook but can't be booked."}), 409
    global _local_fleet_stamp
    with _programme_fleet_lock:
        previous_stamp = _fleet_file_stamp()
        custom = load_json(FLEET_CUSTOM_PATH, {})
        if code in FLEET_BASE_CODES:
            custom[code] = {"deleted": True}
        else:
            custom.pop(code, None)
        save_json(FLEET_CUSTOM_PATH, custom)
        FLEET.pop(code, None)
        if _local_fleet_stamp == previous_stamp:
            _local_fleet_stamp = _fleet_file_stamp()
    return jsonify({"ok": True})


FLEET_PROFILE_ROOT = DATA / fleet_profiles.DIRECTORY
FLEET_PROFILE_FOLDER = Path(app.static_folder) / "fleet" / "profiles"
FLEET_PROFILE_MANIFEST = fleet_profiles.packaged_artwork(FLEET_PROFILE_FOLDER)
FLEET_ARTWORK = {path.stem: path.name for path in FLEET_PROFILE_FOLDER.glob("*.png")}


def fleet_profile_artwork(con, codes):
    return fleet_profiles.profiles(con, FLEET_PROFILE_ROOT, FLEET_PROFILE_FOLDER, FLEET_PROFILE_MANIFEST, codes)


@lru_cache(maxsize=32)
def cargo_catalogue(code):
    layout = uld_load.profile(code)
    if not layout:
        return None
    widebody = any(row["compartment"] != "main_deck" and row["equipment"][0] != "BULK" for row in layout.values())
    positions = [dict(position=position, compartment=uld_load.COMPARTMENT_LABELS[row["compartment"]],
                      equipment=[dict(code=uld, limit=uld_load.group_limits(row, uld)[0]) for uld in row["equipment"]])
                 for position, row in layout.items()]
    return dict(body="widebody" if widebody else "narrowbody",
                main=sum(row["compartment"] == "main_deck" for row in layout.values()),
                lower=sum(row["compartment"] != "main_deck" for row in layout.values()), positions=positions)


@app.get("/api/fleet")
def get_fleet():
    import auth
    import liveries
    fleet = serialize_fleet()
    with closing(db()) as con:
        counts = fleet_locations.active_counts(con)
        profile_artwork = fleet_profile_artwork(con, fleet)
    artwork = {code: name for code, name in FLEET_ARTWORK.items() if code in fleet}
    cargo = {code: cargo_catalogue(code) for code in fleet}
    return jsonify(fleet=fleet, active_counts=counts, artwork=artwork, profile_artwork=profile_artwork,
                   cargo=cargo, stats=fleet_stats(),
                   liveries=liveries.listing(bool(auth.current())),
                   discord_invite=(va.site().get("discord_invite") or "").strip(),
                   livery_max_mb=liveries.max_file_bytes() // (1024 * 1024)), 200, {"Cache-Control": "private, no-store"}


@app.post("/api/fleet/<code>")
def edit_fleet(code):
    if code not in FLEET:
        return jsonify({"error": "Unknown aircraft."}), 404
    body = request.json or {}
    edits = {k: clean_text(body[k], 1500 if k == "description" else 160) for k in ("role", "division", "description", "engines", "crew", "main_deck", "sim_model") if k in body}
    if body.get("sim") in ("MSFS", "X-Plane", "MSFS and X-Plane"):
        edits["sim"] = body["sim"]
    if "registrations" in body:
        regs = body["registrations"] if isinstance(body["registrations"], list) else str(body["registrations"]).replace(",", " ").split()
        edits["registrations"] = [clean_text(r, 12).upper() for r in regs if clean_text(r)][:40]
    save_fleet_custom(code, edits)
    return jsonify(serialize_aircraft(FLEET[code]))


@app.post("/api/fleet/<code>/photo")
def fleet_photo(code):
    if code not in FLEET:
        return jsonify({"error": "Unknown aircraft."}), 404
    f = request.files.get("photo")
    if not f or f.mimetype not in PHOTO_EXTS:
        return jsonify({"error": "Choose a PNG, JPEG or WebP image."}), 400
    data = f.read()
    if len(data) > 15 * 1024 * 1024:
        return jsonify({"error": "That image is over 15 MB. Choose a smaller one."}), 400
    FLEET_PHOTO_DIR.mkdir(exist_ok=True)
    for old in FLEET_PHOTO_DIR.glob(f"{code}.*"):
        old.unlink()
    (FLEET_PHOTO_DIR / f"{code}{PHOTO_EXTS[f.mimetype]}").write_bytes(data)
    url = f"/api/fleet/{code}/photo?v={int(time.time())}"
    save_fleet_custom(code, {"photo": url, "thumb": url})
    return jsonify(serialize_aircraft(FLEET[code]))


@app.get("/api/fleet/<code>/photo")
def fleet_photo_get(code):
    for f in FLEET_PHOTO_DIR.glob(f"{code}.*") if FLEET_PHOTO_DIR.exists() else []:
        return send_from_directory(FLEET_PHOTO_DIR, f.name, max_age=0)
    return send_from_directory(Path(app.static_folder) / "fleet", f"{code}.jpg")


@app.delete("/api/fleet/<code>/photo")
def fleet_photo_reset(code):
    if code not in FLEET:
        return jsonify({"error": "Unknown aircraft."}), 404
    for old in FLEET_PHOTO_DIR.glob(f"{code}.*") if FLEET_PHOTO_DIR.exists() else []:
        old.unlink()
    save_fleet_custom(code, {"photo": f"/static/fleet/{code}.jpg", "thumb": f"/static/fleet/{code}_thumb.jpg"})
    return jsonify(serialize_aircraft(FLEET[code]))


# ---------------------------------------------------------------- profile
PROFILES_DIR = DATA / "profiles"   # every other pilot's profile and photo; the founder's stay in profile.json


def founder_pid():
    return load_json(SETTINGS_PATH, {}).get("pilot_id") or "PAC0001"


def _profile_pid(pid=None):
    pid = str(pid or va.current_pilot_id() or founder_pid()).upper()
    return pid if re.fullmatch(r"[A-Z0-9_-]{1,20}", pid) else founder_pid()


def _pilot_row(pid):
    try:
        with db() as con:
            r = con.execute("SELECT * FROM pilots WHERE id=?", (pid,)).fetchone()
        return dict(r) if r else None
    except Exception:
        return None


def _pilot_role_titles(pid):
    """The management role titles a pilot currently holds, for display on their profile and crew badge. The founder
    holds every role for permissions, but that's noise on the profile, so it collapses to a single Founder & CEO."""
    if pid == founder_pid():
        return ["Founder & CEO"]
    try:
        import company
        with db() as con:
            return [r["title"] for r in company.playbook_for(con, pid)]
    except Exception:
        return []


def founder_name():
    """Read the seed name without looking up career data during database preparation."""
    profile = load_json(PROFILE_PATH, None)
    return (DEFAULT_PROFILE if profile is None else profile).get("name", "Founder")


def load_profile(pid=None):
    """A pilot's profile: the founder's is the airline's public face (profile.json); every other pilot has their own,
    starting from their pilot record."""
    pid = _profile_pid(pid)
    if pid == founder_pid():
        p = load_json(PROFILE_PATH, None)
        if p is None:
            p = json.loads(json.dumps(DEFAULT_PROFILE))
            p["pilot_id"] = pid
        p = dict(p)
        try:
            p["rank"] = va.career(pid)["rank"]
        except Exception:
            pass  # Preserve the last saved label if career data is unavailable.
        p["roles"] = _pilot_role_titles(pid)
        return p
    row = _pilot_row(pid) or {}
    p = load_json(PROFILES_DIR / f"{pid}.json", None) or {
        "title": "PAC line pilot", "callsign": "PAGANI", "bio": "", "credentials": [], "type_ratings": [],
        "base": row.get("hub") or "", "secondary_base": "", "photo": "/static/pilot-photo-default.svg",
        "member_since": time.strftime("%Y-%m-%d", time.gmtime(row["joined"])) if row.get("joined") else ""}
    try:
        rank = va.career(pid)["rank"]
    except Exception:
        rank = p.get("rank") or ""
    # who a pilot is and what they're qualified on come from their record, ratings and staff, never from the pilot
    p.update(pilot_id=pid, name=row.get("name") or p.get("name") or pid, rank=rank, callsign=AIRLINE_CALLSIGN,
             title=p.get("title") or "PAC line pilot", base=row.get("hub") or p.get("base") or "",
             member_since=time.strftime("%Y-%m-%d", time.gmtime(row["joined"])) if row.get("joined") else p.get("member_since", ""),
             type_ratings=pilot_type_ratings(pid))
    p["roles"] = _pilot_role_titles(pid)
    return p


def with_flair(p):
    """A profile plus what the pilot bought in the PAC shop (patches, crew-badge frame). Never saved into the profile."""
    try:
        import shop
        flair = shop.flair(p.get("pilot_id"))
        import cargo_experience
        con = db()
        try:
            flair["campaign_awards"] = cargo_experience.awards(con, p.get("pilot_id"))
        finally:
            con.close()
        return {**p, "flair": flair}
    except Exception:
        return p


AIRLINE_CALLSIGN = "PAGANI"


def filing_icao(st=None):
    """The three-letter code PAC flights are filed under on VATSIM and IVAO. PAC stays the airline's own prefix on the
    website (PAC9613); on the networks the same flight is PGI9613, spoken "Pagani 9613" (CALLSIGN PAGANI in remarks)."""
    code = str((st or settings()).get("filing_icao") or "").strip().upper()
    return code if re.fullmatch(r"[A-Z]{3}", code) else "PGI"


def site_flight_number(ofp, mission_id):
    """The flight number PAC shows for a booking. A SimBrief plan filed under PAC's network code still shows as PAC."""
    if not (ofp and ofp.get("flight_number")):
        return mission_id
    airline = str(ofp.get("airline") or "").upper()
    if not airline or airline == filing_icao():
        airline = "PAC"
    return f"{airline}{ofp.get('flight_number')}"


def atc_callsign(booking):
    """What the pilot files on VATSIM or IVAO for this booking: a partner's own code, otherwise PAC's network code."""
    m = booking.get("mission") or {}
    digits = "".join(ch for ch in str(booking.get("flight_number") or m.get("id") or "") if ch.isdigit())
    op = m.get("operator") or {}
    return f"{op.get('code') or filing_icao()}{digits}"
RATING_SOURCES = {"rank": "Unlocked by rank", "checkride": "Type checkride", "staff": "Granted by staff", "line checkride": "Line checkride",
                  "flown": "Flown with PAC", "legacy": "Flown with PAC"}


def pilot_type_ratings(pid):
    """A pilot's type ratings as PAC records them: earned on a checkride, granted by staff, or flown before ratings."""
    try:
        rated = va.type_ratings(pid)
        if not settings().get("require_type_ratings"):
            # rank alone qualifies a pilot: the license lists every family their rank has unlocked
            for t in va.career(pid)["unlocked"]:
                rated.setdefault(va.rating_family(t), {"source": "rank", "date": None})
    except Exception:
        return []
    rows = []
    for fam, how in rated.items():
        types = [t for t in va.family_types(fam) if t in FLEET] or [fam]
        lead = FLEET.get(types[0], {})
        rows.append({"type": (fam if len(types) > 1 else lead.get("icao")) or fam, "fleet": types[0] if types[0] in FLEET else "",
                     "name": " / ".join(FLEET[t]["name"] for t in types if t in FLEET) or fam, "role": "Captain",
                     "issued": time.strftime("%Y-%m-%d", time.gmtime(how["date"])) if how.get("date") else "",
                     "prior_hours": 0, "status": "Active",
                     "notes": RATING_SOURCES.get(str(how.get("source") or ""), str(how.get("source") or "").replace("_", " ").capitalize())})
    return sorted(rows, key=lambda r: r["type"])


def save_profile_for(pid, p):
    if pid == founder_pid():
        save_json(PROFILE_PATH, p)
    else:
        PROFILES_DIR.mkdir(exist_ok=True)
        save_json(PROFILES_DIR / f"{pid}.json", p)


def _photo_glob(pid):
    return DATA.glob("pilot_photo.*") if pid == founder_pid() else PROFILES_DIR.glob(f"{pid}-photo.*")


def clean_text(v, n=300):
    return str(v or "").strip()[:n]


def sanitize_profile(body):
    out = {k: clean_text(body.get(k), 2000 if k == "bio" else 200) for k in
           ("rank", "name", "title", "pilot_id", "callsign", "base", "secondary_base", "member_since", "bio", "photo")}
    out["credentials"] = [{k: clean_text(c.get(k)) for k in ("label", "value", "detail", "expires")}
                          for c in (body.get("credentials") or [])[:40] if clean_text(c.get("label")) or clean_text(c.get("value"))]
    out["type_ratings"] = []
    for r in (body.get("type_ratings") or [])[:40]:
        if not clean_text(r.get("type")) and not clean_text(r.get("name")):
            continue
        row = {k: clean_text(r.get(k)) for k in ("type", "fleet", "name", "role", "issued", "status", "notes")}
        row["prior_hours"] = max(0.0, num(r.get("prior_hours")))
        out["type_ratings"].append(row)
    return out


def profile_stats(pid=None, recent_n=5):
    now = time.time()
    with db() as con:
        rows = [dict(r) for r in con.execute(
            "SELECT id, aircraft, block_min, flight_min, landing_rate, score, status, filed_at, payload_lbs, points, distance_nm, "
            "flight_number, mission_title, dep, arr, grade "
            "FROM pireps WHERE demo=0 AND review_status='Accepted' AND pilot_id=? ORDER BY filed_at DESC", (pid or va.current_pilot_id(),))]
    by_ac = {}
    for r in rows:
        a = by_ac.setdefault(r["aircraft"], {"flights": 0, "block_hours": 0.0, "landings_90d": 0, "last_flown": None})
        a["flights"] += 1
        a["block_hours"] += (r["block_min"] or 0) / 60
        a["last_flown"] = max(a["last_flown"] or 0, r["filed_at"])
        if now - r["filed_at"] <= 90 * 86400 and r["status"] != "Failed":
            a["landings_90d"] += 1
    for a in by_ac.values():
        a["block_hours"] = round(a["block_hours"], 1)
    ok = [r for r in rows if r["status"] != "Failed"]
    scores = [r["score"] for r in rows if r["score"] is not None]
    totals = {
        "flights": len(rows), "block_hours": round(sum(r["block_min"] or 0 for r in rows) / 60, 1),
        "distance_nm": round(sum(r["distance_nm"] or 0 for r in rows)),
        "cargo_lbs": sum(r["payload_lbs"] or 0 for r in ok), "points": sum(r["points"] or 0 for r in rows),
        "avg_landing": round(sum(r["landing_rate"] or 0 for r in rows) / len(rows)) if rows else None,
        "avg_score": round(sum(scores) / len(scores)) if scores else None,
        "on_time": sum(1 for r in rows if r["status"] == "Delivered"),
        "best_landing": max((r["landing_rate"] for r in rows if r["landing_rate"] is not None), default=None),
    }
    recent = [{k: r[k] for k in ("id", "flight_number", "mission_title", "dep", "arr", "aircraft", "block_min", "grade", "filed_at",
                                 "landing_rate", "score")} for r in rows[:recent_n]]
    return {"by_aircraft": by_ac, "totals": totals, "recent": recent}


def with_rating_families(p):
    """Each type rating covers a whole family (one rating flies the 757 and the 767), so the license counts hours and
    landings on every type in it, not just the first."""
    rows = []
    for r in p.get("type_ratings") or []:
        fleets = [r["fleet"]] if r.get("fleet") else []
        if r.get("fleet") and " / " in (r.get("name") or ""):   # a family row ("Boeing 757-200F / Boeing 767-300F"); a single-type row stays as it is
            fleets = [t for t in va.family_types(va.rating_family(r["fleet"])) if t in FLEET] or fleets
        rows.append({**r, "fleets": fleets})
    return {**p, "type_ratings": rows}


@app.get("/api/profile")
def get_profile():
    return jsonify({"profile": with_rating_families(with_flair(load_profile())), "stats": profile_stats()})


@app.post("/api/profile")
def save_profile():
    """Pilots may correct their own roster name and personal profile; ID, rank and ratings remain protected.
    The founder also manages the airline's public profile fields."""
    pid = _profile_pid()
    p = sanitize_profile(request.json or {})
    old = load_profile(pid)
    if not p["photo"]:
        p["photo"] = old.get("photo") or DEFAULT_PROFILE["photo"]
    if pid != founder_pid():
        # A signed-in pilot may correct their own roster name. Identity, rank, ratings and base remain staff-controlled.
        name = " ".join(p["name"].split())
        if not 2 <= len(name) <= 80 or any(ord(ch) < 32 or ch in "<>&" for ch in name):
            return jsonify({"error": "Enter a full name of 2 to 80 characters without symbols <, > or &."}), 400
        with db() as con:
            if not con.execute("SELECT 1 FROM pilots WHERE id=?", (pid,)).fetchone():
                return jsonify({"error": "Your pilot record was not found."}), 404
            key = lambda n: re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", str(n or "")).encode("ascii", "ignore").decode().lower())
            others = [r[0] for r in con.execute("SELECT name FROM pilots WHERE id!=?", (pid,))] + [load_profile(founder_pid()).get("name")]
            if key(name) != key(old.get("name")) and any(key(name) == key(o) for o in others if o):
                return jsonify({"error": "That name belongs to another PAC pilot. Use your own name; staff can help if it really is yours."}), 400
            con.execute("UPDATE pilots SET name=? WHERE id=?", (name, pid))
        p = {**old, "name": name, "bio": p["bio"], "secondary_base": p["secondary_base"], "photo": p["photo"]}
        save_profile_for(pid, p)
        p = load_profile(pid)
        return jsonify({"profile": with_rating_families(with_flair(p)), "settings": public_settings(), "stats": profile_stats()})
    if not p["name"]:
        return jsonify({"error": "Your name can't be empty."}), 400
    p["pilot_id"] = pid                      # the founder's ID is changed in Staff, never from the profile
    p["callsign"] = AIRLINE_CALLSIGN
    p["rank"] = old.get("rank", "")  # Rank changes belong in the staff career controls.
    save_profile_for(pid, p)
    st = settings()
    st["pilot_name"] = f"{p['rank']} {p['name']}".strip() if p["rank"] else p["name"]
    save_json(SETTINGS_PATH, st)
    return jsonify({"profile": with_rating_families(with_flair(p)), "settings": public_settings(st), "stats": profile_stats()})


# ---------------------------------------------------------------- the pilots: roster and other pilots' profiles
# For signed-in PAC pilots only (like other pilots' photos). Nothing private is shown: no email, Discord, VATSIM or
# IVAO details, wallet or settings; just what a crew room would know about a colleague.
@app.get("/api/pilots")
def pilots_roster():
    with db() as con:
        rows = [dict(r) for r in con.execute("SELECT id, name, hub, status, joined, staff, country, location FROM pilots ORDER BY id")]
        last = {r[0]: r[1] for r in con.execute(
            "SELECT pilot_id, MAX(filed_at) FROM pireps WHERE demo=0 AND review_status='Accepted' GROUP BY pilot_id")}
    out = []
    for r in rows:
        car = va.career(r["id"])
        prof = load_profile(r["id"])
        out.append({"pilot_id": r["id"], "name": r["name"], "rank": car["rank"], "hours": car["hours"], "flights": car["flights"],
                    "avg_score": car.get("avg_score"), "base": r["hub"] or "", "location": r["location"] or va.pilot_location(r["id"]),
                    "country": r["country"] or "", "status": r["status"] or "Active", "staff": bool(r["staff"]),
                    "joined": r["joined"], "last_flight": last.get(r["id"]), "photo": prof.get("photo") or "/static/pilot-photo-default.svg"})
    return jsonify({"pilots": out})


@app.get("/api/pilots/<pid>")
def pilot_page(pid):
    pid = str(pid or "").upper()
    with db() as con:
        row = con.execute("SELECT id, name, hub, status, joined, staff, country, location FROM pilots WHERE id=?", (pid,)).fetchone()
    if not row:
        return jsonify({"error": "There's no PAC pilot with that ID."}), 404
    row = dict(row)
    prof = with_rating_families(with_flair(load_profile(pid)))
    keep = ("pilot_id", "name", "rank", "title", "callsign", "base", "secondary_base", "member_since", "bio", "photo",
            "credentials", "type_ratings", "flair", "roles")
    car = va.career(pid)
    st = va.stats(pid)
    return jsonify({
        "profile": {k: prof.get(k) for k in keep},
        "career": {k: car.get(k) for k in ("rank", "rank_index", "appointed", "hours", "pac_hours", "transfer_hours", "avg_score",
                                           "flights", "checkride", "next")},
        "stats": profile_stats(pid, recent_n=10),
        "map": {"routes": st["routes"], "airports": st["airports"]},
        "collection": {k: st["collection"][k] for k in ("airports", "countries", "continents")},
        "awards": [b for b in va.badges(pid, include_art=True, operation_patches=(prof.get("flair") or {}).get("relief_patches"))
                   if b.get("earned")],
        "status": row["status"] or "Active", "staff": bool(row["staff"]), "country": row["country"] or "",
        "location": row["location"] or va.pilot_location(pid), "joined": row["joined"],
        "you": pid == va.current_pilot_id(),
    })


@app.post("/api/profile/photo")
def upload_photo():
    f = request.files.get("photo")
    if not f or f.mimetype not in PHOTO_EXTS:
        return jsonify({"error": "Choose a PNG, JPEG or WebP image."}), 400
    data = f.read()
    if len(data) > 8 * 1024 * 1024:
        return jsonify({"error": "That image is over 8 MB. Choose a smaller one."}), 400
    pid = _profile_pid()
    for old in list(_photo_glob(pid)):
        old.unlink()
    if pid == founder_pid():
        (DATA / f"pilot_photo{PHOTO_EXTS[f.mimetype]}").write_bytes(data)
        url = f"/api/profile/photo?v={int(time.time())}"
    else:
        PROFILES_DIR.mkdir(exist_ok=True)
        (PROFILES_DIR / f"{pid}-photo{PHOTO_EXTS[f.mimetype]}").write_bytes(data)
        url = f"/api/profile/photo?pilot={pid}&v={int(time.time())}"
    p = load_profile(pid)
    p["photo"] = url
    save_profile_for(pid, p)
    return jsonify({"photo": p["photo"]})


@app.get("/api/profile/photo")
def serve_photo():
    """The founder's photo is public (it's on the home page); other pilots' photos are for members."""
    import auth
    pid = str(request.args.get("pilot") or "").upper() or founder_pid()
    if pid != founder_pid():
        if not auth.current():
            return jsonify({"error": "Please sign in.", "signin": True}), 401
        pid = _profile_pid(pid)
    for f in _photo_glob(pid):
        return send_from_directory(f.parent, f.name, max_age=0)
    if pid != founder_pid():
        return send_from_directory(app.static_folder, "pilot-photo-default.svg")
    return send_from_directory(app.static_folder, "pilot-photo.jpg")


@app.delete("/api/profile/photo")
def reset_photo():
    pid = _profile_pid()
    for old in list(_photo_glob(pid)):
        old.unlink()
    p = load_profile(pid)
    p["photo"] = DEFAULT_PROFILE["photo"] if pid == founder_pid() else "/static/pilot-photo-default.svg"
    save_profile_for(pid, p)
    return jsonify({"photo": p["photo"]})


# ---------------------------------------------------------------- routes
STAGING = __import__("site_mode").staging()


@app.after_request
def no_stale_app_files(resp):
    if request.path in {"/static/app.js", "/static/app.css", "/static/problem-reports.js",
                        "/static/theme-loadsheet.css", "/static/usability.css", "/static/navigation.css"}:
        resp.headers["Cache-Control"] = "no-cache"  # revalidate scripts and styles shared by Staff changes
    elif request.path.startswith("/static/") and request.args.get("v") and resp.status_code == 200:
        # Other versioned static assets keep their long lifetime.
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif request.path in ("/", "/dispatch") or request.path.endswith(("index.html", "dispatch.html")):
        resp.headers["Cache-Control"] = "no-cache"  # always revalidate, so an update shows up on the next load
    elif request.path.startswith(("/static/fonts/", "/static/ranks/", "/static/partners/", "/static/vendor/", "/static/illustrations/",
                                  "/static/tools/")) and resp.status_code == 200:
        resp.headers["Cache-Control"] = "public, max-age=604800"   # fonts, map library, rank insignia and partner logos rarely change
    if STAGING:
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"      # the test copy never shows up in search results
        if resp.status_code == 200 and resp.mimetype == "text/html":
            _mark_test_page(resp)
    return resp


TEST_BANNER = ('<div id="pac-test-banner" style="position:fixed;left:0;right:0;bottom:0;z-index:2147483647;'
               'background:#b45309;color:#fff;font:600 13px/1.3 system-ui,sans-serif;text-align:center;'
               'padding:6px 12px calc(6px + env(safe-area-inset-bottom,0px));pointer-events:none">'
               'TEST SITE · changes here never reach pac-va.com, and nothing is sent to Discord, email or Hoppie</div>')


def _mark_test_page(resp):
    """On the test copy, every page says so: a strip along the bottom and [TEST] in the tab title."""
    resp.direct_passthrough = False            # static pages are streamed from disk; read them so they can be marked
    html = resp.get_data(as_text=True)
    if "pac-test-banner" in html:
        return
    html = html.replace("<title>", "<title>[TEST] ", 1)
    html = html.replace("</body>", TEST_BANNER + "</body>", 1) if "</body>" in html else html + TEST_BANNER
    resp.set_data(html)


class BookingConflict(ValueError):
    pass


class BookingStorageBusy(RuntimeError):
    """The reservation write failed and has been rolled back."""


@contextmanager
def booking_writer():
    """Translate contention only after the transaction has been unwound."""
    try:
        with closing(db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            yield con
    except sqlite3.OperationalError as exc:
        if not otto.busy_error(exc):
            raise
        app.logger.warning("Booking writer rolled back sqlite=%s", getattr(exc, "sqlite_errorname", "busy"))
        raise BookingStorageBusy() from exc


@app.errorhandler(BookingStorageBusy)
def booking_storage_busy(error):
    return jsonify(error="The logbook is busy. No booking change was saved. Try again shortly.",
                   state="database_busy"), 503, {"Retry-After": "1"}


@app.errorhandler(BookingConflict)
def booking_conflict(error):
    return jsonify({"error": str(error)}), 409


@app.errorhandler(Exception)
def api_error(e):
    from werkzeug.exceptions import HTTPException
    import traceback
    if isinstance(e, HTTPException):
        if request.path.startswith("/api/"):
            return jsonify({"error": f"{e.code} {e.name}: {request.path}"}), e.code
        return e
    if (isinstance(e, sqlite3.OperationalError) and otto.busy_error(e)
            and request.method in ("GET", "HEAD") and request.path.startswith("/api/")):
        app.logger.warning("Logbook contention endpoint=%s sqlite=%s", request.endpoint,
                           getattr(e, "sqlite_errorname", "busy"))
        return jsonify(error="The logbook is busy. Try again shortly.", state="database_busy"), 503, {"Retry-After": "1"}
    if isinstance(e, sqlite3.OperationalError) and otto.busy_error(e) and request.endpoint == "acars_app_start":
        app.logger.warning("ACARS start contention outside transaction sqlite=%s", getattr(e, "sqlite_errorname", "busy"))
        return acars_start_unavailable()
    traceback.print_exc()
    msg = f"Server error in {request.path}: {type(e).__name__}: {e}. Details are in the ACARS console window."
    if request.path.startswith("/api/"):
        return jsonify({"error": msg}), 500
    return msg, 500


@app.get("/")
def index():
    wordmark = holiday_preferences()["header_wordmark"]
    if wordmark == DEFAULT_WORDMARK:
        return send_from_directory(app.static_folder, "index.html", max_age=0)
    html = (Path(app.static_folder) / "index.html").read_text(encoding="utf-8")
    html = html.replace(f'id="siteBrandLogo" src="{DEFAULT_WORDMARK}"',
                        f'id="siteBrandLogo" src="{wordmark}"', 1)
    return app.response_class(html, mimetype="text/html", headers={"Cache-Control": "no-store"})


@app.get("/media/holiday-logo/<logo_id>")
def holiday_logo_image(logo_id):
    with closing(db()) as con:
        logo = con.execute("SELECT image, revision FROM holiday_logos WHERE id=?", (logo_id,)).fetchone()
    if logo is None:
        abort(404)
    response = send_file(io.BytesIO(logo["image"]), mimetype="image/png", max_age=0,
                         etag=f'holiday-{logo_id}-{logo["revision"]}')
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.post("/api/staff/holiday-logos")
def save_holiday_logo():
    if not auth.is_staff() or request.headers.get("Sec-Fetch-Site") == "cross-site":
        return jsonify(error="Use the staff Holiday themes page."), 403
    if (request.content_length or 0) > holiday_logos.MAX_UPLOAD_BYTES + 64 * 1024:
        return jsonify(error="Choose a logo under 5 MB."), 400
    name = request.form.get("name", "").strip()
    if not 1 <= len(name) <= 60:
        return jsonify(error="Enter a theme name of 1 to 60 characters."), 400
    file = request.files.get("image")
    if file is None:
        return jsonify(error="Choose a transparent PNG or WebP."), 400
    if any(name.casefold() == label.casefold() for label, _ in HOLIDAY_THEMES.values()):
        return jsonify(error="That name belongs to a built-in theme."), 409
    try:
        image = holiday_logos.decode(file.stream)
    except ValueError as e:
        return jsonify(error=str(e)), 400
    logo_id = request.form.get("id") or None
    try:
        with closing(db()) as con, con:
            if not holiday_logos.upload(con, logo_id, name, image):
                return jsonify(error="That uploaded logo could not be found."), 404
    except sqlite3.IntegrityError:
        return jsonify(error="A logo already uses that theme name."), 409
    return jsonify(holiday_preferences())


@app.delete("/api/staff/holiday-logos/<logo_id>")
def delete_holiday_logo(logo_id):
    if not auth.is_staff() or request.headers.get("Sec-Fetch-Site") == "cross-site":
        return jsonify(error="Use the staff Holiday themes page."), 403
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        uploaded = holiday_logos.assets(con)
        if logo_id not in uploaded:
            return jsonify(error="That uploaded logo could not be found."), 404
        rows = scheduled_holidays(con, None, {**HOLIDAY_THEMES, **uploaded})
        if any(row["theme"] == logo_id for row in rows):
            return jsonify(error="Remove this logo from the schedule and save the schedule before deleting it."), 409
        con.execute("DELETE FROM holiday_logos WHERE id=?", (logo_id,))
    return jsonify(holiday_preferences())


@app.get("/static/app.js")
def app_js():
    """The site's script, joined from its pieces in static/app/ (see app_bundle.py)."""
    import app_bundle
    text, etag = app_bundle.source()
    resp = app.response_class(text, mimetype="text/javascript")
    resp.set_etag(etag)
    return resp.make_conditional(request)


ACADEMY_DIR = Path(app.static_folder) / "academy"


@app.get("/academy")
def academy_redirect():
    """PAC Academy: the 737-800 lessons and PAC's startup flow (a public page)."""
    from flask import redirect
    return redirect("/academy/", code=301)


@app.get("/static/academy/")
def academy_old_address():
    """The Academy's first address: forward to the real one."""
    from flask import redirect
    return redirect("/academy/", code=301)


@app.get("/academy/")
def academy_page():
    return send_from_directory(ACADEMY_DIR, "index.html", max_age=0)


@app.get("/academy/<path:name>")
def academy_file(name):
    return send_from_directory(ACADEMY_DIR, name, max_age=0 if name in ("pac-sample-awb.pdf", "pac-sample-manifest.pdf") else 86400)


SITE_URL = "https://pac-va.com"


@app.get("/robots.txt")
def robots_txt():
    """Search engines may read the public pages; the API and dispatch paperwork are not for indexing.
    The test copy (staging) is not for indexing at all."""
    if __import__("site_mode").staging():
        return app.response_class("User-agent: *\nDisallow: /\n", mimetype="text/plain")
    body = f"User-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /dispatch\n\nSitemap: {SITE_URL}/sitemap.xml\n"
    return app.response_class(body, mimetype="text/plain", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/sitemap.xml")
def sitemap_xml():
    today = time.strftime("%Y-%m-%d", time.gmtime())
    urls = [("/", "daily", "1.0"), ("/academy/", "monthly", "0.8")]
    items = "".join(f"<url><loc>{SITE_URL}{u}</loc><lastmod>{today}</lastmod><changefreq>{c}</changefreq><priority>{pr}</priority></url>"
                    for u, c, pr in urls)
    body = f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{items}</urlset>\n'
    return app.response_class(body, mimetype="application/xml", headers={"Cache-Control": "public, max-age=86400"})


_STATIC_ESTIMATES = {}   # bootstrap: freight estimates for routes and tour legs, reused while they stay the same


@app.get("/api/bootstrap")
def bootstrap():
    import auth
    if not auth.current():  # visitors: what the public pages need, nothing personal
        prof = load_profile(founder_pid())
        return jsonify({"guest": True, "missions": [], "legacy_crew_operators": LEGACY_OPERATORS, "fleet": serialize_fleet(), "divisions": DIVISIONS, "settings": {}, "phases": PHASES, "hubs": __import__("hubs").names(), "booking": None,
                        "routes": [], "cargo_types": CARGO_TYPES, "airframes": va.airframes(), "tour_legs": [], "tours": va.programme_snapshot().tours,
                        "featured": va.featured_routes(), "active_events": va.active_events(), "career": None, "ranks": va.ranks_effective(),
                        "checkride_id": va.CHECKRIDE_ID, "tour_progress": None, "rotations": va.programme_snapshot().rotations, "rotation_progress": None, "live_public": bool(settings().get("live_map_public")),
                        "profile": {k: prof.get(k) for k in ("name", "first_name", "last_name", "title", "photo", "pilot_id", "bio", "rank") if k in prof}})
    pid = va.current_pilot_id()
    failed = []

    def part(name, fn, default):
        """One section of the start-up data. If it fails, log why and send the rest, so one bad record can't blank the site."""
        try:
            return fn()
        except Exception:
            import traceback
            print(f"bootstrap: {name} failed for {pid}\n{traceback.format_exc()}", flush=True)
            failed.append(name)
            return default

    rules = public_settings()

    def load_estimates(missions):
        return [volume.with_mission_load_estimate(m, rules) for m in missions]

    def static_estimates(name, items, signature=None):
        # The 1,000+ scheduled routes and the tour legs don't change between page loads, but working out each one's
        # freight density took about a second per signed-in page load once volumetric loading came in. Worked out
        # once and reused until a route or the volumetric switch changes.
        context = None
        if name == "routes":
            context = g.scheduled_demand if hasattr(g, "scheduled_demand") else scheduled_context(rules)
        demand_key = (cargo_orders.SETTING if context is _PERSISTENT_CARGO_CONTEXT else
                      (context[0], context[1].revision, context[2]) if context else None)
        if signature is None:
            items = list(items)
            signature = hashlib.md5(json.dumps(items, sort_keys=True, default=str).encode()).hexdigest()
        key = volume.enabled(rules), demand_key, signature
        hit = _STATIC_ESTIMATES.get(name)
        if hit and hit[0] == key:
            return hit[1]
        if context:
            items = [scheduled_offer(route, context) for route in items]
        out = load_estimates(items)
        if context:
            for i, route in enumerate(out):
                demand = route.get("scheduled_demand")
                if demand:
                    # The dossier retrieves the full mixture and policy provenance when opened.
                    item = {key: value for key, value in route.items() if key != "cargo_density"}
                    item["scheduled_demand"] = {key: demand[key] for key in ("id", "operating_date")}
                    out[i] = item
        _STATIC_ESTIMATES[name] = (key, out)
        return out

    snapshot = va.programme_snapshot()
    offered_legs = (m for m in snapshot.legs.values() if m["programme_state"] == "published")
    with db() as con:
        scheduled_mode = dated.mode(con)["mode"]
        default_scheduling_model = schedules.model_policy(con)["default_scheduling_model"]
        soc_rotations_continuing = scheduled_mode == "legacy" and con.execute(
            "SELECT 1 FROM soc_rotation_instance WHERE rotation IS NOT NULL AND status IN ('active','review') LIMIT 1").fetchone() is not None
    routes = [r for r in ROUTES.values() if scheduled_mode == "legacy" or not dated.ordinary_route(r)]
    out = {"ofp_watch": part("ofp_watch", ofp_watch_status, None), "missions": part("missions", lambda: load_estimates(va.mission_board()), []),
           "legacy_crew_operators": LEGACY_OPERATORS, "fleet": serialize_fleet(), "divisions": DIVISIONS, "settings": rules, "phases": PHASES, "hubs": __import__("hubs").names(),
           "booking": part("booking", load_booking, None), "routes": part("routes", lambda: static_estimates("routes", routes), []),
           "scheduled_mode": scheduled_mode, "soc_rotations_continuing": soc_rotations_continuing, "scheduled_connectivity": (
               [dict(origin=r["origin"], destination=r["destination"], aircraft=r["aircraft"])
                for r in scheduled_connectivity()] if scheduled_mode == "soc" else None), "default_scheduling_model": default_scheduling_model, "cargo_types": CARGO_TYPES,
           "profile": part("profile", lambda: with_rating_families(with_flair(load_profile())), {}), "airframes": part("airframes", va.airframes, []),
           "tour_legs": part("tour legs", lambda: static_estimates("tour_legs", offered_legs, snapshot.signature), []), "tours": va.programme_snapshot().tours, "featured": part("featured", va.featured_routes, []),
           "active_events": part("events", va.active_events, []), "career": part("career", lambda: va.career(pid), {}),
           "ranks": va.ranks_effective(), "checkride_id": va.CHECKRIDE_ID,
           "tour_progress": part("tours", lambda: va.tour_progress(pid), {}),
           "rotations": va.programme_snapshot().rotations, "rotation_progress": part("rotations", lambda: va.rotation_progress(pid), {})}
    if failed:
        out["partial"] = failed
        resp = jsonify(out)
        resp.headers["X-PAC-No-Cache"] = "1"   # a degraded answer must not be served again from the short cache
        return resp
    return jsonify(out)


STAFF_ONLY_SETTINGS = ("discord_webhook", "discord_departures", "discord_arrivals",  # changed through their own staff pages only
                       *acmi.DEFAULT_SETTINGS, dated.POLICY_SETTING, cargo_orders.SETTING, cargo_daily.SETTING, warehouse_pressure.SETTING, cargo_daily.ORDINARY,
                       cargo_daily.STRATEGIC, cargo_departures.SETTING, cargo_retention.SETTING,
                       "mail_from", "mail_from_name", "mail_reply_to", "smtp_host", "smtp_port", "smtp_security",
                       "smtp_user", "smtp_pass", "mail_auto_welcome", "mail_auto_decline")


AIRFRAME_ID_RE = re.compile(r"(\d{1,12}_\d{6,16})")


SIMS = ("MSFS", "X-Plane")


def _airframe_map(v):
    """A pilot's saved airframe for one type, per simulator. Older saves were one ID for both."""
    if isinstance(v, str):
        return {sim: v for sim in SIMS}
    return {k: x for k, x in (v or {}).items() if k in SIMS and x} if isinstance(v, dict) else {}


@app.post("/api/my/airframes")
def save_my_airframe():
    """A pilot's own SimBrief airframes for one PAC aircraft type, one per simulator (e.g. the PMDG 777F in MSFS and
    the FlightFactor 777F in X-Plane). PAC's buttons plan with the one for the sim they're planning for; the OFP still
    has to be for that aircraft type. An empty box goes back to PAC's default for that sim."""
    b = request.json or {}
    code = str(b.get("type") or "")
    if code not in FLEET:
        return jsonify({"error": "That isn't a PAC aircraft type."}), 400
    given = b.get("airframes") if isinstance(b.get("airframes"), dict) else {sim: b.get("airframe") for sim in SIMS}
    clean = {}
    for sim in SIMS:
        raw = str(given.get(sim) or "").strip()
        m = AIRFRAME_ID_RE.search(raw)
        if raw and not m:
            return jsonify({"error": f"{sim}: paste the airframe's Internal ID from SimBrief (two numbers joined by an underscore, like "
                                     "277074_1793915409207), or its share link that ends in that ID."}), 400
        if m:
            clean[sim] = m.group(1)
    pid = va.current_pilot_id()
    with db() as con:
        _, prefs = _pilot_prefs(pid, con)
        mine = prefs.get("simbrief_airframes") if isinstance(prefs.get("simbrief_airframes"), dict) else {}
        mine = {k: _airframe_map(v) for k, v in mine.items()}
        if clean:
            mine[code] = clean
        else:
            mine.pop(code, None)
        prefs["simbrief_airframes"] = mine
        con.execute("UPDATE pilots SET prefs=? WHERE id=?", (json.dumps(prefs), pid))
    return jsonify({"ok": True, "simbrief_airframes": mine})


@app.get("/api/my/simbrief-setup")
def my_simbrief_setup():
    """My SimBrief setup on the pilot's profile: each type they fly or have set up, the airframe their plans use, and
    what their latest imported plan showed about it (see airframe_check)."""
    pid = va.current_pilot_id()
    if not pid:
        return jsonify({"error": "Sign in to see your SimBrief setup."}), 401
    with db() as con:
        _, prefs = _pilot_prefs(pid, con)
        flown = {r["aircraft"]: r["n"] for r in con.execute(
            "SELECT aircraft, COUNT(*) n FROM pireps WHERE pilot_id=? AND demo=0 GROUP BY aircraft", (pid,))}
    mine = prefs.get("simbrief_airframes") if isinstance(prefs.get("simbrief_airframes"), dict) else {}
    mine = {k: _airframe_map(v) for k, v in mine.items()}
    checks = prefs.get("airframe_checks") if isinstance(prefs.get("airframe_checks"), dict) else {}
    booking = load_booking() or {}
    codes = [c for c in FLEET if c in flown or c in mine or c in checks or c == booking.get("aircraft")]
    rows = []
    for c in codes:
        ac, sheet = FLEET[c], va.simbrief_sheet(c) or {}
        chk = checks.get(c)
        saved = mine.get(c) or {}
        if chk and chk.get("airframe_id") and saved and chk["airframe_id"] not in saved.values():
            chk = dict(chk, stale=True)      # planned with an airframe they've since replaced: check it again
        rows.append({"code": c, "name": ac["name"], "icao": ac.get("icao"), "flights": flown.get(c, 0), "retired": bool(ac.get("retired")),
                     "sims": [z for z in SIMS if z in (ac.get("sim") or "MSFS")], "airframes": saved,
                     "pac_airframe": ac.get("simbrief_airframe") or "", "pac_airframe_xp": ac.get("simbrief_airframe_xp") or "", "simbrief_type": ac.get("simbrief_type") or ac.get("icao"),
                     "spec": {k: sheet.get(k) for k in ("oew_lbs", "mzfw_lbs", "max_payload_lbs")}, "check": chk})
    order = {"capped": 0, "heavy": 1, "short": 2}
    rows.sort(key=lambda r: (order.get((r["check"] or {}).get("status"), 3), -r["flights"], r["name"]))
    ps = pilot_settings(pid=pid)
    return jsonify({"simbrief": {"username": ps.get("simbrief_username") or "", "userid": ps.get("simbrief_userid") or ""},
                    "rows": rows, "types": [{"code": c, "name": a["name"]} for c, a in FLEET.items() if not a.get("retired") and c not in codes]})


@app.post("/api/settings")
def save_settings():
    """A pilot's own settings go on their pilot record. The airline's settings (rules, economics, the founder's
    pilot ID…) are for staff only."""
    import auth
    import staff_features
    b = request.json or {}
    if not isinstance(b, dict):
        return jsonify(error="Submit a settings object."), 400
    pid = va.current_pilot_id()
    airline = [k for k in DEFAULT_SETTINGS if k in b and k not in PERSONAL_SETTINGS and k not in STAFF_ONLY_SETTINGS]
    if set(b) & {cargo_orders.SETTING, cargo_daily.SETTING, warehouse_pressure.SETTING, cargo_daily.ORDINARY,
                 cargo_daily.STRATEGIC, cargo_departures.SETTING, cargo_retention.SETTING, commodity_catalog.SETTING, cargo_tariffs.SETTING, cargo_supply.AVAILABILITY_SETTING,
                 cargo_supply.ALLOCATION_SETTING, cargo_network.DISPATCH_SETTING}:
        return jsonify(error="Use Staff Feature Management to change cargo activation settings."), 403
    if airline and not auth.is_staff():
        return jsonify({"error": "That's for staff only."}), 403
    if "holiday_themes" in airline and request.headers.get("Sec-Fetch-Site") == "cross-site":
        return jsonify(error="Use the staff Holiday themes page."), 403
    if "fuel_economy" in b or "fuel_variability" in b or aircraft_fuel.ACCOUNTING_SETTING in b:
        return jsonify(error="Use the staff Fuel economy page."), 403
    if "fuel_price_gal" in airline:
        if request.headers.get("Sec-Fetch-Site") == "cross-site":
            return jsonify(error="Use the PAC settings page."), 403
        try:
            b["fuel_price_gal"] = fuel_pricing.number(b["fuel_price_gal"], "a manual fuel price", 0.5, 10)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
    if "cargo_intermediate_rollover_enabled" in b or cargo_management.KEY in b or "cargo_market_participation" in b:
        return jsonify(error="Use the authoritative Staff cargo controls."), 403
    if set(b) & {"cargo_orders_hub_target", "cargo_orders_station_target", "cargo_orders_stations"}:
        return jsonify(error="Use Staff Cargo Demand Management to change legacy targets."), 403
    if "directional_cargo_demand" in airline and type(b["directional_cargo_demand"]) is not bool:
        return jsonify({"error": "Use a Boolean value for directional cargo demand."}), 400
    if "technical_stop_policy" in airline:
        try:
            b["technical_stop_policy"] = technical_stops.validate(b["technical_stop_policy"], AIRPORTS)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
    if "auto_ferry_enabled" in airline and type(b["auto_ferry_enabled"]) is not bool:
        return jsonify({"error": "Choose whether automatic repositioning is enabled."}), 400
    if "auto_ferry_max_legs" in airline:
        legs = b["auto_ferry_max_legs"]
        if type(legs) is not int or not 1 <= legs <= ferry_routes.MAX_LEGS:
            return jsonify({"error": f"Enter a whole number from 1 to {ferry_routes.MAX_LEGS} for maximum ferry legs."}), 400
    if "auto_ferry_cost_multiplier" in airline:
        factor = b["auto_ferry_cost_multiplier"]
        if type(factor) not in (int, float) or not system_flights.MIN_COST_MULTIPLIER <= factor <= system_flights.MAX_COST_MULTIPLIER:
            return jsonify({"error": f"Enter a company ferry cost multiplier from {system_flights.MIN_COST_MULTIPLIER} to {system_flights.MAX_COST_MULTIPLIER}."}), 400
    if "charter_reservation_factor" in airline:
        try:
            factor = float(b["charter_reservation_factor"])
            if not math.isfinite(factor) or factor < 0:
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            return jsonify({"error": "Use a finite, nonnegative charter reservation factor."}), 400
        b["charter_reservation_factor"] = factor
    with db() as con:
        if "holiday_themes" in airline:
            if not con.in_transaction:
                con.execute("BEGIN IMMEDIATE")
            try:
                rows = holiday_schedule(b["holiday_themes"], {**HOLIDAY_THEMES, **holiday_logos.assets(con)})
            except ValueError as e:
                return jsonify(error=str(e)), 400
            holiday_logos.save_schedule(con, rows)
            airline.remove("holiday_themes")
        _, prefs = _pilot_prefs(pid, con)
        for k in PERSONAL_SETTINGS:
            if k == "simbrief_username" or k not in b:
                continue
            v = clean_text(b[k], 60)
            if k in ("vatsim_cid", "ivao_vid", "simbrief_userid"):
                v = re.sub(r"\D", "", v)
            if k == "map_style" and v not in ("dark", "light", "street", "satellite", "offline"):
                v = "dark"
            if k == "landing_headline" and v not in ("fpm", "g"):
                v = "fpm"
            prefs[k] = v
        con.execute("UPDATE pilots SET prefs=? WHERE id=?", (json.dumps(prefs), pid))
        if "simbrief_username" in b:      # SimBrief is per pilot, so it lives on the pilot's record
            con.execute("UPDATE pilots SET simbrief=? WHERE id=?", (clean_text(b["simbrief_username"], 60), pid))
        # Serialize atomic policy publication with Shop's BEGIN IMMEDIATE.
        # A confirmation can see the previous settings or the new settings,
        # but a Staff save cannot publish between its checks and commit.
        if airline:
            s = settings()
            previous = s.copy()
            for k in airline:
                if k in ("si_va_key", "discord_bot_token") and not str(b[k] or "").strip():
                    continue                      # a blank key box means "keep the saved key"
                s[k] = str(b[k]).strip() if k in ("si_va_key", "si_coupon", "si_dispatcher_freq", "discord_bot_token", "discord_guild") else b[k]
            if ("conflict_zones_enabled" in airline
                    and conflict_zones.enabled(s) != conflict_zones.enabled(previous)):
                airspace_policy.audit(con, auth.current_id(), "enforcement",
                                      {"enabled": conflict_zones.enabled(s)})
            staff_features.audit_change(con, auth.current_id(), previous, s, set(airline), "Existing PAC settings workflow")
            save_json(SETTINGS_PATH, s)
            if PROFILE_PATH.exists() and "pilot_id" in airline:
                p = load_json(PROFILE_PATH, {})
                p["pilot_id"] = s["pilot_id"]
                save_json(PROFILE_PATH, p)
    return jsonify(public_settings())


@app.post("/api/simbrief/apicode")
def simbrief_apicode():
    """Signs one SimBrief API request (SimBrief's own scheme: md5 of the key and the request) so the pilot's browser
    can open SimBrief's generator window. Returns the plan id SimBrief will save it under."""
    import hashlib
    key = simbrief_api_key()
    if not key:
        return jsonify({"error": "One-click OFP generation isn't set up on this site."}), 404
    b = request.json or {}
    orig, dest, typ = (str(b.get(k) or "").strip().upper() for k in ("orig", "dest", "type"))
    out = str(b.get("outputpage") or "")[:200]
    try:
        ts = int(b.get("timestamp"))
    except (TypeError, ValueError):
        return jsonify({"error": "Missing timestamp."}), 400
    if not (re.fullmatch(r"[A-Z0-9]{3,4}", orig) and re.fullmatch(r"[A-Z0-9]{3,4}", dest) and (re.fullmatch(r"[A-Z0-9]{2,8}", typ) or re.fullmatch(r"\d{1,12}_\d{6,16}", typ))):   # type code or custom airframe ID
        return jsonify({"error": "Check the departure, arrival and aircraft type."}), 400
    if abs(ts - time.time()) > 3600:
        return jsonify({"error": "Your computer's clock looks wrong. Fix the time and try again."}), 400
    code = hashlib.md5((key + orig + dest + typ + str(ts) + out).encode("utf-8")).hexdigest()
    ofp_id = f"{ts}_{hashlib.md5((orig + dest + typ).encode('utf-8')).hexdigest().upper()[:10]}"
    return jsonify({"apicode": code, "ofp_id": ofp_id})


@app.post("/api/ofp/import")
def import_ofp():
    body = request.json or {}
    try:
        mission = resolve_mission(body)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    try:
        ofp = requested_ofp(body)
    except (ValueError, ET.ParseError, TypeError, AttributeError) as e:
        return jsonify({"error": str(e)}), 400
    ac_code = mission["aircraft"][0] if mission.get("charter") else body.get("aircraft")
    if not isinstance(ac_code, str) or ac_code not in FLEET:
        return jsonify(error="Choose the aircraft for this flight before importing its OFP."), 400
    if problem := ofp_aircraft_problem(ofp, ac_code):
        return jsonify(ofp=ofp, errors=[problem], warnings=[], aircraft=ac_code)
    rules = settings()
    wet_lease = volume.enabled(rules) and wet_lease_airframe(ac_code, body.get("airframe"))
    fitted = fit_mission(mission, ac_code, rules=rules, wet_lease=wet_lease)
    transfer_lbs = 0
    comparison = None
    reviewed = body.get("load_revision")
    unified = fitted.get(cargo_orders.SETTING)
    if reviewed or unified or body.get("cargo_transfer_ids"):
        try:
            if reviewed or unified:
                preview = dict(mission=fitted, aircraft=ac_code, airframe=(body.get("airframe") or "").upper() or None,
                               flight_number=fitted["id"], requested_at=time.time(), ofp=ofp,
                               manifest_seed=flight_manifest_seed(fitted, ac_code, body.get("manifest_seed")),
                               offload_units=offload_ids(body))
                preview = planning_cargo_preview(preview)
                selected, transfer_lbs = cargo_transfer_selection(body, fitted, ac_code, room=preview["cargo_room_lbs"])
                packed = build_dispatch_with_transfers(preview, selected, preliminary=True)
                check_planning_load_revision(reviewed, preview, packed)
                comparison = payload_comparison(ofp, packed)
            else:
                _, transfer_lbs = cargo_transfer_selection(body, fitted, ac_code, ofp)
        except ValueError as exc:
            if reviewed or unified:
                return jsonify(error=str(exc)), 409
            transfer_lbs = 0
    if comparison and (problem := payload_mismatch(comparison)):
        return jsonify(error=problem, payload_comparison=comparison), 409
    if transfer_lbs and not unified:
        fitted = dict(fitted, payload_lbs=int(fitted.get("payload_lbs") or 0) + transfer_lbs)
    errors, warnings = validate_ofp(ofp, fitted, ac_code)
    if comparison:
        ofp["payload_comparison"] = comparison
        if reviewed:
            ofp["reviewed_load_revision"] = reviewed
        try:
            candidate = dict(preview, ofp=ofp, reviewed_load_revision=reviewed)
            review_human_performance(candidate)
            if comparison["loaded_payload_lbs"] > candidate["cargo_room_lbs"]:
                errors.append("The reviewed cargo and ULD equipment exceed the available payload with this fuel plan. Review the fuel plan and aircraft limits.")
        except ValueError as exc:
            if not errors:
                errors.append(str(exc))
    # compare the plan with the load sheet the pilot actually has (its total includes ticked transfer freight and
    # leaves out units that didn't fit), not the mission's headline load (Rayman, 1 Dec 2026: a 40,877 lb load sheet
    # was checked against 52,800 lb, so the box said 12,815 lb was left behind instead of 892)
    try:
        sheet = int(float(body.get("loadsheet_lbs") or 0))
    except (TypeError, ValueError):
        sheet = 0
    if comparison:
        checked = dict(fitted, payload_lbs=comparison["loaded_payload_lbs"])
    else:
        checked = dict(fitted, payload_lbs=sheet) if 0 < sheet <= int(fitted.get("payload_lbs") or 0) + 500 else fitted
    check = airframe_check(ofp, checked, ac_code)
    own = checked.get("payload_lbs", 0) - transfer_lbs
    if check and transfer_lbs and check["status"] != "ok" and abs(check["carried"] - own) <= max(200, own * 0.02):
        # planned with the flight's own load only: the transfer freight was never sent to SimBrief, not an airframe limit
        check = dict(check, status="no_transfer", transfer=transfer_lbs)
    if check:
        ofp["airframe_check"] = check
        if check["status"] in ("capped", "heavy", "no_transfer"):    # the OFP card explains these in full, with the fix
            warnings = [w for w in warnings if not w.startswith("OFP payload ")]
        if not errors and check["status"] != "no_transfer":
            remember_airframe_check(ac_code, check, ofp, body.get("sim"))
    return jsonify({"ofp": ofp, "errors": errors, "warnings": warnings, "aircraft": ac_code})


def airframe_check(ofp, mission, code):
    """Did this OFP carry the load sheet's cargo, and if not, why? SimBrief quietly trims freight to the airframe's
    Max Cargo Weight, which airframes built from a passenger template set far below what a freighter carries (a 737-800
    template stops at 39,985 lb, about 11,000 lb short). The OFP prints the airframe's zero fuel weight limit, so:
      ok      the load went through (within 2% or 200 lb)
      capped  short, yet the aircraft still had room under its max ZFW: the airframe's cargo limit stopped it
      heavy   short because the airframe reached its max ZFW (its empty weight or ZFW limit differs from PAC's)
      short   short, and the OFP doesn't print the limits to say why
    Returns None when there's nothing to check (no cargo asked for, or none planned)."""
    ac = FLEET.get(code) or {}
    want = int(mission.get("payload_lbs") or 0)
    if ac.get("max_payload_lbs"):
        want = min(want, int(ac["max_payload_lbs"]))
    got = int(ofp.get("payload_lbs") or 0)
    if want <= 0 or got <= 0:
        return None
    zfw, max_zfw, oew = int(ofp.get("zfw_lbs") or 0), int(ofp.get("max_zfw_lbs") or 0), int(ofp.get("oew_lbs") or 0)
    out = {"requested": want, "carried": got, "short": max(want - got, 0), "zfw": zfw, "max_zfw": max_zfw, "oew": oew,
           "room": None, "suggest_max_cargo": None, "reg": ofp.get("registration") or "", "airframe_id": ofp.get("airframe_id") or ""}
    if want - got <= max(200, want * 0.02):
        out["status"] = "ok"
        return out
    if not (zfw and max_zfw):
        out["status"] = "short"
        return out
    out["room"] = max_zfw - zfw
    if out["room"] >= 1000:
        out["status"] = "capped"
        # the airframe's real limit is max ZFW minus its empty weight; never suggest more than that (Rayman, 1 Dec 2026:
        # the box said 52,800 "= 138,300 - 87,375", which is 50,925). With a heavier empty weight than PAC's the full
        # load won't fit even after the fix: say how much will.
        # and never more than the type's published max payload (PAC's official limit; for the 737-800BCF that's 44,000 lb,
        # what the PMDG aircraft's loader takes, inside Boeing's 47,300 lb max structural payload)
        room_for = max_zfw - oew if oew and max_zfw > oew else want
        out["suggest_max_cargo"] = min(room_for, int(ac["max_payload_lbs"])) if ac.get("max_payload_lbs") else room_for
        out["fits"] = min(want, got + out["room"])
        out["still_short"] = want - out["fits"]
    else:
        out["status"] = "heavy"
    return out


def remember_airframe_check(code, check, ofp, sim=None):
    """Keep the latest check per type on the pilot's record, for My SimBrief setup on their profile."""
    pid = va.current_pilot_id()
    if not pid or code not in FLEET:
        return
    rec = dict(check, at=int(time.time()), sim=sim if sim in SIMS else "",
               route=f"{(ofp.get('origin') or {}).get('icao', '')}-{(ofp.get('destination') or {}).get('icao', '')}",
               name=str(ofp.get("aircraft_name") or "")[:60])
    try:
        with db() as con:
            _, prefs = _pilot_prefs(pid, con)
            checks = prefs.get("airframe_checks") if isinstance(prefs.get("airframe_checks"), dict) else {}
            checks[code] = rec
            prefs["airframe_checks"] = checks
            con.execute("UPDATE pilots SET prefs=? WHERE id=?", (json.dumps(prefs), pid))
    except Exception:
        pass      # a missed check is only a missed hint on the profile; never fail the import for it


@app.post("/api/booking")
@releases.serialized
def create_booking():
    if load_booking():
        return jsonify({"error": "You already hold a mission. Cancel it or fly it before requesting another."}), 409
    body = request.json or {}
    if body.get('training') is not None:
        try:return jsonify(va.training.book(va, body['training'], body.get('ofp'), globals()))
        except ValueError as e:return jsonify({'error':str(e)}),409
    try:
        m = resolve_mission(body)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    offered_revision = body.get("programme_revision")
    if offered_revision is not None and offered_revision != m.get("programme_revision"):
        return jsonify(error="This tour or rotation changed. Refresh the mission board."), 409
    if "bring_home_instance" in body and (m.get("bring_home") is not True
            or m.get("bring_home_instance") != body["bring_home_instance"]):
        return jsonify({"error": "This assignment changed or expired. Refresh the mission board."}), 409
    # Instance validation is independent of Shop withdrawal eligibility: a
    # protected ferry must still be bookable under its normal booking rules.
    regular_ferry = m.get("job_kind") == "ferry" and not m.get("bring_home") and not m.get("heavy_check")
    if (("ferry_instance" in body or (regular_ferry and m.get("ferry_instance") is not None))
            and (not regular_ferry or m.get("ferry_instance") != body.get("ferry_instance"))):
        return jsonify({"error": "This assignment changed or expired. Refresh the mission board."}), 409
    ac = body.get("aircraft")
    if m.get("charter"):
        ac = m["aircraft"][0]
    if ac not in FLEET:
        return jsonify({"error": "Pick an aircraft from the fleet."}), 400
    heritage = None
    reg_in = (body.get("airframe") or "").upper() or None
    if FLEET[ac].get("retired"):
        if not heritage_types(ac):
            return jsonify({"error": f"The {FLEET[ac]['name']} has been retired from the PAC fleet."}), 400
        # heritage: the pilot flies the old type, on a real tail of a modern type it stands in for
        with db() as con:
            row = con.execute("SELECT type FROM airframes WHERE reg=?", (reg_in,)).fetchone() if reg_in else None
        tail = row["type"] if row else (body.get("tail_type") if body.get("tail_type") in heritage_types(ac) else heritage_types(ac)[0])
        why = heritage_problem(m, ac, tail)
        if why:
            return jsonify({"error": why}), 400
        heritage = {"tail_type": tail}
    rules = settings()
    scheduled = m.get("soc") or m.get("soc_basic")
    if rotation := m.get("soc_rotation"):
        if body.get("rotation_version") != rotation["version"]:
            return jsonify(error="This rotation changed. Reopen it on the Schedule Network."), 409
        if rotation["registration"] and reg_in != rotation["registration"]:
            return jsonify(error=f"Continue with {rotation['registration']} on this rotation."), 409
    if scheduled:
        if type(body.get("soc_revision")) is not int or body["soc_revision"] != scheduled["rev"]:
            return jsonify(error="This scheduled service changed. Reopen it on the Schedule Network."), 409
        rules = dict(rules, enforce_airframes=True)
    equipment = heritage["tail_type"] if heritage else ac
    if dated.ordinary_route(m):
        fleet = schedule_fleet()
        problem = scheduled_aircraft.type_problem(m, equipment, globals(), scheduled_aircraft.estimator(globals(), fleet),
                                                  fleet=fleet)
        if problem:
            return jsonify(error=problem), 400
    # eligibility, rank, rating and the tail are checked on the type the tail belongs to
    err, frame = va.check_booking(m, equipment, reg_in, rules)
    if err:
        return jsonify({"error": err}), 400
    if heritage and not frame:   # the whole point: a real fleet tail flies it, whatever the airframe rule says
        names = " or ".join(FLEET[t]["name"] for t in heritage_types(ac))
        return jsonify({"error": f"A heritage flight needs a {names} tail: pick one of PAC's airframes."}), 400
    offer = json.dumps(m, sort_keys=True) if booking_board_table(m) else None
    wet_lease = (frame or {}).get("ownership") == "wet_lease"
    m = fit_mission(m, ac, rules=rules, wet_lease=wet_lease)
    ofp = body.get("ofp")
    if ofp is not None and not isinstance(ofp, dict):
        return jsonify(error="The OFP must be a flight plan object."), 400
    if problem := ofp_aircraft_problem(ofp, ac):
        return jsonify(error=problem), 400
    takeoff_error = ofp_takeoff_weight_error(ofp)
    if takeoff_error:
        return jsonify({"error": takeoff_error}), 400
    planned_out = num((ofp or {}).get("departure_time_utc")) or (scheduled or {}).get("dep")
    zone = flight_zone(m, ofp, at=planned_out)
    if zone and not body.get("zone_ack"):   # restricted or caution airspace: the pilot confirms they understand first
        return jsonify({"error": zone["text"], "zone": zone, "needs_zone_ack": True}), 409
    fn = scheduled["number"] if scheduled else site_flight_number(ofp, m["id"])
    booking = {"mission": m, "aircraft": ac, "ofp": ofp, "flight_number": fn, "requested_at": time.time(),
               "airframe": frame["reg"] if frame else None}
    if rotation:
        booking["reserve_rotation"] = body.get("reserve_rotation") is True
    if heritage:
        booking["heritage"] = heritage
    if frame:
        booking["asset_id"] = frame["asset_id"]
    dist = gc_distance_nm(m["origin"]["lat"], m["origin"]["lon"], m["destination"]["lat"], m["destination"]["lon"])
    booking["cargo_accounting_version"] = cargo_revenue.VERSION
    with closing(db()) as con:
        booking["operating_terms"] = fleet_operating_terms(con, ac, FLEET[ac], frame)
    quote_rules = economic_rules(rules)
    try:
        booking.update(economics.booking_freight_terms(m, ac, FLEET, quote_rules, dist, wet_lease=wet_lease))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if zone:
        booking["conflict"] = zone
    # the preliminary load sheet the pilot reviewed: same units, positions and waybills on the release
    booking["manifest_seed"] = flight_manifest_seed(m, ac, body.get("manifest_seed"))
    if body.get("load_revision"):
        booking["reviewed_load_revision"] = body["load_revision"]
    if (ofp or {}).get("reviewed_load_revision") and ofp["reviewed_load_revision"] != booking.get("reviewed_load_revision"):
        return jsonify(error="The load sheet changed after OFP import. Review the load and import a matching OFP again."), 409
    if offload_ids(body):
        booking["offload_units"] = offload_ids(body)   # units the pilot left behind on the load sheet
    try:
        review_human_performance(booking)
        transfer_rows, _ = cargo_transfer_selection(body, m, ac, ofp, room=booking["cargo_room_lbs"])
        if m.get("scheduled_demand") and ofp and not body.get("demand_plan"):
            estimated = dict(booking, ofp=None)
            review_human_performance(estimated, preliminary=True)
            if not estimated["performance_plan"]["problem"]:
                preview = build_dispatch_with_transfers(estimated, transfer_rows, preliminary=True)
                expected = preview["weights"]["payload_lbs"]
                if abs((ofp.get("payload_lbs") or 0) - expected) > max(500, expected * .02):
                    raise ValueError("The OFP cargo differs from the current scheduled load. Reopen the route to review its cargo and generate a matching OFP.")
        booking["dispatch"] = build_dispatch_with_transfers(booking, transfer_rows)
    except ValueError as e:
        return jsonify({"error": str(e)}), 409
    # PAC stands at PAC's hubs: where to start, and where to expect to park on arrival
    _reg = booking.get("airframe")
    booking["dep_stand"] = va.assign_stand(m["origin"]["icao"], ac, fn, "dep", _reg)
    booking["arr_stand"] = va.assign_stand(m["destination"]["icao"], ac, fn, "arr", _reg)
    try:
        if (cargo_departures.enabled(rules) and body.get("cargo_transfer_ids") is None and not ofp
                and not booking.get("reviewed_load_revision") and not booking.get("offload_units")):
            commit_booking(booking, frame, rules, offer, supplement=True, selected=transfer_rows)
        else:
            commit_booking(booking, frame, rules, offer)
    except BookingStorageBusy as error:
        return booking_storage_busy(error)
    except ValueError as e:
        return jsonify({"error": str(e)}), 409
    start_ofp_watch(booking)
    return jsonify(booking)


def flight_zone(m, ofp=None, *, stop_at_restriction=False, at=None, end_at=None, con=None):
    """Assess the actual selected geometry, or use the great circle for an unplanned flight."""
    plan = ofp or {}
    if at is None:
        at = num(plan.get("departure_time_utc")) or time.time()
    rules = settings()
    if not conflict_zones.enabled(rules):
        return None
    if end_at is None:
        duration = plan.get("airborne_seconds") or 60 * (
            plan.get("est_block_min") or m.get("target_block_min") or 0)
        if not duration:
            a, b = m.get("origin") or {}, m.get("destination") or {}
            distance = plan.get("distance_nm") or m.get("distance_nm")
            if not distance and None not in (a.get("lat"), a.get("lon"), b.get("lat"), b.get("lon")):
                distance = gc_distance_nm(a["lat"], a["lon"], b["lat"], b["lon"])
            duration = (distance or 0) * 8  # approximate 450 kt when no schedule or OFP is available
        end_at = at + duration
    return conflict_zones.assess(m.get("origin"), m.get("destination"), plan.get("route_points"),
                                 rules, RESOURCE_DATA, stop_at_restriction=stop_at_restriction,
                                 at=at, end_at=end_at, con=con, persistent=True)


def otto_airspace_check(mission, route, **timing):
    return flight_zone(mission, route, stop_at_restriction=True, **timing)


@app.get("/api/conflict-zones")
def conflict_zones_api():
    """The switch and the active zones, so the website can tag flights; ?dep=&arr= assesses one route."""
    out = conflict_zones.public(settings(), persistent=True)
    if request.args.get("dep") and request.args.get("arr"):
        a, b = airport_obj(request.args["dep"].upper()), airport_obj(request.args["arr"].upper())
        if a and b:
            out["assessment"] = flight_zone({"origin": a, "destination": b})
    return jsonify(out)


@app.get("/api/conflict-zones/map")
def conflict_zones_map():
    """Restricted and caution areas as GeoJSON, drawn as a red and amber hatched overlay on PAC's maps."""
    r = jsonify(conflict_zones.geojson(settings(), RESOURCE_DATA, persistent=True, airports=AIRPORTS))   # country outlines ship with the code, not in pilot data
    r.headers["Cache-Control"] = "public, no-cache"
    return r


@app.get("/api/staff/conflict-zones")
def staff_conflict_zones():
    with closing(db()) as con:
        original = {row["id"]: row for row in airspace_policy.history(con) if row.get("legacy")}
    rows = []
    for defaults in conflict_zones.legacy_zones(settings()):
        row = original.get(defaults["id"])
        if row:
            defaults["level"] = "off" if row["state"] in ("disabled", "archived") else row["level"]
            defaults["pct"] = row["pct"]
        rows.append(defaults)
    return jsonify(enabled=conflict_zones.enabled(settings()), zones=rows)


@app.post("/api/staff/conflict-zones")
def staff_conflict_zones_save():
    # Older Staff clients can still manage the global switch. Legacy zone changes
    # are published as revisions through the same catalogue as the new editor.
    b = request.json or {}
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        s = settings(strict=True)
        now = time.time()
        if isinstance(b.get("zones"), dict):
            previous = {zone["id"]: zone for zone in airspace_policy.history(con) if zone.get("legacy")}
            requested = conflict_zones.legacy_zones(dict(s, conflict_zone_overrides=b["zones"]))
            for zone in requested:
                old = previous.get(zone["id"])
                if old is None or old["level"] == zone["level"] and old["pct"] == zone["pct"]:
                    continue
                state = "disabled" if zone["level"] == "off" else "published"
                airspace_policy.append(con, dict(old, level=zone["level"], pct=zone["pct"], effective=now),
                                       state, va.current_pilot_id(), "legacy_update")
        if "enabled" in b:
            active = bool(b["enabled"])
            if active != conflict_zones.enabled(s):
                airspace_policy.audit(con, va.current_pilot_id(), "enforcement", {"enabled": active})
                if active:
                    s["conflict_zones_since"] = now
                s["conflict_zones_enabled"] = active
                save_json(SETTINGS_PATH, s)
    return staff_conflict_zones()


def apply_conflict_zones(p, booking, rec):
    """At filing: restricted airports reject the flight, a track over restricted airspace goes to staff, caution earns
    hazard pay. Training and demo flights are left alone."""
    m_ = booking["mission"]
    if p.get("demo") or m_.get("training"):
        return p
    if (booking.get("requested_at") or 0) < (settings().get("conflict_zones_since") or 0):
        return p          # booked before the rules were switched on: it counts as it would have
    track = [[*x[:3], x[4] if len(x) > 4 else None]
             for x in (getattr(rec, "track", None) or []) if x and x[0] is not None]
    times = getattr(rec, "oooi", {}) or {}
    arrived = times.get("in") or times.get("on") or time.time()
    departed = times.get("out") or times.get("off") or booking.get("requested_at") or arrived
    dep_code = p.get("dep") or m_["origin"]["icao"]
    arr_code = p.get("arr") or ""
    dep = airport_obj(dep_code) or dict(m_["origin"], icao=dep_code)
    arr = airport_obj(arr_code) or {"icao": arr_code, "lat": rec.last.lat if rec.last else None,
                                    "lon": rec.last.lon if rec.last else None}
    rules = settings()
    z = conflict_zones.assess(dep, arr, track or None, rules, RESOURCE_DATA, at=departed, end_at=arrived,
                              recorded=True, persistent=True)
    planned = conflict_zones.airport_zone(p.get("planned_arr") or m_["destination"]["icao"],
                                        conflict_zones.zones(rules, at=arrived, persistent=True)) \
        if conflict_zones.enabled(rules) else None
    if planned and planned["level"] == "restricted" and not (z and z.get("restricted_airport")):
        z = {**(z or {}), "level": "restricted", "restricted_airport": True, "pct": 0,
             "zones": (z or {}).get("zones", []) + [{"id": planned["id"], "name": planned["name"], "level": "restricted"}],
             "text": f"Not authorized: {planned['name']} is restricted airspace for PAC."}
    if not z:
        return p
    p["conflict"] = z
    flags = list(p.get("flags") or [])
    uncertain = set(z.get("altitude_uncertain", ()))
    airport_ids = set(z.get("airports", ()))
    airport_restrictions = {zone["id"] for zone in z["zones"]
                            if zone["level"] == "restricted" and zone["id"] in airport_ids}
    if z.get("restricted_airport") and airport_restrictions and airport_restrictions <= uncertain:
        flags.append("Restricted airport assessment requires altitude review")
        if p.get("review_status") != "Rejected":
            p["review_status"] = "Pending"
        if p.get("pay"):
            p["pay"]["note"] = "Paid only if staff accept the flight."
    elif z.get("restricted_airport"):
        flags.append("Restricted airspace: not authorized")
        p["review_status"] = "Rejected"
        p["conflict_note"] = f"Automatically rejected. {z['text']} Restricted flights aren't credited (see Handbook › Conflict zones)."
        p["pay"] = None
    elif z.get("restricted_crossing"):
        flags.append("Track crossed restricted airspace")
        if p.get("review_status") != "Rejected":
            p["review_status"] = "Pending"
        if p.get("pay"):
            p["pay"]["note"] = "Paid only if staff accept the flight."
    elif z["level"] == "caution" and p.get("pay") and z.get("pct"):
        hz = round((p["pay"].get("flight_pay") or 0) * z["pct"] / 100, 2)
        p["pay"]["hazard_pay"], p["pay"]["hazard_pct"] = hz, z["pct"]
        p["pay"]["total"] = round(p["pay"]["total"] + hz, 2)
    p["flags"] = flags
    return p


RANK_ABBR = {"Captain": "Capt.", "First Officer": "F/O", "Senior First Officer": "SFO", "Second Officer": "S/O"}


def dispatch_pilot():
    prof = load_profile(va.current_pilot_id())
    car = va.career(va.current_pilot_id())
    return {"name": " ".join(x for x in [RANK_ABBR.get(prof.get("rank"), prof.get("rank", "")), prof.get("name", "")] if x),
            "id": va.current_pilot_id(), "rank": car["rank"]}


import image_delivery
image_delivery.register(app, DATA, FLEET_PHOTO_DIR, FLEET)
import partner_photos  # noqa: E402  (Wikimedia Commons photos of partner aircraft for landing cards, credited)
partner_photos.register(app, DATA)

@app.get("/gallery/<path:name>")
def gallery_file(name):
    return send_from_directory(DATA / "gallery", name, max_age=86400)


@app.get("/dispatch")
def dispatch_page():
    return send_from_directory(app.static_folder, "dispatch.html")


@app.get("/api/dispatch")
@releases.serialized
def dispatch_current():
    booking = load_booking()
    if not booking:
        return jsonify({"error": "No flight is booked. Request a flight from the mission board first."}), 404
    if not booking.get("dispatch"):
        booking["legacy_release"] = True
        try:
            transfer_rows, _ = cargo_transfer_selection(
                booking, booking["mission"], booking["aircraft"], booking.get("ofp"),
                f"{va.current_pilot_id()}:{booking.get('requested_at')}")
            booking["dispatch"] = build_dispatch_with_transfers(booking, transfer_rows)
        except ValueError as e:
            return jsonify({"error": str(e)}), 409
        update_booking(booking)
    d = release_document(booking, va.current_pilot_id())
    d["hoppie"] = bool(__import__("hoppie").logon(DATA))
    d["hoppie_auto"], d["hoppie_callsign"] = hoppie_auto_pref()
    d["hoppie_last"] = booking.get("hoppie_last")
    with closing(db()) as con:
        config, _ = booking_expiration.policy(con)
    if config["enabled"]:
        d["human_booking_validity_hours"] = config["validity_hours"]
    return jsonify(d)


def release_document(booking, pid):
    """The booked flight's dispatch release, exactly as the printed paperwork (dispatch.html) shows it. The cockpit
    tablet's JSON (tablet.py) is made from this too, so the two can't disagree. Reads only: nothing is saved."""
    d = dict(booking["dispatch"])
    d["defects"] = va.open_items(booking["airframe"]) if booking.get("airframe") else []
    d["paper"] = dispatch.paperwork(d, FLEET, booking, va.active_notams(), va.career(pid)["rank"], AIRPORTS,
                                    dow_override=(learned_dow(booking["aircraft"]) or {}).get("dow"))
    if releases.valid_signature(booking):
        frozen_paper = (booking["dispatch"].get("signed_snapshot") or {}).get("paper")
        if frozen_paper:
            d["paper"] = __import__("copy").deepcopy(frozen_paper)
    d["paper"]["atc_callsign"] = atc_callsign(booking)
    if sector := booking["mission"].get("soc"):
        d["soc"] = sector
        d["paper"]["soc"] = sector
    if basic := booking["mission"].get("soc_basic"):
        d["soc_basic"] = basic
        d["paper"]["soc_basic"] = basic
    if booking.get("mission"):
        ofp = booking.get("ofp") or {}
        block = ofp.get("block_fuel_lbs") if ofp else (d["paper"].get("loadsheet") or {}).get("block")
        d["fuel_order"] = planning_fuel_order(booking["mission"], tail_type(booking),
                                              booking.get("airframe"), block, asset_id=booking.get("asset_id"))

    d["navlog"] = (booking.get("ofp") or {}).get("route_points") or []  # SimBrief waypoints, for the navigation log
    d["conflict"] = flight_zone(booking["mission"], booking.get("ofp")) if booking.get("mission") else None
    d["dep_stand"], d["arr_stand"] = booking.get("dep_stand"), booking.get("arr_stand")
    d["simbrief_request_id"] = (booking.get("ofp") or {}).get("request_id") or ""      # for Navigraph Charts
    ac = FLEET.get(booking["aircraft"], {})
    d["perf"] = {"burn_pph": ac.get("fuel_burn_pph"), "ktas": ac.get("cruise_ktas")}
    d["signed"] = booking.get("signed") if releases.valid_signature(booking) else None
    d["revision"] = releases.revision(booking)
    d["requested_at"] = booking.get("requested_at")
    shipments.enrich(d)                      # full air waybill, acceptance record and tracking for each shipment
    try:
        d["load_factors"] = volume.load_factors(d, ac)
    except Exception:
        d["load_factors"] = None
    d["release_amended"] = bool(booking.get("release_amended"))
    d["signature_required"] = signature_required(booking)
    d["edition"] = releases.edition(booking)
    d["updated_at"] = booking.get("release_updated_at") or booking.get("requested_at")
    return release_view.complete(d)


@app.get('/load-planner')
def load_planner_page():
    return send_from_directory(app.static_folder, 'load-planner.html')


@app.get('/load-planner-all')
def load_planner_all_page():
    return send_from_directory(app.static_folder, 'load-planner-all.html')


@app.get('/load-planner-727')
def load_planner_727_page():
    return send_from_directory(app.static_folder, 'load-planner-727.html')


def loadplan_token(pid, booking):
    """A read-only link to this booking's load plan, for a phone next to the sim: changes with every new booking."""
    msg = f"loadplan|{pid}|{booking.get('requested_at')}|{booking.get('flight_number')}".encode()
    key = app.secret_key if isinstance(app.secret_key, bytes) else str(app.secret_key).encode()
    return hmac.new(key, msg, hashlib.sha256).hexdigest()[:24]


def loadplan_url(pid, booking):
    if not booking or not (booking.get("dispatch") or {}).get("positions"):
        return None
    try:
        root = request.url_root.rstrip("/")
    except RuntimeError:
        root = ""
    return f"{root}/loadplan/{pid}/{loadplan_token(pid, booking)}"


@app.get("/api/loadplan/link")
def loadplan_link():
    pid = va.current_pilot_id()
    url = loadplan_url(pid, load_booking(pid))
    return jsonify({"url": url}) if url else (jsonify({"error": "Book a flight with cargo first."}), 404)


def printer_feed(pid, booking):
    """Everything PAC has sent to this flight deck, newest first: loadsheet editions and reports kept in the booking,
    plus the company messages PAC ACARS has received in flight (stand, weather, reminders)."""
    items = [dict(u, source="company") for u in booking.get("uplinks") or []]
    st = (SESSIONS.get(pid) or {}).get("remote_status") or {}
    remote = (SESSIONS.get(pid) or {}).get("remote") or {}
    if remote.get("requested_at") == booking.get("requested_at") and st.get("flight") in (None, booking.get("flight_number")):
        for m in st.get("messages") or []:
            if m.get("kind") in ("ul", "wx"):
                txt = str(m.get("text") or "")
                body = re.sub(r"^PAC OCC\s+", "", txt)
                items.append({"id": f"m{m.get('t')}", "at": m.get("t"), "kind": "ops" if m.get("kind") == "ul" else "wx",
                              "from": "PAC OCC" if m.get("kind") == "ul" else "WX", "title": "", "text": body,
                              "important": uplink_important(txt), "source": "acars"})
    items.sort(key=lambda u: u.get("at") or 0, reverse=True)
    return items[:60]


@app.get("/loadplan/<pid>/<tok>/printer.json")
def loadplan_printer(pid, tok):
    pid = re.sub(r"[^A-Za-z0-9_-]", "", pid)[:20]
    booking = load_booking(pid)
    if not booking or not hmac.compare_digest(loadplan_token(pid, booking), str(tok)[:24]):
        return jsonify({"error": "This link has expired."}), 404
    resp = jsonify({"flight": booking.get("flight_number"), "items": printer_feed(pid, booking)})
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Access-Control-Allow-Origin"] = "*"
    return resp


@app.get("/loadplan/<pid>/<tok>")
def loadplan_page(pid, tok):
    import load_planner
    pid = re.sub(r"[^A-Za-z0-9_-]", "", pid)[:20]
    booking = load_booking(pid)
    if not booking or not hmac.compare_digest(loadplan_token(pid, booking), str(tok)[:24]):
        return Response(LOADPLAN_GONE, status=404, mimetype="text/html")
    d = booking.get("dispatch") or {}
    units = load_planner.ordered_positions(booking)
    e = lambda v: html_escape("" if v is None else str(v))
    main = [u for u in units if str(u.get("pos", "")).startswith("M")]
    lower = [u for u in units if u not in main]
    total = sum(round(uld_load.loaded_weight(u)) for u in units)
    row = lambda u: (f'<tr><td class="pos">{e(u.get("pos"))}</td><td class="wt">{round(uld_load.loaded_weight(u)):,}</td>'
                     f'<td><b>{e(u.get("uld"))}</b> <span class="mono dim">{e(u.get("unit")) if u.get("unit") != u.get("uld") else ""}</span><div class="dim">{e(u.get("contents"))}'
                     f'{" · " + e(" ".join(x for x in (u.get("shc") or []) if x != "GEN")) if [x for x in (u.get("shc") or []) if x != "GEN"] else ""}'
                     f' · {int(u.get("pieces") or 0)} pcs</div>'
                     f'{e(", ".join(a["awb"] for a in u.get("allocations", [])))}</td></tr>')
    section = lambda name, rows: (f'<h2>{name} <span>{sum(round(uld_load.loaded_weight(u)) for u in rows):,} lb</span></h2>'
                                  f'<table><thead><tr><th>Pos</th><th class="wt">lb</th><th>Unit and contents</th></tr></thead><tbody>'
                                  f'{"".join(row(u) for u in rows)}</tbody></table>') if rows else ""
    dg = "".join(f'<li><b>{e(g.get("un"))}</b> {e(g.get("name"))} · class {e(g.get("cls"))} · <span class="mono">{e(g.get("pos"))}</span></li>' for g in d.get("dg") or [])
    m = booking.get("mission") or {}
    page = LOADPLAN_PAGE.format(
        title=e(booking.get("flight_number")), flight=e(booking.get("flight_number")),
        route=f'{e((m.get("origin") or {}).get("icao"))} → {e((m.get("destination") or {}).get("icao"))}',
        aircraft=e(d.get("aircraft_name") or booking.get("aircraft")), tail=e(t if (t := booking.get("airframe") or d.get("tail") or "") not in ("—", "-") else ""),
        total=f"{total:,}", count=len(units), main=section("Main deck", main), lower=section("Lower holds", lower),
        dg=f'<div class="dg"><h2>Dangerous goods</h2><ul>{dg}</ul></div>' if dg else "",
        printer=printer_html(printer_feed(pid, booking)),
        signed="Release signed" if booking.get("signed") else "Release not signed yet: the positions can still change")
    resp = Response(page, mimetype="text/html")
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Robots-Tag"] = "noindex"
    return resp


def printer_html(items):
    e = lambda v: html_escape("" if v is None else str(v))
    z = lambda t: time.strftime("%H%MZ", time.gmtime(t)) if t else ""
    if not items:
        return ('<p class="dim" id="prn-empty">Nothing yet. The loadsheet prints here when you start the flight in PAC ACARS, '
                'along with company messages during the flight.</p>')
    return "".join(f'<div class="prn{" imp" if u.get("important") else ""}"><div class="prn-h"><b>{e(u.get("from"))}</b> '
                   f'<span>{e(u.get("title"))}</span><span class="dim">{z(u.get("at"))}</span></div>'
                   f'{"<pre>" + e(u.get("text")) + "</pre>" if u.get("kind") in ("loadsheet", "oooi") else "<div>" + e(u.get("text")) + "</div>"}</div>'
                   for u in items)


LOADPLAN_GONE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Load plan</title>
<body style="font:16px system-ui,sans-serif;margin:0;padding:24px 16px;background:#F3F4F6;color:#1E2126"><h1 style="font-size:20px">This load plan has expired</h1>
<p>Load plan links change with every booking. Open the new one from My bids or PAC ACARS.</p></body>"""

LOADPLAN_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex"><title>{title} load plan</title>
<style>
:root{{--bg:#F3F4F6;--card:#fff;--ink:#1E2126;--dim:#5E6470;--line:#E1E4E8;--red:#C80000;color-scheme:light}}
@media (prefers-color-scheme:dark){{:root{{--bg:#111316;--card:#1B1E23;--ink:#ECEEF1;--dim:#9AA2AD;--line:#2C3138;--red:#FF5A4F;color-scheme:dark}}}}
*{{box-sizing:border-box}}html{{background:var(--bg)}}body{{max-width:760px;margin:0 auto;background:var(--bg);color:var(--ink);font:15px/1.4 system-ui,-apple-system,"Segoe UI",sans-serif;
padding:max(14px,env(safe-area-inset-top)) max(14px,env(safe-area-inset-right)) 24px max(14px,env(safe-area-inset-left))}}
.top{{display:flex;gap:14px;align-items:flex-start;flex-wrap:wrap}}.top>div:first-child{{flex:1;min-width:0}}
.k{{font-size:11px;letter-spacing:.1em;font-weight:700;color:var(--red);text-transform:uppercase}}
h1{{margin:2px 0;font-size:24px}}.sub{{color:var(--dim);font-size:13px}}
.tot{{display:flex;gap:8px;margin:12px 0}}.tot div{{flex:1;background:var(--card);border:1px solid var(--line);border-radius:4px;padding:8px 10px}}
.tot span{{display:block;font-size:11px;color:var(--dim);text-transform:uppercase;letter-spacing:.06em}}.tot b{{font-size:20px}}
h2{{font-size:15px;margin:16px 0 6px;display:flex;justify-content:space-between}}h2 span{{color:var(--dim);font-weight:600}}
table{{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:4px}}
th{{font-size:11px;color:var(--dim);text-align:left;text-transform:uppercase;letter-spacing:.06em;padding:6px 8px;border-bottom:1px solid var(--line)}}
td{{padding:9px 8px;border-bottom:1px solid var(--line);vertical-align:top}}tr:last-child td{{border-bottom:0}}
th:first-child,.pos{{width:1%}}th.wt,.wt{{width:1%}}.pos{{font:700 20px ui-monospace,Menlo,Consolas,monospace;white-space:nowrap}}.wt{{text-align:right;font:700 20px ui-monospace,Menlo,Consolas,monospace;white-space:nowrap}}
th.wt{{font:inherit;font-size:11px}}.mono{{font-family:ui-monospace,Menlo,Consolas,monospace}}.dim{{color:var(--dim);font-size:13px}}
.dg{{margin-top:14px;border-left:4px solid var(--red);background:var(--card);padding:6px 12px}}.dg h2{{margin:6px 0}}.dg ul{{margin:0 0 8px;padding-left:18px}}
.qr{{background:#fff;padding:8px;border-radius:4px;text-align:center;font-size:11px;color:#5E6470}}.qr img{{display:block;width:150px;height:150px;image-rendering:pixelated}}
@media (max-width:640px){{.qr{{display:none}}}}
.foot{{margin-top:14px;color:var(--dim);font-size:12px}}a{{color:var(--red)}}
.prn{{background:var(--card);border:1px solid var(--line);border-radius:4px;padding:8px 10px;margin-bottom:8px}}.prn.imp{{border-left:4px solid var(--red)}}
.prn-h{{display:flex;gap:8px;flex-wrap:wrap;align-items:baseline;font-size:13px;margin-bottom:4px}}.prn-h span:last-child{{margin-left:auto}}
.prn pre{{margin:0;font:12.5px/1.35 ui-monospace,Menlo,Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere}}
</style></head><body>
<div class="top"><div><div class="k">Pagani Air Cargo · load plan</div><h1>{flight} · {route}</h1>
<div class="sub">{aircraft} {tail} · {signed}</div></div>
<div class="qr" id="qr"><div id="qri"></div>Scan to open on your phone</div></div>
<div class="tot"><div><span>Payload</span><b>{total}</b> lb</div><div><span>Units</span><b>{count}</b></div></div>
<h2 id="prn-top">Company ACARS printer <span id="prn-age"></span></h2><div id="prn">{printer}</div>
{main}{lower}{dg}
<p class="foot">Copy each position's weight into your aircraft's loader. If you rearrange units in the load planner, <a href="">refresh</a> this page.</p>
<script src="/static/vendor/qrcode/qrcode.js"></script>
<script>
(function(){{var box=document.getElementById("prn"),n=box.children.length;
function tick(){{fetch(location.pathname.replace(/\\/$/,"")+"/printer.json",{{cache:"no-store"}}).then(function(r){{return r.ok?r.json():null}}).then(function(d){{
 if(!d)return;var esc=function(v){{return String(v==null?"":v).replace(/[&<>"]/g,function(c){{return{{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}}[c]}})}};
 var z=function(t){{if(!t)return"";var x=new Date(t*1000);return("0"+x.getUTCHours()).slice(-2)+("0"+x.getUTCMinutes()).slice(-2)+"Z"}};
 if(!d.items.length)return;box.innerHTML=d.items.map(function(u){{var pre=u.kind==="loadsheet"||u.kind==="oooi";
  return'<div class="prn'+(u.important?" imp":"")+'"><div class="prn-h"><b>'+esc(u.from)+'</b> <span>'+esc(u.title)+'</span><span class="dim">'+z(u.at)+'</span></div>'+(pre?'<pre>'+esc(u.text)+'</pre>':'<div>'+esc(u.text)+'</div>')+'</div>'}}).join("");
 if(d.items.length>n&&navigator.vibrate){{try{{navigator.vibrate(150)}}catch(e){{}}}}n=d.items.length;
 document.getElementById("prn-age").textContent="updated "+z(Date.now()/1000);}}).catch(function(){{}});}}
setInterval(tick,30000);}})();
try{{var q=qrcode(0,"M");q.addData(location.href);q.make();document.getElementById("qri").innerHTML=q.createImgTag(4,0);}}catch(e){{document.getElementById("qr").style.display="none";}}</script>
</body></html>"""


@app.route('/api/load-plan', methods=['GET', 'POST'])
@releases.serialized
def load_plan_api():
    import load_planner
    booking = load_booking()
    if not booking:
        return jsonify(error='Book a supported freighter flight first.'), 404
    if not booking.get('dispatch'):
        return jsonify(error='Open your dispatch release first.'), 409
    changed = False
    if request.method == 'POST':
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error='A load plan is required.'), 400
        if body.get('auto'):      # auto-load to a target CG: returns a suggested arrangement, nothing is saved
            bal = plan_balance(booking, booking['dispatch'])
            if not bal or not bal.get('available'):
                return jsonify(assignments=None)
            zf, to, lw = bal['phases']
            import wb
            dispatch_doc = booking['dispatch']
            positions = dispatch_doc.get('positions') or []
            plan = wb.auto_assign(booking['aircraft'], uld_load.balance_positions(positions), bal['dow_lbs'],
                                  to['weight_lbs'] - zf['weight_lbs'], to['weight_lbs'] - lw['weight_lbs'], load_planner.main_positions(booking))
            if plan and dispatch_doc.get('uld_position_limits') and any(
                    not uld_load.position_allows(dispatch_doc, p, plan.get(p['pos'], p['pos'])) for p in positions):
                plan = None
            return jsonify(assignments=plan)
        if body.get('preview'):   # live CG while the pilot moves units: nothing is saved
            try:
                trial = load_planner.rearrange(booking, body.get('assignments'))
            except ValueError as exc:
                return jsonify(error=str(exc)), 400
            return jsonify(balance=plan_balance(booking, trial or booking['dispatch']))
        if releases.started(booking) or remote_active():
            return jsonify(error='Tracking has started. Load planning is locked.'), 409
        if body.get('requested_at') != booking.get('requested_at') or body.get('revision') != releases.revision(booking):
            return jsonify(error='Your release changed. Reload this page before editing.'), 409
        try:
            updated = load_planner.rearrange(booking, body.get('assignments'))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        if updated is not None:
            booking['dispatch'] = updated
            releases.invalidate(booking)
            update_booking(booking)
            changed = True
    result = load_planner.describe(booking, releases.revision(booking))
    result['balance'] = plan_balance(booking, booking['dispatch'])
    result['signed'] = releases.valid_signature(booking)
    result['changed'] = changed
    response = jsonify(result)
    response.headers['Cache-Control'] = 'private, no-store'
    return response


def plan_balance(booking, d):
    """The release's weight-and-balance block (CG, envelope, trim) for a dispatch, or None for types without data."""
    paper = dispatch.paperwork(d, FLEET, booking, [], None, AIRPORTS, dow_override=(learned_dow(booking["aircraft"]) or {}).get("dow"))
    return paper.get("balance")


def signature_required(booking):
    """New releases (with shipments) need the captain's signature before ACARS starts, while the rule is on."""
    return bool(settings().get("require_release_signature", True)) and not booking.get("legacy_release") and (booking.get("dispatch") or {}).get("version", 1) >= 2


def void_signature(booking):
    releases.invalidate(booking)


@app.post("/api/dispatch/sign")
@releases.serialized
def dispatch_sign():
    booking = load_booking()
    if not booking:
        return jsonify({"error": "No flight is booked."}), 404
    bal = plan_balance(booking, booking["dispatch"]) if booking.get("dispatch") else None
    if bal and bal.get("available") and not bal.get("provisional") and not bal.get("ok"):
        # out of the envelope or over a position limit: a real release can't be signed like this either
        return jsonify({"error": "The load is outside the weight-and-balance limits. " + (bal.get("advice") or "; ".join(bal.get("warnings") or [])) +
                                 " Fix it in the load planner, then sign."}), 409
    error, code = releases.sign(booking, request.get_json(silent=True), dispatch_pilot())
    if error:
        return jsonify({"error": error}), code
    booking["dispatch"]["signed_snapshot"]["paper"] = dispatch.paperwork(booking["dispatch"], FLEET, booking, va.active_notams(), va.career(va.current_pilot_id())["rank"], AIRPORTS,
                                                                         dow_override=(learned_dow(booking["aircraft"]) or {}).get("dow"))
    update_booking(booking)
    if releases.started(booking):
        hoppie_auto_send(booking)        # a new edition signed at the gate goes straight to the cockpit
    response = jsonify({"ok": True, "signed": booking["signed"]})
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@app.post("/api/dispatch/reissue")
@releases.serialized
def dispatch_reissue():
    """Reopens a signed release so it's recalculated with the latest figures (a new edition), then signed again."""
    booking = load_booking()
    if not booking or not booking.get("dispatch"):
        return jsonify({"error": "No flight is booked."}), 404
    if releases.started(booking):
        # ACARS is running, but a new edition is still fine at the gate (like a last-minute loadsheet before pushback)
        st = (SESSIONS.get(va.current_pilot_id()) or {}).get("remote_status") or {}
        if st.get("phase") != "PREFLIGHT":
            return jsonify({"error": "You're past preflight (pushback or later), so the release is locked for this flight."}), 409
    releases.invalidate(booking)
    update_booking(booking)
    return jsonify({"ok": True})


@app.post("/api/dispatch/hoppie")
def dispatch_hoppie():
    """Sends the current loadsheet to the cockpit over Hoppie's ACARS, as PAC Load Control (PACLD)."""
    import hoppie
    booking = load_booking()
    if not booking or not booking.get("dispatch"):
        return jsonify({"error": "No dispatch release yet. Request a flight first."}), 404
    b = request.get_json(silent=True) or {}
    cs = re.sub(r"[^A-Z0-9]", "", str(b.get("callsign") or atc_callsign(booking)).upper())[:8]
    if not re.fullmatch(r"[A-Z]{3}[A-Z0-9]{1,5}", cs):
        return jsonify({"error": "Enter the callsign you're logged on with in the aircraft, for example PGI8616."}), 400
    why, edno, text = hoppie_send_loadsheet(booking, cs)
    if why:
        return jsonify({"error": why}), 502
    return jsonify({"ok": True, "callsign": cs, "edno": edno, "text": text})


IMPORTANT_WORDS = ("LOADSHEET", "WEIGHT CHECK", "STAND", "GATE", "REROUTE", "RE-ROUTE", "DIVERT", "RETURN TO", "HOLD AT", "AOG", "CANCEL")


def uplink_important(text):
    """The company messages worth a banner in the sim (loadsheet editions, stand and gate changes, reroutes); everything
    else stays in the printer."""
    t = str(text or "").upper()
    return any(w in t for w in IMPORTANT_WORDS)


def record_uplink(booking, kind, frm, title, text, hoppie_result=None):
    """Keeps what PAC sends to the flight deck in the booking: the company ACARS printer for every pilot, Hoppie or not
    (the ACARS app, the phone page and the in-sim banner read it)."""
    entry = {"id": uuid4().hex, "at": time.time(), "kind": kind, "from": frm, "title": title,
             "text": text, "important": kind == "loadsheet" or uplink_important(title), "hoppie": hoppie_result}
    communications.append_uplink(booking, entry)
    return entry["id"]



def _journal_printer_uplink(con, booking, pid, callsign, *, kind=None):
    # Local journal trouble cannot discard an otherwise valid printer or relay issuance.
    con.execute("SAVEPOINT native_printer")
    try:
        entry = dict(booking["uplinks"][-1])
        entry["kind"] = kind or entry["kind"]
        entry["text"] = staff_hoppie.redacted(entry["text"], hoppie.logon(DATA))
        communications.insert(con, booking, pid, entry, direction="out", origin="automated",
                              status="available", callsign=callsign)
        communications.prune(con, time.time())
    except sqlite3.Error as exc:
        con.execute("ROLLBACK TO native_printer")
        app.logger.warning("Native printer journal interrupted (%s)", type(exc).__name__)
    finally:
        con.execute("RELEASE native_printer")


def _save_booking_activity(con, pid, booking):
    """Amend printer metadata on a locked booking without re-registering its cargo."""
    data = json.dumps(booking)
    con.execute("UPDATE bookings SET data=? WHERE pilot_id=? AND requested_at=?",
                (data, pid, booking["requested_at"]))
    if isinstance(booking, BookingSnapshot):
        booking.saved_data = data


def _store_uplink_result(con, pid, booking_key, uplink_id, why, *, edno=None, event=None):
    row = con.execute("SELECT data, requested_at FROM bookings WHERE pilot_id=? AND requested_at=?",
                      (pid, booking_key)).fetchone()
    if not row:
        return
    booking = BookingSnapshot(row)
    result = why or "sent"
    found = next((item for item in booking.get("uplinks", ()) if item["id"] == uplink_id), None)
    if found:
        found["hoppie"] = result
    latest = booking.get("hoppie_last") or {}
    if edno is not None and latest.get("edno") == edno:
        latest.update(ok=not why, why=why, at=time.time())
    if event and not why:
        booking.setdefault("ops_sent", {})[event] = time.time()
    _save_booking_activity(con, pid, booking)


def uplink_loadsheet(booking, cs, pid=None, send_hoppie=True, *, receipt=None, station_code=None, after_edition=None):
    """Prepare outside the write lock, issue the current edition, then hand it to the relay."""
    pid = pid or va.current_pilot_id()
    d = booking["dispatch"]
    if releases.valid_signature(booking):
        paper = (d.get("signed_snapshot") or {}).get("paper")
    else:
        paper = None
    if paper is None:
        paper = dispatch.paperwork(d, FLEET, booking, va.active_notams(), va.career(pid)["rank"], AIRPORTS,
                                   dow_override=(learned_dow(booking["aircraft"]) or {}).get("dow"))
    code = hoppie.logon(DATA) if send_hoppie else ""
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        booking = require_current_booking(con, pid, booking, filing=True)
        key = booking["requested_at"]
        if con.execute("SELECT 1 FROM pireps WHERE pilot_id=? AND booking_key=?", (pid, str(key))).fetchone():
            raise BookingConflict("This flight has already been filed.")
        if receipt and (not staff_hoppie.enabled(con, hoppie.STATION) or time.time() - receipt["received_at"] > HOPPIE_REQUEST_AGE
                        or _hoppie_booking_index(con).get(cs) != [(pid, key, True)]):
            raise BookingConflict("The Hoppie request or callsign assignment changed.")
        last_edition = int(booking.get("hoppie_edno") or 0)
        if after_edition is not None and last_edition != after_edition:
            raise BookingConflict("A newer loadsheet edition has already been issued.")
        edno = last_edition + 1
        text = hoppie.telex(d, paper, cs, edno)
        booking["hoppie_edno"] = edno
        if send_hoppie:
            booking["hoppie_last"] = {"edno": edno, "callsign": cs, "ok": False, "why": hoppie.UNCONFIRMED, "at": time.time()}
        uplink_id = record_uplink(booking, "loadsheet", hoppie.STATION, f"LOADSHEET FINAL EDNO {edno}", text,
                                  hoppie_result=hoppie.UNCONFIRMED if send_hoppie else None)
        _journal_printer_uplink(con, booking, pid, cs)
        journaled = not code or staff_hoppie.start_outbound(con, uplink_id, hoppie.STATION, cs, "loadsheet", text, code,
                                                           pilot_id=pid, booking_at=key, reply_to=receipt["id"] if receipt else None)
        _save_booking_activity(con, pid, booking)
    why = None
    if send_hoppie:
        attempted = False
        if not journaled:
            why = "Hoppie transmission skipped (outbound journal requires review)."
        elif code != hoppie.logon(DATA) or (station_code is not None and station_code != code):
            why = "Hoppie transmission skipped (station settings changed)."
        else:
            try:
                with closing(db()) as con, con:
                    con.execute("BEGIN")
                    current = require_current_booking(con, pid, booking, filing=True)
                    if con.execute("SELECT 1 FROM pireps WHERE pilot_id=? AND booking_key=?", (pid, str(key))).fetchone():
                        raise BookingConflict("This flight has already been filed.")
                    matches = _hoppie_booking_index(con).get(cs, [])
                    if any((other, at) != (pid, key) for other, at, _ in matches):
                        raise BookingConflict("Callsign already associated with another booking")
                    if receipt and (matches != [(pid, key, True)] or not staff_hoppie.enabled(con, hoppie.STATION)):
                        raise BookingConflict("Callsign changed before transmission")
                    if after_edition is not None:
                        _, prefs = _pilot_prefs(pid, con)
                        if not prefs.get("hoppie_auto") or _hoppie_callsign(current, prefs) != cs:
                            raise BookingConflict("Hoppie preferences changed before transmission")
            except BookingConflict:
                why = "Hoppie transmission skipped (booking or callsign changed)."
            if why is None:
                attempted = bool(code)
                why = hoppie.send(code, cs, text)
        with closing(db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            staff_hoppie.finish_outbound(con, uplink_id, why, attempted=attempted)
            _store_uplink_result(con, pid, key, uplink_id, why, edno=edno)
    return why, edno, text


def hoppie_send_loadsheet(booking, cs, pid=None, *, receipt=None, station_code=None):
    """Builds the next loadsheet edition and sends it over Hoppie and the company printer."""
    return uplink_loadsheet(booking, cs, pid, send_hoppie=True, receipt=receipt, station_code=station_code)


HOPPIE_REQUEST_AGE = 300      # A delayed anonymous request should be sent again by the cockpit.
HOPPIE_INTERRUPTED_AGE = 300  # Longer than a normal relay attempt, including database contention.
HOPPIE_BATCH_WORK = 8
HOPPIE_TERMINAL_AGE = 7 * 86400
HOPPIE_TERMINAL_LIMIT = 2000


def _hoppie_inbox_init(con):
    con.execute("""CREATE TABLE IF NOT EXISTS hoppie_inbox (
        id INTEGER PRIMARY KEY AUTOINCREMENT, received_at REAL NOT NULL, sender TEXT NOT NULL,
        kind TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', detail TEXT,
        updated_at REAL NOT NULL, pilot_id TEXT, booking_at REAL
    )""")
    columns = {row[1] for row in con.execute("PRAGMA table_info(hoppie_inbox)")}
    if "pilot_id" not in columns or "booking_at" not in columns:
        if "pilot_id" not in columns:
            con.execute("ALTER TABLE hoppie_inbox ADD COLUMN pilot_id TEXT")
        if "booking_at" not in columns:
            con.execute("ALTER TABLE hoppie_inbox ADD COLUMN booking_at REAL")
        con.execute("""UPDATE hoppie_inbox SET status='review', detail='Legacy receipt lacks booking association',
                       updated_at=? WHERE status IN ('pending','processing')""", (time.time(),))
    con.execute("CREATE INDEX IF NOT EXISTS hoppie_inbox_status_id ON hoppie_inbox(status,id)")
    con.execute("CREATE INDEX IF NOT EXISTS hoppie_inbox_status_time ON hoppie_inbox(status,updated_at)")
    con.execute("CREATE TABLE IF NOT EXISTS hoppie_station (station TEXT PRIMARY KEY, next_poll_at REAL NOT NULL)")
    con.execute("""CREATE TABLE IF NOT EXISTS hoppie_oooi (
        pilot_id TEXT NOT NULL, booking_at REAL NOT NULL, event TEXT NOT NULL, uplink_id TEXT NOT NULL,
        status TEXT NOT NULL, detail TEXT, updated_at REAL NOT NULL, PRIMARY KEY (pilot_id,booking_at,event)
    )""")
    con.execute("CREATE INDEX IF NOT EXISTS hoppie_oooi_status_time ON hoppie_oooi(status,updated_at)")
    con.execute("CREATE INDEX IF NOT EXISTS hoppie_oooi_uplink ON hoppie_oooi(uplink_id)")
    hoppie_retention.migrate(con)
    staff_hoppie.migrate(con)


def _hoppie_callsign(booking, prefs):
    override = prefs.get("hoppie_callsign")
    return re.sub(r"[^A-Z0-9]", "", str(override or atc_callsign(booking)).upper())[:8]


def _hoppie_booking_index(con):
    """Count every current association before checking whether it has a dispatch release."""
    matches = {}
    for row in con.execute("""SELECT b.pilot_id,b.data,b.requested_at,p.prefs FROM bookings b LEFT JOIN pilots p ON p.id=b.pilot_id
                              WHERE CASE WHEN json_valid(b.data) THEN json_type(b.data) END='object'"""):
        booking = BookingSnapshot(row)
        try:
            prefs = json.loads(row["prefs"] or "{}")
        except ValueError:
            prefs = {}
        cs = _hoppie_callsign(booking, prefs if isinstance(prefs, dict) else {})
        matches.setdefault(cs, []).append((row["pilot_id"], booking["requested_at"], bool(booking.get("dispatch"))))
    return matches


def _hoppie_store_batch(messages, received_at, bindings, code, station=hoppie.STATION, diagnostic=None):
    """Commit the recoverable batch, keeping automatic commands and staff TELEX distinct."""
    rows = []
    now = time.time()
    secret = code.lower()
    general_count = 0
    for frm, kind, body in dict.fromkeys(messages):
        matches = bindings.get(frm, ())
        pid, key = None, None
        if len(matches) == 1 and matches[0][1] <= received_at:
            pid, key, has_release = matches[0]
        safe_body = ""
        if secret and any(secret in field.lower() for field in (frm, kind, body)):
            status, detail, classification = "ignored", "Discarded credential-like input", "unsupported"
            frm, kind, pid, key = "REDACTED", "redacted", None, None
        elif kind != "telex" or not hoppie.valid_callsign(frm):
            status, detail, classification = "ignored", "Unsupported message type or sender", "unsupported"
        elif station == hoppie.STATION and len(body) <= 80 and hoppie.is_request(body):
            classification = "automatic"
            status, detail = "pending", None
            if len(matches) > 1:
                status, detail = "ignored", "Multiple matching bookings at poll time"
            elif matches and (pid is None or not has_release):
                status, detail = "ignored", "No dispatch release at poll time"
            safe_body = " ".join(body.upper().split())
        else:
            general_count += 1
            if general_count > staff_hoppie.REVIEW_LIMIT:
                continue
            classification = "general"
            status, detail = "review", "TELEX exceeds retained length" if len(body) > staff_hoppie.MAX_INBOUND else None
            safe_body = staff_hoppie.incoming_text(body)
        rows.append((received_at, frm, kind, safe_body, status, detail, now, pid, key, station, classification))
    if diagnostic or general_count > staff_hoppie.REVIEW_LIMIT:
        rows.append((received_at, "", "diagnostic", "", "ignored", diagnostic or "General TELEX batch limit exceeded",
                     now, None, None, station, "malformed" if diagnostic else "overflow"))
    with closing(db()) as con, con:
        for row in rows:
            cursor = con.execute("""INSERT INTO hoppie_inbox
                (received_at,sender,kind,body,status,detail,updated_at,pilot_id,booking_at,station,classification)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""", row)
            staff_hoppie.remember_flight(con, "inbox", cursor.lastrowid, row[7], row[8])


def _hoppie_claim(station=hoppie.STATION):
    """Claim a single request before any side effects."""
    with closing(db()) as con, con:
        if not con.execute("SELECT 1 FROM hoppie_inbox WHERE station=? AND status='pending' LIMIT 1", (station,)).fetchone():
            return None
        con.execute("BEGIN IMMEDIATE")
        if not staff_hoppie.enabled(con, station):
            return None
        row = con.execute("SELECT * FROM hoppie_inbox WHERE station=? AND status='pending' ORDER BY id LIMIT 1", (station,)).fetchone()
        if row:
            con.execute("UPDATE hoppie_inbox SET status='processing',updated_at=? WHERE id=?", (time.time(), row["id"]))
        return dict(row) if row else None


def _hoppie_finish(message_id, status, detail=None):
    with closing(db()) as con, con:
        con.execute("UPDATE hoppie_inbox SET status=?,detail=?,updated_at=? WHERE id=? AND status='processing'",
                    (status, detail, time.time(), message_id))


def _hoppie_prune(con, now, station=hoppie.STATION):
    con.execute("""UPDATE hoppie_inbox SET status='review',detail='Interrupted processing; delivery unknown',updated_at=?
                   WHERE status='processing' AND updated_at<?""", (now, now - HOPPIE_INTERRUPTED_AGE))
    con.execute("""UPDATE hoppie_inbox SET status='ignored',detail='Stale request; pilot should request again',updated_at=?
                   WHERE status='pending' AND received_at<? AND station IN (SELECT station FROM hoppie_station_policy WHERE enabled=1)""",
                (now, now - HOPPIE_REQUEST_AGE))
    backlog = hoppie_retention.maintain_reviews(con, now, station)
    con.execute("DELETE FROM hoppie_inbox WHERE status IN ('done','ignored') AND updated_at<?", (now - HOPPIE_TERMINAL_AGE,))
    for station_id in staff_hoppie.STATIONS:
        con.execute("""DELETE FROM hoppie_inbox WHERE id IN (SELECT id FROM hoppie_inbox WHERE station=? AND status IN ('done','ignored')
                       ORDER BY updated_at DESC,id DESC LIMIT -1 OFFSET ?)""", (station_id, HOPPIE_TERMINAL_LIMIT))
    con.execute("DELETE FROM hoppie_oooi WHERE status IN ('sent','failed','printer') AND updated_at<?", (now - 30 * 86400,))
    staff_hoppie.prune(con, now)
    return backlog


def _hoppie_process_receipt(code, message):
    sender, station = message["sender"], message["station"]
    if (station != hoppie.STATION or message["kind"] != "telex" or not hoppie.valid_callsign(sender)
            or not hoppie.is_request(message["body"]) or time.time() - message["received_at"] > HOPPIE_REQUEST_AGE):
        return "ignored", "Unsupported or stale Hoppie request"
    if hoppie.logon(DATA) != code:
        return "pending", "Station settings changed"
    pid, key = message["pilot_id"], message["booking_at"]
    with closing(db()) as con:
        if not staff_hoppie.enabled(con, station):
            return "pending", None
        matches = _hoppie_booking_index(con).get(sender, [])
    if pid is None and not matches:
        text = "PAC LOAD CONTROL\nNO PAC FLIGHT FOUND FOR\nTHIS CALLSIGN. CHECK YOUR\nFLT ID MATCHES THE RELEASE."
        message_id = uuid4().hex
        with closing(db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            if not staff_hoppie.enabled(con, station):
                return "pending", None
            if _hoppie_booking_index(con).get(sender):
                return "ignored", "Callsign assignment changed"
            if not staff_hoppie.start_outbound(con, message_id, station, sender, "advisory", text, code, reply_to=message["id"]):
                return "review", "Outbound journal requires review"
        permitted = hoppie.logon(DATA) == code
        why = hoppie.send(code, sender, text) if permitted else "Hoppie transmission skipped (station settings changed)."
        with closing(db()) as con, con:
            staff_hoppie.finish_outbound(con, message_id, why, attempted=permitted)
        return ("review", why) if hoppie.delivery_status(why) == "unconfirmed" else ("done", why or "No matching flight")
    if matches != [(pid, key, True)]:
        return "ignored", "Callsign, booking or release changed after the poll"
    booking = load_booking(pid)
    if not booking or booking["requested_at"] != key or not booking.get("dispatch"):
        return "ignored", "Original booking no longer has an active release"
    try:
        why, _, _ = hoppie_send_loadsheet(booking, sender, pid, receipt=message, station_code=code)
    except BookingConflict:
        with closing(db()) as con:
            if not staff_hoppie.enabled(con, station):
                return "pending", None
        return "ignored", "Booking changed before the loadsheet was issued"
    return ("review", why) if hoppie.delivery_status(why) == "unconfirmed" else ("done", why)


def _hoppie_drain(code, station=hoppie.STATION):
    for _ in range(HOPPIE_BATCH_WORK):
        message = _hoppie_claim(station)
        if message is None:
            break
        try:
            status, detail = _hoppie_process_receipt(code, message)
        except Exception as exc:
            status, detail = "review", f"Processing interrupted ({type(exc).__name__})"
        _hoppie_finish(message["id"], status, detail)
        if status == "pending":
            break
        if status != "ignored":
            time.sleep(2)


def _hoppie_poll_eligible(con, station, code, now):
    gate = con.execute("""SELECT g.next_poll_at,p.enabled FROM hoppie_station g JOIN hoppie_station_policy p
                          ON p.station=g.station WHERE g.station=?""", (station,)).fetchone()
    return (gate and gate["enabled"] and now >= gate["next_poll_at"]
            and not con.execute("SELECT 1 FROM hoppie_inbox WHERE station=? AND status='pending'", (station,)).fetchone()
            and not con.execute("SELECT 1 FROM hoppie_station_policy WHERE last_attempt>?", (now - 3,)).fetchone()
            and hoppie.logon(DATA) == code)


def _hoppie_poll_cycle(code, station=hoppie.STATION):
    if station not in staff_hoppie.STATIONS:
        return worker_health.IDLE
    with hoppie.station_lock(DATA, station) as owner:
        if not owner:
            return worker_health.IDLE
        with closing(db()) as con, con:
            backlog = _hoppie_prune(con, time.time(), station)
            enabled = staff_hoppie.enabled(con, station)
        if backlog:
            app.logger.warning("Hoppie %s inbox has %d unresolved receipts", station, backlog)
        if not enabled:
            return worker_health.IDLE
        _hoppie_drain(code, station)
        with closing(db()) as con, con:
            if not _hoppie_poll_eligible(con, station, code, time.time()):
                return worker_health.IDLE
            con.execute("BEGIN IMMEDIATE")
            now = time.time()
            if not _hoppie_poll_eligible(con, station, code, now):
                return worker_health.IDLE
            bindings = _hoppie_booking_index(con)
            con.execute("UPDATE hoppie_station SET next_poll_at=? WHERE station=?", (now + 45, station))
            con.execute("UPDATE hoppie_station_policy SET last_attempt=? WHERE station=?", (now, station))
        problem = None
        try:
            messages = hoppie.poll(code, station=station)
        except hoppie.PollError as exc:
            problem, messages = str(exc), exc.messages
        if messages or (problem and (problem.startswith("Malformed") or "size limit" in problem)):
            try:
                _hoppie_store_batch(messages, now, bindings, code, station, diagnostic=staff_hoppie.redacted(problem, code))
            except sqlite3.Error:
                problem = "Retrieved batch could not be journaled"
                print("hoppie poll:", problem)
        with closing(db()) as con, con:
            con.execute("""UPDATE hoppie_station_policy SET last_error=?,last_success=COALESCE(?,last_success) WHERE station=?""",
                        (staff_hoppie.redacted(problem, code), time.time() if not problem else None, station))
        _hoppie_drain(code, station)
        if problem:
            return worker_health.Outcome("retry", "Hoppie poll did not complete. See the station status.")


def hoppie_watcher(station):
    """Use independent station watchers without sharing a network wait."""
    import random
    def poll():
        code = hoppie.logon(DATA)
        return _hoppie_poll_cycle(code, station) if code else worker_health.IDLE

    def interval():
        return random.uniform(45, 75)

    worker_health.periodic("hoppie:"+station, "Hoppie "+station, poll, interval, 330, app.logger, clock=time,
                           first_delay=interval()+(20 if station != hoppie.STATION else 0))


def hoppie_auto_pref(pid=None):
    _, prefs = _pilot_prefs(pid or va.current_pilot_id())
    return bool(prefs.get("hoppie_auto")), str(prefs.get("hoppie_callsign") or "")


def hoppie_auto_send(booking, pid=None):
    """The final loadsheet as the crew starts up (and after a re-sign at the gate). It always goes in the company printer
    (ACARS app, phone, in-sim banner); over Hoppie too when the pilot turned on automatic uplink. Runs in the background
    so ACARS and signing never wait on Hoppie."""
    import hoppie
    pid = pid or va.current_pilot_id()
    if not (booking and booking.get("dispatch")):
        return
    on, cs = hoppie_auto_pref(pid)
    hop = bool(on and hoppie.logon(DATA))
    cs = re.sub(r"[^A-Z0-9]", "", (cs or atc_callsign(booking)).upper())[:8]
    after_edition = int(booking.get("hoppie_edno") or 0)
    def go():
        try:
            b = load_booking(pid)
            if b and b.get("requested_at") == booking.get("requested_at") and b.get("dispatch"):
                why, _, _ = uplink_loadsheet(b, cs, pid, send_hoppie=hop, after_edition=after_edition)
                if why:
                    print("hoppie auto:", why)
        except BookingConflict:
            pass  # A new release or a competing startup task superseded this job.
        except Exception as exc:
            print("hoppie auto:", type(exc).__name__)
    threading.Thread(target=go, daemon=True).start()


def _communications_tracking(pid, key):
    sess = SESSIONS.get(pid) or {}
    remote, status = sess.get("remote") or {}, sess.get("remote_status") or {}
    recorder = sess.get("recorder")
    if (recorder and recorder.booking.get("requested_at") == key and recorder.complete
            or remote.get("requested_at") == key and status.get("complete")):
        return "complete"
    if (remote.get("requested_at") == key and status.get("connected")
            and time.time() - (sess.get("remote_seen") or 0) < LIVE_STALE_S):
        return "connected"
    return "offline"


@app.route("/api/profile/communications", methods=["GET", "POST"])
def pilot_communications():
    import auth
    from flask import session as browser_session
    pid = auth.current_id()
    if not pid or browser_session.get("pid") != pid:
        return jsonify(error="Sign in to set your communications preference."), 403
    if request.method == "POST":
        if not request.is_json or request.headers.get("Sec-Fetch-Site") == "cross-site":
            return jsonify(error="Save the preference from the PAC website."), 403
        if len(raw := request.stream.read(1025)) > 1024:
            return jsonify(error="Communications preference request is too large."), 413
        try:
            body = json.loads(raw)
        except (ValueError, RecursionError):
            body = None
        if not isinstance(body, dict):
            return jsonify(error="Choose a communications transport."), 400
    try:
        with closing(db()) as con, con:
            if request.method == "POST":
                con.execute("BEGIN IMMEDIATE")
            _, prefs = _pilot_prefs(pid, con)
            row = con.execute("SELECT data,requested_at FROM bookings WHERE pilot_id=?", (pid,)).fetchone()
            booking = BookingSnapshot(row) if row else None
            if request.method == "POST":
                transport = body.get("transport")
                if body.get("scope") == "pilot" and transport in communications.TRANSPORTS:
                    prefs[communications.PREFERENCE] = transport
                    con.execute("UPDATE pilots SET prefs=? WHERE id=?", (json.dumps(prefs), pid))
                elif body.get("scope") == "flight" and "transport" in body and (transport is None or transport in communications.TRANSPORTS):
                    booking = communications.destination(con, _communications_tracking, pid, body.get("booking_at"))
                    booking[communications.OVERRIDE] = transport
                    _save_booking_activity(con, pid, booking)
                else:
                    raise communications.Rejected("Choose a communications transport.")
    except communications.Rejected as exc:
        return jsonify(error=str(exc)), exc.status
    return jsonify(preference=communications.preferred(prefs), flight=None if booking is None else dict(
        booking_at=booking["requested_at"], captured=communications.preferred(booking),
        effective=communications.effective(booking), override=booking.get(communications.OVERRIDE),
        callsign=_hoppie_callsign(booking, prefs))), {"Cache-Control": "private, no-store"}


@app.post("/api/dispatch/hoppie/auto")
def dispatch_hoppie_auto():
    b = request.get_json(silent=True) or {}
    pid = va.current_pilot_id()
    cs = re.sub(r"[^A-Z0-9]", "", str(b.get("callsign") or "").upper())[:8]
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        _, prefs = _pilot_prefs(pid, con)
        prefs["hoppie_auto"] = bool(b.get("on"))
        prefs["hoppie_callsign"] = cs
        con.execute("UPDATE pilots SET prefs=? WHERE id=?", (json.dumps(prefs), pid))
    return jsonify({"ok": True, "on": prefs["hoppie_auto"]})


@app.get("/api/staff/hoppie")
def staff_hoppie_status():
    import hoppie
    return jsonify({"configured": bool(hoppie.logon(DATA)), "station": hoppie.STATION})


@app.post("/api/staff/hoppie")
def staff_hoppie_save():
    import hoppie
    try:
        hoppie.save_logon(DATA, (request.get_json(silent=True) or {}).get("logon", ""))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"configured": bool(hoppie.logon(DATA))})


@app.get("/api/dispatch/pirep/<int:pid>")
def dispatch_pirep(pid):
    with closing(db()) as con, con:
        con.execute("BEGIN")
        r = con.execute("SELECT detail FROM pireps WHERE id=?", (pid,)).fetchone()
        try:
            d = pirep_documents.hydrate(con, pid, json.loads(r["detail"] or "{}"), r["detail"]) if r else {}
        except (TypeError, ValueError, RecursionError):
            return jsonify(error="Historical dispatch evidence failed integrity verification."), 503
    if not d.get("dispatch"):
        return jsonify({"error": "This flight was filed before dispatch paperwork existed."}), 404
    return jsonify(archived_release(d))


def archived_release(detail):
    """A filed flight's dispatch release (from its PIREP detail), as the paperwork and the cockpit tablet show it."""
    out = dict(detail["dispatch"])
    frozen = out.get("signed_snapshot") or {}
    out["paper"] = frozen.get("paper") or dispatch.paperwork(out, FLEET, None, [], detail.get("pilot_rank"), AIRPORTS)
    out["navlog"] = (detail.get("ofp") or {}).get("route_points") or []
    out.setdefault("requested_at", detail.get("requested_at"))
    shipments.enrich(out)
    ac = FLEET.get(out.get("aircraft"), {})
    out["perf"] = {"burn_pph": ac.get("fuel_burn_pph"), "ktas": ac.get("cruise_ktas")}
    out["edition"] = int(out.get("edition") or 1)
    out["updated_at"] = out.get("updated_at") or out.get("requested_at")
    return release_view.complete(out)


@app.delete("/api/booking")
@releases.serialized
def cancel_booking():
    booking = load_booking()
    expected = (request.get_json(silent=True) or {}).get("requested_at")
    if expected is not None and (not booking or booking["requested_at"] != expected):
        raise BookingConflict("This booking changed. Refresh before releasing it.")
    if booking:
        expected = booking["requested_at"]
        if not cancel_saved_booking(expected=expected):
            raise BookingConflict("This booking changed. Refresh before releasing it.")
    stop_tracking()
    state.update(remote=None, remote_status=None, recorder=None)
    clear_flight_state()
    return jsonify({"ok": True})


@app.post("/api/staff/booking/release")
@releases.serialized
def staff_booking_release():
    """Staff override: cancel whatever booking is holding an airframe (or a named pilot's booking), free the
    aircraft and reopen its mission. Also frees an airframe left 'Booked' with no booking behind it (orphaned)."""
    b = request.get_json(silent=True) or {}
    reg = str(b.get("reg") or "").strip().upper()
    target_pid = str(b.get("pilot") or "").strip().upper()
    held_pid, booking = None, None
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        if target_pid:
            row = con.execute("SELECT pilot_id, data, requested_at FROM bookings WHERE pilot_id=?", (target_pid,)).fetchone()
        elif reg:
            row = con.execute("""SELECT pilot_id, data, requested_at FROM bookings WHERE json_valid(data)
                                 AND json_extract(data, '$.airframe')=?""", (reg,)).fetchone()
        else:
            row = None
        if "requested_at" in b and ((row["requested_at"] if row else None) != b["requested_at"]):
            raise BookingConflict("This booking changed. Refresh before releasing it.")
        if row:
            held_pid, booking = row["pilot_id"], BookingSnapshot(row)
            if reg and booking.get("airframe") != reg:
                raise BookingConflict("This booking is no longer holding that aircraft.")
            reg = booking.get("airframe") or ""
            now = time.time()
            evidence = booking_expiration.flight_evidence(con, held_pid, booking, globals(), now)
            if not booking_expiration.manual_release_allowed(booking, evidence):
                raise BookingConflict("This flight is active or recoverable. Resolve the flight record in Flight Support before releasing it.")
            actor = va.current_pilot_id()
            config, _ = booking_expiration.policy(con)
            row = con.execute(booking_expiration.SELECT + " WHERE b.pilot_id=?", (held_pid,)).fetchone()
            view = booking_expiration.evaluate(con, row, config, globals(), now)
            remove_booking(con, held_pid, booking, canceled=True, actor=actor)
            reason = str(b.get("reason") or "Aircraft reservation released by staff.")[:500]
            booking_expiration.audit(con, "release_booking", actor, view, reason, now)
            booking_expiration.notice(con, config, view, "manual", now, reason=reason)
        elif reg:
            va.release_airframe(con, reg)
    out = {"ok": True, "had_booking": False, "pilot": None, "flight": None}
    if booking:
        notify_booking_cleared(held_pid)
        clear_flight_state(held_pid)
        if held_pid == va.current_pilot_id():                 # the dispatcher is cancelling their own flight
            stop_tracking()
            state.update(remote=None, remote_status=None, recorder=None)
        out.update(had_booking=True, pilot=held_pid, flight=booking.get("flight_number"))
    out["reg"] = reg
    return jsonify(out)


# ---------------------------------------------------------------- bookings (one per pilot)
def _booking_pid(pid=None):
    return pid or va.current_pilot_id()


class BookingSnapshot(dict):
    """A booking and the stored document that a subsequent update must still match."""

    def __init__(self, row):
        self.saved_data = row["data"]
        super().__init__(json.loads(self.saved_data))
        if not self.get("requested_at"):
            self["requested_at"] = row["requested_at"]


def load_booking(pid=None, *, con=None, prior=None):
    """The flight this pilot has booked, or None."""
    with (closing(db()) if con is None else nullcontext(con)) as connection:
        r = connection.execute("SELECT data, requested_at FROM bookings WHERE pilot_id=?", (_booking_pid(pid),)).fetchone()
    if r and prior is not None and prior.saved_data == r["data"] and prior["requested_at"] == r["requested_at"]:
        return prior
    return BookingSnapshot(r) if r else None


def booking_board_table(mission):
    if mission.get("job"):
        return "jobs"
    if mission.get("urgent"):
        return "urgent"
    if mission.get("live"):
        return "live_missions"
    return None


def persist_booking(con, booking, pid, *, new=False):
    current = None if new else con.execute("SELECT requested_at,data FROM bookings WHERE pilot_id=?", (pid,)).fetchone()
    if current and current["requested_at"] != booking["requested_at"]:
        previous = BookingSnapshot(current)
        # Replacement and cancellation share the owner checks and writer transaction.
        remove_booking(con, pid, previous, canceled=True)
        current = None
    if not current:
        communications.capture_preference(con, pid, booking)
    previous = BookingSnapshot(current) if current else {}
    if previous.get("uplinks"):
        booking["uplinks"] = communications.merge_uplinks(previous["uplinks"], booking.get("uplinks") or [])
    # Protect the resolved fleet identity in the same transaction as cargo and
    # the booking. Existing bookings can still save dispatch/checkpoint data.
    if not current or acmi_fleet.booking_identity(booking) != acmi_fleet.booking_identity(previous):
        try:
            acmi_fleet.require_ordinary_booking(con, booking)
        except ValueError as exc:
            raise BookingConflict(str(exc)) from exc
    flight = booking.get("flight_number")
    if (not current or flight != previous.get("flight_number")) and acmi_numbers.reserved(con, flight):
        raise BookingConflict("This flight number is reserved for ACMI preparation. Use an ordinary flight number.")
    prior_dispatch = previous.get("dispatch") or {}
    dispatch_data = booking.get("dispatch") or {}
    def quantities(manifest):
        return [(s.get("cargo_source_awb") or s.get("awb"), s.get("weight_lbs"), s.get("pieces"))
                for s in manifest.get("shipments") or []]
    amended = bool(prior_dispatch and (dispatch_data.get("positions") != prior_dispatch.get("positions")
                                      or quantities(dispatch_data) != quantities(prior_dispatch)))
    if amended and booking_cargo_in_use(con, pid, previous):
        raise BookingConflict("An active flight's manifest cannot be changed.")
    cargo_network.check_rotation_manifest(booking)
    listed = cargo_network.register_booking(con, booking, pid, amend=amended)
    cargo_network.prepare_rotation_routing(booking)
    prepare_cargo_commercial(con, booking)
    if current:
        previous_shipments = prior_dispatch.get("shipments") or []
        omitted = {s["shipment_id"] for s in previous_shipments if s.get("shipment_id")} - set(listed)
        omitted.difference_update(previous.get("cargo_released_ids") or [])
        if omitted:
            cargo_network.release_booking(con, previous, pid, reason="amended", only_ids=omitted)
    data = json.dumps(booking)
    sql = "INSERT INTO bookings (pilot_id, data, requested_at) VALUES (?,?,?)"
    if not new:
        # An edit keeps the booking row and its checkpoint. A different
        # requested_at is a replacement and clears the previous checkpoint.
        sql += " ON CONFLICT(pilot_id) DO UPDATE SET data=excluded.data, requested_at=excluded.requested_at"
    con.execute(sql, (pid, data, booking["requested_at"]))
    if not current:
        booking_expiration.initialize(con, pid, booking, globals())
    manual_pireps.remember_booking(con, pid, booking)
    return data


def commit_booking(booking, frame, rules, offer=None, *, supplement=False, selected=()):
    """Hold the same short write transaction for the tail, offer and booking."""
    pid = va.current_pilot_id()
    mission = booking["mission"]
    if (booking.get("dispatch") or {}).get("shipments"):
        shipments.enrich(booking["dispatch"])
    with booking_writer() as con:
        if legacy_partner.offer(mission):
            raise BookingConflict(legacy_partner.RETIRED)
        rotation = mission.get("soc_rotation")
        if not (rotation and rotations.instance(con, rotation["id"])):
            dated.require_mode(con, mission, ROUTES.get(mission["id"]))
        if cargo_orders.scheduled(mission) and bool(mission.get(cargo_orders.SETTING)) != cargo_orders.enabled(settings()):
            raise ValueError("The scheduled cargo mode changed. Reopen the load sheet and review the freight.")
        now = time.time()
        ordinary = dated.ordinary_route(mission)
        fleet = schedule_fleet() if ordinary else None
        estimate = scheduled_aircraft.estimator(globals(), fleet)
        equipment = tail_type(booking)
        current_mission = mission
        if rotation:
            current_mission = rotation_mission(con, mission["id"], now, pid, resolve_equipment=False, fleet=fleet)
            if (current_mission["soc_rotation"] != rotation or
                    equipment not in current_mission["aircraft"] or
                    (current_mission.get("soc") or current_mission["soc_basic"])["rev"] !=
                    (mission.get("soc") or mission["soc_basic"])["rev"]):
                raise ValueError("This rotation changed. Refresh its sector on the Schedule Network.")
        elif mission.get("soc"):
            row = dated.validate_booking(con, mission, now, dated.policy(settings()))
            current_mission = dated_mission(row, fleet, demand_context=None, resolve_equipment=False)
        elif basic := mission.get("soc_basic"):
            row = schedule_basic.validate_booking(con, basic, now)
            current_mission = basic_mission(row, fleet, resolve_equipment=False)
        if ordinary:
            if current_mission is None:
                raise ValueError("The scheduled service has no eligible aircraft. Refresh the Schedule Network.")
            if not rotation and (sector := mission.get("soc") or mission.get("soc_basic")) and rotations.covering(
                    con, sector["service"], sector.get("leg", 1), sector.get("service_day", schedules.today(now).isoformat()),
                    fleet, rotation_equipment(fleet)):
                raise ValueError("This sector is offered through an operational rotation. Open Rotations on the Schedule Network.")
            problem = scheduled_aircraft.type_problem(current_mission, equipment, globals(), estimate, fleet=fleet)
            if problem:
                raise ValueError(problem)
        va.programmes.require_current_offer(con, mission)
        if con.execute("SELECT 1 FROM bookings WHERE pilot_id=?", (pid,)).fetchone():
            raise ValueError("You already hold a mission. Cancel it or fly it first.")
        if rules.get("enforce_pilot_location", True) and va.pilot_location(pid, con) != mission["origin"]["icao"]:
            raise ValueError("Your location changed while planning. Review the departure airport.")
        if frame:
            reg = frame["reg"]
            row = con.execute("SELECT * FROM airframes WHERE reg=?", (reg,)).fetchone()
            current = dict(row) if row else None
            problem = (scheduled_aircraft.operating_problem(current, current_mission, globals(), rules, estimate, fleet=fleet, con=con)
                       if current and current["type"] == equipment and ordinary
                       else va.booking_airframe_problem(current, mission, equipment, reg, rules, con=con))
            if problem:
                raise ValueError(problem)
            if ordinary:
                problem = scheduled_aircraft.commitment_problem(con, current, now,
                                                                 rotation=rotation["id"] if rotation else None,
                                                                 departure=(mission.get("soc") or {}).get("dep"))
                if problem:
                    raise ValueError(problem)
            elif va.blocking_airframe_writeup(con, current["asset_id"]):
                raise ValueError(f"{reg} has a grounding or overdue maintenance item.")
            if current["location"] != frame["location"] or current.get("ownership") != frame.get("ownership") or current["asset_id"] != frame["asset_id"]:
                raise ValueError(f"{reg} changed while planning. Refresh and review the aircraft.")
            if not ordinary and acmi_fleet.committed(con, current["asset_id"]):
                raise ValueError(acmi_fleet.RESTRICTED)
            if not va.claim_airframe(con, reg, equipment, frame["location"], current["status"], mission=mission):
                raise ValueError(f"{reg} has already been claimed. Choose another aircraft.")
        table = booking_board_table(mission)
        if table:
            row = con.execute(f"SELECT * FROM {table} WHERE id=? AND status='open'", (mission["id"],)).fetchone()
            current_offer = json.loads(row["data"]) if row else None
            expires = (current_offer.get("expires") if table == "jobs" else row["expires"]) if row else None
            if not current_offer or (expires is not None and expires <= time.time()) or json.dumps(current_offer, sort_keys=True) != offer:
                raise ValueError("This assignment changed or expired. Refresh the mission board.")
            data = row["data"]
            if table == "jobs":
                # A booking that later reopens the job still invalidates earlier ferry quotes.
                if current_offer.get("bring_home") is True:
                    current_offer["bring_home_instance"] = uuid4().hex
                    data = json.dumps(current_offer)
                elif current_offer.get("ferry_instance") is not None or va.reposition_ferry_kind(current_offer) == "regular":
                    current_offer["ferry_instance"] = uuid4().hex
                    data = json.dumps(current_offer)
            # Relief operations stay available for additional lifts. Each pilot
            # still has an exclusive booking and reserved aircraft/cargo.
            if table != "urgent" or not relief.event_key(current_offer):
                con.execute(f"UPDATE {table} SET status='booked', pilot_id=?, data=? WHERE id=?",
                            (pid, data, mission["id"]))
        if supplement and cargo_departures.enabled(settings()):
            added = cargo_departures.capture(con, globals(), mission, booking["aircraft"], booking["cargo_room_lbs"],
                selected, now, pilot_id=pid, in_commit=True,
                arrival_at=now + booking["dispatch"]["block_min"] * 60)
            if added:
                # The pre-commit estimate is not a reviewed or committed manifest.
                booking.pop("dispatch", None)
                booking["dispatch"] = build_dispatch_with_transfers(booking, [*selected, *added])
                shipments.enrich(booking["dispatch"])
        if rotation:
            plan = rotations.read_opportunity(con, rotation["id"], fleet, rotation_equipment(fleet))
            rotations.reserve(con, plan, rotation["index"], booking.get("asset_id"), equipment, pid,
                              cargo_network.booking_cargo_key(booking, pid), now, whole=booking["reserve_rotation"])
            cargo_network.claim_rotation_cargo(con, booking, pid)
        persist_booking(con, booking, pid, new=True)
    if "SI" in globals():
        SI.notify(pid, "flight booked or changed")


def save_booking(booking, pid=None, notify=True, *, existing=False):
    pid = _booking_pid(pid)
    if not booking.get("requested_at"):
        booking["requested_at"] = time.time()
    if (booking.get("dispatch") or {}).get("shipments"):
        shipments.enrich(booking["dispatch"])
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        if existing:
            require_current_booking(con, pid, booking)
        data = persist_booking(con, booking, pid)
    if isinstance(booking, BookingSnapshot):
        booking.saved_data = data
    if notify and "SI" in globals():
        SI.notify(pid, "flight booked or changed")


def require_current_booking(con, pid, booking, *, filing=False):
    row = con.execute("SELECT data, requested_at FROM bookings WHERE pilot_id=? AND requested_at=?",
                      (pid, booking["requested_at"])).fetchone()
    original = getattr(booking, "saved_data", None)
    if row and (original is None or row["data"] == original):
        return booking
    if row and filing:
        # Printer and notification acknowledgments can arrive while a PIREP is being calculated.
        latest = BookingSnapshot(row)
        previous = BookingSnapshot({"data": original, "requested_at": row["requested_at"]})
        activity = {"uplinks", "ops_sent", "ops_issued", "hoppie_edno", "hoppie_last",
                    communications.PREFERENCE, communications.OVERRIDE}
        if {k: v for k, v in latest.items() if k not in activity} == {k: v for k, v in previous.items() if k not in activity}:
            return latest
    raise BookingConflict("This booking changed. Refresh before trying again.")


def update_booking(booking, pid=None, notify=True):
    save_booking(booking, pid, notify, existing=True)


def booking_cargo_in_use(con, pid, booking):
    try:
        checkpoint = acars_checkpoints.load(con, pid, booking["requested_at"])
    except (TypeError, ValueError):
        return True  # an unreadable but present checkpoint needs operator reconciliation
    if has_dated_departure(booking):
        # A dated preflight session is still subject to the existing no-show window.
        return bool(booking.get("soc_started_at") or dated.movement_evidence((checkpoint or {}).get("record")))
    session_ = SESSIONS.get(pid) or {}
    recorder = session_.get("recorder")
    recording_booking = getattr(recorder, "booking", {}) or {}
    return bool(releases.started(booking) or checkpoint
                or recording_booking.get("requested_at") == booking["requested_at"])


def remove_booking(con, pid, booking, *, canceled=False, scheduled_expiry=None, actor=None, human_expiration=False):
    cancel_requested = canceled
    summary = None
    if human_expiration:
        row = con.execute(booking_expiration.SELECT + " WHERE b.pilot_id=? AND b.requested_at=?",
                          (pid, booking["requested_at"])).fetchone()
        policy, _ = booking_expiration.policy(con)
        if not row or not policy["enabled"]:
            raise BookingConflict("Automated release is disabled or the booking has changed.")
        verdict = booking_expiration.evaluate(con, row, policy, globals(), time.time())
        if verdict["state"] != "eligible":
            raise BookingConflict(verdict["reason"])
        key = cargo_network.booking_cargo_key(booking, pid)
        summary = dict(awb_reservations=len(cargo_network.booking_release_rows(con, key)),
                       rotation_cargo=len(booking.get("rotation_aboard") or []))
    if canceled:
        filed = con.execute("""SELECT e.pirep_id FROM pireps p LEFT JOIN pirep_effects e ON p.id=e.pirep_id
                               WHERE p.pilot_id=? AND p.booking_key=?""",
                            (pid, str(booking.get("requested_at") or ""))).fetchone()
        pending_manual = con.execute("""SELECT 1 FROM pireps WHERE pilot_id=? AND source='Manual'
            AND review_status='Pending' AND json_valid(detail)
            AND json_extract(detail,'$.manual.booking_at')=? LIMIT 1""",
            (pid, booking["requested_at"])).fetchone()
        if pending_manual or (filed and filed["pirep_id"] is None):
            raise BookingConflict("A PIREP is being finalized for this booking. Finish filing before releasing it.")
        if filed:
            canceled = False
        elif not human_expiration and booking_cargo_in_use(con, pid, booking):
            raise BookingConflict("This flight is active or recoverable. Close tracking before releasing its booking.")
        elif scheduled_expiry is not None:
            expired, now = scheduled_expiry
            dated.record_cancellation(con, expired, now, booking)
        elif has_dated_departure(booking):
            now = time.time()
            if booked_departure_window(con, pid, booking, now)["state"] == "expired":
                sector = booking["mission"]["soc"]
                expired = con.execute("SELECT s.*,? AS pilot_id FROM soc_sector s WHERE id=? AND state='planned'",
                                      (pid,sector["id"])).fetchone()
                if expired:
                    dated.record_cancellation(con, expired, now, booking)
    manual_pireps.remember_booking(con, pid, booking)
    if canceled:
        cargo_network.return_rotation_cargo(con, booking, pid)
        if rotation := (booking.get("mission") or {}).get("soc_rotation"):
            rotations.cancel_sector(con, rotation["id"], rotation["index"],
                                    cargo_network.booking_cargo_key(booking, pid), time.time())
        cargo_network.release_booking(con, booking, pid,
                                      reason="human_expired" if human_expiration else "expired" if scheduled_expiry is not None else "cancelled",
                                      actor=actor or ("PAC SOC" if scheduled_expiry is not None else pid))
    if cancel_requested and cargo_network.booking_retains_cargo(con, cargo_network.booking_cargo_key(booking, pid)):
        raise BookingConflict("Booked cargo remains in this booking's custody. Ask Staff to reconcile it before closing the booking.")
    con.execute("DELETE FROM bookings WHERE pilot_id=? AND requested_at=?", (pid, booking["requested_at"]))
    if canceled:
        mission = booking.get("mission") or {}
        table = booking_board_table(mission)
        if table:
            status = ("'retired'" if legacy_partner.offer(mission) else "'open'") if table == "jobs" else "CASE WHEN expires>? THEN 'open' ELSE 'expired' END"
            args = (mission["id"], pid) if table == "jobs" else (time.time(), mission["id"], pid)
            scope = ""
            if table == "urgent" and (event_id := relief.event_key(mission)):
                scope = " AND json_extract(data,'$.relief.draft')=?"
                args += (event_id,)
            con.execute(f"""UPDATE {table} SET status={status}, pilot_id=NULL
                            WHERE id=? AND status='booked' AND (pilot_id=? OR pilot_id IS NULL){scope}""", args)
        released = va.release_airframe(con, booking.get("airframe"))
        if summary is not None:
            frame = con.execute("SELECT status,location FROM airframes WHERE reg=?",
                                (booking.get("airframe"),)).fetchone()
            summary.update(aircraft_released=released, aircraft_status=frame["status"] if frame else None,
                           aircraft_location=frame["location"] if frame else None)
    return summary


def expire_booking(con, pid, booking, *, scheduled_expiry=None):
    # The scheduled no-show sweep must not bypass OPS-01 holds or protection.
    if booking_expiration.policy(con)[0]["enabled"]:
        return False
    hold = con.execute("SELECT expiry_extension,expiry_grace FROM booking_expiry WHERE pilot_id=?", (pid,)).fetchone()
    if hold and max(hold["expiry_extension"] or 0, hold["expiry_grace"] or 0) > time.time():
        return False
    con.execute("SAVEPOINT booking_expiry")
    try:
        remove_booking(con, pid, booking, canceled=True, scheduled_expiry=scheduled_expiry)
    except BookingConflict:
        con.execute("ROLLBACK TO booking_expiry")
        return False
    finally:
        con.execute("RELEASE booking_expiry")
    return True


def maintain_dated_bookings():
    now = time.time()
    policy = dated.policy(settings())
    released = []
    batch_size = 24
    complete = False
    expired_rotation_bookings = f"""SELECT pilot_id,data,requested_at FROM bookings
        WHERE {dated.BOOKED_DEPARTURE} + ? <= ? AND json_extract(data,'$.mission.soc_rotation.id') IS NOT NULL
            AND json_extract(data,'$.soc_started_at') IS NULL LIMIT ?"""
    for _ in range(4):
        with closing(db()) as con, con:
            con.execute("PRAGMA busy_timeout=500")
            ops_enabled = booking_expiration.policy(con)[0]["enabled"]
            if (not dated.cancellation_candidates(con, now, policy, limit=1, include_booked=not ops_enabled)
                    and (ops_enabled or not con.execute(expired_rotation_bookings, (policy.late_hours*3600, now, 1)).fetchone())):
                complete = True
                break
            con.execute("BEGIN IMMEDIATE")
            ops_enabled = booking_expiration.policy(con)[0]["enabled"]
            candidates = dated.cancellation_candidates(con, now, dated.policy(settings()), limit=batch_size,
                                                       include_booked=not ops_enabled)
            for row in candidates:
                booking = json.loads(row["booking_data"]) if row["booking_data"] else None
                if booking:
                    booking.setdefault("requested_at", row["requested_at"])
                    if expire_booking(con, row["pilot_id"], booking, scheduled_expiry=(row,now)):
                        released.append(row["pilot_id"])
                elif rotations.covering(con, row["service"], row["leg"], row["service_day"], schedule_fleet()):
                    con.execute("INSERT OR IGNORE INTO soc_rotation_accounted_sector VALUES(?,?)", (row["id"], row["dep"]))
                else:
                    dated.record_cancellation(con, row, now)
            expired = [] if ops_enabled else con.execute(expired_rotation_bookings,
                (dated.policy(settings()).late_hours*3600, now, batch_size)).fetchall()
            for row in expired:
                if expire_booking(con, row["pilot_id"], BookingSnapshot(row)):
                    released.append(row["pilot_id"])
        if max(len(candidates), len(expired)) < batch_size:
            complete = True
            break
    for pid in released:
        notify_booking_cleared(pid)
    with closing(db()) as con, con:
        con.execute("PRAGMA busy_timeout=500")
        expired_accounting = """FROM soc_rotation_accounted_sector WHERE departure<?
            AND NOT EXISTS (SELECT 1 FROM soc_sector WHERE id=soc_rotation_accounted_sector.id)"""
        archive_before = now - dated.RETENTION_SECONDS
        prune_dated = dated.has_prune_candidates(con, now)
        if prune_dated or con.execute("SELECT 1 " + expired_accounting + " LIMIT 1", (archive_before,)).fetchone():
            con.execute("BEGIN IMMEDIATE")
            if prune_dated:
                dated.prune(con, now)
            con.execute("DELETE " + expired_accounting, (archive_before,))
        rotations.expire_waiting(con, now, policy, cargo_network.IDLE_RELEASE_S)
    return complete


def has_dated_departure(booking):
    mission = (booking or {}).get("mission") or {}
    sector = mission.get("soc") or {}
    # Communications can refer to a sector by ID without holding a dated flight.
    return "dep" in sector or str(mission.get("id") or "").startswith(dated.PREFIX)


def booked_departure_window(con, pid, booking, now):
    sector = booking["mission"].get("soc")
    if not sector or not sector.get("id") or not sector.get("number") or type(sector.get("dep")) not in (int, float):
        raise BookingConflict("The dated booking is missing its scheduled departure. Refresh the flight or ask Staff to review it.")
    checkpoint = acars_checkpoints.load(con, pid, booking["requested_at"])
    started = booking.get("soc_started_at") or (not booking.get("soc_session_demo")
        and dated.movement_evidence((checkpoint or {}).get("record")))
    window = dated.departure_window(con, sector, dated.policy(settings()), now, started=bool(started))
    if con.execute("""SELECT 1 FROM pireps WHERE pilot_id=? AND booking_key=?
                      AND review_status='Pending' AND COALESCE(demo,0)=0""",
                   (pid,str(booking["requested_at"]))).fetchone():
        window["state"] = "pending_review"
    return window


def track_dated_operation(con, pid, booking, record, *, record_movement=True):
    """Serialize the first observed movement with expiry and booking replacement."""
    if not has_dated_departure(booking):
        return None
    now = time.time()
    window = booked_departure_window(con, pid, booking, now)
    sector = booking["mission"]["soc"]
    if error := dated.departure_error(sector, window):
        return error
    if not releases.started(booking):
        return "Start tracking this dated flight in PAC ACARS first."
    observed = None if booking.get("soc_session_demo") else dated.movement_evidence(record)
    if observed and window["state"] != "in_progress":
        if booking.get("airframe") and (problem := aircraft_turnaround.problem(
                con, booking.get("asset_id"), booking["airframe"], observed)):
            return problem
        if observed < booking["release_start"]["at"] - 120 or observed > now + 120:
            return "The recorder's departure time does not match this tracking session."
        if error := dated.departure_error(sector, dated.window_status(
                sector["dep"], window["expires"], dated.policy(settings()), observed)):
            return error
    if record_movement and not booking.get("soc_started_at") and (observed or window["state"] == "in_progress"):
        booking["soc_started_at"] = observed or now
        persist_booking(con, booking, pid)
    return None


def verify_dated_telemetry(booking, record):
    if not has_dated_departure(booking) or booking.get("soc_started_at"):
        return None
    pid = va.current_pilot_id()
    observed = dated.movement_evidence(record)
    with closing(db()) as con, con:
        if observed:
            con.execute("BEGIN IMMEDIATE")
        current = con.execute("SELECT data,requested_at FROM bookings WHERE pilot_id=? AND requested_at=?",
                              (pid,booking["requested_at"])).fetchone()
        if not current:
            return "This dated booking is no longer held."
        return track_dated_operation(con, pid, BookingSnapshot(current), record, record_movement=bool(observed))


def notify_booking_cleared(pid):
    if "SI" in globals():
        SI.notify(pid, "flight finished or canceled")


def cancel_saved_booking(pid=None, *, expected=None):
    pid = _booking_pid(pid)
    with booking_writer() as con:
        row = con.execute("SELECT data, requested_at FROM bookings WHERE pilot_id=?", (pid,)).fetchone()
        if expected is not None and (not row or row["requested_at"] != expected):
            return False
        if row:
            remove_booking(con, pid, BookingSnapshot(row), canceled=True)
    notify_booking_cleared(pid)
    return True


def clear_booking(pid=None, *, expected=None):
    pid = _booking_pid(pid)
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT data, requested_at FROM bookings WHERE pilot_id=?", (pid,)).fetchone()
        if not row or (expected is not None and row["requested_at"] != expected):
            return False
        remove_booking(con, pid, BookingSnapshot(row))
    notify_booking_cleared(pid)
    return True


def all_bookings():
    """Every pilot's booked flight: [(pilot_id, booking)]. Used by the staff overview and the live map."""
    with db() as con:
        return [(r["pilot_id"], dict(BookingSnapshot(r))) for r in con.execute("SELECT pilot_id, data, requested_at FROM bookings")]


def migrate_booking_file():
    """PAC used to keep one booking for the whole site. Move it to the pilot who made it, once."""
    if not BOOKING_PATH.exists():
        return
    b = load_json(BOOKING_PATH, None)
    if b:
        pid = b.get("pilot_id") or settings().get("pilot_id") or "PAC0001"
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            if not con.execute("SELECT 1 FROM bookings WHERE pilot_id=?", (pid,)).fetchone():
                try:
                    acmi_fleet.require_ordinary_booking(con, b)
                except ValueError as exc:
                    app.logger.warning("Retained legacy booking file for staff review: %s", exc)
                    return
                known_time = booking_expiration.timestamp(b.get("requested_at"))
                b["requested_at"] = b.get("requested_at") or time.time()
                con.execute("INSERT INTO bookings (pilot_id, data, requested_at) VALUES (?,?,?)",
                            (pid, json.dumps(b), b["requested_at"]))
                if not known_time:
                    con.execute("INSERT INTO booking_expiry(pilot_id,unknown_at) VALUES(?,1)", (pid,))
        print(f"  Moved the booked flight {b.get('flight_number', '')} to {pid}.")
    BOOKING_PATH.rename(BOOKING_PATH.with_suffix(".json.moved"))


def remote_active():
    """A flight is being tracked by the PAC ACARS app (not yet handed over for filing)."""
    return bool(state.get("remote"))


def stop_tracking():
    """Tracking runs in the PAC ACARS app; nothing runs on the website any more."""
    state["thread"] = None


def flight_state_path(pid=None, *, create=True):
    """Each pilot's in-progress flight is kept separately, so a restart resumes everyone's."""
    d = DATA / "flights"
    if create:
        d.mkdir(exist_ok=True)
    return d / f"{re.sub(r'[^A-Za-z0-9_-]', '_', pid or va.current_pilot_id())}.pkl"


def save_flight_state(rec, pid=None):
    """Keeps an in-progress flight on disk so a server or sim restart can resume it."""
    try:
        path = flight_state_path(pid)
        tmp = path.with_suffix(".tmp")
        with open(tmp, "wb") as fh:
            pickle.dump({"recorder": rec, "source": session(pid).get("source_name")}, fh)
        os.replace(tmp, path)
    except Exception as e:
        print("Could not save flight state:", e)


def clear_flight_state(pid=None):
    flight_state_path(pid).unlink(missing_ok=True)


BACKUP_DIR = DATA / "backups"
BACKUP_KEEP = 14


def backup_limit():
    value = os.environ.get("PAC_APP_BACKUP_KEEP", str(BACKUP_KEEP))
    return min(100, max(1, int(value))) if value.isascii() and value.isdecimal() and len(value) <= 3 else BACKUP_KEEP


def portable_logbook_snapshot(target):
    """Create a verified standalone logbook using the online SQLite backup API."""
    database = Path(DB_PATH).resolve()
    with closing(database_maintenance.connect(database, readonly=True)) as source:
        size = database_maintenance.storage(source, database)["allocated"]
        if shutil.disk_usage(target.parent).free < size + database_maintenance.RESERVE:
            raise OSError("Insufficient filesystem headroom for a verified backup.")
        database_maintenance.engine.verified_backup(source, database, target, size,
                                                    full_check=True, space_check=False)
    with closing(sqlite3.connect(target)) as snapshot:
        if snapshot.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
            raise ValueError("Could not prepare a standalone backup logbook.")


def backup_data(reason="startup"):
    """Serialize server backups with administrative database maintenance."""
    with hold_maintenance(DB_PATH):
        database_maintenance.require_online(DB_PATH)
        return _backup_data(reason)


def _backup_data(reason):
    if not DB_PATH.exists():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = BACKUP_DIR / f"{stamp}-{reason}"
    if dest.exists():
        dest = BACKUP_DIR / f"{stamp}-{reason}-{uuid4().hex[:8]}"
    BACKUP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="backup-", dir=DATA) as folder:
        prepared = Path(folder) / "prepared"
        prepared.mkdir(mode=0o700)
        portable_logbook_snapshot(prepared / "logbook.db")
        for name in ("profile.json", "settings.json", "fleet_custom.json", "site.json", "booking.json", "secret_key",
                     "stand_positions.json", "liveries.json", acars_checkpoints.LEGACY_NAME):
            if (DATA / name).exists():
                shutil.copy2(DATA / name, prepared / name)
        for photo in DATA.glob("pilot_photo.*"):
            shutil.copy2(photo, prepared / photo.name)
        for directory in ("fleet_photos", shop_art.DIRECTORY):
            if (DATA / directory).exists():
                shutil.copytree(DATA / directory, prepared / directory)
        for relative in fleet_profiles.backup_members(prepared / "logbook.db", FLEET_PROFILE_ROOT):
            target = prepared / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(DATA / relative, target)
        verified = time.time()
        (prepared / "backup-complete.json").write_text(
            json.dumps({"completed_at": verified, "integrity_verified_at": verified}), encoding="utf-8")
        database_maintenance.flush_file(prepared / "logbook.db")
        database_maintenance.flush_file(prepared / "backup-complete.json")
        database_maintenance.flush_directory(prepared)
        os.replace(prepared, dest)
        database_maintenance.flush_directory(BACKUP_DIR)
    # Only routinely generated copies participate in rotating retention.
    rotating = sorted(path for path in BACKUP_DIR.iterdir() if path.is_dir() and not path.is_symlink()
                      and re.fullmatch(r"\d{8}-\d{6}-(startup|manual)(-[a-f0-9]{8})?", path.name)
                      and (path / "backup-complete.json").is_file())
    for old in rotating[:-backup_limit()]:
        shutil.rmtree(old, ignore_errors=True)
    return dest


def last_verified_backup():
    verified = None
    try:
        at = int((DATA / ".backup-verified").read_text(encoding="ascii"))
        if 0 < at <= time.time():
            verified = at
    except (OSError, ValueError):
        pass
    if BACKUP_DIR.is_dir():
        for path in BACKUP_DIR.iterdir():
            marker = path / "backup-complete.json"
            if path.is_symlink() or not marker.is_file() or not (path / "logbook.db").is_file():
                continue
            try:
                at = json.loads(marker.read_text(encoding="utf-8"))["integrity_verified_at"]
                if type(at) in (float, int) and 0 < at <= time.time():
                    verified = max(verified or 0, at)
            except (OSError, ValueError, TypeError, KeyError):
                continue
    return verified


# ---------------------------------------------------------------- full backup and restore (download / upload)
USER_FILES = ("logbook.db", "settings.json", "profile.json", "site.json", "fleet_custom.json", "booking.json", "secret_key",
              acars_checkpoints.LEGACY_NAME, "stand_positions.json", "liveries.json")
USER_DIRS = ("fleet_photos", "gallery", "downloads", "flights", "acars-builds", "profiles", "liveries", "network_logos", "transfers")
BACKUP_MARK = "pac-backup.json"


def full_backup_zip(path):
    """Everything that's yours, in one zip: logbook, settings, profile and photo, home-page text, fleet edits and photos,
    gallery and the sign-in key. The logbook is copied with SQLite's backup API, so it's safe while the site runs."""
    import tempfile
    import zipfile
    files = []
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        if DB_PATH.exists():
            with tempfile.TemporaryDirectory(dir=DATA) as folder:
                tmp = Path(folder) / "logbook.db"
                portable_logbook_snapshot(tmp)
                z.write(tmp, "logbook.db")
                files.append("logbook.db")
                for relative in fleet_profiles.backup_members(tmp, FLEET_PROFILE_ROOT):
                    z.write(DATA / relative, relative.as_posix())
                    files.append(fleet_profiles.DIRECTORY + "/…")
        for f in USER_FILES[1:]:
            if (DATA / f).exists():
                z.write(DATA / f, f)
                files.append(f)
        for f in DATA.glob("pilot_photo.*"):
            z.write(f, f.name)
            files.append(f.name)
        for d in (*USER_DIRS, shop_art.DIRECTORY):
            for f in (DATA / d).rglob("*") if (DATA / d).exists() else []:
                if f.is_file() and (d != shop_art.DIRECTORY or shop_art.ASSET_FILE.fullmatch(f.name)):
                    try:
                        z.write(f, f"{d}/{f.relative_to(DATA / d).as_posix()}")
                    except FileNotFoundError:
                        if d != shop_art.DIRECTORY:
                            raise
                        continue
                    files.append(f"{d}/…")
        z.writestr(BACKUP_MARK, json.dumps({"airline": "Pagani Air Cargo", "created": time.time(), "files": sorted(set(files))}, indent=2))
    return path


@app.get("/api/staff/backup/download")
def backup_download():
    import staff_roles
    import tempfile

    with closing(db()) as con:
        if not staff_roles.can_administer(con, auth.current_id()):
            return jsonify(error="Full backup export requires CEO and Site Administrator authority."), 403
    # Each download owns its archive until the WSGI response closes.
    archive = tempfile.TemporaryFile(dir=DATA)
    try:
        with hold_maintenance(DB_PATH):
            database_maintenance.require_online(DB_PATH)
            full_backup_zip(archive)
        length = archive.tell()
        archive.seek(0)
        filename = f"PAC-backup-{time.strftime('%Y-%m-%d-%H%M')}.zip"
        response = send_file(archive, as_attachment=True, download_name=filename, mimetype="application/zip")
        response.content_length = length
        response.cache_control.private = True
        response.cache_control.no_store = True
        return response
    except MaintenanceBusy as exc:
        archive.close()
        return jsonify(error=str(exc)), 409
    except BaseException:
        archive.close()
        raise


def _safe_member(name):
    """Only the files a backup may contain, and never a path that escapes data/."""
    if name.startswith("/") or ".." in Path(name).parts or "\\" in name:
        return False
    return (name in USER_FILES or name.startswith("pilot_photo.")
            or any(name.startswith(d + "/") and not name.endswith("/") for d in USER_DIRS))


def backup_release_changes(archive, names):
    builds = [name for name in names if name.startswith("acars-builds/") and _safe_member(name)]
    # Even a directory entry can make the restore replace the existing builds directory.
    replaces_builds = any(name.startswith("acars-builds/") for name in names)
    host_changed = False
    if "site.json" in names:
        with archive.open("site.json") as site:
            content = site.read(1_048_577)
        if len(content) > 1_048_576:
            raise ValueError("The backup site settings are too large.")
        incoming = json.loads(content)
        if not isinstance(incoming, dict):
            raise ValueError("The backup site settings are invalid.")
        host_changed = incoming.get("download_host", "") != va.site().get("download_host", "")
    if replaces_builds or host_changed:
        return {"restored_builds": builds, "replaces_build_directory": replaces_builds, "update_host_changed": host_changed}


@app.post("/api/staff/backup/restore")
def backup_restore():
    """Puts a full backup back. The current data is backed up first, so a restore can itself be undone."""
    actor = auth.current_id()
    with closing(db()) as con:
        if not staff_roles.can_administer(con, actor):
            return jsonify(error="Full backup restore requires CEO and Site Administrator authority."), 403
    if not auth.same_origin_browser_request(app):
        return jsonify(error="Use a same-origin request to restore a backup."), 403
    try:
        with hold_maintenance(DB_PATH):
            database_maintenance.require_online(DB_PATH, exclusive_change=True)
            return _backup_restore(actor)
    except MaintenanceBusy as exc:
        return jsonify(error=str(exc)), 409


def _backup_restore(actor):
    import tempfile
    import zipfile

    _sq = sqlite3
    f = request.files.get("backup")
    if not f:
        return jsonify({"error": "Choose a PAC backup file (.zip)."}), 400
    wal_restore_error = "Restore the logbook offline while PAC uses WAL. See the recovery procedure."
    with closing(db()) as con:
        if con.execute("PRAGMA journal_mode").fetchone()[0] == "wal":
            return jsonify(error=wal_restore_error), 409
    tmpdir = Path(tempfile.mkdtemp(prefix="restore-", dir=DATA))
    zpath = tmpdir / "backup.zip"
    try:
        f.save(zpath)
        with zipfile.ZipFile(zpath) as z:
            names = z.namelist()
            if BACKUP_MARK not in names or "logbook.db" not in names:
                return jsonify({"error": "That isn't a PAC backup (made with Download a full backup)."}), 400
            try:
                release_changes = backup_release_changes(z, names)
            except ValueError as exc:
                return jsonify(error=str(exc)), 400
            if release_changes and (denied := check_acars_release_request()):
                return denied
            z.extract("logbook.db", tmpdir)
            if acars_checkpoints.LEGACY_NAME in names:
                z.extract(acars_checkpoints.LEGACY_NAME, tmpdir)
            staged = tmpdir / "logbook.db"
            try:
                with closing(_sq.connect(staged)) as con:
                    con.row_factory = _sq.Row
                    ok = con.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and con.execute("SELECT COUNT(*) FROM pilots").fetchone()[0]
                    if ok:
                        ok = con.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete"
                    if ok:
                        prepare_database(con, legacy_checkpoint=tmpdir / acars_checkpoints.LEGACY_NAME)
                        pirep_documents.verify(con)
                        if not staff_roles.has_administrator(con):
                            return jsonify(error="The backup needs an eligible CEO with Site Administrator authority."), 400
            except (_sq.Error, pirep_documents.Unreadable):
                app.logger.exception("Backup database validation or migration failed")
                ok = False
            if not ok:
                return jsonify({"error": "The backup logbook could not be validated or migrated. The current logbook was kept."}), 400
            with ACARS_RELEASE_LOCK:
                release_changes = backup_release_changes(z, names)
                with closing(db()) as con:
                    if not staff_roles.can_administer(con, actor):
                        return jsonify(error="Full backup restore requires CEO and Site Administrator authority."), 403
                    if con.execute("PRAGMA journal_mode").fetchone()[0] == "wal":
                        return jsonify(error=wal_restore_error), 409
                    if release_changes and (acars_release_actor(con) != actor or not valid_acars_release_request(actor)):
                        return acars_release_denied()
                if release_changes:
                    # Write to the staged logbook so the restore retains its own audit record.
                    with closing(_sq.connect(staged)) as con, con:
                        staff_roles.audit(con, actor, "restore_acars_release", ACARS_RELEASE_AUDIT,
                                          {"active": acars_downloads()}, release_changes)
                try:
                    with closing(_sq.connect(staged)) as con:
                        restored_art = shop_art.restore_members(z, con, DATA / shop_art.DIRECTORY)
                        restored_art += fleet_profiles.restore_members(z, con, FLEET_PROFILE_ROOT)
                except ValueError as exc:
                    return jsonify({"error": str(exc)}), 400
                before = _backup_data("before-restore")  # the current state, in case you want it back
                for d in USER_DIRS:
                    if any(n.startswith(d + "/") for n in names) and (DATA / d).exists():
                        shutil.rmtree(DATA / d)
                if any(n.startswith("pilot_photo.") for n in names):
                    for old in DATA.glob("pilot_photo.*"):
                        old.unlink()
                restored = restored_art
                for n in names:
                    if n == "logbook.db" or not _safe_member(n):
                        continue
                    target = DATA / n
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(n) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    restored += 1
                # Other PAC processes detect the replacement by its file identity.
                os.replace(staged, DB_PATH)
                _MIGRATED[Path(DB_PATH).resolve()] = database_identity(DB_PATH)
                restored += 1
                app.secret_key = _secret_key()
    except zipfile.BadZipFile:
        return jsonify({"error": "That file isn't a zip."}), 400
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    state.update(recorder=None, remote=None, remote_status=None)
    return jsonify({"ok": True, "restored": restored, "safety_backup": before.name if before else None})


def list_backups():
    if not BACKUP_DIR.exists():
        return []
    out = []
    for p in sorted([p for p in BACKUP_DIR.iterdir() if p.is_dir()], key=lambda p: p.name, reverse=True):
        size = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
        out.append({"name": p.name, "size_kb": round(size / 1024), "path": str(p)})
    return out


@app.get("/api/staff/backups")
def staff_backups():
    return jsonify({"folder": str(BACKUP_DIR), "keep": backup_limit(), "backups": list_backups()})


@app.post("/api/staff/backups")
def staff_backup_now():
    try:
        d = backup_data("manual")
    except MaintenanceBusy as exc:
        return jsonify(error=str(exc)), 409
    except (OSError, sqlite3.Error, ValueError):
        app.logger.exception("Server backup failed")
        return jsonify(error="The server backup could not be created and verified."), 503
    return jsonify({"ok": bool(d), "folder": str(BACKUP_DIR), "backups": list_backups()})


def restore_flight_state():
    """At startup, bring back every pilot's in-progress flight."""
    if FLIGHT_STATE_PATH.exists():                      # the old single-pilot file
        try:
            pid0 = settings().get("pilot_id") or "PAC0001"
            FLIGHT_STATE_PATH.replace(flight_state_path(pid0))
        except Exception:
            pass
    for pid, booking in all_bookings():
        path = flight_state_path(pid)
        if not path.exists():
            continue
        try:
            with open(path, "rb") as fh:
                saved = pickle.load(fh)
            rec = saved["recorder"]
            if rec.booking.get("requested_at") == booking.get("requested_at"):
                session(pid).update(recorder=rec, source_name=saved.get("source"))
                print(f"  Restored {booking['flight_number']} for {pid}, ready to file.")
            else:
                path.unlink(missing_ok=True)
        except Exception as e:
            print("Could not restore the saved flight:", e)


@app.get("/api/pireps/<int:pid>/approach")
def pirep_approach(pid):
    """The final approach of a filed flight against the ideal 3-degree glidepath (for the approach chart)."""
    import analysis
    with db() as con:
        r = con.execute(f"""SELECT p.detail,{pirep_telemetry.COLUMNS}
            FROM pireps p {pirep_telemetry.JOIN} WHERE p.id=?""", (pid,)).fetchone()
    if not r:
        return jsonify({"error": "Flight not found."}), 404
    d = pirep_telemetry.full_detail(r)
    ap = analysis.approach_profile(d.get("profile"), d.get("landing_analysis"), gc_distance_nm)
    if not ap:
        return jsonify({"approach": None, "why": "This flight has no approach to chart (no runway was identified, or it didn't land)."})
    return jsonify({"approach": ap})


@app.get("/api/traffic")
def live_traffic():
    """Live VATSIM or IVAO traffic inside the map area (south,west,north,east), for the ACARS map."""
    net = request.args.get("net", "VATSIM").upper()
    if net not in ("VATSIM", "IVAO"):
        return jsonify({"error": "Choose VATSIM or IVAO."}), 400
    try:
        s_, w, n, e = (float(x) for x in request.args.get("bbox", "").split(","))
    except ValueError:
        return jsonify({"error": "Give the map area as south,west,north,east."}), 400
    try:
        planes = online.traffic(net, s_, w, n, e)
    except Exception as ex:
        return jsonify({"error": f"The {net} feed didn't answer ({ex.__class__.__name__}). Try again in a minute."}), 503
    return jsonify({"net": net, "count": len(planes), "planes": planes})


# ---------------------------------------------------------------- email
@app.get("/api/staff/mail")
def staff_mail():
    s_ = settings()
    return jsonify({"mail_from": s_.get("mail_from", ""), "mail_from_name": s_.get("mail_from_name", ""), "mail_reply_to": s_.get("mail_reply_to", ""),
                    "smtp_host": s_.get("smtp_host", ""), "smtp_port": s_.get("smtp_port", 587), "smtp_security": s_.get("smtp_security", "starttls"),
                    "smtp_user": s_.get("smtp_user", ""), "password_set": bool(s_.get("smtp_pass")), "ready": mailer.config_ready(s_),
                    "auto_welcome": s_.get("mail_auto_welcome", True), "auto_decline": s_.get("mail_auto_decline", False), **mailer.status})


@app.post("/api/staff/mail")
def staff_mail_save():
    b = request.json or {}
    st = load_json(SETTINGS_PATH, {})
    if "mail_from" in b:
        addr = str(b["mail_from"] or "").strip()
        if addr and not mailer.valid_email(addr):
            return jsonify({"error": "That isn't a valid email address."}), 400
        st["mail_from"] = addr
        if addr and b.get("autofill", True) and not str(b.get("smtp_host") or "").strip():
            st.update(mailer.guess(addr))        # fill in the server settings for a well-known provider
    for k in ("mail_from_name", "mail_reply_to", "smtp_host", "smtp_user", "smtp_security"):
        if k in b and str(b[k] or "").strip() != "":
            st[k] = str(b[k]).strip()
    if "smtp_port" in b:
        try:
            st["smtp_port"] = max(1, min(65535, int(b["smtp_port"])))
        except (TypeError, ValueError):
            return jsonify({"error": "The port must be a number, usually 587 or 465."}), 400
    if b.get("smtp_pass"):                        # blank means "keep the one already saved"
        st["smtp_pass"] = mailer.clean_password(b["smtp_pass"])   # app passwords are shown with spaces; they aren't part of it
    if b.get("clear_password"):
        st["smtp_pass"] = ""
    for k in ("auto_welcome", "auto_decline"):
        if k in b:
            st[f"mail_{k}"] = bool(b[k])
    save_json(SETTINGS_PATH, st)
    return staff_mail()


@app.post("/api/staff/mail/test")
def staff_mail_test():
    s_ = settings()
    to = str((request.get_json(silent=True) or {}).get("to") or s_.get("mail_from") or "").strip()
    if not mailer.valid_email(to):
        return jsonify({"error": f"{to or 'That'} isn't a valid email address."}), 400
    mailer.status.pop("suggest", None)
    ok, err = mailer.send(s_, to, "PAC email test", "This is a test from Pagani Air Cargo. Your airline's email account is working.\n\nPAC Operations Control",
                          "<p>This is a test from <b>Pagani Air Cargo</b>. Your airline's email account is working.</p><p>PAC Operations Control</p>", wait=True)
    if ok and mailer.status.get("suggest"):       # the fallback port worked: save it as the setting
        sug = mailer.status.pop("suggest")
        save_json(SETTINGS_PATH, {**load_json(SETTINGS_PATH, {}), **sug})
        return jsonify({"ok": True, "to": to, "changed": sug})
    return (jsonify({"ok": True, "to": to}) if ok else (jsonify({"error": err}), 502))


@app.post("/api/staff/mail/diagnose")
def staff_mail_diagnose():
    return jsonify(mailer.diagnose(settings()))


@app.post("/api/staff/letter/send")
def staff_letter_send():
    """Send a letter that staff have on screen (any edits they made are kept)."""
    b = request.json or {}
    to, subject, text = str(b.get("to") or "").strip(), str(b.get("subject") or "").strip(), str(b.get("text") or "")
    if not (to and subject and text):
        return jsonify({"error": "The letter needs an address, a subject and a message."}), 400
    ok, err = mailer.send(settings(), to, subject, text, b.get("html"), wait=True)
    return (jsonify({"ok": True, "to": to}) if ok else (jsonify({"error": err}), 502))


# ---------------------------------------------------------------- Discord
@app.get("/api/staff/discord")
def staff_discord():
    s = settings()
    url = s.get("discord_webhook") or ""
    return jsonify({"webhook_set": bool(url), "webhook_hint": ("…" + url[-6:]) if url else "", "departures": s.get("discord_departures", True),
                    "arrivals": s.get("discord_arrivals", True), **discord_post.status})


@app.post("/api/staff/discord")
def staff_discord_save():
    b = request.json or {}
    st = load_json(SETTINGS_PATH, {})
    if "webhook" in b:
        url = str(b["webhook"] or "").strip()
        if url and not discord_post.valid_webhook(url):
            return jsonify({"error": "That isn't a Discord webhook address. In Discord: channel settings › Integrations › Webhooks › Copy Webhook URL."}), 400
        st["discord_webhook"] = url
    for k in ("departures", "arrivals"):
        if k in b:
            st[f"discord_{k}"] = bool(b[k])
    save_json(SETTINGS_PATH, st)
    return staff_discord()


@app.post("/api/staff/discord/test")
def staff_discord_test():
    url = settings().get("discord_webhook")
    if not url:
        return jsonify({"error": "Add a webhook address first."}), 400
    ok, err = discord_post.post(url, {"content": "✅ Pagani Air Cargo is connected. Departures and arrivals will appear here."}, wait=True)
    return (jsonify({"ok": True}) if ok else (jsonify({"error": err}), 502))


@app.post("/api/discord/share")
def discord_share():
    """Posts a landing card or monthly recap image (a PNG made in the browser) to the Discord channel."""
    import base64
    url = settings().get("discord_webhook")
    if not url:
        return jsonify({"error": "Discord isn't set up. Staff › Site and rules › Discord."}), 400
    b = request.json or {}
    data = str(b.get("image") or "")
    if not data.startswith("data:image/png;base64,"):
        return jsonify({"error": "No image to post."}), 400
    try:
        png = base64.b64decode(data.split(",", 1)[1], validate=True)
    except Exception:
        return jsonify({"error": "The image couldn't be read."}), 400
    if len(png) > 7_500_000:
        return jsonify({"error": "The image is too large for Discord."}), 400
    text = str(b.get("text") or "")[:300]
    name = re.sub(r"[^\w.-]", "_", str(b.get("filename") or "pac.png"))[:60]
    discord_post.post(url, {"content": text}, image=png, filename=name if name.endswith(".png") else name + ".png")
    return jsonify({"ok": True})


# ---------------------------------------------------------------- flight planning helper
CEILING_FL = {"B738F": 370, "B732F": 350, "B733F": 370, "B722F": 350, "A306F": 350, "A332F": 390, "MD11F": 370, "B752F": 390,
              "B763F": 390, "B77F": 410, "B742F": 350, "B744F": 410, "B748F": 410}


def initial_course(a, b):
    import math
    la1, la2, dl = math.radians(a["lat"]), math.radians(b["lat"]), math.radians(b["lon"] - a["lon"])
    y = math.sin(dl) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def weight_ceiling_fl(ceiling, tow_lbs, mtow_lbs):
    """How high a jet can sensibly start the cruise at this take-off weight. The type's ceiling is for a light
    aircraft; near max take-off weight the buffet margin closes in about 3,000-4,000 ft lower (a 737-800 at 163,000 lb
    tops out around FL340-350, not FL370), so the first level is capped by weight. Step climbs come later as fuel burns."""
    if not tow_lbs or not mtow_lbs:
        return ceiling
    f = tow_lbs / mtow_lbs
    drop = 40 if f > 0.9 else 30 if f > 0.85 else 20 if f > 0.8 else 10 if f > 0.75 else 0
    return ceiling - drop


def suggest_cruise(ac_code, dist, course, tow_lbs=None):
    """Highest level for the direction of flight (odd levels eastbound, even westbound; ICAO RVSM),
    no higher than suits the distance, the aircraft's ceiling and (with tow_lbs) its take-off weight."""
    top = FLEET.get(ac_code, {}).get("ceiling_fl") or CEILING_FL.get(ac_code, 370)
    ceiling = weight_ceiling_fl(top, tow_lbs, FLEET.get(ac_code, {}).get("mtow_lbs"))
    cap = min(ceiling, int((100 + dist * 0.6) // 10 * 10))
    east = course < 180
    levels = [fl for fl in range(90, 420, 10) if (fl // 10) % 2 == (1 if east else 0)]
    cands = [fl for fl in levels if fl <= cap] or [levels[0]]
    fl = cands[-1]
    why = (f"{'eastbound' if east else 'westbound'} ({round(course):03d}°): {'odd' if east else 'even'} levels; "
           f"the {FLEET.get(ac_code, {}).get('name', ac_code)} tops out around FL{top}")
    if ceiling < top:
        why += f"; at about {round(tow_lbs, -3):,.0f} lb take-off weight it can't start higher than about FL{ceiling} (step climb later)"
    if cap < ceiling:
        why += f"; a {round(dist)} nm leg doesn't need more than about FL{cap}"
    if dist > 3000:
        why += "; plan step climbs as the fuel burns off"
    return fl, why


def runway_ends(icao, min_ft):
    import analysis
    out = []
    for r in analysis.runways(RESOURCE_DATA).get(icao, []):
        length = r[10] or 0
        if length < min_ft:
            continue
        out.append({"id": r[0], "hdg": r[3], "length_ft": length})
        out.append({"id": r[5], "hdg": r[8], "length_ft": length})
    return out


def pick_runway(icao, min_ft, wx):
    """The runway end with the most headwind (among those long enough), from the METAR wind."""
    import math
    ends = runway_ends(icao, min_ft)
    if not ends:
        return {"icao": icao, "note": "No runway data for this airport."}
    w = (wx or {}).get("wind") or {}
    spd, wdir = w.get("spd") or 0, w.get("dir")
    if wdir is None or spd < 3:
        best = max(ends, key=lambda e: e["length_ft"])
        return {"icao": icao, "runway": best["id"], "length_ft": best["length_ft"], "wind": wx.get("wind_text") if wx else None,
                "note": "Calm or variable wind: expect the longest runway, or the one in the ATIS." if wx else
                        "No current weather: expect the longest runway, or check the ATIS."}
    def comp(e):
        a = math.radians(wdir - e["hdg"])
        return spd * math.cos(a), spd * math.sin(a)
    best = max(ends, key=lambda e: (round(comp(e)[0]), e["length_ft"]))
    head, cross = comp(best)
    return {"icao": icao, "runway": best["id"], "length_ft": best["length_ft"], "wind": wx.get("wind_text"),
            "headwind_kt": round(head), "crosswind_kt": round(abs(cross)), "cross_from": "right" if cross > 0 else "left",
            "gust_kt": w.get("gust")}


def suggest_alternate(dest, min_ft, *, nearby=None):
    if nearby is None and AIRPORTS is _ALTERNATE_AIRPORTS:
        match = next(((d, icao) for _, d, icao, runway in _scheduled_alternates(dest["icao"], dest["lat"], dest["lon"])
                      if runway >= min_ft), None)
        if match is None:
            return None
        d, icao = match
        airport = AIRPORTS[icao]
        return {"icao": icao, "name": airport["name"], "city": airport.get("city"),
                "distance_nm": round(d), "rwy_ft": airport.get("rwy_ft")}
    cands = []
    for icao, a in AIRPORTS.items() if nearby is None else nearby:
        if icao == dest["icao"] or (a.get("rwy_ft") or 0) < min_ft or a.get("size") not in ("L", "M"):
            continue
        if abs(a["lat"] - dest["lat"]) > 4.2:   # latitude alone already exceeds the 250 nm search radius
            continue
        d = gc_distance_nm(dest["lat"], dest["lon"], a["lat"], a["lon"])
        if aircraft_performance.MIN_ALTERNATE_NM <= d <= 250:
            cands.append((0 if a.get("size") == "L" else 1, d, icao, a))
    if not cands:
        return None
    _s, d, icao, a = min(cands)
    return {"icao": icao, "name": a["name"], "city": a.get("city"), "distance_nm": round(d), "rwy_ft": a.get("rwy_ft")}


@lru_cache(maxsize=4096)
def _scheduled_alternates(icao, lat, lon):
    """Reuse immutable geometry across equipment with different runway requirements."""
    latitude = math.floor(lat)
    candidates = []
    for band in range(latitude - 5, latitude + 6):
        for key, airport in _ALTERNATES_BY_LATITUDE.get(band, ()):
            if key == icao or airport.get("size") not in ("L", "M") or abs(airport["lat"] - lat) > 4.2:
                continue
            distance = gc_distance_nm(lat, lon, airport["lat"], airport["lon"])
            if aircraft_performance.MIN_ALTERNATE_NM <= distance <= 250:
                candidates.append((airport["size"] != "L", distance, key, airport.get("rwy_ft") or 0))
    return tuple(sorted(candidates))


def scheduled_alternate_nm(icao, lat, lon, min_ft):
    if AIRPORTS is not _ALTERNATE_AIRPORTS:
        alternate = suggest_alternate({"icao": icao, "lat": lat, "lon": lon}, min_ft)
        return alternate["distance_nm"] if alternate else 150
    return next((round(distance) for _, distance, _, runway in _scheduled_alternates(icao, lat, lon)
                 if runway >= min_ft), 150)


def scheduled_payload_limit(route, code):
    ac = FLEET[code]
    dest = route["destination"]
    alternate = scheduled_alternate_nm(dest["icao"], dest["lat"], dest["lon"], ac.get("min_rwy_ft") or 6000)
    return aircraft_performance.estimated_payload(code, ac, route["distance_nm"], alternate) or 0


def plan_estimate(m, ac_code, *, con=None, route_distance=None):
    """Cruise level, alternate and fuel estimate for a mission on one type (no weather needed)."""
    ac = FLEET[ac_code]
    o, d = m["origin"], m["destination"]
    dist = route_distance if route_distance is not None else gc_distance_nm(o["lat"], o["lon"], d["lat"], d["lon"])
    course = initial_course(o, d)
    fl, why = None, None      # set below, once the take-off weight is known
    altn = suggest_alternate(d, ac.get("min_rwy_ft") or 6000)
    fuel = planning_fuel(ac, dist, altn["distance_nm"] if altn else 150)
    # take-off weight as this pilot's SimBrief airframe would weigh it (learned_dow), for the weight-capped cruise level
    tow = None
    if not m.get("training") and m.get("category") not in ("Ferry", "Checkride"):
        try:
            mzfw = (dispatch.LIMITS.get(ac_code) or (round((ac.get("mtow_lbs") or 150000) * .75, -2),))[0]
            learned = learned_dow(ac_code, con=con)
            dow = learned["dow"] if learned else mzfw - (ac.get("max_payload_lbs") or 0)
            payload = min(int(m.get("payload_lbs") or 0), int(ac.get("max_payload_lbs") or 0))
            tow = dow + payload + fuel["block"] - fuel["taxi"]
        except Exception:
            tow = None
    fl, why = suggest_cruise(ac_code, dist, course, tow)
    return {"distance": dist, "course": course, "cruise_fl": fl, "cruise_why": why, "alternate": altn, "fuel": fuel, "est_tow_lbs": tow}


def prelim_seed(m, ac_code):
    """Today's preliminary load sheet for this pilot, flight and type. Booking without one uses the same seed,
    so the release always shows the load the flight page showed."""
    profile = m.get("scheduled_demand")
    day = profile["id"] if profile else int(time.time() // 86400)
    return f"PRE|{m['id']}|{ac_code}|{va.current_pilot_id() or 'guest'}|{day}"


_DOW_CACHE = {}


def learned_dow(code, pilot_id=None, *, con=None):
    """The dry operating weight of this type in the SimBrief profiles PAC pilots actually fly: the median of
    (zero fuel weight - payload) over the last 25 filed flights with an OFP. Needs 3 flights; cached for 10 minutes.
    The pilot's own plans come first: once they have 3 on this type, their figure is used, because SimBrief airframes
    differ by thousands of pounds (the PMDG 737-800BCF is about 4,500 lb heavier empty than SimBrief's generic 737-800).
    pilot_id defaults to the signed-in pilot; pass "" for the fleet-wide figure only.
    Returns {"dow": lb, "flights": n, "mine": bool} or None (then the published-limits estimate applies)."""
    if pilot_id is None:
        try:
            pilot_id = va.current_pilot_id() or ""
        except Exception:
            pilot_id = ""
    if pilot_id:
        mine = _learned_dow(code, pilot_id, con=con)
        if mine:
            return mine
    return _learned_dow(code, "", con=con)


def _learned_dow(code, pilot_id, *, con=None, profile=None, fresh=False):
    key = (code, pilot_id)
    hit = _DOW_CACHE.get(key)
    if not fresh and hit and time.time() - hit[0] < 600:
        return hit[1]
    mtow = (profile if profile is not None else FLEET.get(code) or {}).get("mtow_lbs") or 0
    vals = []
    try:
        with (closing(db()) if con is None else nullcontext(con)) as source:
            eligible = "aircraft=:aircraft AND demo=0 AND detail IS NOT NULL"
            recent = f"SELECT id FROM pireps WHERE {eligible} AND pilot_id=:pilot ORDER BY filed_at DESC LIMIT 60"
            history = ""
            # Fetch the latest identifiers through the recency index. Use the original
            # lookup for tied or missing dates, including a tie across the 60-row cutoff.
            # The text predicate limits the new index to the opt-in recency lookup.
            if not pilot_id:
                history = f"""WITH latest AS MATERIALIZED (
                        SELECT id, filed_at FROM pireps WHERE {eligible} AND typeof(aircraft)='text'
                        ORDER BY filed_at DESC LIMIT 61
                    ), distinct_dates AS (SELECT COUNT(*)=COUNT(DISTINCT filed_at) FROM latest)"""
                recent = f"""SELECT id FROM (
                        SELECT id FROM latest WHERE (SELECT * FROM distinct_dates) ORDER BY filed_at DESC LIMIT 60
                    ) UNION ALL SELECT id FROM (
                        SELECT id FROM pireps WHERE {eligible} AND NOT (SELECT * FROM distinct_dates)
                        ORDER BY filed_at DESC LIMIT 60
                    )"""
            rows = source.execute(f"""{history}
                SELECT json_extract(detail, '$.ofp.zfw_lbs') AS zfw,
                       json_extract(detail, '$.ofp.payload_lbs') AS pl
                FROM pireps WHERE id IN ({recent}) ORDER BY filed_at DESC""",
                {"aircraft": code, "pilot": pilot_id}).fetchall()
        for r in rows:
            try:
                zfw, pl = float(r["zfw"] or 0), float(r["pl"] or 0)
            except (TypeError, ValueError):
                continue
            dow = zfw - pl
            if zfw > 0 and mtow and mtow * 0.3 < dow < mtow * 0.85:   # skip broken or foreign plans
                vals.append(dow)
            if len(vals) >= 25:
                break
    except Exception:
        vals = []
    out = None
    if len(vals) >= 3:
        vals.sort()
        mid = len(vals) // 2
        out = {"dow": round(vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2), "flights": len(vals), "mine": bool(pilot_id)}
    if not fresh:
        _DOW_CACHE[key] = (time.time(), out)
    return out


def airframe_ownership(code, reg):
    if reg:
        with db() as con:
            row = con.execute("SELECT type,ownership FROM airframes WHERE reg=?", (str(reg).upper(),)).fetchone()
            if row and row["type"] in (code, *heritage_types(code)):
                return row["ownership"]
    return None


def wet_lease_airframe(code, reg):
    return airframe_ownership(code, reg) == "wet_lease"


def booking_with_operating_terms(booking):
    if booking.get("operating_terms"):
        return booking
    ac = economics.legacy_cost_basis(FLEET.get(booking["aircraft"], {}))
    ownership = airframe_ownership(tail_type(booking), booking.get("airframe"))
    return {**booking, "operating_terms": economics.operating_terms(ac, ownership)}


def fit_mission(m, code, *, rules=None, wet_lease=False, con=None):
    """The mission as this aircraft can really carry it: what fits in the hold (volume.booking_mission), then what
    keeps the zero fuel weight inside the type's limit. The published max payload assumes a light aircraft; the load
    sheet weighs the aircraft as PAC pilots' SimBrief plans do (learned_dow), and when that's heavier the full max
    payload would put the flight over MZFW before a pound of fuel goes on. Returns `m` itself when nothing changes;
    otherwise a copy with the payload cut and the reason under "weight_cap"."""
    rules = settings() if rules is None else rules
    if m and m.get("scheduled_demand") and wet_lease:
        if sector := m.get("soc") or m.get("soc_basic"):
            m = {**m, "payload_lbs": sector["baseline_payload"]}
            m.pop("scheduled_demand", None)
            m.pop("cargo_density", None)
        else:
            m = ROUTES[m["id"]]  # the contracted aircraft uses the existing wet-lease load
    m = volume.prepare_mission(m, FLEET.get(code), rules, wet_lease=wet_lease)
    m = volume.booking_mission(m, code, FLEET, rules)
    if not m or m.get("training") or m.get("category") in ("Ferry", "Checkride"):
        return m
    lim, learned = dispatch.LIMITS.get(code), learned_dow(code, con=con)
    want = int(m.get("payload_lbs") or 0)
    if not lim or not learned or want <= 0:
        return m
    import people
    riders = people.total(people.aboard(m)) * people.STANDARD_LBS    # grooms, couriers, engineers count toward ZFW too
    dow = round(learned["dow"], -2)                                   # as the load sheet rounds it
    cap = int((lim[0] - dow - riders) // 100 * 100)
    if cap <= 0 or want <= cap:
        return m
    out = dict(m)
    out["payload_lbs"] = cap
    out["weight_cap"] = {"from_lbs": want, "lbs": cap, "mzfw_lbs": lim[0], "dow_lbs": dow, "riders_lbs": riders,
                         "flights": learned["flights"], "mine": learned.get("mine", False), "aircraft": code}
    return out


def manifest_seed_ok(seed):
    """A preliminary load sheet's seed, as handed back by the browser: short plain text only."""
    seed = str(seed or "")
    return seed if seed.startswith("PRE|") and len(seed) <= 120 and seed.isprintable() else None


def flight_manifest_seed(mission, code, supplied=None):
    seed = prelim_seed(mission, code)
    return seed if mission.get("scheduled_demand") else manifest_seed_ok(supplied) or seed


def transfer_room(m, code, ofp=None, *, pilot_id=None, require_empty_fit=False, dry_weight_lbs=None, con=None,
                  profile=None, estimate_dow=True):
    """The most this aircraft can lift on this leg, own freight and transfer freight together: the lowest of its max
    payload, MZFW, and MTOW / MLW with the fuel planned (the OFP's, else PAC's estimate), weighing the aircraft as
    pilots' SimBrief plans do (learned_dow). Transfer freight rides on top of the flight's own load up to this."""
    ac = profile if profile is not None else FLEET.get(code) or {}
    max_pl = int(ac.get("max_payload_lbs") or 0)
    if not max_pl:
        return 0
    dow = dry_weight_lbs
    if dow is None and estimate_dow:
        learned = learned_dow(code, pilot_id, con=con)
        dow = round(learned["dow"], -2) if learned else None
    import people
    riders = people.total(people.aboard(m)) * people.STANDARD_LBS
    ofp = ofp or {}
    if m.get(cargo_orders.SETTING) and ofp.get("zfw_lbs"):
        inferred = int(ofp["zfw_lbs"]) - int(ofp.get("payload_lbs") or 0) - riders
        dow = max(dow or 0, inferred)
    try:
        f = plan_estimate(m, code, con=con)["fuel"] if not ofp.get("block_fuel_lbs") else {}
    except Exception:
        f = {}
    block = int(ofp.get("block_fuel_lbs") or f.get("block") or 0)
    taxi = int(ofp.get("taxi_fuel_lbs") or f.get("taxi") or 0)
    trip = int(ofp.get("trip_fuel_lbs") or f.get("trip") or 0)
    if problem := aircraft_performance.fuel_problem(ac, block, trip, taxi,
            int(ofp.get("reserve_fuel_lbs") or f.get("final_reserve") or 0), tolerance=2):
        if require_empty_fit:
            raise ValueError(problem)
        return 0
    caps = [aircraft_performance.payload_headroom(code, ac, block, trip, taxi, dry_weight=dow, riders=riders)]
    if m.get("volume_cap"):      # the hold is already full by volume: transfer freight takes the place of the own load
        caps.append(int(m.get("payload_lbs") or 0))
    if require_empty_fit and min(caps) < 0:
        raise ValueError("The aircraft exceeds a weight limit with the planned fuel before cargo is loaded.")
    return max(0, int(min(caps) // 100 * 100))


def review_human_performance(booking, *, preliminary=False, estimate=None):
    """Use reviewed OFP figures when complete, or PAC's estimate for this actual sector."""
    mission, code = booking["mission"], booking["aircraft"]
    ofp = booking.get("ofp") or {}
    profile = FLEET[code]
    dry_weight = None
    validated = bool(complete_ofp(ofp))
    if validated:
        errors, _ = validate_ofp(ofp, mission, code)
        distance = float(ofp["distance_nm"])
        direct = gc_distance_nm(mission["origin"]["lat"], mission["origin"]["lon"],
                                mission["destination"]["lat"], mission["destination"]["lon"])
        if distance < direct * .8:
            errors.append("The OFP route distance is shorter than the booked sector. Generate a plan for this flight.")
        problem = errors[0] if errors else None
        fuel = {key: float(ofp[key]) for key in OFP_FUEL}
        dry_weight = float(ofp["zfw_lbs"]) - float(ofp["payload_lbs"])
    else:
        problem = ofp_performance_problem(ofp, code) if ofp else None
        estimate = plan_estimate(mission, code) if estimate is None else estimate
        distance = estimate["distance"]
        fuel = dict(zip(OFP_FUEL, (estimate["fuel"][key] for key in ("block", "trip", "taxi", "final_reserve"))))
    room = 0
    if not problem:
        try:
            room = transfer_room(mission, code, fuel, require_empty_fit=True, dry_weight_lbs=dry_weight)
        except ValueError as exc:
            problem = str(exc)
    if following := mission.get("rotation_payload_sectors"):
        room = min(room, *(stock_payload_limit(leg, code) for leg in following))
    if validated and not (mission.get(cargo_orders.SETTING) or booking.get("reviewed_load_revision") or booking.get("dispatch")):
        room = min(room, int(float(ofp["payload_lbs"])))
    if problem:
        problem += " Review the load and routing or provide a validated SimBrief OFP."
        if not preliminary:
            raise ValueError(problem)
    booking["cargo_room_lbs"] = room
    booking["performance_plan"] = {"method": "simbrief" if validated and not problem else "estimated",
                                   "fuel": fuel, "range_advisory": aircraft_performance.range_notice(code, profile, distance),
                                   "problem": problem}


def recorded_trial_cube(item):
    """Use retained cube only when this shipment needs no paperwork enrichment."""
    data = item["data"]
    doc = data.get("awb_doc") or {}
    track = doc.get("track") or []
    if (item.get("commercial_uld") or not uld_load.buildup_evidence(item) or not data.get("service")
            or not (data.get("consignee") or {}).get("name") or not isinstance(track, list)
            or any(not isinstance(event, dict) for event in track)):
        return None
    return doc.get("vol_m3")


def automatic_cargo(con, mission, aircraft, *, room, pilot_id=None, now=None, eligible=None, max_shipments=None,
                    arrival_at=None, check_manifest=None, initial=(), diagnostics=None):
    """Recommend whole AWBs that advance their routing and fit the release."""
    origin, dest = mission["origin"]["icao"], mission["destination"]["icao"]
    if eligible is None:
        eligible = cargo_network.transfer_options(con, origin, dest, scheduled_connectivity(con), pilot_id,
                                                  now=now, release_fields=True, mission=mission)
    unload = (mission.get("soc_rotation") or {}).get("unload", dest)
    if not eligible:
        return list(initial)
    requested_arrival_at = arrival_at
    if cargo_network.revised_dispatch():
        if arrival_at is None:
            block = mission.get("target_block_min") or plan_estimate(mission, aircraft, con=con)["fuel"]["est_block_min"]
            arrival_at = (now if now is not None else time.time()) + block * 60
        arrival_at += sum(leg["target_block_min"] + leg["ground_before_min"]
                          for leg in mission.get("rotation_payload_sectors", ())) * 60
    else:
        arrival_at = None
    options = sorted(eligible, key=lambda item: cargo_network.release_priority(item, unload, arrival_at))
    booking = {"mission": cargo_orders.empty_offer(mission), "aircraft": aircraft, "ofp": None,
               "flight_number": mission["id"], "requested_at": now or time.time(), "manifest_seed": "allocation"}
    captain = {"id": cargo_orders.ORDER_PILOT, "name": "PAC Operations"}
    empty = dispatch.generate(booking, FLEET, captain)
    slots = dispatch.transfer_slots(empty)
    packing = dict(positions=len(slots), max_unit_lbs=max((slot[2] for slot in slots), default=0),
                   physically_available_lbs=sum(slot[2] for slot in slots))
    buildup = dispatch.uses_buildup(booking)
    allocation = uld_load.AllocationTrials() if buildup and uld_load.mode.get() == "combined" else None
    source_problem = allocation.problem if allocation is not None else cargo_manifest.problem
    occupied, usable = 0, volume.effective_capacity_m3(FLEET[aircraft])
    selected, remaining = list(initial), cargo_manifest.weight(room)
    if selected:
        existing = build_dispatch_with_transfers(booking, selected, room_lbs=room, captain=captain, packing_state=packing)
        if check_manifest:
            check_manifest(existing)
        remaining -= cargo_manifest.weight(existing["totals" if packing.get("can_repack") else "weights"][
            "weight_lbs" if packing.get("can_repack") else "payload_lbs"])
        occupied = volume.consignment(existing)[1] if usable else 0
    seen = {item["id"] for item in selected}
    awbs = {item["awb"] for item in selected}
    net = sum((cargo_manifest.weight(item["gross_weight_lbs"]) for item in selected), Decimal(0))
    recorded_cubes = None
    if (allocation is not None and check_manifest is None and not mission.get("soc_rotation")
            and not empty["positions"] and not empty["shipments"] and len(awbs) == len(selected)):
        initial_cubes = [recorded_trial_cube(item) for item in selected]
        if all(initial_cubes):
            recorded_cubes = initial_cubes
    lightweight_accepted = False
    trial_rejections = {} if diagnostics is not None else None
    for item in options:
        if item["id"] in seen:
            continue
        if ((not buildup and packing["positions"] == 0) or remaining <= 0
                or (max_shipments is not None and len(selected) >= max_shipments)):
            break
        weight = cargo_manifest.positive(item["gross_weight_lbs"])
        if weight is None or weight > remaining or (not buildup and weight > packing["physically_available_lbs"]):
            continue
        if not cargo_network.automatic_progress(item, origin, unload):
            continue
        if source_problem(item) or not uld_load.open_space_allows(item, packing, allocation):
            continue
        units = item["data"]["unit_details"]
        if not buildup and (len(units) > packing["positions"] or any(
                cargo_manifest.weight(unit["weight_lbs"]) > packing["max_unit_lbs"] * unit["pieces"] for unit in units)):
            continue
        cube = (item["data"].get("awb_doc") or {}).get("vol_m3")
        if usable and cube and occupied + cube > usable + .01:
            continue
        try:
            trial = {}
            if allocation is not None:
                allocation.begin()
            candidates = [*selected, item]
            gross = None
            trial_cube = recorded_trial_cube(item) if recorded_cubes is not None and item["awb"] not in awbs else None
            if trial_cube:
                gross = dispatch.transfer_trial(empty, dict(booking, cargo_room_lbs=room), candidates,
                                                trial, allocation, net + weight)
            if gross is None:
                if trial_cube:
                    # Resolve a quantity discrepancy through the normal manifest validation.
                    trial = {}
                    allocation.begin()
                manifest = build_dispatch_with_transfers(booking, candidates, room_lbs=room,
                                                         captain=captain, packing_state=trial, allocation=allocation)
                if check_manifest:
                    check_manifest(manifest)
                gross = manifest["weights"]["payload_lbs"]
                trial_occupied = volume.consignment(manifest)[1] if usable else 0
            else:
                trial_occupied = sum([*recorded_cubes, trial_cube]) if usable else 0
                if usable and trial_occupied > usable + .01:
                    raise ValueError("The manifested load exceeds the aircraft's usable cargo volume. Review the load sheet and leave units or transfers behind.")
                lightweight_accepted = True
        except ValueError as exc:
            if trial_rejections is not None:
                reason = getattr(exc, "reason", "Aircraft weight, ULD positions or cargo volume")
                trial_rejections[reason] = trial_rejections.get(reason, 0) + 1
            continue
        selected.append(item)
        awbs.add(item["awb"])
        net += weight
        if trial_cube:
            recorded_cubes.append(trial_cube)
        else:
            recorded_cubes = None
        if allocation is not None:
            allocation.accept(item)
        # A later trial may recover equipment tare by reusing or repacking positions.
        used = net if trial.get("can_repack") else cargo_manifest.weight(gross)
        remaining = cargo_manifest.weight(room) - used
        packing = trial
        occupied = trial_occupied
    if lightweight_accepted:
        # Validate the result through the complete manifest path. Unusual
        # legacy evidence can still fall back to individual full trials.
        try:
            build_dispatch_with_transfers(booking, selected, room_lbs=room, captain=captain, packing_state={})
        except ValueError:
            return automatic_cargo(con, mission, aircraft, room=room, pilot_id=pilot_id, now=now, eligible=eligible,
                                   max_shipments=max_shipments, arrival_at=requested_arrival_at,
                                   check_manifest=lambda _: None, initial=initial, diagnostics=diagnostics)
    for reason, count in (trial_rejections or {}).items():
        diagnostics[reason] = diagnostics.get(reason, 0) + count
    return selected


def cargo_transfer_selection(body, mission, aircraft, ofp=None, booking_key=None, *, room=None, pilot_id=None):
    ids = body.get("cargo_transfer_ids")
    pilot_id = pilot_id or va.current_pilot_id()
    unified = mission.get(cargo_orders.SETTING) is True
    rotation = mission.get("soc_rotation")
    if rotation and rotation["technical_origin"] and not booking_key:
        with closing(db()) as con:
            selected = cargo_network.transfer_options(con, mission["origin"]["icao"], mission["destination"]["icao"],
                                                       (), pilot_id, mission=mission)
        return selected, cargo_manifest.total(item["gross_weight_lbs"] for item in selected)
    automatic = unified and ids is None and not booking_key
    if not ids and not automatic:
        return [], 0
    if mission.get("training") or mission.get("category") in ("Ferry", "Checkride"):
        raise ValueError("Transfer cargo cannot be added to training or ferry flights.")
    origin = (mission.get("origin") or {}).get("icao")
    destination = (mission.get("destination") or {}).get("icao")
    if room is None:
        room = transfer_room(mission, aircraft, ofp)
    with closing(db()) as con:
        if automatic:
            selected = automatic_cargo(con, mission, aircraft, room=room, pilot_id=pilot_id)
        else:
            selected = cargo_network.selected_transfers(con, ids, origin, destination, scheduled_connectivity(con),
                booking_key, pilot_id, mission=mission if unified or rotation else None)
    weight = cargo_manifest.total(item["gross_weight_lbs"] for item in selected)
    if weight > room:
        raise ValueError(f"Selected transfer cargo weighs {round(weight):,} lb, more than this aircraft can lift on this leg "
                         f"({room:,} lb with the fuel planned).")
    return selected, weight


def offload_ids(body):
    """Units the pilot ticked to leave behind (load sheet or booking request): short plain strings only."""
    raw = (body or {}).get("offload_units")
    return [str(x)[:24] for x in raw[:60] if isinstance(x, str) and x.isprintable()] if isinstance(raw, list) else []


def planning_cargo_preview(booking, estimate=None):
    preview = dict(booking, ofp=None)
    review_human_performance(preview, preliminary=True, estimate=estimate)
    ofp = booking.get("ofp")
    if preview["performance_plan"]["problem"] and isinstance(ofp, dict) and complete_ofp(ofp):
        alternative = dict(preview, ofp=ofp)
        review_human_performance(alternative, preliminary=True)
        if not alternative["performance_plan"]["problem"]:
            # The imported OFP can establish feasible fuel for a marginal sector.
            # Cargo is still generated from the reviewed inputs and physical headroom.
            preview = dict(alternative, ofp=None)
    return preview


def planning_load_revision(booking, manifest):
    mission = booking["mission"]
    scheduled = mission.get("soc") or mission.get("soc_basic") or {}
    rotation = mission.get("soc_rotation") or {}
    positions = [tuple(p.get(key) for key in ("pos", "unit", "awb", "pieces", "weight_lbs", "tare_lbs", "allocations"))
                 for p in manifest["positions"]]
    awbs = [tuple(s.get(key) for key in ("shipment_id", "awb", "pieces", "weight_lbs")) for s in manifest["shipments"]]
    data = (mission["id"], scheduled.get("rev"), rotation.get("version"), mission.get("programme_revision"),
            booking["aircraft"], booking.get("airframe"), booking.get("manifest_seed"), booking.get("offload_units") or [],
            positions, awbs, manifest.get("uld_catalogue_version"), manifest["weights"]["payload_lbs"])
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def check_planning_load_revision(expected, booking, manifest):
    if expected and expected != planning_load_revision(booking, manifest):
        raise ValueError("The reviewed load sheet changed. Reopen the load sheet, review the cargo, and generate or import a matching OFP.")


def build_dispatch_with_transfers(booking, selected, *, preliminary=False, room_lbs=None, captain=None, packing_state=None,
                                  allocation=None):
    booking["cargo_transfer_ids"] = [item["id"] for item in selected]
    source_problem = allocation.problem if allocation is not None else cargo_manifest.problem
    for item in selected:
        if problem := source_problem(item):
            raise ValueError(problem)
    booking["cargo_transfer_weight_lbs"] = cargo_manifest.total(item["gross_weight_lbs"] for item in selected)
    unified = booking["mission"].get(cargo_orders.SETTING) is True
    if allocation is None:
        booking["cargo_transfer_unit_count"] = dispatch.transfer_positions_needed(booking["aircraft"], FLEET, selected)
    if room_lbs is None:
        room_lbs = booking.get("cargo_room_lbs") if booking.get("performance_plan") else None
    if unified or selected:
        booking["cargo_room_lbs"] = (transfer_room(booking["mission"], booking["aircraft"], booking.get("ofp"), require_empty_fit=unified)
                                     if room_lbs is None else room_lbs)
        if booking["cargo_transfer_weight_lbs"] > booking["cargo_room_lbs"]:
            raise ValueError("The selected AWBs exceed the planned payload limit.")
    rotation = booking["mission"].get("soc_rotation")
    if rotation and (rotation["stop"] == "technical" or rotation["technical_origin"]):
        booking["manifest_seed"] = f"{rotation['id']}:{rotation['load_sector']}:{booking['aircraft']}"
    previous = booking.get("dispatch")
    reviewed = booking.get("reviewed_load_revision")
    if reviewed and not previous and not preliminary:
        preview = planning_cargo_preview(booking)
        previous = build_dispatch_with_transfers(preview, selected, preliminary=True, captain=captain)
        check_planning_load_revision(reviewed, preview, previous)
    pilot = dispatch_pilot() if captain is None else captain
    if allocation is None:
        manifest = dispatch.generate(booking, FLEET, pilot)
    else:
        # Unified trials generate no flight-owned cargo. Their flight fields
        # are invariant once the technical rotation seed has been resolved.
        if allocation.empty_sheet is None:
            allocation.empty_sheet = dispatch.generate(booking, FLEET, pilot)
        manifest = dispatch.copy_empty_transfer_sheet(allocation.empty_sheet)
    if previous:
        # Fuel and route amendments preserve the reviewed cargo and its recorded equipment and DG evidence.
        gross = previous["weights"]["payload_lbs"]
        room = booking.get("cargo_room_lbs")
        if ofp := booking.get("ofp"):
            if problem := payload_mismatch(payload_comparison(ofp, previous)):
                raise ValueError(problem)
        if room is not None and gross > room:
            raise ValueError("The new fuel plan must fit the booked cargo and ULD equipment within the aircraft limits.")
        flight_fields = ("sta", "block_min", "alternate", "route", "cruise", "distance_nm", "ofp_id", "fuel")
        manifest = dict(deepcopy(previous), **{key: manifest[key] for key in flight_fields},
                        flight=manifest["flight"], weights=dict(manifest["weights"], payload_lbs=gross))
    else:
        if manifest["shipments"] and not booking["mission"].get("direct_cargo"):
            shipments.route_through(manifest, scheduled_connectivity(), booking.get("manifest_seed") or booking["flight_number"])
        dispatch.attach_transfers(manifest, selected, booking, packing_state=packing_state, allocation=allocation)
        dispatch.offload(manifest, booking.get("offload_units") or [])
    manifest["handling"] = shipments.timeline(manifest, None)
    if unified:
        loaded = {s["shipment_id"]: s for s in manifest["shipments"] if s.get("transfer")}
        for item in selected:
            packed = loaded.get(item["id"])
            if (not packed or packed["awb"] != item["awb"] or packed["pieces"] != item.get("pieces", item["data"]["pieces"])
                    or packed["weight_lbs"] != item["gross_weight_lbs"]):
                raise ValueError(f"AWB {item['awb']} is missing from the generated load sheet.")
        if (len(loaded) != len(manifest["shipments"]) or len(loaded) != len(selected)
                or manifest["totals"]["weight_lbs"] != booking["cargo_transfer_weight_lbs"]):
            raise ValueError("The generated load sheet contains unexpected cargo or payload.")
        loaded_payload = manifest["weights"]["payload_lbs"]
        if loaded_payload > booking["cargo_room_lbs"]:
            raise ValueError("The selected AWBs and their ULD equipment exceed the planned payload limit.")
        ofp = booking.get("ofp")
        if ofp and (problem := payload_mismatch(payload_comparison(ofp, manifest))):
            raise ValueError(problem)
    if unified or booking["mission"].get("scheduled_demand"):
        usable = volume.effective_capacity_m3(FLEET[booking["aircraft"]])
        if usable:
            shipments.enrich(manifest)
            _, occupied = volume.consignment(manifest)
            manifest["usable_cube"] = {"occupied_m3": round(occupied, 2), "capacity_m3": round(usable, 2),
                                        "ok": occupied <= usable + .01}
            if not preliminary and not manifest["usable_cube"]["ok"]:
                raise ValueError("The manifested load exceeds the aircraft's usable cargo volume. Review the load sheet and leave units or transfers behind.")
    return manifest


def planning_fuel_order(mission, code, registration, block, *, asset_id=None, rules=None):
    if mission.get("training") or mission.get("contract"):
        return None
    registration = str(registration or "").strip().upper() or None
    rules = settings() if rules is None else rules
    airport = mission["origin"]["icao"]
    with db() as con:
        row = con.execute("SELECT * FROM airframes WHERE reg=?", (registration,)).fetchone() if registration else None
        if row and (row["type"] != code or (asset_id is not None and asset_id != row["asset_id"])):
            row = None
        market = fuel_market.read(con) if fuel_pricing.uses_market_benchmark(
            fuel_pricing.policy_from(rules)["mode"]) else {}
        snapshot = fuel_pricing.Pricing(rules, AIRPORTS, market).at(airport)
        return aircraft_fuel.fuel_order(con, row, airport, block, FLEET.get(code, {}).get("usable_fuel_lbs"),
                                        snapshot, time.time(), registration)


@app.post("/api/plan/loadsheet")
def plan_loadsheet():
    """The preliminary load sheet, before SimBrief: units and positions, weights against the limits, fuel, balance and DG.
    Nothing is saved. Requesting the flight with the same seed keeps these units, positions and waybills on the release."""
    b = request.json or {}
    try:
        m = resolve_mission(b)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    ac_code = m["aircraft"][0] if m.get("charter") else (b.get("aircraft") or m["aircraft"][0])
    ac = FLEET.get(ac_code)
    if not ac:
        return jsonify({"error": "Choose an aircraft."}), 400
    rules = settings()
    wet_lease = volume.enabled(rules) and wet_lease_airframe(ac_code, b.get("airframe"))
    m = fit_mission(m, ac_code, rules=rules, wet_lease=wet_lease)
    est = plan_estimate(m, ac_code)
    f = est["fuel"]
    seed = flight_manifest_seed(m, ac_code, b.get("seed"))
    airframe = (b.get("airframe") or "").upper() or None
    fake = {"mission": m, "aircraft": ac_code, "ofp": b.get("ofp"), "flight_number": (m.get("soc") or m.get("soc_basic") or {}).get("number", m["id"]),
            "requested_at": time.time(), "airframe": airframe, "manifest_seed": seed, "offload_units": offload_ids(b)}
    fake = planning_cargo_preview(fake, estimate=est)
    if fake["performance_plan"]["method"] == "simbrief":
        reviewed = fake["performance_plan"]["fuel"]
        f = {**f, **dict(zip(("block", "trip", "taxi", "final_reserve"), (reviewed[key] for key in OFP_FUEL))),
             "est_block_min": b["ofp"].get("est_block_min") or f["est_block_min"]}
    diagnostics = {}
    try:
        transfer_rows, transfer_weight = cargo_transfer_selection(b, m, ac_code, room=fake["cargo_room_lbs"])
        if (b.get("fill_available") is True and m.get(cargo_orders.SETTING)
                and not (m.get("soc_rotation") or {}).get("technical_origin")):
            with closing(db()) as con:
                blocked_fill = []
                options = cargo_network.transfer_options(con, m["origin"]["icao"], m["destination"]["icao"],
                    scheduled_connectivity(con), va.current_pilot_id(), release_fields=True, mission=m, blocked=blocked_fill)
                before = len(transfer_rows)
                transfer_rows = automatic_cargo(con, m, ac_code, room=fake["cargo_room_lbs"],
                    pilot_id=va.current_pilot_id(), eligible=options, initial=transfer_rows,
                    max_shipments=cargo_network.TRANSFER_LIMIT, diagnostics=diagnostics)
                transfer_weight = cargo_manifest.total(item["gross_weight_lbs"] for item in transfer_rows)
                diagnostics["added"] = len(transfer_rows) - before
                diagnostics["remaining_eligible"] = len(options) - len(transfer_rows)
                diagnostics["excluded"] = len(blocked_fill)
    except ValueError as e:
        return jsonify({"error": str(e)}), 409
    if not m.get("soc_basic") and not cargo_orders.enabled(rules):
        stock_cargo_orders()
    try:
        with db() as con:
            if m.get("soc_basic"):
                order_route = None
            elif sector := m.get("soc"):
                order_route = ROUTES.get(sector["legacy_route"])
            else:
                order_route = ROUTES[m["id"]] if m.get("scheduled_demand") else m
            if order_route and not cargo_orders.enabled(rules):
                con.execute("BEGIN IMMEDIATE")
                live_rules = settings()
                config, _, _ = cargo_management.current(con, live_rules, cargo_orders.policy(live_rules))
                cargo_orders.ensure_route(con, order_route, FLEET, dispatch_pilot(), ac_code, live_rules,
                                          routes=scheduled_connectivity(con), config=config)
    except Exception as e:      # freight for this leg must never break the load sheet
        app.logger.exception("cargo orders (route): %s", e)
    blocked = []
    with db() as con:
        transfer_options = cargo_network.transfer_options(con, m["origin"]["icao"], m["destination"]["icao"], scheduled_connectivity(con), va.current_pilot_id(),
            mission=m if m.get(cargo_orders.SETTING) else None, blocked=blocked, packing_details=True)
        transfer_notes = cargo_network.notes(con, [x["id"] for x in transfer_options])
    try:
        d = build_dispatch_with_transfers(fake, transfer_rows, preliminary=True)
    except ValueError as e:
        return jsonify({"error": str(e)}), 409
    except Exception as e:  # never break the flight page over the paperwork
        return jsonify({"error": f"The load sheet could not be built: {e}"}), 500
    # fuel from the planning estimate (the release takes SimBrief's figures later)
    d["fuel"] = {"block_fuel_lbs": f["block"], "taxi_fuel_lbs": f["taxi"], "trip_fuel_lbs": f["trip"],
                 "reserve_fuel_lbs": f["final_reserve"]}   # the minimum release fuel adds its own alternate allowance
    d["block_min"] = f["est_block_min"]
    learned = learned_dow(ac_code)
    try:
        shipments.enrich(d)                  # the cargo folder: air waybill, acceptance record and tracking per shipment
    except Exception:
        pass
    paper = dispatch.paperwork(d, FLEET, None, [], None, AIRPORTS, dow_override=(learned or {}).get("dow"))
    ls, lim = paper["loadsheet"], paper["limits"]
    checks = dispatch.loadsheet_checks(ls, lim)
    keep = ("ferry", "aircraft", "aircraft_name", "icao", "tail", "origin", "destination", "deck", "positions", "dg", "shc",
            "totals", "shipments", "onward", "international", "block_min", "retained_buildup",
            "uld_handling_policy_version")
    out = {k: d.get(k) for k in keep}
    transfer_awbs = {sh.get("awb") for sh in d.get("shipments") or [] if sh.get("transfer")}
    out["positions"] = [dict(p, transfer=p.get("awb") in transfer_awbs, key=dispatch.unit_key(p)) for p in d.get("positions") or []]
    out["position_limits"] = wb.position_limits_lbs(ac_code) or {}
    out["position_limits"].update({p["pos"]: p["gross_limit_lbs"] for p in out["positions"] if "gross_limit_lbs" in p})
    if d.get("uld_catalogue_version"):
        out["uld_catalogue_version"] = d["uld_catalogue_version"]
    out.update({"seed": seed, "load_revision": planning_load_revision(fake, d), "mission_id": m["id"],
                "loadsheet": ls, "limits": lim, "checks": checks, "balance": paper.get("balance"),
                "commercial_unload": (m.get("soc_rotation") or {}).get("unload") or m["destination"]["icao"],
                "loading_brief": paper["loading_brief"],
                "consolidation": uld_load.consolidation_space(d, fake["cargo_room_lbs"], volume.effective_capacity_m3(ac)),
                "min_release_fuel": paper["min_release_fuel"], "fuel": f, "cruise_fl": est["cruise_fl"],
                "alternate": est["alternate"], "payload_requested": m.get("payload_lbs") or 0,
                "weight_cap": m.get("weight_cap"), "offloaded": d.get("offloaded") or [], "usable_cube": d.get("usable_cube"),
                "transfer_options": [{"id": item["id"], "awb": item["awb"], "destination": item["destination"],
                                      "shipper": item["shipper"], "consignee": item["consignee"],
                                      "commodity": item["commodity"], "pieces": item["pieces"],
                                      "gross_weight_lbs": item["gross_weight_lbs"],
                                      "handling_document": cargo_manifest.handling_document(item["data"]),
                                      **uld_load.selection_handling(item, assess=bool(m.get(cargo_orders.SETTING))),
                                      "recovery_for": (item.get("data") or {}).get("recovery_for"),
                                      "recovery_prepaid_lbs": (item.get("data") or {}).get("recovery_prepaid_lbs"),
                                      "truck_nm": round(_airport_nm(m["destination"]["icao"], item["destination"]) or 0) if item.get("truck") else None,
                                      "claimed_by_me": item.get("claimed_by_me"),
                                      "notes": [{"text": n["text"], "pilot": n.get("pilot_name") or n["pilot_id"], "station": n["station"]}
                                                for n in transfer_notes.get(item["id"], [])][-2:]}
                                     for item in transfer_options],
                "cargo_manifest_exclusions": blocked,
                "cargo_transfer_ids": [item["id"] for item in transfer_rows],
                "cargo_transfer_weight_lbs": transfer_weight, "cargo_room_lbs": fake["cargo_room_lbs"],
                "range_advisory": fake["performance_plan"]["range_advisory"],
                "performance_problem": fake["performance_plan"]["problem"], "performance_method": fake["performance_plan"]["method"],
                cargo_orders.SETTING: m.get(cargo_orders.SETTING) is True,
                "erg": paper["erg"], "ok": not fake["performance_plan"]["problem"] and all(c["ok"] for c in checks)
                and (d.get("usable_cube") or {}).get("ok", True),
                "dow_source": {"kind": "learned", "flights": learned["flights"], "mine": learned.get("mine", False)} if learned else {"kind": "estimate"}})
    if b.get("fill_available") is True:
        out["fill_result"] = diagnostics
        out["chargeable_kg"] = round(sum((row.get("awb_doc") or {}).get("chg_kg") or 0 for row in d["shipments"]), 1)
    out["fuel_order"] = planning_fuel_order(m, ac_code, airframe, f["block"], rules=rules)
    if "ofp_block_fuel_lbs" in b:
        block = aircraft_fuel._quantity(b["ofp_block_fuel_lbs"], 1_000_000)
        out["ofp_fuel_order"] = planning_fuel_order(m, ac_code, airframe, block, rules=rules)
    return jsonify(out)


@app.post("/api/plan/helper")
def plan_helper():
    """Planning help for a flight: cruise level, fuel estimate, likely runways and an alternate."""
    b = request.json or {}
    try:
        m = resolve_mission(b)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    ac_code = b.get("aircraft") or (m.get("aircraft") or [None])[0]
    ac = FLEET.get(ac_code)
    if not ac:
        return jsonify({"error": "Choose an aircraft."}), 400
    if m.get("scheduled_demand"):
        m = fit_mission(m, ac_code, wet_lease=wet_lease_airframe(ac_code, b.get("airframe")))
    o, d = m["origin"], m["destination"]
    est = plan_estimate(m, ac_code)
    dist, course, fl, why, altn, fuel = est["distance"], est["course"], est["cruise_fl"], est["cruise_why"], est["alternate"], est["fuel"]
    ids = [o["icao"], d["icao"]]
    try:
        got = weather.metars(ids)
    except Exception:
        got = {}
    wx = {}
    for i in ids:
        rep = got.get(i)  # weather.metars returns decoded reports (a raw METAR string is accepted too)
        dec = weather.decode_metar(rep) if isinstance(rep, str) else (dict(rep) if isinstance(rep, dict) else None)
        if dec:
            dec["wind_text"] = weather.wind_text(dec.get("wind"))
            wx[i] = dec
    min_ft = ac.get("min_rwy_ft") or 6000
    return jsonify({"distance_nm": round(dist), "course": round(course), "cruise_fl": fl, "cruise_why": why,
                    "fuel": fuel, "alternate": altn, "weather_ok": bool(wx),
                    "departure": pick_runway(o["icao"], min_ft, wx.get(o["icao"])),
                    "arrival": pick_runway(d["icao"], min_ft, wx.get(d["icao"]))})


# ---------------------------------------------------------------- automatic OFP
OFP_WATCH_MIN = 90


def start_ofp_watch(booking):
    """Booked without a SimBrief plan: keep checking SimBrief and attach the plan when it's generated."""
    s = simbrief_settings()
    if booking.get("ofp") or not (s.get("simbrief_username") or s.get("simbrief_userid")):
        return
    state["ofp_watch"] = {"requested_at": booking.get("requested_at"), "flight": booking["flight_number"],
                          "until": time.time() + OFP_WATCH_MIN * 60, "checks": 0, "last_error": None}


def ofp_watch_status():
    w = state.get("ofp_watch")
    return {k: w[k] for k in ("flight", "until", "checks", "last_error")} if w else None


def simbrief_settings(pid=None):
    """SimBrief details for one pilot: their own, never another pilot's."""
    return pilot_settings(pid=pid or va.current_pilot_id())


@releases.serialized
def check_ofp_watch(pid=None):
    """One check for one pilot: fetch the latest SimBrief plan and attach it if it's a new plan for their flight."""
    sess = session(pid)
    w = sess.get("ofp_watch")
    if not w:
        return None
    booking = load_booking(pid)
    underway = bool(sess.get("remote")) and (sess.get("remote_status") or {}).get("phase") not in (None, "PREFLIGHT")
    if not booking or booking.get("requested_at") != w["requested_at"] or booking.get("ofp") or time.time() > w["until"] or underway or releases.started(booking):
        sess["ofp_watch"] = None
        return None
    try:
        ofp = parse_ofp(fetch_simbrief(simbrief_settings(pid)))
    except Exception as e:  # not generated yet, or SimBrief unreachable: try again next time
        w["last_error"] = str(e)
        return None
    w["checks"] += 1
    try:
        generated = float(ofp.get("generated") or 0)
    except (TypeError, ValueError):
        generated = 0
    if generated and generated < (booking.get("requested_at") or 0) - 600:
        w["last_error"] = "The latest SimBrief plan is older than this booking."
        return None
    errors, _warnings = validate_ofp(ofp, booking["mission"], booking["aircraft"])
    if errors:
        w["last_error"] = " ".join(errors)
        return None
    booking["ofp"] = ofp
    booking["legacy_release"] = booking.get("legacy_release", (booking.get("dispatch") or {}).get("version", 1) < 2)
    try:
        review_human_performance(booking)
        transfer_rows, _ = cargo_transfer_selection(
            booking, booking["mission"], booking["aircraft"], ofp, f"{pid}:{booking.get('requested_at')}",
            room=booking["cargo_room_lbs"], pilot_id=pid)
        booking["dispatch"] = build_dispatch_with_transfers(booking, transfer_rows)
    except ValueError as e:
        w["last_error"] = str(e)
        return None
    void_signature(booking)
    update_booking(booking, pid)
    sess["ofp_watch"] = None
    print(f"SimBrief plan {ofp.get('request_id')} attached to {booking['flight_number']} automatically.")
    return ofp


def ofp_watcher():
    """Checks SimBrief for every pilot who is waiting for a plan."""
    def poll():
        waiting = [p for p, sess in list(SESSIONS.items()) if sess.get("ofp_watch")]
        if not waiting:
            return worker_health.IDLE
        retry = False
        for pid in waiting:
            try:
                check_ofp_watch(pid)
                retry |= bool((SESSIONS.get(pid, {}).get("ofp_watch") or {}).get("last_error"))
            except Exception as exc:
                retry = True
                app.logger.warning("SimBrief watch interrupted (%s)", type(exc).__name__)
        if retry:
            return worker_health.Outcome("retry", "One or more flight plans are pending or could not be read.")

    worker_health.periodic("simbrief", "SimBrief flight-plan watch", poll, 45, 120, app.logger,
                           clock=time, first_delay=45)


@app.post("/api/ofp/watch")
def ofp_watch_api():
    """Start or stop watching SimBrief for the booked flight's plan."""
    b = request.json or {}
    booking = load_booking()
    if b.get("on") is False or not booking:
        state["ofp_watch"] = None
        return jsonify({"ok": True, "watch": None})
    s = simbrief_settings()
    if not (s.get("simbrief_username") or s.get("simbrief_userid")):
        return jsonify({"error": "Add your SimBrief username or pilot ID in Settings first."}), 400
    start_ofp_watch(booking)
    return jsonify({"ok": True, "watch": ofp_watch_status()})


# ---------------------------------------------------------------- PAC ACARS app
def load_checkpoint(pid, booking):
    if booking:
        with closing(db()) as con:
            return acars_checkpoints.load(con, pid, booking["requested_at"])


def checkpoint_meta(booking, *, pid=None):
    """The website's in-progress checkpoint for this pilot and booking."""
    cp = load_checkpoint(_booking_pid(pid), booking)
    return {k: cp.get(k) for k in ("flight", "phase", "saved_at", "source")} if cp else None


def clear_booking_checkpoint(booking, *, pid=None):
    if booking:
        with closing(db()) as con, con:
            acars_checkpoints.close(con, _booking_pid(pid), booking["requested_at"])


ACARS_BUILD_DIR = DATA / "acars-builds"      # kept with your data, so updates never remove the installer
ACARS_RELEASE_AUDIT = "acars_release"
ACARS_RELEASE_HEADER = "X-ACARS-Release-CSRF"
ACARS_RELEASE_LOCK = threading.Lock()


def acars_downloads():
    """Latest usable artifact per format. The legacy version remains Windows-only."""
    found = {}
    for folder, base in ((ACARS_BUILD_DIR, "/api/acars/build/"),
                         (Path(app.static_folder) / "downloads", "/static/downloads/")):
        for path in folder.glob("PAC-ACARS-*"):
            if not (identity := acars_artifacts.identity(path.name)):
                continue
            version, platform, kind = identity
            if platform == "linux" and folder != ACARS_BUILD_DIR:
                continue  # Linux candidates use the verified Staff release path.
            rank = tuple(map(int, version.split(".")))
            if kind in found and found[kind][0] >= rank:
                continue
            try:
                info = acars_artifacts.metadata(path)
                if platform == "linux" and not linux_build_verified(path, info):
                    continue
            except (OSError, ValueError, EOFError, tarfile.TarError, zlib.error):
                continue
            found[kind] = rank, {"url": base + path.name, **info}
    if not found:
        return None
    windows_versions = [rank for kind, (rank, _) in found.items() if kind != "linux"]
    return {"version": ".".join(map(str, max(windows_versions))) if windows_versions else None,
            **{kind: info for kind, (_, info) in found.items()}}


def linux_build_verified(path, info):
    with acars_artifacts.sidecar(path).open("rb") as stream:
        proof = acars_artifacts.read_manifest(stream)
    return isinstance(proof, dict) and proof.get("sha256") == info["sha256"]


def acars_installer_info(downloads=None):
    """The newest installer, for PAC ACARS's built-in update (1.1+). None when only a portable zip is published."""
    d = downloads if downloads is not None else (acars_downloads() or {})
    inst = d.get("installer")
    if not inst or inst["version"] != d.get("version"):
        return None
    url = inst["url"]
    # Staff can serve installers from a host that skips Cloudflare (data/site.json "download_host", e.g.
    # https://dl.pac-va.com): the update then downloads straight from this server, much faster.
    host = str(va.site().get("download_host") or "").strip().rstrip("/")
    if host.startswith("https://") and url.startswith("/api/acars/build/"):
        url = host + url
    return {**inst, "url": url}


@app.get("/api/acars/build/<path:name>")
def acars_build_file(name):
    """Download the PAC ACARS build. Members only, like the rest of the Downloads page."""
    identity = acars_artifacts.identity(name)
    if not identity:
        return jsonify({"error": "No such build."}), 404
    if identity[1] == "linux":
        try:
            path = ACARS_BUILD_DIR / name
            if not linux_build_verified(path, acars_artifacts.metadata(path)):
                return jsonify(error="No verified build."), 404
        except (OSError, ValueError, EOFError, tarfile.TarError, zlib.error):
            return jsonify(error="No verified build."), 404
    return send_from_directory(ACARS_BUILD_DIR, name, as_attachment=True)


_BUILD_LOOSE = re.compile(r"pac[\s_-]*acars[\s_-]*(setup[\s_-]*)?v?(\d+\.\d+\.\d+(?:\.\d+)?)[\s_-]*(portable)?.*\.(exe|zip)", re.I)


def acars_build_name(filename, head=b""):
    """Work out the proper name for an uploaded PAC ACARS build, forgiving the renaming browsers and Windows do
    ("PAC-ACARS-Setup-1.0.0 (1).exe", "pac-acars-1.0.0-portable - Copy.zip"). Returns (name, None) or (None, why)."""
    base = Path(filename or "").name.strip()
    if acars_artifacts.LINUX_NAME.fullmatch(base):
        if head[:2] != b"\x1f\x8b":
            return None, "Choose the Linux .tar.gz produced by build_linux.py."
        return base, None
    low = base.lower()
    if low in ("pac acars.exe", "pac_acars.exe", "pac-acars.exe"):
        return None, ("That's the program itself from the dist folder, which can't run without the files beside it. "
                      "Upload the portable zip or the installer from the static\\downloads folder of your PAC on "
                      "Windows instead, named like PAC-ACARS-1.0.0-portable.zip or PAC-ACARS-Setup-1.0.0.exe.")
    m = _BUILD_LOOSE.fullmatch(base)
    if not m:
        return None, (f"\u201c{base}\u201d doesn't look like a PAC ACARS build. build_acars.bat saves it in the "
                      "static\\downloads folder of your PAC on Windows, named like PAC-ACARS-1.0.0-portable.zip "
                      "or PAC-ACARS-Setup-1.0.0.exe.")
    setup, version, portable, ext = m.group(1), m.group(2), m.group(3), m.group(4).lower()
    if ext == "exe" and head[:2] != b"MZ":
        return None, "That file isn't a Windows program, so it can't be the PAC ACARS installer."
    if ext == "zip" and head[:4] != b"PK\x03\x04":
        return None, "That file isn't a valid zip, so it can't be the PAC ACARS portable build. Try building it again."
    if ext == "exe":
        return f"PAC-ACARS-Setup-{version}.exe", None
    return f"PAC-ACARS-{version}-portable.zip", None


def acars_release_signer():
    from itsdangerous import URLSafeTimedSerializer

    return URLSafeTimedSerializer(app.secret_key, salt="pac-acars-release-v1")


def acars_release_actor(con):
    import staff_roles

    pilot = auth.session_pilot(con)
    if pilot and staff_roles.can_administer(con, pilot["id"]):
        return pilot["id"]


def acars_release_denied():
    return jsonify(error="ACARS release management requires a CEO Site Administrator website session."), 403


def valid_acars_release_request(actor):
    from itsdangerous import BadData

    token = request.headers.get(ACARS_RELEASE_HEADER, "")
    scope = flask_session.get("hoppie_csrf_scope")
    if (not scope or not 0 < len(token) <= 512 or not token.isascii()
            or request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site")
            or not auth.same_origin(app, session_token=True)):
        return False
    try:
        return acars_release_signer().loads(token, max_age=3600) == [actor, scope]
    except BadData:
        return False


@app.get("/api/staff/acars/build")
def acars_release_session():
    with closing(db()) as con, con:
        con.execute("BEGIN")
        actor = acars_release_actor(con)
        if not actor or not auth.same_origin_browser_request(app):
            return acars_release_denied()
        if not flask_session.get("hoppie_csrf_scope"):
            import secrets

            flask_session["hoppie_csrf_scope"] = secrets.token_urlsafe(18)
        token = acars_release_signer().dumps([actor, flask_session["hoppie_csrf_scope"]])
    response = jsonify(csrf_token=token)
    response.cache_control.private = True
    response.cache_control.no_store = True
    return response


def check_acars_release_request():
    with closing(db()) as con:
        actor = acars_release_actor(con)
        if not actor:
            return acars_release_denied()
        if not valid_acars_release_request(actor):
            return jsonify(error="Refresh Downloads and submit from the PAC website."), 403


def change_acars_release(name, staging, upload=None, manifest=None):
    """Serialize publication with authority changes and keep the old build until the audit commits."""
    import staff_roles

    target = ACARS_BUILD_DIR / name
    previous = staging / "previous"
    metadata = acars_artifacts.sidecar(target)
    previous_metadata = staging / "previous.json"
    with ACARS_RELEASE_LOCK, closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        actor = acars_release_actor(con)
        if not actor:
            return acars_release_denied()
        if not valid_acars_release_request(actor):
            return jsonify(error="Refresh Downloads and submit from the PAC website."), 403
        existed = target.is_file()
        if not upload and not existed:
            return jsonify(error="No such uploaded build."), 404
        before = {"file": name, "bytes": target.stat().st_size if existed else None, "active": acars_downloads()}
        if upload:
            ACARS_BUILD_DIR.mkdir(exist_ok=True)
        if upload and existed:
            try:
                os.link(target, previous)
            except OSError:
                shutil.copy2(target, previous)
        if metadata.is_file():
            shutil.copy2(metadata, previous_metadata)
        try:
            if upload:
                upload.replace(target)
                action = "replace_acars_build" if existed else "publish_acars_build"
            else:
                target.replace(previous)
                action = "remove_acars_build"
            if manifest:
                manifest.replace(metadata)
            else:
                metadata.unlink(missing_ok=True)
            acars = acars_downloads()
            after = {"file": name, "bytes": target.stat().st_size if upload else None, "active": acars}
            staff_roles.audit(con, actor, action, ACARS_RELEASE_AUDIT, before, after)
            con.commit()
        except Exception:
            if existed:
                previous.replace(target)
            else:
                target.unlink(missing_ok=True)
            if previous_metadata.is_file():
                previous_metadata.replace(metadata)
            else:
                metadata.unlink(missing_ok=True)
            raise
    return jsonify(ok=True, file=name, acars=acars)


@app.post("/api/staff/acars/build")
def acars_build_upload():
    """Publish a Windows build or a verified Linux ACARS release."""
    import tempfile

    if denied := check_acars_release_request():
        return denied
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "Choose a PAC ACARS package."}), 400
    head = f.stream.read(4)
    f.stream.seek(0)
    name, why = acars_build_name(f.filename, head)
    if not name:
        return jsonify({"error": why}), 400
    version, platform, _ = acars_artifacts.identity(name)
    proof = request.files.get("proof")
    if platform == "linux" and not proof:
        return jsonify(error="Choose the SHA-256 file produced with the Linux package."), 400
    with tempfile.TemporaryDirectory(prefix=".release-", dir=DATA) as folder:
        staging = Path(folder)
        upload = staging / "upload"
        f.save(upload)
        manifest = None
        if proof:
            manifest = staging / "upload.json"
            try:
                if platform == "linux":
                    if upload.stat().st_size > acars_artifacts.LINUX_LIMIT:
                        raise ValueError("The Linux release is too large.")
                    checksum, filename = proof.read(512).decode("ascii").strip().split(maxsplit=1)
                    if filename != name:
                        raise ValueError("The checksum file must name the selected Linux archive.")
                    build = acars_artifacts.linux_manifest(upload, name, verify=True)
                else:
                    build = acars_artifacts.read_manifest(proof)
                    if not isinstance(build, dict):
                        raise ValueError("Choose the Windows build's JSON manifest.")
                    acars_artifacts.checked_manifest(build, version, platform, "x86_64")
                    checksum = build.get("sha256")
                if not isinstance(checksum, str) or not acars_artifacts.SHA256.fullmatch(checksum) or checksum != acars_artifacts.digest(upload):
                    raise ValueError("The SHA-256 checksum does not match the package.")
                manifest.write_text(json.dumps({**build, "sha256": checksum}), encoding="utf-8")
            except (OSError, ValueError, EOFError, tarfile.TarError, zlib.error) as exc:
                return jsonify(error=f"Invalid ACARS release evidence. {exc}"), 400
        return change_acars_release(name, staging, upload, manifest)


@app.delete("/api/staff/acars/build/<path:name>")
def acars_build_delete(name):
    import tempfile

    if denied := check_acars_release_request():
        return denied
    if not acars_artifacts.identity(name):
        return jsonify({"error": "No such build."}), 404
    with tempfile.TemporaryDirectory(prefix=".release-", dir=DATA) as folder:
        return change_acars_release(name, Path(folder))


@app.get("/api/acars/app/download")
def acars_download_info():
    return jsonify(acars_downloads() or {"version": None})


ACARS_APP_SETTINGS = ("source", "xplane_host", "demo_speedup", "allow_ground_reposition", "vatsim_cid", "ivao_vid", "landing_headline")


@app.get("/api/acars/app/hello")
def acars_app_hello():
    """What the ACARS app needs to start: the booked flight, a few settings and company NOTAMs."""
    s = pilot_settings()
    booking = load_booking()
    release_revision = releases.revision(booking) if booking else None
    departure_window = None
    if has_dated_departure(booking):
        with closing(db()) as con:
            departure_window = booked_departure_window(con, va.current_pilot_id(), booking, time.time())
    downloads = acars_downloads() or {}
    linux = request.args.get("platform") == "linux-x86_64"
    installer = None if linux else acars_installer_info(downloads)
    ac = FLEET.get((booking or {}).get("aircraft"), {})
    mission = (booking or {}).get("mission") or {}
    if mission.get(cargo_orders.SETTING):
        payload = economics.manifested_payload_lbs(booking, 0)
        manifest = booking.get("dispatch")
        weights = cargo_manifest.load_weights(manifest, booking.get("cargo_commercial"))
        if weights and not booking.get("cargo_released_ids"):
            # Legacy cockpit clients use mission.payload_lbs and position.weight_lbs
            # as the simulator loader inputs. Keep the stored release and AWBs intact.
            positions = [dict(unit, net_weight_lbs=unit["weight_lbs"], weight_lbs=uld_load.loaded_weight(unit))
                         for unit in manifest["positions"]]
            booking = dict(booking, cargo_weights=weights, dispatch=dict(manifest, positions=positions))
            payload = weights["loaded_payload_lbs"]
        booking = dict(booking, mission=dict(mission, payload_lbs=payload))
    if booking:
        with closing(db()) as con:
            uplinks = communications.printer_uplinks(con, booking, va.current_pilot_id(), uplink_important)
        if uplinks or "uplinks" in booking:
            booking["uplinks"] = uplinks
    return jsonify({"airline": "Pagani Air Cargo", "pilot": dispatch_pilot(), "booking": booking, "release_revision": release_revision,
                    "departure_window": departure_window,
                    "aircraft": {"name": ac.get("name"), "sim": ac.get("sim"), "icao": ac.get("icao"),
                                 "simbrief_type": ac.get("simbrief_type"),
                                 "mtow_lbs": ac.get("mtow_lbs"), "max_payload_lbs": ac.get("max_payload_lbs"),
                                 "ceiling_fl": ac.get("ceiling_fl") or CEILING_FL.get((booking or {}).get("aircraft"), 370),   # 1.4: max altitude estimate
                                 "mlw_lbs": (dispatch.LIMITS.get((booking or {}).get("aircraft")) or (None, None))[1],
                                 "mzfw_lbs": (dispatch.LIMITS.get((booking or {}).get("aircraft")) or (None, None))[0],   # 1.4.5 weight check
                                 "engines": int(m.group(1)) if (m := re.match(r"\s*(\d)\s*[×x]", str(ac.get("engines") or ""))) else None} if booking else None,
                    "settings": {k: s.get(k) for k in ACARS_APP_SETTINGS}, "notams": [n["title"] for n in va.active_notams()[:3]],
                    "remote": state.get("remote"),
                    "latest_app": None if linux else downloads.get("version"),
                    "latest_installer": installer, "latest_linux": (downloads.get("linux") or {}).get("version") if linux else None,
                    "discord_app_id": str(va.site().get("discord_app_id") or "").strip() or None,
                    "checkpoint": checkpoint_meta(booking), "communications_sync": True, "company_aoc": True,
                    "conflict": flight_zone(booking["mission"], booking.get("ofp")) if booking and booking.get("mission") else None,
                    "ofp_watch": ofp_watch_status(),
                    "load_plan_url": loadplan_url(va.current_pilot_id(), booking)})


def company_response(con, booking, fields):
    """Answer only from the current booking or company records. None routes the request to OCC."""
    kind = fields["type"]
    mission = booking.get("mission") or {}
    if kind == "position":
        return "POSITION REPORT RECORDED."
    if kind == "revised_eta":
        destination = (mission.get("destination") or {}).get("icao", "")
        return f"REVISED ETA {destination} {fields['eta']}Z RECORDED."
    if kind in ("departure_stand", "arrival_stand"):
        side = "departure" if kind == "departure_stand" else "arrival"
        stand = booking.get("dep_stand" if side == "departure" else "arr_stand") or {}
        airport = (mission.get("origin" if side == "departure" else "destination") or {}).get("icao")
        if stand.get("stand") and stand.get("icao") == airport:
            return f"BOOKING {side.upper()} STAND: {airport} {stand['stand']}. VERIFY LOCAL AVAILABILITY."
        return None
    if kind in ("loadsheet", "release"):
        release = booking.get("dispatch") or {}
        if not release:
            return None
        label = "DISPATCH RELEASE" if kind == "release" else "LOADSHEET"
        signature = "SIGNED" if releases.valid_signature(booking) else "SIGNATURE REQUIRED"
        weights, totals = release.get("weights") or {}, release.get("totals") or {}
        figures = []
        for title, value in (("LOADED PAYLOAD", weights.get("payload_lbs", totals.get("loaded_payload_lbs"))),
                             ("ZFW", weights.get("zfw_lbs", totals.get("zfw_lbs"))),
                             ("BLOCK FUEL", weights.get("block_fuel_lbs", (booking.get("ofp") or {}).get("block_fuel_lbs")))):
            if isinstance(value, (int, float)):
                figures.append(f"{title} {value:,.0f} LB.")
        return " ".join([f"{label} EDNO {releases.edition(booking)} {signature}.", *figures,
                         "OPEN DISPATCH RELEASE FOR THE CURRENT PAPERWORK."])
    if kind == "notams":
        current = con.execute("""SELECT title,body FROM news WHERE kind='notam' AND (expires IS NULL OR expires>?)
                                 ORDER BY important DESC,time DESC LIMIT 5""", (time.time(),)).fetchall()
        notices = [" ".join(part for part in (communications.clean_body(row["title"], 70),
                           communications.clean_body(row["body"], 110)) if part) for row in current]
        return ("RECENT ACTIVE COMPANY NOTAMS:\n" + "\n".join(notices)
                if current else "NO ACTIVE COMPANY NOTAMS ON FILE.")
    return None


@app.post("/api/acars/app/company")
def acars_company():
    import auth
    pid = auth.current_id()
    if not pid:
        return jsonify(error="Sign in to PAC ACARS first."), 401
    if not request.is_json or (request.content_length or 0) > 12000:
        return jsonify(error="Send a valid company message."), 400
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Send a valid company message."), 400
    try:
        if "event" in body:
            return jsonify(communications.acknowledge(db, pid, body))
        return jsonify(communications.send_pilot(db, pid, body, _hoppie_callsign, company_response, code=hoppie.logon(DATA)))
    except communications.Rejected as exc:
        return jsonify(error=str(exc)), exc.status
    except sqlite3.Error as exc:
        app.logger.warning("Company message journal interrupted (%s)", type(exc).__name__)
        return jsonify(error="Company message journal temporarily unavailable."), 503


def acars_start_unavailable():
    return jsonify(error="The logbook is busy. Try Start again shortly.", state="database_busy"), 503, {"Retry-After": "1"}


@app.post("/api/acars/app/start")
@releases.serialized
def acars_app_start():
    b = request.json or {}
    source = str(b.get("source") or "MSFS")[:20]
    pid = va.current_pilot_id()
    phase = "acquire"
    try:
        with closing(db()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            phase = "write"
            row = con.execute("SELECT data,requested_at FROM bookings WHERE pilot_id=?",(pid,)).fetchone()
            expected = b.get("requested_at")
            if not row or (expected is not None and expected != row["requested_at"]):
                if expected is not None and con.execute("""SELECT 1 FROM flight_interventions WHERE pilot_id=?
                        AND action='automatically_expired' AND json_valid(detail)
                        AND json_extract(detail,'$.booking_key')=? LIMIT 1""", (pid, expected)).fetchone():
                    return jsonify(error="This booking expired and its aircraft was released. Book another flight in PAC and reload ACARS.",
                                   booking_expired=True), 409
            if not row:
                return jsonify(error="No flight is booked. Book one on the PAC website first."), 400
            booking = BookingSnapshot(row)
            if b.get("requested_at") is not None and b["requested_at"] != booking.get("requested_at"):
                return jsonify(error="The booking has changed on the website. Reload the flight in the ACARS app."), 409
            if b.get("release_revision") and b["release_revision"] != releases.revision(booking):
                return jsonify(error="The dispatch release changed. Review the current release and start tracking again."), 409
            if not has_dated_departure(booking) and con.execute(
                    "SELECT 1 FROM pireps WHERE pilot_id=? AND booking_key=?", (pid, str(booking["requested_at"]))).fetchone():
                return jsonify(error="A PIREP has already been submitted for this booking."), 409
            started = releases.started(booking)
            changed = not started
            if has_dated_departure(booking):
                window = booked_departure_window(con, pid, booking, time.time())
                if error := dated.departure_error(booking["mission"]["soc"], window):
                    return jsonify(error=error, departure_window=window), 409
                if window["state"] == "in_progress" and not booking.get("soc_started_at"):
                    booking["soc_started_at"] = time.time()
                    changed = True
                demo = source.casefold() == "demo"
                if booking.get("soc_session_demo") is not demo:
                    booking["soc_session_demo"] = demo
                    changed = True
            if signature_required(booking) and not releases.valid_signature(booking) and not (b.get("resume") is True and started):
                why = "Your release was amended when the SimBrief plan arrived, so it needs your signature again." if booking.get("release_amended") else \
                      "The captain signs the dispatch release before the flight starts."
                return jsonify({"error": f"{why} Open the Dispatch release on the PAC website (My bids or ACARS), review it and press Sign release. Then start again.",
                                "needs_signature": True}), 409
            if not started and booking.get("airframe"):
                assigned = con.execute("SELECT asset_id FROM airframes WHERE reg=?", (booking["airframe"],)).fetchone()
                if assigned and (problem := aircraft_turnaround.problem(
                        con, assigned["asset_id"], booking["airframe"], time.time())):
                    return jsonify(error=problem), 409
            if mx.enabled(con) and not started and booking.get("airframe") and not booking["mission"].get("contract"):
                frame = con.execute("SELECT * FROM airframes WHERE reg=?", (booking["airframe"],)).fetchone()
                if not frame or booking.get("asset_id") not in (None, frame["asset_id"]):
                    return jsonify(error="The booked aircraft is no longer in the fleet."), 409
                problem = maintenance_planning.dispatch_problem(con, dict(frame), booking["mission"], globals(),
                                                               settings(), held=True)
                if problem:
                    return jsonify(error=problem), 409
            if not started:
                releases.mark_started(booking)
                acars_checkpoints.reopen(con, pid, booking["requested_at"])
            if changed:
                booking.saved_data = persist_booking(con, booking, pid)
            phase = "commit"
    except sqlite3.OperationalError as exc:
        if not otto.busy_error(exc):
            raise
        # The transaction has rolled back. No local or external start effects run before commit.
        app.logger.warning("ACARS start contention phase=%s sqlite=%s", phase, getattr(exc, "sqlite_errorname", "busy"))
        return acars_start_unavailable()

    previous_remote = state.get("remote") or {}
    matching_session = started and previous_remote.get("requested_at") == booking["requested_at"]
    if not started:
        clear_flight_state()
    if not matching_session:
        state.update(remote={"source": source, "started": booking["release_start"]["at"],
                             "requested_at": booking["requested_at"], "flight": booking["flight_number"]},
                     remote_status=None, remote_seen=time.time(), recorder=None, source_name=source)
        try:
            if "SI" in globals():
                SI.notify(pid, "flight booked or changed")
            if not booking.get("hoppie_edno"):
                hoppie_auto_send(booking)
        except sqlite3.OperationalError as exc:
            if not otto.busy_error(exc):
                raise
            app.logger.warning("ACARS start notification deferred by contention sqlite=%s",
                               getattr(exc, "sqlite_errorname", "busy"))
    elif previous_remote.get("source") != source:
        state.update(remote=dict(previous_remote, source=source), source_name=source)
    ac_sim = FLEET.get(booking["aircraft"], {}).get("sim", "")
    warning = (f"PAC flies the {FLEET[booking['aircraft']]['name']} in {ac_sim}, but ACARS is connecting to {source}. Tracking works either way."
               if source in ("MSFS", "X-Plane") and ac_sim and source not in ac_sim else None)
    return jsonify({"ok": True, "warning": warning})


LIVE_STALE_S = 120          # a flight drops off the live map if PAC ACARS hasn't reported for two minutes


def _thin(track, n=160):
    """Every few points of a flight's track, enough to draw its path."""
    pts = [p for p in (track or []) if isinstance(p, (list, tuple)) and len(p) >= 2]
    step = max(1, len(pts) // n)
    out = [[p[0], p[1]] for p in pts[::step]]
    if pts and out[-1] != [pts[-1][0], pts[-1][1]]:
        out.append([pts[-1][0], pts[-1][1]])
    return out


def live_flights(member=True, *, booking_keys=False):
    """Everyone flying for PAC right now, from what their PAC ACARS reports."""
    now, out = time.time(), []
    reporting = {}
    for pid, sess in list(SESSIONS.items()):
        remote, seen = sess.get("remote"), sess.get("remote_seen") or 0
        status = sess.get("remote_status") or {}
        position = status.get("live") or {}
        if remote and now - seen <= LIVE_STALE_S and position.get("lat") is not None:
            reporting[pid] = remote, seen, status, position
    if not reporting:
        return []
    with closing(db()) as con:
        rows = con.execute("""SELECT current.value AS pilot_id, b.data, b.requested_at, p.id AS named_pilot, p.name
            FROM json_each(?) AS current
            LEFT JOIN bookings b ON b.pilot_id=current.value
            LEFT JOIN pilots p ON ? AND p.id=current.value""", (json.dumps(list(reporting)), member)).fetchall()
    for row in rows:
        pid = row["pilot_id"]
        remote, seen, st, live = reporting[pid]
        b = BookingSnapshot(row) if row["data"] is not None else {}
        m = b.get("mission") or {}
        ac = FLEET.get(b.get("aircraft"), {})
        f = {"flight": b.get("flight_number") or remote.get("flight") or "", "aircraft": ac.get("icao") or b.get("aircraft") or "",
             "aircraft_name": ac.get("name", ""), "dep": (m.get("origin") or {}).get("icao"), "arr": (m.get("destination") or {}).get("icao"),
             "lat": round(live["lat"], 4), "lon": round(live["lon"], 4), "alt_ft": round(live.get("alt_ft") or 0),
             "gs": round(live.get("gs") or 0), "hdg": round(live.get("hdg") or 0), "on_ground": bool(live.get("on_ground")),
             "phase": st.get("phase"), "phase_label": st.get("phase_label") or "", "dtg_nm": st.get("dtg_nm"),
             "track": _thin(st.get("track")), "seen": round(now - (seen or now))}
        dest = AIRPORTS.get(f["arr"] or "")
        if dest:
            f["arr_pos"] = [dest["lat"], dest["lon"]]
        if member:
            f.update(pilot_id=pid, pilot=row["name"] if row["named_pilot"] is not None else pid, reg=b.get("airframe"), mission=m.get("title", ""),
                     cargo=m.get("cargo", ""))
        if booking_keys and b.get("requested_at") == remote.get("requested_at") and b.get("requested_at"):
            f["booking_at"] = b["requested_at"]
        out.append(f)
    return sorted(out, key=lambda x: x["flight"])


@app.get("/api/live")
def live_map():
    """The live map. Members always see it, with pilots' names; visitors only if staff have made it public."""
    import auth
    member = bool(auth.current())
    if not member and not settings().get("live_map_public"):
        return jsonify({"error": "Please sign in.", "signin": True}), 401
    if "otto_plans" in request.args:
        ids = request.args["otto_plans"].split(",")
        if len(ids) > 100 or any(not re.fullmatch(r"[a-f0-9]{32}", flight_id) for flight_id in ids):
            return jsonify(error="Request up to 100 active Otto flight identifiers."), 400
        with closing(db()) as con:
            response = jsonify(otto.live_plans(con, ids))
        response.cache_control.private = True
        response.cache_control.no_store = True
        return response
    booking_keys = member and request.args.get("dispatch") == "1" and occ_flight_context.browser_access(db)
    result = {"flights": live_flights(member, booking_keys=booking_keys), "time": time.time()}
    with closing(db()) as con:
        result["automated"] = otto.live_descriptors(con, AIRPORTS, member)
    if booking_keys:
        result["dispatch_access"] = True
    response = jsonify(result)
    if member:
        response.cache_control.private = True
        response.cache_control.no_store = True
    return response



def readopt_remote(st, expected=None):
    """The website keeps who is flying in memory, so a website restart (an update, a reboot) used to forget a flight that
    PAC ACARS was still tracking: it fell off the live map and the app showed an error. PAC ACARS carries on sending
    updates, so when one arrives for this pilot's booking that PAC ACARS started, the website takes the flight back on."""
    booking = load_booking()
    if (not booking or expected not in (None, booking["requested_at"]) or not releases.started(booking)
            or state.get("recorder") or not st.get("phase")):
        return False
    cp = checkpoint_meta(booking)
    source = cp.get("source") if cp else None
    state.update(remote={"source": source or state.get("source_name") or "ACARS app",
                         "started": (booking.get("release_start") or {}).get("at") or time.time(),
                         "requested_at": booking.get("requested_at"), "flight": booking["flight_number"], "readopted": True},
                 remote_seen=time.time())
    if source:
        state["source_name"] = source
    if (st.get("oooi") or {}).get("off"):       # already airborne before the restart: its departure was posted to Discord then
        state["discord_dep_for"] = booking.get("requested_at")
    print(f"  Picked up {booking['flight_number']} again from PAC ACARS after a restart.")
    return True


def _journal_recorder(pilot, expected, payload, *, legacy=False):
    batch = communications.recorder_batch(payload, legacy=legacy)
    if not batch or not pilot or expected is None:
        return []
    sess = session(pilot)
    signature = (expected, tuple(item[0] for item in batch))
    if legacy and sess.get("native_communications_seen") == signature:
        return []
    try:
        code = hoppie.logon(DATA)
        saved = communications.sync_recorder(db, pilot, expected, batch, _hoppie_callsign,
                                            lambda text: staff_hoppie.redacted(text, code), legacy=legacy)
    except communications.Rejected:
        return []
    except sqlite3.Error as exc:
        app.logger.warning("Native communications sync interrupted (%s)", type(exc).__name__)
        return []
    if legacy:
        sess["native_communications_seen"] = signature
    return saved


@app.post("/api/acars/app/live")
def acars_app_live():
    body = request.json or {}
    import auth
    if "status" not in body and isinstance(body.get("communications"), list):
        # A finished client may have pending journal entries after handing over its PIREP draft.
        saved = _journal_recorder(auth.current_id(), body.get("requested_at"), body["communications"])
        return jsonify(ok=True, communications_saved=saved)
    st = body.get("status") or {}
    expected = body.get("requested_at")
    if expected is not None and (state.get("remote") or {}).get("requested_at") not in (None, expected):
        return jsonify({"error": "The booking changed. Reload the flight in the ACARS app."}), 409
    with closing(db()) as con:
        booking = load_booking(con=con)
        remote_key = (state.get("remote") or {}).get("requested_at")
        if not booking or expected not in (None, booking["requested_at"]) or remote_key not in (None, booking["requested_at"]):
            return jsonify(error="This booking is no longer available. Reload your flight in PAC ACARS."), 409
        if has_dated_departure(booking):
            if error := verify_dated_telemetry(booking, st):
                return jsonify(error=error), 409
        if not remote_active() and not readopt_remote(st, expected):
            return jsonify({"error": "No flight is registered from the ACARS app. Start tracking again."}), 409
        st.pop("booking", None)
        state.update(remote_status=st, remote_seen=time.time())
        discord_departure(st)
        try:
            hoppie_oooi(st, expected)
        except sqlite3.Error as exc:
            # Keep accepting telemetry. An uncommitted acknowledgment can be issued on the next update.
            print("hoppie OOOI: local write failed", type(exc).__name__)
        # Each SELECT reads current committed state. Decode a changed booking
        # after the notification paths before merging in the printer journal.
        booking = load_booking(con=con, prior=booking)
        remote_key = (state.get("remote") or {}).get("requested_at")
        ups = (communications.printer_uplinks(con, booking, auth.current_id(), uplink_important)
               if booking and booking["requested_at"] == (expected or remote_key) else [])
    legacy = "communications" not in body
    saved = _journal_recorder(auth.current_id(), expected if expected is not None else remote_key,
                              st.get("messages") if legacy else body["communications"], legacy=legacy)
    return jsonify({"ok": True, "uplinks_last": ups[-1]["id"] if ups else None,
                    "communications_saved": saved if not legacy else []})


def _hoppie_oooi_result(pid, booking_key, kind, uplink_id, why, *, attempted=True):
    """Keep the outcome even when filing has already cleared the original booking."""
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        changed = con.execute("""UPDATE hoppie_oooi SET status=?,detail=?,updated_at=?
            WHERE pilot_id=? AND booking_at=? AND event=? AND uplink_id=? AND status='unconfirmed'""",
                              (hoppie.delivery_status(why), why, time.time(), pid, booking_key, kind, uplink_id))
        if changed.rowcount:
            staff_hoppie.finish_outbound(con, uplink_id, why, attempted=attempted)
            _store_uplink_result(con, pid, booking_key, uplink_id, why, event=kind)


def hoppie_oooi(st, expected=None):
    """Issue the OFF and IN printer acknowledgments independently on their original booking."""
    remote = state.get("remote") or {}
    if remote.get("source") == "Demo":
        return
    now = time.time()
    clock = st.get("oooi") or {}
    if not isinstance(clock, dict):
        return
    times = {k: v for k, v in clock.items() if k in ("out", "off", "on", "in")
             and type(v) in (int, float) and 0 < v <= now + 120}
    kinds = []
    if times.get("off", now) < now - 60:
        kinds.append("off")
    if times.get("in"):
        kinds.append("in")
    if not kinds:
        return
    pid = va.current_pilot_id()
    initial = load_booking(pid)
    if not initial:
        return
    booking_key = initial["requested_at"]
    if any(key not in (None, booking_key) for key in (expected, remote.get("requested_at"))):
        return
    # Older clients omit the booking key. On readoption, discard observations preceding the current release.
    if expected is None and remote.get("readopted") and min(times.values()) < remote["started"] - 120:
        return

    def remaining(booking):
        return [kind for kind in kinds if not ((booking.get("ops_issued") or {}).get(kind)
                                                 or (booking.get("ops_sent") or {}).get(kind))]

    if not remaining(initial):
        return
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT data, requested_at FROM bookings WHERE pilot_id=? AND requested_at=?",
                          (pid, booking_key)).fetchone()
        if not row or con.execute("SELECT 1 FROM pireps WHERE pilot_id=? AND booking_key=?", (pid, str(booking_key))).fetchone():
            return
        booking = BookingSnapshot(row)
        _, prefs = _pilot_prefs(pid, con)
        cs = _hoppie_callsign(booking, prefs)
        code = hoppie.logon(DATA) if prefs.get("hoppie_auto") else ""
        m = booking.get("mission") or {}
        origin, arrival = m.get("origin") or {}, m.get("destination") or {}
        ete = (booking.get("ofp") or {}).get("est_enroute_min") or max(20, (m.get("target_block_min") or 60) - 20)
        uplinks = []
        for kind in remaining(booking):
            if con.execute("SELECT 1 FROM hoppie_oooi WHERE pilot_id=? AND booking_at=? AND event=?",
                           (pid, booking_key, kind)).fetchone():
                continue
            text = hoppie.oooi_report(kind, cs, origin.get("icao"), arrival.get("icao"), times,
                                      eta=(times.get("off") or now) + ete * 60, city=arrival.get("city"))
            title = f"{'OFF' if kind == 'off' else 'IN'} REPORT ACK"
            uplink_id = record_uplink(booking, "oooi", hoppie.OPS, title, text,
                                      hoppie_result=hoppie.UNCONFIRMED if code else None)
            _journal_printer_uplink(con, booking, pid, cs, kind=kind)
            relay = bool(code and staff_hoppie.start_outbound(con, uplink_id, hoppie.OPS, cs, kind, text, code,
                                                             pilot_id=pid, booking_at=booking_key))
            reason = "Hoppie transmission skipped (outbound journal requires review)." if code and not relay else None
            if reason:
                booking["uplinks"][-1]["hoppie"] = reason
            con.execute("""INSERT INTO hoppie_oooi
                (pilot_id,booking_at,event,uplink_id,status,updated_at,detail) VALUES (?,?,?,?,?,?,?)""",
                        (pid, booking_key, kind, uplink_id, "unconfirmed" if relay else "failed" if code else "printer", now, reason))
            booking.setdefault("ops_issued", {})[kind] = now
            uplinks.append((kind, uplink_id, text, relay))
        if not uplinks:
            return
        _save_booking_activity(con, pid, booking)
    attempts = [(kind, item, text) for kind, item, text, relay in uplinks if relay]
    if not attempts:
        return

    def go():
        for index, (kind, uplink_id, text) in enumerate(attempts):
            if index:
                time.sleep(2)
            try:
                with closing(db()) as con:
                    con.execute("BEGIN")
                    current = con.execute("SELECT data,requested_at FROM bookings WHERE pilot_id=? AND requested_at=?",
                                          (pid, booking_key)).fetchone()
                    _, prefs = _pilot_prefs(pid, con)
                    assignments = _hoppie_booking_index(con).get(cs, [])
                    filed = con.execute("SELECT 1 FROM pireps WHERE pilot_id=? AND booking_key=?", (pid, str(booking_key))).fetchone()
                permitted = (current and not filed and prefs.get("hoppie_auto") and hoppie.logon(DATA) == code
                             and _hoppie_callsign(BookingSnapshot(current), prefs) == cs
                             and all((other, at) == (pid, booking_key) for other, at, _ in assignments))
                why = (hoppie.send(code, cs, text, station=hoppie.OPS) if permitted
                       else "Hoppie transmission skipped (booking or settings changed).")
                _hoppie_oooi_result(pid, booking_key, kind, uplink_id, why, attempted=permitted)
            except Exception as exc:
                # The durable result remains unconfirmed. Do not retry blindly after any interruption.
                print("hoppie OOOI:", type(exc).__name__)

    threading.Thread(target=go, daemon=True).start()


def discord_departure(st):
    """Posts the departure to Discord once per flight, as the takeoff roll begins."""
    if st.get("phase") not in ("TAKEOFF", "TAKEOFF_ROLL", "INITIAL_CLIMB", "CLIMB", "CRUISE"):
        return
    import botlink
    s = settings()
    hook = bool(s.get("discord_webhook") and s.get("discord_departures", True))
    bot = botlink.enabled() and s.get("discord_departures", True) and not hook   # the webhook already posts departures: never twice
    if not (hook or bot):
        return
    booking = load_booking()
    if not booking or state.get("discord_dep_for") == booking.get("requested_at") or (state.get("remote") or {}).get("source") == "Demo" \
            or (booking.get("ops_sent") or {}).get("discord_departure"):
        return
    state["discord_dep_for"] = booking.get("requested_at")
    booking.setdefault("ops_sent", {})["discord_departure"] = time.time()
    update_booking(booking, notify=False)     # once per flight, across a site restart too
    b = {**booking, "aircraft_name": FLEET.get(booking["aircraft"], {}).get("name"), "pilot_name": display_pilot_name()}
    if hook:
        discord_post.post(s["discord_webhook"], discord_post.departure_embed(b, st))
    if bot:
        m = booking.get("mission") or {}
        pid = va.current_pilot_id()
        with db() as con:
            p = botlink._pilot(con, pid)
        botlink.emit("departed", {"flight": booking.get("flight_number"), "callsign": atc_callsign(booking),
                                  "dep": (m.get("origin") or {}).get("icao"), "arr": (m.get("destination") or {}).get("icao"),
                                  "dep_city": (m.get("origin") or {}).get("city"), "arr_city": (m.get("destination") or {}).get("city"),
                                  "aircraft_name": b["aircraft_name"] or booking.get("aircraft"), "tail": booking.get("airframe"),
                                  "mission": m.get("title"), "cargo_lbs": m.get("payload_lbs"), "cargo": m.get("cargo"),
                                  "cruise_ft": (booking.get("ofp") or {}).get("cruise_ft"), "eta_min": m.get("target_block_min"),
                                  "pilot_id": pid, "pilot": p.get("name"), "discord_id": p.get("discord_id")})


def display_pilot_name():
    try:
        pid = va.current_pilot_id()
        with db() as con:
            r = con.execute("SELECT name FROM pilots WHERE id=?", (pid,)).fetchone()
        return f"Capt. {r['name']} ({pid})" if r else pid
    except Exception:
        return None


@app.post("/api/acars/app/complete")
@releases.serialized
def acars_app_complete():
    """The ACARS app hands over the finished flight record; the website scores it."""
    booking = load_booking()
    b = request.json or {}
    if not booking:
        return jsonify({"error": "The booking no longer exists on the website."}), 400
    if b.get("requested_at") and b["requested_at"] != booking.get("requested_at"):
        return jsonify({"error": "This flight record belongs to a different booking."}), 409
    try:
        # Keep the persisted recorder format independent of the transient database snapshot.
        rec = FlightRecorder.from_export(dict(booking), b.get("record") or {})
    except Exception as e:
        return jsonify({"error": f"The flight record could not be read: {e}"}), 400
    if not rec.last:
        return jsonify({"error": "The flight record is empty."}), 400
    if error := verify_dated_telemetry(booking, rec.export()):
        return jsonify(error=error), 409
    rec.allow_reposition = bool(settings().get("allow_ground_reposition", True))
    import auth
    record = b.get("record") or {}
    legacy = "communications_pending" not in record
    expected = b.get("requested_at") or (state.get("remote") or {}).get("requested_at")
    saved = []
    if expected == booking["requested_at"]:
        saved = _journal_recorder(auth.current_id(), expected,
                                  record.get("messages") if legacy else record["communications_pending"], legacy=legacy)
    source = (state.get("remote") or {}).get("source") or b.get("source") or "ACARS app"
    # Legacy completion may arrive without a start marker. Record the handover
    # before accepting it, under the same writer lock as booking expiration.
    if not releases.started(booking):
        booking["ops01_recovery"] = True
        update_booking(booking, notify=False)
    state.update(recorder=rec, source_name=source, remote=None, remote_status=None)
    save_flight_state(rec)
    if rec.complete:
        clear_booking_checkpoint(booking)
    if not rec.complete and not (b.get("force") and rec.oooi["on"]):
        return jsonify({"ok": True, "draft": None, "communications_saved": saved if not legacy else []})
    return jsonify({"ok": True, "draft": build_pirep(booking, rec), "communications_saved": saved if not legacy else []})


@app.post("/api/acars/app/checkpoint")
@releases.serialized
def acars_app_checkpoint_save():
    """The ACARS app saves the flight in progress here every minute, so any copy of the app can resume it."""
    import auth
    pid = auth.current_id()
    if not pid:
        return jsonify({"error": "Please sign in.", "signin": True}), 401
    booking = load_booking(pid)
    b = request.json or {}
    if not booking or b.get("requested_at") != booking.get("requested_at"):
        return jsonify({"error": "This flight record belongs to a different booking."}), 409
    rec = b.get("record") or {}
    if rec.get("complete"):
        return jsonify({"ok": True})
    checkpoint = {"requested_at": booking["requested_at"], "flight": booking["flight_number"], "phase": rec.get("phase"),
                  "saved_at": time.time(), "source": str(b.get("source") or "")[:20], "record": rec}
    try:
        with closing(db()) as con, con:
            if has_dated_departure(booking):
                con.execute("BEGIN IMMEDIATE")
                row = con.execute("SELECT data,requested_at FROM bookings WHERE pilot_id=? AND requested_at=?",
                                  (pid, booking["requested_at"])).fetchone()
                if not row:
                    return jsonify(error="This flight record belongs to a different booking."), 409
                if error := track_dated_operation(con, pid, BookingSnapshot(row), rec):
                    return jsonify(error=error), 409
            if not acars_checkpoints.save(con, pid, checkpoint):
                return jsonify(error="This flight's booking or tracking state changed. Start tracking again."), 409
    except sqlite3.OperationalError as exc:
        if not otto.busy_error(exc):
            raise
        app.logger.warning("ACARS checkpoint contention sqlite=%s", getattr(exc, "sqlite_errorname", "busy"))
        return jsonify(error="The logbook is busy. Try saving the flight checkpoint again shortly.",
                       state="database_busy"), 503, {"Retry-After": "1"}
    return jsonify({"ok": True})


@app.get("/api/acars/app/checkpoint")
def acars_app_checkpoint_get():
    import auth
    pid = auth.current_id()
    if not pid:
        return jsonify({"error": "Please sign in.", "signin": True}), 401
    cp = load_checkpoint(pid, load_booking(pid))
    if not cp:
        return jsonify({"error": "No saved flight on the website for this booking."}), 404
    response = jsonify(cp)
    response.cache_control.private = True
    response.cache_control.no_store = True
    return response


@app.post("/api/acars/app/ofp")
@releases.serialized
def acars_app_ofp():
    """The ACARS app fetches the latest SimBrief OFP for the booked flight (or sends one as 'raw')."""
    booking = load_booking()
    if not booking:
        return jsonify({"error": "No flight is booked."}), 400
    if remote_active() and (state.get("remote_status") or {}).get("phase") not in (None, "PREFLIGHT"):
        return jsonify({"error": "The flight is already under way. Import the OFP before pushback."}), 409
    b = request.json or {}
    if b.get("requested_at") is not None and b["requested_at"] != booking.get("requested_at"):
        return jsonify(error="The booking changed. Refresh the flight and import its OFP again."), 409
    if b.get("release_revision") and b["release_revision"] != releases.revision(booking):
        return jsonify(error="The release changed. Refresh the flight and review the current load before importing an OFP."), 409
    try:
        ofp = requested_ofp(b)
    except (ValueError, ET.ParseError, TypeError, AttributeError) as e:
        return jsonify({"error": str(e)}), 400
    errors, warnings = validate_ofp(ofp, booking["mission"], booking["aircraft"])
    if errors:
        return jsonify({"error": " ".join(errors), "warnings": warnings}), 400
    if releases.started(booking):
        return jsonify({"error": "This flight has started. Finish or cancel it before replacing its flight plan."}), 409
    booking["ofp"] = ofp
    booking["legacy_release"] = booking.get("legacy_release", (booking.get("dispatch") or {}).get("version", 1) < 2)
    try:
        review_human_performance(booking)
        transfer_rows, _ = cargo_transfer_selection(
            booking, booking["mission"], booking["aircraft"], ofp,
            f"{va.current_pilot_id()}:{booking.get('requested_at')}", room=booking["cargo_room_lbs"])
        booking["dispatch"] = build_dispatch_with_transfers(booking, transfer_rows)
    except ValueError as e:
        return jsonify({"error": str(e)}), 409
    void_signature(booking)
    update_booking(booking)
    return jsonify({"ok": True, "ofp": ofp, "warnings": warnings})


def log_abort(booking, info, where):
    """ACARS 1.1.7: an aborted flight leaves a line for staff (who, which flight, how far it got, and the pilot's reason).
    Nothing else changes: the booking stays, and nothing is filed or scored."""
    if not booking:
        return
    m = booking.get("mission") or {}
    try:
        with db() as con:
            con.execute("""CREATE TABLE IF NOT EXISTS acars_aborts (id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL, pilot_id TEXT,
                flight TEXT, aircraft TEXT, dep TEXT, arr TEXT, phase TEXT, flown_nm INTEGER, reason TEXT, source TEXT, auto_started INTEGER)""")
            con.execute("""INSERT INTO acars_aborts (at, pilot_id, flight, aircraft, dep, arr, phase, flown_nm, reason, source, auto_started)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (time.time(), va.current_pilot_id(), booking.get("flight_number"), booking.get("aircraft"),
                 (m.get("origin") or {}).get("icao"), (m.get("destination") or {}).get("icao"),
                 clean_text(info.get("phase"), 30) or None, int(num(info.get("flown_nm")) or 0),
                 clean_text(info.get("reason"), 300) or None, clean_text(info.get("source") or where, 30), 1 if info.get("auto_started") else 0))
    except Exception as e:              # a log line must never stop an abort
        print("abort log:", e)


def recent_aborts(days=14, limit=25):
    try:
        with db() as con:
            rows = con.execute("""SELECT a.*, p.name AS pilot FROM acars_aborts a LEFT JOIN pilots p ON p.id=a.pilot_id
                WHERE a.at > ? ORDER BY a.at DESC LIMIT ?""", (time.time() - days * 86400, limit)).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []


def abort_tracking_release(booking, reported=None):
    """Keep evidence of a moved flight after ACARS closes its tracking session."""
    if not booking:
        return
    pid = va.current_pilot_id()
    with closing(db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        require_current_booking(con, pid, booking)
        if booking.pop("release_start", None):
            try:
                cp = acars_checkpoints.load(con, pid, booking["requested_at"]) or {}
                recorded = booking_expiration.movement(cp.get("record") or {})
            except (TypeError, ValueError, AttributeError):
                recorded = True
            rec = state.get("recorder")
            if (recorded or booking_expiration.movement(state.get("remote_status") or {})
                    or booking_expiration.movement(reported or {})
                    or getattr(rec, "phase", "PREFLIGHT") != "PREFLIGHT"):
                booking["ops01_recovery"] = "aborted"
            persist_booking(con, booking, pid)
        acars_checkpoints.close(con, pid, booking["requested_at"])


@app.post("/api/acars/app/abort")
@releases.serialized
def acars_app_abort():
    booking = load_booking()
    body = request.get_json(silent=True) or {}
    if body.get("requested_at") is not None and (not booking or body["requested_at"] != booking["requested_at"]):
        raise BookingConflict("This tracking request belongs to a different booking.")
    log_abort(booking, body, "PAC ACARS")
    abort_tracking_release(booking, body)
    state.update(recorder=None, remote=None, remote_status=None)
    clear_flight_state()
    return jsonify({"ok": True})


@app.post("/api/acars/stop")
@releases.serialized
def acars_stop():
    booking = load_booking()
    if state.get("remote") or state.get("recorder"):
        rec = state.get("recorder")
        log_abort(booking, {"phase": getattr(rec, "phase", None), "flown_nm": getattr(rec, "distance_nm", 0)} if rec else {}, "website")
    abort_tracking_release(booking)
    stop_tracking()
    clear_flight_state()
    state.update(recorder=None, remote=None, remote_status=None)
    return jsonify({"ok": True})


@app.get("/api/acars/status")
def acars_status():
    def response(payload):
        if request.args.get("booking_lifecycle") == "1":
            payload["booking_lifecycle"] = booking_expiration.pilot_status(globals(), va.current_pilot_id())
            return jsonify(payload), 200, {"Cache-Control": "private, no-store"}
        return jsonify(payload)

    rec = state.get("recorder")
    if not rec and remote_active():
        st = dict(state.get("remote_status") or {})
        fresh = time.time() - (state.get("remote_seen") or 0) < REMOTE_TIMEOUT
        st.update({"remote": True, "tracking": True, "connected": fresh and bool(st.get("connected")), "source": state["remote"]["source"],
                   "error": None if fresh else "No update from the PAC ACARS app for a while. Is it still running?",
                   "booking": load_booking(), "resumable": False})
        st.setdefault("messages", [])
        return response(st)
    if not rec:
        return response({"tracking": False, "booking": load_booking()})
    # a flight record handed over by the PAC ACARS app, waiting to be filed
    st = rec.status()
    st.update({"handed_over": True, "tracking": False, "connected": False, "error": None, "source": state.get("source_name"),
               "glitches_filtered": getattr(rec, "glitches", 0)})
    return response(st)


@app.get("/api/pirep/draft")
def pirep_draft():
    rec, booking = state.get("recorder"), load_booking()
    if not rec or not booking or not rec.last:
        return jsonify({"error": "No tracked flight to report."}), 400
    if rec.booking.get("requested_at") != booking.get("requested_at"):
        raise BookingConflict("This flight recording belongs to an earlier booking.")
    if not rec.complete and not (request.args.get("force") == "1" and rec.oooi["on"]):
        return jsonify({"error": "Park at the stand, set the parking brake and shut down all engines to go on block."}), 400
    return jsonify(build_pirep(booking, rec))


@app.post("/api/pirep")
@releases.serialized
def file_pirep():
    rec, booking = state.get("recorder"), load_booking()
    if not rec or not booking or not rec.last:
        return jsonify({"error": "No tracked flight to report."}), 400
    if rec.booking.get("requested_at") != booking.get("requested_at"):
        raise BookingConflict("This flight recording belongs to an earlier booking.")
    if not rec.complete and not ((request.json or {}).get("force") and rec.oooi["on"]):
        return jsonify({"error": "The flight is not on block yet."}), 400
    dispatch_data = booking.get("dispatch") or {}
    register_legacy_cargo = any(not s.get("shipment_id") for s in dispatch_data.get("shipments") or [])
    if register_legacy_cargo:
        shipments.enrich(dispatch_data)
    stop_tracking()
    p = build_pirep(booking, rec)
    booking_key = str(booking.get("requested_at") or "")
    if not booking_key:
        return jsonify({"error": "This booking is missing its filing identifier. Contact PAC staff before retrying."}), 409
    if not rec.complete:   # "File anyway": the aircraft landed but never went on block. Staff check it.
        p["flags"] = list(p.get("flags") or []) + ["Filed without going on block (File anyway)"]
        p["review_status"] = "Pending"
    pid_ = va.current_pilot_id()
    before_rank = va.career(pid_)["rank"]
    before_badges = {b["id"] for b in va.badges(pid_) if b["earned"]}
    remarks = (request.json or {}).get("remarks", "")[:2000]
    detail = {"v": 2, "breakdown": p["breakdown"], "oooi": p["oooi"], "events": rec.events, "messages": rec.messages,
              "track": rec.track, "timeline": rec.timeline, "landing": rec.landing, "ofp": booking.get("ofp"),
              "trip_burn_lbs": p["trip_burn_lbs"], "planned_trip_lbs": p["planned_trip_lbs"],
              "target_block_min": p["target_block_min"], "max_alt": p["max_alt"], "bounces": p["bounces"],
              "bonuses": p["bonuses"], "base_points": p["base_points"], "checkride": p.get("checkride"),
              "type_checkride": p.get("type_checkride"), "training": p.get("training"),
              "loaded_lbs": p.get("loaded_lbs"), "mission_payload_lbs": p.get("mission_payload_lbs"),
              "cargo_weights": p.get("cargo_weights"),
              "landing_weight_lbs": p.get("landing_weight_lbs"), "mlw_lbs": p.get("mlw_lbs"),
              "profile": getattr(rec, "profile", []), "landing_analysis": p.get("landing_analysis"), "dispatch": booking.get("dispatch"),
              "aircraft_name": p.get("aircraft_name"), "pilot_rank": va.career(va.current_pilot_id())["rank"],
              "takeoff_analysis": p.get("takeoff_analysis"), "economics": p.get("economics"), "integrity": p.get("integrity"),
              "online": p.get("online"), "urgent": p.get("urgent"), "job": p.get("job"), "conflict": p.get("conflict"),
              "debrief": p.get("debrief"), "flight_configuration": p.get("flight_configuration"),
              "time_checks": p.get("time_checks"), "engine_review": p.get("engine_review"), "load_factors": p.get("load_factors"),
              "heritage": p.get("heritage"), "soc": booking["mission"].get("soc"),
              "soc_basic": booking["mission"].get("soc_basic")}
    telemetry = pirep_telemetry.split_filing(detail)
    projected, documents = {}, {}
    with closing(db()) as source:
        if pirep_documents.enabled(source) and not source.execute(
            "SELECT 1 FROM pireps WHERE pilot_id=? AND booking_key=?", (pid_, booking_key)
        ).fetchone():
            projected, documents = pirep_documents.prepare_filing(detail)
    recovery_pilot = dispatch_pilot() if (booking.get("mission") or {}).get("volume_cap") else None
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        booking = require_current_booking(con, pid_, booking, filing=True)
        detail["occ_flight"] = {"callsign": atc_callsign(booking), "preference": communications.effective(booking)}
        if error := track_dated_operation(con, pid_, booking, rec.export()):
            return jsonify(error=error), 409
        if register_legacy_cargo:
            booking["dispatch"] = dispatch_data
            persist_booking(con, booking, pid_)
        tail = None
        asset_id = booking.get("asset_id")
        if booking.get("airframe"):
            tail = con.execute("SELECT * FROM airframes WHERE reg=?", (booking["airframe"],)).fetchone()
            if not tail or tail["type"] != tail_type(booking) or (asset_id and tail["asset_id"] != asset_id):
                raise BookingConflict("This booking's aircraft changed. Ask staff to review it before filing.")
            asset_id = tail["asset_id"]
        existing = con.execute("SELECT detail FROM pireps WHERE pilot_id=? AND booking_key=?", (pid_, booking_key)).fetchone()
        if not existing:
            if booking["mission"].get(cargo_orders.SETTING) is True and booking.get("cargo_room_lbs") is not None:
                detail["payload_room_lbs"] = booking["cargo_room_lbs"]
            prepare_cargo_commercial(con, booking)
            if booking.get("cargo_commercial"):
                dist = _airport_nm(p["dep"], p["planned_arr"])
                p["economics"] = economics.flight_economics(
                    p, booking_with_operating_terms(booking), FLEET, economic_rules(settings()), dist)
                detail.update(economics=p["economics"], pay=p["pay"])
            enabled = settings().get(aircraft_fuel.ACCOUNTING_SETTING) is True
            capacity = FLEET.get(tail["type"], {}).get("usable_fuel_lbs") if tail else None
            try:
                fuel_result = aircraft_fuel.settlement(con, tail, booking, p, rec, capacity, enabled, time.time())
            except Exception:
                app.logger.exception("Fuel settlement lookup failed for booking %s", booking_key)
                fuel_result = {
                    "method": "departure_price", "policy_enabled": enabled,
                    "departure_pricing": p["economics"].get("fuel_pricing"),
                    "recognized_expense_usd": p["economics"]["costs"].get("fuel", 0),
                    "fallback_reason": "Inventory reconciliation unavailable",
                }
            if fuel_result:
                prior_profit = economics.profit_share_basis(p["economics"])
                p["economics"] = economics.with_inventory_fuel(p["economics"], fuel_result)
                if fuel_result["method"] == "weighted_average" and p.get("pay"):
                    before = va.flight_pay(p["block_min"], detail["pilot_rank"], prior_profit)
                    after = va.flight_pay(p["block_min"], detail["pilot_rank"], economics.profit_share_basis(p["economics"]))
                    # Preserve hazard, skill and ferry pay already computed by the normal filing path.
                    p["pay"]["profit_share"] = after["profit_share"]
                    p["pay"]["total"] = round(p["pay"]["total"] - before["total"] + after["total"], 2)
                detail.update(economics=p["economics"], pay=p["pay"])
        # Recheck the durable switch under the writer. A downgrade drain can
        # disable packing while the flight is being prepared outside this lock.
        if documents and not existing and pirep_documents.enabled(con):
            detail.update(projected)
        else:
            documents = {}
        inserted = con.execute("""INSERT OR IGNORE INTO pireps (filed_at, mission_id, mission_title, category, flight_number, aircraft,
            registration, dep, arr, planned_arr, block_min, flight_min, distance_nm, fuel_used_lbs, payload_lbs,
            landing_rate, landing_g, score, grade, status, points, demo, source, remarks, detail,
            pilot_id, review_status, flags, bonus_points, airframe, revenue, cost, profit, booking_key, asset_id)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                          (time.time(), p["mission_id"], p["mission_title"], p["category"], p["flight_number"],
                           p["aircraft"], p["registration"], p["dep"], p["arr"], p["planned_arr"], p["block_min"],
                           p["flight_min"], p["distance_nm"], p["fuel_used_lbs"], p["payload_lbs"], p["landing_rate"],
                           p["landing_g"], p["score"], p["grade"], p["status"], p["points"], int(p["demo"]),
                           p["source"], remarks, pirep_telemetry.serialize_detail(detail),
                           va.current_pilot_id(), p["review_status"], json.dumps(p["flags"]), p["bonus_points"], p.get("airframe"),
                           p["economics"]["revenue"], p["economics"]["total_cost"], p["economics"]["profit"], booking_key, asset_id))
        filed = con.execute("SELECT id FROM pireps WHERE pilot_id=? AND booking_key=?",
                            (va.current_pilot_id(), booking_key)).fetchone()
        if not filed:
            raise RuntimeError("PIREP filing did not create or find its booking record.")
        pid = filed["id"]
        if inserted.rowcount:
            pirep_telemetry.store(con, pid, telemetry)
            pirep_documents.store(con, pid, documents)
        else:
            # A previous attempt committed before booking cleanup. Return its actual charges
            # even if fuel prices or the airline policy changed before this retry.
            stored = json.loads(existing["detail"] or "{}") if existing else {}
            previous = stored.get("economics")
            if "pay" in stored:
                p["pay"] = stored["pay"]
            if previous is not None:
                p["economics"] = previous
        if asset_id:
            con.execute("UPDATE pireps SET asset_id=? WHERE id=? AND asset_id IS NULL", (asset_id, pid))
        rotation = booking["mission"].get("soc_rotation")
        if rotation and p.get("demo"):
            if inserted.rowcount:
                cargo_network.return_rotation_cargo(con, booking, pid_)
                cargo_network.release_booking(con, booking, pid_)
                rotations.cancel_sector(con, rotation["id"], rotation["index"],
                                        cargo_network.booking_cargo_key(booking, pid_), time.time())
        else:
            cargo_network.record_flight(con, booking, p, pid, pid_)
            if rotation and inserted.rowcount:
                rotations.settle(con, rotation["id"], rotation["index"], pid,
                    rotations.report_outcome(booking, p, booking["mission"]["destination"]["icao"]),
                    int(time.time()), payload=round(p.get("payload_lbs") or 0))
        if inserted.rowcount:
            snapshot = cargo_revenue.remember_filing(con, pid, booking, p, _airport_nm)
            if snapshot:
                detail["cargo_settlement"] = snapshot
                detail["pay"] = p.get("pay")
                if p["review_status"] == "Pending":
                    p["economics"] = {**p["economics"], "cargo_provisional": True,
                        "cargo_revenue": cargo_revenue.unposted(p["economics"]["cargo_revenue"], "pending_review")}
                    detail["economics"] = p["economics"]
                    con.execute("UPDATE pireps SET detail=? WHERE id=?", (pirep_telemetry.serialize_detail(detail), pid))
                else:
                    p["economics"] = cargo_revenue.settle_pirep(con, pid, detail, p["review_status"] == "Accepted")
                    p["pay"] = detail["pay"]
        cargo_network.create_volume_recovery(con, booking, p, pid, pid_, FLEET, recovery_pilot)
        board_events = []
        try:   # the Discord freight board: claimed and seasonal freight that this flight delivered
            for r_ in con.execute("""SELECT s.awb, s.commodity, s.destination, json_extract(s.data,'$.season_name') AS season,
                    EXISTS(SELECT 1 FROM cargo_movements c WHERE c.shipment_id=s.id AND c.event_type='CLAIMED' AND c.pilot_id=?) AS claimed
                    FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
                    WHERE m.pirep_id=? AND m.event_type='FLIGHT_ARRIVAL' AND m.status LIKE 'DELIVERED%'""", (pid_, pid)).fetchall():
                if r_["claimed"] or r_["season"]:
                    prof = con.execute("SELECT name, discord_id FROM pilots WHERE id=?", (pid_,)).fetchone()
                    board_events.append({"awb": r_["awb"], "commodity": r_["commodity"], "destination": r_["destination"],
                                                       "season": r_["season"], "pilot_id": pid_, "pilot": prof["name"] if prof else pid_,
                                                       "discord_id": prof["discord_id"] if prof else None, "flight": p.get("flight_number")})
        except Exception as e:
            app.logger.exception("freight board: %s", e)
        if p.get("review_status") == "Rejected":      # e.g. a restricted conflict-zone flight: its cargo stays put
            cargo_network.set_flight_outcome(con, pid, accepted=False)
        p["handoffs"] = [dict(row) for row in con.execute("""SELECT s.id, s.awb, s.commodity,
            s.current_station, s.destination FROM cargo_movements m
            JOIN cargo_shipments s ON s.id=m.shipment_id
            WHERE m.pirep_id=? AND m.event_type='FLIGHT_ARRIVAL' AND m.pilot_id=?
            AND s.status IN ('AT_STATION','HELD_AT_STATION') AND s.current_station!=s.destination
            ORDER BY s.awb""", (pid, pid_)).fetchall()] if p.get("review_status") != "Rejected" else []
        try:   # the debrief's Accounts section: how this flight moved each shipper's standing with PAC
            import accounts
            if p.get("debrief") is not None:
                p["debrief"]["accounts"] = accounts.flight_effect(con, pid)
                stored = json.loads(con.execute("SELECT detail FROM pireps WHERE id=?", (pid,)).fetchone()[0] or "{}")
                debrief = stored.get("debrief")
                if isinstance(debrief, dict) and ("accounts" not in debrief or debrief["accounts"] != p["debrief"]["accounts"]):
                    debrief["accounts"] = p["debrief"]["accounts"]
                    con.execute("UPDATE pireps SET detail=? WHERE id=?", (pirep_telemetry.serialize_detail(stored), pid))
        except Exception as e:
            app.logger.exception("debrief accounts: %s", e)
        if p.get("conflict_note") and con.execute("SELECT review_note FROM pireps WHERE id=?", (pid,)).fetchone()[0] is None:
            con.execute("UPDATE pireps SET review_note=?, reviewed_at=? WHERE id=?", (p["conflict_note"], time.time(), pid))
        filing_events = va.apply_pirep_effects(con, p, booking, rec, pid)
    for ev_ in board_events if inserted.rowcount else ():  # after the filing transaction, so the bot's event log isn't locked out
        botlink.emit("freight_delivered", ev_)
    p["paid"] = va.finish_pirep(p, pid_, pid, filing_events)
    try:
        with db() as con_:
            p["trip"] = trips.settle(con_, pid_, booking.get("mission"), p, va.add_tx, pid)
            grown = growth.on_filed(con_, pid_, p, booking.get("mission"), pid, globals())
            if grown:
                p["growth"] = grown
            visits = ceo.on_filed(con_, pid_, p, booking.get("mission"), pid)
            if visits:
                p["ceo_visits"] = [{"kind": k, "place": pl, "shipper": sh} for k, pl, sh in visits]
    except Exception as e:
        app.logger.exception("trips: %s", e)
    car = va.career(pid_)
    new_badges = [b for b in va.badges(pid_, include_art=True) if b["earned"] and b["id"] not in before_badges]
    ranks = [r["name"] for r in va.RANKS]
    p["unlocked"] = {"rank": {"from": before_rank, "to": car["rank"], "insignia": va.RANKS[ranks.index(car["rank"])]["insignia"],
                              "unlocks": va.ranks_effective()[ranks.index(car["rank"])]["unlocks"]}
                     if car["rank"] != before_rank and ranks.index(car["rank"]) > ranks.index(before_rank) else None,
                     "badges": new_badges}
    closed = clear_booking(expected=booking["requested_at"])
    if closed:
        clear_flight_state()
        state["recorder"] = None
    s_ = settings()
    if closed and s_.get("discord_webhook") and s_.get("discord_arrivals", True) and not p.get("demo"):
        discord_post.post(s_["discord_webhook"], discord_post.arrival_embed({**p, "arr": p.get("arr") or booking["mission"]["destination"]["icao"]},
                                                                            display_pilot_name(), pilot_settings().get("landing_headline")))
    return jsonify({"id": pid, **p, "soc": booking["mission"].get("soc"), "soc_basic": booking["mission"].get("soc_basic")})


BOARD_STATUS = {"PREFLIGHT": "BOARDING", "PUSHBACK": "PUSHBACK", "TAXI_OUT": "TAXIING", "TAKEOFF": "DEPARTING",
                "INITIAL_CLIMB": "DEPARTED", "CLIMB": "CLIMBING", "CRUISE": "EN ROUTE", "DESCENT": "DESCENDING",
                "APPROACH": "APPROACH", "GO_AROUND": "GO AROUND", "LANDING": "LANDED", "TAXI_IN": "TAXIING IN", "ARRIVED": "AT GATE"}


@app.get("/api/weather")
def weather_api():
    ids = [x for x in (request.args.get("ids") or "").split(",") if x][:10]
    try:
        m = weather.metars(ids)
        out = {i.upper(): {"metar": m.get(i.upper())} for i in ids}
        if request.args.get("rwy"):           # runway wind analysis for the briefing
            import runway_wind
            need = int(num(request.args.get("min_rwy_ft")) or 0)
            for i in out:
                met = out[i]["metar"] or {}
                out[i]["runway_wind"] = runway_wind.analyse(analysis.runways(RESOURCE_DATA).get(i, []), met.get("wind"), need)
        if request.args.get("taf"):
            for i in list(out)[:4]:
                try:
                    out[i]["taf"] = weather.taf(i)
                except weather.WeatherError:
                    out[i]["taf"] = None
        return jsonify(out)
    except weather.WeatherError as e:
        return jsonify({"error": str(e)}), 503


@app.get("/api/weather/network")
def weather_network():
    ids = sorted({r[key]["icao"] for r in scheduled_connectivity() for key in ("origin", "destination")})
    try:
        m = weather.metars(ids)
        return jsonify({k: v["category"] for k, v in m.items()})
    except weather.WeatherError as e:
        return jsonify({"error": str(e)}), 503




@app.get("/api/airframes/<reg>")
def airframe_history(reg):
    reg = reg.upper()
    page = max(1, min(100000, request.args.get("page", 1, type=int)))
    limit = 30
    import company
    with db() as con:
        con.execute("BEGIN")
        frame = next((a for a in va.airframes(con=con, reg=reg, staff=auth.is_staff())), None)
        if not frame:
            return jsonify({"error": "Airframe not found."}), 404
        if auth.is_staff():
            hold = con.execute("""SELECT b.requested_at,b.pilot_id,b.data,p.name FROM bookings b LEFT JOIN pilots p ON p.id=b.pilot_id
                WHERE json_valid(b.data) AND json_extract(b.data,'$.airframe')=?""", (reg,)).fetchone()
            if hold:
                frame["reservation"] = {"requested_at": hold["requested_at"], "pilot_id": hold["pilot_id"],
                                        "pilot_name": hold["name"], "flight_number": json.loads(hold["data"]).get("flight_number")}
        where = "(o.asset_id=? OR (o.asset_id IS NULL AND o.registration=? AND ?)) AND o.demo=0"
        params = (frame["asset_id"], reg, frame["legacy_history"])
        totals = dict(con.execute(f"""SELECT COUNT(*) AS operations,
            COALESCE(SUM(source='human'),0) AS human,
            COALESCE(SUM(source='system'),0) AS automatic,
            COALESCE(SUM(source='human' AND category='Ferry'),0) AS human_ferry,
            COALESCE(SUM(source='human' AND review_status='Pending'),0) AS pending,
            COALESCE(SUM(source='human' AND review_status='Rejected'),0) AS rejected,
            SUM(block_min) AS block_min, SUM(flight_min) AS flight_min,
            SUM(CASE WHEN source='human' THEN fuel_used_lbs END) AS human_fuel_lbs,
            SUM(CASE WHEN source='system' THEN fuel_used_lbs END) AS ferry_fuel_lbs,
            SUM(CASE WHEN source='system' THEN cost END) AS ferry_cost
            FROM flight_operations o WHERE {where}""", params).fetchone())
        totals.update(dict(con.execute(f"""SELECT COALESCE(SUM(revenue>0),0) AS revenue_flights,
            COALESCE(SUM(revenue=0),0) AS non_revenue_flights,
            SUM(revenue) AS revenue, SUM(COALESCE(cost,0)) AS cost,
            SUM(COALESCE(profit,revenue-COALESCE(cost,0))) AS profit
            FROM flight_operations o WHERE {where} AND {company.OPERATING_SCOPE}""", params).fetchone()))
        page = min(page, max(1, (totals["operations"] + limit - 1) // limit))
        rows = [dict(r) for r in con.execute(f"""SELECT o.id,o.source,o.filed_at,o.flight_number,o.dep,o.arr,o.block_min,
            o.flight_min,o.landing_rate,o.grade,o.status,o.review_status,
            CASE WHEN {company.OPERATING_SCOPE} THEN COALESCE(o.profit,o.revenue-COALESCE(o.cost,0)) END AS profit,
            o.category,p.name AS pilot,s.operation_id,s.leg_sequence,f.leg_count
            FROM flight_operations o LEFT JOIN pilots p ON p.id=o.pilot_id
            LEFT JOIN (SELECT id,operation_id,leg_sequence FROM system_flights) s ON o.source='system' AND s.id=o.id
            LEFT JOIN system_flight_operations f ON s.operation_id=f.id
            WHERE {where} ORDER BY o.filed_at DESC,o.source,s.operation_id DESC,s.leg_sequence DESC,o.id DESC LIMIT ? OFFSET ?""", (*params, limit, (page-1)*limit))]
        human = con.execute(f"""SELECT o.flight_number,p.name AS pilot FROM flight_operations o
            LEFT JOIN pilots p ON p.id=o.pilot_id WHERE {where} AND o.source='human'
            ORDER BY o.filed_at DESC,o.id DESC LIMIT 1""", params).fetchone()
        airports = [r[0] for r in con.execute(f"""SELECT o.dep FROM flight_operations o WHERE {where}
            UNION SELECT o.arr FROM flight_operations o WHERE {where} ORDER BY 1""", (*params, *params)) if r[0]]
        latest = con.execute(f"""SELECT o.flight_number,o.source,o.filed_at,o.dep,o.arr FROM flight_operations o
            LEFT JOIN (SELECT id,operation_id,leg_sequence FROM system_flights) s ON o.source='system' AND s.id=o.id
            WHERE {where} ORDER BY o.filed_at DESC,o.source,s.operation_id DESC,s.leg_sequence DESC,o.id DESC LIMIT 1""", params).fetchone()
    points = {ic: [AIRPORTS[ic]["lat"], AIRPORTS[ic]["lon"]] for r in rows for ic in (r["dep"], r["arr"]) if ic in AIRPORTS}
    return jsonify({"airframe": frame, "flights": rows[::-1], "airports": points,
                    "fleet": FLEET.get(frame["type"], {}).get("name"), "profit": totals["profit"] or 0,
                    "totals": totals, "latest": dict(latest) if latest else None,
                    "last_human": dict(human) if human else None, "visited": airports,
                    "page": page, "page_size": limit})


@app.get("/api/staff/automated-operations")
def staff_automated_operations():
    try:
        with db() as con:
            listing = system_flights.staff_list(con, request.args)
            listing["booking_expiration"] = booking_expiration.health(con)
    except (ValueError, OverflowError) as e:
        return jsonify({"error": str(e)}), 400
    rules = settings()
    return jsonify({**listing, "enabled": rules["auto_ferry_enabled"], "cost_multiplier": rules["auto_ferry_cost_multiplier"],
                    "max_legs": rules["auto_ferry_max_legs"], "default_max_legs": ferry_routes.DEFAULT_LEGS,
                    "max_legs_limit": ferry_routes.MAX_LEGS,
                    "technical_stop_policy": rules["technical_stop_policy"],
                    "technical_stop_defaults": DEFAULT_SETTINGS["technical_stop_policy"],
                    "airport_names": {code: AIRPORTS.get(code, {}).get("name", "Unknown airport")
                                      for code in (rules["technical_stop_policy"]["airports"].keys()
                                                   | DEFAULT_SETTINGS["technical_stop_policy"]["airports"].keys())},
                    "min_multiplier": system_flights.MIN_COST_MULTIPLIER, "max_multiplier": system_flights.MAX_COST_MULTIPLIER})


@app.get("/api/staff/automated-operations/analytics")
def staff_automated_operations_analytics():
    days = max(1, min(request.args.get("days", 30, type=int), 365))
    with db() as con:
        con.execute("BEGIN")
        return jsonify(system_flights.analytics(con, time.time() - days * 86400))


@app.get("/api/system-flights/<flight_id>")
def system_flight_detail(flight_id):
    with db() as con:
        row = con.execute("SELECT * FROM system_flights WHERE id=?", (flight_id,)).fetchone()
        if row is None:
            return jsonify({"error": "System flight not found."}), 404
        record = system_flights.detail_record(row)
        import company
        viewer = va.current_pilot_id()
        may_view_wallet = auth.is_staff() or row["requester"] == viewer
        may_view_requester = may_view_wallet or "fleet.system_requests.view" in company.grants_of(con, viewer)
        if may_view_requester:
            requester = con.execute("SELECT name FROM pilots WHERE id=?", (row["requester"],)).fetchone()
            record["requester_name"] = requester[0] if requester else row["requester"]
    record.pop("request_key", None)
    record["detail"].pop("receipt", None)
    if not may_view_requester:
        record.pop("requester", None)
    if not may_view_wallet:
        record.pop("wallet_fee", None)
        record.pop("wallet_discount", None)
    response = jsonify(record)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@app.get("/api/jobs")
def jobs_list():
    rules = settings()
    return jsonify([volume.with_mission_load_estimate(m, rules) for m in va.jobs_today()])


@app.get("/api/urgent")
def urgent_list():
    rules = settings()
    return jsonify([volume.with_mission_load_estimate(m, rules) for m in va.urgent_missions()])


@app.get("/api/economics/estimate")
def economics_estimate():
    body = request.args
    try:
        m = resolve_mission(body) if body.get("mission_id") else None
        if not m:
            raise ValueError("Unknown mission.")
        return jsonify(estimate_mission(m, body))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


@app.post("/api/economics/estimate")
def economics_estimate_post():
    b = request.json or {}
    try:
        return jsonify(estimate_mission(resolve_mission(b), b))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


def estimate_mission(m, body):
    code = (m["aircraft"][0] if m.get("charter") else body.get("aircraft")) or m["aircraft"][0]
    if code not in FLEET:
        raise ValueError("Unknown aircraft.")
    ofp = body.get("ofp") or {}
    rules = economic_rules(settings())
    dist = gc_distance_nm(m["origin"]["lat"], m["origin"]["lon"], m["destination"]["lat"], m["destination"]["lon"])
    booking = load_booking()
    if (booking and booking["aircraft"] == code
            and all(booking["mission"].get(key) == m.get(key) for key in ("id", "origin", "destination", "cargo"))
            and (not m.get("charter") or booking["mission"]["charter"] == m["charter"])):
        m = booking["mission"]
        ofp = booking.get("ofp") or ofp
        booking = booking_with_operating_terms(booking)
    else:
        registration = str(body.get("airframe") or "").upper()
        with closing(db()) as con:
            row = con.execute("SELECT * FROM airframes WHERE reg=?", (registration,)).fetchone()
            frame = dict(row) if row and row["type"] in (code, *heritage_types(code)) else None
            terms = fleet_operating_terms(con, code, FLEET[code], frame)
        ownership = terms["ownership"]
        wet_lease = ownership == "wet_lease"
        m = fit_mission(m, code, rules=rules, wet_lease=wet_lease)
        booking = economics.freight_terms(m, code, FLEET, rules, dist, wet_lease=wet_lease)
        booking["operating_terms"] = terms
        if not (m.get("contract") or m.get("training") or m.get("category") == "Ferry"):
            booking.update(mission=m, aircraft=code, ofp=ofp, flight_number=site_flight_number(ofp, m["id"]),
                           requested_at=time.time(), offload_units=offload_ids(body),
                           cargo_accounting_version=cargo_revenue.VERSION,
                           manifest_seed=flight_manifest_seed(m, code, body.get("manifest_seed")))
            review_human_performance(booking, preliminary=True)
            selected, _ = cargo_transfer_selection(body, m, code, ofp, room=booking["cargo_room_lbs"])
            booking["dispatch"] = shipments.enrich(build_dispatch_with_transfers(booking, selected, preliminary=True))
    if booking.get("cargo_accounting_version") == cargo_revenue.VERSION:
        with closing(db()) as con:
            booking = prepare_cargo_commercial(con, dict(booking))
    block, burn = ofp.get("est_block_min"), ofp.get("trip_fuel_lbs")
    if booking["operating_terms"].get("version") == 2:
        planned = plan_estimate(m, code)["fuel"]
        block = block or planned["est_block_min"]
        burn = burn + (ofp.get("taxi_fuel_lbs") or 0) if burn else planned["trip"] + planned["taxi"]
    return {**economics.estimate(m, code, FLEET, rules, dist, payload_lbs=ofp.get("payload_lbs"),
                                 block_min=block, trip_fuel_lbs=burn, booking=booking),
            "volume_cap": m.get("volume_cap")}


def _insurance_policy():
    import insurance
    with db() as con:
        return insurance.policy(con, FLEET)


@app.get("/api/finance")
def finance():
    import datetime as _dt
    s = settings()
    start = float(s.get("starting_capital") or economics.DEFAULT_START_CAPITAL)
    import company
    from pilot_treasury import History
    staff = auth.is_staff()
    pid = va.current_pilot_id()
    with closing(db()) as con, con:
        con.execute("BEGIN")
        history = History(time.time(), start)
        rows = company.operating_rows(con, breakdown=staff)
        shares = con.execute("SELECT COALESCE(SUM(amount),0) FROM wallet WHERE kind='profit_share'").fetchone()[0]
        base_pay = con.execute("SELECT COALESCE(SUM(amount),0) FROM wallet WHERE kind IN ('base_pay','role_stipend')").fetchone()[0]
        ledger = company.ledger_total(con)
        statements = company.statements(con, 6, operations=rows) if staff else []
        history.include_postings(con)
        mine = con.execute("SELECT COALESCE(SUM(amount),0) FROM wallet WHERE kind='profit_share' AND pilot_id=?", (pid,)).fetchone()[0]
        my_flights = con.execute("SELECT COUNT(*) FROM pireps WHERE pilot_id=? AND demo=0 AND review_status='Accepted'", (pid,)).fetchone()[0]
    cash, timeline, by_type, by_route, by_cat, cost_split, months = start, [], {}, {}, {}, {}, {}
    covered = 0
    for r in rows:
        if staff:
            for k, v in company.operating_cost_lines(r).items():
                cost_split[k] = cost_split.get(k, 0) + v
            r.pop("cost_json")
        profit = r["profit"] or 0
        fin03 = r["aircraft_allocation"] is not None
        covered += fin03
        cash += profit
        history.flight(r["filed_at"], profit)
        timeline.append([r["filed_at"], round(cash)])
        bh = (r["block_min"] or 0) / 60
        for bucket, key in ((by_type, r["aircraft"]), (by_route, f"{r['dep']}-{r['arr']}"), (by_cat, r["category"] or "Other")):
            b = bucket.setdefault(key, {"flights": 0, "revenue": 0, "cost": 0, "profit": 0, "block_h": 0})
            b["flights"] += 1; b["revenue"] += r["revenue"]; b["cost"] += r["cost"]; b["profit"] += r["profit"]; b["block_h"] += bh
        try:
            mo = _dt.datetime.fromtimestamp(r["filed_at"], _dt.timezone.utc).strftime("%Y-%m")
        except (TypeError, ValueError, OSError, OverflowError):
            continue  # Keep the result in the legacy all-time totals. Its month is unknown.
        mb = months.setdefault(mo, {"revenue": 0, "cost": 0, "profit": 0, "flights": 0, "ferries": 0, "ferry_cost": 0,
                                    "fin03_flights": 0, "legacy_flights": 0})
        mb["revenue"] += r["revenue"]; mb["cost"] += r["cost"]; mb["profit"] += r["profit"]; mb["flights"] += 1
        mb["fin03_flights" if fin03 else "legacy_flights"] += 1
        if r["source"] == "system":
            mb["ferries"] += 1
            mb["ferry_cost"] += r["cost"]
    cash -= shares
    cash -= base_pay                    # weekly pilot base pay and staff stipends come out of the treasury
    cash += ledger                      # aircraft purchases, leases, goodwill and other non-flight money
    this_month = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m")
    tot = {"revenue": sum(r["revenue"] for r in rows), "cost": sum(r["cost"] for r in rows), "profit": sum(r["profit"] for r in rows)}
    routes = sorted(({"route": k, **v} for k, v in by_route.items()), key=lambda x: -x["profit"])
    additional = {"treasury_history": history.report(cash), "profit_share_pct": va.PROFIT_SHARE * 100,
                  "economics_coverage": {"fin03_flights": covered, "legacy_flights": len(rows) - covered},
                  "cash_exact": round(cash, 2), "profit_share_paid_exact": round(shares, 2),
                  "my_share_exact": round(mine, 2)}
    if not staff:
        # Keep the legacy flight-only timeline for deployed clients. The page
        # uses the additive UTC treasury history below.
        return jsonify({**additional, "summary": True, "cash": round(cash), "starting_capital": start, "profit_share_paid": round(shares),
                        "totals": tot, "this_month": months.get(this_month, {"revenue": 0, "cost": 0, "profit": 0, "flights": 0, "ferries": 0, "ferry_cost": 0}),
                        "timeline": timeline, "my_share": round(mine), "my_flights": my_flights,
                        "best_type": ({"aircraft": max(by_type.items(), key=lambda kv: kv[1]["profit"])[0]} if by_type else None)})
    return jsonify({**additional, "my_share": round(mine), "my_flights": my_flights, "cash": round(cash), "starting_capital": start, "profit_share_paid": round(shares),
                    "fuel_mode": (s.get("fuel_economy") or {}).get("mode", "manual"),
                    "fuel_price": float(s.get("fuel_price_gal") or economics.DEFAULT_FUEL_PRICE),
                    "totals": tot, "this_month": months.get(this_month, {"revenue": 0, "cost": 0, "profit": 0, "flights": 0, "ferries": 0, "ferry_cost": 0}),
                    "months": [{"month": k, **v} for k, v in sorted(months.items())], "timeline": timeline,
                    "by_type": [{"aircraft": k, **v} for k, v in sorted(by_type.items(), key=lambda kv: -kv[1]["profit"])],
                    "by_category": [{"category": k, **v} for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1]["profit"])],
                    "best_routes": [r for r in routes if r["profit"] > 0][:8], "worst_routes": [r for r in routes[::-1] if r["profit"] < 0][:5],
                    "cost_split": dict(sorted(cost_split.items(), key=lambda kv: -kv[1])),
                    "ledger": [dict(r) for r in rows[::-1][:25]], "statements": statements, "company_ledger": round(ledger), "insurance": _insurance_policy()})


EXCUSED_DELAYS = acars_core.EXCUSED_DELAYS


@app.get("/api/va/board")
def ops_board():
    """Public board for booked, active and recently completed pilot and Otto flights."""
    import datetime as _dt
    import hashlib as _hl
    from otto_state import ACTIVE as OTTO_ACTIVE, SOC_HELD

    now = time.time()
    today = _dt.datetime.fromtimestamp(now, _dt.timezone.utc)
    arrival_limit = 10
    zt = lambda t: _dt.datetime.fromtimestamp(t, _dt.timezone.utc).strftime("%H%M") if t else "----"
    with db() as con:
        names = {r["id"]: r["name"] for r in con.execute("SELECT id, name FROM pilots")}
    who = lambda pid: va.short_name(names.get(pid) or pid)
    dep, arr = [], []
    for pid, b in sorted(all_bookings(), key=lambda x: x[1].get("requested_at") or 0):
        m = b.get("mission") or {}
        if not m.get("origin") or not m.get("destination"):
            continue
        ac = FLEET.get(b.get("aircraft"), {})
        start = (b.get("ofp") or {}).get("departure_time_utc") if m.get("soc_basic") else b.get("requested_at")
        row = {"time": zt(start if isinstance(start, (int, float)) else None), "flight": b.get("flight_number") or "", "from": m["origin"]["icao"],
               "to": m["destination"]["icao"], "type": ac.get("icao", ""), "tail": b.get("airframe") or "",
               "pilot": who(pid), "status": "BOOKED", "remark": (m.get("category") or "").upper()[:10]}
        sess = SESSIONS.get(pid) or {}
        st = sess.get("remote_status") or {}
        tracking = sess.get("remote") and now - (sess.get("remote_seen") or 0) <= LIVE_STALE_S and st.get("phase")
        if not tracking:
            if now - (b.get("requested_at") or now) < 72 * 3600:   # a booking left untouched for days isn't news
                dep.append(row)
            continue
        phase, live, oooi = st["phase"], st.get("live") or {}, st.get("oooi") or {}
        row["status"] = BOARD_STATUS.get(phase, "ACTIVE")
        if phase in ("PREFLIGHT", "PUSHBACK", "TAXI_OUT", "TAKEOFF"):
            row["time"] = zt(oooi.get("out") or now)
            row["_sort"] = -1          # pilots actually getting ready go above booked flights
            dep.append(row)
            continue
        dest = m["destination"]
        if live.get("lat") is not None and not live.get("on_ground") and (live.get("gs") or 0) > 60 and dest.get("lat") is not None:
            dtg = gc_distance_nm(live["lat"], live["lon"], dest["lat"], dest["lon"])
            row["time"] = zt(now + dtg / max(live["gs"], 120) * 3600)
            alt = live.get("alt_ft") or 0
            row["remark"] = f"FL{alt / 100:03.0f}" if alt > 18000 else f"{alt:,.0f}FT".replace(",", "")
        else:
            row["time"] = zt(oooi.get("on") or now)
            if st.get("landing") and st["landing"].get("rate_fpm") is not None:
                row["remark"] = f"{int(st['landing']['rate_fpm'])}FPM"
        arr.append(row)

    def otto_row(row, at, status):
        return {"time": zt(at), "flight": row["flight_number"], "from": row["dep"], "to": row["arr"],
                "type": FLEET.get(row["aircraft"], {}).get("icao", ""), "tail": "", "pilot": "",
                "status": status, "remark": "FERRY" if row["loading_mode"] == "positioning" else ""}

    recent, featured = [], []
    with closing(db()) as con, con:
        con.execute("BEGIN")
        active = con.execute(f"""SELECT id, committed_at, flight_number, dep, arr, aircraft, status,
                                       out_at, in_at, arrived_at, loading_mode FROM otto_flights WHERE {OTTO_ACTIVE}
                                  AND (status!='Committed' OR out_at>?)""", (now,))
        for row in sorted(active, key=lambda row: (row["committed_at"], row["id"])):
            if row["status"] == "Committed":
                dep.append(otto_row(row, row["out_at"], "SCHEDULED") | {"_sort": row["out_at"] - now})
            elif row["status"] == "Settling":
                arr.append(otto_row(row, row["arrived_at"], BOARD_STATUS["LANDING"]))
            else:
                arr.append(otto_row(row, row["in_at"], BOARD_STATUS["CRUISE"]))

        # Both sources compete for the same limited space after active flights.
        for r in con.execute("""
            SELECT flight_number, dep, arr, aircraft, airframe, landing_rate, grade, status, pilot_id,
                   json_extract(detail, '$.oooi.in') AS block_in, filed_at
            FROM pireps WHERE id IN (
                SELECT id FROM pireps WHERE demo=0 AND review_status!='Rejected' ORDER BY filed_at DESC LIMIT ?
            ) ORDER BY filed_at DESC
        """, (arrival_limit,)):
            stat = {"Delivered": "ARRIVED", "Delivered late": "ARR LATE", "Diverted": "DIVERTED",
                    "Failed": "INCIDENT"}.get(r["status"], "ARRIVED")
            recent.append((r["filed_at"], {
                "time": zt(r["block_in"] or r["filed_at"]), "flight": r["flight_number"], "from": r["dep"],
                "to": r["arr"], "type": FLEET.get(r["aircraft"], {}).get("icao", ""), "tail": r["airframe"] or "",
                "pilot": who(r["pilot_id"]), "status": stat,
                "remark": f"{int(round(r['landing_rate']))}FPM {r['grade']}" if r["landing_rate"] is not None else r["grade"],
            }))
        for row in con.execute("""SELECT flight_number, dep, arr, aircraft, arrived_at, completed_at, loading_mode
                                  FROM otto_flights WHERE status='Completed'
                                  ORDER BY completed_at DESC,id DESC LIMIT ?""", (arrival_limit,)):
            recent.append((row["completed_at"], otto_row(row, row["arrived_at"] or row["completed_at"], "ARRIVED")))

        # Fill spare departure slots with published or featured services. A dated
        # sector held by Otto already has its own row, even if flight numbers repeat.
        soc_active = dated.mode(con)["mode"] == "soc"
        if soc_active:
            for r in con.execute(f"""SELECT namespace,number,origin,destination,types,dep FROM soc_sector s
                                      WHERE s.state='planned' AND s.dep>? AND {dated.current_advanced_clause()}
                                      AND NOT EXISTS (SELECT 1 FROM otto_flights WHERE source_id=s.id AND {SOC_HELD})
                                      ORDER BY s.dep,s.id LIMIT 8""", (now,)):
                types = json.loads(r["types"])
                featured.append({"time": zt(r["dep"]), "flight": f"{r['namespace']}{r['number']}",
                                 "from": r["origin"], "to": r["destination"], "type": FLEET.get(types[0], {}).get("icao", "") if types else "",
                                 "tail": "", "pilot": "", "status": "SCHEDULED", "remark": "", "_sort": r["dep"] - now})
    for rid in (() if soc_active else va.featured_routes()):
        r = ROUTES.get(rid)
        if not r:
            continue
        h = int(_hl.md5((rid + today.strftime("%Y%m%d")).encode()).hexdigest(), 16)
        std = today.replace(hour=(today.hour + 1 + h % 9) % 24, minute=(h // 9) % 12 * 5, second=0, microsecond=0)
        featured.append({"time": std.strftime("%H%M"), "flight": rid, "from": r["origin"]["icao"], "to": r["destination"]["icao"],
                         "type": FLEET.get(r["aircraft"][0], {}).get("icao", ""), "tail": "", "pilot": "OPEN", "status": "SCHEDULED",
                         "remark": "FEATURED", "_sort": (std.timestamp() - today.timestamp()) % 86400})
    dep.sort(key=lambda x: x.get("_sort", 0))
    featured.sort(key=lambda x: x["_sort"])
    dep = (dep + featured)[:max(8, len(dep))]
    for x in dep:
        x.pop("_sort", None)
    recent.sort(key=lambda item: item[0] if item[0] is not None else float("-inf"), reverse=True)
    arr.extend(row for _, row in recent[:max(0, arrival_limit - len(arr))])
    return jsonify({"departures": dep, "arrivals": arr, "utc": today.strftime("%H%M")})


@app.get("/api/logbook")
def logbook():
    """A pilot's own logbook. Staff can look at any pilot's with ?pilot=PAC0002."""
    import auth
    pid = va.current_pilot_id()
    want = str(request.args.get("pilot") or "").strip().upper()
    if want and want != pid:
        if not auth.is_staff():
            return jsonify({"error": "That's for staff only."}), 403
        pid = want
    with db() as con:
        # every column except the big detail (the recorded track); just the checkride results are read out of it
        cols = [c[1] for c in con.execute("PRAGMA table_info(pireps)") if c[1] != "detail"]
        ck = "CASE WHEN mission_id=? OR category IN ('Checkride', 'Type checkride') OR mission_id LIKE 'TR-%' THEN json_extract(detail, '$.{}') END"
        rows = [dict(r) for r in con.execute(f"SELECT {', '.join(cols)}, {ck.format('type_checkride')} AS _tc, {ck.format('checkride')} AS _lc "
                                             "FROM pireps WHERE pilot_id=? ORDER BY filed_at DESC", (va.CHECKRIDE_ID, va.CHECKRIDE_ID, pid))]
    for r in rows:
        try:
            tc, lc = json.loads(r.pop("_tc", None) or "{}"), json.loads(r.pop("_lc", None) or "{}")
        except (ValueError, TypeError):
            tc, lc = {}, {}
        ck = ({"kind": "type", "family": tc.get("family"), "passed": bool(tc.get("passed")), "reasons": tc.get("reasons") or []} if tc
              else {"kind": "line", "passed": bool(lc.get("passed")), "reasons": lc.get("reasons") or []} if lc else None)
        r["checkride_result"] = ck
        r.pop("detail", None)
    live = [r for r in rows if not r["demo"] and r.get("review_status", "Accepted") == "Accepted"]
    for r in rows:
        r["flags"] = json.loads(r.get("flags") or "[]")
    totals = {
        "flights": len(live), "block_hours": round(sum(r["block_min"] or 0 for r in live) / 60, 1),
        "cargo_lbs": sum(r["payload_lbs"] or 0 for r in live if r["status"] != "Failed"),
        "points": sum(r["points"] or 0 for r in live),
        "avg_landing": round(sum(r["landing_rate"] for r in live if r["landing_rate"] is not None) / sum(r["landing_rate"] is not None for r in live)) if any(r["landing_rate"] is not None for r in live) else None,
        "avg_score": round(sum(r["score"] for r in live if r["score"] is not None) / sum(r["score"] is not None for r in live)) if any(r["score"] is not None for r in live) else None,
    }
    car = va.career(pid)
    totals.update(career_hours=car["pac_hours"], career_flights=car["flights"])
    return jsonify({"pireps": rows, "totals": totals, "pilot": pid})


@app.route("/api/staff/cargo-commercial/<shipment_id>", methods=["GET", "POST"])
def cargo_commercial_review(shipment_id):
    if not re.fullmatch(r"[0-9a-f]{32}", shipment_id):
        return jsonify(error="Shipment unavailable."), 404
    with closing(db()) as con, con:
        pilot = auth.session_pilot(con)
        if not auth.scheduling_administrator(con, pilot):
            return jsonify(error="The CEO or a Site Administrator is required for commercial review."), 403
        if request.method == "POST":
            confirmation = flask_session.get("hoppie_csrf_scope")
            if (not confirmation or request.headers.get("X-Cargo-Confirmation") != confirmation
                    or not auth.same_origin_browser_request(app) or not request.is_json):
                return jsonify(error="Submit reconciliation from the signed-in PAC site."), 403
            body = request.get_json(silent=True)
            if not isinstance(body, dict):
                return jsonify(error="Supply a reconciliation decision."), 400
            signer = URLSafeTimedSerializer(app.secret_key, salt="pac-cargo-commercial-review-v1")
            try:
                if body.get("action") == "preview":
                    con.execute("BEGIN")
                    comparison = cargo_revenue.review_comparison(con, shipment_id, body.get("disposition"),
                        body.get("eligible_cents"), body.get("reference"), body.get("reason"))
                    token = signer.dumps(dict(shipment_id=shipment_id, reviewer=pilot["id"],
                                              operation=uuid4().hex, comparison=comparison))
                    return jsonify(comparison=comparison, approval=token), 200, {"Cache-Control": "private, no-store"}
                if body.get("action") != "approve" or not isinstance(body.get("approval"), str):
                    raise ValueError("Review the dry-run comparison before approving a commercial decision.")
                try:
                    approval = signer.loads(body["approval"])
                except BadData:
                    raise ValueError("The commercial approval is invalid. Review the decision again.") from None
                if approval["shipment_id"] != shipment_id or approval["reviewer"] != pilot["id"]:
                    return jsonify(error="The commercial approval belongs to another AWB or reviewer."), 403
                con.execute("BEGIN IMMEDIATE")
                cargo_revenue.approve_review(con, shipment_id, approval["operation"], approval["comparison"], pilot["id"])
            except ValueError as exc:
                return jsonify(error=str(exc)), 409
        evidence = cargo_revenue.diagnostic(con, shipment_id)
    if not evidence:
        return jsonify(error="Shipment unavailable."), 404
    evidence["confirmation"] = auth.ensure_website_csrf_scope()
    response = jsonify(evidence)
    response.cache_control.private = True
    response.cache_control.no_store = True
    return response


def cargo_warehouse_stations(routes):
    """PAC stations with a shed, including empty stops on the scheduled network."""
    return warehouses.HUBS.keys() | {
        route[side]["icao"] for route in routes if cargo_orders.scheduled(route)
        for side in ("origin", "destination")}


@app.get("/api/cargo/stations")
def cargo_stations():
    if request.args.get("warehouse") == "1":
        with closing(db()) as con:
            con.execute("BEGIN")
            st = settings()
            config = cargo_management.runtime(con, st, cargo_orders.policy(st))[0]
            now = time.time()
            rows = warehouses.station_inventory(con, config, now=now, unified=cargo_orders.enabled(st),
                stations=cargo_warehouse_stations(scheduled_connectivity(con)), human_airborne=cargo_airborne_shipments(con, now))
        return jsonify(warehouses.station_page(rows, AIRPORTS, request.args))
    with db() as con:
        rows = con.execute("""SELECT current_station AS icao, COUNT(*) AS shipments
            FROM cargo_shipments WHERE status!='WITHDRAWN' GROUP BY current_station ORDER BY current_station""").fetchall()
    return jsonify([dict(row) for row in rows])


def _airport_nm(a, b):
    pa, pb = AIRPORTS.get(a), AIRPORTS.get(b)
    if not pa or not pb or pa.get("lat") is None or pb.get("lat") is None:
        return None
    return gc_distance_nm(pa["lat"], pa["lon"], pb["lat"], pb["lon"])


import interline_handoffs
cargo_network.set_context(near=_airport_nm, routes=scheduled_connectivity,
                          partner=interline_handoffs.partner_for, handoff=interline_handoffs.enqueue,
                          dispatch_policy=lambda: cargo_network.dispatch_enabled(settings()))


def release_idle_cargo(*, now=None):
    """Waiting freight reserved by bookings nobody has flown in three days goes back on the shelf."""
    try:
        flying = {f.get("pilot_id") for f in live_flights(True) if f.get("pilot_id")}
        with closing(db()) as con, con:
            now = time.time() if now is None else now
            query = "SELECT pilot_id,data,requested_at FROM bookings"

            def candidates():
                for row in con.execute(query):
                    booking = BookingSnapshot(row)
                    if (row["pilot_id"] not in flying and not booking.get("rotation_aboard")
                            and cargo_network.idle_release_due(booking, now)):
                        yield row["pilot_id"], booking

            if not list(candidates()):
                return {}
            con.execute("BEGIN IMMEDIATE")
            bookings = list(candidates())
            def protect(pid, booking):
                return (releases.started(booking) or booking_cargo_in_use(con, pid, booking)
                        or con.execute("SELECT 1 FROM pireps WHERE pilot_id=? AND booking_key=?",
                                       (pid, str(booking["requested_at"]))).fetchone())
            done = cargo_network.release_idle(con, bookings, flying, now=now, protect=protect)
            for pid, ids in done.items():
                row = con.execute("SELECT data FROM bookings WHERE pilot_id=?", (pid,)).fetchone()
                if not row:
                    continue
                b = json.loads(row["data"])
                b["cargo_released_ids"] = sorted(set(b.get("cargo_released_ids") or []) | set(ids))
                con.execute("UPDATE bookings SET data=? WHERE pilot_id=?", (json.dumps(b), pid))
        return done
    except Exception as e:      # must never break a page
        app.logger.exception("idle cargo release: %s", e)
        return None


def commercial_connectivity(con, now, *, days=None):
    fleet = schedule_fleet()
    estimate = scheduled_aircraft.estimator(globals(), fleet)
    rules = settings()

    def equipment(mission, leg=None, terms=None):
        if leg is None:
            return basic_mission(mission, fleet, estimate=estimate)
        policy = schedule_calendar.assignment_policy(terms)
        offer = scheduled_aircraft.with_equipment_rules(mission, leg, ROUTES, policy, advanced=True,
                                                        separate_divisions=not terms.get("aircraft_assignment"))
        return with_scheduled_equipment(offer, fleet, estimate)

    day = schedules.today(now).isoformat()
    if dated.mode(con)["mode"] != "legacy":
        routes = schedule_basic.connectivity(con, day, ROUTES, fleet, AIRPORTS, gc_distance_nm, equipment=equipment)
        config, _, _ = cargo_management.current(con, rules, cargo_orders.policy(rules))
        offers = rotations.projection(con, routes, now, fleet, AIRPORTS, gc_distance_nm, rotation_equipment(fleet),
                                      days=days or config["fields"]["history_days"],
                                      airport_allowed=cargo_orders.stock_airport_filter(con, rules, now))
    else:
        offers = [dict(route, cargo_legacy_available=True, aircraft=[code for code in route["aircraft"] if not
                      scheduled_aircraft.type_problem(route, code, globals(), estimate, fleet=fleet)])
                  for route in ROUTES.values() if cargo_orders.scheduled(route)]
        if days == 1 and cargo_daily.enabled(rules):
            offers = legacy_otto_rotations.cargo_routes(con, globals(), offers, now)
    offers = cargo_orders.airspace_eligible_routes(con, offers, rules, now)
    if cargo_supply.availability_enabled(rules):
        return [dict(offer, **{cargo_supply.AVAILABILITY_SETTING: True}) for offer in offers]
    return offers


def stock_payload_limit(route, code, *, con=None, fleet_snapshot=None, dry_weight=None):
    if route.get("rotation_path"):
        return rotations.path_payload(route, code, lambda leg, kind: stock_payload_limit(
            leg, kind, con=con, fleet_snapshot=fleet_snapshot, dry_weight=dry_weight))
    mission = cargo_orders.empty_offer(route)
    aircraft = (fleet_snapshot if fleet_snapshot is not None else FLEET)[code]
    origin, destination = mission["origin"], mission["destination"]
    distance = gc_distance_nm(origin["lat"], origin["lon"], destination["lat"], destination["lon"])
    # Warehouse capacity needs the release fuel estimate, not a cruise recommendation.
    alternate = scheduled_alternate_nm(destination["icao"], destination["lat"], destination["lon"],
                                       aircraft.get("min_rwy_ft") or 6000)
    fuel = planning_fuel(aircraft, distance, alternate)
    if fuel["block"] > aircraft.get("usable_fuel_lbs", 0):
        return 0
    return transfer_room(mission, code, {
        "block_fuel_lbs": fuel["block"], "taxi_fuel_lbs": fuel["taxi"], "trip_fuel_lbs": fuel["trip"],
    }, pilot_id="", con=con, **(dict(profile=aircraft, estimate_dow=False, dry_weight_lbs=dry_weight(code))
                                 if fleet_snapshot is not None else {}))


_stock_attempt_lock = threading.Lock()
_last_stock_attempt = {}
_legacy_daily_projection = None
_daily_export_graph = None


def daily_stock_routes(con, now, rules, identity):
    """Reuse legacy catalogue eligibility until the reviewed publications or fleet change."""
    global _legacy_daily_projection
    if dated.mode(con)["mode"] != "legacy" or conflict_zones.enabled(rules):
        return commercial_connectivity(con, now, days=1)
    day = schedules.today(now).isoformat()
    stamp = (identity, day, id(ROUTES), id(FLEET), _fleet_file_stamp(), cargo_supply.availability_enabled(rules),
             rules.get("technical_stop_policy"),
             con.execute("SELECT MAX(id) FROM operational_programme_audit").fetchone()[0],
             tuple(tuple(row) for row in con.execute("""SELECT id,asset,aircraft,status,updated
                 FROM soc_rotation_instance WHERE service_day=? ORDER BY id""", (day,))))
    cached = _legacy_daily_projection
    if cached and cached[0] == stamp:
        return cached[1]
    routes = commercial_connectivity(con, now, days=1)
    _legacy_daily_projection = stamp, routes
    return routes


def daily_export_graph(routes, rules, config):
    global _daily_export_graph
    if rules.get(cargo_daily.STRATEGIC, True) is not True or not any(
            cargo_supply.export_target(config, origin, cargo_orders.HUBS) for origin in config["overrides"]):
        return None
    allocation = cargo_supply.allocation_enabled(rules)
    cached = _daily_export_graph
    if cached and cached[0] is routes and cached[1] == allocation:
        return cached[2]
    graph = cargo_supply.network(routes, recurring=frozenset(), revised_allocation=allocation)
    _daily_export_graph = routes, allocation, graph
    return graph


def daily_stock_payload(con, *, fleet_snapshot=None, observe_weight=None):
    """Use the same empty commercial-sector capacity for stocking and demand previews."""
    def read_weight(source, code):
        value = _learned_dow(code, "", con=source, profile=fleet_snapshot[code], fresh=True)
        return round(value["dow"], -2) if value else None

    @lru_cache(maxsize=None)
    def dry_weight(code):
        return observe_weight(read_weight, code) if observe_weight is not None else read_weight(con, code)

    @lru_cache(maxsize=None)
    def station_payload(origin, destination, code):
        route = dict(origin=AIRPORTS[origin], destination=AIRPORTS[destination])
        if fleet_snapshot is not None:
            return stock_payload_limit(route, code, con=con, fleet_snapshot=fleet_snapshot, dry_weight=dry_weight)
        return stock_payload_limit(route, code, con=con)

    def payload(route, code):
        if route.get("rotation_path"):
            return rotations.path_payload(route, code, payload)
        return station_payload(route["origin"]["icao"], route["destination"]["icao"], code)

    return payload


def stock_attempt(*, local=False):
    if not local and cargo_worker.dedicated():
        return cargo_worker.health(sys.modules[__name__])
    with _stock_attempt_lock:
        try:
            identity = database_identity(Path(DB_PATH))
        except OSError:
            return {}
        if _last_stock_attempt.get("database") != identity:
            return {}
        return {key: value for key, value in _last_stock_attempt.items() if key != "database"}


def _report_stock_attempt(identity, attempt, result, **details):
    global _last_stock_attempt
    with _stock_attempt_lock:
        if identity != _last_stock_attempt.get("database") or attempt >= _last_stock_attempt.get("at", 0):
            _last_stock_attempt = dict(database=identity, at=attempt, result=result, **details)


def stock_cargo_orders(*, background=False, force=False, release_reservations=True, dedicated_owner=False,
                       progress=lambda *_: None):
    """Top up waiting customer freight at the hubs and busy stations (at most every 30 minutes)."""
    attempt, identity = time.time(), None
    tracking = stock_diagnostics.StockAttempt(dedicated_owner)
    try:
        rules = settings()
        unified = cargo_orders.enabled(rules)
        if background and cargo_worker.dedicated() and not dedicated_owner:
            return {"created": 0, "withdrawn": 0}
        if unified != background and not force:
            return {"created": 0, "withdrawn": 0}
        if release_reservations:
            release_idle_cargo()
        if not unified and not cargo_orders.policy(rules)["enabled"]:
            return {"created": 0, "withdrawn": 0}
        if background and cargo_admission.enabled(rules):
            tracking.admission_mode = "planned"
            identity = database_identity(Path(DB_PATH))

            def report(stage, cycle):
                if stage == "planning":
                    _report_stock_attempt(identity, attempt, "running")
                progress(stage, cycle)

            result = cargo_admission.stock(sys.modules[__name__], report, tracking=tracking)
            if "stations_visited" in result:
                _report_stock_attempt(identity, attempt, "success", mode=tracking.mode)
            return result
        with closing(db()) as con, con:
            identity = database_identity(Path(DB_PATH))
            con.execute("PRAGMA busy_timeout=500")
            planning_time = time.time()
            version = con.execute("PRAGMA data_version").fetchone()[0]
            con.execute("BEGIN")
            if not cargo_orders.due(con, planning_time, unified=unified, force=force):
                return {"created": 0, "withdrawn": 0}
            cycle = int(planning_time // cargo_orders.TICK_S) * cargo_orders.TICK_S
            tracking.reach("market_discovery", cycle)
            planned_config = cargo_management.runtime(con, rules, cargo_orders.policy(rules))[0]
            designed = cargo_daily.enabled(rules)
            daily_ordinary = rules.get(cargo_daily.ORDINARY, True)
            daily_routes = []
            markets = {}
            daily_work = None
            export_graph = None
            publication = None
            daily_withdrawals = None
            if designed:
                publication = cargo_daily.publication_revision(con)
                daily_routes = daily_stock_routes(con, planning_time, rules, identity)
                planned_payload = daily_stock_payload(con)
                tracking.reach("market_calculation", cycle)
                markets = cargo_daily.build(con, daily_routes, FLEET, planned_config, planning_time, planned_payload)
                tracking.reach("strategic_planning", cycle)
                export_graph = daily_export_graph(daily_routes, rules, planned_config)
                daily_withdrawals = [row["id"] for row, _, _, disposition in cargo_orders.rollover_candidates(con, planning_time)
                    if disposition == "origin" or disposition == "intermediate" and rules.get("cargo_intermediate_rollover_enabled", True)]
                if export_graph is not None:
                    # Cache published connectivity before taking the SQLite writer.
                    # Live queue pressure, allowances and inventory are read in the transaction.
                    for origin, strategy in planned_config["overrides"].items():
                        if cargo_supply.export_target(planned_config, origin, cargo_orders.HUBS):
                            export_graph.export_paths(origin, strategy.get("organic_export_gateways", ()))
                    try:
                        cargo_orders.accounts.refresh(con, planning_time)
                    except (sqlite3.Error, ValueError, TypeError):
                        app.logger.exception("Could not refresh shipper accounts for strategic generation")
                if daily_ordinary:
                    tracking.reach("ordinary_planning", cycle)
                    pilot = {"id": cargo_orders.ORDER_PILOT, "name": "PAC Operations", "rank": "Dispatch"}
                    daily_work = cargo_daily.plan_batch(con, markets, daily_routes, FLEET, pilot, rules, planned_config, planning_time)
            reputation = None
            if background and not designed:
                try:
                    reputation = cargo_orders.lane_reputation(con, planning_time, unified, planned_config,
                                                              rotation_history=True)
                except (sqlite3.Error, ValueError, TypeError, AttributeError):
                    # The stock transaction still runs its established fallback if planning fails.
                    pass
            planned_mode = unified
            con.rollback()
            tracking.reach("revalidation", cycle)
            con.execute("BEGIN IMMEDIATE")
            rules = settings()
            unified = cargo_orders.enabled(rules)
            if unified != background and not force:
                return {"created": 0, "withdrawn": 0}
            now = time.time()
            config, _, _ = cargo_management.runtime(con, rules, cargo_orders.policy(rules))
            if (not unified and not cargo_orders.policy(rules, config)["enabled"]
                    or not cargo_orders.due(con, now, unified=unified, force=force)):
                return {"created": 0, "withdrawn": 0}
            # Rollover emits withdrawals, while lane reputation uses arrival events and their flight records.
            # Reuse the earlier view only when the writer sees the same database and calculation policy.
            if (reputation is None or unified != planned_mode
                    or config["fields"]["history_days"] != planned_config["fields"]["history_days"]
                    or now // cargo_orders.TICK_S != planning_time // cargo_orders.TICK_S
                    or con.execute("PRAGMA data_version").fetchone()[0] != version):
                reputation = None
            else:
                now = planning_time
            if designed != cargo_daily.enabled(rules) or (designed and (
                    config != planned_config or daily_ordinary != rules.get(cargo_daily.ORDINARY, True)
                    or int(now // cargo_daily.DAY) != int(planning_time // cargo_daily.DAY)
                    or publication != cargo_daily.publication_revision(con))):
                return {"created": 0, "withdrawn": 0}
            _report_stock_attempt(identity, attempt, "running", mode=tracking.mode)
            tracking.reach("admission", cycle)
            if unified:
                routes = daily_routes if designed else commercial_connectivity(con, now)
                published = None
                if not designed and dated.mode(con)["mode"] == "soc":
                    published = cargo_supply.published_frequencies(con, now, config["fields"]["history_days"], routes=routes)
                pilot = {"id": cargo_orders.ORDER_PILOT, "name": "PAC Operations", "rank": "Dispatch"}
            else:
                routes, pilot = scheduled_connectivity(con), dispatch_pilot()
                published = None
            payload_limit = (planned_payload if designed else
                             (lambda route, code: stock_payload_limit(route, code, con=con)) if unified else None)
            result = cargo_orders.tick(con, routes, FLEET, pilot, rules, now=now, force=force,
                                       payload_limit=payload_limit, published=published, config=config, reputation=reputation,
                                       daily_markets=markets, daily_work=daily_work, daily_network=export_graph,
                                       daily_withdrawals=daily_withdrawals,
                                       before_checkpoint=lambda: tracking.reach("checkpoint", cycle))
            if unified and rules.get(cargo_retention.SETTING) is True:
                result["retention"] = cargo_retention.advance(con, now)
        _report_stock_attempt(identity, attempt, "success", mode=tracking.mode)
        return result
    except Exception as error:
        if identity is None:
            try:
                identity = database_identity(Path(DB_PATH))
            except OSError:
                pass
        failure = tracking.failure(error)
        if identity is not None:
            _report_stock_attempt(identity, attempt, "error", failure=failure, mode=tracking.mode)
        app.logger.exception("Cargo stocking failed and will be retried at the next eligible pass: %s", failure)
        return None


@app.get("/api/sheds")
def sheds_api():
    if not auth.current():
        return jsonify({"error": "Sign in to see the warehouses."}), 401
    st = settings()
    with closing(db()) as con, con:
        con.execute("BEGIN")
        config = cargo_management.current(con, st, cargo_orders.policy(st))[0]
        sheds = warehouses.fill(con, physical=cargo_orders.enabled(st), config=config,
                                human_airborne=cargo_airborne_shipments(con, time.time()))
        return jsonify(sheds=[x for x in sheds.values() if x["pct"] >= 60])


@app.get("/api/lanes")
def lanes_api():
    """Lane reputation for the Missions board and the Cargo inventory."""
    if not auth.current():
        return jsonify({"error": "Sign in to see lane reputation."}), 401
    with db() as con:
        reps = lane_rep.compute(con)
    out = sorted(reps.values(), key=lambda L: (-L["score"], -L["flights"]))
    for L in out:
        L["city_from"] = (AIRPORTS.get(L["origin"]) or {}).get("city")
        L["city_to"] = (AIRPORTS.get(L["destination"]) or {}).get("city")
    import accounts
    with db() as con:
        acc = sorted(accounts.compute(con).values(), key=lambda a: (-a["shipments"], -a["score"]))
        # where each shipper's freight is waiting right now, so the pilot view can point the crew straight at it
        wait = {}
        for r in con.execute("""SELECT shipper, current_station s, COUNT(*) n FROM cargo_shipments
                WHERE status IN ('AT_STATION','HELD_AT_STATION') AND reserved_booking_key IS NULL AND COALESCE(shipper,'')!=''
                GROUP BY shipper, current_station"""):
            cur = wait.get(r["shipper"])
            if not cur or r["n"] > cur[1]:
                wait[r["shipper"]] = (r["s"], r["n"])
    for a in acc:
        st_w = wait.get(a["shipper"])
        a["station"], a["waiting"] = (st_w[0], st_w[1]) if st_w else (None, 0)
    return jsonify({"lanes": out, "base": lane_rep.BASE, "window_days": lane_rep.WINDOW_S // 86400, "accounts": acc[:60]})


@app.post("/api/accounts/freight")
def account_freight_api():
    """Warehouses & lanes › Find their freight: one shipper's freight waiting at a station, and which of the board's
    flights from there (the destinations the page sends) can carry it, so the board can show only those flights."""
    if not auth.current():
        return jsonify({"error": "Sign in to find freight."}), 401
    body = request.get_json(silent=True) or {}
    shipper, station = str(body.get("shipper") or "")[:200], str(body.get("station") or "").upper()[:8]
    dests = body.get("destinations") if isinstance(body.get("destinations"), list) else []
    if not shipper or not station:
        return jsonify({"error": "Choose a shipper and a station."}), 400
    import accounts
    with db() as con:
        found = cargo_network.shipper_freight(con, shipper, station, dests, scheduled_connectivity(con), va.current_pilot_id())
        acc = accounts.compute(con).get(shipper)
    return jsonify({"shipper": shipper, "station": station, **found,
                    "account": {k: acc[k] for k in ("score", "tier")} if acc else None})


@app.get("/api/staff/cargo-stock")
def staff_cargo_stock():
    """Staff › Cargo stock: the order settings and what each stocked station is holding right now."""
    st = settings()
    unified = cargo_orders.enabled(st)
    with closing(db()) as con:
        con.execute("BEGIN")
        config, _, _ = cargo_management.runtime(con, st, cargo_orders.policy(st))
        pol = cargo_orders.policy(st, config)
        routes = scheduled_connectivity(con)
        names = sorted({r["origin"]["icao"] for r in routes if cargo_orders.scheduled(r)}) if unified else (
            cargo_orders.stations(routes, pol["stations"]))
        now = time.time()
        inventory = warehouses.station_inventory(con, config, now=now, unified=unified,
            stations=cargo_warehouse_stations(routes) | set(names), human_airborne=cargo_airborne_shipments(con, now))
        rollover = cargo_orders.intermediate_rollover_report(con, time.time())
        last = None
        if cargo_orders._table(con, "cargo_orders_state"):
            r = con.execute("SELECT last FROM cargo_orders_state WHERE id=1").fetchone()
            last = r[0] if r else None
    page = warehouses.station_page(inventory, AIRPORTS, request.args)
    if request.args.get("page") is None:
        page["stations"] = [dict(inventory[name], city=(AIRPORTS.get(name) or {}).get("city"),
                            hub=name in cargo_orders.HUBS, shed_pct=inventory[name]["occupancy_pct"],
                            shed_level=inventory[name]["level"], shed_capacity=inventory[name]["capacity_lbs"],
                            target=pol["hub_target"] if name in cargo_orders.HUBS else pol["station_target"],
                            waiting=inventory[name]["waiting_awbs"], orders=inventory[name]["native_orders"],
                            weight_lbs=round(inventory[name]["waiting_lbs"])) for name in names if name in inventory]
    return jsonify({**page, "policy": pol, cargo_orders.SETTING: unified, "last_stocked": last,
                    "hubs": list(cargo_orders.HUBS),
                    "truck_share": cargo_orders.TRUCK_SHARE, "idle_release_h": cargo_network.IDLE_RELEASE_S // 3600,
                    "intermediate_rollover_enabled": st.get("cargo_intermediate_rollover_enabled", True) is True,
                    "intermediate_rollover": rollover})


@app.get("/api/staff/cargo-demand")
def staff_cargo_demand():
    """Read the airline profile or compare a pair on demand."""
    import cargo_markets

    st = settings()
    with closing(db()) as con:
        config, _, invalid = cargo_management.current(con, st, cargo_orders.policy(st))
        pilot = auth.session_pilot(con)
        can_edit = bool(pilot and cargo_management_api.can_manage(con, pilot))
    values = config["participation"]
    if not request.args:
        return jsonify(participation=values, regions=cargo_markets.REGION_NAMES, invalid_profile=invalid,
                       can_edit=can_edit), 200, {"Cache-Control": "private, no-store"}
    try:
        origin = cargo_markets.airport_code(request.args.get("origin", ""))
        dest = cargo_markets.airport_code(request.args.get("destination", ""))
        day = cargo_markets.scenario_date(request.args.get("date", ""))
        candidates = cargo_markets.candidate_routes(scheduled_connectivity())
        if origin == dest:
            raise ValueError("Choose two different airports.")
    except ValueError as error:
        return jsonify(error=str(error)), 400
    try:
        model = cargo_markets.DemandModel(values, day)
        lanes = cargo_markets.comparison(model, candidates, origin, dest)
    except (OSError, ValueError):
        return jsonify(error="Cargo market reference data is unavailable. Check the release reference files."), 503
    return jsonify(**model.context(), lanes=lanes, invalid_profile=invalid), 200, {"Cache-Control": "private, no-store"}


@app.post("/api/staff/cargo-stock/restock")
def staff_cargo_restock():
    """Restock now instead of waiting for the next 30-minute window."""
    r = stock_cargo_orders(force=True, release_reservations=False)
    return jsonify(ok=True, **r) if r is not None else (jsonify(error="Cargo stocking is temporarily unavailable."), 503)


def cargo_airborne_shipments(con, now):
    """Identify booked AWBs for exact, currently observed airborne bookings."""
    airborne = set()
    for pid, tracker_state in list(SESSIONS.items()):
        remote = tracker_state.get("remote") or {}
        live = (tracker_state.get("remote_status") or {}).get("live") or {}
        if remote and now - (tracker_state.get("remote_seen") or 0) <= LIVE_STALE_S and live.get("on_ground") is False:
            at = remote.get("requested_at")
        else:
            continue
        row = con.execute("SELECT data,requested_at FROM bookings WHERE pilot_id=? AND requested_at=?",
                          (pid, at)).fetchone()
        if row:
            booking = BookingSnapshot(row)
            key = cargo_network.booking_cargo_key(booking, pid)
            released = set(booking.get("cargo_released_ids") or [])
            manifested = {s["shipment_id"] for s in (booking.get("dispatch") or {}).get("shipments") or []
                          if s.get("shipment_id")} - released
            airborne.update(r["id"] for r in con.execute("""
                SELECT id FROM cargo_shipments WHERE status='BOOKED' AND reserved_booking_key=?
                UNION ALL SELECT id FROM cargo_shipments WHERE status='BOOKED' AND booking_key=?
                    AND reserved_booking_key IS NULL""", (key, key)) if r["id"] in manifested)
    return airborne


_CARGO_WAITING_CLOCKS = cargo_network.waiting_clocks_sql()

_CARGO_EXTERNAL_DISPOSITION = """s.status='WITHDRAWN' AND (
    EXISTS(SELECT 1 FROM cargo_movements m WHERE m.shipment_id=s.id AND m.event_type='ORDER_WITHDRAWN')
    OR s.id IN (SELECT b.shipment_id FROM bridge_inbound b WHERE b.status='released'))"""


@app.get("/api/cargo/overview")
def cargo_overview():
    """The cargo operation at a glance: what's waiting where (and for which onward flight), what's in the air,
    what was delivered this week, and what has waited too long."""
    stock_cargo_orders()
    now = time.time()
    week = now - 7 * 86400
    try:
        seen = float(request.args.get("since") or 0)
    except (TypeError, ValueError):
        seen = 0
    since = max(week, seen) if 0 < seen <= now else now - 86400
    overdue_s = 72 * 3600              # freight waiting at a station more than three days
    with db() as con:
        con.execute("BEGIN")
        waiting = con.execute(_CARGO_WAITING_CLOCKS + """
            SELECT station,destination,COUNT(*) AS shipments,SUM(gross_weight_lbs) AS weight_lbs,
                   MIN(updated_at) AS oldest,MIN(legacy_due) AS due,
                   MIN(station_since) AS oldest_station_since,MIN(customer_deadline) AS customer_deadline,
                   SUM(CASE WHEN station_since+?< ? THEN 1 ELSE 0 END) AS dwell_over_72h,
                   SUM(CASE WHEN customer_deadline<? THEN 1 ELSE 0 END) AS deadline_overdue,
                   SUM(customer_deadline IS NULL) AS missing_deadline,SUM(station_since IS NULL) AS unknown_dwell,
                   SUM(CASE WHEN customer_deadline IS NULL AND updated_at+?< ? THEN 1 ELSE 0 END) AS fallback_overdue,
                   SUM(CASE WHEN COALESCE(legacy_due,updated_at+?)<? THEN 1 ELSE 0 END) AS legacy_overdue
            FROM normalized GROUP BY station,destination ORDER BY MIN(updated_at)
            """, (overdue_s, now, now, overdue_s, now, overdue_s, now)).fetchall()
        counts = {
            "waiting": sum(w["shipments"] for w in waiting),
            "transit": con.execute("SELECT COUNT(*) FROM cargo_shipments WHERE status='BOOKED'").fetchone()[0],
            "active_airborne": len(cargo_airborne_shipments(con, now)),
            "delivered": con.execute("SELECT COUNT(*) FROM cargo_shipments WHERE status IN ('DELIVERED','DELIVERED_LATE') AND updated_at>=?",
                                     (week,)).fetchone()[0],
            "exceptions": con.execute("SELECT COUNT(*) FROM cargo_shipments WHERE status='EXCEPTION'").fetchone()[0],
            "external_dispositions": con.execute(
                "SELECT COUNT(*) FROM cargo_shipments s WHERE " + _CARGO_EXTERNAL_DISPOSITION).fetchone()[0],
            "overdue": sum(w["legacy_overdue"] for w in waiting),
            **{field: sum(w[field] for w in waiting) for field in
               ("dwell_over_72h", "deadline_overdue", "missing_deadline", "unknown_dwell", "fallback_overdue")},
        }
        activity_counts = {r["event_type"]: r["n"] for r in con.execute("""SELECT event_type, COUNT(*) AS n
            FROM cargo_movements WHERE event_time>? AND event_type IN
            ('ORDER_RECEIVED','ORDER_WITHDRAWN','FLIGHT_ARRIVAL','TRANSFER_RELEASED')
            GROUP BY event_type""", (since,)).fetchall()}
        activity = [dict(r) for r in con.execute("""SELECT m.event_type, m.event_time, m.from_station,
            m.to_station, m.flight_number, m.status, s.awb, s.destination
            FROM cargo_movements m JOIN cargo_shipments s ON s.id=m.shipment_id
            WHERE m.event_time>? AND m.event_type IN ('ORDER_WITHDRAWN','FLIGHT_ARRIVAL','TRANSFER_RELEASED')
            ORDER BY m.event_time DESC,m.id DESC LIMIT 8""", (since,)).fetchall()]
    groups = []
    overview_waiting = waiting if request.args.get("workspace") != "1" else []
    lanes = scheduled_connectivity() if len(overview_waiting) else ()
    for w in overview_waiting:
        direct = cargo_network.has_route(lanes, w["station"], w["destination"])
        fly_to = sorted({
            (r.get("destination") or {}).get("icao") for r in lanes
            if r.get("category") == "Scheduled" and (r.get("origin") or {}).get("icao") == w["station"]
            and cargo_network.reachable(lanes, (r.get("destination") or {}).get("icao"), w["destination"])[0]})
        groups.append({**dict(w), "weight_lbs": round(w["weight_lbs"] or 0), "waiting_h": round((now - w["oldest"]) / 3600, 1),
                       "overdue": bool(w["legacy_overdue"]), "direct_route": bool(direct),
                       "fly_to": ([w["destination"]] if direct else []) + [x for x in fly_to if x != w["destination"]][:11]})
    in_season = []
    with db() as con:
        for x in seasons.active():
            rows = con.execute("""SELECT current_station AS s, destination AS d, COUNT(*) AS n FROM cargo_shipments
                WHERE status IN ('AT_STATION','HELD_AT_STATION') AND reserved_booking_key IS NULL
                AND CASE WHEN json_valid(data) THEN json_extract(data,'$.season') END=?
                GROUP BY current_station, destination ORDER BY n DESC""", (x["id"],)).fetchall()
            (a, b) = x["window"]
            end = f"{['', 'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][b[0]]} {b[1]}"
            in_season.append({"id": x["id"], "name": x["name"], "blurb": x["blurb"], "cargo": x["cargo"], "until": end,
                              "waiting": sum(r["n"] for r in rows), "lanes": [{"station": r["s"], "destination": r["d"], "n": r["n"]} for r in rows[:6]]})
    sheds = []
    if request.args.get("workspace") != "1":
        with db() as con:
            con.execute("BEGIN")
            st = settings()
            config = cargo_management.current(con, st, cargo_orders.policy(st))[0]
            sheds = sorted(warehouses.fill(con, physical=True, config=config,
                human_airborne=cargo_airborne_shipments(con, now)).values(), key=lambda x: -x["pct"])
    for x in sheds:
        x["city"] = (AIRPORTS.get(x["station"]) or {}).get("city")
    coming = [{"id": s["id"], "name": s["name"], "blurb": s["blurb"], "cargo": s["cargo"], "starts": d.isoformat()} for d, s in seasons.upcoming()]
    return jsonify({"counts": counts, "waiting": groups, "overdue_hours": overdue_s // 3600, "seasons": in_season,
                    "coming": coming, "sheds": sheds[:8], "activity": activity, "activity_counts": activity_counts,
                    "activity_since": since, "activity_at": now})


@app.get("/api/cargo/shipments")
def cargo_shipments_api():
    station = (request.args.get("station") or "").strip().upper()
    status = (request.args.get("status") or "").strip().upper()
    query = " ".join((request.args.get("q") or "").split())[:80]
    if station and station != "ALL" and not re.fullmatch(r"[A-Z0-9]{3,4}", station):
        return jsonify({"error": "Enter a valid ICAO station code."}), 400
    valid_statuses = {"BOOKED", "AT_STATION", "DELIVERED", "DELIVERED_LATE", "HELD_AT_STATION", "EXCEPTION", "WITHDRAWN"}
    if status and status != "ALL" and status not in valid_statuses:
        return jsonify({"error": "Choose a valid cargo status."}), 400

    where, params = [], []
    now, pilot_id = time.time(), auth.current_id()
    view = (request.args.get("view") or "").strip().lower()
    if view in ("waiting", "opportunities"):
        where.append("s.status IN ('AT_STATION','HELD_AT_STATION')")
    if view == "opportunities" and request.args.get("availability") != "all":
        where.append("""s.reserved_booking_key IS NULL AND (s.claimed_by IS NULL OR s.claimed_until < ? OR s.claimed_by=?)
            AND (s.security_status IS NULL OR s.security_status IN ('','SPX','SCO','SHR'))
            AND s.gross_weight_lbs>0 AND s.pieces>0""")
        params.extend((now, pilot_id))
    elif view == "transit":
        where.append("s.status='BOOKED'")
    elif view == "delivered":
        where.append("s.status IN ('DELIVERED','DELIVERED_LATE')")
        if request.args.get("all") != "1":
            where.append("s.updated_at>=?")
            params.append(now - 7 * 86400)
    elif view == "exceptions":
        where.append("s.status='EXCEPTION'")
    elif view == "external":
        where.append("(" + _CARGO_EXTERNAL_DISPOSITION + ")")
    dest = (request.args.get("destination") or "").strip().upper()
    if dest and re.fullmatch(r"[A-Z0-9]{3,4}", dest):
        where.append("s.destination=?")
        params.append(dest)
    if status and status != "ALL":
        where.append("s.status=?")
        params.append(status)
    if query:
        like = f"%{query}%"
        where.append("(s.awb LIKE ? OR s.shipper LIKE ? OR s.consignee LIKE ? OR s.commodity LIKE ?)")
        params.extend([like] * 4)
    size = request.args.get("size", 25, type=int)
    size = size if size in (10, 25, 50, 100) else 25
    if "page" not in request.args:
        size = 300
    page = max(1, request.args.get("page", 1, type=int))
    sort = {"deadline": "deadline IS NULL, deadline ASC", "weight": "s.gross_weight_lbs DESC",
            "station": "s.current_station ASC", "recent": "s.updated_at DESC"}
    order = sort.get(request.args.get("sort"), sort["deadline" if view == "opportunities" else "recent"])
    filter_clause = " WHERE " + " AND ".join(where) if where else ""
    selected = station and station != "ALL"
    clause = filter_clause + ((" AND " if where else " WHERE ") + "s.current_station=?" if selected else "")
    scoped_params = [*params, station] if selected else params
    counts = {}
    with db() as con:
        con.execute("BEGIN")
        if request.args.get("station_counts") == "1":
            groups = {row[0]: (row[1], row[2]) for row in con.execute(
                "SELECT s.current_station,COUNT(*),COALESCE(SUM(s.gross_weight_lbs),0) FROM cargo_shipments s" +
                filter_clause + " GROUP BY s.current_station", params)}
            total, total_lbs = groups.get(station, (0, 0)) if selected else (
                sum(n for n, _ in groups.values()), sum(lbs for _, lbs in groups.values()))
            admin = view == "opportunities" and auth.scheduling_administrator(con, auth.session_pilot(con))
            can_manage = bool(admin and cargo_orders.enabled(settings()))
            counts = dict(station_counts=[dict(icao=code, shipments=groups[code][0]) for code in sorted(groups) if code],
                          can_manage_inventory=can_manage)
        else:
            total, total_lbs = con.execute(
                "SELECT COUNT(*), COALESCE(SUM(s.gross_weight_lbs), 0) FROM cargo_shipments s" + clause, scoped_params).fetchone()
        page = min(page, max(1, (total+size-1)//size))
        rows = con.execute("""SELECT s.id, s.awb, s.origin, s.destination, s.current_station, s.status,
            s.shipper, s.consignee, s.commodity, s.pieces, s.gross_weight_lbs, s.chargeable_weight_kg,
            s.priority, s.handling, s.security_status, s.created_at, s.updated_at,
            s.data AS routing_data, s.booking_key AS custody_key,
            s.reserved_booking_key IS NOT NULL AS reserved,
            (s.claimed_by IS NOT NULL AND COALESCE(s.claimed_until,0)>=? AND s.claimed_by IS NOT ?) AS held,
            (s.claimed_by IS NOT NULL AND COALESCE(s.claimed_until,0)>=? AND s.claimed_by IS ?) AS claimed_by_me,
            f.status AS otto_status, f.arr AS otto_arrival,
            m.event_type AS last_event, m.event_time AS last_event_time, m.flight_number AS last_flight,
            m.pirep_id AS last_pirep, m.pilot_id AS last_pilot,
            COALESCE((SELECT CASE WHEN json_valid(receipt.details)
                      AND typeof(json_extract(receipt.details,'$.deadline')) IN ('integer','real')
                      AND json_extract(receipt.details,'$.deadline') BETWEEN 1 AND 253402300799
                    THEN json_extract(receipt.details,'$.deadline') END
                FROM cargo_movements receipt WHERE s.booking_key LIKE 'ORDER:%'
                AND receipt.shipment_id=s.id AND receipt.event_type='ORDER_RECEIVED'
                ORDER BY receipt.event_time,receipt.id LIMIT 1),
                CASE WHEN json_valid(s.data)
                     AND typeof(json_extract(s.data,'$.deadline')) IN ('integer','real')
                THEN json_extract(s.data,'$.deadline') END) AS deadline,
            (s.booking_key LIKE 'ORDER:%') AS is_order,
            CASE WHEN json_valid(s.data) THEN json_extract(s.data,'$.season_name') END AS season_name,
            CASE WHEN json_valid(s.data) THEN json_extract(s.data,'$.recovery_for') END AS recovery_for
            FROM cargo_shipments s
            LEFT JOIN otto_flights f ON f.id=substr(s.reserved_booking_key,6)
                AND s.reserved_booking_key LIKE 'OTTO:%'
            LEFT JOIN cargo_movements m ON m.id=(
                SELECT m2.id FROM cargo_movements m2 WHERE m2.shipment_id=s.id ORDER BY m2.event_time DESC,m2.id DESC LIMIT 1
            )""" + clause + f" ORDER BY {order},s.awb,s.id LIMIT ? OFFSET ?",
            (now, pilot_id, now, pilot_id, *scoped_params, size, (page-1)*size)).fetchall()
        observed = cargo_airborne_shipments(con, now) if view != "opportunities" else set()
        retained = warehouses.onboard_cargo(con) if any(row["otto_status"] in ("Committed","Settling") for row in rows) else {}
        lanes = scheduled_connectivity(con) if view == "opportunities" and rows else []
        routes_by_origin = {}
        for route in lanes:
            if route.get("category") == "Scheduled":
                routes_by_origin.setdefault(route["origin"]["icao"], []).append(route)
        routing = {}
        dispatch_policy = cargo_network.revised_dispatch() if lanes else False
        for row in rows if view == "opportunities" else ():
            if row["reserved"] or row["held"]:
                continue
            item = dict(row)
            try:
                data = json.loads(item.pop("routing_data") or "{}")
            except (TypeError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            item.update(data=data, booking_key=item.pop("custody_key"))
            sectors = {}
            for route in routes_by_origin.get(item["current_station"], ()):
                target = route["destination"]["icao"]
                if target in sectors or cargo_network.allocation_problem(con, item, route):
                    continue
                eligible, truck = cargo_network.eligible_sector(lanes, item["current_station"], target,
                                                                 item["destination"], data,
                                                                 dispatch_policy=dispatch_policy)
                if eligible:
                    sectors[target] = "Direct" if target == item["destination"] else "Road feeder" if truck else "Onward"
            routing[item["id"]] = sectors
    out = []
    for row in rows:
        x = dict(row)
        x.pop("routing_data")
        x.pop("custody_key")
        otto_status, otto_arrival = x.pop("otto_status"), x.pop("otto_arrival")
        x["in_transit"] = otto_status == "Enroute" or x["id"] in observed
        onboard = retained.get(x["id"])
        x["onboard"] = {key: onboard[key] for key in ("station","registration","flight_number","next_station")} if onboard else None
        x["custody_station"] = (onboard["station"] if onboard else None if x["in_transit"]
                                else otto_arrival if otto_status == "Settling" else x["current_station"])
        if view == "opportunities":
            x["sectors"] = routing.get(x["id"], {})
        # what's left to fly: from where the shipment is now to its destination, with a typical jet's block time
        here = x.get("current_station") or x.get("origin")
        nm = _airport_nm(here, x.get("destination")) if here and here != x.get("destination") else None
        x["leg_from"], x["leg_nm"] = here, round(nm) if nm else None
        x["leg_block_min"] = round(25 + nm / 440 * 60) if nm else None
        out.append(x)
    return jsonify(shipments=out, total=total, limit=size, total_weight_lbs=total_lbs, truncated=total > size,
                   page=page, pages=max(1, (total+size-1)//size), **counts)


@app.get("/api/cargo/shipments/<shipment_id>")
def cargo_shipment_detail(shipment_id):
    if not re.fullmatch(r"[0-9a-f]{32}", shipment_id):
        return jsonify({"error": "Shipment not found."}), 404
    with db() as con:
        row = con.execute("SELECT * FROM cargo_shipments WHERE id=?", (shipment_id,)).fetchone()
        if not row:
            return jsonify({"error": "Shipment not found."}), 404
        movements = con.execute("""SELECT m.event_type, m.event_time, m.from_station, m.to_station, m.pilot_id,
            p.name AS pilot_name, m.flight_number, m.pirep_id, m.status, m.details FROM cargo_movements m
            LEFT JOIN pilots p ON p.id=m.pilot_id
            WHERE m.shipment_id=? ORDER BY m.event_time,m.id""", (shipment_id,)).fetchall()
        may_review_withdrawal = (any(event["event_type"] == cargo_reconciliation.ADMIN_LEGACY_EVENT for event in movements)
                                 and auth.scheduling_administrator(con, auth.session_pilot(con)))
    try:
        shipment = dict(row)
        shipment["data"] = json.loads(shipment["data"])
        shipment["handling"] = json.loads(shipment["handling"] or "[]")
        history = [dict(event) for event in movements]
        for event in history:
            if event["event_type"] == cargo_reconciliation.ADMIN_LEGACY_EVENT and not may_review_withdrawal:
                event.update(details={}, pilot_id=None, pilot_name=None)
            else:
                event["details"] = json.loads(event["details"] or "{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        app.logger.exception("Invalid persisted cargo record for shipment %s", shipment_id)
        return jsonify({"error": "Shipment history could not be read. Contact PAC staff."}), 500
    me = auth.current_id()
    with db() as con:
        note_list = cargo_network.notes(con, [shipment_id]).get(shipment_id, [])
        may_note = bool(me) and cargo_network.can_note(con, shipment_id, me)
        holder = con.execute("SELECT name FROM pilots WHERE id=?", (shipment.get("claimed_by"),)).fetchone() if shipment.get("claimed_by") else None
    held = shipment.get("claimed_by") and (shipment.get("claimed_until") or 0) >= time.time()
    claim = {"held": bool(held), "mine": bool(held and shipment["claimed_by"] == me), "until": shipment.get("claimed_until") if held else None,
             "by": (holder["name"] if holder else shipment.get("claimed_by")) if held else None,
             "can": bool(me) and not held and shipment["status"] in ("AT_STATION", "HELD_AT_STATION") and not shipment.get("reserved_booking_key")}
    return jsonify({"shipment": shipment, "movements": history, "notes": note_list, "can_note": may_note, "claim": claim})


import network_stats  # noqa: E402  (public network page)


@app.get("/badge-login")
def badge_login_page():
    return send_from_directory(app.static_folder, "badge-login.html")


@app.get("/network")
def network_page():
    return send_from_directory(app.static_folder, "network.html")


@app.get("/api/public/network")
def network_api():
    d = dict(network_stats.cached(db, AIRPORTS))
    d["fleet_names"] = {t["aircraft"]: (FLEET.get(t["aircraft"]) or {}).get("name", t["aircraft"]) for t in d["types"]}
    return jsonify(d)


import cargo_track  # noqa: E402  (public air waybill tracking)


@app.get("/api/unicom/airport")
def unicom_airport():
    """For the Unicom generator: an airport's spoken city name and the runway the wind favours right now."""
    icao = (request.args.get("icao") or "").strip().upper()
    a = AIRPORTS.get(icao)
    if not a:
        return jsonify({"icao": icao, "city": None, "runway": None})
    wx = None
    try:
        wx = (weather.metars([icao]) or {}).get(icao)
    except Exception:
        wx = None
    rw = pick_runway(icao, 0, wx)
    return jsonify({"icao": icao, "city": STATION_CITY.get(icao, a.get("city")), "runway": rw.get("runway"),
                    "note": rw.get("note"), "wind": rw.get("wind"), "headwind_kt": rw.get("headwind_kt"),
                    "crosswind_kt": rw.get("crosswind_kt"), "gust_kt": rw.get("gust_kt")})


@app.get("/api/unicom/atc")
def unicom_atc_online():
    """Field controllers online now for this flight's departure/arrival (for the 'contact ATC' nudge)."""
    import unicom_atc
    net = (request.args.get("net") or "vatsim").lower()
    if net not in unicom_atc.FEEDS:
        net = "vatsim"
    dep = (request.args.get("dep") or "").upper()
    arr = (request.args.get("arr") or "").upper()
    return jsonify({"net": net, "online": unicom_atc.covering(net, dep, arr) if (dep or arr) else []})


@app.get("/api/staff/unicom/atc-selftest")
def unicom_atc_selftest():
    import unicom_atc
    return jsonify({n: unicom_atc.selftest(n) for n in unicom_atc.FEEDS})


@app.get("/unicom/flight")
def unicom_flight_page():
    """Unicom calls generated for a specific flight (prefilled from the booking via query string)."""
    return send_from_directory(app.static_folder, "unicom-flight.html")


@app.get("/unicom/ivao")
def unicom_ivao_page():
    """Printable cheat sheet: IVAO-specific self-announcing on Unicom 122.800."""
    return send_from_directory(app.static_folder, "unicom-ivao.html")


@app.get("/unicom")
def unicom_page():
    """Printable cheat sheet: flying on Unicom (122.800) when no ATC is online."""
    return send_from_directory(app.static_folder, "unicom.html")


@app.get("/radio/flight")
def radio_flight_page():
    """Full gate-to-gate ATC radio cheat sheet, filled for a specific flight (prefilled from the booking via query string)."""
    return send_from_directory(app.static_folder, "radio-flight.html")


@app.get("/radio")
def radio_page():
    """The gate-to-gate radio cheat sheet as a standalone reference (example flight when opened without a booking)."""
    return send_from_directory(app.static_folder, "radio-flight.html")


@app.get("/track")
@app.get("/track/<path:awb>")
def track_page(awb=None):
    """The public tracking page: pac-va.com/track/901-10000123 can be shared with anyone."""
    return send_from_directory(app.static_folder, "track.html")


@app.get("/api/public/track/<path:awb>")
def track_api(awb):
    if not cargo_track.normalize(awb):
        return jsonify({"error": "That isn't an air waybill number. PAC numbers look like 901-10000123."}), 400
    with db() as con:
        rec = cargo_track.lookup(con, awb)
    if not rec:
        return jsonify({"error": "No PAC shipment has that air waybill number."}), 404
    names = {}
    for code in {rec["origin"], rec["destination"], rec["station"], *(e["station"] for e in rec["events"])}:
        a = AIRPORTS.get(code or "") or {}
        if code:
            names[code] = a.get("city") or a.get("name") or code
    rec["places"] = names
    return jsonify(rec)


@app.post("/api/cargo/shipments/<shipment_id>/notes")
def cargo_shipment_note(shipment_id):
    """A handover note for the next pilot, on freight this pilot flew in and left at a station."""
    me = auth.current_id()
    if not me:
        return jsonify({"error": "Sign in to leave a note."}), 401
    if not re.fullmatch(r"[0-9a-f]{32}", shipment_id):
        return jsonify({"error": "Shipment not found."}), 404
    try:
        with db() as con:
            cargo_network.add_note(con, shipment_id, me, (request.get_json(silent=True) or {}).get("text"))
            note_list = cargo_network.notes(con, [shipment_id]).get(shipment_id, [])
    except PermissionError as e:
        return jsonify({"error": str(e)}), 403
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True, "notes": note_list})


@app.post("/api/cargo/shipments/<shipment_id>/claim")
def cargo_shipment_claim(shipment_id):
    """Hold waiting freight for my next flight (24 hours)."""
    me = auth.current_id()
    if not me:
        return jsonify({"error": "Sign in to hold freight."}), 401
    if not re.fullmatch(r"[0-9a-f]{32}", shipment_id):
        return jsonify({"error": "Shipment not found."}), 404
    try:
        with db() as con:
            r = cargo_network.claim(con, shipment_id, me)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True, **r})


@app.delete("/api/cargo/shipments/<shipment_id>/claim")
def cargo_shipment_unclaim(shipment_id):
    me = auth.current_id()
    if not me:
        return jsonify({"error": "Sign in first."}), 401
    with db() as con:
        cargo_network.release_claim(con, shipment_id, me)
    return jsonify({"ok": True})


@app.delete("/api/staff/cargo/notes/<int:nid>")
def staff_delete_cargo_note(nid):
    with db() as con:
        cargo_network._notes_table(con)
        con.execute("DELETE FROM cargo_notes WHERE id=?", (nid,))
    return jsonify({"ok": True})


@app.get("/api/logbook/<int:pid>")
def logbook_entry(pid):
    with closing(db()) as con, con:
        con.execute("BEGIN")
        row = con.execute(f"""SELECT p.*,{pirep_telemetry.COLUMNS}
            FROM pireps p {pirep_telemetry.JOIN} WHERE p.id=?""", (pid,)).fetchone()
        if not row:
            return jsonify({"error": "PIREP not found."}), 404
        r = dict(row)
        if r.get("source") == "Manual":
            import auth
            if r["pilot_id"] != va.current_pilot_id() and not auth.is_staff():
                return jsonify({"error": "Not found."}), 404
        try:
            core = pirep_telemetry.full_detail(row)
            r["detail"] = pirep_documents.hydrate(con, pid, core, row["detail"])
        except (TypeError, ValueError, RecursionError):
            return jsonify(error="Historical PIREP detail failed integrity verification."), 503
    for field in ("version", "encoding", "raw_bytes", "digest", "payload"):
        del r[field]
    # who flew it, for the landing and takeoff cards (not whoever happens to be looking at it)
    pid_ = str(r.get("pilot_id") or "")
    with db() as con:
        who = con.execute("SELECT name FROM pilots WHERE id=?", (pid_,)).fetchone()
    r["pilot_name"] = who["name"] if who else ("Former PAC pilot" if pid_.startswith("EX-") else "")
    r["handed_to_pra"] = handed_to_pra(r)
    return jsonify(r)


def handed_to_pra(r):
    """For the report of a PAC flight into a PRA gateway: each piece it carried for PRA's strips and where it is now
    (not handed over yet, waiting for a PRA pilot, on its way, or delivered), from the Bridge pieces PAC tracks."""
    import bridge, group
    onward = ((r.get("detail") or {}).get("dispatch") or {}).get("onward") or []
    if not onward or (r.get("arr") not in group.GATEWAYS and not any(c.get("partner") for c in onward)):
        return None
    with db() as con:
        live = {x["ref"]: x for x in bridge.piece_status(con, r["id"])}
    gw = group.GATEWAYS.get(r["arr"]) or {"name": (AIRPORTS.get(r["arr"]) or {}).get("city") or r["arr"], "region": ""}
    out = []
    for c in onward:
        b = live.get(c.get("ref")) or {}
        out.append({"ref": c.get("ref"), "description": c.get("desc") or c.get("description") or "Village freight", "pcs": c.get("pcs"), "lb": c.get("lb"), "dest": c.get("dest"),
                    "dest_name": c.get("dest_name") or group.strip_name(c.get("dest")), "status": b.get("status") or "not_sent",
                    "partner": c.get("partner") or "PRA", "partner_name": c.get("partner_name") or "Pagani Remote Aviation",
                    "carrier": b.get("carrier_va") or "", "carrier_flight": b.get("carrier_flight") or "", "delivered_at": b.get("delivered_at") or ""})
    return {"gateway": r["arr"], "gateway_name": gw["name"], "region": gw["region"], "review": r.get("review_status") or "", "pieces": out,
            "partners": sorted({x["partner_name"] for x in out})}


@app.delete("/api/logbook/<int:pid>")
def logbook_delete(pid):
    """Removing a PIREP changes careers and the airline's books, so it's for staff."""
    import aog
    import auth
    if not auth.is_staff():
        return jsonify({"error": "Only staff can delete a PIREP. Ask staff if this one is wrong."}), 403
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        cargo_revenue.remove_pirep(con, pid, "PIREP deleted by staff")
        con.execute("DELETE FROM pireps WHERE id=?", (pid,))
        aog.reconcile_incident(con, pid)
    return jsonify({"ok": True})


def programme_database_identity():
    try:
        return database_identity(DB_PATH)
    except FileNotFoundError:
        return None


va.init({"programme_database_identity": programme_database_identity, "programme_fleet": programme_fleet,
         "fleet_operating_terms": fleet_operating_terms,
         "fleet_cost_overrides": lambda: load_json_file(FLEET_CUSTOM_PATH, {}),
         "db": db, "settings": settings, "FLEET": FLEET, "MISSIONS": MISSIONS, "ROUTES": ROUTES, "scheduled_connectivity": scheduled_connectivity, "AIRPORTS": AIRPORTS,
         "founder_name": founder_name, "mx": mx, "maintenance_planning": maintenance_planning,
         "airport_obj": airport_obj, "gc_distance_nm": gc_distance_nm, "scheduled_alternate_nm": scheduled_alternate_nm,
         "fleet_division": fleet_division, "flight_zone": flight_zone, "load_profile": load_profile, "clean_text": clean_text, "recent_aborts": recent_aborts,
         "num": num, "load_json": load_json, "save_json": save_json, "DATA": DATA, "acars_downloads": lambda: acars_downloads()})
app.register_blueprint(va.bp)
import group  # noqa: E402  (Pagani Aviation Group hub feed and PRA division)
group.init({"db": db, "settings": settings, "save_settings": lambda s: save_json(SETTINGS_PATH, s), "FLEET": FLEET, "career": va.career, "site": va.site,
            "airport_name": lambda icao: (AIRPORTS.get(icao) or {}).get("city") or (AIRPORTS.get(icao) or {}).get("name")})
app.register_blueprint(group.bp)
import bridge  # noqa: E402  Interline Bridge: village freight handed on to PRA
bridge.init({"db": db, "settings": settings, "save_settings": lambda s: save_json(SETTINGS_PATH, s),
             "routes": scheduled_connectivity, "airports": AIRPORTS, "fleet": FLEET})
app.register_blueprint(bridge.bp)
import shop  # noqa: E402
app.register_blueprint(shop.bp)
import tablet  # noqa: E402  (read-only dispatch release JSON for a cockpit tablet, with personal tablet keys)
from client_ip import client_ip as _client_ip  # noqa: E402
tablet.init({"db": db, "load_booking": load_booking, "release_document": release_document, "archived_release": archived_release,
             "callsign": atc_callsign,
             "release_callsign": lambda d: f"{(d.get('operator') or {}).get('code') or filing_icao()}{''.join(ch for ch in str(d.get('flight') or '') if ch.isdigit())}",
             "current_pilot_id": va.current_pilot_id, "client_ip": _client_ip})
app.register_blueprint(tablet.bp)
import shop_admin  # noqa: E402
import shop_art  # noqa: E402
shop_admin.register(app, db, settings, DATA / shop_art.DIRECTORY)
import programme_admin
programme_admin.register(app, db, globals())
import schedule_admin
import schedule_basic
import schedule_rotations as rotations
import schedules


def schedule_fleet():
    fleet = programme_fleet()
    return {code: dict(ac, division=fleet_division(code, fleet)) for code, ac in fleet.items()}


schedule_admin.register(app, db, {
    "airports": AIRPORTS, "routes": ROUTES, "missions": MISSIONS,
    "ROUTES": ROUTES, "settings": settings, "schedule_fleet": schedule_fleet,
    "directions": {(r["origin"]["icao"], r["destination"]["icao"]): key for key, r in ROUTES.items()},
    "distance": gc_distance_nm, "fleet": schedule_fleet,
    "airport_obj": airport_obj, "gc_distance_nm": gc_distance_nm, "planning_fuel": planning_fuel,
    "fleet_division": fleet_division,
    "rotation_equipment": rotation_equipment,
    "rotation_payload": lambda row, code: stock_payload_limit(dict(
        origin=AIRPORTS[row["origin"]], destination=AIRPORTS[row["destination"]],
        target_block_min=row["block"], distance_nm=_airport_nm(row["origin"], row["destination"])), code),
    "divisions": {division["name"] for division in DIVISIONS},
})
shop_art.register(app, db, DATA / shop_art.DIRECTORY)
import fleet_profile_admin
fleet_profile_admin.register(app, db, DB_PATH, FLEET_PROFILE_ROOT, FLEET_PROFILE_FOLDER, FLEET_PROFILE_MANIFEST, programme_fleet)
import achievement_art
achievement_art.register(app, db, DATA / shop_art.DIRECTORY)
import liveries  # noqa: E402
liveries.init({"DATA": DATA, "FLEET": FLEET, "settings": settings, "load_json": load_json, "save_json": save_json, "clean_text": clean_text})
app.register_blueprint(liveries.bp)
import acmi_admin  # noqa: E402
acmi_admin.register(app, db, settings, {"fleet": schedule_fleet, "airports": AIRPORTS, "liveries": liveries.load, "artwork_root": DATA / shop_art.DIRECTORY,
                                      "divisions": {division["name"] for division in DIVISIONS},
                                      "routes": ROUTES, "missions": MISSIONS, "distance": gc_distance_nm})
import transfers  # noqa: E402  (pilots ask for verified hours from other VAs to count towards rank)
transfers.init({"db": db, "settings": settings, "clean_text": clean_text, "DATA": DATA})
app.register_blueprint(transfers.bp)
import activity  # noqa: E402  (next flight due, leave of absence, reminders)
activity.init({"db": db, "settings": settings, "clean_text": clean_text, "va": va})
app.register_blueprint(activity.bp)
import botlink  # noqa: E402
botlink.init({"cargo_network": cargo_network, "AIRPORTS": AIRPORTS, "db": db, "settings": settings, "save_settings": lambda s_: save_json(SETTINGS_PATH, s_), "DATA": DATA, "va": va, "live_flights": lambda member=True: live_flights(member),
              "FLEET": FLEET, "AIRPORTS": AIRPORTS, "load_booking": load_booking})
app.register_blueprint(botlink.bp)
va.C["on_pirep_accepted"] = botlink.pirep_accepted
import sayintentions as SI  # noqa: E402
SI.init({"db": db, "settings": settings, "FLEET": FLEET, "AIRPORTS": AIRPORTS, "load_booking": load_booking,
         "load_profile": load_profile, "va": va})


@app.get("/api/sayintentions")
def si_status():
    return jsonify(SI.status(va.current_pilot_id()))


@app.post("/api/sayintentions/key")
def si_key():
    """A pilot pastes their SayIntentions API key on the Downloads page (PAC ACARS finds it by itself)."""
    pid = va.current_pilot_id()
    try:
        SI.set_pilot_key(pid, (request.json or {}).get("api_key"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if SI.pilot_key(pid) and SI.ready():
        SI.push_now(pid, "key saved")
    return jsonify(SI.status(pid))


@app.post("/api/sayintentions/push")
def si_push():
    pid = va.current_pilot_id()
    ok, err = SI.push_now(pid, "sent by the pilot")
    return jsonify({**SI.status(pid), "sent": ok, **({} if ok else {"error": err})}), (200 if ok else 400)


@app.post("/api/acars/app/sayintentions")
def si_from_app():
    """PAC ACARS read the pilot's key from SayIntentions' flight.json: remember it and bring their crew up to date."""
    pid = va.current_pilot_id()
    try:
        changed = SI.set_pilot_key(pid, (request.json or {}).get("api_key"))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if changed or (request.json or {}).get("new_flight"):
        SI.notify(pid, "PAC ACARS saw a SayIntentions flight", delay=0.5)
    return jsonify({"ok": True, "ready": SI.ready()})

# ---------------------------------------------------------------- sign-in
import datetime as _dt_auth  # noqa: E402
import secrets as _secrets  # noqa: E402

import auth  # noqa: E402


def _secret_key():
    """A random key for signing sign-in cookies, made once and kept in data/ (it survives updates)."""
    f = DATA / "secret_key"
    if not f.exists():
        DATA.mkdir(exist_ok=True)
        f.write_text(_secrets.token_hex(32), encoding="utf-8")
    return f.read_text(encoding="utf-8").strip()


app.secret_key = _secret_key()
# On a public server (PAC_PUBLIC=1) PAC runs behind a web server that provides HTTPS: cookies are then marked
# secure, and the real visitor address is read from the proxy so sign-in rate limiting works.
PUBLIC_MODE = os.environ.get("PAC_PUBLIC", "").strip().lower() in ("1", "true", "yes")
app.config.update(SESSION_COOKIE_NAME="pac_session", SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=PUBLIC_MODE,
                  MAX_CONTENT_LENGTH=int(os.environ.get("PAC_MAX_UPLOAD_MB", "2048")) * 1024 * 1024,
                  PERMANENT_SESSION_LIFETIME=_dt_auth.timedelta(days=auth.SESSION_DAYS))


@app.after_request
def security_headers(resp):
    """Sensible protections for a site on the open internet."""
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    if PUBLIC_MODE:
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return resp
auth.init({"db": db, "settings": settings, "load_json": load_json, "DATA": DATA})
app.register_blueprint(auth.bp)
import airspace_admin
airspace_admin.register(app, dict(db=db, settings=settings, DATA=DATA, RESOURCE_DATA=RESOURCE_DATA,
                                  AIRPORTS=AIRPORTS, ROUTES=ROUTES, airport_obj=airport_obj,
                                  save_settings=lambda s: save_json(SETTINGS_PATH, s)))

app.before_request(auth.gatekeeper)

@app.after_request
def observer_response(resp):
    if g.get("observer_access"):
        import observer_access
        return observer_access.sanitize_response(resp)
    return resp

import speedup  # noqa: E402  (short cache for start-up data, browser caching)
speedup.init(app, bootstrap_stamp=bootstrap_cargo_stamp, principal=auth.current)

import pilot_dashboard
pilot_dashboard.register(app, globals())
import staff_features
otto_cargo_consolidation = True
va.C["otto_cargo_consolidation"] = otto_cargo_consolidation
otto.register(app, globals())
import maintenance_staff
maintenance_staff.register(app, globals())
staff_features.register(app, db, lambda: settings(strict=True),
                        lambda s: save_json(SETTINGS_PATH, s), DEFAULT_SETTINGS)
import operations_health
operations_health.register(app, globals())

import network_dashboard
network_dashboard.register(app, globals())
import usage
usage.register(app, globals())
relief.register(app, globals())
import trips
trips.register(app, globals())
import hotels
hotels.register(app, globals())
import company
company.register(app, globals())
import cargo_management_api
cargo_management_api.register(app, globals())
import cargo_integrity_api


def cargo_integrity_inventory(con, now, stations):
    st = settings()
    config = cargo_management.runtime(con, st, cargo_orders.policy(st))[0]
    unified = cargo_orders.enabled(st)
    return config, unified, warehouses.station_inventory(
        con, config, now=now, unified=unified, stations=stations, human_airborne=cargo_airborne_shipments(con, now))


cargo_integrity_api.register(app, db, cargo_management_api.BASE + "/integrity", airports=AIRPORTS,
                             station_inventory=cargo_integrity_inventory)
import finance_api
finance_api.register(app, lambda: DB_PATH, settings)
import investor_relations
investor_relations.register(app, lambda: DB_PATH, DATA / "investor_relations", settings, lambda: set(FLEET))
import academy_content
academy_content.register(app, globals())
import ceo
ceo.register(app, globals())
import growth
growth.register(app, globals())
import messaging
messaging.register(app, globals())
import rotation_planner
rotation_planner.register(app, globals())
import cargo_programs
cargo_programs.register(app, globals())
import monthly_report
monthly_report.register(app, globals())
import engagement
engagement.register(app, globals())
va.C["secret"] = app.secret_key
import hubs as _hubs
try:
    with db() as _con:
        _hubs.load(_con)
except Exception as _e:
    print("hubs:", _e)
import cargo_experience
cargo_experience.register(app, globals())
import crew_planning
crew_planning.register(app, globals())
import group_flight  # noqa: E402  (the weekly group flight)
group_flight.register(app, globals())
import problem_reports
problem_reports.register(app, globals())

import staff_notifications
staff_notifications.register(app, db, settings, lambda: DB_PATH)
import staff_personnel
def personnel_secondary_base(pid):
    path, default = (PROFILE_PATH, DEFAULT_PROFILE) if pid == founder_pid() else (PROFILES_DIR / f"{pid}.json", {})
    return (load_json(path, default) or {}).get("secondary_base")


staff_personnel.register(app, db, personnel_secondary_base)


import manual_pireps
manual_pireps.register(app, va)
import staff_flight_ops
staff_flight_ops.register(app, globals())
booking_expiration.register(app, globals())
import ops_exception_desk
ops_exception_desk.register(app, globals())
staff_hoppie.register(app, db, DATA, _hoppie_booking_index, _hoppie_callsign,
                      _communications_tracking, uplink_important)
occ_flight_context.register(app, globals())
fuel_admin.register(app, db, settings, lambda s: save_json(SETTINGS_PATH, s), AIRPORTS)
import diagnostic_backups
diagnostic_backups.register(app, globals())
import database_maintenance_api
database_maintenance_api.register(app, lambda: Path(DB_PATH).resolve(), last_verified_backup, lambda: BACKUP_DIR)
import planning_api
planning_api_service = planning_api.register(app, lambda: DB_PATH, globals())
import acmi_settings  # noqa: E402
acmi_settings.register(app, db, lambda: load_json(SETTINGS_PATH, None) if SETTINGS_PATH.exists() else {},
                       lambda stored: save_json(SETTINGS_PATH, stored))

_background_lock = threading.Lock()
_background_started = False


def booking_expiration_interval():
    with closing(db()) as con:
        return booking_expiration.policy(con)[0]["interval_minutes"] * 60


def start_background_workers():
    """Launch the existing service workers once from the standalone entry point."""
    global _background_started
    with _background_lock:
        if _background_started:
            return
        _background_started = True
    threading.Thread(target=fuel_market.watcher, args=(db, settings), daemon=True).start()
    threading.Thread(target=ofp_watcher, daemon=True).start()
    if cargo_worker.dedicated():
        stop_stock = threading.Event()
        atexit.register(stop_stock.set)
        threading.Thread(target=cargo_worker.supervise, args=(sys.modules[__name__], stop_stock), daemon=True).start()
    if otto_worker.queue.enabled():
        stop_otto = threading.Event()
        atexit.register(stop_otto.set)
        threading.Thread(target=otto_worker.supervise, args=(sys.modules[__name__], stop_otto), daemon=True).start()

    def maintain_stock():
        if cargo_worker.dedicated():
            return release_idle_cargo()
        return stock_cargo_orders(background=True)

    threading.Thread(target=schedules.timetable_watcher, args=(db, app.logger, maintain_dated_bookings),
                     kwargs={"maintain_campaigns": lambda: cargo_programs.maintain(db, va.add_tx, app.logger, now=time.time()),
                             "maintain_cargo": maintain_stock,
                             "booking_expiration": lambda: booking_expiration.run(globals()),
                             "booking_interval": booking_expiration_interval},
                     daemon=True).start()
    threading.Thread(target=schedules.otto_watcher, args=(db, app.logger),
                     kwargs={"context": globals()}, daemon=True).start()
    for station in staff_hoppie.STATIONS:
        threading.Thread(target=hoppie_watcher, args=(station,), daemon=True).start()
    try:
        bridge.load_partners()
    except Exception:
        app.logger.exception("Could not load the saved Interline partner network")
    threading.Thread(target=bridge.watcher, daemon=True).start()


def serve_public(host, port):
    try:
        from waitress import serve
    except ImportError:
        print("\n  Public mode needs waitress:  pip install waitress\n")
        raise SystemExit(1)

    # Waitress strips untrusted forwarding headers before Flask sees the request.
    # Caddy connects over loopback and preserves the original Host. Normalize only
    # the scheme and client address from this single, protected backend hop.
    proxy = {}
    if host in ("127.0.0.1", "::1"):
        proxy = dict(trusted_proxy=host, trusted_proxy_count=1,
                     trusted_proxy_headers={"x-forwarded-proto", "x-forwarded-for"})
    else:
        app.logger.warning("PAC proxy headers are disabled without a numeric loopback PAC_HOST.")
    return serve(app, host=host, port=port, threads=12, ident="PAC",
                 clear_untrusted_proxy_headers=True, **proxy)


if __name__ == "__main__":
    DATA.mkdir(exist_ok=True)
    db().close()
    try:
        diagnostic_backups.expire_exports(DATA)
    except OSError:
        app.logger.warning("Expired diagnostic workspaces could not be checked.")
    try:
        b = backup_data("startup")
        if b:
            print(f"  Backup saved to {b}")
    except Exception as e:
        print("  Backup failed:", e)
    repair_logbook()
    migrate_booking_file()
    paid = [x for x in va.backpay() if x]
    if paid:
        print(f"  Paid {len(paid)} earlier flights into your pilot wallet (${sum(x['total'] for x in paid):,.0f}).")
    restore_flight_state()
    start_background_workers()
    port = int(os.environ.get("PAC_PORT", "5050"))
    host = os.environ.get("PAC_HOST", "127.0.0.1")
    if PUBLIC_MODE:
        print(f"\n  Pagani Air Cargo serving on {host}:{port} (public mode, behind a web server providing HTTPS)\n")
        serve_public(host, port)
    else:
        print(f"\n  Pagani Air Cargo ACARS running at http://localhost:{port}\n")
        app.run(host=host, port=port, debug=False, threaded=True)
