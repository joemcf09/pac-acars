# Live Map: Pacific / Atlantic world wrapping

The Flat map uses the same longitude-copy and circular-fit approach introduced in
Airline Planning Studio (`e641680`, *Wrap global basemaps and planning overlays
across the antimeridian*). Pilots can pan across the date line in either direction
without the map or the rendered positions snapping back to the first world.

## Pilot and dispatcher use

- **Center map → Pacific-centered world** puts the Pacific in the middle of the
  view. Atlantic-centered world places the Atlantic in the middle instead.
- **Fit active flights** fits the shortest circular extent of the visible flights.
  **Fit parked fleet** does the same for the filtered fleet's station locations.
- Select a flight or parked station from any map copy. The map focuses the copy
  nearest the current view. Counts, filters, links, and details still refer to
  the original flight or station, never to a duplicate aircraft.
- The flat viewport is remembered on this browser per pilot (or for a guest).
  **Reset view** clears that preference and restores the original default/automatic
  initial fit. The 3D Globe, other PAC maps, and ACARS APIs are unchanged.

## Acceptance on staging

1. Open Live Map in Flat mode. Center the Pacific, then drag east and west across
   the date line several times. Verify geography, human and Otto markers, red
   tracks, selected destination lines, and parked station badges stay aligned.
2. Test an Anchorage–East Asia flight crossing the date line, including a live
   position refresh. Select the aircraft from either world copy; verify details,
   one logical flight-list entry, and no across-the-world track segment.
3. Enable Day / night and any configured conflict zones. Repeat the drag with
   online tiles and with offline fallback; verify fills and tooltips wrap too.
4. For an OCC selection or an Otto flight with a released route, verify planned
   and actual lines, endpoint markers, and waypoint labels after panning. Toggle
   the existing OCC overlay controls and clear the selection.
5. Try Fit active flights and Fit parked fleet with locations either side of
   the date line. Switch between Flat and Globe, reload the Flat map, and reset
   the viewport. Verify the pilot/guest visibility rules remain unchanged.

Regression coverage: `test_live_world_wrap_browser.py`, the existing parked
fleet browser regression, and the Live Map, airspace, and conflict-zone backend
tests. No schema change, ACARS client upgrade, or activation setting is required.
