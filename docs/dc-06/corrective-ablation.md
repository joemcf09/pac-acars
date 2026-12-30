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

Seed 231 compares all arms. Seed 947 repeats A, B and B-proxy. Each pair uses 3 warm-up days and 8 measured days starting 10 November 2026 UTC. The Basic catalogue is published with Basic access and no dated sector matches. The representative roster mixes dated and on-demand flying. Planned routes, tail and operator assignments match within each seed and roster. The isolated tests hold the existing tariff, strategic export settings, warehouse limits, aircraft costs and ULD rules fixed. Inferred road feeders are disabled in every arm. Native road commitments continue to settle through their existing paths. These are synthetic PAC operations.

Eligible pounds are the median warehouse offer at a completed commercial release after any spot awards, excluding technical continuations. This is an opportunity measure and inventory can appear on multiple release records. Deliveries and expiry come from distinct shipment events in the measured window. Transfers count warehouse arrivals and exclude same-aircraft technical custody. Net utilization divides freight pounds by the gross aircraft payload allowance. Operating contribution comes from the earned ledger period and includes the existing cost model. The flight replay file also records individual completed-sector economics, whose totals use the roster's completion window. The treasury bridge is audited separately.

## Replay and controlled duty evidence

The complete Pacific duty ran 14 daily VHHH–PANC–KCVG–PANC–VHHH rotations in every arm, with two 747-8Fs, maintenance enabled and a 75-minute minimum turn. Each arm completed all 56 sectors. A and C delivered no commercial AWBs in this deliberately sparse duty and recorded a $9.68M loss. B, D and B-proxy delivered 355 unique final AWBs each and recorded $1.91M in contribution. The existing directional fallback already drives both commercial markets in the duty, so the three spot arms produce the same result. Each AWB's physical through weight appears in two sectors and its final delivery is counted once.

The separate Basic KCVG–KSFO duty alternated the B757F and B767F. All eight outbound and return pairs settled, with both human and Otto operations. A, B and B-proxy each recorded 98 unique deliveries, one expiry and zero warehouse transfers. The matched contribution was $611,784.95 in A, $611,785.90 in B and $618,145.20 in B-proxy. This stocked corridor fixture showed a smaller effect than the cold loadsheet or the Pacific duty.

## Where the spot signal binds

| Commercial lane | FAF allocated local lb/day | T-100 physical freight lb/departure | Cold spot budget with FAF | Cold spot budget with directional proxy |
| --- | ---: | ---: | ---: | ---: |
| PANC → KCVG, B747-8F | 2.04 | 244,694 | 11,683 lb | 106,869 lb |
| KCVG → PANC, B747-8F | 4.91 | 174,303 | 21,631 lb | 127,479 lb |
| KMIA → KCVG, B767F | 29.96 | 65,807 | 21,345 lb | 50,899 lb |
| KCVG → KSFO, B757F | 120.49 | 61,535 | 19,560 lb | 23,259 lb |
| KSFO → KCVG, B767F | 20.36 | 51,270 | 17,594 lb | 50,899 lb |

FAF measures reported local catchment commerce and the airport-pair allocation is a PAC analytical assumption. T-100 measures loaded aircraft traffic and available capacity, which can include freight routed through hubs. The magnitudes are different measures. Small FAF cells sharply reduced modeled spot budgets on some hub sectors. The narrowed implementation uses the existing directional policy input and remains bounded by selected lift, eligible freight, packing, station and market headroom. It uses neither source to set AWB quantities. [Source register and calibration](research.md)

## Reproduce

With PAC's application dependencies installed, use an isolated working tree at `3ac74db` to reproduce A/B/C/D/B-proxy. Pass the exact upstream `35b7c43` checkout with `--upstream` for A. The simplified branch can run A or B-proxy. This command runs B against the representative roster from the historical checkout.

```sh
python tools/replay_dc06_ablation.py --arm B --roster representative --seed 231 \
  --scratch /path/to/isolated-scratch --output /path/to/isolated-scratch/mixed-B.json
```

The script writes raw per-flight evidence and an adjacent isolated SQLite snapshot. Feed the matching JSON files to `tools/summarize_dc06_ablation.py` to check planned-work parity and produce custody, expense and utilization summaries. The 747 runner `tools/replay_departure_747_duty.py --ablation` uses live Otto review, dispatch and advancement APIs. The prior [90-day catalogue evidence](research-verification.md) remains the result for combined DC-06.
