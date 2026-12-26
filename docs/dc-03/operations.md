# Unified Persistent Cargo

In an isolated staging deployment, open **Staff → Feature Management → Unified Persistent Cargo** and confirm activation with a reason. The feature defaults off. The CEO and Site Administrator can change it. The shared timetable worker checks for new stock every five minutes and admits at most 32 stations per stock tick, with a 30-minute interval between ticks. The stock tick rotates through the active Legacy or SOC network. It runs without signed-in pilots or scheduled bookings.

Open **Staff → Cargo stock** to check the last tick and verify warehouse occupancy. The DC-02 participation values, market weights and seasonal commodities shape the stock alongside the existing hub and station targets, route cargo profiles, service performance and shipper reputation. On-hand freight and reservations count toward the 85% admission threshold. The worker withdraws overdue eligible tenders under the existing rollover rules and records the carrier handoff on the original AWB.

Open a scheduled flight's load sheet to review the recommended AWBs. Select or clear individual AWBs and regenerate SimBrief if the payload changes. Otto uses the same warehouse freight and can recommend a load after a tail is selected. An empty scheduled release keeps its schedule identity. Review the same AWB after a connecting sector, then compare its final delivery and commercial settlement with the sector records.

To roll back, disable **Unified Persistent Cargo** in Feature Management. New scheduled bookings use the site's prior generation settings. Existing AWBs, flight bookings, Otto commitments, contracts, and their settlement history stay in place. A previously loaded flight retains its allocation.

## Inventory and lift baseline and shadow replay

Run these commands from PAC ACARS with the repository’s Python dependencies. Use an operator-approved, standalone SQLite backup and its actual UTC capture time. Use SQLite’s backup facility or the established PAC backup procedure. Keep the backup, inputs, assumptions, and reports in a private directory. Each JSON command creates a new file and refuses an existing output path.

The matching reference directory contains `routes.json`, `fleet.json`, `airports.json`, `cargo_markets.json`, and `cargo_demand.json` from the captured site configuration. Use the deployed fleet and route data if Staff customized them. The settings file can be a sanitized copy containing the cargo order controls, intermediate rollover flag, and DC-02 market participation. The reports retain input fingerprints and demand-reference versions. Use `--history-from` only when the operator can attest that retained human, Otto, and shipment history covers the period.

```sh
python tools/cargo_capacity.py baseline /private/input/logbook.db \
  --snapshot-at 2026-12-22T12:00:00Z --source-revision SITE_COMMIT \
  --settings /private/input/cargo-settings.json --reference-dir /private/input/reference \
  --json /private/output/dc03-baseline.json
```

### Reconcile the baseline

- Compare the snapshot’s `cargo_stock_waiting` with Staff → Cargo stock for matching stations at capture. The Staff table lists configured stocking stations and counts unreserved waiting/held cargo. Its shed meter counts all waiting/held status rows. The physical report also includes confirmed reserved-on-hand cargo and shows the difference. Review custody gaps before interpreting headroom.
- Match the snapshot time and last stock tick before comparing with a live screen. Opening the Cargo overview can trigger a stock tick. The overview’s delivered count covers seven days and its legacy overdue number can use a 72-hour fallback. DC-03 customer lateness uses the original promise when available. Cargo Inventory’s shipped-row list is capped at 300 entries and its sheds summary shows eight stations. Use the totals and filters with the same scope. The seven-day, thirty-day, and ninety-day figures cover retained evidence through the supplied cutoff.
- Use DC-01’s [reconciliation report](../dc-01/operations.md#backup-reconciliation) to inspect the affected AWBs. Backup checkpoints can support an airborne or ground observation for an exact booking only within two minutes of capture. Started bookings without recent position evidence and conflicting or ambiguous custody require operator review. Otto Enroute observations are simulated system states. Unknown pieces, weights, volume, and promises have explicit coverage counters.
- Accepted human movements use retained on-block time when available, with filing time as a fallback. Otto uses completed records and retained arrival time. Movement counts are by actual sector. AWB market history links cargo-arrival events to those movements and deduplicates final delivery by shipment. Unlinked or conflicting events are counted as gaps. An empty positioning flight contributes zero freight when the retained record shows zero. Recorded payload, historical manifest coverage, aircraft type and handling evidence, and catalogue capacity have separate fields. Structural and nominal cube values cannot establish unused compatible lift. SOC lists materialized planned sectors for the next 90 days. Active bookings and Otto operations have a separate view, with protected contract capacity identified where retained evidence permits.

### Run the shadow comparison

Copy the [synthetic assumptions](../../tests/fixtures/dc03/assumptions.json) into private storage. Set candidate directions, explicit weekly demand budget, seed, bounded packing attempts, and replay tick cadence. Select an end time within 90 days of capture.

```sh
python tools/cargo_capacity.py replay /private/input/logbook.db \
  --baseline /private/output/dc03-baseline.json --until 2026-12-29T12:00:00Z \
  --settings /private/input/cargo-settings.json --reference-dir /private/input/reference \
  --assumptions /private/input/dc03-assumptions.json --json /private/output/dc03-shadow.json
```

- Supply reviewed flight-level usable pounds and cube, aircraft type, UTC departure and arrival, required handling permissions, and already committed pounds and cube. Supply `occupied_positions` as a position-to-pounds map when committed weight exists. Add the matching schedule or operation identifier as `source_id` where available. Each lift entry represents one distinct physical sector. Set `protected: false` and `independent_of_snapshot_commitments: true` only after verifying ordinary space, overlap, and tail feasibility. Existing committed sectors and identified protected plans are unavailable. `possible_otto` enters only its own sensitivity.
- Supply each origin’s shared warehouse cube limit, handling permissions and transfer buffer. Add an optional lower weight ceiling within PAC’s 85% warehouse threshold. Inbound commitments reserve forecast warehouse pressure at their arrivals. Unknown weighted or unresolved custody defers affected origins. An explicit per-AWB reserve can cover unknown existing volume. A station with unresolved inbound quantity defers. Replace the synthetic inputs with Staff-reviewed limits before comparing any operational lane.
- Each seven-day interval uses directional DC-02 participation, market weights and the UTC week-start season. The interval demand budget is the weekly input prorated by days, shared by eligible candidate scores. The tool fits whole AWBs into a single modeled flight and uses PAC’s transfer-position rules. It takes transfer backlog first, uses customer promise windows for new loads, and shares each origin’s weight and cube once across lanes. Existing or assumed flight completions grant no warehouse headroom within the replay horizon. The result is a conservative occupancy envelope. The JSON reports the budget, candidate packing outcomes, per-flight reservations, and scenario differences. An aircraft’s assignment, fuel, CG and network schedule still need operator verification.
- Reconstructed legacy receipts come from the original tick, demand selection and packing on a private temporary SQLite copy. The operator supplies the tick cadence because historic page-open times are unavailable. The stages start from the same backup. Legacy rolls eligible overdue freight using its existing rules. It includes seasonal orders created by the tick, allows road-feeder destinations, and can exceed proposed admission limits. SOC connectivity is projected at capture and held fixed. Staff restock uses the same tick with a force option. Exact-route top-up has independent triggers and cooldown. Campaign, Bridge, and booking-triggered cargo are outside this replay. Historical receipts in the prior seven days are measured from the retained ledger. Forward legacy receipts are reconstructed. Observed Otto arrivals awaiting settlement count at the arrival station once, including expedited arrivals. Replay excludes slots with incompatible or retired equipment from backlog and new admissions.
- The proposed cohort is direct ordinary native cargo. Road feeders, connections, special traffic, protected routes, and unscheduled market formation require separate candidate review. The replay does not project new inflows except the supplied buffers, demand and modeled commitments. It assumes no external reconciliation or carrier handoff beyond evidence in the backup.

The [synthetic baseline](baseline-example.md) and [synthetic comparison](shadow-example.md) can be regenerated with `python tests/test_cargo_capacity.py --sample-dir /private/empty-directory`. The generator also writes the matching JSON reports there.

Review both reports against an operator-approved backup when validating real inventory and lift assumptions. The replay is independent of the staging feature control. Record operator acceptance and the environment before any production activation.
