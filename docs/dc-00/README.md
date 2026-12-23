# DC-00 — Executive assessment

**Conditional GO for Phase 1, the inventory and reservation integrity work.** Start with an authorized snapshot and reproduce the lifecycle defects in staging. Keep the current scheduled load path in service until persistent freight can replace it under the acceptance gates in [Issue #154](https://github.com/joemcf09/pac-acars/issues/154).

The December 23, 2026 Cargo Inventory observation reported **395 waiting rows** and **4,741,314 lb across the 300 displayed rows**. The source defines the displayed 305 "over 72 h" as a mix of expired customer promises and a 72-hour fallback for rows without one. It counts 529 `BOOKED` rows regardless of whether they have a current bid or an aircraft in flight. The table cannot yield the total outstanding weight, the number of valid reservations, or historical inventory growth. [Inventory and flow baseline](inventory-and-flow.md)

The current system has two independent sources of general commercial freight. Opening a load sheet can top up warehouse orders on the chosen lane. The load sheet also generates its own commercial freight from the route offer. The latter becomes persistent only at booking, and some of it is predictably routed through the arrival airport to a randomly chosen onward sector. A successful first flight can therefore add waiting freight at a second station even when nobody ordered freight for that market. [Architecture and lifecycle](architecture.md)

| Finding | Evidence and consequence | Priority and confidence | Next phase |
| --- | --- | --- | --- |
| Aging inventory has several possible causes | `cargo_orders.withdraw_stale` only applies to unreserved native orders at their origin and depends on stocking execution. Intermediate freight, recovery rows and several other states can remain outside the mechanism by design. Aged amounts by cause require a snapshot. | High. Source behavior confirmed, production incidence unknown. | 1, capture provenance and classify aged freight. Phase 3 defines disposition per custody class. |
| Booking removal can leave own cargo `BOOKED` | `app.remove_booking` calls `cargo_network.release_booking`, which only releases rows with an explicit reservation key. Newly generated own loads use their booking key and a null reservation key. An aborted flight leaves its booking in place by design. | High. Confirmed source path. Incidence in the reported 529 unknown. | 1, reconcile all booking exits and preserve active-flight protection. |
| The backlog is partly transport mismatch risk | All nine cited examples have direct catalogue entries. The two oldest are within 200 lb of the configured 737-800BCF payload maximum, and both exceed the listed 737-300F and 737-200F caps. A listed route supplies no evidence of actual frequency, tail availability or ULD fit. | High for further measurement. Catalogue comparison confirmed. Actual cause unmeasured. | 1, compare accepted movements and available capacity. Phase 3 adds staff opportunity views. |
| Recovery rows are separate AWBs and newly generated paperwork | `create_volume_recovery` links original flight and AWBs but rebuilds remaining cargo from weight. Pieces, customer obligations and historical recognition cannot be reconciled through a conserved fragment ID. | High. Confirmed representation gap. Duplicate cash or physical stock remains unmeasured. | 1, model conserved cargo and reconcile settlement. |
| Airport freight statistics do not explain PAC's current footprint | 529 of 539 reciprocal route pairs have identical nominal weights. Existing optional directionality affects scheduled and selected live offers. Persistent replenishment uses original route templates and local stock rules. | Medium-high. Catalogue and source confirmed. Runtime mix and effect require measurement. | 2, replay and shadow a directional, capacity-scaled persistent demand model. |

No approved production database, sanitized backup, capture timestamp or independent SOC operating export was supplied. The assessment uses upstream `ec5a1dc52ac730262ac2c46a5cee49d6b6bdc738`, historical UI observations supplied with the brief, public benchmarks, and synthetic verification. Backlog is consistent with a combination of genuine waiting freight, planned service that may lack lift, design exemptions, and record integrity gaps. The share of each cause, net over-generation and financial impact remain open.

## Review package

1. [Architecture and lifecycle](architecture.md)
2. [Inventory and flow baseline, with snapshot runbook](inventory-and-flow.md)
3. [Defects and risk register](risk-register.md)
4. [Dynamic Cargo requirements](requirements.md)
5. [Implementation roadmap and acceptance gates](roadmap.md)
6. [Legacy inventory transition plan](transition.md)
7. [DC-00A Airport demand and trade lane realism study](airport-demand.md)
8. [Standalone read-only utility](../../tools/cargo_health.py) and [synthetic verification](../../tests/test_cargo_health.py)

Owner acceptance for DC-00 is review of the finding classifications and scope of Phase 1. A successful backup reconciliation and a separately approved staging plan are implementation prerequisites. This package assesses a virtual airline and supplies offline evidence.
