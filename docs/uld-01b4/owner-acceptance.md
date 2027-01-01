# Owner operational acceptance

Complete the decision gates in the [draft review](README.md) before approving production deployment. Use the normal release workflow and a scrubbed, authorized staging snapshot where available. Use synthetic orders with clearly labeled purpose when the matching records are absent. Release only the individual controlled test flights required to verify custody or accounting.

## Verify the reported routes

| Route | Check |
| --- | --- |
| LIMC–KJFK | Compare a known new ordinary luxury carton and small-piece machinery group with declared valuable and dimensioned heavy freight. Inspect independent restrictions, whole pieces, tare, deck positions and spare compatible weight and cube. |
| PHNL–KLAX | Inspect produce instructions and evidence gaps. Verify that a match to a generic product name leaves refrigeration details for review. Inspect excluded freight separately from the route-compatible inventory. |
| VHHH–PANC and ZSPD–PANC | Repeat the ULD-01B.2 verification on declared, ambiguous and documented battery-free electronics after its integration. Inspect DG and NOTOC separately from commercial value. |
| RJAA–PANC | Verify ordinary automotive and precision parts, protected packages, e-commerce and genuinely declared DG against the ULD-01B.1 cases. |
| PANC–KORD | Verify native onward-partner cargo and actual external custody after ULD-01B.3 integration. The intact ULD and individual released AWBs should reconcile through the handoff. |

For eligible existing inventory, apply the verified eligibility rules supported by retained records after the corresponding dependency is integrated. The new stock classification applies to newly generated AWBs. Review historical VAL, HEA, temperature, refrigerant codes, custody and packaging against original documents before proposing any correction. Preserve in-transit, reserved and released freight. Review Cargo Integrity at each station without running remediation. Continue the scheduled stocking cadence and compare active station inventories after the next normal stocking window.

## Verify Staff and dispatch

- Open Otto Active Operations, scheduled operations, Cargo Demand Management, fleet, finance, personnel and administration. Expand multiple Staff groups with an empty or short table and verify that the heading stays in place. Check both designs on desktop, tablet and mobile with a scoped role.
- Search PHNL on Dispatch Flight. Verify descending route-compatible pounds, deterministic zero-weight results at the end, eligible ready equipment and the current snapshot time. Sort, change pages, open the intended flight and return. Refresh after an authorized inventory or fleet test change. Check that the published scheduled types are distinct from the available eligible substitutions.
- Use Human and Otto at the same route and aircraft limits. Check the sticky summary and the three cargo views, manual selection, automatic allocation, exclusion details, OFP handling, all blocking warnings and final release confirmation. Record packing and reservation parity, accepted AWBs, cargo quantities, tare and equipment identity.
- For the controlled handoff tests, match manifest, warehouse and bridge records by AWB and ULD. Reconcile individual release and settlement entries and have Treasury verify a zero-dollar difference. Check ACARS and background stocking through the approved workload before declaring operational readiness.

## Deployment and rollback

Use the existing deployment procedure after approved exact-head checks and owner sign-off. Verify the staged package, required service health and background workers with the preceding compatible release available for rollback. Retain the pre-deployment backup and record the version that passed acceptance. [PAC deploy runbook](../../deploy/DEPLOY.md)

If a verified deployment needs rollback, use the approved versioned rollback workflow in the same runbook. Check service health, worker activity, stored AWBs, reservation and custody assignments after restoring the previous release. The work changes no database schema or historical declarations. Orders received under either revision remain in the database and need their original evidence for any subsequent classification review.
