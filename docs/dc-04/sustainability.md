# DC-04 operational sustainability and DC-04E demand study

The original matched-load analysis is in [Tariff impact](impact.md). This study uses repeated real PAC operating transactions to measure whether freight reaches an aircraft and earns recognized revenue. It uses a clean offline SQLite database and bundled inputs, a seeded roster, deterministic stock ticks, a synthetic pilot and a synthetic Interline agreement. All 30 long representative organic cases completed across two service environments, five models and three seeds. The [machine-readable results](sustainability-results.json) identify each finished run by window, scenario, roster, seed and controls.

## Reproduce and rerun under FIN-03

```sh
python tools/cargo_sustainability.py --seed 231 --demand balanced --control A --output /tmp/pac-balanced-231-A.json
python tools/cargo_sustainability.py --seed 231 --demand balanced --control D --output /tmp/pac-balanced-231-D.json
python tools/cargo_sustainability.py --seed 231 --experiment E --parameter 1 --environment cold --output /tmp/pac-cold-231-E.json
mkdir -p /tmp/pac-cargo-study
python tools/cargo_demand_diagnostics.py --output /tmp/pac-cargo-study/demand-diagnostics.json
python tools/cargo_stock_benchmark.py --model E --output /tmp/pac-cargo-study/stock-E-50000.json
python tools/cargo_stock_benchmark.py --stress --model E --output /tmp/pac-cargo-study/stock-stress-E.json
python tools/run_cargo_sustainability_suite.py primary --scratch /tmp --output /tmp/pac-cargo-study
python tools/run_cargo_sustainability_suite.py organic --scratch /tmp --output /tmp/pac-cargo-study
python tools/summarize_cargo_sustainability.py /tmp/pac-cargo-study --output /tmp/pac-cargo-summary.json
```

[Scenario inputs](sustainability-inputs.json) fix the observation start, warm-up, expense assumptions and directional overrides. A is the existing assortment and tariff, B changes assortment only, C changes tariffs only, and D changes both. The independent `--experiment` switch uses the DC-04E model letters. Model C uses an effective frequency per day. The older, separately requested `--floor` sensitivity uses effective departures per week. Model D and E parameters multiply the shared origin pool. Model B parameters specify pounds per score per day before the normal controls. `cold` has no warm-up or published timetable evidence, and can accumulate legitimate completed-flight history. `mixed` uses the normal warm-up, temporarily removes a seeded subset of human rotations, includes dormant reusable services, tightens admissions, and adds three recovery round trips.

Each result retains the exact roster, sector and rotation identifiers, stock checkpoints, individual shipment legs, costs and realized effects. FIN-03 can reuse the same roster, date, seed and demand controls under different cost inputs. Keep the synthetic spot price and fuel policy fixed when testing demand or tariffs. The expense sensitivities alter recorded cost components post-operation. A dry-lease allocation is represented by a lower ownership charge. It is a hypothetical comparison with no change to aircraft ownership, staffing, routing or live operating defaults. Cost reductions do not alter the admitted freight in these sensitivities.

The suite can resume from completed result files. Its optional representative roster keeps a fixed subset of the same operational routes and fewer random reusable services. Comparisons are matched within a roster scope. The `floors` suite adds a lower-frequency roster and 200% other-station scenarios. The `cold-screen` suite reruns days 1 through 3 for all models as a separate check of the first-departure objective.

The preceding published 7+7-day Balanced and Other stations 150% scenarios used November 10, 2026, seed 231 and upstream commit `71f4e3754c64ac3b5e35b89e852f06f690a64dfc`. Both reproduced the supplied 246 flights and 52 Otto sectors, as well as the rounded utilization, financial and stock figures in the table. Per-flight follow-ups confirmed 41 profitable Otto sectors in Balanced and 44 in Other stations 150%. The old replay's mocked packing context omitted optional partner callbacks. The offline compatibility fix now supplies those callbacks as `None`. Exact Expanded demand settings were unavailable. `expanded_proxy` describes a new combination of 125% global and 150% other-station participation. It should be compared to its own matched baseline.

```sh
git worktree add --detach /tmp/pac-preceding 71f4e3754c64ac3b5e35b89e852f06f690a64dfc
python tools/replay_preceding_cargo.py /tmp/pac-preceding balanced --output /tmp/pac-cargo-study/prior-balanced.json
```

| Preceding 7+7-day replay | Balanced | Other stations 150% | Expanded proxy |
| --- | ---: | ---: | ---: |
| Flights / Otto | 246 / 52 | 246 / 52 | 246 / 52 |
| Network payload utilization | 45.67% | 46.40% | 46.53% |
| Outstation payload utilization | 53.06% | 53.61% | 54.27% |
| Otto contribution | $679,117 | $639,154 | $484,295 |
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

Where pooled and dedicated paths share an endpoint, the experimental allocation prefers the pooled path. That can leave a scheduled dedicated service with fewer compatible public tenders. Existing contractual bookings and partner settlements are a separate concern. A follow-on should keep their existing service commitments separate from the shared airport opportunity.

Zhengzhou's documented override remains in the inputs. The public route catalogue has no ZHCC edge in either direction, so the study has no Zhengzhou release observation. The other Asian origins keep the published outbound and final-destination percentages. A shipment through an Asian or Anchorage hub retains its true final airport when those controls apply.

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

A matching seed-231 replay counted unreserved, unclaimed commercial stock at each of the 86 eligible origins in the staged operating catalogue. On day three, 33 origins held such freight in A, 46 in B, 45 in C, 79 in D and 78 in E. The percentage with stock illustrates the breadth of the pool. The route-level checkpoints independently test whether that stock fits a specific sector and aircraft. The 335-origin catalogue scale test below covers the wider network.

| Model | Day-one origins with stock | Day-two origins with stock | Day-three origins with stock |
| --- | ---: | ---: | ---: |
| A | 17.4% | 23.3% | 38.4% |
| B | 32.6% | 36.0% | 53.5% |
| C | 31.4% | 39.5% | 52.3% |
| D | 76.7% | 80.2% | 91.9% |
| E | 79.1% | 81.4% | 90.7% |

### Thirty-day cold starts

The full seed-231 cold comparison starts with zero warm-up and completes 1,081 sectors in each model. Each availability observation assesses 82 sectors.

| Model | Meaningful sectors on days 1 / 3 / 7 / 14 / 30 | Delivered AWBs | Expiries | Actual payload utilization | Flight contribution | Margin |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| A | 7 / 20 / 32 / 33 / 28 | 4,947 | 486 | 41.37% | +$1.60M | 2.27% |
| B | 12 / 30 / 37 / 37 / 35 | 4,934 | 710 | 42.07% | +$2.20M | 3.11% |
| C | 8 / 35 / 40 / 41 / 38 | 4,918 | 1,066 | 41.48% | +$1.67M | 2.37% |
| D | 14 / 35 / 37 / 30 / 33 | 1,210 | 2,344 | 13.65% | −$48.28M | −261.09% |
| E | 15 / 37 / 42 / 39 / 34 | 2,045 | 2,351 | 21.79% | −$36.74M | −120.08% |

B improved availability and margin with nearly the same deliveries and 224 extra expiries. A through C all fell below the proposed margin and payload utilization ranges. D and E had stronger apparent opening availability but filled a much smaller share of the aircraft actually dispatched. E improved substantially on D and still lost $36.74M. The evidence rules out both tested midpoint airport pools on this roster. D and E illustrate the difference between freight available somewhere in the supported network and freight that can be transported on the sectors actually flown.

The day-three checkpoint shows where that availability appeared. The fractions below count sectors with a feasible load of at least 30% of aircraft payload allowance. The final two columns count modeled profitable opportunities across all 82 probed sectors. Otto also requires a ready tail of the tested type at the origin.

| Model | Hong Kong | Shanghai | Shenzhen | Guangzhou | Incheon | Human opportunities | Ready Otto opportunities |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 3/6 | 1/4 | 0/2 | 0/1 | 0/2 | 12 | 9 |
| B | 4/6 | 2/4 | 0/2 | 0/1 | 0/2 | 22 | 15 |
| C | 4/6 | 1/4 | 2/2 | 0/1 | 1/2 | 22 | 13 |
| D | 2/6 | 3/4 | 2/2 | 1/1 | 1/2 | 15 | 3 |
| E | 2/6 | 2/4 | 2/2 | 1/1 | 1/2 | 18 | 6 |

Over 30 days, 184 of A's actual sectors departed below 20% payload, including empty releases. B fell to 161 and C to 173. D and E rose to 696 and 499, respectively. The opening checkpoint exposes real dispatch choices that can exist alongside substantial weak utilization on the actual timetable.

All five models completed 30 measured cold-start days at seeds 231, 946 and 1619 on the representative roster, with no warm-up. Each model completed 1,701 sectors in total. Margin and utilization below divide the sums of the relevant numerators by the sums of their denominators. The day-three counts combine the same probed sectors across models within each seed.

| Model | Day-three meaningful sectors | Delivered AWBs | Expiries | Payload utilization | Flight margin |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 28/124 | 8,973 | 549 | 41.94% | 8.83% |
| B | 38/124 | 8,967 | 776 | 41.76% | 8.46% |
| C | 57/124 | 8,924 | 2,222 | 41.91% | 8.58% |
| D | 49/124 | 2,967 | 2,735 | 14.47% | −173.79% |
| E | 56/124 | 4,814 | 2,776 | 23.33% | −72.49% |

B improved day-three opportunities in each seed. It also lowered flight margin and increased expiries in each seed. The broad seed-231 comparison showed a margin gain for B, which illustrates how the financial result depends on the operating roster.

| Seed | Day-three meaningful sectors A / B | Flight margin A / B | Additional expiries in B |
| --- | ---: | ---: | ---: |
| 231 | 8 / 13 of 40 | 10.50% / 10.18% | 77 |
| 946 | 9 / 13 of 43 | 7.67% / 7.31% | 79 |
| 1619 | 11 / 12 of 41 | 8.29% / 7.84% | 71 |

At seed 946, C lifted margin from A's 7.67% to 7.84% and raised expiries from 192 to 745.

The seven-day, seed-231 sparse-service sensitivity applied an effective floor only to feasible reused Anchorage–Bethel and Seoul–Hong Kong sectors. Baseline produced 202 deliveries, 183 expiries, 39.33% utilization and a 5.00% margin. A half departure per week produced 207 deliveries, 184 expiries, 40.08% utilization and a 6.20% margin. One departure per week produced 218 deliveries, 186 expiries, 39.67% utilization and a 5.20% margin. Financially complete profitable rotations were 9 of 13 at baseline and at a half departure, and 8 of 13 with one departure. This short sensitivity suggests tapering the effect of additional synthetic evidence. A production floor is premature.

### Model scorecard and decision

| Criterion | A · Existing | B · Stronger thin term | C · Effective floor | D · Airport pool | E · Pool and uplift |
| --- | --- | --- | --- | --- | --- |
| Commercial plausibility | Plausible service incentive | Larger incidental opportunity | Assumes synthetic equivalent departures | Shared airport opportunity independent of PAC | Adds customers earned through service |
| Unserviced availability | Lowest in cold screen | Improves from A | Improves on eligible reusable lanes | Early availability improved | Highest day 1 and 3 coverage in cold screen |
| Established growth | Observed and dated service | Existing incentive retained | Offers a head start in reusable lanes | Reputation affects capture | Bounded value from established service |
| Human and Otto usability | Most early releases empty or light | Fewer empty or light released flights | More options with limited early delivered gain | Wider choice, more light releases | Fewer empty releases and lower loads on the roster than B |
| Financial sustainability | Mature cold margin below objective | Highest cold operating contribution, mature margin below objective | Higher mature availability with little gain in contribution | Lowest opening and mature contribution | Better than D and still negative in the mature cold and mixed cases |
| Directional consistency | Existing controls | Existing controls | Retains controls | One bounded pool with directional allocation | Same pool, cap on service uplift |
| Warehouse stability | Existing demand and shed controls | Higher observed expiry pressure | Sensitivity depends on floor level | Bounded pool, high latent opportunity | Bounded pool and uplift, high latent opportunity |
| Expiry and turnover | 486 expiries in the 30-day seed-231 comparison | 710 expiries in that comparison | 1,066 expiries in the 30-day seed-231 Model C case | 2,344 expiries and much lower delivery in the 30-day case | 1,173 expiries versus A's 653 in the mixed fixture |
| Computation | Fastest full inventory comparison | Same demand operations | One bounded synthetic map | Full-network bounded portfolio | Small additional CPU in the 50,000-AWB benchmark |
| Administration | Existing controls | Existing baseline control | Would need eligibility and floor policy | Inherited tier plus global scale | Tier scale plus optional uplift setting |
| Architecture | Existing worker, SQLite and terms | Same architecture | No runtime model required for the experiment | Trial reuses worker and exact admission | Trial reuses worker and exact admission |

Retain A in production. B is the most useful near-term control comparison because it improved realized cold-start lift without a new mechanism. Its higher expiry limits the case for changing the default. If the owner opens DC-05, keep the pooled origin-to-final design as an experimental candidate and require an improvement in both actual dispatched loads and dormant availability. Test lower pool multipliers, verify whether useful freight is leaving on the rostered aircraft, and retain positive service incentives within the shared cap. Use the existing market participation, queue and warehouse controls first. A global organic scale and optional capped uplift are sufficient proposed configuration surfaces for any later implementation.

### Reduced service and recovery

The representative seed-231 mixed fixture ran 14 warm-up and 30 measured days, with a 72% admission ceiling and tighter warehouse capacities at Santiago, Auckland and Liège. All five models completed the same 413 sectors. From day 9 to 20 the fixture dropped a seeded subset of human rotations while retaining their published planning evidence. The recovery interval included three Honolulu–Auckland round trips on the restored reusable service.

| Model | Day-30 meaningful sectors | Payload utilization | Flight margin | Delivered AWBs | Expiries | Profitable financially complete rotations |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 15/40 | 43.63% | 13.25% | 2,335 | 653 | 151/193 |
| B | 16/40 | 43.98% | 14.04% | 2,387 | 708 | 153/193 |
| C | 24/40 | 44.21% | 15.04% | 2,418 | 1,164 | 158/193 |
| D | 14/40 | 15.84% | −153.46% | 855 | 1,089 | 43/193 |
| E | 17/40 | 25.19% | −56.65% | 1,350 | 1,173 | 80/193 |

C improved availability and contribution in this mixed fixture at the cost of 511 additional expiries compared with A. B delivered 52 additional AWBs with 55 additional expiries and a smaller margin gain. That is a better starting point for a bounded follow-on test under the protocol's turnover and administration criteria.

At seed 946, B increased the matched mixed-service margin from 11.84% to 13.08% over 423 sectors. It delivered ten fewer AWBs and had 87 additional expiries. Both seeds show the expiry trade-off, while the delivery outcome depends on the operating roster.

| Model | Peak observed shed occupancy | Typical daily median dwell to delivery | Daily deliveries per 100 waiting AWBs |
| --- | ---: | ---: | ---: |
| A | 71.88% | 61.6 hours | 28.20 |
| B | 73.15% | 60.2 hours | 28.06 |
| C | 72.00% | 56.4 hours | 23.14 |
| D | 71.32% | 28.2 hours | 13.99 |
| E | 71.66% | 28.8 hours | 18.43 |

The 72% ceiling applies at new-tender admission. Later transfers can raise physical occupancy. D and E's dwell figures describe the smaller subset that delivered, alongside lower turnover and many more expiries.

At day 30, A through E held 10, 10, 12, 8 and 10 commercial AWBs, respectively, at a station other than their origin. These counts measure freight still in intermediate custody at the checkpoint. They include cargo that may still have a viable onward movement. Final missed opportunities are assessed from expiries and the recovery departures.

| Measured phase | A contribution | E contribution | A delivered / expired | E delivered / expired |
| --- | ---: | ---: | ---: | ---: |
| Days 1–8 | +$1.880M | −$3.919M | 868 / 58 | 463 / 252 |
| Days 9–20 | +$1.117M | −$1.903M | 395 / 521 | 218 / 603 |
| Days 21–30 | +$1.726M | −$5.162M | 1,072 / 74 | 669 / 318 |

E had 17 of 40 meaningful sectors at day 30, compared with A's 15. Actual payload utilization fell from 43.63% in A to 25.19% in E, and the observed flight margin moved from 13.25% to −56.65%. The three Honolulu–Auckland recovery rotations lost $632,053 in A and $506,265 in E. Both airports had route-compatible freight during parts of the dormant period. The scheduled 777F out-and-back plan needed substantially more compatible freight. The small availability gain and narrower loss on one recovery route were outweighed by wider operating losses.

The broad mixed seed-231 roster completed 774 sectors per model. Its larger aircraft and route mix resulted in lower measured margins. A recorded a 4.26% margin, B 4.62%, and C 5.02%. A delivered 3,749 AWBs with 1,262 expiries. B delivered 3,830 with 1,435 expiries, and C delivered 3,853 with 1,656 expiries. D and E lost $34.39M and $26.23M in flight contribution, respectively. E increased day-30 meaningful availability from A's 31 to 36 of 82 probed sectors, while actual payload utilization fell from 42.20% to 22.93%.

The representative mixed-service study completed 14 warm-up and 30 measured days for every model at seeds 231, 946 and 1619. Each model completed 1,265 sectors across the three seeds. The combined margins and payload percentages use summed revenues, expenses, payload and aircraft allowance.

| Model | Day-three meaningful sectors | Delivered AWBs | Expiries | Payload utilization | Flight margin |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 57/124 | 7,170 | 1,840 | 44.02% | 13.21% |
| B | 59/124 | 7,191 | 2,029 | 44.30% | 13.65% |
| C | 72/124 | 7,293 | 3,315 | 44.05% | 13.34% |
| D | 54/124 | 2,555 | 2,996 | 16.27% | −145.42% |
| E | 63/124 | 4,015 | 3,167 | 25.34% | −56.13% |

At seed 1619, expiries while awaiting onward carriage at an intermediate station numbered 52 in A, 58 in B, 68 in C, 19 in D and 20 in E. The warehouse stock checkpoint separately records freight still in intermediate custody at the end of the window.

B delivered 21 additional AWBs at the cost of 189 additional expiries in the combined mixed-service runs. Its margin gain there was 0.44 percentage points. C delivered 123 more AWBs and added 1,475 expiries. Between the matched cold and mixed results, A remains the production recommendation. A future hybrid trial can compare a smaller independent component while retaining the existing service-profile term and the single origin-to-final opportunity budget.

## Financial reporting definitions

- Known freight revenue is the sum of active DC-FIN-01 AWB effects. Flight revenue also includes existing non-shipment revenue. Expired quotes and declared merchandise values carry no recognized freight income.
- Chargeable kg is the original billed quantity, and recognized interval kg is prorated across posted AWB intervals. Physical freight tonne-kilometres use actual payload and distance. The commercial yield denominators exclude company equipment. Equipment remains in the payload and cube metrics. Holding the physical load constant isolates tariff effects. The separate Native and Interline report columns use recognized effects.
- Scheduled sector profitability uses retained operating cost and revenue, and excludes observations whose commercial amounts are unresolved or whose evidence is missing. Published contribution denominators state that coverage. Zero-charge equipment still contributes physical weight and cube.
- Commodity and commercial origin-to-final group expenses use each carried AWB's gross-weight share of actual sector expense. Report those allocations separately from sector and tail contributions. Empty-sector costs stay with the flight. Frozen pending values are the gap between frozen maxima and active effects on open terms issued during the window. That gap can include service credits. Unfrozen documentary estimates are a separate indicative total.
- Pilot compensation uses the existing profit share and flight-pay routines. Modeled flight expense and payroll are shown individually. Rotation contribution includes empty positioning and uses the completed legs of the same tail.
- The portable scenario file includes live-policy defaults, the documented export-focused Asian overrides, and separate sensitivity inputs. No current private live configuration was available for a separate comparison.

The controlled Milan–Shanghai 777F general-freight case holds 56,107 chargeable kg, 513,006 physical tonne-km and $206,871 in operating costs fixed. Yield moves from $4.9889/kg to $1.8701/kg. The Europe-to-China directional backhaul proxy lowers revenue by $174,987, taking Otto contribution from +$73,042 to −$101,945. On those fixed cost and payload assumptions, the break-even yield is $3.6871/kg. The tariff accounts for the entire effect in this controlled case. The operational replay separately varies actual payload and commodity mix. [Original fixed-load study](impact.md)

### Five same-aircraft Anchorage–Hong Kong rotations

The original five-trip case supplied aggregate figures. Its individual releases were unavailable. The first five consecutive same-tail PANC–VHHH–PANC cycles under the cold seed-231 Model A fixture provide a reproducible comparison with the requested directional settings.

| Five-sector direction | Revenue | Flight expense | Contribution | Payload/allowance |
| --- | ---: | ---: | ---: | ---: |
| PANC–VHHH | $28,483 | $900,003 | −$871,520 | 15,310 / 1,124,500 lb |
| VHHH–PANC | $1,430,427 | $925,942 | +$504,485 | 491,841 / 1,124,500 lb |
| Five complete rotations | $1,458,910 | $1,825,945 | −$367,035 | 507,151 / 2,249,000 lb |
| Prior reported five rotations | $1,416,358 | $1,722,916 | −$306,558 | Unavailable |

Hong Kong exports cover 58% of the opposing sector's loss. In this cold fixture, weak final-destination demand and thin lift combined with the high fixed cost of 777F operations. Higher outbound load, a better-matched aircraft, or additional paid third-market carriage would be needed to close the whole rotation. The separate VHHH–PANC–KCVG technical workflow retains Hong Kong as the commercial origin and verified 22 shipment legs aboard through Anchorage in the Model A cold run. Five Interline AWB legs recognized $7,745.10 on fixed terms. Five unresolved legs remain commercially unknown.

### Expense sensitivity on 30-day seed-231 cold operations

| Hypothetical case | A margin | B margin |
| --- | ---: | ---: |
| Existing expenses | 2.27% | 3.11% |
| Ownership charge at 75% | 5.19% | 6.00% |
| Dry-lease allocation proxy at 60% of ownership charge | 6.94% | 7.73% |
| Fully allocated costs at 90% | 12.04% | 12.80% |
| Fuel price at 125% | −8.35% | −7.41% |
| Low-use ownership allocation at 150% | −3.57% | −2.68% |

The 10% pooled cost reduction brings these cold cases into the indicative margin band with the same payload. The ownership-only cases leave both below the band, and higher fuel turns the contribution negative. FIN-03 should review aircraft costs and commercial allocation separately. Use the recorded sector, per-component cost and manifest information to preserve this comparison.

## SQLite scale and restart

The full-network benchmark loaded 50,000 retained AWBs. Four due stock windows at 32 visits/window increased inventory by 4 AWBs in A and 36 in E. Both runs reopened SQLite connections and verified that repeating the same UTC stock window created zero extra shipments. A's due windows took 0.61–0.80 s including commit, with 0.25–0.33 s CPU. E took 0.82–1.25 s including commit, with 0.34–0.46 s CPU. The retained 24-hour Staff aggregation took 3.91 s in A and 4.31 s in E. Peak process memory was 77–80 MiB. The restart follow-up opened the same 50,000-AWB fixture in a new Python process and also created zero extra shipments when it repeated the already recorded window.

The short-timeout concurrent writer was busy in 4 of 5 probes in A and 6 of 7 in E. These timings overlap other test and replay workers on the same machine. A four-tick synthetic test does not establish a production concurrency budget. A production follow-on should preserve the durable tick clock and bounded origin visit, and confirm normal booking and settlement latency during synthetic and representative staging workloads.

The high-demand stress test retained 50,000 AWBs and ran 12 due stock windows per model at 125% global and 200% other-station participation. It reduced the admission ceiling to 72%, lowered capacity at Santiago, Auckland and Liège, and gave all five models evidence equivalent to three published departures per week on six supported sectors. The hybrid recorded a positive service uplift. Both pool variants admitted substantially more tenders. Each model respected the admission ceiling at every station where stock grew. Six stations started at or above the ceiling and accepted no new freight. Repeating the last window in a fresh process created zero additional AWBs in each case.

| Model | Additional AWBs | Stations accepting freight | Median worker and commit | Median CPU |
| --- | ---: | ---: | ---: | ---: |
| A | 36 | 28 | 943 ms | 527 ms |
| B | 85 | 72 | 1,238 ms | 547 ms |
| C | 37 | 27 | 925 ms | 478 ms |
| D | 219 | 172 | 842 ms | 557 ms |
| E | 219 | 172 | 1,054 ms | 666 ms |

## DC-03B squash compatibility

On upstream `71f4e37`, the latest trial squashed [DC-03B #237](https://github.com/joemcf09/pac-acars/pull/237) at `b7ff7f7350267b4940b638dbb542add7d28fa63a` first and then squashed #238. The two conflicts remain confined to `cargo_orders.py` and `dispatch.py`.

1. In `make_order`, retain the unconditional AWB identity rewrite and exact-manifest validation before the DC-04 admission-only classification and freeze. Read the newly retained AWB document after freezing. Carry forward #237's exact weight and piece count in the receipt and existing repair permissions.
2. Keep both `cargo_manifest` and `commodity_catalog` imports in Dispatch. Keep #237's exact packing, manifest reconstruction and approved repair paths and DC-04's prospective commodity and equipment handling.
3. Keep #237's unresolved and deferred dispositions in the retained settlement and existing authorization. The Staff lane report reads the authoritative unresolved count when present and uses older retained dispositions for earlier operation rows. The original flight receipt remains the source of recorded cost.

The combined trial of DC-04 head `e87c3b5`, at local revision `3bf92a4ff7bb6be1f53efa3a76ae7ac00432e1c2`, passed nine focused test files with the repository runner. They covered the updated outsized Bridge freight approval gate, DC-FIN-01, consolidation, and both DC-03B and DC-04 Chromium checks. #238 remains independently reviewable against its current upstream base.

The seven-day combined-branch replay records Otto's itinerary sequence, source and tail across the verified Anchorage technical stop. Under both feature controls, the original measured technical sectors booked $296,224 at Anchorage and $186,541 on the onward movement. With #237, 11 AWB legs defer freight recognition at Anchorage and the verified onward arrival recognizes $482,765. The latest combined trial reproduced identical flight records and $11,316,634.65 in recognized freight across 133 flights. This isolates the recognition timing change while preserving the full-journey charge and the Interline agreement.
