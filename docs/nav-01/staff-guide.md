# Staff guide

## Reference administration

Open **Staff → Flight Operations → Otto Cargo Flights → Navigation Data**. Staff with Otto inspection rights can see the active source, license, date, cycle, geographic cells, counts and validation results. The CEO or a Site Administrator can stage and switch sources.

1. Obtain original authorized files for a consistent source and cycle. Keep the source license and attribution with the ZIP. Use a separate ZIP for each supplement.
2. Add the ZIP and declare the source, version and reuse rights. Record the effective date and geographic scope where known. Enter higher precedence only for a source that should rank higher where suitable matching records overlap. For a single-source reference, use one package.
3. Select **Validate and stage**. Review exceptions, point and segment counts, geographic distribution, licensing, dataset age and the measured route coverage relevant to your operation. A failed import leaves the active version available.
4. Confirm **Activate validated dataset** after review. **Restore this version** swaps the previous generation back into service. The recent activity list shows who staged, activated or rolled back a generation.

This ships without a dataset. Install the application through the normal PAC release process. Keep navigation under the persistent data folder, or configure PAC_NAVDATA_DIR with write access for the PAC process. The standard online nightly backup includes the catalogue and active, previous and staged databases in the default navigation folder. Normal offline disaster recovery captures all files in PAC_DATA_DIR. A custom external directory needs its own paired catalogue and immutable-file backup. Stop writers before manually restoring navigation files. Confirm active and previous versions after restoration. Keep enough disk space for staged builds and retained generations. Old generation files remain on disk for audit and recovery.

## Preferred Routings

1. Open **Preferred Routings** and select **Add routing**. Choose directional airports and confirm the suggested name or replace it. Leave **All aircraft types** on or select the applicable fleet types.
2. Enter the reusable route string and select **Resolve waypoints**. Review the counts, expansion order and any unsupported tokens. Use waypoint search or the map to add a reference point. Ambiguous identifiers include region, source and position. Select the intended candidate and revalidate. Enter independently sourced manual coordinates where a waypoint is missing, and attest to reuse rights when any manual data is included. **Use coordinate entry** retains the structured waypoint table and comma-separated paste.
3. Select **Map preview**. Check the airports, indicated direction, expanded segments, distance and current PAC airspace assessment. Use the map layer controls and zoom to inspect nearby fixes, high and low airways, navaids and authorized FIR boundaries. Open a point popup to see metadata or add it to the route. Map inspections do not change the editor. Adding a point or changing route details makes the preview stale.
4. Set a directional default where appropriate. The advanced reference times are optional HH:MM inputs stored in minutes. They do not change Otto's flight time calculations. Save after successful validation.
5. Search, sort and page through the library. Filter by both airport endpoints, aircraft type, status and default selection. **Duplicate** opens an unsaved editor for a fresh review. **Deactivate** removes a route from selection and **Archive** keeps the historical record viewable. Staff viewing permissions still apply.

## Dispatch review

After validating a SimBrief OFP in **Dispatch Flight**, select **Create Preferred Routing**. For a multi-sector positioning itinerary this uses the selected validated sector. The dialog fills the PAC airport pair, aircraft type and suggested name. Provide independently authorized enroute information and resolve it locally. Saving or closing the dialog returns to the existing review with the OFP and cargo selections intact. The existing release confirmation is still required to dispatch.

## Owner staging checklist

- [ ] Review source rights for PAC's use and display. Stage the FAA NASR regional candidate and confirm its cycle and coverage.
- [ ] Inspect the measured sample and add authorized international/oceanic enroute strings when available. Compare confirmed matches, failed airway expansions and complete-route rates before approving use outside the measured region.
- [ ] Test a current authorized Staff route through resolution, ambiguity review, map inspection and save. Exercise an alternate source and rollback. Compare saved route geometry and historical flight snapshots before and after activation.
- [ ] Verify access using CEO, Site Administrator, scoped dispatch, read-only Staff and ordinary pilot accounts.
- [ ] Exercise individual Otto dispatch, SOC Basic and Advanced, technical-stop continuation and settlement on staging. Confirm explicit preferred routing fails closed when unavailable. Verify ACARS tracking and live geometry.
- [ ] Validate an actual SimBrief OFP with the authorized staging account. Create a preferred routing from independently authorized route input, return to dispatch and verify the reviewed OFP and release still work.
- [ ] Test active/previous reference recovery from backups. Verify navigation data and saved operational records independently.
- [ ] Review the desktop and mobile dark-theme screenshots. The staging and production activation decisions remain with the owner.

[Navigation Data](screenshots/navigation-data.png) · [Desktop route preview](screenshots/preferred-route-navigation.png) · [Mobile route preview](screenshots/preferred-route-navigation-mobile.png)
