# FIN-00 — Performance assessment

**Preliminary, synthetic only.** No production DB or sanctioned snapshot used; benchmark intentionally accepts no path and creates/removes only its own temporary fixtures. Repeat: Node 24+ with built-in SQLite, `node docs/fin-00/benchmark.mjs`. The repository application is Python/Flask; Node is only an offline diagnostic and is not introduced as a runtime dependency. This workstation had no installed Python interpreter. Benchmark reports SQL/aggregation timing, not authenticated API latency, Python rendering, actual concurrent load or server SLA.

Environment 23 Dec 2026: Windows, Node 24.22.3, SQLite 3.54.1, i5-1235U (12 logical processors). Single synchronous query thread, not CPU-pinned or equivalent to modest single-vCPU droplet; warm repeated queries (5 repetitions, 3 for eight-quarter query). Synthetic PIREP scalar and 3.5 KiB JSON track per row, 8 types/61 airports, human demo/pending flags, 4% system rows, 1.2 wallet rows per human and 2% ledger rows uniformly spanning eight calendar quarters. Subset schemas and actual date/index shapes, not full operational database; actual PIREP JSON size, row count and storage/layout may differ significantly. Measurements include prepared SQL and in-process result materialization; cache hit not measured. SQL transaction for overview emulates coherent snapshot (three SELECTs and BEGIN/COMMIT), not historical opening calculation, full KPI JSON, authentication, reporting response or ledger detail.

| Human rows | Fixture size MiB | View scalar median/max ms | Direct overview median/max ms | Quarter detailed median/max ms | 8-quarter detailed median/max ms | Peak process RSS MiB |
|---:|---:|---:|---:|---:|---:|---:|
| 5,000 | 20.0 | 5.14 / 5.25 | 7.50 / 8.91 | 33.87 / 34.88 | 221.57 / 227.24 | 48.3 |
| 25,000 | 99.8 | 24.78 / 26.01 | 29.52 / 47.40 | 150.61 / 171.86 | 1488.72 / 1554.03 | 54.8 |
| 100,000 | 399.2 | 139.01 / 147.15 | 161.98 / 180.16 | 744.20 / 769.99 | 3201.08 / 3303.41 | 58.3 |

CPU time medians (overview, quarter detail, 8-quarter detail) at largest scale: 157, 704, 3078 ms. Process resourceUsage CPU resolution is coarse (small queries sometimes reported 0 ms); not host-wide CPU utilization. Peak RSS includes runtime and fixture construction; not incremental report memory. No API latency/cold-disk/client/browser timing. Output rows detailed ~488 groups, not full transaction detail. Exact integer aggregate comparison between current view scope and explicit branch scope passed for fixtures, not complete accounting reconciliation tests.

Plan for bounded detailed query: CO-ROUTINE ops → COMPOUND QUERY → SEARCH pireps USING INDEX idx_pireps_feed (demo=? AND review_status=? AND filed_at>? AND filed_at<?) → UNION ALL → SEARCH system_flights USING INDEX idx_system_flight_time (completed_at>? AND completed_at<?) → SCAN ops → USE TEMP B-TREE FOR GROUP BY. Wallet grouped scan uses SCAN wallet and temp B-tree. At 120k synthetic wallet rows, wallet grouped median 15.73 ms unindexed vs 4.73 ms with experimental covering (time,kind,amount) index, file increased 399.2→402.9 MiB. No operational write overhead measured; no index proposed. Ledger grouped scan included, no additional index studied due to small fixture volume.

Overlapping reader transaction and writer on largest fixture: rollback DELETE journal writer gave "database is locked" after ~118.98 ms (configured busy timeout 50ms plus scheduling); WAL writer committed in 12.62 ms. This is a deliberate lock overlap, not realistic concurrent throughput nor recommendation to alter production journal mode. Report must use short snapshots, no long-lived streaming reader; interrupt complex work promptly; test representative writer contention under actual staging config before release.

## Design implications and FIN-01 gates

- Targets: cache overview <250 ms (unmeasured, optional), uncached QTD/historical quarter <1 s, complex history <3 s. Scalar estimates substantially below targets here; detailed eight quarters exceeded 3 s at 100k even before API work. Query fewer fields and split trends into scalar aggregates; do not load all detail/JSON automatically. Define bounded max sections and reduce period dynamically only with user-visible explanation.
- Benchmark staging with sanitized authorized backup, real Python/SQLite runtime, single-vCPU CPU quota, realistic JSON payload sizes, 1×/5× projected history, warm/cold, simultaneous read/operational write. Measure SQL statement count, plans, wall/CPU/memory, p50/p95, timeout/cancellation, disk size, bootstrap/no-report query trace, writer latency and blocked writes baseline vs under reports, across current and historical periods. Cache only if repeated requests materially improve and meet permissions/freshness requirements.
- No new index/storage required based on this experiment. Any change needs measured benefit and write/lifecycle cost, separate owner approval.
- Validate current /api/finance/CEO treasury parity in same snapshot and historical coverage on the authorized dataset; do not guess production balance, flight count, incidence or schedule coverage.

## FIN-01 Flask and SQLite verification

Run from the project environment, using a permitted logical CPU from `taskset -pc $$`.

```sh
taskset -c 7 python docs/fin-00/benchmark_runtime.py --rows 5000 --repetitions 5
taskset -c 7 python docs/fin-00/benchmark_runtime.py --rows 25000 --repetitions 5
taskset -c 7 python docs/fin-00/benchmark_runtime.py --rows 100000 --repetitions 5
```

Measured December 24, 2026 on Linux with Python 3.13 and SQLite 3.46.1 on one pinned logical CPU. The script exercised Flask's real request, session, authorization, serialization and SQLite paths through its in-process HTTP test client. Fixtures use the full application schema, with 3.5 KB of synthetic track per PIREP, 4% modeled system legs, 1.2 wallet records per PIREP and company entries distributed across roughly two years. Fixture sizes were 22.1, 105.8 and 420.6 MiB. Runs use warm files, five requests per measurement, and the default DELETE journal. These measurements exclude network overhead and are a synthetic runtime check. Five repetitions make the reported p95 effectively the highest sample.

| Report | SELECTs | 5k p50 / p95 ms | 25k p50 / p95 ms | 100k p50 / p95 ms |
|---|---:|---:|---:|---:|
| Current quarter overview with comparison | 11 | 54 / 62 | 235 / 239 | 880 / 929 |
| Historical quarter overview with comparison | 11 | 55 / 60 | 240 / 251 | 928 / 960 |
| Historical Statements and Position | 15 | 54 / 56 | 235 / 236 | 1,008 / 1,036 |
| Historical fleet economics | 12 | 27 / 30 | 63 / 68 | 215 / 220 |
| Historical network and cargo | 11 | 95 / 99 | 238 / 247 | 835 / 841 |
| Historical costs with comparison | 10 | 80 / 87 | 355 / 359 | 1,459 / 1,496 |
| Historical transaction ledger, first page and total | 6 | 23 / 23 | 66 / 67 | 225 / 232 |
| Eight-quarter financial trend | 29 | 121 / 125 | 495 / 510 | 2,048 / 2,172 |
| Optional two-quarter fuel and maintenance trend | 6 | 30 / 31 | 95 / 100 | 374 / 407 |
| Optional two-quarter cargo trend | 6 | 73 / 75 | 300 / 304 | 1,148 / 1,235 |
| Optional historical Statements cost breakdown | 5 | 37 / 37 | 132 / 154 | 531 / 577 |

All final-window samples returned HTTP 200. The table includes the schema check; traced SELECT totals include authorization. Application process peak RSS across the three fixture runs was 81.4, 100.8 and 179.6 MiB respectively, including population, standard pilot routes and the cumulative Flask process. It does not isolate report-only allocation. At 100k, process CPU p95 was 926 ms for the current quarter Overview, 955 ms for historical Overview and 2,164 ms for the eight-quarter trend. API times include authorization and response serialization, with current Overview snapshot p95 at 921 ms. A subsequent Statements cleanup folds the orphan check into its existing wallet query, reducing its query count by one.

Both Overview targets passed the sampled synthetic run. The historical Statements p95 was 36 ms above the one-second target at the largest fixture. All bounded complex report samples stayed within three seconds. The initial eight-quarter detail design timed out at 2.6 seconds for 100k rows; fuel, maintenance and cargo trend detail now uses explicit two-quarter windows. No reporting cache was introduced.

The 100k historical Overview plan uses the existing `idx_cargo_campaign_reports` composite PIREP index and `idx_system_flight_time` time index, with temporary grouping or distinct structures. Cost and network detail select bounded rows before interpreting JSON. Wallet and company postings use bounded date predicates with existing scan plans. Sample replay timings were 140 ms for the selected flight aggregate, 158 ms for the prior flight aggregate, 622 ms for the scalar whole-history treasury reconciliation, and 720 ms for the network grouped query. Monthly/current Fleet Market observations use existing columns and asset indexes.

### Rollback-journal contention and idle operation

The writer updated a flight scalar and a wallet scalar in one transaction. Five authorized historical Overview requests overlapped the writer at each size. The default application-style writer timeout was five seconds. The 80 ms diagnostic intentionally tested a much shorter writer tolerance.

| PIREPs | Writer p95 idle / overlapping | Failed commits with 5 s timeout | Busy writes with 80 ms timeout |
|---:|---:|---:|---:|
| 5,000 | 0.26 / 53.59 ms | 0 / 60 | 0 / 64 |
| 25,000 | 0.25 / 229.15 ms | 0 / 22 | 10 / 33 |
| 100,000 | 0.25 / 1,029.78 ms | 0 / 18 | 45 / 69 |

Every overlapping report returned HTTP 200. The 100k rollback-journal run demonstrated material tail latency under overlapping load even though normal-timeout writes completed. The snapshot is closed before JSON and CSV formatting. Finance uses a short busy wait, a SQL deadline, bounded requests and one active slot per worker. It does not change SQLite settings. Staging acceptance should check whether overlapping finance activity meets PAC's actual operational latency requirements before release.

Application bootstrap, pilot profile, legacy pilot finance and ordinary Staff navigation executed zero Finance snapshots. Finance's focused tests also checked database bytes on either side of authorized reads, an exclusive-writer timeout and recovery, and current legacy cash parity. No production instance or authorized production snapshot was used.
