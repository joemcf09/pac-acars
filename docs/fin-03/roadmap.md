# Proposed private PAC Roadmap update

The authenticated Projects integration returned `Resource not accessible by integration (user.projectV2)` for the [private PAC Roadmap](https://github.com/users/thunder175/projects/2). The following is ready to paste into the project when access is available.

- **FIN-03 implementation** — [Draft PR #241](https://github.com/joemcf09/pac-acars/pull/241) against upstream main. Fleet-wide reference rates for 13 types, existing ownership selection, revisioned Staff previews and overrides, separate operating and allocated flight results, and frozen terms for prospective releases.
- **FIN-03 independent review follow-up** — Audited tail classification, fleet coverage before activation, consistent Otto release and itinerary economics, and disclosures for mixed expense reporting. Review the combined replay and integration evidence before changing the draft status.
- **Dependencies** — DC-03B (#237) owns cargo integrity and commercial reconciliation. DC-04 (#238) owns commodity classification, directional tariffs and demand. After they merge, rebase FIN-03, repeat the relevant combined-base replay cases and rerun hosted checks.
- **Staging acceptance** — Owner review of representative ownership and ledger evidence remains pending. First verify acquisition/lease and maintenance accounting and a human, Otto and positioning settlement under the released configuration. A production snapshot was unavailable.
- **Production** — Await a separate owner decision. The reference starts inactive. Record the configured revision, flight effective date and authorized rollback target.
- **DC-05** — Keep separate. Review sustained outstation-direction utilization, feasible readiness, physical capacity, commercial yield and service cadence before designing any demand floor.
