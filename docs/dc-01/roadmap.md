# Dynamic Cargo acceptance gates after DC-01

[Issue #154](https://github.com/joemcf09/pac-acars/issues/154) calls for persistent cargo to supply scheduled loads. DC-01 hardens the current operation while both producers continue. [Assessment PR #207](https://github.com/joemcf09/pac-acars/pull/207) documents the source and market baseline.

| Phase | Current gate |
| --- | --- |
| DC-01 inventory and integrity | Verify owner-based release, active-flight protection, original promises, forward-only intermediate eligibility, replay and physical unit recovery on representative data. Use the reconciliation report and inspect historical unknowns with the operator before authorizing any repairs or production disposition. |
| DC-02 airport demand and trade lane reference model | Agree on source coverage and rights, directional airport/commodity priors, transfer-throughput treatment, handling and sparse-airport defaults. Version the reference independently of production generation. Use outcome and inventory metrics from DC-01 to record a capacity baseline. Run offline validation for market share, seasonality, directional imbalances and limited service. |
| Later unified allocation | Shadow booking-independent tenders and reconcile physical, scheduled, ACMI/partner and financial claims. Demonstrate empty, partial and full flights, no duplicate tender or reservation, protected manifest compatibility, and safe switchback before disabling the legacy schedule load path. |

Open issues include reconstruction of physical quantity behind old synthetic recovery, incomplete or ambiguous historic reservations, operator-authorized historical disposition, and cross-system Bridge reconciliation. Financial attribution and automated cargo missions need independent design and approval. DC-02 can start reference research after owner review of the implementation and a plan for an authorized backup measurement. Production demand changes need the later allocation and transition gates.
