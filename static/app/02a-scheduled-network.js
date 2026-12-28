/* Dated discovery shares booking references with the existing planner. */
function scheduledNumber(m) { return m.soc?.number || m.soc_basic?.number || m.id; }
function departureStatus(window) {
  if (!window) return "";
  return {early:"Available early", available:"Available to fly now", overdue:"Overdue · still available",
    too_early:"Available from " + aviation.stamp(window.earliest), expired:"Departure expired",
    in_progress:"Flight in progress", pending_review:"PIREP awaiting Staff review"}[window.state] || "";
}

function bookedDepartureDetails(sector, window) {
  if (!sector || !window) return "";
  return `<div class="notice" aria-label="Scheduled departure eligibility"><b>${esc(departureStatus(window))}</b>
    <div>Scheduled departure ${esc(aviation.stamp(sector.dep))}</div>
    <div>Earliest flight start ${window.earliest == null ? "Unrestricted" : esc(aviation.stamp(window.earliest))}</div>
    <div>Booking expires if unstarted ${esc(aviation.stamp(window.expires))}</div></div>`;
}
function scheduledTimes(m, compact = false) {
  if (m.rotation_only) return '<span class="soc-card-times">Available through Rotations</span>';
  if (m.soc_basic && !m.soc) return '<span class="soc-card-times">Basic · Flexible departure</span>';
  if (!m.soc) return "";
  const s = m.soc, operatingDate = aviation.day(s.dep);
  const departureLocal = aviation.storedLocal(s.dep_local)?.day || operatingDate;
  const cell = (label, value, extra = "") => `<span><small>${label}</small><b>${esc(value)}</b>${extra ? `<small>${esc(extra)}</small>` : ""}</span>`;
  return `<span class="soc-public-times${compact ? " soc-card-times" : ""}"><span class="soc-operating-date">${esc(aviation.date(operatingDate,true))}
    ${s.leg_count > 1 ? ` · Sector ${s.leg} of ${s.leg_count}` : ""}${s.customer ? ` · ${esc(s.customer)}` : ""}</span>
    <span class="soc-times-grid">
      ${cell("Departure", aviation.utc(s.dep), aviation.local(s.dep_local, operatingDate))}
      ${cell("Block time", hm(m.target_block_min))}
      ${cell("Arrival", aviation.utc(s.arr, operatingDate), aviation.local(s.arr_local, departureLocal))}
    </span></span>`;
}

const schedulePresets = [["today","Today"],["tomorrow","Tomorrow"],["next3","Next 3 days"],["next7","Next 7 days"],["custom","Custom"]];
const flightSorts = [["default","Suggested"],["earliest","Earliest departure"],["latest","Latest departure"],["number","Flight number"],
  ["origin","Departure airport"],["destination","Arrival airport"],["short","Shortest first"],["long","Longest first"],
  ["points","Most points"],["pay","Best pay for me"]];
const datedBoards = {};
const flightPageSizes = [6,9,12,18,24,48];
const flightPageSizeKey = "pac.flightPageSize";
function flightPageSize() {
  if (!S.flightPageSize) {
    let saved;
    try { saved = Number(localStorage.getItem(flightPageSizeKey)); } catch (_) { /* Session default. */ }
    S.flightPageSize = flightPageSizes.includes(saved) ? saved : 12;
  }
  return S.flightPageSize;
}
function setFlightPageSize(value) {
  if (!flightPageSizes.includes(value)) return;
  S.flightPageSize = value;
  try { localStorage.setItem(flightPageSizeKey, String(value)); } catch (_) { /* Session preference still applies. */ }
  S.boardPage = 1;
  renderMissions();
}
window.addEventListener("storage", event => {
  if (event.key !== flightPageSizeKey) return;
  S.flightPageSize = null;
  S.boardPage = 1;
  if (!$("#view-missions").hidden) renderMissions();
});
let datedClockDay = "";
function datedBoard(board) {
  return datedBoards[board] ||= {preset:"today", query:{}, rows:[], cursors:[], page:1};
}
function resetDatedFilters(board = null) {
  for (const key of board ? [board] : Object.keys(datedBoards)) {
    datedBoards[key]?.controller?.abort();
    delete datedBoards[key];
  }
  if (!board || board === "network") $("#datedNetworkControls")?.remove();
}
function flightBoardSort() {
  if (S.board === "all" || S.board === "network") {
    return (S.flightBoardSorts || {})[S.board] || (S.board === "network" && S.scheduledMode === "soc" ? "earliest" : "default");
  }
  return S.sortBy || "default";
}
function setFlightBoardSort(sort) {
  if (S.board === "all" || S.board === "network") {
    (S.flightBoardSorts ||= {})[S.board] = sort;
  } else {
    S.sortBy = sort;
  }
  S.boardPage = 1;
  renderMissions();
}
function accountDiscoveryRanks() {
  if (!S.accountFocus || flightBoardSort() !== "default") return {};
  const ranks = {};
  for (const shipment of S.accountFocus.shipments) {
    for (const code of shipment.carry_to || []) {
      const rank = code === shipment.destination ? 0 : (shipment.truck_from || []).includes(code) ? 1 : 2;
      ranks[code] = Math.min(ranks[code] ?? 3, rank);
    }
  }
  return ranks;
}
function datedSearchParams(board, state) {
  const params = new URLSearchParams(board === "all" ? {operational:"1"} : state.query);
  if (board === "network") params.set("scheduling_model", state.query.scheduling_model ?? "");
  if (board === "network" && state.preset !== "custom") params.set("range", state.preset);
  const by = flightBoardSort();
  params.set("sort", by === "default" ? "suggested" : by);
  params.set("limit", flightPageSize());
  const ranks = accountDiscoveryRanks();
  if (Object.keys(ranks).length) params.set("account_ranks", JSON.stringify(ranks));
  const args = {aircraft:S.acFilter, division:S.divFilter, sim:S.simFilter, q:S.boardSearch?.trim().slice(0,100),
    station:S.parkedOrigin || (S.fromHere ? S.me?.location?.icao : ""),
    length:S.boardShortHeavy || (S.boardCargo && S.boardCargo !== "Scheduled") ? "none" : S.lenFilter,
    qualified:S.boardQualifiedOnly ? "1" : "", available:S.boardAvailableOnly ? "1" : "", ready:S.boardReadyOnly ? "1" : ""};
  const campaign = S.boardCampaignId && boardActiveCampaigns().find(c => String(c.id) === String(S.boardCampaignId));
  const shipments = S.shipmentDestinations || [];
  const restrictedDestinations = campaign?.destinations || [];
  const destinations = restrictedDestinations.length ? restrictedDestinations.filter(code => !shipments.length || shipments.includes(code)) : shipments;
  if (destinations.length) args.destinations = destinations.join(",");
  if (shipments.length || campaign) args.cargo_required = "1";
  if ((restrictedDestinations.length && !destinations.length)
      || (campaign?.rules?.operations?.length && !campaign.rules.operations.some(op => op === 'Scheduled' || op === 'ACMI'))) args.length = "none";
  const origins = campaign?.rules?.origins || [];
  if (origins.length === 1 && !args.station) args.station = origins[0];
  if (args.station && origins.length && !origins.includes(args.station)) args.length = "none";
  for (const [key,value] of Object.entries(args)) if (value) params.set(key,value);
  return params;
}
function ensureDatedBoard(board) {
  const state = datedBoard(board);
  if (!S.me) return state;
  const day = aviation.day(Date.now()/1000);
  const params = datedSearchParams(board,state);
  const key = JSON.stringify([S.me.id, day, S.me.location?.icao, S.booking?.requested_at, params.toString()]);
  if (state.key !== key) {
    state.controller?.abort();
    Object.assign(state,{key, params, rows:[], cursors:[], page:1, next:null, after:"", error:"", loaded:false,total:null});
    loadDatedBoard(board);
  }
  datedClockDay = day;
  return state;
}
async function loadDatedBoard(board, after = "", append = false, cursors = []) {
  const state = datedBoard(board);
  state.controller?.abort();
  const controller = state.controller = new AbortController();
  state.loading = true;
  state.error = "";
  datedRequestStatus(board);
  try {
    const params = new URLSearchParams(state.params);
    if (after) params.set("after",after);
    const data = await api("/api/scheduled-network?" + params, {signal:controller.signal});
    if (controller.signal.aborted) return;
    S.scheduledMode = data.mode;
    const rows = data.flights || [];
    state.rows = append ? [...new Map([...state.rows,...rows].map(row => [row.id,row])).values()] : rows;
    Object.assign(state, {next:data.next, after, cursors, day:data.day, horizon:data.horizon_end, start:data.start,
      end:data.end, total:data.total, bookingHours:data.booking_hours, graceHours:data.grace_hours,
      nextChange:data.next_change, loaded:true});
    if (board === "network") S.boardPage = 1;
  } catch (e) {
    if (!controller.signal.aborted) state.error = e.message;
  } finally {
    if (!controller.signal.aborted) {
      state.loading = false;
      if (S.board === board && !$("#view-missions").hidden) renderMissions();
    }
  }
}
function datedRequestStatus(board) {
  const state = datedBoard(board);
  const status = $("#datedNetworkStatus");
  if (status && S.board === board) status.textContent = state.loading ? "Loading scheduled departures…" : state.error;
}
function datedNetworkControls(state) {
  if (!$("#datedNetworkControls")) $("#missionBrowseTools").insertAdjacentHTML("afterend", `<section id="datedNetworkControls" aria-label="Schedule Network filters">
    <fieldset class="soc-date-presets"><legend>Departure dates · UTC</legend>
      ${schedulePresets.map(([id,label]) => `<label><input type="radio" name="soc-range" value="${id}"><span>${label}</span></label>`).join("")}
    </fieldset>
    <output id="datedRange"></output>
    <form id="datedNetworkSearch" class="row">
      <div id="datedCustom" class="row" hidden>
        <label class="field">Start date (UTC) <input type="date" name="start"></label>
        <label class="field">End date (UTC) <input type="date" name="end"></label>
      </div>
      <label class="field">Scheduling model <select name="scheduling_model"><option value="">All</option>
        <option value="basic">Basic</option><option value="advanced">Advanced</option></select></label>
      <label class="field">From <input name="origin" maxlength="4" placeholder="ICAO"></label>
      <label class="field">To <input name="destination" maxlength="4" placeholder="ICAO"></label>
      <label class="field">Flight number <input name="number" maxlength="12"></label>
      <button class="btn small">Find flights</button>
      <button type="button" id="datedReset" class="btn ghost small">Reset</button>
      <button type="button" class="btn ghost small" id="pilotRotations">Rotations</button>
      <span id="datedNetworkStatus" role="status"></span>
    </form></section>`);
  const controls = $("#datedNetworkControls");
  controls.hidden = false;
  $("#pilotRotations").onclick = showPilotRotations;
  const form = $("#datedNetworkSearch");
  const custom = $("#datedCustom"), start = form.elements.start, end = form.elements.end;
  const day = state.day || aviation.day(Date.now()/1000);
  for (const input of [start,end]) {
    input.min = aviation.shift(day,-1);
    input.max = state.horizon || aviation.shift(day,29);
    input.required = state.preset === "custom";
    input.disabled = state.preset !== "custom";
    input.oninput = () => end.setCustomValidity("");
  }
  custom.hidden = state.preset !== "custom";
  const selected = state.loaded && state.start && state.end ? [state.start,state.end] : [];
  $("#datedRange").textContent = selected.length ? aviation.date(selected[0]) +
    (selected[0] === selected[1] ? "" : " – " + aviation.date(selected[1])) + " UTC" : "";
  for (const radio of controls.querySelectorAll('input[name="soc-range"]')) {
    radio.checked = state.preset === radio.value;
    radio.onchange = () => {
      state.preset = radio.value;
      state.error = "";
      if (state.preset === "custom") {
        start.value = state.query.start || day;
        end.value = state.query.end || day;
        state.query.start = start.value;
        state.query.end = end.value;
      } else {
        delete state.query.start;
        delete state.query.end;
      }
      renderMissions();
    };
  }
  form.elements.scheduling_model.value = state.query.scheduling_model ?? "";
  form.onsubmit = e => {
    e.preventDefault();
    if (state.preset === "custom" && end.value < start.value) {
      end.setCustomValidity("End date must be on or after the start date.");
      end.reportValidity();
      return;
    }
    state.query = Object.fromEntries(new FormData(form));
    if (state.error) state.key = null;
    renderMissions();
  };
  $("#datedReset").onclick = () => resetMissionFilters();
  datedRequestStatus("network");
}
function reloadDatedFilters() {
  // Parameter comparison on render cancels stale requests and resets the matching board's pagination.
  if (S.scheduledMode === "soc" && (S.board === "all" || S.board === "network")) ensureDatedBoard(S.board);
}
setInterval(() => {
  if (S.scheduledMode !== "soc" || (S.board !== "all" && S.board !== "network") || $("#view-missions").hidden) return;
  const now = Date.now()/1000, state = datedBoard(S.board);
  const changed = !state.loading && ((state.nextChange && state.nextChange <= now) || state.rows.some(m =>
    m.departure_window?.expires <= now || m.departure_window?.state === "too_early" && m.departure_window.earliest <= now));
  if (changed) state.key = null;
  if (changed || datedClockDay !== aviation.day(now)) renderMissions();
},30000);

function flightOrder(m, by) {
  if (m.discovery_order) return m.discovery_order;
  const score = (m.origin?.icao === S.me?.location?.icao ? 4 : 0) +
    (boardMatchTypes(m).some(a=>boardQualified(m,a)&&boardAvailable(m,a)) ? 2 : 0);
  const block = (Number(m.target_block_min) || 0)*60;
  const compensation = block * (m.contract ? 1.5 : 1) +
    (Number(m.contract ? m.contract_bonus : m.ferry_bonus) || 0)*3600/(S.me?.pay_rate || 100);
  const dep = Number.isFinite(m.soc?.dep) ? m.soc.dep : Infinity;
  const keys = {default:-score, earliest:dep, latest:Number.isFinite(dep) ? -dep : Infinity,
    number:scheduledNumber(m)?.toUpperCase().replace(/[0-9]+/g,n=>n.padStart(12,"0")) || "",
    origin:m.origin?.icao || "", destination:m.destination?.icao || "", short:block,long:-block,
    points:-(Number(m.reward) || 0),pay:-compensation};
  return [by === "default" && S.accountFocus ? accountRoute(m).rank : 0, keys[by], dep,
    by === "default" && !Number.isFinite(dep) ? "" : m.id || ""];
}
function compareFlightOrders(a,b) {
  for (let part=0; part<a.length; part++) {
    if (a[part] !== b[part]) return a[part] < b[part] ? -1 : 1;
  }
  return 0;
}
function orderedFlights(list, by) {
  return list.map(flight => ({flight, key:flightOrder(flight,by)}))
    .sort((a,b)=>compareFlightOrders(a.key,b.key)).map(item=>item.flight);
}

async function showPilotRotations() {
  try {
    const {rotations} = await api("/api/scheduled-network/rotations");
    let dlg = $("#pilotRotationDialog");
    if (!dlg) {
      dlg = document.createElement("dialog");
      dlg.id = "pilotRotationDialog";
      dlg.className = "detail-dlg";
      document.body.append(dlg);
    }
    dlg.innerHTML = `<button class="close" aria-label="Close">×</button><h2>Operational rotations</h2>
      <div class="stack">${rotations.length ? rotations.map((row, i) => `<section class="notice">
      <b>${esc(row.name)}</b> · ${esc(row.routing.join(" → "))}<br>
      ${esc(row.service_day)} · ${esc({mixed:"Mixed timed", advanced:"Advanced timed", basic:"Basic on demand"}[row.mode])}
      ${row.reason ? `<p>${esc(row.reason)}</p>` : ""}${row.flight ? `<p>Next sector ${esc(row.flight.origin.icao)} →
      ${esc(row.flight.destination.icao)} · ${row.flight.soc_rotation.stop === "technical" ? "Technical arrival" : "Commercial arrival"}</p>
      <button class="btn small" data-sector="${i}">Plan sector</button>
      ${!row.instance_status ? `<button class="btn small ghost" data-whole="${i}">Reserve complete rotation</button>` : ""}` : ""}
      ${row.can_release ? `<button class="btn small ghost" data-release="${i}">Release rotation</button>` : ""}
      </section>`).join("") : "<p>No operational rotations are available.</p>"}</div>`;
    dlg.querySelector(".close").onclick = () => dlg.close();
    for (const button of dlg.querySelectorAll("[data-sector], [data-whole]")) {
      button.onclick = async () => {
        const flight = rotations[Number(button.dataset.sector ?? button.dataset.whole)].flight;
        S.reserveRotationFor = button.hasAttribute("data-whole") ? flight.id : null;
        dlg.close();
        await selectMission(flight.id);
      };
    }
    for (const button of dlg.querySelectorAll("[data-release]")) {
      button.onclick = async () => {
        try {
          await api("/api/scheduled-network/rotations/release", {method:"POST", body:{id:rotations[Number(button.dataset.release)].id}});
          await showPilotRotations();
        } catch (error) { toast(error.message); }
      };
    }
    if (!dlg.open) dlg.showModal();
  } catch (error) { toast(error.message); }
}

async function getDatedOffer(id) {
  if (id.startsWith("ROT:")) return api("/api/scheduled-network/rotations/sector/" + encodeURIComponent(id.slice(4)));
  if (id.startsWith("BSC-")) return api("/api/scheduled-network/basic/" + encodeURIComponent(id));
  return api("/api/scheduled-network/sector/" + encodeURIComponent(id.slice(4)));
}
async function openDatedPlanner(id) {
  if (detailDialog.open) detailDialog.close();
  S.selected = null;
  show("missions");
  selectMissionBoard("network");
  await selectMission(id);
}
async function offerDatedContinuation(report, target) {
  try {
    const {flight} = await api("/api/scheduled-network/continuation/" + encodeURIComponent(report));
    if (!flight || !target.isConnected) return;
    target.innerHTML = `<div class="notice"><b>Continue on ${esc(scheduledNumber(flight))} ·
      ${esc(flight.origin.icao)} → ${esc(flight.destination.icao)}</b><br>${scheduledTimes(flight)}
      <div class="row"><button class="btn small" data-continue>Review next sector</button>
      <button class="btn ghost small" data-decline>Decline</button></div></div>`;
    target.querySelector("[data-continue]").onclick = () => openDatedPlanner(flight.id);
    target.querySelector("[data-decline]").onclick = () => target.replaceChildren();
  } catch (_) { /* Normal discovery remains available. */ }
}

async function renderScheduledMode(root) {
  if (!root) return;
  const names = {legacy:"Legacy routes", soc:"SOC service catalogue"};
  const endpoint = "/api/staff/scheduled-mode";
  function render(data) {
    if (!root.isConnected) return;
    const target = data.mode === "soc" ? "legacy" : "soc";
    root.innerHTML = `<h2>Scheduled flight booking</h2><p><b>${names[data.mode]}</b>
      ${data.changed_at ? " · " + esc(aviation.stamp(data.changed_at)) : ""}
      · coverage through ${esc(data.coverage ? aviation.date(data.coverage) : "pending")}</p>
      ${data.drafts ? `<p class="muted">${fmt(data.drafts)} unpublished drafts. Review any intended departures before activation.</p>` : ""}
      <p>${fmt(data.basic_services)} active Basic services · ${fmt(data.advanced_services)} published Advanced services ·
        ${fmt(data.legacy_uncovered)} legacy routes without SOC coverage · ${fmt(data.active_bookings)} held bookings ·
        ${fmt(data.active_otto)} Otto commitments · ${fmt(data.approved_acmi)} approved ACMI plans</p>
      ${data.can_change ? `<label>Catalogue change reason <input data-soc-mode-reason maxlength="300"
        value="${target === "soc" ? "Validated SOC catalogue coverage" : "Restore legacy catalogue for new bookings and releases"}"></label>` : ""}
      ${data.blockers.map(text => `<p class="notice">${esc(text)}</p>`).join("")}
      ${data.can_change ? `<button data-soc-mode type="button" class="btn ghost" ${target==="soc" && (data.blockers.length || data.legacy_uncovered) ? "disabled" : ""}>${target==="soc" ? "Activate SOC booking" : "Restore legacy booking"}</button>` : ""}
      <h2>Scheduling models</h2>
      <form data-model-policy><fieldset ${data.can_change ? "" : "disabled"}>
        <label>Default scheduling model <select name="default_scheduling_model">
          <option value="basic" ${data.default_scheduling_model === "basic" ? "selected" : ""}>Basic</option>
          <option value="advanced" ${data.default_scheduling_model === "advanced" ? "selected" : ""}>Advanced</option>
        </select></label>
        <label><input type="checkbox" name="allow_new_advanced" ${data.allow_new_advanced ? "checked" : ""}> Allow new Advanced services</label>
        ${data.can_change ? '<button class="btn">Save scheduling models</button>' : ""}
      </fieldset></form>
      <h2>Scheduled Operations Policy</h2>
      <p>Advance booking opens a reservation and flight planning. The departure allowances govern when tracking can start. All departure times use UTC.</p>
      <form data-soc-policy>
        <fieldset class="soc-departure-policy" ${data.can_change ? "" : "disabled"}>
          <label class="field">Advance booking window (hours) <input type="number" name="advance_hours" min="1" max="${data.policy_limits.advance}" required value="${data.policy.advance_hours}"></label>
          ${data.environment_advance == null ? "" : `<p class="muted">Environment fallback ${data.environment_advance} hours. An administrator-saved booking window takes precedence.</p>`}
          <label class="field">Early departure allowance (hours) <input type="number" name="early_hours" min="0" max="${data.policy_limits.departure}" required value="${data.policy.early_hours ?? data.policy_defaults.early_hours}"></label>
          <label><input type="checkbox" name="unrestricted" ${data.policy.early_hours == null ? "checked" : ""}> Unrestricted early departure</label>
          <label class="field">Late departure allowance (hours) <input type="number" name="late_hours" min="0" max="${data.policy_limits.departure}" required value="${data.policy.late_hours}"></label>
          <label><input type="checkbox" name="expire_at_next" ${data.policy.expire_at_next ? "checked" : ""}> Expire at the next departure of the same service and sector</label>
          ${data.can_change ? `<div class="row"><button class="btn">Save scheduling policy</button>
            <button type="button" class="btn ghost" data-soc-policy-reset>Restore defaults</button></div>` : ""}
        </fieldset>
        <p data-soc-policy-status role="status"></p>
      </form>`;
    const form = root.querySelector("[data-soc-policy]");
    const fields = form.elements;
    const unrestricted = () => { fields.early_hours.disabled = fields.unrestricted.checked; };
    fields.unrestricted.onchange = unrestricted;
    unrestricted();
    const headers = {"Content-Type":"application/json","X-Schedule-Mode-Confirmation":data.confirmation};
    if (!data.can_change) return;
    const savePolicy = async body => {
      const status = root.querySelector("[data-soc-policy-status]");
      const fieldset = form.querySelector("fieldset");
      fieldset.disabled = true;
      try {
        const updated = await api(endpoint,{method:"POST",headers,body});
        if (!Object.hasOwn(body,"default_scheduling_model")) resetDatedFilters();
        render(updated);
        root.querySelector("[data-soc-policy-status]").textContent = "Scheduling policy saved.";
      } catch (e) {
        if (root.isConnected) { status.textContent = e.message; fieldset.disabled = false; }
      }
    };
    form.onsubmit = event => {
      event.preventDefault();
      const policy = {advance_hours:fields.advance_hours.valueAsNumber,
        early_hours:fields.unrestricted.checked ? null : fields.early_hours.valueAsNumber,
        late_hours:fields.late_hours.valueAsNumber, expire_at_next:fields.expire_at_next.checked};
      // Changing a different setting should leave an environment fallback in control.
      if (!Object.hasOwn(data.policy_overrides,"advance_hours") && policy.advance_hours === data.policy.advance_hours) delete policy.advance_hours;
      savePolicy({policy});
    };
    form.querySelector("[data-soc-policy-reset]").onclick = () => savePolicy({restore_policy_defaults:true});
    root.querySelector("[data-model-policy]").onsubmit = async event => {
      event.preventDefault();
      const fields = event.currentTarget.elements;
      await savePolicy({default_scheduling_model:fields.default_scheduling_model.value,
                        allow_new_advanced:fields.allow_new_advanced.checked});
      await refreshCore();
    };
    const button = root.querySelector("[data-soc-mode]");
    button.onclick = async () => {
      const reason = root.querySelector("[data-soc-mode-reason]").value.trim();
      if (!reason) { toast("Enter the reason for changing the active catalogue."); return; }
      const text = target === "soc"
        ? "Activate SOC booking? New scheduled bookings and Otto releases will use the SOC catalogue."
        : "Restore legacy booking? New scheduled bookings and Otto releases will use legacy routes.";
      if (!confirm(text + " Current bookings can finish.")) return;
      button.disabled = true;
      try {
        const updated = await api(endpoint, {method:"POST", headers,
          body:{mode:target, expected:data.mode, expected_at:data.changed_at, confirmed:true, reason}});
        await refreshCore();
        render(updated);
        toast("Scheduled flight booking mode saved.");
      } catch (e) {
        toast(e.message);
        if (root.isConnected) button.disabled = false;
      }
    };
  }
  try { render(await api(endpoint)); }
  catch (e) { if (root.isConnected) root.textContent = e.message; }
}
