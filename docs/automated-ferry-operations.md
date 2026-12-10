# Automatic ferry operations

PAC Shop aircraft repositioning records an instantaneous, company-operated, zero-payload ferry. The company absorbs the modeled operating cost. The pilot still pays the existing wallet fee and uses a ferry discount pass when eligible. The requester is recorded for traceability. A system flight contributes to aircraft and operating accounts while human activity continues to use PIREPs.

## Using the feature

In **PAC Shop → Aircraft reposition**, choose an available tail and review the quote. It shows the route, modeled airborne and block times, estimated fuel and company expense, wallet charge, discount, and predicted arrival status. Confirmation moves the tail immediately and records the modeled duration separately. A tail due for an A-check on arrival is grounded there.

In **Staff → Fleet → Automated Operations**, full Staff can enable the service or adjust the company ferry cost multiplier. The shipped settings are enabled and 1.00×. The permitted multiplier range is 0.10–5.00×. Changes apply to new quotes and require no restart. Turning the service off closes paid aircraft relocation while other Shop services and human-flown ferries remain available. Staff can filter completed operations by aircraft, airports, requester, type and date, and view expense and utilization metrics by reporting window.

Aircraft history identifies **AUTO FERRY** records and draws estimated paths with amber dashed lines. History totals describe recorded operations. Lifetime counters also include any utilization carried forward from before detailed records. The last human pilot and latest recorded movement are shown separately. Full Staff, scoped Fleet Managers and the requesting pilot can see the requester in detail. The wallet charge and discount are visible only to full Staff and the requesting pilot.

## SQLite and migration

- `system_flights` stores a completed leg, unique internal ID and flight number, unique request key, requester, airframe identity, historical route and registration, time and fuel estimates, cost and wallet amounts, execution status, and the quote and maintenance snapshot. Indexes support history by airframe and reports by completion date.
- `airframes.asset_id` identifies a fleet asset through renaming and retirement. Existing rows receive an ID once. New airframes get a fresh ID and a reused registration does not inherit system history. `pireps.asset_id` optionally links new human filings to their booked tail. Existing PIREPs retain the previous registration-based association for legacy airframes.
- `maint.system_flight_id` links system-origin A-checks to their flight. The reporting pilot and PIREP ID are empty for these write-ups.
- The read-only `flight_operations` view unifies reporting fields with source provenance. Aircraft history and financial reports opt into the view. Career, awards, pilot pay and activity, cargo and reporting to outside networks stay on their existing human data sources.

Migrations are additive and transactional. PAC validates and upgrades restored logbooks before replacing the current database. Schedule a full restore in a maintenance window so in-flight activity and changes to other backed-up files do not overlap the restore. Scheduled backup and full restore already include the logbook and Staff settings. Restoring an older logbook runs schema preparation at the restored path. No historical ferries are inferred. Archived system flights remain accessible through Staff records after the airframe leaves the roster.

## Consistency and financial treatment

Normal bookings, fleet training, and Shop relocation claim the airframe inside their SQLite write transaction. Booking also persists the offer and cargo reservations in that transaction. Cancellation reopens a qualifying offer and releases the hold together. Stale updates cannot recreate a canceled booking after a tail has been released.

The signed Shop quote binds the requester, tail and offer assumptions. It expires after ten minutes. Confirmation checks the current tail, wallet, pass, maintenance and assignment state, fleet assumptions, and relevant Staff settings before applying effects. The same successful request returns its recorded receipt. A failed confirmation rolls back every effect. Confirmation rechecks airspace, and swapping in a restored logbook expires outstanding quotes while preserving completed receipts present in that backup. The same call to the airframe movement service accrues human and system airborne time while PIREP-specific processing stays separate.

The estimate uses PAC's existing 5% routing allowance, 45-minute block allowance, fuel model and cost lines. Airborne time advances check counters and block time drives time-based operating expenses. Navigation fees use great-circle distance. The fare charged in the wallet is outside company revenue. The completed flight is the sole source of the modeled cost in airframe profit, fleet type profit, monthly operating expenses, finance cash and CEO cash. The company ledger has no duplicate ferry debit. Later rate changes leave stored figures intact. Operational history shows pending and rejected human reports with their review state. Only accepted human financial records and completed system flights contribute to recognized profit.

## Validation and limits

Regression coverage includes existing behavior, simultaneous tail claims, injected rollback, expired and duplicate confirmations, A-check and heavy-check status logic, stable IDs, accounting reconciliation, historical terms, Staff authorization and isolation of pilot activity. The Chromium flow covers Shop confirmation and the Staff list, filters, settings, metrics, and mobile detail.

A local Flask test-client benchmark used 500 seeded accepted PIREPs on one tail and 25 requests per endpoint, against upstream `6af5185`. The first request was measured separately. These timings include application work and local serialization, with browser rendering and network transit excluded.

| Endpoint | First request, upstream → feature | Warm median, upstream → feature | Warm p95, upstream → feature |
| --- | ---: | ---: | ---: |
| Shop quote | 2.74 → 3.48 ms | 2.45 → 2.70 ms | 2.83 → 3.19 ms |
| Airframe history | 62.72 → 8.05 ms | 13.53 → 8.42 ms | 26.45 → 11.04 ms |
| Company finance | 54.25 → 38.00 ms | 54.20 → 13.03 ms | 59.02 → 18.26 ms |
| ACARS hello | 13.57 → 11.87 ms | 10.73 → 12.18 ms | 13.33 → 14.31 ms |

The quote includes eligibility and an operating estimate, which increased response size from 135 to about 1,100 bytes in the sample. History now returns a page of 30 records. Finance projects cost lines without sending complete PIREP details through Python. The new Staff list and metrics endpoints had warm medians of 2.07 and 2.70 ms with no completed ferries. These local timings do not establish deployment latency or performance at production roster size.

Initial eligibility covers one leg, known usable runway and fleet data, and available unreserved tails. Active fixed-airframe assignments and wet leases are excluded. PAC's conservative heavy-check dispatch reserve can deny a Shop ferry before it reaches the heavy threshold. The same arrival service still handles C-check threshold transitions for an otherwise eligible movement. Ferry paths, fuel and elapsed flight minutes are estimates. Timed execution, historical reconstruction, autonomous repositioning, automated deliveries, multi-leg positioning and synthetic telemetry are outside this release.
