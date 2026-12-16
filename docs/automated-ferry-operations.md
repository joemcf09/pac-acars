# Automatic ferry operations

PAC Shop aircraft repositioning records an instantaneous company-operated repositioning. Each leg flies with zero payload. The company absorbs the modeled operating cost. The pilot still pays the existing wallet fee and uses a ferry discount pass when eligible. The requester is recorded for traceability. A system flight contributes to aircraft and operating accounts while human activity continues to use PIREPs.

## Using the feature

In **PAC Shop → Aircraft reposition**, choose an available tail. Pilots and scoped Fleet Managers can request delivery to their current station. Full Staff can enter a different destination ICAO, with their current station as the default. The server checks the requester's saved location and full-Staff status before planning, and checks them again in the confirmation transaction. If the requester moves or loses the authority needed to execute an outstanding quote, they need a new quote. An already completed transaction can still return its original receipt to the requester. Staff purchases use the same wallet fee and discount rules as pilot purchases. All aircraft eligibility rules apply. Repositioning leaves the requester at their current station.

Review the route, modeled airborne and block times, estimated fuel and company expense, wallet charge, discount, and predicted arrival status before confirming. Multi-leg quotes list each technical stop, distance, block time and the total number of cycles. Confirmation moves the tail immediately and records the modeled duration separately. A tail due for an A-check on the final arrival is grounded there.

In **Staff → Fleet → Automated Operations**, full Staff can enable the service, adjust the company ferry cost multiplier, and limit each operation to 1–6 legs (default 4). A limit of 1 permits direct ferries only. The shipped settings are enabled and 1.00×. The permitted multiplier range is 0.10–5.00×. Changes apply to new quotes and require no restart. Turning the service off closes paid aircraft relocation while other Shop services and human-flown ferries remain available. Staff can filter completed operations by aircraft, airports, requester, type and date, expand multi-leg records, and view both operation counts and completed leg utilization by reporting window. Airport filters include technical stops.

Aircraft history identifies **AUTO FERRY** records and draws estimated paths with amber dashed lines. History totals describe recorded operations. Lifetime counters also include any utilization carried forward from before detailed records. The last human pilot and latest recorded movement are shown separately. Individual multi-leg details display the parent identifier, leg sequence and leg expense. Full Staff, scoped Fleet Managers and the requesting pilot can see the requester in detail. Full Staff and the requesting pilot see the total purchase fee and discount on the first leg. Later legs indicate that their wallet charge is included in the parent purchase.

## Staff technical stop policy

### Operating rules

The service still tries an eligible direct flight first. The policy only affects intermediate airports in automated Shop moves. Origin and final destination remain subject to the existing aircraft, destination authorization and airspace rules. Human ferries, revenue flights and scheduled route generation have no dependency on this policy.

| Classification | Treatment while enabled |
| --- | --- |
| Preferred | Eligible for a substitution within the corridor and both whole-trip limits. May also win on cost alone. |
| Standard | Ordinary eligible stop. This includes every unlisted airport. |
| Last resort | Only used if the normal search returns no route within the planning limits and Staff allow fallback. |
| Prohibited | Excluded even if this prevents delivery. Confirmation independently rejects a prohibited intermediate airport. |

In **Staff → Fleet → Automated Operations → Technical stop policy**, enter a four-character PAC airport code, choose a classification and click **Add airport**. Search by code or airport name and filter by classification. Edit a row or remove it to return that airport to Standard. **Save stop policy** publishes the whole list and limits immediately. **Restore suggested stops and limits** asks for confirmation, loads the suggested list and enables both switches in the editor. Save to apply it. The service enablement, multiplier and maximum legs have their own Save button.

Only full Staff may edit policy. The server validates the entire submission, including both Boolean switches, finite limits, unique normalized ICAOs, catalogue membership and supported classifications. The settings request uses an array of ICAO and classification pairs to detect duplicate codes. The saved settings use an ICAO map. The general pilot settings response omits that map. Scoped Fleet Managers have the same Shop destination permissions as pilots.

| Setting | Default | Allowed |
| --- | ---: | --- |
| Enable technical stop policy | On | On or off |
| Preferred corridor | 300 NM | 0–1,000 NM |
| Additional distance | 10% | 0–50% |
| Additional company expense | 15% | 0–50% |
| Allow last-resort airports | On | On or off |

**Suggested simulation catalogue.** The 45 preferred and six last-resort entries below were matched against the 6,294 airports in upstream `data/airports.json`. UTTT was absent and omitted without assigning a replacement. No runway, fuel, airframe or airport records were changed. These are PAC simulation preferences. They establish neither real-world handling availability nor permission to operate.

| Region or class | Airports |
| --- | --- |
| North America | PANC PHNL CYVR CYQX CYHZ CYYR KCVG KMEM KSDF KONT |
| North Atlantic and Europe | BIKF EINN LPAZ ELLX EDDP EHAM EBLG EGSS |
| Middle East and Central Asia | OMDW OMDB OTHH OBBI UAAA |
| Asia and Pacific | RJAA RJBB RKSI VHHH RCTP WSSS VTBS WMKK PGUM NFFN YSSY NZAA |
| Africa | GVAC GOOY HKJK HAAB FAOR |
| South America | SBRF SBGR SKBO SPJC SCEL |
| Last resort | PADK PASY PABI PAEI NZWD NZSP |
| Prohibited | None by default |

### Search and purchase

The original preferred-stop baseline was upstream `32971d5`. The five commits after PR #165 changed fleet response serialization, communications, tests and documentation. They left the ferry planner, Shop purchase and system flight accounting intact. The implementation extends those components in three steps.

1. **Screen and rank candidates.** Apply the existing runway, explicit fuel unavailability, airport restrictions and minimum whole-leg range checks. Exclude Prohibited and disallowed Last Resort stops. When more than 120 candidates remain, protect up to 20 Preferred and 10 allowed Last Resort airports in order of least endpoint detour, then fill from the usual geographic ranking, normal airports first. Overlapping choices use one slot. With airspace restrictions, the normal ranking retains a mix of nearby and geographically distinct regions.
2. **Find the reference.** The original cost queue now defers prefixes containing any Last Resort stop until the normal queue is exhausted. Expanding a normal prefix once serves both searches. Within a tier the reference is the lowest modeled company cost found, breaking ties by leg count, block minutes and ICAO sequence. Each label retains its own maintenance projection and visited stations. The search may use extra legs to find an eligible route within the configured maximum.
3. **Consider a preferred replacement.** If the reference already includes a Preferred stop, keep it. Otherwise try replacing one necessary stop at a time from the shortlist. Measure the shortest spherical distance to either adjacent finite great-circle segment of the reference, including endpoints. Projection into the arc plane uses spherical distances and the forward tangent. This handles high latitudes, the Date Line and diverted paths. Degenerate or antipodal segments use endpoint distances. The cross-track comparison allows 0.0001 NM for rounding. Check range, cumulative maintenance and airspace, plus both percentage limits on summed unrounded NM and summed actual leg costs. Among qualifying replacements choose lowest cost, then block time and ICAO sequence. A preference never adds a leg or earns credit for the number of Preferred stops.

All stages share two search slots per process, 120 stops per request, 600 expansions and 600 distinct deferred edge screenings. Each attempted replacement spends one remaining expansion and reuses the edge and screening caches. Exhausting the optional budget retains the best fully checked route. Unsuccessful bounded searches disclose when other routes may exist. Fallback may have no budget left. No global optimum is guaranteed. Changing the shortlist can change the reference itself. The tolerances use the reference from the same search. Disabling policy can produce a different reference. The planner can miss alternatives requiring multiple simultaneous changes or stops outside the shortlist.

Shop labels each active intermediate stop by airport name and classification, explains a preferred selection and warns when the planner used a last-resort stop. The quote revision covers the ordered legs, limits, switches, active classifications and a digest of the entire active catalogue for multi-leg routes. Changing any active entry can affect competing paths. Quotes also bind the reference route and totals when compared. Requote after changes. The signed terms and reference are checked against current settings and the actual legs during confirmation without searching again. Staff policy saves serialize with confirmation through the existing SQLite write lock. Completed receipts are retrieved before revalidation.

The parent quote snapshot retains the policy terms and chosen stop classifications. The existing child rows carry actual modeled costs. A preferred substitution can raise company expense. It never changes the endpoint-based wallet formula, introduces a fee, or posts a second company debit. The aircraft accumulates one cycle per leg and actual modeled airborne hours.

### Fuel prices and technical stops

[Fuel economy](fuel-economy.md) under **Staff → Settings** controls departure rates. **Staff → Fleet → Automated Operations** controls the stop list, tolerances, company cost multiplier and leg cap. Saving either section preserves the other. A fixed fuel price does not change a station's classification or make an unavailable station eligible.

1. An eligible direct flight still wins. Range, runways, maintenance, fuel availability, assignments, authorization and airspace rules continue to apply.
2. For a multi-leg quote, PAC uses one local observation and one UTC fluctuation period. The planner prices each leg at its departure. Its cost-to-go estimate uses the minimum applicable price bound. The reference and preferred alternatives use the same cached prices, without provider requests.
3. Prohibited stops remain unavailable while the policy is enabled. A normal itinerary wins over Last Resort even when the latter would save money. A preferred replacement must fit the same adjacent-arc corridor, distance and company expense limits. The reference already includes the applicable fuel costs.
4. Review the [desktop preferred itinerary](fuel-screenshots/preferred-ferry.png) or [mobile last-resort warning](fuel-screenshots/last-resort-ferry-mobile.png). A scrollable review keeps each leg's fuel rate, expense and stop class together. The wallet charge still depends on the endpoints. Cancel or close to leave the aircraft in place.
5. The token signs the reference and the selected legs' fuel snapshots. A new benchmark, seed or fluctuation period does not reprice a valid quote. Policy, aircraft, maintenance, caution and eligibility checks still run. See [compatibility by issuing release](fuel-economy.md#signed-quotes-across-upgrades) before upgrading.

Staff editor examples are available for [desktop](fuel-screenshots/technical-stops.png) and [mobile](fuel-screenshots/technical-stops-mobile.png).

**Combined verification against #175.** All 180 manual-price cases reproduced upstream routes, references, classifications, expenses and outcomes. Repeating those cases with a synthetic $3 benchmark and both PAC variability switches active changed 98 selected paths. The same 170 cases produced quotes. The remaining ten retained their routing failures. An independent small-network enumeration matched 50 policy and pricing cases covering 2,676 feasible paths and 12 preferred substitutions. Search caps and concurrent admission limits are unchanged. Variable prices can require more search work. These checks do not guarantee optimality beyond the planner's bounded search.

### Upgrade, restore and rollback

Take a normal backup, deploy through the existing website process and refresh outstanding quotes. The technical-stop policy needs no schema change or catalogue import. The combined upgrade initializes an additive SQLite market cache automatically. Manual mode requires no credential, client build or external service. An installation or restored settings file without the key receives the suggested policy through the ordinary settings defaults. A saved policy replaces the whole default object, so removing every entry persists across upgrades. Startup never restores the suggested list over Staff edits. Normal full backups include the settings and logbook. A restore that has no settings file at all leaves the current settings file in place.

For immediate rollback, turn **Enable technical stop policy** off and save. This suspends every classification, **including prohibitions**, and restores PR #165 selection while preserving the Staff list and the separate service and leg controls. Rolling the application back to PR #165 also ignores the new setting and snapshot fields. Refresh pending quotes in either direction. Keep parent records, legs, receipts and financial effects intact. Older completed operations retain their original context without backfilled classifications.

### Operational validation

[All 180 Shop quotes](ferry-policy-matrix.csv) include the ordered route, leg count, great-circle NM, block minutes, company USD, stop classes, reference itinerary, percentage changes, elapsed milliseconds and error text. The offline fixture uses an available test tail, stock PAC type data, four legs and conflict zones off. Run `python tools/ferry_policy_validation.py --matrix` from the repository root. Each row is one observation. Times include local Flask and serialization work and will vary.

| Configuration | Successful / attempted | Including Preferred | Substitutions |
| --- | ---: | ---: | ---: |
| A · Policy off | 34 / 36 | — | 0 |
| B · Suggested list with PADK Standard | 34 / 36 | 14 | 9 |
| C · Suggested list with PANC Preferred and PADK Last Resort | 34 / 36 | 14 | 9 |
| D · Suggested list with PADK Prohibited | 34 / 36 | 14 | 9 |
| E · Suggested list with fallback off | 34 / 36 | 14 | 9 |

Intermediate stops under configuration C follow. These are observations, not fixed expected airport choices. PADK was never needed in these stock cases. Synthetic tests force competition, prohibition, fallback and denial.

| Sector | 737-800BCF | 757-200F | 767-300F | 747-400F |
| --- | --- | --- | --- | --- |
| RJAA–KCVG | UHPP PANC CYWG | UHPP PANC | PANC | PANC |
| VHHH–KCVG | ZYLD UHMK CYZF | ZYLD PANC | UHMM CYYQ | UHMK |
| RKSI–KCVG | ZYJS UHMK CYZF | ZYFY PASC | UHMK KDLH | UHMK |
| VOPB–KIAD | None found | UNOO BIKF | UNOS BGSF | ULLI |
| LIMC–KCVG | EGHQ CYQX | CYQX | CYQX | Direct |
| EGLL–KCVG | EINN CYDF | CYYR | CYYR | Direct |
| YSSY–KLAX | None found | NFFN PHKO | NVVV PHNL | NTAA |
| EGLL–FAOR | DTTJ FZFD | FTTJ | FEFF | HLTD |
| KCVG–KMIA | Direct | Direct | Direct | Direct |

For the 767-300F from Narita to Cincinnati, the active reference used PAFA. Substituting Anchorage added 0.052% distance and 0.046% cost, yielding 5,673.34 NM and $203,664. With policy disabled, the original planner chose PABI. The 737-800BCF returned no four-leg itinerary on VOPB–KIAD or YSSY–KLAX under any configuration.

### Comparative request latency

Run `python tools/ferry_policy_validation.py` in the feature tree. Run the same script by absolute path with an exported upstream tree as the working directory for the comparison. Both use disposable data and a local Flask client. Times are warm median / nearest-rank p95 in milliseconds, excluding browser and network latency. Each sequential workload uses 24 requests after one warm-up, except restricted routing with 12. Concurrency uses 12 batches of six synchronized requests. The baseline applies the same inputs without the new settings.

| Workload | Upstream | Feature |
| --- | ---: | ---: |
| Direct KCVG–KMIA | 6.11 / 6.88 | 7.09 / 8.18 |
| Two legs (1,220 NM cap) | 107.24 / 118.41 | 107.18 / 120.42 |
| Three legs (800 NM) | 56.44 / 65.52 | 56.46 / 68.78 |
| Four legs (600 NM) | 62.51 / 86.06 | 60.86 / 67.56 |
| Two-leg confirmation | 8.97 / 10.92 | 9.43 / 10.89 |
| Preferred KABQ | 104.89 / 118.57 | 108.15 / 131.16 |
| Outside 1 NM corridor | 105.94 / 116.82 | 111.46 / 119.63 |
| Outside 0% cost allowance | 107.44 / 123.43 | 107.09 / 125.11 |
| Last-resort KDEN only | 6.92 / 7.68 | 7.57 / 8.08 |
| Prohibited KDEN only | 6.78 / 8.69 | 6.37 / 7.17 |
| Restricted RJAA–KCVG | 410.07 / 439.0 | 460.93 / 517.43 |
| Search exhaustion (one expansion) | 38.18 / 44.36 | 40.21 / 49.36 |
| Six concurrent, accepted (28 → 31) | 400.16 / 761.87 | 503.75 / 585.44 |
| Six concurrent, busy (44 → 41) | 254.43 / 350.01 | 284.26 / 437.16 |

The synthetic range cases fly KCVG–KSFO with the 737-800BCF. The 1,220 NM workload switched from KCFO to KABQ only when permitted. The last-resort and prohibited cases restrict intermediate candidates to KDEN, which upstream uses in both. The restricted case uses stock performance and PAC's default conflict zones. Exhaustion and concurrency use LIMC–KCVG.

Restricted median increased by 50.86 ms. On that route the planner used PASY after first trying normal routes. Instrumentation counted 27 airspace assessments versus 20 upstream and 232 expense estimates versus 230. The direct median rose by 0.98 ms with additional settings and signed terms but no graph search. Concurrent median increased by 103.59 ms for accepted calls and 29.83 ms for busy responses. Accepted p95 fell and busy p95 increased. The two-slot cap allows new searches to start as earlier requests finish. Scheduling, contention, catalogue processing and different admission counts confound a direct comparison. These local samples cannot isolate their individual contributions or predict live latency.

### Review and reconciliation

A separate verification pass compared the bounded planner with an independent exhaustive enumeration of all two- and three-leg simple routes on 100 seeded small graphs. The reference cost, fallback tier, ties and eligibility matched. This was a differential test and self-review. Separate owner review remains pending.

| Finding or risk | Disposition |
| --- | --- |
| Binary floating-point multiplication could put the exact $115 boundary just above a 15% allowance on $100. | Compute the allowance separately, share it between search and confirmation and test the boundary. |
| A policy save could publish after confirmation checked its assumptions and before it committed. | Publish the atomic settings replacement under the existing settings update's SQLite write lock. Confirmation performs no graph search. |
| A straight origin-to-destination corridor misses diverted opportunities. | Use adjacent finite arcs. Synthetic cases cover polar and Date Line geometry, finite endpoints, diversions, a crowded shortlist, maintenance, fuel, runway, range, screening and search exhaustion. |
| A more expensive preferred itinerary could be misreported or charged twice. | The PR #165 fixture now purchases a costlier preferred route. Aircraft and type profit, Finance and CEO cash and monthly operating expense reconcile to leg costs. One wallet debit, one pass, cycles and cumulative utilization reconcile. No extra parent or ledger debit, human activity, cargo movement or revenue was observed. Concurrent retries and injected leg-two rollback passed. |
| Existing data and access rules | Staff, delegated Fleet Manager and pilot tests cover permissions, stale terms, route tampering, booking races, receipt replay, historical snapshots and backup restore. Chromium covers mobile and desktop editing, restore cancellation and confirmation, direct and remote moves, both routing messages and history. |

An isolated round trip restored an upstream backup with a completed two-leg receipt in the new application, verified the existing leg setting and new defaults, and replayed that receipt. After a second purchase, the upstream application restored the resulting backup and replayed both original receipts. All 154 regression files passed on the upstream baseline.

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

## Earlier direct ferry validation and limits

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

## PR #165 multi-leg baseline and validation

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

### PR #165 deployment and rollback

Take a standard PAC backup before deploying. Database preparation creates the parent table and leg linkage within the normal migration transaction. Historical legs and backups continue through the existing migration and restore path. Quotes already in progress should be refreshed after the upgrade.

Staff can set the limit to one to return to direct-only routing, or use the existing master enablement setting to close the service. An application rollback to PR #153 can read individual system flight records and their expense amounts. Grouped views and multi-leg receipt replay require the multi-leg code. Keep the additive columns and parent records in the database so a later upgrade can read the complete receipts and grouping.
