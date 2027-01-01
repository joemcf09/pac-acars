# ULD-01B.2 Addendum 02 — SQLite contention and operational acceptance

[Draft PR #279](https://github.com/joemcf09/pac-acars/pull/279) · [Addendum 01 packing and workload evidence](packing-performance.md) · [PAC-PERF acceptance plan](../dc-07a/validation-plan.md)

## Revisions and fixtures

| Arm | Revision | Purpose |
| --- | --- | --- |
| A | `1a2590e` | Current upstream main at the start of verification |
| B | `f475046` | Corrected electronics before packing optimization |
| C | `2e054f9` | Optimized packing and Addendum 01 reporting |
| D | `ae39755` | Addendum 02 transaction and checkpoint changes |

The original dispatch workloads use a 640-AWB mixed pool from the frozen stored warehouse fixture. Human previews, Human bookings, Otto releases and ACARS use distinct request identities and aircraft contexts. The 20-user overload adds distributed inventory and terminal records to reach 100,000 active and 50,000 terminal AWBs. The paced workload targets 10,000 active AWBs and adds a separate 640-AWB lane for Otto automatic release. The fixture generates and files no network traffic. Each run uses a disposable SQLite database and the existing application HTTP routes. Otto runs in its own process with the existing bounded queue workers and limits.

Legacy unified stocking reproduced the Addendum 01 benchmark path. The optional dedicated-worker probes exercise the existing supervisor-compatible cargo worker separately. Planned admission is an explicit isolated fixture setting for the latter probes. These runs use a shared development environment with CPU affinity for comparisons and a four-core quota. Results are isolated workload observations. Representative PAC host measurements remain a separate acceptance gate.

`--transaction-profile` records SQLite phase timings, the process and thread, a synthetic operation identifier, SQL statement counts and sanitized code locations. For `BEGIN IMMEDIATE`, acquisition and the hold through commit or rollback are recorded separately. SQLite begins some writes implicitly inside the first statement. The trace reports that statement's measured time and leaves exact acquisition and hold blank. SQL wall time includes waits and execution. Time spent between timed SQL calls includes application work, scheduler delays and uninstrumented cursor iteration. Per-thread CPU helps distinguish those cases. The event and transaction buffers are bounded. Every timed event omits SQL text, parameters, URLs and row contents.

## Stocking writer

Addendum 01 observed a 78.18 s writer hold on optimized packing and 62.08 s on upstream under a synchronized 20-user burst. That run recorded failures on both revisions. Each legacy stock transaction performs rollover, warehouse inventory aggregation, payload estimation, admission, AWB creation and progress recording. When the stock view changes before writer acquisition, legacy revalidation can also repeat the lane reputation read inside the writer. The planned path retains its own scoped revalidation and durable batch recovery.

The isolated 100,000-active / 50,000-terminal fixture pinned to the same CPU mask ran three windows per arm. Every arm created 27, 16 and 46 AWBs in the respective windows. The candidate reduced median writer hold by 28.9% and median in-writer fleet history SQL time by 95.0% versus the optimized reference.

| Arm | Writer holds (s) | Writer-thread CPU (s) | Fleet history SQL per window (ms) |
| --- | --- | --- | --- |
| A | 2.819, 1.977, 2.144 | 2.816, 1.973, 2.135 | 585, 528, 512 |
| B | 2.135, 1.976, 2.098 | 2.129, 1.973, 2.094 | 548, 535, 530 |
| C | 2.233, 2.162, 2.155 | 2.229, 2.159, 2.148 | 492, 610, 555 |
| D | 1.537, 1.485, 1.599 | 1.534, 1.484, 1.596 | 21, 28, 30 |

On the first optimized-reference window, fleet history took 492 ms of SQL wall time. Rollover took 380 ms, outbound queue totals took 279 ms, and warehouse inventory took 146 ms. SQL wall time totaled 1,324 ms. The writer held for 2,233 ms and used 2,229 ms of thread CPU. The candidate's first window spent 825 ms in timed SQL. Rollover and the queue totals remained the largest costs. Its hold was 1,537 ms and thread CPU was 1,534 ms. The traces capture acquisition and commit separately. [Quiet trace and cProfile evidence](evidence/sqlite-contention/stock.json.gz)

Fleet payload estimates used to filter flight history through indexes designed for the logbook feed and individual pilots. The new partial index seeks the newest fleet history by aircraft and filing time. The query still limits the candidate records to 60 before extracting recorder JSON and retains the 25-valid-report ceiling. The 61st timestamp detects a tie crossing the cutoff. Tied or absent dates use the original lookup and row order. The pilot-specific lookup stays on its existing query. Stocking continues to use the same transaction, cargo policy, demand rules and payload limits. The index is additive and the previous version can open the database after upgrade.

The read plan on a separate 50,000-report fixture changed from scanning the live logbook feed and sorting its matching rows to seeking recent history by aircraft. Fifteen fresh repeated lookups used median thread CPU of 15.61 → 3.17 ms for the populated type and 5.81 → 2.18 ms for a type with no history. Both returned the same estimates. The new index used 2,244,608 bytes on this fixture. [Query plans and raw samples](evidence/sqlite-contention/query-plans.json.gz)

Under existing planned admission, a quiet matched stock-only comparison of C and D produced the same 1,078 market rows, 50,745,829 lb of targets, 50,615,097 lb of allowances, and 4,563 generated AWBs weighing 26,902,042 lb. The market accounting digest matched across both arms. Each arm closed the same 31, six and six batches with zero pending at the end. Maximum writer hold was 89.15 → 70.28 ms. The separate five-Human screen compared the upstream settings path with the candidate. An upstream window exhausted relevant-input revalidation while bookings changed. All candidate windows completed. The controlled recovery tests cover changed inputs, unrelated writes, strategic allowances and interrupted batches. [Dedicated-worker and planned-admission samples](evidence/sqlite-contention/topologies.json.gz)

The first matched 20-user arm reproduced long writer holds on upstream. Its longest hold was 45.92 s. The owner thread used 2.49 s of CPU, timed SQL took 5.42 s of wall time and 1.70 s of thread CPU, and commit took 6.17 ms. The 40.50 s between timed SQL calls includes the time an application thread spends waiting to run while still owning the writer. This reproduces the failure class independently of electronics consolidation. The historical 78.18 s interval had aggregate timings only. The new trace explains the recurring pattern without inferring the exact timing of that earlier stock cycle.

The corrected unoptimized arm reached 24.21 s in a stock writer, including 3.28 s in timed SQL, 2.38 s of stock-thread CPU and 19.24 ms for commit. Three checkpoint writes and three Human booking acquisitions timed out in that arm. Its final inventory still held all 640 frozen lane AWBs and had zero duplicates. One queued release remained pending at the benchmark observation limit.

| 20-user arm | Longest stock hold (s) | Stock-thread CPU for that hold (s) | Timed SQL wall (s) | Commit (ms) | Checkpoint HTTP failures | Human write failures | Otto releases |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| A | 45.92 | 2.49 | 5.42 | 6.17 | 2 | 1 | 2 completed, 1 pending at cutoff |
| B | 24.21 | 2.38 | 3.28 | 19.24 | 3 | 3 | 2 completed, 1 pending at cutoff |
| C | 18.44 | 2.52 | 4.56 | 12.87 | 2 | 2 | 3 completed |
| D | 13.33 | 1.82 | 2.68 | 8.38 | 3 | 3 | 3 completed |

The candidate reduced the peak writer hold by 27.7% versus the optimized reference. Each arm completed 27, 16 and 46 new AWBs across the three windows. Each retained all 640 on-lane fixture AWBs with zero duplicates across 150,094 final inventory rows. In arm D, stock acquired the writer at 37.741 s on the trace clock for the second burst. An ACARS save started its write about 59 ms later and timed out after 5.06 s. A Human booking timed out after 5.16 s. Stock released the writer at about 51.075 s. The revised checkpoint response returned a retryable `503`. All three Otto reviews reserved their freight. One needed a worker retry and another recovered three busy queue admission responses. The writer and service errors keep legacy peak-load acceptance open. [Raw matched stress traces](evidence/sqlite-contention/stress.json.gz)

In a separate single-window candidate repeat, the stock writer held for 5.83 s and two HTTP writes returned busy. The aggregate-only repeat, with detailed tracing disabled, held the stock writer for 8.65 s and recorded a further busy response. Both completed stock and reserved the reviewed Otto freight. This confirms that detailed tracing is unnecessary to reproduce the fault. In the first dedicated-worker repeat at 20 users, the Human booking writer held for 0.98 s and overlapped the entire stock worker's 0.51 s acquisition attempt. Human and ACARS requests succeeded. Stock deferred to its next poll. The follow-up observes that 15-second poll using the existing dedicated worker.

The matched dedicated repeats finished the stock window and reserved the reviewed AWB in both arms. Peak stock hold was 3.01 → 2.14 s, and both completed all Human and ACARS requests. Recoverable worker acquisition errors remained, and the single-window candidate booking and checkpoint tails were slower than its matched optimized reference. In a separate controlled acquisition fault, the stock worker returned busy after 502 ms. The next normal poll started 15.51 s after the first attempt and admitted two AWBs in a 269 ms writer hold. The dedicated topology addresses the long in-process hold on this fixture. Its operational latency and error gates need representative-host acceptance. [Peak workload and dedicated recovery controls](evidence/sqlite-contention/stress.json.gz)

The matched WAL profiles used SQLite 3.53.1 with 4,096-byte pages, `synchronous=FULL`, 1,000-frame autocheckpointing and the application's normal per-connection settings. Application connections default to a 5,000 ms busy timeout. Legacy stock sets 500 ms and the Otto worker sets 150 ms. In the upstream second burst, stock acquired the writer 33.7 ms after requesting it. The ACARS `INSERT` started 302.2 ms into the 6.49 s hold, waited 5.05 s and returned busy with the writer still active. WAL allows simultaneous readers and a writer. Those transactions still share one writer slot. The timing separates observed commit overhead from WAL checkpoint internals, which SQLite's Python interface does not expose as separate callbacks.

A matched loopback HTTP control used the existing 12-thread Waitress configuration and kept a WAL reader open while an ACARS recorder advanced. Each arm served 541 requests, displayed 154 distinct live positions, returned zero busy responses, and read back the exact last checkpoint. The active candidate reader lasted 4.27 s. With it open, a passive checkpoint took 2.99 ms and wrote zero of 448 queued frames. A quiescent probe took 1.71 ms and wrote all 209 remaining frames. C recorded 2.26 ms with its reader active and 3.67 ms when quiescent. WAL reached 4.14 MB on D. This control measures reader effects and checkpoint cost independently of the 20-user writer holds. The passive probes ran on disposable databases. [Loopback ACARS and WAL samples](evidence/sqlite-contention/loopback-wal.json.gz)

## ACARS checkpoint recovery

The controlled HTTP probe used a second SQLite connection to hold the writer or, in DELETE mode, a reader that blocked commit. Its 75 ms busy timeout applies only to the disposable probe. The prior checkpoint survived all blocked attempts. The next save after rollback successfully persisted the newer record. The candidate returns `503`, `state=database_busy` and `Retry-After: 1` after contention unwinds the transaction. The optimized reference returned `500` in the same controls. A WAL reader let the writer commit in both arms. The ordinary client advances its checkpoint timer only after a successful save.

| Journal | Blocking transaction | Reference error phase and HTTP | Candidate error phase and HTTP | Next save |
| --- | --- | --- | --- | --- |
| DELETE | Another writer | Insert, 500 | Insert, 503 | 200 in both |
| DELETE | Active reader | Commit, 500 | Commit, 503 | 200 in both |
| WAL | Another writer | Insert, 500 | Insert, 503 | 200 in both |
| WAL | Active reader | 200 | 200 | 200 in both |

The dated checkpoint regression also holds a reader across commit. The failed write leaves both the checkpoint table and the dated movement marker unchanged. Retrying after releasing the reader persists both. The checkpoint save and progression remain atomic. A busy response still counts as an operational failure during acceptance runs. [Controlled acquisition, commit and recovery timelines](evidence/sqlite-contention/checkpoints.json.gz)

## Otto release exhaustion

In the upstream three-window paced WAL screen, all three automatically reviewed loads reached the existing queue and exhausted all six attempts. The 18 planner attempts spent 18.60–36.61 s in preparation. Each exceeded the existing 10 s freshness check before promotion. Total timed commit work was 1.86–2.34 ms per release across all six attempts. Each review chose 33 AWBs. The failed releases reserved zero and left no pending queue row. The failure is reproducible on upstream through ordinary automatic review and supervised release, and the preparation time distinguishes it from a writer-lock timeout or competing AWB claim.

The corrected unoptimized arm also exhausted all six attempts for all three releases. Its 18 preparations took 16.52–19.31 s each, using 16.18–18.37 s of thread CPU. The optimized reference released all three loads in the same screen. Its preparations took 1.02–1.28 s and it reserved all 33, 31 and 32 reviewed AWBs. One retry recovered. The prior optimized 90-minute run had a separate observed release failure after 115.27 s of cumulative planning across six attempts. That historical trace captured cumulative time. These newer runs record each preparation, authoritative reservation and retry separately.

The matched candidate screen released the same 96 reviewed AWBs across three releases with zero retries. Queue acknowledgment to completion took 1.55, 1.92 and 1.46 s. Candidate preparation took 1.06–1.52 s. Each of the four arms used the existing 10 s promotion limit, six-attempt ceiling and bounded release worker. [Matched paced WAL screen and worker timelines](evidence/sqlite-contention/paced-screen.json.gz)

## Packing and recovery verification

The frozen outputs captured before and after the changes were byte-for-byte identical, SHA-256 `4d68b29fde4a099f52c2b4d71ff53e2d0e7eda4ebf62a5461453dc7b44b1678b`. Hong Kong retains 34 accepted AWBs in 44 positions. Shanghai retains 33 in 44. Narita retains its original results. The comparison includes AWB membership, whole pieces, weight, chargeable weight, volume, ULD tare, deck assignments, rejected AWBs, NOTOC, financial estimates, and preliminary/final parity. The focused differential suite passes on all 13 aircraft. [Frozen functional archive](evidence/packing-addendum/corrected-functional.json.gz)

The fixed-hash-seed profiler also produced identical accepted AWB lists, rejection counts by reason, and calls to `pack`, `add`, `fork`, `_existing`, `_fits`, `_piece_limit`, `_open` and `problem` for all ten electronics-heavy and mixed pools. For 640 electronics-heavy candidates, both arms made 2,520 `pack`, 11,148 `_fits` and 60,279 `_piece_limit` calls, and selected the same 31 AWBs from the stored benchmark pool. [Fixed-seed packing profiles](evidence/sqlite-contention/packing-profiles.json.gz)

All ten candidate allocator wall-clock p95s meet the matched upstream 110% gate. Standard sizes use 12 samples and the 1,000-AWB stress cases use six. The electronics comparison uses the quieter fixed-hash-seed repeat. The first upstream electronics samples shared a core with other probes and are retained separately in the raw data. Mixed candidate and optimized-reference timings use the quieter repeat. The 640 electronics-heavy candidate p95 was 2.19 s against 21.79 s measured upstream. Its process CPU p95 was 1.04 s against upstream's 19.49 s. [Allocator samples, CPU, memory and packing counts](evidence/sqlite-contention/allocator.json.gz)

| Workload | Candidate AWBs | Upstream p95 (s) | Corrected unoptimized p95 (s) | Optimized reference p95 (s) | Candidate p95 (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Electronics-heavy | 50 | 0.83 | 0.79 | 0.39 | 0.31 |
| Electronics-heavy | 100 | 3.12 | 2.94 | 0.61 | 0.62 |
| Electronics-heavy | 250 | 8.08 | 7.08 | 0.61 | 0.51 |
| Electronics-heavy | 640 | 21.79 | 18.59 | 2.10 | 2.19 |
| Electronics-heavy | 1,000 | 31.49 | 26.71 | 1.34 | 1.48 |
| Mixed | 50 | 1.62 | 0.93 | 0.35 | 0.26 |
| Mixed | 100 | 3.61 | 2.61 | 0.57 | 0.47 |
| Mixed | 250 | 7.84 | 7.55 | 0.52 | 0.58 |
| Mixed | 640 | 19.61 | 20.17 | 1.16 | 0.97 |
| Mixed | 1,000 | 35.62 | 27.65 | 3.23 | 2.40 |

The recovery tests cover scoped stock revalidation after an unrelated write, process interruption during stock preparation and admission, durable batch recovery, competing reservations, rollback at Otto commit, worker recovery, intact ULD transfers and Interline custody. A process exit after the ACARS checkpoint SQL write leaves the previous checkpoint recoverable. A competing Human booking can claim freight while the Otto review is still uncommitted. The queue then rejects the stale business request and leaves the Human reservation intact. The focused Treasury settlement test reconciled to $0.00. A packaged server upgrade and rollback verified `/up`, existing reservation and flight state, retained original declarations, newly created freight and stored AWB data. All package tests used isolated data. [Treasury, custody and maintenance transaction traces](evidence/sqlite-contention/focused-recovery.json.gz)

## Concurrent request matrix

The short HTTP screens use 100 stored mixed candidates. One-pilot rows use the small inventory fixture. The five- and ten-pilot runs use the 10,000-active fixture. Each p95 is reported in milliseconds as upstream → candidate. The full samples include maximums, medians, request counts and writer timings. An empty cell indicates an operation outside that workload.

| Workload | Human users | Preview p95 | Automatic p95 | Booking p95 | Unbooking p95 | Longest writer hold |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Loadsheet previews | 1 | 354 → 323 | | | | |
| Manual and automatic selection | 1 | 246 → 259 | 7,638 → 2,499 | | | |
| Human plus stocking | 5 | 1,096 → 1,580 | 40,538 → 14,182 | | | 3,422 → 5,465 |
| Human plus queued Otto | 5 | 1,353 → 1,340 | 40,112 → 9,355 | 1,767 → 2,106 | 644 → 335 | 316 → 502 |
| Human, Otto and ACARS | 10 | 2,160 → 2,003 | 71,430 → 12,129 | 2,008 → 1,936 | 1,236 → 811 | 739 → 447 |
| Human, Otto, ACARS and stock | 10 | 2,206 → 1,876 | 53,827 → 13,388 | 3,941 → 4,790 | 804 → 1,001 | 4,220 → 4,088 |

| Workload | ACARS checkpoint p95 | Live ingestion p95 | Live retrieval p95 | Otto queue submission p95 |
| --- | ---: | ---: | ---: | ---: |
| Human, Otto and ACARS | 792 → 1,268 | 833 → 1,019 | 778 → 443 | 567 → 404 |
| Human, Otto, ACARS and stock | 3,904 → 3,587 | 4,785 → 4,449 | 869 → 841 | 1,779 → 1,894 |

In the ten-user run with stocking, three upstream and four candidate queue admissions encountered `SQLITE_BUSY` and succeeded on retry. One candidate worker acquisition also returned busy and recovered. All six reviewed releases reserved their freight. The five-user dedicated-legacy-stock comparison at 100,000 active plus 50,000 terminal AWBs reduced the maximum stock writer hold from 4.77 to 3.69 s versus arm C. All three candidate releases completed. A reference release exceeded the benchmark observation window and remained pending at teardown. The ten-user Human booking and unbooking p95s with stocking and the ACARS checkpoint p95 without stocking remain above the matched 10% margin in these short screens. [Concurrent HTTP samples](evidence/sqlite-contention/request-matrix.json.gz)

## Causation and scope

| Observation | Classification | Evidence |
| --- | --- | --- |
| Lengthy legacy stock writer and competing Human/ACARS writes | B, pre-existing upstream limitation, amplified by shared CPU scheduling (C) | Reproduced on all four arms. The worst new upstream writer held 45.92 s with 2.49 s of stock-thread CPU. The dedicated candidate held 2.14 s in its completed peak probe. |
| ACARS checkpoint lock failure surfaced as HTTP 500 | B, pre-existing response defect, corrected here | A separate writer and a rollback-journal reader reproduced 500 on C and 503 on D. Every blocked write preserved the previous checkpoint. |
| Automatic Otto release exhausts six retries | B, reproduced on upstream and the corrected unoptimized arm | Each A and B preparation exceeded the unchanged freshness limit. Both optimized arms completed every release in the short matched screen. The exact distinguishing cause of the historical optimized-arm failure requires a per-attempt trace (E). |
| Electronics allocator wall time in the first direct upstream arm | D, host scheduling artifact in the measurement | The 640-AWB p95 rose to 84.40 s while multiple short checks shared its assigned CPU. The quieter repeat measured 21.79 s. Both raw sets are retained. |
| Early termination of a rollback-journal benchmark window | D, benchmark control-flow artifact following real HTTP errors | Both recurring request streams stopped when their first errors raised assertions. The reference ran 60.23 minutes. The continuation probe measures the same failures and keeps issuing requests at the normal cadence. |
| Human and ACARS tails and recovered queue admission busy responses at peak | B and C, remaining operational limits | They appear in both upstream and candidate requests. The candidate short screens still miss several matched p95 margins. The 20-user candidate replay still produced six user-visible busy responses. |

The checkout changes reduce the measured SQL work and preserve the existing recovery and reservation policy. In the 13.33 s candidate peak, 10.65 s elapsed between timed SQL calls while the process held the writer. The existing dedicated topology is the focused follow-on for PAC-PERF. Validate it under the representative host's web-process and SQLite configuration, check the 8.56 s writer ceiling and Human/ACARS p95s, and observe normal stock polling during a recurring overload. That decision is separate from accepting the packing results.

For rollout review, the index is added by the existing database preparation step. Allow the packaged upgrade to create it on a backed-up staging copy and verify startup and retained AWBs. The previous package can reopen the upgraded database through the existing rollback path. Journal mode, synchronization, queue limits and stock configuration retain their established values.

## Sustained workloads

The first rollback-journal reference attempt produced service errors in two recurring request streams and stopped a window early. It ran for 3,613.99 seconds. Two stock transactions timed out at commit and one timed out acquiring the writer. All three attempted stock jobs returned without completing their window, and one Otto release exhausted its preparation retries without reserving freight. The fixture kept all 640 lane AWBs with zero duplicate AWBs. [Interrupted rollback-journal reference](evidence/sqlite-contention/sustained-interruption.json.gz)

The candidate completed 5,400.35 seconds on the original rollback-journal workload. All three stock attempts failed with write or read contention, and it recorded one checkpoint `503` and one Human booking `500`. All three Otto releases reserved their reviewed freight. The candidate attempted 240 checkpoints because failed streams stopped until the next window under the original harness. Both rollback-journal attempts retained all frozen lane AWBs and zero duplicates.

The original paced WAL pair completed 5,400.31 and 5,400.32 seconds. Both arms issued 360 live updates, 360 live reads and 360 checkpoint saves. Both completed the three stock windows with 2, 1 and 1 new AWBs, released all 96 reviewed Otto AWBs, and recorded zero busy responses or HTTP failures. The candidate's one-Human result had a 1.95 s maximum stock writer hold, four distinct ACARS positions and peak web memory of about 237 MiB. The load and position endpoints still need a comparison to current upstream across identical sustained conditions. [Original sustained workload samples](evidence/sqlite-contention/sustained-original.json.gz)

| Paced WAL metric | Optimized reference | Candidate |
| --- | ---: | ---: |
| Human preview p95 | 250.13 ms | 242.78 ms |
| Human automatic p95 | 1,935.71 ms | 1,843.10 ms |
| Human booking p95 | 3,128.84 ms | 1,478.91 ms |
| Human unbooking p95 | 413.08 ms | 437.18 ms |
| ACARS checkpoint p95 | 28.13 ms | 29.18 ms |
| ACARS live ingestion p95 | 31.20 ms | 31.36 ms |
| ACARS live retrieval p95 | 22.94 ms | 30.95 ms |
| Peak stock writer hold | 1.90 s | 1.95 s |
| Otto retries across three releases | 1 | 2 |

All four continuous runs completed three 30-minute windows. The fixture retained all 640 on-lane AWBs, zero duplicates, zero outstanding test bookings and zero unresolved queue rows in each arm. All four arms completed the same 2, 1 and 1 new AWBs. There were zero failed recurring Human or ACARS HTTP requests. [Full continuous workload samples](evidence/sqlite-contention/sustained-continuous.json.gz)

| Continuous arm | Elapsed | Stock work completed | Peak stock writer | Busy events | Otto reviewed → reserved | Checkpoints attempted |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| Upstream WAL | 90.42 min | 3/3 on first poll | 2.21 s | 0 | 99 → 0 | 357 |
| Candidate WAL | 90.01 min | 3/3 on first poll | 3.20 s | 1 | 96 → 96 | 360 |
| Optimized reference DELETE | 90.01 min | 3/3 after one poll retry each | 2.37 s | 6 | 96 → 96 | 360 |
| Candidate DELETE | 90.01 min | 3/3 after one poll retry each | 2.07 s | 7 | 96 → 96 | 360 |

The upstream WAL worker exhausted all six attempts in each window, averaging about 16.3–16.7 s of planning per attempt. Candidate WAL completed all three releases without a release retry. Its one busy event was a separate worker acquisition that recovered. In DELETE, both arms needed one scheduled maintenance retry for each stock window, starting 60.6–62.6 s after the first attempt. Three of the candidate's seven traced busy events belonged to the first stock attempts and four to background worker reads. Both DELETE arms recovered their three releases and ended with exact reservations. The first failed stock attempts remain in the measurements.

| Continuous endpoint p95 | WAL upstream (ms) | WAL candidate (ms) | DELETE optimized reference (ms) | DELETE candidate (ms) |
| --- | ---: | ---: | ---: | ---: |
| Human preview | 199.03 | 219.50 | 217.52 | 232.52 |
| Human automatic | 18,642.38 | 1,220.50 | 1,475.67 | 1,367.46 |
| Human booking | 4,312.53 | 3,321.30 | 4,890.85 | 4,872.29 |
| Human unbooking | 1,522.96 | 380.31 | 1,102.43 | 1,003.75 |
| ACARS checkpoint | 222.80 | 21.01 | 23.36 | 22.61 |
| ACARS live ingestion | 274.58 | 23.12 | 23.95 | 25.33 |
| ACARS live retrieval | 213.01 | 16.35 | 19.33 | 17.97 |
| Otto queue admission | 423.94 | 539.98 | 144.42 | 127.54 |

Candidate WAL preview p95 was 10.3% above matched upstream. Queue admission p95 was 27.37% above upstream from three samples, while the candidate delivered all releases and upstream exhausted its retries. Candidate final-window RSS was 216,148 KiB in WAL and 201,292 KiB in DELETE. Each candidate WAL run ended with a WAL file just over 4 MB. The read-only watcher sampled WAL file headers every five seconds from the middle of the runs. It observed no header reuse during that sampling span. This is an observation of file lifecycle and a lower bound on checkpoint activity. The loopback controls separately measured passive checkpoint durations. [Read-only WAL lifecycle observations](evidence/sqlite-contention/wal-lifecycle.json.gz)

## Acceptance decisions

| Gate | Recommendation | Basis |
| --- | --- | --- |
| Packing functional | Accept | Identical frozen loadsheets and all 13 aircraft differential tests. |
| Packing performance | Accept | All ten matched allocator cases meet the upstream p95 gate. |
| SQLite contention | Keep open | The 13.33 s candidate legacy peak exceeded 8.56 s. Recovered busy events also remain in both continuous journal modes. |
| Human operations | Keep open | Quiet previews and automatic allocation improved. Mixed preview and booking tails missed their margins in some fixtures, and peak booking requests returned busy. |
| ACARS operations | Keep open | Checkpoints recover truthfully and all continuous pulse requests completed. Peak checkpoint failures and short mixed p95 misses remain. |
| Otto operations | Accept routine results and keep peak acceptance open | Candidate completed all releases in the matched burst and sustained runs. Peak queue admission encountered busy responses and the sustained WAL queue admission p95 missed the matched margin. |
| Sustained stocking | Accept development-fixture recovery and keep representative acceptance open | All four continuation arms completed three windows. DELETE relied on the established retries. |
| Technical merge readiness | Hold for an owner decision | The fixes are narrowly scoped and the retained behavior is verified. Legacy peak-load failures still impair Human and ACARS operations. |
| Production deployment readiness | Hold | Operational acceptance on a representative PAC host remains outstanding. |

Hosted verification of the submitted revision is reported in [PR #279's checks](https://github.com/joemcf09/pac-acars/pull/279/checks). An interim Chromium job failed the existing action and update timing limits. The same revision passed the focused local Chromium test. The GitHub integration declined a rerun of the interim job, so the final evidence revision runs through the normal PR workflow.

## Reproduction

Use the same frozen input on each checkout. This runs the original separate-Otto-worker 20-user stress configuration with the transaction tracer. The sustained paced run uses `--active 10000 --humans 1 --repeats 1 --seconds-per-window 1800 --pace-seconds 15 --queue-automatic` and omits `--terminal-awbs`. `--journal delete` selects the rollback-journal comparison. A stock-only attribution run uses `--scenario stock-only --profile-stock` with the large inventory fixture. Keep the optional stock worker and planned admission flags off when repeating the original workload.

For the continuous follow-up, add `--continue-http-errors --stock-recovery-seconds 180` in both arms. Each recurring request remains visible after a failure. Stock retries use the existing 60-second legacy maintenance interval. The dedicated-worker control uses `--stock-worker-process` and the existing 15-second interval instead.

```sh
python tools/benchmark_electronics_uld.py --checkout /path/to/checkout --mix mixed \
  --warehouse-fixture docs/uld-01b2/evidence/packing-addendum/warehouse.json.gz \
  --scenario stock --mixed-only --journal wal --active 100000 --terminal-awbs 50000 \
  --sizes 640 --windows 3 --humans 20 --repeats 3 --otto-worker-process \
  --transaction-profile --output /path/to/new/stress.json
```

## Proposed PAC Roadmap update

The authenticated GitHub project listing did not expose the private PAC Roadmap. The proposed entry follows.

Addendum 02 preserves corrected ULD-01B.2 packing and reduces flight-history SQL during stocking. ACARS checkpoint contention returns the established retryable response and preserves the last committed checkpoint. Record operational acceptance separately from packing and CI. Keep the PR in draft while material operational gates are open. An owner decision is required before merge or deployment.
