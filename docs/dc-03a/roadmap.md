# Proposed private PAC Roadmap update

Target the existing DC-03A item in the [private PAC Roadmap](https://github.com/users/thunder175/projects/2). The Projects credential is unavailable in this Cloud task. Publish the following after the draft PR link and exact-head check evidence are available.

- **Implementation** — Implemented in the linked DC-03A draft PR based on upstream main after INT-02. Warehouse and Otto reporting now read retained custody and settlement evidence. Cargo Operations, Staff warehouse stock and Otto workspaces have been updated.
- **Verification** — Record the exact draft head and hosted check results. Link the warehouse reproduction, 10,001-record Otto ledger test, isolated settlement regressions and responsive Chromium evidence. The six reported historical Otto settlements await matching sanitized source records.
- **Merge readiness** — Draft, pending the documented verification and owner staging acceptance. Mark as ready for review only once exact-head hosted checks pass and outstanding release gates are cleared.
- **Staging acceptance** — Pending Joe's acceptance against an authorized staging snapshot.
- **Production** — Awaiting owner decision and any later activation. No production inventory, wallet, settlement or feature switches changed during implementation.
- **Dependencies** — INT-02 queue merged upstream by its owner. PR #177 stays deferred and is outside DC-03A.

## Consolidated addendum and worker health

- **Implementation** — The same DC-03A draft now includes prospective airport capacity and connecting-pressure controls, verified Otto through-cargo reporting, and autonomous stocking health.
- **Verification** — Link the exact-head checks, comparative demand data and the unattended worker acceptance evidence. Keep historical flight analysis open where source records are unavailable.
- **Staging acceptance** — Evaluate the proposed simulated PANC, PHNL and VHHH values in isolation. Verify occupancy, capacity-reduction confirmations, through-cargo custody and stocking status after a service restart. Keep production defaults inherited until the owner approves changes.
