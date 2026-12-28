# SOC and Otto operational rotations

PR #247 combines SOC-ROT-01 and OTTO-ROT-01 and incorporates upstream `eb0315bccc9018388d90bd609827137d21bffd66`. The original SOC checkpoint `ae64880be85dd23f9a7431b9ddbc16ab6096bf2b` was verified against upstream `808cdca11ab8ad8a40eaa637f9b2d4d56c365e61`. The owner controls rollout and individual operational releases. [PR #247](https://github.com/joemcf09/pac-acars/pull/247) · [Original SOC verification and staging](../soc-rot-01/README.md) · [Verification after PAC-OPT-01](reconciled-verification.md).

## Staff workflow

1. In the SOC workspace, create a rotation from published services. Set the ordered sectors, eligible aircraft, minimum ground stops and stop types. Validate the rotation and publish it. A Basic rotation offers an on-demand occurrence on its operating date. Advanced sectors have an operating window. Mixed rotations inherit the applicable timing constraints.
2. In **Otto Operations → Preferred Routings**, enter the directional airport pair, authorized enroute fixes and their provenance. Preview the geometry and current PAC conflict-zone assessment. Save a compatible default for automatic selection or choose an alternative when preparing a release. Archive a historical entry to remove it from future selection.
3. In **Otto Operations → Dispatch Flight**, select automatic selection, PAC Estimated Planning, a preferred routing or a validated SimBrief OFP. The automatic option allows the PAC Estimated fallback when selected. Review the plan and the cargo before dispatch. SimBrief documents continue through the existing explicit per-flight import and validation.
4. In **Otto Operations → Rotations**, select a published occurrence and a company tail at the departure airport. Review the first sector, optionally validate its SimBrief OFP, then authorize that specific duty. Each continuation uses the same tail and its actual state, checks current SOC and operating restrictions, and calculates its own release. A ground stop begins after the actual recorded arrival, including an expedited arrival. The holding period is at least the published minimum.
5. Inspect a hold and its cause before resuming. The resume action requires an audit reason and acknowledges a reported caution if present. Interrupting an unstarted or ground-held rotation stops further automated sectors and places its protected AWBs in recoverable station custody for review. Reconcile an airborne or settling sector through the existing Otto recovery controls.
6. Review Flight History for the recorded movement and financial settlement. The rotation screen shows committed sector, earliest onward departure, achievable and loaded payload, hold cube, and the sum of completed-sector revenue and expenses. The flat live map and globe use the stored route geometry and cumulative distance.

| Staff workflow | Evidence |
| --- | --- |
| Operational SOC publishing | [SOC configuration and validation](../soc-rot-01/README.md) |
| Dispatch planning | [First rotation sector](screenshots/rotation-dispatch.png) · [Individual flight options](screenshots/individual-planning-options.png) |
| Preferred Routings | [Library](screenshots/preferred-routings.png) · [Map preview](screenshots/preferred-route-map.png) |
| Rotation progress | [Concurrent airborne rotations](screenshots/rotation-airborne.png) · [Airborne waypoints](screenshots/airborne-waypoints.png) · [Technical ground stop](screenshots/rotation-ground-stop.png) · [Mobile](screenshots/rotation-ground-stop-mobile.png) |
| Financial results | [Completed rotation](screenshots/rotation-settlement.png) |

[DC-04H controlled and sustained replay evidence](corridor-replay.md).

### Data rights and estimated planning

The public provider terms describe licensed API access and data availability. PAC's permission to extract a shared, permanent enroute library from SimBrief or retained historical OFPs could not be verified. The library therefore accepts Staff-authored or independently licensed enroute coordinates and requires the Staff member to attest to reusable rights and supply provenance. It stores no reusable SID, STAR, runway, weather, wind, fuel, payload, weight or departure information from a provider OFP. Reference timings are informational. [Navigraph developer terms](https://developers.navigraph.com/docs/developer-terms-of-service), [Navigraph licensing model](https://developers.navigraph.com/docs/general/navigraph-model), [SimBrief developer documentation](https://developers.navigraph.com/docs/simbrief/introduction).

PAC Estimated Planning uses the existing airport and airspace policy, samples great-circle segments across the date line, and considers bounded lateral alternatives when the direct track crosses a restriction. The limit is the smaller of 35% or 900 NM of added distance. It uses the selected path for flight time, fuel, aircraft limits and map position. Generated points use `PACnn` labels. The planner can hold a flight when its bounded search finds no feasible route. The existing simplified geometry and a finite detour search leave gaps in coverage. This is simulated planning for PAC.

## Freight matching and accounting

An initial technical segment chooses freight against the verified next **commercial** stop. A directly served final airport can supersede a suggested warehouse transit itinerary. Applicable customer, contract, security and Interline restrictions still apply. Freight for later destinations is offered when the scheduled network can carry it onward through that commercial unloading point under the existing cargo rules.

At a technical stop, the entire through manifest stays under the assigned tail's rotation reservation. The next sector validates available lift for that manifest before taking ownership. The release neither substitutes station freight nor hands the AWBs back to the warehouse for selection. At a commercial stop, eligible local and connecting AWBs enter the ordinary packing and reservation flow. The existing loading and financial services retain gross weight, pieces, chargeable weight, final destination and frozen tariff. The commercial recognition tests exercise an actual PANC stop and confirm final delivery, one paid AWB effect and zero unpaid commercial balance for the native through fixture.

## Owner staging

- Take an application and database backup. Apply migrations in isolated staging with existing commercial switches. Confirm historical PIREPs, tariff terms, aircraft assignments and advisory rotations load.
- Confirm Otto permissions in Feature Management. New rotations require an explicit authorized instance dispatch and Unified Persistent Cargo. Leave daily automation outside the application. For DC-04H use the Schedule-independent cargo demand switch only after comparing the target scenario in staging.
- Review actual tail availability, maintenance status, restricted airports, PANC handling, published connections, weight and cube, and approved route data. The catalogue and synthetic roster cannot establish production availability or commercial readiness.
- Stage concurrent departures, full cycles, Technical PANC custody, commercial pooling, grounded-tail interruption, restart recovery and settlements before considering production activation. Keep the 747 commitment conditional on the recorded economics and real fleet availability.
- For rollback, disable new authorizations, settle airborne sectors, interrupt recoverable ground commitments, and verify no held Otto rotation cargo remains. Keep the migrated tables and frozen financial records on a simple application rollback. Restore a pre-change database only if the owner intends to roll back the whole data window and has reconciled transactions made after the backup.

The private PAC Roadmap inventory returned `Resource not accessible by integration` using the configured connection. The proposed owner update keeps SOC-ROT-01 and OTTO-ROT-01 coupled in #247. Record the SOC checkpoint, cross-mode release and custody evidence, DC-04H matching and settlement defects, the reproducible replay and scenario outcomes, and staging acceptance as an owner gate.

The migration probe started from the verified SOC build, ran the new startup migration twice, then reopened the same database with the previous application. Timetable, rotation, booking, flight, AWB, frozen-term, recognition and company ledger rows matched across all three phases. SQLite integrity and foreign-key checks passed on the drained synthetic database.


PAC-OPT-01's Otto worker retains its own interval, bounded polling and commit and recovery metrics. It processes both due flights and due ground-stop continuations. DC-04G/H retains its capacity-based queue pressure, dynamic strategic tender bounds and access-only demand. A real rotation commitment can raise the queue's achievable lift up to its through-sector payload limit. The calculation uses one allocation per tail and uses the greater of current committed lift and the existing queue reference. Standalone timed departures covered by a rotation are removed from the standalone evidence, and completed activity is measured separately. Automatic loading applies the scheduled cargo progress check at the downstream commercial stop. PAC retains the existing once-only settlement service.

## Legacy rotation compatibility

While legacy scheduling is authoritative, Otto shows reviewed published legacy rotation duties in **Otto Cargo Flights → Rotations**. Staff review the entire duty and authorize the first sector for an eligible tail. The worker revalidates the tail, fuel, airspace and freight at each actual departure, applies the ground minimum after recorded arrival, and carries through cargo under the same custody protections as an SOC rotation. Standard planning and the first-sector SimBrief option apply. A retired programme closes to new legacy authorizations. A committed duty retains its frozen source and can continue through cutover. [Legacy operating guide and evidence](../soc-rot-01a/verification.md)
