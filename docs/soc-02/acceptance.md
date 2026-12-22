# SOC-02 staging acceptance

Use an isolated staging database and separate simulator credentials. Retain a full Staff backup before switching modes.

## Prepare and activate

1. Start the application in **Legacy routes** mode. Check the existing board, a legacy booking and the SOC Staff timetable.
2. If needed, export the Mainline and Feeder legacy routes through Staff. Choose the routes and fill in the approved flight numbers, departure times and operating days. Blank departure times stay blank for Staff review. For a large reviewed CSV, run `python tools/soc_csv_batches.py reviewed.csv batches` and use the resulting files in the existing Staff import and publication workflow. Preview each group and split it further if the publication preview reports a limit.
3. Open **Staff → Settings → Site and rules → Scheduled flight booking**. Review coverage, blockers and drafts. The CEO confirms **Activate dated booking**. Verify the saved UTC activation time after restarting. Try opening a previously saved legacy route in a second browser.
4. To roll back, use **Restore legacy booking** in the same settings section. Verify a separate pilot can book an eligible legacy route. A protected SOC booking can block its corresponding legacy route until released. Keep the same database and continue any held flights through My Bids or ACARS.

## Pilot acceptance

| Scenario | Expected result |
|---|---|
| Find dated flights in Schedule Network | The default shows today's UTC departures, including flights that need a higher rank, another type rating or aircraft positioning. Use qualified or ready filters to narrow the list. Reset clears the filters and returns the date range to Today. Cards show UTC and airport-local clocks, block time and the sector in a continuing service. |
| Two pilots choose the same occurrence | One request succeeds. The other pilot can pick an unrelated sector. Only the winning pilot and tail are assigned. |
| Cancel or allow an unstarted booking to expire | The chosen tail is released. A cancelled sector can be selected again while its window is open. A started flight or resumable checkpoint survives the expiry pass. |
| Fly a booked sector in a staging simulator | The release and ACARS show the published flight number. Restore a checkpoint, file an accepted PIREP, then check cargo, fuel, pilot pay and fleet movement. Compare the report against the immutable schedule captured at booking. |
| Complete a through sector | After an accepted, delivered PIREP, the next sector in the same service date can be reviewed or declined. Requesting it uses the usual booking checks and reserves only its own aircraft. |
| Retire or revise a service | A booking protects its dated occurrence. Past PIREPs keep their captured schedule, aircraft and settlement. |
| Exercise permissions and existing programmes | Staff Observer can read scheduling state. Changing modes requires the CEO's confirmation. Optional programme histories and progression stay available. Saved personal itineraries can continue when their linked dated routes are offered. |

## Flight discovery checklist

Test with an active dynamic mission, a previous-day departure still within grace, and published departures on several UTC dates. Include a day with multiple pages of matching flights and a pilot who lacks one of the recommended ratings.

| Requirements | Staging checks | Automated coverage |
|---|---|---|
| UX-01–04 | Open flight selection directly. Today's Ops is selected, with Schedule Network and Missions next and the remaining tabs in order. Today's dated departures and current eligible work appear together without duplicates. A prior-day departure within grace carries an overdue label. A future Schedule Network selection leaves Today's Ops on its own UTC day. | SOC discovery, board API and Chromium |
| UX-05–06 | Confirm Today on entry. Try Tomorrow, Next 3 days and Next 7 days, then a valid and a reversed Custom range. Custom fields appear only for Custom. Revisit the tab and verify its selection persists. Reset restores Today. At 0000Z a relative selection moves to the new UTC date. | SOC board API and Chromium, including overlapping requests |
| UX-07–09 | Today's Ops starts in Suggested order and Schedule Network starts in Earliest departure order. Set Best pay for me on Today's Ops and confirm Schedule Network retains its own sort. Compare the last and first results across adjacent pages for each sort. In Flight number order, PAC9 precedes PAC23 and PAC103. Check each duration filter. | SOC board API, aviation helper tests and Chromium |
| UX-10–13 | Read a dated card on desktop and mobile. The card shows its operating date once, UTC and local clocks, and one block duration. Check a DST change, an overnight arrival and a date-line crossing. Inspect the same occurrence in Staff and the planner, then review the operational date and time displays in the dashboard, dispatch, rotations, fleet, logbook and Communications Center. | Aviation helper tests, SOC and Staff Chromium |
| UX-14 | Review an unqualified offer, then check a qualified one with a tail available at origin. Confirm the selected date, sector and revision carry into planning and dispatch. Exercise a legacy route with SOC off and verify Staff Observer remains read-only. | SOC discovery and lifecycle, Staff and legacy Chromium |
| UX-17 | Set a custom date range and aircraft filter. Change from 12 to 6 flights per page and confirm the first page and matching range return without clearing filters. Compare the IDs across pages, try the other page sizes, switch boards and reload. The chosen page size persists. | SOC board API checks all six sizes and maximum, Chromium checks page changes, active filters and reload |

## Screenshots

[Today's Ops](ux/todays-ops.png) · [Schedule Network](ux/schedule-today.png) · [Custom range](ux/schedule-custom.png) · [Dated flight card](ux/flight-card.png) · [Staff editor](ux/staff-schedule-editor.png) · [Mobile discovery](ux/mobile-discovery.png)

[Existing flight planner](dated-planner.png) · [Aviation display and API reference](aviation-presentation.md)

## Deployment and retention

Installation defaults to legacy mode. The existing SQLite startup migration adds a mode row, booking/history indexes, one historical snapshot field and a compact retention summary. Full backups carry these with the logbook. A mode switch is effective immediately and audited in UTC.

The proposed booking window opens 72 hours before departure by default. Set `PAC_SOC_BOOKING_HOURS` for the application process to change the advance window within 1–720 hours. An unstarted booking expires six hours after scheduled departure. The existing timetable watcher processes expiry and retention at startup and during its regular checks. Dated discovery can browse a selected date beyond the booking window.

After 30 days, cleanup groups unused elapsed sectors by service, UTC departure date and published state. Previously booked occurrences and those linked to PIREPs are retained with their sibling sectors. The aggregate preserves counts for future scheduled-versus-operated reporting. Existing catalogue-linked sectors reuse PAC's route cargo inputs. Standalone sectors use available transfer freight through the existing planner. Final simulator acceptance and a production cutover are owner decisions.
