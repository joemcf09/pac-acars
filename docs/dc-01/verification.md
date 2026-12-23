# DC-01 verification and remaining acceptance

## Baseline and focused verification

Upstream baseline `ec5a1dc52ac730262ac2c46a5cee49d6b6bdc738`. The source probe reproduced the own-AWB cancellation gap, pickup-only overdue policy and two different ownership keys. Eight upstream cargo, ACARS checkpoint, ACMI and SOC regression files passed before changes.

| Area | Synthetic coverage |
| --- | --- |
| Booking and transaction integrity | `test_cargo_integrity`, `test_cargo_folder`, `test_booking_concurrency`, `test_ferry_premerge_review` and `test_load_plan_view` cover exact ownership, unrelated reservations, conflicting manifests, an injected rollback, active session cancellation and replacement guards, a competing claim at transaction commit and PIREP filing protection. |
| Active and dated flight lifecycle | `test_acars_checkpoints` verifies protection of recoverable manifests, restart, explicit abort and clean release, and the isolation of another pilot's checkpoint. `test_soc_departure_policy` exercises window extension, dated expiry, transfer release, repeat processing and a pending manual PIREP. `test_manual_complete` and `test_pirep_retry` cover successful completion and replay. |
| Overdue, split and partner custody | `test_cargo_integrity`, `test_cargo_orders`, `test_rolled_freight`, `test_interline_network`, `test_offload`, `test_volume_recovery` and `test_volume_driven_cargo` cover original deadline, one-day grace, historical protection, accepted movement and a new claim, no repeat settlement, exact physical recovery and the existing synthetic cap path. |
| Reconciliation and upgrade | `test_cargo_integrity` prepares a synthetic legacy schema without the new indexes, checks that previously stored cargo and the active bid survive unchanged, verifies Inventory totals beyond 300 records, runs the CLI over a SQLite backup and compares the byte digest before/after. |
| Authorization and client surface | Existing API authorization and public AWB shape remain in place. A synthetic pilot cannot change the onward setting and the operator report is staff-scoped. JS syntax and the existing ACARS, Staff, SOC and ACMI browser suites are included in regression validation. |

The draft PR records consolidated backend, browser and hosted status. The feature uses isolated logbooks and mocked external services. Neither a production snapshot nor live simulator telemetry was available. Operator acceptance requires the [staging, backup and rollback checks](operations.md).

## Query plans and cost

With 20,000 synthetic shipment rows, 20,000 events, and 2,000 waiting AWBs, eight warmed SQLite queries gave a median of about 0.02 ms for exact booking-owner lookup, 7.25 ms for the legacy grouped waiting query and 26.10 ms for the expanded waiting clocks. The latter materializes clocks on SQLite versions that support the hint. Results are for the SQL statements in the local environment, separate from HTTP, stock generation or other server activity.

The owner query uses the reservation owner/status index and a partial exact originating-booking index. The waiting rollup starts from the status index, uses the shipment/time movement index for each evidence lookup, and groups only eligible waiting rows. The complete query still needs a temporary grouping/sort. Reconciliation and full backup analysis run offline. The new disposition path uses the existing stock interval, a per-tick bound for interim cargo and existing SQLite writer transactions. ACARS polling does not run reconciliation or inventory queries.
