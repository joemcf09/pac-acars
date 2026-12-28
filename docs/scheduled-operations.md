# Scheduled Operations Center

SOC-01 gives Staff an authoritative company timetable in **Management → Staff → Operations → Scheduled Operations Center**. A pilot with scoped scheduling grants can reach the same panel through **Management → Ops desk**. The published timetable is Staff-only. The pilot mission board, reusable routes, bookings, releases, ACARS, PIREPs, cargo, fleet positioning and finances use their existing workflows. [Issue #195](https://github.com/joemcf09/pac-acars/issues/195)

The [SOC-01A acceptance guide](soc-01a/owner-acceptance.md) covers the inline editor, paired services, draft disposal, repeated imports and the staging walkthrough.

## Create and publish a schedule

1. Select **New schedule**. Choose Indefinite for open-ended service, Seasonal for inclusive dates, or One-time for one operating date. Set a namespace and apply a weekday preset or custom days. Apply a common number and edit individual days as needed.
2. Enter sectors in order. Choose PAC fleet types or divisions per sector. An existing route ID is optional and must match that sector’s direction. A standalone planning market can use any airport code in PAC’s airport catalogue. Set a clock basis, departure time, day offset and block duration.
3. For an airport-local schedule, the first departure’s local date controls operating day. An onward sector can use its own airport clock with an explicit day offset. For a UTC schedule, every entered departure uses UTC. Add block minutes in UTC, then present the result at the destination’s local clock. A westbound date-line flight can arrive on the preceding local calendar date. A schedule with an unknown local origin must use an approved airport clock or explicit UTC entry.
4. A spring clock gap needs a dated suppression or retime. An ambiguous fall time needs a dated occurrence selection or retime. An offline airport catalogue resolves validated mappings, with Staff overrides under **Scheduling policy**. To change clock basis, choose whether to keep the entered times or convert the departure instants on a reference date. Future local offsets may differ.
5. Save and **Validate draft**. Blocking conflicts include incompatible uses of the same namespace and flight number, bad clock relationships, missing eligible types, and changes to a begun occurrence. Warnings distinguish a planning estimate, missing destination clock or conditional fit from a failure. Select **Preview publication**, set an effective service date and review the impact. **Publish timetable** applies the entire preview.
6. Open **Timetable** for dated UTC and local times, coverage, status and stable sector IDs. The PAC application maintains a rolling 30-calendar-day window, including today, starting at application launch. The recurring view includes published definitions whose dates have yet to enter the window. Check **Operations health** if automatic maintenance reports a warning.
7. Open a service to inspect revisions. Save a revision draft for future changes and publish after review. Withdrawal retires future coverage and reinstatement proposes renewed coverage. Endpoints and leg order are fixed on a published service. A reverse draft mirrors sectors and can link matching reverse routes. **Copy to new season** creates a finite draft and retains the original.

The scheduler’s coverage date uses each service’s operating calendar and the dated timetable filters use UTC departure dates. Seasonal schedules may span up to 366 inclusive days. Indefinite schedules have no last date. Published sectors retain their ID if service, anchor date and sector ordinal are unchanged. **Elapsed** is a planning label.

## Network Health

In **Scheduled Operations Center → Schedules**, select **Network Health**. The first report covers today through the next six service days and combines published Basic and Advanced services. Choose **Proposed network** to preview draft changes, or set **Analysis start** and **Days** for an inclusive period of up to 31 service days. Filter by scheduling model, active aircraft type or fleet division and select **Run audit**. The SOC View grant is required.

- **No entry** and **No exit** identify airports missing a scheduled arrival or departure, respectively. **Limited connectivity** means exactly one distinct inbound or outbound airport. A row can have more than one advisory. Repeated flights between the same ordered airports count as one connection.
- **Isolated network** identifies components with no link in either direction to the main network. **Directional isolation** identifies airports reachable from the main network’s mutually connected core without a scheduled path back.
- **Affected aircraft** lists active types that are eligible on at least one arriving sector and have no eligible departing sector in the selected network and period.

Select an airport’s ICAO to filter the schedule list for that airport. The list shows current definitions and revision history. Reopen the audit to compare a different period. Use the shared help buttons beside the report and exception table for definitions.

Advanced services use their anchor service date. The report includes later sectors in that service and applies days of operation, suspensions, dated skips and cancellations. Proposed drafts replace their released definitions from today or the draft’s start date, whichever comes later. Incomplete drafts retain their applicable release, and withdrawn services stay retired. The audit is advisory. Intentional one-way or positioning services can produce findings. It uses scheduled connectivity and current structural aircraft eligibility. Tail availability, unrestricted ferry options and managed ACMI preparations are outside its scope. [Network Health verification and example results](fleet-01/network-health.md)

## Permissions and number ranges

Full Staff can use the SOC. The CEO assigns separately reviewed grants in **Staff → Company → Roles**. Grant **View** for draft access plus the capabilities needed for the person’s job. **Create**, **Edit**, **Discard**, **Publish**, **Withdraw**, **Import**, **Export** and **Scheduling policy** are separate. Only Full Staff or a publisher with an explicit grant can publish. Import also requires **Create**. A Staff Observer session can filter published services, inspect revisions and see the dated timetable. The Observer role alone has no access to drafts, export or write controls. A separately assigned functional grant retains its own authority.

In **Scheduling policy**, set allowed and reserved blocks in an operating namespace. The editor can suggest a number for the selected weekdays before saving, with optional odd or even outbound parity and an adjacent return candidate when eligible. Validate the actual return draft against its own dates. Number conflicts use effective, expanded service dates with exceptions in effect. A contiguous through-flight can share the number, and disjoint seasons can reuse it. PAC’s existing mission numbers and dynamic ranges remain protected. An existing route number can be deliberately linked to its own route. Other namespaces have their own blocks. Commercial planning numbers do not change OFPs or the network filing scheme.

## CSV and rotations

**Import and export** provides the version 1 UTF-8 CSV template. Use one row per sector and repeat shared fields for every row with the same `service_key`. Use `Mon=410|Wed=412` for weekday numbers, `|` to separate aircraft types or divisions, explicit ISO dates, `local` or `utc` for basis, `HH:MM` times, and integer minutes and offsets. Use `[]` or an empty cell for unused exception or suspension arrays. Download an existing schedule page as a working example. Free text is emitted with spreadsheet formula protection and can round-trip through the PAC importer. The timetable page CSV is a separate UTC/local report. Each export reflects the current page and filters.

**Automatically resolve flight-number conflicts** is on by default. The dry run keeps valid numbers for the whole file before proposing replacements in the same operating namespace. It reviews existing drafts, published schedules, active operations and configured number blocks. The preview shows the requested and proposed numbers, operating days, and conflict reasons. Turn the option off to review the CSV as written. A managed contract uses its commercial allocation workflow.

Review the changes and choose **Import drafts**. When the dry run can save some services and number conflicts remain, **Import eligible drafts and skip unresolved** explicitly excludes those services. Correct any invalid CSV rows before importing. Run a new dry run if number availability changes. After the drafts are saved, review and publish them from **Schedules**.

Review row and field errors in **Dry run**, then choose **Import drafts**. A replay returns the original result and a fresh dry run recognizes identical existing drafts or releases. Changed definitions are flagged for staff to revise. Imports create new drafts and require explicit publication. Select saved drafts on **Schedules** to shift their dates or discard them as a group.

**Rotations** uses published sector references, offsets, operating days, optional aircraft type and an optional preferred registration. Validate the plan to inspect ground time, positioning gaps, incompatible types and overlapping tail hints. Revalidate after a schedule change. A rotation has no effect on the aircraft’s actual location, availability, fuel, maintenance or ownership.

PR4 adds reserved contract flight-number blocks and staff-only operational preparation using audited SOC drafts. [ACMI operational planning and combined staging acceptance](acmi-04-operational-planning.md)

## Data and rollout

The startup transaction adds the `soc_*` schema. The existing route file and historical logbook receive no timetable backfill. Schedule definitions retain a stable service and leg sequence, and published revisions are immutable. Dated identities use the service key, operating date and sector ordinal. A preview binds the draft versions, timetable generation, effective date and planned delta. Publication checks those guards inside the SQLite writer transaction. Preview, publication, backup and restore stay on PAC’s existing app and logbook. The regular Staff backup includes the SOC tables. Stage both a pre-SOC and post-SOC backup in isolated test instances before rollout. Preserve the post-SOC backup when trying older code in staging.

SOC-01 keeps request work bounded by a maximum of 25 services per publish or CSV import, 200 CSV sector rows, 31 days per timetable query, 30,000 projected dated sectors per preview, and 720 changed dated sectors per publication. For a larger change, preview and publish explicitly selected smaller groups. Each accepted group commits atomically. The timetable uses indexed UTC ranges with cursor paging. ACARS, pilot claims, OCC, ACMI and the cargo allocator have no new writer in this increment. The dated booking and PIREP integration needs separate SOC-02 approval.

## Staging performance

An isolated SQLite logbook with 27,000 seeded future sectors and 10,000 synthetic PIREPs was served by 12 Waitress threads pinned to one CPU. An initial 4,984-sector stress batch exceeded the lock and concurrent-booking budgets. The implementation moved serialization outside the write lock and reduced the admitted batch to 720 sectors. A repeat measured 30 publications of 712 changed sectors, with actual legacy bookings and authenticated ACARS telemetry overlapping the publication write. The indexed UTC query used `soc_sector_departures`.

| Measurement | p95 |
|---|---:|
| Warm timetable page | 24 ms |
| Publication preview | 156 ms |
| Publication writer, including lock acquisition and commit | 144 ms |
| Legacy booking increase under forced overlap | 47 ms |
| ACARS telemetry increase under forced overlap | 31 ms |

All requests in the capped scenario succeeded. A separate staging test used two SQLite writers to overlap a Staff publication with an existing pilot’s ACARS filing. Both completed, with one dated sector, one PIREP and one aircraft movement. These are local staging results. Performance on the production server and the owner’s browser acceptance are separate.

## Owner acceptance on isolated staging

Use separate Full Staff/CEO, Planner, Publisher, Observer and pilot sessions. Select future dates relative to the staging server clock. Keep a copy of the baseline staging backup. The sample local cases below use the January 2027 week in the accepted Phase 0 plan.

| Scenario | Pass condition |
|---|---|
| Staff access | Full Staff can open the Operations tab. Planner reaches the same panel through Ops desk. Publisher can publish with view rights and cannot silently edit. Observer can inspect published rows without a write control or export. Revoke a grant in another session and confirm the next action is denied. |
| Seasonal through-flight | Create KCVG–KORD–KCVG, Monday/Wednesday/Friday, 4–31 Jan. Enter 22:30 Eastern and 23:30 Central, with two 75-minute blocks and a shared number per operating day. Preview shows 12 occurrences and 24 dated sectors. First UTC departures are 03:30 and 05:30 on Jan 5. Turn is 45 minutes. Repeat the publish confirmation and reload. There are 24 sectors and one audit publication. |
| Tools and conflict | Copy, reverse and clone a season. Shift multiple selected drafts. Generate a number in an allowed block with parity and check the reserved block is skipped. Preview an intersecting schedule with the same number and overlapping UTC interval. Publish is disabled. Preview a disjoint season and confirm the number can be reused. |
| CSV and standalone service | Dry-run one invalid row and one valid row. Correct the row and confirm the draft count shown. Nothing is published at import. Repeat the apply and check the draft count remains the same. Create a standalone one-off and use separate services for extra frequency. |
| UTC/local time | Preview a New York 02:30 in a spring gap and a fall 01:30 with two folds. Confirm the blocking messages and resolve with an explicit exception. For Jan 8 01:00 Tokyo to Los Angeles, a 540-minute block gives Jan 7 16:00 UTC out and Jan 8 01:00 UTC in, displayed as Jan 7 17:00 Pacific. |
| Rotation and revision | Enter a 60-minute minimum turn for the two sectors above to flag the 45-minute turn. Fix the minimum. Inspect a positioning gap and preferred-tail overlap. Suppress a future date, retime an unbooked occurrence and try a stale edit. The suppression withdraws that occurrence, the retimed sectors keep their IDs and elapsed rows retain original times. |
| Legacy and backup | Check the ordinary pilot’s existing route, held booking, dispatch and filing before and after Staff publication. Expect no dated SOC rows in pilot views and zero SOC changes to operational records. Restart and restore the SOC backup and check automatic coverage. Compare coverage, stable IDs and audit history. Restore a legacy backup separately and inspect an empty SOC with the original pilot history intact. |
