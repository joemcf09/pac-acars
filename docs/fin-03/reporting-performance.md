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
