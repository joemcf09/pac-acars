# DC-02 Cargo market demand

DC-02 provides an on-demand market model for [Issue #154](https://github.com/joemcf09/pac-acars/issues/154). The implementation baseline is upstream `9377c561f085569399db8166d490bf2ce4538998`, which contains the [DC-00/DC-00A assessment](../dc-00/README.md) and [DC-01 cargo integrity changes](../dc-01/lifecycle.md). Observations from the older baseline remain in the original assessment.

## Operator guide

Open **Staff → Cargo → Cargo stock → Demand Explorer**. Enter two ICAO codes and a UTC date to compare both directions. The table shows the ingredients of each relative market score and the catalogue commodity where available. A pair absent from the catalogue can still be compared as a market. Listed service, aircraft fit, handling, range and routing must be checked separately.

Site administrators can save seven regional participation values or reset all to 100. Staff Observers can compare and inspect the settings. Each value can be 0–100, and the values can sum to any total. Setting a region to 0 excludes modeled demand involving that region. Setting every region to 0 excludes every modeled market. All regions start at 100. The illustrative PAC and Europe-focused profiles are available in the offline tool.

The Explorer runs on request and uses the bundled reference. No staff airport maintenance, external service, production snapshot or scheduled task is needed. The only persistent operation in this panel is a deliberate profile save or reset, recorded in the existing staff audit. It affects future comparisons and forecasts. There is no live generator setting in this release. The Explorer does not query operational cargo or historical flights, so modeled results and measured freight stay separate. Use Cargo stock and the [DC-01 read-only reconciliation tooling](../dc-01/operations.md) for observed inventory.

To roll back the profile, select **Reset to neutral**. A normal settings backup carries any saved values. Restoring a legacy settings file without the market profile restores neutral participation. An absent settings file in a backup follows the existing restore behavior, which retains the installed settings. Malformed participation data is reported in the Explorer and read as neutral, with no automatic write. If the bundled airport reference cannot be read or validated, comparison reports a reference error while profile inspection and other website activities remain available. Software rollback uses the existing release mechanism. There is no schema migration, order backfill or cargo cleanup.

## What the model reuses

| Component | DC-02 use |
| --- | --- |
| `shipments.airports`, `shipments.region`, PAC hub list | ICAO/IATA, region, existing airport size, longest runway and known hub fallback |
| `cargo_demand.json`, `cargo_demand.Policy` | Existing region IDs and ordered matrix with four independently versioned commercial overrides |
| `data/routes.json`, cargo descriptions, `shipments.sector_for`, `cargo_themes` | Bounded listed markets and the existing directional commodity descriptions and sector classification |
| `seasons.active`, `seasons.routes_for` | Recurring windows, directional applicability and seasonal freight descriptions |
| `cargo_orders.tick`, `make_order` | Controlled feasibility experiment using the current order, AWB, customer, packing and deadline implementation |
| Warehouse custody, reservations, dispatch, scheduled payload, PIREPs, settlement, SOC, ACMI and Bridge | Operate through their established code paths. Actual availability, capacity and accepted flight history can support a future DC-03 capacity model. |

Native stocking runs from normal cargo-page requests and can also be reached by load planning or an explicit Staff restock. It checks a common 30-minute clock, station waiting targets and warehouse embargoes. A selected route supplies the aircraft list and manifest inputs, then PAC picks one or two eligible shipment groups with the existing smallest-aircraft safeguard, shippers and deadlines. The dedicated seasonal stock and exact-route loadsheet top-up are separate paths. Scheduled offers continue using their existing documented policy, protection list and activation rules. [Legacy stocking](../../cargo_orders.py) · [Scheduled directional demand](../directional-cargo-demand.md)

## Calculation

For each ordered pair, multiply the origin airport weight, destination airport weight, directional trade factor, blended participation and seasonal factor. The result is unitless. Airport weights represent potential for a small independent airline. They are independent of the configured carrier profile and live network activity. See [reference sources and maintenance](reference.md).

The participation term is the geometric mean of the two regional fractions. An origin-only rule applied to the current Asia/North America matrix with the illustrative PAC profile gives `1.25 × 0.15 = 0.1875` outbound and `0.45 × 0.50 = 0.225` in reverse before airport and seasonal terms. The blend applies the same `sqrt(0.15 × 0.50)` to both directions and preserves the trade imbalance. Same-region routes use that region's fraction. A missing region uses a neutral endpoint and neutral trade, subject to the deliberately all-zero policy and any known zero endpoint. Equal positive settings scale all classified markets equally.

Seasonal matches are directional and use listed route eligibility for the existing calendar. One or more matching commercial seasons give a single 1.20 scenario multiplier. The magnitude is a simulation assumption. Formula 1 and hurricane relief tags are excluded from the model's commercial uplift. Untimetabled pair comparisons and unmatched dates have factor 1. The model shows the existing cargo description and specific seasonal commodities without changing packing or doubling the existing seasonal orders.

A hypothetical budget uses the sum of all positive scores in the selected cohort as its denominator and reports each displayed pair's share in pounds. A top-N result shows only that subset of the allocation. An all-zero profile leaves the budget unassigned. The caller supplies the budget and its window explicitly, and the seasonal market mix is a snapshot at the supplied scenario date. The utility neither infers a daily rate from the budget nor converts published airport freight into shipment quantities.

## Offline usage

From the PAC source checkout with its existing Python dependencies:

```sh
python tools/cargo_market_demand.py validate
python tools/cargo_market_demand.py airport VHHH PANC KMIA KCVG KSDF KMEM EDDF EDDP PABE --date 2027-06-01
python tools/cargo_market_demand.py lane VHHH KCVG --profile pac-example --date 2027-06-01
python tools/cargo_market_demand.py lane SCEL KMIA --date 2027-01-10
python tools/cargo_market_demand.py rank --origin PANC --profile europe-example --date 2027-06-01 --budget-lbs 100000 --window-days 7
python tools/cargo_market_demand.py scenarios
python tools/cargo_market_demand.py benchmark
```

Use `--participation` with a JSON object containing `NA`, `SA`, `EU`, `AS`, `ME`, `AF` and `OC` to replay another profile. The ranking uses distinct existing scheduled route rows with aircraft and positive nominal payload, excludes protected and specialist markets, and bounds input at 2,500 rows and output at 100 pairs. It represents commercial opportunity within the listed network. Capacity, feasibility and shipment admission are separate decisions.

See [verification and the integration decision](verification.md) and the [Dynamic Cargo roadmap](../dc-01/roadmap.md).
