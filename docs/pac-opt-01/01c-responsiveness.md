# PAC-OPT-01C reporting availability and transaction resilience

This work continues in draft PR #244. The untouched upstream control is `808cdca11ab8ad8a40eaa637f9b2d4d56c365e61`. The 01B control is `e98de27ad557a4d02b630a618136ec81ced2640e`. Its report and transaction evidence remains in the [01B concurrency addendum](01b-concurrency.md). All measurements here used isolated synthetic records with outbound integrations blocked.

## Network Dashboard

The 01B growth workload reached 19.62 requests/s and finished all ten due Otto flights on four cores. All 137 dashboard requests received 503s. Quiet profiling on the same growth shape separated the full report from admission responses. A seven-day report took approximately 223 ms. A complete 90-day report took approximately 842 ms. The 90-day split included 136 ms on flight history, 132 ms on waiting stock and 562 ms on cargo history. At the old 500 ms limit the 90-day report omitted cargo delivery history on all four quiet attempts. Under concurrent load the limit could expire during a required section, forcing the cache to restart without publishing a complete snapshot. A single admission guard rejected overlapping cold requests for the same filter and the ten-second cooldown extended each failed refresh. On rollback journaling, the waiting-writer detector could interrupt a report while a writer tried to commit.

Cargo-period projections use separate partial time indexes for order receipts and delivered arrivals. The broader experimental index reduced the quiet generated-stock query from 139 to 93 ms and delivery-history aggregation from 407 to 366 ms, then exposed a second problem. SQLite chose an arrival scan for the cargo exceptions count. The narrowed predicates keep the indexed time-range lookup for each dashboard query and restore the existing held-shipment lookup for the exception count. In the paired index comparison the cargo counts, weights and on-time results matched. The final indexes added 6.5 MiB to the 555 MiB growth fixture. Independently checked complete projections are compared in the evidence file, including the original deadlines, dwell, activity and financial reconciliation fields.

One refresh can run per web process. Up to three cold requests can wait up to 2.4 seconds for an equivalent result or for admission to the next refresh. A caller with a usable previous snapshot can return immediately. A complete result is fresh for 60 seconds and can be displayed with its original UTC timestamp for up to 180 seconds total. A failed refresh starts a three-second cooldown for that report. The server keeps the previous complete result when a new result is incomplete. The browser retries a temporary failure up to twice and distinguishes a timestamped fallback from a partial report or a denied request. The application resolves permission on every request. Cache keys include the permitted sections, period, source, ACMI feature flag and database identity. Financial queries run only for authorized snapshots. The cache is private and process-local. Responses carry `Cache-Control: private, no-store`.

A report uses one read-only SQLite snapshot. The SQL budget is 2.25 seconds for short windows. A window longer than 30 days can use up to eight seconds wall time and 2.5 seconds of the refresh thread's CPU. The initial 1.8-second CPU ceiling interrupted repeated cargo-history refreshes on the two-core fixture, even after reporting traffic had drained. The CPU ceiling limits query work while the wall ceiling accounts for contention and scheduling delay. The existing SQLite busy timeout remains 75 ms and the reader checks for a pending writer every 25 ms while SQL executes. Budget interruptions are logged with the affected report section. Journal mode remains owner-controlled.

## Native ACARS start

The 01B contention run showed an unhandled `SQLITE_BUSY` at `BEGIN IMMEDIATE` for flight start. The native replay exposed an earlier lock at the token's `last_used` write in `auth.current`, while the lock was held by another SQLite connection. The key and active pilot are still checked on every request. The last-used field is usage telemetry. Its write is now limited to one successful update per minute per key and yields immediately to a competing writer. Inactive, revoked and missing keys retain the existing authorization behavior.

The start route keeps the existing booking identity, completed-report, scheduled departure, release-signature and held-aircraft checks under its write transaction. On SQLite contention it rolls back and responds with HTTP 503, a clear message and a one-second `Retry-After`. The start marker is written once. A replay for that booking reuses the marker and live tracking and preserves its checkpoint, recorder, cargo reservations and fleet commitments. Reattachment after a restart preserves the saved tracking state. Start notifications and loadsheet work follow commit. The desktop app serializes local starts and passes through the controlled busy response. Resubmission after a lost response remains an explicit client action.

A directed test held real rollback-journal locks at acquisition and commit, observed 503s with no start marker, then released the lock and repeated a successful Bearer-token start. The marker stayed identical on replay, the remote session was retained and the printer hook ran once. The checkpoint survived a further repeat. Existing registered tests exercise dated expiry, signed dispatch, manifest integrity, resume and isolation between two pilots. The connection context rolls back a failed commit before the application handles the busy response. [Python 3.12 SQLite transaction handling](https://docs.python.org/3.12/library/sqlite3.html#how-to-use-the-connection-context-manager) · [SQLite transaction modes](https://www.sqlite.org/lang_transaction.html)

## Integrated measurements

The normal fixture has 20,000 historical PIREPs, 5,000 active AWBs, five Otto flights and ten web users. Growth has 100,000 PIREPs, 25,000 AWBs, ten Otto flights and 25 users. Stress has 250,000 PIREPs, 100,000 AWBs, 20 Otto flights and 50 users. The standard offered window is 90 seconds plus request drain, with the same 12-slot admission limit used in 01B. The default reporting mix uses seven-day snapshots. The long-window runs substitute the 90-day period while keeping all other endpoints and workloads. The Linux runtime used SQLite 3.53.1 and Python 3.12.14. CPU affinity selected distinct cores within a four-CPU cgroup quota. The host had a 16 GiB memory limit. The web-process samples exclude the separate browser, the OS and other PAC services.

Each recorded filing begins with the real booking endpoint, starts and completes via a separate native-style Bearer token, then submits an accepted PIREP. The fixture includes recurring timetable and maintenance entry points and mocked Interline receipts. The accelerated stock arm is reported separately. HTTP throughput includes controlled admission and retry responses. A fresh dashboard result has the full report without a stale marker or unavailable section. The machine-readable file contains per-path latency, status categories, RSS, WAL and disk I/O, operational outcomes, and per-flight audit and movement counts.

The exact runtime for the two- and four-core WAL cells is `c9ca7b9577a6627e0916da844bec37948799e9b8`. The rollback-journal comparison and one-core controls use the earlier 01C runtime, with the SHA identified in each measurement. The four-core upstream growth control processed 13.81 requests/s with all 101 dashboard attempts unavailable and five Otto flights due at cutoff. In 01B's four-core WAL growth case the rate was 19.62 requests/s with all 137 dashboard attempts unavailable. The 01C seven-day WAL case reached 20.50 requests/s, served data on every dashboard attempt, and completed every due Otto flight. The additional upstream four-core stress run was interrupted before a complete result. The [01B pinned upstream endurance control](01b-concurrency.md#comparative-single-core-endurance) provides the original upstream stress comparison. In the matched four-core stress workload, 01B reported 6.65 requests/s and 01C measured 4.97. Both cleared due flights, and sustained stress reporting falls outside the verified growth envelope.

| Scenario | GET 200 / total | 409 / 429 / 500 / 503 | Req/s | p50 / p95 / p99 (s) | Otto due at cutoff |
| --- | --- | --- | ---: | --- | ---: |
| Upstream growth · 4 cores · rollback | 1,127 / 1,299 | 5 / 45 / 0 / 122 | 13.81 | 1.33 / 5.07 / 9.66 | 5 |
| 01C normal · 2 cores · WAL | 876 / 877 | 0 / 1 / 0 / 0 | 9.64 | 0.05 / 0.42 / 2.26 | 0 |
| 01C normal · 4 cores · WAL | 900 / 900 | 0 / 0 / 0 / 0 | 10.00 | 0.03 / 0.13 / 0.30 | 0 |
| 01C growth · 2 cores · WAL | 1,534 / 1,625 | 0 / 77 / 0 / 14 | 17.77 | 0.97 / 4.00 / 6.67 | 0 |
| 01C growth · 4 cores · WAL | 1,790 / 1,887 | 0 / 96 / 0 / 1 | 20.50 | 0.81 / 3.35 / 4.76 | 0 |
| 01C growth · 4 cores · rollback | 2,123 / 2,222 | 1 / 89 / 0 / 9 | 24.40 | 0.63 / 2.30 / 3.29 | 0 |
| 01C growth · 2 cores · WAL · 90-day | 1,430 / 1,519 | 0 / 82 / 0 / 7 | 16.51 | 1.07 / 4.11 / 6.59 | 0 |
| 01C growth · 4 cores · WAL · 90-day | 1,348 / 1,431 | 0 / 75 / 0 / 8 | 15.40 | 1.08 / 4.82 / 7.17 | 0 |
| 01C stress · 1 core · WAL | 124 / 147 | 0 / 0 / 0 / 23 | 1.14 | 39.06 / 94.38 / 128.96 | 20 |
| 01C stress · 2 cores · WAL | 402 / 436 | 0 / 16 / 0 / 18 | 4.21 | 9.27 / 30.90 / 48.79 | 0 |
| 01C stress · 4 cores · WAL | 457 / 529 | 0 / 21 / 0 / 51 | 4.97 | 7.96 / 26.68 / 35.83 | 0 |
| 01C stress · 1 core · WAL · 180 s fault | 305 / 360 | 0 / 8 / 0 / 47 | 1.61 | 24.63 / 75.43 / 80.50 | 20 |

| Scenario | Dashboard window | Attempts | Fresh | Stale | Incomplete | Errors |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Upstream growth · 4 cores · rollback | 7d | 101 | 0 | 0 | 0 | 101 |
| 01C normal · 2 cores · WAL | 7d | 66 | 66 | 0 | 0 | 0 |
| 01C normal · 4 cores · WAL | 7d | 69 | 69 | 0 | 0 | 0 |
| 01C growth · 2 cores · WAL | 7d | 124 | 102 | 9 | 0 | 13 |
| 01C growth · 4 cores · WAL | 7d | 147 | 102 | 45 | 0 | 0 |
| 01C growth · 4 cores · rollback | 7d | 172 | 171 | 1 | 0 | 0 |
| 01C growth · 2 cores · WAL · 90-day | 90d | 119 | 93 | 21 | 0 | 5 |
| 01C growth · 4 cores · WAL · 90-day | 90d | 110 | 73 | 32 | 0 | 5 |
| 01C stress · 1 core · WAL | 7d | 12 | 0 | 0 | 0 | 12 |
| 01C stress · 2 cores · WAL | 7d | 34 | 23 | 0 | 0 | 11 |
| 01C stress · 4 cores · WAL | 7d | 40 | 0 | 0 | 0 | 40 |
| 01C stress · 1 core · WAL · 180 s fault | 7d | 27 | 0 | 0 | 0 | 27 |

[Machine-readable benchmark and recovery evidence](01c-evidence.json)

At growth, the seven-day dashboard returned 102 fresh and nine fallback snapshots on two cores, with 13 controlled retries. Four cores returned 102 fresh and 45 fallback snapshots with zero dashboard HTTP errors. The 90-day run returned 93 fresh and 21 fallback snapshots on two cores, and 73 fresh and 32 fallback snapshots on four cores. Each 90-day run returned five refresh-in-progress responses and produced a fresh snapshot on the first post-load refresh. All four WAL growth arms completed both native ACARS filings, received both mocked Interline shipments and settled all ten due Otto flights. In the four-core rollback control on the earlier 01C runtime, all 172 dashboard attempts had valid data. Otto retried two blocked commits before all ten flights settled.

The two- and four-core stress runs settled all 20 flights before cutoff. Their last commits came about 30.4 and 15.6 seconds after modeled eligibility, respectively. Each flight had one completion audit, one cargo arrival and one maintenance movement. Both runs encountered one recoverable booking failure before ACARS could start. The other native flight started and filed. During four-core stress the dashboard returned 40 controlled retries and produced a fresh snapshot in 0.89 seconds after request drain. Two-core stress served 23 fresh snapshots and returned 11 retries, then served its timestamped fallback during each of three forced post-load refreshes. That refresh limit remains a constraint at stress scale.

The one-core stress replays characterized the lower resource limit on the earlier 01C runtime. The 90-second and 180-second forced-stock replays each left 20 flights due while traffic was active. Both completed every transition on two recovery polls after drain. The second poll started 16.5 and 17.2 seconds after drain, respectively. The 180-second run generated 59 cargo orders and recorded actual competing writer pressure, and its independently injected writer timed out before acquiring the lock. The directed ACARS regression established the acquire and commit fault outcomes with separately held live SQLite locks. These results support bounded recovery under a constrained synthetic host and leave a one-core stress deployment outside the verified envelope.

The 100,000-AWB inventory still uses five SQL reads. The three paired WAL replays per build used the same fixture, alternated 01B and 01C, and preserved the query plans and the full 32,930,116-byte response hash. Median lookup wall time was 10.06 seconds on 01B and 7.04 seconds on 01C. Median projection thread time was 2.72 and 2.95 seconds, respectively. The earlier sequential run had materially higher host scheduling variability. The paired evidence supports preserved query plans and output, with the largest lists still sensitive to host load.

## Chromium responsiveness

The workspace harness uses a real Chromium desktop viewport at 1366 × 900, loopback HTTP, one pinned CPU, identical normal-size data and three fresh browser contexts per arm. The loaded arm adds six paced reporting users and ordinary synthetic Otto, stock and timetable worker passes. Each iteration measures a cold document load and real browser navigation or controls through the first usable render. Warm interactions reuse the running application and its data caches. Playwright request routing blocks external providers and bypasses its HTTP cache. Request counts and transferred bytes therefore characterize this controlled local reproduction. The measurements distinguish unfinished loading from a completed result, and the evidence retains each sample's local API statuses, timing, document readiness, bytes and JavaScript errors.

| Chromium workflow | Idle upstream → 01C (ms) | Loaded upstream → 01C (ms) |
| --- | ---: | ---: |
| Home cold document | 3,250 → 3,410 | 7,522 → 6,870 (2/3) |
| Live map | 1,054 → 1,464 | 1,726 → 2,187 |
| Pilot dashboard | 311 → 316 | 379 → 1,009 |
| Pilot manual refresh | 484 → 407 | 1,000 → 1,262 |
| Booking submit | 343 → 295 | 815 → 2,007 |
| My bids | 1,498 → 1,571 | 3,419 → 5,157 |
| Network dashboard | 244 → 398 | 841 (2/3) → 1,886 |
| Network manual refresh | 295 → 290 | 714 (2/3) → 1,373 |
| Network 90 day filter | 130 → 162 | 242 (2/3) → 2,577 |
| SOC Schedules | 263 → 281 | 463 → 1,272 |
| SOC Network Health | 162 → 212 | 550 → 720 |
| Fleet airframes | 361 → 346 | 1,362 → 1,609 |
| Fleet search | 61 → 75 | 69 → 273 |
| Maintenance | 130 → 155 | 164 → 238 |
| Cargo operations | 863 → 1,897 | 2,037 → 4,618 |
| Cargo pagination | 450 → 429 | 1,085 → 2,380 |
| Cargo demand | 263 → 312 | 470 → 1,593 |
| Cargo demand compare | 921 → 931 | 1,521 → 2,821 |
| Otto dispatch workspace | 178 → 214 | 368 → 511 |
| Otto cargo selection | 425 → 447 | 932 → 1,926 |
| Staff finance | 914 → 942 | 1,629 → 854 (1/3) |
| Public roster | 346 → 394 | 1,361 → 891 |
| PIREP history | 1,529 → 1,494 | 5,847 → 2,252 (2/3) |
| Home warm navigation | 1,521 → 1,697 | 3,289 → 3,438 |

The table reports median click or navigation to usable content. A fraction shows how many of the three trials reached the requested state. At idle the homepage loaded about 5.1 MB from 55 local resource requests on both releases. Live Map used 12 requests and about 58 KB on each. The Network Dashboard used four local requests and about 19 KB. The idle pilot dashboard, Staff Finance, roster/history and paginated cargo interactions stayed in the same broad latency range. The original Live Map repaint optimization also remains in the branch. Its targeted desktop probe removed ten of twenty redundant draws over ten refreshes. [Original Live Map browser measurements](performance.md#browser-and-assets)

In the single-core loaded browser run, every 01C dashboard entry, manual refresh and 90-day filter reached usable results. Upstream completed two of each three. Successful 01C dashboard loads took longer on this run. Several other loaded timings increased as well, including cargo and Staff Finance. Two of three 01C Finance attempts returned a controlled error in that constrained browser run. There were no uncaught JavaScript errors in either revision. The raw evidence separates completed resource timings from timed-out UI interactions and includes the weather/ACMI HTTP statuses observed in the isolated test.

A separate two-core loaded spot check repeated the slower entry points with the same six synthetic viewers and worker loop. All five entry points completed in all three trials on both builds. The upstream and candidate recorded 90 and 89 background HTTP 200s respectively, with ten Otto transitions and two maintenance cycles each. The check found a smaller cargo delay and a lower Finance median. Cold homepage and Live Map medians were still higher. Both had overlapping individual observations, so the repeat leaves those timings open for the representative staging comparison.

| Two-core loaded spot check | Upstream median (ms) | 01C median (ms) |
| --- | ---: | ---: |
| Home cold document | 1,892 | 2,397 |
| Live Map | 547 | 706 |
| Cargo Operations | 830 | 922 |
| Staff Finance | 417 | 325 |
| Network Dashboard | 114 | 148 |

## Hosting, recovery and release gates

One CPU can be used for local development and a small synthetic fixture. Two cores with 2 GiB are a practical starting allocation for normal development and the staged ten-user operation. Four cores with 4 GiB are a starting allocation for the 25-user growth exercise. The RAM figures are planning allowances for browser or integration processes, SQLite and the OS above the measured PAC web-process usage. The experiment held RAM at 16 GiB and did not establish a lower memory limit. Read-heavy reporting still needs CPU time even when WAL lets a writer commit alongside a read snapshot. Rollback journaling can make a waiting writer interrupt a report. Both modes serialize writers. The [WAL owner trial](01b-staging.md) requires a stopped service, a verified backup and a fixed SQLite runtime on the same host as all clients. [SQLite WAL and checkpoints](https://sqlite.org/wal.html)

The exact release runtime recovered twelve files, including three SQLite stores, from both journal modes. The 14.6 MiB WAL-source archive took 5.14 seconds to capture, 1.92 seconds to verify and restore and 0.82 seconds to first health on the isolated same-host fixture. The archived publication, private support report and actual artwork reopened. Each restored database passed its foreign-key check. Restart committed the expected three Otto transitions and replay committed zero. An offline upgrade from 01B into 01C WAL and rollback through a stopped `DELETE` journal preserved the selected human, Otto, cargo and financial row hashes and passed integrity checks at each boot.

The hosted runtime run passed all 235 backend test files, all 46 Chromium test files, and both Linux and Windows ACARS packaging jobs. An evidence-commit run exposed a time-dependent Otto Cargo browser assertion. The displayed date and time matched the planned arrival. The assertion missed the existing `(+1)` marker across local midnight. The test now plans both a next-day and a same-day arrival and verifies the actual marker and local clock for each. The final PR checks cover the evidence and corrected assertion. [Runtime GitHub Actions run](https://github.com/joemcf09/pac-acars/actions/runs/52243239918) · [Final PR checks](https://github.com/joemcf09/pac-acars/pull/244/checks)

**NO-GO for merge.** The synthetic evidence supports proceeding to representative owner staging with the documented growth envelope and retry limits. Two-core stress refresh follow-through and loaded browser responsiveness still need owner review. Representative staging, approved off-host transfer and isolated restoration, and owner sign-off remain open. PR #244 stays draft.

Use the [final owner staging and recovery checklist](01c-staging.md) for representative workload validation, offline journal activation and rollback, backup, and off-host restore. The [historical retention policy](database-retention.md) continues to define the records that must be retained.
