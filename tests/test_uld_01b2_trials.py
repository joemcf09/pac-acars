"""An allocation prefix must reproduce full authoritative packing and rollback."""

from contextlib import closing
from copy import deepcopy
import gzip
import json
from pathlib import Path
import random
from unittest.mock import patch

import pytest

import uld_load
from tools.uld_packing_comparison import FLEET, awb_item
from tools.verify_electronics_uld import NOW, flight
from tools.verify_uld_trials import frozen


@pytest.mark.parametrize("aircraft", sorted(FLEET))
@pytest.mark.parametrize("seed", [113, 279])
def test_incremental_trials_equal_full_builds(aircraft, seed, tmp_path, monkeypatch):
    import app

    monkeypatch.setattr(app, "DB_PATH", tmp_path / "differential.sqlite")
    rng = random.Random(seed)
    mission = flight(app, "PAC7001")["mission"]
    room = FLEET[aircraft]["max_payload_lbs"] * 3 // 4
    items = []
    for index in range(30):
        weights = [rng.randrange(90, 5000) + .125 for _ in range(rng.randrange(1, 4))]
        destination = rng.choice(("PANC", "PANC", "KCVG", "KJFK"))
        codes = rng.choice((("GEN",), ("GEN",), ("ECC",), ("PIL",), ("VAL",), ("DGR",)))
        cube = round(sum(weights) / rng.randrange(160, 460), 6)
        item = awb_item(index, weights, cube, origin="VHHH", destination=destination, shc=codes)
        item.update(customer_deadline=NOW + rng.randrange(1, 8) * 3600, claimed_by_me=False)
        item["data"]["organic_export_path"] = ["PANC"] if destination == "PANC" else ["PANC", destination]
        if index == 7:
            item["data"]["unit_details"][0]["verified_piece_dimensions_cm"] = [[170, 97, 70]]
        if index == 14:
            item["data"]["unit_details"][0].update(dg="RCM", dg_entry={"un": "UN2794", "imp": "RCM", "cls": "8"})
        if index == 21:
            # Missing stock members mean there is no intact transfer in this
            # trial. The presence of an inbound grouping still uses full packing.
            item["commercial_uld"] = {"arrival": "unmatched", "expected": ["another-awb"], "units": []}
        items.append(item)
    original = deepcopy(items)
    authoritatively_build = app.build_dispatch_with_transfers

    def run(con, incremental, initial):
        attempts = []

        def record(booking, selected, **kwargs):
            try:
                sheet = authoritatively_build(booking, selected, **kwargs)
            except ValueError as error:
                attempts.append((str(error), getattr(error, "reason", None)))
                raise
            attempts.append(deepcopy(sheet))
            return sheet

        def validate(sheet):
            if any(s.get("shipment_id") == items[11]["id"] for s in sheet["shipments"]):
                raise ValueError("Controlled rejection after successful packing")

        with patch.object(app, "build_dispatch_with_transfers", side_effect=record):
            if incremental:
                result = app.automatic_cargo(con, mission, aircraft, room=room, initial=initial, now=NOW,
                                             eligible=items, check_manifest=validate)
            else:
                with patch.object(uld_load, "AllocationTrials", return_value=None):
                    result = app.automatic_cargo(con, mission, aircraft, room=room, initial=initial, now=NOW,
                                                 eligible=items, check_manifest=validate)
        return [i["id"] for i in result], attempts

    with closing(app.db()) as con:
        assert run(con, True, ()) == run(con, False, ())
        # Exercise an already reviewed manual pick, then deselect it and refill.
        assert run(con, True, items[:1]) == run(con, False, items[:1])
        with pytest.raises(RuntimeError, match="interrupted"):
            def interrupt(_):
                raise RuntimeError("interrupted")
            app.automatic_cargo(con, mission, aircraft, room=room, now=NOW, eligible=items, check_manifest=interrupt)
        assert run(con, True, ()) == run(con, False, ())
    assert original == items


def test_frozen_corrected_cargo_releases(tmp_path, monkeypatch):
    import app

    monkeypatch.setattr(app, "DB_PATH", tmp_path / "frozen-trials.sqlite")
    evidence = (Path(__file__).resolve().parents[1] / "docs/uld-01b2/evidence/packing-addendum"
                / "corrected-functional.json.gz")
    with gzip.open(evidence, "rt") as stream:
        oracle = json.load(stream)
    with closing(app.db()) as con, con:
        result = frozen(app, con)
    # JSON normalizes tuple keys in projected charge data and float spelling.
    normalized = json.loads(json.dumps(result, sort_keys=True))
    # ULD-01B.4 adds a display-only per-position reason list. These frozen
    # fixtures had no physical-capacity exclusion; require the new list to
    # be empty while retaining the original exhaustive equality assertion.
    for report in normalized.values():
        for section in ("final", "automatic"):
            load = report[section]
            for position in load["loads"]["positions"].values():
                assert position.pop("capacity_reasons") == []
            # ULD-01C adds a more specific display reason without changing the
            # underlying restriction. Check the published reason before restoring
            # the older wording for the exhaustive comparison.
            for position in load["positions"]:
                if detail := position.pop("consolidation_detail", None):
                    reason = position["consolidation_restriction"]
                    assert reason in ("unverified_handling", "special_handling")
                    display = load["loads"]["positions"][position["pos"]]
                    assert not display["eligible"] and display["restriction"] == detail
                    display["restriction"] = uld_load.RESTRICTIONS[reason]
    assert normalized == oracle
