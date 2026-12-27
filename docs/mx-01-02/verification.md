# Isolated staging verification

Verification uses temporary SQLite databases, synthetic airframes, test accounts, and the local staging mode that suppresses live notifications. The Chromium screenshots were taken against that local staging setup. The operational fleet and production services were outside the exercise.

## MX-01

- Migration retains A/C hours and an existing heavy-check timer. B/D, calendar and cycle baselines distinguish simulated initialization from recorded work.
- Tests exercise independent hour, cycle and calendar boundaries, projected dates and multiple check requirements. Human ACARS, Otto and a company ferry contribute airborne utilization to the same asset. A repeat movement and repeat ferry confirmation do not accrue additional utilization.
- Completing C with A omitted leaves A progress intact. The open grounding defect persists through unrelated write-up clearance and work-order approval. Clearing that last defect restores availability.
- The approved event remains associated with the same asset after a registration change and after roster removal. The activation preview rejects a stale review. Restoring legacy enforcement retains the history.
- Existing AOG recovery, contractor charging, shop ferry, heavy check, SOC and ACARS recovery behavior are covered by the repository regression suite.

## MX-02

The synthetic B738F starts at KMIA with 12 hours remaining before C. The comparison finds two eligible KCVG facilities and rejects a widebody-only facility. Staff reserve one bay, detect an overlapping slot and cancel a second reservation. Induction is rejected at KMIA. An existing company ferry moves the asset to KCVG and records its cycle. A simulated pilot commitment prevents induction until cleared. The inducted aircraft is blocked from ordinary movement. Staff record C scope, approve return to service and verify the cleared C counter, preserved A counter, released bay, permanent event and unchanged company ledger during maintenance. Separate B and HMV orders exercise their independent resets.

The Staff boundary tests cover read-only Scheduler access, Fleet Manager operations, blocked cross-origin and unconfirmed requests, and separate counter adjustment authority. The browser test exercises the workspace, aircraft history, facility comparison, provider management and activation confirmation.

Run the focused checks with `python tools/run_tests.py maintenance_program maintenance_browser`. Hosted check results are recorded on the pull request.

## Screenshots

- [Maintenance Control](screenshots/maintenance-control.jpg)
- [Airframe check progress and history](screenshots/airframe-maintenance.jpg)
- [Maintenance Planning and bay capacity](screenshots/maintenance-planning.jpg)
- [Facility comparison](screenshots/facility-comparison.jpg)
- [Maintenance Configuration](screenshots/maintenance-configuration.jpg)
- [Activation and rollback control](screenshots/maintenance-activation.jpg)

## Owner staging acceptance

Use a representative staging backup to review the migration preview and planned maintenance network. Run an authorized flight and full work-order cycle using a synthetic airframe, with a simultaneous restriction and a reserved commercial aircraft. Check the expected return date, approval audit and unchanged finance reports. Rehearse the rollback control with an inducted visit. Verify the operator's staging deployment and release of an existing heavy-check ferry before enabling enforcement for the operational fleet.

The direct comparison is advisory. It excludes facilities outside direct positioning range and uses the planning model for flight time. Work-order duration and price are configurable estimates. Unassigned SOC services appear as network services until an aircraft is concretely committed. The local simulation exercises the app, APIs and database. It does not provide live simulator operator acceptance.
