# DC-04I/J verification and owner staging acceptance

## Evidence and repair policy

Cargo Demand Management → Cargo Integrity uses the existing audit and manifests. A scan reads a consistent SQLite copy and publishes diagnostic rows. It does not mutate shipment custody or financial records. Authorized Staff can search and filter the findings, page through records, inspect archived and current movement evidence and export findings. Financial columns and financial findings follow the existing finance authorization. The CEO or an active Site Administrator can preview and confirm changes and see administrative repair history.

The supported custody recoveries are clearing a proven expired native claim, releasing a native transfer reservation after a verified cancellation to its recorded waiting state, and withdrawing a proven cancelled booking-origin provisional AWB. The latter preserves the AWB and its audit trail. Receipt-backed quantity corrections remain available under the existing evidence rules. Prior recognized effects, commercial review, partner obligations, retained manifests, unresolved history, active custody and frozen cargo commitments can block recovery. A missing booking alone does not prove abandonment. An aged booking with active tracking or a matching manifest remains protected.

The server issues a five-minute preview bound to the administrator and exact comparison. Confirmation requires an administrative reason. A maximum of 25 AWBs applies in one transaction after rechecking current custody, movement and archived evidence. Any discrepancy or failure rejects the whole batch. Before and after values are recorded in the existing administrative audit. Identical retries return the recorded outcome. Rejected previews have no custody effects. A discontinued claim or cancelled booking can only be allocated again through normal operations.

## Confirmed in isolated fixtures

| Case | Evidence and outcome |
| --- | --- |
| Expired claim marker | An elapsed claim on eligible native stock was cleared. The AWB, weight and accounts reconciled. |
| Verified cancelled transfer | The last custody movement and original reservation agreed on the owning booking. The existing lifecycle restored the recorded waiting state and retained the movements. |
| Verified provisional cancellation | An origin-only AWB with matching booking and cancellation evidence transitioned to withdrawn. Its identity and history were retained. |
| Valid aged human booking, filed report, Otto and technical-stop SOC | An active checkpoint, manifest, pending arrival or onboard evidence blocked custody recovery. A new booking made between preview and confirmation caused rejection. |
| Orphaned reservation, invalid route reference, external receipt or pending settlement | Retained evidence appears for manual review. Unmatched ownership, current partner state and missing archive evidence require operational verification. |
| Audit integrity | Unauthorized requests, unsigned or forged approvals, concurrent changes, archival evidence and a forced later-row failure were tested. The forced failure rolled back earlier changes. Exact repeats preserved the result. |

These fixtures confirm the behavior of the diagnostics and repairs. They do not establish that current production occupancy is incorrect. The [DC-04I report](../dc-04i/audit.md) retains the HAAB synthetic 23-record example and the known limitations of the PAC1002 and warehouse observations. No authorized staging snapshot was available for determining actual AWB-level causes at LIMC, HAAB, KONT, KSJC, EDDP, EGKK or YBBN. See the [final investigation and staging assessment](../dc-04i/final-acceptance.md).

## Owner staging procedure

1. Create an approved consistent SQLite backup with its capture timestamp and matching redacted settings. Preserve an untouched baseline, store generated AWB evidence privately, and use a clone for visual inspection and repair tests. Confirm the isolated application and workers use that clone. Disable `bridge_enabled`, remove provider credentials and isolate network egress before enabling staging workers. The staging banner alone does not isolate Interline. Use the [ADM-02 diagnostic export](https://github.com/joemcf09/pac-acars/pull/252) for read-only audits once it is accepted. Take a Cargo Integrity snapshot and verify its manifest and checksums before running the four offline tools in this draft. Follow the capture timestamp and review unavailable evidence before classifying findings. Use a separate approved staging clone for repair tests.
2. Record the baseline integrity check, AWB counts and weight, pending settlements, booked and expired claims, the treasury and commercial terms/effects. Run the offline reports from the PR checkout using the backup path and capture timestamp in UTC or with an explicit offset.

   ```bash
   python tools/cargo_schema_audit.py "$PAC_STAGING_BACKUP" --all > staging-schema.json
   python tools/cargo_inventory_audit.py "$PAC_STAGING_BACKUP" --as-of "$PAC_CAPTURE_TIME" \
     --settings "$PAC_STAGING_SETTINGS" --station LIMC --station HAAB --station KONT --station KSJC --station EDDP --station EGKK --station YBBN \
     > staging-custody.json
   python tools/cargo_manifest_audit.py "$PAC_STAGING_BACKUP" --captured-at "$PAC_CAPTURE_TIME" \
     --json staging-awbs.json --csv staging-findings.csv
   python tools/cargo_integrity.py "$PAC_STAGING_BACKUP" --snapshot-at "$PAC_CAPTURE_TIME" \
     --json staging-legacy.json
   ```

3. In Cargo Demand Management, inspect the AWBs in each custody category for those stations. Confirm physical pounds, admission headroom and waiting freight against Freight Opportunities. Match claims and manifests to their actual booking, tail, rotation or ACARS checkpoint. Check partner acknowledgements and pending human and Otto settlements with their operators. Escalate unresolved records for an owning-flight decision.
4. In the isolated clone, run Cargo Integrity as authorized Staff, check page and CSV results, and confirm observers cannot repair or see approval history. As CEO or Site Administrator, apply a single proven case with a reason. Compare before and after evidence, activity and available freight. Retry the same approval, then stage a new booking between preview and confirmation to confirm the stale request is rejected. Verify weights, AWB identity, frozen terms, recognized amounts, partner custody, treasury and flight pay across the check.
5. Restore a second isolated instance from the untouched backup and verify database integrity and the same pre-repair balances. Retain a private copy of the report, settings, capture time and owner decision. Production repair requires its own reviewed approval and current evidence.

## Performance and regression

- The original receipt/movement audit and the expanded audit were timed on the same synthetic 1,500-AWB corpus. The admitted gross weight was 61,948,500 lb. The current audit identified 472 repairable findings compared with 300 previously, including expired-claim findings and overlaps with receipt discrepancies. Fixture schema size was 1,843,200 bytes before lazy table creation in both builds. The populated database occupied 3,862,528 bytes in both.
- Cargo Python modules, warehouse, dispatch and shipment modules, the Staff cargo JavaScript and the cargo CLI utilities total 17,560 lines, up from 17,128. Three manifest readers now use one implementation, and the two diagnostic booking index implementations share one index. Runtime cargo modes and compatibility endpoints remain supported.
- In local runs alongside regression jobs, median read-only audit time was 109 ms before and 397 ms after. Reapplying migrations on the initialized fixture took 6 ms and 21 ms respectively. Backup-copy medians were 27 ms and 31 ms, with integrity and AWB weight checked after restore. A forced legacy stock cycle was approximately 1.00 s and 0.98 s. These shared-runner timings show added audit work. They are not production latency or a claim of faster stocking. No audit is scheduled in the worker. Existing staffing, booking and inventory query paths retain their execution schedules.
- The prior 32-day and 90-day matched replay evidence remains in [DC-04I verification](../dc-04i/verification.md). The final combined PR's check runs cover backend, Chromium, the Linux package and the Windows installer and ZIP on the published head.

## Roadmap proposal

Associate DC-04I Commercial Network Balance and Cargo Delivery Performance and DC-04J Cargo Integrity and Legacy Data Reconciliation with [draft PR #248](https://github.com/joemcf09/pac-acars/pull/248). Record the replay limitations under DC-04I, owner staging and repair acceptance under DC-04J, and add a separate future cutover decision gated by the [retirement assessment](legacy-retirement.md). Associate ADM-02 Diagnostic Snapshot Export and Database Storage Management with [PR #252](https://github.com/joemcf09/pac-acars/pull/252) and record owner acceptance as pending. Record the earlier DC-04K verification as historical evidence. The GitHub credential available in this workspace could not read or update the private PAC Roadmap project.

## After ADM-02 merges

Update this draft from upstream main using a merge commit. Keep the upstream exporter, reconcile shared route classifications and tests, and rerun the full regression and packaging checks. Test the reconciled draft against an authorized ADM-02 capture before completing DC-04I/J staging acceptance. The current draft retains the offline auditors, Cargo Integrity scan and repair paths, and the earlier replay and recovery evidence.
