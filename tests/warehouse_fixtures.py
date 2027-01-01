"""Choose generated warehouse stock for a positive legacy booking fixture."""
import json


def loadable_order(app, client, rows, *, truck=False, weight_margin=1):
    """Check the real envelope because a fleet payload rating alone is insufficient."""
    for row in rows:
        destination = json.loads(row["data"]).get("truck_from") if truck else row["destination"]
        for route in app.ROUTES.values():
            if (route.get("category") != "Scheduled" or route["origin"]["icao"] != row["current_station"]
                    or route["destination"]["icao"] != destination):
                continue
            for aircraft in route["aircraft"]:
                if app.FLEET.get(aircraft, {}).get("max_payload_lbs", 0) < row["gross_weight_lbs"] * weight_margin:
                    continue
                response = client.post("/api/plan/loadsheet", json=dict(
                    mission_id=route["id"], aircraft=aircraft, cargo_transfer_ids=[row["id"]]))
                if response.status_code == 200:
                    assert any(item["awb"] == row["awb"] for item in response.json["shipments"]), response.json
                    return row, route, aircraft, response.json
                capacity = ("too heavy for this aircraft", "no free ULD position", "main deck weight limit",
                            "more than this aircraft can lift", "exceed the planned payload limit")
                assert response.status_code == 409 and any(
                    reason in response.json.get("error", "") for reason in capacity), response.json
    raise AssertionError("No generated warehouse AWB could fit the fixture's scheduled routes.")
