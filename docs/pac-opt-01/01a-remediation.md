# PAC-OPT-01A corrective addendum

**Recommendation for PR #244 is NO-GO for merge.** The correction materially improves retained-history reads, large Otto inventories and the isolated recovery path. The single-CPU stress case still exceeded the dashboard's capacity, and the forced-stock endurance run reproduced write contention severe enough to delay all ten eligible Otto flights on the corrected build. Complete the [owner staging and off-host recovery drill](01a-recovery-and-staging.md) before changing that disposition.

## Stress failure analysis

The original recorded stress run returned 31 errors in 156 requests. Six were unhandled SQLite lock errors returned as HTTP 500. Five occurred on the pilot dashboard during rating, career or booking reads. One occurred while authenticating a Maintenance request. The other 25 were controlled Network Dashboard HTTP 503 responses. Dashboard refreshes hit the existing 0.5-second read budget or yielded to a waiting writer. Requests without a usable snapshot received the refresh or retry state, including during single-flight admission or retry cooldown. The original diagnostic logs distinguish the six SQLite failures. They cannot retrospectively assign all 25 dashboard responses to individual refresh causes.

The synthetic run used Flask clients on one logical CPU, with external socket connections blocked. HTTP timeouts at a reverse proxy, network connections, production integrations and process memory limits were outside this harness. CPU consumption during the corrected stress replay was 43.9 CPU seconds in 44.3 elapsed seconds. Process RSS sampled during the run reached 1.10 GiB. The environment recorded no OOM kills. The original stack traces pinpointed SQLite contention and the writer probe corroborated it. The probe measured a separate synthetic writer request once per second as CPU time allowed. Scheduling delays inflate its elapsed time above the configured SQLite busy timeout. Results show whether SQLite was actively contended and do not estimate the number of blocked production connections.

The candidate removes avoidable idle booking writes, moves the expensive lane-reputation calculation ahead of cargo's write transaction when its inputs can be reused, and streamlines the history reads that compete with that writer. The worker recomputes lane reputation when SQLite `data_version`, feature mode, history window or cycle bucket changes. It still checks the generation cycle under the writer. Dashboard diagnostics now record `read_budget`, `waiting_writer` or a SQLite error code. The read budget, report access controls, journal configuration, busy timeouts and fallback HTTP responses remain as configured.

## Three-way single-CPU replay

Upstream is `808cdca`, original #244 is `44ab09c`, and the measured corrected application code is `f852a20`. The final patch gives the idle-release preflight and writer the same injected clock and uses the authoritative predicate in both places. The test used Python 3.12.14, SQLite 3.53.1 and Flask 3.1.3. It used the fixed fixture seed `24301` and the same reporting date, route data and per-scenario controls. Each process was pinned to a single logical CPU on the same host. The work was split among equivalent logical CPUs, with other benchmark processes active during parts of the experiment. Budget and tail timings vary under load. The HTTP load uses independently paced clients at up to one request per second each, all authorized as the fixture operator. A blocked client waits for its current request, so faster builds complete more requests under the same concurrency. Normal and stress sent for 40 seconds and growth for 120. Elapsed times include in-flight drain. This replay keeps the shared maintenance lane from the original benchmark to make the traffic comparison comparable. The corrected scheduler is also exercised separately.

| Scenario | Build | HTTP 200 / 500 / 503 | Failed | Req/s | Elapsed / CPU s | Peak sampled RSS MiB | Writer probes busy |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Normal | Upstream | 400 / 0 / 0 | 0% | 9.97 | 40.1 / 12.3 | 177.7 | 0 / 40 |
| Normal | Original | 400 / 0 / 0 | 0% | 9.98 | 40.1 / 12.6 | 169.6 | 0 / 40 |
| Normal | Corrected | 400 / 0 / 0 | 0% | 9.99 | 40.1 / 10.7 | 164.2 | 1 / 40 |
| Growth | Upstream | 340 / 1 / 0 | 0.3% | 2.39 | 142.8 / 140.7 | 603.9 | 83 / 84 |
| Growth | Original | 976 / 0 / 0 | 0% | 8.06 | 121.1 / 120.6 | 609.1 | 47 / 98 |
| Growth | Corrected | 1,274 / 0 / 0 | 0% | 10.48 | 121.5 / 120.0 | 585.6 | 20 / 101 |
| Stress | Upstream | 74 / 5 / 12 | 18.7% | 1.10 | 83.0 / 78.1 | 919.4 | 10 / 12 |
| Stress | Original | 96 / 5 / 19 | 20.0% | 1.05 | 113.8 / 113.3 | 965.0 | 16 / 18 |
| Stress | Corrected | 472 / 0 / 79 | 14.3% | 12.44 | 44.3 / 43.9 | 1,121.7 | 14 / 26 |

In the new stress replay, the original application produced five unhandled lock errors and 19 dashboard responses (15 retry and four refresh in progress). The corrected application produced 79 dashboard responses (78 retry and one refresh in progress). **Every corrected Network Dashboard request in this stress replay received HTTP 503**, including the cold sample. Its response time primarily measures how quickly it returned a retry. The increase in overall throughput and elimination of 500s in this particular replay do not establish acceptable stress capacity.

| Stress endpoint | Upstream p50 / p95 / p99 (s) | Original p50 / p95 / p99 (s) | Corrected p50 / p95 / p99 (s) |
| --- | ---: | ---: | ---: |
| Homepage | 74.53 / 82.73 / 82.73 | 110.90 / 112.42 / 112.42 | 5.61 / 18.30 / 20.94 |
| Personnel | 50.11 / 52.05 / 52.05 | 90.27 / 93.90 / 93.95 | 9.33 / 13.90 / 15.41 |
| Pilot dashboard | 23.82 / 48.39 / 48.39 | 15.32 / 29.98 / 29.98 | 3.12 / 6.28 / 9.14 |
| Network Dashboard | 2.81 / 34.23 / 34.23 | 1.98 / 10.26 / 10.26 | 0.23 / 1.11 / 1.51 |

The fixture had 20,000 / 100,000 / 250,000 historical human PIREPs, 5,000 / 25,000 / 100,000 active AWBs, 5 / 10 / 20 active Otto flights and 10 / 25 / 50 clients. At 250,000 PIREPs, a quiet query-plan check cut the homepage aggregate from 255 to 24 ms and the roster aggregate from 963 to 260 ms. Exact result values matched. The two partial covering indexes took 9,728,000 and 8,134,656 bytes in that experiment. Live logbook sizes at the end of the three-way stress replay were 1,468,194,816 / 1,468,182,528 / 1,488,302,080 bytes. The fixture sizes include workload-generated rows and page variation. See the [storage forecast and retention policy](database-retention.md) for the historical retention assumptions and owner sampling procedure.

## Otto due work and settlement

The short replay started with 20 legitimately airborne, already-Enroute flights. Its clock advanced past arrival halfway through the send window, but the shared cargo maintenance slot didn't give Otto another turn before cutoff. A stock pass lasted 111.7 seconds on original #244 and 43.3 seconds on the correction in that replay. At cutoff all 20 were overdue at the modeled clock, still Enroute, with no settlement issue or persisted retry. The stress replay had not attempted to settle them. The modeled flight-time jump is recorded separately from elapsed poll scheduling, and the two are not interchangeable. The runtime now schedules Otto independently of timetable, campaign and cargo stocking on the existing 15-second cadence.

Otto reuses one connection for a pass. The worker still re-reads the due row under the writer, keeps one transaction per transition, wraps its business effects in a savepoint and counts completion only after commit. SQLite BUSY or LOCKED rolls back the in-flight work and remains eligible at the next poll without spending a persisted settlement retry. Genuine settlement errors retain the existing backoff and recovery behavior. The bounded worker reports due age, schedule delay, write-lock wait and maximum committed transition time. The batch cap and operational concurrency control are unchanged.

The deterministic 20-flight regression uses the real dispatch and settlement services. It restarts a process after dispatch, forces all 20 to become due, injects writer contention before any transition, then injects a failure after cargo writes on one tail. Nineteen settlements commit while one retains its booking and cargo, then two callers race on the replay and only one posts. The test verifies all 20 terminal flights, distinct completion audits, cargo arrival and reservation release, aircraft location, maintenance movements, the retained fuel observation, frozen revenue and modeled cost. It also checks that Otto creates no human PIREP or pilot payment. Existing integration coverage exercises concurrent human and Otto activity with the same cargo and finance rules. The deterministic test establishes settlement correctness under recovery. Sustained throughput is a separate requirement.

## Otto inventory

The 100,000-AWB cProfile run on the original PR took 11.52 seconds with profiling. It spent 4.45 seconds in manifest checks, 2.38 seconds decoding JSON and about 1.34 seconds in one broad inventory SQL statement. The read trace counted 11,769 statements, dominated by per-AWB custody lookups. Full response projection also spent time repeatedly checking each Interline item against a list of candidate IDs.

The correction batches station custody with the same single-confirmed-claim rule and reuses the parsed manifest and exact weight checks. Native deadline selection keeps the first retained receipt and existing fallback. Direct eligible routes can avoid scanning onward routes after the existing bounce checks. Interline estimate generation uses set membership. Explicit pickup still checks the selected AWB's current custody, reservation and eligibility. Representative SQL plans are retained in the [machine-readable evidence](01a-evidence.json), alongside the identity, quantity, deadline and routing digest and a digest of the full response projection, including the displayed Interline amounts.

| Active AWBs | Build | First / p50 / p95 / p99 lookup (ms) | SQL reads | Full JSON bytes | Projection CPU ms |
| ---: | --- | ---: | ---: | ---: | ---: |
| 5,000 | Upstream | 265 / 215 / 311 / 311 | 5,298 | 1,641,016 | 65 |
| 5,000 | Original | 325 / 198 / 261 / 261 | 593 | 1,641,016 | 55 |
| 5,000 | Corrected | 190 / 226 / 411 / 411 | 5 | 1,641,016 | 69 |
| 25,000 | Upstream | 2,191 / 2,223 / 2,590 / 2,590 | 26,474 | 8,224,216 | 1,445 |
| 25,000 | Original | 1,967 / 1,971 / 2,064 / 2,064 | 2,945 | 8,224,216 | 1,151 |
| 25,000 | Corrected | 3,048 / 2,012 / 2,827 / 2,827 | 5 | 8,224,216 | 926 |
| 100,000 | Upstream | 16,906 / 11,604 / 16,405 / 16,405 | 105,886 | 32,930,116 | 26,493 |
| 100,000 | Original | 8,231 / 14,346 / 16,593 / 16,593 | 11,769 | 32,930,116 | 26,082 |
| 100,000 | Corrected | 3,622 / 3,959 / 6,192 / 6,192 | 5 | 32,930,116 | 1,121 |

The prior PR measured 5.3 seconds median in an earlier stress fixture run. The corrected median is about 25% below that observation and 72% below the original arm of the new comparison. The first lookup means the first call in an initialized process, with no OS cache eviction. There were five warm samples per arm, so p95 and p99 report the maximum. At smaller inventories, elapsed changes fall within observed run variability despite the lower SQL count. The supplementary corrected runs measured mean lookup thread CPU of 253 ms at 5,000 AWBs, 1,473 ms at 25,000 and 8,287 ms at 100,000, with RSS after the samples of 104, 224 and 647 MiB. These runs had different warmup and co-scheduling conditions from the quiet timing table. The application still delivers the full response. Pagination or narrowing the result contract would require a separate UI and workflow review. The 100,000-AWB response remains 31.4 MiB before compression, and remains a capacity concern.

## Complete recovery benchmark

The [recovery guide](01a-recovery-and-staging.md) distinguishes the portable download, existing deployment tar and complete quiesced disaster recovery. Its utility freezes no live service on its own and preserves the source. It snapshots SQLite with the backup API, includes private persistent files, verifies a manifest and creates a fresh restore target. It adds no purge, archive database, upload, download permission or automatic cutover.

The synthetic run captured three databases and 12 files. It compressed 116,906,415 bytes to 14,884,946 bytes (111.5 to 14.2 MiB). Capture took 7.41 seconds, verified restore took 3.37 seconds and the fresh application reached the health endpoint in 2.17 seconds. Startup plus application verification and the worker replay took 8.97 seconds. These are lab timings on a shared host. The recovery rehearsal compared complete retained records for 15 logical tables before and after application startup, including 20,007 PIREPs, 10,002 Otto flights, 10,006 Otto audits, 25,004 shipments and 45,008 cargo movements, company ledger and wallet rows, and a retained maintenance movement. It also checked active human and Otto reservations, Interline custody records, an ACMI contract and aircraft commitment, a published SOC revision, an Investor Relations statement, private support screenshot, uploaded artwork and saved configuration. SQLite integrity passed and all three stores had zero declared foreign-key violations. Restart advanced the retained Otto commitment in three transitions. Replay moved zero.

The destination was an independent private directory on the same host. The owner requested synthetic work and has not supplied an approved off-host target. Separate-host transfer, a staged cutover, representative recovery times and staging sign-off remain outstanding.

## Integrated endurance

Each growth arm ran for 180 seconds with 25 clients and three recovery-aware worker cycles. The requests included Finance ledger, SOC network health, Otto history, cargo stock and campaigns as well as the original mix. SOC publication and an ACMI assignment were created through staff APIs during setup. During load the harness attempted three actual human booking, ACARS and PIREP cycles with three authenticated pilots. It fed synthetic Interline shipments through the PAC Bridge worker's mocked transport and exercised the stock, timetable, maintenance, campaign and Otto entry points. No external integrations were contacted. For repeatability the test advances the Otto clock to 120 simulated seconds after arrival halfway through the observation. The stock worker applies its normal eligibility check against the 30-minute generation period. No additional stock generation was due in this short run. The original short run and separate accelerated-stock run cover generation work. The deterministic 20-flight Otto regression also covers repeated due polls, finance, maintenance and cargo reconciliation.

| Growth, 180 seconds | Upstream | Original #244 | Corrected |
| --- | ---: | ---: | ---: |
| HTTP 200 / total GET requests | 1,313 / 1,437 | 861 / 973 | 1,106 / 1,213 |
| HTTP 500 | 11 | 27 | 7 |
| HTTP 409 / 429 / 503 | 12 / 78 / 23 | 14 / 51 / 20 | 10 / 78 / 12 |
| Requests/s | 7.52 | 5.26 | 6.58 |
| Request p50 / p95 / p99 (s) | 1.77 / 10.95 / 25.76 | 2.45 / 14.94 / 31.45 | 1.83 / 13.86 / 16.73 |
| CPU s / wall s | 184.1 / 191.1 | 180.1 / 185.0 | 181.5 / 184.3 |
| Peak sampled RSS MiB | 565.4 | 530.3 | 490.9 |
| Writer probes busy | 130 / 158 | 98 / 151 | 91 / 159 |
| Otto transitions committed / due flights remaining | 7 / 8 | 5 / 10 | 20 / 0 |
| Slowest Otto poll / largest scheduling delay (s) | 1.49 / 0.16 | 4.21 / 2.37 | 1.05 / 1.47 |
| Accepted human filings confirmed by completed client workflow | 2 / 3 | 2 / 3 | 1 / 3 |
| Interline receipt verified at end of sync | 1 / 3 | 2 / 3 | 2 / 3 |
| End logbook bytes | 574,074,880 | 574,062,592 | 582,066,176 |

HTTP 409 was the existing SOC or ACMI database-busy response. Every HTTP 429 was Finance's one-report admission slot. The remaining Finance 503s came from its report read boundary. Seven corrected HTTP 500s during the measured reads came from SQLite lock errors in the homepage, cargo campaigns, cargo stock, and Otto history. The human workflow attempts are tracked separately from the GETs. One corrected filing returned HTTP 500 after committing its PIREP, when a second transaction attempted booking cleanup. The result does not count it as a completed client workflow. Existing PIREP replay tests cover recovery of previously committed economics and effects. The endurance run does not establish complete client recovery or financial reconciliation for every attempted write. Confirmed successful human filings returned the same synthetic revenue ($2,186) and cost ($6,233) across the three builds. The corrected worker committed all 20 due transitions for ten Otto flights with zero persisted retry failures. It still saw four SQLite interruptions across the 12 polls. The maximum measured committed transition was 525 ms in that run. The 120-second due age comes from the same model-clock jump in all three arms. Table scheduling delays use the actual process clock.

A separate accelerated experiment forced stock generation every minute through the same fixture settings in all three arms. It generated 60 orders on the corrected growth fixture, and the second and third passes failed at the SQLite write boundary while contending with reporting and settlement. The corrected worker still polled 12 times with a maximum 240 ms scheduling delay, but saw seven database interruptions, committed no transitions and left ten eligible flights. This first forced-stock probe also exposed an authentication setup error in its synthetic human clients. The table above uses real pilot sign-in and verifies the mocked Interline receipt. Both experiments inform the capacity finding, and the invalid human actions in the first probe are excluded from business equivalence claims.

### Inventory during settlement

The paired probe starts the worker on the inventory connection's first SQL statement, uses distinct test database connections and records their overlap. These individual samples include the trace and competing writer time. Worker completion counts reflect what committed during the single attempted poll.

| Build / active AWBs | Inventory wall / read CPU (s) | Process RSS MiB after read | SQL reads | Overlap (s) | Committed transitions |
| --- | ---: | ---: | ---: | ---: | ---: |
| Corrected / 5,000 | 0.33 / 0.23 | 96.0 | 5 | 0.12 | 10 |
| Corrected / 25,000 | 2.05 / 2.00 | 193.1 | 5 | 0.58 | 0 |
| Original / 100,000 | 11.20 / 10.85 | 554.3 | 11,769 | 0.53 | 1 |
| Corrected / 100,000 | 15.62 / 7.88 | 555.1 | 5 | 0.54 | 0 |

At 25,000 and 100,000, the corrected read and writer overlapped, but the writer did not commit within its existing write window. The 100,000-AWB sample was also running alongside another pinned benchmark on the same host. This is evidence of contention, lower corrected read CPU, and a worse corrected wall time in that sample. It does not establish a concurrent improvement or equivalent settlement throughput under large reads. The candidate and original report identical inventory and quantity digests at 100,000 in this probe.

## Reproduction and final verification

Use a disposable workspace with all outbound partner integrations disabled. Point `--checkout` to the desired revision and use a fixed eligible CPU per run. The following examples use the corrected checkout's benchmark driver, with isolated temporary synthetic databases.

```sh
taskset -c 0 python tools/benchmark_pac_opt.py stress /private/pac-01a-stress.json \
    --checkout /path/to/comparison-checkout --seconds 40 --repeats 5 --focus --serialize --skip-recovery
taskset -c 0 python tools/benchmark_pac_opt.py growth /private/pac-01a-endurance.json \
    --checkout /path/to/comparison-checkout --seconds 180 --repeats 3 --focus --serialize --skip-recovery --endurance
taskset -c 0 python tools/benchmark_pac_opt.py stress /private/pac-01a-settlement-inventory.json \
    --checkout /path/to/comparison-checkout --settlement-inventory
python tools/benchmark_pac_recovery.py /private/pac-01a-recovery.json
```

Normal takes the same parameters as the short stress run. Growth uses a 120-second send window in the comparable three-way replay. Add `--force-stock` only to reproduce repeated forced generation in the 180-second endurance variant. All benchmark files are synthetic. Preserve one trace without instrumentation for latency, and capture query-count or cProfile traces separately.

Focused suites cover exact twenty-flight restart and replay, legacy and duplicate Interline custody, dynamic stock invalidation when another writer commits, concurrent watcher operation, report budgets, idle release safety, and recovery from corrupt or malformed archives. A separate synthetic upgrade and rollback boot preserved the original rows and hashes of PIREP, Otto, audit, shipment and movement tables. The candidate created both covering indexes and the previous app opened the same dataset with both indexes still present. SQLite integrity and declared foreign-key checks passed before, after and after rollback.

Review the final-head registered backend, Chromium, Linux and Windows results through the [draft PR checks](https://github.com/joemcf09/pac-acars/pull/244/checks). Keep the PR in draft. Residual single-CPU reporting errors, booking and settlement contention in endurance, and the unperformed owner staging and off-host recovery drill are merge blockers.
