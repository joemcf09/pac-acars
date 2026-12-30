# DC-06 replay and verification

> This report records the earlier departure-capture implementation and remains a historical control. See the [revised research evaluation](research-verification.md) for results against the superseding requirement.

## Staged sensitivity

The corrected screening used one warm-up day and three measured days. It used the tracked catalogue and the representative roster, including published SOC technical-span examples. The starting databases, tariffs, operating costs, times, random seeds and pilot and Otto activity were matched. The separate model warm-ups can produce different opening warehouse inventories.

| Seed 231 | Commercial flights | Empty commercial | Net freight ÷ gross allowance | Final AWBs delivered | AWBs expired | Recorded freight | Operating expenses | Contribution |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Upstream main | 57 | 4 | 41.76% | 283 | 3 | $3,901,409 | $3,954,080 | −$52,671 |
| 35% | 57 | 3 | 43.06% | 300 | 2 | $4,139,498 | $3,959,123 | $180,375 |
| 45% | 57 | 2 | 43.53% | 341 | 1 | $4,200,848 | $3,960,969 | $239,879 |
| 55% | 57 | 2 | 44.27% | 348 | 1 | $4,260,389 | $3,963,815 | $296,574 |

The denominator in this table is the replay's gross allowable payload. The numerator excludes tare. The [machine-readable replay](screening-replays.json.gz) records gross loaded payload, ULD tare, position and volume utilization independently. Contribution includes completed positioning sectors.

At 45%, the three matched seeds had 171 commercial flights per case. Empty commercial flights fell from 16 to 8, final deliveries rose from 856 to 978 and expiries fell from 10 to 6. Total operating contribution moved from −$271,596 to $815,637. The candidate admitted 88 supplemental AWBs and observed 83 reach their final destinations within the measured windows. Median and p95 stock tick times are reproducible from the raw timing samples, which include Cloud runner load.

45% is the recommended starting point for owner-approved staging. In seed 231 it removed as many empty commercial departures as 55% while admitting 26,203 lb less departure freight. The three short seeds warrant a longer trial and leave inventory growth and network profitability open over the proposed 90 days.

## Catalogue checkpoint and correction

After 14 warm-up days, the first three measured days of the matched catalogue run had 109 commercial operations per case with one empty operation each. The first candidate increased final deliveries from 632 to 646, with 522 and 535 on time respectively. Treasury reconciliation had zero bridge difference in both cases. Expiries rose from 233 to 366. The candidate admitted 32 departure-backed AWBs, alongside 149 more organic AWBs than upstream. Every expiry in both cases was non-departure freight. The across-the-network organic allowance raised intake on open markets that lacked enough actual lift. DC-06 preserves the original organic baseline and captures the incremental freight at genuine departure planning.

The [checkpoint data](catalogue-3day-checkpoint.json) records the matched period, income and treasury, and on-time, origin–destination and source counts. It precedes the organic correction and is not evidence of long-run acceptance.

## Controlled corridor planning

The [paired corridor fixtures](controlled-corridors.json) use isolated starting stock and tracked routes. The KCVG–KSFO fixture has 372,000 lb at the airport, of which the 45% candidate selects 4,800 lb by using a direct KSFO AWB and one KLAX road-feeder AWB. It adds four whole AWBs in each case. The B757F departs planning with 25,346 lb net and 28,648 lb gross. The B767F departs planning with 37,683 lb net and 43,271 lb gross. These are preliminary loads and carry no recognized revenue.

The same planner was run for KLAX, KONT, KSEA, KMIA, KJFK, KDFW and a KCLT feeder using mixed cargo aircraft. International cases covered ZSPD–PANC, RKSI–PANC, KCVG–EDDP and KMIA–SPJC with return legs, and the VHHH–PANC–KCVG technical span and return. The VHHH–PANC–KLAX B747-8F tests a replay-only aircraft assignment because the tracked PANC–KLAX route does not list that type. The candidate tenders on the technical spans retained the commercial final airports, with zero PANC-final tenders from those opportunities.

Reproduce with `python tools/replay_departure_corridors.py --scratch <directory> --output <new-json-path>`.

## Daily Pacific 747-8F duty

The [14-day rotation fixture](daily-747.json) used the tracked VHHH–PANC–KCVG–PANC–VHHH duty and both catalogue B747-8F tails. Anchorage was technical in both directions. Both cases completed 14 full duties and 56 sectors without a missed departure. The two tails maintained continuity and observed at least 75 minutes of ground time. The PAC maintenance program was enabled and the existing dispatch restrictions applied. Neither tail entered a maintenance hold in this window and the fixture used no third reserve aircraft.

The disabled case was an empty-duty boundary case. Its stock tick ran before each day's release with prospective traffic limited to the four fixture routes. The candidate tendered 394 native departure-backed AWBs totaling 3.026 million lb, delivered all of them, and recognized no commercial revenue at the technical stop. Outbound freight averaged 113,937 lb net per duty and return freight averaged 102,221 lb. Both directions retained their original AWBs through PANC.

| 14 completed duties | Feature disabled | 45% |
| --- | ---: | ---: |
| Freight revenue | $0 | $12,951,204 |
| Operating expense | $9,675,708 | $10,005,152 |
| Operating contribution | −$9,675,708 | $2,946,052 |

Operating expenses include the current modeled maintenance and ownership charges on flown sectors. This case did not incur a maintenance recovery or additional reserve tail allocation. The shipped global ring is a 777F pilot tour in the source catalogue, without an ordinary Otto rotation release. This fixture did not recast its programme as a new scheduled service.

An early run exposed a review-order mismatch while newer freight was being added alongside older departure freight. After the review began using the same canonical warehouse selection as dispatch, all 14 candidate duties completed. Reproduce with `python tools/replay_departure_747_duty.py --scratch <directory> --output <new-json-path>`.

## Performance and operational checks

The 100,000-active-AWB fixture distributes inventory across the tracked network. KCVG holds 155 AWBs, or 372,000 lb, with 2,400 lb of primary KSFO freight and 2,400 lb eligible for the KLAX road feeder. The benchmark uses the real preliminary-loadsheet and booking APIs from an upstream worktree and the candidate. The reusable benchmark also exercises concurrent human and Otto requests. The results report wall and thread CPU time, p50 and p95, and approximate process peak RSS. Timing includes application work and SQLite access.

After reusing the warehouse read, each warm preliminary load sheet executed a median of 38 SQLite statements for a human and 40 for Otto in both revisions. Booking used 98 statements upstream and 130 on the candidate, which reserved five AWBs in this fixture versus one upstream. The first candidate planning call admitted four AWBs in one writer transaction. Repeat loadsheets opened no writer transaction.

| Request at 100,000 active AWBs | Upstream median / p95 | Candidate median / p95 |
| --- | ---: | ---: |
| Human preliminary loadsheet | 200 / 347 ms | 231 / 420 ms |
| Otto preliminary loadsheet | 59 / 84 ms | 102 / 198 ms |
| Human booking | 88 / 288 ms | 140 / 310 ms |

Each row summarizes ten sequential instrumented samples on the Cloud runner. The larger approved manifests add validation and packing work, particularly for Otto. Process peak RSS was about 191 MiB per process, including fixture creation. In the separately instrumented run, the first supplemental generation took 214 ms, with 27 ms from writer entry through commit. The optimized 747 fixture observed Otto worker p95 latency of 57 ms disabled and 637 ms with capture, with maximum writer acquisition wait of 1 ms. The dispatch now reuses its planned fuel and routing during capture. The remaining cycle-time increase comes with more generation and whole-AWB packing. Repeat forecasts and peak contention remain staging acceptance measures.

The isolated acceptance checks exercise pilot and Otto competition for one opportunity, AWB identity, aircraft changes, refreshes, automatic versus manual and empty loading, cancellation and recreation, read-only Staff estimates, feature disablement, gross SimBrief payload, and protection of existing bookings. The browser captures are from an isolated fixture with a tracked KCVG–KSFO route. The local Linux package was installed, launched, upgraded and uninstalled. The deployment harness passed real virtual-environment deployment, health and rollback checks, with failures in systemd verification and the first migrated health poll. Native Windows packaging was unavailable in this Linux workspace.

## Remaining activation evidence

- The 14-day warm-up and 90-day full-network comparison requires three complete matched seeds. Any incomplete run is excluded from the conclusions above.
- The daily 747 exercise covered two actual catalogue tails under the maintenance program. A longer window is needed to assess maintenance holds, reserve lift and recovery costs.
- Confirm route-level and regional findings, unique on-time delivery, warehouse dwell and expiry, final commercial and treasury reconciliation, and app and worker tail latency with the owner-authorized inputs.
- The private PAC Roadmap was inaccessible to the connected account. This report and the PR contain the activation status and evidence for the owner.

**Production decision is NO-GO.** The sensitivity screen warrants a controlled staging trial at 45% after owner approval. The short sample, unavailable Windows check, and open full-network and maintenance evidence do not support commercial activation.
