# Directional cargo demand

Phase 1 was developed from upstream commit `22669a7c9912ac5822b92b65769b9f266f1fa81c`. The policy models how much new commercial cargo PAC offers on a sector. Freight continues to use the existing chargeable-weight tariff, service factors, specialist minimums and billing rules.

## Airline settings

In **Staff → Settings → Airline rules**, enable **Volumetric loading** and **Directional cargo demand**. Directional demand defaults to off. Either switch off returns newly opened scheduled routes to their original behavior. Existing bookings keep their captured mission, package density and freight terms. Published live offers keep the decision made at generation.

The site and mission worker both read [the versioned policy](../data/cargo_demand.json). Each row is a departure region, and each column is a destination region. The geography codes are NA, SA, EU, AS, ME, AF and OC. An unspecified market or an intra-regional flight uses 1.00. Unknown airport geography is neutral on live offers and uses the nominal scheduled route. PAC’s existing Middle East overrides apply. Missing or invalid policy files use baseline generation. A warning is logged per observed invalid file revision. The matrix values are simulation parameters.

Edit `version` when publishing a calibration. The policy’s content revision also changes automatically. Use `seed_version` to intentionally change the deterministic daily draws. Keep it fixed when comparing demand multipliers. The optional `protected_routes` object holds scheduled route IDs and reviewable reasons to keep their nominal consignments. `missiongen.SCENARIOS` explicitly marks the 16 eligible live scenarios with `market_driven`. Training, relief, live animals, fixed and dedicated consignments, partner work, tours, rotations and other protected movements use their existing pathways.

## Scheduled loads

Use a feasible aircraft from the existing recommendation list as the route reference. Give preference to the first type that can carry the nominal structural weight. Use the reference's usable cargo volume and the existing typical packaged density to convert the original scheduled weight into a nominal utilization. The archived lane profile already reflects the original distance adjustments.

A daily target draw uses a triangular factor from 0.85 to 1.15 with mode 1.00. An independent draw selects the existing packaged density. PAC computes the target as the nominal usable-volume fraction times both the daily draw and the regional factor, capped at 1.00. Reference cargo is then capped by structural payload and planned operating weights. The nominal route is used when the required geographic, volume or strictly feasible aircraft data is unavailable. The selected aircraft’s fit, actual OFP and load sheet determine the final cargo. A valid all-neutral matrix still produces varying scheduled consignments.

The dossier pins the server-generated consignment for 72 hours. The displayed UTC date is the date of the cargo offer. A signed draft remains valid through a midnight rollover, cache loss, or a calibration revision. A material catalogue or fleet constraint change, an expired draft, or disabling volumetric loading prompts explicit review. Pilots can plan the same offer independently. Booking stores its own snapshot.

The preliminary load sheet checks the actual usable cube of own and transferred freight and lets the pilot leave units behind. Cargo order generation reads the original scheduled reference data. Previously committed transfers and recovery consignments preserve their stored weight, volume and billing treatment. Wet-leased aircraft use their existing contracted load and pricing path.

## Reproduce the validation

Run with PAC’s Python dependencies. The harness creates an isolated staging data directory and reports all returned and rejected live attempts. It exports compressed CSV files and JSON summaries.

```sh
python tools/compare_directional_demand.py /path/to/output --dates 28 --attempts 10000 --seed 72026
python tools/run_tests.py --no-ui
python tools/run_tests.py directional_board training_board
```

The comparison uses A for the current nominal/volumetric baseline, B0 for a fixed neutral scheduled reference, B for neutral daily generation, C for the original limited matrix, and D for the approved global matrix. Live cargo has no extra daily draw. The scheduled CSV includes a fixed-aircraft comparison alongside the per-arm reference estimates. It also identifies illustrative sectors and existing no-fit routes. Combined sector quotes represent independent modeled flights. Finance estimates run against the existing PAC economics functions and manifested AWBs. Actual booking still requires the chosen aircraft, OFP, balance and usable-volume checks.
