"""Integrated handling, partner custody and booking transaction regressions."""
from contextlib import closing
from copy import deepcopy
import sqlite3

import pytest

import uld_load
from tools.rjaa_uld_comparison import consignment
from tools.uld_packing_comparison import manifest


def native(index, final="KDFW", partner="FA", **changes):
    item = consignment(index, "Precision parts", 500, 1, destination=final, origin="RJAA")
    item.update(current_station="PANC", routing=dict(
        classification="partner", partner=partner, route_compatible=True, unload_station="KORD"))
    item.update(changes)
    return item


def test_future_partner_routes_share_only_authorized_native_stock():
    first = native(1)
    second = native(2, final="KMEM", partner="FAE")
    direct = native(3, final="KORD", routing=dict(classification="direct",
                    route_compatible=True, unload_station="KORD"))
    different = native(4)
    different["routing"]["unload_station"] = "KCVG"
    human = native(5, final="KIND", routing={}, onward_partner="FA")
    for item in (first, second, direct, human):
        assert uld_load.consolidation_status(item)["eligible"]
    frozen = deepcopy([first, second, direct, different, human])
    sheet = manifest([first, second, direct, different, human], code="B744F", destination="KORD")
    allocations = [{line["awb"] for line in position["allocations"]} for position in sheet["positions"]]
    assert {first["awb"], second["awb"], direct["awb"], human["awb"]} in allocations
    assert {different["awb"]} in allocations
    assert [first, second, direct, different, human] == frozen


@pytest.mark.parametrize("case", [
    "external", "acmi", "sealed", "unknown_packaging", "unknown_security",
    "incompatible_route", "awaiting_handoff", "reserved", "held", "dangerous_goods",
])
def test_future_partner_route_does_not_remove_protection(case):
    item = native(6)
    data = item["data"]
    if case == "external":
        item["booking_key"] = "INTERLINE:external"
    elif case == "acmi":
        data["acmi"] = True
    elif case == "sealed":
        data["packaging_state"] = "sealed"
    elif case == "unknown_packaging":
        data.pop("packaging_state")
    elif case == "unknown_security":
        item.pop("security_status")
    elif case == "incompatible_route":
        item["routing"]["route_compatible"] = False
    elif case == "awaiting_handoff":
        item["status"] = "AWAITING_HANDOFF"
    elif case == "reserved":
        item["reserved_booking_key"] = "OTTO:another-flight"
    elif case == "held":
        item["claimed_by_me"] = True
    elif case == "dangerous_goods":
        data["unit_details"][0]["dg_entry"] = {"un": "UN3480", "imp": "RLI"}
    assert not uld_load.consolidation_status(item)["eligible"]


def test_conflicting_electronics_evidence_cannot_unlock_cargo():
    item = native(7)
    item["data"]["electronics_classification"] = {"battery": "review"}
    item["data"]["unit_details"][0]["electronics_classification"] = {"battery": "none"}
    assert "unverified_handling" in uld_load.consolidation_status(item)["reason_codes"]


@pytest.mark.parametrize("block_phase", ["acquisition", "commit"])
def test_booking_writer_rolls_back_contention_and_allows_next_commit(monkeypatch, tmp_path, block_phase):
    import app
    path = tmp_path / "booking-writer.sqlite"
    def connect():
        return sqlite3.connect(path, timeout=.025)
    with closing(connect()) as con, con:
        con.execute("CREATE TABLE claims (id INTEGER PRIMARY KEY)")
    monkeypatch.setattr(app, "db", connect)
    with closing(connect()) as blocker:
        blocker.execute("BEGIN IMMEDIATE" if block_phase == "acquisition" else "BEGIN")
        blocker.execute("SELECT * FROM claims").fetchall()
        with pytest.raises(app.BookingStorageBusy):
            with app.booking_writer() as writer:
                writer.execute("INSERT INTO claims VALUES (1)")
        blocker.rollback()
    with closing(connect()) as con:
        assert not con.execute("SELECT * FROM claims").fetchall()
    with app.booking_writer() as writer:
        writer.execute("INSERT INTO claims VALUES (1)")
    with closing(connect()) as con:
        assert con.execute("SELECT id FROM claims").fetchall() == [(1,)]
    with pytest.raises(sqlite3.OperationalError):
        with app.booking_writer() as writer:
            writer.execute("INSERT INTO nonexistent VALUES (1)")
