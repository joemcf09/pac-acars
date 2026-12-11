# Network Management Dashboard

Full Staff can open **Management → Staff → Operations → Network Dashboard** for a periodic review of flight activity, cargo flows, aircraft availability and station conditions. The reporting windows are 7, 30 and 90 calendar days, with 30 days selected initially. Historical periods begin at midnight UTC on the first day and end at the snapshot timestamp. The last day is partial. Fleet and waiting freight describe the current state captured by that snapshot and use the same definitions in every period.

## Metrics

| Metric | Source and definition |
| --- | --- |
| Completed flights | Accepted human PIREPs with a Delivered, Delivered late, Diverted or Manual outcome. Pending, rejected and demonstration reports are excluded. Accepted manual reports are included. Existing legacy review migrations determine the persisted review status. |
| Official block hours and active pilots | Reported block minutes and distinct recorded pilot IDs across all accepted non-demo human PIREPs. This follows career eligibility, including hours entered on an accepted report for a failed flight. Transferred hours are outside this total. |
| Freight carried | PIREP payload on completed legs. Ferry and designated training payload are excluded using the persisted mission category or checkride identifier. Freight carried across two legs can contribute to both. A diversion contributes to its recorded arrival station. |
| Shipments delivered | Unique ledger records whose current state is DELIVERED or DELIVERED_LATE. The existing ledger-based delivery summaries use the shipment's most recent update time. A subsequent status adjustment can therefore move a delivery between reporting periods. A connection alone contributes zero final deliveries. If operationally split, each independently tracked record counts as a shipment. |
| On-time delivery | DELIVERED records as a percentage of DELIVERED and DELIVERED_LATE records in the period. Unavailable for a period with zero ledger deliveries. |
| Waiting freight | Weight and count of unreserved AT_STATION and HELD_AT_STATION records, across the entire ledger before station filtering or row limits. Claims for a future flight can still be waiting. |
| Active fleet | All non-retired airframes. An open awaiting-parts or repairing AOG case takes precedence over the airframe status. Available is the stored Available status. Assigned is Booked, which can include aircraft in flight. Maintenance includes Maintenance, Inspection, A-check due, the existing heavy-check statuses and Damaged. Other contains states such as Stored or unknown. The categories reconcile to the fleet total. If the AOG table is absent, status counts are shown with AOG unavailable. |
| Cargo lanes | Ten highest-volume directed lanes, ranked by recorded leg freight, then origin and destination. The flight count is completed legs with recorded positive cargo weight. |
| Station overview | Completed human arrivals and departures in the reporting period, plus currently positioned non-retired aircraft and waiting freight. Up to 20 four-character station codes ordered by waiting weight, combined flight movements, aircraft count and ICAO. Aircraft or freight without a station code can still contribute to network totals. |
| Management Attention | Descriptive observations drawn from the existing summaries. Station observations use the displayed station rows. An imbalance describes the recorded arrivals and departures during the period. The dashboard makes no assessment of whether that imbalance requires intervention. |

The activity chart uses daily counts in the 7- and 30-day views, and seven-day buckets in the 90-day view. The public Network page uses its original eligibility and summaries. Automatic ferries belong to the existing system-flight ledger and do not contribute to these human metrics.

Completeness depends on what existing records captured. Missing source tables produce unavailable sections. Missing weights or block times produce partial totals when other values exist. The view indicates partial data and shows a dash for unavailable values. The dashboard reads actual stored figures and has no historical inventory, cargo movement or financial reconstruction.

## API and implementation

`GET /api/staff/network-dashboard?days=30` uses the existing Flask authentication and requires full Staff. Scoped roles do not grant access. Authorization runs before cache access. The endpoint returns private, non-cacheable responses. Response data contains only aggregate metrics and station identifiers.

Successful responses contain `days`, `snapshot_at` and `since` as UTC Unix seconds, `history`, `activity`, `lanes`, `cargo`, `fleet`, `stations` and `attention`. An unavailable source may be represented by a null summary or fields. `state` is `fresh`, `refreshing` or `retry`. The latter two set `stale` when the last successful snapshot is available. A request with no usable snapshot receives HTTP 503 during refresh contention or a retry cooldown. Unsupported or duplicate period values receive HTTP 400. Authentication uses PAC's existing 401 and 403 responses.

`network_dashboard.py` registers the route and owns analytics and caching. On a miss it opens a dedicated SQLite `mode=ro` connection and reads within one transaction. A separate read-only, zero-timeout connection checks for a pending writer. The query reuses a narrow set of indexed official PIREPs for flight, activity, lane and station groupings. SQLite 3.35 or newer receives a materialization hint. Older versions use their existing CTE planner. Queries omit PIREP detail and telemetry. One grouped station query joins the historical and current inputs before ordering and limiting results. Cargo identity and totals come from the current shipment ledger. SQLite closes the read transaction before rendering the response. The module uses the same human eligibility as the human arm of `flight_operations` and reads PIREPs directly so the query can use the existing feed index without loading system operations.

`static/app/09a-network-dashboard.js` is part of the normal website bundle. It requests one consolidated snapshot when the tab opens or the selector changes. It cancels superseded requests and ignores results for a replaced or hidden tab. There is no client polling. Chart and tabular views use the PAC stylesheet and ship without additional dependencies.

## Cache and failure isolation

- A snapshot becomes eligible for refresh after **30 minutes (1,800 seconds)**. Refresh occurs on the next request. It needs no startup query or periodic task.
- The process shares three cache entries across all authorized users. Booking, PIREP, telemetry and unrelated changes leave the cache intact. The cache is separate from the short-lived startup cache in `speedup.py`.
- All three periods share one nonblocking refresh lock. If a refresh has the lock, another expired request immediately receives its last successful snapshot or HTTP 503. Fresh cache hits can still be served.
- A failed refresh preserves previous results. Each process cools down for 30 seconds after a failure and logs the exception type once per failed attempt. Request arguments cannot force refresh or bypass the cooldown.
- The connection has a 75 ms busy timeout. A SQLite progress handler and an elapsed-time check enforce an approximate 500 ms budget for the whole analytics operation, including time waiting for the initial database lock. During a longer query, the progress handler tests read admission at most every 25 ms using the separate connection. A pending commit in rollback-journal mode can block a new reader. If that happens, the dashboard abandons the refresh and releases its transaction so the writer can proceed. Abort timing is subject to SQLite progress checkpoints and the OS scheduler.
- The checked-in production systemd service uses one web process with 12 Waitress threads. The separate mission worker serves no web traffic. Each HTTP process would have a separate cache if the deployment added processes. Each new process starts cold after a restart.
- Snapshot lifetime and execution limits are dashboard resource controls specified for Phase 1. The dashboard introduces no airline policy or mutable simulation setting requiring Staff configuration.

## Deployment and rollback

The normal PAC release packages the module and bundled frontend source. No database migration, index, reference-data change, worker, environment setting or external service is required. Deploying the application release makes the dashboard available to existing full Staff. Rolling back restores the prior code and drops the process-local snapshots. PAC data persists in the existing shared directory.

## Benchmark and validation

Run the synthetic benchmark with `python tools/benchmark_network_dashboard.py results.json`. It creates a fresh temporary PAC data directory, disables production integrations and uses the application's migrated schema. It seeds 1,000, 10,000 and 100,000 reports across 180 days, representative airports, human report statuses, aircraft and a shipment ledger with waiting and delivered freight. Each report contains a synthetic track detail that the dashboard does not read. The benchmark measures median and nearest-rank 95th-percentile Flask request latency, captures SQLite query plans and counts only analytics statements for the dashboard. Cold samples use a dashboard cache miss with the OS page cache in its ordinary state. The warm samples include real Staff authentication and HTTP serialization.

The overlap test exercises a fresh homepage data request, mission-board bootstrap, a legitimate ACARS app position update and a successful booking request during a 90-day refresh. It alternates control and dashboard runs, with the existing short-lived pilot response cache cleared equally in both arms. It uses local Flask request threads and does not measure WAN latency, Caddy or Waitress queueing. It runs at the 100,000-report size. Booking cancellation resets the booking after each sample outside the timed request.

### Synthetic results

The isolated run used x86-64 Linux with a two-vCPU quota, Python 3.12.14, SQLite 3.53.1 and the default DELETE journal. The largest database was 432.82 MiB. Latencies below are median / p95 in milliseconds. Each cell uses seven cold or 35 warm requests.

| PIREPs | Days | Cold | Warm | Response bytes | Cold unavailable |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 7 | 4.01 / 5.31 | 1.29 / 1.79 | 3,542 | 0 |
| 1,000 | 30 | 4.54 / 6.26 | 1.29 / 2.06 | 4,514 | 0 |
| 1,000 | 90 | 6.22 / 10.02 | 1.25 / 1.94 | 3,825 | 0 |
| 10,000 | 7 | 9.15 / 10.01 | 1.41 / 1.90 | 3,560 | 0 |
| 10,000 | 30 | 14.05 / 18.23 | 1.29 / 1.70 | 4,577 | 0 |
| 10,000 | 90 | 27.56 / 28.36 | 1.25 / 1.76 | 3,897 | 0 |
| 100,000 | 7 | 57.29 / 84.70 | 1.35 / 2.77 | 3,618 | 0 |
| 100,000 | 30 | 109.72 / 120.96 | 1.43 / 2.50 | 4,673 | 0 |
| 100,000 | 90 | 262.73 / 269.82 | 1.35 / 1.97 | 3,958 | 0 |

Cache hits issued zero analytics SQL queries. Each cold snapshot ran four analytics reads plus a read transaction and, at the largest 90-day window, ten short read-lock probes in the traced sample. The three cached payloads occupied about 80 KB of Python objects at 100,000 reports. The planner used the existing `idx_cargo_campaign_reports` for the bounded official PIREP range and `idx_cargo_shipments_station` in the station aggregation. The delivery summary still requires a shipment ledger scan. SQLite used temporary grouping structures and required no new persistent index.

The 90-day median at 100,000 reports was 263 ms, above the 250 ms target. The p95 was 270 ms. All 63 cold samples in the isolated run completed. A separate run sharing the machine with other validation work produced a 90-day timeout at this size. The existing 500 ms limit correctly returned temporary unavailability.

The lock test returned the refresh-contention results from the in-memory cache in under 0.01 ms while a single refresh held the lock. With an exclusive database lock, a refresh failed in about 77 ms, and the next request returned immediately during cooldown. The regression suite additionally holds a real commit pending and checks that the reader releases its transaction before the writer times out.

### Pilot requests during an overlapping refresh

At 100,000 reports, with ten samples per arm, latency was median / p95 milliseconds. The p95 is the largest observation in each ten-sample arm. Every pilot request succeeded.

| Pilot request | Without dashboard | With cold 90-day refresh | Dashboard refreshes that yielded |
| --- | ---: | ---: | ---: |
| Homepage data | 427.04 / 473.87 | 455.03 / 496.49 | 10/10 |
| Mission board bootstrap | 324.78 / 340.70 | 366.66 / 419.93 | 10/10 |
| ACARS telemetry | 3.25 / 7.61 | 4.92 / 5.31 | 0/10 |
| Create booking | 30.86 / 81.38 | 58.50 / 97.68 | 10/10 |

An earlier prototype without the writer check moved median booking latency from 27 ms to 310 ms in the same overlap test. With the writer check, the final run measured 31 ms without dashboard traffic and 59 ms with an overlapping cold refresh. Homepage and bootstrap can also perform existing database writes and caused the refresh to give up in these deliberately synchronized samples. The warm dashboard path does not hold an analytics transaction. These synthetic results quantify a remaining short-lived cold-refresh cost. Production server latency and the actual rate of overlap are unverified.

The focused regression files cover Staff access, UTC boundaries, accepted human flight metrics, cargo identity, no writes and no queries at startup, cache sharing and expiry, concurrent misses, stale fallback, retry cooldown and SQLite query interruption. The Chromium test navigates the real Staff interface, changes periods, exercises loading, stale and unauthorized states, and verifies desktop and mobile dark-theme rendering. The existing public Network endpoint has regression coverage and retains its existing accounting rules.

### Pre-PR validation on one vCPU

The benchmark ran commit `5e940d6` on Linux with a single-CPU affinity mask inherited by the application, its 12 Waitress workers and the loopback client. It used Waitress 3.0.2, Python 3.12.14 and SQLite 3.53.1 with the default DELETE journal. This matches the documented one-CPU web deployment's thread count. Each dataset used a fresh staging-mode database seeded with the same 180-day synthetic history described above. The successful filing trials added real PIREPs to those databases. The largest seeded database was 433 MiB.

For each row below, 20 requests ran alone and 20 ran with a cold dashboard refresh. The order within each pair was randomized. The pilot request reached Waitress first and waited at an instrumented dispatch gate. In the overlap arm, the gate released after SQLite acquired the dashboard read transaction. Timing starts at gate release and ends when the HTTP response is read. The harness confirmed overlap in all 600 paired refresh trials. It made the same homepage and mission board cache misses in both arms. Only the harness resets the dashboard cache and retry cooldown to isolate individual cold samples.

The homepage uses `GET /api/va/home`, and the mission board uses `GET /api/bootstrap`. Bookings use a real airframe reservation. Telemetry uses the live ACARS endpoint and a normal bearer token, including its database update to the key's last-used timestamp. The PIREP test uses the existing synthetic flight generator and ACARS start and complete calls before timing `POST /api/pirep`. Booking cancellation and flight preparation occur outside the timed interval.

#### Isolated cold dashboard requests

Each cell uses 12 cold requests. Latencies are median / p95 in milliseconds.

| Seeded PIREPs | 30-day latency | 90-day latency | Dashboard unavailable, 30 / 90 days |
| ---: | ---: | ---: | ---: |
| 1,000 | 9.93 / 11.40 | 7.91 / 10.21 | 0/12 / 0/12 |
| 10,000 | 16.01 / 25.91 | 26.57 / 31.41 | 0/12 / 0/12 |
| 100,000 | 100.90 / 146.87 | 225.32 / 249.03 | 0/12 / 0/12 |

#### Operational requests during cold refresh

All **1,200 operational requests succeeded**, including 240 bookings and 240 PIREP filings across the two arms. There were zero operational HTTP failures and zero client timeouts. Latencies are median / p95 in milliseconds. Δ is the signed increase from the baseline for each statistic. The last column counts dashboard HTTP 503 responses out of 20 refresh trials. Each timed dashboard attempt entered SQLite with an empty cache.

**1,000 seeded PIREPs**

| Window | Operation | Baseline | Overlap | Δ median / p95 | Dashboard abandoned |
| ---: | --- | ---: | ---: | ---: | ---: |
| 30 days | Homepage | 26.15 / 35.22 | 23.52 / 38.39 | -2.63 / +3.17 | 0/20 (0%) |
| 30 days | Mission board | 45.78 / 56.79 | 49.44 / 54.82 | +3.66 / -1.97 | 0/20 (0%) |
| 30 days | Booking | 22.60 / 26.92 | 28.01 / 35.11 | +5.41 / +8.19 | 0/20 (0%) |
| 30 days | ACARS telemetry | 5.42 / 5.87 | 8.87 / 14.19 | +3.45 / +8.32 | 0/20 (0%) |
| 30 days | PIREP submission | 41.45 / 45.41 | 48.33 / 68.17 | +6.88 / +22.76 | 0/20 (0%) |
| 90 days | Homepage | 21.06 / 32.12 | 27.71 / 32.42 | +6.65 / +0.30 | 0/20 (0%) |
| 90 days | Mission board | 49.24 / 55.81 | 55.86 / 61.74 | +6.62 / +5.93 | 0/20 (0%) |
| 90 days | Booking | 23.36 / 24.83 | 31.65 / 38.30 | +8.29 / +13.47 | 0/20 (0%) |
| 90 days | ACARS telemetry | 5.42 / 6.32 | 13.69 / 19.79 | +8.27 / +13.47 | 0/20 (0%) |
| 90 days | PIREP submission | 43.92 / 48.54 | 50.05 / 68.38 | +6.13 / +19.84 | 0/20 (0%) |

**10,000 seeded PIREPs**

| Window | Operation | Baseline | Overlap | Δ median / p95 | Dashboard abandoned |
| ---: | --- | ---: | ---: | ---: | ---: |
| 30 days | Homepage | 56.93 / 95.29 | 69.22 / 89.55 | +12.29 / -5.74 | 3/20 (15%) |
| 30 days | Mission board | 79.38 / 124.80 | 90.21 / 109.72 | +10.83 / -15.08 | 1/20 (5%) |
| 30 days | Booking | 25.76 / 35.37 | 41.80 / 52.74 | +16.04 / +17.37 | 0/20 (0%) |
| 30 days | ACARS telemetry | 5.40 / 6.08 | 23.76 / 28.85 | +18.36 / +22.77 | 0/20 (0%) |
| 30 days | PIREP submission | 46.80 / 52.74 | 60.56 / 62.68 | +13.76 / +9.94 | 0/20 (0%) |
| 90 days | Homepage | 52.46 / 61.78 | 69.84 / 94.84 | +17.38 / +33.06 | 12/20 (60%) |
| 90 days | Mission board | 76.52 / 83.44 | 107.98 / 121.49 | +31.46 / +38.05 | 2/20 (10%) |
| 90 days | Booking | 23.11 / 24.53 | 52.61 / 58.64 | +29.50 / +34.11 | 1/20 (5%) |
| 90 days | ACARS telemetry | 5.35 / 6.22 | 39.41 / 44.94 | +34.06 / +38.72 | 18/20 (90%) |
| 90 days | PIREP submission | 49.63 / 57.36 | 76.91 / 85.08 | +27.28 / +27.72 | 1/20 (5%) |

**100,000 seeded PIREPs**

| Window | Operation | Baseline | Overlap | Δ median / p95 | Dashboard abandoned |
| ---: | --- | ---: | ---: | ---: | ---: |
| 30 days | Homepage | 377.96 / 409.18 | 476.64 / 559.97 | +98.68 / +150.79 | 1/20 (5%) |
| 30 days | Mission board | 294.76 / 317.63 | 332.48 / 349.62 | +37.72 / +31.99 | 20/20 (100%) |
| 30 days | Booking | 24.11 / 27.11 | 61.83 / 93.85 | +37.72 / +66.74 | 20/20 (100%) |
| 30 days | ACARS telemetry | 5.59 / 7.26 | 39.71 / 43.93 | +34.12 / +36.67 | 20/20 (100%) |
| 30 days | PIREP submission | 96.12 / 142.42 | 184.15 / 204.90 | +88.03 / +62.48 | 20/20 (100%) |
| 90 days | Homepage | 382.01 / 406.51 | 509.23 / 536.49 | +127.22 / +129.98 | 20/20 (100%) |
| 90 days | Mission board | 301.84 / 340.63 | 336.72 / 368.17 | +34.88 / +27.54 | 20/20 (100%) |
| 90 days | Booking | 23.86 / 26.43 | 59.78 / 80.86 | +35.92 / +54.43 | 20/20 (100%) |
| 90 days | ACARS telemetry | 5.50 / 6.06 | 39.31 / 44.62 | +33.81 / +38.56 | 20/20 (100%) |
| 90 days | PIREP submission | 95.38 / 99.32 | 193.82 / 198.82 | +98.44 / +99.50 | 20/20 (100%) |

#### Deadline and cache checks

- An exclusive SQLite lock stopped collection in **75.95–76.39 ms** across the three datasets. The next attempt added zero database connections during the retry cooldown. This probe enters the collector directly because the HTTP request also performs an ordinary authentication read.
- An intentionally long query stopped in **500.24–500.82 ms**. In three combined lock-wait and long-query trials, the query began **53.90–54.48 ms** into the attempt and was interrupted after **500.19–500.22 ms** overall. The initial SQLite busy wait therefore used part of the same analytics budget.
- **219 of 600** overlapping dashboard refreshes abandoned after the zero-timeout read probe encountered a pending writer. The 1,000, 10,000 and 100,000 datasets accounted for 0, 38 and 181 of these, respectively. The longest observed analytics attempt in the overlap matrix was **343 ms**. The yield policy reacts at SQLite progress checkpoints after a writer starts blocking new readers. Delay before a writer becomes pending depends on the operation. The 25 ms probe interval and 500 ms deadline are cooperative controls. Scheduling, SQLite busy handling and disk stalls can delay a checkpoint. HTTP authentication, queueing and response transmission sit outside the analytics deadline.
- Application initialization through the production Waitress handoff issued **zero dashboard connections and SQL statements**. Normal homepage, mission board, flight board and unrelated Staff navigation issued zero dashboard SQL statements. Ten consecutive dashboard hits per seeded process reused the snapshot with zero dashboard connections or SQL, apart from the application's ordinary authentication work.

#### Compliance assessment

The 1,000- and 10,000-report cases met the operational goal under forced overlap. The largest median increases were 8.29 ms and 34.06 ms, respectively. At 10,000, the most affected endpoint was ACARS telemetry during a 90-day refresh, rising from 5.35 to 39.41 ms median and from 6.22 to 44.94 ms at p95. All representative pilot operations remained below 122 ms at p95 in the overlap arm. The 100,000-report case showed visible delays during deliberate concurrency, with homepage increases up to 127 ms median or 151 ms at p95. All operations still completed, and 181 of 200 dashboard refreshes yielded. Dashboard unavailability in these forced cold runs is the trade-off for prioritizing operational writes.

The isolated 100,000-report, 90-day run measured 225 ms median and 249 ms p95 across 12 requests. The earlier Flask benchmark exceeded 250 ms at this scale, so the single-vCPU result is an observation rather than a guarantee. The checks support keeping the existing 30-minute shared cache, retry cooldown, nonblocking refresh lock, read-only access and analytics budget. A shorter budget or different query plan offers limited benefit for the representative results, where isolated refresh p95 was at most 32 ms. The findings warrant documentation only.

These are synthetic loopback measurements. Caddy, WAN latency, production memory pressure, background mission traffic and saturation of all 12 request threads remain unverified. The latest upstream main checked for the review was `a717194`, a direct ancestor of the feature. A local merge-tree check reported no conflicts.

## Limits and later phases

This is an on-demand management view. Different reporting periods can show different snapshot times. Displayed station rows represent a bounded selection, so a displayed station observation is not necessarily the largest across the entire network. The ledger's last update is the available historical delivery timestamp. Query cost increases with reports inside the selected period and with all-time shipment ledger size. The time budget can cause a large or heavily contended refresh to return stale data or temporary unavailability.

A later phase could assess authoritative delivery timestamps, historical aircraft and cargo inventory snapshots, and financial reporting as independently scoped changes. The dashboard has no historical snapshot store, automated operational actions, forecasting or export.
