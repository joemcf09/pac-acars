# FIN-03 Staff Finance reporting reliability

## Incident evidence

The owner reported an Executive Overview failure for the current fiscal quarter with comparison disabled. Upstream `31e0eb0` returns the same message for any caught SQLite or OS error. No production server log or authorized production logbook was available. The original exception remains unconfirmed.

A controlled rollback-journal writer reproduced the exact report and message. All three requests failed with the old 80 ms lock wait when the writer held an exclusive lock for 110 ms. All three completed at 150 ms. Both versions completed three of three at 40 ms and failed three of three at 250 ms. Independently, a real SQLite VM interrupt verified the deadline path. On the larger fixture, the upstream annual Network report and some eight-quarter Trends requests also reached the 2.6 second limit. The standard Overview completed without a deliberately held lock at both tested sizes.

Operators can identify the next failure in the application log under `Staff Finance unavailable`. The warning records report and period labels, query stage, elapsed and stage milliseconds, configured lock wait and SQL deadline, and the exception type and numeric codes. It omits exception text, query text, filter values, identities and financial records. Busy and locked have separate log categories and the same safe user message. The API also distinguishes a running report, an expired deadline, schema or SQL faults, an unavailable logbook, replacement, and other failures. Staff GET requests retry database contention once after 200 ms. A failed refresh can retain the previous result for the same filters with its original timestamp and a stale label.

## Diagnostic coverage

[ADM-02 General System Diagnostics](../adm-02/diagnostic-snapshots.md) can show projected flight and fleet coverage, operation dates and statuses, and selected settlement fields. It omits the company ledger, wallet, system ferry and flight operations objects, staff authorization, cargo movements and commercial effects, and managed ACMI tables. It blanks PIREP detail, drops aircraft allocation and unresolved commercial fields from Otto settlement, and omits starting capital. The projection rebuilds SQLite with a short diagnostic index list. Its file size, query plans, journal mode and WAL cannot establish how the live database behaved. The Cargo Integrity profile includes selected wallet, ledger and cargo fields, but its redactions and missing report dependencies still prevent full financial and performance replay. ADM-02 storage analysis on the source can establish actual table, index and journal sizes without exporting ledger contents.

## Queries and accounting

| Query | Upstream plan | Candidate plan |
| --- | --- | --- |
| Flight source totals | Indexed UTC ranges for PIREPs, system ferries and completed Otto flights, followed by a temporary GROUP BY B-tree over the operation stream. | Indexed ranges with one aggregate per source and no source-group sort. Otto uses recorded settlement directly. Distinct counts still use temporary structures. |
| Company and wallet period postings | Full table scans despite date predicates. | Covering UTC range searches on `idx_finance_company_time` and `idx_finance_wallet_time`. |
| Treasury | All retained source histories, with PIREP and Otto lookups into their table records. | Covering PIREP and completed Otto indexes and covering wallet/company scans. The small system ferry table is still scanned. The full scalar scan is required for opening and all-time balances, including undated and future entries. |
| Retained cargo deliveries | Arrival history through the exclusive end date, with a window sort to identify each shipment’s first eligible arrival. | Period-bounded candidate arrivals, with an indexed check for any qualifying earlier arrival of that shipment. The date and movement ID still break ties. |
| Cost comparison | Cost breakdown plus a second pair of flight aggregates for matched block-hour costs. | Reuses the priced flight rows in the two breakdown queries. The sampled request drops from ten to eight SQL reads. |

Reports keep one read-only snapshot and release it before serializing the response. The single concurrent Finance slot per process and the 2.6 second VM deadline remain in effect. The Overview already receives its treasury, totals and source coverage from the same small aggregate result. Moving its disclosure behind a second request would repeat the flight read and could show a different snapshot, so it stays with the Overview. Statements breakdowns and two-quarter deep Trends remain on demand.

The regression fixtures check the same recorded PIREP and Otto amounts, recognized AWB allocations, ownership allocation and signed lease postings, maintenance, wallet payouts and orphan links, company entries, and ACMI projections. Managed ACMI still reports the existing conditional commercial terms and partial coverage. The treasury bridge reconciles to the legacy balance and retains financial coverage gaps. No settlement behavior or ledger entries are changed.

## Reproduce the benchmark

Run from the project environment, using a permitted logical CPU from `taskset -pc $$`. The script creates and removes its own synthetic logbook.

```sh
taskset -c 1 python docs/fin-00/benchmark_runtime.py --checkout /path/to/upstream-checkout --operational-data --rows 25000 --repetitions 3
taskset -c 1 python docs/fin-00/benchmark_runtime.py --operational-data --rows 25000 --repetitions 3
taskset -c 1 python docs/fin-00/benchmark_runtime.py --operational-data --rows 100000 --repetitions 3
python tools/benchmark_pac_opt.py normal /path/to/isolated-output.json --seconds 20 --endurance --force-stock --workload-only --skip-recovery --wal --finance-overview
```

The Flask harness logs authenticated request wall time, first request time, CPU time, snapshot duration, peak process RSS, SQL plans and statement timing. `--cold-file` asks Linux to discard fixture file pages before the first request for each report. `--wal` enables WAL only on the fixture. The 25k and 100k tiers approximate current-size and growth workloads for testing. They are synthetic and have no measured relationship to production row counts.

| Fixture | PIREPs | Otto | System ferries | Wallet | Corporate postings | Cargo shipments / movements | Upstream / candidate file |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 25k | 25,000 | 6,250 | 1,000 | 30,481 | 501 | 50,000 / 50,000 | 133.6 / 135.7 MiB |
| 100k | 100,000 | 25,000 | 4,000 | 120,666 | 2,001 | 200,000 / 200,000 | 533.6 / 542.0 MiB |

On the larger fixture, DBSTAT attributed 391.59 MiB to the PIREP table, 7.54 MiB to Otto, 4.63 MiB to wallet, 0.05 MiB to company postings, and 15.38 MiB to cargo movements. The four new indexes used 3.72 MiB (PIREP), 0.59 MiB (Otto), 4.01 MiB (wallet) and 0.05 MiB (company). No WAL was present in the DELETE-journal timings. Cargo trade tables were present but detailed commercial effects were covered in the settlement regressions instead of being generated at benchmark scale.

With three samples per cell, the reported p95 is the slowest observation. No latency percentile here is a production service guarantee. FIN-01’s published 100k run measured 880/929 ms for the compared Overview with 3.5 KB tracks and no additional Otto or cargo history. The new figures include those sources, a different fiscal cutoff, and a different host. The paired reruns against `31e0eb0` are the direct comparison. [FIN-00/FIN-01 baseline](../fin-00/performance-assessment.md)

| Overview period | 25k upstream → candidate p50 / p95 | 100k upstream → candidate p50 / p95 |
| --- | ---: | ---: |
| Seven days | 82 / 96 → 46 / 87 ms | 238 / 254 → 129 / 172 ms |
| Thirty days | 96 / 119 → 105 / 134 ms | 289 / 296 → 176 / 223 ms |
| Current quarter, no comparison | 146 / 153 → 68 / 73 ms | 403 / 454 → 299 / 320 ms |
| Previous quarter | 193 / 212 → 76 / 81 ms | 422 / 497 → 301 / 382 ms |
| Quarter comparison | 200 / 214 → 106 / 111 ms | 558 / 614 → 347 / 421 ms |
| Completed fiscal year | 406 / 512 → 210 / 258 ms | 1,216 / 1,342 → 811 / 852 ms |
| Historical quarter | 152 / 199 → 86 / 87 ms | 412 / 487 → 270 / 340 ms |

In the 25k plan samples, the selected flight aggregate took 41 → 23 ms and the scalar treasury query took 54 → 22 ms. At 100k, current-quarter Overview snapshot median fell from 397 to 291 ms, with cumulative process peak RSS of approximately 229 and 227 MiB respectively. RSS includes fixture generation and Flask. In a separate candidate 25k run with file eviction requested, the first Overview took 298 ms and the four-request median was 76 ms.

Candidate 100k request medians in milliseconds. All 201 sampled report requests returned HTTP 200 across the nine report areas and four on-demand detail probes. Network current and annual, and Fleet annual, include a focused rerun after removing unused JSON extraction. Quarter comparison affects only views that use the selected comparison period. Publications use their separate report-management API and are covered by the FIN-02 regression and Chromium workflow.

| Workspace report | Seven days | Thirty days | Current quarter | Previous quarter | Quarter comparison | Annual | Historical |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Statements | 135 | 174 | 256 | 274 | 373 | 690 | 279 |
| Fleet | 28 | 97 | 251 | 350 | 277 | 1161 | 333 |
| Network | 212 | 321 | 536 | 693 | 659 | 1839 | 701 |
| Commercial | 9 | 15 | 92 | 28 | 25 | 94 | 28 |
| Costs | 26 | 98 | 249 | 293 | 509 | 1312 | 296 |
| Trends | 1583 | 1342 | 1277 | 1219 | 1474 | 810 | 571 |
| Ledger | 11 | 20 | 32 | 62 | 33 | 164 | 62 |
| Scenario | 37 | 200 | 409 | 503 | 408 | 1950 | 407 |

## Concurrent operations and release limits

The paired 20-second WAL test included ten Staff clients, human ACARS and PIREP settlement, Otto arrival progression, forced cargo stocking, timetable work and partner sync against an isolated 20k-PIREP fixture. The upstream returned 10/12 Overview requests with HTTP 200 and refused two at the single-report admission gate. The candidate returned 12/12 with HTTP 200. Median Overview time was 377 → 314 ms, and the slowest was 1,225 → 626 ms, including refused requests in the upstream timings. One concurrent ledger request was refused in each run. Both runs accepted the same human flight and completed ten Otto transitions. The upstream stocking attempt hit a writer lock. The candidate created 56 orders in its attempt. Peak WAL was 1.05/2.59 MiB upstream/candidate, with the candidate committing more writes. These single short runs do not isolate causality for the stock failure or predict writer tails in production.

The targeted WAL regressions hold a Finance snapshot across real ACARS checkpoint, Otto progression and cargo-stock writes during an ADM-02 capture. A separate case commits an authorized Cargo Integrity repair while a Finance reader remains open. The two readers retain their original views while the writes commit. The 25k rollback-journal probe also completed every normal-timeout write and report in both versions. Its writer p95 during overlapping reads fell from 561 to 323 ms in the paired repeat. With a deliberately short 80 ms writer wait, 23/46 upstream and 5/30 candidate writes encountered busy in that repeat. No journal mode is changed by Finance.

The remaining release evidence is the production incident category and report timings against an authorized staging copy with source-size and journal measurements. Heavy annual and historical detail still depends on retained JSON size and the operating load. Index creation uses the existing startup migration and will take a write lock while first built. No separate reporting store, worker or production deployment is part of this change.
