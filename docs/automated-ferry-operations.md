# Automatic ferry operations

PAC Shop aircraft repositioning records an instantaneous company-operated repositioning. Each leg flies with zero payload. The company absorbs the modeled operating cost. The pilot still pays the existing wallet fee and uses a ferry discount pass when eligible. The requester is recorded for traceability. A system flight contributes to aircraft and operating accounts while human activity continues to use PIREPs.

## Using the feature

In **PAC Shop → Aircraft reposition**, choose an available tail. Pilots and scoped Fleet Managers can request delivery to their current station. Full Staff can enter a different destination ICAO, with their current station as the default. The server checks the requester's saved location and full-Staff status before planning, and checks them again in the confirmation transaction. If the requester moves or loses the authority needed to execute an outstanding quote, they need a new quote. An already completed transaction can still return its original receipt to the requester. Staff purchases use the same wallet fee and discount rules as pilot purchases. All aircraft eligibility rules apply. Repositioning leaves the requester at their current station.

Review the route, modeled airborne and block times, estimated fuel and company expense, wallet charge, discount, and predicted arrival status before confirming. Multi-leg quotes list each technical stop, distance, block time and the total number of cycles. Confirmation moves the tail immediately and records the modeled duration separately. A tail due for an A-check on the final arrival is grounded there.

In **Staff → Fleet → Automated Operations**, full Staff can enable the service, adjust the company ferry cost multiplier, and limit each operation to 1–6 legs (default 4). A limit of 1 permits direct ferries only. The shipped settings are enabled and 1.00×. The permitted multiplier range is 0.10–5.00×. Changes apply to new quotes and require no restart. Turning the service off closes paid aircraft relocation while other Shop services and human-flown ferries remain available. Staff can filter completed operations by aircraft, airports, requester, type and date, expand multi-leg records, and view both operation counts and completed leg utilization by reporting window. Airport filters include technical stops.

Aircraft history identifies **AUTO FERRY** records and draws estimated paths with amber dashed lines. History totals describe recorded operations. Lifetime counters also include any utilization carried forward from before detailed records. The last human pilot and latest recorded movement are shown separately. Individual multi-leg details display the parent identifier, leg sequence and leg expense. Full Staff, scoped Fleet Managers and the requesting pilot can see the requester in detail. Full Staff and the requesting pilot see the total purchase fee and discount on the first leg. Later legs indicate that their wallet charge is included in the parent purchase.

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

The planner prefers an eligible direct flight. On a routing failure it searches a geographical corridor and drops candidate stops that cannot fit within the leg count even at full range. It ranks paths by modeled company cost with a lower bound that includes the minimum number of fixed leg charges. Ties use fewer legs, lower block time, and ICAO order. When conflict zones are enabled, some candidate slots are reserved for geographically distinct stops and airspace checks are deferred until a path reaches the front of the cost queue. Confirmation always checks the actual signed legs. The planner checks runway, refueling data when supplied, conflict zones, range and maintenance at each stop. An aircraft that becomes ineligible at a technical stop cannot continue.

Limits are 120 intermediate airports, 600 expanded route states, 600 distinct airspace checks and two concurrent searches per application process. An unsuccessful search that reaches a bound tells the requester that other routes may exist. Refueling is assumed unless the airport data explicitly says otherwise. Runway and fuel data do not establish real-world permission, weather, pavement suitability, or technical handling.

Each confirmation uses the existing SQLite write transaction. The parent, all legs, movement and maintenance effects, one wallet debit, one discount use and the receipt commit together. A repeated request reads the original receipt. Revalidation follows the signed itinerary and performs no graph search inside the write lock. A change in signed assumptions requires a fresh quote.

### Operational route validation

The matrix used the stock PAC airport catalogue and aircraft performance, a freshly available airframe, four allowed legs, and the same runway, fuel and maintenance eligibility rules as Shop. Each successful result was checked for endpoint and leg continuity, no repeat airports, permitted runway/range and fuel data, airspace, cumulative maintenance, and the sum of leg costs. Technical stops are shown below.

**Stock settings (conflict zones disabled), 38 of 40 eligible results**

| Sector | 737-800BCF | 757-200F | 767-300F | 747-400F |
| --- | --- | --- | --- | --- |
| LIMC → KCVG | EGHQ → CYQX | CYDF | CYCH | Direct |
| EGLL → KCVG | EINN → CYDF | CYQB | KBUF | Direct |
| RJAA → KCVG | UHPP → PABI → CYWG | UHPP → PABI | PABI | PAEI |
| VHHH → KCVG | ZYLD → UHMK → CYZF | ZYLD → PASC | UEST → CYYQ | UHMK |
| PANC → VHHH | UHMD → UHHH | UHKG | XHIL | XHIL |
| YSSY → KLAX | Unreachable | NFFN → PHKO | NVVV → PHKO | NTAA |
| EGLL → FAOR | DTTJ → FZFD | FTTJ | FEFF | HLTD |
| SCEL → YSSY | Unreachable | SCCI → NZWD | SCCI → NZWD | NZSP |
| KCVG → KSFO | Direct | Direct | Direct | Direct |
| KCVG → KMIA | Direct | Direct | Direct | Direct |

**Conflict zones enabled with default restrictions, 36 of 40 eligible results**

| Sector | 737-800BCF | 757-200F | 767-300F | 747-400F |
| --- | --- | --- | --- | --- |
| LIMC → KCVG | EGHQ → CYQX | CYDF | CYCH | Direct |
| EGLL → KCVG | BGGH | CYQB | KBUF | Direct |
| RJAA → KCVG | PASY → PAYA → KBRD | PASN → KGFK | PANC | PANC |
| VHHH → KCVG | RJCJ → PADK → CRHA | ZSYW → PASY → CYXJ | Search limit | Search limit |
| PANC → VHHH | PASY → RJCM → ZSZS | PASY → ZSNB | PASY → ZSSM | RJTT |
| YSSY → KLAX | Unreachable | NFFN → PHKO | NVVV → PHKO | NTAA |
| EGLL → FAOR | DAUA → FZFD | DNGO | FKKR | FKKR |
| SCEL → YSSY | Unreachable | SCCI → NZWD | SCCI → NZWD | NZSP |
| KCVG → KSFO | Direct | Direct | Direct | Direct |
| KCVG → KMIA | Direct | Direct | Direct | Direct |

The stock 737-800BCF can fly Cincinnati–San Francisco directly. Synthetic reduced-range fixtures still exercise multi-leg behavior there. A broader offline search found no four-leg Sydney–Los Angeles or Santiago–Sydney routing for that type under stock settings. The original shortlist missed Hong Kong–Cincinnati for the 737-800BCF when restrictions were enabled. Pruning stops by minimum leg count recovers that trip through Japan, Alaska and Canada without raising the stop or state limit. The restricted 767-300F and 747-400F Hong Kong–Cincinnati searches still reach a bound. An independent leg check confirmed that Hong Kong–Narita–Anchorage–Cincinnati meets PAC's modeled requirements for both types. The bounded planner therefore cannot establish that those routes are infeasible.

### Request latency

Isolated Flask test client on one CPU. The comparable workloads used 24 requests and synthetic range caps for two-, three- and four-leg Cincinnati–San Francisco quotes. Grouped history used 24 operations. The original and final runs used the same workload but separate runs, with some host scheduling noise.

| Workload | Reviewed median / p95 | Final median / p95 |
| --- | ---: | ---: |
| Direct quote | 2.97 / 3.45 ms | 3.16 / 10.84 ms |
| Two-leg quote | 106.76 / 127.07 ms | 31.10 / 54.69 ms |
| Three-leg quote | 221.52 / 242.52 ms | 17.24 / 32.04 ms |
| Four-leg quote | 432.22 / 446.84 ms | 18.74 / 20.72 ms |
| Unreachable quote | 2.90 / 3.38 ms | 2.79 / 4.57 ms |
| Multi-leg confirmation | 6.99 / 8.05 ms | 6.78 / 9.99 ms |
| Staff history | 3.07 / 3.79 ms | 3.70 / 4.88 ms |

Direct quote median rose by 0.19 ms. The p95 grew by 7.39 ms in the matched workload. Direct quotes stay on the fast path and incur a persisted permission check. Confirmation also checks current permissions and location, and still performs zero graph searches in its write transaction.

| Additional workload | Requests | Median / p95 |
| --- | ---: | ---: |
| B738F LIMC–KCVG | 12 | 48.58 / 71.34 ms |
| B752F YSSY–KLAX | 12 | 22.38 / 44.27 ms |
| B738F RJAA–KCVG with restrictions | 12 | 138.22 / 167.92 ms |
| B738F SCEL–YSSY unreachable with exploration | 12 | 10.85 / 13.50 ms |
| B738F SCEL–YSSY initial range bound | 24 | 3.27 / 4.53 ms |
| B738F LIMC–KCVG exhaustion at reduced expansion cap (25) | 12 | 42.40 / 63.68 ms |
| Unauthorized arbitrary destination | 24 | 2.39 / 3.73 ms |
| Six concurrent B738F LIMC–KCVG quote requests (ok) | 6 | 113.82 / 140.09 ms |
| Six concurrent B738F LIMC–KCVG quote requests (busy) | 12 | 12.79 / 29.61 ms |

The concurrent fixture synchronized six requests against the same application process. Two entered the planner and four received a retry message in each round. The unauthorized fixture replaced the planner with a failing stub and every request returned HTTP 403. The most expensive production-limit sample in the single-pass restricted matrix was a 757-200F Hong Kong–Cincinnati quote at 2.88 s. Hard cases can still be slower with restrictions enabled. These tests do not measure live PAC request latency.

### Final review dispositions

| Severity | Finding | Disposition and verification |
| --- | --- | --- |
| High | Shop allowed pilots to relocate aircraft to arbitrary airports | Fixed. Authenticated pilot, scoped Fleet Manager and full-Staff sessions verify quote and confirm permissions. Tests cover stale location, Staff revocation, signed requester identity, no planning on a denial, and replay after relocation. |
| Medium | Candidate ranking could discard important intercontinental stops | Fixed for the reproduced 737-800BCF crossing. The real-airport matrix, fallback diagnoses, airspace checks and bounded-search timings above document residual coverage. |
| Medium | Multi-leg reconciliation previously stopped at database rows | Fixed. The tests check identical summed expense deltas through aircraft history, fleet profitability, Finance cash, CEO cash and monthly P&L. They cover two and three legs, a UTC month-boundary quote/confirmation, one wallet debit and pass use, immutable historic costs, concurrent replay, and second-leg rollback. Human statistics, cargo and company-ledger posting remain isolated. |
| Low | A zero in later leg details looked like a separate free purchase | Fixed. Browser coverage checks the purchase-level fee label and later-leg explanation, together with the parent ID, sequence and mobile layout. |
| Low | Rollback to the earlier application cannot replay a complete multi-leg receipt | Documented below. Restoring an upstream backup through Staff preserved its original receipt, asset identity, cost, and history. |

### Deployment and rollback

Take a standard PAC backup before deploying. Database preparation creates the parent table and leg linkage within the normal migration transaction. Historical legs and backups continue through the existing migration and restore path. Quotes already in progress should be refreshed after the upgrade.

Staff can set the limit to one to return to direct-only routing, or use the existing master enablement setting to close the service. An application rollback to PR #153 can read individual system flight records and their expense amounts. Grouped views and multi-leg receipt replay require the multi-leg code. Keep the additive columns and parent records in the database so a later upgrade can read the complete receipts and grouping.
