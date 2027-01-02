# ULD-01C.2 native cargo classification and consolidation

[Draft PR #294](https://github.com/joemcf09/pac-acars/pull/294) | [Owner verification](owner-verification.md) | [Machine-readable evidence](evidence/README.md)

This report preserves the ULD-01C.2 results at `615bf05`. The [ULD-01C.3 addendum](../uld-01c3/acceptance.md) records the computational changes and the current acceptance decisions for the draft.

## Root cause and correction

The deployed generic consumer-electronics assortment could generate handsets and portable computers without defining their battery configuration. Two of its five generic outcomes had this gap. The warehouse generator marked unresolved units `DGR`, and the packer correctly declined to share their positions. Older AWBs carrying ELI, RLI or VAL can also require segregation or review according to their own records. The source mix, exact battery states and fit of individual unselected pieces from the reported PAC7001 loadsheet require an authorized inventory export to verify.

Fresh warehouse orders now receive a versioned PAC simulation profile at creation. Completion follows the existing commodity selection, sizing, shipment documentation and admission calculation. The warehouse retains that original sizing envelope for future stock-credit calculations. Allocation uses the completed operational evidence. Commercial labels, weight, pieces, cube, chargeable weight, pricing, deadlines, demand and settlement retain their existing sources.

- Generic electronics use a deterministic variant within the original commercial family. Handsets and portable computers may be simulated with installed cells or explicitly shipped without them. Mains-powered peripherals, displays, appliances, consoles, wired networking, removable-cell cameras, precision electronics, desktop and server equipment retain their modeled distinctions.
- An explicit installed, separately packed, standalone or wet-battery variant retains its modeled DG. Matching unit declarations travel into NOTOC. A missing or conflicting declaration remains reviewable. Standalone and other declared DG retain segregation and restrictions. The declarations apply to the PAC simulation.
- Thermal profiles describe the modeled product and packaging. Qualified CRT semiconductor packages and supported passive food and pharmaceutical packages may share within existing compatibility and unloading rules. Controlled security, active containers, split sealed temperature packs, live and fragile freight, contractual controls and physical restrictions continue to apply. The packer evaluates the restrictions together. Generated dimensions describe modeled piece groups. Text shown on paperwork is separate from the handling-code list.
- Human and Otto show the subtype, battery configuration, temperature, equipment and provenance alongside the commercial name and compatibility or review details. Cargo Integrity uses a read-only assessment of fresh native orders, dedicated or restricted freight, historical candidates and protected custody.

## Generation audit

The audit exercised all 48 catalogue profiles, dispatch keyword and fallback templates, authored job, urgent and short-heavy pools, and explicit electronic product and declaration probes. It also ran the catalogue profiles through the common tender with manual, ordinary, daily, strategic and departure-backed source flags. The audit enumerates generator inputs. Its equal-case mix describes the tests rather than the production commodity distribution. See the [complete paired audit](evidence/README.md).

| Shipment treatment | Main cases | Candidate cases | Main freight share by weight | Candidate freight share by weight |
|---|---:|---:|---:|---:|
| Ordinary compatible | 309 | 332 | 45.54% | 48.93% |
| Conditionally compatible | 22 | 102 | 3.24% | 15.03% |
| Legitimately dedicated | 107 | 81 | 15.77% | 11.94% |
| Declared DG or specialized handling | 135 | 164 | 19.82% | 24.10% |
| Unresolved classification review | 106 | 0 | 15.62% | 0.00% |
| **Total** | **679** | **679** | **1,899,808 lb** | **1,899,808 lb** |

Every paired case matched on commercial commodity, family, service, pieces, gross weight, documentary cube, chargeable weight and documentary total. The existing empty-ULD lane stays an equipment workflow. Immediate non-warehouse flight manifests follow their existing dispatch generation, and offload recovery inherits exact retained shipment evidence or its existing legacy accounting fallback. Neither is a fresh warehouse-order classification source. Historical and partner records keep the evidence in their own shipment documents.

## Matched route fixtures

The VHHH cohorts contain 138 route-compatible warehouse AWBs. The general electronics-heavy and mixed historical/new cohorts each offer 1,023,260 lb. The historical/new cohort carries forward every third record from main. The position-envelope stress fixture offers 766,248 lb and deliberately models a queue headed by electronics that previously had unresolved battery evidence. These are seeded synthetic stocks, with similar inventory count and different weights and shipment composition from the owner's production loadsheet.

| Route and fixture | Type | Accepted AWBs, main → candidate | Net freight lb, main → candidate | Positions, main → candidate | Tare lb, main → candidate | AWBs requiring review, main → candidate |
|---|---|---:|---:|---:|---:|---:|
| VHHH–PANC, new | B747-8F | 33 → 33 | 265,032 → 265,032 | 43 → 41 | 11,267 → 10,865 | 33 → 0 |
| VHHH–PANC, historical/new | B747-8F | 33 → 33 | 265,032 → 265,032 | 43 → 42 | 11,267 → 11,002 | 33 → 12 |
| VHHH–PANC, position envelope | B747-8F | 34 → 62 | 147,210 → 267,858 | 34 → 39 | 9,010 → 10,335 | 138 → 0 |
| RCTP–PANC | B747-400F | 10 → 10 | 24,000 → 24,000 | 7 → 7 | 1,844 → 1,844 | 3 → 0 |
| ZSPD–PANC | B747-8F | 10 → 10 | 24,000 → 24,000 | 5 → 5 | 1,325 → 1,325 | 2 → 0 |
| RJAA–PANC | B777F | 10 → 10 | 24,000 → 24,000 | 3 → 3 | 795 → 795 | 0 → 0 |
| LIMC–KJFK | B777F | 10 → 10 | 24,000 → 24,000 | 8 → 6 | 2,120 → 1,590 | 4 → 0 |
| PHNL–KLAX | B777F | 9 → 9 | 21,600 → 21,600 | 7 → 5 | 1,855 → 2,131 | 4 → 0 |
| PANC–KORD | B747-400F | 10 → 10 | 24,000 → 24,000 | 6 → 5 | 1,579 → 1,314 | 2 → 0 |

Position-envelope freight rose 82% on the candidate. All 104 upstream rejections were position-envelope failures with 14 lower positions still physically open. The unresolved assemblies could fit whole in the main positions and could not fit whole in the remaining smaller envelopes. The compatible candidate could split modeled repackable pieces and share positions. Its 76 remaining AWBs would exceed the 279,000 lb payload limit with the selected load. At PHNL the chilled equipment increased tare by 276 lb even with two fewer positions. The same onward-tagged AWB was excluded by the established progress policy in both arms and fit in a separate position if tested outside automatic selection. The frozen Taipei acceptance fixture still packed five AWBs into four positions with 1,049 lb total tare, a 265 lb saving against the earlier separate-position result.

The compatible-occupied-space figure is an aggregate of eligible occupied positions after the aircraft and position ceilings. An AWB must match the position's handling, custody and unloading point. Its pieces must fit actual weight, cube and contour together, and a dedicated or indivisible assembly must fit whole. Combining weight from one position with cube from another cannot establish fit. In the VHHH new-stock fixture, the final load showed 3,103 lb and 45.386 m³ of such space. Adding any of the 105 remaining AWBs exceeded the planned payload limit, even where unused cube remained. The per-AWB reasons and per-position weight and cube are in the route JSON. Manual selections remained first in the fill workflow. Preliminary and final positions agreed.

## Stocking, custody and Treasury

The isolated four-route exercise advanced through 48 normal half-hour stock windows. Both arms produced four AWBs and 20,857 lb through the authenticated VHHH manual stock endpoint, including a repeated execution token that returned the original result. Both also produced 59 daily AWBs (336,475 lb) and nine strategic export AWBs (52,500 lb). All eight planned market rows, and the multiset of commercial order line weights, pieces and chargeable weights, matched exactly. Candidate Cargo Integrity recorded 65 fully classified and seven intentionally restricted or dedicated AWBs, with zero native reviews. The exercise preserved two pre-existing protected AWBs byte for byte and left no duplicate AWB or pending stock batch. Human and Otto separately previewed native stock from the exercise. The departure-backed regression verified creation at commit and replay safety.

The release lifecycle exercised separate positions and combined equipment on actual Human and Otto workflows across two technical sectors. It preserved 83,220 lb of freight, 86,400 lb gross including 3,180 lb tare, and reconciled Treasury to **$0.00**. The planned admission tests exercised interruption and retry without duplicate AWBs, and scoped replanning after a conflicting write. The interline and Otto queue tests covered protected handoff, reservation and retry. The browser fixture used two persisted native CRT AWBs and showed them sharing one position through each operator workflow.

[Human loadsheet](evidence/human-native-loadsheet.png) · [Otto loadsheet](evidence/otto-native-loadsheet.png) · [Otto warehouse](evidence/otto-native-warehouse.png)

The paired KCVG–KORD differential exercised all 13 configured aircraft. Each accepted the same four AWBs and 1,200 lb on both revisions, and candidate tare fell by 254–500 lb per aircraft. Preliminary and final positions and totals agreed on all 13.

## Performance and shared SQLite

The packing comparison used four frozen generated mixes at 40, 138, 320 and 640 candidates. Each phase ran 12 times in each arm, with the first and subsequent calls retained in the raw data. The [comparison CSV](evidence/packing-comparison.csv) reports p95, CPU, statement counts, trial builds and accepted-freight throughput. The [raw archive](evidence/packing-and-profiles.tar.gz) retains the individual samples, p50 and p99, peak RSS, cProfile results and early candidate runs. Host scheduling added variance to short requests. The profiled comparison and completed freight are included alongside the wall figures.

![Allocation p95 across sizes](evidence/packing-p95.png)

Automatic allocation exceeded the +10% p95 target in **10 of 16** cells. Across all 80 phase-by-workload cells, 54 exceeded it. Selected examples follow. Throughput is accepted freight divided by median elapsed allocation time.

| Workload | Candidates | Auto p95, main → candidate | Accepted freight lb, main → candidate | Median freight throughput lb/s, main → candidate |
|---|---:|---:|---:|---:|
| Ordinary mixed | 640 | 5.63 → 5.69 s | 268,072 → 268,072 | 75,680 → 91,754 |
| Electronics-heavy | 138 | 1.62 → 1.60 s | 256,681 → 265,740 | 218,082 → 218,213 |
| Electronics-heavy | 320 | 2.10 → 6.81 s | 266,149 → 266,903 | 196,807 → 56,089 |
| Special handling | 640 | 1.65 → 4.96 s | 207,890 → 269,422 | 276,509 → 95,259 |
| Mixed native/interline | 640 | 4.69 → 7.90 s | 266,433 → 270,049 | 120,002 → 72,942 |

Profiling found repeated cloning of retained shipment and unit data among the largest CPU costs. The candidate now omits warehouse-only admission reference data from flight manifests and avoids copying original units that the manifest builder replaces. In the 640-candidate electronics profile this reduced deepcopy calls from 903,511 on the initial candidate to 771,764, compared with 764,920 on main. Final electronics profile CPU was 3.85 s versus 2.65 s on main, with 58 accepted AWBs in both arms. The special-handling profile accepted 53 versus 45 AWBs, ran 640 versus 79 candidate builds, and increased compatibility assessments from 92 to 458. CPU rose from 2.29 to 3.80 s. Statement counts were unchanged in paired profiles, including three for the 640 special-handling case and 185 for mixed interline. Peak RSS across the four candidate profiles was approximately 159–161 MiB, compared with 147–149 MiB on main. The additional feasible trials and compatibility work explain a material part of the special-handling regression. Electronics and ordinary freight also missed individual goals at matched freight.

The overlapping workloads exercised Human preview, automatic allocation, booking and release, ACARS position retrieval and checkpoint persistence, Otto review and worker commit, and local Bridge exchange during two stock windows. In the five-user dedicated planned-worker arm, all 1,078 market rows matched, both arms admitted 4,561 AWBs, and all 138 seeded route AWBs were still present. Both reviewed Otto AWBs were reserved in each arm. Both Bridge intake and handoff completed in each window and both workers exited cleanly. Neither arm reported a request failure, duplicate AWB, pending stock batch, unresolved queue entry or outstanding Human booking.

| Five overlapping Human users, planned stock | Main | Candidate | Gate |
|---|---:|---:|---|
| Automatic Human p95 | 19.24 s | 27.06 s | **Fail** (+40.6%) |
| Manual Human p95 | 3.81 s | 4.82 s | **Fail** (+26.5%) |
| ACARS live p95 | 645 ms | 809 ms | **Fail** (+25.4%) |
| ACARS checkpoint p95 | 963 ms | 962 ms | Pass |
| Stock worker peak writer hold | 632 ms | 395 ms | Lower in the candidate |
| Stock worker peak acquisition wait | 0.031 ms | 0.030 ms | Measured separately |
| Stock worker peak commit | 161 ms | 97 ms | Measured separately |

The initial 5- and 20-user probes using the older stocking topology hit shared SQLite busy responses in both arms. At 20 users the initial upstream stock writer peak was 16.00 s and candidate peak was 8.24 s, while automatic Human p95 increased from 53.18 s to 71.67 s. The old harness's random-ID range check logged missing fixture AWBs in both arms. The corrected harness checks the actual seeded IDs, with all 138 verified in the paired planned-worker run. The raw traces preserve the early request errors, including the checkpoint and booking contention and the recorded retries. These short, pressured runs measure the isolated fixture. Production latency and the inherited absolute writer-hold limitation remain tracked through PAC-PERF and database modernization. [Issue #288](https://github.com/joemcf09/pac-acars/issues/288)

## Release verification and owner decisions

Upstream main was pinned at `6cf2d2394c639dd006d243e9174c71f5c92d91b7`. The measured backend is `429a59ceca39533777a767b3e41f3aab3197f947`, and the packaged runtime with the final operator text is `3a1ce48b63ea3e479aef8184beac9c0af836c05d`. The report and evidence commit adds documentation excluded from the server package. The package compiled, passed ZIP integrity checks and passed 19 isolated checks including upgrade, restart, bad-release recovery and guarded rollback. The linked booking, ULD, checkpoint, PIREP, reserved and interline AWBs, handoff and feature settings survived. [Server artifact verification](evidence/server-artifact.txt)

The PR description records the exact final head and the results of the full backend, full Chromium, Linux ACARS and Windows ACARS checks. [Hosted checks](https://github.com/joemcf09/pac-acars/pull/294/checks)

| Acceptance area | Recommendation | Evidence or gate |
|---|---|---|
| Native catalogue completeness | **GO** | Zero unresolved cases across 679 enumerated, commercial inputs matched |
| Electronics classification | **GO** | Explicit modeled subtypes and battery states, retained external and historical evidence |
| Special-handling compatibility | **GO** | Qualified temperature and package sharing with independent security, custody, equipment and physical restrictions |
| Legitimate DG protection | **GO** | Matching unit declarations and NOTOC, with segregation and conflict checks |
| Consolidation efficiency | **GO** | Improved VHHH, LIMC and PANC outcomes, same accepted route freight or better, with the PHNL chilled equipment tare trade-off recorded |
| Cargo generation consistency | **GO** | Matched commercial audit and stock ledger, manual/daily/strategic output and departure-backed commit |
| Human and Otto loadsheets | **GO** | Native stock previewed in both workflows, with real Chromium evidence |
| Historical inventory protection | **GO** | Prospective handling evidence and unchanged protected fixtures across stock and release upgrade |
| Custody and financial integrity | **GO** | Protected handoff and reservations, with $0.00 Treasury difference in the release lifecycle |
| Incremental performance | **NO-GO** | Packing and overlapping p95 gates failed |
| Technical merge readiness | **NO-GO** | Performance gate remains open regardless of the hosted regression status |
| Owner production deployment | **NO-GO** | Resolve or explicitly accept the measured performance risk for this PR before production |

The owner can use [the verification guide](owner-verification.md) for a targeted manual station restock after approval. The PR remains in draft.
