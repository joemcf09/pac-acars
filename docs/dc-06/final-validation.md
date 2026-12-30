# DC-06 final validation

## Frozen comparison

| Item | Validation input |
| --- | --- |
| Upstream A | `a494a22bb4ad70fde1e4d939e24161356eb25b90` |
| Candidate B | `366b832082e02cf38e2d5b04a6ece64b5e41bd3d` |
| Validation fixture | `dc06-final-v1` for the Basic roster and `dc06-final-v2-mixed` for the mixed roster |
| Measured network window | 10 November 2026 UTC through 7 February 2027 UTC, 14 warm-up days and 90 measured days |
| Replications | Seeds 231, 947 and 1619, paired in the Basic and mixed rosters |
| Demand | Shared upstream balanced background policy and existing directional model. The tracked network profile sets no strategic airport targets. |
| Dispatch | Unified Persistent Cargo and ULD volume loading on, B uses the existing 45% spot target, both arms use existing routing |
| Economics | The existing DC-04 commodity and tariff controls are enabled in both arms, with common $3.25/gal network fixture fuel and tracked fleet cost profiles |
| Starting stock | Fresh isolated database and empty commercial inventory, followed by matched warm-up and the runner's fixed weekly synthetic Bridge intake |
| Aircraft | Tracked aircraft types on matched tail duties, deterministic initial maintenance counters, expanded enforcement and native facilities |

GitHub `main` advanced during the original runs from `35b7c43132968253a05f2667192aef1ad59b3480`. PR #268 reconciled the arrivals from [SB-01](https://github.com/joemcf09/pac-acars/pull/269) and [ADM-03](https://github.com/joemcf09/pac-acars/pull/262) at `366b832082e02cf38e2d5b04a6ece64b5e41bd3d`. The preliminary loadsheet retains the upstream reviewed-payload and fuel preview before the existing DC-06 warehouse steps. The merge keeps the resolved SimBrief behavior and the existing departure capture rules. The original frozen candidate `a9e9be2eb1d9a422b98acc610c114884320401a1` stays pinned for the earlier evidence.

The application code comes from separate pinned worktrees. The same offline instrumentation records both arms. No owner-authorized operating snapshot was available, so the catalogue and synthetic schedules define the workload. FAF and T-100 remain offline. [Corrective screening](corrective-ablation.md)

The two network rosters publish the tracked catalogue and fly the existing paired, regional, domestic trunk and international duties. The Basic roster publishes flexible services, including infrequently flown sectors. The mixed roster publishes dated departures alongside eight fixed flexible duty pairs covering feeders, domestic trunks and international routes. Both legs and the designated equipment are flexible for those pairs. The other sectors retain their original timetable modes. A seeded whole-duty pilot attendance sample removes a share of closed human outbound and backhaul duties symmetrically. The tail choices, clocks and remaining complete duty intentions are matched within each pair. Stocking retains PAC's actual clock-based demand streams. The seed changes the pilot attendance, operating assignments and initial maintenance histories. The replay drives application packing, reservation, movement, settlement and maintenance services directly. Separate acceptance fixtures exercise the HTTP pilot and Otto paths.

Expanded maintenance stays enabled. The replay applies the existing dispatch checks before accepting a sector, forecasts remaining access to eligible facilities, and uses native initiation, reservation, induction and release transitions for local visits. Calendar and flight-hour limits, facility capacities and visit durations come from the tracked default program. A tail without a valid local recovery path is recorded with its actual availability and dispatch reason. The fixed network roster preserves tail continuity on the planned duty and does not model an independent staff ferry scheduler. The daily Pacific fixture separately exercises reserve-tail selection and native Otto hold recovery. These fixtures model no random accident or damage process.

The daily 747 uses the tracked VHHH–PANC–KCVG–PANC–VHHH programme. Anchorage is a technical stop in both directions. The tracked PANC–KLAX and KLAX–PANC routes (`PAC7009` and `PAC1470`) exclude the B747-8F. The fixture keeps this eligibility, and the KLAX station column records the resulting absence of 747 activity for this duty.

## Measurement definitions

Commercial completions are economic arrival records in the period. Planned offers use the scheduled departure window and are reported separately because an operation can cross a period boundary. Empty commercial flights have zero net commercial weight. The network roster has no deliberate empty commercial requests. The controlled pilot fixture tests the explicit empty option, and the network audit reports positioning separately. Equipment tare is part of the gross payload equation. Dated and Basic sectors are classified against their actual timetable occurrences. Inventory age, on-hand freight and warehouse pressure are daily snapshots. Within each matched pair, mean occupancy includes the same union of warehouse stations across both arms and all three periods, with zero occupancy where a station has no freight that day. The independent warehouse dwell measure uses completed stays from intake or unloading to the next physical departure. It excludes continued custody through a technical stop and still-open stays. Final freight weight and shipments count their first final event once. Warehouse transfer arrivals exclude retained same-aircraft technical custody. Beyond-deadline inventory awaiting onward lift is reported as stranded at the cutoff.

Network daily turnover measures final deliveries as a percentage of that day's delivered and waiting AWBs combined. Pacific station turnover uses physical departures per day divided by mean sampled on-hand AWBs. Revenue excludes ULD tare. Net and gross weight utilization use the same allowed gross payload denominator. Volume and occupied ULD positions are measured against compatible aircraft capacity.

Recorded operating contribution is the finance report for the same UTC ledger window. Sector costs and fully allocated flight economics retain their own reconciliation basis. The fleet sensitivity shows modeled calendar ownership and dry-lease costs with embedded flight ownership removed. It also retains a separate road delivery cost estimate for existing road commitments. Each full period and each 30-day period gets its own treasury audit. The preceding 90-day combined-candidate and shorter corrective screening remain preserved as separate evidence.

## Network replay results

A → B denotes upstream → departure-backed. Net load in the per-seed tables is net freight divided by the total allowed gross payload over completed commercial sectors. The raw and audit archives also report the sector-level median and distribution. Each 30-day row is its own operating window.

### Basic-dominant

| Seed | Planned | Completed | Unintended empty | Maintenance holds | Median eligible lb | Net load | Final AWBs | On time | Contribution |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 231 | 3,024 → 3,024 | 2,334 → 2,334 | 30 → 21 | 152 → 152 | 99,144 → 100,215 | 49.98% → 50.68% | 13,429 → 13,769 | 79.63% → 79.34% | $40.19M → $43.91M |
| 947 | 2,926 → 2,926 | 2,298 → 2,298 | 25 → 16 | 148 → 148 | 97,822 → 99,652 | 50.07% → 50.95% | 12,907 → 13,362 | 78.82% → 79.49% | $37.67M → $42.22M |
| 1619 | 3,002 → 3,002 | 2,269 → 2,269 | 29 → 13 | 194 → 194 | 101,978 → 100,599 | 51.77% → 52.06% | 13,023 → 13,158 | 79.20% → 79.58% | $45.26M → $47.13M |

| Seed | Measured days | Final AWBs | Expired | Transfer arrivals | Overdue on hand | End stock | Inventory age | Peak station occupancy | Contribution |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 231 | 1–30 | 4,915 → 5,074 | 2,404 → 2,378 | 607 → 549 | 97 → 104 | 700 → 710 | 37.2 h → 37.2 h | 89.27% → 89.58% | $13.89M → $14.93M |
| 231 | 31–60 | 4,402 → 4,501 | 2,460 → 2,416 | 512 → 548 | 105 → 90 | 674 → 629 | 37.8 h → 38.5 h | 87.41% → 91.47% | $12.96M → $14.26M |
| 231 | 61–90 | 4,112 → 4,194 | 2,460 → 2,346 | 500 → 484 | 113 → 111 | 670 → 646 | 39.2 h → 39.0 h | 86.36% → 86.47% | $13.35M → $14.72M |
| 947 | 1–30 | 4,684 → 4,765 | 2,394 → 2,418 | 619 → 547 | 106 → 102 | 677 → 674 | 38.0 h → 37.8 h | 89.24% → 89.20% | $14.39M → $15.04M |
| 947 | 31–60 | 4,254 → 4,433 | 2,320 → 2,357 | 569 → 541 | 90 → 95 | 634 → 638 | 38.5 h → 37.5 h | 88.29% → 89.99% | $12.52M → $14.43M |
| 947 | 61–90 | 3,969 → 4,164 | 2,416 → 2,345 | 516 → 494 | 102 → 103 | 669 → 653 | 38.8 h → 38.8 h | 89.47% → 87.82% | $10.76M → $12.74M |
| 1619 | 1–30 | 4,712 → 4,749 | 2,528 → 2,496 | 592 → 591 | 96 → 105 | 666 → 663 | 38.0 h → 38.5 h | 87.98% → 92.28% | $15.78M → $16.27M |
| 1619 | 31–60 | 4,329 → 4,376 | 2,426 → 2,424 | 519 → 509 | 99 → 92 | 685 → 692 | 39.2 h → 38.2 h | 89.46% → 91.81% | $14.58M → $15.41M |
| 1619 | 61–90 | 3,982 → 4,033 | 2,435 → 2,408 | 503 → 481 | 130 → 126 | 642 → 632 | 39.5 h → 39.0 h | 85.19% → 88.37% | $14.90M → $15.45M |

### Mixed

| Seed | Planned | Completed | Unintended empty | Maintenance holds | Median eligible lb | Net load | Final AWBs | On time | Contribution |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 231 | 3,024 → 3,024 | 2,482 → 2,482 | 35 → 10 | 152 → 152 | 96,648 → 102,312 | 49.16% → 50.94% | 14,918 → 15,404 | 82.24% → 83.33% | $38.21M → $46.01M |
| 947 | 2,926 → 2,926 | 2,448 → 2,448 | 30 → 18 | 148 → 148 | 95,131 → 98,967 | 49.19% → 50.57% | 14,375 → 14,612 | 82.95% → 83.07% | $35.22M → $40.43M |
| 1619 | 3,002 → 3,002 | 2,439 → 2,439 | 34 → 8 | 194 → 194 | 99,950 → 101,925 | 50.01% → 51.35% | 14,432 → 14,771 | 83.41% → 84.09% | $39.79M → $45.32M |

| Seed | Measured days | Final AWBs | Expired | Transfer arrivals | Overdue on hand | End stock | Inventory age | Peak station occupancy | Contribution |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 231 | 1–30 | 5,365 → 5,583 | 2,436 → 2,389 | 753 → 875 | 97 → 110 | 687 → 705 | 36.5 h → 36.2 h | 90.39% → 91.20% | $13.38M → $16.45M |
| 231 | 31–60 | 4,883 → 5,075 | 2,505 → 2,556 | 646 → 726 | 115 → 104 | 717 → 686 | 37.5 h → 37.5 h | 87.25% → 85.84% | $11.97M → $15.04M |
| 231 | 61–90 | 4,670 → 4,746 | 2,682 → 2,687 | 601 → 766 | 115 → 124 | 729 → 718 | 38.8 h → 38.0 h | 86.27% → 86.31% | $12.86M → $14.52M |
| 947 | 1–30 | 5,046 → 5,166 | 2,519 → 2,529 | 750 → 817 | 116 → 101 | 688 → 688 | 36.5 h → 37.2 h | 89.75% → 90.66% | $13.40M → $15.25M |
| 947 | 31–60 | 4,784 → 4,866 | 2,686 → 2,654 | 711 → 827 | 103 → 96 | 695 → 683 | 38.2 h → 38.2 h | 88.86% → 86.52% | $11.49M → $12.95M |
| 947 | 61–90 | 4,545 → 4,580 | 2,749 → 2,832 | 643 → 774 | 117 → 116 | 704 → 702 | 39.0 h → 39.0 h | 88.81% → 86.69% | $10.34M → $12.24M |
| 1619 | 1–30 | 5,129 → 5,268 | 2,576 → 2,569 | 731 → 864 | 103 → 93 | 668 → 660 | 37.2 h → 37.0 h | 88.33% → 86.00% | $12.68M → $15.30M |
| 1619 | 31–60 | 4,780 → 4,915 | 2,566 → 2,575 | 622 → 733 | 77 → 87 | 703 → 679 | 37.0 h → 37.0 h | 89.33% → 87.89% | $13.40M → $15.01M |
| 1619 | 61–90 | 4,523 → 4,588 | 2,677 → 2,703 | 593 → 700 | 123 → 113 | 697 → 644 | 38.2 h → 39.2 h | 86.70% → 85.00% | $13.71M → $15.01M |

### Utilization and contribution by seed

| Roster | Seed | Median sector net load | Gross utilization | Cube utilization | Occupied ULD positions | Contribution per sector | Contribution per block hour |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Basic | 231 | 64.57% → 64.85% | 54.32% → 55.10% | 44.27% → 45.03% | 73.04% → 74.41% | $17,219 → $18,814 | $3,875 → $4,234 |
| Basic | 947 | 63.85% → 64.20% | 54.41% → 55.36% | 44.46% → 45.10% | 72.56% → 73.92% | $16,392 → $18,371 | $3,751 → $4,203 |
| Basic | 1619 | 65.39% → 64.94% | 56.24% → 56.58% | 46.04% → 46.19% | 74.16% → 75.03% | $19,947 → $20,770 | $4,624 → $4,815 |
| Mixed | 231 | 62.60% → 62.96% | 53.45% → 55.37% | 43.29% → 44.59% | 73.20% → 75.90% | $15,394 → $18,536 | $3,376 → $4,065 |
| Mixed | 947 | 61.86% → 62.28% | 53.48% → 54.97% | 43.27% → 44.35% | 73.07% → 75.05% | $14,386 → $16,518 | $3,195 → $3,668 |
| Mixed | 1619 | 63.99% → 63.58% | 54.36% → 55.83% | 44.27% → 45.21% | 73.66% → 75.96% | $16,316 → $18,582 | $3,652 → $4,159 |

### Roster totals and sustainability

| Metric over three replications | Basic-dominant | Mixed |
| --- | ---: | ---: |
| Commercial sectors in both arms | 6,901 Basic | 2,487 Basic and 4,882 dated |
| Unintended empty commercial sectors | 84 → 50 | 99 → 36 |
| Direct maintenance holds in both arms | 494 | 494 |
| Completed positioning sectors | 5 → 5 | 0 → 0 |
| Net load factor, fleet payload-weighted | 50.59% → 51.22% | 49.45% → 50.95% |
| Net load factor, mean across sectors | 58.70% → 59.13% | 57.95% → 58.84% |
| Gross payload utilization | 54.97% → 55.67% | 53.76% → 55.39% |
| Net load on closed two-sector duties, outbound | 44.67% → 45.36% | 43.04% → 45.49% |
| Net load on closed two-sector duties, return | 57.02% → 57.64% | 56.08% → 56.59% |
| Unique final deliveries | 39,359 → 40,289 | 43,725 → 44,787 |
| Unique delivered freight | 361.06M → 367.84M lb | 388.89M → 395.81M lb |
| Delivered by promise | 79.22% → 79.47% | 82.86% → 83.50% |
| Organic intake | 60,807 → 60,678 AWBs | 66,941 → 66,176 AWBs |
| Departure-backed intake | 0 → 758 AWBs | 0 → 1,907 AWBs |
| All-source admitted net freight | 543.29M → 545.63M lb | 582.30M → 589.90M lb |
| Expired AWBs | 21,843 → 21,588 | 23,396 → 23,494 |
| Physical warehouse transfer arrivals | 4,937 → 4,744 | 6,050 → 7,082 |
| AWBs with multiple transfers | 636 → 599 | 901 → 1,021 |
| Overdue on hand at the cutoff | 345 → 340 | 355 → 353 |
| Overdue after transfer at the cutoff | 73 → 71 | 67 → 78 |
| Closing warehouse inventory | 1,981 → 1,931 AWBs | 2,130 → 2,064 AWBs |
| Closing warehouse freight | 17.26M → 16.69M lb | 17.94M → 17.39M lb |
| Recognized revenue | $559.82M → $570.38M | $600.77M → $620.11M |
| Recorded operating expense | $436.70M → $437.13M | $487.55M → $488.35M |
| Recorded operating contribution | $123.12M → $133.26M | $113.22M → $131.76M |
| Modeled result with calendar ownership | $12.70M → $22.99M | $5.18M → $23.79M |
| Modeled result with dry-lease calendar rent | −$12.91M → −$2.62M | −$20.44M → −$1.83M |
| Existing road feeder cost sensitivity | $2.23M → $2.26M | $2.70M → $2.67M |
| Profitable closed duties | 2,713 → 2,772 | 2,848 → 2,937 |

The Basic roster completed 5,487 human and 1,414 Otto commercial sectors in each arm. The mixed roster completed 5,854 human and 1,515 Otto sectors in each arm. Basic logged 140 completed maintenance visits and 1,750 hours from induction to completion over the measured windows. Mixed logged 146 and 1,774 hours. These counts exclude open work orders at the cutoff. Each arm had the same maintenance outcomes in each pair. The archives distinguish direct maintenance holds from subsequent missed legs, which can follow a hold, unavailable tail or incomplete predecessor.

Together the six paired replications completed 14,270 commercial sectors per arm. Operating contribution rose by $28.68M, or 12.1%. Unintended empty sectors fell from 183 to 86, unique final deliveries rose from 83,084 to 85,076, and on-time delivery improved from 81.14% to 81.59%. Final deliveries and contribution increased in all 18 matched 30-day windows. The candidate's organic intake was slightly lower in both rosters. It generated 758 Basic and 1,907 mixed departure-backed AWBs, with 4.53M and 12.66M lb captured out of 16.39M and 30.77M lb of modeled supplemental offers. The uncaptured opportunities total 11.86M and 18.11M lb respectively. Intake itself earns zero transport revenue. Existing custody and settlement records support the increase.

| Roster | B advantage, days 1–30 | B advantage, days 31–60 | B advantage, days 61–90 |
| --- | ---: | ---: | ---: |
| Basic-dominant | +$2.18M, +277 final AWBs | +$4.05M, +325 final AWBs | +$3.91M, +328 final AWBs |
| Mixed | +$7.55M, +477 final AWBs | +$6.13M, +409 final AWBs | +$4.86M, +176 final AWBs |

The mixed uplift narrowed in each window and remained positive in the last 30 days. Mixed expiry changed by −44, +28 and +114 across the three windows, respectively. B delivered more on time in each mixed pair, while the final number of overdue transferred shipments rose by 11 across the roster. The Basic roster ended with 255 fewer expiries, and the final 30 days accounted for 212 of that reduction. Both rosters ended with less warehouse stock in every pair. Mean station occupancy over 90 days was 5.60%–5.78% in the Basic candidate and 5.75%–5.82% in the mixed candidate. Actual median warehouse dwell held at 41.5 hours in all Basic B replications and was 35.0–35.5 hours in mixed B, down from 37–38 hours in mixed A. The busiest sampled station reached 92.28% in Basic B and 91.20% in mixed B. Mean daily turnover improved in every seed, from 17.31%–17.63% to 17.54%–18.03% in Basic and from 18.30%–18.77% to 18.51%–19.35% in mixed.

All 339 mixed departure-backed expiries occurred after transfer. The VHHH–RCTP onward lane accounted for 208. Seven had no completed onward flight in time, 156 had too little remaining gross payload on every observed timely sector, and 45 had some gross room on at least one sector. The gross room check does not establish ULD, cube, handling or prioritization compatibility. The lane's median payload allowance was 43,900 lb. Its median eligible pool was 89,783–102,428 lb across the three seeds and median gross utilization was 92.05%–93.91%. This is a localized onward capacity issue to observe in staging. The replay used the existing rules for air and road routing. [Onward capacity diagnosis](final-onward-capacity.json)

The fleet sensitivities retain identical tail types and capital assumptions within each pair. Both network rosters still show a calendar dry-lease loss. Sector fuel, crew, maintenance, ownership, landing and navigation costs matched within each roster total. Recorded sector handling rose by $0.27M for Basic and $0.73M for mixed. The modeled road charges cover existing commitments. The audit includes revenue, margin, expense, road costs, net and gross loading, cube, ULD positions, distribution, completed duty economics, misses and inventory by seed and period.

Each of the 12 independent ledgers reconciled over the full 90 days and the three separate 30-day windows. All 48 treasury differences were zero. The checks found zero duplicate final deliveries, duplicate flight movements, overlapping settlement coverage, settlements above frozen AWB value, finished AWBs with open reservations, inconsistent departure awards or repeated transfer stations. [Independent audits and configuration](final-network-audit.json.gz) · [Twelve replay archives and tail records](network-replays/)

## Dated-heavy sensitivity

The original mixed fixture for seed 231 completed 2,474 dated sectors and 26 Basic sectors in each arm. It remains a separate sensitivity because fewer than two percent of its flown sectors used Basic. The corrected mixed fixture retains the original intended clocks and equipment for its flexible pairs. A matched four-day check completed 83 dated sectors and 38 Basic sectors in each arm before the longer runs began.

In the dated-heavy pair, operating contribution increased from $37.61M to $46.19M. Unique final deliveries rose from 14,930 to 15,375, and on-time delivery rose from 83.54% to 84.51%. Warehouse transfers rose from 2,284 to 2,821. Expiry rose from 7,773 to 7,831. All 212 expired departure-backed AWBs reached an intermediate warehouse. For 100 of them, the ledger showed no subsequent flight on the direct onward sector that arrived before the promise expired. The other 112 remained in the warehouse despite observed onward flights. That check establishes physical service, separate from a reserved or compatible load position. The candidate's most frequent expired flows were PANC–WSSS–OMDW and traffic via VHHH to RCTP. Both treasuries reconciled and neither arm recorded a repeated transfer station. [Independent dated-heavy audit](final-dated-heavy-sensitivity.json.gz)

## Daily VHHH–PANC–KCVG 747-8F service

All four cases were repeated against the reconciled revisions. Their independent audits reproduced the original flight, maintenance, warehouse, delivery, financial and treasury results. The archive retains both sets of replay records with their exact runtime references.

Each case scheduled 90 daily departures from VHHH. Two operating tails covered 88 round trips in each arm. At 03:00 UTC on 4 and 30 December, one tail was still committed in KCVG and the other could not take the duty from VHHH under the maintenance dispatch limits. The third tail covered exactly those two launches in both arms. Native maintenance completed eight visits and 60 hours of downtime with two tails, and nine visits and 78 hours with three. Each case recorded six release retries. The result supports two tails for most departures and a third to cover the full daily programme under the tested schedule and maintenance conditions.

| Arm and fleet | Complete round trips | Sectors | Profitable round trips | Revenue | Flight costs | Recorded rotation contribution | Calendar ownership result | Dry-lease result |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A, two tails | 88 | 352 | 0 | $0.12M | $60.82M | −$60.70M | −$56.16M | −$56.01M |
| B, two tails | 88 | 352 | 78 | $73.90M | $62.70M | $11.20M | $15.74M | $15.89M |
| A, three tails | 90 | 360 | 0 | $0.12M | $62.20M | −$62.08M | −$60.19M | −$59.97M |
| B, three tails | 90 | 360 | 80 | $75.55M | $64.12M | $11.42M | $13.31M | $13.53M |

The 90-day modeled capital or rent per tail is $2.88M owned or $2.81M dry-leased, including the reserve. Calendar figures replace the recorded sector ownership charge with these fleet-wide costs. The underlying operating, inventory and custody records are from the isolated synthetic service. The operating comparison follows all 90 launch windows to complete settlement. The treasury audit still closes at the measured UTC cutoff.

With three tails, B carried 8.82M net lb on VHHH–PANC at 33.47% of payload allowance and kept it aboard for PANC–KCVG, where utilization was 33.23%. The return carried 8.85M net lb at 33.33% utilization on both sectors, again with continuous custody at PANC. At the measured cutoff, B had 1,061 unique final deliveries to KCVG and 1,095 to VHHH. All 2,156 were on time, and 11 AWBs expired. A had five final deliveries, all on time, and 12 expiries. The financial and custody audit reconciled all four cases and found zero duplicate movements or overlapping settlement effects.

| Station | A mean AWBs, three tails | B mean AWBs, three tails | A warehouse departures | B warehouse departures | B last sample |
| --- | ---: | ---: | ---: | ---: | ---: |
| VHHH | 0.12 | 11.90 | 2 | 1,061 | 105,795 lb |
| PANC | 0.36 | 0.37 | 0 | 0 | 0 lb |
| KCVG | 0.12 | 0.08 | 3 | 1,095 | 0 lb |
| KLAX | 0.00 | 0.00 | 0 | 0 | 0 lb |

The three-tail B turnover ratio was 0.99 warehouse departures per day per AWB in sampled inventory at VHHH. At KCVG it was 156.43 because many intake and loading events occurred between snapshots and average on-hand stock was 0.08 AWBs. No duty freight entered a warehouse at PANC. KLAX had no eligible B747-8F connector in the tracked catalogue. [Four replay records and independent audits](final-pacific-validation.json.gz)

## Controlled operational verification

These outcomes were reproduced against the original and reconciled runtime pairs. The controlled evidence identifies the exact commits for each pass.

The pilot fixture used the real loadsheet, booking, ACARS start and completion, PIREP, custody and settlement APIs. It exercised cold KSFO, stocked KLAX, thin KSEA, KMIA with an existing KFLL road commitment, a manual JFK selection, a CLT feeder, an EDDP international flight and a deliberate empty KSFO flight. Freight remained bounded, eligible existing cargo loaded first, and manual and empty choices were honored. A cold KSFO plan loaded 31,898 lb of freight and passed 35,200 lb of gross payload. The stocked KLAX plan loaded 62,400 lb with zero new award. Every chosen AWB moved once, re-filing was rejected, and all eight PIREPs settled on filing under an ordinary pilot account. Filing uses net freight for the commercial calculation. Loaded gross payload includes equipment tare, as checked by the Chromium SimBrief handoff test.

The initial telemetry fixture produced position discontinuities when it changed sampling cadence and joined the runway approach. Six candidate filings exercised the normal position-jump review and provisional settlement path. That evidence is retained. The pilot rerun used a continuous test track and end-of-step timestamps, with the application review gates enabled. All eight cases cleared review on filing with zero flags. This correction applies to the validation fixture.

All eight pilot cases were repeated on exact upstream and on the frozen candidate with the feature off. Selected AWB counts, net and gross payloads, accepted PIREP revenue, direct costs and pilot wallet pay matched in every case. Neither off arm generated any supplemental opportunities.

The Otto restart fixture examined the schedule and automatic option browser with zero AWB awards. It then loaded a genuine KCVG–KSFO plan, and a human preliminary loadsheet read the same four existing AWBs. Repeating the dispatch commitment returned the original operation. The feature was disabled while the flight was committed, before a different route was opened. No new award was created. A fresh worker process then ran departure, arrival and settlement, posted four AWB movements and four commercial effects, and found zero transitions on the final repeated poll.

The KCVG–KSFO regression holds two pilots and an Otto loadsheet on the same request barrier. It checks that the pilots see the same shipment IDs, one award is recorded, and capture creates no booking, reservation or financial effect. A fresh login recovers the abandoned loadsheet from the warehouse. The same test verifies aircraft reselection, booking cancellation and recreation, and migration from the legacy listing to SOC Basic without a second opportunity. The Chromium scenario repeats the same load after a browser refresh and checks the shipment IDs and gross payload.

The supplementary global ring completed all 25 sectors in both arms. Its five-sector duty exercised commercial stops with 120-minute minimum turns. [Machine-readable pilot, Otto and ring evidence](final-controlled-workflows.json.gz)

A separate two-day matched check used the tracked DC-04F moderate strategic export fixture with one warm-up day. The production export worker admitted the same three strategic AWBs and 6,247 lb in each arm, with 3,440 lb from VHHH and 2,807 lb from RKSI. B also admitted nine departure-backed AWBs through the ordinary path. Both arms completed 38 commercial sectors and reconciled the treasury. The strategic freight remained in inventory at the short cutoff. The 90-day network totals report zero strategic AWBs because the shared network profile has no strategic targets. [DC-04F strategic fixture](../dc-04/strategic-export-results.md)

## Concurrent performance

Twelve quiet runs covered 1,000 and 100,000 active AWBs. The fixed four-AWB cases ran 100 samples twice, reversing arm order. Automatic cases ran another 50 samples per arm at both sizes. All active stocking ticks and automated Otto transitions completed. Upstream returned one ACARS checkpoint lock error in 500 attempts. The candidate logged zero busy responses. Under competing host load, both builds reproduced ACARS checkpoint and booking busy responses. Instrumented stocking held the shared SQLite writer for up to 8.56 seconds before COMMIT in one upstream stress run.

At 100,000 AWBs, fixed concurrent live p95 was 351–399 ms upstream and 318–338 ms candidate with all six operations present. Booking p95 was 3,053–3,778 ms upstream and 2,930–3,184 ms candidate. Sequential pilot loadsheet p95 was 312–314 ms upstream and 491–523 ms candidate. In the interleaved profile with the surrounding Otto and booking requests restored, it was 267 ms upstream, 300 ms with the candidate off and 319 ms with it on. The identical 38-statement manual traces performed no writes and did not invoke capture. The sequential tail merits a repeat on the staging host. First capture itself took 48–57 ms, including a 4–6 ms writer phase, and admitted three actual AWBs totaling 20,198 net lb per cold candidate run.

[Benchmarks, percentiles and diagnosis](final-performance.md) · [Machine-readable performance evidence](final-performance.json.gz)

## Owner staging and rollback checklist

1. Record the reviewed commit, current release, feature audit revision and normal database backup. Confirm that the staging warehouse is isolated and that **Departure-backed cargo generation** is disabled.
2. Run the normal deployment to staging and check its production health gate. Run `systemd-analyze verify` on the actual target host. Confirm that existing freight, booked releases and financial history are readable. Open a Basic loadsheet, a dated flight and an Otto release with generation off.
3. After owner approval for a staged trial, keep the existing 45% target and enable **Departure-backed cargo generation** only in staging. Test a thin Basic flight, a stocked departure and a full rotation with technical custody. Follow each shipment through delivery or its normal storage lifecycle and reconcile the treasury.
4. During the trial, monitor missed and empty departures, on-time final delivery, expiry and stranded freight, warehouse dwell, pilot and Otto planning, background work and ACARS latency. Compare the same staging traffic before and after enabling the feature. Record concrete examples for any deterioration.
5. To stop new capture, disable **Departure-backed cargo generation** in Staff Feature Management. Immediately verify that a new eligible plan creates no award and that already committed flights still settle. Preserve AWBs and commercial history. If application rollback is needed, use the standard release rollback with the shared database intact. Verify health and reconcile custody and the treasury after recovery.

## Release verification

The isolated migration suite passed 34 checks on the reconciled revision. The synthetic deployment, broken-release recovery and explicit rollback suite passed all 19 checks using the application dependency environment. The deployment findings suite passed 23 checks, including verified backups and failure before switching to a broken release. The original fixed two-second harness probe had reported the server down before it finished starting under concurrent replay load. The harness uses the production health gate for readiness after a restart. The real-venv staging run reached the migration, deployment and rollback health gates and preserved the pilot-data sentinel. Its system-scope `systemd-analyze verify` check could not create `/run/systemd` as the Cloud user. Directive syntax passed using `systemd-analyze --user verify` on a path-substituted copy with an isolated runtime directory. Static checks covering the actual systemd paths also passed. System-scope verification remains a target-host staging check.

Hosted CI passed the complete backend suite, Chromium suite, Arch x86-64 ACARS build and test, and Windows installer and ZIP build and test on the network evidence revision. The PR description links the final evidence head's run. [Hosted release checks](https://github.com/joemcf09/pac-acars/actions/runs/52836215467)

## Acceptance and readiness

| Gate | Result | Evidence |
| --- | --- | --- |
| Commercial performance | Pass in the matched replay | Contribution and unique final deliveries improved in every pair and every measured 30-day window. Empty sectors fell by 53%. Existing settlement rules recognized freight revenue once. |
| Inventory sustainability | Pass at network level, with a staging condition | Closing inventory fell in both rosters and turnover improved. Mixed expiry rose by 0.42% overall. Overdue transfers rose from 67 to 78, with observed lift pressure on VHHH–RCTP. |
| Operational integrity | Pass | Normal maintenance and custody held across the matched comparisons. All 48 treasury windows balanced. Native pilot, ACARS, SimBrief, Otto and feature-off checks passed. |
| Performance | Conditional | Matched concurrent results show no consistent candidate regression in live ACARS, booking or Otto. Repeated sequential stress runs showed a slower candidate p95, and the isolated manual profile did not reproduce a capture-related cause. Shared warehouse writer contention reproduced at 100,000 AWBs. |
| Pilot experience | Pass in the controlled workflows | All eight normal pilot cases filed without Staff intervention or review flags. Stocked, thin, manual and empty plans retained the intended behavior. |

1. **Technical merge — GO with capture disabled.** The candidate is compatible with the validated upstream revision, and feature-off behavior matched in the pilot fixtures. The additive schema and tested rollback support review of the draft while capture defaults to off. Owner review is still required.
2. **Owner staging — CONDITIONAL GO.** Complete `systemd-analyze verify` and the feature-off startup smoke on the target host. Establish a host baseline for pilot loadsheets, ACARS checkpoint and booking during active stocking. Run the isolated feature-on trial only after owner approval, and measure the same workload before and after enabling capture.
3. **Commercial production activation — NO-GO pending staging evidence.** The commercial evidence is synthetic. Repeat the sequential pilot and concurrent writer tests on the owner host, and follow mixed-roster freight through onward loading and final delivery. Check that expiry and stranded freight stay within the owner's operating tolerance, especially on VHHH–RCTP. Use the rollback checklist if the staged trial shows a material deterioration.

The proposed PAC Roadmap status is **Validation complete, draft awaiting owner staging, capture disabled**. The repository integration did not have permission to update the project. [PAC Roadmap](https://github.com/users/thunder175/projects/2)

## Reproduce

Create detached worktrees at the two recorded commits. Use a separate scratch directory with the repository's application dependencies installed. The example runs the first Basic pair. Repeat with seeds 947 and 1619 and with the mixed roster `catalogue`, matching the file prefix to the roster argument.

```sh
git worktree add --detach /path/to/upstream a494a22bb4ad70fde1e4d939e24161356eb25b90
git worktree add --detach /path/to/candidate 366b832082e02cf38e2d5b04a6ece64b5e41bd3d
python tools/replay_dc06_validation.py --arm A --checkout /path/to/upstream \
  --roster catalogue-basic --seed 231 --scratch /path/to/scratch \
  --output /path/to/scratch/catalogue-basic-A-231.json.gz
python tools/replay_dc06_validation.py --arm B --checkout /path/to/candidate \
  --roster catalogue-basic --seed 231 --scratch /path/to/scratch \
  --output /path/to/scratch/catalogue-basic-B-231.json.gz
python tools/summarize_dc06_validation.py /path/to/scratch/catalogue-*.json.gz
```

Keep each isolated SQLite snapshot beside its replay archive when reproducing the audit. The published archive contains synthetic replay and audit records. Raw SQLite snapshots contain test sessions and are kept outside Git. Run `tools/replay_dc06_pacific.py` with the relevant arm and pinned checkout, with `--reserve` to add one modeled reserve tail in that scenario. The 90 measured daily duties are attributed by their scheduled launch and followed beyond the measured ledger cutoff for complete rotation settlement. The recorded ledger audit stays at the measured cutoff.

Add `--original-comparison` to replay or audit data from the original pins. The dated-heavy sensitivity also uses `--roster catalogue --dated-heavy` on the replay and `--dated-heavy` on its independent audit. Routine mixed replays use `--roster catalogue` by itself.

Use `tools/verify_dc06_pilot_paths.py` with `--checkout`, `--scratch` and `--output` for the native pilot cases. Add `--feature-off` when comparing current upstream and the disabled candidate. Run `tools/verify_dc06_otto_restart.py` on the candidate using its checkout, scratch directory and output arguments for in-flight disable and worker recovery. The backend and Chromium regression suites run through `tools/run_tests.py --no-ui` and `tools/run_tests.py --ui-only`.

Run the performance fixture in a quiet execution environment. Use `--operational-mix` to include concurrent planning, ACARS, booking, approved Otto activity and native stocking. The fixture advances its clock by one normal stocking interval every ten samples. It reports active stocking separately from polls suppressed by the application's half-hour guard. The booking request is timed with the other operations. The fixture cancels the test booking after that batch of requests finishes. The harness records SQLite busy responses with their HTTP status and elapsed time. The corresponding latency distribution includes those attempts. Add `--fixed-load` for the four-AWB comparison and `--enabled` for the candidate. Run `--trace` separately to measure the first capture and SQLite statements. Use `--otto-first` to assign the first capture to Otto.

```sh
python tools/benchmark_departure_cargo.py --repo /path/to/candidate \
  --active 100000 --samples 100 --fixed-load --operational-mix --enabled \
  --scratch /path/to/scratch --output /path/to/scratch/performance-100k-fixed-B.json
```
