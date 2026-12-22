/* Published dated sectors open in the same planner as other flights. */
function scheduledNumber(m) { return m.soc?.number || m.id; }
function scheduledTimes(m) {
  if (!m.soc) return "";
  const s = m.soc;
  const utc = epoch => new Date(epoch * 1000).toISOString().slice(0, 16).replace("T", " ") + " UTC";
  return `<span class="soc-public-times">Departs ${esc(utc(s.dep))}${s.dep_local ? " · " + esc(s.dep_local) + " local" : ""}
    <br>Arrives ${esc(utc(s.arr))}${s.arr_local ? " · " + esc(s.arr_local) + " local" : ""}
    <br>Block ${String(Math.floor(m.target_block_min / 60)).padStart(2,"0")}:${String(m.target_block_min % 60).padStart(2,"0")}${s.leg_count > 1 ? ` · Sector ${s.leg} of ${s.leg_count}` : ""}${s.customer ? ` · ${esc(s.customer)}` : ""}</span>`;
}
function datedNetworkControls() {
  const state = S.datedNetwork ||= {query: {}, rows: [], pages: [], after: ""};
  if (!$("#datedNetworkControls")) {
    $("#missionBrowseTools").insertAdjacentHTML("afterend", '<div id="datedNetworkControls"></div>');
  }
  const host = $("#datedNetworkControls");
  host.hidden = false;
  if (!$("#datedNetworkSearch")) host.insertAdjacentHTML("beforeend", `<form id="datedNetworkSearch" class="row">
    <label class="field">Departure date (UTC) <input type="date" name="date" value="${esc(state.query.date || "")}"></label>
    <label class="field">From <input name="origin" maxlength="4" placeholder="ICAO" value="${esc(state.query.origin || "")}"></label>
    <label class="field">To <input name="destination" maxlength="4" placeholder="ICAO" value="${esc(state.query.destination || "")}"></label>
    <label class="field">Flight number <input name="number" maxlength="12" value="${esc(state.query.number || "")}"></label>
    <button class="btn small">Find flights</button>
    <button type="button" id="datedPrevious" class="btn ghost small" ${state.pages.length ? "" : "disabled"}>Previous results</button>
    <button type="button" id="datedNext" class="btn ghost small" ${state.next ? "" : "disabled"}>More results</button>
    <span role="status">${esc(state.error || (state.loading ? "Loading dated flights…" : ""))}</span>
    </form>`);
  $("#datedNetworkSearch").onsubmit = e => {
    e.preventDefault();
    state.query = Object.fromEntries(new FormData(e.currentTarget));
    state.pages = [];
    loadDatedNetwork("");
  };
  $("#datedNext").disabled = state.loading || !state.next;
  $("#datedPrevious").disabled = state.loading || !state.pages.length;
  $("#datedNext").hidden = !state.next;
  $("#datedPrevious").hidden = !state.pages.length;
  host.querySelector("[role=status]").textContent = state.error || (state.loading ? "Loading dated flights…" : "");
  $("#datedNext").onclick = () => { state.pages.push(state.after); loadDatedNetwork(state.next); };
  $("#datedPrevious").onclick = () => loadDatedNetwork(state.pages.pop() || "");
  if (!state.loaded && !state.loading && !state.error) loadDatedNetwork("");
}
async function loadDatedNetwork(after) {
  const state = S.datedNetwork;
  const controller = new AbortController();
  state.controller?.abort();
  state.controller = controller;
  state.loading = true;
  datedNetworkControls();
  state.after = after;
  state.error = "";
  try {
    const params = new URLSearchParams({...state.query, after, aircraft: S.acFilter || "", division: S.divFilter || ""});
    if (S.boardQualifiedOnly) params.set("qualified", "1");
    if (S.boardAvailableOnly) params.set("available", "1");
    if (S.boardReadyOnly) params.set("ready", "1");
    const data = await api("/api/scheduled-network?" + params, {signal:controller.signal});
    if (controller.signal.aborted) return;
    S.scheduledMode = data.mode;
    state.rows = data.flights;
    state.next = data.next;
    state.bookingHours = data.booking_hours;
    state.graceHours = data.grace_hours;
    state.loaded = true;
    S._boardPageKey = "";
  } catch (e) {
    if (!controller.signal.aborted) state.error = e.message;
  } finally {
    if (!controller.signal.aborted) {
      state.loading = false;
      if (S.board === "network" && !$("#view-missions").hidden) renderMissions();
    }
  }
}
async function getDatedOffer(id) {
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

function resetDatedFilters() {
  S.datedNetwork?.controller?.abort();
  delete S.datedNetwork;
  $("#datedNetworkControls")?.remove();
}

function reloadDatedFilters() {
  if (S.scheduledMode !== "soc" || !S.datedNetwork) return;
  if (S.board !== "network") { resetDatedFilters(); return; }
  S.datedNetwork.pages = [];
  loadDatedNetwork("");
}

async function renderScheduledMode() {
  const container = $("#zoneBox");
  if (!container) return;
  const root = document.createElement("section");
  container.previousElementSibling.previousElementSibling.before(root);
  const names = {legacy:"Legacy routes", soc:"Dated SOC timetable"};
  const endpoint = "/api/staff/scheduled-mode";
  function render(data) {
    if (!root.isConnected) return;
    const target = data.mode === "soc" ? "legacy" : "soc";
    root.innerHTML = `<h2>Scheduled flight booking</h2><p><b>${names[data.mode]}</b>
      ${data.changed_at ? " · " + esc(new Date(data.changed_at*1000).toISOString().replace("T"," ").slice(0,16)) + " UTC" : ""}
      · coverage through ${esc(data.coverage || "pending")}</p>
      ${data.drafts ? `<p class="muted">${fmt(data.drafts)} unpublished drafts. Review any intended departures before activation.</p>` : ""}
      ${data.blockers.map(text => `<p class="notice">${esc(text)}</p>`).join("")}
      ${data.can_change ? `<button type="button" class="btn ghost" ${target==="soc" && data.blockers.length ? "disabled" : ""}>${target==="soc" ? "Activate dated booking" : "Restore legacy booking"}</button>` : ""}`;
    const button = root.querySelector("button");
    if (!button) return;
    button.onclick = async () => {
      const text = target === "soc"
        ? "Activate dated booking? Legacy scheduled routes will stop accepting new bookings."
        : "Restore legacy booking? New scheduled bookings will use legacy routes.";
      if (!confirm(text + " Current bookings can finish.")) return;
      button.disabled = true;
      try {
        const updated = await api(endpoint, {method:"POST", headers:{"Content-Type":"application/json",
          "X-Schedule-Mode-Confirmation":data.confirmation},
          body:{mode:target, expected:data.mode, expected_at:data.changed_at, confirmed:true}});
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
