# Cargo inventory and flow baseline

## Historical interface reconciliation

The operator's December 23, 2026 observation is one view of the operation. Snapshot capture time, browser activity cursor, complete rows, deployment revision and settings were unavailable. The table below independently traces the upstream definitions. The source baseline cannot independently reproduce the historical values.

| Observation | Value | Upstream definition and interpretation |
| --- | ---: | --- |
| Waiting | 395 | Count of rows in `AT_STATION` or `HELD_AT_STATION`, with no reservation filter. Claims do not remove rows from this counter. |
| “Over 72 h” | 305 (77.2%) | `COALESCE(JSON deadline, updated_at + 72 h) < now` for waiting rows. A 36-hour deadline can count earlier, and a future long promise can defer it. Dwell requires a separate measure. |
| Booked flights | 529 | `BOOKED` rows. Includes own loads and transfers. A bid, manifest, PIREP or live join is absent from the counter. |
| Delivered in 7 days | 133 | Current `DELIVERED` or `DELIVERED_LATE` rows whose `updated_at` falls since the cutoff. Review reapplication may shift this timestamp. Count of rows, including recovery AWBs. |
| Customer orders | 11 | `ORDER_RECEIVED` events since activity cutoff. Includes route top-ups and seasonal stock. Does not count booking-origin cargo. |
| PAC arrivals | 56 | `FLIGHT_ARRIVAL` events in the same activity window. Includes intermediate, final, diversion, failed or later overturned arrivals. |
| Competing-carrier moves | 11 | `ORDER_WITHDRAWN` events. Bridge release and split revocation have different paths. |
| First 300 waiting weight | 4,741,314 lb | Rows sorted by `updated_at DESC, awb`, after filters. With a comparable unfiltered view, coverage was 75.9% of 395 rows, and 95 weights were omitted. |
| First 300 split loads | 65 / 950,536 lb | `recovery_for` displays the split marker. 21.7% of displayed waiting rows, 20.0% of displayed weight. No estimate for the omitted rows. |
| Oldest reported | 45 days | Historical observation. Shipment rows normally display due date or last row update. Per-lane tiles sometimes display oldest update age. The timestamp behind the reported age is unverified. |

The overview may stock and release cargo before counting. The browser passes a stored activity cursor and the server clamps a valid cursor to the previous week, otherwise uses 24 hours. The list is a separate request. Per-lane group tiles use `MIN(updated_at)` and the earliest non-null deadline independently, which can disagree with row-level overdue counts. `/api/cargo/stations` excludes only withdrawn records and is unsuitable as a waiting total. [Overview and list](../../app.py) · [Inventory rendering](../../static/app/05-logbook.js)

### Clocks and accounting units

- **Customer order age** starts at `ORDER_RECEIVED` when present. **First availability** is a separate event for orders, inbound and recovery creation. A first own booking is only the earliest stored evidence. Legacy gaps require an unknown bucket.
- **Warehouse dwell** starts at the latest verified custody arrival at that station, or first availability there for an unmoved row. A review reversal can return the freight. A booking, release, registration refresh or unrelated update can change `updated_at` without movement. The utility reports row age and a movement-derived dwell proxy separately.
- **Last movement** needs a station-changing event. Road-final movement is inferred in the same arrival. **Reservation age** uses the last booking event if present. Reusing a deterministic event key can suppress a second event for the same booking, which can make this clock understate the most recent change.
- **Deadline** is the persisted delivery promise where valid. Keep overdue time separate from dwell or event-window age. Negative or missing durations are unknown in the age profiles. Rollover eligibility applies a further 24-hour pickup grace and class/status/station rules.
- **Shipment row, AWB, physical piece, ULD, root obligation and movement** are different units. In this schema one row has one unique AWB, including separately registered recovery AWBs. A movement is a leg/status observation. Sum live row mass once. Do not add historical manifest weights, booked rows a second time, or source-parent face values. Report known outstanding statuses, then surface unclassified mass separately. This is row-level inventory and cannot prove physical conservation through legacy reconstruction.

## Network screening

Upstream contains 1,078 directed routes over 336 origin stations. All nine historical aging examples have exact direct catalogue matches. The stated “next sector” is interpreted here as the station-to-final pair shown in Inventory, which may also have other eligible paths. The screening below uses individual recorded weight, listed types, gross payload caps, runway minimum and 105% advertised range checks. It does not check for an available tail, suitable ULDs, load plan, balance, floor loading, density, aircraft-specific performance, duty coverage, permitted handling, or actual departures. Source for weights is the PAC simulation fleet configuration, with reference metadata per aircraft where available. [Catalogue](../../data/routes.json) · [Fleet reference](../../data/fleet.json) · [Allocator](../../cargo_network.py)

| Station to final | lb | Reported age | Direct ID | Listed types passing the basic screen |
| --- | ---: | ---: | --- | ---: |
| KCLT–KCVG | 43,820 | 45 d | PAC1103 | 2 |
| KTPA–KCVG | 43,860 | 43 d | PAC1105 | 2 |
| KMIA–KDFW | 3,770 | 41 d | PAC1133 | 10 |
| KMIA–SGAS | 10,030 | 41 d | PAC2058 | 4 |
| LIMC–HKJK | 6,360 | 40 d | PAC5009 | 4 |
| KMIA–MROC | 50,280 | 39 d | PAC1143 | 4 |
| KMIA–SYCJ | 11,460 | 39 d | PAC2102 | 5 |
| KMIA–TBPB | 14,760 | 39 d | PAC2083 | 8 |
| LIRF–EDDP | 49,570 | 38 d | PAC1254 | 3 |

Miami accounts for five of these nine examples. That sample suggests testing Miami's arrival-to-onward connectivity first and testing consolidation by corridor, such as Caribbean feeders and westbound service, when handling and deadline allow. Charlotte and Tampa each have one legacy outbound route. Their cited shipments use 99.6% and 99.7% of the configured 737-800BCF gross payload. They also pass the 727-200F gross screen. A more granular claim of route or aircraft scarcity requires accepted flown frequency, current stationed tails and manifest fit. Single-hop feasibility may still be commercially poor. A connection that the allocator considers reachable can take a long detour or reach a station with no usable lift. Road feasibility needs an actual corridor, borders, ferry access and transit time.

The displayed weight equals approximately 108 × 44,000 lb (737-800BCF), 54.1 × 87,700 lb (757-200F), 40.9 × 116,000 lb (767-300F), or 21.1 × 224,900 lb (777F) structural-equivalent loads. These are separate weight ratios for geographically dispersed cargo. Real lift must be calculated per compatible station/sector and per unit. Neither amount nor percentage should be projected from the first 300 rows.

For a snapshot, prioritize waiting pounds and SLA slack against accepted flown frequency, payload carried and available tail types. Keep origin, current station and final market separate. Where available, overlay independently materialized SOC departures and assigned type capacity, reserving contract blocks. SOC reflects a timed plan, PIREPs reflect observed movement, and the legacy catalogue reflects possible pairs. A station with no *scheduled* candidate may have a legitimate charter or interline option. [Schedules](../../schedules.py) · [Dated operations](../../schedule_operations.py)

## Throughput and conservation

```text
Closing owned physical inventory =
    Opening owned physical inventory
  + newly tendered native demand + externally received custody
  - final customer deliveries - outward custody transfers - cancellations
  ± separately identified adjustments
```

Internal air and road transfers move balances between stations. Reservation transfers the availability class. Splitting redistributes mass and pieces under one obligation. Mechanical recovery is an adjustment in the legacy accounting proxy if no matching opening amount was recognized. It must never be counted as fresh customer demand. Keep a separate roll-up for units under partner custody to avoid treating a handoff as final customer delivery.

| Stream | Available evidence | Coverage or gap |
| --- | --- | --- |
| Native new orders | `ORDER_RECEIVED`, `ORDER:` prefix, seasonal metadata | Stock and lane top-up share event and payload format. Compare seasonal subset separately. No way to reliably attribute regular rows to the two callers or count rejected candidates. |
| Booking-origin freight | Initial `BOOKED` event, booking key and potential bid/PIREP join | Represents originally committed own AWBs. Track offered mission volume separately. Once an offer is discarded or old job-board rows pruned, no complete offer creation history exists. |
| Interline inbound | `INTERLINE_RECEIVED`, local shipment and Bridge receipt | Weight from current row, which can have corrected piece count. External handoff clock is distinct. |
| First pickup and onward movement | `FLIGHT_ARRIVAL`, stations, PIREP/corrections | First standing movement proxy. Earlier movement in missing history, failed/diverted / uncredited flights, and synthetic road events merit explicit treatment. |
| Final deliveries | Standing arrivals with delivered state, separately from intermediate | Actual charge/delivery recognized by differing systems. An uncredited offload can change custody. The proxy does not reconstruct every review transition. |
| Competing carriers and other exits | `ORDER_WITHDRAWN`, inferred Bridge release, and recovery revoke and restore | No general cancellation-flow history or integrated Bridge export mass linkage. Separate them from delivery and each other. |
| Opening and closing balance | A pair of dated snapshots, or reproducible immutable quantities and signed deltas | A single current database lacks historical weight/eligibility snapshots and comprehensive adjustment events. Neither net inventory growth nor generation attributable to mismatch is knowable from the supplied 24-hour/7-day UI observations. |

## Read-only snapshot runbook

Use a trusted operator-created SQLite backup or an approved sanitized copy with retained `cargo_shipments` and `cargo_movements`. Record its actual capture time and the deployed code/reference revisions privately. Avoid a blind file copy of a running WAL database. Run from the assessment checkout with Python 3.10 or later.

```sh
python3 tools/cargo_health.py /approved/backup/logbook.db \
  --snapshot-at 2026-12-23T12:00:00Z \
  --reference-dir data \
  --json /private/output/cargo-health.json
```

The timestamp is an example. Use the backup capture time as the analysis anchor. It is not an as-of rewind of row state. Use `--since` with the browser's historical cursor only when comparing that exact activity window. Omit `--reference-dir` for a database-only report or provide matching catalogue, fleet and airports files. Keep aggregate reports in operator-controlled storage.

- `inventory` groups row count, pounds and pieces by status, plus known outstanding mass. `waiting_detail` separates initial/intermediate proxies and concurrent deadline groupings. `first_300_waiting` mirrors default list order and preserves the split subset. `overview_counts` separates the dashboard definition and actual age since update.
- `waiting_ages` has count, weight, pieces, median, nearest-rank p90 and max. Ranges are left-closed from 24 hours, 3, 7, 14 and 30 days. Exactly 45 days is in 30–45 days. The array for booked age measures available booking events. `time_overdue.unknown` includes rows without positive lateness.
- `reservations` compares the booking and dispatch IDs and weights, filed PIREPs and checkpoint evidence where available. Fields overlap. Old bids with checkpoints require live verification. The snapshot cannot prove a live flight or the identity of an old abort log entry.
- `distributions` covers station, origin, destination, service, coarse commodity family and continent if references are supplied. Customer names are replaced with per-report ordinal groups. These labels are unsuitable for longitudinal customer joins. `candidate_next_sector_overlapping` may count one AWB against several eligible flights. Use the exclusive `legacy_service_coverage` totals and filter candidate lanes by accepted movements and operation constraints before estimating opportunities.
- `flow` gives UTC-day aggregates and trailing 7/30/90-day sums. Divide by elapsed days only when the retained history covers the whole window. Sparse day keys indicate no retained matching event or a coverage gap. Historical weights are current row values. The fixed windows show competing-carrier and inferred Bridge returns separately. Corrections and recovery output are visible. Cancellation and net growth are explicitly unavailable. Carry the same method across two approved snapshots to quantify observed balance change and calculate an unexplained residual with the equation above.
- `coverage` reports optional schema, retained event endpoints, stock tick and lack of live telemetry. Optional SOC counts cover only materialized planned departures inside 30 days, excluding known cancellations. The data does not imply SOC activation. Exports contain aggregates without raw AWBs, pilot names, customer names, booking data, credential tables or descriptions.

The CLI opens SQLite with `mode=ro`, sets query-only and trusted-schema restrictions, and uses a single consistent read transaction. It runs no Flask hooks, migrations or network requests. Output requires a new file path. The report scans complete current inventory, uses indexed movement lookups and a bounded event window, stores exact percentile samples and aggregate groups in memory, and runs optional coverage queries locally. Use the backup workflow for larger installations. Verification runs with a synthetic backup containing over 300 waiting rows, an intermediate and final movement, an overturned arrival, a recovery split, competing-carrier and Bridge exits and three reservation cases. The CLI test compares SQLite file bytes before and after.

An additional local scale probe processed 20,000 synthetic inventory rows and 60,000 movement events in 5.17 seconds with 49.9 MiB peak Python process RSS. It verified the waiting and tender quantities and the exclusion of reversed arrivals. The fixture reused one station/final pair and did not represent production station diversity, query load or hardware.
