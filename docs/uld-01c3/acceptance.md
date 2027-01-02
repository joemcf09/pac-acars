# ULD-01C.3 computational packing acceptance

[Draft PR #294](https://github.com/joemcf09/pac-acars/pull/294) · [Initial profiling](profiling.md) · [Raw evidence](evidence/README.md)

## Revisions and methods

- **A, upstream main** `de008cf2b4fa6868574e742ef070303185608a4f`
- **B, original ULD-01C.2** `615bf052043b797c768c72072fb4759cf2b3fc92`
- **C, optimized runtime** `bcede13167980ca75924d0f02b7d04d2971c1bc9`

The first profile pinned main at `6cf2d2394c639dd006d243e9174c71f5c92d91b7`. Upstream integrated DB-02 while validation was in progress. The draft incorporates the current main commit as-is. The first hosted DB-02 job failed on the pre-reconciliation head. The matched acceptance runs use the reconciled baseline and candidate. The addendum changes no DB-02, DB-03 or DC-07D implementation.

All three packing arms read identical frozen native and interline AWBs generated for ULD-01C.2. A still interprets that evidence with its own shipping policy. The earlier main profile with its original evidence remains available separately to show the additional work attributable to making more freight usable. Each acceptance cell uses 24 samples across three fresh processes per arm, in rotating arm order on the same CPU for a given workload. The fixed manual controls use the same four AWBs in each arm. Throughput is accepted net freight divided by median allocation wall time. The raw traces retain first and subsequent samples, CPU time, high-water RSS, statements, full builds, and speculative placement trials.

## Changes and safety checks

- Automatic allocation can use the existing deterministic layout machinery directly for well-formed detached shipments with retained cube. It checks the chosen layout's AWB identities, pieces, and exact freight before advancing the accepted prefix. It builds and checks one complete manifest for the accepted load. A mismatch uses the authoritative manifest path to resolve the trial.
- Packing data stays operation-scoped. The same packer prepares and reuses the handling-unit evidence, compatibility groups, position envelopes and accepted prefixes. Speculative placement uses the existing copy-on-write positions and allocation rows. It updates the same aircraft and compartment limits. Alternate strategies and authoritative release validation remain available.
- Occupied position lookup retains exact group keys and individual weight and cube. Required equipment narrows the free-position search in original order. An alternate with inadequate tare headroom can stop before scanning new positions if every equipment option on the aircraft exceeds the remaining tare allowance. The allocator keeps considering later AWBs. The earlier lower-bound and compatibility checks still apply.
- Initial manually selected cargo remains selected. A request with intact-transfer evidence, an incomplete volume document, a technical rotation, or a full-manifest callback uses the established path for those trials. Custom validators can continue inspecting and rejecting a complete manifest. The optimization applies to eligible automatic suggestions, while release and manual paperwork continue to use complete manifests.

## Frozen functional results

The 679 case records matched B exactly, including zero unresolved classifications, operational declarations, commercial quantities, documentary charges and weights. The candidate did not need to alter the demand or native classification inputs to reduce computational cost.

| Fixture | Same selected AWBs | Net freight | Occupied positions | Tare |
|---|---:|---:|---:|---:|
| VHHH–PANC, new-stock electronics | 33 | 265,032 lb | 41 | 10,865 lb |
| VHHH–PANC, historical and new | 33 | 265,032 lb | 42 | 11,002 lb |
| VHHH–PANC, position-limited | 62 | 267,858 lb | 39 | 10,335 lb |
| Frozen Taipei CRT acceptance | 5 | 5,390 lb | 4 | 1,049 lb |

The paired nine-cohort comparison checked exact accepted AWB identities, position allocations and limits, weight, pieces, occupied volume, gross payload, tare, rejected-candidate counts, and NOTOC. The 13-aircraft differential also requires the exact C.2 results, with preliminary and final placement agreement. Dedicated DG, protected cargo, split pieces, rejected speculative placements and manually selected AWBs remain covered by the focused regressions.

The targeted four-route stock test processed all 48 half-hour windows. All eight market records and the source distribution of 59 daily, nine strategic and four manual AWBs matched C.2. Historical and partner custody fixtures were preserved. The focused ACARS checkpoint, planned admission interruption and retry, and ULD release lifecycle tests passed. Treasury reconciled to **$0.00** on the Human and Otto release lifecycle. The isolated server ZIP passed all **19** upgrade, restart, failed-release recovery and guarded rollback checks.

## Computational evidence

| Fixed inventory | Accepted AWBs B → C | Full manifests B → C | Placement trials C | Deepcopy calls B → C | Compatibility assessments B → C | SQL statements B → C |
|---|---:|---:|---:|---:|---:|---:|
| Ordinary mixed, 640 | 52 → 52 | 640 → 1 | 640 | 632,096 → 17,826 | 0 → 0 | 3 → 3 |
| Electronics-heavy, 320 | 56 → 56 | 320 → 1 | 320 | 730,658 → 19,589 | 35 → 40 | 3 → 3 |
| Special handling, 640 | 53 → 53 | 640 → 1 | 640 | 716,976 → 20,820 | 458 → 511 | 3 → 3 |
| Mixed native/interline, 640 | 52 → 52 | 549 → 1 | 549 | 658,509 → 19,303 | 275 → 305 | 185 → 185 |

The candidate tried the same offered cargo and removed 97% of recursive copy calls in these profiles. The increase in some assessment and placement calls comes from rebuilding the final selected manifest through the full validator. This independent pass is included in the candidate measurements. In the same input profiles, C used 3.00 s CPU on ordinary mixed, 0.91 s on electronics-heavy, 2.61 s on special handling and 1.64 s on mixed native/interline. B used 3.05 s, 4.20 s, 6.53 s and 3.40 s respectively. Profile peak RSS for C was approximately 151–161 MiB. Instrumented profiling and standalone latency sampling are reported separately. The [raw profiles](evidence/README.md) retain the associated wall times, function counts, individual placement searches, and SQL statements.

## Matched packing latency

All **16 automatic allocation cells** cleared the fresh upstream +10% p95 gate. Oracle and candidate selected the same AWBs with identical net freight, ULD count, tare, and usable cube on every cell. Individual release controls used the same four retained AWBs. The 640 special-handling cell still evaluated all 640 candidates.

| Priority workload | Candidates | A p95 | B p95 | C p95 | C vs A | B → C net lb/s at median |
|---|---:|---:|---:|---:|---:|---:|
| Ordinary mixed | 640 | 3.930 s | 2.726 s | 1.184 s | −69.9% | 188,705 → 289,613 |
| Electronics-heavy | 320 | 7.480 s | 4.263 s | 2.548 s | −65.9% | 85,488 → 278,452 |
| Special handling | 640 | 6.343 s | 4.834 s | 2.856 s | −55.0% | 123,162 → 209,527 |
| Mixed native/interline | 640 | 2.360 s | 2.263 s | 0.680 s | −71.2% | 213,515 → 575,305 |

The 2.548 s electronics and 2.856 s special-handling results exceed the historical 2.31 s and 1.82 s reference values. Both clear the gate against the fresh control that reads the same native warehouse records. The older reference used earlier generated handling evidence and fewer valid special-handling placements. The new run preserves all of the freight admitted by C.2.

Twenty-one of the 64 non-automatic cells exceeded the +10% gate, including six preliminary, three incremental, seven repacking and five final-validation cells. The additional fixed-manifest control used 180 samples per mix and phase in each arm. Nine of its 16 corresponding p95 cells exceeded the same threshold. These results remain failed. The evidence preserves absolute milliseconds, CPU samples and raw variation. The original authoritative release path remains in use for manual and final loadsheets.

![Automatic allocation latency](evidence/allocation-p95.png)

[Full comparison CSV](evidence/packing-comparison.csv) · [Fixed-manifest controls CSV](evidence/fixed-manifest-comparison.csv)

## Planned-stock overlap

The targeted workload used five and twenty Human users with automatic and manual loadsheets, ACARS live and checkpoint requests, queued Otto planning and release, local Bridge intake and handoff, and two normal planned stocking windows per arm. Production settings remain controlled by the owner. These are disposable tests with existing workloads and fixture stations.

| Five users, initial matched run | A main | B ULD-01C.2 | C ULD-01C.3 | C vs A |
|---|---:|---:|---:|---:|
| Human automatic p95 | 23.00 s | 25.72 s | 9.29 s | −59.6% |
| Human manual p95 | 4.49 s | 4.58 s | 4.22 s | −6.2% |
| ACARS live p95 | 912 ms | 1,052 ms | 1,347 ms | +47.6% |
| ACARS checkpoint p95 | 1,230 ms | 987 ms | 826 ms | −32.8% |
| Otto planning, sample maximum | 3.29 s | 3.63 s | 2.08 s | Two completed plans per arm |
| Otto queue submission, sample maximum | 695 ms | 437 ms | 1,000 ms | Two completed submissions per arm |
| Peak stock writer acquisition | 0.037 ms | 2.461 ms | 0.077 ms | Measured separately |
| Peak stock writer hold | 1,010 ms | 897 ms | 899 ms | −10.9% |
| Peak stock commit | 343 ms | 750 ms | 170 ms | Measured separately |

All three arms in this first five-user run retained the 138 seeded AWBs, matched 1,078 stock market records and 4,561 generated AWBs, completed both Otto reservations, and had zero request failures and no leftover test bookings. Both Bridge cycles completed with repeat handoffs returning the original outcome. The ACARS live p95 miss remains visible. The separate run in reverse arm order checks how much that result varies under the same offered workload. Inherited shared SQLite contention remains tracked through PAC-PERF, DB-03 and [issue #288](https://github.com/joemcf09/pac-acars/issues/288).

The five-user repeat also had zero request failures and the same stock ledger. Automatic Human p95 was 30.21 s on main and 13.34 s on the candidate. Manual Human p95 was 4.81 s on main and 8.89 s on the candidate. ACARS live p95 was 896 ms on main and 2,112 ms on the candidate. ACARS checkpoint p95 improved from 1,192 to 1,137 ms. Across the two runs, the candidate completed the same 152 measured operations per arm. Aggregate operation throughput was about 1.60 versus 1.00 per second in the first comparison and 1.38 versus 1.40 per second in the repeat. The five-user manual and live-position tail regressions therefore remain open despite the automatic packing improvement.

The repeated live-position run issued 104 SELECTs in both arms. Its longest SELECT elapsed time increased from 351 ms to 1,023 ms, while SQLite writer acquisition for that actor was below 0.1 ms in both arms and no busy response was recorded. The trace separates the request latency from lock acquisition. It does not establish a candidate-specific SQLite writer regression.

| Twenty users | A main | B ULD-01C.2 | C ULD-01C.3 |
|---|---:|---:|---:|
| Human automatic p95 | 109.50 s | 64.04 s | 18.51 s |
| Human manual p95 | 18.06 s | 18.94 s | 7.11 s |
| ACARS live p95 | 3.16 s | 3.58 s | 2.31 s |
| ACARS checkpoint p95 | 3.74 s | 1.89 s | 2.01 s |
| Otto planning, sample maximum | 7.97 s | 12.09 s | 6.08 s |
| Otto queue submission, sample maximum | 3.16 s | 1.81 s | 1.11 s |
| Stock completion, sample maximum | 261.75 s | 157.10 s | 73.81 s |
| Peak stock writer acquisition | 0.064 ms | 0.661 ms | 0.306 ms |
| Peak stock writer hold | 539 ms | 533 ms | 357 ms |
| Peak stock commit | 135 ms | 346 ms | 213 ms |
| Foreground process peak RSS | 545 MiB | 625 MiB | 707 MiB |

At twenty users all arms recorded 362 completed operations, retained all 138 seeded AWBs and matched the same 1,078 market records and 4,561 newly stocked AWBs. The candidate completed the equal workload in 122.65 s versus 494.19 s on A and 268.56 s on B. Both Otto releases reserved their exact reviewed AWB in each arm. All workers exited cleanly, and there were zero request failures, duplicate AWBs, outstanding bookings, unresolved queue entries or pending stock batches. Foreground peak memory was higher on C despite the shorter run. Allocation-only profiler memory stayed approximately flat. The raw operation samples retain both measurements.

The twenty-user runs had one internally handled SQLite busy event in A and C and zero in B. The five-user C repeat recorded two internal Otto busy events while both releases still completed. The first five-user cohort recorded none. Neither cohort reported a locked response or a failed accepted operation. The focused checkpoint recovery and isolated upgrade/rollback check independently verified persisted checkpoint retention.

## Exact-head release evidence

The reconciled runtime passed the full backend suite, the full Chromium suite, both ACARS packaging builds, and the inherited DB-02 lab. The server ZIP passed 19 isolated lifecycle checks. Its 1,190 files matched the reconciled source tree. The server packager excludes this report and the evidence archive. The PR description records the five hosted outcomes and the exact final documentation head. [Hosted checks](https://github.com/joemcf09/pac-acars/pull/294/checks)

The first documentation head, `493354714484a6e2f524cafbf608da1bc3a36f38`, passed the backend, packaging, and DB-02 jobs. Chromium passed 77 of 78 test files and failed a SimBrief browser assertion waiting for the reviewed `13,870 lb / 6,291 kg` payload. That test passed three consecutive local retries on the same code. GitHub returned HTTP 403 for a selective rerun, so the normal PR workflow checks this report update. The earlier failure remains in the hosted history. [Initial Chromium result](https://github.com/joemcf09/pac-acars/actions/runs/53323977854/job/165138945305)

## Owner decisions

| Acceptance area | Recommendation | Basis |
|---|---|---|
| Native classification completeness | **GO** | All 679 cases matched and no unresolved native cases returned |
| Special-handling compatibility | **GO** | Exact frozen envelopes, DG declarations and NOTOC; compatible and dedicated cargo retained |
| Consolidation efficiency | **GO** | Identical selected AWBs, positions, payload and tare in the frozen C.2 cohorts |
| Computational packing efficiency | **GO** | All 16 automatic p95 cells passed with about 97% fewer copy calls in the profiles |
| Incremental request latency | **NO-GO** | Manual and final tails missed their gates; five-user manual and ACARS live tails include confirmed misses |
| Concurrent operational performance | **CONDITIONAL GO** | All operations and custody reconciled with improved twenty-user latency; five-user ACARS live tails and twenty-user peak RSS need owner review |
| Cargo custody | **GO** | Exact reservations and partner handoff; no missing seeded or duplicate AWBs |
| Financial integrity | **GO** | C.2 commercial quantities and charges match; Treasury difference is $0.00 |
| Technical merge readiness | **NO-GO** | Latency gate remains outstanding even with green release checks |
| Owner production deployment | **NO-GO** | Owner decision required for the remaining latency and concurrent memory trade-offs |
| ULD workstream closeout | **CONDITIONAL GO** | Functional and automatic packing work is ready for owner acceptance once the residual request gates are resolved or explicitly accepted |

### Copy-ready PAC Roadmap entry

**ULD-01C.3 — Computational Packing Efficiency and Final Consolidation Acceptance.** Draft PR #294 preserves the exact C.2 classification, AWB selection, built positions, tare, DG, custody, and Treasury results. Automatic allocation passed all 16 matched p95 gates with the same freight and roughly 97% fewer recursive copies in the profiles. Manual and final-validation latency gates remain open, with five-user ACARS live p95 misses and higher twenty-user peak request-process memory. Owner decision pending on release and closeout. Track shared SQLite constraints under PAC-PERF, DB-03 and issue #288.
