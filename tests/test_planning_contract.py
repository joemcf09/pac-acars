"""Provider conformance against the exact shared PAC/APS OpenAPI document."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import time
from unittest.mock import patch

from jsonschema import Draft202012Validator
from openapi_spec_validator import validate

from test_planning_credentials import ADMIN, PASSWORD
from test_planning_sources import operational_state, seed_history

CONTRACT = Path(__file__).resolve().parents[1] / "contracts" / "pac-planning" / "v1" / "openapi.json"
PIN = "8480f77b4690b08e73c6fc700084b9c5736b3d0dc4245efdd1aa8b5e05ba4662"
BASE = "/api/planning/v1"


def assert_schema(document, schema, value):
    root = {"$schema": "https://json-schema.org/draft/2020-12/schema", "components": document["components"], **schema}
    Draft202012Validator(root, format_checker=Draft202012Validator.FORMAT_CHECKER).validate(value)


def response_schema(document, path, code):
    return document["paths"][path]["get"]["responses"][str(code)]["content"]["application/json"]["schema"]


def test_shared_file_and_examples():
    data = CONTRACT.read_bytes()
    assert sha256(data).hexdigest() == PIN
    document = json.loads(data)
    assert (document["openapi"], document["info"]["version"]) == ("3.1.0", "1.0.0")
    validate(document)
    checked = 0
    for operation in document["paths"].values():
        for definition in operation["get"]["responses"].values():
            content = definition["content"]["application/json"]
            if "example" in content:
                assert_schema(document, content["schema"], content["example"])
                checked += 1
            for example in content.get("examples", {}).values():
                assert_schema(document, content["schema"], example["value"])
                checked += 1
    assert checked >= 17
    assert [scenario["id"] for scenario in document["x-conformance-scenarios"]] == [
        f"C{i:02d}" for i in range(1, 15)]


def setup(A, document, monkeypatch):
    import airspace_reference
    import airspace_policy

    monkeypatch.setenv("PAC_PLANNING_ALLOW_LOCAL_HTTP", "1")
    now = time.time()
    admin = A.app.test_client()
    assert admin.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
    assert admin.patch(ADMIN + "/config", json={"enabled": True}).status_code == 200
    A.save_json(A.SETTINGS_PATH, {**A.settings(), "conflict_zones_enabled": True})
    with closing(A.db()) as con, con:
        seed_history(con, now)
        con.execute("UPDATE mx_control SET enabled=1")
        con.execute("UPDATE soc_operating_mode SET mode='soc'")
        for i in range(1, 6):
            con.execute("""INSERT INTO airframes(reg,type,location,status,hours,cycles,last_pilot,note)
                VALUES (?,'B738F','KCVG','Available',200,100,'PRIVATE-PILOT','PRIVATE-NOTE')""", (f"NAPI0{i}",))
        for ident, model in (("fixture-basic", "basic"), ("fixture-advanced", "advanced")):
            body = {"scheduling_model": model, "namespace": "PAC", "name": ident, "group": "Fixture network",
                    "category": "Scheduled", "basis": "utc", "start": "2020-01-01", "end": None,
                    "legs": [{"origin": "KCVG", "destination": "KLAX", "route": "PAC1001", "block": 265,
                              "divisions": ["PAC Feeder"], "types": ["B738F"], "turn": 0, "offset": 0,
                              "departure": "22:00" if model == "advanced" else ""}],
                    "numbers": {"0": 123} if model == "advanced" else {"basic": "0456"}}
            rel = {"eligible": [["B738F"]], "zones": {"KCVG": "America/New_York", "KLAX": "America/Los_Angeles"}}
            con.execute("INSERT INTO soc_service VALUES(?,1,NULL,?,'SYNTHETIC')", (ident, int(now)))
            con.execute("""INSERT INTO soc_revision VALUES
                (?,1,'2020-01-01','','published',?,?,'SYNTHETIC',?,'fixture')""",
                        (ident, json.dumps(body), json.dumps(rel), int(now)))
        terms = {"name": "Fixture rotation", "start": "2020-01-01", "end": "2090-01-01", "weekdays": [0],
                 "aircraft": "B738F", "status": "published", "legs": [
                     {"service": "fixture-basic", "leg": 1, "offset": 0, "turn": 0, "stop": "commercial"},
                     {"service": "fixture-advanced", "leg": 1, "offset": 0, "turn": 35, "stop": "technical"}]}
        con.execute("INSERT INTO soc_rotation VALUES('fixture-rotation',1,?,'SYNTHETIC',?)", (json.dumps(terms), int(now)))
        con.execute("INSERT INTO soc_number_block VALUES(9008,'FIX',700,799,1,'even','','Fixture reserved')")
        library = airspace_reference.library(A.RESOURCE_DATA, A.RESOURCE_DATA, {})
        reference = next(row for row in library.values() if row["kind"] == "country" and row.get("geometry")
                         and len(json.dumps(row["geometry"])) < 8000)
        zone = airspace_policy.validate({"name": "Synthetic policy", "level": "caution", "boundaries": [reference["id"]]},
                                        library, now=now-100)
        airspace_policy.append(con, dict(zone, id="fixture-zone"), "published", "SYNTHETIC", "fixture")
        airspace_policy.append(con, dict(zone, id="fixture-unlicensed", references=[]), "published", "SYNTHETIC", "fixture")

    def issue(scopes):
        result = admin.post(ADMIN, json={"name": "Synthetic contract check", "description": "", "enabled": True,
                                        "scopes": scopes, "expires_at": None})
        assert result.status_code == 201
        return result.json

    scopes = [operation["get"]["x-required-scope"] for operation in document["paths"].values()]
    return admin, issue(sorted(set(scopes))), issue(["planning:manifest"]), issue(["planning:fleet"]), now


def test_live_provider_conformance(monkeypatch, caplog):
    import app as A
    from planning_api import SNAPSHOT_TTL

    document = json.loads(CONTRACT.read_bytes())
    admin, full, manifest_only, fleet_only, now = setup(A, document, monkeypatch)
    client = A.app.test_client()
    forbidden = ("PRIVATE-PILOT", "PRIVATE-NOTE", "synthetic-awb", "TEST SHIPPER", "TEST CONSIGNEE", full["token"])
    day = datetime.fromtimestamp(now, timezone.utc).date()
    start = (day-timedelta(days=1)).isoformat()
    end = (day+timedelta(days=1)).isoformat()

    def read(path, args=None, *, code=200, token=full["token"], **options):
        response = client.get(BASE + path, query_string=args,
                              headers={"Authorization": "Bearer " + token} if token else {}, **options)
        assert response.status_code == code, (path, response.status_code, response.json)
        assert response.headers["Cache-Control"] == "no-store"
        assert all(value not in response.get_data(as_text=True) for value in forbidden)
        value = response.get_json()
        assert_schema(document, response_schema(document, path, code), value)
        return value

    with closing(A.db()) as con:
        before = operational_state(con)

    manifest = read("/manifest")
    common = {"snapshot_id": manifest["snapshot_id"]}
    assert manifest["contract_version"] == "1.0.0"
    assert len(manifest["capabilities"]) == 16 and all(item["status"] == "available" for item in manifest["capabilities"])
    pages = {}
    for cap in manifest["capabilities"]:
        args = {**common, "limit": 500}
        if cap["supports_date_filter"]:
            args.update({"from": start, "to": end})
        result = read(cap["path"], args)
        assert all(result[key] == manifest[key] for key in ("api_version", "snapshot_id", "source_revision", "generated_at"))
        assert result["dataset"] == cap["dataset"]
        assert result["records"] == sorted(result["records"], key=lambda item: item["source_id"])
        records = result["records"]
        while result["pagination"]["has_more"]:
            result = read(cap["path"], {**args, "cursor": result["pagination"]["next_cursor"]})
            records.extend(result["records"])
        assert records == sorted(records, key=lambda item: item["source_id"])
        assert len(records) == len({row["source_id"] for row in records})
        pages[cap["dataset"]] = records
    assert pages["organization"][0]["source_id"] == manifest["organization_id"]
    assert any(row["role"] == "primary_hub" for row in pages["stations"])
    assert any(row["registration"] == "NAPI01" for row in pages["fleet.airframes"])
    assert any(row["airframe_id"] in {frame["source_id"] for frame in pages["fleet.airframes"]} for row in pages["maintenance"])
    basic = next(row for row in pages["schedules"] if row["source_id"] == "fixture-basic")
    advanced = next(row for row in pages["schedules"] if row["source_id"] == "fixture-advanced:weekday:1")
    assert basic["flight_number"] == "0456" and basic["sectors"][0]["departure_clock"] is None
    assert advanced["sectors"][0]["arrival_clock"] == "02:25:00" and advanced["sectors"][0]["arrival_day_offset"] == 1
    assert {row["service_id"] for row in pages["rotations"][0]["activities"]} >= {basic["source_id"], advanced["source_id"]}
    route = next(row for row in pages["routes"] if row["source_id"] == basic["sectors"][0]["route_id"])
    assert (route["origin_airport_id"], route["destination_airport_id"]) == ("KCVG", "KLAX")
    assert any(row["reserved_ranges"] == [{"first": 700, "last": 799}] for row in pages["flight-number-policy"])
    assert any(row["source_id"] == "fixture-zone" and row["redistribution_permitted"]
               and row["geometry"]["type"] in ("Polygon", "MultiPolygon") for row in pages["airspace"])
    assert all(row["source_id"] != "fixture-unlicensed" for row in pages["airspace"])
    airspace = read("/airspace", common)
    assert airspace["completeness"] == "partial" and airspace["warnings"]
    assert any(row["value"] == 1 for row in pages["cargo-aggregates"] if row["measure"] == "unique_shipments_delivered")
    daily = [row for row in pages["operations-aggregates"] if row["origin_airport_id"] == "KCVG"]
    for combined in (row for row in daily if row["population"] == "combined"):
        assert combined["flight_count"] == sum(
            row["flight_count"] for row in daily if row["population"] in {"human", "otto"}
            and row["period_start"] == combined["period_start"]
            and row["destination_airport_id"] == combined["destination_airport_id"])
    assert daily

    # Cursor integrity, complete traversal, same snapshot across live source edits.
    args = {**common, "limit": 2}
    page = read("/fleet/airframes", args)
    cursor = page["pagination"]["next_cursor"]
    assert cursor and read("/fleet/airframes", {**args, "limit": 3, "cursor": cursor}, code=400)["error"]["code"] == "invalid_cursor"
    assert read("/fleet/types", {**args, "cursor": cursor}, code=400)["error"]["code"] == "invalid_cursor"
    records = page["records"]
    while cursor:
        page = read("/fleet/airframes", {**args, "cursor": cursor})
        records.extend(page["records"])
        cursor = page["pagination"]["next_cursor"]
    assert records == pages["fleet.airframes"] and len(records) == len({item["source_id"] for item in records})
    with closing(A.db()) as con:
        assert before == operational_state(con)

    old = next(row for row in records if row["registration"] == "NAPI01")
    with closing(A.db()) as con, con:
        con.execute("UPDATE airframes SET reg='NAPI99' WHERE reg='NAPI01'")
    assert old in read("/fleet/airframes", common)["records"]
    fresh = read("/manifest")
    assert fresh["source_revision"] != manifest["source_revision"]
    replacement = next(row for row in read("/fleet/airframes", {"snapshot_id": fresh["snapshot_id"]})["records"]
                       if row["registration"] == "NAPI99")
    assert replacement["source_id"] == old["source_id"]

    assert read("/manifest", code=401, token=None)["error"]["code"] == "invalid_token"
    assert read("/manifest", code=403, token=fleet_only["token"])["error"]["code"] == "insufficient_scope"
    limited = read("/manifest", token=manifest_only["token"])
    assert all(row["status"] == "unauthorized" and row["record_count"] is None for row in limited["capabilities"])
    read("/fleet/airframes", {"snapshot_id": limited["snapshot_id"]}, code=403, token=manifest_only["token"])
    read("/fleet/airframes", common, code=403, token=fleet_only["token"])
    read("/cargo-aggregates", common, code=400)
    read("/cargo-aggregates", {**common, "from": "2025-01-01", "to": "2025-05-01"}, code=400)
    read("/cargo-aggregates", {**common, "from": end, "to": start}, code=400)
    read("/schedules", {**common, "limit": 501}, code=400)
    read("/schedules", {**common, "filter": "hidden"}, code=400)
    assert read("/schedules", {**common, "snapshot_id": "invalid"}, code=409)["error"]["code"] == "snapshot_mismatch"
    assert read("/manifest", token=full["token"], environ_overrides={"REMOTE_ADDR": "192.0.2.100"}, code=403)
    # Disabled optional capability, an authorized empty result, and bounded-overload responses.
    A.save_json(A.SETTINGS_PATH, {**A.settings(), "conflict_zones_enabled": False})
    conditional = read("/manifest")
    assert next(row for row in conditional["capabilities"] if row["dataset"] == "airspace")["status"] == "unavailable"
    read("/airspace", {"snapshot_id": conditional["snapshot_id"]}, code=404)
    older = (day-timedelta(days=120)).isoformat()
    older_end = (day-timedelta(days=119)).isoformat()
    empty = read("/operations-aggregates", {**common, "from": older, "to": older_end})
    assert empty["records"] == [] and empty["pagination"] == {"next_cursor": None, "has_more": False}
    partial = read("/operations-aggregates", {**common, "from": "2001-01-01", "to": "2001-01-02"})
    assert partial["completeness"] == "partial" and partial["warnings"]
    assert A.planning_api_service.store.slots.acquire(blocking=False)
    try:
        assert read("/manifest", code=503)["error"]["retryable"]
    finally:
        A.planning_api_service.store.slots.release()
    for _ in range(20):
        assert client.get(BASE + "/manifest", environ_overrides={"REMOTE_ADDR": "127.0.0.3"}).status_code == 401
    blocked = client.get(BASE + "/manifest", environ_overrides={"REMOTE_ADDR": "127.0.0.3"})
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) >= 1
    assert_schema(document, response_schema(document, "/manifest", 429), blocked.json)

    with patch("planning_api.time.time", return_value=now + SNAPSHOT_TTL + 2):
        read("/fleet/airframes", common, code=410)
    assert all(token not in caplog.text for token in (full["token"], manifest_only["token"], fleet_only["token"]))
