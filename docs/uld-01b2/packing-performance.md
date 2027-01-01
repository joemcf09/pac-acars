# ULD-01B.2 packing performance

PR #279 uses `f475046b61f6b729b95af88132ab7a903eb5721f` as the functional reference. The operational comparator is upstream `1a2590eadb5a3e45a6a1f9f6dda140a8fbe36d97`. The performance and reservation checks use disposable SQLite databases with synthetic AWBs. The load data and finance records below are fixture outputs. The experiment used no production inventory and ran no economic or network flight replay.

## Why the allocator slowed down

The historical 640-candidate electronics probe increased from 3.14 to 16.27 seconds p95. Classification made more mixed and partial ULD placements possible. Each subsequent AWB trial then repeated the placement work for the entire accepted prefix, separately for each packing strategy it considered. The profile shows 640 candidate trials in both revisions, with roughly four strategy attempts per trial. Those counts explain little of the difference by themselves. The corrected build visited almost twice as many AWBs inside its strategy loops and performed millions of residual-capacity and whole-piece fit calculations on those same accepted groups.

The following `cProfile` comparison uses the same product, piece, and weight inputs with each checkout's original classification rules. Calls to nested functions are included in their parent timings. The profiles retain CPU, wall time, peak RSS, each Python function's self and cumulative times, and SQL operations.

| 640 electronics-heavy AWBs | Upstream | Corrected | Optimized |
| --- | ---: | ---: | ---: |
| Profiled wall / CPU, s | 5.57 / 5.56 | 31.65 / 31.61 | 1.93 / 1.75 |
| Python calls | 11,672,859 | 76,714,278 | 3,027,322 |
| Candidate manifest builds | 640 | 640 | 640 |
| Layout strategy attempts | 2,503 | 2,520 | 2,520 |
| AWB placement calls | 35,814 | 75,895 | 2,126 |
| Occupied-position searches | 83,324 | 186,604 | 2,480 |
| Whole-piece fit calculations in occupied positions | — | 5,639,583 | 60,279 |
| Empty-position envelope evaluations | 193,256 | 2,264,880 | 11,148 |
| Residual hold checks | 193,256 | 7,904,589 | 71,553 |
| Actual piece placements | 80,840 | 184,195 | 496 |
| Source handling restriction checks | 21,189 | 27,047 | 668 |
| Sharing group evaluations | — | 94,671 | 1,176 |
| Source preparations | 9,096 | 19,381 | 640 |
| Aircraft position snapshots | 640 | 640 | 1 |
| Empty manifest builds | 641 | 641 | 2 |
| Automatically accepted AWBs | 19 | 31 | 31 |
| Rejected trials | 621 | 609 | 609 |
| SQLite SELECTs / writes | 3 / 0 | 3 / 0 | 3 / 0 |

The corrected profile spent 28.55 s cumulatively in AWB placement. Its largest measured components include occupied-position searches (9.79 s), whole-piece fit work inside them (6.56 s), residual hold checks (3.62 s), and empty-position envelope checks (2.96 s). Source preparation (0.75 s), configuration resolution (0.22 s), candidate retrieval (0.048 s), and priority sorting contribute much less. Query and writer counts stayed flat. In the optimized profile, copying each strategy's working state is the largest remaining packing cost (0.66 s cumulatively). Shipment validation, paperwork, balance, and serialization still run for a successful trial. HTTP results measure those paths and booking and queue writes in context.

[Upstream profiler output](evidence/packing-addendum/profile-reference.json.gz) · [Corrected profiler output](evidence/packing-addendum/profile-oracle.json.gz) · [Optimized profiler output](evidence/packing-addendum/profile-optimized.json.gz)

A separate profile fed the exact same corrected rows to all three revisions. All three accepted the same 31 AWBs. Upstream spent 39.67 CPU seconds and made 76.64 million Python calls, corrected spent 40.70 CPU seconds and made 76.72 million calls, and optimized spent 1.91 CPU seconds and made 3.03 million calls. That comparison isolates the change in workload from the change in execution: the ordinary electronics rows expose the same repeated placement cost in upstream. Wall times in this particular profiled run were elevated by parallel development work. [Matched stored AWBs](evidence/packing-addendum/warehouse.json.gz) · [Matched upstream profile](evidence/packing-addendum/frozen-profile-reference.json.gz) · [Matched corrected profile](evidence/packing-addendum/frozen-profile-oracle.json.gz) · [Matched optimized profile](evidence/packing-addendum/frozen-profile-optimized.json.gz)

## Changes and correctness

1. Keep a separate accepted prefix for each layout strategy within one `automatic_cargo` call. Resume the same deterministic placement order and try the next AWB on a copy of that strategy's working state. Promote the trial only after the original packing and outer manifest checks pass. A failed candidate leaves the accepted state intact. A strategy considered later catches up by running the same original placement steps over the missing prefix.
2. Reuse the validated source and normalized groups of already selected AWBs, calibrated position and compartment limits, and the blank unified-cargo manifest template for that request. All source evidence remains on the detached records. A packed manifest gets its own mutable positions, DG entries, and limits before balance and other callers use it.
3. Keep a complete rebuild when incoming inventory carries an intact ULD grouping. A new member can change the initial intact placement. Technical-stop retained cargo, explicit manual review, final release, and reservation validation continue through their existing complete paths.

The implementation retains whole-piece fit arithmetic, all layout alternatives, and the same order of candidate and position decisions. It uses the existing per-group and cumulative compatibility calculations. The allocator never shares request state or caches warehouse availability between requests, and its write transaction and reservation boundaries follow the existing Human and Otto workflows.

## Functional reference

The compressed reference captures accepted and rejected identities, the reasons and exact positions, whole pieces, weight and chargeable weight, volume, tare, remaining compatible space, DG, NOTOC and quote records. The f475046 and optimized captures have the same uncompressed SHA-256, `4d68b29fde4a099f52c2b4d71ff53e2d0e7eda4ebf62a5461453dc7b44b1678b`. The archived quotes record zero recognized revenue on the fixture data and include the same commercial exceptions and quantities. The projected operating costs are identical in both revisions, including $226,005 for Hong Kong and $195,428 for Shanghai. These are planned fixture estimates with unresolved commercial entitlement. [Frozen release reference](evidence/packing-addendum/corrected-functional.json.gz)

| Fixture | Accepted manual / auto | Manual rejected | Pieces | Net / tare / gross, lb | Main + lower | m³ | Multi-AWB positions | DG entries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| PAC7001 VHHH–PANC | 34 / 34 | 48 | 248 | 246,313 / 11,660 / 257,973 | 34 + 10 | 593.53 | 19 | 2 |
| PAC7005 ZSPD–PANC | 33 / 32 | 49 | 244 | 236,547 / 11,660 / 248,207 | 34 + 10 | 569.99 | 19 | 2 |
| PAC7004 RJAA–PANC A | 40 / 40 | 2 | 86 | 103,470 / 9,805 / 113,275 | 27 + 10 | 399.38 | 4 | 10 |
| PAC7004 RJAA–PANC B | 41 / 41 | 1 | 92 | 107,120 / 9,010 / 116,130 | 27 + 7 | 405.18 | 12 | 7 |
| PAC7004 RJAA–PANC C | 41 / 41 | 1 | 91 | 107,120 / 8,215 / 115,335 | 27 + 4 | 405.18 | 19 | 2 |
| PAC7004 RJAA–PANC D | 41 / 41 | 1 | 91 | 107,120 / 8,215 / 115,335 | 27 + 4 | 405.18 | 19 | 2 |

The manual figures are the original incremental station fixtures. The automatic figures come from the same station stock with the commercial allocator's normal ordering. Preliminary and final manifests agree in each case. The focused 640-shipment performance fixture is a separate, larger pool.

The differential suite compares each successful trial's full manifest and each failed trial's exact error against a complete rebuild. It runs two seeds for each of B732F, B733F, B738F, B722F, B752F, B763F, B77F, B742F, B744F, B748F, A306F, A332F and MD11F. Each seed covers an empty selection, manual preselection and deselection, automatic fill, a forced late validation failure and interruption followed by a clean retry. The ordinary fleet, mature interline, through-cargo and protected stock tests remain in the broader suite. The 26 seeded cases and the complete frozen-reference assertion passed. [Differential tests](../../tests/test_uld_01b2_trials.py) · [Per-case evidence](evidence/packing-addendum/fleet-verification.json)

## Running the evidence

Use one clean checkout for each arm. The profiling and benchmark tools point `PAC_DATA_DIR` at a new temporary directory before importing the application. Use `--warehouse-fixture` to load the exact corrected stored AWBs in all arms. The original per-checkout classification scenario remains available to reproduce the historical report. The direct and in-process HTTP probes preserve per-request raw samples, including the first request against each prepared fixture and repeated requests in the same process. A first request can still use warmed shared application data. Neither mode purges OS caches.

```sh
python tools/verify_uld_trials.py --checkout /path/to/checkout
python tools/verify_uld_trials.py --checkout /path/to/checkout --profile electronics --count 640
python tools/benchmark_electronics_uld.py --checkout /path/to/checkout --mix electronics \
  --warehouse-fixture docs/uld-01b2/evidence/packing-addendum/warehouse.json.gz \
  --sizes 50 100 250 640 1000 --repeats 12 --stress-repeats 6 \
  --release-probes-only --output /tmp/packing-direct.json
python tools/benchmark_electronics_uld.py --checkout /path/to/checkout --mix electronics \
  --sizes 50 100 250 640 1000 --repeats 12 --stress-repeats 6 \
  --http-matrix --single-only --output /tmp/packing-http.json
python tools/benchmark_electronics_uld.py --checkout /path/to/checkout --mix mixed \
  --sizes 640 --mixed-only --scenario stock --active 10000 --humans 5 \
  --windows 3 --repeats 8 --output /tmp/packing-stock.json
```

For a three-window sustained run, add `--windows 3 --seconds-per-window 1800 --pace-seconds 15`. The test advances the isolated application clock by one 30-minute stocking tick per window while the load runs at wall-clock pace. For the short contention matrix, keep the default accelerated duration and vary `--humans` and `--active`. The 10,000 and 100,000 settings add unrelated PAC-PERF stock at KCVG so the VHHH candidate pool remains fixed.

The HTTP fixture uses distinct booking and queued-release contexts. It exercises the real queued admission and existing bounded release worker. The queue measurements retain time from acknowledgment to completion, retry count, planning time and commit time. The SQLite trace captures writer acquisition and transaction time independently. ACARS checkpoint data comes from a local synthetic climb segment, and the live endpoint and position reader are verified against those coordinates. The Human booking test includes final validation. The subsequent deletion measures the ordinary unbooking path.

## Matched automatic allocation

These isolated request probes compare the same corrected stored AWBs in each arm. The upstream arm imports the frozen warehouse file. The native oracle and optimized fixture generators produce that same file byte-for-byte. The table shows wall p95 / CPU p95 in seconds, using 20 rounds for the first three sizes, 12 at 640 and six at 1,000. Host contention inflated some wall times, especially during the upstream and oracle runs. The CPU measurements and the separate fresh-process probes provide a comparison independent of the wait for CPU.

| Electronics-heavy candidates | Upstream | Corrected | Optimized |
| --- | ---: | ---: | ---: |
| 50 | 2.03 / 0.69 | 0.72 / 0.58 | 0.41 / 0.28 |
| 100 | 7.09 / 2.50 | 4.86 / 1.99 | 0.68 / 0.52 |
| 250 | 17.93 / 6.50 | 18.93 / 7.66 | 1.19 / 0.64 |
| 640 | 56.51 / 20.87 | 65.33 / 21.93 | 1.39 / 0.89 |
| 1,000 stress | 74.17 / 27.31 | 80.87 / 34.07 | 3.14 / 1.39 |

The historical 3.14 s upstream figure used the upstream generation policy. The same-input comparison above exercises what happens to upstream when it packs the corrected, more widely shareable stock. Separate native-classification samples retain the historical comparison, including conditions where small upstream populations are inexpensive to pack and host variance affects the p95. [Raw request and profile samples](evidence/packing-addendum/measurements.json.gz)

## Cold and warm allocation

Each arm started a fresh process and disposable database for one 640-candidate fixture. The first allocation measures the prepared application's first request. The second repeats it in the same process. Both runs used identical stored AWBs. The table reports CPU seconds for first → repeated request. Raw measurements also preserve wall times. These short probes isolate warm-up effects. The repeated matrix supplies p95.

| 640 candidates | Upstream CPU, s | Corrected CPU, s | Optimized CPU, s |
| --- | ---: | ---: | ---: |
| Electronics-heavy | 17.29 → 16.46 | 16.91 → 17.43 | 1.14 → 0.93 |
| Mixed | 17.13 → 16.60 | 17.31 → 17.87 | 1.31 → 1.09 |

## HTTP profile

The isolated HTTP profile uses the same 250 stored electronics candidates in all arms. The table shows total request-thread CPU over the two profiled iterations. The incremental selection phase contains three requests per iteration. These runs identify where work is spent. The repeated raw request samples supply latency distributions.

| HTTP phase | Upstream CPU | Corrected CPU | Optimized CPU |
| --- | ---: | ---: | ---: |
| Initial Human loadsheet | 295 ms | 228 ms | 219 ms |
| Human incremental selection, six requests | 503 ms | 603 ms | 523 ms |
| Human deselection | 152 ms | 164 ms | 182 ms |
| Human automatic allocation | 27.62 s | 29.69 s | 2.44 s |
| Human fill to capacity | 24.17 s | 27.31 s | 2.01 s |
| Otto manual loadsheet | 42 ms | 46 ms | 51 ms |
| Otto automatic loadsheet | 28.72 s | 29.54 s | 2.21 s |
| Human booking with final validation | 158 ms | 169 ms | 180 ms |

The profiles show `build_up` dominating automatic paths. Manual requests also retrieve and validate every available AWB for the selection view, prepare handling details, and serialize the response. The incremental manual profile called `build_up` six times in every arm and validated the same 1,626 source records. Further work on Human tails should focus on measured option projection and contention. The controlled profiles do not indicate a need to change manual cargo placement. The repeat counters record calls without retaining mock arguments and whole trial manifests.

## Initial operational observations

Concurrent timings depend on the SQLite journal, worker placement, stock activity, and other users of the development host. The tests below use Flask request dispatch, independent sessions, and the existing SQLite worker code. Hosted browser jobs exercise the UI separately. The first development passes were useful for identifying which limits needed a controlled repeat.

| Isolated probe | Human preview p95, upstream → optimized | Human automatic p95 | ACARS ingestion p95 | Live position p95 | ACARS checkpoint p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Human loadsheets only | 672 → 586 ms | — | — | — | — |
| Human manual and automatic | 376 → 482 ms | 9.92 → 3.50 s | — | — | — |
| Human while Otto allocates automatically | 868 → 665 ms | 22.13 → 4.62 s | — | — | — |
| Human and queued Otto | 488 → 715 ms | 5.82 → 2.72 s | — | — | — |
| Human, queued Otto and ACARS | 850 → 803 ms | 6.68 → 3.42 s | 175 → 139 ms | 97 → 131 ms | 204 → 321 ms |
| Human, queued Otto, ACARS and 640-candidate mixed stock | 1,133 → 882 ms | 31.22 → 4.52 s | 188 → 305 ms | 274 → 195 ms | 1,494 → 500 ms |

These first passes include heartbeat traffic and checkpoint data. The later workload adds coordinates and asserts four distinct ACARS positions appear in the live response. They also distinguish queue acknowledgment, validation and completion; a fast acknowledgment can still precede a retry. In an isolated test with 250 available AWBs on two separate routes, the optimized arm reserved all 33 and 32 automatically selected Otto AWBs and returned all four ACARS positions. It recorded zero SQLite lock errors, zero duplicate AWBs and no unresolved queue item. The upstream arm encountered lock errors and neither queue item committed. An additional optimized smoke run with a real Otto worker process recorded two lock-related HTTP failures in rollback-journal mode, even though both Otto reservations reconciled. The operational gate requires matched confirmation across journal modes and acceptable ACARS and Human tails.

The production service uses an Otto worker subprocess. In the subprocess probe, the benchmark starts the existing `otto_worker.serve` loop with its configured semaphores and maintenance lock, points it at the disposable database and shares an isolated clock. The supported withdrawal, stale-plan, retry and reservation paths use normal services. SQLite timings from the subprocess are included separately from the web process. `--journal wal` selects the published staging fixture mode. `--journal delete` tests rollback-journal behavior. These switches apply to the disposable database only. The 100,000-active test also accepts 50,000 terminal synthetic records with `--terminal-awbs` to match the existing PAC-PERF fixture shape. [Published PAC-PERF acceptance plan](../dc-07a/validation-plan.md)

The first matched subprocess runs used 100 corrected candidates per station, three windows and ten recurring iterations per window. In WAL, both arms completed every queued reservation with four live positions observed and zero service-impacting SQLite lock failures. Human automatic p95 fell from 8.75 s to 4.16 s. Queue completion p95 fell from 19.18 s to 6.11 s. Human preview rose from 488 to 621 ms and ACARS checkpoint rose from 229 to 326 ms. In rollback-journal mode, the measured upstream run logged four lock events and one HTTP failure, and the optimized repeat completed without a lock. At five concurrent Human users with stock intake and WAL, both arms returned a retryable 503 for the first queued admission in each window. The measured maximum writer holdings were 3.11 s upstream and 3.58 s optimized. The retry uses the same reviewed release and idempotency key, and the probe records each 503 separately from eventual acknowledgment. The earlier optimized smoke run recorded two lock-related HTTP failures in that same journal mode. These results leave a tail-latency and contention gate open despite the compute improvement.

The 20-Human stress run used WAL, 100,000 active and 50,000 terminal synthetic AWBs, and a separate Otto worker. In the optimized arm, stock completed all three windows and created 27, 16 and 46 AWBs. The maximum stock writer hold was 78.18 s, above the 8.56 s fixture limit. Three Human booking attempts returned database-busy and three ACARS checkpoint requests failed with locked-database responses. Two queue requests were still pending at the observation cutoff and the third reserved its reviewed AWB. The inventory retained all 640 original lane AWBs and contained zero duplicate AWBs. The CPU profile isolates the improvement in packing. The long writer interval and worker admission retries show a separate operational bottleneck under this fixture.

## Deployment and Roadmap

The isolated versioned release check started f475046, upgraded to the optimized application, and rolled back to f475046. All three builds returned HTTP 200 at `/up`. The shared reservation, flight state, uploaded file, and sentinel survived, and the historical and newly generated AWBs retained their serialized declarations byte-for-byte. This change adds no schema migration or cross-request cache. If owner testing approves deployment, use the existing application update and rollback commands and keep the current worker, warehouse and SQLite settings.

The private PAC Roadmap was inaccessible to the available GitHub integration. Proposed entry: **ULD-01B.2 Packing performance**. Preserve the corrected Hong Kong, Shanghai and Narita loadsheets. Reuse accepted packing prefixes within each allocation. Keep operational acceptance open until the measured Human and ACARS tails, SQLite contention, and normal stocking cadence meet the existing limits on a representative host.

| Decision | Recommendation |
| --- | --- |
| Technical merge | Keep PR #279 in draft while the operational thresholds remain open. The corrected functional fixtures, release equivalence, and hosted regression checks establish the technical behavior. |
| Owner operational acceptance | Review the isolated evidence, then verify representative staging traffic with the owner's normal journal and worker settings, AWB stock, and ACARS cadence. The development container is a shared CPU-quota host with disposable inventory. |
| Production deployment | Hold for owner operational acceptance and explicit deployment approval. |
