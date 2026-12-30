/* ================= Operations › Interline: freight PAC carries with the other Interline airlines ================= */
const IL_COLORS = { PRA: "#C80000", ARC: "#2F5DA8", PNW: "#3C7A3A", FAE: "#0B6E7A", HVA: "#7A4B12" };
function ilColor(code) {
  if (IL_COLORS[code]) return IL_COLORS[code];
  let h = 0; for (const c of String(code || "")) h = (h * 31 + c.charCodeAt(0)) % 360;
  return `hsl(${h} 45% 34%)`;
}
const ilBadge = code => `<span class="il-va" style="background:${ilColor(code)}">${esc(code || "?")}</span>`;
function ilSpan(s) {
  s = Math.max(0, Number(s) || 0);
  return s < 3600 ? `${Math.max(1, Math.round(s / 60))} min` : s < 86400 * 2 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} d`;
}

function ilCarry(routeId, shipmentId) {
  // open the PAC flight with this freight already ticked on the load sheet as transfer cargo (the pilot can untick it)
  if (!(S.routes || []).some(r => r.id === routeId)) { toast("That flight isn't on the board right now. Try Missions › Network."); return; }
  resetMissionFilters();
  S.interlinePick = { missionId: routeId, id: shipmentId };
  S.board = "network"; S.region = "All"; S.netSearch = routeId; S.netLimit = 40; S.selected = null;
  show("missions");
  setTimeout(() => selectMission(routeId), 120);
}
function ilFlightsFrom(icao) {
  resetMissionFilters();
  S.board = "network"; S.region = "All"; S.netSearch = icao; S.netLimit = 40; S.selected = null;
  show("missions");
}
function interlinePreselect(m) {
  // after the saved planning draft is applied, so a draft from an earlier visit doesn't untick it
  const p = S.interlinePick;
  if (!p || p.missionId !== m.id) return;
  S.interlinePick = null;
  const ids = S.cargoTransferIds[m.id] || [];
  if (!ids.includes(p.id)) S.cargoTransferIds[m.id] = [...ids, p.id].slice(0, 50);
  toast("The partner freight is ticked on the load sheet as transfer cargo. Untick it there if it doesn't fit.", 7000);
}

const ilPhases = {
  available:"Available", intermediate:"At intermediate station", held:"Held for pickup", reserved:"Reserved",
  in_transit:"In transit", awaiting_delivery:"Arrived · delivery pending", sync_pending:"Bridge synchronization pending",
  delivered:"Delivered", released:"Released", expired:"Expired reservation", cancelled:"Cancelled reservation",
  reinstated:"Booking reinstated", movement:"Recorded flight movement", on_way:"On its way",
  waiting:"Waiting for partner acceptance", handoff_pending:"Awaiting partner handoff"
};
const ilInstant = value => {
  if (!value) return "—";
  const date = new Date(typeof value === "number" ? value * 1000 : value);
  return Number.isNaN(+date) ? "—" : date.toISOString().slice(0, 16).replace("T", " ") + "Z";
};
const ilOption = (key, name, selected) => `<option value="${esc(key)}" ${key === selected ? "selected" : ""}>${esc(name)}</option>`;
const ilStatus = value => `<span class="il-pill ${value === "delivered" ? "done" : ["in_transit","on_way","awaiting_delivery"].includes(value) ? "way" : "wait"}">${esc(ilPhases[value] || value)}</span>`;

function ilNetwork(members, url, stats) {
  return `<section class="il-help-network"><div class="row"><h3>Partner gateways</h3>
    ${url ? `<a class="btn ghost small" href="${esc(url)}" target="_blank" rel="noopener">Interline Bridge ↗</a>` : ""}</div>
    <p class="muted">${fmt(stats.moving)} on the network · ${fmt(stats.delivered_month)} delivered this month · ${fmt(stats.members)} member airlines</p>
    <div class="il-net">${members.map(m => `<div class="il-member"><div class="il-member-h">${ilBadge(m.code)} <b>${esc(m.name)}</b></div>
      <div class="il-sub">${(m.gateways || []).map(g => `<b class="il-mono">${esc(g.icao)}</b>
        ${g.dests.length ? `→ ${esc(g.dests.join(" "))}${g.more ? ` +${g.more}` : ""}` : esc(g.name || "")}`).join(" · ") || "No gateways listed yet"}</div>
      ${m.code !== "PRA" && !(m.gateways || []).some(g => g.dests.length) ? `<p class="il-sub">This partner has not listed onward airports.</p>` : ""}</div>`).join("")}
      ${url ? `<div class="il-member il-invite">Know a cargo VA? <a href="${esc(url)}" target="_blank" rel="noopener">Tell them about Interline</a></div>` : ""}</div></section>`;
}

async function loadInterline() {
  const root = $("#interlineRoot");
  const active = currentView("interline");
  const tabs = [["available","Available Freight"], ["reservations","My Reservations"], ["history","History"]];
  const state = S.interlineMarketplace ||= {
    tab:"available", filters:{available:{}, reservations:{}, history:{}}, pages:{}, sizes:{}
  };
  let summary, serial = 0, detailSerial = 0, searchTimer;
  const endpoint = "/api/interline?";
  root.innerHTML = `<div class="il-head"><div><h1>Interline freight</h1><p class="muted" data-il-sync></p></div>
    <button type="button" class="btn ghost small" data-il-refresh>Refresh freight</button></div>
    <div class="il-stats" aria-label="Interline totals" data-il-totals></div>
    <details class="il-card il-help"><summary>How Interline Works</summary>
      <p>Use a 24-hour hold to keep waiting freight for your next flight. The hold and the flight booking are separate.
      Use Plan PAC flight to open Missions with the shipment preselected as transfer cargo, then review the load and book normally.</p>
      <p>Check the final destination, any onward connection and the delivery deadline before booking. Partner deadlines appear when PAC receives them.
      Freight at an intermediate stop still needs an onward flight. Only the recorded final arrival or partner delivery confirms completion.</p>
      <p>Release a personal hold here or manage a booked load from My bids. A protected assignment or cargo custody conflict still blocks release.
      Freight can return to the partner if PAC does not move it within the intake window. Partner handoff and delivery updates arrive through the Bridge.</p>
      <div data-il-network></div></details>
    <div class="otto-tabs il-tabs" role="tablist" aria-label="Interline freight">
      ${tabs.map(([key,label]) => `<button type="button" class="btn ghost small" role="tab" id="il-tab-${key}" data-il-tab="${key}" aria-controls="il-content">${label}</button>`).join("")}</div>
    <section id="il-content" class="il-card" role="tabpanel" tabindex="0">
      <div data-il-filters></div><p class="il-results muted" role="status" data-il-results></p><div data-il-list></div>
    </section>
    <dialog class="il-dialog" aria-labelledby="il-detail-title"><header><h2 id="il-detail-title">Shipment details</h2>
      <button type="button" class="btn ghost small" data-il-close autofocus>Close</button></header>
      <div data-il-detail></div></dialog>`;
  const panel = root.querySelector("#il-content"), filtersHost = root.querySelector("[data-il-filters]");
  const status = root.querySelector("[data-il-results]"), list = root.querySelector("[data-il-list]");
  const dialog = root.querySelector("dialog"), modal = dialog.querySelector("[data-il-detail]");
  const tabButtons = Array.from(root.querySelectorAll("[data-il-tab]"));
  const search = parameters => api(endpoint + new URLSearchParams({workspace:"marketplace", ...parameters}));
  function selectOptions(select, values, fallback) {
    const selected = select.value || state.filters[state.tab][select.name] || "";
    const options = [new Option(fallback, ""), ...values.map(([value,label]) => new Option(label, value))];
    if (selected && !values.some(([value]) => value === selected)) {
      const unmatched = new Option(`${selected} · no matches`, selected);
      unmatched.disabled = true;
      options.push(unmatched);
    }
    select.replaceChildren(...options);
    select.value = selected;
  }
  function drawSummary(data) {
    summary = data;
    const s = data.stats;
    root.querySelector("[data-il-sync]").textContent = data.enabled ?
      `${data.sync_problem ? "Bridge synchronization interrupted. Showing recorded PAC data." : "Interline Bridge enabled."}${
        data.updated ? " Last successful sync " + ilInstant(data.updated) + "." : " No successful sync recorded in this session."}`
      : "The Interline Bridge is off. Showing the latest recorded PAC data.";
    root.querySelector("[data-il-totals]").innerHTML = [
      ["Network available", fmt(s.available)], ["Available weight", fmt(s.available_lbs) + " lb"],
      ["My active reservations", fmt(s.reservations)], ["Inbound in transit", fmt(s.in_transit)]
    ].map(([label,value]) => `<div><span>${label}</span><b>${value}</b></div>`).join("");
    root.querySelector("[data-il-network]").innerHTML = ilNetwork(data.members, data.bridge_url, s);
  }
  function showFilters() {
    const filter = state.filters[state.tab];
    const partner = `<label>Partner airline <select name="partner" aria-label="Partner airline">${ilOption(filter.partner || "", filter.partner || "All partners", true)}</select></label>`;
    const field = (name, placeholder, label, max = 80) => `<label>${label}<input name="${name}" maxlength="${max}" type="search"
      placeholder="${placeholder}" value="${esc(filter[name])}"></label>`;
    const numeric = (name, label) => `<label>${label}<input name="${name}" min="0" max="10000000" type="number" value="${esc(filter[name])}"></label>`;
    const select = (name, label, options) => `<label>${label}<select name="${name}" aria-label="${label}">${options.map(([key,text]) =>
      ilOption(key, text, key === (filter[name] ?? options[0][0]))).join("")}</select></label>`;
    filtersHost.innerHTML = state.tab === "reservations" ? "" : `<form class="staff-filters il-filters" aria-label="Interline filters">
      ${state.tab === "available" ? `
        <label>Origin station <select name="station" aria-label="Origin station">${ilOption(filter.station || "", filter.station || "All stations", true)}</select></label>
        ${field("destination","ICAO","Final destination",4)}${partner}
        ${field("q","AWB or commodity","Search freight")}${numeric("minimum","Minimum weight (lb)")}${numeric("maximum","Maximum weight (lb)")}
        ${select("availability","Availability",[["available","Available"],["intermediate","At intermediate stations"],["network","All recorded inbound statuses"]])}
        ${select("sort","Sort by",[["deadline","Delivery deadline"],["weight","Heaviest"],["station","Origin station"],["recent","Newest available"]])}
        <button type="button" class="btn ghost small" data-my-airport disabled>At My Current Airport</button>`
      : `${select("scope","History scope",[["mine","My shipment activity"],["network","All PAC handoffs"]])}${partner}
        ${select("status","Shipment status",[["","All statuses"],["delivered","Delivered"],["movement","Recorded flight movement"],
          ["expired","Expired reservation"],["released","Released"],["cancelled","Cancelled"],["reinstated","Booking reinstated"],
          ["waiting","Waiting for partner acceptance"],["on_way","On its way"],["handoff_pending","Awaiting partner handoff"],["sync_pending","Bridge synchronization pending"]])}
        ${[["from","From (UTC)"],["to","Through (UTC)"]].map(([key,label]) => `<label>${label}<input type="date" name="${key}" value="${esc(filter[key])}"></label>`).join("")}`}
      <button class="btn ghost small" type="submit">Apply filters</button></form>`;
    const form = filtersHost.querySelector("form");
    if (!form) return;
    const apply = () => {
      state.filters[state.tab] = Object.fromEntries(new FormData(form));
      state.pages[state.tab] = 1;
      refresh();
    };
    form.onsubmit = event => { event.preventDefault(); clearTimeout(searchTimer); apply(); };
    form.onchange = event => {
      if (event.target.matches("select")) apply();
    };
    const query = form.elements.q;
    if (query) query.oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => active() && form.isConnected && apply(), 250); };
    const airport = form.querySelector("[data-my-airport]");
    if (airport) {
      airport.disabled = !summary?.location;
      airport.title = summary?.location || "No recorded pilot location";
      airport.onclick = () => {
        if (!summary?.location) return;
        state.filters.available = {...Object.fromEntries(new FormData(form)), station:summary.location};
        state.pages.available = 1;
        refresh();
      };
    }
  }
  function chooseTab(tab) {
    clearTimeout(searchTimer);
    state.tab = tab;
    for (const button of tabButtons) {
      const selected = button.dataset.ilTab === tab;
      button.tabIndex = selected ? 0 : -1;
      button.setAttribute("aria-selected", String(selected));
      if (selected) panel.setAttribute("aria-labelledby", button.id);
    }
    showFilters();
    list.replaceChildren();
    refresh(!summary);
  }
  for (const [index, button] of tabButtons.entries()) {
    button.onclick = () => { if (state.tab !== button.dataset.ilTab) chooseTab(button.dataset.ilTab); };
    button.onkeydown = event => {
      const next = {ArrowRight:(index + 1) % 3, ArrowLeft:(index + 2) % 3, Home:0, End:2}[event.key];
      if (next == null) return;
      event.preventDefault();
      tabButtons[next].focus();
    };
  }
  dialog.querySelector("[data-il-close]").onclick = () => dialog.close();
  dialog.onclose = () => { detailSerial++; };
  root.querySelector("[data-il-refresh]").onclick = () => refresh(true);
  chooseTab(state.tab);

  async function refresh(withSummary = false) {
    const request = ++serial, tab = state.tab;
    status.textContent = "Loading Interline freight…";
    try {
      const data = await search({tab, ...state.filters[tab], page:state.pages[tab] || 1, size:state.sizes[tab] || 25,
        ...(withSummary ? {summary:1} : {})});
      if (!active() || request !== serial) return;
      if (data.stats) drawSummary(data);
      const form = filtersHost.querySelector("form");
      if (form) {
        if (form.elements.station) selectOptions(form.elements.station,
          data.stations.map(item => [item.station, `${item.station} · ${fmt(item.shipments)}`]), "All stations");
        selectOptions(form.elements.partner, data.partners.map(item => [item.code, `${item.code} · ${item.name}`]), "All partners");
        const airport = form.querySelector("[data-my-airport]");
        if (airport) {
          airport.disabled = !summary?.location;
          airport.title = summary?.location || "No recorded pilot location";
        }
      }
      state.pages[tab] = data.page;
      const station = state.filters[tab].station;
      status.textContent = data.total ? `${fmt(data.total)} ${data.total === 1 ? "record" : "records"}`
        : station ? `No matching freight at ${station}. Choose another station or change the filters.`
        : tab === "reservations" ? "You have no active Interline reservations." : "No records match these filters.";
      drawTable(data, tab);
    } catch (error) {
      if (active() && request === serial) {
        list.replaceChildren();
        status.textContent = error.message;
      }
    }
  }
  function drawTable(data, tab) {
    const historic = tab === "history";
    const heads = ["Shipment / partner","Route","Freight",historic ? "Activity (UTC)" : "Deadline (UTC)","Status","Action"];
    if (historic) heads.pop();
    const cell = (label, body) => `<td data-label="${label}">${body}</td>`;
    list.innerHTML = `${data.rows.length ? `<div class="il-scroll" tabindex="0" role="region" aria-label="Interline results">
      <table class="il-table" role="table"><thead><tr>${heads.map(label => `<th scope="col">${label}</th>`).join("")}</tr></thead>
      <tbody>${data.rows.map((row, index) => `<tr${row.mine ? ' class="il-mine"' : ""}>
        ${cell(heads[0], `<button type="button" class="otto-flight-link" data-il-inspect="${index}">${esc(row.awb)}</button>
          <b>${esc(row.description)}</b><small>${ilBadge(row.partner)} ${esc(row.partner_name || "Partner not recorded")}</small>`)}
        ${cell(heads[1], `<b class="il-mono">${esc(row.station || "—")} → ${esc(row.dest || "—")}</b>
          ${row.flight ? `<small>PAC flight ${esc(row.flight)}${row.pilot ? " · " + esc(row.mine ? "you" : row.pilot) : ""}</small>` : ""}
          ${row.carrier ? `<small>Onward ${esc(row.carrier_name || row.carrier)} ${esc(row.carrier_flight)}</small>` : ""}`)}
        ${cell(heads[2], `${row.pounds == null ? "—" : fmt(row.pounds) + " lb"}${row.pieces ? ` · ${fmt(row.pieces)} pcs` : ""}`)}
        ${cell(heads[3], esc(ilInstant(historic ? row.event_time : row.deadline)))}
        ${cell(heads[4], ilStatus(row.phase) + (row.giveback_s != null ? `<small>Giveback in ${ilSpan(row.giveback_s)}</small>` : ""))}
        ${historic ? "" : cell(heads[5], actions(row, index))}
        </tr>`).join("")}</tbody></table></div>` : ""}
      <div class="staff-table-pages il-pages">
        ${data.pages > 1 ? `<button class="btn ghost small" data-il-step="-1" ${data.page <= 1 ? "disabled" : ""}>Previous</button>` : ""}
        <span>Page ${data.page} of ${data.pages}</span>
        ${data.pages > 1 ? `<button class="btn ghost small" data-il-step="1" ${data.page >= data.pages ? "disabled" : ""}>Next</button>` : ""}
        <label>Results per page <select data-il-size>${[25,50,100].map(n => ilOption(n,n,n === data.size)).join("")}</select></label></div>`;
    list.querySelectorAll("[data-il-inspect]").forEach(button => button.onclick = () => inspect(data.rows[Number(button.dataset.ilInspect)]));
    list.querySelectorAll("[data-il-step]").forEach(button => button.onclick = () => {
      state.pages[tab] += Number(button.dataset.ilStep);
      refresh();
    });
    list.querySelector("[data-il-size]").onchange = event => { state.sizes[tab] = Number(event.target.value); state.pages[tab] = 1; refresh(); };
    bindActions(list, data.rows);
  }
  function actions(row, index) {
    return `<div class="il-actions">${row.can_hold ? `<button type="button" class="btn small" data-il-hold="${index}">Reserve · 24 h hold</button>` : ""}
      ${row.can_release ? `<button type="button" class="btn ghost small" data-il-release="${index}">Release hold</button>` : ""}
      ${row.ready ? `<button type="button" class="btn ghost small" data-il-plan="${index}">Plan PAC flight</button>` : ""}
      ${row.mine && ["reserved","in_transit","awaiting_delivery"].includes(row.phase) ? '<a href="#bids" data-il-bids>Open My bids</a>' : ""}</div>`;
  }
  async function inspect(row) {
    const request = ++detailSerial;
    const title = dialog.querySelector("h2");
    title.textContent = row.awb || "Shipment details";
    modal.innerHTML = '<p role="status">Loading shipment details…</p>';
    if (!dialog.open) dialog.showModal();
    try {
      const data = await search({shipment:row.id, ...(row.ref ? {kind:"handoff"} : {})});
      if (!active() || !dialog.open || request !== detailSerial) return;
      const item = data.shipment || data.handoff;
      title.textContent = item.awb || item.ref;
      if (data.handoff) {
        modal.innerHTML = `<h3>${esc(item.description)}</h3>${ilStatus(item.status)}
          <dl class="il-facts">${ilFacts([["Gateway", item.gateway],["Final destination", item.dest],
            ["Freight", item.lb == null ? "" : fmt(item.lb) + " lb"],["Pieces", item.pcs],
            ["PAC flight",item.flight],["Recorded handoff",ilInstant(item.flown_at)],["Partner",item.carrier_name || item.partner],
            ["Onward flight",item.carrier_flight],["Recorded delivery",item.delivered_at ? ilInstant(item.delivered_at) : ""]])}</dl>
          ${(item.fly_there || []).length ? `<p class="muted">Partners serving the destination · ${esc(item.fly_there.join(", "))}</p>` : ""}`;
        return;
      }
      modal.innerHTML = `<h3>${esc(item.description)}</h3>${ilStatus(item.phase)}
        <dl class="il-facts">${ilFacts([["Originating partner",item.partner_name],["Current station",item.station],["PAC intake gateway",item.origin || item.gateway],
          ["Final destination",item.dest],["Freight",fmt(item.pounds) + " lb"],["Pieces",item.pieces],["Delivery deadline",ilInstant(item.deadline)],
          ["Inbound flight",item.arrived_flight],["Your PAC flight",item.flight],["Handling",item.handling.join(" · ")],
          ["Hold until",item.can_release ? ilInstant(item.claimed_until) : ""]])}</dl>
        ${item.route ? `<p><b>Suggested PAC flight</b> · ${esc(item.route.id)} to ${esc(item.route.station)}
          ${item.route.via ? " · onward connection via " + esc(item.route.via) : ""}${item.route.aircraft.length ? " · scheduled types " + esc(item.route.aircraft.join(", ")) : ""}</p>` : ""}
        ${item.ready ? '<p class="muted">Review aircraft and route eligibility in Missions. A hold lasts up to 24 hours and does not book the flight.</p>' : ""}
        ${actions(item, 0)}<p role="status" data-il-action-result></p>
        <h3>Recorded journey</h3>
        ${data.movements.length ? `<ol class="il-movements">${data.movements.map(event => `<li><b>${esc(ilMovement(event))}</b>
          <small>${esc(ilInstant(event.event_time))} ${event.from_station && event.from_station !== event.to_station ? " · " + esc(event.from_station) + " → " : " · "}
          ${esc(event.to_station || "—")}${event.flight ? " · " + esc(event.flight) : ""}</small></li>`).join("")}</ol>` : '<p class="muted">No recorded cargo movements are available.</p>'}`;
      bindActions(modal, [item]);
    } catch (error) {
      if (active() && dialog.open && request === detailSerial) modal.querySelector("[role=status]").textContent = error.message;
    }
  }
  function bindActions(host, rows) {
    host.querySelectorAll("[data-il-bids]").forEach(link => link.onclick = () => { if (dialog.open) dialog.close(); });
    host.querySelectorAll("[data-il-plan]").forEach(button => button.onclick = async () => {
      const row = rows[Number(button.dataset.ilPlan)];
      button.disabled = true;
      try {
        const result = row.route ? {shipment:row} : await search({shipment:row.id});
        if (!active()) return;
        const item = result.shipment;
        if (!item.ready) { toast("This shipment is no longer available. Refresh freight."); return; }
        if (dialog.open) dialog.close();
        if (item.route) ilCarry(item.route.id, row.id);
        else ilFlightsFrom(item.station);
      } catch (error) { toast(error.message); }
      finally { button.disabled = false; }
    });
    host.querySelectorAll("[data-il-hold],[data-il-release]").forEach(button => button.onclick = async () => {
      const releasing = button.hasAttribute("data-il-release");
      const row = rows[Number(button.dataset.ilRelease ?? button.dataset.ilHold)];
      button.disabled = true;
      try {
        await api(`/api/cargo/shipments/${encodeURIComponent(row.id)}/claim`, {method:releasing ? "DELETE" : "POST"});
        if (!active()) return;
        toast(releasing ? "Interline hold released." : "Interline freight held for your next flight for up to 24 hours.");
        if (dialog.open) await inspect(row);
        await refresh(true);
      } catch (error) {
        const feedback = host.querySelector("[data-il-action-result]");
        if (feedback) feedback.textContent = error.message;
        else toast(error.message);
      } finally { button.disabled = false; }
    });
  }
}

function ilFacts(fields) {
  return fields.filter(([,value]) => value != null && value !== "").map(([label,value]) =>
    `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`).join("");
}

function ilMovement(event) {
  if (event.event_type === "FLIGHT_ARRIVAL") return event.status?.startsWith("DELIVERED") ? "Recorded final delivery" : "Recorded flight arrival";
  return ({TRANSFER_BOOKED:"Reserved on your flight", TRANSFER_RELEASED:"Reservation released", TRANSFER_CANCELLED:"Reservation cancelled",
    INTERLINE_RECEIVED:"Accepted into PAC custody", INTERLINE_PARTNER_DELIVERED:"Partner delivery recorded",
    INTERLINE_PARTNER_ACCEPTED:"Partner accepted custody", INTERLINE_PARTNER_RELEASED:"Partner released shipment",
    CLAIMED:"Held for your next flight", BOOKING_REINSTATED:"Booking reinstated"})[event.event_type] || "Recorded shipment movement";
}
