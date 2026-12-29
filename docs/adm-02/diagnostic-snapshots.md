# ADM-02 diagnostic snapshots and database storage

## Staff workflow and authority

Open **Staff → Backups**, choose **Download Diagnostic Snapshot**, select a profile, then confirm. The browser saves the resulting ZIP. The page reports capture, sanitization, compression and delivery progress. Use **Analyze database storage** for the on-demand table and index report. The ordinary backup history shows retained backup storage alongside the current database file, WAL, shared-memory and journal sizes in binary units.

An eligible CEO or Site Administrator with a current website session can independently request any diagnostic profile. Each download requires same-origin validation and a short-lived signed confirmation bound to that account and session. The application checks authority again after preparation and streams the ZIP on the same authenticated POST. There is no retrieval URL, public file directory or queued-download credential. Full archive download and restoration use the established combined-authority policy. **Back up now** uses the existing server backup command for Site Administrators. [ADM-01 authorization review](../adm-01/authorization-audit.md) · [Diagnostic endpoints](../../diagnostic_backups.py)

## Evidence and omissions

| Profile | Included operational evidence |
| --- | --- |
| Cargo Integrity | AWB identity, movements, booking and reservation ownership, quantity and position evidence, approved manifest projections, human and Otto flight and rotation relationships, pending settlement and partner status, commercial terms and effects, selected ledger and wallet entries, cargo configuration history, and checked-in route and aircraft references. |
| General System Diagnostics | Projected flight, schedule, rotation, fleet and maintenance records, operational settings and route references. Use the Cargo Integrity profile when reconciling cargo obligations. |
| Finance Diagnostics | Dated Human, Otto and ferry amounts, ledger and wallet postings, fleet, schedule, cargo reporting and ACMI terms. Use it to replay the retained Finance metrics offline. Recorder payloads, account data and free text are excluded. The sanitized archive cannot reproduce the storage footprint or page-read latency of inline tracks. |

The exporter builds a new SQLite database from explicit schema, column and nested JSON allowlists. Account authenticator tables, password hashes, sessions, invitations, transport secrets, settings files, file attachments, recorder traces, personal names, free text and unrelated serialized records are excluded. Reviewed state values, stations, tail links, route fields, weights, time stamps and amount fields are retained. Operational AWB numbers remain readable. Per-export randomized pseudonyms preserve equality across permitted pilot, aircraft, flight and shipment relationships, and do not support comparison across separate archives. Required structure mismatches, malformed projected JSON and failed validation stop preparation. Optional omissions and unexpected projected shapes are reported in the manifest. [Projection rules](../../diagnostic_projection.py)

The private package contains `diagnostic.sqlite`, `settings.json`, `network.json` and `diagnostic-manifest.json`. The manifest includes the capture time, profile and projection version, SQLite schema version, source revision where detectable, sizes, permitted row counts, omissions, and SHA-256 checksums for all payload files. It identifies the package as **SANITIZED DIAGNOSTIC SNAPSHOT - NOT A PRODUCTION BACKUP**. Protected full restore requires its existing marker and a differently named operational database. A diagnostic archive is suitable for offline analysis rather than for launching PAC or validating authority in a restored service.

Cargo Integrity projection version 2 preserves structured ULD packing evidence. It includes source-group handling codes, packaging state, piece dimensions, equipment types, original cargo-position labels, recognized parcel template labels, structured DG entries, and saved ULD allocations and limits. Equipment identifiers remain pseudonymized. DG names, remarks, contact data and original documents still stay outside the snapshot. Version 1 archives cannot recover these fields. Choose a fresh Cargo Integrity export for ULD investigations and retain the actual AWB selection order separately for uncommitted previews.

The Cargo Integrity profile preserves booking and manifest identifiers for custody reconciliation. It reads the current upstream schema and does not need Cargo Integrity repair or recovery tables from PR #248. The manifest lists missing optional source tables, counts projected rows and notes rejected value shapes. The exporter neither fills gaps with inferred source records nor copies candidate repair history. Active worker observations, external acknowledgements absent from SQLite and archived fields outside the allowlist require separate evidence. Some older releases, unsupported state values or missing origin evidence can still leave findings unresolved. A checkpoint's presence indicates retained tracking evidence and cannot establish where a pilot or shipment is now. Verify the custody timeline and relevant Interline acknowledgements when the manifest lists omissions. PAC1002 needs retained evidence of the actual preliminary offers and rejection reasons. A final accepted manifest on its own cannot enumerate every AWB it declined.

### Custody audit commands

Run the commands from a checkout of [draft PR #248](https://github.com/joemcf09/pac-acars/pull/248), whose audit tools support the diagnostic marker. The ADM-02 exporter runs against upstream main without the commercial policy, warehouse custody, repair, or worker changes in the draft.

Retain the downloaded archive untouched and work against a separate, privately stored extraction. Verify each file against its checksum in `diagnostic-manifest.json` and set `PAC_CAPTURE_TIME` to its `captured_at` UTC value. Omit the station filter for the established seven-station list.

```bash
python tools/cargo_inventory_audit.py diagnostic.sqlite --as-of "$PAC_CAPTURE_TIME" --settings settings.json
python tools/cargo_manifest_audit.py diagnostic.sqlite --captured-at "$PAC_CAPTURE_TIME" --json awbs.json --csv findings.csv
python tools/cargo_integrity.py diagnostic.sqlite --snapshot-at "$PAC_CAPTURE_TIME" --json legacy-findings.json
python tools/cargo_schema_audit.py diagnostic.sqlite --all > diagnostic-schema.json
```

The historical DC-04K fixture identified the same five affected records among eight AWBs in the source and export. The fixture included expired claims, cancelled reservations, unresolved bookings, pending settlement, partner custody and technical-stop custody. Use a separate owner-approved staging copy and follow the staging acceptance process in `docs/dc-04j/verification.md` on PR #248 to test recovery. Set `bridge_enabled` off, remove provider secrets and isolate egress before enabling workers on a staging copy. The site staging banner alone does not enforce the Bridge network boundary.

All four tools at PR #248 commit `e9995d9` also read a standalone ADM-02 export from the upstream `25b50b9` synthetic database. The KDFW report reconciled 173,897 lb across four AWBs, with 50,000 lb waiting, 82,598 lb reserved and 41,299 lb awaiting a partner. The integrity audit flagged the deliberately stale booking and protected the tracked booking. The manifest audit retained the partner arrival and recorded 900 recognized cents on the same AWB, while flagging irregular source evidence for review. The schema audit read the projected database without initializing the candidate schema. The backend regression separately checks a pinned capture while the site's ACARS checkpoint, Otto progression and stocking operations write to the source fixture.

## Resource limits and storage

SQLite's online backup API captures committed data. The exporter pins a read view in WAL mode and uses incremental backup in rollback-journal mode. Projection and compression happen after the source read connection closes. The archive has no raw SQLite backup, WAL, shared memory, rollback journal or source settings. A private per-export workspace holds intermediate data. Normal completion and errors remove it, and startup or the next authorized export checks for expired workspaces from hard stops. The ZIP streams from an anonymous temporary file that closes on completion or disconnect. The server records preparation, failure and the observable delivery outcome in the existing administrator audit. Delivery means bytes were sent by the server. [SQLite online backup API](https://www.sqlite.org/backup.html)

One export can run or stream per PAC process. Free space is checked against source size and a small filesystem reserve, with ongoing checks during capture and projection. There is no fixed archive-size admission limit. The source backup, projection, compression and transfer have bounded execution budgets. The host deployment uses one PAC web process. An operator considering multiple web processes should account for one export per process. Ephemeral disk belongs on a protected volume and needs capacity for the source, clean output and compressed archive.

Detailed analysis runs only on request. It uses the read-only SQLite DBSTAT aggregate view and reports remaining unattributed pages separately. SQLite's freelist is an estimate of reusable space inside the database. Filesystem capacity and file lengths are separate metrics. Small tables can receive exact row counts when the time budget allows. A build lacking DBSTAT still shows database and backup sizes and provides an explicit limitation in the object panel. [SQLite DBSTAT](https://www.sqlite.org/dbstat.html)

### Isolated performance evidence

The first table preserves the historical DC-04K measurements from PR #248.

The benchmark generated realistic database-size tiers with synthetic flight rows containing large recorder payloads that the profile discards. It sampled temporary workspace usage while a separate simulated writer committed in WAL mode. Measurements are from one isolated host and are not production guarantees. A cargo-heavy snapshot with a higher retained fraction will yield a larger archive and can take longer to project and compress.

| Source MB | Capture s | Projection s | Package s | ZIP MB | Peak RSS MiB | Observed workspace MB | Writer median / maximum ms | DBSTAT s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 101.4 | 0.135 | 0.731 | 0.011 | 0.112 | 66.2 | 101.4 | 1.2 / 15.6 | 0.045 |
| 300.5 | 0.381 | 1.983 | 0.019 | 0.264 | 67.3 | 302.6 | 1.2 / 66.4 | 0.090 |
| 503.8 | 0.696 | 3.421 | 0.025 | 0.425 | 67.8 | 503.8 | 1.1 / 87.5 | 0.233 |
| 1,002.0 | 1.578 | 6.440 | 0.042 | 0.761 | 70.1 | 1,008.4 | 1.1 / 267.9 | 0.212 |

The writer made 17, 45, 77 and 149 commits across the respective runs without errors. Writer latency is the measured transaction round-trip, rather than a direct measurement of individual SQLite locks. A separate fixture ran the real ACARS checkpoint save, Otto progression and cargo stocking after the WAL view was pinned, and verified that the export's view remained consistent while those writes reached the live fixture. Run `python tools/diagnostic_snapshot_benchmark.py --mb 100` locally, followed by the other sizes, to reproduce the size tiers.

On standalone upstream `25b50b9`, the same synthetic benchmark gave these results:

| Source MB | Capture s | Projection s | Package s | Total s | ZIP MB | Peak RSS MiB | Observed workspace MB | WAL commits (errors) | Writer median / maximum ms | DBSTAT s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 101.4 | 0.098 | 0.540 | 0.007 | 0.646 | 0.112 | 73.1 | 101.5 | 12 (0) | 1.28 / 25.87 | 0.028 |
| 300.5 | 0.240 | 1.244 | 0.012 | 1.498 | 0.264 | 63.9 | 300.6 | 28 (0) | 0.74 / 27.86 | 0.050 |

### Growth and retention

The retained backup table shows each available logbook size and capture time, independent of assets the backup directory contains. No authorized historical production data was available in this review, so there is no measured production growth rate or verified reclaimable production capacity. In the synthetic benchmark, archived PIREP recorder data dominates by construction. This is a reason to measure production `pireps.detail`, not evidence that any historical row should be removed. Check AWB movements, commercial recognition and audit storage together before proposing retention. Large temporary and legacy objects require separate owner review. The retirement assessment already identifies the duplicate PIREP mission indexes. Production reclaim figures require measuring their actual allocated pages and the freelist. See `docs/dc-04j/legacy-retirement.md` on PR #248.

An eventual reduction of the filesystem footprint would require a reviewed maintenance procedure, sufficient temporary disk, an authorized backup and a tested restart and rollback window. Measure querying and writing against a restored copy before choosing a maintenance operation. Export and storage analysis use the existing production journal mode.

## Deployment and rollback

ADM-02 adds no application database migration, background task, provider call or package dependency. Deploy the accepted merge through the existing release procedure. Before production rollout, validate both separate leadership roles and the combined full backup controls on isolated staging. Confirm the website proxy preserves the expected origin and allows the POST response to stream, and that the PAC service user has a private, adequately sized data volume. Review the retained backup history and the `diagnostic_snapshot` events in the existing administrator audit. [PAC deployment and rollback](../../deploy/DEPLOY.md)

To withdraw the feature, roll back to the preceding application release or revert the ADM-02 merge through the normal deployment procedure. Continue using the same operational data directory. Audit entries remain in the existing administrator audit table. If an interrupted process left expired `pac-diagnostic-*` workspaces, have the service operator remove those private leftovers after confirming no export is active. Delete local copies under the applicable evidence retention policy. A previously downloaded diagnostic archive can still be used by the offline auditors.
