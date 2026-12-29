# Proposed private PAC Roadmap update

The authenticated Projects integration returned `Resource not accessible by integration (user.projectV2)` for the [private PAC Roadmap](https://github.com/users/thunder175/projects/2). The following is ready to paste into the project when access is available.

- **FIN-03 implementation** — [Draft PR #241](https://github.com/joemcf09/pac-acars/pull/241) against upstream main. Fleet-wide reference rates for 13 types, existing ownership selection, revisioned Staff previews and overrides, separate operating and allocated flight results, and frozen terms for prospective releases.
- **FIN-03 independent review follow-up** — Audited tail classification, fleet coverage before activation, consistent Otto release and itinerary economics, and disclosures for mixed expense reporting. Review the combined replay and integration evidence before changing the draft status.
- **Dependencies** — DC-03B (#237) owns cargo integrity and commercial reconciliation. DC-04 (#238) owns commodity classification, directional tariffs and demand. After they merge, rebase FIN-03, repeat the relevant combined-base replay cases and rerun hosted checks.
- **Staging acceptance** — Owner review of representative ownership and ledger evidence remains pending. First verify acquisition/lease and maintenance accounting and a human, Otto and positioning settlement under the released configuration. A production snapshot was unavailable.
- **Production** — Await a separate owner decision. The reference starts inactive. Record the configured revision, flight effective date and authorized rollback target.
- **DC-05** — Keep separate. Review sustained outstation-direction utilization, feasible readiness, physical capacity, commercial yield and service cadence before designing any demand floor.

## Finance reporting performance and PIREP telemetry

- **FIN-03** — The draft implements the Finance covering index and measures 118 ms warm at 100,000 synthetic PIREPs after separation. Verify the current-quarter report and exact treasury and ledger balances on owner-approved staging. Use server outcomes to distinguish SQLite locks from execution timeouts.
- **FIN-03A** — Validate the lossless recorder format and the bounded migration, interruption, restore and re-inline procedure. Review storage distribution on an authorized isolated backup. Keep any physical compaction as separate, owner-authorized maintenance.
- **Owner gate** — Keep the combined PR in draft. Accept the staging results before approving deployment or historical migration. [Findings](reporting-performance.md) · [Staging and recovery](telemetry-operations.md)
