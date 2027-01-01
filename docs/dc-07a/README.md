# Daily scheduled cargo

PAC uses the published commercial network to set baseline warehouse demand. The daily worker issues actual AWBs into existing custody and settlement. A UTC market day has one stable randomized roll. The worker starts at 45% domestic and 50% international with ±20 percentage points of variation. It takes the confirmed aircraft first, the published feasible type next and a representative feasible type for flexible service. It identifies independent physical departures by published occurrence or committed operation. Aircraft-specific release limits remain authoritative.

Production-style generation is opt-in. **Simplified daily scheduled demand** selects the new worker in place of the original ordinary generator. **Ordinary native freight generation** pauses either ordinary implementation. **Strategic export generation**, **Departure-backed cargo generation**, and **Unused native AWB retention** are independent controls. New installations keep their existing persistent cargo configuration. Existing export settings retain the minimum-target interpretation until Staff choose the additional allowance.

The daily worker gives unvisited and least-recently evaluated markets priority, using the nearest departure within each group. It credits usable final-market inventory and tracks claims and reservations separately. It prepares individual consignments under a read-side time budget, then rechecks the daily allowance and warehouse capacity inside the writer. The pilot's fill action takes eligible stock from the warehouse and preserves the existing selection. Optional departure capture, inherited from DC-06, adds suitable whole AWBs in the existing human or Otto commit transaction when the flight has no reviewed load or OFP to preserve.

The optional strategic allowance subtracts previously admitted supplemental pounds for the UTC day and eligible carried inventory at origin. Existing intermediate warehouse and queue pressure controls still apply. Combined ordinary and strategic use of specific physical departures requires validation before enabling the additional mode.

Expired unused native records can be compacted in a bounded maintenance transaction after seven days. The worker is disabled by default. Only explicitly tagged daily/strategic orders with a proven receipt, ordinary origin withdrawal and no protected references qualify automatically. The dry run includes evidence from older candidates for review. Aggregate figures use complete UTC dates. Logical deletion permits SQLite to reuse sites within the existing file. Routine operations do not run VACUUM.

## Staging and rollback

1. Verify the draft's exact head and all checks, then take a verified backup using ADM-03 before owner-approved staging. Restore an isolated copy and compare inventory, outstanding bookings, active rotations and treasury against the backup.
2. Keep Unified Persistent Cargo enabled. Verify pilot and Otto freight at MPTO, CVG/SFO, Anchorage and an outstation, including a no-history service. Verify identified AWBs and gross payload through SimBrief, ACARS and accepted PIREP settlement. Run two full stocking windows against the target host and check actual writer hold and SQLite busy responses.
3. Stage daily demand while leaving departure capture and retention off. Preserve existing strategic overrides. Confirm Staff can read the daily allowance and available and reserved freight.
4. Roll back at Feature Management by reverting the daily-generation selector to the former ordinary engine, or pause ordinary generation while diagnosing. Existing reservations, revenues and technical cargo remain recorded. Pause optional generation and retention separately. For a package rollback, preserve the database and verified backup. Test its restoration in isolation before considering an owner-approved restore at the target host.
5. After acceptance, observe 14–30 days of ordinary operations. Record pilot feedback, empty flights, final deliveries, warehouse pressure, expiries, treasury, Otto economics and database growth. Leave optional departure supplementation off during the initial period.

For target-host acceptance, review `systemctl status` and the effective unit files for `pac`, `pac-discord` and `pac-missions.timer`. Confirm the installed release, data path and Python environment. Inspect the `pac` and `pac-missions` journals across restart and two stocking windows. Check `/up`, reservation state and worker health before restoring staging traffic after rehearsal. Use the existing ADM-03 capture and restore commands with writers stopped for the backup. Verify the restored database and shared files in a private directory before any separately authorized cutover.

## Validation and supersession

The new branch starts from upstream `a494a22bb4ad70fde1e4d939e24161356eb25b90` with SB-01 and ADM-03. DC-07 legacy disablement remains **NO-GO**. The retirement candidate leaves the earlier organic engine available only as the explicit compatibility path. No research-based organic recalibration is active. The validated departure module comes from the immutable DC-06 head. Final evidence remains in its original branch. [DC-06 final validation](https://github.com/joemcf09/pac-acars/blob/1753d30b71152575cbe519228842c76f21a1ea1c/docs/dc-06/final-validation.md) · [Performance](https://github.com/joemcf09/pac-acars/blob/1753d30b71152575cbe519228842c76f21a1ea1c/docs/dc-06/final-performance.md) · [Machine-readable evidence](https://github.com/joemcf09/pac-acars/tree/1753d30b71152575cbe519228842c76f21a1ea1c/docs/dc-06) · [Hosted checks](https://github.com/joemcf09/pac-acars/actions/runs/52839522118)

[Earlier validation and evidence](validation-results.md) · [Corrective generation validation](generation-correction.md) · [Otto operational acceptance rehearsal](deterministic-admission.md#otto-operational-acceptance-rehearsal) · [Bounded Otto execution and rollback](otto-execution.md). PR #268 remains a draft and supersession requires owner approval after DC-07A passes its gates.

**Isolated browser workflows**

- [Staff Demand Explorer, desktop](screenshots/staff-demand-desktop.png) and [mobile](screenshots/staff-demand-mobile.png)
- [Pilot loadsheet, desktop](screenshots/pilot-loadsheet-desktop.png) and [mobile](screenshots/pilot-loadsheet-mobile.png)

**Proposed PAC Roadmap update** — DC-06 research recalibration superseded. Retain the independent departure-backed module with its validated evidence. Record DC-07 disablement as NO-GO. Mark DC-07A draft, pending current candidate evidence, owner staging and stabilization. Inventory cleanup, production activation and any migration away from the compatibility engine remain gated on owner acceptance.

[Production soft warehouse capacity activation and rollback](production-warehouse.md)
