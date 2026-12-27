# DC-04F strategic export verification

## Replay design

The isolated PAC-INT-03 snapshot combined DC-04 #238 with DC-03B #237 (`b7ff7f7`), FLEET-01 #240 (`e45d1ef`) and FIN-03 #241 (`357cf1a`). The 21-case matrix ran on hosted replay revision `4a1963d` with those exact sibling heads. The local integration separately verified the reconciled manifest, frozen terms, aircraft release and Fleet workspace. A paired two-day replay produced identical economic and stock results across the DC-04F Staff changes. Each hosted case publishes full retained records, a compact summary and the assembled source snapshot. [Hosted PAC-INT-03 replay](https://github.com/joemcf09/pac-acars/actions/runs/52174604852).

The measured windows began November 10, 2026 UTC after 14 days of warm-up. Scenarios used two seeded rosters, the same supported commodity and calibrated-tariff settings, and $3.25 per gallon fuel. Matched supply scenarios used the same catalogue ports, return timetable, equipment and temporary 1,000,000 lb sheds. FIN-03 used the published reference with owned and dry-leased fixtures. The ledger posted actual monthly lease debits on their due dates. The baseline and trial used the existing persistent stock worker, whole-AWB release packing, reservations, physical movements, technical-stop verification, and human and Otto settlement operations.

The record counts commercial freight from the four source airports by its original final region. Landed weight is freight physically unloaded in North America during the window. Final weight uses the retained commercial delivery status. A single AWB can appear once in each measure. Human feeder flights picked up at PANC, KCVG or KLAX on North American sectors outside the paired Pacific rotations. They carried intact native shipments originally tendered at a trial source. Paired trunk totals include the verified technical-stop and positioning sectors attached to those rotations. The feeder measure assigns each operation's fully allocated expenses to those shipments by their share of manifest gross weight. Each feeder's newly recognized AWB revenue is retained once.

The lower-yield case reduced covered Asia–North America native quotes by 20% in the isolated replay. The empty-return case operated the same aircraft and timetable with empty Pacific return manifests. The interruption withheld Otto trunk operations on measured days 8–18 while leaving the advertised timetable visible. The lighter feeder case removed a seeded 65% of eligible human feeder rotations. The increased-feeder case added eligible PANC–KCVG and KCVG–KMIA rotations to the isolated roster.

## Complete rotation and network outcomes

Export and return utilization uses the sum of actual physical payload divided by the sum of release allowances. The rotation columns show profitable rotations, closed rotations with complete allocated economics, and all closed rotations. The known allocated contribution uses the priced subset. The treasury column is the company ledger movement over each measured period. All scenario records retain the recognized and deferred shipment effects, paid pilot compensation, lease debits, and direct and fully allocated operating measures.

| Days · seed · weekly frequency | Case | Outbound weight | Return weight | Profitable / priced / closed | Known allocated rotation contribution | Treasury movement |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 30d · 231 · 1 | Balanced | 38.8% | 1.3% | 0/25/25 | −$3.50m | $6.57m |
| 30d · 231 · 1 | Low | 38.8% | 1.3% | 0/25/25 | −$3.50m | $6.57m |
| 30d · 231 · 1 | Moderate · empty returns | 39.3% | 0.0% | 0/25/25 | −$3.55m | $6.43m |
| 30d · 231 · 1 | Moderate · fewer human feeders | 39.2% | 0.8% | 0/18/25 | −$2.51m | $3.45m |
| 30d · 231 · 1 | Moderate · lower yields | 39.4% | 1.4% | 0/25/25 | −$4.17m | $5.66m |
| 30d · 231 · 1 | Moderate · extra feeders | 33.4% | 2.8% | 0/14/25 | −$2.67m | $6.47m |
| 30d · 231 · 1 | Moderate · interrupted Otto | 38.7% | 2.5% | 0/16/16 | −$2.34m | $6.55m |
| 30d · 231 · 1 | Moderate | 39.4% | 1.4% | 0/25/25 | −$3.34m | $6.70m |
| 30d · 231 · 1 | Moderate · NA only | 38.8% | 1.3% | 0/25/25 | −$3.45m | $6.26m |
| 30d · 231 · 1 | High | 39.6% | 1.1% | 0/25/25 | −$3.34m | $6.59m |
| 30d · 231 · 1 | High · NA only | 38.7% | 1.5% | 0/25/25 | −$3.58m | $6.15m |
| 30d · 231 · 2 | Balanced | 41.7% | 2.9% | 0/41/41 | −$4.65m | $6.35m |
| 30d · 231 · 2 | Moderate | 41.8% | 2.5% | 0/41/41 | −$4.74m | $6.32m |
| 30d · 946 · 1 | Balanced | 38.8% | 2.6% | 0/25/25 | −$3.50m | $5.86m |
| 30d · 946 · 1 | Moderate | 37.9% | 2.9% | 0/25/25 | −$3.48m | $6.14m |
| 90d · 231 · 2 | Balanced | 41.6% | 2.8% | 3/127/127 | −$14.43m | $17.46m |
| 90d · 231 · 2 | Moderate | 42.1% | 2.6% | 2/127/127 | −$14.09m | $18.03m |
| 90d · 231 · 2 | High | 41.7% | 2.5% | 0/127/127 | −$14.79m | $16.21m |
| 90d · 946 · 2 | Balanced | 41.6% | 2.6% | 1/121/127 | −$14.18m | $17.25m |
| 90d · 946 · 2 | Moderate | 41.7% | 2.6% | 0/124/127 | −$14.68m | $17.22m |
| 90d · 946 · 2 | High | 41.5% | 2.7% | 2/127/127 | −$14.73m | $17.00m |

### Receiving and distribution

| Days · seed · weekly frequency | Case | Supplemental gross lb | NA-bound unloaded lb | NA-bound final lb | Source expiry lb | PANC peak | Human feeder flights |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 30d · 231 · 1 | Balanced | 0.00m | 2.13m | 2.01m | 2.82m | 46.3% | 24 |
| 30d · 231 · 1 | Low | 0.00m | 2.13m | 2.01m | 2.82m | 46.3% | 24 |
| 30d · 231 · 1 | Moderate · empty returns | 0.05m | 2.16m | 1.99m | 3.04m | 50.8% | 26 |
| 30d · 231 · 1 | Moderate · fewer human feeders | 0.06m | 2.20m | 1.36m | 3.64m | 50.4% | 6 |
| 30d · 231 · 1 | Moderate · lower yields | 0.06m | 2.19m | 2.04m | 2.94m | 47.1% | 26 |
| 30d · 231 · 1 | Moderate · extra feeders | 0.02m | 1.72m | 1.52m | 2.76m | 65.7% | 32 |
| 30d · 231 · 1 | Moderate · interrupted Otto | 0.20m | 1.30m | 1.16m | 3.31m | 52.0% | 15 |
| 30d · 231 · 1 | Moderate | 0.06m | 2.19m | 2.04m | 2.94m | 47.1% | 26 |
| 30d · 231 · 1 | Moderate · NA only | 0.09m | 2.11m | 1.90m | 3.05m | 47.5% | 24 |
| 30d · 231 · 1 | High | 0.40m | 2.16m | 1.89m | 3.21m | 51.4% | 27 |
| 30d · 231 · 1 | High · NA only | 0.47m | 2.07m | 1.73m | 3.23m | 55.1% | 29 |
| 30d · 231 · 2 | Balanced | 0.00m | 3.85m | 3.22m | 3.15m | 54.3% | 28 |
| 30d · 231 · 2 | Moderate | 0.03m | 3.86m | 3.36m | 3.00m | 53.5% | 32 |
| 30d · 946 · 1 | Balanced | 0.00m | 2.06m | 1.91m | 3.33m | 46.7% | 27 |
| 30d · 946 · 1 | Moderate | 0.06m | 2.06m | 1.86m | 2.96m | 51.1% | 25 |
| 90d · 231 · 2 | Balanced | 0.00m | 12.47m | 9.52m | 10.11m | 54.3% | 72 |
| 90d · 231 · 2 | Moderate | 0.10m | 12.59m | 9.78m | 9.90m | 53.5% | 78 |
| 90d · 231 · 2 | High | 0.25m | 12.41m | 9.47m | 10.32m | 55.8% | 76 |
| 90d · 946 · 2 | Balanced | 0.00m | 12.41m | 9.39m | 9.67m | 60.4% | 71 |
| 90d · 946 · 2 | Moderate | 0.11m | 12.36m | 9.58m | 9.58m | 59.6% | 75 |
| 90d · 946 · 2 | High | 0.25m | 12.52m | 9.73m | 9.83m | 56.5% | 75 |

### Operating and settlement measures

| Days · seed · weekly frequency | Case | Freight $/chargeable kg | Freight $/tonne-km | Average flight revenue | Allocated margin | Human-pilot pay | Otto recorded contribution |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 30d · 231 · 1 | Balanced | $3.34 | $0.789 | $85,677 | 14.8% | $0.89m | $1.42m |
| 30d · 231 · 1 | Low | $3.34 | $0.789 | $85,677 | 14.8% | $0.89m | $1.42m |
| 30d · 231 · 1 | Moderate · empty returns | $3.35 | $0.789 | $85,415 | 14.6% | $0.88m | $1.44m |
| 30d · 231 · 1 | Moderate · fewer human feeders | $3.50 | $0.793 | $88,453 | 13.3% | $0.66m | $0.94m |
| 30d · 231 · 1 | Moderate · lower yields | $3.27 | $0.773 | $84,066 | 13.2% | $0.88m | $0.69m |
| 30d · 231 · 1 | Moderate · extra feeders | $3.14 | $0.733 | $80,054 | 15.2% | $1.10m | $0.68m |
| 30d · 231 · 1 | Moderate · interrupted Otto | $3.24 | $0.785 | $83,160 | 17.3% | $0.87m | $2.01m |
| 30d · 231 · 1 | Moderate | $3.34 | $0.790 | $85,888 | 15.0% | $0.89m | $1.60m |
| 30d · 231 · 1 | Moderate · NA only | $3.32 | $0.788 | $85,093 | 14.3% | $0.88m | $1.45m |
| 30d · 231 · 1 | High | $3.35 | $0.789 | $85,691 | 14.9% | $0.88m | $1.69m |
| 30d · 231 · 1 | High · NA only | $3.34 | $0.788 | $84,889 | 14.1% | $0.87m | $1.34m |
| 30d · 231 · 2 | Balanced | $3.51 | $0.782 | $89,155 | 11.2% | $0.89m | $1.18m |
| 30d · 231 · 2 | Moderate | $3.51 | $0.782 | $89,093 | 11.2% | $0.89m | $1.16m |
| 30d · 946 · 1 | Balanced | $3.35 | $0.785 | $84,367 | 13.7% | $0.87m | $1.39m |
| 30d · 946 · 1 | Moderate | $3.35 | $0.783 | $84,906 | 14.0% | $0.88m | $1.45m |
| 90d · 231 · 2 | Balanced | $3.51 | $0.790 | $88,439 | 10.7% | $2.58m | $2.77m |
| 90d · 231 · 2 | Moderate | $3.52 | $0.788 | $88,784 | 11.1% | $2.58m | $3.23m |
| 90d · 231 · 2 | High | $3.51 | $0.788 | $87,718 | 10.1% | $2.57m | $2.26m |
| 90d · 946 · 2 | Balanced | $3.54 | $0.784 | $88,343 | 11.1% | $2.59m | $2.59m |
| 90d · 946 · 2 | Moderate | $3.54 | $0.786 | $88,335 | 10.8% | $2.61m | $2.19m |
| 90d · 946 · 2 | High | $3.55 | $0.789 | $88,184 | 10.6% | $2.61m | $2.27m |

## What changed operationally

The weekly 20,000–30,000 lb/day case matched Balanced in admitted freight and rotation results for seed 231. Moderate weekly export utilization changed by +0.60 percentage points in seed 231 and −0.91 points in seed 946. Under the same seed and 30-day horizon, moderate twice-weekly operation reached 41.8% outbound utilization and recorded −$4.74m across 41 closed rotations. The North America-only moderate case recorded 38.8% outbound utilization and −$3.45m across priced closed rotations.

The 90-day seed-231 moderate strategy admitted 100,352 supplemental lb. Of the North America-bound cohort, 12,587,935 lb were unloaded in the region and 9,780,222 lb reached their commercial destination. Balanced reached 9,523,603 final lb. High added 254,995 supplemental lb and recorded −$14.79m across the priced closed rotations. The highest individual outbound payload utilization was 57.0%, below the earlier screening's 95–99%.

The 90-day seed-231 moderate roster recorded roughly 23.0 million eligible offered lb for 31.7 million lb of combined outbound payload allowance. Weak returns and the gap between stock, feasible packing and final delivery limited the rotations.

### Representative aircraft and sectors

Seed 231, 90-day moderate, twice weekly. Contributions follow recognition on each recorded sector. The full rotation results above also include technical and positioning legs.

| Trunk direction and aircraft | Outbound / return flights | Outbound payload | Return payload | Known allocated outbound contribution | Known allocated return contribution |
| --- | ---: | ---: | ---: | ---: | ---: |
| VHHH → PANC B77F | 38 / 38 | 42.7% | 4.8% | −$0.47m | −$6.02m |
| ZSPD → PANC B748F | 26 / 26 | 40.7% | 0.8% | $1.23m | −$5.10m |
| ZGGG → PANC B748F | 26 / 26 | 40.1% | 1.9% | $1.41m | −$5.56m |
| RKSI → PANC MD11F | 25 / 25 | 46.4% | 3.3% | $1.44m | −$3.10m |
| RKSI → KLAX B77F | 13 / 12 | 41.5% | 1.2% | $0.81m | −$2.43m |

Human feeders in this case carried 2,813,484 gross sector lb on 78 flights, compared with 72 flights in Balanced. The source share of fully allocated feeder expenses was $3.27m on human flights and $0.68m on Otto flights. The network totals include $5.08m in newly recognized native AWB effects from those feeders. Across the paired 90-day moderate cases, fully allocated closed rotation contribution was −$14.09m and −$14.68m.

### Stress and financial compatibility

- The weekly moderate reference, empty returns and lower yields recorded −$3.34m, −$3.55m and −$4.17m respectively across priced closed rotations. The lower-yield case's treasury movement was $5.66m compared with $6.70m in the reference.
- Reduced human activity cut qualifying human feeder flights from 26 to 6. Extra feeders increased the count to 32. The interrupted roster completed 16 Pacific rotations, compared with 25 on the reference roster. The interrupted case lost freight-carrying opportunities and avoided the corresponding flight expenses.
- The 90-day seed-231 moderate and Balanced cases both recorded $20,137 in known Interline AWB revenue, with 17 unresolved partner AWB legs in moderate. Those legs were excluded from verified revenue. The reconciled network totals retained 128 deferred AWB legs in moderate, including movement through a technical stop.
- The 90-day seed-231 moderate case posted 27 dated lease debits totaling −$18.06m. All 21 cases reconciled to the underlying postings and recorded positive network treasury movement. Every roster recorded an aggregate loss across its priced closed Pacific rotations.
- Hosted stock-tick p95 ranged from 91 to 301 ms across the retained fixture runs. Threshold, restart, unaffected-airport and multi-source behavior are covered by regression tests.

## Recommended initial configuration and readiness

Keep all strategic sources disabled in production. Start any further isolated trial with **RKSI at 60,000 lb/day, 90% North America and 10% Europe, PANC preferred, weekly MD11F lift**, with the other source airports inherited. Leave standard-native distribution and unused-share redistribution off. The reason for narrowing the trial is the observed RKSI–PANC outbound load and usable MD11F lift. Evaluate the return and feeder chain against the same cost and treasury criteria before requesting acceptance. Keep the VHHH, ZSPD and ZGGG profiles as isolated comparisons. The brief has the Staff workflow, temporary capacities and Shenzhen and Zhengzhou connectivity findings. [Strategic Export Source guide](designated-export-sources.md).

The combined worktree passed 13 targeted backend suites and five Chromium suites after reconciling DC-03B, FLEET-01 and FIN-03. Draft PR #238 retains the owner-controlled activation and rollback. Production activation remains pending owner acceptance and credible complete-rotation economics. The proposed private project update is recorded in the [PAC Roadmap proposal](roadmap.md).

The four hosted checks run on the PR head. The Chromium job retains the desktop editor, mobile editor and Demand Explorer captures after the browser suite finishes, including captures from a run with a failure elsewhere. [Staff workflow captures](https://github.com/joemcf09/pac-acars/actions/runs/52171164948).

[Machine-readable observations](strategic-export-observations.json) · [Hosted case records and source snapshot](https://github.com/joemcf09/pac-acars/actions/runs/52174604852)
