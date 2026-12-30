# PIREP telemetry migration and owner acceptance

The [Database Maintenance workspace](../adm-03/README.md) uses this same FIN-03A engine for historical migration. Use the command-line workflow for re-inlining telemetry before a downgrade.


New ACARS PIREPs store detailed recorder data in the same transaction as the core PIREP. The recorder table uses the matching PIREP ID, payload version, zlib encoding, decoded byte length and SHA-256 digest. Manual PIREPs continue to use their existing untracked form. Flight maps and detail endpoints read core and recorder from one SQLite view of the row. Full PAC backups include both tables.

## Owner staging procedure

1. Create a full PAC backup and validate a restore to an isolated staging environment using the current release procedures. Disable staging integrations that can act on production. Record the SQLite version and journal mode. Check allocated and free pages, active object use, WAL growth, retained backup size and filesystem free space.
2. Start the candidate on the restored staging copy. Schema preparation creates the reporting indexes and recorder tables. Time that preparation before choosing the production deploy window. Confirm legacy PIREP display and all Finance tabs before migrating historic telemetry.
3. Run the storage inventory, review Operations Health, and use the migration commands on the isolated copy. Use a private, new destination path for each invocation. Start with one batch. Interrupt an invocation and resume it with another backup path.
4. Compare representative old and newly filed Human PIREPs and a Manual PIREP. Verify track map, approach chart, chronology, events, score, landing summary, review, rewards, maintenance, cargo recognition and ledger postings. Run a concurrent Otto completion and a Human submission. Compare Executive Overview with no comparison, Statements, Fleet, Network, Commercial, Costs, Ledger, Trends and Scenarios against the expected balance and detail.
5. As CEO and Site Administrator, download **Staff → Backups → Download Diagnostic Snapshot → Finance Diagnostics**. Replay it locally. Check that an account with only a Finance capability cannot download it, and that the full backup restore path rejects the diagnostic archive. Verify a full backup of the separated database through an isolated restore and open a sample of historical tracks.

```sh
python tools/migrate_pirep_telemetry.py /private/staging/logbook.db
python tools/migrate_pirep_telemetry.py /private/staging/logbook.db --action migrate --backup /private/backups/pireps-pre-batch.sqlite --batches 1
python tools/migrate_pirep_telemetry.py /private/staging/logbook.db --action migrate --backup /private/backups/pireps-pre-resume.sqlite
python tools/replay_finance_diagnostic.py /private/finance-diagnostic.zip --workspace /private --query 'compare=none'
```

The migration requires an existing prepared logbook. It creates an exclusive private backup file, checks disk headroom for the backup, journal and rewritten pages, and verifies the backup before changing the source. Batches default to four PIREPs and allow at most 16. Compression happens outside the write transaction. The stored recorder data is verified before inline removal. Each batch and its cursor commit atomically. A concurrent edit that invalidates a prepared row rolls back its batch. Resume after the conflict clears. Newly filed reports already use the new layout. A captured upper PIREP ID bounds each migration pass.

Malformed, ambiguous and oversized archives stay inline and increment the skipped count. Untouched top-level value tokens preserve historical numeric precision, even beyond the application JSON decoder's number precision. The command can normalize whitespace between top-level members. Staff Operations Health shows historical progress and the current separate record count. It creates no polling worker.

## Rollback and recovery

The manual rollback command checks recorder compatibility before switching release links. A pre-telemetry release can start against the upgraded schema while separated recorder data remains inaccessible to it. This applies to automatic rollback during the initial rollout too, because that deploy runs the previous release’s updater. Use the compatible release to recover the recorder data from the current logbook.

For a code downgrade, stop PAC writers and keep the candidate installed while re-inlining telemetry. Use a new, verified full PAC backup and a new SQLite backup destination. An interrupted re-inline operation resumes with another backup path. Verify the final `restored` state and zero separate records, then verify several old and newly filed PIREPs on the restored copy before starting the earlier revision. Keep writers stopped through the downgrade so further candidate submissions cannot create a new separate record after verification.

```sh
python tools/migrate_pirep_telemetry.py /private/staging/logbook.db --action restore-inline --backup /private/backups/pireps-pre-rollback.sqlite
```

The pre-migration backup is another recovery path. Restoring an older backup discards later transactions, so the owner must approve that recovery point and reconcile later flights and postings first. A corrupt or unknown recorder payload stops rollback and requires recovery from a verified backup that contains the affected PIREP. Keep the source backup untouched during diagnosis.

## Physical storage and compaction

The normal schema update and migration do not compact the database. Reclaimed overflow pages become reusable as SQLite frees them. The database file, WAL and backup archive can remain large even when the active PIREP and recorder objects shrink. The storage inventory and ADM-02 show those quantities separately.

If the owner later authorizes compaction, first rehearse it on a separate restored full backup. Plan space for the existing database, latest verified backup, temporary compacted database and any journal or WAL. Stop writers in a scheduled maintenance window, record page counts and balances, and use SQLite's documented compact-copy procedure on the staging copy first. Verify integrity, restore, telemetry and balances before any production file replacement. Keep the original and a verified full backup available for rollback. Compaction and production activation require a separate owner decision.
