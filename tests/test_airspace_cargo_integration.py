"""Exercise the shared airspace and commercial-policy boundaries."""
from contextlib import closing
from datetime import datetime, timezone
from unittest.mock import Mock

import pytest


@pytest.mark.parametrize("revised", (False, True))
def test_release_uses_departure_for_navigation_and_fitted_arrival_for_cargo(monkeypatch, revised):
    import cargo_network
    import cargo_orders
    import cargo_supply
    import otto

    now = 1000
    departure = 2800
    mission = {"origin": {"icao": "KCVG"}, "destination": {"icao": "KLAX"}}
    context = {"settings": lambda: {cargo_orders.SETTING: True, "conflict_zones_enabled": True,
                                    cargo_supply.ALLOCATION_SETTING: revised, cargo_network.DISPATCH_SETTING: revised}}
    body = {"registration": "N732PC", "planning_method": "preferred"}
    frame = {"type": "B738F"}
    route = {"points": [[39, -84], [34, -118]]}
    monkeypatch.setattr(otto, "source", lambda *args: ("soc", "test", mission, departure, departure + 7200, "PAC1001"))
    monkeypatch.setattr(otto, "scheduled_cargo_offer", lambda *args: (mission, True))
    monkeypatch.setattr(otto, "aircraft", lambda *args: frame)
    navigation = Mock(return_value=route)
    flight_plan = Mock(return_value=(None, None, None, 175, 44000, None, None))
    allocate = Mock(return_value=([], []))
    monkeypatch.setattr(otto, "navigation", navigation)
    monkeypatch.setattr(otto, "flight_plan", flight_plan)
    monkeypatch.setattr(otto, "allocate_cargo", allocate)

    release = otto.release_inputs(None, body, context, now)
    assert release.schedule["out"] == departure
    navigation.assert_called_once_with(None, frame, mission, body, context, at=departure)
    assert flight_plan.call_args.kwargs["nav"] is route
    assert allocate.call_args.kwargs["arrival_at"] == departure + 175 * 60
    assert allocate.call_args.args[4] == 44000

    blocked = {"level": "restricted", "text": "Synthetic active crossing"}
    navigation.side_effect = otto.otto_planning.AirspaceError(blocked)
    allocate.reset_mock()
    with pytest.raises(otto.otto_planning.AirspaceError, match="Synthetic"):
        otto.release_inputs(None, body, context, now)
    allocate.assert_not_called()


def test_active_technical_stop_restriction_prunes_stocking_variant(monkeypatch):
    import airspace_policy
    import app
    import cargo_orders
    import cargo_supply
    import schedule_rotations

    at = datetime(2026, 12, 28, 10, tzinfo=timezone.utc).timestamp()
    day = "2026-12-28"
    original_settings = app.settings()
    modes = {cargo_orders.SETTING: True, "conflict_zones_enabled": True,
             cargo_supply.ALLOCATION_SETTING: False, app.cargo_network.DISPATCH_SETTING: False}
    monkeypatch.setattr(app, "settings", lambda *, strict=False: original_settings | modes)
    monkeypatch.setattr(app.dated, "mode", lambda con: {"mode": "soc"})
    monkeypatch.setattr(app.schedule_basic, "connectivity", lambda *args, **kwargs: [])

    def span(key, gateway):
        airports = ["VHHH", gateway, "KCVG"]
        rows = [dict(id=f"{key}-{i}", service=f"{key}-{i}", leg=1, rev=1, service_day=day, dep=at + 7200,
                     origin=start, destination=end, route=None, block=120, ground=60, turn=60, customer_ref=None)
                for i, (start, end) in enumerate(zip(airports, airports[1:]))]
        return rows, dict(id=key, published=True, aircraft=["B77F"], mode="advanced",
                          service_day=day, instance_status=None, allocation=None, sectors=rows)

    spans = [span("a", "PANC"), span("b", "KLAX")]
    monkeypatch.setattr(schedule_rotations, "opportunities", lambda *args, **kwargs: [plan for _, plan in spans])
    monkeypatch.setattr(schedule_rotations, "commercial_spans", lambda plan: [plan["sectors"]])
    with closing(app.db()) as con, con:
        airspace_policy.append(con, dict(id="stocking-fixture", name="Stocking fixture", effective=at,
                                         expires=at + 600, level="restricted", pct=0, airports=["PANC"], prefixes=[]),
                               "published", "test", "publish")

        def variants(when):
            lane, = app.commercial_connectivity(con, when)
            return {item["id"] for item in lane["rotation_opportunities"]}

        assert variants(at - 1) == {"a", "b"}
        assert variants(at) == {"b"}
        assert variants(at + 600) == {"a", "b"}
        modes[cargo_supply.ALLOCATION_SETTING] = modes[app.cargo_network.DISPATCH_SETTING] = True
        assert variants(at) == {"b"}


def test_ofp_review_checks_arrival_window_with_both_commercial_flags_off(monkeypatch):
    from types import SimpleNamespace

    import airspace_policy
    import app
    import otto

    now = datetime(2026, 12, 28, 10, tzinfo=timezone.utc).timestamp()
    departure = now + 3600
    mission = {"id": "timed-fixture", "origin": app.AIRPORTS["KCVG"], "destination": app.AIRPORTS["KLAX"]}
    release = SimpleNamespace(mission=mission, schedule={"out": departure, "in_at": departure + 3600})
    plan = {"points": [], "block_seconds": 3600}
    rules = app.settings() | {"conflict_zones_enabled": True, "unified_persistent_cargo": True}
    monkeypatch.setattr(app, "settings", lambda *, strict=False: rules)
    assert not app.cargo_supply.allocation_enabled(rules) and not app.cargo_network.dispatch_enabled(rules)
    with closing(app.db()) as con, con:
        airspace_policy.append(con, dict(id="ofp-fixture", name="Timed OFP arrival fixture", effective=departure + 3300,
                                         expires=departure + 3900, level="restricted", pct=0, airports=["KLAX"],
                                         prefixes=[]), "published", "test", "publish")
        with pytest.raises(otto.otto_planning.AirspaceError) as held:
            otto.assess_plan(vars(app), release, plan, "test", now=now, con=con)
        assert held.value.assessment["restricted_airport"]
        assert otto.assess_plan(vars(app), release, dict(plan, block_seconds=1800), "test", now=now, con=con) == (None, None)
