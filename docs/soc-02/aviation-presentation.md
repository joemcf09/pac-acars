# Aviation date and time presentation

PAC's shared browser helper is `static/app/00-aviation-time.js`. It displays calendar dates as `22 Dec 2026` or `Tue, 22 Dec 2026`, UTC clocks as `0800Z`, airport-local clocks as `0300 EST`, and durations as `7h 00m`. A dash (`—`) indicates missing data. The helper takes Unix seconds or ISO calendar dates and reads the frozen airport clock labels from published SOC sectors. DST and non-hour offsets follow the original airport clock calculation. An unknown clock displays a dash.

Dated cards display one UTC operating date. UTC arrival rollover is relative to UTC departure. The local departure rollover is relative to the card's UTC operating date, and local arrival rollover is relative to the origin's local departure date. This keeps the two arrival rollovers independent across the International Date Line. A difference outside one day uses a calendar date. Staff tables that display each endpoint's full UTC date compare its local clock with that endpoint's UTC date. Staff can inspect the frozen IANA identifiers in the dated-sector details.

The same helper serves pilot discovery and planning, dashboard departures, SOC calendars and publication previews, aircraft rotations, fleet, dispatch, the operations desk, flight history and the Hoppie Communications Center. Existing control values, exports, authoritative timestamps, SimBrief, diagnostic records and communications payloads keep their respective formats. Future dated ACMI operations can use the same cards and formatter as other published sectors.

## Scheduled discovery API

`GET /api/scheduled-network` retains its existing query fields, booking-window behavior and 48-flight default when called without the new options. Existing clients can keep using `date` and the original `after` cursor. A client should treat `next` as opaque and keep the same filters and sort when passing it as `after`.

| Optional inputs | Effect |
|---|---|
| `operational=1` | UTC departures for the current day plus previous-day flights that remain within the existing departure grace period. |
| `range=today`, `tomorrow`, `next3`, `next7` | UTC departure windows. The multi-day presets include today. |
| `start`, `end` | Inclusive UTC calendar dates from yesterday through the published horizon. |
| `sort` | `suggested`, `earliest`, `latest`, `number`, `origin`, `destination`, `short`, `long`, `points` or `pay`. Sorting and filtering precede pagination. |
| `limit` | One through 48 results per API page. Including it adds `total`, the matching count before pagination. The browser offers 6, 9, 12, 18, 24 and 48 and remembers its default-12 selection in local preferences. |
| `length` | Filter by estimated block minutes before pagination. Use `under-2h`, `2-4h`, `4-7h`, `7-10h`, or `10h-plus` for the board's five duration ranges. The original `short`, `medium`, and `long` values keep their existing limits. Omit the parameter or use `any` to include every duration, including flights without an estimate. |
| `q`, `sim`, `station`, `destinations`, `cargo_required`, `account_ranks` | Optional board filter and account-routing fields for the dated list, using existing eligibility and availability rules. |

SOC responses add `day`, `horizon_end`, and the applied `start` and `end` when an explicit UTC window is active. Cards use additive `overdue` and `discovery_order` fields. Discovery and sort order are advisory. The booking endpoint still validates the occurrence and revision, rank, type rating, tail, station, concurrency and booking window on request. This work requires no migration or republication.
