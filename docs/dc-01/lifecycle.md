# DC-01 cargo lifecycle and integrity

The authoritative local row is `cargo_shipments`. It represents one registered AWB and the gross pounds and pieces under local custody. One customer obligation may have more than one recovery AWB. ULD positions are allocations, and movements are events. Neither adds another copy of the standing inventory.

| Commitment or state | Authority and intended transition |
| --- | --- |
| Available or held | `AT_STATION` or `HELD_AT_STATION`, no exclusive reservation. A time-limited pilot claim is a separate hold. Origin acceptance and arrivals provide station-entry evidence. |
| Own booked load | `BOOKED` with the exact originating booking key and no transfer reservation. Its provisional freight was materialized by that flight. Cancellation closes the AWBs as withdrawn from that flight without adding fresh warehouse orders. An AWB already moved to a station by a completed leg can later be booked as a transfer. |
| Persistent transfer booked | `BOOKED`, exclusive `reserved_booking_key`, previous station status and exact booking/manifest identity. A valid release restores the available or held state at the recorded station. Current AWB attributes and financial terms follow the freight. |
| Active / recoverable | Booking tracking start and booking-scoped checkpoint guard its reserved quantities. Dated movement evidence also protects an active flight. Aborting or stopping tracking retains the bid for refly. Explicit cancellation can proceed after tracking closes where operating rules permit it. |
| Delivered or held after a flight | A PIREP records an arrival with a unique PIREP/AWB event key. A qualifying final arrival marks delivery and an intermediate arrival returns cargo to available stock. Failed or diverted freight uses existing exception and hold states. |
| Other carrier or external custody | `WITHDRAWN` can represent a competing carrier, a revoked recovery, a local booking cancellation or a Bridge action. Use the event and custody ledger to tell them apart. A locally booked inbound Bridge AWB can be released back to the local shelf while PAC still holds custody. |
| Financial effects | Flight filing and staff review own financial effects. Cancellation and rollover record cargo history. A competing-carrier event retains the existing opportunity-loss estimate, with no cash movement. |

The binding owner is the persisted booking key, made from the pilot ID and exact booking revision token already used by the application. A flight number, tail or customer name does not identify a reservation. Changes to cargo and the booking belong under the same SQLite writer transaction. A terminal event, release or replay should leave only one copy of a physical unit. Quantity changes to a provisional own load affect its own AWB record only before the flight has moved. Historical ambiguity requires reconciliation.

## Baseline findings

- The cancellation helper searches only the exclusive transfer reservation field. A flight-specific row under the exact originating booking can remain `BOOKED` after the bid is deleted.
- The native competing-carrier predicate includes `current_station=origin`. An otherwise admissible native order overdue at an intermediate airport is excluded. The limitation follows the original pickup-only story. Partner cargo, recovery rows and holds have distinct semantics.
- Opening the load sheet separately calls native route top-up and generates provisional flight-specific paperwork. Committing a booking materializes the flight's own AWBs and reserves selected warehouse AWBs. Their ownership and disposition must stay separate even when they share a manifest.

[Issue #154](https://github.com/joemcf09/pac-acars/issues/154) · [DC-00 assessment draft](https://github.com/joemcf09/pac-acars/pull/207)

## Release and race handling

Pilot cancellation, staff cancellation, dated expiry and internal replacement use the same release operation. The ownership query looks up explicit transfer reservations and own origin AWBs for the exact booking. A preflight manifest amendment closes or releases only cargo omitted from the prior manifest. The status and owner are checked again when writing. A re-added own unit can restore a draft AWB withdrawn by an amendment to that same bid. The cancellation ledger adds a reason, action, actor, prior and resulting state, station, booking identity, and remaining pounds and pieces. It leaves the row and its original history intact. A booking cancellation event is distinct from customer competing-carrier disposition and does not reduce shipper account standing.

Pilot and staff cancellation reject a still-running or recoverable legacy session or a PIREP in progress. The durable start and checkpoint guards survive website restart. For SOC, a dated departure that is preflight only still follows its configured window. Recorded movement or a report under review prevents premature release. ACARS abort and local stop retain the booking and cargo. The pilot can explicitly release an eligible booking after closing tracking. Completed PIREP cleanup removes the bid without rerunning a cancellation. New manual PIREPs capture the matched booking identity at submission. An older request can complete current cargo only when the matching retained booking snapshot is unique.

The idle sweep still releases only explicit transfer reservations from qualifying unflown bids, at the existing elapsed threshold. It protects tracking, checkpoint and report evidence, and updates the held bid's release list under the same writer lock so filing cannot carry the returned cargo. A claim and a new reservation recheck the current row. Flight arrival effects are keyed by PIREP/AWB. An exact replay avoids touching a shipment that has since been booked onward or withdrawn. Review changes cannot undo a later exclusive reservation or a recorded third-party custody change. Financial effects remain with PIREP review and filing.

Unclassified station, inconsistent prior state, own AWBs with arrival history, or conflicting external custody are flagged for review. Matching an imported row to `bridge_inbound` requires a single local `taken` acknowledgment for release. No release path calls the Bridge. A Bridge release error and its remote/local retry window remain an Interline workstream concern.

## Splits and custody

A selected persistent transfer is a whole AWB. The allocator can distribute its physical pieces across compatible units. New reservations verify quantity against the station row. Releasing such an AWB preserves unit counts, weight, the purchase terms, and any original deadline.

When a pilot explicitly offloads own units, the release now retains their exact manifest fragments and handling metadata. Successful filing can recover those units with original pounds, pieces, destination, service, known promise, and parent AWB where the parent was issued. A fully offloaded consignment retains its provisional source reference. The PIREP's carried AWB keeps only boarded quantities, and the recovery AWB retains the existing prepaid treatment. A successful booking's recovery result is reused on retry, including recoveries created by an older installation.

A planning cap before units were generated has no source piece-level record. Legacy preflight cap recovery and already-stored offloads without detailed unit evidence continue to use the existing simulated residual approach. Recovered count and weight are reportable, and original part or piece conservation for those old or notional quantities cannot be asserted. No old PIREP, AWB quantity or prepaid financial field is backfilled.
