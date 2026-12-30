# Revised DC-06 verification

This report records the earlier combined candidate, including its original A/B/C/D labels. The [corrective ablation](corrective-ablation.md) examines each demand component independently and records the current draft's scope. For the historical runner, use checkout `3ac74db`.

The starting revision is upstream main `35b7c43`. No owner snapshot or production controls were used. The public dataset estimates and all PAC workload observations below have different scopes.

## Empirical calibration checks

The directed metropolitan FAF calibration covers 152 catalogue lanes with reported records. The held-out gravity comparison used 1,187 training and 309 held-out directed metro cells. The no-distance PPML specification had weighted absolute percentage error of 116.58%, versus 116.75% with distance. Both estimated about 146,000 short tons on a holdout of 219,789 short tons. The reference therefore uses directly observed cells and retains the existing regional directional fallback when a comparable domestic cell is missing. No fitted distance term runs in production.

| T-100 domestic all-cargo fleet family | Jan–Sep departures | Jan–Sep freight / payload | Oct–Dec freight / payload |
| --- | ---: | ---: | ---: |
| Cessna/ATR/Saab and other selected feeders | 80,184 | 32.3% | 30.6% |
| Boeing 757 | 63,245 | 39.6% | 37.9% |
| Boeing 767 | 138,632 | 46.8% | 46.2% |
| MD-11 | 35,363 | 43.9% | 42.4% |
| Boeing 777 | 4,750 | 48.9% | 45.7% |
| Boeing 747 | 15,334 | 44.2% | 38.9% |
| A300/A310 | 54,904 | 45.9% | 44.4% |
| Boeing 737 | 31,976 | 33.2% | 31.9% |

These are ratios of aggregate freight weight to available payload. The underlying monthly route-carrier-aircraft row quantiles are retained in the [calibration evidence](calibration-evidence.json.gz). Published all-cargo B757/B767 figures support screening a 45% reference across the synthetic fleet. Feeder and 747 observations support testing a lower reference too. A 55% system rate would exceed many observed ratios. The reference is a spot marketing parameter, distinct from the achieved net utilization on each flight.

A same-mean count sensitivity used 40,000 trials per mean and distribution. At 12 expected requests, the Poisson draw had variance 12.15 and exceeded 18 requests in 3.83% of trials. A gamma-Poisson model with shape 2 had variance 82.81 and exceeded the same ceiling in 19.69%. Under observed demand censoring and no public AWB-count series, adopting the clustered distribution would add a poorly identified parameter and often defer more work. The benchmark records both models and keeps Poisson as the starting process. Shipment weights remain compound and variable.

## Staged and matched operating verification

Full-network inputs use the tracked timetable, mixed Basic and Advanced access, actual technical rotation logic and synthetic human and Otto intentions. The paired seeds are 231, 947 and 1619. The full-catalogue fixture varies human/Otto assignments with a seed phase and retains the application's clock-derived cargo streams. The initial seed 946 duplicated seed 231's operating phase, so it was removed from the final comparison. Each full run has 14 warm-up days and 90 measured days, using the same exogenous timetable and cost inputs before and after the change. A decision to activate requires the complete measured comparison. The shorter stage comparison uses the representative roster and is intended for sensitivity, not inference about production performance.

Run the replay and ledger audit with the repository's application dependencies installed. The upstream A run uses the exact upstream worktree. B uses the candidate with `--research-only`. C adds departure-backed generation with `--departure-target 45 --road-radius 0`. The D scenarios use `--road-radius 300` and compare `--departure-target 35`, `45` and `55`. Radius zero disables the newly inferred departure road alternative. Existing upstream road consignment commitments remain valid in both treatments. The calibrated commodity and tariff controls are held on across all cells.

This draft uses the control labels in the requirement. The established replay runner's separate `--control D` means that the DC-04 commodity mix and tariff are held on for every experiment, including upstream scenario A. Example for the final candidate:

```sh
python tools/cargo_sustainability.py --control D --seed 231 \
  --roster catalogue --soc-rotations --warmup-days 14 --measured-days 90 \
  --departure-target 45 --road-radius 300 --scratch /path/to/scratch --output candidate-231.json
```

For each upstream run, import the runner from a clean `35b7c43` checkout. Set `PAC_STAGING=1` and `PAC_DATA_DIR` to a fresh temporary directory before importing `app`, then use `simulate(app, json.loads(INPUT.read_text()), "balanced", "D", seed, 14, 90, 0, roster_scope="catalogue", soc_rotations=True)`. The upstream function accepts the catalogue fixture even though its command-line options do not list it. For candidate ledger audits, use the same function in the candidate checkout with `departure_target=45, road_radius=300`. Before leaving the temporary directory in either arm, copy `app.DB_PATH` to a new `A-<seed>.db` or `D-<seed>.db` using SQLite's backup API. Run `tools/audit_dc06_replay_db.py --start 2026-11-10 --days 90` with the six database paths and `tools/summarize_dc06_replay.py --database-dir` with their common directory and the six JSON replay paths.

The earlier departure-generation evidence remains available as a historical engineering control. [Pre-revision evidence](replay.md)

## Controlled flight and duty results

The KCVG–KSFO shed fixture held 367,200 lb for KCLT plus small direct and KLAX consignments. The baseline loaded only 2,400 lb for KSFO. In the road-enabled candidate, autoscan could add a 2,400 lb KLAX consignment to each flight. The 2022 catchment reference for this direction was 482 lb/day, of which 120 lb/day was allocated to the PAC airport pair. The relative capture model offered up to 19,560 lb on the B757F and 29,300 lb on the B767F after inventory and local limits.

| Case | Whole supplemental AWBs with road enabled | Net loaded without new road option | Net loaded with 300 nm option | Projected contribution including road |
| --- | ---: | ---: | ---: | ---: |
| KCVG–KSFO B757F | 2 | 15,802 lb | 18,202 lb | −$12,219 |
| KCVG–KSFO B767F | 3 | 30,285 lb | 32,685 lb | −$3,147 |

Projected expenses retain the existing fuel, crew, maintenance, ownership, landing, navigation and handling assumptions. Each modeled KLAX road movement costs about $954. Opening the road option improves projected contribution by about $2,123 in both aircraft cases. The current settlement timestamps delivery on aircraft arrival and uses the modeled road arrival time to check the customer deadline. The road charge is accounted for in the sensitivity, separately from treasury. Both remain unprofitable in this cold fixture at current tariffs. Tests also cover simultaneous human and Otto loadsheets and gross payload in the pilot's SimBrief handoff. [Road disabled case records](research-corridors-0.json) · [300 nm case records](research-corridors-300.json)

The Pacific 747 fixture completed all 56 sectors and 14 return duties in both arms. The enabled arm delivered 355 departure-backed AWBs and reported $1.91 million in operating contribution. The intentionally sparse disabled arm reported −$9.68 million. These are complete duty results including maintenance policy, two existing catalogue aircraft, same-tail technical continuation and 75-minute minimum turn. Both owned catalogue tails flew in both arms and their operating ownership charges are included. No additional idle reserve tail was required. Technical paths to KCVG and KLAX also passed the cold loadsheet checks. The KLAX path needed a replay-only B748F equipment allowance on the downstream sector.

The supplementary global ring KORD–LIMC–OMDW–VHHH–PANC–KORD ran all five intended duties and all 25 sectors in each arm with minimum 120-minute turns. It used existing published catalogue sectors in a synthetic commercial rotation for the fixture. Enabled generation delivered 188 departure AWBs and reduced the known operating loss from $3.97 million to $0.83 million. The observed freight mix did not pay for the five-sector duty. One of the two available catalogue tails was never dispatched. Charging that standby tail separately at the FIN-03 reference of $3,900 per block hour × 3,000 reference hours per year adds $448,767 for 14 days. The enabled loss becomes $1.28 million under that sensitivity. The estimate is separate from recorded operating costs. [Pacific duty](research-daily-747.json) · [Global ring](research-global-ring.json)

## Representative screening

The replay uses one deterministic seed, a 3-day warm-up and 10 measured days. Each arm completed 193 commercial sectors and two positioning sectors. Financial contribution is based on recognized revenue and existing modeled costs before the separately reported road sensitivity. The utilization column divides commercial net freight by allowed gross aircraft payload, so it excludes tare in the numerator. Gross payload utilization and aircraft-family distributions are in the data appendix.

| Arm | Empty commercial | Final deliveries | Expired | Domestic net freight / gross room | Operating contribution | Modeled trucking cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 8 | 1,159 | 77 | 54.9% | $1,645,985 | unmeasured |
| B | 8 | 906 | 76 | 42.1% | −$740,006 | $7,321 |
| C | 3 | 1,000 | 64 | 49.2% | $45,604 | $6,820 |
| D35 | 5 | 969 | 71 | 47.8% | −$163,628 | $7,718 |
| D45 | 3 | 1,000 | 64 | 49.2% | $45,604 | $6,820 |
| D55 | 3 | 1,045 | 72 | 52.1% | $763,082 | $8,087 |

[Summary with route, operator and regional detail](research-screen.json) · [Raw matched replay dumps](research-screen-raw.json.gz)

In this roster, C and D45 carried the same freight and recorded the same result. None of their settled road AWBs used the newly inferred fallback. The controlled KSFO test does exercise that fallback.

Observed FAF commodity flows are especially sparse for PANC–KCVG and KCVG–PANC. Domestic air/truck-air estimates allocate approximately 2 and 5 lb/day to those airport pairs. T-100 enplaned dedicated-carrier freight is much larger, approximately 305 million and 66 million lb annually, and can include hub and connecting traffic. In B, recognized revenue on those two physical sectors fell from $1.82 million to $0.28 million. Departures and rate tables stayed matched. This explains much of the overall revenue reduction and identifies the commercial mix and supply of eligible freight as binding limits. A dedicated-sector volume estimate would misclassify a potentially large amount of connecting traffic as local origin demand if substituted into the FAF table. Spot partially recovers deliveries and contribution. Increasing the spot reference to 55% exceeds the initial domestic utilization objective in this screen and still trails upstream contribution and deliveries.

The screening summary also reports a fleet-calendar sensitivity using the existing FIN-03 ownership and dry-rent unit rates. Both treatments retain the same synthetic tail availability. The calendar model uses 3,000 reference block hours per year for owned aircraft and 190 reference block hours per month for the dry-lease case. It charges the full measured calendar window for every rostered tail, including unused capacity. The sensitivity replaces embedded flight-based ownership with calendar allocation. It leaves recognized revenue, actual expense records and the treasury ledger unchanged.

| Sensitivity across the screening fleet | Upstream A | Candidate D45 |
| --- | ---: | ---: |
| Direct contribution before aircraft capital | $3,361,593 | $1,761,212 |
| Result with modeled owned calendar capital | −$279,503 | −$1,879,884 |
| Result with modeled dry-lease calendar rent | −$754,900 | −$2,355,281 |

The synthetic fleet does not identify an actual owner lease portfolio. These are alternative management expense estimates and are exclusive of the separate modeled trucking adjustment. [FIN-03 unit calibration](../fin-03/research.md)

## First full-catalogue checkpoint

This audit uses the first three measured days after the complete 14-day warm-up for seed 231. Both arms recorded 109 flights against the matched tracked catalogue. It is one interim window and has no 90-day or multi-seed interpretation.

| Outcome | Upstream A | Research D45 |
| --- | ---: | ---: |
| Unique final AWBs | 632 | 574 |
| On-time final deliveries | 82.60% | 81.19% |
| Unique expired AWBs | 233 | 254 |
| Operating result | $1,404,545 | $1,374,350 |
| Treasury bridge difference | $0.00 | $0.00 |

The destination-level audit counts each first final delivery once. It uses the finance snapshot directly and retains treasury reconciliation separately from modeled road-cost sensitivities. [Checkpoint audit](research-catalogue-checkpoint.json)

### First 14 measured days across three seeds

All three pairs use the full tracked catalogue and completed the 14-day warm-up. Each pair below covers the first 14 measured days. The completed 90-day comparisons follow.

| Seed | A final AWBs | D45 final AWBs | A expired | D45 expired | A operating result | D45 operating result |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 231 | 2,908 | 2,717 | 1,085 | 1,173 | $7,082,037 | $6,609,677 |
| 947 | 2,950 | 2,631 | 1,109 | 1,140 | $6,820,834 | $5,773,023 |
| 1619 | 2,923 | 2,689 | 1,048 | 1,172 | $7,014,418 | $6,106,709 |
| **Total** | **8,781** | **8,037** | **3,242** | **3,485** | **$20,917,289** | **$18,489,408** |

Final deliveries decreased 8.5%, expiry increased 7.5% and recorded operating contribution decreased 11.6%. All six treasury bridge differences were zero. On-time share ranged from 82.55% to 83.86% in A and from 83.22% to 84.01% in D45. [Per-seed source, final-market and treasury audit](research-catalogue-two-week-audit.json.gz)

## Three matched 90-day catalogue pairs

All six runs covered 14 warm-up days and 90 measured days, from 10 November 2026 through 7 February 2027 UTC. The paired planned timetables were identical within each seed and distinct across the three seeds. The committed catalogue is the network source. The traffic mix, inventory and aircraft placement form the synthetic workload. Both full-catalogue arms used the fixture's default maintenance-off setting. The PAC Pacific 747 exercise supplies the maintenance-enabled evidence. Within each measured seed, both arms recorded 84 missed departures due to an incomplete predecessor sector and 85 due to unavailable tails or insufficient payload allowance.

| Seed | A empty commercial | D45 empty commercial | A final AWBs | D45 final AWBs | A expired | D45 expired | A operating result | D45 operating result |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 231 | 19 | 16 | 18,114 | 16,852 | 7,016 | 7,371 | $47.37M | $40.76M |
| 947 | 24 | 14 | 18,238 | 16,735 | 7,004 | 7,423 | $48.62M | $40.36M |
| 1619 | 27 | 18 | 18,202 | 16,856 | 6,970 | 7,498 | $48.21M | $41.58M |
| **Total** | **70** | **48** | **54,554** | **50,443** | **20,990** | **22,292** | **$144.20M** | **$122.70M** |

| Network metric across replications | Upstream A | Research D45 |
| --- | ---: | ---: |
| Completed commercial sectors | 9,384 | 9,384 |
| Dated / on-demand sectors | 8,694 / 690 | 8,694 / 690 |
| Completed closed rotations | 4,662 | 4,662 |
| Unique final deliveries on time | 84.75% | 84.29% |
| Commercial net freight / allowed gross payload | 50.64% | 50.73% |
| Domestic net freight / allowed gross payload | 62.15% | 55.22% |
| Gross payload utilization, including ULD tare | 55.03% | 55.04% |
| Valid warehouse transfer arrivals | 9,345 | 15,139 |
| Unique AWBs with multiple warehouse transfers | 1,450 | 2,156 |
| AWBs revisiting a transfer station | 0 | 0 |
| Awaiting onward and beyond customer deadline at end | 90 | 80 |
| Peak observed station occupancy | 91.93% | 94.44% |
| Ordinary AWBs admitted | 75,598 | 69,963 |
| Strategic supplemental AWBs admitted | 0 | 0 |
| Departure-backed AWBs admitted | 0 | 2,707 |
| Modeled road costs | $2.93M | $2.28M |
| Operating result after modeled road costs | $141.27M | $120.42M |
| Modeled owned calendar result | $52.55M | $29.77M |
| Modeled dry-lease calendar result | $26.93M | $4.15M |
| Treasury bridge differences | $0.00 in every seed | $0.00 in every seed |

D45 reduced empty commercial departures by 31.4% on an upstream base of 70. Final deliveries decreased 7.5%, expiry increased 6.2%, and recorded contribution decreased $21.49 million (14.9%). Applying the road sensitivity to both arms leaves a $20.85 million shortfall. None of the settled cargo on these six workloads used the newly inferred road alternative. Controlled KSFO tests supply the evidence for that path. Strategic export settings were preserved and the common full-replay profile had no active strategic supplement. Other regression fixtures exercise active export budgets and credits.

Recorded sector net freight increased 0.16% while final deliveries fell and warehouse transfers increased 62.0%. Sector pounds include successive operations carrying the same shipment. The model moved more freight through warehouses without delivering a proportional number of shipments to their final markets. Domestic utilization decreased by 6.93 percentage points despite roughly unchanged network gross utilization. The largest contribution loss was KMIA→KCVG ($16.10M), where commercial freight fell from 27.51M to 14.32M lb. PANC↔KCVG lost another $16.07M of recorded sector contribution. Some other sectors gained, so these route losses cannot be added to the overall shortfall. The source mismatch around sparse local FAF observations and hub traffic, lower domestic lift utilization, and increased intermediate custody are the binding problems. The spot target did not solve those problems in any screening arm. The comparisons retain identical tariff and operating-cost policies.

All six runs reconcile recognized commercial effects to their ledger records. Final arrivals are counted once by AWB in the delivery audit. Controlled regressions exercise shared slot capture, booking reservations and repeated arrival processing. Transfer statistics exclude recorded same-aircraft technical custody. Peak occupancy is physical station pressure, which can include retained or arriving freight above the native admission threshold. D45 finished with a higher peak and broadly similar mean active warehouse counts, alongside more expired freight. This leaves an inventory-turnover and routing gate in addition to the contribution shortfall.

[Complete metrics and cohort totals](research-full-metrics.json) · [90-day sector, aircraft, regional, operator and packing summary](research-full-replay-summary.json) · [90-day delivery, road, warehouse and treasury audit](research-full-replay-audit.json) · [Raw deterministic replay records for all six runs](research-full-replay-raw.json.gz)

## Performance and packaging

The API fixture has 1,000 or 100,000 active AWBs across the network, with 155 at KCVG. It opens separate sessions for human planning, Otto planning and ACARS telemetry on a second aircraft. The larger repeat used 40 matched samples per arm after caching route-level road eligibility within each warehouse search. Here are the 100,000 AWB repeat results in milliseconds.

| Operation | Upstream p50 / p95 | Candidate p50 / p95 |
| --- | ---: | ---: |
| Preliminary human loadsheet | 216 / 614 | 256 / 609 |
| Otto loadsheet | 65 / 190 | 99 / 268 |
| Booking confirmation | 102 / 238 | 162 / 355 |
| Human planning with Otto | 454 / 949 | 558 / 1264 |
| Otto planning with human | 200 / 474 | 206 / 712 |
| ACARS live with planning | 115 / 313 | 117 / 379 |
| ACARS checkpoint with planning | 190 / 448 | 200 / 406 |

The initial smaller repeat showed a larger live-telemetry p95 difference, so the absolute latency estimates are sensitive to runner contention. In the 40-sample comparison, live telemetry p95 increased from 313 to 379 ms, and checkpoint p95 decreased from 448 to 406 ms. This leaves a deployment performance gate for concurrent live telemetry and Otto planning. In the instrumented 100,000-AWB run, the first capture used about 53 ms. Its SQLite writer phase took 5.6 ms with a 0.18 ms acquisition delay. Repeat human loadsheets used 38 SQL statements in both arms and the ACARS live/checkpoint requests used four/six SQL statements respectively in both arms. The first candidate request performed 100 SQL statements including the native AWB admissions versus 40 in upstream. The process high-water RSS was about 191 MiB. Full-replay stocking tick p95 ranged from 2.51 to 3.30 s upstream and 2.44 to 2.83 s in the candidate. These wall-clock observations include concurrent replay processes and differences in freight and packing work. [Performance samples](research-performance.json)

On the published calibration revision the Linux and Windows ACARS packaging jobs passed. The local synthetic deploy and rollback both reached the health gate and retained the shared pilot data. The local migration suite passed 34/34 checks. The production-equivalent script initially missed its one-second health probe and the Cloud user could not initialize `systemd-analyze` under `/run/systemd`. The subsequent deploy and rollback health polls both passed. The systemd unit is unchanged from upstream. The actual server ZIP test now loads the FAF reference from the extracted application directory, separately from the shared data mount.

## Readiness recommendation

- **Technical merge · NO-GO for this candidate.** The isolated migration and rollback passed, while the full replay missed the contribution and final delivery criteria and the enabled performance gate remains open.
- **Owner staging · CONDITIONAL GO for a feature-off smoke test.** Use the existing release process after owner approval and check startup, commitments and normal dispatch. An enabled trial awaits owner approval and resolution of the financial, delivery and latency findings.
- **Commercial production activation · NO-GO.** Keep the default off. Reconsider when matched comparisons demonstrate acceptable routing, final deliveries, inventory, full-cost contribution and concurrent dispatch performance.
