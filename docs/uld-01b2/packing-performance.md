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

The differential suite compares each successful trial's full manifest and each failed trial's exact error against a complete rebuild. It runs two seeds for each of B732F, B733F, B738F, B722F, B752F, B763F, B77F, B742F, B744F, B748F, A306F, A332F and MD11F. Each seed covers an empty selection, manual preselection and deselection, automatic fill, a forced late validation failure and interruption followed by a clean retry. The ordinary fleet, mature interline, through-cargo and protected stock tests remain in the broader suite. [Differential tests](../../tests/test_uld_01b2_trials.py)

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
