# DC-04 operational sustainability and DC-04E demand study

The original matched-load analysis is in [Tariff impact](impact.md). This study uses repeated real PAC operating transactions to measure whether freight reaches an aircraft and earns recognized revenue. It uses a clean offline SQLite database for each run, a seeded roster, deterministic stock ticks, a synthetic pilot and a synthetic Interline agreement. Neither live Settings nor external data services participate. The [machine-readable results](sustainability-results.json) identify each finished run by window, scenario, roster, seed and controls.

## Reproduce and rerun under FIN-03

```sh
python tools/cargo_sustainability.py --seed 231 --demand balanced --control A --output /tmp/pac-balanced-231-A.json
python tools/cargo_sustainability.py --seed 231 --demand balanced --control D --output /tmp/pac-balanced-231-D.json
python tools/cargo_sustainability.py --seed 231 --experiment E --parameter 1 --environment cold --output /tmp/pac-cold-231-E.json
mkdir -p /tmp/pac-cargo-study
python tools/cargo_demand_diagnostics.py --output /tmp/pac-cargo-study/demand-diagnostics.json
python tools/cargo_stock_benchmark.py --model E --output /tmp/pac-cargo-study/stock-E-50000.json
python tools/run_cargo_sustainability_suite.py primary --scratch /tmp --output /tmp/pac-cargo-study
python tools/run_cargo_sustainability_suite.py organic --scratch /tmp --output /tmp/pac-cargo-study
python tools/summarize_cargo_sustainability.py /tmp/pac-cargo-study --output /tmp/pac-cargo-summary.json
```

[Scenario inputs](sustainability-inputs.json) fix the observation start, warm-up, expense assumptions and directional overrides. A is the existing assortment and tariff, B changes assortment only, C changes tariffs only, and D changes both. The independent `--experiment` switch uses the DC-04E model letters. Model C uses an effective frequency per day. The older, separately requested `--floor` sensitivity uses effective departures per week. Model D and E parameters multiply the shared origin pool. Model B parameters specify pounds per score per day before the normal controls. `cold` has no warm-up or published timetable evidence, and can accumulate legitimate completed-flight history. `mixed` uses the normal warm-up, temporarily removes a seeded subset of human rotations, includes dormant reusable services, tightens admissions, and adds three recovery round trips.

Each result retains the exact roster, sector and rotation identifiers, stock checkpoints, individual shipment legs, costs and realized effects. FIN-03 can reuse the same roster, date, seed and demand controls under different cost inputs. Keep the synthetic spot price and fuel policy fixed when testing demand or tariffs. The expense sensitivities alter recorded cost components post-operation. A dry-lease allocation is represented by a lower ownership charge. It is a hypothetical comparison with no change to aircraft ownership, staffing, routing or live operating defaults. Cost reductions do not alter the admitted freight in these sensitivities.

The suite can resume from completed result files. Its optional representative roster keeps a fixed subset of the same operational routes and fewer random reusable services. Comparisons are matched within a roster scope. The `floors` suite adds a lower-frequency roster and 200% other-station scenarios. The `cold-screen` suite reruns days 1 through 3 for all models as a separate check of the first-departure objective.

The preceding published 7+7-day Balanced and Other stations 150% scenarios used November 10, 2026, seed 231 and upstream commit `71f4e3754c64ac3b5e35b89e852f06f690a64dfc`. Both reproduced the supplied 246 flights and 52 Otto sectors, as well as the rounded financial and stock figures. The old replay's mocked packing context omitted optional partner callbacks. The offline compatibility fix now supplies those callbacks as `None`. Exact Expanded demand settings were unavailable. `expanded_proxy` describes a new combination of 125% global and 150% other-station participation. It should be compared to its own matched baseline.

```sh
git worktree add --detach /tmp/pac-preceding 71f4e3754c64ac3b5e35b89e852f06f690a64dfc
python tools/replay_preceding_cargo.py /tmp/pac-preceding balanced --output /tmp/pac-cargo-study/prior-balanced.json
```

| Preceding 7+7-day replay | Balanced | Other stations 150% | Expanded proxy |
| --- | ---: | ---: | ---: |
| Flights / Otto | 246 / 52 | 246 / 52 | 246 / 52 |
| Delivered AWBs | 1,218 | 1,193 | 1,229 |
| Withdrawn AWBs | 121 | 163 | 171 |
| Operating result after treasury wallet postings | $2,641,811.75 | $2,910,909.20 | $3,024,957.35 |
| Operating margin | 15.61% | 16.91% | 17.44% |

## How the existing demand reaches the warehouse

1. Commercial connectivity includes approved reusable Legacy and Basic definitions alongside valid Advanced services. The network chooses representative edges per physical sector and customer, filters protected and infeasible cargo routes, and evaluates at most one onward transfer or short eligible ground leg. Multiple departures can supply service evidence without becoming multiple wholesale markets.
2. The demand score uses origin and destination significance, route freight profile, regional participation, established trade direction, seasonal context and Anchorage local-market treatment. Airport origin participation applies where freight originates. Final-destination participation applies at the commercial endpoint, including shipments traveling through another warehouse or technical stop.
3. The thin-market term is independent of service. The larger freight-profile term depends on observed completed frequency or the confidence-adjusted published frequency. Cargo Supply applies the larger evidence source, with inactivity grace and decay for completed evidence. Reusable route presence alone contributes eligibility, while Advanced dated departures can contribute published frequency. Human and Otto completed service feed the same evidence path. A nominal supported route can therefore have a much lower tender rate during inactivity.
4. Reputation, existing outbound queues, intermediate warehouse pressure and the route's capacity influence the eligible portfolio. The worker limits connecting alternatives, spreads tenders across markets, visits a rotating subset of stations, and uses accumulated visit time as the generation window. Origin pressure can reduce even a large potential pool. After a sampled tender, the ordinary worker requires a complete AWB and available admission capacity. The release allocator checks routing, payload, cube, handling and aircraft feasibility again. A tender is an expectation. Cargo held in a warehouse may never become a viable release.

| Route | No service, lb/day | One dated departure/week | Three dated departures/week |
| --- | ---: | ---: | ---: |
| SCEL–KMIA | 410 | 25,493 | 75,659 |
| KLAX–KCVG | 312 | 11,026 | 32,455 |
| RKSI–PANC | 166 | 13,305 | 39,581 |
| VHHH–PANC | 485 | 22,895 | 67,714 |
| NZAA–NFFN | 192 | 10,790 | 31,985 |
| ZSPD–PANC | 461 | 23,840 | 70,599 |

These are the six uncongested catalogue lanes with the documented overrides. At this level of controlled evidence, portfolio allocation preserves their rates. Actual admissions remain subject to competition with other tenders and real capacity. Multiplying the SCEL origin rate by 1.20 reproduces its three earlier rounded values. The earlier source of that multiplier is unavailable. With neutral overrides, RKSI, VHHH and ZSPD would instead start at 111, 277 and 263 lb/day respectively. KLAX's 80% origin adjustment and KCVG's 125% destination adjustment multiply to 100% for that lane.

## Organic airport calibration

The independent airport pool uses virtual opportunity tiers and one configurable capture scale. Major Asian exporters receive an explicit tier, selected international gateways get a gateway tier, and the remaining airports use the existing DC-02 airport significance scores. This allows an outstation to qualify independently of hub status. Directional catalogue breadth contributes a bounded confidence adjustment. Relative market evidence includes cargo concentration at Hong Kong, Shanghai, Incheon and Anchorage's substantial transit traffic. The Anchorage local-market adjustment remains in force when Anchorage is a shipper or final customer. [ACI airport traffic](https://aci.aero/resources/busiest-airports-in-the-world/) · [Hong Kong Airport Authority](https://www.hongkongairport.com/en/media-centre/press-release/2025/pr_1797) · [Incheon Airport traffic report](https://www.airport.kr/bbs/co_en/505/83949/download.do#page=13)

Model D first deduplicates alternative paths and customer definitions into one commercial destination per origin. It divides the airport pool by at least the unadjusted weighted total, so destination suppression removes opportunity and a boosted destination cannot multiply the airport pool. Existing pressure and whole-AWB constraints continue to apply. Model E adds a bounded fraction of the established component. This uplift requires service evidence, is capped by the constrained organic allocation and carries none of the thin-market component. The [decision protocol](organic-protocol.md) fixes the comparison criteria.

The full catalogue diagnostic has 335 origin stations and 1,061 eligible directed sector edges. At the midpoint, Model A with no service has an estimated 516 thousand lb/day across its entire uncongested portfolio. D and E each have 2.53 million lb/day in that same diagnostic. This near-fivefold change precedes both random sampling and capacity constraints. Treat the midpoint as a calibration assumption and compare the low and high variants in the machine-readable diagnostics. The only scheduled evidence varied in that diagnostic is on the six traced sectors.

### Cold-start screen

The 3-day screen starts with empty warehouses and no published signal. Each run has 105 completed sectors across the seeded roster, including flights dispatched before useful freight accumulates. The rates of meaningful sectors use the actual allocator and at least 30% of one eligible aircraft's payload allowance. Results below are per-seed means over 231, 946 and 1619.

| Model | Admitted AWBs | Delivered AWBs | Meaningful sectors day 1 | Meaningful sectors day 3 | Flown payload utilization | Known flight contribution |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A · Existing | 394 | 130 | 7.5% | 27.5% | 14.3% | −$4.26M |
| B · Stronger thin term | 448 | 145 | 10.8% | 34.1% | 15.8% | −$4.07M |
| C · Effective service floor | 493 | 134 | 9.2% | 40.8% | 14.3% | −$4.23M |
| D · Shared airport pool | 495 | 68 | 15.0% | 37.0% | 8.2% | −$4.82M |
| E · Pool with service uplift | 574 | 96 | 16.2% | 42.5% | 11.0% | −$4.54M |

D and E produce earlier opportunities on more routes, including Asian export gateways. Their added freight also goes to many places other than the routes actually flown. B carried the most payload and delivered the most AWBs on this roster, with a smaller increase in compatible sectors. E fared better than D in each of the three seeds on payload and contribution, but both trailed B. The initial schedule was expensive under all five models. The three-day screen is too short to assess expiry, warehouse turnover or mature margins. It supports retaining the existing production demand architecture while testing an airport pool targeted at realistic dispatchable opportunities and demonstrably useful destinations.

## Financial reporting definitions

- Known freight revenue is the sum of active DC-FIN-01 AWB effects. Flight revenue also includes existing non-shipment revenue. Expired quotes and declared merchandise values carry no recognized freight income.
- Chargeable kg is the original billed quantity, and recognized interval kg is prorated across posted AWB intervals. Physical freight tonne-kilometres use actual payload and distance. The commercial yield denominators exclude company equipment. Equipment remains in the payload and cube metrics. Holding the physical load constant isolates tariff effects. The separate Native and Interline report columns use recognized effects.
- Scheduled sector profitability uses retained operating cost and revenue, and excludes observations whose commercial amounts are unresolved or whose evidence is missing. Published contribution denominators state that coverage. Zero-charge equipment still contributes physical weight and cube.
- Commodity and commercial origin-to-final group expenses use each carried AWB's gross-weight share of actual sector expense. Report those allocations separately from sector and tail contributions. Empty-sector costs stay with the flight. Frozen pending values refer to open terms issued within the measured window. Unfrozen documentary estimates are a separate indicative total.
- Pilot compensation uses the existing profit share and flight-pay routines. Modeled flight expense and payroll are shown individually. Rotation contribution includes empty positioning and uses the completed legs of the same tail.
- The portable scenario file includes live-policy defaults, the documented export-focused Asian overrides, and separate sensitivity inputs. No current private live configuration was available for a separate comparison.

The controlled Milan–Shanghai 777F general-freight case holds 56,107 chargeable kg, 513,006 physical tonne-km and $206,871 in operating costs fixed. Yield moves from $4.9889/kg to $1.8701/kg. The Europe-to-China directional backhaul proxy lowers revenue by $174,987, taking Otto contribution from +$73,042 to −$101,945. On those fixed cost and payload assumptions, the break-even yield is $3.6871/kg. The effect in this controlled case is entirely the tariff; the operational replay separately varies actual payload and commodity mix. [Original fixed-load study](impact.md)

## SQLite scale and restart

The full-network benchmark loaded 50,000 retained AWBs. Four due stock windows at 32 visits/window increased inventory by 4 AWBs in A and 36 in E. Both runs reopened SQLite connections and verified that repeating the same UTC stock window created zero extra shipments. A's due windows took 0.61–0.80 s including commit, with 0.25–0.33 s CPU. E took 0.82–1.25 s including commit, with 0.34–0.46 s CPU. The retained 24-hour Staff aggregation took 3.91 s in A and 4.31 s in E. Peak process memory was 77–80 MiB.

The short-timeout concurrent writer was busy in 4 of 5 probes in A and 6 of 7 in E. These timings overlap other test and replay workers on the same machine. A four-tick synthetic test does not establish a production concurrency budget. A production follow-on should preserve the durable tick clock and bounded origin visit, and confirm normal booking and settlement latency during synthetic and representative staging workloads.

## DC-03B squash compatibility

On upstream `71f4e37`, the trial squashed [DC-03B #237](https://github.com/joemcf09/pac-acars/pull/237) at `ebc6e508fea1e888a869e1aee3a3cf1a743eff0e` first and then squashed #238. The two conflicts remain confined to `cargo_orders.py` and `dispatch.py`.

1. In `make_order`, retain the unconditional AWB identity rewrite and exact-manifest validation before the DC-04 admission-only classification and freeze. Read the newly retained AWB document after freezing. Carry forward #237's exact weight and piece count in the receipt and existing repair permissions.
2. Keep both `cargo_manifest` and `commodity_catalog` imports in Dispatch. Keep #237's exact packing, manifest reconstruction and approved repair paths and DC-04's prospective commodity and equipment handling.
3. Keep #237's unresolved and deferred dispositions in the retained settlement and existing authorization. The Staff lane report reads the authoritative unresolved count when present and uses older retained dispositions for earlier operation rows. The original flight receipt remains the source of recorded cost.

The combined trial revision `a5c8eee5141c17967f19d79ae2689169b0a692ea` passed ten focused backend and real Chromium suites covering DC-03B, DC-FIN-01, consolidation, and DC-04. These are local trial commits. #238 remains independently reviewable against its current upstream base.
