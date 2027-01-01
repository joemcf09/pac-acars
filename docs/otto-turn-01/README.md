# OTTO-TURN-01 · Aircraft ground turnaround

An Otto aircraft moves from available to committed, awaiting departure, enroute, and arrived. Successful arrival settlement puts the flight in Flight History and parks the tail at the arrival station. The availability service checks the tail's ground turnaround deadline alongside maintenance, retirement, contracts, and reservations. The homepage continues to report ARRIVED, and the Live Map removes the settled flight from its airborne list.

## Staff operation

Open **Staff → Otto → Settings → Ground Turnaround**. The initial policy is enabled. The fallback is 45 minutes for commercial operations and 25 minutes for empty positioning. The technical-stop minimum is 30 minutes. Staff can set individual profiles and the fallbacks from 0 to 1,440 whole minutes. Restore recommended defaults restores enablement and the initial durations. PAC uses the catalogue code A332F for its A330-300P2F. B732F starts at 30/20 minutes and B742F at 60/30 minutes. Additional catalogue entries inherit the fallback until explicitly configured. The actual operating tail determines the profile, including substitutions.

Open **Fleet Locations** to see the physical station, remaining turnaround, UTC ready time and airport-local ready time. A tail in turnaround can be reserved for a future departure at or after its ready time. The booking transaction holds the selected tail for that assignment and checks eligibility again at departure. Human dated bookings use their published departure for planning and check readiness again when starting ACARS. Legacy and ferry bookings, which can depart immediately, use current readiness.

**Complete Turnaround Now** requires a Site Administrator, CEO, or the explicit *Complete Otto ground turnaround* capability. Confirm the tail and station and enter a reason. Otto records the actor, original ready time and revised ready time in the flight audit. Maintenance and existing commitments continue to govern the tail. Expedited Arrival uses its effective settled arrival time for turnaround and retains the modeled movement, cargo, fuel and financial outcome.

Published rotation ground intervals and committed positioning stops are applied alongside the turnaround minimum. The later of the scheduled departure, the required itinerary ground time and the turnaround deadline determines when the next sector can leave. Turnaround can overlap scheduled ground time. Through freight and the itinerary's aircraft assignment stay with the duty. Turnaround has no Otto flight concurrency slot. A continuation can wait for a flight slot while the rotation still protects the tail.

## Storage, upgrade and rollback

Normal startup creates the additive `aircraft_turnarounds` and `aircraft_turnaround_policy` tables. Each turnaround is keyed by its originating Otto flight ID and stores the asset ID, effective arrival, profile, duration, original ready time and current ready time. The audit table records policy edits and overrides. All stored times are Unix UTC timestamps. Eligibility compares the deadline to the proposed departure or current time. Expiration requires zero writes. Indexes cover tail eligibility and active turnaround windows.

Historical flights get no retrospective restriction. Previously committed flights keep their existing releases and receive the current turnaround policy when they settle. Existing reviewed ground intervals remain in force. Configuration applies to future arrivals. Disabling the feature prevents new turnaround records and honors deadlines already recorded. The arrival settlement transaction creates the record with the normal cargo, financial, fuel and maintenance effects. Replayed requests and worker restarts retain the original completion and deadline.

The previous application release can read the migrated database. During a code rollback, plan for the previous release to omit enforcement of the recorded turnaround deadlines. Reconcile active commitments before restarting the previous release. Retain the additive tables so their history is available if the candidate is reapplied. Use a verified data restore only when the owner has selected the recovery point and reconciled subsequent activity.

## Screenshots

- [Staff configuration](evidence/staff-configuration.jpg)
- [Fleet Locations](evidence/fleet-locations.jpg)
- [Future dispatch](evidence/future-dispatch.jpg)
- [Complete Turnaround Now](evidence/complete-turnaround.jpg)
- [Rotation ground-time review](evidence/rotation-dispatch.jpg)

## Owner staging acceptance

1. Record the previous release, candidate SHA, active commitments and enabled features. On the staging host, stop `pac-staging` and pause all other staging writers. Keep the staging data and credentials isolated and keep `PAC_STAGING=1`.
2. Capture and verify a private backup before updating. Use a new backup filename and a new restore directory. Record the digest, release SHA and verification results.

   ```sh
   python3 deploy/recovery.py capture /home/pac/pac-staging/shared/data /private/backups/otto-turn-before.zip \
     --writers-stopped --revision STAGING_BEFORE_REVISION
   sha256sum /private/backups/otto-turn-before.zip
   python3 deploy/recovery.py restore /private/backups/otto-turn-before.zip /private/drills/otto-turn-restored
   ```

3. Check out the candidate SHA on the deployment workstation and run `deploy-staging.bat` against the configured staging host. Verify `/up`, the migration, the original settings and preexisting commitments. Pause the review if the backup or its isolated restore fails. [Staging deployment](../../deploy/DEPLOY.md#the-test-copy-stagingpac-vacom) · [Recovery and verification](../pac-opt-01/01a-recovery-and-staging.md)
4. Settle commercial MD11F, empty MD11F, commercial B748F and revenue-bearing positioning flights. Verify 45, 25, 60 and the actual type's commercial duration, respectively. Verify exactly one flight operation, ledger result, fuel observation and maintenance movement per flight. Check cargo custody at arrival, including Interline and cargo sealed through a technical stop.
5. Verify that immediate Otto releases, human bookings and ferries are blocked during turnaround. Accept a future release at or after readiness and attempt a conflicting assignment from a second session. Verify UTC and local ready times. Let a deadline elapse, restart the worker, and retry a settled release. Verify no new Cargo, Finance or Maintenance movements.
6. Run a short scheduled turn and an already sufficient scheduled ground interval. Expedite an arrival and run a delayed arrival. Check the earliest departure and projected delay and reconcile downstream custody. Compare the Live Map, Fleet Locations, homepage board and Flight History.
7. From a dispatcher account, verify override denial. From a CEO or Site Administrator account, confirm and give a reason. Reconcile the audit and confirm that any maintenance hold or existing commitment still applies. Repeat with a landing that triggers maintenance. Finish maintenance while a separate turnaround is still active.
8. Change a duration and disable Ground Turnaround while an aircraft is already in turnaround. Compare stored deadlines. Verify existing deadlines expire and future arrivals follow the new policy. Run the owner workload at peak concurrency before approving release.

## Private Roadmap

Proposed update for **OTTO-TURN-01 — Aircraft Ground Turnaround and Availability Management**. Link the candidate PR, CI, acceptance tests and screenshots. Keep owner staging acceptance pending. The connected account received a Projects access denial for the private PAC Roadmap.

## Isolated verification evidence

The backend integration case used 56 tails across 11 types. It released 22 concurrent Otto flights and expedited one before the main batch. The worker settled the other 21 arrivals in **587 ms**, with **19 overlapping turnarounds**, no writer wait, and a **54 ms** longest transition. This is a single Cloud fixture measurement. A representative owner workload remains part of staging acceptance.

In the same batch, the 22 completed Otto flights produced 22 flight operations, 22 maintenance movements, 22 fuel observations, 21 cargo arrivals and no pilot reports or wallet payments. The completed flight rows reconciled to **$214,260 revenue**, **$4,420,128 modeled direct expenses** and **4,830,518 lb of fuel used**. A restart, a repeated release and an override preserved the settlement records. Existing Otto Interline and expedited-arrival regressions cover separate cargo and financial paths.

The synthetic backup and isolated restore verified all seven files, including three databases, with zero foreign-key violations. Capture took 0.557 seconds and verification and restore took 0.221 seconds. A separate pre-upgrade restore preserved completed and active flight, cargo, aircraft and financial rows. The first post-upgrade settlement applied a 30-minute turnaround to the preexisting enroute B733F. Previously completed flights received no turnaround rows. Run the same checks on owner staging before deploying there.
