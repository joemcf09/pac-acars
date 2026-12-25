/* ---------------- Flight planning, step 1: "Mission & aircraft" ----------------
   One screen for what used to be the Briefing and Aircraft tabs: the mission and its one rule that matters, the
   aircraft types with their range (and whether they reach the destination with the load), the tail at the station,
   a load bar, when to go, and a map with the chosen type's range from the departure airport. The Load sheet and
   SimBrief steps that follow are unchanged. */

function bookRule(m) {   // the one thing about this mission that changes how it's flown, if there is one
  const h = m.handling || {}, z = zoneFor(m);
  const deliver = Number(m.deliver_by) > 0 ? bookTime(m.deliver_by) : "";
  const items = [];
  if (m.urgent || m.aog_case) items.push(["red", m.aog_case ? "AOG recovery" : "Urgent", deliver ? `Deliver by ${deliver}` : "Time-critical: fly it as soon as you can"]);
  else if (deliver) items.push(["amber", "Deadline", `Deliver by ${deliver}`]);
  if (z?.level === "restricted") items.push(["red", "Restricted airspace", "Not authorized: it won't be credited"]);
  else if (z?.level === "caution") items.push(["amber", "Caution area", `Hazard pay${z.pct ? ` +${z.pct}%` : ""}`]);
  if (h.label && !/^Short-haul heavies · crated components$/.test(h.label)) items.push(["blue", h.label, (h.notes || [])[0] || ""]);
  if (!items.length) return "";
  return `<div class="bk-rules">${items.map(([tone, tag, text]) => `<div class="bk-rule"><span class="bk-tag ${tone}">${esc(tag)}</span>${text ? `<span>${esc(text)}</span>` : ""}</div>`).join("")}</div>`;
}
function bookTime(t) {
  return new Date(t * 1000).toLocaleString("en-US", { timeZone: "UTC", weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }) + "Z";
}
function bookReach(m, ac) {   // can this type fly the sector, and with how much of the load?
  const f = S.fleet[ac] || {}, dist = m.distance_nm || gcnm(m.origin, m.destination);
  const range = Number(f.range_nm) || 0, cap = Number(f.max_payload_lbs) || 0, load = Number(m.payload_lbs) || 0;
  return { range, cap, dist, tooFar: range > 0 && range < dist, partial: load > 0 && cap > 0 && cap < load };
}
function bookTypes(m) {
  if (m.charter) return `<p class="dp-lead">Charter aircraft: <b>${esc(S.fleet[m.aircraft[0]].name)}</b>. Change it in the charter form and rebuild.</p>${capacityNote(m, S.aircraft)}`;
  const limited = m.tour || m.rotation || m.types_only || m.category === "Checkride";
  const types = fleetOrder(m);
  const fits = types.filter(a => !bookReach(m, a).tooFar && !lockedByRank(m, a));
  const dist = m.distance_nm || gcnm(m.origin, m.destination);
  return `<p class="muted dp-sub">${limited ? "This flight is for the types listed here." : `${fits.length} of ${types.length} types reach ${esc(m.destination.icao)} (${fmt(dist)} nm)${m.payload_lbs ? ` with ${fmt(m.payload_lbs)} lb` : ""}. Starred types are the best fit for the load and airports.`}</p>
    <div class="bk-types" role="radiogroup" aria-label="Aircraft">${types.map(a => {
      const f = S.fleet[a], her = heritageFor(a), lock = lockedByRank(m, a) || (her.length && bookReach(m, a).tooFar), r = bookReach(m, a);
      const note = lockedByRank(m, a) ? `Unlocks at ${rankFor(her[0] || a)}` : r.tooFar ? `Too far: ${fmt(r.range)} nm range${her.length ? " (heritage aircraft can't plan a fuel stop)" : ""}`
        : her.length ? `Heritage: flown on a ${her.map(t => S.fleet[t].icao || t).join(" or ")} tail${r.partial ? `, carries ${fmt(r.cap)} lb` : ""}` : r.partial ? `Partial load: carries ${fmt(r.cap)} lb` : "";
      return `<label class="bk-type ${S.aircraft === a ? "on" : ""} ${lock || r.tooFar ? "dim" : ""}" title="${esc(note)}">
        <input type="radio" name="ac" value="${a}" ${S.aircraft === a ? "checked" : ""} ${lock ? "disabled" : ""}>
        <b>${esc(f.icao || a)}${(m.preferred_aircraft || m.aircraft).includes(a) ? " ★" : ""}${her.length ? ` <span class="bk-tag blue">heritage</span>` : ""}</b><small>${r.range ? `${fmt(r.range)} nm` : ""}${f.sim === "MSFS" ? " · MSFS" : f.sim === "X-Plane" ? " · X-Plane" : ""}</small>
        ${note ? `<em>${esc(note)}</em>` : ""}</label>`;
    }).join("")}</div>
    ${(() => { const r = bookReach(m, S.aircraft); return r.tooFar ? `<div class="notice" style="margin-bottom:10px">The ${esc(S.fleet[S.aircraft]?.name || S.aircraft)} reaches about ${fmt(r.range)} nm and ${esc(m.destination.icao)} is ${fmt(r.dist)} nm away. Plan a fuel stop in SimBrief or pick a longer-range type.</div>` : ""; })()}
    ${capacityNote(m, S.aircraft)}`;
}
function bookLoad(m) {
  if (!m.payload_lbs || m.training) return "";
  const r = bookReach(m, S.aircraft);
  if (!r.cap) return "";
  const pct = Math.min(100, Math.round(m.payload_lbs / r.cap * 100));
  return `<div class="bk-load"><div class="bk-loadh"><span>Weight-only fit <b>${pct}%</b>${r.partial ? ` <span class="bk-tag amber">partial load</span>` : ""}</span><span>${fmt(Math.min(m.payload_lbs, r.cap))} of ${fmt(r.cap)} lb</span></div>
    <div class="bk-bar"><i style="width:${pct}%"></i></div>
    <p class="muted bk-small">${esc(S.fleet[S.aircraft]?.name || S.aircraft)} · max payload ${fmt(r.cap)} lb. The Load sheet step checks weights, balance and fuel exactly.</p></div>`;
}
function bookTiming(m) {
  const now = Date.now() / 1000, block = (Number(m.target_block_min) || 0) * 60, rows = [];
  if (block) rows.push(["Leave now", `lands ≈ ${bookTime(now + block)}`]);
  if (Number(m.deliver_by) > 0) {
    const leaveBy = m.deliver_by - block;
    rows.push(["Arrive by", bookTime(m.deliver_by)]);
    if (block) rows.push(["Leave by", leaveBy > now ? bookTime(leaveBy) : "now: it's already tight"]);
  }
  if (m.expires && !m.urgent) rows.push(["On the board until", bookTime(m.expires)]);
  if (!rows.length) return "";
  const late = Number(m.deliver_by) > 0 && block && now + block > m.deliver_by;
  return `<div class="bk-time ${late ? "late" : ""}">${rows.map(([k, v]) => `<div><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join("")}</div>`;
}
function paneBook(m) {
  const ok = !dossierBlockers(m) && !S.booking;
  const recoveryPositioning = m.aog_case && !(S.airframes || []).some(a => !a.commercially_committed && a.status === "Available" && a.location === m.origin.icao && m.aircraft.includes(a.type))
    ? `<div class="notice"><b>Bring an aircraft to ${esc(m.origin.icao)} first.</b> The engineers and kit leave from this airport, but no suitable PAC tail is parked here. Choose a qualified type and an available tail below, then click <b>Fly it to ${esc(m.origin.icao)}</b>.</div>` : "";
  const ptail = partnerTail(m, S.aircraft);
  const poss = n => /s$/i.test(n) ? `${n}'` : `${n}'s`;
  const tail = m.contract ? `<div class="notice">You fly <b>${esc(poss(m.operator.name))}</b> ${ptail ? `<b>${esc(ptail)}</b>, one of their ${esc(S.fleet[S.aircraft]?.name || "")}s,` : "aircraft"} under callsign <b>${esc(m.operator.callsign)}</b> (${esc(m.id)}). No PAC airframe is used.</div>`
    : airframePicker(m, S.aircraft);
  const restricted = zoneFor(m)?.level === "restricted";
  const ready = ok && restricted ? `<p class="dp-ready" style="border-color:#c0262d;background:rgba(192,38,45,.07)"><b>You're qualified, but this flight isn't authorized.</b> You can still fly it, but it won't be credited (see the restricted airspace box).</p>`
    : ok && dossierAcReady(m) ? `<p class="dp-ready">Ready: no location, rating or rank blocker, and ${S.airframe ? `<b>${esc(S.airframe)}</b> is` : "an aircraft is"} available. Next, the load sheet; final checks run when you request the flight. <button type="button" class="linkish" onclick="openPilotGuide('${m.type_checkride || m.category === "Checkride" ? "checkride" : "cargo"}')">Step-by-step guide</button></p>` : "";
  const r = bookReach(m, S.aircraft);
  return `<div class="bk">
    <div class="bk-main">
      ${bookRule(m)}${gravelNote(m)}${missionCargoBrief(m)}
      <div id="zoneBrief" data-for="${esc(m.id)}">${zoneBriefing(m, null)}</div>
      ${m.rotation ? rotationStrip(m) : ""}${specialBoxes(m)}
      ${m.contract && m.operator?.logo ? `<div class="dp-operator"><img src="${esc(m.operator.logo)}" alt=""><span><b>${esc(m.operator.name)}</b> is short of a qualified captain: ${esc(m.shortage_reason || "crew shortage")}. PAC pilot hired to fill in.</span></div>` : ""}
      ${m.charter ? (S.charterWarnings || []).map(w => `<div class="notice">${esc(w)}</div>`).join("") : ""}
      ${S.booking?.dep_stand?.icao === m.origin.icao ? `<p class="muted" style="font-size:13px">PAC has you parked at stand <b>${esc(S.booking.dep_stand.stand)}</b> at ${esc(m.origin.icao)} (any stand is fine).</p>` : ""}
      ${S.booking ? "" : `<section class="bk-sec"><h3 class="dp-h"><span class="bk-n">1</span>Aircraft</h3>${recoveryPositioning}${bookTypes(m)}
        <h3 class="dp-h bk-h2">Tail</h3>${tail}</section>
      <section class="bk-sec"><h3 class="dp-h"><span class="bk-n">2</span>Load and timing</h3>${bookLoad(m)}${bookTiming(m)}</section>`}
      ${ready}
      <details class="dp-more"><summary>Weather at both ends</summary><div class="wx-panel" id="wxPanel"><span class="muted" style="font-size:13px">Loading live weather…</span></div></details>
      <details class="dp-more"><summary>PAC's economics <span class="muted">· what the company earns on this flight</span></summary><div id="econPanel"><span class="muted" style="font-size:13px">Estimating…</span></div></details>
      <details class="journey-help"><summary>Aircraft missing? Understand travel and ferry options</summary>${travelGuideHTML()}</details>
    </div>
    <aside class="bk-side"><div class="bk-map" id="bkMap" role="img" aria-label="Route ${esc(m.origin.icao)} to ${esc(m.destination.icao)}${r.range ? ` and the ${esc(S.fleet[S.aircraft]?.name || "")}'s ${fmt(r.range)} nm range` : ""}"></div>
      <div class="bk-legend"><span><i class="rt"></i>Route · ${fmt(r.dist)} nm</span>${r.range ? `<span><i class="rg"></i>${esc(S.fleet[S.aircraft]?.icao || S.aircraft)} range · ${fmt(r.range)} nm${r.tooFar ? " (short)" : ""}</span>` : ""}</div></aside>
  </div>`;
}
function bookRangeRing(o, nm) {   // {line, fill}: the ring at `nm` from o; when it encloses a pole, the fill closes along the map's edge
  const R = 3440.065, rad = x => x * Math.PI / 180, deg = x => x * 180 / Math.PI, d = nm / R, p1 = rad(o.lat), l1 = rad(o.lon);
  const north = o.lat + nm / 60 > 90, south = o.lat - nm / 60 < -90;
  const start = south ? 180 : 0;   // begin over the enclosed pole, so the seam falls off the map
  const pts = []; let prev = null, off = 0;
  for (let i = 0; i <= 120; i++) {
    const t = rad(start + i * 3), p2 = Math.asin(Math.sin(p1) * Math.cos(d) + Math.cos(p1) * Math.sin(d) * Math.cos(t));
    let lon = deg(l1 + Math.atan2(Math.sin(t) * Math.sin(d) * Math.cos(p1), Math.cos(d) - Math.sin(p1) * Math.sin(p2)));
    lon = ((lon + 540) % 360) - 180;
    if (prev !== null && Math.abs(lon + off - prev) > 180) off += lon + off < prev ? 360 : -360;
    pts.push([Math.max(-84, Math.min(84, deg(p2))), lon + off]); prev = lon + off;
  }
  const lons = pts.map(p => p[1]), shift = Math.round((o.lon - (Math.min(...lons) + Math.max(...lons)) / 2) / 360) * 360;
  if (shift) pts.forEach(p => { p[1] += shift; });   // keep the ring on the same copy of the world as the route
  const fill = pts.slice();
  if (north || south) { const lat = north ? 84 : -84; fill.push([lat, pts[pts.length - 1][1]], [lat, pts[0][1]]); }
  return { line: pts, fill };
}
function drawBookMap(m) {
  const el = $("#bkMap"); if (!el || !HAS_MAP) return;
  const dark = document.documentElement.dataset.theme === "dark" || document.body.classList.contains("dark");
  const map = makeBaseMap(el, { theme: dark ? "dark" : "light", style: S.settings.map_style === "dark" ? "light" : (S.settings.map_style || "light") }).map;
  S.bkMap = map;
  const r = bookReach(m, S.aircraft), o = m.origin, dst = m.destination, layers = [];
  if (r.range) {
    const ring = bookRangeRing(o, r.range), tone = r.tooFar ? "#B87900" : "#2D4F7C";
    layers.push(L.polygon(ring.fill, { stroke: false, fillColor: tone, fillOpacity: .07, interactive: false }).addTo(map));
    L.polyline(ring.line, { color: tone, weight: 2, dashArray: "6 5", interactive: false }).addTo(map);
  }
  const line = L.polyline(gcPath(o, dst), { color: "#C80000", weight: 3, interactive: false }).addTo(map);
  const west = ((dst.lon - o.lon + 540) % 360) - 180 < 0;   // label each end on its outer side so the two never overlap
  [[o, west ? "right" : "left"], [dst, west ? "left" : "right"]].forEach(([a, dir]) => L.circleMarker([a.lat, a.lon], { radius: 6, color: "#1E2126", weight: 2, fillColor: "#fff", fillOpacity: 1 })
    .bindTooltip(`${a.icao}${a.city ? " · " + esc(a.city) : ""}`, { permanent: true, direction: dir, className: "bk-lbl", offset: [dir === "left" ? -8 : 8, 0] }).addTo(map));
  const fit = line.getBounds().pad(r.dist < 400 ? 1.2 : 0.5);
  const current = currentView("missions");
  setTimeout(() => {
    if (!current() || !mapIsActive(map)) return;
    map.invalidateSize(); map.fitBounds(fit, { maxZoom: 7 });
  }, 30);
}
