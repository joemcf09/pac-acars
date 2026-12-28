# NAV-01A · Unscheduled positioning and cargo

Open **Staff → Flight Operations → Otto Cargo Flights → Dispatch Flight**, switch to **Unscheduled Positioning / Cargo**, and select an eligible tail, destination and loading mode. PAC shows available directional, fleet-compatible preferred routings per sector. Review the default or pick another compatible saved route and preview its geometry. If a sector has no preferred routing, choose a supported planning method before review. An explicit preferred selection requires a valid saved route. On a multi-sector itinerary, select and review the method for each sector. A sector using SimBrief still needs its own validated OFP and uses its SOC-allocated number. Any preferred route shared with SimBrief requires an explicit allowed-use selection.

The normal release reviews aircraft limits, fuel, payload, maintenance, technical stops, range, airspace and the aircraft's current availability. Stored route time is informational. Airport order and the technical-stop search remain under the existing PAC ferry planner. A change that makes the selected itinerary infeasible requires replanning or a different route choice. Existing dispatch confirmation, carriage, booking and settlement interfaces apply.

## SOC reservations

The number policy lives in **Staff → Scheduled Operations → Policy**. The reserved PAC block is labeled **Unscheduled Positioning and Ferry**. The first qualifying plan registers PAC5800–5899 if that block is conflict-free. A published schedule, active assignment, booking, ACMI allocation, a protected range or a conflicting block can prevent allocation. PAC9900–9999 is part of dynamic jobs. Programmes use PAC9500–9599. To use a different range, configure one eligible PAC reserved block under the designated label. SOC policy shows capacity, available positions, active reservations and assignments. Existing reservations must be compatible before changing or removing their block.

Each sector gets an independently selected free number. A single SQLite writer transaction maintains uniqueness and an audit trail. An unchanged actor, aircraft and directional sector can recover its reservation on replan, including after page refresh. Uncommitted reservations expire after two hours and are released on discard or if the sector is removed. Commit binds each number to its flight. Completion and cancellation release their reservations and preserve historical identity. SimBrief receives airline ICAO PAC and the allocated numeric flight number. OFP validation compares that identity to the requested sector along with aircraft and direction.

## Owner staging checks

- Plan a direct preferred release. Review geometry, verify the number on the approved release and live flight views, and compare flight history after ordinary settlement.
- Plan a multi-sector itinerary containing both a preferred sector and a SimBrief sector, using an authorized staging SimBrief account. Confirm each sector gets a distinct number and that the OFP number matches its sector.
- Refresh, change departure time and replan. Check stable numbers for unchanged sectors and release on discard. Try concurrent Staff planning and inspect SOC's counts and audit.
- Verify that adjacent ordinary schedule, programme and ACMI allocations retain their numbering rules. Test exhaustion and rollback on a staging copy with a narrow reserved block.
