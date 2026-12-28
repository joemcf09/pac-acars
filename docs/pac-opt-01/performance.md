# Performance measurements

Use the same reference revision, checkout dependencies, CPU affinity and fixture parameters for both runs. Measurements are local Flask HTTP handler calls, including authentication and response serialization, without transport, browser or proxy overhead. First request means the first call to that path after startup and seeding. Cache hits and misses are distinguished separately in the Network Dashboard replay.

```sh
taskset -c 0 python tools/benchmark_pac_opt.py growth /path/to/growth-before.json \
  --checkout /path/to/upstream-checkout --seconds 120 --repeats 5
taskset -c 0 python tools/benchmark_pac_opt.py growth /path/to/growth-after.json --seconds 120 --repeats 5
```

The harness generates only synthetic data, prevents application network connections, and uses temporary copies. It records HTTP status, latency distributions, bytes, isolated SQL traces, plans, process I/O/RSS, worker timings and backup verification. Use 40 seconds for the normal and stress scenarios. The normal comparison used nine isolated repetitions and the growth and stress comparisons used five. See [storage and preservation](database-retention.md) for fixture assumptions.

## Comparative results

Linux x86-64, Intel Xeon Platinum 8573C, Python 3.12.14, Flask 3.1.3, and SQLite 3.53.1. Each pair used the same single logical CPU for both arms. The synthetic seed is 24301. The reporting clock is fixed. Booking and settlement use the isolated run's clock. The CPU quota was four CPUs overall with 16 GiB memory, with each measured process pinned to one logical CPU. Other jobs on the shared host and the timing of randomized fixture setup can affect wall time. Read counts, stable payload sizes, and inventory digests are stronger paired evidence than isolated timing deltas. The recorded distributions and query plans are in [evidence.json](evidence.json). Peak RSS is the whole benchmark process.

| Scenario | Revision | Otto inventory median / p95 / p99 ms | SQL reads | Returned AWBs | Maintenance median / p95 / p99 ms | SQL reads |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| normal | upstream | 510.2 / 631.9 / 631.9 | 5,298 | 5,000 | 57.8 / 85.2 / 85.2 | 246 |
| normal | candidate | 430.0 / 505.4 / 505.4 | 593 | 5,000 | 18.5 / 34.3 / 34.3 | 166 |
| growth | upstream | 1,580.2 / 2,440.7 / 2,440.7 | 26,474 | 25,000 | 11.5 / 12.1 / 12.1 | 246 |
| growth | candidate | 1,748.0 / 2,184.0 / 2,184.0 | 2,945 | 25,000 | 10.4 / 11.5 / 11.5 | 166 |
| stress | upstream | 11,792.3 / 15,454.4 / 15,454.4 | 105,886 | 100,000 | 47.3 / 66.6 / 66.6 | 246 |
| stress | candidate | 5,265.1 / 6,109.8 / 6,109.8 | 11,769 | 100,000 | 10.5 / 11.7 / 11.7 | 166 |

The paired Otto digests compare complete sorted-by-inventory-order AWB identities, routing classifications and effective receipt deadlines. Baseline plans used the station/status index and a sort for the claim and time order, plus the movement index for the per-AWB lookup. The candidate plan uses the same movement index in a correlated indexed lookup inside the inventory statement. Interline custody reads still use the shipment index. The existing indexes cover these reads. Maintenance uses the same payload fields and all operational restrictions.


The initial growth comparison showed the Otto inventory median rise from 1.58 to 1.75 seconds while SQL reads fell from 26,474 to 2,945. In a quieter repeat, the same 25,000-AWB fixture was seeded fresh and the station inventory was read twelve times per version on the same CPU. Excluding the first call, the wall median was 1.23 seconds upstream and 1.20 seconds after the change. The candidate CPU median also fell from 1.23 to 1.20 seconds. The large-scale paired readings support lower query overhead. The shared host readings still vary with concurrent work.

### Concurrency and resources

The paced load uses 10, 25 or 50 independent clients with synthetic Staff sessions with a fixed request mix, about one request per ready client per second, the existing 15-second Otto poll, and one initial scheduled housekeeping pass. Due backlog ages are synthetic clock ages: the harness advances modeled flight time to exercise settlement within the run. Busy rates refer to short, non-mutating writer-lock probes. A reported worker catch-up count includes only transitions completed under the concurrent load. Pending work at the end is recorded separately.

| Scenario | Revision | Wall s | HTTP requests | HTTP errors | Requests/s | CPU s | Peak process RSS MiB | Mixed write MiB | Busy probes | Otto transitions | Otto active at end |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| normal | upstream | 40.0 | 400 | 0 | 10.0 | 22.8 | 241.4 | 3.2 | 8/39 | 9 | 1 |
| normal | candidate | 40.3 | 400 | 0 | 9.9 | 20.7 | 226.1 | 2.9 | 5/40 | 10 | 0 |
| growth | upstream | 131.4 | 854 | 0 | 6.5 | 105.0 | 726.2 | 738.2 | 74/86 | 1 | 10 |
| growth | candidate | 125.1 | 1,186 | 0 | 9.5 | 118.4 | 714.1 | 855.7 | 27/102 | 22 | 0 |
| stress | upstream | 90.2 | 146 | 57 | 1.6 | 76.4 | 1276.3 | 369.8 | 26/28 | 1 | 20 |
| stress | candidate | 58.1 | 156 | 31 | 2.7 | 57.9 | 1402.1 | 418.0 | 27/28 | 0 | 20 |

The single-CPU concurrency measurements run HTTP handlers in process, without a production proxy, network latency, Waitress connection queue or external integration traffic. Read bytes from the OS I/O counter can be zero when pages are cached. Separate growth and stress attempts before the harness recorded worker errors showed SQLite contention in the baseline's AOG/Company upkeep and the timetable transaction. The harness records worker busy results and lets the workload finish. Two minutes can detect acute starvation and growth during the sampled interval. A multi-hour soak with real ingress behavior remains outstanding.

The growth workload improved from 6.5 to 9.5 requests/s, and its homepage p95 fell from 27.5 to 12.8 seconds. The roster p95 rose from 11.2 to 12.4 seconds with 159 completed list requests compared with 108 upstream. Its query and authorization path remained the same. The heavier completed work and comparable isolated roster read counts indicate shared CPU and SQLite pressure. The seconds-long tail remains outside a nominal interactive service expectation. At stress scale both dashboard windows returned 503 on cold requests. The candidate completed more foreground requests, finished with 20 Otto flights still active, and recorded no Otto transitions during the measured window. Single-CPU stress capacity is an open limitation.

### Integrated references

- The existing [Network Dashboard benchmark](../../tools/benchmark_network_dashboard.py) was rerun at the integrated upstream revision. Its 100,000-human/50,000-Otto fixture measured 107.1, 281.7 and 495.5 ms cold medians for 7, 30 and 90 days respectively. These are distinct workloads from the normal/growth/stress figures. The long-period refresh approached the existing readiness deadline and overlapping writes could interrupt it. The warm snapshot required no analytics queries.
- The [Pilot Roster benchmark](../ux-01d/benchmark.py) measured 123.4 ms for the integrated roster and 8.0 ms for a 25-row history page on 20,000 PIREPs, with four reads each. The CSV remained 4,490 bytes with two read statements. Use the accompanying suite for exact retained evidence and role projection.
- The [SOC Network Health catalogue replay](../../tests/test_soc_network_health.py) measured 220.8 ms median for the published seven-day view of 1,078 routes across 336 airports. Blank or legacy timetable inputs in the multi-scale harness exercise a lighter path.
- The [Otto replay](../../tools/benchmark_otto.py) retained the same 60 transitions in both arms and 200 UPDATE/280 INSERT trace entries, including triggers. Baseline catch-up took 462 ms and candidate 495 ms in a single run. See replay assertions for exact transition and completion counts. The paired AWB benchmark is the direct measurement of the optimized path.

### Cargo and operational equivalence

The 10,000-AWB [DC-03B concurrency replay](../../tools/benchmark_dc03b.py) overlapped a human booking and accepted ACARS PIREP, Otto release and settlement, cargo stock, inventory integrity audit, a writer probe, and a stubbed partner. It selected 12 whole AWBs with the same final selected AWB (901-27000876), returned the same CSV sizes, and completed all three Otto transitions. The upstream probe observed five busy events and the candidate observed three. This is one mixed replay per arm. It demonstrates the same outcome and residual contention, with too few repeats for a speed claim.

Confirm exact DC-04 pricing, Interline financial outcomes, FIN-03 expense/settlement behavior, and historical report projections in the registered regressions. Synthetic balances are checked at restore. Current or future owners should test comparing a representative flight, shipment and its ledger on staging. Keep the existing reporting budgets until retry and database lock effects are measured there.

### Browser and assets

Chromium 151.0.7922.34 used real browsers and blocked requests outside the loopback website. Ten manual polls of a fresh parked snapshot performed 20 draws upstream and 10 after the change in both viewports. The 1366×900 desktop draw time was 29.1 → 8.9 ms. The 390×844 viewport with 4× CPU throttling took 130.5 → 36.3 ms. The paired total desktop wall time was 466.2 → 336.1 ms, and mobile was 787.8 → 270.7 ms. These are short sample sequences. The draw counts are repeatable, while full wall times and heap measures may vary. The final revision also handles a queued Leaflet canvas redraw after map teardown, reproduced on unmodified upstream and verified by Chromium. Script size was approximately 2.15 MB raw and 618 KB gzip, with CSS sizes and tab heap, DOM and layout samples in the evidence file. Mobile navigation and WebGL behavior are covered by existing Chromium tests.

```sh
python -m playwright install chromium
python tools/benchmark_pac_browser.py /path/to/upstream-checkout /path/to/browser-before.json
python tools/benchmark_pac_browser.py . /path/to/browser-after.json
```

### Database growth and recovery

| Scenario | Revision | Logbook MiB | Index MiB | ZIP MiB | SQLite copy s | ZIP s | Extract s | Hash, integrity and relationship checks s |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| normal | upstream | 109.8 | 15.1 | 13.2 | 0.30 | 3.98 | 0.69 | 1.48 |
| normal | candidate | 109.8 | 15.2 | 13.2 | 0.32 | 3.99 | 0.67 | 1.03 |
| growth | upstream | 547.2 | 75.9 | 66.0 | 2.19 | 14.07 | 1.88 | 4.51 |
| growth | candidate | 547.6 | 76.0 | 66.1 | 2.66 | 11.39 | 3.15 | 3.93 |
| stress | upstream | 1,399.8 | 200.7 | 169.5 | 7.07 | 38.19 | 4.95 | 10.88 |
| stress | candidate | 1,400.2 | 200.8 | 169.5 | 7.20 | 32.10 | 8.40 | 14.72 |

SQLite databases use 4 KiB pages and the observed journal mode was `delete` with no WAL sidecar. The counts and bytes reflect completed and active synthetic records plus any successful worker writes during the run. Recovery verified the copied SQLite files at every completed scale. These timings cover a local SQLite-only exercise, and exclude off-site transfer, archived artifacts, service startup, and recovery from a damaged backup.

The storage projection counts table and index b-trees together. To estimate a year's historical cohort, add the PIREP, Otto-flight and Otto-audit footprints. Then add the retained proportion of shipment bytes (delivered AWBs divided by total shipments) and movement bytes (two rows per delivered AWB, divided by fixture movement rows). Hold active stock and the remaining measured bytes steady. Apply the 30% planning allowance after adding both portions. The resulting database capacity estimate excludes other file stores and backup copies.

| Planning case | Estimated annual retained growth, MiB before allowance | 1 year, MiB | 3 years, MiB | 5 years, MiB |
| --- | ---: | ---: | ---: | ---: |
| Normal | 104.0 | 143 | 413 | 684 |
| Expanded | 524.6 | 711 | 2,075 | 3,439 |

Historical queries cost more as the retained cohort and hot demand grow. In particular, the stress case reached the Network Dashboard read budget with 250,000 PIREPs and 100,000 active AWBs. The current data cannot establish acceptable reporting latency for all retained history across five years. Before accepting real capacity, measure cache misses and concurrent writer behavior at 7, 30, 90 days and quarter to date. Budget separate capacity for database files, temp sort storage, independently verified backup copies and published artifacts. See [database retention](database-retention.md) for the steps to replace planning assumptions with owner-authorized measurements.
