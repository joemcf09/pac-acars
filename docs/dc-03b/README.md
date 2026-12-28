# DC-03B manifest and revenue reconciliation

## PAC1471 investigation

Staff reported a 96,375 lb selected payload and 50% volume utilization for KDFW–PANC on N765PC, a 767-300F. Removing AWB 901-29148254 (express parcels, 41,299 lb, 381 pieces) let the release proceed. The AWB's stored unit payload, intake, custody, booking and movement records were unavailable. The aircraft and error observations therefore identify the reproduction target. The exact production cause remains open.

The code trace established several independent defects.

| Evidence | Failure | Correction |
| --- | --- | --- |
| Transfer packing introduced in e64c7bf calls `int()` for each source unit. DC-03 #231 added exact comparison to the database shipment total. DC-03A #236 inherits both. | Two valid units of 20,000.5 and 21,298.5 lb produce 41,298 lb on the old path from a 41,299 lb consignment. The selected total fails even when stored evidence agrees. | Sum and split decimal pounds without conversion or per-unit rounding. Use exact quantity comparisons before and after packing. Keep whole-piece allocation and existing payload, volume, position and main-deck limits. |
| The original transfer packer sized all chunks against the same maximum slot before consuming any slots. | A later chunk can require a position already consumed even when differently sized positions could take the remaining pieces. | Recalculate capacity after each assignment, preferring an existing slot that can carry the remaining unit intact. |
| Legacy native orders assigned a permanent AWB to the shipment while leaving unit AWBs at the provisional value. The old manifest writer also applied sequential AWB substitutions. | Unit identity can diverge from its parent. Repacking a legacy human transfer rewrote the station JSON, including the unit composition. | New orders use the permanent identity throughout. Existing pre-unified orders may retain their explicitly linked provisional unit alias. Rebookings retain warehouse evidence and keep each flight's assigned units on its release. |
| Bridge intake truncated weights, and its periodic legacy piece repair calculated a shipment-level minimum independently of each unit (for example, 2,001 + 1,999 lb produces 2 shipment pieces and 3 unit pieces). | Intake could lose fractions, and the periodic repair could record different piece counts without a reviewed correction. | Validate incoming quantities before claiming, preserve the received pounds and original partner piece count, and record the normalized handling count and intake policy in the receipt. Remove the periodic rewrite of existing manifests. |
| #232 installed a one-time backfill that used current settings when a legacy intake had local custody evidence but lacked dated commercial terms. Missing Interline estimates also returned zero. | Custody evidence alone cannot establish an historical tariff. A numeric zero can conceal unknown entitlement. | Remove startup reconstruction using current policy. Preserve already frozen terms and existing settlements. Per-AWB estimates show unknown when terms remain unresolved. |

The PAC1471-equivalent fixture uses the reported gross weight, pieces, aircraft type and route with synthetic unit weights. A separately corrupted 41,298 lb unit manifest reports the AWB and expected versus stored weight. Matching human and Otto selection paths exclude that shipment and a duplicate-unit fixture while packing valid freight normally.

## Audit and Staff workflow

Create an SQLite backup with the supported backup API so committed WAL data is included. Sanitize it through the approved export process. Preserve shipment and operation keys, quantities, custody status, station and UTC timing, movement events, booking reservations, Bridge IDs, terms and coverage. Redact credentials and personal details. Do the first run on isolated staging.

```sh
python tools/cargo_manifest_audit.py sanitized.sqlite \
  --captured-at '2026-12-27T04:00:00Z' \
  --json manifest-audit.json --csv affected-inventory.csv
```

Use the actual snapshot capture time. The CLI opens SQLite in read-only and query-only mode and runs one consistent read transaction. JSON includes all retained AWB rows and per-shipment identity, source, volume, chargeable weights, movements, linked flight and Bridge evidence, terms, reviews and settlement effects where present. CSV contains affected AWBs. The report counts every shipment row and also locates archived booking, PIREP and Otto manifests with no corresponding shipment row. Archive-only readings preserve exact references for owner review. The report includes affected weight once per AWB when quantities are supported, classifications, source and station totals, and missing evidence tables. Missing tables and unknown evidence remain visible. Dispatch validation and audit apply the same quantity checks.

In **Staff → Cargo Demand Management → Manifest integrity**, use **Run audit** to refresh the saved diagnostic display. Open the AWB for shipment details. Search by AWB or station and filter by classification and source. Sorting, paging and CSV export operate on the latest completed audit. Normal navigation reads the saved findings. On-demand Staff scans copy the live SQLite data into a temporary in-memory snapshot with short backup steps, inspect it, then publish compact findings in a separate transaction. The production database remains the only persistent store. Findings describe the audit's point in time and can become stale after stocking, movement or repair.

## Operator remediation

Work from a fresh backup and review on staging. A CEO or Site Administrator opens **Review a repair or reversal**, enters exact AWBs or the original operation ID, previews the changes, and approves the reviewed comparison. For direct use of the API, pass the signed-in website session and the confirmation value from `GET /api/staff/cargo-demand/integrity` as the `X-Cargo-Confirmation` header on `POST /api/staff/cargo-demand/integrity/repair`.

1. Submit `{"awbs":["901-…"]}` for a dry run covering up to 25 exact AWBs. Review the returned comparison. A proposal requires an unchanged local warehouse receipt or recovery receipt and independent agreement between its recorded measurements, the database fields and every unit. Only contradictory metadata fields can be corrected through this path.
2. After explicit approval, submit `{"apply":true,"operation":"<new UUID>","approved":[...]}` with exactly the reviewed comparison. A changed row, commitment or batch member that needs review rejects the entire batch. Retrying the same request with its operation ID returns the recorded outcome.
3. Re-run the audit and compare the affected AWBs. Record the operation ID in the work log. The repair journal contains the author, timestamps, and before-and-after fields. Claims, bookings, in-transit or settling commitments, partner or contract freight, closed shipments, and records with commercial obligations or effects require separate review.
4. For reversal, submit `{"reverse":"<original operation UUID>"}` for a dry run, review the comparison, then submit it as `approved` with `apply:true`, the original `reverse` value and a fresh operation UUID. If the AWB has moved, changed or acquired a commitment or financial evidence, stop and reconcile against the preserved backup and movement history with the owner.

The current migration adds audit display tables and an append-only repair journal to the existing SQLite database. Take the SQLite backup before upgrade and before any approved repair. To roll back the application, restore the prior application build. For an individual approved repair, use the recorded reversal while the evidence remains current. Use a database restore only after freezing writes and accounting for post-backup operations with the owner. Retain the diagnosis exports and repair journal for comparison. Deployment and release acceptance require the owner's decision.

## Interline handling reviews

A unit too heavy for the remaining positions is an aircraft loading constraint. It can occur on a valid manifest. The audit flags a single heavy Interline piece with unresolved handling evidence for review and retains the partner-declared count. The intake policy below governs new Bridge receipts.

An administrator can preview an evidence-backed handling correction through the same repair endpoint by supplying `handling_evidence` keyed by the selected AWB. Each entry contains a `reference` to retained partner breakdown documentation and a `units` array with independently measured `weight_lbs` and `pieces` for each unit. Example quantities for a verified 11,023 lb aggregate are 6,000 lb across three handling pieces and 5,023 lb across three handling pieces. Approval uses the returned comparison exactly. The original Bridge and receipt values and frozen terms remain intact. The journal separately records the approved evidence and unit quantities.

The record must still be in confirmed local custody at its receipt station, with the original partner count supported, no intervening movements or claims, and no commercial review or recognized amounts. Special handling, known indivisibility, conflicting evidence and committed freight require separate review. Use a suitable aircraft when the retained single piece is valid. Finance authorization controls disclosure of recognized amounts and detailed commercial findings. Standard cargo access continues to provide operational findings and export. Restricted CSV fields require Finance ledger access and the Finance export grant, or authority already provided to the CEO and Site Administrators.

## Bridge v1 handling at intake

Bridge v1 supplies `lb`, `pcs`, `description`, `shc` and optional notes. Its worker rounds new postings to integer pounds. PAC preserves the exact received quantity when the source supports fractional pounds. The partner's reference, declared count and custody are retained independently from PAC's handling count.

PAC can normalize a documented aggregate or a clearly labelled legacy parcel consolidation at intake. The legacy labels are Express parcels, Consolidated express parcels, Parcel consolidation and Consolidated parcels. Legacy normalization requires no handling note and only ordinary general, courier or e-commerce handling codes. Known indivisibility and special-handling instructions keep the shipment intact. Known outsized freight requires dimensions and equipment review before claim. Dangerous goods without supporting documentation require manual review. Cases in which no scheduled aircraft can carry the retained units on every leg are left available on the Bridge. In Staff → Interline Bridge, open **Inbound freight requiring handling review** to see the reference, lane and next action. Confirm the partner's unit breakdown and dimensions or arrange suitable equipment before carriage. The check evaluates the published fleet and load positions, so actual dispatch still checks aircraft and capacity for its release.

An existing PAC receipt retains its recorded units. If a claim was sent and the acknowledgement was lost, PAC retries against the same Bridge reference and uses the returned custody record. If the Bridge returns different handling evidence that fails preflight after claim, the durable queue is retained for Staff custody review. That freight is unavailable for dispatch until reconciled.

## Commercial review supersession

The CEO or a Site Administrator opens **Commercial accounting** on an eligible warehouse AWB, selects the new disposition, and supplies the retained evidence reference and reason. Enter verified remaining USD only for a charge or partial recognition. Select **Preview decision** and compare the effective decision and evidence with the proposal, then choose **Approve decision**. The preview is bound to the same signed-in reviewer, AWB, custody state and version of the current decision. If evidence or a commitment changes, load a fresh comparison. Retrying the same approved comparison keeps a single decision. The effective decision and chronological history remain visible together.

Claims, active manifests, customer commitments, pending PIREPs, frozen terms, and existing recognition effects stay protected. These decisions establish prospective handling of commercial entitlement. Historical financial adjustments require their separate case evidence and owner approval. Legacy flight contracts can have flight-level revenue with AWB recognition unavailable. Audit, shipment details and Staff Finance keep this allocation status separate from verified zero, unresolved entitlement and deferred recognition.

## Readiness

See the [review and acceptance matrix](review-and-verification.md) for the separate code, staging, deployment and production remediation recommendations.
