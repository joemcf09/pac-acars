# DC-03B independent review and acceptance

| Requirement | Implementation and verification |
| --- | --- |
| Legacy AWB reservation continuity | Existing reservation reads and amendments retain `source_awb`. Only a retained native-order association accepts a provisional unit AWB. The focused fixture reconstructs the booked dispatch and exercises the ACARS OFP replacement handler. It also records the actual arrival and verifies idempotent legacy settlement. Cargo Folder, DC-FIN-01, and Otto suites provide human and Otto operating parity. |
| Legacy Interline handling | The 11,023 lb fixture exercises the original single-piece incompatibility and the approved breakdown into measured handling units. The test checks unchanged partner receipt and frozen tariff, a successful repack, idempotent approval, and protected reversal refusal. Arrival history, commercial recognition and partner control can block repair. |
| Staff and Finance permissions | The app delegates financial visibility to the Finance ledger capability and financial export to the export capability. Tests cover an ordinary pilot, cargo management, Staff Observer, Finance with and without export, Full Staff, CEO and Site Administrator. |
| Historical integrity | Audit correlates booking, PIREP and Otto manifests by shipment ID and AWB, tracks conflicts on both affected records, checks recorded quantities against unit and offload evidence, and flags missing movements and unsupported or duplicate financial recognition. Bridge receipts, handoffs and recovery receipts remain retained evidence. The focused historical test verifies that the audit leaves the database unchanged. |
| Commercial completeness | Release planning and review, Dispatch Priorities, stored settlement presentation, and Flight History distinguish unknown entitlement from recognized zero. Contributions with unresolved entitlement use known revenue. Financial sorting puts incomplete estimates after complete estimates. The pricing and settlement engine retains ownership of commercial recognition. |
| Performance | The benchmark below exercises actual allocation, manifest generation, Otto review, Staff audit and CSV, with the stocking, settlement and Bridge worker paths active during the scan. |
| Operational safety | The migrations add diagnostic and repair records. The operator guide covers backup, dry run, explicit approval, retry, reversal and rollback. Temporary scans and tests use isolated data. |
| Production observations | PAC1471 901-29148254, KDFW–PANC, N765PC, 41,299 lb and 381 pieces remains unverified in production. The two Interline AWBs and six Otto operations remain unverified individually. The [reconciliation report](commercial-reconciliation.md) retains each case and its evidence requirements. |

## Representative inventory benchmark

Run `python tools/benchmark_dc03b.py 1000 --output benchmark-1000.json` and repeat with 10000 and 50000. Each run generates an isolated database with six stations, oldest incompatible AWBs preceding loadable freight, fractional weights, mixed origins and custody, frozen Interline terms, active reservations, and historical deliveries. The test uses the normal allocation and release code, Staff endpoints, and a simulated partner connection. No production services are involved.

| Seeded AWBs | Allocate ms | Human manifest ms | Otto review ms | Staff audit ms | Search page ms | CSV ms | Peak RSS MiB | Busy writer probes |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 48.1 | 2.4 | 24.5 | 147.1 | 6.8 | 10.4 | 106.8 | 0/3 |
| 10,000 | 107.7 | 3.2 | 29.7 | 868.8 | 8.6 | 25.8 | 105.1 | 0/13 |
| 50,000 | 429.9 | 2.9 | 35.3 | 19,755.9 | 50.8 | 199.0 | 209.0 | 3/471 |

The fixed packing prefix allowed the 50,000-AWB allocator to reject candidates by remaining physical limits before rebuilding the sheet. The measured allocation fell from 9.13 s to 0.43 s with the same selected load. The first selected set occurs beyond the original 100-candidate window. Sorting and pagination use saved findings. CSV reads those same findings.

Stocking, Otto completion and simulated Interline intake all completed during the audit runs. At 50,000 AWBs those calls took approximately 2.18 s, 105 ms and 94 ms respectively. Three synthetic concurrent writes exceeded the probe's 500 ms deadline. The 19.76 s on-demand scan and peak working set are staging checks for the actual host. The in-memory backup limits source read-lock duration, but SQLite still permits only one writer and publication is transactional. These are single representative run timings and do not establish production throughput or a service-level bound.

## Shared work with DC-04

DC-04 #238 introduces commodity profiles, more detailed packaging and prospective frozen tariffs. DC-03B continues to consume recorded shipment weights, unit identities and frozen terms. The two PRs are independent against main. A trial merge identified conflicts in `cargo_orders.py` and `dispatch.py`. Merge #237 first after its code and staging gates, then reconcile those hunks on the updated main. Retain immutable prospective terms and the fractional transfer packer in the combined change. Retest fractional packaging, approved Interline handling, legacy reservations and the creation and immutability of prospective terms after integration.

## Acceptance gates

| Decision | Recommendation | Gate |
| --- | --- | --- |
| Code-level merge | GO once the exact final hosted checks are green | Verified against current upstream main and independently mergeable. |
| Owner staging acceptance | CONDITIONAL GO | Owner sign-off and a representative isolated staging replay remain required, including concurrent writes during the large audit. |
| Production deployment | NO-GO | Owner staging acceptance and a production snapshot audit of the outstanding cargo cases are required. |
| Production data remediation | NO-GO | Individual retained evidence, an approved dry-run comparison and explicit owner authorization are required. Historical financial changes require separate reconciliation. |
