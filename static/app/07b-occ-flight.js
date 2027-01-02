/* The dispatcher views share booking keys, read-only flight data and route layers. */
const OCC_FLIGHT_API = "/api/staff/hoppie/flight-context?";

function occFlightParams(flight, pilotParam = "pilot_id", bookingParam = "booking_at") {
  return new URLSearchParams({ [pilotParam]: flight.pilot_id, [bookingParam]: flight.booking_at });
}

function occMapControls() {
  return `<div class="occ-map-controls" role="group" aria-label="Flight map overlays">
    <label><input type="checkbox" data-occ-layer="planned" checked> Planned route</label>
    <label><input type="checkbox" data-occ-layer="actual" checked> Actual track</label>
    <label><input type="checkbox" data-occ-layer="labels" checked> Waypoint labels</label></div>`;
}

function occFlightActions(flight, onMap = false) {
  const release = flight.release_available ?
    `<a class="btn ghost small" href="/dispatch?${esc(occFlightParams(flight, "occ_pilot", "occ_booking"))}" target="_blank" rel="noopener">View dispatch release</a>` : "";
  const sky = flight.skyvector ? `<a class="btn ghost small" href="${esc(flight.skyvector.url)}" target="_blank" rel="noopener noreferrer">${flight.skyvector.imported ? "Open in SkyVector" : "SkyVector airport pair"} <span aria-hidden="true">↗</span></a>` : "";
  const map = onMap ? `<button class="btn ghost small" data-occ-conversation>Open flight conversation</button>
    ${flight.active ? '<button class="btn small" data-occ-message>Send company message</button>' : ""}` :
    '<button class="btn ghost small" data-occ-map>View flight map</button>';
  return `<div class="row occ-flight-actions">${map}${release}${sky}
    ${flight.route ? '<button class="btn ghost small" data-occ-copy>Copy route</button>' : ""}</div>`;
}

function wireOccFlightActions(root, flight) {
  const on = (attr, handler) => { const button = root.querySelector(`[data-occ-${attr}]`); if (button) button.onclick = handler; };
  on("map", () => openOccFlightMap(flight));
  on("conversation", () => launchOccConversation(flight));
  on("message", () => launchOccConversation(flight, true));
  on("copy", async () => {
    try { await navigator.clipboard.writeText(flight.route); toast("SimBrief route copied."); }
    catch (_) {
      let field = root.querySelector("[data-occ-copy-field]");
      if (!field) {
        field = document.createElement("textarea");
        field.dataset.occCopyField = "";
        field.readOnly = true;
        field.setAttribute("aria-label", "SimBrief route");
        field.value = flight.route;
        root.append(field);
      }
      field.focus();
      field.select();
    }
  });
}

function renderOccFlight(root, flight) {
  const withUnits = (n, units) => n == null ? null : `${n.toLocaleString()} ${units}`;
  const date = value => value ? new Date(value).toISOString().replace("T", " ").slice(0, 19) + "Z" : null;
  const release = flight.release_available
    ? flight.signed ? "Signed" : flight.release_amended ? "Amended · unsigned" : "Unsigned"
    : "Unavailable";
  const facts = [
    ["Pilot", [flight.pilot_name, flight.pilot_id].filter(Boolean).join(" · ")],
    ["Aircraft", [flight.aircraft, flight.registration].filter(Boolean).join(" · ")],
    ["Alternate", flight.alternate?.icao],
    ["Booked UTC", hccUtc(flight.booking_at)],
    ["Status", flight.status],
    ["Native tracking", { connected: "Connected", archived: "Archived", complete: "Completed", offline: "Offline or unknown" }[flight.native_tracking]],
    ["Communications", COMMS_TRANSPORTS[flight.preference]],
    ["Dispatch release", release],
    ["Cruise altitude", withUnits(flight.altitude, "ft")],
    ["Cruise TAS", withUnits(flight.speed, "kt")],
    ["Cost index", flight.cost_index],
    ["Planned block", withUnits(flight.block, "min")],
    ["Planned enroute", withUnits(flight.enroute, "min")],
    ["OFP generated UTC", date(flight.generated)],
  ];
  root.innerHTML = `<h3>${esc(flight.flight_number || "Flight booking")} ${flight.callsign ? "· " + esc(flight.callsign) : ""}
    <span class="muted">${esc(flight.departure?.icao || "—")} → ${esc(flight.destination?.icao || "—")}</span></h3>
    <dl class="occ-flight-facts">${facts.map(([label, value]) => `<div><dt>${label}</dt><dd>${esc(value ?? "Unavailable")}</dd></div>`).join("")}</dl>
    ${flight.route ? `<h4>Imported SimBrief planned route</h4><pre data-occ-route>${esc(flight.route)}</pre>` :
      `<p class="muted">${flight.ofp_available ? "The imported OFP has no route text." : "No flight plan available."}</p>`}
    ${occFlightActions(flight)}
    ${flight.route && flight.skyvector && !flight.skyvector.imported ? '<p class="muted occ-route-note">SkyVector opens the airport pair. Copy the saved route to enter it manually.</p>' : ""}`;
  wireOccFlightActions(root, flight);
}

function occPath(points, near) {
  const lines = [];
  let line = [];
  for (const point of [...(points || []), null]) {
    if (point) { line.push(point); continue; }
    if (!line.length) continue;
    const path = unwrap(line);
    const ref = path[path.length - 1][1];
    const shift = near == null ? 0 : 360 * Math.round((near - ref) / 360);
    lines.push(path.map(([lat, lon], i) => [lat, lon + shift, line[i][2]]));
    line = [];
  }
  return lines;
}

function occMapGeometry(flight, near) {
  const planned = occPath(flight.planned, near);
  const fixes = planned.flat();
  const direct = flight.route && flight.route.trim().split(/\s+/).every(token => ["DCT", flight.departure?.icao, flight.destination?.icao].includes(token.toUpperCase()));
  const route = fixes.length === 2 && !direct &&
    fixes[0][2] === flight.departure?.icao && fixes[1][2] === flight.destination?.icao ? [] : planned;
  const align = (apt, lon, color, kind) => {
    if (!apt?.position) return null;
    const [lat, x] = apt.position;
    return { lat, lon: x + (lon == null ? 0 : 360 * Math.round((lon - x) / 360)), label: apt.icao, color, kind };
  };
  const end = fixes[fixes.length - 1]?.[1] ?? near;
  const airports = [
    align(flight.departure, fixes[0]?.[1] ?? near, "#2475c4", "Departure"),
    align(flight.destination, end, "#168365", "Destination"),
    align(flight.alternate, end, "#8749a8", "Alternate"),
  ].filter(Boolean);
  const names = new Set(airports.map(airport => airport.label));
  return { route, airports, fixes: fixes.filter(fix => fix[2] && !names.has(fix[2])) };
}

function occVisibleLabels(fixes, project, width, height) {
  const cells = new Set();
  return fixes.filter(fix => {
    const { x, y } = project(fix);
    if (x < 0 || y < 0 || x > width || y > height) return false;
    const col = Math.floor(x / 74), row = Math.floor(y / 31);
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++)
      if (cells.has(`${col + dx}:${row + dy}`)) return false;
    cells.add(`${col}:${row}`);
    return true;
  });
}

function mountOccRoute(map, flight, options, near) {
  const geometry = occMapGeometry(flight, near);
  if (map.liveWorld) return mountWrappedOccRoute(map, flight, options, near, geometry);
  const plan = L.layerGroup().addTo(map), labels = L.layerGroup().addTo(map), actual = L.layerGroup().addTo(map);
  let track = flight.actual;
  geometry.airports.forEach(apt => L.circleMarker([apt.lat, apt.lon], { radius: apt.kind === "Alternate" ? 5 : 7,
    color: "#fff", weight: 1.5, fillColor: apt.color, fillOpacity: 1, className: "occ-airport" })
    .bindTooltip(`${esc(apt.label)} · ${apt.kind}`, { permanent: true, direction: "top", className: "apt-tip" }).addTo(plan));
  const drawLabels = () => {
    labels.clearLayers();
    if (!options.labels) return;
    const size = map.getSize();
    for (const [lat, lon, label] of occVisibleLabels(geometry.fixes, fix => map.latLngToContainerPoint(fix.slice(0, 2)), size.x, size.y)) {
      L.circleMarker([lat, lon], { radius: 2.5, color: "#2475c4", fillOpacity: 1 })
        .bindTooltip(esc(label), { permanent: true, direction: "top", className: "occ-waypoint" }).addTo(labels);
    }
  };
  const draw = () => {
    plan.eachLayer(layer => { if (layer.options.className === "occ-planned") plan.removeLayer(layer); });
    if (options.planned) for (const line of geometry.route) if (line.length > 1)
      L.polyline(line.map(point => point.slice(0, 2)), { color: "#2475c4", dashArray: "7 6", weight: 3,
        className: "occ-planned", interactive: false }).addTo(plan);
    actual.clearLayers();
    if (options.actual) for (const line of occPath(track, near)) if (line.length > 1)
      L.polyline(line.map(point => point.slice(0, 2)), { color: "#d4111e", weight: 3,
        className: "occ-actual", interactive: false }).addTo(actual);
    drawLabels();
  };
  map.on("moveend zoomend", drawLabels);
  draw();
  return {
    geometry, draw,
    updateTrack(points) {
      if (points === track) return;
      track = points;
      draw();
    },
    close() { map.off("moveend zoomend", drawLabels); plan.remove(); labels.remove(); actual.remove(); }
  };
}

function mountWrappedOccRoute(map, flight, options, near, geometry) {
  const airports = L.layerGroup().addTo(map), plan = L.layerGroup().addTo(map);
  const actual = L.layerGroup().addTo(map), labels = L.layerGroup().addTo(map);
  const airportCopies = worldCopyLayer(map, airports), planCopies = worldCopyLayer(map, plan), actualCopies = worldCopyLayer(map, actual);
  let track = flight.actual;
  airportCopies.replace(geometry.airports.map(apt => worldPoint(apt.lat, apt.lon, position =>
    L.circleMarker(position, { radius: apt.kind === "Alternate" ? 5 : 7, color: "#fff", weight: 1.5,
      fillColor: apt.color, fillOpacity: 1, className: "occ-airport" })
      .bindTooltip(`${esc(apt.label)} · ${apt.kind}`, { permanent: true, direction: "top", className: "apt-tip" }))));
  const drawLabels = () => {
    labels.clearLayers();
    if (!options.labels) return;
    const frame = map.liveWorld.frame(), size = map.getSize();
    const fixes = geometry.fixes.flatMap(([lat,lon,label]) => worldOffsets(lon,lon,frame).map(offset => [lat,lon+offset,label]));
    for (const [lat, lon, label] of occVisibleLabels(fixes, fix => map.latLngToContainerPoint(fix.slice(0, 2)), size.x, size.y))
      L.circleMarker([lat, lon], { radius: 2.5, color: "#2475c4", fillOpacity: 1 })
        .bindTooltip(esc(label), { permanent: true, direction: "top", className: "occ-waypoint" }).addTo(labels);
  };
  const drawActual = () => actualCopies.replace(options.actual ? occPath(track, near).filter(line => line.length > 1)
    .map(line => worldLine(line, path => L.polyline(path, { color:"#d4111e", weight:3, className:"occ-actual", interactive:false }))) : []);
  const draw = () => {
    planCopies.replace(options.planned ? geometry.route.filter(line => line.length > 1)
      .map(line => worldLine(line, path => L.polyline(path, { color:"#2475c4", dashArray:"7 6", weight:3,
        className:"occ-planned", interactive:false }))) : []);
    drawActual(); drawLabels();
  };
  map.on("moveend zoomend resize", drawLabels);
  draw();
  return { geometry, draw,
    updateTrack(points) { if (points !== track) { track = points; drawActual(); } },
    close() {
      map.off("moveend zoomend resize", drawLabels);
      airportCopies.close(); planCopies.close(); actualCopies.close();
      airports.remove(); plan.remove(); actual.remove(); labels.remove();
    }
  };
}

function wireOccMapControls(root, options, redraw) {
  root.querySelectorAll("[data-occ-layer]").forEach(box => {
    box.checked = options[box.dataset.occLayer];
    box.onchange = () => { options[box.dataset.occLayer] = box.checked; redraw(); };
  });
}

function openOccFlightMap(flight) {
  if (!HAS_MAP) { toast("The map is unavailable in this browser."); return; }
  if (flight.historical) {
    closeDetail();
    $("#detailTitle").textContent = `${flight.flight_number || "Flight"} · Historical flight map`;
    const replay = flight.replay.length > 2;
    $("#detailBody").innerHTML = `<div id="occHistory">
      ${occMapControls()}<div id="detailMap"></div>${replay ? replayMapControls() : ""}${occFlightActions(flight, true)}
      ${!flight.planned.some(Boolean) ? '<p class="muted">Planned route geometry is unavailable.</p>' : ""}
      ${!flight.actual.some(Boolean) ? '<p class="muted">Recorded track is unavailable.</p>' : ""}</div>`;
    detailDialog.showModal();
    const options = { planned: true, actual: true, labels: true };
    detailMap = createReplayMap();
    const near = flight.actual.filter(Boolean).at(-1)?.[1];
    const layer = mountOccRoute(detailMap, replay ? { ...flight, actual: [] } : flight, options, near);
    detailMap.once("unload", layer.close);
    const replayTrack = replay ? L.layerGroup().addTo(detailMap) : null;
    if (replay) setupReplay(detailMap, flight.replay, [], replayTrack, near);
    wireOccMapControls($("#occHistory"), options, () => {
      if (replayTrack) {
        if (options.actual) replayTrack.addTo(detailMap);
        else replayTrack.remove();
      }
      layer.draw();
    });
    wireOccFlightActions($("#occHistory"), flight);
    const points = [...occPath(flight.actual, flight.actual.filter(Boolean).at(-1)?.[1]).flat(), ...layer.geometry.route.flat(),
      ...layer.geometry.airports.map(apt => [apt.lat, apt.lon])];
    if (points.length) detailMap.fitBounds(points.map(p => p.slice(0, 2)), { padding: [35, 35], maxZoom: 8 });
    resizeMapSoon(detailMap, 80, () => detailDialog.open);
    return;
  }
  S.occMapLaunch = flight;
  show("live");
}

function liveFlightKey(flight) {
  return flight.automated ? "otto:" + flight.id : hccBooking(flight) || flight.pilot_id || flight.flight;
}

function clearOccLiveSelection() {
  const current = S.live?.occ;
  if (current) {
    current.controller.abort();
    current.layer?.close();
    S.live.occ = null;
  }
  const panel = $("#occLiveDetails");
  if (panel) { panel.hidden = true; panel.replaceChildren(); }
}

function selectLiveFlight(flight, { toggle = false, poll = true } = {}) {
  const live = S.live, key = liveFlightKey(flight);
  const deselect = toggle && live.sel === key;
  clearOccLiveSelection();
  live.sel = deselect ? null : key;
  if (flight.automated) { renderLiveFlights(); return; }
  if (!deselect && hasCap("hoppie_comms") && hccBooking(flight)) {
    const panel = $("#occLiveDetails"), controller = new AbortController();
    const selected = live.occ = { key, controller, options: { planned: true, actual: true, labels: true }, focus: true };
    panel.hidden = false;
    panel.textContent = "Loading flight context…";
    api(OCC_FLIGHT_API + occFlightParams(flight), { signal: controller.signal, cache: "no-store" }).then(data => {
      if (controller.signal.aborted || live.occ !== selected) return;
      selected.data = data;
      const f = live.flights?.find(row => liveFlightKey(row) === key);
      selected.near = f?.lon ?? data.actual.filter(Boolean).at(-1)?.[1] ?? data.planned.filter(Boolean).at(-1)?.[1];
      selected.layer = mountOccRoute(live.base.map, data, selected.options, selected.near);
      if (f?.track?.length) selected.layer.updateTrack(f.track);
      panel.innerHTML = `<h3>${esc(data.flight_number || "Flight booking")}</h3>
        <p class="muted">${esc(data.departure?.icao || "—")} → ${esc(data.destination?.icao || "—")} · ${esc(data.pilot_id)}</p>
        <p class="muted" id="occLivePosition" ${f ? "hidden" : ""}>Looking for the current aircraft position…</p>
        ${occMapControls()}${occFlightActions(data, true)}
        ${!selected.layer.geometry.route.some(line => line.length > 1) ? '<p class="muted">Planned route geometry is unavailable.</p>' : ""}`;
      wireOccMapControls(panel, selected.options, () => { selected.layer.draw(); globeSync(); });
      wireOccFlightActions(panel, data);
      if (selected.positionChecked) syncOccLiveSelection(live.flights);
      globeSync();
    }).catch(error => {
      if (!controller.signal.aborted) panel.textContent = error.message;
    });
  }
  if (!deselect && Number.isFinite(flight.lat) && Number.isFinite(flight.lon)) liveFocus(flight.lat, flight.lon, 5);
  if (poll) pollLive();
}

function syncOccLiveSelection(flights) {
  const live = S.live, selected = live.occ;
  if (!selected || !hasCap("hoppie_comms")) {
    if (selected) clearOccLiveSelection();
    return;
  }
  selected.positionChecked = true;
  const f = flights.find(flight => liveFlightKey(flight) === selected.key);
  const position = $("#occLivePosition");
  if (position) {
    position.hidden = !!f;
    position.textContent = "Current aircraft position is unavailable.";
  }
  if (!f) {
    if (selected.focus && selected.layer && !selected.fittedRoute) {
      selected.fittedRoute = true;
      const { route, airports } = selected.layer.geometry;
      const actual = occPath(selected.data.actual, selected.near).flat();
      const bounds = [...route.flat(), ...actual, ...airports.map(a => [a.lat, a.lon])];
      liveFit(bounds.map(p => p.slice(0, 2)), { animate: false });
    }
    return;
  }
  if (selected.focus) {
    liveFocus(f.lat, f.lon, 5, { animate: false });
    selected.focus = false;
  }
  if (!live.base.map.liveWorld && selected.layer && selected.near != null && Math.abs(f.lon - selected.near) > 180) {
    selected.layer.close();
    selected.near = f.lon;
    selected.layer = mountOccRoute(live.base.map, selected.data, selected.options, f.lon);
  }
  selected.layer?.updateTrack(f.track?.length ? f.track : selected.data.actual);
}

function syncOccGlobe(map, globe, selected) {
  const data = selected?.data;
  const geometry = data ? occMapGeometry(data, selected.near) : null;
  map.getSource("occ-planned")?.setData({ type: "FeatureCollection",
    features: selected?.options.planned && geometry ? geometry.route.filter(line => line.length > 1).map(line => ({
      type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: line.map(([lat, lon]) => [lon, lat]) }
    })) : [] });
  const current = S.live.flights?.some(flight => liveFlightKey(flight) === selected?.key);
  map.getSource("occ-saved-track")?.setData({ type: "FeatureCollection",
    features: selected?.options.actual && data && !current ? occPath(data.actual).filter(line => line.length > 1).map(line => ({
      type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: line.map(([lat, lon]) => [lon, lat]) }
    })) : [] });
  if (!geometry) return;
  const marker = (lat, lon, label, kind) => {
    const element = document.createElement("span");
    element.className = kind === "Waypoint" ? "occ-waypoint" : "occ-globe-airport";
    element.textContent = label;
    element.title = kind;
    element.dataset.kind = kind;
    globe.markers.push(new maplibregl.Marker({ element }).setLngLat([lon, lat]).addTo(map));
  };
  for (const apt of geometry.airports) marker(apt.lat, apt.lon, apt.label, apt.kind);
  if (selected.options.labels) {
    const canvas = map.getCanvas();
    const fixes = occVisibleLabels(geometry.fixes, fix => map.project([fix[1], fix[0]]), canvas.clientWidth, canvas.clientHeight);
    for (const [lat, lon, label] of fixes) marker(lat, lon, label, "Waypoint");
  }
}
