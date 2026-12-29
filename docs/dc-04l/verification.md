# DC-04L Verified Bulk Legacy Cargo Reconciliation

## Production findings

The owner-provided Cargo Integrity export contains 867 distinct shipment identities and AWB numbers, with 522 classified Protected and 345 Historical. The 507 unresolved `BOOKED` records span 42 stations and weigh 8,080,490 lb. Every one is tagged Human or legacy and has both `booked_without_owning_booking` and `provisional_booking_origin_record`. The verified-recovery field is empty for all 867 records. The unresolved cohort has no positive recognized amount in the CSV.

| Station | Unresolved AWBs | Booked weight (lb) | Previously reported physical less waiting (lb) |
| --- | ---: | ---: | ---: |
| LIMC | 89 | 1,511,756 | 1,511,776 |
| HAAB | 18 | 379,500 | 379,500 |
| KSJC | 16 | 317,000 | 317,000 |
| EGKK | 12 | 275,800 | See combined total |
| YBBN | 15 | 156,000 | See combined total |
| KONT | 4 | 148,960 | 148,960 |
| EDDP | 10 | 92,620 | 92,620 |
| **Total** | **164** | **2,881,636** | **2,881,656** |

The documented five station figures and the owner-provided seven-station total leave 431,800 lb for EGKK and YBBN together. Their CSV weights sum to the same 431,800 lb. The remaining 20 lb is at LIMC. Its cause requires the original dated inventory and custody records. This reconciliation identifies the inventory state accounting for the reported gap. Actual recoverable headroom depends on individual custody findings and the inventory ceiling in force. See [DC-04I custody audit](../dc-04i/audit.md).

| Separate production priority | Count | Recorded evidence | Disposition pending authorized evidence |
| --- | ---: | --- | --- |
| Booked after an apparent completed operation | 5 | 52,530 lb gross. Four AWBs at VHHH, one at KDTW. | Keep protected. Match accepted flight, archived release, exact AWB movement or retained custody, and settlement before prescribing recovery. |
| Missing shipment behind a Human booking manifest | 6 | 132,500 lb of affected manifest weight. Five at KMIA, one at LIMC. | Keep the existing booking and manifest protected. Inspect the actual release, booking history and movement records. |
| Historical Human PIREP manifest with a missing shipment | 259 | 3,568,792 lb of affected manifest weight. | Retain reports and manifests for separate historical reconciliation. |
| Unsupported recognition flag | 13 | 267,320 lb gross, with $395,115.61 reported as recognized on the flagged rows. | Verify settled operations, coverage and ledger references through accounting review. |

These priority cohorts describe CSV findings. They must be joined by exact identity before combining totals. A historical operation label records a candidate link and requires accepted-flight and movement evidence. Archived manifest weights are reported separately from current inventory. The CSV lacks original booking identity, collection and cancellation history, archived transport details and capture metadata. Until the matching owner-authorized ADM-02 Cargo Integrity export is available, **zero production AWBs are verified for withdrawal, restoration or completed-operation reconciliation**. All 507 unresolved records retain their current protection. No production before-and-after, recoverable capacity, restored inventory or treasury effect has been measured.

## Booking lifecycle investigation

The pre-DC-01 human booking-replacement path upserted the pilot's booking row after registering replacement cargo. In the parent of commit `849854f`, an older booking identity could disappear without first closing its cargo. The earliest booking implementation also replaced and deleted booking rows directly. The DC-01 replacement path calls the cancellation lifecycle within the same writer transaction before establishing the new booking. This history identifies a mechanism consistent with the audit. Attribution for any specific production AWB requires its exact original booking identity and timeline.

Current cancellation deliberately leaves freight untouched when another manifest or partner custody blocks release. DC-04L now keeps the cancelling booking owner when freight remains booked to it and rolls back attempted releases for a failed automated SOC expiry. The shared human and Otto arrival path rejects settlement when an owned AWB is missing from the arrival manifest. Manual PIREP completion also checks before closing the booking. Ordinary settled manifests and technical stops still use the existing arrival lifecycle, including reassignment to the rotation owner. Targeted tests demonstrate that a booking with conflicting custody cannot strand additional freight, and that an arrival with an incomplete owned manifest cannot produce partial cargo movements. A production historical root cause remains open for all 507 CSV entries.

## Verification and recovery

| Result | Evidence and action |
| --- | --- |
| A · Verified withdrawal | The existing rule requires the exact original human booking identity, a matching first booking movement, explicit cancellation at origin for that identity and a custody history limited to booking and cancellation. The original AWB is withdrawn through the existing lifecycle. Its origin, destination, pieces, movements and identity are preserved. |
| B · Verified restoration | The existing rule requires a matching transfer booking, a recorded waiting state and confirmed cancellation, or an expired claim against available warehouse freight. A retained SOC cancellation joined through the original saved booking and exact transfer movement can supply independent evidence when there is no explicit transfer cancellation. The existing release lifecycle restores the recorded waiting state or clears the expired claim. |
| C · Completed-operation reconciliation | Requires an independently validated movement and settlement procedure. DC-04L provides no executable C action for the reported cases. |
| D · Already reconciled | Current retained evidence shows a valid record or no outstanding custody work. |
| E · Protected | Live bookings, retained manifests and aircraft cargo, pending arrival or settlement, partner commitments, frozen terms or recognized effects require their established custody or financial workflows. |
| F · Insufficient evidence | Missing or contradictory information, including a missing owner alone, requires more evidence. Preserve the AWB and its inventory record. |

In **Staff → Cargo & Commercial → Cargo Demand Management → Cargo Integrity**, verify checked findings across pages, every match in the applied filters, or current orphan-booking candidates. Review the group and its individual AWBs. Choose all verified AWBs for the action, restrict by station or select individual AWBs across pages. Compare station physical inventory, available freight, reserves and admission headroom. An expired claim may already count as available because the warehouse uses the expiry clock.

Only the active CEO or a Site Administrator can create and approve an operation from a current same-origin website session. The server stores the exact cohort, current values and movement proof. Confirmation identifies the action, count, weight and stations and requires an administrative reason. Confirm withdrawal and restoration separately. Approve within five minutes. The same requesting account can resume after a browser or server interruption. Overlapping approvals cannot queue the same AWB. Every batch rechecks custody and evidence in the write transaction before using the existing repair service. Changed records are skipped with current evidence. Audit history and CSV export retain per-AWB comparisons and results. Pausing or cancelling stops pending work and preserves all committed batches. The workspace does not schedule automatic repairs.

## Owner staging acceptance

1. Obtain an owner-authorized Cargo Integrity ZIP with matching CSV capture metadata. Keep the archive and supplied CSV unchanged. Verify the manifest checksums, capture time and evidence coverage on a private copy. Use the prepared commands in the [ADM-02 read-only procedure](../adm-02/diagnostic-snapshots.md).
2. Reconcile each AWB and the seven warehouses using the retained booking, cancellation, archive, PIREP, Otto, SOC, movement, partner and commercial records. An ADM-02 diagnostic projection is suitable for investigation. Repair testing requires a separate owner-authorized operational staging clone that retains the required evidence and applicable settings.
3. Prevent outbound integration from staging. Run the read-only manifest, custody, integrity and schema audits before testing. Record AWB identities and movement history, physical and conservative admission stock, native and commercial admission headroom, availability, reservations, retained aircraft and partner custody, historical cargo, commercial terms and effects, wallet and treasury balances.
4. Use Bulk Reconciliation to preview one operation for each verified recovery type. Review A and B separately. Leave E and F protected. For the five completed-operation and six active-manifest cases, inspect the primary evidence separately and withhold any accounting change. Recreate neither historical cargo nor missing current shipment rows from manifest weight alone.
5. On the staging clone, exercise bounded execution, concurrency with active pilot and Otto custody, pause, resumption and partial cancellation. Compare the before-and-after audits with the committed changes and reconcile every AWB, signed occupancy delta and ledger amount. Confirm the 20 lb LIMC difference against equivalent dated warehouse figures. If the necessary evidence or the expected financial balance is missing, retain protection and record the discrepancy.

The draft is a candidate for staging validation. **NO-GO for production reconciliation** until the owner-authorized evidence and staging acceptance are complete. The production cohort remains protected.

## Isolated load and concurrency measurements

The synthetic WAL fixture contains 2,000 unrelated archived manifests and only independently verifiable candidate withdrawals. Each execution batch holds one write transaction for at most 25 AWBs. The browser yields for 75 ms after a commit, allowing operational writers to obtain the lock. These runs include server-side verification and publication, server-side preview, approval, persisted progress and revalidated repair. Approval queues exact candidate identities in a metadata transaction. It does not modify any AWB.

| Verified candidates | Verify and save (s) | Preview (s) | Approval (s) | Execute (s) | Batches | Median / maximum repair write lock (ms) | Peak process RSS (MiB) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 507 | 0.416 | 0.079 | 0.067 | 2.719 | 21 | 50.0 / 89.3 | 124.5 |
| 1,000 | 0.295 | 0.045 | 0.099 | 4.919 | 40 | 42.0 / 114.1 | 124.4 |
| 10,000 | 3.998 | 0.353 | 0.648 | 45.008 | 400 | 30.7 / 327.9 | 164.8 |

ACARS committed 61, 109 and 1,244 checkpoints respectively, with maximum end-to-end write times of 130, 171 and 595 ms. At 10,000 candidates Otto progressed two flights during verification and two more transitions during repair, in 40 and 100 ms respectively. The real stocking worker completed and recorded its visit clock during both phases in 89 and 16 ms respectively. This fixture produced zero new tenders. It exercises worker access and maintenance writes but leaves peak contention with a production stocking workload and a substantially larger archive for staging. The memory figure is whole-process peak RSS, including app startup and the seeded fixture. The repair lock measurement starts after acquiring the SQLite writer and ends after commit. Reproduce on Linux with `python tools/cargo_bulk_benchmark.py 507`, then 1000 and 10000.

The regression suite covers cargo custody protections, overlapping and expired approvals, conflicting concurrent custody evidence, bounded execution, a rolled-back batch, stale batch retry, partial cancellation, history and export, and cross-page approval in Chromium. Deployment makes verification available to its existing leadership roles. An active session, independent proof and explicit current approval remain necessary to change cargo.
