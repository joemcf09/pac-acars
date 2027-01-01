const OTTO_API = "/api/staff/otto";
const ottoTabs = {
  active:"Active Operations", dispatch:"Dispatch Flight", rotations:"Rotations", fleet:"Fleet Locations",
  routings:"Preferred Routings",
  ...(typeof renderOttoPriorities === "function" ? {priorities:"Dispatch Priorities"} : {}),
  history:"Flight History", settings:"Settings"
};
const ottoNetwork = network => network === "positioning" ? "OTTO — POSITIONING" :
  network === "soc" ? "SOC services" : "Legacy scheduled";
function ottoDeadline(deadline, now, stamp) {
  if (deadline == null) return '<span class="muted">No known deadline</span>';
  const hours = (deadline-now)/3600, duration = aviation.block(Math.ceil(Math.abs(hours)*60));
  const label = hours < 0 ? `${duration} overdue` : hours <= 24 ? `Due in ${duration}` : `On time · ${duration}`;
  return `${stamp(deadline)}<small class="${hours < 0 ? "otto-overdue" : hours <= 24 ? "otto-due" : ""}"${hours > 24 ?
    ` title="${duration} remaining"` : ""}>${label}</small>`;
}
const ottoLoad = (mode, network) => mode === "positioning" ? "Empty positioning" :
  network === "positioning" ? "Unscheduled Cargo" : "Commercial cargo";
const ottoPounds = n => n == null ? "—" : fmt(Math.round(n)) + " lb";
const ottoMoney = (n, digits = 0) => n == null ? "—" : new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", minimumFractionDigits: 0, maximumFractionDigits: digits
}).format(n);
const ottoPost = (url, token, body) => api(url, {
  method: "POST", headers: {"Content-Type": "application/json", "X-Otto-Confirmation": token}, body
});
const ottoDefinition = fields => fields.length ? `<dl class="otto-facts">${fields.map(([label, value, wide]) =>
  `<div${wide ? ' class="otto-fact-wide"' : ""}><dt>${esc(label)}</dt><dd>${esc(value ?? "—")}</dd></div>`).join("")}</dl>` : "";
const ottoPlanningMethod = method => ({simbrief:"SimBrief OFP", preferred:"Preferred routing",
  estimated:"PAC Estimated Flight Plan"})[method] || method;
const ottoScheduleNetwork = network => network === "positioning" ? "Unscheduled" : ottoNetwork(network);
const ottoCostNames = {
  fuel: "Fuel", maintenance: "Maintenance", crew: "Crew", landing: "Landing", handling: "Handling",
  navigation: "Navigation", lease: "Lease", ownership: "Ownership"
};

function ottoUtc(at, relative, start) {
  if (at == null) return "—";
  const date = new Date(at*1000), day = date.toISOString().slice(0,10);
  const isoDay = value => new Date(value*1000).toISOString().slice(0,10);
  const time = date.toISOString().slice(11,16) + "Z";
  if (day === isoDay(relative) && (start == null || day === isoDay(start))) return time;
  const options = {day:"numeric", month:"short", timeZone:"UTC"};
  if (date.getUTCFullYear() !== new Date(relative*1000).getUTCFullYear()) options.year = "numeric";
  return new Intl.DateTimeFormat("en-GB", options).format(date) + " " + time;
}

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
    ${pages > 1 ? `<button type="button" class="btn ghost small" data-page="${data.page-1}" ${data.page <= 1 ? "disabled" : ""}>Previous</button>` : ""}
    <span>Page ${data.page} of ${pages} · ${fmt(data.total)} results</span>
    ${pages > 1 ? `<button type="button" class="btn ghost small" data-page="${data.page+1}" ${data.page >= pages ? "disabled" : ""}>Next</button>` : ""}
    <label>Results per page <select data-size>${[10,25,50,100].map(size =>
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

function ottoOpportunityPage(snapshot, filters) {
  if (!snapshot.opportunities) return snapshot;
  const compare = (a, b) => a < b ? -1 : a > b ? 1 : 0;
  const direction = filters.dir === "desc" ? -1 : 1;
  const rows = [...snapshot.opportunities].sort((a, b) => {
    const key = filters.sort;
    if (key === "freight_lbs" && (a[key] == null) !== (b[key] == null)) return a[key] == null ? 1 : -1;
    return direction * compare(a[key] ?? 0, b[key] ?? 0) ||
      compare(a.flight, b.flight) || compare(a.dep, b.dep) || compare(a.arr, b.arr) || compare(a.id, b.id);
  });
  const size = Number(filters.size) || snapshot.size;
  const page = Math.min(Number(filters.page) || 1, Math.max(1, Math.ceil(rows.length / size)));
  return {...snapshot, size, page, schedules:rows.slice((page - 1) * size, page * size)};
}

const ottoRevenueReasons = {
  sector_revenue: "Eligible shipment revenue for this sector.",
  prepaid_recovery: "Prepaid recovery. An earlier charge covers this freight.",
  recognized_legacy: "Earlier flight records indicate revenue was already recognized.",
  sector_covered: "This sector’s share was already accounted for.",
  external_unresolved: "Commercial reconciliation required.",
  externally_settled: "The shipment was settled externally.",
  sector_contract: "Flight-level contract. A separate AWB charge is unavailable.",
  flight_contract: "Included in the flight-level cost-plus quote. There is no separate AWB estimate.",
  unresolved: "The shipment’s remaining charge is unverified. Check Commercial accounting in Cargo Inventory.",
  unverified_progress: "The shipment’s progress within its priced lane is unverified.",
  no_forward_progress: "This sector makes no qualifying progress toward the shipment’s final destination.",
  no_qualifying_movement: "There is no qualifying movement for this shipment.",
  no_carried_quantity: "There is no eligible carried quantity for this sector.",
  zero_sector_charge: "The eligible charge for this sector rounds to zero.",
  no_charge: "Verified zero-charge carriage.",
  retained_aboard: "Recognition deferred while this AWB remains aboard.",
  pending_review: "Recognition deferred until PIREP review.",
  not_accepted: "Recognition withheld after PIREP review."
};

const ottoInterlineTreatment = {interline_standard:"PAC Interline tariff", interline_adjusted:"Adjusted PAC Interline tariff",
  interline_reciprocal:"Reciprocal transportation"};

function ottoRevenueExplanation(revenue) {
  const treatment = ottoInterlineTreatment[revenue.treatment];
  if (treatment && revenue.reason === "sector_revenue") return treatment;
  return [treatment, ottoRevenueReasons[revenue.reason] || ottoRevenueReasons.unresolved,
    revenue.movement !== revenue.reason && ottoRevenueReasons[revenue.movement]].filter(Boolean).join(" · ");
}

function ottoEntitlementNotice(data) {
  const weight = data?.unresolved_lbs == null ? "" : ` · ${ottoPounds(data.unresolved_lbs)}`;
  return `${data?.unresolved_awbs ? `<p class="notice warn">Commercial estimate incomplete · ${fmt(data.unresolved_awbs)} unresolved AWBs${weight}</p>` : ""}
    ${data?.deferred_awbs ? `<p class="notice">Recognition deferred · ${fmt(data.deferred_awbs)} AWBs</p>` : ""}`;
}


function ottoShipmentRevenue(shipments, settled = false) {
  if (!shipments?.length) return "";
  return `<h4>${settled ? "Recorded AWB revenue" : "Revenue by AWB"}</h4>
    <div class="staff-table-scroll"><table class="staff-table otto-table" aria-label="${settled ? "Recorded revenue" : "Estimated revenue"} by AWB">
      <thead><tr><th scope="col">AWB</th><th scope="col">Cargo</th>${settled ? "" : '<th scope="col">Routing</th>'}<th scope="col" class="r">${settled ? "Recognized" : "Sector estimate"}</th><th scope="col">Accounting</th></tr></thead>
      <tbody>${shipments.map(({awb, contents, routing, sector_revenue: revenue}) => {
        const reason = revenue ? ottoRevenueExplanation(revenue)
          : "No per-AWB estimate was saved with this release.";
        const unknown = ["external_unresolved", "unresolved", "unpaid", "unpaid_legacy_onward", "unverified_progress"].includes(revenue?.reason);
        const unavailable = settled && ["sector_contract", "recognized_legacy", "prepaid_recovery", "externally_settled"].includes(revenue?.reason);
        const amount = unknown ? "Unknown" : unavailable ? "Unavailable" : revenue?.amount_cents == null ? "—" : ottoMoney(revenue.amount_cents / 100, 2);
        return `<tr><th scope="row" class="mono">${trackAwb(awb)}</th><td>${esc(contents || "Cargo")}</td>
          ${settled ? "" : `<td>${ottoCargoRouting(routing)}</td>`}<td class="r">${esc(amount)}</td><td>${esc(reason)}</td></tr>`;
      }).join("")}</tbody></table></div>`;
}

function ottoWarehouseSpace(warehouses) {
  if (!warehouses) return "";
  return `<details class="ops-details"><summary>Warehouse space by airport</summary>
    ${ottoDefinition(Object.entries(warehouses).map(([code,row]) => [code,
      `${ottoPounds(row.capacity_lbs)} capacity · ${row.occupancy_pct}% occupied · ${ottoPounds(row.soft_admission_headroom_lbs ?? row.admission_headroom_lbs)} native headroom`]))}</details>`;
}

function ottoPlanningAdvisories(r) {
  return `${ottoRangeAdvisory(r.range_advisory, r.planning_method === "simbrief")}
    ${r.zone_ack ? `<p class="notice">${esc(r.zone_ack.assessment.text)} Acknowledged by ${esc(r.zone_ack.by)}.</p>` : ""}`;
}

function ottoReviewLoad(r) {
  return `<h4>Payload and fuel plan</h4>
    ${ottoDefinition([["Commercial freight", ottoPounds(r.payload_lbs)],
      ...(r.loadsheet?.cargo_weights ? [["ULD tare", ottoPounds(r.loadsheet.cargo_weights.uld_tare_lbs)],
        ["Loaded payload", ottoPounds(r.loadsheet.cargo_weights.loaded_payload_lbs)]] : []),
      ["Maximum payload", ottoPounds(r.room_lbs)],
      ["Fuel onboard", r.onboard_fuel_lbs == null ? r.fuel_reason || "Unavailable" : ottoPounds(r.onboard_fuel_lbs),
        r.onboard_fuel_lbs == null && !!r.fuel_reason],
      ["Estimated uplift", r.uplift_lbs == null ? "Unavailable" : ottoPounds(r.uplift_lbs)],
      ["Planned block fuel", ottoPounds(r.fuel.block)], ["Modeled fuel consumption", ottoPounds(r.fuel_used_lbs)],
      ...(r.payload_reconciliation ? [["Eligible supply", ottoPounds(r.payload_reconciliation.eligible_lbs)],
        ["Reserved payload", ottoPounds(r.payload_reconciliation.reserved_lbs)],
        ["Through payload", ottoPounds(r.payload_reconciliation.through_lbs)],
        ["Unused capacity", ottoPounds(r.payload_reconciliation.unused_lbs)],
        ["Allocation result", r.payload_reconciliation.constraint, true]] : [])])}
    ${ottoFrozenLoad(r.loadsheet)}`;
}

function ottoReviewFinance(r) {
  return `<h4>Financial estimate</h4>
    ${ottoEntitlementNotice(r)}
    ${ottoFinanceBrief(r.finance, {positioning:r.loading_mode === "positioning", breakEven:r.break_even,
      pricing:r.pricing, cargo:r.cargo_revenue, costs:r.costs})}
    ${r.loading_mode !== "positioning" && r.break_even?.fully_allocated_profit < 0 ? '<p class="notice">Estimated expenses exceed revenue.</p>' : ""}
    ${r.loading_mode !== "positioning" && r.zero_reason ? `<p class="muted">${esc(r.zero_reason)}</p>` : ""}
    ${ottoShipmentRevenue(r.shipments)}`;
}

function ottoReview(r) {
  const stamp = aviation.stamp;
  const routing = `${ottoDefinition([["Flight", `${r.flight_number} · ${r.origin} → ${r.destination}`],
      ["Schedule network", ottoScheduleNetwork(r.schedule.network)], ["Aircraft", `${r.registration} · ${r.aircraft}`],
      ["Load", ottoLoad(r.loading_mode, r.schedule.network)], ["Planning method", ottoPlanningMethod(r.planning_method)],
      ["Route distance", r.distance_nm == null ? null : fmt(Math.round(r.distance_nm)) + " nm"],
      ["Modeled block", aviation.block(r.block_min)], ["Modeled airborne", aviation.block(r.flight_min)],
      ...(r.planning_method === "simbrief" ? [["OFP identifier", r.plan?.identity], ["Generated", stamp(r.plan?.generated)]] : []),
      ...(r.plan?.provenance ? [["Source", r.plan.provenance]] : []),
      ["Planned departure", stamp(r.planned_out)],
      ["Departure local", ottoLocalTime(r.planned_out, r.airport_zones?.[r.origin])],
      ["Estimated arrival", stamp(r.planned_in)],
      ["Arrival local", ottoLocalTime(r.planned_in, r.airport_zones?.[r.destination],
        aviation.zoned(r.planned_out, r.airport_zones?.[r.origin])?.day)]])}
    ${ottoPlanningAdvisories(r)}`;
  return `<div class="otto-review otto-release-sections">
    <section><h4>Flight, schedule and route</h4>${ottoRoutePanel(r.plan?.route)}${routing}</section>
    <section>${ottoReviewLoad(r)}</section><section>${ottoReviewFinance(r)}</section>
  </div>`;
}

function ottoModeledProgress(status, timing, now) {
  if (status === "Cancelled") return {label:"Cancelled"};
  if (status === "Completed") return {label:"Recorded completion", value:100};
  if (status === "Settling") return {label:"Arrived · Settlement pending", value:100};
  const start = timing.departed_at;
  const end = timing.in_at;
  if (timing.issue) return {label:"Recovery required", value:start && end > start ?
    Math.max(0, Math.min(99, 100 * (now - start) / (end - start))) : 0};
  if (status === "Committed") return {label:timing.out_at < now ? "Departure delayed" : "Awaiting departure", value:0};
  const value = start && end > start ? Math.max(0, Math.min(99, 100*(now-start)/(end-start))) : 0;
  return {label:end && now >= end ? "Estimated arrival passed" : "Enroute", value,
    remaining:end && now < end ? Math.ceil((end-now)/60) : null};
}

function ottoWireDetailTabs(dialog) {
  const buttons = [...dialog.querySelectorAll("[data-detail-tab]")];
  const activate = (button, focus = false) => {
    for (const tab of buttons) {
      const selected = tab === button;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      dialog.querySelector("#" + tab.getAttribute("aria-controls")).hidden = !selected;
    }
    dialog.querySelector("[data-detail-content]").scrollTop = 0;
    if (focus) button.focus();
  };
  buttons.forEach((button, index) => {
    button.onclick = () => activate(button);
    button.onkeydown = event => {
      const target = {ArrowRight:(index+1)%buttons.length, ArrowLeft:(index+buttons.length-1)%buttons.length,
        Home:0, End:buttons.length-1}[event.key];
      if (target == null) return;
      event.preventDefault();
      activate(buttons[target], true);
    };
  });
  activate(buttons[0]);
}

function ottoBreakEvenRows(estimate) {
  if (!estimate) return [["Break-even estimate", "Unavailable"]];
  const display = value => value == null ? "Unavailable" : ottoMoney(value);
  return [["Additional cargo revenue needed", display(estimate.additional_revenue)],
    ["Break-even payload", estimate.payload_lbs == null ? "Unavailable" :
      `${ottoPounds(estimate.payload_lbs)} · ${estimate.utilization_pct}% of payload room`]];
}

async function staffOtto() {
  const root = $("#staffBody");
  const active = () => root.isConnected && !$("#view-staff").hidden && S.staffTab === "otto";
  const state = {
    tab: "active", active: {sort: "in_at", dir: "asc"},
    dispatch: {ready:"1", freight:"", sort:"freight_lbs", dir:"desc"},
    history: {sort: "completed_at", dir: "desc", period: "7"}
  };
  root.innerHTML = `<section class="panel staff-panel otto-workspace">
    <div class="staff-page-bar otto-heading"><h2>Otto Operations</h2>
      <div class="otto-header-actions"><button type="button" class="btn ghost small" data-next-dispatch hidden>Plan another flight</button>
        <button type="button" class="btn ghost small" data-refresh>Refresh</button></div></div>
    <div data-policy class="otto-overview">Loading Otto flights…</div>
    <nav class="otto-tabs" aria-label="Otto operations">${Object.entries(ottoTabs).map(([key, label]) =>
      `<button type="button" class="btn ghost small" data-tab="${key}" ${key === "dispatch" ? "hidden" : ""}>${label}</button>`).join("")}</nav>
    <p role="status" data-feedback></p><div data-queue hidden></div><div data-work></div>
    <dialog class="otto-dialog otto-flight-modal" data-details-dialog aria-labelledby="ottoDialogTitle"></dialog>
  </section>`;
  const work = root.querySelector("[data-work]"), feedback = root.querySelector("[data-feedback]");
  const policy = root.querySelector("[data-policy]"), dialog = root.querySelector("dialog");
  let version = 0, data, clockOffset = 0, lastUpdated = 0, operationTable;
  const query = new URLSearchParams(location.hash.split("?")[1]);
  state.priorities = {dep:query.get("dep") || "", arr:query.get("arr") || "", type:"", mode:"", hours:"48", outcome:"all", sort:"contribution", page:1, grouped:1};
  let dispatchMode = query.get("tab") === "positioning" ? "positioning" : "scheduled";
  let positioningSelection = {origin:query.get("origin"), registration:query.get("registration")};
  let updatePriorities;
  const opportunityLifetime = 30000;
  const fresh = entry => entry && Date.now() - entry.at < opportunityLifetime;
  let opportunitySnapshot, scheduledOrigins;
  function startFleetDispatch(origin, registration = "") {
    positioningSelection = {origin, registration};
    dispatchMode = "positioning";
    selectTab("dispatch");
  }
  const airportCache = new Map();
  let updateAirportClock = () => {};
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
      <option value="positioning" ${dispatchMode === "positioning" ? "selected" : ""}>Unscheduled Positioning / Cargo</option></select></label>`;
  function wireDispatchMode() {
    work.querySelector("[data-dispatch-mode]").onchange = event => { dispatchMode = event.target.value; showSearch(); };
  }
  const now = () => Date.now()/1000 + clockOffset;
  const stamp = aviation.stamp;
  const buttonList = [...root.querySelectorAll("[data-tab]")];
  const dispatchTab = root.querySelector('[data-tab="dispatch"]');
  const nextDispatch = root.querySelector("[data-next-dispatch]");
  async function finishDispatch(result) {
    opportunitySnapshot = scheduledOrigins = null;
    await selectTab("active");
    if (active()) {
      feedback.textContent = result?.queue_id
        ? "Otto dispatch queued. The worker will process it automatically."
        : "Otto release committed.";
      nextDispatch.hidden = false;
    }
  }
  nextDispatch.onclick = () => selectTab("dispatch");
  const post = (url, body) => ottoPost(url, data.confirmation, body);
  const viewError = error => { if (active()) feedback.textContent = error.message; };

  const queuePanel = root.querySelector("[data-queue]");
  async function showQueue(force = false) {
    queuePanel.hidden = !data.queue_enabled || state.tab !== "active";
    if (queuePanel.hidden || (!force && queuePanel.contains(document.activeElement))) return;
    try {
      const snapshot = await api(OTTO_API + "/queue");
      if (!active() || state.tab !== "active") return;
      const labels = {queued:"Queued", retry:"Waiting for retry", planning:"Planning", ready:"Awaiting commitment",
        committing:"Committing", released:"Released", cancelled:"Cancelled", failed:"Review required"};
      const cancellable = new Set(["queued", "retry", "planning", "ready", "committing"]);
      const pending = Object.values(snapshot.counts).reduce((sum, value) => sum+value, 0);
      const age = snapshot.oldest == null ? "—" : `${Math.max(0, Math.floor((snapshot.now-snapshot.oldest)/60))} min`;
      queuePanel.innerHTML = `<details ${queuePanel.querySelector("details")?.open ? "open" : ""}>
        <summary>Dispatch queue · ${pending} pending · Worker ${snapshot.available ? "available" : "unavailable"}</summary>
        ${ottoDefinition([["Active aircraft", `${snapshot.active} / ${snapshot.active_limit}`],
          ["Queue limit", snapshot.limits.queue], ["Oldest pending request", age],
          ["Planning", `${snapshot.counts.planning || 0} / ${snapshot.limits.planning}`],
          ["Awaiting commitment", snapshot.counts.ready || 0],
          ["Releases committing", `${snapshot.counts.committing || 0} / ${snapshot.limits.commits}`],
          ["Waiting for retry", snapshot.counts.retry || 0],
          ["Admission", snapshot.sealed || snapshot.mode === "drain" ? "Draining" : data.config.enabled ? "Open" : "Paused"]])}
        <div class="staff-table-scroll"><table class="staff-table"><thead><tr><th>Request</th><th>Queued UTC</th>
          <th>Scheduled UTC</th><th>Status</th><th>Release / departure UTC</th><th>Action</th></tr></thead><tbody>
        ${[...snapshot.rows].reverse().map(row => `<tr>
          <td>${esc([row.registration, row.occurrence].filter(Boolean).join(" · ") || row.kind)}</td>
          <td>${esc(stamp(row.enqueued_at))}</td><td>${row.scheduled_at == null ? "—" : esc(stamp(row.scheduled_at))}</td>
          <td>${esc(labels[row.state])}${row.flight_status ? ` · ${esc(row.flight_status === "Committed" ? "Awaiting departure" : row.flight_status)}` : ""}
          ${row.issue ? `<small>${esc(row.issue)}</small>` : ""}</td>
          <td>${row.committed_at == null ? "—" : esc(stamp(row.committed_at))}
            ${row.departed_at == null ? "" : `<small>${esc(stamp(row.departed_at))}</small>`}</td>
          <td>${cancellable.has(row.state) ? `<form data-cancel-id="${esc(row.id)}"><label>Reason
            <input name="reason" required maxlength="240"></label><button class="btn ghost small">Cancel request</button>
            <span role="status"></span></form>` : ""}</td></tr>`).join("")}
        </tbody></table></div></details>`;
      queuePanel.querySelectorAll("[data-cancel-id]").forEach(form => {
        form.onsubmit = async event => {
          event.preventDefault();
          const button = event.submitter;
          button.disabled = true;
          try {
            await post(OTTO_API+"/queue", {action:"cancel", id:form.dataset.cancelId, reason:form.elements.reason.value});
            await showQueue(true);
          } catch (error) {
            form.querySelector("[role=status]").textContent = error.message;
            button.disabled = false;
          }
        };
      });
    } catch (error) {
      queuePanel.textContent = error.message;
    }
  }

  function showPolicy() {
    const {summary, config, count} = data;
    const values = [["Slots available", config.enabled ? Math.max(0, config.maximum-count) : 0],
      ["Awaiting departure", summary.Committed || 0], ["Enroute", summary.Enroute || 0],
      ["Pending settlement", summary.Settling || 0],
      ...(summary.Turnaround == null ? [] : [["Ground Turnaround", summary.Turnaround], ["Available aircraft", summary.Available]]),
      ["Recovery required", summary.Recovery || 0]];
    const signature = JSON.stringify([values, config, count, data.network]);
    if (policy.dataset.signature === signature) return;
    policy.dataset.signature = signature;
    policy.innerHTML = `<div class="otto-utilization">
        <div><b>${count} / ${config.maximum}</b> committed
          <span class="otto-status ${config.enabled ? "otto-good" : ""}">${config.enabled ? "Dispatch enabled" : "Dispatch disabled"}</span></div>
        <progress value="${Math.min(count, config.maximum)}" max="${config.maximum}" aria-label="Concurrency utilization"></progress>
        <small class="muted">${ottoNetwork(data.network)}</small></div>
      <dl>${values.map(([label, value]) => `<div class="${label === "Recovery required" && value ? "otto-alert" : ""}">
        <dt>${label}</dt><dd>${value}</dd></div>`).join("")}</dl>`;
  }

  let updateRecordProgress;
  function tick() {
    if (document.hidden) return;
    if (dialog.open) updateRecordProgress?.();
    if (state.tab === "fleet") updateTurnaroundCountdowns(work, now);
    if (state.tab === "rotations") {
      for (const node of work.querySelectorAll("[data-ground-release]")) {
        const left = Math.max(0, Math.ceil((Number(node.dataset.groundRelease)-now())/60));
        node.textContent = left ? aviation.block(left) + " until earliest departure" : "Ready for next sector planning";
      }
      return;
    }
    if (state.tab !== "active" || !operationTable?.isConnected) return;
    const at = now();
    for (const node of operationTable.querySelectorAll("[data-progress]")) {
      const flight = operationFlights.get(node.dataset.progress);
      const progress = ottoModeledProgress(flight.status, flight, at);
      const bar = node.querySelector("progress"), caption = node.querySelector("small");
      const label = progress.remaining ? aviation.block(progress.remaining) + " remaining" : progress.label;
      if (bar.value !== progress.value) bar.value = progress.value ?? 0;
      if (caption.textContent !== label) caption.textContent = label;
    }
    const status = work.querySelector("[data-updated]");
    const label = (Date.now() - lastUpdated > 45000 ? "Status may be stale · " : "") +
      "Updated " + ottoUtc(lastUpdated/1000+clockOffset, at);
    if (status.textContent !== label) status.textContent = label;
  }

  let operationFlights = new Map(), activeLayout = "list";
  function showOperations() {
    const filters = state[state.tab], isActive = state.tab === "active";
    if (!work.querySelector("[data-operational-table]")) {
      const label = (key, title, max) => `<label>${title}<input name="${key}" maxlength="${max}" value="${esc(filters[key] || "")}"></label>`;
      const select = (key, title, values) => `<label>${title}<select name="${key}" aria-label="${title}">${values.map(([value, text]) =>
        `<option value="${value}" ${filters[key] === value ? "selected" : ""}>${text}</option>`).join("")}</select></label>`;
      const date = (key, title) => `<label>${title}<input name="${key}" type="date" value="${esc(filters[key] || "")}"></label>`;
      const statuses = [["Completed","Completed"],["Cancelled","Cancelled"],["Recovery","Had a recovery issue"]];
      const common = select("status","Status",[["","All statuses"], ...statuses])
        + label("flight_number","Flight number",24) + label("aircraft","Tail or type",24)
        + label("dep","Origin airport",80) + label("arr","Destination airport",80);
      work.innerHTML = `${isActive ? `<div class="otto-operations-tools">
        <button type="button" class="btn ghost small" data-layout>Board view</button>
        <p class="muted otto-updated" data-updated></p></div>` : `<form data-filters class="otto-operation-filters">
        <div class="staff-filters ops-filters">
          ${select("period","Reporting period",[["24h","Last 24 hours"],["7","Last 7 days"],
            ["30","Last 30 days"],["90","Last 90 days"],["custom","Custom date range"],["all","All history"]])}
            ${label("q","Flight, airport or registration",80)}
            ${select("result","Result",[["","All results"],...(data.can_view_finance ? [["revenue","Recognized revenue"]] : []),["empty","Empty positioning"],
            ["expedited","Expedited completion"],["failed","Cancelled after failure"],["recovery","Recovery recorded"]])}
          <button class="btn ghost small">Filter flights</button>
          ${data.can_view_finance ? '<a class="btn ghost small" data-history-export>Export filtered CSV</a>' : ""}
        </div><details class="ops-details" data-history-filters><summary>Advanced filters</summary>
          <div class="staff-filters">${common}${date("date_start","From (UTC)")}${date("date_end","Through (UTC)")}
          ${select("operation","Network",[["","All operations"],["scheduled","Scheduled"],["unscheduled","Unscheduled"]])}
          ${select("load","Loading mode",[["","All loads"],["commercial","Commercial cargo"],["positioning","Empty positioning"]])}
          ${select("completion","Completion",[["","All modes"],["normal","Normal"],["expedited","Expedited"]])}</div></details>
        </form>
        <section data-history-summary aria-label="Period totals"></section>`}
        <div data-operational-table>
          <div class="otto-operation-scroll" tabindex="0" aria-label="Otto flights">
            <table class="staff-table otto-table otto-operation-table"><thead><tr>
              ${ottoHeader("flight_number","Flight / route",filters)}${ottoHeader("registration","Aircraft",filters)}
              ${ottoHeader("payload_lbs","Load",filters)}${isActive ? ottoHeader("out_at","Departure UTC",filters) : ""}
              ${ottoHeader(isActive ? "in_at" : "completed_at",isActive ? "Arrival UTC" : "Completed UTC",filters)}
              ${ottoHeader("status","Status",filters)}${isActive ? "<th>Modeled progress</th>" : data.can_view_finance ? ottoHeader("contribution","Net contribution",filters) : ""}</tr></thead><tbody></tbody>
            </table></div><div data-operations-pages></div>
        </div>`;
      const filterForm = work.querySelector("form");
      const layoutButton = work.querySelector("[data-layout]");
      const applyLayout = () => {
        work.querySelector(".otto-operation-table").classList.toggle("otto-board", isActive && activeLayout === "board");
        if (layoutButton) {
          layoutButton.textContent = activeLayout === "board" ? "List view" : "Board view";
          layoutButton.setAttribute("aria-pressed", String(activeLayout === "board"));
        }
      };
      if (layoutButton) layoutButton.onclick = () => { activeLayout = activeLayout === "board" ? "list" : "board"; applyLayout(); };
      applyLayout();
      if (filterForm) {
        filterForm.elements.period.onchange = () => {
          if (filterForm.elements.period.value === "custom") {
            filterForm.querySelector("[data-history-filters]").open = true;
            filterForm.elements.date_start.focus();
          } else filterForm.requestSubmit();
        };
        const origin = ottoAirport(filterForm.elements.dep, "Origin airport", searchAirports);
        const destination = ottoAirport(filterForm.elements.arr, "Destination airport", searchAirports);
        filterForm.onsubmit = async event => {
          event.preventDefault();
          if (!await origin() || !await destination() || !filterForm.isConnected) return;
          Object.assign(filters, Object.fromEntries(new FormData(filterForm)), {page: 1});
          refresh();
        };
      }
      operationTable = work.querySelector("[data-operational-table]");
      operationTable.querySelector("thead").addEventListener("click", event => {
        const key = event.target.closest("[data-sort]")?.dataset.sort;
        if (!key) return;
        filters.dir = filters.sort === key && filters.dir === "asc" ? "desc" : "asc";
        filters.sort = key;
        filters.page = 1;
        refresh();
      });
      operationTable.querySelector("tbody").addEventListener("click", event => {
        if (event.target.closest("a")) return;
        const id = event.target.closest("tr")?.dataset.flightId;
        if (id) showRecord(operationFlights.get(id));
      });
    }
    if (data.history && data.can_view_finance) {
      const h = data.history;
      const date = value => value == null ? "Any date" : new Date(value * 1000).toISOString().slice(0, 10);
      const range = h.period.id === "24h" ? "Rolling 24 hours"
        : h.period.id === "all" ? "All history" : `${date(h.period.start)} through ${date(h.period.end == null ? null : h.period.end-1)}`;
      work.querySelector("[data-history-summary]").innerHTML = `<p class="muted">${range} · UTC completion, or commitment when no completion was recorded.</p>
        <div class="cargo-summary otto-period-summary">${[["Completed flights", fmt(h.completed)],
          ["Sector throughput", ottoPounds(h.freight_lbs)], ["Block hours", cargoNumber(h.block_min/60,1)],
          ["Recorded revenue", ottoMoney(h.revenue)], ["Recorded expenses", ottoMoney(h.cost)],
          ["Contribution on recorded basis", ottoMoney(h.net)],
          ...(h.fin03_flights ? [["FIN-03 direct contribution", ottoMoney(h.direct_contribution)], ["FIN-03 aircraft allocation", ottoMoney(h.aircraft_allocation)],
            ["FIN-03 fully allocated contribution", ottoMoney(h.fully_allocated_profit)]] : [])].map(([label,value]) => `<div><span>${label}</span><strong>${value}</strong></div>`).join("")}</div>
        ${financeCoverageNote(h)}
        ${h.deferred_commercial_flights ? `<p class="muted">${fmt(h.deferred_commercial_flights)} flights deferred AWB recognition.</p>` : ""}
        ${h.unknown_commercial_coverage ? `<p class="muted">${fmt(h.unknown_commercial_coverage)} commercial flights lack retained entitlement coverage.</p>` : ""}
        ${h.priced < h.completed ? `<p class="muted">${fmt(h.completed-h.priced)} completed flights lack a full financial result.</p>` : ""}`;
      const exportArgs = {...filters, tab:"history", format:"csv"};
      delete exportArgs.page;
      delete exportArgs.size;
      work.querySelector("[data-history-export]").href = OTTO_API + "?" + new URLSearchParams(exportArgs);
    }
    operationFlights = new Map(data.flights.map(flight => [flight.id, flight]));
    filters.page = data.page;
    const tbody = operationTable.querySelector("tbody"), at = now();
    const prior = new Map([...tbody.rows].map(row => [row.dataset.flightId, row]));
    for (const [index, flight] of data.flights.entries()) {
      const row = prior.get(flight.id) || document.createElement("tr");
      const dep = flight.departed_at ?? flight.out_at;
      const arr = isActive ? flight.arrived_at ?? flight.in_at : flight.completed_at ?? flight.arrived_at;
      const departure = ottoUtc(dep, at), arrival = ottoUtc(arr, at, dep);
      const signature = JSON.stringify([flight, departure, arrival]);
      prior.delete(flight.id);
      if (row.dataset.signature !== signature) {
        row.dataset.flightId = flight.id;
        row.dataset.signature = signature;
        row.classList.toggle("otto-recovery", !!flight.issue || flight.status === "Cancelled" && !!flight.had_recovery);
        const status = flight.issue ? "Recovery required" :
          ({Committed:"Awaiting departure",Settling:"Pending settlement"})[flight.status] || flight.status;
        const color = flight.issue ? "otto-alert" : ["Enroute","Completed"].includes(flight.status) ? "otto-good" : "";
        row.innerHTML = `<td><button type="button" class="otto-flight-link" aria-label="Details for ${esc(flight.flight_number)}">
          ${esc(flight.flight_number)}</button><small>${esc(flight.dep)} → ${esc(flight.arr)}</small></td>
          <td><b>${esc(flight.registration)}</b><small>${esc(flight.aircraft)}</small>${typeof staffPilotLink === "function" && flight.actor
            ? `<small>Dispatched by ${staffPilotLink(flight.actor, {at:flight.committed_at})}</small>` : ""}</td>
          <td>${flight.loading_mode === "positioning" ? "Empty positioning" : ottoPounds(flight.payload_lbs)}
          ${flight.loading_mode === "commercial" ? `<small>${flight.network === "positioning" ? "Unscheduled Cargo" : "Scheduled cargo"}</small>` : ""}</td>
          ${isActive ? `<td class="otto-utc"><small>Departure</small>${esc(departure)}</td>` : ""}<td class="otto-utc"><small>${isActive ? "Arrival" : "Completed"}</small>${esc(arrival)}</td>
          <td><span class="otto-status ${color}">${esc(status)}</span>${flight.expedited_at ? "<small>Expedited</small>" : ""}
            ${flight.had_recovery ? `<small>${flight.status === "Cancelled" ? "Failed attempt recorded" : "Recovery recorded"}</small>` : ""}</td>
          ${isActive || data.can_view_finance ? `<td>${isActive ? `<div data-progress="${esc(flight.id)}"><progress max="100" value="0" aria-label="Modeled flight progress"></progress><small></small></div>`
            : flight.unresolved_commercial ? "Incomplete commercial entitlement" : flight.expense_basis === "fin03" ?
              `${ottoMoney(flight.fully_allocated_contribution)}<small>Fully allocated · ${ottoMoney(flight.direct_contribution)} direct</small>` :
              `${ottoMoney(flight.contribution)}${flight.expense_basis === "legacy" ? "<small>Legacy expense basis</small>" : ""}`}</td>` : ""}`;
      }
      if (tbody.rows[index] !== row) tbody.insertBefore(row, tbody.rows[index] || null);
    }
    for (const row of prior.values()) row.remove();
    if (!tbody.rows.length)
      tbody.innerHTML = `<tr><td colspan="${isActive ? 7 : data.can_view_finance ? 6 : 5}">${isActive ? "No active Otto flights." : "No historical Otto flights match these filters."}</td></tr>`;
    for (const button of operationTable.querySelectorAll("thead [data-sort]")) {
      const chosen = filters.sort === button.dataset.sort;
      const header = button.closest("th");
      if (chosen) header.setAttribute("aria-sort", filters.dir === "asc" ? "ascending" : "descending");
      else header.removeAttribute("aria-sort");
      button.querySelector("span").textContent = chosen ? filters.dir === "asc" ? "↑" : "↓" : "↕";
    }
    const pages = operationTable.querySelector("[data-operations-pages]");
    const signature = JSON.stringify([data.total, data.page, data.size]);
    if (pages.dataset.signature !== signature) {
      pages.dataset.signature = signature;
      pages.innerHTML = ottoPages(data);
      wireOttoTable(pages, filters, refresh);
    }
    tick();
  }

  let recordRequest = 0;
  async function showRecord(flight) {
    const selectedTab = state.tab, ticket = ++recordRequest;
    const trigger = document.activeElement;
    const pageOffset = scrollY;
    try {
      const url = OTTO_API + "/" + encodeURIComponent(flight.id);
      const record = await api(url);
      if (!active() || selectedTab !== state.tab || ticket !== recordRequest) return;
      const r = record.release, t = record.timing;
      const actions = [
        ...(data.can_dispatch && record.status === "Committed" && (now() < t.out_at || r.positioning && t.issue) ? [["cancel", "Cancel release"]] : []),
        ...(data.can_dispatch && t.issue ? [["retry", "Retry settlement"]] : []),
        ...(record.can_expedite ? [["expedite", "Expedite Arrival"]] : [])
      ];
      const route = typeof r.plan?.route === "string" && r.plan.route.trim() ? r.plan.route : "";
      const departure = t.departed_at || t.out_at, arrival = t.arrived_at || t.in_at;
      const sections = {
        Overview: ottoDetailOverview(record),
        "Load & Fuel": ottoDetailLoad(record),
        Routing: ottoDetailRouting(record, route),
        ...(record.can_view_finance ? {Finance:ottoDetailFinance(record)} : {}),
        History: ottoDetailHistory(record)
      };
      dialog.style.removeProperty("--otto-record-height");
      dialog.innerHTML = `<header class="otto-flight-heading">
          <div class="otto-flight-title"><div><p>Otto · ${esc(r.flight_number)}</p>
            <h3 id="ottoDialogTitle" aria-label="${esc(r.flight_number)} · ${esc(r.origin)} to ${esc(r.destination)}">
              ${esc(r.origin)} <span aria-hidden="true">→</span> ${esc(r.destination)}</h3></div>
            <span class="otto-status">${esc(({Committed:"Awaiting departure", Settling:"Settlement pending"})[record.status] || record.status)}${t.expedited_at ? " · Expedited arrival" : ""}</span></div>
          <div class="otto-flight-subtitle"><span>${esc(r.registration)} · ${esc(r.aircraft)}</span>
            <span>${esc(ottoLoad(r.loading_mode, r.schedule.network))}</span>
            <span>${r.distance_nm == null ? "Distance unavailable" : fmt(r.distance_nm) + " nm"} · ${aviation.block(r.block_min)} modeled block</span></div>
          <dl class="otto-facts otto-time-facts">
            ${ottoTimeFact(t.departed_at ? "Recorded departure" : "Planned departure", departure, r.airport_zones?.[r.origin])}
            ${ottoTimeFact(t.arrived_at ? "Recorded arrival" : "Estimated arrival", arrival, r.airport_zones?.[r.destination])}</dl>
          <div class="otto-flight-progress" data-detail-progress>
            ${record.status !== "Cancelled" ? '<progress max="100" value="0" aria-label="Modeled flight progress"></progress>' : ""}
            <small data-detail-phase></small>
          </div>
        </header>
        <div class="otto-tabs otto-detail-tabs" role="tablist" aria-label="Flight details">${Object.keys(sections).map((name, index) =>
          `<button type="button" role="tab" id="otto-detail-tab-${index}" aria-controls="otto-detail-panel-${index}" data-detail-tab>${name}</button>`).join("")}</div>
        <div data-detail-content>
          <form class="staff-form otto-action" data-action-form hidden></form>
          ${Object.values(sections).map((body, index) => `<section role="tabpanel" id="otto-detail-panel-${index}"
            aria-labelledby="otto-detail-tab-${index}" tabindex="0">${body}</section>`).join("")}
        </div>
        <footer class="otto-flight-footer"><p data-historical-routing-status role="status"></p>
          <div class="otto-modal-actions">${actions.map(([value,label]) => `<button type="button" class="btn ghost small" data-flight-action="${value}">${label}</button>`).join("")}
          ${data.can_dispatch && r.planning_method === "simbrief" ? '<button type="button" class="btn ghost small" data-historical-routing>Save as Preferred Routing</button>' : ""}</div>
          <button type="button" class="btn ghost small" data-close autofocus>Close</button>
        </footer>`;
      ottoWireDetailTabs(dialog);
      const copy = dialog.querySelector("[data-copy-flight-route]");
      if (copy) copy.onclick = async () => {
        const result = dialog.querySelector("[data-copy-result]");
        result.textContent = await ottoCopyFiledRoute(route, dialog.querySelector("[data-filed-route]")) ?
          "Route copied." : "Route selected. Copy it using your browser.";
      };
      updateRecordProgress = () => {
        const at = now(), progress = ottoModeledProgress(record.status, t, at);
        const bar = dialog.querySelector("[data-detail-progress] progress"), label = dialog.querySelector("[data-detail-phase]");
        if (bar && bar.value !== progress.value) bar.value = progress.value;
        const elapsed = t.departed_at ? aviation.block(Math.max(0, Math.floor(((t.arrived_at || Math.min(at, t.in_at || at)) - t.departed_at) / 60))) : "";
        label.textContent = [progress.label, bar ? `${Math.floor(progress.value)}% modeled` : "",
          elapsed && elapsed + " elapsed", progress.remaining != null ? aviation.block(progress.remaining) + " remaining" : ""].filter(Boolean).join(" · ");
      };
      updateRecordProgress();
      dialog.onclose = () => {
        updateRecordProgress = null;
        if (trigger?.isConnected && active() && state.tab === selectedTab) {
          trigger.focus({preventScroll:true});
          scrollTo(0, pageOffset);
        }
      };
      wireOttoFrozenLoads(dialog, [r.loadsheet]);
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
        dialog.querySelector("[data-detail-content]").scrollTop = 0;
        form.elements.reason.focus();
      });
      const routingButton = dialog.querySelector("[data-historical-routing]");
      if (routingButton) routingButton.onclick = () => ottoRoutingFromDispatch(root,routingButton,
        dialog.querySelector("[data-historical-routing-status]"),
        {origin:r.origin,destination:r.destination,type:r.aircraft,flight_id:flight.id},
        searchAirports,post,() => active() && dialog.open && state.tab===selectedTab);
      dialog.showModal();
      // Hold the Overview's initial height so the header and footer do not jump between tabs.
      if (!matchMedia("(max-width: 650px)").matches) {
        dialog.style.setProperty("--otto-record-height", Math.ceil(dialog.getBoundingClientRect().height) + "px");
      }
    } catch (error) { viewError(error); }
  }

  async function searchRoutes() {
    const filters = state.dispatch;
    const attempt = ++version;
    const host = work.querySelector("[data-routes]"), status = work.querySelector("[data-route-status]");
    if (!filters.dep || !host) return;
    const key = JSON.stringify([data.network, filters.dep, filters.date, filters.freight, filters.freight_scope]);
    if (opportunitySnapshot?.key !== key) opportunitySnapshot = null;
    const reusable = fresh(opportunitySnapshot) && opportunitySnapshot.key === key;
    status.textContent = reusable ? "" : `Calculating opportunities from ${filters.dep}…`;
    delete status.dataset.refreshAfter;
    if (!reusable) host.replaceChildren();
    host.setAttribute("aria-busy", String(!reusable));
    try {
      const snapshot = reusable ? opportunitySnapshot.data : await api(OTTO_API + "/schedules?" +
        new URLSearchParams({...filters, opportunities:"1"}));
      if (!active() || attempt !== version || !host.isConnected) return;
      if (!reusable) opportunitySnapshot = snapshot.opportunities ? {key, data:snapshot, at:Date.now()} : null;
      const results = ottoOpportunityPage(snapshot, filters);
      filters.page = results.page;
      const area = host;
      area.setAttribute("aria-busy", "false");
      status.textContent = `${fmt(results.total)} matching flights from ${filters.dep} · Snapshot at ${stamp(results.calculated_at)}`;
      status.dataset.refreshAfter = (opportunitySnapshot?.at || Date.now()) + opportunityLifetime;
      const origin = results.origin;
      const dated = data.network === "soc";
      area.innerHTML = `${origin ? `<div class="cargo-summary">
        <div><span>Origin</span><strong>${esc(origin.icao)} · ${esc(origin.name || "")}</strong></div>
        <div><span>Waiting at origin</span><strong>${ottoPounds(origin.waiting_lbs)}</strong></div>
        <div><span>Physical occupancy</span><strong>${origin.occupancy_pct}%</strong></div>
        <div><span>Matching flights</span><strong>${fmt(results.total)}</strong></div></div>` : ""}
        <p class="muted">${dated ? "Dated scheduled departures." : "Legacy reusable routes."}
          Candidate loads can share AWBs. Review aircraft fit, consolidation and the final cargo selection when planning.</p>
        <div class="table-wrap" tabindex="0" role="region" aria-label="Scheduled flight results"><table class="staff-table otto-table ops-table"><thead><tr>
        ${ottoHeader("flight","Flight",filters)}${ottoHeader("arr",origin ? "Destination" : "Route",filters)}
        ${dated ? ottoHeader("out","Departure UTC",filters) : ""}${ottoHeader("block_min","Block",filters)}
        ${ottoHeader("aircraft_count","Ready tails",filters)}${ottoHeader("freight_lbs","Route-compatible",filters)}
        <th scope="col">Action</th></tr></thead><tbody>
        ${results.schedules.map((r,i) => `<tr><td><b>${esc(r.flight)}</b></td>
          <td><b>${esc(r.arr)}</b>${r.destination_name ? `<small>${esc(r.destination_name)}</small>` : ""}</td>
          ${dated ? `<td>${r.out ? stamp(r.out) : "Selectable"}</td>` : ""}<td>${aviation.block(r.block_min)}</td>
          <td><b>${r.aircraft_count}</b>${r.aircraft_upcoming ? `<small>${r.aircraft_upcoming} in turnaround</small>` : ""}<small>${esc(r.eligible_types.join(", ") || "None")}</small>
            <details class="ops-details"><summary>Scheduled types</summary><small>${esc(r.types.join(", ") || "Flexible equipment")}</small></details></td>
          <td><strong>${r.freight_lbs == null ? "Unavailable" : ottoPounds(r.freight_lbs)}</strong>
            ${r.freight_lbs != null && results.max_freight_lbs > 0 ? `<meter class="otto-freight-meter" min="0" max="${results.max_freight_lbs}" value="${r.freight_lbs}" aria-label="Route-compatible freight relative to the largest matching opportunity" aria-valuetext="${ottoPounds(r.freight_lbs)} of ${ottoPounds(results.max_freight_lbs)}"></meter>` : ""}
            <details class="ops-details"><summary>Freight detail</summary>
            ${origin ? "" : `<small>Available at ${esc(r.dep)} · ${ottoPounds(r.station_freight_lbs)}</small>`}
            ${Object.entries(r.freight_breakdown || {}).filter(([kind]) => kind !== "consolidation").map(([kind,lbs]) =>
              `<small>${esc(ottoCargoLabels[kind] || kind)} · ${ottoPounds(lbs)}</small>`).join("")}
            <small>Consolidation estimate · ${ottoPounds(r.consolidation_lbs)}</small></details></td>
          <td><button type="button" class="btn ghost small" data-route="${i}">Plan Flight</button></td></tr>`).join("") ||
          `<tr><td colspan="${dated ? 7 : 6}">No scheduled flights match the current origin and options.</td></tr>`}
        </tbody></table></div>${ottoPages(results)}`;
      area.querySelectorAll("[data-route]").forEach(button => button.onclick = () =>
        prepareRoute(results.schedules[Number(button.dataset.route)], results.network));
      wireOttoTable(area, filters, searchRoutes);
    } catch (error) {
      if (active() && attempt === version && host.isConnected) {
        host.setAttribute("aria-busy", "false");
        status.textContent = error.message;
      }
    }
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
        work.innerHTML = modePicker() + `<form class="staff-form otto-release otto-dispatch-grid"><div class="otto-dispatch-body">
          <div class="otto-config-grid">
          <label class="field">Aircraft type <select name="type"><option value="">Any aircraft type</option></select></label>
          <label class="field">Origin airport <input name="origin" maxlength="80" placeholder="Search eligible stations"></label>
          <label class="field">Aircraft <select name="registration" aria-label="Aircraft" required></select></label>
          <label class="field">Destination airport <input name="destination" maxlength="80" required></label>
          <label class="field">Departure <select name="departure_mode">
              <option value="now">Depart now</option><option value="later">Schedule departure</option></select></label>
            <label class="field" hidden>Scheduled departure (UTC)<input name="departure" type="datetime-local"></label>
          <label class="field">Planning method <select name="planning_method">
            <option value="estimated">PAC Estimated Flight Plan</option><option value="preferred">Preferred Routing</option><option value="simbrief">SimBrief Operational Flight Plan</option></select></label>
          <label class="field">Loading mode <select name="loading_mode"><option value="positioning">Empty Positioning</option>
            <option value="commercial">Commercial Cargo</option></select></label></div>
          <button type="button" class="btn ghost small" data-origin-refresh>Refresh aircraft availability</button>
          <p role="status" data-origin-status></p>
          <div data-positioning-aircraft></div><dl class="otto-airport-times" data-airport-times hidden></dl>
          <div data-range-advisory></div>
          <aside class="otto-release-summary" data-release-summary></aside>
          <div data-positioning-cargo hidden></div>
          <div class="staff-actions"><button class="btn">Plan positioning route</button></div>
          <p role="status" data-positioning-status></p><div data-positioning-plan></div></div></form>`;
        wireDispatchMode();
        updateAirportClock = wireOttoPositioning(work.querySelector("form"), positioningFleet, searchAirports,
                                                 post, finishDispatch, now, positioningSelection);
        positioningSelection = {};
      } catch (error) { if (active() && attempt === version) viewError(error); }
      return;
    }
    work.innerHTML = modePicker() + '<p role="status">Loading available origins…</p>';
    wireDispatchMode();
    let fleet;
    try {
      if (fresh(scheduledOrigins) && scheduledOrigins.network === data.network) fleet = scheduledOrigins.data;
      else {
        fleet = await api(OTTO_API + "/options?origins=scheduled");
        if (active() && attempt === version) scheduledOrigins = {network:data.network, data:fleet, at:Date.now()};
      }
    } catch (error) {
      if (active() && attempt === version) viewError(error);
      return;
    }
    if (!active() || attempt !== version) return;
    const filters = state.dispatch;
    const lostOrigin = filters.dep && !fleet.origins.some(row => row.icao === filters.dep);
    if (lostOrigin) { delete filters.dep; filters.page = 1; }
    work.innerHTML = modePicker() + `<form class="staff-filters otto-dispatch-filters">
      <label>Origin airport<input name="dep" maxlength="80" value="${esc(filters.dep || "")}" placeholder="Search ready stations"></label>
      ${data.network === "soc" ? `<label>Departure date (UTC)<input type="date" name="date" value="${esc(filters.date || "")}"></label>` : ""}
      <label class="otto-check"><input type="checkbox" name="freight" value="1" ${filters.freight ? "checked" : ""}> Eligible transfer freight only</label>
      <label>Freight scope <select name="freight_scope"><option value="route">Route-compatible freight</option>
        <option value="all" ${filters.freight_scope === "all" ? "selected" : ""}>All station freight</option></select></label></form>
      <p class="muted" data-origin-summary></p><div class="otto-operations-tools">
        <p class="muted" data-route-status role="status"></p>
        <button type="button" class="btn ghost small" data-route-refresh>Refresh opportunities</button>
      </div><div data-routes></div>`;
    wireDispatchMode();
    const search = work.querySelector("form"), fields = search.elements;
    const summary = work.querySelector("[data-origin-summary]"), area = work.querySelector("[data-routes]");
    const refreshRoutes = work.querySelector("[data-route-refresh]");
    refreshRoutes.disabled = !filters.dep;
    refreshRoutes.onclick = () => {
      opportunitySnapshot = scheduledOrigins = null;
      showSearch();
    };
    function updateOrigin(code) {
      const ready = fleet.aircraft.filter(frame => frame.location === code);
      const upcoming = ready.filter(frame => frame.ready_at > now()).length;
      summary.textContent = code ? `${code} · ${fmt(ready.length)} potentially dispatchable aircraft${upcoming ?
        " · " + fmt(upcoming) + " in turnaround" : ""}` : "";
      refreshRoutes.disabled = !code;
      if (code) searchRoutes();
    }
    const confirmOrigin = ottoAirport(fields.dep, "Origin airport", query => query ?
      ottoAirportMatches(fleet.origins, query) : fleet.origins, code => {
        filters.dep = code || "";
        filters.page = 1;
        if (!code) { ++version; opportunitySnapshot = null; area.replaceChildren(); work.querySelector("[data-route-status]").textContent = ""; }
        updateOrigin(code);
      }, {showAll:true, labelFor:station => `${fleetAirportName(station, station.icao, true)} — ${station.available} ready aircraft${station.upcoming ? ", " + station.upcoming + " in turnaround" : ""}`});
    function applyFilters() {
      filters.ready = "1";
      filters.freight = fields.freight.checked ? fields.freight_scope.value === "all" ? "all" : "1" : "";
      filters.freight_scope = fields.freight_scope.value;
      filters.date = fields.date?.value || "";
      filters.page = 1;
    }
    for (const field of [fields.date, fields.freight, fields.freight_scope].filter(Boolean)) {
      field.onchange = () => { applyFilters(); updateOrigin(filters.dep); };
    }
    search.onsubmit = async event => {
      event.preventDefault();
      if (!await confirmOrigin() || !search.isConnected) return;
      filters.dep = fields.dep.value;
      applyFilters();
      updateOrigin(filters.dep);
    };
    if (filters.dep) updateOrigin(filters.dep);
    else summary.textContent = lostOrigin ? "The selected airport no longer has a ready aircraft." :
      fleet.origins.length ? "Select an origin to see eligible flights. Each route has its own aircraft restrictions." :
      "No airports currently have a potentially dispatchable aircraft.";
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
      const [choices, routingData] = await Promise.all([
        api(optionURL(typeof wireOttoCargo === "function" ? {cargo_scope:"all_available"} : {})),
        api(OTTO_API + "/routings?" + new URLSearchParams({origin:source.dep, destination:source.arr}))
      ]);
      if (proposal && (!choices.aircraft.some(f => f.reg === proposal.registration) ||
          proposal.cargo_ids.some(id => !choices.cargo.some(item => item.id === id && item.routing?.route_compatible !== false)))) {
        feedback.textContent = "This recommendation is stale. Refresh Dispatch Priorities before planning.";
        return;
      }
      if (!active() || attempt !== version) return;
      work.innerHTML = `<form class="staff-form otto-release otto-dispatch-grid"><div class="otto-dispatch-body">
        <div class="staff-page-bar otto-configuration-head"><div>
          <h3>${esc(choices.flight)} · ${esc(source.dep)} → ${esc(source.arr)}</h3><p class="muted" data-planned-aircraft></p>
          </div><button type="button" class="btn ghost small" data-back>Back to scheduled flights</button></div>
        <div class="otto-config-grid">
          ${choices.scheduled_out ? ""
            : `<label class="field">Departure
                <select name="departure_mode" aria-label="Departure"><option value="now">Depart now</option><option value="later">Schedule departure</option></select></label>
                <label class="field" hidden>Scheduled departure (UTC)<input name="departure" type="datetime-local"></label>`}
          <label class="field">Aircraft <select name="registration" aria-label="Aircraft" required>
            <option value="">${choices.aircraft.length ? "Choose an aircraft" : "No eligible aircraft at origin"}</option>
            ${choices.aircraft.map(f => `<option value="${esc(f.reg)}">${esc(f.reg)} · ${esc(f.type)}${f.scheduled_type ? " · Scheduled type" : ""}${f.ready_at ? " · ready " + esc(stamp(f.ready_at)) : ""}</option>`).join("")}</select></label>
          <label class="field">Loading mode <select name="loading_mode"><option value="commercial">Commercial cargo</option>
            <option value="positioning">Empty positioning</option></select></label>
          <label class="field">Planning method <select name="planning_method">
            <option value="auto">Automatic · preferred when available</option>
            <option value="estimated">PAC Estimated Flight Plan</option><option value="preferred">Preferred routing</option>
            <option value="simbrief">SimBrief Operational Flight Plan</option>
          </select></label>
          <label class="field" data-preferred hidden>Preferred routing <select name="preferred_route">
            <option value="">Aircraft-compatible default</option>
            ${routingData.routings.filter(route => route.status === "active").map(route =>
              `<option value="${esc(route.id)}">${esc(route.data.name)} · ${esc(route.types.join(", ") || "All types")}</option>`).join("")}
          </select></label>
          <label class="field" data-fallback><input name="allow_estimated" type="checkbox" checked> Allow PAC Estimated fallback</label>
        </div>
        <dl class="otto-airport-times" data-airport-times></dl>
        <details class="ops-details" data-flight-planning><summary>Flight Planning Details</summary>
          <div data-planning-details></div>${ottoWarehouseSpace(choices.warehouses)}</details>
        ${choices.aircraft_issue ? `<p class="notice">${esc(choices.aircraft_issue)}</p>` : ""}
        <p role="status" data-plan></p>
        <div data-range-advisory></div>
        <div data-positioning hidden><label class="otto-check"><input type="checkbox" name="confirm_empty">
          Confirm empty positioning with zero cargo</label></div>
        <section class="otto-loading" aria-label="Cargo loading">
          ${dispatchLoadSummary()}
          <div class="ls-tabs" role="tablist" aria-label="Cargo loading views">
            ${[["selection","Cargo Selection"],["limits","Load &amp; Limits"],["manifest","Cargo Manifest"]].map(([id,label], index) =>
              `<button type="button" role="tab" id="otto-load-tab-${id}" aria-controls="otto-load-${id}"
                aria-selected="${index === 0}" tabindex="${index === 0 ? 0 : -1}" data-load-tab="${id}">${label}</button>`).join("")}</div>
          <p role="status" data-load-status></p>
          <div data-load-errors></div>
          <div id="otto-load-selection" role="tabpanel" aria-labelledby="otto-load-tab-selection" data-cargo></div>
          <div id="otto-load-limits" role="tabpanel" aria-labelledby="otto-load-tab-limits" tabindex="0" data-load-limits hidden></div>
          <div id="otto-load-manifest" role="tabpanel" aria-labelledby="otto-load-tab-manifest" tabindex="0" data-load-manifest hidden></div>
        </section>
        <section class="otto-plan-section" aria-label="Flight planning">
          <div data-simbrief hidden>
            <label class="field" data-simbrief-route hidden>Share a saved route with SimBrief (optional)
              <select name="simbrief_preferred"><option value="">Let SimBrief choose the route</option></select>
              <small>Choose a routing only if its reuse terms allow sharing it with SimBrief.</small>
            </label>
            <div class="staff-actions">
              <button type="button" class="btn ghost" data-generate>Generate SimBrief OFP</button>
              <button type="button" class="btn ghost" data-import="generated" disabled>Import generated OFP</button>
              <button type="button" class="btn ghost" data-import="latest">Import my latest OFP</button>
            </div>
            <details class="ops-details"><summary>Manual OFP import</summary>
            <label class="field">SimBrief OFP ID <input name="ofp_id" maxlength="32"></label>
            <label class="field">SimBrief JSON or XML <textarea name="ofp_raw" rows="3"></textarea></label>
            <button type="button" class="btn ghost" data-import="manual">Validate imported OFP</button></details>
            <p role="status" data-ofp-status>Awaiting generation or import.</p>
            <button type="button" class="btn ghost small" data-create-routing hidden>Save as Preferred Routing</button>
            <p role="status" data-create-routing-status></p>
          </div>
          <p class="notice" data-zone hidden></p>
          <label class="otto-check" data-ack hidden><input type="checkbox" name="zone_ack"> Acknowledge this caution area</label>
        </section>
        <p role="status" data-prepare-status></p>

        <div class="otto-release-actions"><p data-release-readiness></p>
          <button class="btn" data-preview disabled>Review release</button></div><div data-review></div></div></form>`;
      observeDispatchStaffToolbar(work.closest(".staff-workspace"));
      const form = work.querySelector("form"), review = form.querySelector("[data-review]");
      const prepareStatus = form.querySelector("[data-prepare-status]"), preview = form.querySelector("[data-preview]");
      const readiness = form.querySelector("[data-release-readiness]");
      const cargo = form.querySelector("[data-cargo]");
      const sb = form.querySelector("[data-simbrief]"), planStatus = sb.querySelector("[data-ofp-status]");
      const zone = form.querySelector("[data-zone]"), ack = form.querySelector("[data-ack]");
      let edit = 0, planRequest = 0, plan = null, committedPlan = null, committing = false;
      let generatedId = "", zoneConfirmation = null;
      let quote = null, staleQuote = false;
      let packed = null, loadState = "", loadError = null, loadVersion = 0, loadTimer, loadBusy = false, queuedLoad = false;
      const loadStatus = form.querySelector("[data-load-status]");
      const loadErrors = form.querySelector("[data-load-errors]");
      const loadLimits = form.querySelector("[data-load-limits]"), loadManifest = form.querySelector("[data-load-manifest]");
      const tabs = [...form.querySelectorAll("[data-load-tab]")];
      tabs.forEach((tab, index) => {
        tab.onclick = () => {
          tabs.forEach(button => {
            button.tabIndex = button === tab ? 0 : -1;
            button.setAttribute("aria-selected", String(button === tab));
            form.querySelector("#" + button.getAttribute("aria-controls")).hidden = button !== tab;
          });
        };
        tab.onkeydown = event => {
          const next = {ArrowLeft:(index+2)%3, ArrowRight:(index+1)%3, Home:0, End:2}[event.key];
          if (next == null) return;
          event.preventDefault();
          tabs[next].click();
          tabs[next].focus();
        };
      });
      function renderLoad() {
        const waiting = form.elements.registration.value ? "Choose cargo or confirm empty positioning." : "Choose an aircraft to preview the loadsheet.";
        const validity = allocating ? "Allocating cargo…" : loadState === "pending" ? "Packing selected cargo…" : loadState === "valid" ?
          (method() === "simbrief" && !committedPlan ? "Preliminary loadsheet valid with estimated fuel. Validate the SimBrief OFP for release." :
            "Preliminary loadsheet valid for the current inputs.") : waiting;
        loadStatus.textContent = (!allocating && loadError ? loadError.message : validity) +
          (packed && loadState !== "valid" ? " Last valid preview · current selection not packed." : "");
        loadStatus.classList.toggle("otto-alert", !!loadError);
        const affected = new Set(loadError?.data?.loading?.awbs || []);
        const rejected = picker.selected().filter(item => affected.has(item.awb));
        loadErrors.innerHTML = rejected.length ? `<div class="otto-load-saved"><span>Affected AWBs</span>
          ${rejected.map(item => `<button type="button" class="btn ghost small" data-remove-awb="${esc(item.id)}">Deselect ${esc(item.awb)}</button>`).join("")}</div>` : "";
        loadErrors.onclick = event => {
          const button = event.target.closest("[data-remove-awb]");
          if (button) picker.remove(button.dataset.removeAwb);
        };
        const current = loadState === "valid" && !allocating ? packed : null;
        loadLimits.innerHTML = current ? ottoLoadDeck(current, loadLimits.dataset.selectedPos, true) : '<p class="muted">No validated limits for the current selection.</p>';
        loadManifest.innerHTML = current ? ottoLoadManifest(current, true) : '<p class="muted">No valid manifest for the current selection.</p>';
        if (current) [loadLimits, loadManifest].forEach(host => wireOttoLoad(host, current, id => picker.remove(id)));
      }
      function queueLoad({clear = false, suspend = false} = {}) {
        if (clear) {
          packed = null;
          delete loadLimits.dataset.selectedPos;
        }
        clearTimeout(loadTimer);
        loadVersion++;
        queuedLoad = false;
        loadError = null;
        const input = releaseInput();
        const ready = input.registration && (input.loading_mode === "positioning" ? input.confirm_empty :
          (input.cargo_ids.length || choices.unified_persistent_cargo) && input.cargo_ids.length <= 100);
        loadState = !suspend && ready ? "pending" : packed ? "stale" : "";
        if (loadState === "pending") loadTimer = setTimeout(runLoad, 220);
        renderLoad();
      }
      async function runLoad() {
        if (!form.isConnected) return;
        if (loadBusy) { queuedLoad = true; return; }
        const version = loadVersion, input = releaseInput();
        if (input.planning_method === "simbrief" && !input.plan_token) input.planning_method = "estimated";
        loadBusy = true;
        try {
          const result = await post(OTTO_API + "/loadsheet", input);
          if (!form.isConnected || version !== loadVersion) return;
          packed = result.loadsheet;
          loadState = "valid";
        } catch (error) {
          if (!form.isConnected || version !== loadVersion) return;
          loadState = "invalid";
          loadError = error;
        } finally {
          loadBusy = false;
          if (form.isConnected && version === loadVersion) {
            renderLoad();
            selection();
          }
          if (queuedLoad) { queuedLoad = false; runLoad(); }
        }
      }
      const planningDetails = form.querySelector("[data-planning-details]");
      const stickyLoad = form.querySelector("[data-dispatch-load-summary]");
      const rangeAdvisory = form.querySelector("[data-range-advisory]");
      const airportTimes = form.querySelector("[data-airport-times]");
      const method = () => form.elements.planning_method.value;
      const setZone = (assessment, token = null) => {
        zone.hidden = !assessment;
        zone.textContent = assessment?.text || "";
        ack.hidden = !token;
        form.elements.zone_ack.checked = false;
        zoneConfirmation = token;
      };
      const invalidate = () => {
        edit++;
        staleQuote ||= !!quote;
        quote = null;
        review.replaceChildren();
      };
      const releaseInput = () => {
        const departure = form.elements.departure_mode?.value === "later" ? form.elements.departure.value : "";
        return {...spec, departure: departure ? departure + "Z" : null, registration: form.elements.registration.value,
          ...picker.input(), loading_mode: form.elements.loading_mode.value,
          confirm_empty: form.elements.confirm_empty.checked, planning_method: method(),
          preferred_route: method() === "preferred" ? form.elements.preferred_route.value || null : null,
          allow_estimated: form.elements.allow_estimated.checked,
          plan_token: committedPlan?.plan_token, zone_ack: form.elements.zone_ack.checked ? zoneConfirmation : null};
      };
      const picker = wireOttoCargo(cargo, choices, () => ({
        room:method() === "simbrief" ? committedPlan?.plan.room_lbs ?? plan?.max_payload_lbs : plan?.room_lbs,
        volume:plan?.volume_m3
      }), () => changeRelease("cargo"));
      const times = () => {
        const depart = form.elements.departure_mode?.value === "later"
          ? Date.parse(form.elements.departure.value + "Z") / 1000 : now();
        const out = quote?.planned_out ?? choices.scheduled_out ?? (Number.isFinite(depart) ? depart : null);
        const minutes = (method() === "simbrief" ? committedPlan?.plan : plan)?.block_min;
        const estimatedArrival = out != null && minutes != null ? out + minutes*60 : choices.scheduled_in;
        return {out, arrival:quote?.planned_in ?? estimatedArrival};
      };
      const updateTimes = () => ottoAirportTimes(airportTimes, {
        origin:source.dep, destination:source.arr, zones:quote?.airport_zones || choices.airport_zones || {},
        now:now(), ...times()
      });
      updateAirportClock = updateTimes;
      form.elements.departure?.addEventListener("input", updateTimes);
      function selection() {
        updateTimes();
        const advisory = committedPlan ? committedPlan.plan.range_advisory : plan?.range_advisory;
        rangeAdvisory.innerHTML = ottoRangeAdvisory(advisory, !!committedPlan);
        const selected = picker.selected();
        const positioning = form.elements.loading_mode.value === "positioning";
        const preliminaryWarning = picker.update();
        const overLimit = loadState === "valid" ? "" : preliminaryWarning;
        if (overLimit) prepareStatus.textContent = overLimit;
        else if (prepareStatus.dataset.capacity === "1") prepareStatus.textContent = "";
        prepareStatus.dataset.capacity = overLimit ? "1" : "0";
        const frame = choices.aircraft.find(f => f.reg === form.elements.registration.value);
        const turnaroundBlocked = frame?.ready_at > now() && (!times().out || times().out < frame.ready_at);
        const ready = !turnaroundBlocked && !!plan && (positioning ? form.elements.confirm_empty.checked : (selected.length > 0 || choices.unified_persistent_cargo) && !overLimit);
        sb.querySelector("[data-generate]").disabled = !ready;
        sb.querySelectorAll("[data-import]").forEach(button => {
          button.disabled = !ready || (button.dataset.import === "generated" && !generatedId);
        });
        const usable = method() === "simbrief" ? !!committedPlan : !plan?.estimated_error;
        preview.disabled = !ready || !usable || committing || allocating || loadState !== "valid" || (!!zoneConfirmation && !form.elements.zone_ack.checked);
        sb.querySelector("[data-create-routing]").hidden = !committedPlan || !frame;
        const inputPlan = method() === "simbrief" ? committedPlan?.plan : plan;
        if (automatic) {
          automatic.disabled = !plan || !!committedPlan || allocating;
          automatic.title = committedPlan ? "Changing cargo requires a new OFP. Allocate before importing." : "";
        }
        const totals = picker.measure(), currentLoad = loadState === "valid" && !allocating ? packed : null;
        const aircraft = frame ? `${frame.reg} · ${frame.type}` : "Choose aircraft";
        const route = `${source.dep} → ${source.arr}`;
        form.querySelector("[data-planned-aircraft]").textContent = frame ? aircraft : "";
        const capacity = currentLoad ? ottoLoadCapacity(currentLoad) : null;
        renderDispatchLoadSummary(stickyLoad, {
          aircraft, route, selected:totals.count,
          state:allocating || loadState === "pending" ? "calculating" :
            choices.aircraft.length ? loadState || "awaiting" : "unavailable",
          totals:currentLoad?.totals, room:currentLoad?.room_lbs ?? loadError?.data?.loading?.room_lbs ?? inputPlan?.room_lbs,
          cube:currentLoad?.volume_m3,
          volume:currentLoad?.available_volume_m3, deck:currentLoad?.deck, positions:currentLoad?.positions,
          consolidation:currentLoad?.consolidation, retained:currentLoad?.retained_buildup,
          constraint:!allocating && (loadError?.message || capacity?.constraint)
        });
        readiness.textContent = turnaroundBlocked ? "Ground Turnaround. Earliest departure is " + stamp(frame.ready_at) + "." :
          preview.disabled ? "Awaiting required release inputs" : "Ready for review";
        ottoFlightPlanningDetails(planningDetails, {plan:inputPlan, capacity, review:quote, stale:staleQuote});
      }
      let allocating = false;
      const automatic = choices.unified_persistent_cargo ? document.createElement("button") : null;
      if (automatic) {
        automatic.type = "button";
        automatic.className = "btn ghost small";
        automatic.dataset.autoCargo = "";
        automatic.textContent = "Allocate automatically";
        automatic.disabled = true;
        cargo.querySelector(".otto-cargo-heading").append(automatic);
      }
      if (automatic) automatic.onclick = async () => {
        const snapshot = edit, input = releaseInput();
        if (input.planning_method === "simbrief") input.planning_method = "estimated";
        clearTimeout(loadTimer);
        loadVersion++;
        queuedLoad = false;
        allocating = true;
        renderLoad();
        selection();
        try {
          const result = await post(OTTO_API + "/loadsheet", {...input, cargo_ids:null});
          if (!form.isConnected || snapshot !== edit) return;
          picker.setSelection(result.cargo_ids);
          invalidate();
          clearTimeout(loadTimer);
          loadVersion++;
          queuedLoad = false;
          packed = result.loadsheet;
          loadState = "valid";
          loadError = null;
        } catch (error) {
          if (form.isConnected && snapshot === edit) {
            loadState = "invalid";
            loadError = error;
            prepareStatus.textContent = error.message;
          }
        } finally {
          allocating = false;
          if (form.isConnected) {
            renderLoad();
            selection();
          }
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
          const {departure, planning_method, preferred_route, allow_estimated} = releaseInput();
          const result = await api(optionURL({registration, planning_method, allow_estimated,
            ...(preferred_route ? {preferred_route} : {}), ...(departure ? {departure} : {})}));
          if (!form.isConnected || requested !== planRequest) return;
          plan = result;
          target.textContent = "";
          if (method() !== "simbrief") setZone(plan.estimated_error ? {text:plan.estimated_error} : plan.zone);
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
        if (["registration", "planning_method"].includes(field)) {
          const aircraft = choices.aircraft.find(frame => frame.reg === form.elements.registration.value)?.type;
          const compatible = routingData.routings.filter(route => route.status === "active" && aircraft &&
            (!route.types.length || route.types.includes(aircraft)));
          const sharing = form.elements.simbrief_preferred;
          sharing.options.length = 1;
          compatible.forEach(route => sharing.add(new Option(route.data.name,route.id)));
          sharing.closest("label").hidden = !compatible.length;
        }
        setZone(method() === "estimated" ? choices.zone || (plan?.estimated_error && {text:plan.estimated_error}) :
          choices.zone?.restricted_airport ? choices.zone : null);
        form.querySelector("[data-preferred]").hidden = method() !== "preferred";
        form.querySelector("[data-fallback]").hidden = method() !== "auto";
        if (field === "registration" && form.elements.departure_mode && !form.elements.departure.value) {
          const frame = choices.aircraft.find(f => f.reg === form.elements.registration.value);
          if (frame?.ready_at > now()) {
            form.elements.departure_mode.value = "later";
            form.elements.departure.value = new Date(Math.ceil(frame.ready_at / 60) * 60000).toISOString().slice(0,16);
            form.elements.departure.closest("label").hidden = false;
            form.elements.departure.required = true;
          }
        }
        if (["registration", "planning_method", "preferred_route", "allow_estimated"].includes(field)) planTail();
        if (field === "departure_mode") {
          const scheduled = form.elements.departure_mode.value === "later";
          form.elements.departure.closest("label").hidden = !scheduled;
          form.elements.departure.required = scheduled;
        }
        if (["departure", "departure_mode"].includes(field)) planTail();
        if (field === "loading_mode") {
          const empty = form.elements.loading_mode.value === "positioning";
          tabs[0].click();
          cargo.querySelector("h4").textContent = empty ? "Empty positioning" : "Cargo Transfer";
          [...cargo.children].slice(1).forEach(child => child.hidden = empty);
          cargo.querySelector("label").hidden = empty;
          form.querySelector("[data-positioning]").hidden = !empty;
          form.elements.confirm_empty.checked = false;
          if (empty) picker.clear();
        }
        queueLoad({clear:field === "registration"});
        selection();
      }
      sb.querySelector("[data-generate]").onclick = async () => {
        const attempt = edit, activePlan = () => attempt === edit && form.isConnected;
        try {
          const preferred = form.elements.simbrief_preferred.value;
          const id = await ottoGenerateSimBrief(post, {...releaseInput(),
            preferred_for_simbrief:preferred || undefined, simbrief_route_authorized:Boolean(preferred)}, activePlan);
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
        queueLoad({suspend:true});
        selection();
        try {
          const imported = await post(OTTO_API + "/plan", {...releaseInput(), action:"import",
            ofp_id: mode === "generated" ? generatedId : mode === "manual" ? form.elements.ofp_id.value.trim() : null,
            raw: mode === "manual" ? form.elements.ofp_raw.value.trim() : null});
          if (attempt !== edit || !form.isConnected) return;
          committedPlan = imported;
          queueLoad();
          planStatus.textContent = "Imported · Validation passed · " + imported.plan.identity;
        } catch (error) {
          if (attempt !== edit || !form.isConnected) return;
          setZone(error.data?.zone);
          loadError = error;
          loadState = "invalid";
          renderLoad();
          planStatus.textContent = "Validation failed · " + error.message;
        } finally { if (attempt === edit && form.isConnected) selection(); }
      });
      sb.querySelector("[data-create-routing]").onclick = async event => {
        const original = committedPlan;
        const frame = choices.aircraft.find(f => f.reg === form.elements.registration.value);
        if (!original || !frame) return;
        await ottoRoutingFromDispatch(work,event.currentTarget,sb.querySelector("[data-create-routing-status]"),
          {origin:source.dep,destination:source.arr,type:frame.type,plan_token:original.plan_token},searchAirports,post,
          () => form.isConnected && committedPlan === original);
      };
      setZone(choices.zone);
      renderLoad();
      selection();
      form.onsubmit = async event => {
        event.preventDefault();
        const submission = ++edit, input = releaseInput();
        review.replaceChildren();
        staleQuote ||= !!quote;
        quote = null;
        prepareStatus.textContent = "";
        preview.disabled = true;
        try {
          const result = await post(OTTO_API + "/dispatch", {...input, action:"preview"});
          if (!active() || !form.isConnected || edit !== submission) return;
          quote = result;
          review.innerHTML = `<h3>Review release</h3>${ottoReview(result)}
            <button class="btn" type="button" data-confirm-release>Confirm Otto dispatch</button><p role="status"></p>`;
          wireOttoFrozenLoads(review, [result.loadsheet]);
          if (proposal && result.review !== proposal.review) {
            review.querySelector("h3").insertAdjacentHTML("afterend", '<p class="notice">Current inputs differ from the shortlist. Review the updated estimate before confirming.</p>');
          }
          const requestKey = browserUUID(), confirm = review.querySelector("[data-confirm-release]");
          confirm.onclick = async () => {
            committing = confirm.disabled = true;
            preview.disabled = true;
            try {
              const release = await post(OTTO_API + "/dispatch", {...input, action:"commit", review:result.review, request_key:requestKey});
              if (active()) await finishDispatch(release);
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
        picker.setSelection(proposal.cargo_ids);
        const reviewEdit = edit;
        await planTail();
        if (form.isConnected && edit === reviewEdit) {
          queueLoad();
          if (loadState === "pending") {
            clearTimeout(loadTimer);
            await runLoad();
          }
          if (form.isConnected && edit === reviewEdit && !preview.disabled) form.requestSubmit(preview);
        }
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
      void showQueue();
      if (tab === "dispatch") showSearch();
      else if (tab === "priorities") showPriorities();
      else if (tab === "fleet") await ottoFleetLocations(work, startFleetDispatch, () => active() && attempt === version, post, refresh, now);
      else if (tab === "rotations") await ottoRotationWorkspace(work, post, refresh, stamp, () => active() && attempt === version, id => showRecord({id}), finishDispatch);
      else if (tab === "routings") await ottoRoutingWorkspace(work, post, refresh, data.can_dispatch || data.can_manage_policy, searchAirports,
        () => active() && attempt === version);
      else if (tab === "settings") {
        work.innerHTML = `<section class="otto-settings-card"><h3>Otto configuration</h3>${ottoDefinition([
          ["Dispatch", data.config.enabled ? "Enabled" : "Disabled"], ["Concurrent commitments", data.config.maximum],
          ["Network", ottoNetwork(data.network)]])}
          ${data.can_manage_policy ? '<a class="btn ghost" href="#staff/features">Open Feature Management</a>' : ""}</section>
          ${data.can_manage_policy ? '<section class="otto-settings-card" data-turn-settings></section>' : ""}
          <section class="otto-settings-card"><div data-navigation-settings></div></section>`;
        if (data.can_manage_policy) await ottoTurnaroundSettings(work.querySelector("[data-turn-settings]"),
          () => active() && attempt === version);
        if (!active() || attempt !== version) return;
        await ottoNavigationWorkspace(work.querySelector("[data-navigation-settings]"),post,data.confirmation,
          () => active() && attempt === version);
      } else showOperations();
      if (tab === "active" || tab === "history") linkLegacyOttoDispatchers(operationTable, data.flights);
    } catch (error) { if (attempt === version) viewError(error); }
  }

  async function selectTab(tab) {
    state.tab = tab;
    if (tab !== "active") queuePanel.hidden = true;
    if (tab === "dispatch") nextDispatch.hidden = true;
    buttonList.forEach(button => button.setAttribute("aria-pressed", String(tab === button.dataset.tab)));
    work.replaceChildren();
    if (dialog.open) dialog.close();
    return refresh();
  }
  root.querySelector("[data-refresh]").onclick = () => {
    opportunitySnapshot = scheduledOrigins = null;
    return refresh();
  };
  buttonList.forEach(button => button.onclick = () => selectTab(button.dataset.tab));
  let lastPoll = Date.now(), airportMinute;
  const timer = setInterval(() => {
    if (!active()) { clearInterval(timer); return; }
    tick();
    const minute = Math.floor(now()/60);
    if (state.tab === "dispatch" && !document.hidden && airportMinute !== minute) {
      airportMinute = minute;
      updateAirportClock();
    }
    if (state.tab === "dispatch" && !document.hidden) {
      const status = work.querySelector("[data-route-status][data-refresh-after]");
      if (status && Date.now() >= Number(status.dataset.refreshAfter)) {
        delete status.dataset.refreshAfter;
        status.textContent += " · Refresh to check current availability";
      }
    }
    if (state.tab === "active" && !document.hidden && !dialog.open && Date.now()-lastPoll >= 20000) {
      lastPoll = Date.now();
      refresh();
    }
  }, 1000);
  await selectTab(query.get("tab") === "priorities" && ottoTabs.priorities ? "priorities" :
    query.get("tab") === "positioning" ? "dispatch" : query.get("tab") === "navigation" ? "settings" :
    Object.hasOwn(ottoTabs, query.get("tab")) ? query.get("tab") : "active");
}

function updateTurnaroundCountdowns(root, now) {
  for (const element of root.querySelectorAll("[data-turn-ready]")) {
    const minutes = Math.max(0, Math.ceil((Number(element.dataset.turnReady) - now()) / 60));
    element.textContent = minutes ? aviation.block(minutes) + " remaining" : "Turnaround elapsed";
  }
}

async function ottoTurnaroundSettings(root, current) {
  const endpoint = "/api/staff/otto-policy";
  const settings = await api(endpoint);
  if (!current()) return;
  const types = settings.turnaround_types;
  const fields = [["fallback_commercial","Fallback commercial"], ["fallback_positioning","Fallback empty positioning"],
    ["technical","Technical-stop minimum"]];
  const number = (name, label) => `<input name="${esc(name)}" type="number" min="0" max="1440" step="1" required aria-label="${esc(label)}">`;
  root.innerHTML = `<h3>Ground Turnaround</h3><form class="staff-form">
    <label class="otto-check"><input name="enabled" type="checkbox"> Enable Ground Turnaround</label>
    <p class="muted">Settings apply to future arrivals. Recorded ready times stay in effect when you disable Ground Turnaround.</p>
    <div class="otto-config-grid">${fields.map(([name,label]) => `<label class="field">${label} (min)${number(name,label)}</label>`).join("")}</div>
    <div class="staff-table-scroll"><table class="staff-table">
      <thead><tr><th>Aircraft type</th><th>Commercial (min)</th><th>Empty positioning (min)</th></tr></thead>
      <tbody>${types.map(code => `<tr><th scope="row">${esc(code)}</th>
        <td>${number(code + "-commercial", code + " commercial")}</td>
        <td>${number(code + "-positioning", code + " empty positioning")}</td></tr>`).join("")}</tbody>
    </table></div>
    <label class="otto-check"><input name="confirmed" type="checkbox" required> Confirm Ground Turnaround changes</label>
    <div class="staff-actions"><button class="btn" value="save">Save Ground Turnaround</button>
      <button class="btn ghost" value="restore">Restore recommended defaults</button></div>
    <p role="status"></p></form>`;
  const form = root.querySelector("form"), input = form.elements, status = form.querySelector("[role=status]");
  let config;
  function display(policy) {
    config = policy;
    input.enabled.checked = policy.enabled;
    fields.forEach(([name]) => { input[name].value = policy[name]; });
    types.forEach(code => {
      for (const profile of ["commercial","positioning"])
        input[code + "-" + profile].value = policy.profiles[code]?.[profile] ?? policy["fallback_" + profile];
    });
    input.confirmed.checked = false;
  }
  form.onsubmit = async event => {
    event.preventDefault();
    const button = event.submitter;
    const profiles = Object.fromEntries(types.filter(code => config.profiles[code] ||
      ["commercial","positioning"].some(profile => input[code + "-" + profile].valueAsNumber !== config["fallback_" + profile]))
      .map(code => [code, Object.fromEntries(["commercial","positioning"].map(profile =>
        [profile, input[code + "-" + profile].valueAsNumber]))]));
    const policy = Object.fromEntries(fields.map(([name]) => [name, input[name].valueAsNumber]));
    Object.assign(policy, {enabled:input.enabled.checked, profiles});
    button.disabled = true;
    try {
      const result = await ottoPost(endpoint, settings.confirmation, {section:"turnaround", revision:config.revision,
        confirmed:input.confirmed.checked, restore:button.value === "restore", policy});
      display(result.turnaround);
      status.textContent = "Ground Turnaround settings saved.";
    } catch (error) { status.textContent = error.message; }
    finally { button.disabled = false; }
  };
  display(settings.turnaround);
}

async function ottoFleetLocations(root, startDispatch, current, post, refresh, now) {
  const filters = ["airport-search", "fleet-type", "fleet-status", "fleet-sort"].map(key =>
    root.querySelector(`[data-${key}]`)?.value);
  const expanded = [...root.querySelectorAll("details[open][data-fleet-station]")].map(item => item.dataset.fleetStation);
  root.innerHTML = '<p role="status">Loading fleet locations…</p>';
  try {
    const snapshot = await api(OTTO_API + "/fleet-locations");
    if (!current()) return;
    const {aircraft, airports, can_plan, can_complete_turnaround} = snapshot;
    const types = [...new Set(aircraft.map(row => row.type))].sort();
    root.innerHTML = `<h3>Fleet Locations</h3><div class="fleet-location-tools">
      <label>Airport <input type="search" maxlength="80" data-airport-search placeholder="ICAO or airport name"></label>
      <label>Aircraft type <select data-fleet-type><option value="">All aircraft types</option>
        ${types.map(type => `<option>${esc(type)}</option>`).join("")}</select></label>
      <label>Availability <select data-fleet-status>${fleetStatusChoices()}</select></label>
      <label>Sort stations <select data-fleet-sort><option value="airport">Airport ICAO</option><option value="ground">Most on ground</option>
        <option value="ready">Most dispatchable</option><option value="reserved">Most reserved</option>
        <option value="restricted">Most restricted</option></select></label></div>
      <p class="muted">Updated ${aviation.stamp(snapshot.refreshed_at)}. Dispatchability is checked again for the selected route and release.</p>
      <div data-fleet-results></div>`;
    const search = root.querySelector("[data-airport-search]"), type = root.querySelector("[data-fleet-type]");
    const status = root.querySelector("[data-fleet-status]"), sort = root.querySelector("[data-fleet-sort]");
    const results = root.querySelector("[data-fleet-results]");
    for (const [index, field] of [search, type, status, sort].entries())
      if (filters[index] !== undefined) field.value = filters[index];
    const category = row => row.availability === "available" && !row.dispatchable ? "unavailable" : row.availability;
    const dispatchButton = (code, reg = "") => `<button type="button" class="btn ghost small"
      data-fleet-dispatch="${esc(code)}" data-registration="${esc(reg)}"${reg ? ` aria-label="Plan Otto dispatch for ${esc(reg)}"` : ""}>
      Plan dispatch</button>`;
    const table = (rows, label) => `<div class="staff-table-scroll" role="region" aria-label="${esc(label)}" tabindex="0">
      <table class="staff-table"><thead><tr><th scope="col">Registration</th><th scope="col">Type</th><th scope="col">Position</th>
        <th scope="col">Operational status</th><th scope="col">Availability</th><th scope="col">Assignment</th>
        ${can_plan || can_complete_turnaround ? '<th scope="col">Actions</th>' : ""}</tr></thead><tbody>
        ${rows.map(row => `<tr><th scope="row">${esc(row.reg)}</th><td>${esc(row.type)}</td>
          <td>${esc(row.location || (row.position === "airborne" ? "In flight" : "Unknown"))}</td>
          <td>${esc(row.status)}</td><td>${esc(row.dispatchable ? "Dispatchable" : fleetStatus[category(row)])}
            ${row.ready_at ? `<small data-turn-ready="${row.ready_at}"></small><small>Ready ${esc(fleetTurnaroundTime(row))}</small>` : ""}
            ${row.restriction && row.availability !== "turnaround" ? `<small>${esc(row.restriction)}</small>` : ""}</td>
          <td>${esc(row.assignment || "—")}</td>
          ${can_plan || can_complete_turnaround ? `<td>${can_plan && (row.dispatchable || row.eligible_later) ?
            dispatchButton(row.location, row.reg) : ""}
            ${can_complete_turnaround && row.turnaround_flight ? `<details><summary>Complete Turnaround Now</summary>
              <form data-turnaround-flight="${esc(row.turnaround_flight)}">
                <p>${esc(row.reg)} at ${esc(row.location)} · ${aviation.block(Math.max(0, Math.ceil((row.ready_at-now())/60)))} remaining</p>
                <label>Operational reason <input name="reason" maxlength="240" required></label>
                <label><input name="confirmed" type="checkbox" required> Confirm completion</label>
                <button class="btn small">Complete Turnaround Now</button><p role="status"></p>
              </form></details>` : ""}</td>` : ""}</tr>`).join("")}
        </tbody></table></div>`;
    function render(initial = []) {
      const open = new Set(initial);
      results.querySelectorAll("details[open]").forEach(item => open.add(item.dataset.fleetStation));
      const query = search.value.trim().toLowerCase(), grouped = new Map(), airborne = [], unknown = [];
      for (const row of aircraft) {
        if (type.value && row.type !== type.value || status.value && category(row) !== status.value) continue;
        if (query && ![row.location, airports[row.location]?.name, airports[row.location]?.city].join(" ").toLowerCase().includes(query)) continue;
        if (row.position === "airborne") airborne.push(row);
        else if (row.position === "unknown") unknown.push(row);
        else {
          if (!grouped.has(row.location)) grouped.set(row.location, []);
          grouped.get(row.location).push(row);
        }
      }
      const stations = [...grouped.entries()].map(([code, rows]) => {
        const ready = rows.filter(row => row.dispatchable).length;
        const reserved = rows.filter(row => row.availability === "reserved").length;
        return {code, rows, ground:rows.length, ready, reserved, restricted:rows.length - ready - reserved};
      }).sort((a, b) => (sort.value === "airport" ? 0 : b[sort.value] - a[sort.value]) || a.code.localeCompare(b.code));
      results.innerHTML = stations.map(station => `<details class="fleet-station-group" data-fleet-station="${esc(station.code)}"
        ${open.has(station.code) ? "open" : ""}><summary>${esc(fleetAirportName(airports[station.code], station.code))}
          <span class="fleet-station-metrics"><span>${station.ground} on ground</span><span>${station.ready} dispatchable</span>
            <span>${station.reserved} reserved</span><span>${station.restricted} restricted</span></span></summary>
          ${can_plan && station.ready ? `<div class="staff-actions">${dispatchButton(station.code)}</div>` : ""}
          ${table(station.rows, airports[station.code].name)}</details>`).join("") +
        (airborne.length ? `<details class="fleet-station-group" data-fleet-station="airborne" ${open.has("airborne") ? "open" : ""}>
          <summary>Airborne aircraft · ${airborne.length}</summary>${table(airborne, "Airborne aircraft")}</details>` : "") +
        (unknown.length ? `<details class="fleet-station-group" data-fleet-station="unknown" ${open.has("unknown") ? "open" : ""}>
          <summary>Unknown location · ${unknown.length}</summary>${table(unknown, "Unknown location")}</details>` : "");
      if (!results.innerHTML) results.innerHTML = "<p>No aircraft match these filters.</p>";
      updateTurnaroundCountdowns(root, now);
      results.querySelectorAll("[data-turnaround-flight]").forEach(form => form.onsubmit = async event => {
        event.preventDefault();
        event.submitter.disabled = true;
        try {
          await post(OTTO_API + "/" + form.dataset.turnaroundFlight + "/turnaround", {
            confirmed:form.elements.confirmed.checked, reason:form.elements.reason.value
          });
          await refresh();
        } catch (error) { form.querySelector("[role=status]").textContent = error.message; }
        finally { event.submitter.disabled = false; }
      });
      results.querySelectorAll("[data-fleet-dispatch]").forEach(button => button.onclick = () =>
        startDispatch(button.dataset.fleetDispatch, button.dataset.registration));
    }
    search.oninput = type.onchange = status.onchange = sort.onchange = () => render();
    render(expanded);
  } catch (error) {
    if (current()) root.querySelector("[role=status]").textContent = error.message;
  }
}

async function ottoRotationWorkspace(root, post, refresh, stamp, current, inspect, finishDispatch) {
  const path = OTTO_API + "/rotations";
  const result = await api(path);
  if (!current()) return;
  const phase = row => row.flight_issue || row.issue ? "Operational hold" :
    ({flight:{Committed:"Awaiting departure", Enroute:"Airborne", Settling:"Settling"}[row.flight_status],
      ground:"Ground stop · next sector planning queued", hold:"Operational hold",
      completed:"Completed", interrupted:"Interrupted"}[row.status] || row.status);
  const legacy = result.mode === "legacy";
  root.innerHTML = `<div class="staff-page-bar"><h3>Operational rotations</h3>
      <a href="${legacy ? "#staff/programmes?rotation=" : "#staff/schedules?tab=rotations"}">${legacy ? "Legacy programme workspace" : "SOC workspace"}</a></div>
    <p class="muted">${legacy ? "Legacy · Published rotation programmes with reviewed operating terms" : "SOC · Published operational rotation opportunities"}</p>
    ${result.blocked?.length ? `<details><summary>${result.blocked.length} legacy programmes need review</summary>
      <ul>${result.blocked.map(row => `<li><a href="#staff/programmes?rotation=${encodeURIComponent(row.id)}">${esc(row.name)}</a> · ${esc(row.reason)}</li>`).join("")}</ul></details>` : ""}
    ${result.can_dispatch && !result.cargo_enabled ? '<p class="notice">Enable Unified Persistent Cargo to authorize an Otto rotation.</p>' : ""}
    ${result.can_dispatch && result.cargo_enabled ? `<form class="staff-form" data-rotation-release>
      <div class="otto-config-grid">
        <label class="field">Published occurrence <select name="rotation" required><option value="">Select rotation</option>
          ${result.opportunities.map(plan => `<option value="${esc(plan.id)}">${esc(plan.name)} · ${esc(plan.service_day)} · ${esc(plan.routing.join(" → "))}</option>`).join("")}</select></label>
        <label class="field">Assigned registration ${legacy ?
          '<select name="registration" required><option value="">Choose a rotation first</option></select>' :
          '<input name="registration" maxlength="24" required>'}</label>
        <label class="field">Sector planning <select name="method"><option value="auto">Automatic · preferred when available</option>
          <option value="estimated">PAC Estimated Planning</option><option value="preferred">Require preferred routes</option></select></label>
        <label class="field"><input type="checkbox" name="fallback" checked> Allow PAC Estimated fallback</label>
      </div><div data-rotation-overview></div><div data-sector-options></div>
      <label class="field"><input type="checkbox" name="first_ofp"> Import SimBrief OFP for the first sector</label>
      <div data-first-ofp hidden><label class="field">First-sector SimBrief OFP JSON or XML
        <textarea name="ofp_raw" rows="4"></textarea></label>
        <button type="button" class="btn ghost small" data-import-ofp>Validate first-sector OFP</button><p data-ofp-state></p></div>
      <button class="btn" type="submit">Review rotation release</button>
      <div data-rotation-review></div><p role="status"></p></form>` : ""}
    <div class="otto-rotation-list">${result.rotations.map((row, i) => {
      const sector = row.plan.sectors[row.sector], totals = row.results;
      const atStop = !row.flight_id && row.sector > 0 && ["ground","hold"].includes(row.status);
      const last = atStop && row.sector_flights?.find(operation => operation.sector === row.sector-1);
      const stop = atStop ? row.plan.sectors[row.sector-1].stop : sector.stop;
      const recover = result.can_dispatch && (row.status === "hold" || row.flight_issue ||
        row.status === "ground" || row.flight_status === "Committed");
      return `<article class="panel otto-rotation-card"><div class="staff-page-bar">
        <h4>${esc(row.plan.name)}</h4><strong>${esc(phase(row))}</strong></div>
        <p>${esc(row.plan.routing.join(" → "))} · ${esc(row.plan.service_day)} ·
          ${esc(row.plan.legacy_source ? `Legacy · ${row.plan.legacy_source.id} revision ${row.plan.version}` : row.plan.mode)}</p>
        ${ottoDefinition([["Assigned aircraft", row.reg], ["Sector", `${row.sector+1} of ${row.plan.sectors.length} · ${sector.origin} → ${sector.destination}`],
          [atStop ? "Current stop" : "Arrival stop", stop], ["Minimum ground", aviation.block(sector.turn)],
          ...(last ? [["Actual arrival", stamp(last.arrived_at)],
            ["Turnaround", last.turnaround_minutes == null ? null : last.turnaround_minutes + " min"],
            ["Projected departure delay", sector.dep && row.next_at ? aviation.block(Math.max(0,
              Math.ceil((row.next_at-sector.dep)/60))) : null]] : []),
          ["Next departure", stamp(row.next_at || row.out_at)],
          ["Flight planning", row.planning_method], ["Weight", row.reconciliation?.weight_pct == null ? null : `${row.reconciliation.weight_pct}%`],
          ["Cube", row.reconciliation?.volume_pct == null ? null : `${row.reconciliation.volume_pct}%`],
          ...(totals ? [["Revenue", ottoMoney(totals.revenue)], ["Operating cost", ottoMoney(totals.cost)],
            ["Contribution", ottoMoney(totals.revenue-totals.cost)]] : [])])}
        <ol class="otto-sector-timeline" aria-label="Sector progression">${row.plan.sectors.map((leg, index) => {
          const operation = row.sector_flights?.find(item => item.sector === index);
          const label = operation?.status === "Completed" ? "Completed" : operation?.status === "Cancelled" ? "Cancelled" :
            index < row.sector ? "Completed" : index === row.sector ? (row.status === "ground" ? "Awaiting onward release" : phase(row)) :
              row.status === "interrupted" ? "Unavailable" : "Awaiting dispatch";
          const route = `${leg.origin} → ${leg.destination}`;
          return `<li data-phase="${esc(label)}">${operation ? `<button type="button" class="otto-flight-link"
            data-sector-flight="${esc(operation.id)}">${esc(route)}</button>` : `<b>${esc(route)}</b>`}
            <small>${esc(label)}${leg.stop === "technical" ? " · Technical stop" : ""}</small></li>`;
        }).join("")}</ol>
        ${row.reconciliation?.through_lbs ? `<p>Through freight · ${ottoPounds(row.reconciliation.through_lbs)}</p>` : ""}
        ${atStop && row.next_at ? `<p data-ground-release="${esc(row.next_at)}"></p>` : ""}
        ${row.flight_issue || row.issue ? `<p role="status" class="notice">${esc(row.flight_issue || row.issue)}</p>` : ""}
        ${recover ? `<form data-recover="${i}" class="staff-form"><label class="field">Recovery reason
          <input name="reason" required maxlength="240"></label>${row.caution ? "<p>Retry confirms the caution areas in the reported hold.</p>" : ""}
          ${row.status === "hold" && !row.flight_id ? `<label class="field">Planning for remaining sectors
            <select name="replan"><option value="">Continue existing plan policy</option><option value="auto">Automatic</option>
              <option value="estimated">PAC Estimated Planning</option><option value="preferred">Require preferred routes</option></select></label>` : ""}
          ${row.flight_issue || row.status === "hold" ? '<button class="btn ghost small" name="retry">Resume</button>' : ""}
          <button class="btn ghost small" name="cancel">Interrupt rotation</button><p role="status"></p></form>` : ""}
        </article>`;
    }).join("") || "<p>No Otto rotations have been released.</p>"}</div>`;
  root.querySelectorAll("[data-sector-flight]").forEach(button => {
    button.onclick = () => inspect(button.dataset.sectorFlight);
  });
  root.querySelectorAll("[data-recover]").forEach(form => {
    form.onsubmit = async event => {
      event.preventDefault();
      try {
        await post(path, {action:event.submitter.name, confirmed:true, reason:form.elements.reason.value,
          rotation:result.rotations[Number(form.dataset.recover)].instance,
          planning_method:event.submitter.name === "retry" ? form.elements.replan?.value || null : null});
        await refresh();
      } catch (error) { form.querySelector("[role=status]").textContent = error.message; }
    };
  });
  const form = root.querySelector("[data-rotation-release]");
  if (!form) return;
  const preview = form.querySelector("[data-rotation-review]"), feedback = form.querySelector("[role=status]");
  const alternatives = form.querySelector("[data-sector-options]");
  let formVersion = 0, routeVersion = 0, caution = null, dutyCaution = null, firstToken = null;
  const ofp = form.querySelector("[data-first-ofp]");
  const ofpState = ofp.querySelector("[data-ofp-state]");
  form.elements.ofp_raw.oninput = () => { ++formVersion; firstToken = null; preview.replaceChildren(); ofpState.textContent = ""; };
  const inputsFor = () => ({
    rotation:form.elements.rotation.value, registration:form.elements.registration.value,
    planning_method:form.elements.method.value, allow_estimated:form.elements.fallback.checked,
    preferred_routes:Object.fromEntries([...alternatives.querySelectorAll("[data-override]")]
      .filter(node => node.value).map(node => [node.dataset.override,node.value])),
    zone_ack:caution, duty_ack:dutyCaution, first_plan:form.elements.first_ofp.checked ? "simbrief" : null, first_plan_token:firstToken
  });
  ofp.querySelector("[data-import-ofp]").onclick = async () => {
    if (!form.reportValidity()) return;
    if (!form.elements.ofp_raw.value.trim()) {
      ofpState.textContent = "Paste the first-sector OFP before validating.";
      return;
    }
    const version = ++formVersion;
    firstToken = null;
    preview.replaceChildren();
    try {
      const result = await post(OTTO_API + "/plan", {...inputsFor(), action:"import", raw:form.elements.ofp_raw.value});
      if (version !== formVersion) return;
      firstToken = result.plan_token;
      ofpState.textContent = "Validated " + result.plan.identity;
    } catch (error) { if (version === formVersion) ofpState.textContent = error.message; }
  };
  form.onchange = async event => {
    ++formVersion;
    caution = null;
    dutyCaution = null;
    firstToken = null;
    ofp.hidden = !form.elements.first_ofp.checked;
    ofpState.textContent = "";
    preview.replaceChildren();
    if (event.target.name !== "rotation") return;
    const plan = result.opportunities.find(plan => plan.id === form.elements.rotation.value);
    const version = ++routeVersion;
    alternatives.replaceChildren();
    const overview = form.querySelector("[data-rotation-overview]");
    overview.replaceChildren();
    if (legacy) {
      form.elements.registration.innerHTML = `<option value="">${plan ? plan.tails.length ? "Choose an eligible aircraft" :
        "No eligible available aircraft at origin" : "Choose a rotation first"}</option>` +
        (plan?.tails || []).map(tail => `<option value="${esc(tail.reg)}">${esc(tail.reg)} · ${esc(tail.type)}</option>`).join("");
    }
    if (!plan) return;
    overview.innerHTML = `<h4>${esc(plan.name)}</h4><p>${esc(legacy ? "Legacy" : plan.mode)} ·
      ${esc(plan.aircraft.join(", "))} · ${aviation.block(plan.block)} estimated flight time · ${aviation.block(plan.ground)} ground</p>
      <ol class="otto-duty-chain">${plan.sectors.map(sector => `<li>${esc(sector.namespace + sector.number)} ·
      ${esc(sector.origin)} → ${esc(sector.destination)} · ${esc(sector.stop)} arrival</li>`).join("")}</ol>`;
    try {
      const pairs = await Promise.all(plan.sectors.map(sector => api(OTTO_API + "/routings?" +
        new URLSearchParams({origin:sector.origin,destination:sector.destination}))));
      if (!current() || version !== routeVersion) return;
      alternatives.innerHTML = `<div class="otto-config-grid">${plan.sectors.map((sector, i) => `<label class="field">
        ${esc(sector.origin)} → ${esc(sector.destination)} · ${esc(sector.stop)}
        <select data-override="${i}"><option value="">Use planning policy</option>
        ${pairs[i].routings.filter(route => route.status === "active").map(route =>
          `<option value="${esc(route.id)}">${esc(route.data.name)}</option>`).join("")}</select></label>`).join("")}</div>`;
    } catch (error) { feedback.textContent = error.message; }
  };
  form.onsubmit = async event => {
    event.preventDefault();
    const version = ++formVersion;
    const inputs = inputsFor();
    if (inputs.first_plan && !inputs.first_plan_token) {
      feedback.textContent = "Validate the first-sector SimBrief OFP before reviewing this release.";
      return;
    }
    try {
      const quote = await post(path, {...inputs, action:"review"});
      if (version !== formVersion) return;
      const load = quote.release.payload_reconciliation;
      const ground = quote.turnaround;
      const dutyMinutes = quote.duty?.reduce((sum, row, i) =>
        sum + row.block + (ground[i].next_departure == null ? 0 : (ground[i].next_departure - ground[i].arrival)/60), 0);
      preview.innerHTML = `${quote.duty ? `<h4>Review complete legacy duty</h4><p>${esc(quote.plan.name)} ·
        Programme revision ${quote.plan.version} · ${aviation.block(dutyMinutes)} estimated duty</p>` : ""}
        <h4>Rotation ground time</h4><div class="staff-table-scroll" role="region" aria-label="Rotation ground time" tabindex="0">
        <table class="staff-table"><thead><tr><th>Flight</th><th>Planned arrival</th><th>Scheduled ground</th>
          <th>Minimum turnaround</th><th>Earliest next departure</th><th>Projected delay</th>
          ${quote.duty ? "<th>Flight planning</th>" : ""}</tr></thead>
        <tbody>${ground.map((row, i) => {
          const sector = quote.plan.sectors[i], duty = quote.duty?.[i];
          return `<tr><th scope="row">${esc(row.flight)}<small>${esc(sector.origin)} → ${esc(sector.destination)}
            · ${esc(sector.stop)}</small></th><td>${stamp(row.arrival)}</td>
            <td>${row.ground == null ? "—" : row.ground + " min"}</td><td>${row.minimum} min</td>
            <td>${row.next_departure == null ? "—" : stamp(row.next_departure)}</td>
            <td>${row.delay_minutes == null ? "—" : row.delay_minutes + " min"}</td>
            ${duty ? `<td>${esc(duty.method)} · ${aviation.block(duty.block)}<small>${ottoPounds(duty.room_lbs)}</small></td>` : ""}</tr>`;
        }).join("")}</tbody></table></div><h4>Review first sector</h4>${ottoDefinition([
        ["Assigned", quote.release.registration], ["Flight planning", quote.release.planning_method],
        ["Eligible freight", ottoPounds(load.eligible_lbs)], ["Maximum payload", ottoPounds(load.achievable_lbs)],
        ["Reserved at dispatch", ottoPounds(load.reserved_lbs)], ["Unused payload", ottoPounds(load.unused_lbs)],
        ["Capacity constraint", load.constraint], ["Operating cost estimate", ottoMoney(quote.release.cost)]
      ])}${ottoFrozenLoad(quote.release.loadsheet)}<button class="btn" type="button" data-authorize>Authorize whole rotation</button>`;
      wireOttoFrozenLoads(preview, [quote.release.loadsheet]);
      feedback.textContent = "";
      const key = browserUUID(), button = preview.querySelector("[data-authorize]");
      button.onclick = async () => {
        button.disabled = true;
        try {
          const release = await post(path, {...inputs, action:"dispatch", confirmed:true, review:quote.review, request_key:key});
          if (release.queue_id) await finishDispatch(release);
          else await refresh();
        }
        catch (error) { feedback.textContent = error.message; button.disabled = false; }
      };
    } catch (error) {
      if (version !== formVersion) return;
      feedback.textContent = error.message;
      if (error.data?.zone_ack || error.data?.duty_ack) {
        preview.innerHTML = `<p>${esc(error.data.assessment?.zones?.map(zone => zone.name).join(", ") || "")}</p>
          <button class="btn ghost" type="button">Acknowledge caution and review</button>`;
        preview.querySelector("button").onclick = () => {
          if (error.data.duty_ack) dutyCaution = error.data.duty_ack;
          else caution = error.data.zone_ack;
          form.requestSubmit();
        };
      }
    }
  };
}
