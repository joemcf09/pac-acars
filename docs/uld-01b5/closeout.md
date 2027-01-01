# ULD-01B.5 Addendum 01 closeout

[PR #281](https://github.com/joemcf09/pac-acars/pull/281) consolidates ULD-01B.2 through ULD-01B.5. [PR #279](https://github.com/joemcf09/pac-acars/pull/279) is closed and its runtime head `4afac8604a0ae463da346915a09e5f65572d90b2` is an ancestor of #281. The final ULD-01B.2 source `7379f9b05d3c364faf84a1219df84563049f28be` adds five documentation and benchmark files. Those files are in this branch. The ULD-01B.3 custody rule is implemented in #281. The verified upstream baseline is `d3b86349b593985dad47cb62617361259c3f5088`, including OPS-01, the Planning API snapshot recovery and DB-01. The reconciled implementation is `189cde35e243792f9ab999634f4694611be461ae`. The exact PR head and hosted checks are linked from the PR description.

The reconciliation preserves DB-01 connection ownership and defaults. The candidate uses the shared provider from `app.db()` and retains the existing booking, checkpoint and writer transaction boundaries. ADM-03B continues independently. These checks used disposable databases, retained synthetic freight, controlled sectors and loopback services.

## Final cargo compatibility matrix

| Cargo | May share when documented | Protections that still govern |
| --- | --- | --- |
| Automotive and precision parts | Compatible repackable packages share a common physical unload point | Verified geometry, indivisible items, shock packing, security and DG |
| Electronics and semiconductor products | Known battery-free repackable packages with compatible handling | Unknown or conflicting battery evidence, formal DG and NOTOC, semiconductor thermal or equipment restrictions |
| Pharmaceuticals and temperature-controlled goods | Common handling requires verified product temperature, packaging and equipment compatibility | Active containers, security controls and documented dry ice or other DG |
| Perishables and packaged food | Versioned shelf-stable food and beverage packaging can share a compatible same-unload ULD | Cold-chain produce, flowers, unknown temperature or packaging, and specialist handling |
| Valuable freight | Ordinary luxury cartons with documented standard handling follow general rules | Declared VAL and protected custody |
| Heavy, outsize and industrial cargo | New simulated small-piece machinery can follow compatible general handling | Actual heavy individual pieces, outsize envelopes, verified dimensions, restraint and equipment limits |
| Native stock with a future interline handoff | Available PAC-owned stock with approved repacking, known security and compatible physical unload | External or ACMI custody, claims and reservations, sealed equipment, protected DG and actual onward acceptance |
| Committed, sealed and intact freight | Retain existing intact equipment and custody treatment | The historical declaration, reserved cargo, load and movement records govern |

Supporting evidence includes the [commodity catalogue](../uld-01b4/commodity-audit.csv), [equipment audit](../uld-01b4/equipment-audit.json), [consolidation decisions](../uld-01b4/compatibility-audit.json), and [electronics classification and reference evidence](../uld-01b2/README.md).

## Staff navigation

Tap or press Enter on a Staff destination to close the mobile menu, including when the destination is already selected and the route stays the same. Current-destination focus moves to the page heading. Escape returns focus to the toggle. The targeted Chromium sweep exercised Flight Support, Otto, Cargo Demand Management, Fleet Management, Staff Observer, Network Dashboard, desktop resizing and the sticky loadsheet. It also retained the existing geometry and opportunity-board assertions.

The hosted run on `acfb3c1` passed Flight Support and caught a different resize issue in Network Dashboard at 390 px. A focused Chromium probe held the prior desktop navigation state across the breakpoint and reproduced a 154 px pane with 158 px of content. After the resize callback the pane fit at 362 px. The shared layout and sticky loadsheet now follow CSS media queries. With the same delayed navigation state, the pane and content each measured 362 px. The existing overflow assertions remain in place. [Initial hosted browser failure](https://github.com/joemcf09/pac-acars/actions/runs/53193660246/job/164724554367)

[Before](evidence/flight-support-before.png) · [After](evidence/flight-support-after.png) · [Targeted browser results](evidence/ui-targeted.txt)

## Functional acceptance and reconciliation

The route and aircraft cases are isolated synthetic packing fixtures. Both preliminary and authoritative manifests were checked for accepted whole pieces, AWB allocation, payload, tare, deck occupancy and NOTOC. The separate PANC–KORD B747-400F case uses the published route geometry with the requested aircraft for a packing comparison. The published PAC7007 equipment list omits B744F.

| Corridor | Representative result |
| --- | --- |
| RJAA–PANC, B777F | 30 AWBs, 216,242 lb net and 19 occupied positions in the mixed automotive fixture |
| VHHH–PANC, B747-8F | 34 AWBs, 257,973 lb gross and 44 positions in the ULD-01B.2 electronics fixture |
| ZSPD–PANC, B747-8F | 33 AWBs, 248,207 lb gross and 44 positions in the ULD-01B.2 electronics fixture |
| LIMC–KJFK, B777F | 41 AWBs, 190,551 lb net and 37 positions. The same synthetic inputs with historical markings accepted 32 AWBs |
| PANC–KORD, B747-400F | Five AWBs and 2,500 lb net in both arms. Eligible native and direct freight shared a position on the candidate. External and sealed freight each stayed separate. Occupancy fell from five to three and tare from 1,314 to 784 lb |
| PHNL–KLAX, B777F | 21 AWBs and 157,910 lb net in both arms. The updated fixture saved one position and 265 lb tare |

The Hong Kong and Shanghai outputs match final ULD-01B.2 on every recorded field except timing. The independent frozen-reference assertion passed, preserving original complete load and finance inputs. It explicitly allows empty position-capacity diagnostics added in ULD-01B.4. The 26 incremental/full differential cases passed across two seeds and all 13 modeled aircraft, including retry after interruption and late check rejection.

[Corridor measurements](evidence/targeted-corridors.json) · [Electronics reference](evidence/electronics-reference.json) · [Electronics candidate](evidence/electronics-candidate.json) · [Partner baseline](evidence/partner-main.json) · [Partner candidate](evidence/partner-candidate.json)

The targeted Human, Otto and interline fixtures passed. The four Human/Otto handoff sequences reconciled the same sector cents for each AWB, with zero unrecognized cents after delivery. A fault after settlement recognition rolled back the effects and retained the reservation until recovery. The final Treasury operation matched flight revenue less cost, and a repeated arrival did not add another operation. The queue and custody tests exercised competing reservations, worker recovery and repeated partner status updates. These are fixture reconciliations. Owner approval of any production reconciliation remains pending.

## DB-01, startup and rollback

Both database provider tests passed, as did the Planning API snapshot, OPS-01, checkpoint, Otto queue and stock-equivalence regressions. The 18-file local targeted run reported one archive-startup timeout under shared load. The unchanged archive test passed in isolation. The seven-file final recovery suite also passed. It exercised interrupted planned batches, restored stock and interline checkpoints, booking and release recovery, and actual Otto worker exits before and after durable commits. The hosted backend and package checks are recorded on the PR.

The loopback versioned release harness passed all 19 checks. It started the main package, upgraded to the candidate, restarted after an additive test column, exercised automatic rollback after a deliberately broken release, and manually restored the main package. The linked booking, manifest, ACARS checkpoint, historical PIREP, reserved AWB, interline AWB and movement matched the logical digest at each boundary. The first fixture used a pre-repair-format synthetic PIREP. The inherited startup repair normalized it as designed. The retained evidence uses a current-format historical fixture so the test isolates upgrade and rollback preservation.

[Targeted backend results](evidence/targeted.txt) · [Final worker recovery](evidence/worker-recovery.txt) · [Archive rerun](evidence/archive-rerun.txt) · [Package lifecycle and digest](evidence/package-restore.txt)

## SQLite attribution

The focused probes run real application requests and real SQLite transactions on the same provider and journal settings. A competing writer blocked the undated ACARS INSERT and Human booking/cancel acquisition. A DELETE reader blocked commit. A WAL reader let those writes finish. The read and writer controls were repeated on the integrated DB-01 candidate. In the default-timeout control, a competing WAL writer held ACARS for about five seconds on both arms. The candidate returned `503` with `Retry-After: 1` and preserved the last committed record until the retry succeeded. Main returned `500` for the same checkpoint failure. Main already returned `503` for blocked booking acquisition. The candidate extended retryable handling to the tested failed commits and cancellation paths. Every blocked write preserved the fixture state.

[Main WAL](evidence/main-wal.json) · [Candidate WAL](evidence/locks-wal-candidate.json) · [Main DELETE](evidence/main-delete.json) · [Candidate DELETE](evidence/locks-delete-candidate.json) · [Default timeout on main](evidence/main-default-wal.json) · [Default timeout on candidate](evidence/locks-default-wal-candidate.json)

The earlier shared legacy worker's 13.33 s peak exceeded the 8.56 s ceiling. An earlier dedicated control reached 2.14 s. Those figures are inherited ULD-01B.2 evidence. The first new benchmark attempt hit a cold-start race while the Otto test subprocess opened SQLite during the workload. The benchmark now waits for its stock and Otto test subprocesses to initialize before starting the timed work in either arm. The readiness probe lives in the benchmark harness. The startup failure is retained as a separate observation.

[Prior matched and sustained evidence](../uld-01b2/sqlite-contention.md) · [Initial cold-start trace](evidence/worker-cold-start.txt)

### Completed concurrency controls

With 20 Human users, 100 eligible mixed AWBs, 100,000 ambient active and 50,000 terminal records, both integrated WAL stock writers exceeded 8.56 s. The observed peak fell from 34.68 to 30.73 s. Both admitted 27 AWBs and retained the original lane inventory. Human automatic p95 fell from 141.96 to 32.44 s. The candidate's checkpoint p95 rose from 1.39 to 5.45 s. Its stock writer acquired at 8.38 s and finished at 39.11 s. Its four blocked checkpoints, blocked booking, and all six blocked Otto queue admissions fell inside that hold. Main acquired later at 16.49 s, after the early checkpoint samples. Main queued its review after the stock hold, released 35 AWBs, and candidate admission returned retryable 503 through the retry limit. No pending queue or partial reservation survived.

The forced queue test held the WAL writer across the same reviewed request on each revision. Both returned the same 503, then created one queue entry, one release and one reservation when retried after the lock cleared. This isolates request overlap with the shared writer as the cause of the observed retry exhaustion. The stress result remains a relative service failure on the candidate.

The five-Human dedicated/planned WAL pair completed both stock windows and held the stock writer under 0.19 s in both arms. Both reserved all 67 reviewed Otto AWBs. Candidate Human automatic p95 was 10.89 s versus 44.36 s, and both terminal states had zero duplicate AWBs or pending queue entries. Human booking, cancellation and checkpoint tails exceeded the paired margin in this short candidate run. Stock-only planned controls matched their aggregate target, allowance and generated pounds. The candidate created 4,524 AWBs versus 4,522. The market-level comparison isolated the two lots to ZUCK–ZSPD. All 1,078 market targets and allowances matched. That market tendered 36,051 lb of laptops in six lots on main and eight under documented battery-review handling, with its separate 5,000 lb electronics AWB preserved. In the focused B752F admission control, the protected 5,000 lb tender fit. Removing the cap produced an 8,314 lb tender that the existing aircraft packing check rejected. The trial sizing change was reverted. Current classification, equipment limits and the existing admission policy produce the documented difference.

[Market detail main](evidence/concurrent-stock-detail-main.json.gz) · [Market detail candidate](evidence/concurrent-stock-detail-candidate.json.gz) · [Laptop admission control](evidence/laptop-admission.json)

[20-user main](evidence/concurrent-screen20-wal-main.json.gz) · [20-user candidate](evidence/concurrent-screen20-wal-candidate.json.gz) · [Dedicated/planned main](evidence/concurrent-screen5-dedicated-planned-main.json.gz) · [Dedicated/planned candidate](evidence/concurrent-screen5-dedicated-planned-candidate.json.gz) · [Stock-only main](evidence/concurrent-stock-only-planned-main.json.gz) · [Stock-only candidate](evidence/concurrent-stock-only-planned-candidate.json.gz) · [Queue control main](evidence/queue-lock-main.json) · [Queue control candidate](evidence/queue-lock-candidate.json)

The hosted run on `70694d9` passed 291 backend and 73 Chromium test files and both ACARS packaging jobs. The incremental concurrency and absolute production performance gates failed in the measured workloads. [Hosted check results](https://github.com/joemcf09/pac-acars/actions/runs/53185384923)

## Matched packing performance

Automatic allocation wall p95 in seconds, with 12 samples per size and the same frozen AWBs, aircraft and CPU mask. The candidate's packing runtime matches the tested implementation following reversal of the laptop sizing trial. The raw files also contain CPU, attempt counts, SQL statement counts, peak memory, incremental manual preview and final-build timing.

| Mix | Candidate AWBs | Current main | Final ULD-01B.2 | #281 |
| --- | ---: | ---: | ---: | ---: |
| Electronics | 50 | 2.51 | 0.86 | 1.10 |
| Electronics | 100 | 6.92 | 2.11 | 1.54 |
| Electronics | 250 | 18.22 | 1.59 | 1.95 |
| Electronics | 640 | 42.17 | 5.04 | 4.76 |
| Mixed | 50 | 2.82 | 1.17 | 0.57 |
| Mixed | 100 | 4.93 | 1.55 | 1.28 |
| Mixed | 250 | 14.35 | 2.21 | 2.08 |
| Mixed | 640 | 48.43 | 3.83 | 4.10 |

All eight candidate cases meet the 110% margin against current main. Both 640 cases meet the margin against ULD-01B.2. Electronics at 50 and 250 had slower p95s in the first pass. A matched 12-sample reverse-order repeat gave reference/candidate p95s of 1.84/0.61 s and 2.42/1.08 s respectively. Both passes are retained. These observations support acceptance of packing performance with the recorded small-case variability and are separate from concurrent request latency.

[Electronics main](evidence/packing-main-electronics.json) · [Electronics ULD-01B.2](evidence/packing-reference-electronics.json) · [Electronics candidate](evidence/packing-candidate-electronics.json) · [Mixed main](evidence/packing-main-mixed.json) · [Mixed ULD-01B.2](evidence/packing-reference-mixed.json) · [Mixed candidate](evidence/packing-candidate-mixed.json) · [Reverse-order reference](evidence/confirm-reference-electronics.json) · [Reverse-order candidate](evidence/confirm-candidate-electronics.json)

The normal five-Human WAL pair used 100 frozen mixed AWBs plus roughly 10,000 ambient active records. Both windows completed in each arm, with the same 67 reviewed and reserved Otto AWBs, zero outstanding test bookings and zero duplicates. Candidate Human automatic p95 fell from 49.55 to 8.32 s. Checkpoint p95 increased from 3.33 to 5.28 s, and the candidate recorded one checkpoint and one booking 503. Main recorded no HTTP failures. Stock writer hold stayed under 8.56 s on both revisions, with peaks of 6.01 and 7.23 s. The recovery distinction leaves the candidate's paired latency and service-failure gate open.

[Normal WAL main](evidence/concurrent-normal100-wal-main.json.gz) · [Normal WAL candidate](evidence/concurrent-normal100-wal-candidate.json.gz)

The comparable normal DELETE pair gave a different result. On the candidate, all four bookings and cancellations succeeded and both reviewed releases reserved 67 AWBs. Main reserved 35 AWBs, reported lock-related failures and finished with one outstanding test booking. Candidate Human automatic p95 was 10.02 s versus 72.92 s on main. Checkpoint p95 was 5.36 s versus 7.00 s, and the writer peaks were 5.59 and 5.50 s respectively. This control confirms improved recovery and reservation integrity on the tested rollback-journal path.

[Normal DELETE main](evidence/concurrent-normal100-delete-main.json.gz) · [Normal DELETE candidate](evidence/concurrent-normal100-delete-final.json.gz)


The additional single-window 640-AWB overload used 20 Human users with 100,000 ambient active AWBs and 150,000 terminal records. Human automatic p95 fell from 1,214.43 to 122.46 s. The legacy stock writer held for 313.32 s on main and 120.45 s on the candidate. Main's longest hold included 13.29 s of worker CPU. Both kept all 640 original lane AWBs with zero duplicate records. Main admitted 87 new AWBs and the candidate admitted 86. Main reached its four-minute Otto observation cutoff with one review pending, and its isolated worker exceeded the teardown budget. The candidate returned six queue admission 503s during the stock hold and finished with no queue entry or partial reservation. Both outcomes fail operational acceptance in the overload. The separate comparison at the previous 50,000-terminal count follows.

[Overflow main](evidence/concurrent-overflow640-main.json.gz) · [Overflow candidate](evidence/concurrent-overflow640-candidate.json.gz)

### Matched 640-AWB stress at the prior inventory scale

This pair repeats one synchronized stock window with 20 Human users, both 640-AWB lanes, 100,000 ambient active and 50,000 terminal records, WAL, a separate Otto worker, and the existing retry limits. Both arms used the same CPU mask. The earlier multi-window and sustained runs remain documented separately. Latency and holds are in seconds. The p95 figures include requests that returned errors and the raw files retain their sample counts.

| Operation | Current main | Candidate |
| --- | ---: | ---: |
| Human preview p95 | 16.24 | 13.34 |
| Human automatic p95 | 1040.20 | 91.50 |
| Human booking p95 | 15.63 | 12.85 |
| Human cancellation p95 | 0.84 | 2.05 |
| ACARS position retrieval p95 | 1.71 | 0.95 |
| ACARS checkpoint p95 | 8.23 | 6.44 |
| Otto review latency | 760.08 | 5.85 |
| Maximum stock writer hold | 118.93 | 18.01 |

Both arms completed the stock window, admitted 27 new AWBs and retained the 640 original lane AWBs. Each left one Otto review pending at the four-minute observation cutoff, with zero associated AWB reservations, zero outstanding Human test bookings and zero duplicate AWBs. Main returned one checkpoint HTTP 500. The candidate returned two retryable checkpoint 503s and recovered one queue admission 503. The stock hold exceeds the absolute gate on both revisions. The increase in checkpoint failures keeps the incremental gate open despite the improvements in measured allocation, lookup and ingestion latency.

[Prior-scale main](evidence/concurrent-prior-stress640-main.json.gz) · [Prior-scale candidate](evidence/concurrent-prior-stress640-candidate.json.gz)

## Decision matrix

The owner explicitly accepted PR #281 with the documented SQLite operational performance exception. The exception covers the recorded concurrency and writer-hold risks and permits review and owner merge once all four hosted checks are green on the final head and GitHub reports it mergeable against current upstream `main`. The benchmark results and failed gates stand. The owner retains the merge, staging, and production deployment decisions.

| Decision | Disposition | Evidence or remaining owner |
| --- | --- | --- |
| ULD functional acceptance | GO | Whole-piece, frozen-reference, custody, catalogue and settlement cases pass. The documented laptop lot difference reflects protected packing. |
| Packing performance acceptance | GO | All eight cases meet the matched main margin. Both 640-AWB mixes meet the margin against optimized ULD-01B.2. Smaller-case variability is recorded. |
| Staff UI acceptance | GO | Flight Support and shared layout regressions are corrected and covered in Chromium. |
| DB-01 compatibility | GO | The shared provider, unchanged connection defaults, archive import, upgrade and rollback passed their tests. |
| Incremental concurrency regression acceptance | FAILED · owner exception for #281 | The matched WAL traces show user-visible checkpoint, booking and Otto queue misses on the candidate. |
| Absolute production performance acceptance | FAILED · owner exception for #281 | The shared legacy writer exceeds the 8.56 s ceiling on both revisions at stress. Representative-host evidence is pending. |
| Technical merge readiness | GO under owner exception, subject to hosted checks and mergeability | See #281 for current-head checks and mergeability against upstream `main`. |
| Owner staging acceptance | PENDING | Staging reconciliation and approval are owner decisions. |
| Production deployment | OWNER DECISION PENDING | The measured performance gates remain failed. The owner controls deployment. |
| ULD-01B workstream closeout | COMPLETE | ULD-01B.2, ULD-01B.3, ULD-01B.4 and ULD-01B.5 are complete. #279 remains closed and superseded. |

PAC-PERF owns the matched representative-host concurrency and recovery validation against the existing 10% paired p95 margin and the 8.56 s writer-hold ceiling. The database modernization workstream owns the shared SQLite writer-contention and scalability work. The handoff includes Human booking and cancellation, ACARS checkpoints, Otto queue admission and drainage, scheduled stocking, and checkpoint and reservation integrity. [Follow-up issue #288](https://github.com/joemcf09/pac-acars/issues/288)

### PAC Roadmap entry

**ULD-01B.2 through ULD-01B.5 complete.** The owner accepted #281 with the documented SQLite operational performance exception, subject to green hosted checks and mergeability against current `main`. Both 640-AWB packing mixes met the reference margin. The WAL concurrency and legacy stock writer-hold gates remain failed. PAC-PERF and database modernization own the follow-up in [#288](https://github.com/joemcf09/pac-acars/issues/288). #279 remains closed and superseded. The owner retains merge and production deployment.

The authenticated GitHub project listing did not expose the private PAC Roadmap. This entry is available for the owner to paste.

## Reproduce the closeout measurements

Run both arms on the same CPU mask with a separate disposable database per invocation. The checked-in tools report raw timing samples, outcome counts, worker transactions and trace phase. The direct packing runs pinned each arm to one core on the same Cloud host. The smaller-case confirmation reversed arm order on a second common core. One-core contention screens characterize this host and workload. They do not establish representative production capacity.

```sh
PYTHONHASHSEED=0 python tools/benchmark_electronics_uld.py --checkout <checkout> \
  --warehouse-fixture docs/uld-01b2/evidence/packing-addendum/warehouse.json.gz \
  --mix electronics --release-probes-only --repeats 12 --sizes 50 100 250 640 \
  --output <unique-packing-output.json>
```

Repeat for `--mix mixed`, current main, the final ULD-01B.2 reference and the reconciled candidate.

```sh
PYTHONHASHSEED=0 python tools/benchmark_electronics_uld.py --checkout <checkout> \
  --warehouse-fixture docs/uld-01b2/evidence/packing-addendum/warehouse.json.gz \
  --mix mixed --scenario stock --mixed-only --queue-automatic --otto-worker-process \
  --continue-http-errors --stock-recovery-seconds 90 --transaction-profile \
  --journal wal --sizes 100 --humans 5 --windows 2 --repeats 2 --active 10000 \
  --output <unique-workload-output.json>
```

The normal DELETE case changes the journal mode. The dedicated control adds `--stock-worker-process --planned-stock`. The 20-user screens set `--humans 20 --windows 1 --repeats 3 --active 100000 --terminal-awbs 50000`. The large-lane case uses `--sizes 640`. Retain the actual worker and request outcomes, including handled busy responses and cutoff states. The paired 10% latency margin and 8.56 s writer-hold ceiling apply independently.
