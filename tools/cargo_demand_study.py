"""Offline alternatives to the DC-03 commercial demand calculation."""
from collections import Counter
from functools import lru_cache
import math

import cargo_management
import cargo_supply
import commodity_catalog
import warehouses

LEVELS = dict(export=70_000, gateway=40_000, regional=16_500, secondary=6_000, remote=1_750)
EXPORT_GATEWAYS = {"VHHH", "ZSPD", "ZGSZ", "ZGGG", "ZHCC", "RKSI"}
INTERNATIONAL = {"KCVG", "KLAX", "KDFW", "KMIA", "LIMC", "OMDW", "EDDP", "PHNL", "SCEL",
                 "SPJC", "NZAA", "EBLG", "FAOR", "HAAB", "PANC"}
THIN_BASELINES = (1200, 2400, 3600, 4800)
FREQUENCY_FLOORS = (.02, .05, .10, .15)
POOL_SCALES = (.60, 1, 1.40)
SELECTED_PARAMETERS = {"A": 1, "B": 3600, "C": .05, "D": 1, "E": 1}
CAPTURE = .50
# One capped unit of uplift per organic pound. Apply at most half the existing
# established component, leaving existing observed/published confidence intact.
UPLIFT_SHARE = .50
TRACE_LANES = (("SCEL","KMIA"),("KLAX","KCVG"),("RKSI","PANC"),("VHHH","PANC"),
               ("NZAA","NFFN"),("ZSPD","PANC"))


def tier(airport):
    if airport.icao in EXPORT_GATEWAYS:
        return "export"
    if airport.icao in INTERNATIONAL or airport.weight >= .6:
        return "gateway"
    if airport.weight >= .35:
        return "regional"
    if airport.weight >= .2:
        return "secondary"
    return "remote"


@lru_cache(maxsize=16384)
def diversity(origin, final, month):
    """Use directional catalogue breadth as a bounded confidence input."""
    return 1 + min(.10, len(commodity_catalog.weights(origin, final, (final,), month)) * .005)


def bounded_alternatives(graph, model, origin, reputations, occupied, now, fleet, published,
                         waiting, config, hubs, *, experiment, pool_scale, telemetry):
    """Compute one organic origin pool in commercial markets before routing stock."""
    markets = graph.markets(origin)
    # DC-03 already deduplicates physical routing per final/customer. Choose
    # one pooled market per final before allocating the organic pool.
    unique = {}
    for market in markets:
        if market.final not in unique or unique[market.final].customer_ref and not market.customer_ref:
            unique[market.final] = market
    airport = model.airport(origin)
    fields = config["fields"]
    origin_pct = config["overrides"].get(origin, {}).get("origin_pct", 100)/100
    local_pct = fields["hub_pct" if origin in hubs else "station_pct"]/100
    participation = config["participation"].get(airport.region, 100)/100
    pool = LEVELS[tier(airport)] * CAPTURE * pool_scale * origin_pct * local_pct * participation * fields["global_pct"]/100
    if not pool or model.excluded:
        return []
    candidates = []
    for market in unique.values():
        demand = cargo_supply.score(model, market)
        path_prior = .25 if market.onward else .12 if market.truck else 1
        weight = math.sqrt(demand.destination.weight) * demand.trade_factor * demand.seasonal_factor * path_prior
        weight *= diversity(origin, market.final, model.day.month)
        dest_factor = (config["overrides"].get(market.final, {}).get("dest_pct",100)/100
                       * config["participation"].get(demand.destination.region,100)/100)
        weight *= cargo_supply.local_factor(origin,market.final,fields["anchorage_pct"]/100)
        candidates.append((market,demand,weight,min(1.5,dest_factor)))
    divisor = max(sum(row[2] for row in candidates), sum(row[2]*row[3] for row in candidates))
    if not divisor:
        return []
    direct, connecting, rates = [], [], {}
    for market, demand, weight, dest_factor in candidates:
        if not dest_factor:
            continue
        queued = waiting.get((origin,market.path[0]),0)
        scale = math.prod(cargo_management.market_adjustments(config,origin,market.final,hubs).values())
        _, current, evidence = cargo_supply.tender_rate(model,market,reputations,occupied,now,
                                                        scale,fleet,published,queued,config,explain=True)
        organic = pool * weight * dest_factor/divisor
        # Retain the runtime's queue and intermediate handling constraints.
        # Reliable service earns the incremental component below. This
        # independent component keeps a small opportunity despite poor service.
        quality = max(.80, min(1.05,evidence["reputation_factor"]))
        constrained = organic * evidence["queue_factor"] * evidence["transfer_shed_factor"] * quality
        established = evidence["profiled_lbs_day"]
        components = established+evidence["baseline_lbs_day"]
        incremental = 0 if experiment=="D" or not components else min(
            constrained, UPLIFT_SHARE * current*established/components)
        rate = constrained + incremental
        if rate:
            entry = (market,demand,cargo_supply.typical_weight(market,fleet),rate)
            (connecting if market.onward else direct).append(entry)
            rates[market.final] = constrained, incremental
    connecting.sort(key=lambda item:(-item[3],item[0].final))
    portfolio = direct+connecting[:cargo_supply.MAX_CONNECTING_MARKETS]
    shed = cargo_supply.pressure(origin,occupied.get(origin,(0,0))[1],config)
    telemetry["airport_pool_rate"] += pool
    telemetry["organic_portfolio_rate"] += sum(rates[item[0].final][0] for item in portfolio)*shed
    telemetry["established_portfolio_rate"] += sum(rates[item[0].final][1] for item in portfolio)*shed
    return portfolio


def alternative_choices(original, experiment, parameter, reusable, telemetry):
    """Return a wrapper used only by the replay worker."""
    def choices(graph, model, origin, reputations, occupied, now, fleet, published, waiting, config, hubs, **kwargs):
        if experiment in ("D","E"):
            return bounded_alternatives(graph,model,origin,reputations,occupied,now,fleet,published,
                                        waiting,config,hubs,experiment=experiment,pool_scale=parameter,
                                        telemetry=telemetry)
        if experiment=="B":
            config = dict(config,fields=config["fields"] | {"baseline":parameter})
        if experiment=="C":
            confidence=config["fields"]["published_pct"]/100
            if confidence:
                published={**published, **{lane:max(published.get(lane,0),parameter/confidence)
                                           for lane in reusable if lane[0]==origin}}
        return original(graph,model,origin,reputations,occupied,now,fleet,published,waiting,config,hubs,**kwargs)
    return choices


def starvation_trace(app, routes, config, day):
    """Report the exact pre-portfolio path and post-portfolio expected share."""
    import cargo_markets

    graph=cargo_supply.network(routes)
    model=cargo_markets.DemandModel(config["participation"],day,season_factor=1+config["fields"]["season_pct"]/100)
    output={}
    for dep,arr in TRACE_LANES:
        market=next((m for m in graph.markets(dep) if m.final==arr and not m.customer_ref),None)
        if not market:
            output[f"{dep}>{arr}"]={"eligible":False}
            continue
        factors=cargo_management.market_adjustments(config,dep,arr,("KCVG","KMIA","LIMC","OMDW","VHHH","PANC"))
        import datetime
        now=datetime.datetime.combine(day,datetime.time(),datetime.timezone.utc).timestamp()
        rows=[]
        for frequency in (0,1,3):
            published={(dep,market.path[0],None):frequency/7}
            if market.onward:
                published[market.path[0],arr,None]=frequency/7
            d,rate,details=cargo_supply.tender_rate(model,market,{}, {},now,math.prod(factors.values()),
                                                    app.FLEET,published,config=config,explain=True)
            choices=cargo_supply.tender_choices(graph,model,dep,{}, {},now,app.FLEET,published,{},config,
                                                 ("KCVG","KMIA","LIMC","OMDW","VHHH","PANC"))
            shares=cargo_supply.shared_frequencies(choices)
            row=next((share*choice[2] for choice,share in zip(choices,shares) if choice[0]==market),0)
            rows.append(dict(departures_per_week=frequency,weight=d.weight,raw_lbs_day=rate,
                             portfolio_lbs_day=row,origin_weight=d.origin.weight,
                             final_destination_weight=d.destination.weight,trade_factor=d.trade_factor,
                             regional_participation=d.participation,seasonal_factor=d.seasonal_factor,
                             terms=details))
        route_ids = [market.first["id"],market.onward["id"]] if market.onward else [market.first["id"]]
        output[f"{dep}>{arr}"]=dict(eligible=True,path=market.path,route_ids=route_ids,factors=factors,cases=rows)
    return output
