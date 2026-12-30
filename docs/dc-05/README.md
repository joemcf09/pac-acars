# DC-05 Discretionary Cargo Routing and Recovery

DC-05 adds an explicit release decision for moving warehouse freight to a commercial unloading point where the current commercial routing policy would exclude it. The independently controlled human, Staff Otto and recovery recommendation workflows use the existing booking, shared loadsheet, release and settlement services. Automatic allocation includes commercially eligible road feeders under the shared cargo routing and priority rules.

## Routing eligibility

| Classification | Routing evidence | Automatic allocation | Manual selection |
| --- | --- | --- | --- |
| Direct | Commercial unloading airport is the AWB destination | Eligible subject to ordinary load and priority checks | Ordinary |
| Scheduled onward | Published PAC onward route for the applicable customer | Eligible when established progress rules pass | Ordinary |
| Inferred onward | Existing commercial routing or recorded export path | Eligible when established progress rules pass | Ordinary |
| Ground | Authorized road itinerary or a qualifying mainland feeder | Eligible subject to deadline, distance, progress and physical loading | Ordinary |
| Partner | Eligible Interline gateway for freight PAC may hand off | Eligible when established progress rules pass | Ordinary |
| Discretionary transfer | Missing onward service or the proposed unloading point differs from the shipment's commercial routing | Excluded | Explicit selection and acknowledgement, with Staff dispatch permission for Otto |
| Discretionary detour | Proposed connection exceeds the existing detour or progress rule | Excluded | Explicit selection and acknowledgement, with Staff dispatch permission for Otto |
| Prohibited | Cargo, custody, aircraft, contract, or operational rule blocks the movement | Excluded | Excluded |

The release binds the reviewed pilot load to the selected AWBs, aircraft, mission, unloading points and cargo revisions. The existing Staff Otto review hash binds the equipment, sectors, cargo and reviewed release. Confirmation rereads current stock and uses the same transactional reservation as ordinary freight. Technical stops retain freight under the operating rotation or continuing Otto flight. An interrupted discretionary Otto itinerary retains through freight at its actual stop and can be resumed by authorized Staff after the existing checks pass.

The operator may still use the pre-existing legacy Otto consolidation scope for legacy AWBs when DC-05 and its Staff control are both off. Unified warehouse AWBs and selections made under DC-05 use the new controls. Existing released flights continue under their committed cargo records.

## Custody and accounting

The same shipment row and AWB own the original piece count, net freight, commercial terms and customer deadline. Accepted arrivals update canonical custody. Scheduled, charter and Otto planning use the shared packer, including position restrictions and any applicable ULD tare in loaded payload. Freight held onboard stays out of available inventory and uses existing physical occupancy handling. A discretionary commercial arrival records normal warehouse custody without assuming an unverified truck or partner handoff.

DC-FIN-01 remains the authority for commercial progress and final delivery. A discretionary leg cannot fall back to a new flight-contract sale for the AWB. Operating costs continue to follow actual flights. The existing hourly pay in `va.flight_pay` means extra accepted flights can earn additional pay even with no added final deliveries. This is a compensation incentive to review if staging shows repeated avoidable transfers. DC-05 does not change rates, profit sharing, or awards.

## Migration inventory

- `cargo_discretionary_movements` stores the AWB, booking and flight identifiers, actor and channel, initial station, commercial unloading point, destination, policy and acknowledgement evidence, original deadline, outcome, and linked canonical arrival.
- `idx_discretionary_open`, `idx_discretionary_completed`, and `idx_discretionary_arrival` support release, recovery and inspection queries. `idx_cargo_recovery_arrival` supports recent results derived from canonical arrival evidence.
- Existing AWBs have no discretionary history unless they make a new reviewed movement. The migration is additive and safe to rerun. Cargo Integrity diagnostic projections include sanitized audit evidence.
- `cargo_movements` continues to record physical moves. Recovery classifications are derived and do not change shipment status or settlement history. Recovery flight reports use accepted human and completed Otto records and count each flight's cost once per reporting period.

## Pilot guide

1. Open the flight's **Load sheet**. Use **Show freight without confirmed onward routing** to review advisory cargo.
2. Select whole AWBs within the cargo and aircraft limits. Acknowledge the reviewed load after changing freight, routing, unloading points or aircraft. Generate a matching SimBrief plan when using an OFP.
3. In **Cargo Operations → Freight Opportunities**, use **Recovery opportunities**, **Urgent recovery**, or **Overdue freight**. Use the sector link to find a service, or open a warehouse recovery charter when an eligible aircraft and route are available. Confirm the actual load in flight planning. Opening the page or a planning draft does not reserve freight.

## Staff guide

- **Feature Management → Cargo & Commercial** controls Discretionary Cargo Routing, human discretionary freight, Staff-directed Otto discretionary freight, and recovery recommendations. The first three are opt-in and depend on Unified Persistent Cargo. Recovery reporting remains available after disablement.
- **Cargo Demand Management → Discretionary Transfer and Recovery** has the warehouse metrics, filters, shipment inspection links, and verified human and Otto contribution figures. Scheduling administrators can update threshold values with a reason.
- **Otto → Dispatch Priorities** first reviews ordinary scheduled loads. The recovery shortlist can propose a direct or multi-sector unscheduled flight using actual available tails, shared packing, current routing and operating estimates. Open the existing release planner and check the latest constraints before confirming. The recommendation itself does not issue a flight number, reserve a tail, reserve an AWB or post a charge.
- In Staff release planning, switch the cargo view to show advisory freight. Select the actual AWBs, acknowledge the proposed movement, review the release, and confirm through the normal workflow.

## Staging and disablement

1. Restore a production-compatible backup into isolated staging and retain a copy of the pre-upgrade database and settings. Run startup twice and verify both migrations and staging site health.
2. Keep discretionary release controls off while comparing baseline schedules, manifests, finances, Cargo Integrity and warehouse occupancy. Enable recommendations separately after reviewing capacity and scope.
3. Exercise the KCVG–KCLE load, protected stock, competing reservations, technical stops, pending/rejected reports, varied schedule modes, and treasury postings. Verify browser and both platform package checks before considering a merge.
4. For a controlled trial, enable human selection at low volume and review the recovery workspace daily. Staff discretionary releases can remain disabled. If warehouse dwell, late freight, or avoidable flying increases, disable the master feature immediately.
5. Disabling is the operational rollback. Preserve the database, active manifests and audit rows. Before any binary rollback, settle or reconcile active DC-05 itineraries in staging because an older binary does not interpret their audit evidence. Take a new backup before reverting software.

## Scope and evidence

The observed and published network remains the routing authority. A published lane is routing evidence rather than a guarantee of an available departure or a fit. Partner and trucking recovery use existing published or recorded arrangements. Recommendations are bounded and can omit a workable option outside the search window, tail shortlist, or available routing data. Confirm route, custody and aircraft constraints at release.

The draft reconciles UX-04 as merged on upstream `9444cda`. It keeps the shared routing exclusion panel, paginated reason display, station inventory selector and Otto aircraft-origin workflow. DC-05 adds the actionable selection, acknowledgement, recovery views and recommendation handoff within those existing interfaces.

See [verification](verification.md) for measured evidence and readiness.

See the [automatic road feeder addendum](road-feeder.md) for distance configuration, release and settlement behavior, matched replays, and its staging and rollout settings.
