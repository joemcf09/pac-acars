# Existing cargo architecture and lifecycle

The application treats a row in `cargo_shipments` as one registered AWB. In SQLite, the row holds the final customer station, current station, status, current weights and pieces, a source booking key and AWB, optional reservation and claim keys, and serialized paperwork. `cargo_movements` holds state evidence keyed by a unique event key. `cargo_network.migrate` has a unique AWB and an additional unique booking-key/source-AWB pair. A split recovery can have a new AWB, meaning unique AWBs and unique original obligations are different populations. The movement table has no foreign key to the shipment. The database is `PAC_DATA_DIR/logbook.db`. [Cargo schema](../../cargo_network.py) · [Database initialization](../../app.py)

## Components and paths

| Path | Source of truth and behavior |
| --- | --- |
| General customer orders | `cargo_orders.tick → stations → make_order`. Top up six named hubs to six available waiting rows and up to 12 busy origin stations to two each by default. Station ranking uses number of legacy catalogue departures. Draw from outgoing legacy scheduled lanes with `lanes.weight` (0.4–2.0 by 90-day flown reputation), and gate tender by `accounts.keeps_order` (0.4–1.0 by shipper standing). The exact lane and draw attempt are unstored. |
| Touch points | `GET /api/cargo/overview` and `POST /api/plan/loadsheet` call `stock_cargo_orders`, which first tries idle release, then ticks at a minimum 30-minute interval. The staff restock endpoint can force a tick. Turning off `cargo_orders_enabled` also skips competing-carrier evaluation. The mission board worker refreshes offers. It supplies no documented independent customer-order maintenance clock. |
| Lane top-up | `app.plan_loadsheet → cargo_orders.ensure_route`. Two-hour throttle per route ID. Tries up to four times while exact origin-to-final eligible rows are below two and the current mass is below 20% of the selected type's payload cap. Calls the same order generator. Road-final orders can be excluded in the next invocation's exact-pair count. |
| Native order paperwork | `dispatch.generate → shipments.add/enrich → cargo_orders.make_order`. Draw an assigned aircraft, create synthetic units from route themed or keyword cargo, choose one or two AWBs passing the half-smallest-listed-aircraft limit, assign customers from site, country or region templates and screening/handling from commodity. Get a permanent AWB and write `ORDER_RECEIVED`. Default deadline 72 hours, service overrides 24–96 hours, plus 0/12/24 hours jitter and 12 hours for a road final. |
| Scheduled own freight | Legacy route offer, optional `cargo_demand.scheduled_offer` daily regional/volume weighting, or dated SOC mission projection. `build_dispatch_with_transfers` constructs own units, `shipments.route_through` chooses onward destinations, then selected warehouse freight takes positions and payload. The dispatch can cap or offload freight before booking. The final accepted own list first persists at `persist_booking → register_booking`. Draft AWBs and discarded provisional units have no warehouse row. Eligible successful weight/volume caps or offloads can create recovery later. |
| Other offers | Static `data/missions.json`, pilot charter, `va.refresh_jobs_today`, `short_heavy_jobs.generate`, `va.refresh_urgent_missions`, and `va.refresh_mission_board` with `missiongen.SCENARIOS` publish contracts or offers before booking. Daily jobs use station and template fit and top up a visiting pilot's station. Urgents refresh a capped pool on elapsed time. Live offers use templates, season, links, terrain/range constraints, locations/fleet and selective directional adjustment. Booking normally turns manifested commercial promises into AWB rows. Expiring an unbooked offer expires the opportunity. Relief, training, tours, rotations, partner work and ferries have distinct sources/flags. A repositioning offer is capacity, with no commercial payload by design. Campaigns observe/award cargo activity through `cargo_programs`. |
| Seasonal stock | `cargo_orders.stock_seasons` uses `seasons.active/routes_for`, a separate target of six per active season across matching legacy lanes, and marks persistent orders with a seasonal ID. `missiongen`/mission board seasonal scenarios are independent offer generation. Seasonal offers and seasonal orders are different counters. |
| Station and booking | `warehouses.fill` uses waiting and held row weight. Capacities are 900,000 lb KCVG, 600,000 lb for five other hubs, 250,000 lb otherwise. 85% screens new order intake. `transfer_options` offers direct, single onward scheduled or 300 nm road connections, subject to hold/claim/reservation. It sorts own claims first, then by row update and AWB. `claim` is a separate 24-hour pilot hold (max three). `dispatch.attach_transfers` matches unit weight, pieces, slots and position caps. The allocator selects whole transfer AWBs. A unit may be repacked across ULD positions. |
| Flight completion | ACARS/PIREP filing calls `record_flight`, which registers cargo, writes `FLIGHT_ARRIVAL`, applies status, station and claim/reservation cleanup, and calls `create_volume_recovery`. Final delivery is direct or modeled road delivery. A delivered flight with an intermediate air connection places the same AWB back in station inventory. Diversion holds it and failed carriage records an exception. Staff review may reverse or reinstate the latest arrival, or keep offloaded freight when the pilot's flight is uncredited. |
| Interline | `bridge.watcher/sync` uses `bridge_inbound`, `bridge_pieces` and network metadata. `take_inbound` claims eligible partner items into local AWBs. `settle_inbound` posts partner delivery or releases untouched gateway stocks after ten days. `pieces_to_send` exports eligible accepted handoff pieces from the gateway/PRA partner flow with a stable external reference. The outbound piece record has no universal shipment-ID custody join. [Interline and finance](#interline-and-finance) |
| Read surfaces | `/api/cargo/overview`, `/api/cargo/shipments`, `/api/cargo/stations`, `/api/sheds`, `/api/lanes`, `/api/accounts/freight`, the planning loadsheet, `/api/staff/cargo-stock`, and public AWB tracking using `cargo_track.lookup`. AWB tracking builds presentation events from retained movements and PIREP block time. Inferred departure timestamps do not prove a recorded physical departure. Calling Inventory overview triggers maintenance, so the assessment utility reads the database directly. |

[Orders and settings](../../cargo_orders.py) · [Dispatch](../../dispatch.py) · [AWB and routing](../../shipments.py) · [Companies](../../companies.py) · [Transfer and claim state](../../cargo_network.py) · [Offers](../../va.py) · [Worker](../../mission_worker.py) · [Seasons](../../seasons.py) · [SOC mode](../../schedule_operations.py) · [Tracking](../../cargo_track.py)

## Lifecycle

```mermaid
flowchart LR
    O[Station stock, lane top-up, season] --> A[Persistent order AWB at origin]
    I[Partner piece claimed] --> A
    M[Schedule, job, live, urgent or charter offer] --> D[Provisional dispatch and AWBs]
    A --> E[Eligible warehouse selection]
    R[Waiting at an intermediate station] --> E
    E --> B[Booked manifest and AWB reservations]
    D --> B
    B --> F[PIREP with cargo arrivals]
    B -->|Transfer cancellation or idle release| E
    F -->|Intermediate| R
    F -->|Direct or modeled road final| G[Delivered or late]
    F -->|Diversion or failure| X[Held or exception]
    X -->|Held and eligible| E
    F -->|Qualifying unflown balance| S[New recovery AWBs at origin]
    S --> E
    A -->|Eligible overdue origin or Bridge give-back| W[Withdrawn]
    F -->|Eligible partner handoff| P[External piece tracking]
```

| State or event | Entry and transition rules | What the state demonstrates |
| --- | --- | --- |
| `AT_STATION` | New native order or inbound piece, accepted intermediate arrival, released reservation, recovery creation or review rollback. Can move to `BOOKED` or to a class-specific exit. | Available inventory candidate. Check claim, reservation and route eligibility. |
| `HELD_AT_STATION` | Diverted arrival. Eligible for subsequent transfer when routing fits. | Known hold reason and waiting status. Native rollover selects only `AT_STATION`. |
| `BOOKED` | Own load registered under bid key or selected transfer assigned explicit reservation. Abort can retain bid. | Association to a booked consignment row. Airborne telemetry is separate. |
| `DELIVERED` / `DELIVERED_LATE` | Destination reached or road-final assumption. Use the customer promise to determine lateness when available, then fall back to the flight's result. | Row-level terminal status unless reviewed. Road completion is recognized at air arrival. |
| `EXCEPTION` | Adverse PIREP outcome. Staff review can restore or return cargo. | Adjudication required. No general withdrawal clock. |
| `WITHDRAWN` | Native eligible order beyond deadline + 24 h, Bridge give-back or recovery revocation. | Mixed exit reasons. Use provenance, movement or external reference. A general native cancellation status/event is absent from the traced API. |
| PIREP reversal / reinstatement | `set_flight_outcome` changes the latest arrival and logs each outcome. Recovery rows can be revoked/restored in expected states. | Review outcome is distinct from a raw arrival count. Later onward movement is protected by latest-arrival checks. |

```mermaid
stateDiagram-v2
    [*] --> AT_STATION: order / interline / recovery
    [*] --> BOOKED: own load booked
    AT_STATION --> BOOKED: reserve eligible AWB
    HELD_AT_STATION --> BOOKED: reserve eligible AWB
    BOOKED --> AT_STATION: intermediate arrival or transfer release
    BOOKED --> HELD_AT_STATION: diversion or prior hold restored
    BOOKED --> DELIVERED: final arrival
    BOOKED --> DELIVERED_LATE: final arrival late
    BOOKED --> EXCEPTION: failed movement
    EXCEPTION --> AT_STATION: review return
    DELIVERED --> AT_STATION: latest arrival reversed
    DELIVERED_LATE --> AT_STATION: latest arrival reversed
    AT_STATION --> WITHDRAWN: qualified disposition
    HELD_AT_STATION --> WITHDRAWN: Bridge give-back
    WITHDRAWN --> AT_STATION: recovery reinstated
```

## The BIKF–KBOS example from Issue #154

The issue describes a 64,000 lb scheduled offer and 120,370 lb of warehouse candidates, against 111,000 lb planned capacity. That is 184,370 lb of potential freight, 73,370 lb above the quoted limit. The quantities are historical. This baseline lists 66,000 lb nominal for PAC3047. The dispatch can reject a transfer selection whose combined weight exceeds available lift, and a legal selection reserves positions and reduces new own freight during generation. It does not transfer a provisional reservation into the warehouse for the difference caused by a transfer selection. A separate successful-PIREP recovery path requires qualifying volume/weight cap metadata or explicit own-unit offloading. Where that path runs, the remaining AWB paperwork is rebuilt from the residual formula, with the limitations in DC-R05. [Issue #154](https://github.com/joemcf09/pac-acars/issues/154) · [Room and load sheet](../../app.py) · [Dispatch reduction](../../dispatch.py) · [Recovery](../../cargo_network.py)

## Transaction, retry and recovery boundaries

- `commit_booking` uses `BEGIN IMMEDIATE` and verifies booking/offer/tail under the writer lock. `register_booking` rechecks transfer ownership and valid state, and can replay a source AWB under the same booking identity. File-level uniqueness prevents duplicate rows for the same booking/source AWB. Preliminary selection does not automatically acquire a reservation. A recheck of competing soft claims between preview and commit merits staging coverage.
- Cancellation, staff release and dated expiry use `remove_booking`, restoring explicit reservations in the same transaction. Idle recovery runs under a writer lock, records `cargo_released_ids` on the bid, and excludes currently seen live pilot IDs. It handles matching surviving bookings and transfers only. An in-memory live check can miss restarted sessions, and a checkpoint proves recoverability, with no current proof of liveness.
- Filing has a booking identity and PIREP effect guards. `record_flight` inserts one arrival per PIREP and shipment. Conditional state updates follow successful event insertion. The current dispatch, PIREP and main effects share the filing commit. Subsequent booking cleanup and external notices have separate recovery boundaries. Direct invocation of the helper before a later booking cleanup is not equivalent to the full filing retry path.
- Stocking writes a tick stamp before work, catches route-level errors, and does not isolate a failed order with a savepoint. The elapsed-time check precedes the write and is no cross-process compare-and-set. SQLite serializes writers. Batch input can still be repeated. AWB constraints prevent a collision from becoming a duplicate, while multiple successful batches could still be distinct orders.
- Bridge HTTP and SQLite writes do not share a commit. A remote claim can succeed before the local insert. Outbound stable IDs and accepted/unchanged responses help retries. Inbound give-back records local `released` even on remote `RuntimeError`. Monitoring and reconciliation must account for both ledgers.

## Interline and finance

A Bridge claim is a custody transfer, with the partner's reference retained separately from PAC's AWB. `handling_pieces` sets a handling-piece count based on up to 2,000 lb per piece. One inbound Bridge record can still be much heavier than 2,000 lb and remains one local AWB. The local `deliver_h` field and ten-day give-back are different from a persisted customer deadline. A moved or reserved inbound record is excluded from the give-back path. The stats must compare AWB count, handling pieces and weight for each ownership class.

`shipments.enrich` produces charges and documentary terms based on commodity, density, dimensions and declared service. `economics.flight_economics` recognizes revenue per flown PIREP. The tariff path bills chargeable kg for own manifested cargo and excludes all transfer AWBs, including previously billed legs, native stock and interline. The legacy quote path prorates flight payload against wanted weight and separately subtracts prepaid recovery weight. Diversions, failures, critical late delivery and urgent misses can reduce the flight result. Company and wallet effects and PIREP review control credited effects. There is no demonstrated customer receivable ledger settling every delivery obligation or Bridge payment on partner confirmation. Native withdrawal records a hypothetical lost-revenue amount, and account standing can reduce future tender probability. There is no cash charge on that event. Indefinitely waiting rows do not by themselves earn revenue. [Economics](../../economics.py) · [Native withdrawal](../../cargo_orders.py) · [Accounts](../../accounts.py) · [Bridge settlement](../../bridge.py)
