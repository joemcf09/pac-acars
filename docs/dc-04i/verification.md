# DC-04I verification and economics

The [raw matched evidence](evidence/matched-32-day-awbs.tar.gz) and [machine-readable summary](evidence/matched-32-day-summary.json) compare merged upstream `1a63c8a` with the DC-04I commercial changes. The two labeled seeds use the same representative timetable, empty starting cargo inventory, 150,000 lb/day VHHH target, 100% North American allocation, tariffs, aircraft limits, maintenance and costs. Each arm completed 128 dedicated sectors and 501 background flights per seed. The cohorts use 32 stocking days and a two-day delivery runout. The reproduced baseline matches the retained PR #247 results. No forced empty returns or operational subsidies were added.

| Result | 231 baseline | 231 candidate | 946 baseline | 946 candidate |
| --- | ---: | ---: | ---: | ---: |
| VHHH North American admissions, lb | 4,374,067 | 4,719,044 | 4,651,587 | 4,876,425 |
| Delivered, lb | 2,177,134 | 2,119,009 | 2,257,861 | 2,084,438 |
| Expired and withdrawn, lb | 1,853,623 | 2,232,909 | 2,081,696 | 2,401,985 |
| Still open, lb | 343,310 | 367,126 | 312,030 | 390,002 |
| KCVG share of admissions | 67.8% | 64.9% | 66.1% | 64.8% |
| KCVG late delivered, lb | 1,701,548 | 0 | 1,681,356 | 0 |
| KCVG all delivered, lb | 2,100,563 | 1,887,573 | 2,152,328 | 1,882,692 |
| KCVG expired, lb | 621,197 | 931,413 | 740,872 | 1,010,476 |
| KLAX all delivered, lb | 31,133 | 114,783 | 27,360 | 91,314 |
| PANC–VHHH empty legs | 11 | 6 | 11 | 6 |
| Dedicated direct contribution | −$1,411,569 | −$3,023,694 | −$2,009,956 | −$2,395,436 |
| Dedicated fully allocated contribution | −$5,588,209 | −$7,200,334 | −$6,186,596 | −$6,572,076 |
| Background flight contribution | $14,793,891 | $14,484,065 | $14,233,421 | $14,093,535 |
| Fixture-wide lease cash | −$4,560,000 | −$4,560,000 | −$4,560,000 | −$4,560,000 |
| Treasury bridge difference | $0 | $0 | $0 | $0 |

The new priority brings newer, still-timely freight forward. Origin dwell was already the primary clock at KCVG. More of the oldest freight expired instead of being rescued late, and total delivery fell by 58,125 and 173,423 lb despite better KLAX delivery. The candidate therefore improves promise fulfillment for the shipments it carries and worsens total service on this fixed network. The capacity correction removes duplicate ordinary uplift across markets sharing the same through departure. KCVG still has the only dedicated mainland unload in Scenario B and aptly remains the largest endpoint. A lower late-delivery figure alone is insufficient grounds for activation.

The ledger shows both the costs and the trade-off. Seed 231 lost about $1.37M of outbound contribution and incurred about $303k additional loss on KCVG–PANC. Seed 946 lost about $970k outbound and gained about $585k across the two return sectors. Candidate average outbound weight utilization fell to 33.4% and 34.6%. The fixed replay contains no extra crew availability or extra truck movements to improve these results. Keep production settings subject to owner review.

## Break-even with observed yields

Each sector's revenue remains recorded at its recognition point. VHHH–PANC earns no standalone revenue for traffic retained aboard, so evaluate the outbound commercial pair together. The break-even values below hold measured costs, recognized revenue per transported pound and the route mix fixed. They represent a sensitivity to physical payload and do not credit the same AWB twice. The fully allocated and treasury figures retain the existing allocation and actual fixture lease postings separately.

| Candidate average | Seed 231 | Seed 946 |
| --- | ---: | ---: |
| VHHH through payload | 97,944 lb | 101,444 lb |
| VHHH outbound mean weight / volume utilization | 33.4% / 30.6% | 34.6% / 32.1% |
| Commercial outbound pair revenue / cost | $419,543 / $315,265 | $435,557 / $315,646 |
| Outbound pair break-even payload | 73,600 lb | 73,516 lb |
| KCVG–PANC actual / break-even payload | 54,328 / 76,536 lb | 55,597 / 73,495 lb |
| PANC–VHHH actual / standalone break-even payload | 11,120 / 86,904 lb | 10,638 / 89,112 lb |
| PANC–VHHH required to break even across the complete rotation at all other observed sector results | 54,816 lb | 46,139 lb |
| Direct loss per complete rotation | $94,490 | $74,857 |

The final Pacific leg earns about $2.16/$2.11 per gross pound at the observed mix. The complete rotation needs about 35,500–43,700 additional paying pounds on that leg alone at those realized yields, with unchanged costs. A spare aircraft restores flights when scheduled maintenance grounds a trunk tail. It does not fix directionality, insufficient current return freight, or the opportunity cost of the extra tail. Dedicated route results exclude background profitability. Both arms reconcile retained cargo without treating technical landings as delivery.

## Reproduction

On each arm run `python tools/otto_corridor_replay.py --scenario B --seed 231 --days 32 --output <fresh-isolated-output.json>` and repeat with seed 946. Candidate-only reporting fields introduced after the 32-day runs are available in the long-run evidence. The same stock and dispatch changes are included in both the 32-day candidate and the subsequent long runs. Review the feasibility and financial limits in the [audit](audit.md).

The 500-hour A-check limit reduces a nominal 90-day daily schedule to 32 departures when two fresh tails alternate and neither is returned from maintenance. With 31.8 block hours per completed rotation, 90 rotations require about 2,862 block hours. Two tails can cover the timetable if each is checked and returned to service roughly twice over the window. The catalogue's default four-hour scheduled A-check downtime would nominally fit within the 9 h 02 min between duties; approval, maintenance staffing, location capability and unscheduled findings must also fit. A third eligible tail covers one tail unavailable while the other operates the return sequence. The checked-in fixture shows two 747-8Fs, one at KCVG and one at VHHH. A spare is an availability requirement, not verified inventory or an authorized repositioning flight. Human feeder duty in the mixed case is rostered separately from the automated trunk.

### Where the additional expiry occurred

Uncollected North American freight expired at VHHH in the amount of 1,307,472 → 1,853,856 lb and 1,554,431 → 2,067,216 lb for seeds 231 and 946. Expiry after a VHHH flight fell from 546,151 to 379,053 lb and from 527,265 to 334,769 lb. This separates the larger origin backlog from the improvement in forwarding freight that actually left Hong Kong. Network-wide VHHH-origin North American late delivery fell from 1,755,321 to 17,738 lb and from 1,776,169 to 19,205 lb. Final delivery and total expiry remain the deciding figures for comparing service quality.

### Reverse custody and inventory check

In a read-only checkpoint of the wider-catalogue Scenario B, the 32 KCVG departures carried 42,820 lb with final destination VHHH. Twenty-seven had no such cargo aboard or recorded at the station at departure. The 32 PANC–VHHH departures carried 255,327 lb with final destination VHHH. Fifteen had no such cargo aboard or recorded at the station at departure. The reconstruction found no unselected Hong Kong-final pounds in an on-hand waiting state at those actual releases. The rest of the Pacific return payload included other finals and commercial origins. These are departure observations, not full-day availability or implicit eligibility for every Asian destination. They support genuine local reverse supply and timing limits rather than a blanket release rejection of Hong Kong cargo. [Reverse release observations](evidence/reverse-scenario-B-231.json)

At the 2026-12-12 02:30 UTC checkpoint, the six named warehouses' physical, available and admission weights reconciled. LIMC held 269,802 lb, HAAB 18,474 lb and KONT 16,925 lb. KSJC, EGKK and YBBN were empty in that fixture. This checkpoint found no unmatched reservations at those six virtual locations. The last durable worker cycle visited 32 origins, created two AWBs and withdrew six. It was a simulated database only. [Warehouse observation](evidence/scenario-b-warehouse-observation.json)
## Full 90-day simulation matrix

All cases used seed 231, the wider catalogue, the same operating rates and the standard release and maintenance rules. A used a Basic-only background timetable. B used one Otto trunk. C retained human feeder and Pacific operations. G tested simultaneous 747-8F services to Cincinnati and Ontario on checked-in eligible aircraft types. D included an isolated qualification override on the Los Angeles routing and is a sensitivity only. The fixtures prepositioned the modeled rotation tails and left them grounded when maintenance became due. These were simulated services and synthetic starting inventories.

| Case | Dedicated VHHH departures | Departures held | VHHH NA admitted lb | Delivered lb | Delivered late lb | Expired lb | Open lb | Dedicated contribution | Background contribution |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Basic-only catalogue | 0 | 0 | 8,485,132 | 2,212,961 | 39,837 | 6,127,529 | 144,642 | $0 | $59,862,717 |
| One daily 747-8F rotation | 32 | 58 | 7,463,454 | 2,313,182 | 29,574 | 4,979,222 | 171,050 | −$3,263,135 | $63,710,310 |
| Mixed human and Otto network | 32 | 58 | 11,126,347 | 5,515,947 | 75,206 | 5,400,141 | 210,259 | −$4,190,023 | $60,712,347 |
| KCVG and KLAX through services (qualification sensitivity) | 68 | 112 | 9,362,444 | 4,349,758 | 43,545 | 4,770,192 | 242,494 | −$8,913,006 | $63,884,375 |
| KCVG and KONT through services (eligible types) | 68 | 112 | 9,073,700 | 4,109,285 | 29,660 | 4,687,788 | 276,627 | −$8,068,985 | $62,244,043 |

The backhaul and destination figures below refer to actual receipts or transport, as labeled. They do not add the weight of a technical transit to the same AWB’s final delivery. The full machine-readable file retains per-sector gross payload, weight and volume utilization, origin–destination balances, realized chargeable-kilogram yield by commodity and market, recorded costs and the warehouse custody summary. Treasury reconciliation has zero unexplained difference in each run.

| Case | Dedicated aircraft | KCVG / KLAX / KONT share of NA receipts | Total dedicated payload across sectors lb | Empty VHHH-bound returns | Dedicated revenue | Dedicated operating cost | Dedicated allocated contribution |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Basic-only catalogue | 0 | 35.9% / 0.5% / 0.3% | 0 | 0 | $0 | $0 | $0 |
| One daily 747-8F rotation | 2 | 29.5% / 4.8% / 0.0% | 8,472,693 | 4 | $16,692,581 | $19,955,716 | −$7,439,775 |
| Mixed human and Otto network | 2 | 16.7% / 1.2% / 0.0% | 7,932,398 | 8 | $15,736,274 | $19,926,297 | −$8,955,687 |
| KCVG and KLAX through services (qualification sensitivity) | 4 | 20.8% / 27.6% / 2.4% | 16,658,786 | 26 | $30,852,061 | $39,765,067 | −$17,815,238 |
| KCVG and KONT through services (eligible types) | 4 | 20.7% / 2.3% / 28.3% | 17,396,720 | 25 | $31,764,662 | $39,833,647 | −$16,976,283 |

[90-day scenario summary](evidence/network-90-day-summary.json) · [Raw scenario archives](evidence/network-90-day-awbs.tar.gz)

Reproduce the four operational cases with `--scenario A --basic-only`, `--scenario B --catalogue`, `--scenario C --catalogue` and `--scenario G --catalogue`. Use `--scenario D --catalogue` only for the qualification sensitivity. Pass `--seed 231 --days 90 --output <fresh-isolated-output.json>` for each.


The eligible two-market case demonstrates that access to a second real unload can spread receipts organically. KCVG accounted for 20.7% and KONT 28.3% over the 90-day run. The two-market test needed four synthetic positioned aircraft, and the checked-in catalogue still shows two. Both two-market cases started 68 departures and completed 66 rotations. Two additional departures in each flew the first sector and then held at PANC when the next release could not clear aircraft availability. Their first-sector costs remain in the dedicated result. The candidate earns positive outbound contribution in the matched 32-day scenarios, but none of the dedicated 90-day cases pays for its complete operation. The mixed fixture delivered the most freight, with $5.24M of recorded human pay across its background roster and a $4.19M dedicated operating loss. A like-for-like staffed roster and actual maintenance return-to-service are prerequisites for a release decision.

Across the five 90-day cases, signed lease cash is recorded separately at −$18.60M, −$18.54M, −$22.50M, −$22.44M and −$22.44M in table order. Because the background fleet differs between scenarios, this is fixture-wide cash. The measured single trunk requires one dispatch per day supported by four sector releases and about 31 h 48 min of block time over the duty cycle. A staffed substitute would require separately verified crew coverage. The integrated simulation supplies no live pilot availability or maintenance signoff. The final evidence therefore supports staging review and procedure testing, while dedicated daily profitability remains unproven.

The 32-day and 90-day runs use the same commercial allocation and load-priority implementation. Later browser, station-count and custody-display changes leave the replay's conservative admission, tariffs, fuel, maintenance release logic and settlement calculations in place. The seven-station AWB drilldown was exercised separately against an isolated read-only checkpoint. No source for the actual production PAC1002 exclusions or production warehouse holds was available.
