# OPS-01 Human booking expiration

PAC can release an abandoned human booking through the existing cancellation transaction. The policy starts disabled on new and upgraded databases. Staff keep the existing draft, booking, incident and goodwill actions in Flight Support.

## Booking and flight state

The booking row remains authoritative for pilot and reservation identity. The expiration record has one row per current booking and retains its initial UTC deadline, extension, activation grace, reminder flags and next evaluation. The booking identity and original timestamp stay intact. The effective deadline is the latest of the initial deadline, activation grace and staff extension. Deadline examples use UTC.

The first deadline comes from the confirmed booking timestamp plus the validity in force when PAC records the booking. For existing reservations with no recorded deadline, first activation uses the reviewed policy and the original confirmed timestamp. A timestamp filled in by a legacy migration does not qualify as an original timestamp. An edit, a login, a SimBrief refresh and a draft do not reset the deadline.

| State shown in Flight Support | Decision |
| --- | --- |
| Booked or expiring soon | Send the configured warnings and consider release when the effective deadline passes. |
| Preflight protected | Keep fresh, booking-specific activity. A server-accepted ACARS tracking start remains protected even if preflight lasts longer than the booking deadline. |
| Active flight protected | Keep the aircraft and reservations held while PAC sees current tracking from the matching booking. |
| Recovery required | Keep the booking when durable start or movement evidence survives a timeout, crash, explicit interrupted abort, or restart. |
| Awaiting PIREP or settlement | Protect complete ACARS records and linked PIREPs, including pending manual submissions. |
| Review required | Defer for contradictory evidence, missing identity or uncertain custody. |
| Staff extended | Retain the override as a separate dated action. The underlying flight state still determines protection. |
| Completed, manually released or automatically expired | Close through the corresponding existing lifecycle. Automatic expiration is recorded once in intervention history. |

PAC uses its persisted release-start marker, matching checkpoint, flight-specific ACARS status and heartbeat, movement and phase evidence, recovery files and PIREP records. A stale heartbeat can change the label from active to recovery. Only a checkpoint with explicit stationary preflight evidence, an empty off-block/airborne/landing/on-block clock, no movement or later phase, and no other start or recovery evidence can age out as an abandoned draft. Fresh drafts protect the booking for ten minutes from the last recorded checkpoint. An ambiguous checkpoint requires staff review. A completed flight record handed off by an older client also leaves durable evidence.

A pilot who starts at hour 47 stays protected through the end of the flight. The API continues to use the existing booking key and release protocol. Current PAC ACARS clients require no update for OPS-01. Deploy the PAC website and its standard workers together. If the optional private Discord notification is enabled, run the Discord service from the same server release. Crewmembers with older clients remain protected when the server cannot verify flight state.

## Booking category and resource handling

| Booking category | Release path |
| --- | --- |
| Legacy scheduled, regular missions, jobs, urgent freight, event lifts and relief | PAC cancels the individual booking, restoring only the matching unflown board opportunity if the source still allows it. For event and relief operations, other lifts and event definitions retain their own state. |
| SOC Basic and undated rotation sectors | PAC uses the confirmed booking timestamp. On-demand Basic service dates identify the published service and do not specify a fixed UTC departure. |
| SOC Advanced and dated rotation sectors | The OPS-01 deadline also has a floor of the scheduled UTC departure plus the applicable SOC late window when the booking is recorded. Existing SOC rules still determine whether the departure can be started. Extensions hold the booking and do not reopen a closed operational departure window. While OPS-01 is enabled, booked departures go through OPS-01. The separate SOC sweep continues to process eligible unbooked sectors. While OPS-01 is disabled, previously installed SOC no-show rules still apply and honor recorded grace and extensions. |
| Rotations, tours and through freight | Validate the exact reserved sector, return through freight to its existing rotation custody, and cancel only the pending sector using the rotation workflow. Earlier executed sectors and progress are retained. |
| Training and checkrides | Release an unstarted individual booking with a verifiable reservation, including dedicated training that uses a temporary aircraft. Qualification or progression depends on the existing completed-flight workflow. |
| ACMI and partner-supplied aircraft | Defer bookings whose aircraft commitment belongs to a contract or cannot be matched to a local reservation. Staff use the ACMI or partner workflow for those commitments. Otto-owned operations are excluded. |

The cancellation transaction checks the aircraft and cargo identities before release. The existing dispatch release restores eligible aircraft at their stored location and respects maintenance. Aircraft with another active assignment stay protected. Otto can compete for eligible work under its existing dispatch rules.

Persistent freight with a verified station reservation returns to waiting inventory at that station. AWB identity, weights, pieces, original promises, tariffs and existing movements are retained. Legacy flight-specific paperwork entries are withdrawn through the same cancellation rules used by manual release. Cargo with unresolved station custody or overlapping reservations is held for review. Temporary load-plan positions end with the reservation. Physical consolidation and through-cargo ownership are retained on the warehouse and rotation records.

The current Interline flow treats a uniquely acknowledged inbound `taken` reservation as local custody. Expiration releases that local flying reservation using the existing cargo service. It performs no remote hand-back or acknowledgement. If local and partner custody cannot be confirmed, the transaction keeps the aircraft and all cargo reserved. Resolve the delivery or receipt in the existing Interline workflow and the worker will evaluate the booking again. The booking release does not file a report, pay wages, levy expiration charges, or recognize simulated operating costs or revenue.

## Configure, preview and activate

1. Sign in as CEO or Site Administrator. Open **Management → Staff → Feature Management → Human Booking Expiration**.
2. Review the defaults. Automation is disabled. Validity is 48 hours, reminders are due at 24 and 2 hours before expiration, and the evaluation interval is 5 minutes. The activation grace defaults to 24 hours. Staff extensions and private crew mail are enabled. Private Discord delivery is off.
3. Choose **Preview / dry run**. Check eligible, upcoming, protected and deferred bookings and review the reason for each finding. To preview activation, select **Enable automated expiration** before requesting the preview. The dry run reads the booking and policy snapshot without releasing resources or sending pilot notices.
4. Use **Save policy** and confirm activation. If a setting or affected booking changed since the preview, review the new preview and confirm again. Bookings immediately eligible receive the grace period and private notification through the configured channels. Re-enabling uses the same safeguards.
5. Review **Automated Operations** for the cadence, next evaluation, last successful evaluation, recent failures and the latest evaluation counters. **Flight Support** shows live booking protections. Routine worker passes do not add permanent history entries. Recent deferrals remain on the held booking until the worker clears them, or until the booking is closed.

The optional private Discord nudge uses the installed bot, the pilot's verified Discord link and PAC's existing authenticated event feed. The bot claims a message once before attempting delivery. Offline bots, unlinked accounts and disabled DMs can miss the optional nudge. Crew mail is the durable notification channel. Staging suppresses Discord sends.

Example crew mail includes **Booking expiration reminder**, with the flight, route, aircraft and effective UTC deadline, and **Booking automatically released**, which directs the pilot to **My bids** to find or prepare another flight. Extensions, grace periods, final warnings and staff releases have separate subjects.

## Operate Flight Support

Use **Booking management** for the UTC-day summary, filtered queue and inspection. Search by pilot, flight, airport or aircraft. Review and recovery items sort first. **Inspect** shows aircraft location, activity evidence, checkpoint, cargo totals and extensions. **Expired history** lists recent system releases. **Intervention history** distinguishes automated release, manual release, draft clearance, reviewed recovery and staff extensions. Recent deferrals appear separately within the history view. Use **Incidents** to file, resolve and authorize goodwill on the existing cases.

Authorized intervention staff can choose a 12-, 24- or 48-hour extension or enter a custom UTC deadline within 30 days of the later of the current deadline or current time. Enter a reason and confirm the displayed deadline. Extensions apply only to a live reservation. An overdue booking still held by PAC can be extended. A completed release cannot be resurrected. The site records the former and revised deadline, author, reason and UTC action time.

For an active or interrupted flight, have the pilot stop tracking and decide if they can resume or file. Review the saved evidence. Clearing an unresolved draft requires confirming that the flight cannot resume or file from that recording. Staff can then use the normal manual release if the booking and resources are eligible. Use the existing incident and PIREP review workflows for any discrepancy. Ordinary pilots can see the status of their own booking in **My bids**.

## Upgrade and recovery

The migration adds SQLite tables, indexes, booking deletion/replacement triggers, and a nullable audit detail field. It retains the original booking columns and stores expiry configuration in the logbook. PAC's SQLite backup and restore therefore carry policy, activation grace, extensions, notifications and audit together. It does not backfill synthetic deadlines onto bookings whose original timestamp is unknown.

The indexed worker checks due reservations in bounded batches using the existing timetable worker. SQLite serializes the final decision with ACARS start and recovery writers, PIREP submission, staff extensions, cancellation, aircraft grounding and cargo updates. An expired booking cannot be revived by a delayed start. A caught release conflict leaves its aircraft and cargo intact. For older ACARS versions, the same booking identity and durable tracking evidence are used.

To stop new OPS-01 releases, disable automation in Feature Management. Keep the database in place. Back up before any version rollback. A rollback to a code version before OPS-01 no longer evaluates these deadlines. Retain the audit and intervene through the earlier workflows. Revalidate readiness and repeat the activation preview after re-upgrading. Released bookings are not recreated by rolling back application code or disabling the policy.

## Owner staging and production checklist

- [ ] Keep expiration disabled on initial deployment. Verify the fresh and upgraded server start normally and PAC's standby workers are listed.
- [ ] Preview with a representative staging snapshot. Check an unflown legacy booking, an advance SOC booking, an interrupted flight, a pending PIREP, an extended booking, a rotation with retained cargo and a partner shipment.
- [ ] Enable only in staging and check grace mail, both warning thresholds, an automated release, a staff extension and a competing ACARS start. Recheck treasury, pilot wallet, aircraft location and warehouse custody.
- [ ] Review the staff desk and My Bids on a phone and desktop in both themes. Verify incident reporting and review one manual release.
- [ ] Compare the staging queue latency with the synthetic measurements in the verification handoff. Spot-check disabled behavior again and validate the final-head package checks.
- [ ] Approve production deployment separately with automation disabled. Run the production preview and review each deferral before authorizing activation. Record the grace period, operator confirmation and first monitored worker run.

See [verification evidence](verification.md) and the [proposed Roadmap update](roadmap.md).
