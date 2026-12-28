# SOC and Otto verification after PAC-OPT-01

The later commercial service correction has a separate 32-day matched Scenario B assessment. [Corrected one-daily-departure results](scenario-b-commercial-correction.md).

The candidate incorporates upstream `eb0315bccc9018388d90bd609827137d21bffd66`, including PRs #244, #245 and #246. The replay uses isolated synthetic PAC databases, checked-in tariffs and schedules, and a fixed background roster per seed. An owner-authorized staging snapshot was unavailable. Earlier measurements remain linked for comparison. [Development replay history](corridor-replay.md) · [Staff and rollback workflow](README.md).

## SOC-ROT-01

- Basic availability gives the existing demand model access to a commercial market. It contributes zero published departures. Advanced and mixed rotation occurrences supply dated evidence. PAC counts an underlying timed departure through a standalone service or its rotation projection, and measures actual throughput from completed commercial spans.
- A committed aircraft contributes its limiting same-tail sector payload to the existing capacity-based queue reference. The reference uses the greater of that committed lift and the prior reference. It counts each tail once. An assignment holds the tail across intermediate sectors, including an authorized occurrence that Staff later deactivates. Deactivation stops advertising new departures for the rotation.
- The booking tests publish simultaneous VHHH–PANC–KCVG and VHHH–PANC–KLAX routes in Basic, Advanced and mixed scheduling. Two separate aircraft reserve their rotations against the same underlying VHHH–PANC service. The public commercial projection has one market for each final destination and one commitment for each distinct tail. It has no additional standalone VHHH–PANC departure. Cancellation clears the reservations. The legacy transition removes the SOC catalogue projection and the human ACARS test carries an existing protected shipment through the transition.
- A dated-only replay published three underlying schedule sectors, launched two assigned B77Fs against the shared scheduled VHHH–PANC sector, and completed four actual flights. Both rotations kept their AWBs on the same tail at PANC. Both AWBs delivered at their authorized final airport with a single recognition effect each and zero remaining balance. [Dated-only run](evidence/reconciled-advanced.json).
- Staff workflows exercise creation, validation, preview, publication, duplication, deactivation, and archival. [SOC configuration](screenshots/staff-rotations.png) · [SOC preview](screenshots/staff-rotation-preview.png).

## OTTO-ROT-01

PAC-OPT-01 keeps its independent Otto polling interval, writer-contention handling and commit metrics. Due flights and resumed ground stops share that worker. A release evaluates new freight through the next commercial unloading point, and can match later destinations when that point has onward commercial connectivity under the existing rules. Technical stops retain the AWB aboard on the assigned aircraft. Flight settlement uses the existing once-only coverage and recognition rules.

The automated and browser tests cover preferred, imported and PAC Estimated routing, policy changes, put-on-hold decisions, sequential release after restart, same-tail custody, commercial loading, maintenance and ACMI constraints, simultaneous human and automated claims, map interpolation, and financial reconciliation. [Dispatch](screenshots/rotation-dispatch.png) · [Preferred Routings](screenshots/preferred-routings.png) · [Route map](screenshots/preferred-route-map.png) · [Ground stop on mobile](screenshots/rotation-ground-stop-mobile.png) · [Airborne waypoint](screenshots/airborne-waypoints.png) · [Settled rotation](screenshots/rotation-settlement.png).

## Fixed-intake corridor comparison

PR #245's original 150,000 lb/day North American test delivered 2,336,565 lb for two daily commercial PANC services and 685,701 lb for the two same-aircraft through services. Operating contribution was −$6.80M and −$11.36M respectively. [DC-04H sensitivity at bc8e938](https://github.com/thunder175/pac-acars/blob/bc8e9380d762aeab3b8bc1f9785299307e07eab8/docs/dc-04/corridor-sensitivity.md).

The controlled replay feeds each arm the same issued AWBs and commercial terms, opening inventory, aircraft allowances, elapsed flight times, arrival windows and background operations. Each seed used 14 days and a two-day runout. Both arms completed 112 dedicated sectors and the same 240 background sectors. The two dedicated rotations shared the Basic Hong Kong–Anchorage schedule, and used distinct committed aircraft to Cincinnati and Los Angeles. The comparison matched all 539 and 546 VHHH AWB identities, weights, destinations and receipt times by seed. The technical arm recorded 210 and 222 VHHH AWBs retained aboard, each with a single final arrival.

| Seed | Identical VHHH NA intake | Commercial PANC final delivery | Technical PANC final delivery | Commercial contribution | Technical contribution |
| --- | ---: | ---: | ---: | ---: | ---: |
| 231 | 3,059,185 lb | 2,392,288 lb | 1,544,503 lb | −$3,564,155 | −$7,389,995 |
| 946 | 3,094,286 lb | 2,347,365 lb | 1,603,174 lb | −$3,263,983 | −$7,048,919 |

- PANC itself was the final destination for 1,053,434 lb and 1,066,372 lb delivered exclusively by the commercial arm. Technical PANC does not serve that market. The commercial warehouse pool forwarded 744,261 lb and 703,347 lb to final delivery, including freight both arms delivered. The portion delivered exclusively by pooling was 23,602 lb and 18,858 lb, all for PABE.
- The commercial arm collected another 1,154,211 lb and 1,262,763 lb from other origins. Those pounds contribute to utilization and operating results without changing the native VHHH delivery counts.
- In the commercial arm, 19,754 lb and 19,180 lb at PANC had no documented timely onward window. Another 105,386 lb and 184,836 lb had a documented window and had yet to reach final by cutoff. The latter category includes eligibility and loading constraints and does not establish that an available reservation was missed. The matched movement counts rule out a difference in completed aircraft movements.
- The technical arm delivered 229,251 lb and 341,039 lb that the commercial arm did not deliver. Every VHHH North American AWB loaded on the dedicated through trunk stayed aboard the assigned aircraft and reached its recorded final destination. The direct-match correction removed the dependency on an artificial PANC warehouse routing step. Catalogue eligibility and operational capacity still applied. KLAX eligibility for the synthetic 747s required isolated aircraft eligibility overrides, which are recorded in the raw runs.
- Seed 231 AWB 901-10000266 traces 9,140 lb from VHHH to KCVG. Both arms reserved it for ORT01, arrived at PANC at 10:12 UTC, reserved it onward after 90 minutes, and delivered it at 18:14 UTC. The technical arm transferred the same AWB to the next sector under the protected aircraft reservation. The commercial arm released it into warehouse custody and reselected it. The technical arrival produced no final delivery or second charge. Each treasury bridge balanced. [AWB traces and replay manifests](evidence/reconciled-pairs.tar.gz).

## Coupled 30-day network

These runs use normal stock generation and admission on the published network. Intake can respond to the destinations, available capacity and completed flights. Both main comparison seeds use the broader catalogue roster and published SOC rotations. The baseline keeps existing human and Otto traffic. The rotation cases replace the background corridor departures with dedicated aircraft of the same type and cadence. C, E and F use the representative roster for the supplemental scenarios.

| Scenario | Seed | Background flights | Actual dedicated 747 departures from VHHH | Dedicated sectors | VHHH NA final delivery | Dedicated operating contribution |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Catalogue baseline | 231 | 1069 | 0 | 0 | 619,568 lb | — |
| Catalogue baseline | 946 | 1069 | 0 | 0 | 846,167 lb | — |
| Two technical PANC rotations | 231 | 1026 | 60 | 240 | 3,618,285 lb | −$12,725,038 |
| Two technical PANC rotations | 946 | 1026 | 60 | 240 | 3,553,576 lb | −$13,158,023 |
| Two commercial PANC rotations | 231 | 1026 | 60 | 240 | 5,701,198 lb | −$8,506,886 |
| Two commercial PANC rotations | 946 | 1026 | 60 | 240 | 5,783,675 lb | −$7,900,241 |
| One 747 plus human widebody service | 231 | 523 | 30 | 120 | 2,112,927 lb | −$8,409,478 |
| Seven-sector onward cycle | 231 | 480 | 30 | 210 | 15,040 lb | $3,325,226 |
| Mixed scheduling plus human widebody service | 231 | 523 | 60 | 240 | 4,933,647 lb | −$14,921,204 |

Scenario E allocated three prepositioned tails and carried 13,403,116 unique pounds from other origins. After aircraft allocation its contribution was −$2,901,124. Its extra stops accessed other markets and contributed little to the original VHHH North America objective.

The mixed case uses the dated PANC–KCVG leg's actual forward availability when building the shared demand network. It delivered 4,933,647 lb on the reconciled implementation. The earlier development run delivered 5,508,483 lb with the same 240 dedicated movements. The latest values reflect the corrected dated-service evidence. [Development results](corridor-replay.md#additional-routes-on-merged-upstream).

## Daily VHHH 747-8F over 90 days

Each seed planned one daily VHHH–PANC–KCVG–PANC–VHHH rotation with a technical outbound PANC stop and a commercial return pickup there.

| Measure | Seed 231 | Seed 946 |
| --- | ---: | ---: |
| Actual consecutive VHHH departures | 32 | 32 |
| Completed dedicated sectors | 128 | 128 |
| Later intended departures held | 58 | 58 |
| Outbound weight utilization | 12.32% | 12.05% |
| Outbound cube utilization | 10.65% | 10.66% |
| PANC–VHHH return weight utilization | 4.38% | 3.58% |
| PANC–VHHH return payload | 413,657 lb | 338,386 lb |
| PANC–VHHH return operating contribution | −$5,123,647 | −$5,290,454 |
| PANC–VHHH losses on empty returns | −$1,498,576 | −$1,498,576 |
| VHHH NA admitted | 5,644,914 lb | 5,509,310 lb |
| VHHH NA retained and carried onward | 24,389 lb | 52,508 lb |
| VHHH NA delivered to final | 24,389 lb | 52,508 lb |
| VHHH NA finalized by dedicated aircraft | 15,709 lb | 51,468 lb |
| VHHH NA withdrawn / open | 5,459,313 / 161,212 lb | 5,326,760 / 130,042 lb |
| Dedicated revenue | $9,545,970 | $8,919,804 |
| Dedicated operating cost | $19,756,779 | $19,734,265 |
| Dedicated operating contribution | −$10,210,809 | −$10,814,461 |
| Dedicated fully allocated contribution | −$14,387,449 | −$14,991,101 |
| Dedicated AWB recognition before roundoff to flight dollars | 954,597,110 cents | 891,980,469 cents |
| Fixture-wide lease cash | −$13,680,000 | −$13,680,000 |
| Whole-network treasury movement | $16,040,692 | $14,523,295 |
| Treasury bridge difference | $0 | $0 |
| Scratch database at close | 123.0 MB | 121.4 MB |
| Median due worker time | 25.3 ms | 32.2 ms |

Two prepositioned tails alternated every 48 hours. A cycle took 38 hours 58 minutes from first departure to the return arrival, leaving 9 hours 2 minutes before the next scheduled release of that tail. Each tail completed 16 duties and reached 508.8 flight hours. PAC's 500-hour A-check requirement grounded both at VHHH. The release safeguard held the remaining 58 days. Keeping that cadence would require actual maintenance clearance within the rotation plan or another eligible and available aircraft.

The recorded return loads and flight costs left both seeds with operating losses. The modeled outbound demand, payable through cargo and available backhaul did not support a profitable daily dedicated aircraft. No maintenance release, additional airframe, synthetic freight uplift or tariff adjustment was introduced to extend the result.

## Demand sensitivity

Each seed-231 case used two published technical rotations and an identical 14-day schedule. Regional targets represent 100% North America, and some exceed the live Staff limit for sensitivity purposes only.

| North America target per day | Admitted | Final delivered | Outbound payload use | Dedicated operating contribution |
| ---: | ---: | ---: | ---: | ---: |
| 15,000 lb | 3,295,891 lb | 1,513,574 lb | 24.21% | −$7,188,713 |
| 50,000 lb | 3,342,641 lb | 1,498,287 lb | 23.44% | −$7,458,058 |
| 100,000 lb | 3,372,427 lb | 1,515,634 lb | 24.05% | −$7,203,018 |
| 120,000 lb | 3,446,761 lb | 1,502,032 lb | 23.81% | −$7,363,673 |
| 150,000 lb | 3,445,404 lb | 1,503,811 lb | 23.83% | −$7,356,862 |
| 200,000 lb | 3,538,378 lb | 1,594,653 lb | 24.32% | −$7,184,153 |
| 300,000 lb | 3,470,118 lb | 1,576,217 lb | 24.46% | −$7,148,348 |

Every treasury bridge balanced. Changing the floor left all seven dedicated cases below operating break-even.

[Raw 30-day, 90-day and target sensitivity runs](evidence/reconciled-replays.tar.gz) · [Machine-readable summary](evidence/reconciled-summary.json.gz).

### Reproduce the acceptance runs

Use a fresh output directory outside the checkout. For the fixed-intake comparison, extract the matched receipts from the [paired evidence archive](evidence/reconciled-pairs.tar.gz) and pass the same seed's receipt path to both arms. Each CLI invocation creates and removes its own temporary database.

```sh
python tools/otto_corridor_replay.py --scenario unload --seed 231 --days 14 --matched-admissions /tmp/otto/matched-231.gz --output /tmp/otto/paired-unload-231.json
python tools/otto_corridor_replay.py --scenario D --seed 231 --days 14 --matched-admissions /tmp/otto/matched-231.gz --output /tmp/otto/paired-D-231.json
python tools/otto_corridor_replay.py --scenario D --seed 231 --days 30 --full-network --output /tmp/otto/full-D-231.json
python tools/otto_corridor_replay.py --scenario B --seed 231 --days 90 --output /tmp/otto/daily-B-231.json
python tools/otto_corridor_report.py /tmp/otto /tmp/otto-summary.json
```

Repeat the principal scenarios with seed 946. For the 30-day baseline and commercial comparison repeat the third command with scenarios A and unload and distinct output names. The target sweep uses scenario D over 14 days with the indicated `--target`. Run `python tools/run_tests.py --no-ui` and `python tools/run_tests.py --ui-only` from the repository. PAC's pull request workflow verifies the Linux and Windows packages.


## Migration and rollback

The migration rehearsal began at merged upstream on a quiescent synthetic database with a published timetable, 58 dated sectors, a previous Otto completion, a native AWB and its commercial terms and recognition, a Staff advisory rotation, and a synthetic company-ledger entry. The candidate applied its startup migrations twice. The upstream application then reopened the same database. Row counts and hashes agreed across all twelve audited tables. Both SQLite integrity and foreign key checks passed at each step. The added instance and preferred routing stores remained empty during this rehearsal. Drain actual live reservations and airborne sectors before rolling back an operational site. [Recorded migration phases](evidence/reconciled-migration.json).

## Performance

In the two-aircraft dated fixture, median Staff release review was 44.3 ms over 10 requests. Median commercial projection was 1.8 ms over 100 reads. The live descriptor HTTP endpoint took 25.3 ms median and the selected route geometry endpoint took 41.4 ms median over 100 requests each. Those timings include local Flask request handling and exclude browser rendering. The two due departures committed in 54 ms in one worker poll. The idle rotation lookup took 0.001 ms median, preferred route lookup took 0.013 ms median, and a bounded restricted-airspace detour took 710 ms median. In the fixed-intake comparison, 224 due calls per arm had medians of 40–59 ms. The full scratch databases ended at 33–36 MB, including background activity and commercial history. These are isolated fixture measurements collected while other replays shared the executor. [Dated fixture timings](evidence/reconciled-advanced.json).

## Roadmap handoff and owner staging

- **SOC-ROT-01** is implemented and has synthetic acceptance evidence for publication, booking and cross-mode compatibility. Record PR #247, the original SOC checkpoint, merged PAC-OPT-01 and DC-04H provenance, the authoritative commercial and committed capacity evidence, and owner validation of the real catalogue and permitted aircraft.
- **OTTO-ROT-01** is implemented and has synthetic acceptance evidence for explicit authorization, persistent sequential execution, preferred and estimated routing, holds, restart recovery, custody and settlement. Record the simultaneous paid delivery test, matched corridor findings, daily 747 maintenance limit, SimBrief reusable-routing rights limitation, and owner confirmation of actual inventory, maintenance availability and intended commercial routes.
- Representative staging requires the owner's approved dataset and permissions. Rehearse a single witnessed release, a concurrent pair, a ground stop and restart, and an interruption safely resolving the tail and AWBs. Reconcile the treasury and verify available fleet and A-check coverage through a full cycle. Apply the [owner rollback checklist](README.md#owner-staging).

The connected GitHub credentials could not read the private PAC Roadmap. These entries are ready for an owner with access. PR #247 remains a draft and production release is an owner decision.

### Hosted checks

The application commit `3b2a7dd` passed 238 backend test files, 49 Chromium test files, the Arch Linux x86-64 package check, and both Windows installer and ZIP checks. The evidence commits contain documentation and replay artifacts. [Hosted application verification](https://github.com/joemcf09/pac-acars/actions/runs/52338842505).
