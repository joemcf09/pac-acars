# Synthetic performance comparison

Measured in an isolated Linux environment, pinned to one logical CPU. Baseline and UX-02 used the same migrated logbook for each scenario, representative PAC routes and 180 days of history. The largest case contains 100,000 PIREPs, 50,000 Otto sectors, 10,000 waiting shipments and retained final-arrival events. The smallest case has human-only history. No production records were used.

Cold is a dashboard cache miss in a running app. Warm includes Staff authorization and HTTP serialization. There were seven cold and 25 warm samples per period. Values below are milliseconds for the Flask request.

| Dataset | Window | Before median / p95 | After median / p95 | After warm median / p95 |
| --- | --- | ---: | ---: | ---: |
| 1,000 human | 7 days | 8.72 / 11.79 | 12.60 / 13.84 | 2.54 / 2.80 |
| 10,000 human + 5,000 Otto | 7 days | 12.60 / 15.02 | 20.35 / 22.39 | 3.36 / 4.04 |
| 10,000 human + 5,000 Otto | 30 days | 17.73 / 29.08 | 32.53 / 45.27 | 3.21 / 5.24 |
| 10,000 human + 5,000 Otto | Quarter to date | Unavailable | 60.84 / 72.39 | 2.75 / 2.95 |
| 100,000 human + 50,000 Otto | 7 days | 50.26 / 51.27 | 67.70 / 83.59 | 3.27 / 6.35 |
| 100,000 human + 50,000 Otto | 30 days | 92.85 / 192.11 | 171.71 / 213.43 | 2.74 / 4.74 |
| 100,000 human + 50,000 Otto | 90 days | 219.53 / 270.46 | 474.87 / 498.46 | 2.88 / 3.60 |
| 100,000 human + 50,000 Otto | Quarter to date | Unavailable | 447.42 / 507.48 | 2.77 / 3.01 |

- Cold backend median for the largest seven-day snapshot was 64.08 ms, up from 46.89 ms. The consolidated response was 15,817 bytes versus 3,699 bytes. The largest measured response was 25,497 bytes for quarter to date.
- A full Staff cold snapshot used 15 fixed analytics statements versus four for baseline. Warm used zero analytics statements in both versions. The trace excludes authentication and the periodic read-lock probes. The flight query reuses one indexed Human/Otto cohort. The delivery query uses the movement timestamp and shipment/arrival indexes. The endpoint receives current state from the same transaction.
- The largest after case retained approximately 180 KB of Python snapshot objects in the benchmark's remaining cache entries after its sample sequence. This statistic excludes the process, SQLite buffers, and temporary aggregation memory.
- The benchmark observed HTTP 200 for Staff Observer and HTTP 403 for ordinary pilot access. Chromium requested one dashboard response per entry, filter change or refresh, with local station and lane sorting. Separate loopback smoke samples measured 203 ms before and 131 ms after from selecting the Staff tab until the ready announcement. These are single browser timing samples on the synthetic screenshot fixture.
- Long cold windows at the largest size approach the existing read deadline. An optional delivery report can time out independently. A waiting writer interrupted dashboard refreshes in the overlap stress test. On the one-CPU run, overlapping cold 90-day reporting increased synthetic booking median from 53 ms to 124 ms and ACARS telemetry from 10 ms to 20 ms. This stress scenario is distinct from the ordinary seven-day view. Validate long windows and peak concurrent usage on staging before accepting the hosting impact.

Run the comparison against a baseline worktree.

```sh
taskset -c 0 python tools/benchmark_network_dashboard.py ux02-performance.json \
  --baseline /path/to/baseline/network_dashboard.py
```

The tool records individual scenario statistics, SQLite query plans, lock and retry timing, response sizes, and overlap samples.
