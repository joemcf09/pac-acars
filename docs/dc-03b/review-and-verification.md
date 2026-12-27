# DC-03B independent review and acceptance

## Final independent review reproduction

| Finding | Reviewed `ebc6e508` | Remediation and regression coverage |
| --- | --- | --- |
| R1. Bridge v1 | The 11,023 lb Express Parcels response without `handling_form` became one operational unit. The B738F could load 0 lb. | The same v1 response produces six PAC handling pieces and loads all 11,023 lb. The tests exercise explicit aggregate and fractional inputs, true indivisibility, special-handling and unsafe hold decisions, a lost claim acknowledgement, mixed Human and Otto releases, and one settlement and delivery acknowledgement per operation. |
| R2. Commercial review | Staff received HTTP 409, “This AWB already has a recorded reconciliation decision,” when dated entitlement followed an older `unpaid` review. | Approve a signed dry-run comparison and append a decision. Tests cover authorization, stale proposals, retries, original history, frozen and recognized records, human and Otto quotes, and a real Chromium preview and approval. |
| R3. Model-specific census | A valid `legacy_flight_price` record with zero AWB chargeable weight was reported as `frozen_terms_conflict`. | The audit accepts the flight contract and shows AWB recognition unavailable. Tests also cover positive tariff and agreed charges, verified zero, prior and pending recognition, genuine contradictions, and byte-for-byte preservation of the source during a read-only audit. |

Run `python tools/run_tests.py --no-ui dc03b_independent interline_network cargo_revenue dc03b_followup otto_cargo_consolidation finance_reporting staff_role_management` and `python tools/run_tests.py --ui-only dc03b_browser cargo_revenue_browser`. The legacy Bridge regression uses the protocol's actual `lb`, `pcs`, descriptions and handling codes. The worker and schema were checked against the upstream Bridge v1 repository and the phpVMS integration. [Bridge v1 worker and contract](https://github.com/joemcf09/interline-bridge/tree/4e03c090729cfc2dd78e449d500b37111dd432cc)

| Requirement | Implementation and verification |
| --- | --- |
| Legacy AWB reservation continuity | Existing reservation reads and amendments retain `source_awb`. Only a retained native-order association accepts a provisional unit AWB. The focused fixture reconstructs the booked dispatch and exercises the ACARS OFP replacement handler. It also records the actual arrival and verifies idempotent legacy settlement. Cargo Folder, DC-FIN-01, and Otto suites provide human and Otto operating parity. |
| Legacy Interline handling | The 11,023 lb fixture exercises the original single-piece incompatibility and the approved breakdown into measured handling units. The test checks unchanged partner receipt and frozen tariff, a successful repack, idempotent approval, and protected reversal refusal. Arrival history, commercial recognition and partner control can block repair. |
| Staff and Finance permissions | The app delegates financial visibility to the Finance ledger capability and financial export to the export capability. Tests cover an ordinary pilot, cargo management, Staff Observer, Finance with and without export, Full Staff, CEO and Site Administrator. |
| Historical integrity | Audit correlates booking, PIREP and Otto manifests by shipment ID and AWB, tracks conflicts on both affected records, checks recorded quantities against unit and offload evidence, and flags missing movements and unsupported or duplicate financial recognition. Bridge receipts, handoffs and recovery receipts remain retained evidence. The focused historical test verifies that the audit leaves the database unchanged. |
| Commercial completeness | Native, legacy, Interline, recovered, previously recognized and explicitly zero-charge AWBs use the shared commercial dispositions. Human booking and PIREP, Otto review and Priorities, Flight History and Finance show incomplete or deferred coverage. Test fixtures cover direct and partial carriage, mixed human/Otto sectors, multiple technical and unloading stops, continuation rollback, consolidation, road delivery, equipment, and empty positioning. An older Interline `unpaid` review cannot establish pricing. |
| Performance | The benchmark exercises allocation, manifest generation, Otto review, Staff audit and CSV while stocking, Otto dispatch and settlement, Bridge, human booking and PIREP workers compete for writes. |
| Operational safety | The migrations add diagnostic and repair records. The operator guide covers backup, dry run, explicit approval, retry, reversal and rollback. Temporary scans and tests use isolated data. |
| Production observations | PAC1471 901-29148254, KDFW–PANC, N765PC, 41,299 lb and 381 pieces remains unverified in production. The two Interline AWBs and six Otto operations remain unverified individually. The [reconciliation report](commercial-reconciliation.md) retains each case and its evidence requirements. |

## Representative inventory benchmark

Run `python tools/benchmark_dc03b.py 1000 --output benchmark-1000.json` and repeat with 10000 and 50000. Add `--without-audit` for the worker-only control. The isolated dataset includes six stations, older incompatible AWBs ahead of loadable freight, fractional weights, mixed custody, frozen Interline terms, reservations and historical deliveries. The workload uses normal API, background stocking, Otto and PIREP paths with a simulated partner connection. The benchmark reports retries separately, including a rerun after a SQLite lock response. Its writes target only its temporary database.

| Seeded AWBs | Allocate ms | Human manifest ms | Otto review ms | Snapshot ms | Staff audit ms | Inventory CSV ms | Peak RSS MiB | Busy writer probes |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 40.8 | 1.9 | 21.4 | 15.1 | 292.0 | 7.7 | 106.3 | 2/12 |
| 10,000 | 86.4 | 2.4 | 25.9 | 47.2 | 1,351.5 | 23.0 | 140.3 | 1/23 |
| 50,000 | 355.2 | 2.2 | 42.9 | 435.9 | 7,670.6 | 188.4 | 227.6 | 12/29 |

The same 12 AWBs were selected beyond the original 100-candidate window. The 50,000-AWB allocation stayed near the earlier 0.38–0.43 s, compared with 9.13 s before exact transfer-packing optimization. The earlier audit measured 19.76–31.70 s. The new audit uses a bounded SQLite snapshot, inspects the private copy, and publishes prepared results in a short retryable transaction. A timed-out scan leaves the last completed results available. Inventory and Otto History read their CSV rows before formatting or streaming them.

All workflows completed at 50,000 AWBs. The measured run took 1.74 s for stocking, 1.95 s for Otto settlement across four passes, 5.28 s for a concurrent Otto dispatch, 1.91 s for simulated Interline sync, 7.13 s for human booking and 157 ms for PIREP filing and approval. The audit's publication SQL took 30 ms after acquiring the writer. The two CSV exports had no timed-out probes. The audit-free control also encountered writer contention. Some test runs included overlapping verification processes so the timings are observations from this host.

Writer contention remains a **staging acceptance blocker**. Most timed-out probes in the 50,000-AWB audit started during inspection on the private copy, when the live database had no audit reader. The owner replay must measure production-shaped database size, capture and publication latency, and peak memory, and verify that normal human, Otto and Bridge operations stay within the agreed limits under load. The synthetic runs establish neither a production lock budget nor service throughput.

The independent-review replay used the same 69 MiB, 50,000-AWB workload. All three successful runs selected the same 12 AWBs. Two additional baseline audits returned HTTP 503 after approximately 9 seconds while trying to publish.

| Version | Allocation ms | Audit s | Inventory CSV ms | Stocking s | Otto settlement s | Otto dispatch s | Bridge s | Human booking s | PIREP ms | Timed-out writer probes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `ebc6e508` | 386.0 | 4.19 | 85.2 | 1.55 | 0.10 | 1.63 | 1.56 | 1.55 | 148 | 2/82 |
| Remediation | 317.3 | 4.00 | 93.6 | 1.24 | 1.27 | 0.07 | 1.83 | 1.35 | 129 | 2/87 |
| Remediation repeat | 419.8 | 12.03 | 92.5 | 1.44 | 1.55 | 10.15 | 11.92 | 1.52 | 169 | 21/33 |

Allocation remained within the previous observed range. Writer waits and publication still varied materially. In the remediation repeat, findings publication SQL took 5.05 seconds, and Bridge synchronization needed a retry. All named workflows completed in both remediation runs. The production-shaped staging concurrency gate remains open.

## DC-04 squash sequence

After acceptance, squash #237 first, reconcile #238 against that main, and then proceed with FIN-03. The rehearsal used the #238 head `e50c090` and a local synthetic #237 squash. The content conflicts remain in `cargo_orders.py` and `dispatch.py`. The candidate also combines the automatically merged paths below.

| Shared path | Reconciliation after the #237 squash |
| --- | --- |
| `cargo_orders.py` | In `make_order`, keep the unconditional `_rewrite_awbs` and `cargo_manifest.problem` sequence and retain DC-04 commodity selection, packaging and `non_commercial` handling. Then run DC-04 commodity metadata and `cargo_tariffs.freeze` inside `if admission:` on the validated `data`, within the admission transaction. Read `awb_doc` from `data` after freezing and keep the tariff and commodity options on the stocking call chain. |
| `dispatch.py` | Keep both imports in the conflict hunk. Use `commodity_catalog` for new inventory and `cargo_manifest` for exact transfer-unit packing. Keep every source AWB, shipment ID, measured quantity and piece count across packing and offload. Apply equipment position metadata to newly generated equipment only. |
| `app.py` | Keep DC-04's feature defaults and access checks alongside #237's shared cargo commercial preparation, existing authorization, and actual PIREP accounting. |
| `shipments.py` | Keep new commodity profile and export-document features for newly generated shipments. For transfers, preserve original AWB and frozen commercial fields and use the verified packed quantity. |
| `static/app/09k-cargo.js` | Preserve the DC-04 commercial lanes display and DC-03B’s per-AWB reconciliation statuses and Finance visibility. |
| `tests/test_cargo_background.py`, `tools/cargo_capacity_replay.py` | Keep DC-04’s SQLite startup polling and replay context isolation alongside the existing cargo background and exact capacity checks. |

DC-04 `cargo_tariffs.freeze` already uses `cargo_revenue.frozen_terms` and `remember`. Feed it the prospectively agreed inputs once at intake, including the explicit zero for verified internal equipment. Use `cargo_revenue` dispositions and amounts in all downstream previews, priorities, and reporting. An unresolved AWB remains unknown even when separately recorded flight-contract revenue is known. On the integrated candidate run both DC-03B and DC-04 backend and browser scenarios covering same-order rebooking, fractional transfers with offloads, a new commodity tariff unchanged after a policy edit, reciprocal and unknown Interline treatment, zero-charge equipment, and technical-stop recognition. Then run the full PR checks before accepting #238.

## Acceptance gates

| Decision | Recommendation | Gate |
| --- | --- | --- |
| Code-level merge | GO once the exact final hosted checks are green | Verified against current upstream main and independently mergeable. |
| Owner staging acceptance | CONDITIONAL GO | Owner sign-off and a representative isolated staging replay remain required, including concurrent writes during the large audit. |
| Production deployment | NO-GO | Owner staging acceptance and a production snapshot audit of the outstanding cargo cases are required. |
| Production data remediation | NO-GO | Individual retained evidence, an approved dry-run comparison and explicit owner authorization are required. Historical financial changes require separate reconciliation. |

## PAC-INT-03 follow-up

Routine stock polls now read the committed stock clock before attempting to
acquire SQLite's writer. A poll with no work due exits from that snapshot. A
due poll still obtains the writer and rechecks configuration and time before
touching stock. Forced refreshes use the existing guarded transaction. The
reader does not change the stock clock, reservations, or commercial terms.

In a disposable comparison with an unrelated writer held open, the previous
integrated revision returned a busy result on all 15 idle polls. Its median
and p95 were 523 ms and 544 ms. The revised code returned the ordinary
zero-work result on all 15 polls, with a 3.18 ms median and 15.01 ms p95.
These measurements cover idle polls. The large, due stocking and audit
workload remains a staging acceptance gate.

The focused standalone run passed the background worker, revenue settlement,
manifest, follow-up, and independent reconciliation test files. The new
background check keeps an unrelated writer open while exercising the idle poll.

## PAC-INT-03A SQLite follow-up

Bridge refresh commits the inbound network cache before reading the schedule or
calling the partner. The outbound receipt is written after acknowledgment. Empty
intake and handoff polls skip the writer, and a nonempty handoff selection is
bounded and rechecked while claiming it. A failed step rolls back before the
worker runs the next step. Coverage acquires an independent SQLite writer
inside the schedule and partner calls.

Otto dispatch and positioning and due cargo stocking read aircraft weight
history through the caller's existing connection. This avoids a second reader
waiting behind a writer that needs the caller's read snapshot to close. An
isolated dispatch regression covers pilot-specific and fleet-wide lookups.

Cargo expiry skips orders with one valid, still-current deadline in the first
receipt. Ambiguous, invalid and legacy deadlines still receive the existing
eligibility, custody and commercial checks. The regression covers the exact
grace boundary, duplicate JSON keys, malformed receipts and legacy fallback.
The earlier idle-stock fast path is still exercised by the background suite.

Retain representative staging acceptance for SQLite contention, cold Staff
reporting and audit publication under simultaneous operational traffic. Use the
rollback journal configuration currently deployed, and verify preservation of
previous findings after an audit times out.
