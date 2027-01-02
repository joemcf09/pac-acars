/* ---------------- Fleet ---------------- */
/* PAC's fleet divisions (Feeder, Mainline, Heavy, Heritage): the server labels each type */
const DIVISION_FALLBACK = [{ name: "PAC Feeder", short: "Feeder" }, { name: "PAC Mainline", short: "Mainline" }, { name: "PAC Heavy", short: "Heavy" }, { name: "PAC Heritage", short: "Heritage" }];
const divisions = () => (S.divisions && S.divisions.length ? S.divisions : DIVISION_FALLBACK);
const divOf = code => S.fleet?.[code]?.division || "";
const divShort = name => (divisions().find(d => d.name === name) || {}).short || String(name || "").replace(/^PAC\s+/, "");
const FLEET_ORDER = ["B738F", "B722F", "A306F", "MD11F", "A332F", "B77F", "B744F", "B748F", "B732F", "B733F", "B752F", "B763F", "B742F"];
const simTag = a => a?.sim && a.sim !== "MSFS" ? `<span class="tag ${a.sim === "X-Plane" ? "dark" : "grey"}" style="margin-left:6px">${esc(a.sim)}</span>` : "";
S.fleetSim = "All";
async function loadFleet() {
  const current = currentView("fleet");
  try {
    const r = await api("/api/fleet");
    if (!current()) return;
    S.fleet = Object.fromEntries(Object.entries(r.fleet).map(([code, profile]) =>
      [code, {...S.fleet[code], ...profile}]));
    S.fleetStats = r.stats; S.liveries = r.liveries || []; S.discordInvite = r.discord_invite || ""; S.liveryMaxMb = r.livery_max_mb;
    S.fleetCatalogue = r;
    renderFleet();
  } catch (e) { if (current()) toast(e.message); }
}
function fleetCodes(includeRetired = false) {
  const all = [...FLEET_ORDER.filter(k => S.fleet[k]), ...Object.keys(S.fleet).filter(k => !FLEET_ORDER.includes(k))];
  return includeRetired ? all : all.filter(k => !S.fleet[k].retired);
}
function aogBoard() {
  const list = (S.airframes || []).filter(a => a.aog && (S.me?.staff ||
    !a.aog.contractor && (S.urgent || []).some(mission => mission.id === a.aog.mission_id)));
  if (!list.length) return "";
  const when = t => t ? aviation.stamp(t) : "—";
  const step = (a, n) => { const st = a.aog.status === "repairing" ? 2 : 1; return n < st ? "done" : n === st ? "now" : ""; };
  return `<section class="aog-board" aria-label="Aircraft on ground">
    <h2>🔧 Aircraft on ground</h2>
    <p class="muted">Grounded away from maintenance. Fly the recovery mission to get the parts and engineers there: the aircraft returns to service when the repair is done.</p>
    ${list.map(a => { const g = a.aog, mission = (S.urgent || []).find(m => m.id === g.mission_id);
      const needsFerry = mission && !(S.airframes || []).some(f => !f.commercially_committed && f.status === "Available" && f.location === g.hub && mission.aircraft.includes(f.type));
      if (!S.me?.staff) return mission && !g.contractor ? `<div class="aog-card">
      <p><b>${esc(a.reg)}</b> · ${esc(g.station)} · ${esc(mission.title)}</p>
      <button class="btn small" onclick="flyMission('${esc(g.mission_id)}')">Plan recovery mission ${esc(g.mission_id)}</button></div>` : "";
    return `<div class="aog-card">
      <div class="aog-top"><b>${esc(a.reg)}</b> <span class="muted">${esc(S.fleet[a.type]?.name || a.type)} · at ${esc(g.station)}</span><span class="aog-title">${esc(g.title)}</span></div>
      <ol class="aog-steps"><li class="done">Grounded after ${esc(g.cause_flight || "its last flight")}</li>
        <li class="${step(a, 1)}">${g.status === "awaiting_parts" ? (g.contractor ? `Contractor flying ${fmt(g.weight_lbs)} lb of parts in, due ${when(g.parts_due)}` : `Waiting for ${fmt(g.weight_lbs)} lb of parts and the ${esc(g.team || "engineers")} from ${esc(g.hub)}`) : "Parts and engineers on site"}</li>
        <li class="${step(a, 2)}">${g.status === "repairing" ? `Repair under way, back in service about ${when(g.repair_until)}` : "Repair"}</li>
        <li>Back in service</li></ol>
      ${g.status === "awaiting_parts" && g.mission_id && !g.contractor ? `${needsFerry ? `<p class="muted"><b>Aircraft positioning needed at ${esc(g.hub)}.</b> Open the recovery plan, choose an available aircraft on the Aircraft step, and use <b>Fly it to ${esc(g.hub)}</b> to create a ferry charter. No matching job-board route is required.</p>` : ""}<button class="btn small" onclick="flyMission('${esc(g.mission_id)}')">Plan recovery mission ${esc(g.mission_id)} →</button>` : ""}
    </div>`; }).join("")}
  </section>`;
}
function fleetTurnaroundTime(row) {
  if (!row.ready_at) return "";
  const local = row.time_zone && aviation.zoned(row.ready_at, row.time_zone);
  return aviation.stamp(row.ready_at) + (local ? ` · ${local.day} ${local.clock} ${row.time_zone}` : "");
}

const fleetStatus = {available:"Available", turnaround:"Ground Turnaround", reserved:"Reserved / committed", maintenance:"Maintenance restricted",
  unavailable:"Unavailable", airborne:"In flight"};
const fleetStatusChoices = () => '<option value="">Any status</option>' + Object.entries(fleetStatus)
  .map(([key, label]) => `<option value="${key}">${label}</option>`).join("");
const fleetAirportName = (airport, code, city = false) => airport ?
  `${code} — ${(city && airport.city) || airport.name || airport.city}` : code;
const fleetMeasure = (number, unit) => number == null ? "—" : `${fmt(number)} ${unit}`;
const fleetIsHeritage = a => a.retired || a.heritage || a.division === "PAC Heritage";
const fleetSortWeight = a => Number.isFinite(a.mtow_lbs) && a.mtow_lbs > 0 ? a.mtow_lbs : Infinity;

function renderFleet() {
  const root = $("#fleetRoot"), current = S.fleetFilter || "all";
  const {fleet, active_counts: counts, cargo} = S.fleetCatalogue;
  const all = Object.keys(fleet).sort((a, b) => fleetSortWeight(fleet[a]) - fleetSortWeight(fleet[b]) ||
    (fleet[a].name || a).localeCompare(fleet[b].name || b) || a.localeCompare(b));
  const open = new Set([...root.querySelectorAll("details[data-fleet-detail][open]")].map(node => node.dataset.fleetDetail));
  const active = all.filter(code => counts[code] > 0 && !fleetIsHeritage(fleet[code]));
  const filters = {all:active, widebody:active.filter(code => cargo[code]?.body === "widebody"),
    narrowbody:active.filter(code => cargo[code]?.body === "narrowbody"),
    heritage:all.filter(code => fleetIsHeritage(fleet[code]))};
  const codes = filters[current].filter(k => (!S.fleetDiv || divOf(k) === S.fleetDiv) &&
    (S.fleetSim === "All" || (S.fleet[k].sim || "MSFS").includes(S.fleetSim)));
  const fleetSize = active.reduce((total, code) => total + counts[code], 0);
  root.innerHTML = `<header class="fleet-catalogue-header">
    <div><h1>PAC Fleet</h1><p class="muted">The Pagani Air Cargo freighter catalogue</p></div>
    <dl class="fleet-metrics"><div><dt>Active aircraft</dt><dd>${fmt(fleetSize)}</dd></div>
      <div><dt>Active types</dt><dd>${fmt(active.length)}</dd></div></dl>
    </header>
    <div class="fleet-catalogue-tools"><div class="filters" role="group" aria-label="Fleet categories">
      ${Object.entries({all:"All",widebody:"Widebody",narrowbody:"Narrowbody",heritage:"Heritage"})
        .map(([key, label]) => `<button class="chip" data-fleet-filter="${key}" aria-pressed="${current === key}">${label}</button>`).join("")}</div>
      <div class="fleet-catalogue-selects">
        <label>Division <select aria-label="Division" data-fleet-div><option value="">All</option>${divisions().map(division =>
          `<option value="${esc(division.name)}" ${S.fleetDiv === division.name ? "selected" : ""}>${esc(division.short)}</option>`).join("")}</select></label>
        <label>Simulator <select aria-label="Simulator" data-fleet-sim>${["All", "MSFS", "X-Plane"].map(sim =>
          `<option ${S.fleetSim === sim ? "selected" : ""}>${sim}</option>`).join("")}</select></label>
      </div></div>
    ${S.me ? aogBoard() : ""}
    <div class="fleet-catalogue-list">${codes.map(code => fleetSheet(code, open.has(code))).join("") ||
      '<p class="muted">No aircraft types match these filters.</p>'}</div>
    ${liveryCredits()}
    <dialog class="fleet-location-dialog" aria-labelledby="fleetLocationTitle"></dialog>`;
  root.querySelectorAll("[data-fleet-filter]").forEach(button => button.onclick = () => {
    S.fleetFilter = button.dataset.fleetFilter;
    renderFleet();
    root.querySelector('[data-fleet-filter][aria-pressed="true"]').focus();
  });
  for (const [selector, field] of [["[data-fleet-sim]", "fleetSim"], ["[data-fleet-div]", "fleetDiv"]]) {
    root.querySelector(selector).onchange = event => {
      S[field] = event.target.value;
      renderFleet();
      root.querySelector(selector).focus();
    };
  }
  root.querySelectorAll("[data-fleet-locations]").forEach(button => button.onclick = () => {
    if (S.me) openFleetLocations(root.querySelector("dialog"), button);
    else openSignIn("Sign in to view live fleet locations.");
  });
  root.querySelectorAll("[data-fleet-artwork]").forEach(img => img.addEventListener("error", () => {
    const picture = img.closest("picture"), source = picture.querySelector("source");
    if (source && img.currentSrc !== img.src) {
      source.remove();
      return;
    }
    if (picture.dataset.packaged) {
      img.src = picture.dataset.packaged;
      delete picture.dataset.packaged;
      return;
    }
    picture.hidden = true;
    picture.closest(".fleet-artwork").querySelector("[data-art-fallback]").hidden = false;
  }));
  root.querySelectorAll("[data-routes]").forEach(b => b.onclick = () => showFleetRoutes(b.dataset.routes));
  root.querySelectorAll("[data-charter]").forEach(b => b.onclick = () => {
    S.charterSpec = { ...(S.charterSpec || { origin: "", destination: "", payload_lbs: "", cargo: "General cargo", priority: "Standard", flight_number: "", _o: null, _d: null }), aircraft: b.dataset.charter };
    S.board = "charter"; S.selected = S.charterMission || null; show("missions");
  });
  root.querySelectorAll("[data-edit-ac]").forEach(button => button.onclick = () => {
    S.editingAc = button.dataset.editAc;
    renderFleet();
    $("#acEdit select").focus();
  });
  if (S.editingAc) bindFleetEdit(S.editingAc);
  bindLiveries(root);
}

function showFleetRoutes(code, origin = "") {
  Object.assign(S, {board:"network", acFilter:code, region:"All", netSearch:"", netFrom:origin, netTo:"", netLimit:40, selected:null});
  show("missions");
}

function fleetSheet(k, open) {
  const a = S.fleet[k], st = S.fleetStats?.[k] || {}, editing = S.editingAc === k;
  const art = S.fleetCatalogue.profile_artwork?.[k];
  const srcset = art ? [[art.small, 480], [art.medium, 960]].filter(([url]) => url).map(([url, width]) => `${url} ${width}w`).join(", ") : "";
  const count = S.fleetCatalogue.active_counts[k] || 0;
  const classification = a.retired ? (a.heritage_for?.length ? "Retired · Heritage" : "Retired") :
    (fleetIsHeritage(a) ? "Heritage" : "");
  const specs = [
    ["Max takeoff weight", fleetMeasure(a.mtow_lbs, "lb")], ["Cruise", fleetMeasure(a.cruise_ktas, "kt TAS")],
    ["Minimum runway", fleetMeasure(a.min_rwy_ft, "ft")], ["Usable cargo volume", fleetMeasure(a.usable_cargo_m3, "m³")],
    ["Engines", a.engines], ["Flight crew", a.crew], ["Main deck", a.main_deck], ["In service since", a.entered_service],
    ["Simulator", a.sim || "MSFS"], ["Compatible add-on", a.sim_model], ["SimBrief type", a.simbrief_type],
    ["Pilot rank", rankFor(k)]
  ].filter(([, value]) => value != null && value !== "");
  return `<article class="fleet-type" id="ac-${esc(k)}" data-fleet-code="${esc(k)}">
    <div class="fleet-type-top">
      <div class="fleet-artwork">
        ${art ? `<picture ${art.fallback ? `data-packaged="${esc(art.fallback.master)}"` : ""}>
          ${srcset ? `<source type="image/webp" srcset="${esc(srcset)}" sizes="(max-width: 690px) 100vw, (max-width: 1100px) 52vw, 640px">` : ""}
          <img data-fleet-artwork src="${esc(art.master)}" alt="${art.source === "custom" ? `Profile illustration of the ${esc(a.name)}` : `Illustration of the ${esc(a.name)} in PAC livery`}"
            width="1536" height="1024" loading="lazy" decoding="async"></picture>` : ""}
        <div data-art-fallback ${art ? "hidden" : ""}><span>${esc(k)}</span><small>Profile artwork unavailable</small></div>
      </div>
      <div class="fleet-type-info">
        <div class="fleet-type-id">${esc(k)}${a.icao && a.icao !== k ? " / " + esc(a.icao) : ""}
          ${classification ? `<span class="tag grey">${classification}</span>` : ""}</div>
        <h2>${esc(a.name)}</h2>
        ${a.role ? `<p class="muted">${esc(a.role)}</p>` : ""}
        <dl class="fleet-metrics">
          <div><dt>Active aircraft</dt><dd>${fmt(count)}</dd></div>
          <div><dt>Max payload</dt><dd>${fleetMeasure(a.max_payload_lbs, "lb")}</dd></div>
          <div><dt>Nominal range</dt><dd>${fleetMeasure(a.range_nm, "nm")}</dd></div>
        </dl>
        <button type="button" class="btn ghost small" data-fleet-locations="${esc(k)}"
          aria-label="Fleet Locations for ${esc(a.name)}">Fleet Locations</button>
      </div>
    </div>
    <details data-fleet-detail="${esc(k)}" ${open || editing ? "open" : ""}>
      <summary>Aircraft Details<span class="visually-hidden"> for ${esc(a.name)}</span></summary>
      <div class="fleet-detail-body">
        <div class="fleet-type-id">${esc(a.division || "PAC")}</div>
        ${a.description ? `<p>${esc(a.description)}</p>` : ""}
        <dl class="fleet-metrics fleet-specs">${specs.map(([label, value]) =>
          `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`).join("")}</dl>
        ${a.range_nm == null ? "" : '<p class="muted">Nominal range is a planning reference. Flight feasibility depends on usable fuel and weight.</p>'}
        ${fleetCargoDetails(k)}
        <div class="ac-actions">
          ${a.retired ? "" : `<button class="btn small" data-routes="${esc(k)}">See scheduled routes</button>
          <button class="btn ghost small" data-charter="${esc(k)}">Charter this aircraft</button>`}
          ${S.me?.staff ? `<button type="button" class="btn ghost small" data-edit-ac="${esc(k)}" ${editing ? "hidden" : ""}>Edit aircraft details</button>` : ""}
        </div>
        <dl class="fleet-metrics fleet-specs"><div><dt>PAC flights</dt><dd>${fmt(st.flights || 0)}</dd></div>
          <div><dt>Block hours</dt><dd>${esch(st.block_hours || 0)}</dd></div>
          <div><dt>Cargo flown</dt><dd>${fmt(st.cargo_lbs || 0)} lb</dd></div>
          <div><dt>Last flown</dt><dd>${aviation.date(st.last_flown)}</dd></div></dl>
        ${liverySection(k)}
      </div>
    ${editing ? `<form class="ac-edit" id="acEdit" autocomplete="off">
      <div class="field"><label for="ae_div">Division</label><select id="ae_div" name="division">${divisions().map(d => `<option ${d.name === a.division ? "selected" : ""}>${esc(d.name)}</option>`).join("")}</select></div>
      <div class="field"><label for="ae_role">Role</label><input id="ae_role" name="role" value="${esc(a.role || "")}"></div>
      <div class="field full"><label for="ae_desc">Description</label><textarea id="ae_desc" name="description" rows="4">${esc(a.description || "")}</textarea></div>
      <div class="field"><label for="ae_eng">Engines</label><input id="ae_eng" name="engines" value="${esc(a.engines || "")}"></div>
      <div class="field"><label for="ae_crew">Flight crew</label><input id="ae_crew" name="crew" value="${esc(a.crew || "")}"></div>
      <div class="field"><label for="ae_deck">Main deck</label><input id="ae_deck" name="main_deck" value="${esc(a.main_deck || "")}"></div>
      <div class="field"><label for="ae_sim">Simulator</label><select id="ae_sim" name="sim">${["MSFS", "X-Plane", "MSFS and X-Plane"].map(o => `<option ${o === (a.sim || "MSFS") ? "selected" : ""}>${o}</option>`).join("")}</select></div>
      <div class="field"><label for="ae_simmodel">Add-on aircraft</label><input id="ae_simmodel" name="sim_model" value="${esc(a.sim_model || "")}" placeholder="e.g. iniBuilds A300-600R(F)"></div>
      <div class="field full row">
        <label class="btn ghost small" for="ae_photo">Change photo</label><input type="file" id="ae_photo" accept="image/png,image/jpeg,image/webp" hidden>
        <button class="btn ghost small" type="button" id="ae_photo_reset">Use original photo</button>
        <span style="flex:1"></span>
        <button class="btn ghost" type="button" id="ae_cancel">Cancel</button>
        <button class="btn" type="submit">Save</button>
      </div>
    </form>` : ""}
    </details>
  </article>`;
}

function fleetCargoDetails(code) {
  const cargo = S.fleetCatalogue.cargo[code];
  if (!cargo) return "";
  return `<details class="fleet-cargo"><summary>Cargo and ULD configuration · ${cargo.main} main / ${cargo.lower} lower</summary>
    <div class="staff-table-scroll" tabindex="0" role="region" aria-label="ULD positions">
      <table class="staff-table"><thead><tr><th scope="col">Position</th><th scope="col">Compartment</th>
        <th scope="col">Supported ULD and maximum gross weight</th></tr></thead>
        <tbody>${cargo.positions.map(row => `<tr><th scope="row">${esc(row.position)}</th><td>${esc(row.compartment)}</td>
          <td>${row.equipment.map(unit => `${esc(unit.code)} · ${fleetMeasure(unit.limit, "lb")}`).join(" / ")}</td></tr>`).join("")}</tbody></table>
    </div></details>`;
}

function openFleetLocations(dialog, trigger) {
  const code = trigger.dataset.fleetLocations, name = S.fleet[code].name;
  dialog.innerHTML = `<header><h2 id="fleetLocationTitle">Fleet Locations · ${esc(name)}</h2>
    <button type="button" class="btn ghost small" data-close autofocus>Close</button></header>
    <div class="fleet-location-tools">
      <label>Airport or registration <input type="search" maxlength="80" data-fleet-search></label>
      <label>Availability <select aria-label="Availability" data-fleet-status>${fleetStatusChoices()}</select></label>
      <label>Sort by <select aria-label="Sort by" data-fleet-sort><option value="airport">Airport</option><option value="registration">Registration</option>
        <option value="status">Availability</option></select></label>
      <button type="button" class="btn ghost small" data-fleet-refresh>Refresh</button>
    </div><p role="status" data-fleet-feedback></p><div data-fleet-roster></div>`;
  const search = dialog.querySelector("[data-fleet-search]"), status = dialog.querySelector("[data-fleet-status]");
  const sort = dialog.querySelector("[data-fleet-sort]"), feedback = dialog.querySelector("[data-fleet-feedback]");
  const roster = dialog.querySelector("[data-fleet-roster]"), refresh = dialog.querySelector("[data-fleet-refresh]");
  let snapshot;
  function render() {
    if (!snapshot) return;
    const query = search.value.trim().toLowerCase(), {aircraft, airports} = snapshot;
    const rows = aircraft.filter(row => (!status.value || row.availability === status.value) &&
      [row.reg, row.location, airports[row.location]?.name, airports[row.location]?.city].join(" ").toLowerCase().includes(query));
    const order = {airport:row => row.location || "~", registration:row => row.reg, status:row => fleetStatus[row.availability]};
    const sorted = rows.sort((a, b) => order[sort.value](a).localeCompare(order[sort.value](b)) || a.reg.localeCompare(b.reg));
    const groups = {ground:sorted.filter(row => row.position === "ground"), airborne:sorted.filter(row => row.position === "airborne"),
      unknown:sorted.filter(row => row.position === "unknown")};
    roster.innerHTML = Object.entries({ground:"On the ground", airborne:"In flight", unknown:"Location unknown"})
      .filter(([key]) => groups[key].length).map(([key, title]) =>
        `<section><h3>${title} · ${groups[key].length}</h3>
          <div class="staff-table-scroll" role="region" tabindex="0" aria-label="${title}">
            <table class="staff-table"><thead><tr><th scope="col">Registration</th><th scope="col">Current airport</th><th scope="col">Status</th></tr></thead>
              <tbody>${groups[key].map(row => `<tr><th scope="row">${esc(row.reg)}
                  ${S.me?.staff ? `<button type="button" class="fleet-route-link" data-fleet-history="${esc(row.reg)}"
                    aria-label="Flight history for ${esc(row.reg)}">History</button>` : ""}</th>
                <td>${row.location ? `${esc(fleetAirportName(airports[row.location], row.location))}
                  <button type="button" class="fleet-route-link" data-fleet-route="${esc(row.location)}">View routes</button>` : "—"}</td>
                <td>${esc(fleetStatus[row.availability])}${row.ready_at ? `<small>Ready ${esc(fleetTurnaroundTime(row))}</small>` : ""}</td></tr>`).join("")}</tbody></table>
          </div></section>`).join("") || '<p>No aircraft match these filters.</p>';
    roster.querySelectorAll("[data-fleet-history]").forEach(button => button.onclick = () => {
      dialog.close();
      openAirframe(button.dataset.fleetHistory);
    });
    roster.querySelectorAll("[data-fleet-route]").forEach(button => button.onclick = () => {
      dialog.close();
      showFleetRoutes(code, button.dataset.fleetRoute);
    });
  }
  async function load() {
    refresh.disabled = true;
    feedback.textContent = "Loading current fleet locations…";
    try {
      const response = await api("/api/va/fleet-locations?" + new URLSearchParams({type:code}));
      if (!dialog.open || !dialog.isConnected || !roster.isConnected) return;
      snapshot = response;
      const rows = snapshot.aircraft;
      feedback.textContent = `${rows.length} aircraft · ${rows.filter(row => row.availability === "available").length} available · ${rows.filter(row => row.position === "airborne").length} in flight · Updated ${aviation.stamp(snapshot.refreshed_at)}`;
      render();
    } catch (error) {
      feedback.textContent = error.message;
      roster.replaceChildren();
      snapshot = null;
    } finally { refresh.disabled = false; }
  }
  search.oninput = status.onchange = sort.onchange = render;
  dialog.querySelector("[data-close]").onclick = () => dialog.close();
  dialog.onclose = () => { if (trigger.isConnected) trigger.focus(); };
  refresh.onclick = load;
  dialog.showModal();
  load();
}

function bindFleetEdit(k) {
  const f = $("#fleetRoot #acEdit"); if (!f) return;
  const current = currentView("fleet"), active = () => current() && f.isConnected;
  f.onsubmit = async e => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(f).entries());
    try { S.fleet[k] = await api("/api/fleet/" + k, { method: "POST", body }); if (active()) { S.editingAc = null; renderFleet(); } toast(`${S.fleet[k].name} saved.`); }
    catch (err) { toast(err.message); }
  };
  f.querySelector("#ae_cancel").onclick = () => { S.editingAc = null; renderFleet(); };
  f.querySelector("#ae_photo").onchange = async e => {
    const file = e.target.files[0]; if (!file) return;
    const fd = new FormData(); fd.append("photo", file);
    try {
      const res = await fetch(`/api/fleet/${k}/photo`, { method: "POST", body: fd }); const d = await res.json();
      if (!res.ok) throw new Error(d.error);
      S.fleet[k] = d; if (active()) renderFleet(); toast("Photo updated.");
    } catch (err) { toast(err.message); }
  };
  f.querySelector("#ae_photo_reset").onclick = async () => {
    try { S.fleet[k] = await api(`/api/fleet/${k}/photo`, { method: "DELETE" }); if (active()) renderFleet(); toast("Original photo restored."); }
    catch (e) { toast(e.message); }
  };
}

/* ---------------- Pilots: the roster and other pilots' profiles ---------------- */
function openPilot(pid) { S.pilotOpen = pid; show("pilots"); }

function crewRoomTabs(root, tab) {
  root.innerHTML = `<div class="profile-bar"><h1>Pilots &amp; Flight Log</h1></div>
    <div class="otto-tabs" role="tablist" aria-label="Crew room">
      ${[["roster", "Pilot Roster"], ["flight-log", "Flight Log"]].map(([key, label]) =>
        `<button type="button" class="btn ghost small" role="tab" id="crew-tab-${key}" data-crew-tab="${key}"
          aria-controls="crew-tab-content" aria-selected="${key === tab}" tabindex="${key === tab ? 0 : -1}">${label}</button>`).join("")}
    </div><section id="crew-tab-content" role="tabpanel" tabindex="0" data-crew-content aria-labelledby="crew-tab-${tab}"></section>`;
  root.querySelectorAll("[data-crew-tab]").forEach(button => button.onclick = () => {
    const next = button.dataset.crewTab;
    if (next === tab) return;
    S.crewTab = next;
    show(next === "flight-log" ? "pilots/flight-log" : "pilots");
    root.querySelector('[aria-selected="true"]')?.focus({preventScroll:true});
  });
  root.querySelector('[role="tablist"]').onkeydown = event => {
    const buttons = [...event.currentTarget.querySelectorAll('[role="tab"]')];
    const index = buttons.indexOf(event.target);
    if (index < 0 || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1 : (index + 1) % buttons.length;
    buttons[next].focus();
  };
  return root.querySelector("[data-crew-content]");
}

async function loadPilots(pid) {
  const root = $("#pilotsRoot"), current = currentView("pilots");
  S.pilotMap = removeMap(S.pilotMap);
  if (pid && S.me) return renderPilotPage(pid, current);
  if (pid) {
    root.innerHTML = '<div class="profile-bar"><h1>Pilot profile</h1></div><p>Sign in to view this pilot profile.</p><button type="button" class="btn ghost">Back to Pilots &amp; Flight Log</button>';
    root.querySelector("button").onclick = () => { S.pilotOpen = null; show("pilots"); };
    openSignIn(null, "pilots/" + pid);
    return;
  }
  const tab = S.crewTab || "roster", content = crewRoomTabs(root, tab);
  const member = !!S.me;
  const path = tab === "flight-log" ? "/api/public/roster?part=flights" :
    member ? "/api/pilots" : "/api/public/roster?part=pilots";
  content.innerHTML = '<p class="muted" role="status">Loading crew records…</p>';
  try {
    const result = await api(path);
    if (!current() || !content.isConnected) return;
    if (tab === "flight-log") renderCrewFlightLog(content, result);
    else {
      S.pilots = member ? result.pilots : result.pilots.map(p => ({...p, pilot_id:p.id, base:p.hub, status:"Active"}));
      renderRoster();
    }
  } catch (error) {
    if (current() && content.isConnected) content.textContent = error.message;
  }
}

function renderCrewFlightLog(root, result) {
  const state = S.crewFlightLog ||= {search:sessionStorage.getItem("pac-crew-flight-search") || "", page:1};
  const {flights, totals, callsign} = result;
  root.innerHTML = `<div class="ro-sum"><div><span>Active pilots</span><b>${fmt(totals.pilots)}</b></div>
    <div><span>Flights flown</span><b>${fmt(totals.flights)}</b></div>
    <div><span>Block hours</span><b>${fmt(Math.round(totals.hours))}</b></div>
    <div><span>Network callsign</span><b>${esc(callsign)} · PAGANI</b></div></div>
    <p class="muted">Latest ${flights.length} accepted pilot flights. On VATSIM and IVAO, PAC9613 files as ${esc(callsign)}9613, spoken “Pagani”.</p>
    <div class="staff-filters"><label>Search flights <input type="search" maxlength="80" value="${esc(state.search)}"
        placeholder="Flight, pilot, aircraft or airport"></label></div>
    <div class="table-wrap crew-table" tabindex="0" role="region" aria-label="Accepted flight results"><table class="ro-table"><thead><tr><th>Date (UTC)</th><th>Flight</th><th>Pilot</th>
      <th>From</th><th>To</th><th>Aircraft</th><th class="num">Block</th><th>Status</th></tr></thead>
      <tbody></tbody></table></div><div class="staff-table-pages" data-log-pages></div>`;
  function render() {
    const q = state.search.toLowerCase().trim(), size = 25;
    const found = flights.filter(f => [f.flight_number, f.pilot_id, f.pilot, f.dep, f.arr, f.aircraft].join(" ").toLowerCase().includes(q));
    const pages = Math.max(1, Math.ceil(found.length / size));
    state.page = Math.min(state.page, pages);
    root.querySelector("tbody").innerHTML = found.slice((state.page-1)*size,state.page*size).map(f =>
      `<tr><td>${new Date(f.filed_at*1000).toISOString().slice(0,10)}</td>
        <td>${f.own_report ? `<button class="otto-flight-link" type="button" data-crew-flight="${esc(f.own_report)}">${esc(f.flight_number)}</button>` : `<b>${esc(f.flight_number)}</b>`}</td>
        <td>${S.me && f.pilot_id ? `<a href="#pilots/${encodeURIComponent(f.pilot_id)}">${esc(f.pilot_id)}</a> · ` :
          f.pilot_id ? esc(f.pilot_id) + " · " : ""}${esc(f.pilot)}</td><td>${esc(f.dep)}</td><td>${esc(f.arr)}</td>
        <td title="${esc(f.aircraft_name)}">${esc(S.fleet?.[f.aircraft]?.icao || f.aircraft)}</td>
        <td class="num">${hm(f.block_min)}</td><td>${esc(f.status)}</td></tr>`).join("") ||
      '<tr><td colspan="8">No accepted flights match this search.</td></tr>';
    const pager = root.querySelector("[data-log-pages]");
    pager.innerHTML = `<span role="status">${found.length} flights · Page ${state.page} of ${pages}</span>
      ${pages > 1 ? `<button type="button" data-previous class="btn ghost small" ${state.page <= 1 ? "disabled" : ""}>Previous</button>
        <button type="button" data-next class="btn ghost small" ${state.page >= pages ? "disabled" : ""}>Next</button>` : ""}`;
    for (const [key, step] of [["previous", -1], ["next", 1]]) {
      const button = pager.querySelector("[data-" + key + "]");
      if (button) button.onclick = () => { state.page += step; render(); pager.querySelector("button:not(:disabled)")?.focus(); };
    }
    root.querySelectorAll("[data-crew-flight]").forEach(button => button.onclick = () => openDetail(button.dataset.crewFlight));
  }
  root.querySelector('input[type="search"]').oninput = event => {
    state.search = event.target.value;
    sessionStorage.setItem("pac-crew-flight-search", state.search);
    state.page = 1;
    render();
  };
  render();
}
const ROSTER_SORTS = [["hours", "Most hours"], ["flights", "Most flights"], ["recent", "Flown recently"], ["joined", "Newest"], ["id", "Pilot ID"]];
function renderRoster() {
  S.pilotQ ??= sessionStorage.getItem("pac-crew-roster-search") || "";
  const all = S.pilots || [], q = (S.pilotQ || "").trim().toLowerCase(), sort = S.pilotSort || "hours";
  const shown = all.filter(p => S.pilotInactive || p.status !== "Inactive")
    .filter(p => !q || [p.name, p.pilot_id, p.rank, p.base, p.location, p.country].join(" ").toLowerCase().includes(q));
  const by = { hours: (a, b) => b.hours - a.hours, flights: (a, b) => b.flights - a.flights, recent: (a, b) => (b.last_flight || 0) - (a.last_flight || 0),
               joined: (a, b) => (b.joined || 0) - (a.joined || 0), id: (a, b) => a.pilot_id.localeCompare(b.pilot_id) }[sort];
  shown.sort((a, b) => by(a, b) || a.pilot_id.localeCompare(b.pilot_id));
  const active = all.filter(p => p.status === "Active").length, hours = all.reduce((s, p) => s + (p.hours || 0), 0);
  const inactive = all.filter(p => p.status === "Inactive").length;
  const when = t => t ? new Date(t * 1000).toLocaleDateString("en-US", { day: "numeric", month: "short", year: "numeric" }) : "–";
  $("#pilotsRoot [data-crew-content]").innerHTML = `
  <p class="muted">${fmt(active)} active ${active === 1 ? "pilot" : "pilots"} · ${esch(hours)} hours between them</p>
  <div class="roster-tools">
    <input type="search" id="pilotQ" placeholder="Search by name, ID, rank or airport" value="${esc(S.pilotQ || "")}" aria-label="Search pilots">
    <div class="filters" role="group" aria-label="Sort pilots">${ROSTER_SORTS.map(([k, l]) => `<button class="chip" type="button" data-psort="${k}" aria-pressed="${sort === k}">${l}</button>`).join("")}</div>
    ${inactive ? `<label class="roster-inact"><input type="checkbox" id="pilotInact" ${S.pilotInactive ? "checked" : ""}> Show inactive (${inactive})</label>` : ""}
  </div>
  ${shown.length ? `<div class="table-wrap roster-wrap crew-table" tabindex="0" role="region" aria-label="Pilot roster results"><table class="roster-table">
    <thead><tr><th>Pilot</th><th>Rank</th><th class="num">Hours</th><th class="num">Flights</th>${S.me ? '<th class="num">Avg score</th>' : ""}<th>${S.me ? "Base" : "Hub"}</th>${S.me ? "<th>Now at</th><th>Last flight</th>" : ""}<th>Joined</th></tr></thead>
    <tbody>${shown.map(p => `<tr>
      <td><div class="roster-who"><img src="${esc(p.photo || "/static/pilot-photo-default.svg")}" alt="" loading="lazy"><div><b>${S.me ? `<a data-pilot-open="${esc(p.pilot_id)}" href="#pilots/${encodeURIComponent(p.pilot_id)}">${esc(p.name)}</a>` : esc(p.name)}</b>${p.staff ? ' <span class="tag dark">Staff</span>' : ""}<small>${esc(p.pilot_id)}${p.status !== "Active" ? " · " + esc(p.status) : ""}${p.country ? " · " + esc(p.country) : ""}</small></div></div></td>
      <td><div class="roster-rank">${rankImg(p.rank)}<span>${esc(p.rank)}</span></div></td>
      <td class="num">${esch(p.hours || 0)}</td><td class="num">${fmt(p.flights)}</td>${S.me ? `<td class="num">${p.avg_score ?? "–"}</td>` : ""}
      <td>${esc(p.base || "–")}</td>${S.me ? `<td>${esc(p.location || "–")}</td><td>${when(p.last_flight)}</td>` : ""}<td>${when(p.joined)}</td></tr>`).join("")}</tbody>
  </table></div>` : `<div class="empty">No pilots match “${esc(S.pilotQ || "")}”.</div>`}`;
  const qEl = $("#pilotQ");
  qEl.oninput = () => { S.pilotQ = qEl.value; sessionStorage.setItem("pac-crew-roster-search", S.pilotQ); const at = qEl.selectionStart; renderRoster(); const n = $("#pilotQ"); n.focus(); n.setSelectionRange(at, at); };
  document.querySelectorAll("[data-psort]").forEach(b => b.onclick = () => { S.pilotSort = b.dataset.psort; renderRoster(); $(`[data-psort="${S.pilotSort}"]`).focus(); });
  if ($("#pilotInact")) $("#pilotInact").onchange = e => { S.pilotInactive = e.target.checked; renderRoster(); };
}
async function renderPilotPage(pid, current) {
  const root = $("#pilotsRoot");
  root.innerHTML = `<div class="profile-bar"><h1>Pilot</h1></div><p class="muted">Loading…</p>`;
  let d; try { d = await api("/api/pilots/" + encodeURIComponent(pid)); }
  catch (e) { if (!current()) return; root.innerHTML = `<div class="profile-bar"><button class="btn ghost small" type="button" id="backRoster">← All pilots</button></div><p class="muted">${esc(e.message)}</p>`;
              root.querySelector("#backRoster").onclick = () => { S.pilotOpen = null; show("pilots"); }; return; }
  if (!current()) return;
  const p = d.profile, c = d.career, t = d.stats.totals, mine = d.you;
  const since = p.member_since ? new Date(p.member_since + "T00:00:00").toLocaleDateString("en-US", { day: "numeric", month: "long", year: "numeric" }) : "–";
  const ratings = [...new Map((p.type_ratings || []).filter(r => r.status !== "Inactive").map(r => [r.type, r])).values()];
  root.innerHTML = `
  <div class="profile-bar"><button class="btn ghost small" type="button" id="backRoster">← All pilots</button>
    <div class="row">${mine ? `<button class="btn ghost small" type="button" onclick="show('profile')">Edit my profile</button>` : ""}</div></div>
  <article class="crew-card">
    <div class="crew-photo">
      ${shopPortrait(p.flair, p.photo || "/static/pilot-photo-default.svg", p.name)}
      <div class="profile-rank-block">${c.rank ? rankImg(c.rank) : `<img class="wm" src="/static/pac-wordmark-white.png" alt="">`}<span class="profile-rank-caption">${esc(c.rank || p.rank || "PAC pilot")}</span><span class="profile-pilot-id">${esc(p.pilot_id)}</span></div>
    </div>
    <div class="crew-main">
      <div class="crew-rank">${esc(c.rank)} · ${esc(p.pilot_id)}${d.staff ? ' · <span class="tag dark">Staff</span>' : ""}${d.status !== "Active" ? ` · <span class="status-pill off">${esc(d.status)}</span>` : ""}</div>
      <h2 class="crew-name">${esc(p.name)}</h2>
      <div class="crew-title">${esc(p.title || "PAC line pilot")}</div>
      ${(p.roles || []).length ? `<div class="crew-roles">${p.roles.map(r => `<span class="role-chip">${esc(r)}</span>`).join("")}</div>` : ""}
      ${patchStrip(p.flair, 44)}${campaignPatchShelf(p.flair)}${publicShelf(p.flair)}
      ${p.bio ? `<p class="crew-bio">${esc(p.bio)}</p>` : ""}
      <div class="crew-facts">
        <div><span>Home base</span><b>${esc(p.base) || "–"}</b></div>
        <div><span>Now at</span><b>${esc(d.location) || "–"}</b></div>
        ${d.country ? `<div><span>Country</span><b>${esc(d.country)}</b></div>` : ""}
        <div><span>With Pagani Air Cargo since</span><b>${since}</b></div>
        <div><span>Total hours</span><b class="num">${esch(c.hours || 0)}</b></div>
        <div><span>Checkride</span><b>${esc(c.checkride || "Pending")}</b></div>
      </div>
      ${ratings.length ? `<div class="endorse"><span class="lbl">Type ratings</span>${ratings.map(r => `<b title="${esc(r.name)}">${esc(r.type)}</b>`).join("")}</div>` : ""}
    </div>
  </article>
  ${(S.me?.staff || mine) && (p.type_ratings || []).length ? `<section class="panel" style="margin:0 0 24px">
      <h2>Type ratings${mine ? "" : ' <span class="tag grey">Staff view</span>'}</h2>
      <p class="panel-sub">PAC hours come from accepted PIREPs on every aircraft in the rating's family (checkrides that didn't pass don't count). Recency counts PAC landings in the last 90 days.</p>
      <div class="table-wrap" style="border:0"><table class="ratings">
        <thead><tr><th>Type</th><th>Aircraft</th><th>Issued</th><th class="num">PAC hrs</th><th class="num">Prior hrs</th><th class="num">Total</th><th>Recency</th><th>Status</th></tr></thead>
        <tbody>${p.type_ratings.map(r => { const h = ratingHours(r, d.stats); return `<tr>
          <td><span class="rt-code">${esc(r.type)}</span></td>
          <td><div class="rt-name">${esc(r.name)}</div>${r.notes ? `<div class="rt-notes">${esc(r.notes)}</div>` : ""}</td>
          <td style="white-space:nowrap">${r.issued ? esc(r.issued) : "–"}</td>
          <td class="num">${esch(h.pac)}</td><td class="num">${esch(h.prior)}</td><td class="num"><b>${esch(h.total)}</b></td>
          <td>${recencyHtml(h, r)}</td>
          <td><span class="status-pill ${r.status === "Active" ? "" : "off"}">${esc(r.status || "Active")}</span></td></tr>`; }).join("")}</tbody></table></div>
    </section>` : ""}
  <section class="panel crewid-panel crewid-public">
    <h2>Crew badge</h2>
    <p class="panel-sub">${esc(p.name)}'s PAC airport identification. Click it to turn it over.</p>
    ${badgeHtml(p, c, d.staff, { own: mine })}
  </section>
  <div class="pilot-grid">
    <section class="panel">
      <h2>Career with PAC</h2>
      <div class="career">
        <div><span>Flights</span><b>${fmt(t.flights)}</b></div>
        <div><span>Block hours</span><b>${esch(t.block_hours || 0)}</b></div>
        <div><span>Cargo delivered</span><b>${fmt(t.cargo_lbs)} lb</b></div>
        <div><span>Distance flown</span><b>${fmt(t.distance_nm)} nm</b></div>
        <div><span>Average score</span><b>${t.avg_score ?? "–"}</b></div>
        <div><span>Best landing</span><b>${t.best_landing != null ? t.best_landing + " fpm" : "–"}</b></div>
        <div><span>Airports visited</span><b>${fmt(d.collection.airports)}</b></div>
        <div><span>Countries</span><b>${fmt(d.collection.countries)}</b></div>
      </div>
    </section>
    <section class="panel">
      <h2>Recent flights</h2>
      ${d.stats.recent.length ? `<ul class="recent pilot-recent">${d.stats.recent.map(r => `<li ${S.me?.staff || mine ? `data-pirep-open="${r.id}" tabindex="0" class="clickable"` : ""}>
          <b>${esc(r.flight_number)}</b><span>${esc(r.dep)} – ${esc(r.arr)} · ${esc(S.fleet[r.aircraft]?.icao || r.aircraft)}<small>${new Date(r.filed_at * 1000).toLocaleDateString("en-US", { day: "numeric", month: "short" })}${r.landing_rate != null ? ` · ${r.landing_rate} fpm` : ""}</small></span>
          <span class="grade-chip g-${esc(r.grade || "")}">${esc(r.grade || "–")}</span></li>`).join("")}</ul>`
        : `<p class="panel-sub" style="padding-bottom:16px">No flights filed yet.</p>`}
    </section>
    <section class="panel">
      <h2>Awards</h2>
      ${d.awards.length ? `<ul class="pilot-awards">${d.awards.map(a => `<li>${a.artwork ? earnedBadgeArtwork(a) : ""}<div><b>${esc(a.name)}</b><span>${esc(a.description)}</span>${a.kind === "relief" ? reliefPatchDetails(a) : ""}</div></li>`).join("")}</ul>`
        : `<p class="panel-sub" style="padding-bottom:16px">No awards yet.</p>`}
    </section>
  </div>
  <section class="panel" style="margin-top:24px">
    <h2>Where ${mine ? "you've" : esc(p.name.split(" ")[0]) + " has"} flown</h2>
    <p class="panel-sub">${fmt(d.collection.airports)} airports in ${fmt(d.collection.countries)} ${d.collection.countries === 1 ? "country" : "countries"}.</p>
    <div class="stats-map pilot-map" id="pilotMap"></div>
  </section>`;
  root.querySelector("#backRoster").onclick = () => { S.pilotOpen = null; show("pilots"); };
  wireBadge();
  root.querySelectorAll("[data-pirep-open]").forEach(li => {
    li.onclick = () => openDetail(+li.dataset.pirepOpen);
    li.onkeydown = e => { if (e.key === "Enter") openDetail(+li.dataset.pirepOpen); };
  });
  if (HAS_MAP) {
    const m = S.pilotMap = makeBaseMap($("#pilotMap"), { theme: document.documentElement.dataset.theme === "dark" ? "dark" : "light" }).map;
    const wrap = (a, b) => { const lon = b[1] - a[1] > 180 ? b[1] - 360 : b[1] - a[1] < -180 ? b[1] + 360 : b[1]; return [a, [b[0], lon]]; };
    d.map.routes.forEach(x => L.polyline(wrap(x.from, x.to), { color: "#C80000", weight: Math.min(5, 1.2 + x.flights * 0.6), opacity: 0.65 })
      .bindTooltip(`${x.dep}–${x.arr} · ${x.flights} ${x.flights === 1 ? "flight" : "flights"}`).addTo(m));
    const maxV = Math.max(1, ...d.map.airports.map(a => a.visits));
    d.map.airports.forEach(a => L.circleMarker([a.lat, a.lon], { radius: 4 + a.visits / maxV * 8, color: "#fff", weight: 1.5, fillColor: "#C80000", fillOpacity: 0.95 })
      .bindTooltip(`<b>${esc(a.icao)}</b> ${esc(a.city || a.name)}<br>${a.visits} ${a.visits === 1 ? "visit" : "visits"}`).addTo(m));
    if (d.map.airports.length) m.fitBounds(d.map.airports.map(a => [a.lat, a.lon]), { padding: [30, 30], maxZoom: 6 }); else m.setView([35, -40], 2);
  } else $("#pilotMap").innerHTML = `<p class="muted" style="padding:20px">The map needs an internet connection.</p>`;
}

/* ---------------- Liveries (Fleet page) ---------------- */
function liveriesFor(k) { return (S.liveries || []).filter(l => l.type === k); }
function andList(xs) { return xs.length < 2 ? xs.join("") : xs.slice(0, -1).join(", ") + " and " + xs[xs.length - 1]; }
function liveryCredits() {
  const seen = new Map();
  (S.liveries || []).forEach(l => { if (l.painter && !seen.has(l.painter.toLowerCase())) seen.set(l.painter.toLowerCase(), l); });
  if (!seen.size) return "";
  const names = [...seen.values()].map(l => l.painter_link ? `<a href="${esc(l.painter_link)}" target="_blank" rel="noopener">${esc(l.painter)}</a>` : `<b>${esc(l.painter)}</b>`);
  return `<p class="liv-credits">🎨 PAC liveries painted by ${andList(names)}. Thank you!</p>`;
}
function fileSize(b) { return b >= 1048576 ? `${Math.round(b / 1048576)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`; }
function liveryCard(l) {
  const a = S.fleet[l.type] || {}, meta = [l.sim, l.model, l.version && "v" + l.version].filter(Boolean).map(esc).join(" · ");
  const by = l.painter_link ? `<a href="${esc(l.painter_link)}" target="_blank" rel="noopener">${esc(l.painter)}</a>` : esc(l.painter);
  const get = l.kind === "link"
    ? `<a class="btn small" href="${esc(l.download)}" target="_blank" rel="noopener">Get it on ${esc(l.host || "the painter's page")}</a>`
    : l.needs_signin && !S.me
      ? `<button class="btn small" type="button" data-liv-signin>Sign in to download</button>`
      : `<a class="btn small" href="${esc(l.download)}" download>Download${l.size ? " · " + fileSize(l.size) : ""}</a>`;
  return `<div class="liv-card" id="liv-${esc(l.id)}">
    <img src="${esc(l.preview || a.thumb || a.photo || "/static/pac-logo.png")}" alt="${esc(l.title)} livery on the ${esc(a.name || l.type)}" loading="lazy">
    <div class="liv-body">
      <div class="liv-title">${esc(l.title)}${l.registration ? ` <span class="liv-reg">${esc(l.registration)}</span>` : ""}</div>
      <div class="liv-by">Painted by ${by}</div>
      ${meta ? `<div class="liv-meta">${meta}</div>` : ""}
      ${l.notes ? `<p class="liv-notes">${esc(l.notes)}</p>` : ""}
      <div class="liv-actions">${get}<span class="liv-count">${fmt(l.downloads)} download${l.downloads === 1 ? "" : "s"}</span></div>
      ${S.me?.staff ? `<div class="liv-staff"><button type="button" data-liv-edit="${esc(l.id)}">Edit</button><button type="button" data-liv-del="${esc(l.id)}">Remove</button></div>` : ""}
    </div>
  </div>`;
}
function liverySection(k) {
  const a = S.fleet[k], list = liveriesFor(k), form = S.liveryForm?.type === k ? S.liveryForm : null;
  const ask = S.discordInvite ? `<a href="${esc(S.discordInvite)}" target="_blank" rel="noopener">Talk to us on Discord</a>` : "Get in touch with PAC staff";
  return `<section class="ac-liv" aria-label="Liveries for the ${esc(a.name)}">
    <div class="liv-head"><h3>Liveries</h3>${list.length ? `<span class="muted">${list.length}</span>` : ""}<span style="flex:1"></span>
      ${S.me?.staff && !form ? `<button class="btn ghost small" type="button" data-liv-add="${k}">Add livery</button>` : ""}</div>
    ${list.length ? `<div class="liv-grid">${list.map(liveryCard).join("")}</div>`
      : `<p class="liv-empty">No PAC livery for the ${esc(a.name)} yet. Painting one? ${ask}: you'll get full credit here.</p>`}
    ${form ? liveryForm(k, form) : ""}
  </section>`;
}
function liveryForm(k, f) {
  const l = f.id ? (S.liveries || []).find(x => x.id === f.id) || {} : {}, a = S.fleet[k];
  const src = f.src || (l.kind === "link" ? "link" : "file"), val = n => esc(l[n] ?? "");
  return `<form class="ac-edit liv-form" id="livForm" autocomplete="off">
    <h4 class="full" style="margin:0">${f.id ? "Edit livery" : `New livery for the ${esc(a.name)}`}</h4>
    <div class="field"><label for="lv_title">Name of the livery</label><input id="lv_title" name="title" value="${val("title")}" placeholder="PAC house colors" maxlength="80"></div>
    <div class="field"><label for="lv_painter">Painter</label><input id="lv_painter" name="painter" value="${val("painter")}" required maxlength="60"></div>
    <div class="field"><label for="lv_plink">Painter's page (optional)</label><input id="lv_plink" name="painter_link" type="url" value="${val("painter_link")}" placeholder="https://flightsim.to/profile/…"></div>
    <div class="field"><label for="lv_sim">Simulator</label><select id="lv_sim" name="sim">${["MSFS", "X-Plane"].map(o => `<option ${o === (l.sim || ((a.sim || "MSFS") === "X-Plane" ? "X-Plane" : "MSFS")) ? "selected" : ""}>${o}</option>`).join("")}</select></div>
    <div class="field"><label for="lv_model">Add-on aircraft</label><input id="lv_model" name="model" value="${esc(l.model ?? a.sim_model ?? "")}" placeholder="e.g. TFDi MD-11" maxlength="80"></div>
    <div class="field"><label for="lv_ver">Version (optional)</label><input id="lv_ver" name="version" value="${val("version")}" maxlength="20"></div>
    <div class="field"><label for="lv_reg">Registration (optional)</label><input id="lv_reg" name="registration" value="${val("registration")}" placeholder="N110PC" maxlength="12"></div>
    <div class="field"><label for="lv_prev">Preview picture (optional)</label><input id="lv_prev" name="preview" type="file" accept="image/png,image/jpeg,image/webp"></div>
    <div class="field full"><label for="lv_notes">Notes for pilots (optional)</label><textarea id="lv_notes" name="notes" rows="2" maxlength="500" placeholder="Install: unzip into your Community folder.">${val("notes")}</textarea></div>
    <fieldset class="field full liv-src"><legend>Where pilots get it</legend>
      <label><input type="radio" name="src" value="file" ${src === "file" ? "checked" : ""}> Upload the file here <small class="muted">(.zip, .7z or .rar, up to ${S.liveryMaxMb || 600} MB; signed-in pilots only)</small></label>
      <label><input type="radio" name="src" value="link" ${src === "link" ? "checked" : ""}> Link to where the painter hosts it <small class="muted">(open to everyone)</small></label>
      ${src === "file" ? `<input id="lv_file" name="file" type="file" accept=".zip,.7z,.rar">${l.kind === "file" ? `<small class="muted">Leave empty to keep the current file${l.size ? ` (${fileSize(l.size)})` : ""}.</small>` : ""}`
        : `<input id="lv_url" name="url" type="url" value="${l.kind === "link" ? esc(l.url || "") : ""}" placeholder="https://flightsim.to/file/…">`}
    </fieldset>
    <div class="field full row">
      <span class="liv-progress muted" id="lv_prog" aria-live="polite"></span>
      <span style="flex:1"></span>
      <button class="btn ghost" type="button" id="lv_cancel">Cancel</button>
      <button class="btn" type="submit" id="lv_save">${f.id ? "Save" : "Add livery"}</button>
    </div>
  </form>`;
}
function sendForm(url, fd, onProgress) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", url);
    x.upload.onprogress = e => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
    x.onload = () => { let d = {}; try { d = JSON.parse(x.responseText); } catch (e) { /* not JSON */ }
      x.status < 300 ? resolve(d) : reject(new Error(d.error || (x.status === 413 ? "That file is too large for the server." : `Upload failed (HTTP ${x.status}).`))); };
    x.onerror = () => reject(new Error("The upload was interrupted. Check your connection and try again."));
    x.send(fd);
  });
}
function bindLiveries(root) {
  const current = currentView("fleet");
  root.querySelectorAll("[data-liv-signin]").forEach(b => b.onclick = () => openSignIn("Sign in to download PAC liveries."));
  root.querySelectorAll("[data-liv-add]").forEach(b => b.onclick = () => { S.liveryForm = { type: b.dataset.livAdd, id: null }; renderFleet(); $("#livForm")?.scrollIntoView({ block: "nearest" }); $("#lv_painter")?.focus(); });
  root.querySelectorAll("[data-liv-edit]").forEach(b => b.onclick = () => { const l = S.liveries.find(x => x.id === b.dataset.livEdit); S.liveryForm = { type: l.type, id: l.id }; renderFleet(); $("#livForm")?.scrollIntoView({ block: "nearest" }); });
  root.querySelectorAll("[data-liv-del]").forEach(b => b.onclick = async () => {
    const l = S.liveries.find(x => x.id === b.dataset.livDel);
    if (!confirm(`Remove “${l.title}” by ${l.painter}? Its file is deleted from the server.`)) return;
    try { S.liveries = (await api(`/api/staff/liveries/${l.id}`, { method: "DELETE" })).liveries; if (current() && b.isConnected) renderFleet(); toast("Livery removed."); }
    catch (err) { toast(err.message); }
  });
  const f = root.querySelector("#livForm"); if (!f) return;
  const keep = () => { S.liveryForm.draft = Object.fromEntries([...new FormData(f).entries()].filter(([, v]) => typeof v === "string")); };
  f.querySelectorAll("input[name=src]").forEach(r => r.onchange = () => { keep(); S.liveryForm.src = r.value; renderFleet(); restoreDraft(); });
  function restoreDraft() {
    const d = S.liveryForm?.draft, g = $("#livForm"); if (!d || !g) return;
    for (const [n, v] of Object.entries(d)) { const el = g.elements[n]; if (n !== "src" && el && el.type !== "file") el.value = v; }
  }
  $("#lv_cancel").onclick = () => { S.liveryForm = null; renderFleet(); };
  f.onsubmit = async e => {
    e.preventDefault();
    const fd = new FormData(f), src = fd.get("src"), file = f.elements.file?.files?.[0];
    fd.delete("src"); fd.append("type", S.liveryForm.type);
    if (!f.elements.preview.files.length) fd.delete("preview");
    if (src === "file") { fd.delete("url"); if (!file) fd.delete("file"); else fd.append("url", ""); }
    const was = S.liveryForm.id ? (S.liveries.find(x => x.id === S.liveryForm.id) || {}).kind : null;
    if (src === "file" && !file && was !== "file") { toast("Choose the livery file, or switch to a link."); return; }
    if (src === "link" && !String(fd.get("url") || "").trim()) { toast("Add the link to where the livery is hosted."); return; }
    const btn = $("#lv_save"), prog = $("#lv_prog");
    btn.disabled = true; prog.textContent = file ? "Uploading… 0%" : "Saving…";
    try {
      const url = S.liveryForm.id ? `/api/staff/liveries/${S.liveryForm.id}` : "/api/staff/liveries";
      const d = await sendForm(url, fd, p => { if (current() && f.isConnected) prog.textContent = p < 1 ? `Uploading… ${Math.round(p * 100)}%` : "Checking the file…"; });
      S.liveries = d.liveries;
      toast(`Livery by ${d.livery.painter} ${url.endsWith("liveries") ? "added" : "saved"}.`);
      if (!current() || !f.isConnected) return;
      S.liveryForm = null; renderFleet();
      $("#liv-" + d.livery.id)?.scrollIntoView({ block: "nearest" });
    } catch (err) { btn.disabled = false; prog.textContent = ""; toast(err.message); }
  };
}

/* ---------------- Profile ---------------- */
const RANKS = ["Cadet", "Second Officer", "First Officer", "Senior First Officer", "Captain", "Senior Captain"];
const RATING_STATUS = ["Active", "In training", "Lapsed", "Inactive"];

async function loadProfile() {
  const current = currentView("profile");
  try {
    const [r] = await Promise.all([api("/api/profile"), refreshCore({profileOnly: true})]);
    if (!current()) return;
    S.profile = r.profile; S.pstats = r.stats;
    if (!S.editingProfile) renderProfile();
    renderPilot();
  } catch (e) { if (current()) toast(e.message); }
}
function ratingHours(r, stats = S.pstats) {
  // a rating covers its whole family (the B757/767 rating flies both), so add up every type in it
  const list = (r.fleets && r.fleets.length ? r.fleets : [r.fleet]).map(k => stats?.by_aircraft?.[k]).filter(Boolean);
  const pac = Math.round(list.reduce((s, a) => s + (a.block_hours || 0), 0) * 10) / 10, prior = Number(r.prior_hours) || 0;
  return { pac, prior, total: pac + prior, flights: list.reduce((s, a) => s + (a.flights || 0), 0), landings: list.reduce((s, a) => s + (a.landings_90d || 0), 0),
           last: list.reduce((m, a) => Math.max(m, a.last_flown || 0), 0) || null };
}
function recencyHtml(h, r) {
  if (!r.fleet) return `<span class="recency">Not in PAC fleet</span>`;
  return h.landings >= 3 ? `<span class="recency ok">Current · ${h.landings} landings in 90 days</span>`
                         : `<span class="recency due">${h.landings} of 3 landings in 90 days</span>`;
}
const esch = n => (Math.round(n * 10) / 10).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

function renderProfile() {
  const p = S.profile, st = S.pstats || { totals: {}, by_aircraft: {}, recent: [] }, t = st.totals;
  const totalHours = (p.type_ratings || []).reduce((sum, r) => sum + (Number(r.prior_hours) || 0), 0) + (t.block_hours || 0);
  const root = $("#profileRoot");
  root.innerHTML = `
  <div class="profile-bar"><h1>Pilot profile</h1><div class="row"><button class="btn" id="openLicence">Pilot license</button><button class="btn ghost" id="goSbSetup">SimBrief setup</button><button class="btn ghost" id="editProfile">Edit profile</button></div></div>
  <article class="crew-card">
    <div class="crew-photo">
      ${shopPortrait(p.flair, p.photo, displayName(p))}
      <div class="profile-rank-block">${S.career?.rank ? rankImg(S.career.rank) : `<img class="wm" src="/static/pac-wordmark-white.png" alt="">`}<span class="profile-rank-caption">${esc(S.career?.rank || p.rank || "PAC pilot")}</span><span class="profile-pilot-id">${esc(p.pilot_id)}</span></div>
    </div>
    <div class="crew-main">
      <div class="crew-rank">${esc(p.rank)} · ${esc(p.pilot_id)}</div>
      <h2 class="crew-name">${esc(displayName(p))}</h2>
      <div class="crew-title">${esc(p.title)}</div>
      ${(p.roles || []).length ? `<div class="crew-roles">${p.roles.map(r => `<span class="role-chip">${esc(r)}</span>`).join("")}</div>` : ""}
      ${patchStrip(p.flair, 44)}${campaignPatchShelf(p.flair)}${reliefPatchShelf(p.flair?.relief_patches, true)}${publicShelf(p.flair)}
      <p class="crew-bio">${esc(p.bio)}</p>
      <div class="crew-facts">
        <div><span>Callsign</span><b>${esc(p.callsign) || "–"}</b></div>
        <div><span>Home base</span><b>${esc(p.base) || "–"}</b></div>
        <div><span>Secondary base</span><b>${esc(p.secondary_base) || "–"}</b></div>
        <div><span>With Pagani Air Cargo since</span><b>${p.member_since ? new Date(p.member_since + "T00:00:00").toLocaleDateString("en-US", { day: "numeric", month: "long", year: "numeric" }) : "–"}</b></div>
        <div><span>Total hours</span><b class="num">${esch(totalHours)}</b></div>
        ${S.career?.rank ? `<div><span>Career rank</span><b>${esc(S.career.rank)}</b></div>` : ""}
      </div>
      <div class="endorse"><span class="lbl">Type ratings</span>${[...new Map((p.type_ratings || []).filter(r => r.status !== "Inactive").map(r => [r.type, (p.type_ratings || []).filter(x => x.type === r.type && x.status !== "Inactive").map(x => x.name).join(", ")])).entries()].map(([t, names]) => `<b title="${esc(names)}">${esc(t)}</b>`).join("") || '<span class="muted">None yet</span>'}</div>
    </div>
  </article>

  <div class="profile-grid">
    <section class="panel">
      <h2>Type ratings</h2>
      <p class="panel-sub">PAC hours come from filed PIREPs. Prior hours are what you logged before joining. Recency counts completed PAC landings in the last 90 days.</p>
      <div class="table-wrap" style="border:0"><table class="ratings">
        <thead><tr><th>Type</th><th>Aircraft</th><th>Role</th><th>Issued</th><th class="num">PAC hrs</th><th class="num">Prior hrs</th><th class="num">Total</th><th>Recency</th><th>Status</th></tr></thead>
        <tbody>${(p.type_ratings || []).map(r => { const h = ratingHours(r); return `<tr>
          <td><span class="rt-code">${esc(r.type)}</span></td>
          <td><div class="rt-name">${esc(r.name)}</div>${r.notes ? `<div class="rt-notes">${esc(r.notes)}</div>` : ""}</td>
          <td>${esc(r.role)}</td><td style="white-space:nowrap">${r.issued ? esc(r.issued) : "–"}</td>
          <td class="num">${esch(h.pac)}</td><td class="num">${esch(h.prior)}</td><td class="num"><b>${esch(h.total)}</b></td>
          <td>${recencyHtml(h, r)}</td>
          <td><span class="status-pill ${r.status === "Active" ? "" : "off"}">${esc(r.status || "Active")}</span></td></tr>`; }).join("")
          || `<tr><td colspan="9" class="empty">No type ratings yet. Choose Edit profile to add one.</td></tr>`}</tbody>
      </table></div>
    </section>
    <div class="side-stack">
      <section class="panel" id="profileComms"></section>
      <section class="panel crewid-panel">
        <h2>Crew badge</h2>
        <p class="panel-sub">Your PAC airport identification. Click it to turn it over.</p>
        ${badgeHtml(undefined, undefined, undefined, { own: true })}
      </section>
      <section class="panel">
        <h2>Credentials</h2>
        <dl class="creds">${(p.credentials || []).map(c => `<div><dt>${esc(c.label)}</dt><dd>${esc(c.value)}${c.detail || c.expires ? `<small>${esc(c.detail)}${c.detail && c.expires ? " · " : ""}${c.expires ? "Valid until " + esc(c.expires) : ""}</small>` : ""}</dd></div>`).join("")
          || `<p class="muted">No credentials listed.${isFounder() ? " Choose Edit profile to add your licenses and ratings." : " Staff keep these on your PAC record."}</p>`}</dl>
      </section>
      <section class="panel">
        <h2>Career with PAC</h2>
        <div class="career">
          <div><span>Flights</span><b>${fmt(t.flights)}</b></div>
          <div><span>Block hours</span><b>${esch(t.block_hours || 0)}</b></div>
          <div><span>Cargo delivered</span><b>${fmt(t.cargo_lbs)} lb</b></div>
          <div><span>Distance flown</span><b>${fmt(t.distance_nm)} nm</b></div>
          <div><span>Average landing</span><b>${t.avg_landing != null ? t.avg_landing + " fpm" : "–"}</b></div>
          <div><span>Average score</span><b>${t.avg_score ?? "–"}</b></div>
          <div><span>On-time deliveries</span><b>${fmt(t.on_time)}</b></div>
          <div><span>Points</span><b>${fmt(t.points)}</b></div>
        </div>
      </section>
      <section class="panel">
        <h2>Recent flights</h2>
        ${st.recent.length ? `<ul class="recent">${st.recent.map(r => `<li><b>${esc(r.flight_number)}</b><span>${r.dep} – ${r.arr} · ${esc(S.fleet[r.aircraft]?.icao || r.aircraft)}</span><span class="muted">${r.grade}</span></li>`).join("")}</ul>`
          : `<p class="panel-sub" style="padding-bottom:16px">No PIREPs filed yet. Your flights appear here once you file them.</p>`}
      </section>
    </div>
  </div>
  <section class="panel" id="sbSetup" style="margin-top:18px"><h2>My SimBrief setup</h2><p class="panel-sub">Loading…</p></section>
  <section class="panel" id="tabletKey" style="margin-top:18px"><h2>Cockpit tablet</h2><p class="panel-sub">Loading…</p></section>`;
  wireBadge();
  loadSbSetup();
  loadTabletKey();
  root.querySelector("#goSbSetup").onclick = () => root.querySelector("#sbSetup").scrollIntoView({ behavior: "smooth", block: "start" });
  pilotCommunications(root.querySelector("#profileComms"), "pilot");
  root.querySelector("#openLicence").onclick = () => openLicence();
  root.querySelector("#editProfile").onclick = () => { S.editingProfile = true; S.draft = JSON.parse(JSON.stringify(S.profile)); renderProfileEdit(); };
}

function renderProfileEdit() {
  const p = S.draft;
  const opt = (list, v) => list.map(x => `<option ${x === v ? "selected" : ""}>${esc(x)}</option>`).join("");
  const fleetOpts = v => `<option value="">Not in PAC fleet</option>` + Object.entries(S.fleet).map(([k, a]) => `<option value="${k}" ${k === v ? "selected" : ""}>${esc(a.name)}</option>`).join("");
  $("#profileRoot").innerHTML = `
  <div class="edit">
  <div class="profile-bar"><h1>Edit profile</h1></div>
  <article class="crew-card">
    <div class="crew-photo">
      <img src="${esc(p.photo)}" alt="Your profile photo" id="photoPreview">
      <div class="photo-actions">
        <label class="btn small" for="photoInput">Change photo</label>
        <input type="file" id="photoInput" accept="image/png,image/jpeg,image/webp" hidden>
        <button class="btn ghost small" id="photoReset" type="button">Use original</button>
      </div>
    </div>
    <div class="crew-main">
      <div class="grid2">
        <div class="field"><label for="pf_rank">Career rank</label><input id="pf_rank" value="${esc(p.rank || 'Not available')}" readonly aria-describedby="rankHelp"><small class="muted" id="rankHelp">Your official earned or staff-appointed rank. ${S.me?.staff ? 'Manage appointments in Staff → Roster.' : 'View your progress in Career; contact staff about a correction.'}</small></div>
        <div class="field"><label for="pf_id">Pilot ID</label><input id="pf_id" value="${esc(p.pilot_id)}" disabled title="Pilot IDs never change"><small class="muted">Pilot IDs never change.</small></div>
      </div>
      <div class="field"><label for="pf_name">Full name</label><input id="pf_name" class="crew-name-input" data-k="name" maxlength="80" autocomplete="name" value="${esc(p.name)}"><small class="muted">Updates your crew badge, pilot profile and roster name. Pilot ID, rank and ratings stay unchanged.</small></div>
      <div class="field"><label for="pf_title">Title</label><input id="pf_title" ${isFounder() ? `data-k="title"` : `disabled`} value="${esc(p.title)}"></div>
      <div class="field"><label for="pf_bio">Biography</label><textarea id="pf_bio" data-k="bio">${esc(p.bio)}</textarea></div>
      <div class="grid2">
        <div class="field"><label for="pf_cs">Callsign</label><input id="pf_cs" value="${esc(p.callsign || "PAGANI")}" disabled title="PAC's radio callsign"></div>
        <div class="field"><label for="pf_since">With PAC since</label><input id="pf_since" type="date" ${isFounder() ? `data-k="member_since"` : `disabled`} value="${esc(p.member_since)}"></div>
        <div class="field"><label for="pf_base">Home base</label><input id="pf_base" ${isFounder() ? `data-k="base"` : `disabled`} value="${esc(p.base)}"></div>
        <div class="field"><label for="pf_base2">Secondary base</label><input id="pf_base2" data-k="secondary_base" value="${esc(p.secondary_base)}"></div>
      </div>
    </div>
  </article>

  <div class="profile-grid">
${isFounder() ? `    <section class="panel">
      <h2>Type ratings</h2>
      <p class="panel-sub">Link a rating to a PAC aircraft to count your logged hours and recency on it automatically.</p>
      <div class="table-wrap" style="border:0"><table class="ratings">
        <thead><tr><th style="width:90px">Type</th><th>Aircraft name</th><th>PAC fleet link</th><th style="width:130px">Role</th><th style="width:140px">Issued</th><th style="width:100px">Prior hrs</th><th style="width:120px">Status</th><th>Notes</th><th></th></tr></thead>
        <tbody>${p.type_ratings.map((r, i) => `<tr data-i="${i}">
          <td><input data-r="type" value="${esc(r.type)}" aria-label="Type code"></td>
          <td><input data-r="name" value="${esc(r.name)}" aria-label="Aircraft name"></td>
          <td><select data-r="fleet" aria-label="PAC fleet link">${fleetOpts(r.fleet)}</select></td>
          <td><select data-r="role" aria-label="Role">${opt([...new Set([r.role, "Captain", "First Officer", "Flight Engineer", "Instructor"].filter(Boolean))], r.role)}</select></td>
          <td><input data-r="issued" type="date" value="${esc(r.issued)}" aria-label="Issued"></td>
          <td><input data-r="prior_hours" type="number" min="0" step="0.1" value="${esc(r.prior_hours)}" aria-label="Prior hours"></td>
          <td><select data-r="status" aria-label="Status">${opt(RATING_STATUS, r.status || "Active")}</select></td>
          <td><input data-r="notes" value="${esc(r.notes)}" aria-label="Notes"></td>
          <td><button class="row-del" type="button" data-del-rating="${i}" aria-label="Remove ${esc(r.type)} rating">×</button></td></tr>`).join("")}</tbody>
      </table></div>
      <div class="row add-row"><button class="btn ghost small" id="addRating" type="button">Add type rating</button>
      ${Object.keys(S.fleet).some(k => !p.type_ratings.some(r => r.fleet === k)) ? `<button class="btn ghost small" id="addFleetRatings" type="button">Add missing PAC fleet types</button>` : ""}</div>
    </section>
` : `    <section class="panel">
      <h2>Type ratings</h2>
      <p class="panel-sub">Earned by flying a type checkride (see Career) or granted by staff. Hours on each type count from your logbook.</p>
      ${p.type_ratings.length ? `<div class="table-wrap" style="border:0"><table class="ratings"><thead><tr><th style="width:90px">Type</th><th>Aircraft</th><th style="width:140px">Issued</th><th>How</th></tr></thead>
        <tbody>${p.type_ratings.map(r => `<tr><td><b>${esc(r.type)}</b></td><td>${esc(r.name)}</td><td>${esc(r.issued || "–")}</td><td>${esc(r.notes || "")}</td></tr>`).join("")}</tbody></table></div>`
        : `<p class="panel-sub" style="margin-bottom:16px">No type ratings yet. Your line checkride gives you your first.</p>`}
    </section>
`}
    <div class="side-stack">
${isFounder() ? `      <section class="panel">
        <h2>Credentials</h2>
        <p class="panel-sub">Licenses, medical, ratings and endorsements. Validity date is optional.</p>
        ${p.credentials.map((c, i) => `<div class="cred-edit" data-c="${i}">
          <input data-f="label" value="${esc(c.label)}" placeholder="Name, e.g. Medical" aria-label="Credential name">
          <input data-f="value" value="${esc(c.value)}" placeholder="e.g. First class" aria-label="Credential value">
          <button class="row-del" type="button" data-del-cred="${i}" aria-label="Remove ${esc(c.label)}">×</button>
          <input data-f="detail" value="${esc(c.detail)}" placeholder="Detail (optional)" aria-label="Detail">
          <input data-f="expires" type="date" value="${esc(c.expires)}" aria-label="Valid until">
        </div>`).join("")}
        <button class="btn ghost small add-row" id="addCred" type="button">Add credential</button>
      </section>
` : `      <section class="panel">
        <h2>Credentials</h2>
        <p class="panel-sub">Licenses, medical and endorsements on your PAC record. Staff keep these up to date.</p>
        ${p.credentials.length ? p.credentials.map(c => `<div class="cred-view" style="margin:0 20px"><b>${esc(c.label)}</b> ${esc(c.value)}${c.detail ? ` <span class="muted">· ${esc(c.detail)}</span>` : ""}${c.expires ? ` <span class="muted">· valid until ${esc(c.expires)}</span>` : ""}</div>`).join("")
          : `<p class="panel-sub" style="margin-bottom:16px">None recorded yet.</p>`}
      </section>
`}
    </div>
  </div>
  <div class="save-bar"><button class="btn" id="saveProfile" type="button">Save profile</button><button class="btn ghost" id="cancelProfile" type="button">Discard changes</button><span style="font-size:13px;opacity:.8">Career stats and hours on PAC aircraft update from your logbook automatically.</span></div>
  </div>`;

  const root = $("#profileRoot");
  root.querySelectorAll("[data-k]").forEach(el => el.oninput = () => p[el.dataset.k] = el.value);
  root.querySelectorAll("tr[data-i] [data-r]").forEach(el => el.oninput = el.onchange = () => {
    const r = p.type_ratings[el.closest("tr").dataset.i];
    r[el.dataset.r] = el.value;
    if (el.dataset.r === "fleet" && el.value && !r.name) { r.name = S.fleet[el.value].name; renderProfileEdit(); }
  });
  root.querySelectorAll(".cred-edit [data-f]").forEach(el => el.oninput = () => p.credentials[el.closest(".cred-edit").dataset.c][el.dataset.f] = el.value);
  root.querySelectorAll("[data-del-rating]").forEach(b => b.onclick = () => { p.type_ratings.splice(+b.dataset.delRating, 1); renderProfileEdit(); });
  root.querySelectorAll("[data-del-cred]").forEach(b => b.onclick = () => { p.credentials.splice(+b.dataset.delCred, 1); renderProfileEdit(); });
  if ($("#addRating")) $("#addRating").onclick = () => { p.type_ratings.push({ type: "", fleet: "", name: "", role: "Captain", issued: "", prior_hours: 0, status: "Active", notes: "" }); renderProfileEdit(); root.querySelector("tr[data-i]:last-child input")?.focus(); };
  if ($("#addFleetRatings")) $("#addFleetRatings").onclick = () => {
    Object.keys(S.fleet).filter(k => !p.type_ratings.some(r => r.fleet === k)).forEach(k => p.type_ratings.push({ type: S.fleet[k].icao, fleet: k, name: S.fleet[k].name, role: "Captain", issued: "", prior_hours: 0, status: "Active", notes: S.fleet[k].sim === "X-Plane" ? "X-Plane" : "" }));
    renderProfileEdit(); toast("Added. Save the profile to keep them.");
  };
  if ($("#addCred")) $("#addCred").onclick = () => { p.credentials.push({ label: "", value: "", detail: "", expires: "" }); renderProfileEdit(); root.querySelectorAll(".cred-edit")[p.credentials.length - 1]?.querySelector("input").focus(); };
  const preview = root.querySelector("#photoPreview"), current = currentView("profile");
  const active = () => current() && preview.isConnected;
  $("#photoInput").onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    const fd = new FormData(); fd.append("photo", f);
    try {
      const res = await fetch("/api/profile/photo", { method: "POST", body: fd });
      const d = await res.json(); if (!res.ok) throw new Error(d.error);
      S.profile.photo = d.photo; if (active()) { p.photo = d.photo; preview.src = d.photo; } renderPilot(); toast("Photo updated.");
    } catch (err) { toast(err.message); }
  };
  $("#photoReset").onclick = async () => {
    const d = await api("/api/profile/photo", { method: "DELETE" });
    S.profile.photo = d.photo; if (active()) { p.photo = d.photo; preview.src = d.photo; } renderPilot(); toast("Original photo restored.");
  };
  $("#cancelProfile").onclick = () => { S.editingProfile = false; renderProfile(); };
  $("#saveProfile").onclick = async () => {
    try {
      const r = await api("/api/profile", { method: "POST", body: p });
      S.profile = r.profile; S.settings = r.settings; S.pstats = r.stats;
      renderPilot(); toast("Profile saved.");
      if (active()) { S.editingProfile = false; renderProfile(); scrollTo({ top: 0, behavior: "smooth" }); }
    } catch (e) { toast(e.message); }
  };
}



/* Profile › My SimBrief setup: the airframe each type plans with, and what the pilot's latest plan showed about it */
let sbSetupRequest = 0;
async function loadSbSetup() {
  const box = $("#sbSetup"); if (!box) return;
  const current = currentView("profile"), request = ++sbSetupRequest;
  const active = () => current() && request === sbSetupRequest && box.isConnected;
  let d; try { d = await api("/api/my/simbrief-setup"); }
  catch (e) { if (active()) box.innerHTML = `<h2>My SimBrief setup</h2><p class="panel-sub">${esc(e.message)}</p>`; return; }
  if (!active()) return;
  S.sbSetup = d; S.sbOpen = S.sbOpen || {};
  renderSbSetup(box);
  if (S.scrollSbSetup) { S.scrollSbSetup = false; setTimeout(() => { if (active()) box.scrollIntoView({ behavior: "smooth", block: "start" }); }, 80); }
}
function sbStatus(c) {
  if (!c || c.stale) return { cls: "", pill: "NOT CHECKED", dot: "–",
    text: c?.stale ? "You've changed this airframe since your last plan. Checked again on your next one." : "Checked on your next plan for this type." };
  const when = `${new Date(c.at * 1000).toLocaleDateString("en-US", { day: "numeric", month: "short" })} · ${esc(c.route || "")}`;
  if (c.status === "ok") return { cls: "ok", pill: "GOOD", dot: "✓", text: `Full ${fmt(c.carried)} lb load went through · ${when}` };
  if (c.status === "capped") return { cls: "warn", pill: "CARGO CAPPED", dot: "!", text: `Last plan carried ${fmt(c.carried)} of ${fmt(c.requested)} lb · ${when}` };
  if (c.status === "heavy") return { cls: "warn", pill: "TOO HEAVY", dot: "!", text: `Reached its max ZFW at ${fmt(c.carried)} of ${fmt(c.requested)} lb · ${when}` };
  return { cls: "warn", pill: "SHORT", dot: "!", text: `Last plan carried ${fmt(c.carried)} of ${fmt(c.requested)} lb · ${when}` };
}
function renderSbSetup(box) {
  const d = S.sbSetup, current = currentView("profile");
  const rows = [...d.rows, ...(S.sbAdded || []).filter(c => !d.rows.some(r => r.code === c)).map(c => ({ code: c, name: S.fleet[c]?.name || c, icao: S.fleet[c]?.icao,
    flights: 0, sims: ["MSFS", "X-Plane"].filter(z => fliesIn(c, z)), airframes: {}, pac_airframe: S.fleet[c]?.simbrief_airframe || "", pac_airframe_xp: S.fleet[c]?.simbrief_airframe_xp || "", simbrief_type: S.fleet[c]?.simbrief_type || S.fleet[c]?.icao, spec: {}, check: null }))];
  const warnN = rows.filter(r => sbStatus(r.check).cls === "warn").length, okN = rows.filter(r => sbStatus(r.check).cls === "ok").length;
  const sbId = d.simbrief.username || d.simbrief.userid;
  const uses = (r, z) => r.airframes[z] ? `<span class="sbs-id">${esc(r.airframes[z])}</span>` : (z === "X-Plane" && r.pac_airframe_xp) ? "PAC's X-Plane airframe" : r.pac_airframe ? "PAC's airframe" : `SimBrief's standard ${esc(r.simbrief_type || "")}`;
  const row = r => {
    const st = sbStatus(r.check), c = r.check, open = S.sbOpen[r.code];
    const fix = c && !c.stale && (c.status === "capped" || c.status === "heavy") ? `<div class="sbs-fix"><div>
        ${c.status === "capped" ? `<b>What happened:</b> on your ${esc(c.route)} plan the aircraft had ${fmt(c.room)} lb of room under its max zero fuel weight, but SimBrief stopped at ${fmt(c.carried)} lb. That's this airframe's <b>Max Cargo Weight</b>, so ${fmt(c.short)} lb was left behind.
          <ol><li>In SimBrief, open Saved Airframes and edit ${esc(c.reg || "the airframe")}.</li><li>Set <b>Max Cargo Weight</b> to <b class="num">${fmt(c.suggest_max_cargo)}</b>${c.oew ? ` (max ZFW ${fmt(c.max_zfw)} − empty ${fmt(c.oew)})` : ""}.</li><li>Save Airframe, then generate your next plan. This row turns green on its own.</li></ol>`
        : `<b>What happened:</b> on your ${esc(c.route)} plan the airframe reached its own max zero fuel weight (${fmt(c.max_zfw)} lb) with ${fmt(c.carried)} lb of cargo, so ${fmt(c.short)} lb didn't fit. Compare its <b>Empty Weight</b> and <b>Max Zero Fuel Weight</b> with PAC's figures: if your add-on really weighs that, the lighter load is right.`}
        </div><div><dl><dt></dt><dd class="sbs-sub">yours · PAC's</dd>
          <dt>Empty weight</dt><dd>${fmt(c.oew)} · ${r.spec?.oew_lbs ? fmt(r.spec.oew_lbs) : "–"}</dd>
          <dt>Max zero fuel</dt><dd>${fmt(c.max_zfw)} · ${r.spec?.mzfw_lbs ? fmt(r.spec.mzfw_lbs) : "–"}</dd>
          ${c.status === "capped" ? `<dt>Cargo cap</dt><dd><b>${fmt(c.carried)}</b> · none</dd>` : ""}</dl>
          <div class="row"><a class="btn small" href="https://dispatch.simbrief.com/airframes" target="_blank" rel="noopener">Open SimBrief airframes ↗</a>${r.pac_airframe && Object.values(r.airframes).some(Boolean) ? `<button type="button" class="btn ghost small" data-sbs-pac="${esc(r.code)}">Use PAC's instead</button>` : ""}</div></div></div>` : "";
    const edit = open ? `<div class="sbs-edit" data-sbs-edit="${esc(r.code)}">${r.sims.map(z => `<label>${esc(z)} airframe Internal ID<input data-sbs-sim="${z}" value="${esc(r.airframes[z] || "")}" placeholder="e.g. 277074_1793915409207" autocomplete="off"></label>`).join("")}
        <button class="btn small" type="button" data-sbs-save="${esc(r.code)}">Save</button>${Object.values(r.airframes).some(Boolean) ? `<button class="btn ghost small" type="button" data-sbs-clear="${esc(r.code)}">Use ${r.pac_airframe ? "PAC's" : "SimBrief's standard"}</button>` : ""}
        <small class="muted" style="flex-basis:100%">Must be a ${esc(r.icao || "")} airframe. Find the Internal ID at the top of the airframe in SimBrief.</small></div>` : "";
    return `<div class="sbs-row ${st.cls === "warn" ? "warn" : ""}"><div class="sbs-dot ${st.cls}">${st.dot}</div>
      <div><b>${esc(r.name)}</b><div class="sbs-sub">${esc(r.icao || "")}${r.flights ? ` · ${r.flights} ${r.flights === 1 ? "flight" : "flights"}` : ""}</div></div>
      <div>${r.sims.map(z => `<div><span class="sbs-sub">${r.sims.length > 1 ? esc(z) : "Airframe"}</span><br>${uses(r, z)}</div>`).join("")}${c?.reg && !c.stale ? `<div class="sbs-sub">Last plan: ${esc(c.reg)}${c.name ? ` · ${esc(c.name)}` : ""}</div>` : ""}</div>
      <div><span class="sbs-pill ${st.cls}">${st.pill}</span><div style="font-size:13px;margin-top:3px">${st.text}</div></div>
      <button type="button" class="btn ghost small" data-sbs-toggle="${esc(r.code)}">${open ? "Close" : Object.values(r.airframes).some(Boolean) ? "Change" : "Use my own"}</button></div>${fix}${edit}`;
  };
  box.innerHTML = `<h2>My SimBrief setup</h2>
    <p class="panel-sub">The SimBrief airframe each of your types plans with. Every plan you import is checked against your load sheet, so a problem with an airframe shows up here, with the fix.</p>
    <div class="sbs-top"><div><span class="lbl">SimBrief ${d.simbrief.username ? "username" : "pilot ID"}</span><b class="num" style="font-size:17px">${sbId ? esc(sbId) : "Not set"}</b></div>
      <button type="button" class="btn ghost small" id="sbsSettings">${sbId ? "Change" : "Add it in Settings"}</button>
      <span class="muted" style="font-size:13px;flex:1;min-width:220px">${rows.length ? `${okN} good${warnN ? ` · <b>${warnN} ${warnN === 1 ? "needs" : "need"} a look</b>` : ""} · ${rows.length - okN - warnN} not checked yet` : "Fly or plan a type and it appears here."}</span></div>
    ${rows.map(row).join("")}
    <div class="sbs-row" style="grid-template-columns:1fr auto"><select id="sbsAddSel" style="max-width:340px;padding:7px 9px;border:1px solid var(--line);border-radius:3px"><option value="">Add another type…</option>${d.types.filter(t => !rows.some(r => r.code === t.code)).map(t => `<option value="${esc(t.code)}">${esc(t.name)}</option>`).join("")}</select>
      <span class="muted" style="font-size:13px">PAC's weights and loading sheets for every type are in <a href="#downloads" onclick="show('downloads');return false">Downloads › SimBrief airframes</a>.</span></div>`;
  box.querySelector("#sbsSettings").onclick = () => $("#openSettings").click();
  box.querySelector("#sbsAddSel").onchange = e => { const c = e.target.value; if (!c) return; (S.sbAdded = S.sbAdded || []).push(c); S.sbOpen[c] = true; renderSbSetup(box); };
  box.querySelectorAll("[data-sbs-toggle]").forEach(b => b.onclick = () => { S.sbOpen[b.dataset.sbsToggle] = !S.sbOpen[b.dataset.sbsToggle]; renderSbSetup(box); });
  const save = async (code, v, msg) => {
    try {
      const r = await api("/api/my/airframes", { method: "POST", body: { type: code, airframes: v } });
      S.settings.simbrief_airframes = r.simbrief_airframes; toast(msg);
      if (current() && box.isConnected) { S.sbOpen[code] = false; loadSbSetup(); }
    } catch (e) { toast(e.message); }
  };
  box.querySelectorAll("[data-sbs-save]").forEach(b => b.onclick = () => { const v = {};
    box.querySelectorAll(`[data-sbs-edit="${b.dataset.sbsSave}"] [data-sbs-sim]`).forEach(i => v[i.dataset.sbsSim] = i.value.trim());
    save(b.dataset.sbsSave, v, Object.values(v).some(Boolean) ? "Saved. PAC's Generate OFP button now plans with your airframe." : "Saved."); });
  box.querySelectorAll("[data-sbs-clear],[data-sbs-pac]").forEach(b => b.onclick = () => save(b.dataset.sbsClear || b.dataset.sbsPac, {}, "Done. Your next plan for this type uses the standard airframe."));
}
