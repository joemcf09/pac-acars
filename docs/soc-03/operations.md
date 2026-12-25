# Unified scheduling operations

Open **Staff → Schedules** to manage Basic and Advanced services in the same catalogue. The scheduling model filter also applies to service CSV export. **Feature Management → Scheduled flight booking** sets the default editor and pilot Schedule Network presentation. Disabling new Advanced services stops new Advanced definitions and Basic-to-Advanced publication. Existing Advanced releases and the controlled ACMI preparation workflows retain their authority.

## Authoring and publishing

- **Basic** requires an operating namespace and number, route, aircraft eligibility, service category and estimated block time. Leave effective dates blank for an indefinite route. Use temporary suspension dates or withdraw the service through the catalogue. Templates accept a `basic` scheduling model and the numeric part of the flight number in `flight_number`. Set `departure` and `weekday_numbers` only for dated services.
- **Advanced** uses the existing operating pattern, seasonal validity, airport-local or UTC timing, exceptions, occurrences and planned rotations. The service IDs, revisions and published sector IDs survive upgrade. Older valid version 1 CSV files describe Advanced schedules. New CSVs may mix both models.
- **Conversions** use the same editor, draft and publication preview. Enter the successor's operational terms and choose its effective date. Basic-to-Advanced requires an explicit operating pattern. Finish active Basic bookings and Otto commitments before publishing that change. Advanced-to-Basic retains committed and historical sectors and withdraws eligible future uncommitted occurrences. Retained dated records stay available to their committed operations and history. They cannot reopen for another release while the service is Basic. Resolve active planned rotations first. Managed ACMI Fixed Timetable services remain in the controlled commercial workflow.

Pilots open each published Basic service from the Schedule Network as a flexible departure. The normal planner verifies qualifications, tail position, airworthiness and cargo. Each pilot books their own operation, with the stable service and revision in the booking. The same service can support another eligible crew and tail. Advanced slots continue to use their dated exclusivity. The public board shows Basic operations once booked or committed.

Staff authorized for Otto can select a Basic service from **Staff Dispatch**, prepare it with warehouse cargo or approved empty positioning, then confirm a release. The requested UTC time belongs to that release. Repeat a signed command with its original request key after a network failure. The dispatcher, aircraft, cargo, release, tracking, arrival and settlement use the existing Otto lifecycle. Future automatic releases require an eligible Advanced occurrence. This increment supplies an eligibility boundary for that later work.

## Migration and cutover

1. Back up the PAC SQLite database and the packaged legacy catalogue. Keep the installation's active source while preparing.
2. Open **Legacy migration** in Schedules. Review and export the preview. New routes can be prepared as unpublished Basic drafts in one operation. An explicit existing SOC link is reported for review. Confirm invalid or conflicting records with the schedule owner.
3. Review transferred cargo baselines, block estimates, types and gravel restrictions. Publish in the normal batches of up to 25 drafts. Re-run the report and reconcile uncovered routes. A pre-existing source with no effective restrictions remains indefinite. Where a legacy row is invalid, create or edit an explicitly linked SOC service with verified aircraft eligibility, then publish it. Multiple explicit links require resolving the associations before coverage is reported. Keep the original fingerprint and prior revision evidence when changes are reviewed.
4. In an approved staging installation, review coverage, held bookings, Otto commitments and ACMI plans in Feature Management. Enter a reason and confirm activation. New ordinary pilot and Otto scheduled operations now use SOC. An existing booking or release remains under its original snapshot.
5. Exercise a Basic pilot flight and a manual Otto release including arrival and settlement. Verify Advanced booking, ACMI protected tails and prepared plans, legacy-origin completion, financial records, station connectivity and published route maps.

A repeated preparation command returns its original receipt. A discarded draft remains recorded in migration history. When replacing a discarded or changed source mapping, review the source, publish the successor with an explicit legacy route ID, then use **Confirm a published mapping** with the service ID and your reason. The catalogue and all SOC changes are retained for operator review.

To roll back new offers, enter a reason and select **Restore legacy booking** in Feature Management. Published SOC revisions, reserved tails and cargo, approved plans and committed operations remain available to operational and history APIs. SOC-only services may be unavailable for new requests while the legacy catalogue is authoritative.

See the [dependency assessment](legacy-dependency-assessment.md) and [SOC-04 plan](soc-04-retirement-plan.md) for the end of the compatibility period.
