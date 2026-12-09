# Directional cargo demand

Phase 1 was developed from upstream commit `22669a7c9912ac5822b92b65769b9f266f1fa81c`. The policy models how much new commercial cargo PAC offers on a sector. Freight continues to use the existing chargeable-weight tariff, service factors, specialist minimums and billing rules.

## Airline settings

In **Staff → Settings → Airline rules**, enable **Volumetric loading** and **Directional cargo demand**. Directional demand defaults to off. Either switch off returns newly opened scheduled routes to their original behavior. Existing bookings keep their captured mission, package density and freight terms. Published live offers keep the decision made at generation.

The site and mission worker both read [the versioned policy](../data/cargo_demand.json). Each row is a departure region, and each column is a destination region. The geography codes are NA, SA, EU, AS, ME, AF and OC. An unspecified market or an intra-regional flight uses 1.00. Unknown airport geography is neutral on live offers and uses the nominal scheduled route. PAC’s existing Middle East overrides apply. Missing or invalid policy files use baseline generation. A warning is logged per observed invalid file revision. The matrix values are simulation parameters.

The deployment zip and first-release migration place the policy at `current/data/cargo_demand.json`. Run both the web service and the mission worker from `current`, with `PAC_DATA_DIR` pointing to `shared/data` for settings and pilot data. Keep calibration edits in the versioned policy so an update or rollback carries the calibration for that release.

Edit `version` when publishing a calibration. The policy’s content revision also changes automatically. Use `seed_version` to intentionally change the deterministic daily draws. Keep it fixed when comparing demand multipliers. The optional `protected_routes` object holds scheduled route IDs and reviewable reasons to keep their nominal consignments. `missiongen.SCENARIOS` explicitly marks the 16 eligible live scenarios with `market_driven`. Training, relief, live animals, fixed and dedicated consignments, partner work, tours, rotations and other protected movements use their existing pathways.

## Scheduled loads

Use a feasible aircraft from the existing recommendation list as the route reference. Give preference to the first type that can carry the nominal structural weight. Use the reference's usable cargo volume and the existing typical packaged density to convert the original scheduled weight into a nominal utilization. The archived lane profile already reflects the original distance adjustments.

A daily target draw uses a triangular factor from 0.85 to 1.15 with mode 1.00. An independent draw selects the existing packaged density. PAC computes the target as the nominal usable-volume fraction times both the daily draw and the regional factor, capped at 1.00. Reference cargo is then capped by structural payload and planned operating weights. The nominal route is used when the required geographic, volume or strictly feasible aircraft data is unavailable. The selected aircraft’s fit, actual OFP and load sheet determine the final cargo. A valid all-neutral matrix still produces varying scheduled consignments.

The dossier pins the server-generated consignment for 72 hours. The displayed UTC date is the date of the cargo offer. A signed draft remains valid through a midnight rollover, cache loss, or a calibration revision. A material catalogue or fleet constraint change, an expired draft, or disabling volumetric loading prompts explicit review. Pilots can plan the same offer independently. Booking stores its own snapshot.

The preliminary load sheet checks the actual usable cube of own and transferred freight and lets the pilot leave units behind. Cargo order generation reads the original scheduled reference data. Previously committed transfers and recovery consignments preserve their stored weight, volume and billing treatment. Wet-leased aircraft use their existing contracted load and pricing path.

## Pre-existing suitability limits

The upstream route, airport and fleet files supply the same data used to check the new reference aircraft. In the 28-day replay, 26 listed sectors retained their upstream nominal payload every day. Eighteen have no listed type that clears the existing range requirement of 105% of sector distance. Eight have no listed type that clears the existing airport runway requirement. The daily cargo path falls back to the published route in both cases, preserving its availability and suitability warnings.

| Existing limit | Opposing routes that retain nominal cargo |
| --- | --- |
| Range | MMMX ↔ LEZG (`PAC1213`, `PAC3014`), SBGR ↔ LIMC (`PAC1215`, `PAC3016`), LIMC ↔ SBKP (`PAC1216`, `PAC3017`), EHAM ↔ FACT (`PAC1306`, `PAC5016`), LIMC ↔ VHHH (`PAC1377`, `PAC6003`), EDDP ↔ VHHH (`PAC1378`, `PAC6004`), LIMC ↔ ZSPD (`PAC1387`, `PAC6015`), VHHH ↔ NZAA (`PAC1398`, `PAC6029`), RKSI ↔ KLAX (`PAC1474`, `PAC7015`) |
| Runway | CYFB ↔ CYUX (`PAC2512`, `PAC2513`), CYRT ↔ CYBK (`PAC2514`, `PAC2515`), CYRT ↔ CYZS (`PAC2516`, `PAC2517`), CYZF ↔ CYCB (`PAC2520`, `PAC2521`) |

## Example daily loads and economics

These are independent November 15 UTC offers from the expanded-matrix replay. Each uses the stock 777F and its route’s published commodity mix. The planned manifest carried the full generated payload in all four examples. Usable volume utilization is the manifested cube divided by the configured usable hold volume.

| Route | Generated payload | Usable vol. | Chargeable | Projected revenue | Flight operating cost | Projected profit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| VHHH → PANC (`PAC7001`) | 165,500 lb | 74.7% | 75,070 kg | $507,275 | $248,690 | $258,585 |
| PANC → VHHH (`PAC7014`) | 58,500 lb | 10.3% | 26,535 kg | $123,893 | $242,866 | −$118,973 |
| RJAA → KLAX (`PAC1473`) | 152,500 lb | 70.5% | 69,173 kg | $330,937 | $263,982 | $66,955 |
| KLAX → RJAA (`PAC7012`) | 57,500 lb | 14.6% | 26,082 kg | $197,294 | $258,811 | −$61,517 |

The projected scheduled margin is a **flight operating margin**. It deducts estimated fuel, crew, maintenance, aircraft ownership, landing fees, navigation and cargo handling. PAC’s separate monthly company statement accounts for ledger entries such as aircraft purchases, lease payments, insurance premiums and hub costs, as well as wallet entries such as base pay, profit share and staff stipends. Those separate entries are excluded from the projected margins. With the same reference aircraft and daily profiles, the expanded matrix moved the scheduled margin from 36.63% in the neutral case to 34.18%, and the share of loss-making sectors from 5.4% to 8.2%.

## Catalogue loading

Median wall time in a local Flask `GET /api/bootstrap` benchmark with 1,078 scheduled sectors and volumetric loading enabled. Each column used seven fresh processes and five repeated warm requests per process. This measures server request time. Network transit and browser rendering are outside the benchmark.

| Cache state | Upstream `22669a7` | Feature off | Feature on |
| --- | ---: | ---: | ---: |
| First request after process start | 1,363 ms | 1,228 ms | 1,511 ms |
| Warm catalogue, HTTP response rebuilt | 33.0 ms | 34.2 ms | 35.4 ms |
| Warm HTTP response cache hit | 0.70 ms | 0.88 ms | 0.92 ms |
| First request after UTC rollover, previous response still within its TTL | 0.68 ms | 0.82 ms | 172 ms |
| Catalogue warm on the new UTC date, HTTP response rebuilt | 32.9 ms | 34.7 ms | 35.7 ms |

With the feature enabled, the first request after a restart was about 148 ms slower than upstream. Warm catalogue requests added about 2.3 ms. At UTC rollover the date changes both cache keys, so the first signed-in request pays for daily regeneration even if a prior-day response is less than ten seconds old. It reuses warm commodity and aircraft lookup data. Later requests use the new catalogue, and signed flight drafts keep their original date and payload. The uncompressed signed-in response grew by about 67 KB.

## Reproduce the validation

Run with PAC’s Python dependencies. The harness creates an isolated staging data directory and reports all returned and rejected live attempts. It exports compressed CSV files and JSON summaries.

```sh
python tools/compare_directional_demand.py /path/to/output --dates 28 --attempts 10000 --seed 72026
python tools/run_tests.py --no-ui
python tools/run_tests.py directional_board training_board
```

The comparison uses A for the current nominal/volumetric baseline, B0 for a fixed neutral scheduled reference, B for neutral daily generation, C for the original limited matrix, and D for the approved global matrix. Live cargo has no extra daily draw. The scheduled CSV includes a fixed-aircraft comparison alongside the per-arm reference estimates. It also identifies illustrative sectors and existing no-fit routes. Combined sector quotes represent independent modeled flights. Finance estimates run against the existing PAC economics functions and manifested AWBs. Actual booking still requires the chosen aircraft, OFP, balance and usable-volume checks.
