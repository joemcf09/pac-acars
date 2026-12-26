const OTTO_API = "/api/staff/otto";
const ottoTabs = {
  active: "Active Operations", dispatch: "Dispatch Flight",
  ...(typeof renderOttoPriorities === "function" ? {priorities: "Dispatch Priorities"} : {}),
  history: "Flight History"
};
const ottoNetwork = network => network === "positioning" ? "OTTO — POSITIONING" :
  network === "soc" ? "SOC services" : "Legacy scheduled";
function ottoDeadline(deadline, now, stamp) {
  if (deadline == null) return '<span class="muted">No known deadline</span>';
  const hours = (deadline-now)/3600, duration = aviation.block(Math.ceil(Math.abs(hours)*60));
  const label = hours < 0 ? `${duration} overdue` : hours <= 24 ? `Due in ${duration}` : `On time · ${duration} remaining`;
  return `${stamp(deadline)}<small class="${hours < 0 ? "otto-overdue" : hours <= 24 ? "otto-due" : ""}">${label}</small>`;
}
const ottoLoad = mode => mode === "positioning" ? "Empty positioning" : "Commercial cargo";
const ottoPounds = n => n == null ? "—" : fmt(Math.round(n)) + " lb";
const ottoMoney = (n, digits = 0) => n == null ? "—" : new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", minimumFractionDigits: 0, maximumFractionDigits: digits
}).format(n);
const ottoPost = (url, token, body) => api(url, {
  method: "POST", headers: {"Content-Type": "application/json", "X-Otto-Confirmation": token}, body
});
const ottoDefinition = fields => `<dl class="otto-facts">${fields.map(([label, value]) =>
  `<div><dt>${esc(label)}</dt><dd>${esc(value ?? "—")}</dd></div>`).join("")}</dl>`;
const ottoCostNames = {
  fuel: "Fuel", maintenance: "Maintenance", crew: "Crew", landing: "Landing", handling: "Handling",
  navigation: "Navigation", lease: "Lease", ownership: "Ownership"
};

async function renderOttoPolicy(host) {
  const endpoint = "/api/staff/otto-policy";
  try {
    let policy = await api(endpoint);
    if (!host.isConnected) return;
    host.innerHTML = `<form class="panel staff-panel staff-form otto-policy">
      <div class="staff-page-bar"><span class="tag" data-state></span><a href="#staff/otto">Open Otto workspace</a></div>
      <p class="muted">Disabling dispatch stops new releases. Committed flights continue through settlement.</p>
      <label class="otto-check"><input type="checkbox" name="enabled"> Enable Otto dispatch</label>
      <label class="field">Maximum committed flights <input name="maximum" type="number" min="1" max="100" required></label>
      <label class="field">Reason <input name="reason" maxlength="240" required></label>
      <label class="otto-check"><input type="checkbox" name="confirmed" required> Confirm these policy changes</label>
      <div class="staff-actions"><button class="btn">Save Otto policy</button><p role="status"></p></div></form>`;
    const form = host.querySelector("form");
    const update = () => {
      form.querySelector("[data-state]").textContent = policy.enabled ? "Dispatch enabled" : "Dispatch disabled";
      form.elements.enabled.checked = !!policy.enabled;
      form.elements.maximum.value = policy.maximum;
      form.elements.confirmed.checked = false;
      form.elements.reason.value = "";
    };
    update();
    form.onsubmit = async event => {
      event.preventDefault();
      const button = event.submitter, status = form.querySelector("[role=status]");
      button.disabled = true;
      try {
        policy = await ottoPost(endpoint, policy.confirmation, {
          enabled: form.elements.enabled.checked, maximum: Number(form.elements.maximum.value),
          revision: policy.revision,
          reason: form.elements.reason.value, confirmed: form.elements.confirmed.checked
        });
        update();
        status.textContent = "Otto policy saved.";
      } catch (error) {
        status.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    };
  } catch (error) {
    if (host.isConnected) host.textContent = error.message;
  }
}

function ottoPages(data) {
  const pages = Math.max(1, Math.ceil(data.total / data.size));
  return `<div class="staff-table-pages">
    <button type="button" class="btn ghost small" data-page="${data.page-1}" ${data.page <= 1 ? "disabled" : ""}>Previous</button>
    <span>Page ${data.page} of ${pages} · ${fmt(data.total)} results</span>
    <button type="button" class="btn ghost small" data-page="${data.page+1}" ${data.page >= pages ? "disabled" : ""}>Next</button>
    <label>Results per page <select data-size>${[25,50,100].map(size =>
      `<option ${size === data.size ? "selected" : ""}>${size}</option>`).join("")}</select></label></div>`;
}

function ottoHeader(key, title, filters) {
  const chosen = filters.sort === key;
  return `<th scope="col" ${chosen ? `aria-sort="${filters.dir === "desc" ? "descending" : "ascending"}"` : ""}>
    <button class="otto-sort" type="button" data-sort="${key}">${title}
      <span aria-hidden="true">${chosen ? filters.dir === "desc" ? "↓" : "↑" : "↕"}</span></button></th>`;
}

function wireOttoTable(host, filters, reload) {
  host.querySelectorAll("[data-page]").forEach(b => b.onclick = () => { filters.page = b.dataset.page; reload(); });
  host.querySelectorAll("[data-sort]").forEach(b => b.onclick = () => {
    filters.dir = filters.sort === b.dataset.sort && filters.dir !== "desc" ? "desc" : "asc";
    filters.sort = b.dataset.sort;
    filters.page = 1;
    reload();
  });
  const size = host.querySelector("[data-size]");
  if (size) size.onchange = () => { filters.size = size.value; filters.page = 1; reload(); };
}

const ottoRevenueReasons = {
  sector_revenue: "Eligible shipment revenue for this sector.",
  prepaid_recovery: "Prepaid recovery. An earlier charge covers this freight.",
  recognized_legacy: "Earlier flight records indicate revenue was already recognized.",
  sector_covered: "This sector’s share was already accounted for.",
  external_unresolved: "PAC’s share of the partner charge is unverified.",
  externally_settled: "The shipment was settled externally.",
  sector_contract: "An earlier cost-plus contract covered carriage. No separate tariff charge is recorded.",
  flight_contract: "Included in the flight-level cost-plus quote. There is no separate AWB estimate.",
  unresolved: "The shipment’s remaining charge is unverified. Check Commercial accounting in Cargo Inventory.",
  no_forward_progress: "This sector makes no qualifying progress toward the shipment’s final destination.",
  no_qualifying_movement: "There is no qualifying movement for this shipment.",
  no_carried_quantity: "There is no eligible carried quantity for this sector.",
  zero_sector_charge: "The eligible charge for this sector rounds to zero."
};

function ottoShipmentRevenue(shipments) {
  if (!shipments?.length) return "";
  return `<h4>Revenue by AWB</h4>
    <div class="staff-table-scroll"><table class="staff-table otto-table" aria-label="Estimated revenue by AWB">
      <thead><tr><th scope="col">AWB</th><th scope="col">Cargo</th><th scope="col" class="r">Sector estimate</th><th scope="col">Accounting</th></tr></thead>
      <tbody>${shipments.map(({awb, contents, sector_revenue: revenue}) => {
        const reason = revenue ? ottoRevenueReasons[revenue.reason] || ottoRevenueReasons.unresolved
          : "No per-AWB estimate was saved with this release.";
        const amount = revenue?.amount_cents == null ? "—" : ottoMoney(revenue.amount_cents / 100, 2);
        return `<tr><th scope="row" class="mono">${trackAwb(awb)}</th><td>${esc(contents || "Cargo")}</td>
          <td class="r">${esc(amount)}</td><td>${esc(reason)}</td></tr>`;
      }).join("")}</tbody></table></div>`;
}

function ottoReview(r, showTimes = true) {
  const stamp = aviation.stamp;
  const planning = r.planning_method === "simbrief" ? "SimBrief OFP" : "PAC Estimated Flight Plan";
  return `<div class="otto-review">
    ${ottoDefinition([["Flight", `${r.flight_number} · ${r.origin} → ${r.destination}`],
      ["Schedule network", ottoNetwork(r.schedule.network)], ["Aircraft", `${r.registration} · ${r.aircraft}`],
      ["Load", ottoLoad(r.loading_mode)], ["Planning method", planning],
      ["Route", r.plan?.route || r.origin + " → " + r.destination],
      ["Route distance", r.distance_nm == null ? null : fmt(Math.round(r.distance_nm)) + " nm"],
      ["Modeled block", aviation.block(r.block_min)], ["Modeled airborne", aviation.block(r.flight_min)],
      ...(r.plan ? [["OFP identifier", r.plan.identity], ["Generated", stamp(r.plan.generated)], ["Source", r.plan.provenance]] : []),
      ...(showTimes ? [["Planned departure", stamp(r.planned_out)], ["Estimated arrival", stamp(r.planned_in)]] : [])])}
    <h4>Payload and fuel plan</h4>
    ${ottoDefinition([["Selected payload", `${ottoPounds(r.payload_lbs)} selected`],
      ["Maximum payload", ottoPounds(r.room_lbs)], ["Payload utilization", r.room_lbs ? Math.round(100*r.payload_lbs/r.room_lbs) + "%" : "—"],
      ...(r.available_volume_m3 ? [["Volume utilization", Math.round(100*r.volume_m3/r.available_volume_m3) + "%"]] : []),
      ["Fuel onboard", r.onboard_fuel_lbs == null ? r.fuel_reason || "Unavailable" : ottoPounds(r.onboard_fuel_lbs)],
      ["Estimated uplift", r.uplift_lbs == null ? "Unavailable" : ottoPounds(r.uplift_lbs)],
      ["Planned block fuel", ottoPounds(r.fuel.block)], ["Modeled fuel consumption", ottoPounds(r.fuel_used_lbs)]])}
    ${r.zone_ack ? `<p class="notice">${esc(r.zone_ack.assessment.text)} Acknowledged by ${esc(r.zone_ack.by)}.</p>` : ""}
    <h4>Financial estimate</h4>
    ${ottoDefinition([["Calculation", r.pricing], ["Estimated freight revenue", ottoMoney(r.revenue)],
      ...Object.entries(r.costs || {}).map(([key, value]) => [ottoCostNames[key] || key.replaceAll("_", " "), ottoMoney(value)]),
      ["Total estimated expenses", ottoMoney(r.cost)], [r.profit < 0 ? "Estimated loss" : "Estimated contribution", ottoMoney(r.profit)]])}
    ${r.profit < 0 ? '<p class="notice">Estimated expenses exceed revenue.</p>' : ""}
    ${r.zero_reason ? `<p class="muted">${esc(r.zero_reason)}</p>` : ""}
    ${ottoShipmentRevenue(r.shipments)}
  </div>`;
}

async function staffOtto() {
  const root = $("#staffBody");
  const active = () => root.isConnected && !$("#view-staff").hidden && S.staffTab === "otto";
  const state = {
    tab: "active", active: {sort: "committed_at", dir: "desc"}, dispatch: {sort: "flight", dir: "asc", ready: "1", freight: "1"},
    history: {sort: "committed_at", dir: "desc"}
  };
  root.innerHTML = `<section class="panel staff-panel otto-workspace">
    <div class="staff-page-bar"><p data-policy class="muted">Loading Otto flights…</p>
      <button type="button" class="btn ghost small" data-refresh>Refresh</button></div>
    <nav class="staff-actions otto-tabs" aria-label="Otto operations">${Object.entries(ottoTabs).map(([key, label]) =>
      `<button type="button" class="btn ghost" data-tab="${key}" ${key === "dispatch" ? "hidden" : ""}>${label}</button>`).join("")}</nav>
    <p role="status" data-feedback></p><div data-work></div>
    <dialog class="otto-dialog" data-details-dialog aria-labelledby="ottoDialogTitle"></dialog>
  </section>`;
  const work = root.querySelector("[data-work]"), feedback = root.querySelector("[data-feedback]");
  const policy = root.querySelector("[data-policy]"), dialog = root.querySelector("dialog");
  let version = 0, data, clockOffset = 0, lastUpdated = 0, operationTable, catalog, catalogNetwork;
  const query = new URLSearchParams(location.hash.split("?")[1]);
  state.priorities = {dep:query.get("dep") || "", arr:query.get("arr") || "", type:"", mode:"", hours:"48", outcome:"positive", sort:"contribution", page:1};
  let dispatchMode = query.get("tab") === "positioning" ? "positioning" : "scheduled";
  let updatePriorities;
  const airportCache = new Map();
  function searchAirports(query) {
    const key = query.trim().toUpperCase();
    if (key.length < 2) return Promise.resolve([]);
    if (!airportCache.has(key)) {
      if (airportCache.size >= 60) airportCache.delete(airportCache.keys().next().value);
      const pending = api(OTTO_API + "?" + new URLSearchParams({airport_search:key}))
        .then(result => result.airports).catch(error => { airportCache.delete(key); throw error; });
      airportCache.set(key, pending);
    }
    return airportCache.get(key);
  }
  const modePicker = () => `<label class="field">Dispatch mode
    <select data-dispatch-mode><option value="scheduled" ${dispatchMode === "scheduled" ? "selected" : ""}>Scheduled Flight</option>
      <option value="positioning" ${dispatchMode === "positioning" ? "selected" : ""}>Unscheduled Positioning</option></select></label>`;
  function wireDispatchMode() {
    work.querySelector("[data-dispatch-mode]").onchange = event => { dispatchMode = event.target.value; showSearch(); };
  }
  const now = () => Date.now()/1000 + clockOffset;
  const stamp = aviation.stamp;
  const buttonList = [...root.querySelectorAll("[data-tab]")];
  const dispatchTab = root.querySelector('[data-tab="dispatch"]');
  const post = (url, body) => ottoPost(url, data.confirmation, body);
  const viewError = error => { if (active()) feedback.textContent = error.message; };

  function showPolicy() {
    policy.textContent = `${ottoNetwork(data.network)} · Dispatch ${data.config.enabled ? "enabled" : "disabled"} · ${data.count} of ${data.config.maximum} committed`;
  }

  function tick() {
    if (state.tab !== "active" || !operationTable?.isConnected) return;
    for (const node of operationTable.querySelectorAll("[data-progress]")) {
      const f = data.flights[Number(node.dataset.progress)];
      const left = f.in_at-now();
      let label = "Awaiting departure", progress = 0;
      if (f.issue) label = "Recovery required";
      else if (f.status === "Settling" || f.expedited_at || left <= 0) {
        label = "Pending settlement";
        progress = 100;
      } else if (f.status === "Enroute") {
        label = aviation.block(Math.ceil(left/60)) + " remaining";
        progress = Math.max(0, Math.min(100, 100*(now()-f.departed_at)/(f.in_at-f.departed_at)));
      }
      node.querySelector("progress").value = progress;
      node.querySelector("small").textContent = label;
    }
    const status = work.querySelector("[data-updated]");
    status.textContent = (Date.now() - lastUpdated > 45000 ? "Status may be stale · " : "") +
      "Updated " + stamp(lastUpdated/1000+clockOffset);
  }

  function showOperations() {
    const filters = state[state.tab], isActive = state.tab === "active";
    if (!work.querySelector("[data-operational-table]")) {
      const label = (key, title, max) => `<label>${title}<input name="${key}" maxlength="${max}" value="${esc(filters[key] || "")}"></label>`;
      work.innerHTML = `<div data-summary></div><form data-filters class="staff-filters">
        <label>Status<select name="status"><option value="">All statuses</option>
          ${(isActive ? ["Committed","Enroute","Settling","Recovery"] : ["Completed","Cancelled"]).map(status =>
            `<option ${filters.status === status ? "selected" : ""}>${status}</option>`).join("")}</select></label>
        ${label("flight_number", "Flight number", 24)}${label("dep","Origin airport",80)}${label("arr","Destination airport",80)}
        ${label("aircraft","Tail or type",24)}
        <button class="btn ghost">Filter flights</button></form>
        ${isActive ? '<p class="muted" data-updated></p>' : ""}
        <div data-operational-table></div>`;
      const filterForm = work.querySelector("form");
      const origin = ottoAirport(filterForm.elements.dep, "Origin airport", searchAirports);
      const destination = ottoAirport(filterForm.elements.arr, "Destination airport", searchAirports);
      filterForm.onsubmit = async event => {
        event.preventDefault();
        if (!await origin() || !await destination() || !filterForm.isConnected) return;
        Object.assign(filters, Object.fromEntries(new FormData(filterForm)), {page: 1});
        refresh();
      };
    }
    if (isActive) work.querySelector("[data-summary]").innerHTML = ottoDefinition([
      ["Commitments", `${data.count} / ${data.config.maximum}`], ["Awaiting departure", data.summary.Committed || 0],
      ["Enroute", data.summary.Enroute || 0], ["Pending settlement", data.summary.Settling || 0],
      ["Recovery required", data.summary.Recovery || 0]]);
    operationTable = work.querySelector("[data-operational-table]");
    operationTable.innerHTML = `<div class="table-wrap"><table class="staff-table otto-table"><thead><tr>
      ${ottoHeader("flight_number","Flight",filters)}${ottoHeader("registration","Aircraft and load",filters)}
      ${ottoHeader("out_at","Departure",filters)}${ottoHeader("in_at","Arrival",filters)}${ottoHeader("status","Status",filters)}
      <th>${isActive ? "Progress" : "Settled revenue / expense"}</th><th>Dispatched by</th><th>Release</th></tr></thead><tbody>
      ${data.flights.map((f, i) => `<tr><td><b>${esc(f.flight_number)}</b> · ${esc(f.dep)} → ${esc(f.arr)}
        <small>${ottoNetwork(f.network)}</small></td>
        <td>${esc(f.registration)} · ${esc(f.aircraft)}<small>${f.loading_mode === "positioning" ? ottoLoad(f.loading_mode) : ottoPounds(f.payload_lbs)}</small></td>
        <td>${stamp(f.departed_at ?? f.out_at)}</td><td>${stamp(f.arrived_at ?? f.in_at)}
          ${f.expedited_at ? `<small>Planned ${stamp(f.in_at)}</small>` : ""}<small>${aviation.block(f.block_min)} modeled</small></td>
        <td>${esc(f.status)}${f.expedited_at ? '<small>Expedited arrival</small>' : ""}${f.issue ? `<small>${esc(f.issue)}</small>` : ""}</td>
        <td>${isActive ? `<div data-progress="${i}"><progress max="100" value="0" aria-label="Flight progress"></progress><small></small></div>` :
          `${ottoMoney(f.revenue)} / ${ottoMoney(f.cost)}`}</td>
        <td>${esc(f.actor)}</td><td><button class="btn ghost small" type="button" data-record="${i}">Details</button></td></tr>`).join("") ||
      `<tr><td colspan="8">No ${isActive ? "active" : "historical"} Otto flights match these filters.</td></tr>`}
      </tbody></table></div>${ottoPages(data)}`;
    operationTable.querySelectorAll("[data-record]").forEach(button => button.onclick = () =>
      showRecord(data.flights[Number(button.dataset.record)]));
    wireOttoTable(operationTable, filters, refresh);
    tick();
  }

  async function showRecord(flight) {
    const selectedVersion = version;
    try {
      const url = OTTO_API + "/" + encodeURIComponent(flight.id);
      const record = await api(url);
      if (!active() || selectedVersion !== version) return;
      const r = record.release, t = record.timing;
      const actions = [
        ...(data.can_dispatch && record.status === "Committed" && now() < t.out_at ? [["cancel", "Cancel release"]] : []),
        ...(data.can_dispatch && t.issue ? [["retry", "Retry settlement"]] : []),
        ...(record.can_expedite ? [["expedite", "Expedite Arrival"]] : [])
      ];
      dialog.innerHTML = `<div class="staff-page-bar"><h3 id="ottoDialogTitle">${esc(r.flight_number)} · ${esc(r.origin)} → ${esc(r.destination)}</h3>
        <button type="button" class="btn ghost small" data-close>Close</button></div>
        <p>${esc(record.status)}${t.expedited_at ? " · Expedited arrival" : ""}</p>
        ${ottoDefinition([["Dispatched by", t.actor], ["Planned departure", stamp(t.out_at)], ["Actual departure", stamp(t.departed_at)],
          ["Planned arrival", stamp(t.in_at)], ["Actual arrival", stamp(t.arrived_at)], ["Settlement completed", stamp(t.completed_at)],
          ...(t.expedited_at ? [["Expedited arrival requested", stamp(t.expedited_at)], ["Authorized by", t.expedited_by],
            ["Reason for expediting", t.expedite_reason]] : [])])}
        ${t.issue ? `<p class="notice">${esc(t.issue)}</p>` : ""}
        ${actions.length ? `<div class="staff-actions">${actions.map(([value,label]) =>
          `<button type="button" class="btn ghost small" data-flight-action="${value}">${label}</button>`).join("")}</div>` : ""}
        <form class="staff-form otto-action" data-action-form hidden></form>
        ${ottoReview(r, false)}
        ${r.positioning ? `<p>Positioning sector ${r.positioning.sequence} of ${r.positioning.sectors.length}</p>${ottoItinerary(r.positioning)}` : ""}
        <h4>Cargo manifest</h4>${r.shipments.length ? `<ul>${r.shipments.map(item =>
          `<li>${esc(item.awb)} · ${esc(item.contents)} · ${ottoPounds(item.weight_lbs)}</li>`).join("")}</ul>` : "<p>Empty positioning</p>"}
        <h4>Settlement</h4>${record.settlement ? ottoDefinition([
          ["Final revenue", ottoMoney(record.settlement.revenue)], ["Final expenses", ottoMoney(record.settlement.total_cost)],
          ["Final contribution", ottoMoney(record.settlement.profit)], ["Fuel method", record.settlement.fuel_settlement?.method],
          ...(r.positioning ? [["Modeled arrival fuel", ottoPounds(record.settlement.modeled_arrival_fuel_lbs)]] : [])
        ]) : `<p>${record.status === "Cancelled" ? "Release cancelled." : "Settlement pending."}</p>`}
        <h4>Operational events</h4><ol>${record.events.map(item => `<li>${stamp(item.occurred_at)} · ${esc(item.event.replaceAll("_"," "))}
          ${item.actor ? " · " + esc(item.actor) : ""}${item.detail.reason ? " · " + esc(item.detail.reason) : ""}</li>`).join("")}</ol>
        <details><summary>Release identifiers</summary><p>${esc(record.id)} · ${esc(r.schedule.id)}</p></details>`;
      dialog.querySelector("[data-close]").onclick = () => dialog.close();
      dialog.querySelectorAll("[data-flight-action]").forEach(button => button.onclick = () => {
        const action = button.dataset.flightAction, form = dialog.querySelector("[data-action-form]");
        form.hidden = false;
        form.innerHTML = `<h4>${esc(button.textContent)}</h4>
          ${action === "expedite" ? `<p>Finish ${r.positioning ? "sector " + r.positioning.sequence : "this flight"}
            at ${esc(r.destination)} using the modeled fuel, duration and costs.</p>` : ""}
          <label class="field">Audit reason <input name="reason" maxlength="240" required></label>
          <label class="otto-check"><input type="checkbox" name="confirm" required> Confirm ${esc(button.textContent.toLowerCase())}</label>
          <div class="staff-actions"><button class="btn">Confirm action</button><button type="button" class="btn ghost" data-back>Back</button></div>
          <p role="status"></p>`;
        form.querySelector("[data-back]").onclick = () => { form.hidden = true; button.focus(); };
        form.onsubmit = async event => {
          event.preventDefault();
          event.submitter.disabled = true;
          try {
            await post(url + (action === "expedite" ? "/expedite" : "/recovery"),
              {action, reason: form.elements.reason.value, confirmed: form.elements.confirm.checked});
            dialog.close();
            await refresh();
            if (active()) feedback.textContent = action === "expedite" ? "Expedited arrival queued for settlement." : "Otto release updated.";
          } catch (error) {
            form.querySelector("[role=status]").textContent = error.message;
          } finally { event.submitter.disabled = false; }
        };
        form.elements.reason.focus();
      });
      dialog.showModal();
    } catch (error) { viewError(error); }
  }

  async function searchRoutes() {
    const filters = state.dispatch;
    const attempt = ++version;
    try {
      const results = await api(OTTO_API + "/schedules?" + new URLSearchParams(filters));
      if (!active() || attempt !== version) return;
      const area = work.querySelector("[data-routes]");
      area.innerHTML = `<div class="table-wrap"><table class="staff-table otto-table"><thead><tr>
        ${ottoHeader("flight","Flight",filters)}${ottoHeader("dep","Origin",filters)}${ottoHeader("arr","Destination",filters)}
        ${ottoHeader("out","Departure",filters)}<th>Block</th>${ottoHeader("aircraft_count","Ready aircraft",filters)}
        ${ottoHeader("freight_lbs","Eligible freight",filters)}<th>Dispatch</th></tr></thead><tbody>
        ${results.schedules.map((r,i) => `<tr><td>${esc(r.flight)}</td><td>${esc(r.dep)}</td><td>${esc(r.arr)}</td>
          <td>${r.out ? stamp(r.out) : "Reusable route"}</td><td>${aviation.block(r.block_min)}</td><td>${r.aircraft_count}</td>
          <td>${ottoPounds(r.freight_lbs)}</td><td><button type="button" class="btn ghost small" data-route="${i}">Dispatch with Otto</button></td></tr>`).join("") ||
          '<tr><td colspan="8">No eligible scheduled flights match these filters.</td></tr>'}
        </tbody></table></div>${ottoPages(results)}`;
      area.querySelectorAll("[data-route]").forEach(button => button.onclick = () =>
        prepareRoute(results.schedules[Number(button.dataset.route)], results.network));
      wireOttoTable(area, filters, searchRoutes);
    } catch (error) { if (attempt === version) viewError(error); }
  }

  async function showSearch() {
    if (!data.can_dispatch || !data.config.enabled) {
      work.innerHTML = '<p>Otto dispatch is unavailable for this session or disabled in Feature Management.</p>';
      return;
    }
    const attempt = ++version;
    if (dispatchMode === "positioning") {
      work.innerHTML = modePicker() + '<p role="status">Loading available aircraft…</p>';
      wireDispatchMode();
      try {
        const positioningFleet = await api(OTTO_API + "/options?network=positioning");
        if (!active() || attempt !== version) return;
        work.innerHTML = modePicker() + `<form class="staff-form otto-release">
          <label class="field">Aircraft <select name="registration" aria-label="Aircraft" required><option value="">Choose an available aircraft</option>
            ${positioningFleet.aircraft.map(f => `<option value="${esc(f.reg)}">${esc(f.reg)} · ${esc(f.type)} · ${esc(f.location)}</option>`).join("")}</select></label>
          <div data-positioning-aircraft></div>
          <label class="field">Destination airport <input name="destination" maxlength="80" required></label>
          <div class="staff-actions"><label class="field">Departure <select name="departure_mode">
              <option value="now">Depart now</option><option value="later">Schedule departure</option></select></label>
            <label class="field" hidden>Scheduled departure (UTC)<input name="departure" type="datetime-local"></label></div>
          <label class="field">Planning method <select name="planning_method">
            <option value="estimated">PAC Estimated Flight Plan</option><option value="simbrief">SimBrief Operational Flight Plan</option></select></label>
          <div class="staff-actions"><button class="btn">Plan positioning route</button></div>
          <p role="status" data-positioning-status></p><div data-positioning-plan></div></form>`;
        wireDispatchMode();
        wireOttoPositioning(work.querySelector("form"), positioningFleet.aircraft, searchAirports, post, () => selectTab("active"));
      } catch (error) { if (active() && attempt === version) viewError(error); }
      return;
    }
    if (!catalog || catalogNetwork !== data.network) {
      work.innerHTML = '<p role="status">Loading the scheduled network…</p>';
      try {
        const result = await api(OTTO_API + "/schedules?catalog=1");
        if (!active() || attempt !== version) return;
        catalog = result;
        catalogNetwork = data.network;
      } catch (error) { if (attempt === version) viewError(error); return; }
    }
    const filters = state.dispatch;
    work.innerHTML = modePicker() + `<form class="staff-filters">
      <label>Flight number<input name="flight" maxlength="24" value="${esc(filters.flight || "")}"></label>
      <label>Origin airport<input name="dep" maxlength="80" value="${esc(filters.dep || "")}"></label>
      <label>Destination airport<input name="arr" maxlength="80" value="${esc(filters.arr || "")}"></label>
      <label>Aircraft type<input name="type" list="otto-type-choices" autocomplete="off" maxlength="12" value="${esc(filters.type || "")}"></label>
      <datalist id="otto-type-choices">${Object.entries(catalog.types).map(([code, name]) =>
        `<option value="${esc(code)}" label="${esc(name)}"></option>`).join("")}</datalist>
      ${data.network === "soc" ? `<label>Departure date (UTC)<input type="date" name="date" value="${esc(filters.date || "")}"></label>` : ""}
      <div class="otto-options">
        <label class="otto-check"><input type="checkbox" name="ready" value="1" ${filters.ready ? "checked" : ""}> Ready aircraft at origin</label>
        <label class="otto-check"><input type="checkbox" name="freight" value="1" ${filters.freight ? "checked" : ""}> Eligible transfer freight</label></div>
      <button class="btn">Find scheduled flights</button><button type="button" class="btn ghost" data-clear>Clear Filters</button></form>
      <div data-routes></div>`;
    wireDispatchMode();
    const search = work.querySelector("form");
    const fields = search.elements;
    const origins = catalog.airport_refs.filter(a => Object.hasOwn(catalog.destinations, a.icao));
    const allDestinations = new Set(Object.values(catalog.destinations).flat());
    const origin = ottoAirport(fields.dep, "Origin airport", query => ottoAirportMatches(origins, query), code => {
      if (code && fields.arr.value && !catalog.destinations[code]?.includes(fields.arr.value)) fields.arr.value = "";
      fields.arr.setCustomValidity("");
    });
    const destination = ottoAirport(fields.arr, "Destination airport", query => {
      const codes = catalog.destinations[fields.dep.value];
      return ottoAirportMatches(catalog.airport_refs.filter(a => codes ? codes.includes(a.icao) : allDestinations.has(a.icao)), query);
    });
    fields.type.oninput = () => {
      fields.type.value = fields.type.value.toUpperCase().trim();
      fields.type.setCustomValidity("");
    };
    search.onsubmit = async event => {
      event.preventDefault();
      if (!await origin() || !await destination() || !search.isConnected) return;
      if (fields.type.value && !Object.hasOwn(catalog.types, fields.type.value)) {
        fields.type.setCustomValidity("Select one of the displayed choices.");
        fields.type.reportValidity();
        return;
      }
      Object.assign(filters, {ready: "", freight: ""}, Object.fromEntries(new FormData(search)), {page: 1});
      feedback.textContent = "";
      searchRoutes();
    };
    for (const key of ["ready", "freight"]) search.elements[key].onchange = () => search.requestSubmit();
    search.querySelector("[data-clear]").onclick = () => {
      state.dispatch = {sort: "flight", dir: "asc", size: filters.size || 25, ready: "1", freight: "1"};
      showSearch();
    };
    searchRoutes();
  }

  async function showPriorities() {
    const attempt = ++version;
    if (!work.querySelector("[data-priority-results]")) {
      updatePriorities = renderOttoPriorities(work,state.priorities,showPriorities,r =>
        prepareRoute({id:r.schedule.id,dep:r.origin,arr:r.destination},r.schedule.network,r));
    }
    try {
      work.querySelector("[data-priority-scope]").textContent = "Evaluating current station freight and ready aircraft…";
      const result = await api(OTTO_API + "/priorities?" + new URLSearchParams(state.priorities));
      if (active() && attempt === version) updatePriorities(result);
    } catch (error) { if (attempt === version) viewError(error); }
  }

  async function prepareRoute(source, network, proposal = null) {
    const attempt = ++version;
    const spec = {network, source_id: source.id};
    const optionURL = filter => OTTO_API + "/options?" + new URLSearchParams({...spec, ...filter});
    try {
      const choices = await api(optionURL(typeof wireOttoCargo === "function" ? {cargo_scope:"all_available"} : {}));
      if (proposal && (!choices.aircraft.some(f => f.reg === proposal.registration) ||
          proposal.cargo_ids.some(id => !choices.cargo.some(item => item.id === id && item.routing?.route_compatible !== false)))) {
        feedback.textContent = "This recommendation is stale. Refresh Dispatch Priorities before planning.";
        return;
      }
      if (!active() || attempt !== version) return;
      work.innerHTML = `<form class="staff-form otto-release">
        <div class="staff-page-bar"><h3>${esc(choices.flight)} · ${esc(source.dep)} → ${esc(source.arr)}</h3>
          <button type="button" class="btn ghost" data-back>Back to scheduled flights</button></div>
        ${choices.scheduled_out ? `<p>Published departure ${stamp(choices.scheduled_out)} · Arrival ${stamp(choices.scheduled_in)}</p>`
          : `<div class="staff-actions"><label class="field">Departure
              <select name="departure_mode"><option value="now">Depart now</option><option value="later">Schedule departure</option></select></label>
              <label class="field" hidden>Scheduled departure (UTC)<input name="departure" type="datetime-local"></label></div>`}
        <label class="field">Aircraft <select name="registration" required>
          <option value="">${choices.aircraft.length ? "Choose an aircraft" : "No eligible aircraft at origin"}</option>
          ${choices.aircraft.map(f => `<option value="${esc(f.reg)}">${esc(f.reg)} · ${esc(f.type)}${f.scheduled_type ? " · Scheduled type" : ""}</option>`).join("")}</select></label>
        ${choices.aircraft_issue ? `<p class="notice">${esc(choices.aircraft_issue)}</p>` : ""}
        <div data-plan></div>
        <label class="field">Loading mode <select name="loading_mode"><option value="commercial">Commercial cargo</option>
          <option value="positioning">Empty positioning</option></select></label>
        <div data-positioning hidden><p>Empty positioning earns no freight revenue and incurs normal operating expenses.</p>
          <label class="otto-check"><input type="checkbox" name="confirm_empty"> Confirm empty positioning with zero cargo</label></div>
        <div data-cargo><div class="staff-page-bar"><h4>Cargo Transfer</h4>
          <label>Filter cargo <input type="search" data-cargo-filter placeholder="AWB, description or destination"></label></div>
          <div class="staff-table-scroll"><table class="staff-table otto-table"><thead><tr>
            <th scope="col"><input type="checkbox" data-bulk aria-label="Select visible AWBs"></th><th>AWB</th><th>Cargo</th>
            <th>Weight</th><th>Pieces</th><th>Final destination</th><th>Onward movement</th><th>Deadline</th></tr></thead><tbody>
            ${choices.cargo.map((item,i) => `<tr data-cargo-row="${i}"><td><input type="checkbox" name="cargo" value="${esc(item.id)}"
                aria-label="Select AWB ${esc(item.awb)}"></td><td>${esc(item.awb)}</td><td>${esc(item.commodity)}</td>
              <td>${ottoPounds(item.gross_weight_lbs)}</td><td>${esc(item.pieces ?? "—")}</td><td>${esc(item.destination)}</td>
              <td>${item.truck ? "Ground transfer" : item.destination === source.arr ? "Final delivery" : "Onward air transfer"}</td>
              <td>${ottoDeadline(item.customer_deadline, choices.now, stamp)}</td></tr>`).join("") ||
              '<tr><td colspan="8">No eligible freight at this station.</td></tr>'}</tbody></table></div>
          <div data-payload class="otto-payload"></div></div>
        <section class="otto-plan-section"><h4>Flight Planning</h4>
          <label class="field">Planning method <select name="planning_method">
            <option value="estimated">PAC Estimated Flight Plan</option><option value="simbrief">SimBrief Operational Flight Plan</option>
          </select></label>
          <div data-simbrief hidden>
            <div class="staff-actions">
              <button type="button" class="btn ghost" data-generate>Generate SimBrief OFP</button>
              <button type="button" class="btn ghost" data-import="generated" disabled>Import generated OFP</button>
              <button type="button" class="btn ghost" data-import="latest">Import my latest OFP</button>
            </div>
            <label class="field">SimBrief OFP ID <input name="ofp_id" maxlength="32"></label>
            <label class="field">SimBrief JSON or XML <textarea name="ofp_raw" rows="3"></textarea></label>
            <button type="button" class="btn ghost" data-import="manual">Validate imported OFP</button>
            <p role="status" data-ofp-status>Awaiting generation or import.</p>
          </div>
          <p class="notice" data-zone hidden></p>
          <label class="otto-check" data-ack hidden><input type="checkbox" name="zone_ack"> Acknowledge this caution area</label>
        </section>
        <p role="status" data-prepare-status></p>
        <div class="staff-actions"><button class="btn" data-preview disabled>Review release</button></div><div data-review></div></form>`;
      const form = work.querySelector("form"), review = form.querySelector("[data-review]");
      const prepareStatus = form.querySelector("[data-prepare-status]"), preview = form.querySelector("[data-preview]");
      const cargo = form.querySelector("[data-cargo]"), inputs = [...cargo.querySelectorAll("[name=cargo]")];
      const cargoRows = [...cargo.querySelectorAll("[data-cargo-row]")], bulk = cargo.querySelector("[data-bulk]");
      const sb = form.querySelector("[data-simbrief]"), planStatus = sb.querySelector("[data-ofp-status]");
      const zone = form.querySelector("[data-zone]"), ack = form.querySelector("[data-ack]");
      let edit = 0, planRequest = 0, plan = null, committedPlan = null, committing = false;
      let generatedId = "", zoneConfirmation = null;
      const method = () => form.elements.planning_method.value;
      const setZone = (assessment, token = null) => {
        zone.hidden = !assessment;
        zone.textContent = assessment?.text || "";
        ack.hidden = !token;
        form.elements.zone_ack.checked = false;
        zoneConfirmation = token;
      };
      const invalidate = () => { edit++; review.replaceChildren(); };
      const releaseInput = () => {
        const departure = form.elements.departure_mode?.value === "later" ? form.elements.departure.value : "";
        return {...spec, departure: departure ? departure + "Z" : null, registration: form.elements.registration.value,
          cargo_ids: inputs.filter(node => node.checked).map(node => node.value), loading_mode: form.elements.loading_mode.value,
          confirm_empty: form.elements.confirm_empty.checked, planning_method: method(),
          plan_token: committedPlan?.plan_token, zone_ack: form.elements.zone_ack.checked ? zoneConfirmation : null};
      };
      const sum = (items, key) => items.reduce((total, item) => total + (Number(item[key]) || 0), 0);
      function selection() {
        const selected = choices.cargo.filter((_, i) => inputs[i].checked);
        const pounds = sum(selected, "gross_weight_lbs"), cubic = sum(selected, "volume_m3");
        const knownVolume = selected.every(item => item.volume_m3 != null);
        const room = method() === "simbrief" ? committedPlan?.plan.room_lbs ?? plan?.max_payload_lbs : plan?.room_lbs;
        const percent = room ? Math.round(100*pounds/room) : 0;
        const volume = plan?.volume_m3 && knownVolume ? Math.round(100*cubic/plan.volume_m3) + "%" : "—";
        const tooHeavy = room != null && pounds > room;
        const tooLarge = !!plan?.volume_m3 && knownVolume && cubic > plan.volume_m3+.01;
        const positioning = form.elements.loading_mode.value === "positioning";
        const visible = inputs.filter((_, i) => !cargoRows[i].hidden);
        bulk.disabled = !visible.length;
        bulk.checked = visible.length > 0 && visible.every(input => input.checked);
        bulk.indeterminate = !bulk.checked && visible.some(input => input.checked);
        cargo.querySelector("[data-payload]").innerHTML = `<progress max="100" value="${Math.min(100,percent)}" aria-label="Payload utilization"></progress>
          <span>${selected.length} AWBs · ${ottoPounds(pounds)} selected · ${ottoPounds(room)} maximum
          ${room != null ? ` · ${ottoPounds(room-pounds)} remaining · ${percent}% payload` : ""}
          ${plan?.volume_m3 ? " · " + volume + " volume" : ""}</span>`;
        const tooMany = selected.length > 100;
        const overLimit = tooHeavy || tooLarge || tooMany;
        if (overLimit) prepareStatus.textContent = tooMany ? "Select at most 100 AWBs." :
          tooHeavy ? "Selected freight exceeds the payload limit." : "Selected freight exceeds the volume limit.";
        else if (prepareStatus.dataset.capacity === "1") prepareStatus.textContent = "";
        prepareStatus.dataset.capacity = overLimit ? "1" : "0";
        const ready = !!plan && (positioning ? form.elements.confirm_empty.checked : (selected.length > 0 || choices.unified_persistent_cargo) && !overLimit);
        sb.querySelector("[data-generate]").disabled = !ready;
        sb.querySelectorAll("[data-import]").forEach(button => {
          button.disabled = !ready || (button.dataset.import === "generated" && !generatedId);
        });
        const usable = method() === "simbrief" ? !!committedPlan : !plan?.estimated_error && choices.zone?.level !== "restricted";
        preview.disabled = !ready || !usable || committing || (!!zoneConfirmation && !form.elements.zone_ack.checked);
      }
      function selectCargoIds(ids) {
        if (typeof picker !== "undefined") {
          picker.setSelection(ids);
        } else {
          const selected = new Set(ids);
          inputs.forEach(input => { input.checked = selected.has(input.value); });
        }
      }
      const automatic = choices.unified_persistent_cargo ? document.createElement("button") : null;
      if (automatic) {
        automatic.type = "button";
        automatic.className = "btn ghost small";
        automatic.dataset.autoCargo = "";
        automatic.textContent = "Allocate automatically";
        automatic.disabled = true;
        cargo.querySelector("h4").after(automatic);
      }
      if (automatic) automatic.onclick = async () => {
        const snapshot = edit, registration = form.elements.registration.value;
        automatic.disabled = true;
        try {
          const departure = releaseInput().departure;
          const result = await api(optionURL({registration, automatic: "1", ...(departure ? {departure} : {})}));
          if (!form.isConnected || snapshot !== edit) return;
          selectCargoIds(result.automatic_cargo_ids || []);
          changeRelease("cargo");
        } catch (error) {
          if (form.isConnected && snapshot === edit) prepareStatus.textContent = error.message;
        } finally {
          if (form.isConnected) automatic.disabled = !form.elements.registration.value;
        }
      };
      async function planTail() {
        const requested = ++planRequest, registration = form.elements.registration.value;
        plan = null;
        if (automatic) automatic.disabled = !registration;
        const target = form.querySelector("[data-plan]");
        target.textContent = registration ? "Calculating aircraft limits…" : "";
        prepareStatus.textContent = "";
        selection();
        if (!registration) return;
        try {
          const departure = releaseInput().departure;
          const result = await api(optionURL(departure ? {registration, departure} : {registration}));
          if (!form.isConnected || requested !== planRequest) return;
          plan = result;
          target.innerHTML = ottoDefinition([["Current station", plan.location], ["Serviceability", "Available"],
            ["Fuel onboard", plan.onboard_fuel_lbs == null ? plan.fuel_reason || "Unavailable" : ottoPounds(plan.onboard_fuel_lbs)],
            ["Maximum allowable payload", ottoPounds(plan.room_lbs)],
            ["Trip fuel", ottoPounds(plan.fuel?.trip)], ["Planned block fuel including reserves", ottoPounds(plan.fuel?.block)],
            ["Estimated uplift", plan.uplift_lbs == null ? "Unavailable" : ottoPounds(plan.uplift_lbs)],
            ["Estimated block", aviation.block(plan.block_min)],
            ["Estimated arrival (UTC)", plan.estimated_in ? stamp(plan.estimated_in) : null]]);
          if (plan.estimated_error && method() === "estimated") setZone({text:plan.estimated_error});
        } catch (error) {
          if (requested === planRequest) {
            target.textContent = "";
            prepareStatus.textContent = error.message + " Choose another aircraft or refresh the route.";
          }
        }
        selection();
      }
      const back = form.querySelector("[data-back]");
      if (proposal) back.textContent = "Back to Dispatch Priorities";
      back.onclick = proposal ? showPriorities : showSearch;
      form.onchange = event => {
        if (!event.target.matches("[data-cargo-filter]")) changeRelease(event.target);
      };
      function changeRelease(field) {
        field = field.name ?? field;
        invalidate();
        if (field === "zone_ack") { selection(); return; }
        committedPlan = null;
        if (!["ofp_id", "ofp_raw"].includes(field)) generatedId = "";
        planStatus.textContent = "Regeneration or revalidation required after a change.";
        sb.hidden = method() !== "simbrief";
        setZone(method() === "estimated" ? choices.zone || (plan?.estimated_error && {text:plan.estimated_error}) :
          choices.zone?.restricted_airport ? choices.zone : null);
        if (field === "registration") planTail();
        if (field === "departure_mode") {
          const scheduled = form.elements.departure_mode.value === "later";
          form.elements.departure.closest("label").hidden = !scheduled;
          form.elements.departure.required = scheduled;
        }
        if (["departure", "departure_mode"].includes(field)) planTail();
        if (field === "loading_mode") {
          const empty = form.elements.loading_mode.value === "positioning";
          cargo.hidden = empty;
          form.querySelector("[data-positioning]").hidden = !empty;
          form.elements.confirm_empty.checked = false;
          if (empty) inputs.forEach(input => { input.checked = false; });
        }
        if (field === bulk) inputs.forEach((input,i) => { if (!cargoRows[i].hidden) input.checked = bulk.checked; });
        selection();
      };
      cargo.querySelector("[data-cargo-filter]").oninput = event => {
        const filter = event.target.value.trim().toUpperCase();
        cargoRows.forEach((row,i) => {
          const item = choices.cargo[i];
          row.hidden = !`${item.awb} ${item.commodity} ${item.destination}`.toUpperCase().includes(filter);
        });
        selection();
      };
      sb.querySelector("[data-generate]").onclick = async () => {
        const attempt = edit, activePlan = () => attempt === edit && form.isConnected;
        try {
          const id = await ottoGenerateSimBrief(post, releaseInput(), activePlan);
          if (id == null || !activePlan()) return;
          generatedId = id;
          planStatus.textContent = id ? "Finish generation in SimBrief, then import the generated OFP."
            : "Finish generation in SimBrief. Import your latest OFP or paste the plan.";
          selection();
        } catch (error) { if (activePlan()) planStatus.textContent = error.message; }
      };
      sb.querySelectorAll("[data-import]").forEach(button => button.onclick = async () => {
        invalidate();
        const attempt = edit, mode = button.dataset.import;
        committedPlan = null;
        setZone(null);
        planStatus.textContent = "Importing and validating the OFP…";
        try {
          const imported = await post(OTTO_API + "/plan", {...releaseInput(), action:"import",
            ofp_id: mode === "generated" ? generatedId : mode === "manual" ? form.elements.ofp_id.value.trim() : null,
            raw: mode === "manual" ? form.elements.ofp_raw.value.trim() : null});
          if (attempt !== edit || !form.isConnected) return;
          committedPlan = imported;
          planStatus.textContent = "Imported · Validation passed · " + imported.plan.identity;
        } catch (error) {
          if (attempt !== edit || !form.isConnected) return;
          setZone(error.data?.zone);
          planStatus.textContent = "Validation failed · " + error.message;
        } finally { if (attempt === edit && form.isConnected) selection(); }
      });
      setZone(choices.zone);
      selection();
      form.onsubmit = async event => {
        event.preventDefault();
        const submission = ++edit, input = releaseInput();
        prepareStatus.textContent = "";
        preview.disabled = true;
        try {
          const result = await post(OTTO_API + "/dispatch", {...input, action:"preview"});
          if (!active() || !form.isConnected || edit !== submission) return;
          review.innerHTML = `<h3>Review release</h3>${ottoReview(result)}
            <button class="btn" type="button">Confirm Otto dispatch</button><p role="status"></p>`;
          if (proposal && result.review !== proposal.review) {
            review.querySelector("h3").insertAdjacentHTML("afterend", '<p class="notice">Current inputs differ from the shortlist. Review the updated estimate before confirming.</p>');
          }
          const requestKey = browserUUID(), confirm = review.querySelector("button");
          confirm.onclick = async () => {
            committing = confirm.disabled = true;
            preview.disabled = true;
            try {
              await post(OTTO_API + "/dispatch", {...input, action:"commit", review:result.review, request_key:requestKey});
              if (active()) await selectTab("active");
            } catch (error) {
              if (confirm.isConnected) review.querySelector("[role=status]").textContent = error.message;
            } finally { committing = confirm.disabled = false; selection(); }
          };
          review.scrollIntoView({block:"nearest"});
        } catch (error) {
          if (form.isConnected && edit === submission) {
            setZone(error.data?.zone, error.data?.zone_confirmation);
            prepareStatus.textContent = error.data?.zone ? "" : error.message;
          }
        } finally { if (form.isConnected) selection(); }
      };
      if (proposal) {
        form.elements.registration.value = proposal.registration;
        selectCargoIds(proposal.cargo_ids);
        const reviewEdit = edit;
        await planTail();
        if (form.isConnected && edit === reviewEdit && !preview.disabled) form.requestSubmit(preview);
      }
    } catch (error) { if (attempt === version) viewError(error); }
  }

  async function refresh() {
    if (!active()) return;
    const tab = state.tab;
    if (tab === "priorities" && data) return showPriorities();
    const attempt = ++version;
    try {
      const response = await api(OTTO_API + "?" + new URLSearchParams({...state[tab], tab}));
      if (!active() || attempt !== version) return;
      data = response;
      dispatchTab.hidden = !data.can_dispatch;
      if (tab === "dispatch" && !data.can_dispatch) return selectTab("active");
      lastUpdated = Date.now();
      clockOffset = data.now - lastUpdated/1000;
      feedback.textContent = "";
      showPolicy();
      if (tab === "dispatch") showSearch();
      else if (tab === "priorities") showPriorities();
      else showOperations();
    } catch (error) { if (attempt === version) viewError(error); }
  }

  async function selectTab(tab) {
    state.tab = tab;
    buttonList.forEach(button => button.setAttribute("aria-pressed", String(tab === button.dataset.tab)));
    work.replaceChildren();
    if (dialog.open) dialog.close();
    return refresh();
  }
  root.querySelector("[data-refresh]").onclick = refresh;
  buttonList.forEach(button => button.onclick = () => selectTab(button.dataset.tab));
  let lastPoll = Date.now();
  const timer = setInterval(() => {
    if (!active()) { clearInterval(timer); return; }
    tick();
    if (state.tab === "active" && !document.hidden && !dialog.open && Date.now()-lastPoll >= 20000) {
      lastPoll = Date.now();
      refresh();
    }
  }, 1000);
  await selectTab(query.get("tab") === "priorities" && ottoTabs.priorities ? "priorities" :
    query.get("tab") === "positioning" ? "dispatch" : "active");
}
