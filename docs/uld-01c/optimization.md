# ULD-01C.1 performance and acceptance

This addendum updates [draft PR #292](https://github.com/joemcf09/pac-acars/pull/292). The [original ULD-01C evidence](performance.md) retains the original failed gates. The owner's exception for PR #281 applies to that closeout.

## Revisions

| Arm | Revision |
| --- | --- |
| Upstream main | `a944e8c4941453eb2351a915d5d4b8899dfeb55e` |
| Original ULD-01C | `047f147f61aceb4623eaebc80fbda3c7e88863f8` |
| Optimized runtime | `43ef91f22ddd17a2d0acecea72d878fc5d36b260` |

Benchmarks use detached checkouts of these revisions. The subsequent acceptance files and queue regression test are verified by the hosted workflow on the PR head.

## Initial profile and failure reproduction

At 640 lane AWBs, the original implementation evaluated 640 temperature dispatch builds against 222 on upstream. It selected 31 AWBs against 29. The interline workload evaluated 571 builds in both arms, but original ULD-01C used 1,776 trial forks against 718 and recorded 482 gross-payload rejections against 3. It selected 30 AWBs against 31 on upstream. These are different packing policies applied to the same input.

| Rank | Measured work before changes | Upstream | Original ULD-01C |
| --- | --- | ---: | ---: |
| 1 | Interline position placement, including placement search | 0.178 s | 1.676 s |
| 2 | Temperature trial forks and copied prefix state | 0.361 s | 0.920 s |
| 3 | Interline trial forks and copied prefix state | 0.308 s | 0.701 s |
| 4 | Interline search through compatible positions, within placement | 0.075 s | 0.497 s |
| 5 | Interline generic deep copies across packing and manifest assembly | 0.389 s | 0.276 s |
| 6 | Temperature source normalization, including codes and handling evidence | 0.032 s | 0.304 s |
| 7 | Interline inventory and routing retrieval | 0.111 s | 0.115 s |

These are cumulative Python profiler measurements. Rows overlap where one function calls another. The full profiles include commodity and packaging evidence, temperature and security assessment, custody and restrictions, grouping, candidate evaluation, and manifest assembly. Isolated SQL counts were identical at three SELECTs for each temperature or special-handling allocation and 141 for each interline allocation. Manifest rebuilding and repeated speculative placement explain the extra isolated CPU.

The fresh 20-user, 640-AWB burst used the same settings, WAL mode, Otto worker topology and frozen fixture on the same pinned core. The stock writer peak was **30.74 s** on upstream and **38.20 s** on the original PR. It spent 5.39 and 7.39 s inside traced SQLite calls and 25.34 and 30.81 s outside those calls while holding the writer. Its own thread CPU was 2.47 and 2.65 s. The largest traced stock SQL calls were the queue-weight aggregation, rollover receipt lookup, and physical occupancy query. The new packing work overlaps a shared-writer problem already observed on upstream. The original PR exhausted six queue admission attempts in that burst. Upstream registered its dispatch on the same sample.

[Initial packing profiles](evidence/optimization/initial-profiles.json.gz) · [Initial overflow traces](evidence/optimization/initial-overflow.json.gz)

Tracing measures acquisition wait before `BEGIN IMMEDIATE` succeeds, writer hold from acquisition until transaction exit, and commit and rollback individually. Worker queue timings use acknowledgment and durable completion. Packing wall and CPU totals come from the isolated process. HTTP timings include handler-side waits on the in-process Flask request path.

## Changes

- Keep normalized source evidence for one allocation request. Each unit carries the cleared immutable handling-code set and a compatibility group derived from the current evidence, custody, unload point, profile and footprint. The current policy still requires a validated shared operating profile with matching requirements. Recorded prose only corroborates an already recorded code. A separate packing request and final release evaluate current evidence again.
- Keep deterministic trial prefixes. Forks share placements until a trial edits them, and copy the affected position and allocation on edit. Group indexes refer to positions by index. The fit path checks all eligible loads with the same priorities and can stop a search when it reaches a rank that later positions cannot beat.
- Use prospective gross weight and the nondecreasing tare of an incremental strategy to stop an alternative after it cannot rescue a known overweight layout. Sealed units take the full path. A skipped over-limit trial leaves the remaining-space precheck conservative for the next AWB.
- Replay Otto's observed dependencies on a read snapshot before acquiring the writer. A change after that readback triggers authoritative replay under the writer. Release retains its existing permissions, current-state checks and atomic reservations, manifests and audit writes.
- Fetch current booking shipment records in one indexed read. Transfer writes keep the original warehouse evidence and customer promise. The rollover query obtains the first receipt through its existing shipment/event index and primary key and applies the existing deadline, custody and withdrawal predicates.

SQLite's rollover plan uses one covering-index receipt probe per eligible inventory row. The upstream plan can repeat the same correlated receipt lookup within its deadline expression. The matched query control on 100,000 active and 50,000 terminal AWBs kept four statements and the same eligible set. Warm median CPU fell from **675 ms to 494 ms** over three independent repetitions. The paired stock-only runs admitted 27 and 16 AWBs per window on each revision. Across their four windows, peak writer holds ranged from 1.82 to 3.17 s on upstream and 1.97 to 2.85 s on the optimized runtime. Both ranges are below 8.56 s. The separately retained profiles show the stock thread's work. Their candidate run overlapped another process on its pinned core, so the writer-hold comparison uses the uncontended repeats.

[Query plans and rollover control](evidence/optimization/rollover-probe.json.gz) · [Stock-thread CPU profiles](evidence/optimization/stock-profile.json.gz) · [Stock-only repeats](evidence/optimization/stock-only.json.gz)

## Functional, custody and financial verification

All nine frozen route reports are identical between the original PR and the optimized runtime. Across the seven requested routes, upstream and the optimized runtime select the same AWB identities and piece counts. The fixtures agree between preliminary and final loadsheets and pass aircraft and position checks.

| Route | Aircraft | AWBs | Upstream → optimized positions | Upstream → optimized tare |
| --- | --- | ---: | ---: | ---: |
| RCTP–PANC | B747-400F | 5 | 5 → 4 | 1,314 → 1,049 lb |
| VHHH–PANC | B747-8F | 5 | 5 → 4 | 1,325 → 1,060 lb |
| ZSPD–PANC | B747-8F | 5 | 5 → 4 | 1,325 → 1,060 lb |
| RJAA–PANC | B777F | 4 | 3 → 2 | 795 → 530 lb |
| LIMC–KJFK | B777F | 5 | 5 → 3 | 1,325 → 1,198 lb |
| PHNL–KLAX | B777F | 6 | 6 → 4 | 1,590 → 1,060 lb |
| PANC–KORD | B747-400F | 5 | 5 → 4 | 1,314 → 1,049 lb |

Targeted tests cover all 13 modeled aircraft, invalid and conflicting handling evidence, preserved DG and intact ULD custody, competing reservations, real worker interruption and restart, and concurrent changes after planning and after readback. The queue test allows an unrelated commit and retries after a later relevant AWB write. The planned-stock test confirms an unrelated write preserves a valid stocking plan.

The matched planned-stock run completed with identical ledgers for **1,078 markets**, 50,711,375 lb target, 50,469,430 lb allowance, and 4,524 generated AWBs weighing 26,689,542 lb. No batches remained pending. The controlled Human and Otto lifecycle fixture reconciled the Treasury bridge at **$0.00** and confirmed that a technical stop preserves the loaded ULDs and recognizes the freight exactly once on final delivery.

[Frozen route results](evidence/optimization/route-differential.json.gz) · [Planned-stock ledgers and worker traces](evidence/optimization/planned-stock.json.gz) · [Treasury and settlement](evidence/optimization/treasury.json)

The actual server packager built and tested a ZIP on the pinned optimized runtime and again on the packaged source `ea00157740ad06118bffa374a8d6f607120f11f0`. Both passed all **19 isolated release checks**, including upgrade, data and feature retention, application restart, automatic rollback after a failed boot, and guarded manual rollback. Otto crash and restart recovery also ran against the real queue path in the regression tests. The tested final package SHA-256 is `9f6881a2e2a3ca69f55b51bca84cc119a2a5667adcdf0e751ad47eb4f8d33e0b`. The server packager excludes documentation and review evidence.

[Targeted regression results](evidence/optimization/targeted-regressions.txt) · [Server package lifecycle log](evidence/optimization/package-final.txt)

## Measurement protocol

The isolated packing matrix uses 40, 160, 320 and 640 AWBs for each of five mixes on the same aircraft and the same pinned core. Three independent process starts per mix, size and revision each produce one first measurement and 12 warm samples per phase. The automatic phase runs first. Preview, incremental preview, repacking and final loadsheet measurements report their own first and warm samples. The p95 and p99 use nearest rank. The separate instrumented runs count compatibility, placement, trial and SQL calls without adding profiler overhead to the latency matrix. Throughput is accepted freight pounds per second at median automatic allocation latency. The raw samples also preserve the AWB order, piece count, freight, tare and occupied positions.

The ordinary mix uses a general-freight fixture. The other four mixes reuse the original frozen AWB records, including their declared DG and unverified evidence. All arms receive the identical stored records, booking input and equipment. The matrix applies the **10% p95 margin** relative to the matching upstream cell.

The peak operational trials use one, five, ten and 20 Human users with 160 frozen lane AWBs, 100,000 ambient active AWBs and 50,000 terminal records in each disposable database. Each trial includes Human preview, automatic packing, booking and cancellation, ACARS live updates and checkpoint writes, queued Otto review and release, and stocking in WAL. Each user count has two independent repetitions on the same pinned core in opposite arm order. Additional paired 20-user Bridge trials use a synthetic peer and real intake and handoff paths to observe custody and idempotent recovery during overlapping load.

The sustained upstream and optimized runs use the same 160-AWB lane and ambient inventory, 20 Human users and a 45-second foreground cadence during each of three real 30-minute stock windows. The app and its supervised Otto worker are pinned to one dedicated core per arm. The stock acquisition, stock hold, queue acknowledgment, worker validation and commit timings are reported separately. The historic **8.56 s** writer-hold ceiling applies independently of the incremental comparison. The separate planned-stock control uses the existing planned worker in both arms.

## Packing results

Warm automatic allocation p95 in seconds. Each cell shows upstream, original PR and optimized PR in order. Bold cells exceed the upstream +10% margin.

| Mix | 40 AWBs | 160 AWBs | 320 AWBs | 640 AWBs |
| --- | ---: | ---: | ---: | ---: |
| Ordinary | **0.620 / 0.777 / 1.147** | 2.505 / 1.156 / 1.130 | 3.291 / 3.300 / 2.268 | 9.264 / 6.952 / 3.096 |
| Electronics | 0.430 / 0.661 / 0.461 | 1.163 / 0.939 / 0.705 | 1.711 / 2.625 / 0.696 | 4.684 / 2.864 / 1.852 |
| Temperature | **0.431 / 0.757 / 0.596** | 0.597 / 1.286 / 0.636 | **1.044 / 1.372 / 1.151** | 1.322 / 2.315 / 1.337 |
| Mixed handling | **0.407 / 0.491 / 0.682** | 1.415 / 1.125 / 0.761 | 1.247 / 1.077 / 0.867 | 1.705 / 2.878 / 1.870 |
| Native and interline | 0.385 / 0.338 / 0.278 | 0.808 / 1.645 / 0.420 | **0.897 / 1.647 / 1.143** | 1.376 / 3.244 / 1.145 |

All five 640-AWB warm automatic cells meet the margin. Five of 20 warm automatic cells and eight of 20 first automatic cells exceed it. Warm p95 also misses in 11 manual preview cells, 10 incremental preview cells, 16 repack cells and 12 final loadsheet cells. First-run p95 is descriptive at three independent starts. The report preserves the measured misses and short-phase variability.

A separate confirmation used another pinned core, three process starts per arm and 27 warm samples for each 40- and 640-AWB cell. The ordinary 40-AWB result moved from +84.9% in the primary run to −31.3% in the confirmation. The confirmation still exceeded the margin for mixed handling at 40 and 640 AWBs (+24.6% and +12.1%) and native/interline at 40 and 640 (+31.2% and +32.6%). The 640-AWB interline p95 in that run fell from 2.765 s on the original PR to 1.485 s optimized, with upstream at 1.120 s. Both sets remain separate in the record.

The optimized runtime exactly reproduces each original PR automatic load across the 20 fixture cells and all independent runs. At 640 candidates it processes 264,977 lb of temperature freight in 46 positions, up from upstream's 235,425 lb in 48. The interline case retains the original PR's 30 AWBs and 266,063 lb in 41 positions, against upstream's 31 AWBs and 266,295 lb in 48. The mixed-handling case carries 262,410 lb in 45 positions with 16,358 lb tare, against upstream's 262,060 lb in 48 positions with 12,592 lb tare. These differences originated in the ULD-01C handling policy. Within that policy the optimization changes zero selected AWBs, pieces, positions or tare in the matrix.

At 640 interline AWBs, the candidate reduces position writes in the profiler from 5,399 to 2,218 and forks from 1,776 to 812. Evidence assessments stay at 287 and SQL at 141 SELECTs. The optimized runtime handles about 352,000 lb/s at median wall time on that fixture, against 128,000 on the original and 408,000 upstream. On the 640-temperature fixture the same measure is 409,000 lb/s, against 160,000 original and 278,000 upstream. This separates the cost reduction from the freight accepted by the two packing policies.

![Packing p95 ratios by shipment mix and inventory size](evidence/optimization/packing-p95.png)

[Packing percentiles, CPU, memory and throughput](evidence/optimization/packing-metrics.csv) · [All packing samples](evidence/optimization/packing-samples.json.gz) · [Profiler work counts](evidence/optimization/packing-profile-counts.csv) · [CPU profiles](evidence/optimization/packing-profiles.json.gz) · [Frozen warehouse](evidence/optimization/matched-warehouse.json.gz)

[Confirmation metrics](evidence/optimization/packing-confirmation.csv) · [Confirmation samples](evidence/optimization/packing-confirmation.json.gz)

## Repeated peak operations

Each cell covers two independent bursts started at the same stock cutover. Triplets show upstream, original PR and optimized PR in order. The p95 uses all recorded request attempts, including retryable responses. Successful throughput and busy errors are counted separately.

| Human users | Stock writer peak (s) | Human automatic p95 (s) | Booking p95 (s) | ACARS checkpoint p95 (s) | ACARS live-position p95 (s) | SQLite busy events |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 5.17 / 5.84 / 6.16 | 3.13 / 4.02 / 3.32 | 5.14 / 5.65 / 5.71 | 5.24 / 5.19 / 5.26 | 0.35 / 0.28 / 0.37 | 2 / 4 / 5 |
| 5 | 11.23 / 10.93 / 11.00 | 9.28 / 10.20 / 9.09 | 6.69 / 6.28 / 6.43 | 6.07 / 5.42 / 5.64 | 1.01 / 0.52 / 0.30 | 9 / 9 / 9 |
| 10 | 16.06 / 20.90 / 27.67 | 14.99 / 23.62 / 26.18 | 7.51 / 7.94 / 8.53 | 5.74 / 7.44 / 7.02 | 0.64 / 1.03 / 1.32 | 8 / 17 / 21 |
| 20 | 35.27 / 38.99 / 34.78 | 33.58 / 44.23 / 33.54 | 9.60 / 7.19 / 7.15 | 8.54 / 5.51 / 6.11 | 1.45 / 1.23 / 1.08 | 21 / 20 / 19 |

At one user, the original released 25 automatically selected AWBs with 196 traced writer statements per run. The optimized runtime released 25 with 97 per run. Its authoritative write holds were 10.17 and 20.17 ms against 15.61 and 24.70 ms on the original. The raw trace separates these holds from queue acknowledgment, readback and worker completion.

All 24 bursts completed their scheduled stock window and admitted 27 AWBs per burst. At 20 users, all three arms exhausted Otto admission retries. The API gave an explicit retryable response before any queue item was accepted. At 10 users, the candidate successfully released one of two requests and observed 79 successful Human and ACARS operations versus 86 on upstream. The longer candidate stock writer held for 27.67 s with 4.27 s of stock-thread CPU and 16.29 s outside traced SQL. The optimized 20-user burst improves over the original PR. The 10-user pair and the one-user booking p95 still miss the incremental objective. Failed cancellations left a recoverable Human booking at some burst cutoffs. These are retained as observed failures.

[Peak request and transaction traces](evidence/optimization/concurrent.json.gz) · [Peak metrics and successful operation counts](evidence/optimization/concurrent-metrics.json)

![Peak Human and ACARS p95 ratios by concurrent user count](evidence/optimization/concurrent-p95.png)

In the additional 20-user Bridge trials, both arms recorded six intakes and six published handoffs. Repeated peer messages caused zero duplicate effects, and both arms ended with all fixture AWBs, zero duplicate AWBs, zero unresolved queue entries and zero outstanding Human test bookings. Intake p95 was 1.86 s upstream and 1.41 s optimized. Handoff p95 was 2.85 s upstream and 0.74 s optimized. These are six-sample measurements. Both arms admitted 178 stock AWBs over six short windows. Otto admission exhausted its retries in two upstream windows and five optimized windows, so the Bridge timing and custody passes coexist with an operational failure elsewhere in the same workload.

[Bridge overlap traces and custody](evidence/optimization/bridge.json.gz) · [Bridge overlap metrics](evidence/optimization/bridge-metrics.json)

## Three sustained 30-minute windows

| Measure | Matched upstream | Optimized runtime |
| --- | ---: | ---: |
| Timed workload | 5,402.83 s | 5,402.41 s |
| Peak legacy stock writer hold | 42.37 s | 46.32 s |
| Stock writer thread CPU at peak | 3.53 s | 4.82 s |
| Time in traced SQLite calls during peak hold | 7.77 s | 11.80 s |
| Time outside traced SQLite calls during peak hold | 34.60 s | 34.52 s |
| SQL statements in peak stock transaction | 255 | 255 |
| Acquisition wait for peak stock transaction | 0.41 ms | 0.18 ms |
| Peak commit call across traced processes | 223.05 ms | 199.87 ms |
| Stocking duration p95 | 47.56 s | 52.62 s |
| Human manual preview p95 | 1.987 s | 2.418 s |
| Human automatic allocation p95 | 25.837 s | 34.019 s |
| Human booking p95 | 8.497 s | 6.699 s |
| Human cancellation p95 | 1.555 s | 0.813 s |
| ACARS live update p95 | 0.500 s | 0.397 s |
| ACARS live-position retrieval p95 | 0.329 s | 0.444 s |
| ACARS checkpoint save p95 | 0.643 s | 0.511 s |
| Otto plan p95 | 27.313 s | 18.946 s |
| Otto admission request p95 | 2.023 s | 2.103 s |
| Otto acknowledgment to durable release in windows 2 and 3 | 5.28 s / 8.01 s | 23.73 s / 5.81 s |
| Otto worker commit in completed windows 2 and 3 | 32.24 ms / 29.59 ms | 25.56 ms / 23.42 ms |

Both arms stocked 27, 16 and 46 AWBs in order. Both exhausted six Otto queue admission attempts in the first window and returned an explicit HTTP 503. Both completed the next two releases with all 47 reviewed AWBs reserved, including one recoverable worker retry on the optimized runtime. Upstream returned two retryable Human booking failures and the optimized runtime returned one. Both processed 600 automatic allocations and 120 checkpoint saves. Successful manual previews fell from 2,321 to 2,299 in the paced runs.

Each arm retained all 160 frozen lane AWBs and ended with zero duplicate AWBs, zero duplicate movement keys, zero orphaned releases or reservations, zero unresolved queue items, and zero outstanding Human test bookings. Terminal read-only snapshots confirmed a nonempty checkpoint linked to its active booking. Both arms observed four distinct ACARS live positions and shut down the Otto worker cleanly.

The matched peak stock hold grew by **9.3%**. The optimized peak of **46.32 s** also exceeded the original PR's historical **36.37 s** and missed the **8.56 s** absolute objective. The historical original and this matched pair are separate runs. Human manual and automatic packing p95 and ACARS live-position p95 also exceeded the matched +10% objective. The much lower stock-only holds and the time spent outside SQL under co-load show the remaining shared-writer exposure. Peak stock SQL time also increased, led by queue-weight aggregation and warehouse occupancy. The scoped booking and Otto writer savings leave that legacy stock transaction as a separate shared contention problem.

![Peak stock writer hold in the sustained runs and historical original PR](evidence/optimization/writer-hold.png)

[Sustained request and transaction traces](evidence/optimization/sustained.json.gz) · [Sustained metrics](evidence/optimization/sustained-metrics.json) · [Terminal custody and checkpoint snapshots](evidence/optimization/sustained-terminal.json) · [Sustained run log](evidence/optimization/sustained-run.txt)

## Owner decision

| Acceptance area | Recommendation | Evidence |
| --- | --- | --- |
| Special-handling compatibility | GO | Independent handling, DG, equipment, custody and aircraft protections pass the targeted differentials. |
| Packing efficiency | GO | All optimized fixture loads match the original policy. Taipei preserves five AWBs with four positions and 265 lb of tare savings against upstream. |
| Packing performance | NO-GO | Primary and confirmation trials retain misses against the +10% p95 gate. |
| Cargo custody and integrity | CONDITIONAL GO | Controlled custody and sustained terminal reconciliation pass. Some peak trials leave a recoverable Human booking at cutoff after a failed cancellation. |
| Treasury reconciliation | GO | Controlled Human and Otto settlement, including the technical stop, reconciles at $0.00. |
| Incremental concurrency performance | NO-GO | Multiple peak and sustained p95 measurements fail. The 10-user and Bridge-overlap controls also record lower successful throughput on some paths. |
| Absolute production performance | NO-GO | The 46.32 s sustained writer hold exceeds 8.56 s. The matched upstream run also exceeds the ceiling. |
| Technical merge readiness | CONDITIONAL GO | The compatibility and release artifact checks support review. Apply the exact-head hosted result and mergeability recorded in the PR description, and require explicit owner disposition of failed gates before changing draft status. |
| Owner staging | NO-GO | The isolated upgrade and rollback checks pass. Shared operational gates remain open. |
| Production deployment | NO-GO | Absolute and incremental performance gates remain open. |

Keep PR #292 in draft for the owner's decision. PAC-PERF owns the repeatable Human, ACARS and Otto latency and recovery objectives. Database modernization owns the shared legacy write critical section, queue starvation, warehouse aggregation and capacity under co-load. Keep the ULD-specific packing misses visible in #292 and the inherited contention open in [issue #288](https://github.com/joemcf09/pac-acars/issues/288).

The [PR description](https://github.com/joemcf09/pac-acars/pull/292) records the exact final head, upstream mergeability and the hosted backend, Chromium, Linux ACARS and Windows ACARS results.

### Copy-ready PAC Roadmap entry

**ULD-01C.1 · Draft with performance acceptance open.** Optimized special-handling packing and reduced Otto's authoritative writer SQL while preserving frozen allocations, all 1,078 planned market records and $0.00 Treasury reconciliation. The compatibility, packing-efficiency and functional evidence support review. Packing and mixed-load latency retain failed gates, and the candidate held the sustained legacy stock writer for 46.32 s against an 8.56 s ceiling. Carry shared SQLite contention and scaling into PAC-PERF and database modernization under #288. Keep the ULD-specific performance decision on draft #292.
