# Aircraft maintenance operations

## Staff workspace

**Fleet & Maintenance → Maintenance Control** lists availability, open defects and upcoming checks. Search by registration, airport or aircraft type. The 7-, 30- and 90-day filters use forecast dates and each program's warning levels. Open a registration for the applicable program revision, remaining utilization, calendar dates and permanent asset history. Search an old registration to find archived aircraft.

**Fleet & Maintenance → Maintenance Planning** lists upcoming checks, reservations and active visits in induction-date order. Open **Plan maintenance**, enter the registration and check, then compare compatible facilities and available windows. An exclusion explains aircraft, capability, positioning or maintenance allowance constraints. Choose a facility, associate any related defects and create the work order. The initial order is a draft. Mark it planned or reserve a UTC induction window directly. Changing the reservation requires another capacity check. Cancellation requires a reason and retains the reservation history.

Verify the aircraft at the facility using the live fleet location. Use an existing approved operation for positioning. The planning comparison estimates a direct empty flight and applies PAC's runway, range, fuel service and airspace rules. Multi-leg positioning remains in the existing ferry tools. A due aircraft outside the reach of a compatible station needs Staff reconciliation. MX-02 does not dispatch a new maintenance positioning flight.

Induct within the reserved window. PAC rechecks the aircraft location, concurrent maintenance, bay occupancy and existing pilot, Otto and dedicated ACMI commitments. In **Record scope**, select the checks actually performed and attach a note or reference. An authorized approver records the return-to-service decision. PAC releases the bay and resets only the checks recorded in scope. Staff clear related defects separately through the existing write-up process. Maintenance estimates do not debit the treasury.

The visit stays in the hangar while Staff review the scope. A late visit holds capacity after its estimate expires and can delay subsequent inductions. Review expired slots, overdue work and conflicting commitments before confirming bookings. A provider's estimate is a planning assumption. PAC's simulated downtime can differ from the calendar window reserved by a real-world provider.

## Configuration

**Maintenance Configuration** manages programs, providers and facilities. A type-specific program takes precedence over a family-specific program and the fleet default. A program uses stable check codes with editable titles, so a fleet may disable B or name D a Heavy Maintenance Visit. Included check codes define the maximum reset scope. Only completed checks selected within that scope reset. Facility capability codes must match the primary and applicable included packages. Check limits allow hours, cycles, calendar months and days, or a combination. Calendar months use the last valid day in the target month.

The default program uses 500 hours for A, 1,500 hours or 6 months for B, 6,000 hours or 24 months for C and 24,000 hours or 72 months for D/HMV. A, B, C and D/HMV use 4, 18, 96 and 360 hours of simulated downtime respectively. Line has an optional daily interval and starts disabled. Unscheduled work is available on demand. The default C package explicitly includes A. Default cycle limits are unset. Hours, cycles and calendar thresholds can independently make a check due. The downtime multiplier changes planned downtime without scaling utilization or due dates.

The initial KCVG, LIMC and VHHH facilities retain the three existing check locations. KMIA and PANC add simulated line coverage. All five are simulated PAC Technical Services facilities. Bays and turnaround are simulation assumptions. No commercial contractor, commercial capacity commitment or manufacturer-approved maintenance program is implied by the default data. When adding a real provider, verify each station's aircraft and check capability with its operator and document those sources in the facility notes. Record simulated capacity, prices and terms explicitly. Use a separate facility for each provider at an airport. Set an hourly cost of zero to leave the estimate blank. AOG capability records are planning information. The legacy AOG contractor fallback follows its existing service.

Facility size defaults use a 100,000-lb PAC payload threshold for legacy fleet profiles. Explicit type and family matching applies in addition to this simulated size grouping. Programme staff can refine coverage by listing supported types. Review short-runway or remote stations before approving configuration.

## Authority and evidence

The CEO and Site Administrator administer activation. Built-in Fleet Manager receives inspection, programs, providers and facilities, planning, work orders and approval. Schedulers and Dispatchers can receive the inspection grant. Counter adjustment is a separately assignable capability and requires a reason. Adjustments change the relevant check baseline without changing lifetime utilization, closing a work order, clearing a defect or recording a fabricated completion.

The server rechecks the active website session and action-specific grant inside each transaction. Writes require the website confirmation header and same-origin context. The ledger records actors, timestamp, asset ID and registration at the time of each event, configuration changes, work-order transitions, completed scope and adjustment reasons. Each completed order has a stable identifier for future accounting integration.

## Migration, activation and recovery

1. Take the normal PAC database backup. Deploy with expanded enforcement disabled and verify legacy operation.
2. Open **Staff → Feature Management → Expanded aircraft maintenance**. Review each projected restriction, any booked or committed aircraft and the facility coverage. Use synthetic aircraft for staging. Compare cumulative and A/C counters against the pre-migration backup.
3. Review Staff Roles and configure the fleet's maintenance programs and network. Preview again after changes. Give a reason and confirm activation. A changed preview must be reviewed again.
4. If rollback is required, use **Restore legacy enforcement** with a reason. The control switches in the database transaction and requires no service restart. Existing inducted visits remain held through approval. Planning records, cumulative utilization, audit and completed work survive rollback. A/C compatibility counters reflect work already credited to them. Review work affected by the legacy A/C limits before rolling back.
5. If recovery also requires a database restore, preserve the current database and export it before restoring an older backup. An older backup predates any subsequent work and audit records. Reconcile such records separately before reactivation.

The migration adds tables, indexes and a legacy ferry marker. It does not reset fleet counters or change legacy heavy timers. Known A/C progress is read from legacy counters. B/D, cycles-since-check and calendar age start from a simulated baseline at migration or first asset registration. Existing hours and cycles stay in the airframe totals. An absence of a historical event is shown as an initialization basis. Existing timed heavy checks and their authorized empty ferries complete under legacy rules. Moving a check between programs retains its stable code and existing baselines.

ACARS accrues measured airborne minutes. Otto and system ferries accrue their modeled flight minutes. Staff-approved manual movements with block time only estimate airborne minutes by subtracting 25 taxi minutes. Each settled leg counts one cycle. Forecasts use up to 30 days of post-migration movements and estimate a utilization-based due date only after three observations. A calendar-only forecast can still be shown on sparse data. Dispatch uses estimated block time as a conservative planning allowance and budgets an eligible maintenance leg. Forecasts do not extrapolate commercial fleet substitutions.

## MX-03 integration points

Use the asset ID and work-order ID as positioning references. The facility comparison exposes check capability, direct-flight estimates, remaining allowance, expected downtime and the next window. Reuse the existing ferry and operating policy checks when extending this to multi-leg positioning. Require an explicit release authorization for any new exception to maintenance limits. Keep reservation, commitment and return-to-service checks in the existing transactional paths.
