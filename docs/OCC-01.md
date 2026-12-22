# OCC-01 Communications Center

Pilots choose **Native PAC ACARS** or **Hoppie ACARS** in **My profile → Company communications**. PAC captures that choice at booking. **My bids → Company communications** can override the current flight or restore its captured choice. Accounts and bookings created before OCC-01 use Native PAC ACARS by default. Simulator tracking and the existing Hoppie loadsheet and OOOI controls are independent of this choice.

Dispatchers open **Communications Center** from Management or the Staff Operations section. Compose against a current booking to use its effective preference, or select an explicit transport. Replies default to the saved incoming transport and address. The preview lists the resolved transport, station, recipient and booking. An operator can explicitly review another transport after a failure or an unconfirmed attempt. Selecting Hoppie for a flight requires a unique current callsign association. Free-address Hoppie composition is available for external recipients. Hoppie acceptance and availability in the native printer both leave aircraft receipt unconfirmed.

## Flight conversations

The traffic journal uses blue Native PAC ACARS and purple Hoppie ACARS badges in both themes. Each entry has a preview of up to 96 characters. Select the entry to read its full text. Direction can be filtered in **All traffic**. The **Incoming** and **Outgoing** tabs set their directions directly.

Dispatchers can use **Flight conversations** or open a conversation from a journal record with a saved booking association. The selector shows the booked UTC time, route and pilot for each active or retained flight. History is ordered from earliest to latest with sender attribution, transport and outcomes. Review, reply and transmission preview use the same controls as the journal. Compose opens with the selected booking when the flight is still eligible to receive a new message.

Conversations use the saved pilot ID and booking timestamp. Unmatched or ambiguous Hoppie traffic stays in the individual journal. The selector and history are each paged in groups of 25. Older records can lack a saved route or flight number. The conversation view uses the retained history and existing backup and retention rules.

## Existing paths and integration

| Existing path | OCC-01 treatment |
| --- | --- |
| Hoppie station owner and polling, receipt journal, outbound attempt journal, PACOPS acknowledgments and reviews | The Center projects the existing records, including historical rows. It keeps the existing station ownership, staging protection, pacing and outcomes. |
| `record_uplink()` and `printer_feed()` on the website | Staff native messages use the booking printer in the same transaction as the journal. Loadsheet and OFF/IN issuance record the printer event while preserving the original service. A shared uplink ID links the printer event with a deliberate Hoppie attempt in one traffic row. |
| `acars_app_live()`, `uplinks_last` and `acars_app_hello()` | The existing update hints and booking payload make manual uplinks available to deployed printer-capable clients. The active journal entry records availability. Client reads remain local. |
| `FlightRecorder.msg()` and `acars_core.handle_message()` / `occ_reply()` on the desktop | Stable IDs identify local free text, ETA, fuel, delay, diversion and fault messages, their automated replies, weather, reminders, and arrival advisories. Synchronization copies the result of recorder processing. The original scores and operational effects run where they always did. |
| Cancellation, replacement, completion and PIREP filing | Native routing checks the pilot and booking timestamp and current completion state. Active printer entries belong to the original booking. Durable traffic remains after the booking is removed. |

## Data, permissions and lifecycle

- OCC-01A adds manual native compose and native/Hoppie routing to the existing Center. OCC-01B records native downlinks and aircraft-facing automated messages.
- The logbook migration is additive, transactional and repeatable. `native_communications` is indexed by timestamp, booking and operator. `hoppie_flight_context` saves flight metadata and cross-transport reply references. Existing Hoppie receipt and relay tables remain the authority for their attempts and outcomes. Review timestamps and attribution continue to live in `hoppie_review`.
- Native associations use the pilot ID and booking timestamp. Hoppie flight context comes from the existing unique callsign association, while the external address stays distinct from authenticated pilot and staff identities. Optional registration, asset and dated-sector identifiers are recorded when present. Contract references require Full Staff. The code reads SOC-02's optional `mission.soc.id` and runs on current upstream with SOC-02 inactive. ACMI activation is independent.
- The existing Dispatcher communications capability covers native and Hoppie messaging. Observer-only access retains the existing Hoppie views and excludes native pilot and dispatcher traffic and flight selectors. A separately assigned Dispatcher role grants the existing additive access. Station policy and credentials remain Full Staff functions. The Center uses signed session-scoped write requests and private responses. Staging disables Hoppie relay.
- Native history retains traffic for 30 days from the event. Recorder ingestion keeps the newest 1,024 recorder records per booking and the desktop buffers up to 256 unsynchronized events in its existing checkpoint. Manual transmission request IDs remain idempotent while retained. Existing Hoppie retention applies to relay and review records. Standard logbook backup and restore include the new tables and review records.
- PAC ACARS 1.4.6 attaches stable event IDs and sends pending events in existing live/complete requests. The server acknowledges committed records and accepts retries without rerunning local automation. Unsaved events can be lost in a sudden exit before the next local checkpoint. A reply still waiting on its local response timer can be lost on exit. Final pending events can synchronize while the original booking remains available for filing.
- Legacy ACARS with the existing printer can receive manual uplinks without configuration changes. The older status feed provides best-effort capture of the latest 120 recorder log lines, with limited duplicate detection and no reliable request-to-reply link. Deployed clients can continue tracking and filing. PAC ACARS 1.4.6 supplies reliable event identity and reconnect synchronization within the documented buffer limits.
- The native journal adds writes for new communications events. Hoppie polling frequency and ownership stay the same. Unified browsing is server-paginated. On a local SQLite fixture with 3,000 incoming Hoppie, 3,000 outgoing Hoppie and 4,000 native records, median first-page times were 2.4 ms for upstream incoming, 21.3 ms for unified incoming and 40.6 ms for all traffic. Page 10 took 2.7, 21.9 and 49.0 ms respectively. Each result used 30 warm runs and a 25-row page. These figures describe local query time.

## Owner staging acceptance

1. Back up the logbook. Use two synthetic pilots and separate bookings with a repeated flight number. Confirm that messages reach the selected native printer and that a replacement booking starts with its own printer.
2. Use a printer-capable 1.4.5 desktop for the manual uplink path. Use a locally built 1.4.6 desktop to verify native downlinks, corresponding automated replies, offline recovery, and filing with zero dispatchers signed in.
3. Change the profile default, then change only the current booking's override. Confirm the dispatcher preview and independent native tracking state. Verify a Hoppie-preferred flight still receives the native printer services that deliberately accompany loadsheets or OOOI.
4. On staging, verify that Hoppie relay transmission is disabled and native messaging works. On the authorized Hoppie network, separately verify a known station and callsign, reply transport and actual cockpit receipt. Use the operator-controlled procedure in the Hoppie guide. [Hoppie station and acceptance guide](HOPPIE_COMMUNICATIONS_CENTER.md)
5. Verify Dispatcher grant and revocation and Observer-only access with test accounts. Restore the staging backup and confirm that native and Hoppie history remain readable.

Deploy with the normal versioned website release. Rollback to upstream leaves the additive tables and booking preference keys in the logbook. The earlier site can still use the existing booking printer and Hoppie journals. The unified journal requires a build containing OCC-01. Preserve the post-upgrade logbook if that history is needed after rollback.

## Interface evidence

Chromium on a synthetic site with mocked external transports. [Desktop transmission preview](occ-01-screenshots/flight-preview.png) · [Mobile native journal](occ-01-screenshots/native-mobile.png)

OCC-01-UX Chromium captures with synthetic traffic. [Desktop journal in light theme](occ-01-ux-screenshots/desktop-journal.png) · [Mobile flight conversation in dark theme](occ-01-ux-screenshots/mobile-conversation.png)
