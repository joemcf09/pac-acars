# PAC-OPT-01B database concurrency and worker reliability

## Decision and scope

**NO-GO for merge.** PR #244 remains draft. This addendum follows [PAC-OPT-01A](01a-remediation.md) and preserves the historical [retention review](database-retention.md). The owner staging and approved off-host recovery gates remain open. The experiment compared the integrated upstream revision `808cdca11ab8ad8a40eaa637f9b2d4d56c365e61`, the final verified 01A revision `08cbca842f5aa2b8403a2bdcbbcb42d01669e228`, and initial candidate runtime `df4190e63b7f71d971d02d61e0c8c0f8d3a186eb`. The capacity matrix uses the final runtime `d7ee21ddd13ae39b96b46454feeed7ed92713452` after the trace-directed query changes.

## Root cause and contention timeline

PAC's current service runs one Waitress web process with 12 handler threads. The service starts separate local threads for timetable, cargo/campaign maintenance, Otto, Interline, fuel, flight plans and Hoppie. The system service can also run mission generation and Discord integration in independent processes. Those processes share the SQLite file through their own connections. A Python lock around application handlers would leave other processes uncoordinated and serialize unrelated work.

SQLite rollback-journal mode allows a reader and a reserved writer to coexist, then needs the reader to finish before the writer can acquire its commit lock. A pending writer can prevent new readers from starting. WAL removes that read/commit dependency for ordinary snapshots and still serializes writers. It can accumulate frames while an older read snapshot is pinned. The benchmark maintains SQLite's existing checkpoint and synchronous policy. WAL is evaluated as a stopped, explicit operation on an eligible local staging copy. It is never selected automatically. [SQLite write-ahead logging](https://sqlite.org/wal.html)

The original stress failures were demonstrated at SQLite statements in the homepage, pilot, cargo, maintenance and Otto reporting workflows. Controlled reports also return Finance admission/timeout and dashboard retry states. A new exact 01A repeat left all 20 flights due after six busy polls even though reporting responses in that particular run did not include a GET 500. The prior repeat showed six lock-related GET 500s. The same 01A app under WAL completed all 20 with forty transitions. A human booking in that WAL experiment still failed at `BEGIN IMMEDIATE`, before its reservation transaction had begun. This independently separates the read/commit dependency, competing SQLite writers and the one-CPU application capacity limit. The original upstream experiment also exposed a harness defect. The final-state inspection could itself fail while in-flight requests were leaving the test. The corrected driver drains outstanding work before the terminal read. Its progression worker still stops at the observation deadline.

The opt-in synthetic SQLite trace records wall-time acquisition, statements, fetches, transaction lifetimes, commit/rollback, error names, logical actors and code locations on a shared monotonic clock. It omits SQL text, parameters, raw URLs and payloads. The script keeps tracing separate from headline timings. POSIX CPU affinity constrains experiment processes. The host exposes a four-CPU cgroup quota and the memory limit is 16 GiB. Different checkout processes sometimes use other logical CPUs during contention diagnosis. The capacity runs use a 12-slot handler admission model, with queue time counted in request latency. A paired unlimited-slot endurance model retains the original 01A concurrency for comparison.

## Changes

- Idle dated booking expiry, SOC retention checks, cargo campaign publishing and AOG/heavy maintenance omit an immediate write transaction when a read-only preflight finds no eligible work. The operational predicates and reservations are checked under the writer for an actual update. A lost race can defer a newly eligible idle job until its next scheduled pass. Established timing, batch sizes and cleanup eligibility remain configured as before.
- Otto reports the failure phase and commit duration separately from writer acquisition. A transient busy error rolls back the affected transition and it remains due for the next ordinary poll. An interrupted commit is not counted as progression. Cargo, maintenance, location, financial effects and the completion marker remain in the same transition transaction. A deterministic second process holds a conflicting read until the commit times out, then verifies the unposted transition advances on release and replay posts nothing further.
- Contended API reads return an explicit HTTP 503 with a bounded client retry hint. Only SQLite BUSY/LOCKED is mapped. The app reports the registered endpoint and SQLite code. Mutating requests keep their existing semantics because a later stage can fail after durable work has committed. A returned error can require reconciliation with the saved PIREP, reservation or audit before resubmission.
- Operations Health shows logbook journal mode, SQLite library version, WAL sidecar size and the most recent Otto poll. Health reporting performs no checkpoint or mutation. Windows and Linux builds continue to use the existing application and SQLite architecture.
- The offline recovery helper can switch the stopped logbook between WAL and rollback journal with explicit operator consent. The application backup and complete recovery paths use SQLite's backup API and write standalone rollback-journal snapshots. A portable upload cannot replace a running WAL logbook. The complete recovery test also restores a committed WAL record left by an abruptly exited process. File hashes, integrity, declared foreign keys and logical reconciliation continue to apply.

### Observed lock sequence

In the 120-second 01A diagnostic, Otto acquired its writer four times (maximum 60.6 ms), then every arrival attempt failed at commit with `SQLITE_BUSY`. Times are wall-clock seconds from load start.

| Elapsed (s) | Observed event |
| ---: | --- |
| 1.208–183.994 | One Staff Cargo Stock request retained its explicit snapshot for 182.787 seconds. The station aggregation statement occupied 147.944 seconds of that interval. Other Cargo Stock snapshots overlapped it. |
| 16.436–258.435 | One human workflow spent 241.999 seconds wall time in the fleet learned-weight query. Staff Personnel had read transactions reaching 42.915 seconds. These times include host scheduling and the concurrent request load. |
| 62.633–63.326 | First recorded due Otto commit hit SQLITE_BUSY, with the readers above still open. |
| 75.976–76.961 | Second Otto commit hit SQLITE_BUSY. |
| 90.444–91.001 | Third Otto commit hit SQLITE_BUSY. |
| 105.719–106.271 | Fourth Otto commit hit SQLITE_BUSY. |

A two-process control reproduced the blocking relationship independently of Flask. With an established reader, the rollback-journal writer entered in 0.34 ms, spent 519.95 ms in commit and received SQLITE_BUSY. Its row remained absent. When the reader released, the same operation committed in 3.81 ms. In WAL the writer committed in 2.05 ms while the older snapshot still saw zero rows. The observer saw one committed row. A passive checkpoint reported one WAL page and zero checkpointed pages with the reader active, then one of one after it closed (SQLite's busy/log/checkpointed tuple). Both connections reported `synchronous=2` (FULL). This establishes the storage-engine mechanism. The live benchmark trace identifies multiple overlapping readers, so it does not attribute each wait to a single HTTP request. There was no evidence of a missed Otto polling thread during these busy commits.

The follow-up narrows the warehouse projection: the report needs original promise/deadline, counts, weights, availability and protected status. It now skips station-entry dwell work that it discarded. Reports that expose dwell still use the same clock. Cargo Stock also checks whether the stock-cycle table exists before attempting its optional read. The separate human booking response identifies a BUSY failure only when the writer has not yet been obtained, before the reservation transaction can change an aircraft or AWB. It gives a retry hint for that specific boundary. Later failures still require reconciliation.

At 100,000 active AWBs, five isolated warehouse runs measured median thread CPU of 1,678 ms with dwell calculation and 1,511 ms without it. Grouped stock, availability, custody and deadline output hashes matched. The human planning lookup also now sorts only PIREP IDs for its existing 60-row cutoff and decodes recorder JSON on those rows. At 250,000 PIREPs, the fleet-wide lookup moved from a 3,583 ms median to 496 ms and the pilot-specific lookup from 15.4 to 14.7 ms. The exact returned weight/payload rows matched in both scopes. The SQL plans show a primary-key lookup of shortlisted rows. The lookup uses the existing indexes, median calculation and sample thresholds.

The 120-second corrected rollback-journal control independently failed all four due polls at commit, even after the idle maintenance changes. Maximum writer acquisition was under 0.02 ms and the longest busy commit took 987 ms elapsed. Its 308 reporting requests included zero HTTP 500s and 32 controlled HTTP 503s. This run was captured before the two query changes above.

## Comparative single-core endurance

The offered window was 180 seconds with 50 concurrent synthetic web clients, 250,000 historical PIREPs, 100,000 active AWBs and 20 scheduled revenue Otto flights. The original synthetic workload is paced closed-loop and includes database reads after load while outstanding user traffic drains. A late response can therefore exceed the send window. Hosted infrastructure queueing and external network behavior were not tested in this in-process exercise. Rows count GETs only. Human and Interline operations were attempted concurrently and tracked separately.

| Build and journal | HTTP 200 / total | 409 / 429 / 500 / 503 | Request p50 / p95 / p99 (s) | CPU / elapsed (s) | Writer probe busy | Due Otto left |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Upstream · rollback | 234 / 333 | 9 / 21 / 34 / 35 | 7.99 / 143.75 / 175.41 | 242.22 / 250.39 | 69 / 132 | 20 |
| 01A · rollback | 229 / 279 | 2 / 22 / 0 / 26 | 6.91 / 181.85 / 271.86 | 299.02 / 303.95 | 18 / 137 | 20 |
| 01A · WAL diagnostic | 225 / 273 | 0 / 23 / 0 / 25 | 4.56 / 197.12 / 343.34 | 328.68 / 344.11 | 26 / 143 | 0 |
| 01B · WAL | 227 / 275 | 0 / 19 / 0 / 29 | 7.18 / 148.28 / 254.35 | 244.81 / 259.14 | 5 / 148 | 0 |

The original 01A repeat kept its quiet warm-up probes before the mixed load. The upstream retry, 01A journal diagnostic and 01B run skipped those probes. Peak sampled RSS was 415, 995, 340 and 359 MiB respectively. Those values include the process allocator's retained memory from setup and quiet probes. Attribute RSS observations to the full test process. All arms used the same affinity width, dataset size, workload shape and feature configuration. The older upstream worker can count its transition before commit. The terminal-state count uses the database and takes precedence.

In the 01B WAL run, the first due poll started at 90.47 seconds, committing 24 transitions in 5.27 seconds. The second started at 105.49 seconds, committing the remaining 16 in 2.88 seconds. Each of the 20 completed flights had exactly one cargo arrival and one maintenance movement. The human filing completed during drain with the same fixture economics verified in 01A ($2,186 revenue and $6,233 cost), and the mocked bridge receipt was retained. The roughly four-minute human response and very long tails make the unlimited-slot single-core stress case unsuitable for web acceptance even though its due backlog cleared.

## One-, two- and four-core capacity

Every cell uses SQLite WAL on a disposable copy and the final application runtime. Normal has 20,000 PIREPs, 5,000 active AWBs, 5 Otto flights and 10 clients. Growth has 100,000 PIREPs, 25,000 active AWBs, 10 Otto flights and 25 clients. Stress has 250,000 PIREPs, 100,000 active AWBs, 20 Otto flights and 50 clients. Each cell offers the same paced workload for 90 seconds with 12 handler slots and includes request drain. The equivalent logical CPUs map to distinct cores in the execution environment. Linux, filesystem, SQLite 3.53.1, Python 3.12.14, Flask 3.1.3, data seed and feature settings were held constant. The simulator marks arrival eligible halfway through. It does not accelerate default stock eligibility in this matrix. The forced-stock trial below exercises actual generation and overlapping writes.

| Scenario | CPU cores | HTTP 200 / total | 409 / 429 / 500 / 503 | Request p50 / p95 / p99 (s) | Req/s | Due Otto left |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Normal | 1 | 900 / 900 | 0 / 0 / 0 / 0 | 0.03 / 0.10 / 0.25 | 10.00 | 0 |
| Normal | 2 | 900 / 900 | 0 / 0 / 0 / 0 | 0.03 / 0.12 / 0.30 | 10.00 | 0 |
| Normal | 4 | 900 / 900 | 0 / 0 / 0 / 0 | 0.02 / 0.10 / 0.21 | 10.00 | 0 |
| Growth | 1 | 605 / 696 | 0 / 33 / 0 / 58 | 2.48 / 8.85 / 12.05 | 7.29 | 0 |
| Growth | 2 | 664 / 764 | 0 / 35 / 0 / 65 | 2.24 / 7.93 / 11.41 | 8.20 | 0 |
| Growth | 4 | 1,573 / 1,802 | 0 / 91 / 0 / 138 | 0.91 / 3.55 / 5.13 | 19.62 | 0 |
| Stress | 1 | 224 / 262 | 0 / 8 / 0 / 30 | 19.32 / 51.57 / 77.18 | 2.16 | 20 |
| Stress | 2 | 260 / 309 | 0 / 10 / 0 / 39 | 15.80 / 38.93 / 48.36 | 2.65 | 0 |
| Stress | 4 | 596 / 678 | 0 / 25 / 0 / 57 | 5.71 / 20.93 / 32.25 | 6.65 | 0 |

GET request errors in the final matrix were controlled Finance admission limits (429), Finance read limits (503) and dashboard refresh/retry (503). Human and Interline attempts are counted separately. All three normal arms accepted both human filings and both mocked Interline receipts. Growth at two and four cores accepted both human filings and both receipts. Growth at one core had one safe booking 503, one successful filing and two receipts. Stress at four cores accepted both filings and both receipts. Stress at one and two cores had one pre-reservation booking 503 and one successful filing apiece. The one-core arm verified one Interline receipt and the two-core arm verified both.

The Network Dashboard served all 69 requests per normal arm. It returned controlled retry/refresh responses on **all 51, 58 and 137 growth requests** at one, two and four cores respectively. It returned the same result on all 17, 24 and 52 stress requests. Its short retry response time measures admission and the existing budget, so successful report capacity is still unverified at growth and stress. Finance's 429 count is its existing single-report admission rule. Other permitted workflows benefited from the added CPU. This does not establish a 25- or 50-user web capacity while the dashboard still has no fresh snapshots under these mixes.

| Scenario | CPU cores | CPU s / wall s | Peak / last RSS MiB | Busy / total probes · p95 probe ms | Max poll delay ms | Otto transitions · last commit after due |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Normal | 1 | 33.8 / 90.0 | 188 / 187 | 2 / 90 · 3.5 | 12 | 10 · 0.06 s |
| Normal | 2 | 38.0 / 90.0 | 188 / 188 | 1 / 90 · 5.3 | 1 | 10 · 0.09 s |
| Normal | 4 | 33.9 / 90.0 | 176 / 176 | 1 / 90 · 2.1 | 1 | 10 · 0.06 s |
| Growth | 1 | 95.6 / 95.5 | 294 / 294 | 16 / 85 · 110.3 | 151 | 20 · 1.82 s |
| Growth | 2 | 178.3 / 93.2 | 299 / 299 | 19 / 85 · 103.3 | 24 | 20 · 1.47 s |
| Growth | 4 | 308.5 / 91.9 | 302 / 302 | 8 / 88 · 57.2 | 11 | 20 · 0.50 s |
| Stress | 1 | 123.1 / 121.3 | 310 / 310 | 43 / 84 · 102.0 | 24 | 0 · 20 pending |
| Stress | 2 | 228.9 / 116.6 | 313 / 313 | 31 / 86 · 89.1 | 40 | 40 · 30.43 s |
| Stress | 4 | 364.9 / 101.9 | 398 / 395 | 19 / 88 · 60.9 | 3 | 40 · 15.71 s |

In the four-core stress arm, the existing batch cap required two polls to commit 40 arrival and settlement transitions. All 20 flights reconciled with one maintenance movement and one cargo arrival each. On one core, the scheduler still woke near its expected time and three writer acquisitions failed. The earlier unlimited-slot 180-second replay eventually cleared on one core. Its long observation and request concurrency differ from the 90-second capacity matrix. Both findings point to writer contention under peak traffic alongside the CPU cost of servicing that traffic.

The logbook main file grew by 0.316 MiB in normal. Growth added 0.012–0.016 MiB. Stress added 0.215–0.359 MiB, depending on committed work. Peak physical WAL allocations ranged from 0.87–1.04 MiB in normal, 2.91–3.56 MiB in growth and 0.33–4.89 MiB in stress. The small one-core stress WAL also reflects the work that did not commit by cutoff. Device read/write bytes and the per-path latency distribution are available in the machine-readable results. A WAL high-water mark is temporary sidecar capacity and should be budgeted separately from retained data. The observed process RSS stayed within 398 MiB in the matrix. This host ran with a 16 GiB memory limit, so a smaller minimum RAM limit or a long-running leak is unverified.

For initial staging sizing, **one core supported the measured 10-user normal workload**. Start a representative normal staging exercise with **two cores and 2 GiB** to allow headroom for the web process, SQLite, timers, other PAC processes and the OS. Use **four cores and 4 GiB** as a starting test allocation for growth with representative retention and background processing. The RAM figures are planning allowances above observed web-process usage. Four cores improved successful operational throughput and settlement at growth and stress. Four cores did not make the complete reporting workflow acceptable. The practical verified reporting envelope is the 10-user normal fixture. At 25 users the dashboard needs further measured improvement or an owner-approved operating envelope, and at 50 users there are reporting and human-operation capacity limits. Keep SQLite and the existing worker architecture in the staging plan.

## Forced-stock and competing writer trial

The final runtime used one CPU, 12 handler slots and 50 concurrent clients for 180 seconds. The synthetic subprocess acquired the logbook writer at 89.23 seconds and released it at 106.29, spanning the first due poll. The same run accelerated stock attempts, generated 60 orders in the successful stock cycle and recorded two failed stock acquisitions. One stock write transaction lasted 16.26 seconds and the longest stock call took 76.65 seconds under concurrent reporting. Otto saw three acquisition interruptions, at the polls around 90, 105 and 120 seconds. The remaining load continued during recovery. Forty transitions committed across the 135.44 and 150.46 second polls. The final commit occurred at 151.68 seconds, approximately 61.68 seconds after modeled arrival became eligible. Each flight had one completion audit, one cargo arrival and one maintenance movement. All due flights settled during the active test window.

This run returned 434 HTTP 200s, 13 Finance 429s, and 56 controlled HTTP 503s among 503 reporting requests. Median/p95/p99 times were 16.22/43.68/66.44 seconds, including the request queue. The separate human activity included one successful filing, a pre-reservation 503 and an ACARS start 500 at its SQLite writer acquisition. One mocked Interline intake succeeded while two attempts reported local database contention. Before a new claim or filing is submitted after an ambiguous response, reconcile the booking and custody record. An end-to-end repeated mocked partner timeout test confirms that the pending receipt survives and a later successful claim produces one local arrival. These results identify remaining business-operation capacity limits even though the Otto backlog drained.

## Otto inventory parity

The final 100,000-AWB quiet run used five SQL reads. The AWB identities, available quantities, deadlines, routing and entire 32,930,116-byte response hash match the 01A evidence. Median lookup was 6.55 seconds in that run, compared with the earlier 3.96-second 01A observation under a different run schedule. A follow-up used the same seeded database on the same core and compared five warm reads per arm. Median lookup was 5.65 seconds for 01A rollback journal, 4.45 seconds for 01B rollback journal, and 5.28 seconds for 01B WAL. Full response hashes were identical in all three. The single response-serialization CPU sample was 1.53, 1.39 and 2.32 seconds respectively. The paired lookup does not show a regression. The WAL serialization sample was slower, and large complete responses remain sensitive to host scheduling and should be checked during staging.

[Machine-readable measurements and representative transaction events](01b-evidence.json)

## Recovery and regression

The complete synthetic WAL-source restore preserved 116,906,415 bytes across three SQLite databases and 12 files in a 14,885,026-byte ZIP. The final-runtime repeat took 6.34 s to capture, 1.83 s to verify and restore, and 0.74 s to reach the isolated health endpoint. The earlier instrumented host run took 11.90 s, 2.45 s and 1.66 s respectively. It recovered the published Investor Relations statement, private support screenshot, uploaded artwork, archived flights, active booking, maintenance movement and commercial commitment. Restart committed three Otto transitions and replay committed zero. A separate abrupt-process test verified that committed records present only in a WAL sidecar survive capture. The restore produced a standalone rollback-journal logbook and the checks found zero declared foreign-key violations. In a separate stopped-service rehearsal, the 01A app booted and recorded the baseline. The 01B app reopened the same synthetic data in WAL, and the 01A app then booted after an offline switch back to rollback journaling. Complete row hashes for PIREPs, Otto flights, audits, AWBs, movements and ledger entries matched. SQLite integrity passed and the declared foreign-key checks were clean on all three boots. These tests used only same-host synthetic recovery.

Focused tests cover rollback-journal commit contention from a separate real process, release followed by exactly-once Otto settlement, safe retry advice before a human reservation transaction begins, idle workers against a competing writer, unchanged warehouse results, and a repeated mocked Interline outage followed by a single custody receipt. Existing registered tests also cover scheduled, unscheduled, technical-stop and empty positioning Otto flights, expedited arrival, native and Interline cargo, frozen economics, aircraft location, maintenance cycles, accepted PIREPs, amendments and restart. The staged WAL transition remains an owner decision. [Owner checklist](01b-staging.md)

## Reproduction

Use a copy of the benchmark driver with the current fixes and point `--checkout` to the exact comparison revision. Use an owner-private throwaway workspace and a fixed runtime. The driver creates its own databases, uses localhost-only test execution and blocks live integration connections.

```sh
taskset -c 2 python tools/benchmark_pac_opt.py stress /private/pac-stress.json \
    --checkout /private/pac-checkout --seconds 180 --workload-only --endurance --skip-recovery
taskset -c 2 python tools/benchmark_pac_opt.py growth /private/pac-growth-1cpu.json \
    --checkout /private/pac-candidate --seconds 90 --workload-only --endurance --skip-recovery --wal --server-slots 12
taskset -c 3,4 python tools/benchmark_pac_opt.py growth /private/pac-growth-2cpu.json \
    --checkout /private/pac-candidate --seconds 90 --workload-only --endurance --skip-recovery --wal --server-slots 12
taskset -c 0,1,2,3 python tools/benchmark_pac_opt.py growth /private/pac-growth-4cpu.json \
    --checkout /private/pac-candidate --seconds 90 --workload-only --endurance --skip-recovery --wal --server-slots 12
python tools/benchmark_pac_recovery.py /private/pac-01b-recovery.json --wal
```

Substitute `normal` or `stress` for the other capacity fixtures. Add `--trace /private/pac-transaction-timeline.json` for statement and transaction diagnostics. Run traced and untraced conditions separately. The fault probe uses `--fault-busy-seconds 17 --recovery-polls 4 --force-stock` to exercise an isolated competing process near modeled arrival, ordinary worker retry and recovery after report traffic drains, and accelerated Dynamic Cargo generation. It records whether the competing writer actually acquired the lock. Force-stock observations are separate from capacity measurements with the normal eligibility check.

## Hosted acceptance

Use the [draft PR checks](https://github.com/joemcf09/pac-acars/pull/244/checks) for final-head backend, Chromium, Linux and Windows results. The tested runtime passed its hosted gates. Reporting saturation, stress write admission and owner staging and off-host recovery are separate acceptance requirements. The private Roadmap remained inaccessible. [Ready-to-post entry](roadmap.md)
