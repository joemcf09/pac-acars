# OTTO-ROT-01A Preferred Routing workspace

This workflow is part of [NAV-01](../nav-01/README.md). The [current Staff guide](../nav-01/staff-guide.md) includes route-string entry, local navigation datasets and the dispatch review handoff.

Open **Staff → Flight Operations → Otto Cargo Flights → Preferred Routings**. The library can be searched by routing name, airport or aircraft and narrowed by both endpoints, aircraft type and status. Select a column heading to sort. Route rows show the saved distance, number of fixes, applicability, default and last update. Archived routes remain viewable.

The editor uses PAC airport search, suggests a name from the selected endpoints, and defaults to all aircraft types. To restrict the route, clear **All aircraft types** and select the applicable fleet types. Paste decimal-degree waypoint rows or switch to the waypoint table to add, remove and reorder fixes. The validation list identifies the line containing an issue.

Check the map preview for both airports, fix names, distance and the current airspace assessment. Changing the form marks an existing preview out of date. Enter the source description and confirm that the coordinates can be reused. Navigation cycle, airborne time and block time are optional reference information under **Advanced**. Times are entered as HH:MM and stored as whole minutes. Otto still derives its flight times from the release.

**Duplicate** opens a new unsaved routing populated with the original details. The copy starts with its own name, an unset default and a fresh source confirmation. Saving a route continues to enforce authorization, version conflicts and restricted-airspace validation in the existing API. The update uses the existing route records and dispatch snapshots. Per-flight SimBrief imports stay in Dispatch Flight.

[Searchable library](screenshots/otto-rot-01a/preferred-routings.png) · [Desktop map preview](screenshots/otto-rot-01a/preferred-route-map.png) · [Mobile dark-theme editor](screenshots/otto-rot-01a/preferred-route-mobile.png)

## Verification

The browser regression covers airport suggestions, editable names, required permission, optional duration display, aircraft filters, waypoint errors and reordering, stale map notices, duplication, routing lifecycle, mobile width and subsequent Otto dispatch. The backend regression checks all-aircraft and scoped default selection, stored minutes, read access, preview validation, restricted-airspace rejection and the existing archived-route dispatch snapshot.

## PAC Roadmap entry

**OTTO-ROT-01A · Preferred Routing workspace usability.** The draft improves route entry, fleet applicability, waypoint validation, previews and route discovery. The existing choice of defaults, permissions and flight planning rules remain in use. Owner review can use the screenshots and automated verification. The connected credentials do not expose the private PAC Roadmap. This entry is ready for the owner to post.
