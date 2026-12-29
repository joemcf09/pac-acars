# DC-04L Verified Bulk Legacy Cargo Reconciliation

## Production findings from the December 29 diagnostic capture

The owner-supplied ADM-02 Cargo Integrity export was captured on **2026-12-29 at 00:53:12 UTC**. The supplied ZIP passed all payload SHA-256 checks, SQLite quick check and manifest row-count verification. The untouched archive and its private extraction were kept outside the repository. The manifest, custody, integrity and schema audits ran read-only.

All 867 AWBs from the earlier Cargo Integrity CSV are present among the projected shipment and retained manifest records. The match uses the AWB number because shipment and pilot identifiers are pseudonymized in the diagnostic capture. The two provisional-booking findings identify the same **507 booked AWBs, 8,080,490 lb and 42 stations**, with no change in their recorded stations or individual weights.

| Station | Unresolved AWBs | Unresolved booked (lb) | Physical (lb) | Available (lb) | Reserved (lb) | Admission headroom (lb) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| LIMC | 89 | 1,511,756 | 1,770,268 | 96,512 | 1,673,756 | 0 |
| HAAB | 18 | 379,500 | 453,280 | 73,780 | 379,500 | 0 |
| KSJC | 16 | 317,000 | 317,000 | 0 | 317,000 | 0 |
| EGKK | 12 | 275,800 | 275,800 | 0 | 275,800 | 0 |
| YBBN | 15 | 156,000 | 156,000 | 0 | 156,000 | 56,500 |
| KONT | 4 | 148,960 | 331,680 | 182,720 | 148,960 | 0 |
| EDDP | 10 | 92,620 | 295,390 | 202,770 | 92,620 | 0 |
| **Total** | **164** | **2,881,636** | **3,599,418** | **555,782** | **3,043,636** | **56,500** |

The latest physical-minus-available balance reconciles exactly to booked weight at every station. LIMC includes **five AWBs on an active manifest weighing 162,000 lb** in addition to the 89 unresolved AWBs. The earlier combined discrepancy was 2,881,656 lb. It exceeded this unresolved cohort by 20 lb at LIMC. The original dated station itemization is still needed to explain those 20 lb. The latest stock figures include the active manifest and do not reproduce the earlier snapshot's LIMC physical total. The seven stations contain no observed retained-aircraft, arrival-settling or partner-waiting weight at capture. See [DC-04I custody audit](../dc-04i/audit.md).

| Separate production priority | Capture evidence | Disposition |
| --- | --- | --- |
| Five booked after completed operations, 52,530 lb | Two accepted, non-demo PIREPs share the exact booking identities. Their retained manifests and arrival records identify other AWBs. None of the five has an arrival or a recognized commercial effect tied to that AWB. | Protect all five. The filings establish that the flights operated. The evidence does not support assigning those arrivals or settlement to the five AWBs. |
| Six missing shipments behind current Human manifests, 132,500 lb | Retained current manifests show five lines at KMIA and one at LIMC. None has a projected shipment ID or a stored match by AWB number. These two bookings contain no matching ACARS checkpoint or retained release-start marker. | Protect the bookings and manifest history. Verify the original dispatch and collection evidence before deciding custody. Do not recreate shipments from manifest weight. |
| 259 historical Human PIREP manifest entries with missing shipment rows | 3,568,792 lb of affected manifest weight, separate from physical warehouse stock. | Preserve historical reports and manifests. Investigate missing identities separately. |
| 13 retained unsupported-recognition flags | $395,115.61 in recognized amounts on the flagged rows, consistent with the earlier CSV. | Retain the existing accounting records. Inspect original settlement evidence before considering any accounting action. |

The diagnostic projection pseudonymizes the same source AWB differently in some column and nested JSON representations. It also projects the declared unit list differently from the position identifiers in the unit detail rows. The projected manifest audit therefore reports additional identity and position discrepancies. Its broad manifest-conflict counts cannot be used as production defect totals. The 507-booked cohort was cross-checked against the earlier operational CSV and against the underlying projected booking and movement rows. The archive has a diagnostic marker and is intentionally unsuitable for restoration. The source-version field is a hint and does not authenticate the exact deployed version.

## Booking lifecycle investigation

The 507 AWBs span 110 original booking identities and 15 pilot pseudonyms. The snapshot retains exact archived booking identities for 66 of those bookings, covering 286 AWBs. A later booking identity is visible for the same pilot on 108 of the 110 groups, covering 495 AWBs. All 507 were created between November 8 and December 23, before the DC-01 merge. Each is still at origin with a matching original booking movement and no transfer reservation. Each has only that provisional booking movement in the capture. None has a joined exact PIREP, active owning booking, checkpoint, cancellation, onward movement, terms, recognized amount or partner evidence.

The pre-DC-01 booking code in the parent of `849854f` allowed a booking update to replace an older booking identity without closing its cargo. Its cancellation helper also selected only explicit transfer reservations by `reserved_booking_key`, which excluded the provisional records in this cohort. Those paths explain how pre-DC-01 bookings could leave cargo booked at origin with neither a current owner nor a cancellation movement. The timestamps and later bookings support that explanation. A later booking, an archived booking header and an absent arrival still do not establish whether an individual AWB was explicitly cancelled before collection. The observed evidence does not establish a migration as the source of the records.

DC-01 calls the cancellation lifecycle before replacing a booking and includes provisional AWBs in full cancellation. DC-04L preserves the cancelling owner when freight cannot be safely released and rolls back a failed automated SOC expiry. The shared human and Otto arrival path rejects an incomplete owned manifest. Manual PIREP completion checks custody before closing the booking. Ordinary settled manifests and technical stops still use the existing arrival lifecycle, including reassignment to the rotation owner.

## Administrative Legacy Withdrawal

The 507 orphaned AWBs still lack the evidence required for the ordinary verified cancellation or restoration rules. Administrative Legacy Withdrawal is a separate action for legacy provisional booking cargo with verified absence of active custody, transport and financial commitments. The administrator acknowledges that historical cancellation evidence may be unavailable. Matching an archived booking header is compatible with eligibility. A flight manifest, arrival, retained-aircraft marker, active booking or claim, partner obligation, commercial terms or recognition, or a pending settlement reference protects the AWB.

The December 29 snapshot returned **507 of 507 eligible orphaned AWBs across 42 stations**. The broader scan examined 521 current booked provisional candidates and excluded 14 weighing **349,530 lb**. Nine on current manifests account for 297,000 lb at LIMC and EGSS. The five completed-operation flags account for the remaining 52,530 lb at VHHH and KDTW. The six current manifest-only records and 259 historical missing rows remain unchanged and have no booked shipment to withdraw.

| Station | Eligible AWBs | Excluded AWBs | Physical occupancy before → after (lb) | Available freight (lb, unchanged) | Admission headroom before → after (lb) |
| --- | ---: | ---: | ---: | ---: | ---: |
| LIMC | 89 | 5 | 1,770,268 → 258,512 | 96,512 | 0 → 251,488 |
| HAAB | 18 | 0 | 453,280 → 73,780 | 73,780 | 0 → 138,720 |
| KSJC | 16 | 0 | 317,000 → 0 | 0 | 0 → 212,500 |
| EGKK | 12 | 0 | 275,800 → 0 | 0 | 0 → 212,500 |
| YBBN | 15 | 0 | 156,000 → 0 | 0 | 56,500 → 212,500 |
| KONT | 4 | 0 | 331,680 → 182,720 | 182,720 | 0 → 29,780 |
| EDDP | 10 | 0 | 295,390 → 202,770 | 202,770 | 0 → 9,730 |
| VHHH | 4 | 4 | 938,647 → 830,147 | 796,327 | 761,353 → 869,853 |
| EGSS | 0 | 4 | 149,335 → 149,335 | 9,871 | 63,165 → 63,165 |
| KDTW | 0 | 1 | 27,225 → 27,225 | 8,515 | 185,275 → 185,275 |

The isolated run used an untouched, checksum-verified baseline and a disposable copy that retained its diagnostic marker. The authorization was exercised on isolated metadata, with the signed cohort then passed to the same bounded revalidation and withdrawal engine. The copy emulated the production movement ID sequence, which is absent from the diagnostic projection. The website blocks execution against a diagnostic export.

The run completed in **21 transactions** of at most 25 AWBs. It removed **8,080,490 lb** of booked physical occupancy and conservative admission usage. Station ceilings yielded **6,101,637 lb** of additional admission headroom across the 42 affected stations. The 162,000 lb on LIMC's active manifest remained protected. All existing identities, original booking references, manifest rows, movements, shipment data, partner records and recorded financial rows compared exactly. The captured recognition total remained **$1,078,709.01**. The retained company ledger and wallet matched each row and total. The sanitized capture provides those financial projections and cannot attest to unrelated live treasury records. Retrying every batch added zero duplicate movements. The 507 new movements are labeled `LEGACY_ADMIN_WITHDRAWN`, with actor, time, operation, reason and eligibility evidence. The run left available freight unchanged and did not exercise normal replenishment. Production remained unchanged.

## Verification and recovery

| Result | Evidence and action |
| --- | --- |
| A · Verified withdrawal | The existing rule requires the exact original human booking identity, a matching first booking movement, explicit cancellation at origin for that identity and a custody history limited to booking and cancellation. The original AWB is withdrawn through the existing lifecycle. Its origin, destination, pieces, movements and identity are preserved. |
| B · Verified restoration | The existing rule requires a matching transfer booking, a recorded waiting state and confirmed cancellation, or an expired claim against available warehouse freight. A retained SOC cancellation joined through the original saved booking and exact transfer movement can supply independent evidence when there is no explicit transfer cancellation. The existing release lifecycle restores the recorded waiting state or clears the expired claim. |
| C · Completed-operation reconciliation | Requires an independently validated movement and settlement procedure. DC-04L provides no executable C action for the reported cases. |
| D · Already reconciled | Current retained evidence shows a valid record or no outstanding custody work. |
| E · Protected | Live bookings, retained manifests and aircraft cargo, pending arrival or settlement, partner commitments, frozen terms or recognized effects require their established custody or financial workflows. |
| F · Insufficient evidence | Missing or contradictory information, including a missing owner alone, requires more evidence. Preserve the AWB and its inventory record. |
| G · Administrative Legacy Withdrawal | Legacy provisional booking stock passes the administrative custody and finance checks. The CEO or Site Administrator signs off on the exact cohort and acknowledges the uncertainty of historical cancellation. |

In **Staff → Cargo & Commercial → Cargo Demand Management → Cargo Integrity**, verify checked findings across pages, every match in the applied filters, or current orphan-booking candidates. Review the group and its individual AWBs. Choose all verified AWBs for the action, restrict by station or select individual AWBs across pages. Compare station physical inventory, available freight, reserves and admission headroom. An expired claim may already count as available because the warehouse uses the expiry clock.

Only the active CEO or a Site Administrator can create and approve an operation from a current same-origin website session. The server stores the exact cohort, current values and movement proof. Confirmation identifies the action, count, weight and stations and requires an administrative reason. Approve each action separately within five minutes. For administrative withdrawal, select **Verify legacy withdrawal candidates**, review the eligible and excluded AWBs, choose **Administrative Legacy Withdrawal** and preview the eligible cohort. The signed preview binds the requesting administrator, exact AWB identities, evidence and expected station changes. Acknowledge that historical cancellation may be unavailable and give a reason before confirming. The same requesting account can resume after a browser or server interruption. Overlapping approvals cannot queue the same AWB. Every batch rechecks custody and evidence in the write transaction before using the existing repair service. Changed records are skipped with current evidence. Audit history and CSV export retain per-AWB comparisons and results. Pausing or cancelling stops pending work and preserves all committed batches. The workspace does not schedule automatic repairs.

## Owner acceptance

1. Preserve the December 29 baseline and station reports. The verified snapshot identifies the eligible cohort under the approved administrative policy. Current production records may have changed since capture.
2. Keep the PR in draft for owner acceptance. An operational staging copy, if used for further acceptance, must keep outbound integrations isolated. Run the custody and financial checks on that copy before comparing occupancy and headroom.
3. An authorized administrator initiates **Verify legacy withdrawal candidates** in live Cargo Integrity only after acceptance. Inspect exclusions and the current signed preview. Confirm the operation with an administrative reason and the historical-evidence acknowledgement. The execution checks each record again and skips any changed evidence.
4. Reconcile the resulting station occupancy, legitimate available freight, retained custody and financial rows. Keep the earlier 20 lb LIMC discrepancy and the five completed-operation and six active-manifest cases in their separate investigations.

## Isolated load and concurrency measurements

The synthetic WAL fixture contains 2,000 unrelated archived manifests and only independently verifiable candidate withdrawals. Each execution batch holds one write transaction for at most 25 AWBs. The browser yields for 75 ms after a commit, allowing operational writers to obtain the lock. These runs include server-side verification and publication, server-side preview, approval, persisted progress and revalidated repair. Approval queues exact candidate identities in a metadata transaction. It does not modify any AWB.

| Verified candidates | Verify and save (s) | Preview (s) | Approval (s) | Execute (s) | Batches | Median / maximum repair write lock (ms) | Peak process RSS (MiB) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 507 | 0.416 | 0.079 | 0.067 | 2.719 | 21 | 50.0 / 89.3 | 124.5 |
| 1,000 | 0.295 | 0.045 | 0.099 | 4.919 | 40 | 42.0 / 114.1 | 124.4 |
| 10,000 | 3.998 | 0.353 | 0.648 | 45.008 | 400 | 30.7 / 327.9 | 164.8 |

ACARS committed 61, 109 and 1,244 checkpoints respectively, with maximum end-to-end write times of 130, 171 and 595 ms. At 10,000 candidates Otto progressed two flights during verification and two more transitions during repair, in 40 and 100 ms respectively. The real stocking worker completed and recorded its visit clock during both phases in 89 and 16 ms respectively. This fixture produced zero new tenders. It exercises worker access and maintenance writes but leaves peak contention with a production stocking workload and a substantially larger archive for staging. The memory figure is whole-process peak RSS, including app startup and the seeded fixture. The repair lock measurement starts after acquiring the SQLite writer and ends after commit. Reproduce on Linux with `python tools/cargo_bulk_benchmark.py 507`, then 1000 and 10000.

The regression suite covers cargo custody protections, overlapping and expired approvals, conflicting concurrent custody evidence, bounded execution, a rolled-back batch, stale batch retry, partial cancellation, history and export, and cross-page approval in Chromium. Deployment makes verification available to its existing leadership roles. An active session, independent proof and explicit current approval remain necessary to change cargo.
