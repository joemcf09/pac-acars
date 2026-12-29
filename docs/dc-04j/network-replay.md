# DC-04J integrated 90-day replay

The network comparison uses the checked-in representative PAC schedules and fleet at upstream `31e0eb0`. The replay publishes two existing daily 747-8F duties via the PANC technical stop. The commercial destinations are KCVG and KLAX. Each duty returns via PANC, with costs included for the complete cycle. The fixture uses four synthetic 747-8Fs and adds B748F eligibility for PAC7009 and PAC1470 only in the isolated schedule. Those staged qualifications are part of the fixture and do not authorize changes to PAC's live timetable or fleet.

Each seed starts from empty inventory, uses the same planned roster, 150,000 lb/day VHHH North America target, checked-in calibrated tariffs, commercial distribution and dispatch defaults, $3.25/US gal synthetic fuel benchmark, and modeled financial terms. The worker may clear due A-checks at the staged home base after each catalogued downtime. The two-day runout completes settlements and still runs the background network. The 90-day VHHH cohort uses AWB creation dates, while background flight totals include that runout. A Basic-only pair tests the absence of dated schedule evidence. The broad background roster includes Human and Otto narrowbody and widebody operations and local synthetic bridge intake. It does not represent the owner’s live timetable or live external partner obligations.

Warehouse stock, service history and commercial deliveries can respond to dispatch across the coupled cases. The [fixed MD-11F comparison](md11-fixed-manifest.json) holds the AWB quantities constant and isolates the immediate effects of calibration and consolidation. No part of the replay treats a warehouse opportunity or an AWB offered twice as a final delivery. Freight weight flown on two sectors appears in both sector payload totals. It contributes only once to the final-delivery cohort, while recognized revenue follows the existing AWB coverage rules.

The figures report recorded operating contribution separately from fully allocated aircraft contribution and actual lease cash. The existing PAC estimated-fuel method remains in use. Loaded equipment affects structural room and weight-and-balance, while this replay keeps the existing fuel-estimation and cost formulas. Estimates of break-even payload use observed recognized revenue and handling per pound on comparable completed sectors. They extrapolate the observed mix and do not guarantee that additional eligible freight exists at that yield.

## Reproduce

Use a fresh scratch output file for each run.

```bash
python tools/otto_corridor_replay.py --scenario D --seed 231 --days 90 \
  --return-to-service --full-network --priority upstream --packing baseline \
  --output /tmp/dc04j-mixed-231-baseline.json
```

Repeat the command with `intra` and `combined` and seed 946. The Basic pair substitutes `--basic-only` for `--full-network`. The same runner also accepts `calibrated` and `consolidated` for studies holding one of those factors fixed. `python tools/summarize_uld_replay.py` accepts the resulting JSON files and verifies the treasury and dedicated AWB ledger totals.

[Machine-readable results for all eight runs](network-replay-results.json.gz) include sample sizes, source JSON digests, required fiscal accounts, per-sector and complete-cycle metrics, aircraft and operator totals, station custody and commercial destination balances. Freight ton-mile figures use U.S. short tons and statute miles.

## Baseline and maintenance evidence

The 90-day legacy baselines completed 2,940 background sectors and 126 dedicated VHHH departures per seed. Ninety Cincinnati duties and 34 Los Angeles duties completed the full cycle. Two Los Angeles duties reached PANC and were held on continuation when their assigned aircraft could not release the next leg. The other 54 intended Los Angeles duties had no available 747-8F at VHHH. All four recorded A-check returns to service were for the two Cincinnati-route tails at VHHH. The fixture has no equivalent recovery procedure at Anchorage. Compare payload and operating costs on actual flights, and count these holds separately from insufficient cargo demand.

| Seed | 747 net VHHH payload utilization | PANC–VHHH net payload utilization | VHHH NA final deliveries | Complete-cycle recorded contribution | Complete-cycle fully allocated contribution |
|---|---:|---:|---:|---:|---:|
| 231 | 39.40% | 2.10% | 10,041,161 lb | −$7,620,970 | −$24,002,582 |
| 946 | 38.69% | 2.12% | 9,740,178 lb | −$8,313,109 | −$24,694,721 |

The figures for complete cycles exclude the two held duties' already-flown sectors. The raw reports retain their costs and the combined treasury account.

## Packing comparison

The first 30 matched scheduled duty days are complete in both modes and seeds. Each cell is based on 240 completed dedicated sectors, including the returns, with the same roster across the pair. These are a subset of the 90-day replay.

| Seed | Packing policy | Net freight lifted from VHHH | PANC–VHHH net freight | Dedicated operating contribution | Fully allocated contribution |
|---|---|---:|---:|---:|---:|
| 231 | Legacy | 6,580,121 lb | 344,207 lb | −$6,191,956 | −$14,197,096 |
| 231 | Combined | 7,102,911 lb | 401,594 lb | −$4,126,997 | −$12,132,137 |
| 946 | Legacy | 6,377,263 lb | 384,868 lb | −$6,365,632 | −$14,370,772 |
| 946 | Combined | 7,075,436 lb | 341,226 lb | −$4,055,842 | −$12,060,982 |

Consolidation and calibration increased outbound freight in both early cohorts. The return effect differed by seed. The complete rotations still recorded operating losses despite carrying more outbound freight.

## Completed mixed-network comparison

The two legacy and two calibrated consolidated runs used matching seeds and duty plans. Each ran 2,940 background flights plus 498 dedicated sectors. Two grounded duties with already-flown sectors are accounted for separately from the 124 completed rotations per arm. The summary retains both cohorts and the full treasury.

| Seed | Packing | 747 outbound net load factor | Net freight flown from VHHH | VHHH NA final deliveries | Closed-cycle operating contribution | Closed-cycle fully allocated contribution |
|---|---|---:|---:|---:|---:|---:|
| 231 | Legacy | 39.40% | 14,540,806 lb | 10,041,161 lb | −$7,620,970 | −$24,002,582 |
| 231 | Combined | 42.48% | 15,676,391 lb | 10,824,266 lb | −$4,064,886 | −$20,446,498 |
| 946 | Legacy | 38.69% | 14,279,656 lb | 9,740,178 lb | −$8,313,109 | −$24,694,721 |
| 946 | Combined | 42.22% | 15,580,433 lb | 11,172,551 lb | −$3,247,089 | −$19,628,701 |

- The outbound gross load factor including equipment reached 46.52% and 46.22%. The share of available outbound 747 positions occupied fell from 96.65% to 93.91% and from 96.10% to 92.90%. Absolute use rose from 42.52 to 45.02 and from 42.29 to 44.53 positions per departure because the calibrated 747 has four more positions. The candidate carried 1.48–1.49 million equipment pounds across those outbound sectors.
- The return from PANC used 2.24% and 2.11% of net route allowance in the candidate and lost $21.54M and $21.68M across all completed return sectors. Both corridors still lost money over complete duties. For KCVG, recorded losses fell from $3.95M to $1.51M and from $4.48M to $0.79M. For KLAX they fell from $3.67M to $2.55M and from $3.83M to $2.45M.
- On completed duties, a recorded sector averaged $144.6k or $146.3k of recognized revenue and $152.8k of direct operating cost in the candidate. Weighted cost per freight tonne-km fell from $0.780 to $0.741 and $0.793 to $0.736. Recognized revenue per tonne-km stayed near $0.70. Approximate break-even averaged 76.8k and 76.7k net lb per completed sector at the observed revenue mix, compared with 72.6k and 73.3k actually carried. The technical outbound sector defers revenue, so a sector-by-sector break-even figure cannot be inferred from a zero recognized amount there.
- The reported VHHH North America cohort expiration rate fell from 27.55% to 26.95% and 29.44% to 25.85%. Expired weight increased by 171,745 lb in seed 231 and declined by 202,641 lb in seed 946. Both seeds admitted more freight as the coupled network changed. This captures admission and service feedback in addition to the direct packing effect.
- The MD-11F background subset completed 158 sectors in each case. Calibrated consolidation reduced position occupancy from 79.45% to 59.18% and 77.11% to 59.41%. Nevertheless, net carried weight fell by 759,570 lb and 408,184 lb. Recorded contribution fell from $1.44M to $0.06M in seed 231 and from $0.58M to a $0.16M loss in seed 946. The fixed manifest proves a space benefit at matched freight. The coupled MD-11F results show that fewer occupied positions can coexist with poorer revenue, a lighter cargo mix and tighter physical limits.
- The 2,940 background flights improved combined net utilization from 49.94% to 52.18% and 49.61% to 52.11%. Recognized background contribution increased by $7.57M and $8.50M. Human compensation increased from $4.66M to $5.01M and $4.65M to $5.03M. Both candidate treasuries balanced exactly and increased by $42.43M and $42.85M over the fixture after recurring lease obligations. These network totals are distinct from dedicated-route operating and fully allocated contribution.
- Across the same 998 due Otto worker calls per run, median duration changed from 27.85 to 38.70 ms and 27.43 to 37.84 ms. These are shared-executor timings captured before the equivalent full-deck pruning optimization. The separate [large-inventory benchmark](release-benchmark.json) verifies that optimization against an exhaustive selection.

The later full-deck precheck rejects only AWBs that could not fit any of the existing compatible open units when no unused positions remain. It leaves tariffs, room and packing assignments untouched and preserved the full ordered set of 92 selected AWBs when compared with exhaustive selection. The later technical handling timeline change affects display only. The replay cases used the same calibrated equipment and position catalogue shipped on this branch.

### Intra-AWB consolidation with the legacy position model

| Seed | 747 outbound net load factor | VHHH NA final deliveries | Closed-cycle operating contribution | Closed-cycle fully allocated contribution |
|---|---:|---:|---:|---:|
| 231 | 40.61% | 9,855,306 lb | −$5,933,249 | −$22,314,861 |
| 946 | 39.91% | 9,814,838 lb | −$6,293,028 | −$22,674,640 |

The intra-AWB arm improved outbound utilization and operating contribution in both seeds. Seed 231 delivered 185,855 fewer VHHH-origin North American pounds than the legacy arm. The mixed-network background recorded about $78.2M in contribution in both intra-AWB seeds. This arm retains the legacy position model's tare and local-cube assumptions, so its financial result is an algorithm-only comparison. The fixed five-way packing comparison separates that assumption from the combined release constraints.

## Basic schedule sensitivity

Seed 231 ran the same 3,104 background flights, 126 dedicated VHHH departures and 124 full rotations in both arms. The paired fixture reports 54 missed launches and two partial rotations separately.

| Packing | 747 outbound net load factor | 747 net return load factor | VHHH NA final deliveries | Expired VHHH NA freight | Closed-cycle recorded contribution | Closed-cycle fully allocated contribution |
|---|---:|---:|---:|---:|---:|---:|
| Legacy | 39.17% | 4.69% | 10,322,041 lb | 3,647,768 lb | −$5,324,468 | −$21,706,080 |
| Combined | 43.24% | 4.93% | 11,732,414 lb | 2,858,776 lb | $848,198 | −$15,533,414 |

Combined packing increased final deliveries by 13.66% and reduced expired weight by 21.63%. The candidate's direct operating margin was 1.10%. Fully allocated contribution remained $15.53M below break-even across complete cycles. Background recognized contribution rose from $56.40M to $60.89M and treasury movement rose from $25.74M to $36.23M. Both treasury bridges balanced to zero. The Basic case's stronger return mix and recognized outbound revenue are properties of that synthetic schedule and seed.

## Interpretation and acceptance

The mixed network spans Advanced and Basic route evidence. The Basic sensitivity removes dated departures from the surrounding network. The dedicated 747s retain their explicit Otto duties and published physical legs in both designs so rotation completion and custody remain observable. The Basic comparison is one seed with two arms. The paired two-seed comparison uses the mixed network, and the fixed-inventory replay holds the equipment-only and consolidation-only factors apart.

The replay is synthetic. It cannot establish the owner’s maintenance turnaround, full production cargo mix, exact MD-11 loading envelope, or live partner economics. It excludes actual Interline obligations and live ACMI contracts. Existing partner, protected shipment and contracted-release behavior are exercised by local synthetic fixtures and hosted regressions. Sector reason summaries retain PAC's joint whole-AWB weight, cube and position result when the release did not identify a single cause. Exposure counts in release reviews can repeat the same AWB. The observed origin throughput interval includes first-sector block time and is not a warehouse dwell measure.

The evidence supports owner staging of the packing and loadsheet changes. Use the checklist in the [calibration and architecture guide](loading-calibration.md) before approving a merge. Dedicated cycles still lose money on a fully allocated basis in every arm, and the MD-11 network sensitivity warrants comparison against the owner's most representative loading and roster evidence. The packing changes do not depend on balancing those losses with higher tariffs or assumed return demand.
