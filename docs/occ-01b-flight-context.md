# OCC-01B flight context

The Communications Center shows the saved operational context for the selected conversation. Dispatchers can copy the imported SimBrief route, inspect an existing dispatch release, and open the flight on the PAC map. The live map can open the same conversation or start the existing company message preview with that booking selected.

## Booking identity and permissions

The pilot ID and booking timestamp identify a flight. Active bookings take precedence and historical views require a single non-demo PIREP with the corresponding booking key. A repeated flight number, a callsign, or an ambiguous Hoppie association is insufficient to identify a booking. Older records may have alternate, OFP, release, track, or transport-preference data missing. The panel shows what is available.

The context, release and live map actions require a browser session with the Communications Center capability or Full Staff. Staff Observer access alone grants no access to booking context, release data, compose, preview, or send. The release viewer reads existing paperwork and uses the stored signed snapshot when available. The release view omits SimBrief request IDs and revision data. Fuel order details retain the existing Full Staff boundary.

## Map and data transfer

The existing live map adds the selected booking's dashed blue planned route, solid red track, and labeled fixes to its current aircraft and airport presentation. The planned route, actual track, and waypoint labels can be toggled independently. Completed flights use the historical map and its replay controls when the PIREP contains usable telemetry.

The live map requests exact booking keys only in its dispatcher view. A regular refresh retains the existing thinned tracking points. The independent selected-flight request supplies at most 500 planned points, 800 actual points, and 800 replay samples. Current bookings and archived PIREPs use existing indexes. There is no schema migration, polling worker, or native ACARS update. New PIREP details retain the effective communications preference and callsign for later viewing.

## SkyVector

The external link sends an encoded flight plan in SkyVector's public `fpl` URL and uses its cruise prefix when saved TAS or altitude is available. Boundary airport duplicates are removed from the link, and supported ICAO oceanic coordinates are preserved. PAC keeps the imported route intact. A missing or unsupported route opens a labeled airport pair, with Copy route available whenever saved route text exists. As with manual entry, SkyVector's own coverage and waypoint resolution apply. The virtual flight planning link opens a separate tab with referrer suppression and carries no account identifiers or credentials. [SimBrief link format](https://forum.navigraph.com/t/include-average-speed-and-cruise-altitude-in-skyvector-link/15580), [SkyVector waypoint formats](https://fencerpts.com/2021/06/20/skyvector-com-manually-entering-waypoints/), [SkyVector simulator-use guidance](https://skyvector.com/AccountVerification).

## Owner staging acceptance

- In a dispatcher browser session, open a conversation for an active booking with an imported SimBrief plan. Check the route, alternate, UTC generation time, and release signature against the pilot's paperwork. Verify Copy route, then open a synthetic or staging plan in SkyVector and check both airports, representative fixes, and available cruise values.
- Start tracking a staging flight, then open its map from the conversation. Check the aircraft focus, the two line styles and their toggles, and waypoint labels. For a second booking with the same flight number, verify that each map's Open flight conversation and Send company message actions resolve to the correct pilot and booking. Review the destination in the existing preview.
- Open a completed booking with the same flight number. Compare the historical route, track, and read-only release with the matching PIREP. Try a retained booking with missing paperwork or flight plan.
- Repeat the key steps on a narrow screen. Confirm that an ordinary member sees the standard map and cannot open another pilot's dispatch context or release. Confirm that Staff Observer access alone does not open the restricted booking context or release.
