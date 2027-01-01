"""PAC's versioned, service-credential-only Planning API."""

from base64 import urlsafe_b64encode
from contextlib import closing
from datetime import date, datetime, time as midnight, timedelta, timezone
from hashlib import sha256
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from threading import BoundedSemaphore
import time

from flask import Blueprint, Response, jsonify, request

from client_ip import client_ip
from database_maintenance import connect
import planning_credentials as keys
import planning_history
from planning_data import Source
from planning_projection import Projection
from planning_snapshots import Cache, CacheFull, CaptureLimit, ChangedSource, RequestLimits, Snapshot
from planning_snapshots import encoded, materialize, read_transaction

BASE = "/api/planning/v1"
CONTRACT_FILE = Path(__file__).resolve().parent / "contracts" / "pac-planning" / "v1" / "openapi.json"
CONTRACT_SHA256 = "8480f77b4690b08e73c6fc700084b9c5736b3d0dc4245efdd1aa8b5e05ba4662"
CONTRACT_VERSION = "1.0.0"
SNAPSHOT_TTL = 900
HISTORY_DAYS = 180
HISTORY_DATASETS = {"cargo-aggregates", "operations-aggregates"}
MAX_QUERY_BYTES = 2048
MAX_PAGE_BYTES = 640 * 1024
DEFAULT_LIMIT = 200
MAX_LIMIT = 500
TOKEN_PART = r"[A-Za-z0-9_-]{22}"
SNAPSHOT_FORMAT = re.compile(rf"(?P<nonce>[A-Za-z0-9_-]{{24}})\.(?P<expiry>[0-9]{{1,12}})\.(?P<tag>{TOKEN_PART})")
CURSOR_FORMAT = re.compile(rf"(?P<offset>[1-9][0-9]{{0,5}})\.(?P<tag>{TOKEN_PART})")


def contract_catalogue():
    raw = CONTRACT_FILE.read_bytes()
    if not hmac.compare_digest(sha256(raw).hexdigest(), CONTRACT_SHA256):
        raise RuntimeError("The Planning API contract has an unexpected SHA-256 checksum.")
    contract = json.loads(raw)
    catalogue = {}
    for path, methods in contract["paths"].items():
        operation = methods["get"]
        ref = operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[1]
        schema = contract["components"]["schemas"][ref]
        catalogue[path] = {"dataset": "manifest" if path == "/manifest" else schema["properties"]["dataset"]["const"],
                           "scope": operation["x-required-scope"], "label": operation["summary"],
                           "supports_date_filter": any(p["name"] == "from" for p in operation.get("parameters", []))}
    return catalogue


def transport_allowed(app):
    if request.is_secure:
        return True
    if app.config.get("SESSION_COOKIE_SECURE") or os.environ.get("PAC_PLANNING_ALLOW_LOCAL_HTTP") != "1":
        return False
    try:
        host = request.host.split("]")[0].lstrip("[") if request.host.startswith("[") else request.host.split(":")[0]
        return ipaddress.ip_address(request.remote_addr).is_loopback and (
            host == "localhost" or ipaddress.ip_address(host).is_loopback)
    except (ValueError, TypeError):
        return False


ERRORS = {
    "invalid_request": (400, "Use the documented GET query parameters.", False),
    "invalid_cursor": (400, "The cursor did not match the dataset, snapshot, filters and page size.", False),
    "invalid_token": (401, "A valid Planning API bearer credential is required.", False),
    "insufficient_scope": (403, "The credential cannot access this capability or snapshot.", False),
    "dataset_unavailable": (404, "This planning dataset is unavailable.", False),
    "snapshot_mismatch": (409, "The snapshot is no longer valid for this request. Obtain a fresh manifest.", False),
    "snapshot_expired": (410, "The snapshot expired. Obtain a fresh manifest.", False),
    "rate_limited": (429, "The Planning API request limit was reached.", True),
    "internal_error": (500, "The Planning API could not complete the request.", False),
    "service_unavailable": (503, "The Planning API is temporarily unavailable.", True),
}


def fail(code, *, message=None, retry_after=None):
    status, default, retryable = ERRORS[code]
    response = jsonify(error={"code": code, "message": message or default, "retryable": retryable})
    response.status_code = status
    if retry_after is not None:
        response.headers["Retry-After"] = str(retry_after)
    if status == 401:
        response.headers["WWW-Authenticate"] = 'Bearer realm="PAC Planning API"'
    return response


def parse_dates(args):
    start, end = (args.get(name, "") for name in ("from", "to"))
    if not all(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) for value in (start, end)):
        raise ValueError
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if not 1 <= (last - first).days <= 90:
        raise ValueError
    return start, end


def query(capability, manifest):
    if (request.method != "GET" or request.content_length or "Transfer-Encoding" in request.headers
            or len(request.query_string) > MAX_QUERY_BYTES):
        raise ValueError
    args = request.args
    allowed = set() if manifest else {"snapshot_id", "cursor", "limit"}
    if capability["supports_date_filter"]:
        allowed.update(("from", "to"))
    if set(args) - allowed or any(len(values) != 1 for _, values in args.lists()):
        raise ValueError
    if manifest:
        return None, DEFAULT_LIMIT, "", None
    snapshot_id, limit = args.get("snapshot_id", ""), args.get("limit", str(DEFAULT_LIMIT))
    if not snapshot_id or len(snapshot_id) > 128 or not re.fullmatch(r"[1-9][0-9]{0,2}", limit) or int(limit) > MAX_LIMIT:
        raise ValueError
    dates = parse_dates(args) if capability["supports_date_filter"] else None
    return snapshot_id, int(limit), args.get("cursor"), dates


class API:
    def __init__(self, app, database, context):
        self.app, self.database, self.context = app, database, context
        self.catalogue = contract_catalogue()
        self.store = Cache()
        self.limits = RequestLimits()
        self.requests = BoundedSemaphore(4)
        self.signing = secrets.token_bytes(32)

    def sign(self, *values):
        signature = hmac.digest(self.signing, encoded(values), "sha256")[:16]
        return urlsafe_b64encode(signature).decode().rstrip("=")

    def identity(self, con, now):
        key = keys.authenticate(con, request.headers.get("Authorization", ""), now)
        if key is None:
            return None, None
        config = con.execute("SELECT installation_id,enabled,generation FROM planning_api_config WHERE id=1").fetchone()
        return key, config

    @staticmethod
    def owner(key, config):
        return key["id"], key["version"], config["generation"], config["installation_id"]

    def capture(self, database, principal, config):
        if not self.store.slots.acquire(blocking=False):
            raise CacheFull
        try:
            now = int(time.time())
            expires = now + SNAPSHOT_TTL
            nonce = secrets.token_urlsafe(18)
            snapshot_id = f"{nonce}.{expires}.{self.sign('snapshot', nonce, expires)}"
            scopes = set(json.loads(principal["scopes"]))
            context = self.context
            today = datetime.fromtimestamp(now, timezone.utc).date()
            history_start = today - timedelta(days=HISTORY_DAYS - 1)
            history_end = today + timedelta(days=1)
            oldest = datetime.combine(history_start, midnight.min, timezone.utc).timestamp()

            def collect(con, check):
                current, state = self.identity(con, now)
                if current is None or state is None or self.owner(current, state) != self.owner(principal, config):
                    raise ChangedSource
                source = Source(con, context, now, (oldest, now), state["installation_id"])
                warnings, capabilities = {}, []
                for url, spec in self.catalogue.items():
                    if url == "/manifest":
                        continue
                    dataset, scope = spec["dataset"], spec["scope"]
                    capability = {"dataset": dataset, "path": url, "schema_version": 1,
                                  "scope": scope, "status": "available", "record_count": None, "reason": None,
                                  "supports_date_filter": spec["supports_date_filter"]}
                    capabilities.append(capability)
                    if scope not in scopes:
                        capability.update(status="unauthorized", reason="The credential lacks the dataset scope.")
                    elif dataset == "airspace" and not source.settings["conflict_zones_enabled"]:
                        capability.update(status="unavailable", reason="PAC airspace policy is disabled.")

                def project():
                    # Finish the network before spending its remaining capture budget on history.
                    for capability in sorted(capabilities, key=lambda item: item["dataset"] in HISTORY_DATASETS):
                        if capability["status"] != "available":
                            continue
                        dataset = capability["dataset"]
                        projection = Projection(source)
                        if dataset == "cargo-aggregates":
                            records = projection.cargo(planning_history.cargo(con, oldest, now, daily=True))
                        elif dataset == "operations-aggregates":
                            records = projection.operations(planning_history.operations(con, oldest, now, daily=True),
                                                            include_finance="planning:economics" in scopes)
                        else:
                            records = getattr(projection, dataset.replace(".", "_").replace("-", "_"))()
                        yield dataset, records
                        warnings[dataset] = tuple(projection.warnings.values())

                rows, revision, size = materialize(project(), check, [CONTRACT_VERSION, state["installation_id"], sorted(scopes)],
                                                   optional_history=HISTORY_DATASETS)
                for item in capabilities:
                    if item["status"] != "available":
                        continue
                    if item["dataset"] not in rows:
                        item.update(status="unavailable", reason="Historical data exceeded the planning snapshot limit.")
                    elif not item["supports_date_filter"]:
                        item["record_count"] = len(rows[item["dataset"]].records)
                meta = {"platform": source.application_version, "capabilities": capabilities, "warnings": warnings,
                        "history_start": history_start.isoformat(), "history_end": history_end.isoformat()}
                return Snapshot(snapshot_id, self.owner(principal, config), now, expires, revision, rows, meta, size)

            snap = read_transaction(database, (context["SETTINGS_PATH"], context["FLEET_CUSTOM_PATH"]), collect)
            with closing(connect(database, readonly=True)) as con, con:
                con.execute("BEGIN")
                current, state = self.identity(con, time.time())
                if not current or not state or self.owner(current, state) != snap.owner:
                    raise ChangedSource
            self.store.add(snap, time.time())
            if any(item["dataset"] in HISTORY_DATASETS and item["status"] == "unavailable"
                   for item in snap.metadata["capabilities"]):
                self.limits.count("history_limited")
            return snap
        finally:
            self.store.slots.release()

    def snapshot(self, token, owner, now):
        match = SNAPSHOT_FORMAT.fullmatch(token)
        if not match:
            return None, "snapshot_mismatch"
        expiry = int(match["expiry"])
        if not hmac.compare_digest(match["tag"], self.sign("snapshot", match["nonce"], expiry)):
            return None, "snapshot_mismatch"
        if now >= expiry:
            return None, "snapshot_expired"
        snapshot = self.store.get(token, now)
        if not snapshot:
            return None, "snapshot_mismatch"
        if snapshot.owner[0] != owner[0]:
            return None, "insufficient_scope"
        return (snapshot, None) if snapshot.owner == owner else (None, "snapshot_mismatch")

    @staticmethod
    def envelope(snap):
        return {"api_version": "1", "snapshot_id": snap.id, "source_revision": snap.revision, "generated_at": keys.iso(snap.created_at)}

    def manifest(self, snap):
        return jsonify(**self.envelope(snap), contract_version=CONTRACT_VERSION,
                       platform_version=snap.metadata["platform"], installation_id=snap.owner[3], organization_id=snap.owner[3],
                       expires_at=keys.iso(snap.expires_at), capabilities=snap.metadata["capabilities"])

    def page(self, snap, dataset, limit, cursor, dates):
        frozen = snap.datasets.get(dataset)
        if frozen is None:
            return fail("dataset_unavailable")

        def cursor_tag(offset):
            return self.sign("cursor", snap.id, dataset, limit, dates, offset)

        offset = 0
        if cursor is not None:
            match = CURSOR_FORMAT.fullmatch(cursor)
            if not match or not hmac.compare_digest(match["tag"], cursor_tag(int(match["offset"]))):
                return fail("invalid_cursor")
            offset = int(match["offset"])

        warnings = list(snap.metadata["warnings"][dataset])
        records = frozen.records
        if dates:
            first, last = dates
            records = tuple(row for row, day in zip(records, frozen.days) if day and first <= day < last)
            if first < snap.metadata["history_start"] or last > snap.metadata["history_end"]:
                warnings.append({"code": "outside_captured_history",
                                 "message": "Only observations within the captured history are available."})

        chosen, size = [], 0
        for item in records[offset:offset + limit]:
            if size + len(item) + 1 > MAX_PAGE_BYTES - 8192:
                break
            chosen.append(item)
            size += len(item) + 1
        next_offset = offset + len(chosen)
        more = next_offset < len(records)
        next_cursor = f"{next_offset}.{cursor_tag(next_offset)}" if more else None
        metadata = {**self.envelope(snap), "dataset": dataset, "schema_version": 1,
                    "completeness": "partial" if warnings else "complete", "warnings": warnings,
                    "pagination": {"has_more": more, "next_cursor": next_cursor}}
        # Records have already been explicitly projected and serialized once.
        return Response(encoded(metadata)[:-1] + b',"records":[' + b",".join(chosen) + b"]}", mimetype="application/json")

    def dispatch(self, path):
        now, address = time.time(), client_ip()
        if not transport_allowed(self.app):
            if not request.headers.get("Authorization"):
                return fail("invalid_token")
            return fail("insufficient_scope", message="Use HTTPS for the Planning API.")
        if retry := self.limits.allow("service", "", 600, now):
            return fail("rate_limited", retry_after=retry)
        if retry := self.limits.blocked("failed", address, 20, now):
            return fail("rate_limited", retry_after=retry)
        if not self.requests.acquire(blocking=False):
            return fail("service_unavailable", retry_after=1)
        try:
            return self.read(path, now, address)
        except CacheFull:
            self.limits.count("snapshot_capacity")
            return fail("service_unavailable", retry_after=2)
        except CaptureLimit:
            self.limits.count("snapshot_limited")
            return fail("service_unavailable", retry_after=2)
        except (sqlite3.OperationalError, OSError):
            self.limits.count("snapshot_read_failed")
            return fail("service_unavailable", retry_after=2)
        except ChangedSource:
            return fail("snapshot_mismatch")
        except Exception:
            # No exception strings, query parameters, paths or credentials in client errors or application logs.
            self.app.logger.error("Planning API could not complete a projection.")
            return fail("internal_error")
        finally:
            self.requests.release()

    def read(self, path, now, address):
        database = self.database()
        with closing(connect(database, readonly=True)) as con, con:
            con.execute("BEGIN")
            credential, config = self.identity(con, now)
        if not credential:
            self.limits.count("denied")
            if retry := self.limits.allow("failed", address, 20, now):
                return fail("rate_limited", retry_after=retry)
            return fail("invalid_token")
        if retry := self.limits.allow("key", credential["id"], 240, now):
            return fail("rate_limited", retry_after=retry)
        capability = self.catalogue.get(path)
        if not capability:
            return fail("dataset_unavailable")
        if capability["scope"] not in json.loads(credential["scopes"]):
            self.limits.count("denied")
            return fail("insufficient_scope")
        if not config["enabled"]:
            return fail("service_unavailable", message="The Planning API is disabled.")
        is_manifest = path == "/manifest"
        try:
            snapshot_id, limit, cursor, dates = query(capability, is_manifest)
        except ValueError:
            return fail("invalid_request")
        if is_manifest:
            if retry := self.limits.allow("manifest", credential["id"], 6, now):
                return fail("rate_limited", retry_after=retry)
            response = self.manifest(self.capture(database, credential, config))
        else:
            snapshot, error = self.snapshot(snapshot_id, self.owner(credential, config), now)
            if error:
                if error == "insufficient_scope":
                    self.limits.count("denied")
                return fail(error)
            response = self.page(snapshot, capability["dataset"], limit, cursor, dates)
        if response.status_code == 200:
            self.limits.count("authorized")
            keys.touch(database, credential, address, now)
        return response


def register(app, database, context):
    service = API(app, database, context)
    bp = Blueprint("planning_api", __name__, url_prefix=BASE)

    @bp.after_request
    def private(response):
        response.headers["Cache-Control"] = "no-store"
        return response

    @bp.route("", defaults={"suffix": ""}, methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"], strict_slashes=False)
    @bp.route("/<path:suffix>", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    def read(suffix):
        return service.dispatch("/" + suffix)

    app.register_blueprint(bp)
    catalogue = [dict(item, path=BASE + url) for url, item in service.catalogue.items()]
    keys.register(app, database, catalogue, service.limits.summary, lambda: transport_allowed(app), BASE,
                  contract_path=CONTRACT_FILE, version=CONTRACT_VERSION, invalidate=service.store.discard_owner)
    return service
