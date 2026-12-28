# AIRSPACE-01 Airspace Management

Open **Staff → Flight Operations → Airspace Management**. The Active and Scheduled views show operational policy. History shows drafts, retired restrictions, revisions and an audit trail. The Boundary library searches local country, FIR, VATSpy sector and PAC custom records. The library works before a navigation database is installed.

1. Use **New restriction** to create a draft. Enter its classification, effective and expiration times in UTC, and source. Add library boundaries, airport identifiers, prefixes, drawn geometry or GeoJSON. **Save reusable boundary** creates a Staff library entry from the entered geometry, airports and prefixes.
2. Open the draft from **History** and review the affected airports, recent preferred routings, upcoming schedules and operations. The route and operation previews cap each source at 100 records and identify truncated coverage. Reopen the draft and run the preview again if another reviewer revises it.
3. Choose **Publish reviewed draft**. The draft only takes effect once it has been published and reached the effective UTC time. An effective time that has already passed is moved to the publication time. Automatic expiration ends the rule at the expiration time. Hold for review preserves enforcement while showing the expiration reminder.
4. Use **Edit or extend** to prepare a successor. Its effective time decides when it replaces the earlier revision. Disable and archive take effect immediately and retire any already scheduled successors. Duplicate starts a separate draft.
5. Review the Active view and Staff notification count after publication. Review preferred routings and flight exceptions before approving new departures. The policy does not cancel flights or delete operating records.

Site Administrators and the CEO may publish directly. Use **Roles & Permissions** to grant inspection, preparation or approval to a delegated Staff member. Preparation and approval both require inspection. The global enforcement switch retains its original site setting and defaults to off for a new site.

## Reference recovery

Use **Boundary library → Refresh reference release** to import a prepared release JSON file. The build script accepts a directory containing the pinned source GeoJSON and VATSpy facility file. Decompress the appropriate output archive before uploading it. The validator checks identity, provenance and topology before replacing the local file. Keep a copy of each accepted reference release. Operational revisions embed their geometry and remain independent of updates.

The bundled releases and record-level source terms are in [Airspace reference releases](../../airspace_data/README.md). Installed refreshes live under `PAC_DATA_DIR/airspace` and are separate from the logbook. To recover the library, restore the saved reference files or move the local replacement files out of that directory to fall back to the bundled release.

## Migration and rollback

Before rollout, retain a PAC backup and the last server release. On first database preparation the additive SQLite migration snapshots all 21 PAC zones and existing level and hazard pay overrides. It carries the global switch and the grandfathering timestamp in the existing settings. Later launches retain the revisions that are already present.

The normal logbook backup contains the restrictions, Staff boundary groups, revisions and audit records. Save refreshed geographic datasets separately. A code rollback leaves the additive SQLite tables available to the next AIRSPACE-01 installation. The earlier app version reads the original settings and catalogue, so it cannot enforce restrictions created in the new editor. Before rolling back, record the policies that require a temporary equivalent in the earlier app. Use the retained database backup for database recovery when required.

## Staging acceptance

Use [FAA A0060/26](https://www.faa.gov/air_traffic/publications/us_restrictions/KICZ_NOTAM_A0060_26_MUFH.pdf) only in isolated acceptance data. Select MUFH in the reference library and preview a western oceanic crossing and a comparison route north of Cuba. Exercise publication, extension, expiration and a stale Otto release. Verify that a human overflight goes to Staff review under existing policy and that no historical flight, AWB or settlement changes. Leave the production fixture inactive.

The Airspace Management preview shows bounded results and the VATSpy records disclose verification gaps. Production deployment and owner staging acceptance are separate from these automated checks.
