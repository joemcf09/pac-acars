/* Navigation reference layers for the Otto routing preview. */
function ottoNavigationLabel(point, sources = []) {
  const source = sources.find(item => item.source === point.source);
  return [point.ident, point.kind, [point.lat.toFixed(3), point.lon.toFixed(3)].join(", "),
    point.region, point.frequency ? `${point.frequency} kHz` : "",
    source ? [source.name, source.version, source.effective_date || source.cycle].filter(Boolean).join(" ") : point.source
  ].filter(Boolean).join(" · ");
}

function makeOttoNavigationMap(host, style = S.settings.map_style || "dark") {
  // Routing previews can be replaced or closed while a move is queued.
  return makeBaseMap(host,{theme:"dark",style,zoomAnimation:false}).map;
}

function ottoNavigationMap(map, controls, status, route, resolution, appendPoint, pickCandidate) {
  const center = points => (Math.min(...points.map(p => p[1])) + Math.max(...points.map(p => p[1]))) / 2;
  const align = (lon, near) => lon + 360 * Math.round((near-lon)/360);
  const airport = p => ({lat:p[0],lon:p[1]});
  const waypoints = unwrap(route.points);
  const line = unwrap(route.points.slice(1).flatMap((point,i) =>
    gfArc(airport(route.points[i]),airport(point),Math.min(32,Math.max(2, Math.ceil(
      (point[4] - route.points[i][4]) / 75) || 16))).slice(i ? 1 : 0)));
  const selected = L.layerGroup().addTo(map);
  L.polyline(line,{color:"#38c7df",weight:3}).addTo(selected);
  let startAt = 1;
  for (const airway of resolution?.elements.filter(item => item.expansion) || []) {
    const names = airway.expansion;
    const first = route.points.findIndex((point,i) => i >= startAt && point[2] === names[0] &&
      names.every((name,j) => route.points[i+j]?.[2] === name));
    if (first < 0) continue;
    startAt = first + names.length - 1;
    const arc = unwrap(route.points.slice(first+1,first+names.length).flatMap((point,i) =>
      gfArc(airport(route.points[first+i]),airport(point),12)));
    const shift = align(arc[0][1],waypoints[first][1])-arc[0][1];
    L.polyline(arc.map(([lat,lon]) => [lat,lon+shift]),{color:"#bb9cff",weight:4,dashArray:"5 4"})
      .bindTooltip(esc(airway.token),{sticky:true}).addTo(selected);
  }
  if (line.length > 2) {
    const i = Math.floor(line.length/2), from = line[i-1], to = line[i];
    const heading = Math.atan2((to[1]-from[1])*Math.cos(to[0]*Math.PI/180),to[0]-from[0])*180/Math.PI;
    const angle = Number.isFinite(heading) ? heading : 0;
    L.marker(to,{interactive:false,icon:L.divIcon({className:"otto-nav-arrow",
      html:`<span style="transform:rotate(${angle}deg)">▲</span>`,iconSize:[16,16]})}).addTo(selected);
  }
  const markers = L.layerGroup().addTo(map);
  waypoints.forEach((point,i) => {
    const endpoint = i === 0 || i === waypoints.length-1;
    L.circleMarker(point,{radius:endpoint ? 7 : 4,color:endpoint ? "#f5b74e" : "#38c7df"})
      .bindTooltip(esc(route.points[i][2]),{permanent:endpoint,direction:"top"}).addTo(markers);
  });
  const procedures = L.layerGroup().addTo(map);
  for (const item of resolution?.elements.filter(e => e.kind==="procedure") || []) {
    for (const ring of item.segments || []) {
      if (ring.length<2) continue;
      const points = unwrap(ring), offset = align(points[0][1],center(waypoints))-points[0][1];
      L.polyline(points.map(([lat,lon]) => [lat,lon+offset]),{color:"#ffb763",weight:4,
        dashArray:item.status==="resolved" ? undefined : "2 6"})
        .bindTooltip(esc(`${item.stage} ${item.token}${item.status==="resolved" ? "" : " · partial geometry"}`)).addTo(procedures);
    }
  }
  const comparison = L.layerGroup();
  L.polyline(unwrap(gfArc(airport(route.points[0]),airport(route.points.at(-1)))),
    {color:"#c0c8d2",dashArray:"5 6",weight:2}).addTo(comparison);
  const candidates = L.layerGroup().addTo(map);
  resolution?.elements.filter(item => item.kind==="waypoint" && item.status === "ambiguous").forEach(item => item.candidates.forEach(p => {
    const marker = L.circleMarker([p.lat,align(p.lon,center(waypoints))],{color:"#ffa14b",radius:6});
    marker.bindTooltip(esc(ottoNavigationLabel(p,resolution.dataset.sources)));
    if (appendPoint) marker.on("click",() => pickCandidate(item.index,p.id));
    marker.addTo(candidates);
  }));
  map.fitBounds(line.length ? line : waypoints, {padding:[22,26],maxZoom:7,animate:false});
  observeMapSize(map);
  addZoneOverlay(map);
  controls.replaceChildren();
  const toggles = [
    ["Selected route", selected],["Route waypoints",markers],
    ["Great-circle comparison",comparison],["Nearby fixes",L.layerGroup(),"fix"],
    ["Radio navaids",L.layerGroup(),"navaid"],["High airways",L.layerGroup(),"high"],["Low airways",L.layerGroup(),"low"],
    ["FIR boundaries",L.layerGroup(),"fir"]
  ];
  if (procedures.getLayers().length) toggles.push(["SID and STAR geometry",procedures]);
  if (candidates.getLayers().length) toggles.push(["Ambiguous candidates",candidates]);
  let ticket = 0, timer, sourceVersion;
  const cache = new Map();
  const mapPath = OTTO_API + "/navigation";
  const normalize = lon => (lon+540)%360-180;
  status.textContent = resolution ?
    `Flight simulation · ${resolution.dataset.name} · ${resolution.dataset.mixed ? "mixed ages" :
      resolution.dataset.cycle || resolution.dataset.sources[0]?.effective_date || "date unavailable"}` : "Flight simulation";
  function queueRefresh() {
    ++ticket;
    clearTimeout(timer);
    timer = setTimeout(refresh,180);
  }
  function refresh() {
    if (!mapIsActive(map)) return;
    const current = ticket, zoom = map.getZoom(), bounds = map.getBounds();
    for (const [,layer,kind] of toggles) {
      if (!kind || !map.hasLayer(layer)) continue;
      layer.clearLayers();
      if (zoom < (kind === "fix" ? 8 : kind === "navaid" ? 7 : 5)) {
        status.textContent = "Flight simulation · Zoom in to see nearby references.";
        continue;
      }
      const query = new URLSearchParams({lookup:"viewport",kind,zoom,
        south:Math.max(-90,Math.floor(bounds.getSouth()*10)/10),
        north:Math.min(90,Math.ceil(bounds.getNorth()*10)/10),
        west:normalize(Math.floor(bounds.getWest()*10)/10),
        east:normalize(Math.ceil(bounds.getEast()*10)/10)});
      const key = query.toString();
      let found = cache.get(key);
      if (!found || Date.now()-found.at > 15000) {
        found = {at:Date.now(),promise:api(mapPath + "?" + key)};
        if (cache.size >= 24) cache.delete(cache.keys().next().value);
        cache.set(key,found);
      }
      found.promise.then(result => {
        if (current !== ticket || !mapIsActive(map) || !map.hasLayer(layer)) return;
        if (sourceVersion && sourceVersion !== result.version) {
          cache.clear();
          toggles.filter(item => item[2]).forEach(item => item[1].clearLayers());
          sourceVersion = result.version;
          queueRefresh();
          return;
        }
        sourceVersion = result.version;
        status.textContent = "Flight simulation · " + result.sources.map(source =>
          [source.name,source.version,source.effective_date || source.cycle,source.coverage].filter(Boolean).join(" · ")).join(" / ") +
          (result.sources.length > 1 ? " · Mixed sources and effective dates" : "");
        if (kind === "fir" && !result.features.length) status.textContent += " · No authorized FIR lines in this view";
        result.features.forEach(p => {
          const near = map.getCenter().lng;
          if (kind === "fir") {
            L.polyline(p.points.map(([lat,lon]) => [lat,align(lon,near)]),{color:"#f29bcc",dashArray:"2 5",weight:2})
              .bindTooltip(esc([p.ident,p.name,p.source].filter(Boolean).join(" · "))).addTo(layer);
          } else if (kind === "high" || kind === "low") {
            const arc = unwrap(gfArc({lat:p.lat1,lon:align(p.lon1,near)},{lat:p.lat2,lon:p.lon2},12));
            const source = result.sources.find(s => s.source === p.source);
            L.polyline(arc,{color:kind === "high" ? "#bb9cff" : "#6cdcaa",
              weight:2,dashArray:kind === "low" ? "5 4" : undefined})
              .bindTooltip(esc(`${p.name} · ${p.entry} ${p.direction === "N" ? "↔" : p.direction === "F" ? "→" : "←"} ${p.exit}`),{sticky:true})
              .bindPopup(esc([p.name,p.entry,p.exit,source?.name,source?.version,source?.effective_date || source?.cycle,
                p.bottom == null ? "" : `Base ${p.bottom} ft`,p.top == null ? "" : `Top ${p.top} ft`].filter(Boolean).join(" · "))).addTo(layer);
          } else {
            const glyph = kind === "fix" ? "△" : "⬡";
            const marker = L.marker([p.lat,align(p.lon,near)],{icon:L.divIcon({
              className:`otto-nav-marker otto-nav-${kind}`,html:glyph,iconSize:[16,16],iconAnchor:[8,8]
            })}).bindTooltip(esc(p.ident),{permanent:zoom>=11 && result.features.length<=35,direction:"top"});
            const popup = document.createElement("div");
            popup.textContent = ottoNavigationLabel(p,result.sources);
            if (appendPoint) {
              const button = document.createElement("button");
              button.type = "button";
              button.className = "btn ghost small";
              button.textContent = "Add to route";
              button.onclick = () => { appendPoint(p.ident); marker.closePopup(); };
              popup.append(document.createElement("br"),button);
            }
            marker.bindPopup(popup).addTo(layer);
          }
        });
      }).catch(error => {
        cache.delete(key);
        if (current === ticket && mapIsActive(map)) status.textContent = error.message;
      });
    }
  }
  toggles.forEach(([name,layer]) => {
    const label = document.createElement("label"), input = document.createElement("input");
    label.className = "otto-routing-check";
    input.type = "checkbox";
    input.checked = map.hasLayer(layer);
    input.onchange = () => { if (input.checked) layer.addTo(map); else layer.remove(); queueRefresh(); };
    label.append(input,name);
    controls.append(label);
  });
  map.on("moveend zoomend",queueRefresh);
  map.once("unload",() => { ++ticket; clearTimeout(timer); });
}

function ottoOpenNavigationPreview(host, routing) {
  const dialog = document.createElement("dialog");
  dialog.className = "otto-dialog otto-routing-dialog";
  dialog.setAttribute("aria-label","Preferred route preview");
  dialog.innerHTML = `<div class="staff-page-bar"><h3>${esc(routing.name)} · ${fmt(Math.round(routing.distance_nm))} nm</h3>
    <button type="button" class="btn ghost small">Close</button></div>
    <p>${esc(routing.assessment?.text || "No applicable airspace advisory.")}</p>
    <div data-map-layers class="otto-header-actions"></div><p data-map-reference class="muted"></p>
    <div class="otto-route-map" role="region" aria-label="Preferred route map"></div>`;
  host.append(dialog);
  dialog.querySelector("button").onclick = () => dialog.close();
  dialog.showModal();
  const map = makeOttoNavigationMap(dialog.querySelector(".otto-route-map"));
  ottoNavigationMap(map,dialog.querySelector("[data-map-layers]"),dialog.querySelector("[data-map-reference]"),routing.route);
  dialog.onclose = () => { removeMap(map); dialog.remove(); };
}
