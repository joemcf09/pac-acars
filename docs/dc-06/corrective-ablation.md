# DC-06 corrective ablation

The narrowed draft keeps the upstream stocking and strategic export formulas. It adds bounded whole-AWB capture when a pilot or Otto prepares eligible commercial lift. The feature defaults to off. FAF and T-100 remain offline references.

## Comparison design

| Arm | Background stocking | Departure-backed generation | Spot strength |
| --- | --- | --- | --- |
| A | Exact upstream `35b7c43` | Off | — |
| B | Upstream | On at 45% | Combined candidate's FAF-or-directional signal |
| C | Research-calibrated | Off | — |
| D | Research-calibrated | On at 45% | Combined candidate's FAF-or-directional signal |
| B-proxy | Upstream | On at 45% | Existing directional fallback on every lane |

Seed 231 compares all arms. Seed 947 repeats A, B and B-proxy. Each pair uses 3 warm-up days and 8 measured days starting 10 November 2026 UTC. The Basic catalogue is published with Basic access and no dated sector matches. The representative roster mixes dated and on-demand flying. Planned routes, tail and operator assignments match within each seed and roster. The research stocking treatment includes the earlier FAF market weights and revised background tender-count sampling. The isolated tests hold the existing tariff, strategic export settings, warehouse limits, aircraft costs and ULD rules fixed. Inferred road feeders are disabled in every arm. Native road commitments continue to settle through their existing paths. These are synthetic PAC operations.

Eligible pounds are the median warehouse offer at a completed commercial release after any spot awards, excluding technical continuations. This is an opportunity measure and inventory can appear on multiple release records. Deliveries and expiry come from distinct shipment events in the measured window. Transfers count warehouse arrivals and exclude same-aircraft technical custody. Net utilization divides freight pounds by the gross aircraft payload allowance. Operating contribution comes from the earned ledger period and includes the existing cost model. The flight replay file also records individual completed-sector economics, whose totals use the roster's completion window. The treasury bridge is audited separately.

## Network screen

The Basic roster completed 271 commercial sectors and 130 closed rotations in every arm. The mixed roster completed 139 commercial sectors and 65 closed rotations per arm, with 125 dated sectors and 14 on-demand sectors. Each roster also included positioning, whose expense is reflected in contribution.

| Roster / seed | Arm | Empty commercial | Eligible median lb | Final AWBs | On time | Expired | Transfers | Net utilization | Contribution |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Basic / 231 | A | 11 | 81,614 | 1,325 | 88.23% | 617 | 249 | 44.99% | $1,454,370 |
| Basic / 231 | B | 8 | 90,946 | 1,382 | 88.35% | 606 | 262 | 47.16% | $2,340,598 |
| Basic / 231 | C | 10 | 76,512 | 1,221 | 90.99% | 631 | 364 | 44.26% | $704,854 |
| Basic / 231 | D | 6 | 78,225 | 1,268 | 90.77% | 662 | 374 | 45.16% | $1,319,097 |
| Basic / 231 | B-proxy | 10 | 91,587 | 1,368 | 88.96% | 600 | 282 | 47.28% | $2,335,713 |
| Basic / 947 | A | 10 | 84,186 | 1,309 | 88.16% | 613 | 261 | 44.97% | $1,270,393 |
| Basic / 947 | B | 7 | 79,867 | 1,402 | 88.52% | 590 | 242 | 46.92% | $2,614,696 |
| Basic / 947 | B-proxy | 7 | 81,608 | 1,398 | 89.41% | 592 | 243 | 47.56% | $2,890,066 |
| Mixed / 231 | A | 7 | 96,812 | 796 | 75.50% | 132 | 116 | 49.10% | $1,771,220 |
| Mixed / 231 | B | 1 | 100,639 | 843 | 78.17% | 131 | 132 | 51.21% | $2,173,098 |
| Mixed / 231 | C | 3 | 86,142 | 728 | 83.10% | 68 | 151 | 47.56% | $1,103,886 |
| Mixed / 231 | D | 1 | 86,685 | 758 | 84.70% | 72 | 189 | 48.58% | $1,342,422 |
| Mixed / 231 | B-proxy | 3 | 98,550 | 832 | 77.16% | 134 | 134 | 50.25% | $2,018,958 |
| Mixed / 947 | A | 6 | 90,916 | 821 | 79.78% | 119 | 94 | 48.48% | $1,837,818 |
| Mixed / 947 | B | 3 | 89,717 | 834 | 81.06% | 120 | 113 | 49.97% | $2,232,916 |
| Mixed / 947 | B-proxy | 3 | 91,777 | 828 | 80.56% | 118 | 110 | 49.98% | $2,180,742 |

The four-arm comparison distinguishes the two changes. On the Basic roster, adding spot to upstream increased contribution by $886,227 (B−A). Adding spot on top of research stocking increased it by $614,243 (D−C). Research stocking by itself reduced contribution by $749,517 (C−A), and the combined candidate finished $135,274 below upstream. The same pattern appeared on the mixed roster, with $401,878 (B−A), $238,536 (D−C), −$667,335 (C−A) and −$428,798 (D−A).

Across both seeds and rosters, B-proxy increased contribution from $6.33M to $9.43M. It reduced empty commercial sectors from 34 to 23, increased unique final deliveries from 4,251 to 4,426, and reduced expiry from 1,481 to 1,444. Warehouse transfer arrivals rose from 720 to 769, and median eligible pounds fell in the second Basic replay despite the gain in final deliveries. B recorded $9.36M, 4,461 final deliveries, 19 empty sectors and 749 transfers on the same workloads. Both spot signals were commercially promising in the screen. The proxy keeps the unvalidated absolute FAF calibration outside the application. All treasury bridges reconciled. The simplified implementation reproduced the experimental B-proxy timetables, individual flight records, intake, inventory and financial aggregates exactly when rerun for both seed-231 rosters.

[Network and corridor replay records](corrective-replay-evidence.json.gz) · [Audited delivery, fleet, loading and financial summaries](corrective-replay-audit.json.gz)

## Replay and controlled duty evidence

The complete Pacific duty ran 14 daily VHHH–PANC–KCVG–PANC–VHHH rotations in every arm, with two 747-8Fs, maintenance enabled and a 75-minute minimum turn. Each arm completed all 56 sectors. A and C delivered no commercial AWBs in this deliberately sparse duty and recorded a $9.68M loss. B, D and B-proxy delivered 355 unique final AWBs each and recorded $1.91M in contribution. The existing directional fallback already drives both commercial markets in the duty, so the three spot arms produce the same result. Each AWB's physical through weight appears in two sectors and its final delivery is counted once.

The Basic KCVG–KSFO duty alternated the B757F and B767F. In the primary corridor screen, A, B and B-proxy each settled eight outbound and return pairs, 98 unique deliveries, one expiry and zero warehouse transfers. The matched contribution was $611,784.95 in A, $611,785.90 in B and $618,145.20 in B-proxy. The follow-up with the simplified implementation assigned four duties to human pilots and four to Otto. Both aircraft types and operators flew in both directions, and all 16 sectors settled per arm. On that roster, contribution rose from about $615,160 to $627,076, while final deliveries stayed at 98. The stocked corridor saw a smaller effect than the cold loadsheet or the sparse Pacific duty.

In the 1,000-AWB cold fixture, each arm began with one direct 2,400 lb AWB and 153 unrelated KCLT AWBs in the same station. On the B757F, the pilot requested the first loadsheet. A and C retained 2,400 lb net. B and D loaded 15,802 lb net. B-proxy loaded 22,598 lb net, and Otto saw the same persistent freight. On the B767F, Otto requested the first loadsheet under the simplified candidate. Eligible freight rose from one AWB at 2,400 lb to four AWBs at 33,079 lb net. Both Otto and the pilot reported 37,143 lb gross including equipment tare. [Controlled duty and market records](corrective-controlled-evidence.json.gz) · [Human, Otto and ACARS request measurements](corrective-dispatch-benchmark.json)

## Where the spot signal binds

| Commercial lane | FAF allocated local lb/day | T-100 physical freight lb/departure | Cold spot budget with FAF | Cold spot budget with directional proxy |
| --- | ---: | ---: | ---: | ---: |
| PANC → KCVG, B747-8F | 2.04 | 244,694 | 11,683 lb | 106,869 lb |
| KCVG → PANC, B747-8F | 4.91 | 174,303 | 21,631 lb | 127,479 lb |
| KMIA → KCVG, B767F | 29.96 | 65,807 | 21,345 lb | 50,899 lb |
| KCVG → KSFO, B757F | 120.49 | 61,535 | 19,560 lb | 23,259 lb |
| KSFO → KCVG, B767F | 20.36 | 51,270 | 17,594 lb | 50,899 lb |

FAF measures reported local catchment commerce and the airport-pair allocation is a PAC analytical assumption. T-100 measures loaded aircraft traffic and available capacity, which can include freight routed through hubs. The magnitudes are different measures. Small FAF cells sharply reduced modeled spot budgets on some hub sectors. The narrowed implementation uses the existing directional policy input and remains bounded by selected lift, eligible freight, packing, station and market headroom. It uses neither source to set AWB quantities. [Source register and calibration](research.md)

## Concurrent dispatch and booking

The 100,000-AWB fixture used 40 samples per arm with separate pilot, Otto and ACARS sessions. Both arms began with the same inventory. The enabled pilot and Otto loaded 22,598 lb on the B757F from four persistent AWBs. The upstream load was 2,400 lb from one AWB. The 1,000-AWB timings were taken while replay jobs were active and are retained as cold workflow checks. The 100,000-AWB runs were sequential and began after the replay jobs finished.

| Operation | Upstream p50 / p95 ms | Simplified enabled p50 / p95 ms |
| --- | ---: | ---: |
| Human loadsheet | 162 / 425 | 181 / 386 |
| Otto loadsheet | 58 / 106 | 68 / 111 |
| Booking confirmation | 89 / 160 | 122 / 262 |
| Human planning with Otto | 249 / 342 | 252 / 328 |
| Otto planning with human | 113 / 169 | 119 / 153 |
| ACARS live with planning | 102 / 207 | 123 / 220 |
| ACARS checkpoint with planning | 110 / 259 | 133 / 251 |

Live ACARS p95 was 13 ms higher and checkpoint p95 was 8 ms lower. Booking had the largest p95 increase in the changing-load run. A second 30-sample benchmark explicitly selected the same four whole AWBs in each arm. Both loaded 22,500 lb net and 23,770 lb gross, with zero additional awards. Booking p50 was 96 ms in both arms and p95 went from 191 ms to 219 ms. The gap narrowed in the same-load comparison and remains an item for staging performance verification. [Raw timing summaries](corrective-dispatch-benchmark.json)

## Readiness

The short screening supports narrowing the implementation to upstream organic stocking with the directional-proxy spot mechanism. It also leaves more warehouse transfers overall and slower observed confirmation on a larger load. Keep the draft and the feature off. Owner staging is suitable for a feature-off smoke test after approval. A feature-on trial and commercial activation need longer matched evidence on the narrowed implementation and accepted confirmation performance. This addendum used only shorter screening replays. The earlier 90-day result remains scoped to the combined model.

## Reproduce

With PAC's application dependencies installed, use an isolated working tree at `3ac74db` to reproduce A/B/C/D/B-proxy. Pass the exact upstream `35b7c43` checkout with `--upstream` for A. The simplified branch can run A or B-proxy. This command runs B against the representative roster from the historical checkout.

```sh
python tools/replay_dc06_ablation.py --arm B --roster representative --seed 231 \
  --scratch /path/to/isolated-scratch --output /path/to/isolated-scratch/mixed-B.json
```

The script writes raw per-flight evidence and an adjacent isolated SQLite snapshot. Feed the matching JSON files to `tools/summarize_dc06_ablation.py` to check planned-work parity and produce custody, expense and utilization summaries. The 747 runner `tools/replay_departure_747_duty.py --ablation` uses live Otto review, dispatch and advancement APIs. The prior [90-day catalogue evidence](research-verification.md) remains the result for combined DC-06.
