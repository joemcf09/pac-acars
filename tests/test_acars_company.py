"""The desktop company outbox survives offline retries without starting a recorder."""

from copy import deepcopy
from uuid import uuid4

import pytest

from acars_client import client


@pytest.fixture
def app(monkeypatch, tmp_path):
    config = {"server": "https://pac.test", "pilot": {"id": "PAC0002"}, "token": "fixture"}
    monkeypatch.setattr(client, "load_config", lambda: deepcopy(config))
    monkeypatch.setattr(client, "COMPANY_OUTBOX_PATH", tmp_path / "company-outbox.json")
    monkeypatch.setattr(client, "company_results", {})
    monkeypatch.setattr(client, "company_received", set())
    monkeypatch.setattr(client, "state", {"hello": {"company_aoc": True, "pilot": {"id": "PAC0002"},
                                                   "booking": {"requested_at": 8000}}, "rec": None})
    return client.ui.test_client(), config


def test_offline_message_retries_exact_payload_for_the_original_booking(app, monkeypatch):
    pilot, config = app
    message = {"type": "dispatch", "text": "Need a revision", "booking_at": 8000, "request_id": uuid4().hex}
    assert pilot.post("/api/company", json=message).status_code == 202
    assert pilot.post("/api/company", json=message).status_code == 202
    assert pilot.post("/api/company", json={**message, "text": "Changed"}).status_code == 409
    assert client.state["rec"] is None and len(client.company_outbox()) == 1

    sent = []

    def offline(method, path, body, **options):
        sent.append((method, path, body, options["account"]))
        raise client.ServerError("Offline")

    monkeypatch.setattr(client, "server", offline)
    client.sync_company_outbox()
    assert len(client.company_outbox()) == 1

    config["pilot"]["id"] = "PAC0003"
    client.state["hello"]["pilot"]["id"] = "PAC0003"
    client.sync_company_outbox()
    assert len(sent) == 1
    config["pilot"]["id"] = "PAC0002"
    client.state["hello"]["pilot"]["id"] = "PAC0002"

    def online(method, path, body, **options):
        sent.append((method, path, body, options["account"]))
        return {"status": "review"}

    monkeypatch.setattr(client, "server", online)
    client.sync_company_outbox()
    assert sent[0] == sent[1]
    assert sent[0][2]["request_id"] == message["request_id"]
    assert client.company_outbox() == []
    assert client.company_status() == {"queued": 0, "last": "Sent to OCC for review"}


def test_read_and_receipt_are_retryable_and_closed_bookings_are_not_retargeted(app, monkeypatch):
    pilot, _ = app
    ref = uuid4().hex
    booking = client.state["hello"]["booking"]
    booking["uplinks"] = [{"kind": "company", "id": ref, "text": "Call OCC"}]
    monkeypatch.setattr(client, "printer_mark_read", lambda ids: None)
    receipts = []

    def relay(method, path, body, **options):
        receipts.append(body)
        if body["booking_at"] != booking["requested_at"]:
            raise client.ServerError("That booking is no longer current.", 409)
        return {"ids": body["ids"]}

    monkeypatch.setattr(client, "server", relay)
    assert pilot.post("/api/printer/received", json={"ids": [ref]}).status_code == 200
    client.company_received.clear()  # the next process still has the offline receipt
    assert client.pending_company_receipts() == {ref}
    assert client.printer_items()[0]["receipt_queued"]
    client.sync_company_outbox()
    assert client.pending_company_receipts() == {ref}  # before refreshed website data arrives
    client.sync_company_outbox()
    assert pilot.post("/api/printer/read", json={"ids": [ref]}).status_code == 200
    client.sync_company_outbox()
    assert [body["event"] for body in receipts] == ["received", "read"]
    assert all(body["ids"] == [ref] and body["booking_at"] == 8000 for body in receipts)

    request_id = uuid4().hex
    assert pilot.post("/api/company", json={"type": "text", "text": "Old booking", "booking_at": 8000,
                                           "request_id": request_id}).status_code == 202
    booking.update(requested_at=9000, uplinks=[])
    client.sync_company_outbox()
    assert receipts[-1]["request_id"] == request_id and receipts[-1]["booking_at"] == 8000
    assert client.company_outbox() == []
    assert "no longer current" in client.company_status()["error"]
