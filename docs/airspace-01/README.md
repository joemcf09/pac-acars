# AIRSPACE-01 Airspace Management

Open **Staff → Flight Operations → Airspace Management**. **Restrictions** shows current and historical policy with search, classification and lifecycle filters. **Boundary Library** searches local country, FIR, VATSpy sector and custom records. **Audit History** shows recent policy changes. The library works before a navigation database is installed.

1. Choose **New restriction** to prepare a draft. Enter its classification, effective and expiration times in UTC, and source. Add library boundaries, airport identifiers, prefixes or a map-drawn polygon. Open **Advanced · Import or edit GeoJSON** to enter custom geometry. **Save a reusable boundary** creates a Staff library entry from the entered geometry, airports and prefixes.
2. Choose **Save and Review** to save the draft and open its impact review. Expand the groups to inspect affected airports, schedules, preferred routings and active operations. Choose **Save Draft** to save without running that preview. Use the **Draft** filter in Restrictions to find it later.
3. Choose **Publish reviewed draft** and confirm. Publication requires approval permission and a fresh preview for the current revision. If someone saves a newer revision, open it from the review page and preview it again. A published restriction takes effect at its effective UTC time. An effective time that has passed moves to publication time. Automatic expiration ends the rule. Hold for review continues enforcement and shows an expiration reminder.
4. Use **Edit or extend** to prepare a successor and choose when it replaces the earlier revision. The restriction details offer Duplicate, Disable and Archive as permitted. Expand **Revision history** to inspect this restriction's changes.
5. Open **Operational exceptions** in Restrictions and check the Staff notification count after publication. Review affected routings and flights before approving new departures.

Site Administrators and the CEO may publish directly. Use **Roles & Permissions** to grant inspection, preparation or approval to a delegated Staff member. Preparation and approval both require inspection. The global enforcement switch retains its original site setting and defaults to off for a new site.

## Reference recovery

Use **Boundary Library → Refresh reference release** to import a prepared release JSON file. The build script accepts a directory containing the pinned source GeoJSON and VATSpy facility file. Decompress the appropriate output archive before uploading it. The validator checks identity, provenance and topology before replacing the local file. Keep a copy of each accepted reference release. Operational revisions embed their geometry and remain independent of updates.

The bundled releases and record-level source terms are in [Airspace reference releases](../../airspace_data/README.md). Installed refreshes live under `PAC_DATA_DIR/airspace` and are separate from the logbook. To recover the library, restore the saved reference files or move the local replacement files out of that directory to fall back to the bundled release.

## Migration and rollback

Before rollout, retain a PAC backup and the last server release. On first database preparation the additive SQLite migration snapshots all 21 PAC zones and existing level and hazard pay overrides. It carries the global switch and the grandfathering timestamp in the existing settings. Later launches retain the revisions that are already present.

The normal logbook backup contains the restrictions, Staff boundary groups, revisions and audit records. Save refreshed geographic datasets separately. A code rollback leaves the additive SQLite tables available to the next AIRSPACE-01 installation. The earlier app version reads the original settings and catalogue, so it cannot enforce restrictions created in the new editor. Before rolling back, record the policies that require a temporary equivalent in the earlier app. Use the retained database backup for database recovery when required.

## Staging acceptance

Use [FAA A0060/26](https://www.faa.gov/air_traffic/publications/us_restrictions/KICZ_NOTAM_A0060_26_MUFH.pdf) only in isolated acceptance data. Select MUFH in the reference library and preview a western oceanic crossing and a comparison route north of Cuba. Exercise publication, extension, expiration and a stale Otto release. Verify that a human overflight goes to Staff review under existing policy and that no historical flight, AWB or settlement changes. Leave the production fixture inactive.

The Airspace Management preview shows bounded results and the VATSpy records disclose verification gaps. Production deployment and owner staging acceptance are separate from these automated checks.
