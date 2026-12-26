"""Commercial market rates follow real PAC endpoints and remain distinct from lift."""
from datetime import date
from pathlib import Path
import json


def test_commercial_markets_and_rate_controls():
    import cargo_markets
    import cargo_supply
    import warehouses

    data = Path(__file__).resolve().parents[1] / "data"
    routes = json.loads((data / "routes.json").read_text())
    net = cargo_supply.network(routes)
    nov = cargo_markets.DemandModel(cargo_markets.NEUTRAL, date(2026, 11, 12))
    july = cargo_markets.DemandModel(cargo_markets.NEUTRAL, date(2026, 7, 12))

    def market(origin, final, ref=None, *, graph=net):
        (row,) = [m for m in graph.markets(origin) if (m.final, m.customer_ref) == (final, ref)]
        return row

    outbound = market("VHHH", "KCVG")
    reverse = market("KCVG", "VHHH")
    assert outbound.path == ("PANC", "KCVG") and reverse.path == ("PANC", "VHHH")
    assert cargo_supply.score(july, outbound).weight == 2 * cargo_supply.score(july, reverse).weight
    assert cargo_supply.score(nov, outbound).weight > cargo_supply.score(july, outbound).weight
    assert cargo_supply.score(nov, outbound).seasons == ("peak",)
    assert outbound.profile["cargo"] == "Electronics bound for the US"
    assert market("PANC", "KCVG").profile["cargo"] == "Alaska seafood and general freight"
    assert cargo_supply.local_factor("PANC", "KCVG") < cargo_supply.local_factor("PANC", "PABE")
    feeder = market("PANC", "PABE")
    assert feeder.path == ("PABE",) and "resupply" in feeder.profile["cargo"]
    assert cargo_supply.score(july, market("KMIA", "EDDF")).weight > cargo_supply.score(july, feeder).weight
    assert cargo_supply.score(nov, market("SPJC", "KMIA")).seasons == ("berries",)

    no_sa = cargo_markets.DemandModel({**cargo_markets.NEUTRAL, "SA": 0}, nov.day)
    assert cargo_supply.score(no_sa, market("SPJC", "KMIA")).weight == 0
    assert cargo_supply.score(no_sa, market("KMIA", "EDDF")).weight > 0
    route = next(r for r in routes if r["id"] == "PAC1022")
    duplicate = cargo_supply.network([*routes, dict(route, id="PAC1022-extra"), route])
    assert len(duplicate.markets("KCVG")) == len(net.markets("KCVG"))
    assert cargo_supply.score(nov, market("KCVG", "KCLT", graph=duplicate)) == cargo_supply.score(nov, market("KCVG", "KCLT"))
    customer = cargo_supply.network([*routes, dict(route, id="PAC1022-DHL", customer_ref="charter:dhl")])
    dedicated = market("KCVG", "KCLT", "charter:dhl", graph=customer)
    assert dedicated.path == ("KCLT",)
    pooled = market("KCVG", "KCLT", graph=customer)
    budgets = [(pooled, None, 2_000, 1_000), (dedicated, None, 4_000, 1_000)]
    frequencies = cargo_supply.shared_frequencies(budgets)
    assert sum(frequency * choice[2] for frequency, choice in zip(frequencies, budgets)) == 1_000

    now = 1800000000
    _, idle = cargo_supply.tender_rate(nov, outbound, {}, {}, now, 1)
    mature = {(dep, arr): {"last": now-3600, "flights": 8, "score": 78}
              for dep, arr in zip(("VHHH", "PANC"), outbound.path)}
    _, improved = cargo_supply.tender_rate(nov, outbound, mature, {}, now, 1)
    _, congested = cargo_supply.tender_rate(nov, outbound, mature, {"PANC": (6, .84*warehouses.capacity("PANC"))}, now, 1)
    assert 0 < congested < idle < improved
    assert cargo_supply.pressure("KCVG", 0) > cargo_supply.pressure("KCVG", .60 * warehouses.capacity("KCVG")) > 0
    assert cargo_supply.pressure("KCVG", .85 * warehouses.capacity("KCVG")) == 0
