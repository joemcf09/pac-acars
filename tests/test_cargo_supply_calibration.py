"""Commercial market rates follow real PAC endpoints and remain distinct from lift."""
from datetime import date
from pathlib import Path
import json
import sqlite3


def test_commercial_markets_and_rate_controls():
    import cargo_markets
    import cargo_management
    import cargo_supply
    import warehouses

    data = Path(__file__).resolve().parents[1] / "data"
    routes = json.loads((data / "routes.json").read_text())
    fleet = json.loads((data / "fleet.json").read_text())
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

    assert market("PANC", "KMIA").path == ("KMIA",)
    recurring = frozenset({("PANC", "KCVG", None), ("KCVG", "KMIA", None)})
    via_cincinnati = cargo_supply.network(routes, recurring=recurring)
    recurring_market = market("PANC", "KMIA", graph=via_cincinnati)
    assert recurring_market.path == ("KCVG", "KMIA")
    assert cargo_supply.score(nov, recurring_market).weight == cargo_supply.score(nov, market("PANC", "KMIA")).weight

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
    _, idle = cargo_supply.tender_rate(nov, outbound, {}, {}, now, 1, fleet, {})
    mature = {(dep, arr): {"service_last": now-3600, "service_flights": 14, "score": 78}
              for dep, arr in zip(("VHHH", "PANC"), outbound.path)}
    planned = {(dep, arr, None): 1 for dep, arr in mature}
    _, planned_rate = cargo_supply.tender_rate(nov, outbound, {}, {}, now, 1, fleet, planned)
    _, improved = cargo_supply.tender_rate(nov, outbound, mature, {}, now, 1, fleet, planned)
    inherited, _ = cargo_management.inherited({}, {"hub_target":6,"station_target":2,"stations":12})
    _, managed = cargo_supply.tender_rate(nov, outbound, mature, {}, now, 1, fleet, planned, config=inherited)
    assert managed == improved
    _, single_leg = cargo_supply.tender_rate(nov, outbound, {}, {}, now, 1, fleet, {("VHHH", "PANC", None): 1})
    _, late = cargo_supply.tender_rate(nov, outbound, mature, {}, now+9*86400, 1, fleet, {})
    _, congested = cargo_supply.tender_rate(nov, outbound, mature, {"PANC": (6, .84*warehouses.capacity("PANC"))},
                                            now, 1, fleet, planned)
    queued_pounds = 2*cargo_supply.nominal_weight(outbound.first, fleet)
    _, queued = cargo_supply.tender_rate(nov, outbound, mature, {}, now, 1, fleet, planned, queued_pounds)
    assert single_leg == idle and 0 < idle < planned_rate < improved
    assert idle < late < improved and congested < planned_rate / 10
    assert queued == improved / 4
    assert cargo_supply.service_frequency(next(iter(mature.values())), 1, now) == 1
    assert cargo_supply.tender_rate(no_sa, market("SPJC", "KMIA"), {}, {}, now, 1, fleet,
                                   {("SPJC", "KMIA", None): 3})[1] == 0
    assert cargo_supply.pressure("KCVG", 0) > cargo_supply.pressure("KCVG", .60 * warehouses.capacity("KCVG")) > 0
    assert cargo_supply.pressure("KCVG", .85 * warehouses.capacity("KCVG")) == 0


def test_published_frequency_counts_unique_eligible_departures():
    import cargo_supply
    import schedules

    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    schedules.migrate(con)
    (now,) = con.execute("SELECT unixepoch('2026-11-09')").fetchone()

    def departure(identity, time, *, customer=None, contract=None, superseded=False):
        day = "2026-11-09"
        terms = json.dumps(dict(namespace="CAL", numbers={"0": 57000}, customer_ref=customer, contract_id=contract))
        con.execute("INSERT INTO soc_service VALUES(?,2,NULL,?,'CAL')", (identity, now))
        con.execute("INSERT INTO soc_revision VALUES(?,1,?,'','published',?,'{}','CAL',?,'Fixture')",
                    (identity, day, terms, now))
        con.execute("""INSERT INTO soc_sector VALUES(?,?,?,1,1,'CAL',57000,'KCVG','KCLT',?,?,
            NULL,NULL,'["B738F"]','planned')""", (identity, identity, day, time, time+3600))
        if superseded:
            con.execute("INSERT INTO soc_revision VALUES(?,2,?,'','retired',?,'{}','CAL',?,'Fixture')",
                        (identity, day, terms, now))

    departure("pooled", now+900)
    departure("duplicate", now+900)
    departure("customer", now+1000, customer="charter:dhl")
    departure("protected", now+1100, contract="ACMI")
    departure("superseded", now+1200, superseded=True)
    departure("past", now-3600)
    departure("outside-week", now+15*86400)
    departure("cancelled", now+1300)
    con.execute("""INSERT INTO soc_cancellation (id,service,service_day,leg,rev,flight,origin,destination,
        dep,arr,cancelled_at,reason,source) SELECT id,service,service_day,leg,rev,'CAL57000',
        origin,destination,dep,arr,dep-10,'fixture','fixture' FROM soc_sector WHERE id='cancelled'""")
    assert cargo_supply.published_frequencies(con, now) == {
        ("KCVG", "KCLT", None): 1/14, ("KCVG", "KCLT", "charter:dhl"): 1/14,
    }
    con.close()


def test_native_queue_groups_by_next_sector():
    import cargo_supply

    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("""CREATE TABLE cargo_shipments (current_station TEXT, origin TEXT, destination TEXT,
        data TEXT, gross_weight_lbs INT, status TEXT, reserved_booking_key TEXT, booking_key TEXT)""")
    rows = [
        ("VHHH", "VHHH", "KCVG", '{"connection":"PANC"}', 5000, "AT_STATION", None, "ORDER:1"),
        ("VHHH", "VHHH", "PANC", '{}', 2000, "AT_STATION", None, "ORDER:2"),
        ("PANC", "VHHH", "KCVG", '{"connection":"PANC"}', 6000, "HELD_AT_STATION", None, "ORDER:3"),
        ("VHHH", "VHHH", "PANC", '{}', 2000, "BOOKED", "AIR:1", "ORDER:4"),
        ("VHHH", "VHHH", "PANC", '{}', 2000, "AT_STATION", None, "INTERLINE:5"),
        ("VHHH", "VHHH", "WSSS", '{', 3000, "AT_STATION", None, "ORDER:6"),
    ]
    con.executemany("INSERT INTO cargo_shipments VALUES(?,?,?,?,?,?,?,?)", rows)
    assert cargo_supply.waiting_by_sector(con) == {("VHHH", "PANC"): 7000, ("PANC", "KCVG"): 6000,
                                                  ("VHHH", "WSSS"): 3000}
    assert cargo_supply.waiting_by_sector(con, stations={"PANC"}) == {("PANC", "KCVG"): 6000}
    con.close()


def test_daily_availability_never_counts_as_established_service():
    import cargo_management
    import cargo_markets
    import cargo_supply

    data = Path(__file__).resolve().parents[1] / "data"
    routes = {r["id"]: r for r in json.loads((data / "routes.json").read_text())}
    fleet = json.loads((data / "fleet.json").read_text())
    trunk = routes["PAC7001"] | {"cargo_legacy_available": True}
    onward = routes["PAC7008"] | {"soc_basic": {"service": "basic-cvg"}}
    dated = routes["PAC7008"] | {"id": "dated-cvg"}
    inactive = routes["PAC7009"] | {"soc_basic": {"service": "unavailable"}, "aircraft": []}
    graph = cargo_supply.network([trunk, onward, dated, inactive, onward])
    origin, final = "VHHH", "KCVG"
    assert graph.daily == {("VHHH","PANC",None), ("PANC","KCVG",None)}
    assert len([m for m in graph.markets(origin) if m.final == final]) == 1
    market = next(m for m in graph.markets(origin) if m.final == final)
    model = cargo_markets.DemandModel(cargo_markets.NEUTRAL, date(2026,11,12))
    config, _ = cargo_management.inherited({}, {"hub_target":6,"station_target":2,"stations":12})
    now = 1_800_000_000

    def quote(published, daily):
        _, price, evidence = cargo_supply.tender_rate(model, market, {}, {}, now, 1, fleet, published,
            config=config, daily=daily, explain=True)
        return price, evidence

    incidental, _ = quote({}, frozenset())
    daily_rate, evidence = quote({}, graph.daily)
    dated = dict.fromkeys(graph.daily, 1)
    assert daily_rate == incidental and evidence["profiled_lbs_day"] == 0
    assert not graph.recurring
    assert quote(dated, graph.daily)[0] == quote(dated, frozenset())[0] > daily_rate
    assert all(s["daily_available"] and s["completed"] == s["published_per_day"] == s["effective_per_day"] == 0
               for s in evidence["evidence"])

    credit = cargo_supply.ordinary_export_credit([(market, None, 8000, 96000)], [12], {"KCVG":1000},
        visit_days=.5, visit_limit=3, shed=.7, remaining=.5, feasible=lambda leg:True)
    assert credit == {"KCVG":25000}


def test_committed_rotation_queue_counts_distinct_aircraft_once():
    import cargo_management
    import cargo_supply

    data = Path(__file__).resolve().parents[1] / "data"
    routes = {r["id"]: r for r in json.loads((data / "routes.json").read_text())}
    fleet = json.loads((data / "fleet.json").read_text())
    trunk, onward = routes["PAC7001"], routes["PAC7008"]
    rotation = dict(trunk, id="ROT-LANE:VHHH:KCVG:", destination=onward["destination"],
                    aircraft=["B748F"], rotation_daily_available=True, rotation_frequency=0,
                    cargo_schedule_availability_enabled=True)
    allocated = {"aircraft": "B748F", "sectors": [trunk, onward]}
    key = ("VHHH", "KCVG", None)
    now = 1_800_000_000
    config, _ = cargo_management.inherited({}, {"hub_target": 6, "station_target": 2, "stations": 12})

    def fit(offer, code):
        assert code == "B748F"
        return 65_000 if offer["id"] == trunk["id"] else 40_000

    def reference(*offers, published=None, observed=None):
        graph = cargo_supply.network(offers)
        queue = cargo_supply.achievable_queue_load(graph, fleet, fit, observed or {}, published or {},
                                                   now, config["fields"])
        return queue(rotation)

    one = dict(rotation, rotation_commitments={"tail-1": allocated})
    repeated = dict(one, id="later-rotation-alternative", rotation_frequency=2)
    two = dict(rotation, rotation_commitments={"tail-2": allocated})
    assert reference(rotation) == reference(one) == 40_000
    assert reference(one, repeated, published={key: 2}) == 44_000
    assert reference(one, repeated, two, published={key: 2}) == 80_000
    assert reference(one, repeated, two, observed={key[:2]: {"service_flights": 28, "service_last": now}}) == 80_000


def test_export_paths_check_equipment_alternatives_per_final_market():
    import cargo_supply

    routes = {r["id"]: r for r in json.loads(
        (Path(__file__).resolve().parents[1] / "data" / "routes.json").read_text())}
    first = routes["PAC7001"]
    cvg = routes["PAC7008"] | {"aircraft": ["B752F"]}
    alternative = routes["PAC7008"] | {"id": "later-basic-offer", "aircraft": ["B748F"]}
    lax = routes["PAC7009"]
    protected = alternative | {"id": "authored-campaign", "campaign_id": "isolated"}
    graph = cargo_supply.network([first, cvg, protected, alternative, lax])
    unrestricted = {m.final:m for m in graph.export_markets("VHHH", preferred=("PANC",), regions={"NA"},
                                                           feasible=lambda leg:"B752F" != leg["aircraft"][0])}
    assert unrestricted["KCVG"].path == ("PANC","KCVG")
    assert unrestricted["KCVG"].onward["id"] == "later-basic-offer"
    assert unrestricted["KLAX"].path == ("PANC","KLAX")
    only747 = {m.final for m in graph.export_markets("VHHH", regions={"NA"},
                                                    feasible=lambda leg:"B748F" in leg["aircraft"])}
    assert {"PANC","KCVG"} <= only747 and "KLAX" not in only747
