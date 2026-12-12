# Automatic ferry operations

PAC Shop aircraft repositioning records an instantaneous company-operated repositioning. Each leg flies with zero payload. The company absorbs the modeled operating cost. The pilot still pays the existing wallet fee and uses a ferry discount pass when eligible. The requester is recorded for traceability. A system flight contributes to aircraft and operating accounts while human activity continues to use PIREPs.

## Using the feature

In **PAC Shop → Aircraft reposition**, choose an available tail and destination. The picker defaults to the pilot's current airport. Review the quote before confirming. It shows the route, modeled airborne and block times, estimated fuel and company expense, wallet charge, discount, and predicted arrival status. Confirmation moves the tail immediately and records the modeled duration separately. For a multi-leg quote, the pilot can review each technical stop, distance and block time, and the total number of cycles. A tail due for an A-check at final arrival is grounded there.

In **Staff → Fleet → Automated Operations**, full Staff can enable the service, adjust the company ferry cost multiplier, and limit each operation to 1–6 legs (default 4). A limit of 1 permits direct ferries only. The shipped settings are enabled and 1.00×. The permitted multiplier range is 0.10–5.00×. Changes apply to new quotes and require no restart. Turning the service off closes paid aircraft relocation while other Shop services and human-flown ferries remain available. Staff can filter completed operations by aircraft, airports, requester, type and date, expand multi-leg records, and view both operation counts and completed leg utilization by reporting window. Airport filters include technical stops.

Aircraft history identifies **AUTO FERRY** records and draws estimated paths with amber dashed lines. History totals describe recorded operations. Lifetime counters also include any utilization carried forward from before detailed records. The last human pilot and latest recorded movement are shown separately. Full Staff, scoped Fleet Managers and the requesting pilot can see the requester in detail. The wallet charge and discount are visible only to full Staff and the requesting pilot.

## SQLite and migration

- `system_flight_operations` stores the signed terms snapshot, one purchase's wallet amounts, and the immutable receipt. The parent is informational for company expenses.
- `system_flights` stores a completed leg, unique internal ID and flight number, unique request key, requester, airframe identity, historical route and registration, time and fuel estimates, cost and wallet amounts, execution status, and the quote and maintenance snapshot. New rows link to a parent operation and have a sequence number. Wallet and discount amounts appear only on the first leg. Legacy rows retain their existing receipts and count as individual operations. Indexes support history by airframe and reports by completion date.
- `airframes.asset_id` identifies a fleet asset through renaming and retirement. Existing rows receive an ID once. New airframes get a fresh ID and a reused registration does not inherit system history. `pireps.asset_id` optionally links new human filings to their booked tail. Existing PIREPs retain the previous registration-based association for legacy airframes.
- `maint.system_flight_id` links system-origin A-checks to their flight. The reporting pilot and PIREP ID are empty for these write-ups.
- The read-only `flight_operations` view unifies reporting fields with source provenance. Aircraft history and financial reports opt into the view. Career, awards, pilot pay and activity, cargo and reporting to outside networks stay on their existing human data sources.

Migrations are additive and transactional. PAC validates and upgrades restored logbooks before replacing the current database. Schedule a full restore in a maintenance window so in-flight activity and changes to other backed-up files do not overlap the restore. Scheduled backup and full restore already include the logbook and Staff settings. Restoring an older logbook runs schema preparation at the restored path. No historical ferries are inferred. Archived system flights remain accessible through Staff records after the airframe leaves the roster.

## Consistency and financial treatment

Normal bookings, fleet training, and Shop relocation claim the airframe inside their SQLite write transaction. Booking also persists the offer and cargo reservations in that transaction. Cancellation reopens a qualifying offer and releases the hold together. Stale updates cannot recreate a canceled booking after a tail has been released.

The signed Shop quote binds the requester, tail, ordered itinerary, prices, cost assumptions and projected arrival. Company expense is the sum of the legs. The single wallet fee uses the great-circle distance between the requested endpoints, with at most one discount pass. It expires after ten minutes. Planning occurs outside the write lock. In one write transaction, confirmation validates the signed route leg by leg and checks the current tail, wallet, pass, maintenance and assignment state, fleet assumptions, and relevant Staff settings before applying effects. The same successful request returns its recorded receipt. A failed confirmation rolls back every effect. Confirmation rechecks airspace, and swapping in a restored logbook expires outstanding quotes while preserving completed receipts present in that backup. The same call to the airframe movement service accrues human and system airborne time while PIREP-specific processing stays separate.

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

Eligibility requires known usable runway and fleet data and an available, unreserved tail. Active fixed-airframe assignments and wet leases are excluded. PAC's conservative heavy-check dispatch reserve can deny a Shop ferry before it reaches the heavy threshold. The same arrival service still handles C-check threshold transitions for an otherwise eligible movement. Ferry paths, fuel and elapsed flight minutes are estimates. Timed execution, historical reconstruction, autonomous repositioning, automated deliveries and synthetic telemetry are outside this release.

## Multi-leg baseline and validation

This enhancement builds on upstream `547d364`, which includes the PR #153 asset and finance architecture, PR #162's verified response cache scope, and PR #163's heritage aircraft support. The baseline ferry, backup and review regression files and the existing Chromium Shop workflow passed before implementation.

The planner prefers an eligible direct flight. On a routing failure it searches a geographical corridor, ranks candidate itineraries by the existing modeled company cost, and projects utilization at each arrival. It checks each authorized stop's runway, refueling data when supplied, conflict zones, range and heavy-check reserve. An aircraft that becomes ineligible at a technical stop cannot continue. Ties use fewer legs, lower block time, and ICAO order. The search considers at most 120 intermediate airports and 600 route states, with at most two searches in flight per application process. It can miss a valid routing outside those bounds. Refueling is assumed unless the airport data explicitly says otherwise.

Each confirmation uses the existing SQLite write transaction. The parent, all legs, movement and maintenance effects, one wallet debit, one discount use and the receipt commit together. A repeated request reads the original receipt. Revalidation follows the signed itinerary and performs no graph search inside the write lock. A change in signed assumptions requires a fresh quote.

### Local request latency

Each workload used 24 requests on one CPU in an isolated Flask test client. Multi-leg cases used KCVG → KSFO and synthetic range caps for a 737-800BCF. Staff history used 24 completed operations on the feature checkout and an empty history at baseline. These are local timings with a warm reference catalogue.

| Workload | Median | p95 |
| --- | ---: | ---: |
| Direct quote, upstream | 4.30 ms | 5.40 ms |
| Direct quote, multi-leg branch | 2.97 ms | 3.45 ms |
| Two-leg quote | 106.76 ms | 127.07 ms |
| Three-leg quote | 221.52 ms | 242.52 ms |
| Four-leg quote | 432.22 ms | 446.84 ms |
| Unreachable quote, lower-bound rejection | 2.90 ms | 3.38 ms |
| Two-leg confirmation | 6.99 ms | 8.05 ms |
| Grouped Staff history | 3.07 ms | 3.79 ms |

### Deployment and rollback

Take a standard PAC backup before deploying. Database preparation creates the parent table and leg linkage within the normal migration transaction. Historical legs and backups continue through the existing migration and restore path. Quotes already in progress should be refreshed after the upgrade.

Staff can set the limit to one to return to direct-only routing, or use the existing master enablement setting to close the service. An application rollback to PR #153 can read individual system flight records and their expense amounts. Grouped views and multi-leg receipt replay require the multi-leg code. Keep the additive columns and parent records in the database so a later upgrade can read the complete receipts and grouping.
