# SOC-04 Legacy Schedule Retirement

SOC-04 requires separate maintainer authorization after SOC-03 is merged and has passed owner staging and operational acceptance. Reconcile the full source catalogue first and retain a signed-off coverage report, the migration ledger, an SQLite backup and a tested rollback procedure. Confirm that legacy-origin bookings, signed releases, ACARS sessions, active Otto releases, cargo custody and ACMI records complete on their saved snapshots through at least one restore drill.

## Estimated removal boundary

- Complete-file candidates are `data/routes.json`, `tools/build_routes.py` and `tools/add_return_routes.py`. Retain an archival catalogue and migration provenance outside the active package. Update `tools/deploy.py`, its fixture and its resource checks.
- Runtime candidates include the `ROUTES` loader and gravel patch, the legacy route branches of `resolve_mission` and `otto.source` and `otto.schedules_for`, `va.featured_routes` and featured public board generation. Retire those branches after current-network and history consumers pass their SOC regressions.
- API candidates include the legacy-only portion of `/api/plan/scheduled-demand`, `/api/staff/schedules/convert`, the legacy ZIP export and provisioning endpoints when no installations remain to be migrated. Keep the Staff Schedule Network, unified CSV, offer resolution and dated operations policy APIs.
- Fold away the catalogue source selector in `soc_operating_mode` after the rollback window closes. Preserve its audit history and the independent default scheduling model, new Advanced availability, Otto enablement and Advanced departure window settings.
- Remove client-side legacy route browsing and featured cards from the existing mission and homepage modules after their SOC-backed counterparts are accepted. Historical reports, cargo movement references and contract numbers keep their original source identities.
- Legacy-only route generation and catalogue fixture assertions can be removed after replacement coverage lands. Booking, cargo, dispatch, settlement, fuel, role, programme and browser suites are shared. Retain and adapt those tests.

## Sequence

1. Resolve every invalid, ambiguous, modified and uncovered route. Compare two migration previews of the same source and reconcile coverage against actual active SOC services. Back up the original catalogue, tests and operational database.
2. Exercise unified pilot booking and Otto release, including simultaneous tail or AWB contention, and verify accepted Advanced and ACMI schedules on owner staging. Confirm public board, homepage map, Pilot Schedule Network, Interline gateways, cargo routing, station weather and operational reports.
3. Verify legacy-origin operations in a staged restoral with no active legacy catalogue. Validate existing operations, programme progression and penalty or financial review. Replace any remaining current route lookups and archive data necessary for historical-only reads.
4. In an approved SOC-04 branch, remove the rollback and compatibility runtime paths by the inventory dispositions. Review rollout, backup restore and old installation upgrade separately before removing seed input from deployment packages.
5. Run targeted legacy-origin completion tests and a full regression plus hosted CI. Document the operational acceptance and any support-window requirements before removing the last migration command.

Permanent data includes the migration key, source fingerprint and number provenance, immutable SOC revisions, flight-number change audit, financial ledgers and saved operations. A renumbered service still owns its original source mapping. Retirement must retain both stable service reporting and the number recorded by each historical flight. Contract-approved plans and SOC dated sector references remain authoritative for their own workflows.
