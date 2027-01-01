# Owner operation and recovery

Use Staff → Administration → Backups for read-only state, audit history and the existing verified backup and compaction controls. The ADM-03B document switch and historical job run from the current release's shell on the authorized deployment host. The browser exposes aggregate document measurements and existing Staff privileges. CEO or Site Administrator is required for maintenance. The existing dual-role rule still applies to website full backup export and restore.

## Preview and activation

Run the current application once with the feature off so it prepares the additive schema. Use a private full snapshot for a large audit. The ADM-03B preview is a consistent read and may keep SQLite WAL pages pinned if run directly on a busy logbook. The supplied values are logical estimates. Snapshot archives and conversion require sufficient filesystem headroom.

The commands below assume that the operator has set `LOGBOOK` to the authorized database, `PRIVATE` to a private backup directory and `PILOT` to the acting administrator's PAC ID. Run the tool through the current release's Python environment. For a nonstandard versioned layout, set `PAC_DEPLOY_ROOT` to the same value used by the deploy scripts. The command uses the same deployment lock and checks that the current release supports the document format. Commands with `--backup` require a fresh, unused file and create a restricted SQLite backup with a full integrity check. Keep a verified off-host application backup covering settings and assets alongside the SQLite files.

```bash
python tools/migrate_pirep_telemetry.py "$LOGBOOK" --documents --action status
python tools/migrate_pirep_telemetry.py "$LOGBOOK" --documents --action preview
```

Enable only after the owner staging checklist and separate approval. This switch applies to future filings. It leaves any existing historical cursor untouched.

```bash
python tools/migrate_pirep_telemetry.py "$LOGBOOK" --documents --action enable \
  --actor "$PILOT" --confirm --backup "$PRIVATE/pre-enable.sqlite"
```

## Historical conversion

1. Preview a private copy, record coverage and estimated eligible bytes, compare representative signed release variants, and check headroom and recovery-point availability.
2. Confirm the historical job explicitly with the owner. Start with a small bounded batch. Batches accept 1–16 rows and have a 32 MiB input budget. The upper PIREP ID is fixed when the cursor starts.
3. A conversion can run alongside ordinary filing and review. Compression and validation run outside the write transaction. Each commit stores and verifies the documents, compares the source detail, updates the reference, and advances the cursor together. An intervening detail write stops the batch and leaves its cursor available for retry. Shared maintenance admission rejects conflicting backup, recorder migration, restore, and compaction jobs while a batch runner is active. A saved conversion or re-inline cursor also blocks compaction approval.
4. Use `--batches` to pause after committed batches. A process interruption rolls back any open transaction, and the next invocation resumes the saved cursor. `--action status` or Staff Backups shows processed, moved and skipped counts. Inspect skipped entries in `pirep_document_skips` for the current generation on a private copy. Short or unchanged inline records need no conversion.
5. Verify the completed population and compare operational reports with the baseline. Consider a separate offline compaction only if reusable pages warrant an outage.

```bash
python tools/migrate_pirep_telemetry.py "$LOGBOOK" --documents --action migrate \
  --actor "$PILOT" --confirm --batch 4 --batches 1 --backup "$PRIVATE/pre-conversion.sqlite"
python tools/migrate_pirep_telemetry.py "$LOGBOOK" --documents --action migrate \
  --actor "$PILOT" --confirm --batch 4 --backup "$PRIVATE/before-resume.sqlite"
python tools/migrate_pirep_telemetry.py "$LOGBOOK" --documents --action verify
```

Verification checks marker and table agreement, ownership, version, size, digest, exact inflation and projections. The cursor handles documents and the original FIN-03A recorder separately. Save exact backup filenames and audit receipts in the private change record. Conversion generates reusable pages after SQLite marks them free. Physical allocation can stay the same or grow slightly until offline compaction.

## Backup, corruption and downgrade

- Existing full ZIP, portable application backup, scheduled deployment backup and ADM-03 maintenance ZIP capture the whole SQLite database. No additional storage volume is needed. The diagnostic export keeps its original privacy scope. Check any off-host backup on a separate recovery instance.
- The release reads old inline, new compressed and mixed reports. A compressed payload failing validation returns an error for the affected detailed view. Freeze activation, verify a separate backup image, and restore through the existing authorized procedure. A full website restore checks compressed evidence before publishing the staged database. Continue to follow the existing rule for WAL/offline restore.
- If the previous release contains the ADM-03B reader, confirm that it supports the stored encoding version. For rollback to pre-ADM-03B, first disable new compressed writes and drain all archived documents. The deployment rollback guards the durable switch and requires empty document storage with no remaining markers. Use the current release's deployment scripts to enforce that boundary.
- Re-inline verifies and restores one report per transaction. Advance the existing cursor after interruptions, preserve the backup and verify that the count reaches zero. This works on partial historical migration and newly filed compressed reports. Downgrading further past FIN-03A has a separate [recorder re-inline procedure](../fin-03/telemetry-operations.md).
- Installation and startup apply schema only. The historical workflow never starts compaction. If an offline operation is separately approved, use the [ADM-03 deployment workflow](../adm-03/README.md) with an active maintenance window, stopped writers, verified headroom, rollback copy, integrity and service restart.

```bash
python tools/migrate_pirep_telemetry.py "$LOGBOOK" --documents --action disable \
  --actor "$PILOT" --confirm
python tools/migrate_pirep_telemetry.py "$LOGBOOK" --documents --action restore-inline \
  --actor "$PILOT" --confirm --backup "$PRIVATE/pre-reinline.sqlite"
python tools/migrate_pirep_telemetry.py "$LOGBOOK" --documents --action verify
```

Document switch and batch attempts add audit history through ADM-03. The versioned deploy rehearsal checked downgrade with the feature off, downgrade rejection with the switch enabled or documents present, and a successful downgrade after re-inline. See the [verification record](verification.md).
