# SOC-ROT-01A / UX-03 · Owner verification

This work builds on merged PR #247 and includes the upstream Otto loadsheet from PR #250. While the legacy scheduled catalogue is authoritative, Staff can authorize a single operational duty from a published pilot rotation with reviewed stop and aircraft terms. Tours continue through the pilot programme workflows. When SOC is authoritative, the Otto dispatch workspace offers published SOC rotations and retains the history and recovery controls for committed legacy duties.

## Pacific gateway acceptance

The isolated regression uses the packaged Pacific gateway programme, stable ID **R1**, and its reserved **PAC9001–PAC9004** series. The synthetic Boeing 777F flies all four sectors.

| Sector | Route | Arrival stop | Ground minimum before departure |
| --- | --- | --- | --- |
| PAC9001 | VHHH → PANC | Technical | — |
| PAC9002 | PANC → KCVG | Commercial | 90 min |
| PAC9003 | KCVG → PANC | Technical | 120 min |
| PAC9004 | PANC → VHHH | Commercial | 75 min |

The test loads synthetic Hong Kong–Cincinnati freight and Cincinnati–Hong Kong backhaul. Each PANC arrival retains the AWB aboard the same tail and recognizes zero commercial revenue for that technical stop. PANC-final and PANC-local stock remain available to independent services. The two commercial arrivals post the exact freight cents once, and the Otto flight totals use the established whole-dollar rounding. The run creates four physical flights with operating costs and leaves PIREP, pilot wallet, and reserved programme-sector counts unchanged.

The test verifies the delegated Otto Dispatcher and Staff Observer permissions, aircraft availability, maintenance and ACMI gates, the first-sector SimBrief workflow, after-arrival ground timers, one-tail custody, and idempotent authorization. While the outbound AWB is aboard at PANC, the fixture switches to SOC, retires the programme, introduces an operational hold, and restarts the worker. The existing authorization completes under its frozen terms. A new legacy authorization is blocked while SOC is authoritative, and retirement still blocks new releases after the mode rolls back to legacy.

The conversion fixture publishes five Basic services and one Advanced service. The first PAC9001 airport pair has two Basic candidates and one Advanced candidate. Staff resolve the ambiguity and reuse four service IDs. The resulting draft retains the four stops, ground minima, eligible type, and R1 revision. Repeating conversion returns the same draft. The tests leave pilot programme flight numbers, published service count and history intact. A mixed preview anchors the first sector to the Advanced departure and puts the final Basic sector on the following UTC service day. Normal SOC timing validation still applies.

[Programme workspace](programme-workspace.png) · [Legacy Otto duty preview](legacy-otto-duty.png) · [SOC service mappings](legacy-soc-conversion.png)

## Owner staging

1. Start from a database backup in isolated staging. In **Staff → Flight Operations → Tours & Rotations → Legacy Rotations**, inspect Pacific gateway. Compare its revision, ordered sectors, permitted aircraft and reserved numbers with the pilot view.
2. Review each PANC arrival as a technical stop, KCVG as commercial, and the ground minutes in the table. Check the published fleet against local runway, fuel, maintenance and ACMI restrictions. Programme-only sectors require explicit commercial review. Protected scheduled sectors remain subject to their published restrictions.
3. With the existing Otto and Unified Persistent Cargo prerequisites satisfied on staging, open **Otto Cargo Flights → Rotations**. Select Pacific gateway and an eligible available tail. Check all four physical sectors, planning methods, stop types and limits before authorizing the synthetic duty.
4. At PANC compare the frozen AWB and aircraft against the departure manifest. Check the next release timer. After both final arrivals compare freight custody and the two commercial settlements against physical flight history and pilot progress.
5. In **Scheduled Operations Center → Rotations → Prepare from legacy programme**, select an operating date and review each candidate. Where a service is missing, open the normal schedule draft editor and allocate a number through SOC. Return after the service is published and complete the mapping. The resulting rotation opens as a draft and uses the normal publication workflow.
6. Exercise the SOC cutover and return to legacy on staging. Existing duties use the same worker and retain their history. For a rollback to a binary from before this increment, finish or interrupt legacy Otto duties first so the older worker has no legacy continuation to process.

## Data and retirement

A single operating-review record is stored per programme, tied to the published revision. Review actions use the programme audit. The execution record stores the frozen source and duty terms in the shared instance plan. The SQLite upgrade preserves the existing instance columns and IDs, the SOC definition foreign key for SOC instances, and every child execution and dispatch reference. Legacy instances use the programme source in their plans. Existing SOC inserts use the same column layout. Both migrations and rollback use PAC's normal serialized database startup and backup path.

Reviewed programmes and conversion candidates create no scheduled routes or forecast capacity. Only actual completed commercial spans enter commercial history. Later SOC dependency retirement can remove the legacy adapter and review action after the last live duty is reconciled. Retain the original programme catalogue, historical execution snapshots, achievement artwork and old mission-number references.

## PAC Roadmap

**SOC-ROT-01A / UX-03 · Legacy Rotation Compatibility and Programme Management Modernization.** Draft for owner staging. Shared Otto worker verified on R1 across a technical stop, restart, and cutover. Programme administration now separates Tours and Legacy Rotations. A validated mapping prepares an SOC draft from existing published services. Retain legacy authorization only while legacy mode is authoritative. The connected GitHub account received a 403 from the private project. [PAC Roadmap](https://github.com/users/thunder175/projects/2)
