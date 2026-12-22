# SOC-01A owner acceptance

Open **Management → Staff → Operations → Scheduled Operations Center** in isolated staging. Use future service dates relative to the staging clock, a Full Staff account or separate planner and publisher accounts, a Staff Observer, and an ordinary pilot. Use synthetic schedule and customer data. The [final acceptance matrix](final-acceptance.md) covers the second owner review and the automatic 30-day timetable. The [SOC-01 guide](../scheduled-operations.md) covers clock conventions, number policy, rollout and restoration.

## Owner findings and corrections

A fresh CSV dry run signed a new request and bypassed the existing same-request replay receipt. Two identical services imported twice produced four drafts on the owner-tested build. The importer now compares normalized definitions with drafts and latest releases. Exported service identities and recorded source keys identify changed definitions for explicit revision. Reordered CSV rows and equivalent exception and suspension order have no effect on the comparison. Distinct seasons, additional compatible frequencies and intentional copies remain available. SQLite write-time checks cover simultaneous previews and submissions.

Individual and bulk **Discard** require confirmation, current draft versions and the separate Staff scheduling discard grant. A never-published service is removed from the schedule list. Discarding a draft of a published service clears the draft and retains the released revisions and dated sectors. The audit records the actor and affected draft. Use withdrawal or retirement for published coverage.

## Before and after

The same seven-day KCVG–KMIA service was created, validated and published in Chromium against the owner-tested commit `339393f` and SOC-01A. Each button activation or manual flight-number entry counted once. Identical name, airport, date, time and aircraft entries were excluded. A transition was movement between the schedule list and a different editor, inspection or publication surface, including the final return to the list.

| Measure | SOC-01 | SOC-01A |
|---|---:|---:|
| Button activations | 6 | 7 |
| Manual flight-number entries | 7 | 1 |
| Measured actions | 13 | 8 |
| Surface transitions | 4 | 2 |
| Final publication confirmations | 1 | 1 |

The recurring flow used 38% fewer measured actions. SOC-01A adds the Daily preset and Apply to selected days, and combines opening and loading the initial publication preview. Number suggestions can be reviewed and applied in the unsaved editor. The paired-service editor can save both drafts and prepare their planned rotation in a single workflow.

## Staff application checklist

| Scenario | What to check |
|---|---|
| 1. Recurrence | Under **Schedules**, create a KCVG–KMIA service for seven days. Set **Daily**, enter one common number, and apply it to the selected days. Change one weekday's number and verify the preview distinguishes the override. Repeat with **Weekdays** or **Weekends**. |
| 2. Number policy | Create an allowed numbering block and reserve the first few numbers. For an unsaved service, use **Suggest number**. Check the requested parity, confirm the candidate and verify the reserved numbers were skipped. |
| 3. Pair and route links | Open **New outbound and return** for KCVG–PANC and PANC–KCVG, select a weekday pattern and inspect the suggested legacy routes. Enter a block duration, suggest a return with a 120-minute turn and confirm the candidate. **Review pair** should show both departures and arrivals and report the ground interval. Keep one leg standalone on a separate trial. |
| 4. Plan and publish | Select **Prepare a planned aircraft rotation**, then **Create draft pair**. Expect two distinct drafts and a pending rotation. Select both drafts, preview the effective date and check the included adds, local and UTC times and any blockers. Choose **Publish timetable** once. Confirm ordinary pilot listings and fleet reservations show no new entries. |
| 5. Rotation turn and review | Open the pair in **Rotations**. Set its minimum turnaround to 121 minutes for a 120-minute turn. Validate and expand the grouped warning to inspect dates. Restore 120 and validate again. Check the timeline, block, ground, elapsed and planned utilization figures. Save the plan. Publish a future retime and confirm the affected rotation returns to **Needs review**. |
| 6. Timetables | Check the same published services in **Recurring timetable** and **Dated timetable**. Use date filters and weekly navigation, compare airport-local and UTC times and record an instance ID. Check an overnight or date-line sample and inspect the applicable service revision. |
| 7. CSV safety | Upload or paste a template with two valid schedules. Check **2 New**, import, then check **2 Created**. Dry-run the same file again and verify **2 Unchanged**, **0 Created** and no extra drafts after applying. Change a row with an existing key and verify it is flagged for revision. Try an invalid type and a flight number that conflicts with a published schedule. Confirm both are blocked. |
| 8. Draft disposal | Discard one imported draft from its row. Select two other drafts and use **Discard drafts**. Save a revision of a published service, discard the draft, and verify the released times, revision, instance IDs and history are retained. Open a draft in two sessions, edit it in one and confirm the other receives a stale-version error on discard. |
| 9. Legacy conversion and exports | Under **From existing routes**, search and select two routes such as PAC1022 and PAC1023. Set a common season and operating pattern. Preview and create the group with departure time blank. Expect two **Timing needed** drafts with known routes and eligibility. Verify publication requires explicit times and numbers. Test selected, filtered, current-page and dated-range export scopes. |
| 10. Permissions and restart | Give the planner View, Create, Edit, Import and Discard while giving the publisher View and Publish. Check their separate controls and verify Observer can inspect only published data. Restart staging and compare the released service, sector IDs, rotation and audit. Check a pre-SOC and a post-SOC backup in isolated staging. |
| 11. Commercial continuity | Use **Commercial association** to set an example customer and reference on a pair. Copy and reverse one draft, export and import a separate example, and inspect both source and resulting drafts. Review and publish a future association-only correction. Verify dated exports before and after the effective date carry the correct reference and retain the same sector IDs. |
| 12. Existing pilot workflow | In the ordinary pilot session, compare the legacy mission board, held booking and fleet assignment before and after SOC publication. On the staging instance, run the existing dispatch and filing flow and verify its usual effects. |

## Representative screenshots

- [Desktop workstation and inline editor, 1365 px](schedule-workstation.png)
- [Narrow dark-theme editor, 800 px](schedule-narrow.png)
- [CSV dry run identifying a repeat import](import-preview.png)
- [Planned rotation timeline and totals](rotation-plan.png)

## Limits and staging measurements

A CSV or publication group contains up to 25 services, an upload up to 200 sector rows, and a publication up to 720 changed dated sectors. A timetable is limited to a 31-day UTC window and a range export to 200 sectors. Filter-wide schedule CSV is limited to 25 services. Page selection and date filters make larger work reviewable in independently committed groups. A service can have a longer season than the rolling 30-day dated horizon. The rotation timeline illustrates one operating date and its totals cover the selected planning window. The timetable uses a weekly navigator and date filters. A month grid, a persistent multi-group queue and automated rotation optimization remain follow-on candidates.

The staging sample used 27,000 dated sectors and 10,000 synthetic PIREPs with Waitress pinned to one CPU. It repeated 30 publications of 712 changed sectors and exercised legacy booking and authenticated telemetry during the publication write. The UTC query used the indexed departure range.

| Measurement | p95 | Phase 0 budget |
|---|---:|---:|
| Timetable page | 43 ms | 300 ms |
| Publication preview | 159 ms | 2,000 ms |
| Publication writer | 150 ms | 250 ms |
| Legacy booking increase under overlap | 9 ms | 100 ms |
| ACARS telemetry increase under overlap | 18 ms | 100 ms |

## Regression record

The consolidated local suite passed all 181 files, including 14 browser files. The Staff scheduling regression also exercised an upgrade from the owner-tested version-1 schema, restart, backup restoration, concurrent imports and commercial revisions. A separate isolated test overlapped Staff publication and legacy ACARS filing and recorded one dated sector and one PIREP effect.

The first hosted SOC-01A run passed all 167 backend files and the Staff scheduling browser case. The directional cargo board case timed out while waiting for the estimated cargo text. The same case passed locally against both upstream main and SOC-01A. The directional board and its tests were unchanged by this increment. [First hosted run](https://github.com/joemcf09/pac-acars/actions/runs/50843116212)

## ACMI integration boundary

ACMI remains the source of customer identities, contracts, authorized routes and frequencies, tier and effective dates, and dedicated aircraft eligibility. SOC owns schedule definitions, numbers, clock interpretation, stable service and dated-sector identities, the authorized validation and publication workflow, and advisory rotation plans. The Staff editor keeps the existing customer label and an optional contract ID reference. Version-1 schedule CSVs with the original header and those with the optional final `contract_id` column are accepted. Schedule and dated exports carry the association for the relevant draft or release. Copy, reverse, seasonal clone, pair creation, route conversion and revisions retain it. A future association-only revision keeps sector IDs and applies normal effective-date and publication protection. Staff Observer views omit the commercial fields. [ACMI follow-up on #171](https://github.com/joemcf09/pac-acars/issues/171#issuecomment-7918197579) · [SOC owner design decisions on #195](https://github.com/joemcf09/pac-acars/issues/195#issuecomment-7918204580)

A reference is presently planning metadata. The downstream ACMI increment needs to resolve customer and contract identity and bind each proposed service or sector to its authorized route or frequency requirement and effective terms. It also needs to check contract-specific type, tail and dedicated capacity against the shared schedule and rotation validators, and use the existing revision/publication process when proposing future changes. Coverage reporting and actual block-hour or settlement credit belong to that increment and the existing operational and financial authorities. SOC-02 owns dated pilot booking, dispatch and operational lifecycle integration.
