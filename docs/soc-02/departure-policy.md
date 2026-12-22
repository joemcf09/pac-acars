# Scheduled operations policy

Open **Staff → Settings → Site and rules → Scheduled Operations Policy**. The CEO can save the policy or restore defaults. Staff Observer can read the policy and published timetable.

| Setting | Default | Valid values |
|---|---|---|
| Advance booking | 24 hours | 1–720 whole hours |
| Early departure | 12 hours | 0–72 whole hours or unrestricted |
| Late departure | 12 hours | 0–72 whole hours |
| Expire at the next departure of the same service and sector | Enabled | Enabled or disabled |

An explicitly saved advance booking setting takes precedence over `PAC_SOC_BOOKING_HOURS`. An integer environment setting is bounded to 1–720 hours. A missing or invalid value falls back to 24 hours. **Restore defaults** clears the saved overrides and reapplies the environment fallback if present. Startup does not replace saved settings. CEO changes are recorded in the schedule audit.

## Booking and tracking

Pilots can browse future published departures outside the booking window. A pilot can reserve and prepare a flight beginning exactly 24 hours before departure under the defaults. The reservation holds the chosen aircraft immediately. PAC currently has one active booking per pilot and does not have a future aircraft reservation calendar.

A scheduled departure at **0300Z on 24 Dec 2026** can commence tracking from **1500Z on 23 Dec 2026**. Without a shorter recurrence cutoff, unstarted eligibility ends at **1500Z on 24 Dec 2026**, exclusive. Dispatch reviews, signing and SimBrief preparation can take place before the tracking window opens. My Bids shows the scheduled departure, earliest flight start and unstarted expiry. Schedule Network dates continue to use the published UTC departure. Today's Ops includes the current UTC day, eligible overdue sectors and future sectors whose early window has opened. With unrestricted early departure, Today's Ops includes future sectors within the booking window.

Each occurrence stays tied to its publication snapshot and is claimed separately. When recurrence expiration is enabled, the next published departure of the same permanent service and leg can shorten the late window. Flight numbers, airport pairs and the next flight's early window do not determine the cutoff. The existing rules still govern qualifications, tail availability, maintenance, aircraft positioning and sequencing.

## Active bookings, cancellations and records

Existing unstarted bookings retain their reservation and published snapshot when a CEO changes the policy. The current early and late policy applies dynamically. Shortening the advance window affects new reservations and leaves existing reservations in place. A shorter departure expiration can close an unstarted booking immediately, and the timetable worker releases it on its next pass. A policy change never reopens a recorded cancellation.

Opening tracking or saving an idle preflight checkpoint does not protect the reservation from expiry. PAC requires the existing tracking start authorization and recorded off-block or airborne evidence from the simulator recorder. PAC records first movement durably on the booking. Existing resumable checkpoints with recorded movement are also protected. The recorder must report valid movement before expiry if PAC has no prior evidence of commencement. A legitimately commenced, resumable or reported flight survives the cutoff. An ACARS reconnect, a restart and a controlled rollback to legacy booking preserve those protections. A manual PIREP linked to a dated reservation still goes to Staff review, and its recorded departure must be within the allowed window.

The timetable worker cancels unoperated departures in bounded passes. For held unstarted departures it releases the tail, booking and cargo reservations in the same database transaction. An occurrence that was never held, or had been voluntarily released, is recorded as having no pilot assigned at expiry. An assigned occurrence that expires before commencement records a booking expiry. Cancelling a valid reservation returns the departure to discovery. No cancellation automatically books another flight.

The cancellation ledger retains the occurrence and service IDs, sector, flight number, airports, scheduled clocks, revision, reason, source and last assignment where known. Staff can browse cancelled sectors in the timetable and in service history. The ledger survives normal timetable compaction, which also retains cancellation counts. Unbooked departures outside SOC-active periods or before the lifecycle migration are excluded from operational cancellation. Existing dated bookings still receive normal protection and expiry handling. Accepted and pending reports use the existing PIREP records. Early and late flights keep the original scheduled operating date and separate actual ACARS or manual timestamps.

The additive SOC startup migration creates the cancellation ledger and indexes recurring departures by service, leg and departure time. Existing SQLite backups contain the ledger and the existing full backup also carries settings. Existing clients keep their request formats. Staff mode responses add policy metadata, dated discovery adds per-flight eligibility and booking-open times, and ACARS hello adds the booked departure window.

## Future integrations

- Dynamic cargo under Issue #154 will need to use actual inventory and readiness at the time of an early departure, including transfer freight, weight and volume limits.
- Future ACMI and rotation rules can refine the effective policy using the existing permanent service and sector identity. Aircraft continuity, predecessor completion, maintenance and turnaround remain separate operational checks.
- Future Staff-authorized closed-loop Living Airline rotations under Issue #173 can share occurrence identity and operational records. Cancellations, actual times and scheduled dates are retained for future reporting.
