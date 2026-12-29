# FIN-03 and FIN-03A — Finance reporting and PIREP telemetry

## Findings

This assessment uses isolated synthetic PAC logbooks. The storage inventory can measure an authorized logbook privately. Production PIREP counts, payload distribution, growth rates and incident attribution require separate verification.

The upstream query plan uses an existing date-range PIREP index in the Executive Overview. The index locates matching rows, then SQLite reads their inline JSON to calculate allocation coverage and commercial exceptions. The same aggregate references those expressions several times. The request also scans all retained PIREP financial rows to reconcile the lifetime balance, with table lookups for the monetary columns. Synthetic requests reproduce the 2.6-second execution interruption as the dataset grows. The failure also occurs on an isolated database with no writer. An exclusive rollback-journal writer separately reproduces `SQLITE_BUSY` after the existing 80 ms lock wait. Concurrent WAL writes were measured independently.

The new covering index holds the dated Human operating fields and four expense-coverage JSON values. SQLite maintains it from the PIREP row, including staff review and settlement writes. The quarterly summary can read the relevant index range with no PIREP table lookup. Treasury reads the same index for the historical scalar reconciliation and again accounts for undated and future records. The index adds one scan to schema preparation on upgrade. Existing telemetry remains inline until the operator runs the migration. The expense and treasury deadlines are unchanged.

Server logs distinguish `sqlite_lock`, `report_deadline`, `sqlite_error`, `database_io`, `schema`, `database_replaced` and the process-local `admission_busy` limit. They record a known report name, stage, elapsed time and the SQLite code when applicable. User responses and logs omit the SQL, parameters, account, amounts, and file paths. Correlate a lock outcome with the Operations Health worker timeline before attributing it to any worker.

## Reporting paths

| Workspace | Observed read path and changes |
| --- | --- |
| Executive Overview, Statements and Scenarios | Dated indexed summary over Human, automatic ferry and Otto operations. Treasury retains the existing lifetime cash scope. Payroll orphan checks remain on Statements. |
| Fleet and Network | Period bounds, separate current fleet, schedule and stock queries, and grouped narrow projections of applicable economic and route metadata. Recorded quantities remain the source for cargo weights and yields. The existing PIREP mission index supports schedule coverage lookups. |
| Costs and Trends | Extract retained cost objects and settlement metadata. Cost comparisons reuse cost-hour totals from their cost passes. The eight-quarter series keeps a single opening balance. Detailed trend groups retain their two-quarter windows. |
| Commercial and Ledger | Commercial reads contract terms and the scoped crew-placement aggregate. Ledger totals and pages use scalar transaction records. The selected flight drill retrieves its cargo economics and manifest-presence data. |
| CEO, Investor Relations, Pilot Finance and Fleet utilization | Existing financial fields and operations views continue to carry their recorded amounts. The legacy Pilot Finance timeline retains lifetime coverage. Time-series telemetry is separate from ordinary financial fields after migration. |
| Staff PIREP list, pilot logbook and pilot statistics | Staff overview selects the 60 report IDs before reading review fields. The logbook list reads core columns and checkride results where applicable. Pilot aggregate statistics select the scalar fields they use. |
| Network Dashboard, cargo, maintenance, tours, rotations and public statistics | Existing scalar queries and core JSON selectors continue to read PIREP IDs, operational outcomes and settlement references. The upgrade preserves those fields and their joins. Maps, logbook detail and approach charts retrieve recorder data on demand. |

All amounts continue to come from retained settlements, company ledger, or wallet postings. Historical opening balance, closing balance, current treasury and period movement reconcile in the Finance tests. The optimization preserves the distinction between stored profit and reported contribution, the FIN-03 allocation coverage, and nullable legacy cost evidence.

## Storage measurement

Run the aggregate-only inventory on an authorized, isolated full logbook copy. Its output reports counts, average, median and largest logical PIREP, bytes by column and recognized JSON component, raw track bytes, compressed telemetry bytes and estimated logical growth per 1,000 completed PIREPs. It reports SQLite allocated, active and reusable bytes separately. The logical estimates count UTF-8 field values and are distinct from the on-disk SQLite page and index overhead. A completed Human PIREP here is accepted, non-demo, and has a delivered, late-delivered or diverted outcome. Keep the input and results private.

```sh
python tools/pirep_storage.py /private/staging/logbook.db
```

| Classification | Retained fields and examples |
| --- | --- |
| Identification | ID, pilot, timestamps, flight number, registration, asset, source, record version and pilot or aircraft attribution. |
| Operational reporting | Mission, route, aircraft, times, fuel, payload, status, OOOI, OFP, configuration, check timing, online status, scheduled services and campaign context. |
| Financial reporting and settlement | Revenue, cost, profit, economics, operating terms, fuel and payroll. |
| Cargo and manifest references | Booking key, dispatch, weights, handoff and exclusion evidence, retained cargo settlement. |
| Pilot statistics and scoring | Landing rate and G, landing and takeoff summaries, score, grade, points, penalties, bonuses, checkrides and debrief. |
| Staff review and audit | Review status, date, notes, flags, remarks, archived messages, conflict and integrity findings. |
| Detailed recorder telemetry | Raw `track`, `profile`, `timeline` and `events` move together. Strongly referenced summaries such as `landing` stay in the core. |
| Historical extensions | Unrecognized columns and top-level members stay in the core. The inventory groups unrecognized JSON members without printing their names or contents. |

## Storage options

| Option | Benefit | Cost and operating requirement |
| --- | --- | --- |
| Existing model with optimized queries | The covering index fixes the overview's PIREP read amplification while the database remains in its existing format. | A one-time index build scans retained JSON. Other detailed reports may still read inline JSON. |
| Separate PIREP telemetry | Makes the core table and report working set smaller. A single indexed read hydrates an individual PIREP's recorder data. | Complete readers need the compatible application. Historical separation is explicit, resumable and needs a verified backup and sufficient disk space. |
| Lightweight financial projections | A SQLite expression index improves the repeated overview and cash reads without introducing a writable financial table. | Additional precomputed period summaries would need revision and invalidation for reviews, reversals, late posts and restores. Measure recurring scans first. |
| Lossless compression | Versioned zlib-compressed JSON reduces active recorder pages and preserves numeric tokens. | An individual detail read decompresses its recorder record. Benchmark zlib levels on an approved snapshot before revising the encoding. |

## Repeat the synthetic benchmark

```sh
python tools/benchmark_finance_telemetry.py --workspace /private/bench --baseline 31e0eb08836e23700784048de951cb0347fcd961
```

The workload uses dated Human PIREPs, completed Otto operations equal to one-third of the Human row count, automatic ferries, wallet postings and company ledger entries. Flight tracks contain 120 to 971 timestamped points plus an approach profile and recorder events. The first read of each case requests best-effort Linux file-cache eviction. Each subsequent request opens a fresh SQLite connection and benefits from the OS cache. The overlapping writer performs representative wallet and Otto transactions. These measurements describe a synthetic workload and distinguish worker-style commits from an exclusive lock test.

See the [migration and owner acceptance runbook](telemetry-operations.md) for the retention and rollback procedures.

## Measured synthetic results

SQLite 3.53.1 on the five-CPU Cloud test environment. The timed statements use read-only SQLite reporting snapshots. The real Flask and Chromium tests cover the application response paths. Times below are milliseconds. Warm wall and CPU columns are medians of two requests. First-read times use advisory cache eviction and include cold filesystem variability.

| Human PIREPs | Upstream overview first / warm | Indexed overview first / warm | Indexed warm CPU | Indexed with WAL writer first / warm | Index build |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 158 / 94 | 25 / 9 | 9 | 15 / 5 | 78 |
| 10,000 | 689 / 431 | 56 / 18 | 18 | 40 / 21 | 927 |
| 50,000 | 1,587 / 1,431 | 177 / 96 | 95 | 219 / 72 | 4,594 |
| 100,000 | deadline / deadline | 266 / 198 | 198 | 408 / 131 | 10,919 |

At 100,000 rows, the indexed WAL run measured 294 ms warm for the annual overview and 125 ms for the historical quarter. Warm monthly and quarterly reports also completed under 500 ms. The process peak RSS was 105 MiB in the indexed run and 129 MiB in the upstream-and-storage run. RSS is a cumulative process high-water mark and includes fixture generation and previous cases. The 100,000-row indexed WAL run observed 167 concurrent commits, 0.83 ms median and 6.20 ms p95 writer latency, with zero writer lock errors. The separate exclusive rollback-journal fixture returned `SQLITE_BUSY` in about 82 ms and the next request reconciled after the lock was released. A second 100,000-row run held the writer timeout at 80 ms and tested both journal modes. WAL completed 224 writer attempts with zero lock errors. With the rollback journal, Finance still completed all four windows, with a 136 ms warm quarter, while 17 of 30 writer attempts hit `SQLITE_BUSY`. The writer's median delay was 81 ms. This measures the cost of concurrent readers in that configuration. The PR keeps PAC's journal mode.

At 100,000 rows, `EXPLAIN QUERY PLAN` showed the upstream range `SEARCH pireps USING INDEX idx_cargo_campaign_reports (review_status=? AND demo=? AND filed_at>? AND filed_at<?)`. The quarter aggregate itself took more than a second in isolation. The prepared revision showed `SEARCH pireps USING COVERING INDEX idx_pireps_finance_summary (filed_at>? AND filed_at<?)` and `SCAN pireps USING COVERING INDEX idx_pireps_finance_summary` for lifetime cash. Those complete statements took 73 ms and 94 ms respectively in a separate traced run. Wallet and company posting queries used indexed time ranges. The query-only phase before the covering index still reached the deadline on some large cases. Separating telemetry without that index also missed some cold overview deadlines. This supports the index as the immediate fix and separation as a broader storage and reporting improvement.

### Recorder storage and codec

The first synthetic inventory contained 1,000 PIREPs, with 929 qualifying completed flights. Logical PIREPs averaged 34,295 bytes, had a 33,437-byte median and reached 58,379 bytes. The largest field was `detail` at 34.15 MB. Its largest components were tracks at 30.44 MB and approach profiles at 3.23 MB. Financial JSON was 0.21 MB. At this mix, 1,000 completed Human flights add about 34.31 MB of logical PIREP data. These values characterize the fixture rather than a production growth estimate.

| Codec | Stored from 814,361 raw bytes | Mean encode / decode per flight | Batch peak allocation |
| --- | ---: | ---: | ---: |
| Raw | 814,361 bytes | 0.005 / <0.001 ms | <1 KiB additional |
| zlib level 1 | 247,840 bytes | 0.302 / 0.117 ms | 1.09 MiB |
| zlib level 3 | 239,310 bytes | 0.421 / 0.140 ms | 1.08 MiB |
| zlib level 6 | 211,923 bytes | 1.193 / 0.140 ms | 1.06 MiB |

Level 3 retained 29.4% of the original bytes with less than half the encoding time of level 6 in this run. Measurements cover the compressed recorder bytes before the outer backup ZIP. At 1,000 rows the Finance Diagnostics ZIP was about 205 KB both before and after separation, with a 1.26 MB projected database. It contains the fields needed for replay and excludes recorder data in both layouts.


### Combined reporting and storage check

A 100,000-PIREP migrated copy with the covering index reconciled the monthly, quarterly, annual and historical overview exactly to the independent operating-profit, wallet and company-ledger sums. Its current quarter was **209 ms first read and 118 ms warm**, and **260 ms first read and 117 ms warm** with the WAL writer. The Statements orphan check initially touched scattered PIREP pages through the row ID. With the compact reference index it completed in **395 ms first read and 232 ms warm**.

| 100,000 PIREPs | First read (ms) | Warm median (ms) |
| --- | ---: | ---: |
| Executive Overview | 209 | 118 |
| Statements | 395 | 232 |
| Fleet grouping | 1,861 | 126 |
| Network grouping | 2,110 | 174 |
| Costs | 1,845 | 131 |
| Ledger | 47 | 20 |
| Eight-quarter Trends | 852 | 747 |
| Commercial crew placement | 1,103 | 19 |
| Pilot logbook list query | 118 | 4 |
| Single PIREP read and decode | 9 | 3 |

The Large cold reads and the eight-quarter series can exceed 500 ms. The benchmark measures Fleet and Network grouping separately from their additional current-fleet and schedule panels. Application tests exercise those panels and the API responses. On this fixture, separation lowered the active PIREP core to 205 MB. The compressed recorder object used 1,059 MB and the Finance summary index used 12.5 MB. The allocated file stayed about 3.56 GB. At 50,000 PIREPs, 1.11 GB became reusable freelist space. The full backup ZIP in that earlier run grew from 511 MB to 945 MB and its SQLite copy time rose from 6.2 s to 9.3 s. The ZIP can still include freed pages and compressed BLOBs compress differently from inline JSON. Plan full backup capacity from measured archive sizes until owner-authorized compaction is evaluated.
