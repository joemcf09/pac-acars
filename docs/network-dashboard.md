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

## Limits and later phases

This is an on-demand management view. Different reporting periods can show different snapshot times. Displayed station rows represent a bounded selection, so a displayed station observation is not necessarily the largest across the entire network. The ledger's last update is the available historical delivery timestamp. Query cost increases with reports inside the selected period and with all-time shipment ledger size. The time budget can cause a large or heavily contended refresh to return stale data or temporary unavailability.

A later phase could assess authoritative delivery timestamps, historical aircraft and cargo inventory snapshots, and financial reporting as independently scoped changes. The dashboard has no historical snapshot store, automated operational actions, forecasting or export.
