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
| Find dated flights in Scheduled network | Default results cover the booking window, including flights that require a higher rank, another type rating, or an aircraft at departure. Use the qualified or ready filters to narrow the list, then reset to clear those filters and the date and route search. Cards show airport-local and UTC times, block time, and the sector in a continuing service. |
| Two pilots choose the same occurrence | One request succeeds. The other pilot can pick an unrelated sector. Only the winning pilot and tail are assigned. |
| Cancel or allow an unstarted booking to expire | The chosen tail is released. A cancelled sector can be selected again while its window is open. A started flight or resumable checkpoint survives the expiry pass. |
| Fly a booked sector in a staging simulator | The release and ACARS show the published flight number. Restore a checkpoint, file an accepted PIREP, then check cargo, fuel, pilot pay and fleet movement. Compare the report against the immutable schedule captured at booking. |
| Complete a through sector | After an accepted, delivered PIREP, the next sector in the same service date can be reviewed or declined. Requesting it uses the usual booking checks and reserves only its own aircraft. |
| Retire or revise a service | A booking protects its dated occurrence. Past PIREPs keep their captured schedule, aircraft and settlement. |
| Exercise permissions and existing programmes | Staff Observer can read scheduling state. Changing modes requires the CEO's confirmation. Optional programme histories and progression stay available. Saved personal itineraries can continue when their linked dated routes are offered. |

[Scheduled network](dated-network.png) · [Existing flight planner](dated-planner.png)

## Deployment and retention

Installation defaults to legacy mode. The existing SQLite startup migration adds a mode row, booking/history indexes, one historical snapshot field and a compact retention summary. Full backups carry these with the logbook. A mode switch is effective immediately and audited in UTC.

The proposed booking window opens 72 hours before departure by default. Set `PAC_SOC_BOOKING_HOURS` for the application process to change the advance window within 1–720 hours. An unstarted booking expires six hours after scheduled departure. The existing timetable watcher processes expiry and retention at startup and during its regular checks. Dated discovery can browse a selected date beyond the booking window.

After 30 days, cleanup groups unused elapsed sectors by service, UTC departure date and published state. Previously booked occurrences and those linked to PIREPs are retained with their sibling sectors. The aggregate preserves counts for future scheduled-versus-operated reporting. Existing catalogue-linked sectors reuse PAC's route cargo inputs. Standalone sectors use available transfer freight through the existing planner. Final simulator acceptance and a production cutover are owner decisions.
