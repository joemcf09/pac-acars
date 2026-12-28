"""Check shared organic opportunity using the actual PAC demand portfolio."""
from collections import Counter
from datetime import date, datetime, timezone

import cargo_management
import cargo_markets
import cargo_orders
import cargo_supply
from tools import cargo_demand_study as study


def test_organic_pool_and_incremental_evidence():
    import app

    day = date(2026, 11, 10)
    now = datetime.combine(day, datetime.min.time(), timezone.utc).timestamp()
    config, _ = cargo_management.inherited(app.DEFAULT_SETTINGS, cargo_orders.policy(app.DEFAULT_SETTINGS))
    model = cargo_markets.DemandModel(config["participation"], day)
    routes = list(app.ROUTES.values())
    original = cargo_supply.network(routes)
    lane = ("VHHH", "PANC", None)
    first = original.edges["VHHH"]["PANC", None]
    duplicate = dict(first, id="PAC-EXPERIMENTAL", customer_ref="EXPERIMENT")
    parallel = cargo_supply.network([*routes, duplicate])

    def rates(graph, experiment, evidence=None, controls=config):
        candidates = study.alternative_choices(cargo_supply.tender_choices, experiment, 1, frozenset(), Counter())
        choices = candidates(graph, model, "VHHH", {}, {}, now, app.FLEET, evidence or {}, {}, controls,
                             cargo_orders.HUBS)
        assert len({row[0].final for row in choices}) == len(choices)
        return {market.final: pound_rate for market, _, _, pound_rate in choices}

    organic = rates(original, "D")
    assert 0 < organic["PANC"] < 35000
    assert sum(organic.values()) <= 35000
    assert rates(parallel, "D") == organic
    assert rates(original, "E") == organic
    published = {lane: 3/7}
    assert rates(original, "D", published) == organic
    with_service = rates(original, "E", published)
    assert organic["PANC"] < with_service["PANC"] <= 2*organic["PANC"]
    suppressed = cargo_management.proposed(config, {"overrides":{"PANC":{"dest_pct":0}}}, app.AIRPORTS)
    assert "PANC" not in rates(original, "D", controls=suppressed)
