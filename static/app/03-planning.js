/* ---------------- Flight planning: three steps on tabs (Mission & aircraft, Load sheet, SimBrief & request) ---------------- */
try { S.extraFuel = Number(localStorage.getItem("pac-extra-fuel")) || 0; } catch (_) {}
const DTABS = [["book", "Mission & aircraft"], ["load", "Load sheet"], ["plan", "SimBrief & request"]];   // "book": 03b-booking.js
const PLANNING_DRAFT_AGE = 7 * 24 * 60 * 60 * 1000;
function planningDraftKey() { return S.me?.id ? `pac-planning-draft-v1-${S.me.id}` : null; }
function clearPlanningDraft() { const key = planningDraftKey(); if (key) try { localStorage.removeItem(key); } catch (_) {} }
function readPlanningDraft() {
  const key = planningDraftKey(); if (!key) return null;
  try {
    const draft = JSON.parse(localStorage.getItem(key) || "null");
    if (!draft || !draft.savedAt || Date.now() - draft.savedAt > PLANNING_DRAFT_AGE || draft.savedAt > Date.now() + 60000) { clearPlanningDraft(); return null; }
    return draft;
  } catch (_) { clearPlanningDraft(); return null; }
}
function savePlanningDraft() {
  const key = planningDraftKey(), m = S.selected;
  if (!key || !m || S.booking) return;
  const draft = { savedAt: Date.now(), missionId: m.id, origin: m.origin.icao, destination: m.destination.icao, payload: Number(m.payload_lbs || 0), category: m.category,
    socRevision: (m.soc || m.soc_basic)?.rev, board: S.board, aircraft: S.aircraft, airframe: S.airframe, transferIds: planningCargoIds(m), offloadUnits: S.offloadUnits?.[m.id] || [],
    tab: S.dTab || "book", briefReviewed: !!S.briefReviewed, demandPlan: m.demand_plan,
    seed: S.lsCache?.[lsKey(m)]?.seed ?? (S.planningSeedByMission?.[m.id]?.aircraft === S.aircraft ? S.planningSeedByMission[m.id].seed : null), seedAircraft: S.aircraft,
    charterSpec: m.charter ? { ...m.charter, customer_id: S.charterSpec?.customer_id || "", shipment_id: S.charterSpec?.shipment_id || "" } : null };
  try { localStorage.setItem(key, JSON.stringify(draft)); } catch (_) { /* private window or storage full */ }
}
async function openScheduledOffer(m, draft, offerId) {
  const token = draft?.missionId === m.id ? draft.demandPlan : undefined;
  const r = await api("/api/plan/scheduled-demand", {method: "POST", body: {
    mission_id: m.id, offer_id: token ? undefined : (offerId || m.scheduled_demand?.id), demand_plan: token,
  }});
  if (r.updated) toast("The scheduled cargo offer changed. Review the updated load before planning.", 8000);
  return {...r.mission, demand_plan: r.demand_plan};
}
function applyPlanningDraft(m, draft, restoreBoard = false) {
  if (!draft || draft.socRevision !== (m.soc || m.soc_basic)?.rev || draft.missionId !== m.id || draft.origin !== m.origin.icao || draft.destination !== m.destination.icao || draft.payload !== Number(m.payload_lbs || 0) || draft.category !== m.category || (m.demand_plan || draft.demandPlan) && m.demand_plan !== draft.demandPlan) return false;
  if (restoreBoard && draft.board !== "training" && document.querySelector(`[data-board="${CSS.escape(draft.board || "")}"]`)) S.board = draft.board;
  if (!m.charter && draft.aircraft && S.fleet[draft.aircraft] && fleetOrder(m).includes(draft.aircraft)) S.aircraft = draft.aircraft;
  S.airframe = null;
  const frame = (S.airframes || []).find(a => a.reg === draft.airframe && !a.commercially_committed && tailTypes(S.aircraft).includes(a.type) && !a.commercially_committed && a.status === "Available" && a.location === m.origin.icao);
  if (frame) S.airframe = frame.reg;
  else if (!draft.airframe) S.airframe = defaultAirframe(m, S.aircraft);
  if (Array.isArray(draft.transferIds)) S.cargoTransferIds[m.id] = draft.transferIds.filter(x => typeof x === "string").slice(0, 100);
  else if (m.unified_persistent_cargo) delete S.cargoTransferIds[m.id];
  else S.cargoTransferIds[m.id] = [];
  (S.offloadUnits ||= {})[m.id] = Array.isArray(draft.offloadUnits) ? draft.offloadUnits.filter(x => typeof x === "string").slice(0, 60) : [];
  if (draft.seedAircraft === S.aircraft && ((typeof draft.seed === "string" && draft.seed.length < 100) || Number.isSafeInteger(draft.seed)))
    (S.planningSeedByMission ||= {})[m.id] = { aircraft: S.aircraft, seed: draft.seed };
  S.dTab = DTABS.some(([key]) => key === draft.tab) ? draft.tab : "book";   // drafts saved on "brief"/"aircraft" open on the first step
  S.dTabFor = m.id;
  S.briefReviewed = !!draft.briefReviewed;
  return true;
}
async function restorePlanningDraft(clearMissing = false) {
  if (S.booking) { clearPlanningDraft(); S.planningDraftChecked = true; return; }
  const draft = readPlanningDraft();
  if (!draft) { S.planningDraftChecked = true; return; }
  let m = allFlights().find(x => x.id === draft.missionId);
  if (/^(SOC:|BSC-|ROT:)/.test(draft.missionId)) {
    try { m = await getDatedOffer(draft.missionId); }
    catch (_) { if (clearMissing) S.planningDraftChecked = true; return; }
  }
  if (!m && draft.charterSpec) {
    try {
      const quote = await api("/api/charter/quote", { method: "POST", body: draft.charterSpec });
      m = quote.mission;
      S.charterMission = m; S.charterWarnings = quote.warnings;
      S.charterSpec = { ...draft.charterSpec, _o: null, _d: null };
    } catch (_) { if (clearMissing) S.planningDraftChecked = true; return; }
  }
  if (S.selected) { S.planningDraftChecked = true; return; }
  if (!m) { if (clearMissing) S.planningDraftChecked = true; return; }
  if (isTrainingMission(m)) { S.board = "training"; S.planningDraftChecked = true; return; }
  if (draft.demandPlan) {
    const selection = S.missionSelection;
    try { m = await openScheduledOffer(m, draft); }
    catch (error) { toast(error.message, 8000); S.planningDraftChecked = true; return; }
    if (S.selected || selection !== S.missionSelection) { S.planningDraftChecked = true; return; }
  }
  S.aircraft = m.aircraft[0];
  if (!applyPlanningDraft(m, draft, true)) { clearPlanningDraft(); S.planningDraftChecked = true; return; }
  S.selected = m;
  S.plannerDraftRestored = true;
  S.planningDraftChecked = true;
}
function dossierAcReady(m) {
  if (m.training || m.contract || m.charter) return !!(S.aircraft || m.charter);
  const ac = S.aircraft;
  if (!ac || (m.soc && m.qualified_aircraft
    ? !boardQualified(m, ac) : lockedByRank(m, ac) || needsRating(m, ac))) return false;
  if (S.settings.enforce_airframes === false && !m.soc && !m.soc_basic) return true;
  const a = (S.airframes || []).find(x => x.reg === S.airframe);
  return !!(a && tailTypes(ac).includes(a.type) && !a.commercially_committed && a.status === "Available" && a.location === m.origin.icao);
}
function lsKey(m) {
  const chosen = S.cargoTransferIds?.[m.id];
  const transfers = m.unified_persistent_cargo && chosen === undefined ? "auto" : (chosen || []).slice().sort().join(",");
  const left = (S.offloadUnits?.[m.id] || []).slice().sort().join(",");
  const plan = !S.ofpErrors?.length && S.ofp ? [S.ofp.request_id, S.ofp.generated, S.ofp.block_fuel_lbs, S.ofp.payload_lbs].join(",") : "";
  return `${m.id}|${m.charter ? m.aircraft[0] : S.aircraft}|${m.scheduled_demand?.id || (m.unified_persistent_cargo ? "warehouse" : "")}|${S.airframe || ""}|${transfers}|${left}|${m.charter ? JSON.stringify(m.charter) : ""}|${plan}|${S.showDiscretionary?.[m.id] === true}`;
}
function planningCargoIds(m) {
  return S.cargoTransferIds?.[m.id] ?? (m.unified_persistent_cargo ? S.lsCache?.[lsKey(m)]?.cargo_transfer_ids : []);
}
function volumeFitKey(m, ac) { return `${m.id}|${ac}|${m.scheduled_demand?.id || (m.unified_persistent_cargo ? "warehouse" : "")}|${m.scheduled_demand ? S.airframe || "" : ""}`; }
function dossierTabState(m, t) {
  if (t === "book") return dossierAcReady(m) ? { label: "Ready", kind: "ready" } : { label: "Needs attention", kind: "attention" };
  if (t === "load") {
    if (m.training) return { label: "No cargo", kind: "ready" };
    const ls = S.lsCache?.[lsKey(m)];
    return !ls ? { label: "Check load", kind: "pending" } : !ls.ok ? { label: "Over limit", kind: "attention" }
      : ls.balance?.available && !ls.balance.within_envelope ? { label: "Balance issue", kind: "attention" }
      : { label: "Within limits", kind: "ready" };
  }
  if (t === "plan") return S.ofpErrors?.length ? { label: "Fix OFP", kind: "attention" } : S.ofp ? { label: "OFP ready", kind: "ready" } : { label: "No OFP yet", kind: "pending" };
  return { label: "", kind: "pending" };
}
function updateDossierTabStatus(m) {
  DTABS.forEach(([key], i) => {
    const b = $(`#dpt-${key}`); if (!b) return;
    const state = dossierTabState(m, key);
    b.classList.toggle("done", state.kind === "ready");
    b.classList.toggle("attention", state.kind === "attention");
    b.querySelector(".n").textContent = state.kind === "ready" ? "✓" : i + 1;
    b.querySelector(".dp-step-status").textContent = state.label;
  });
}
function dossierBlockers(m) {   // the readiness check, short: only shown when something needs arranging
  if (S.booking) return "";
  const ac = S.aircraft, dep = m.origin.icao, here = S.me?.location?.icao, out = [];
  if (m.rotation_only) out.push("Open Rotations on the Schedule Network to book this sector.");
  if (S.me?.enforce_location && here !== dep && !m.type_checkride && m.category !== "Checkride" && m.id !== S.checkrideId)
    out.push(`You're at <b>${esc(here || "an unknown station")}</b>; this flight leaves from <b>${esc(dep)}</b>. <button type="button" class="btn small" onclick="openJumpseat('${esc(dep)}')">Travel to ${esc(dep)}</button>`);
  const rating = needsRating(m, ac);
  if (rating) out.push(`You need the <b>${esc(rating)}</b> type rating for the ${esc(S.fleet[ac]?.name || ac)}. <button type="button" class="btn ghost small" onclick="show('career/qualifications')">Qualifications</button>`);
  if (lockedByRank(m, ac)) out.push(`The ${esc(S.fleet[ac]?.name || ac)} unlocks at ${esc(rankFor(ac))}. Pick another type on the Mission &amp; aircraft step.`);
  if (!out.length) return "";
  return `<div class="dp-blockers" role="status"><b>Arrange first</b><ul>${out.map(x => `<li>${x}</li>`).join("")}</ul></div>`;
}
function dossierHeader(m) {
  const dist = m.distance_nm || gcnm(m.origin, m.destination);
  const training = isTrainingMission(m);
  const chips = [
    ["Distance", `${fmt(dist)} nm`], m.soc ? null : ["Est. block", hm(m.target_block_min)],
    [training ? "Training ballast" : m.charter && m.payload_lbs ? "Requested cargo" : "Payload", m.unified_persistent_cargo ? "From warehouse" : m.payload_lbs || training || m.soc ? `${fmt(m.payload_lbs || 0)} lb` : "Ferry"],
    m.reward && !training ? ["Reward", `${fmt(m.reward)} pts`] : null,
    Number(m.deliver_by) > 0 ? ["Arrive by", aviation.stamp(m.deliver_by)] : null,
  ].filter(Boolean);
  const stn = (a, label) => `<div class="dp-stn"><small>${label}</small><b>${esc(a.icao)}</b><span>${esc(a.city || a.name || "")}</span><a href="#stations" class="st-link" data-station="${esc(a.icao)}">Station guide</a></div>`;
  return `<div class="dp-head">
    <div class="dp-top"><button type="button" class="dp-back" onclick="backToFlights()">← Back to flights</button>
      <span class="dp-kind">${esc(scheduledNumber(m))} · ${esc(m.category)} · ${esc(m.priority)} priority</span>
      <button type="button" class="dp-crew" onclick="planSelectedWithCrew()">Plan with crew →</button></div>
    <h2>${esc(m.title)}</h2>
    <div class="dp-route">${stn(m.origin, "From")}<span class="dp-arrow" aria-hidden="true"><i></i></span>${stn(m.destination, "To")}</div>
    ${scheduledTimes(m)}
    ${missionLoadEstimate(m, m.charter ? m.aircraft[0] : S.aircraft)}
    <div class="dp-chips">${chips.map(([k, v]) => `<div><span>${k}</span><b>${esc(v)}</b></div>`).join("")}<div id="payChip" class="dp-pay"><span>Your pay</span><b>…</b></div></div>
  </div>`;
}
function renderDossier() {
  const m = S.selected, d = $("#dossier");
  S.bkMap = removeMap(S.bkMap);
  $("#missionBrowse").hidden = !!m;
  d.hidden = !m;
  if (!m) { d.innerHTML = `<div class="d-body"><h2>Choose a mission</h2><p class="muted">Pick a waybill from the list to read the briefing, plan it in SimBrief and request it for your next flight.</p></div>`; return; }
  if (S.dTabFor !== m.id) { S.dTab = "book"; S.dTabFor = m.id; }
  savePlanningDraft();
  const held = !!S.booking, tab = DTABS.some(([k]) => k === S.dTab) ? S.dTab : "book", ix = DTABS.findIndex(t => t[0] === tab);
  const next = DTABS[ix + 1], prev = DTABS[ix - 1];
  const wetLease = m.scheduled_demand && S.airframes?.some(a => a.reg === S.airframe && a.ownership === "wet_lease");
  d.innerHTML = `${dossierHeader(m)}
  ${m.scheduled_demand ? `<p class="dp-draft-note">Scheduled cargo for <b>${esc(m.scheduled_demand.operating_date)} UTC</b> · ${fmt(m.payload_lbs)} lb offered. ${wetLease ? "Your wet-lease aircraft uses the contracted load shown on its load sheet." : "Your load sheet shows what fits on the selected aircraft."}</p>` : ""}
  ${S.plannerDraftRestored ? `<p class="dp-draft-note" role="status">Draft restored on this device. Recheck aircraft availability, cargo and your SimBrief OFP before requesting.</p>` : ""}
  <div class="dp-tabs" role="tablist" aria-label="Plan this flight">${DTABS.map(([k, label], i) => {
    const state = dossierTabState(m, k);
    return `<button type="button" role="tab" id="dpt-${k}" aria-controls="dpPane" aria-selected="${k === tab}" tabindex="${k === tab ? 0 : -1}" data-tab="${k}" class="${state.kind === "ready" ? "done" : state.kind === "attention" ? "attention" : ""}"><span class="n">${state.kind === "ready" ? "✓" : i + 1}</span><span class="dp-tab-copy"><span>${label}</span><small class="dp-step-status">${state.label}</small></span></button>`;
  }).join("")}</div>
  ${dossierBlockers(m)}
  <div class="dp-pane" id="dpPane" role="tabpanel" aria-labelledby="dpt-${tab}" tabindex="-1">${held && tab !== "book"
    ? `<div class="notice">You already hold ${esc(S.booking.flight_number)}. Fly it or cancel it from ACARS before requesting another flight.</div>`
    : tab === "book" ? paneBook(m) : tab === "load" ? paneLoad(m) : panePlan(m)}</div>
  <div class="dp-foot">${prev ? `<button type="button" class="btn ghost small" data-go="${prev[0]}">← ${prev[1]}</button>` : "<span></span>"}
    ${next && !(held && ix >= 0) ? `<button type="button" class="btn" data-go="${next[0]}">Next: ${next[1]} →</button>` : ""}</div>`;
  loadDossierEcon(m);
  if (tab === "book") { loadDossierWx(m); fillZoneBrief(m); if (currentView("missions")()) drawBookMap(m); }
  if (tab === "load" && !held) loadLoadsheet(m);
  if (tab === "plan" && !held) {
    loadPlanHelper(m);
    const key = lsKey(m), pane = $("#dpPane"), current = currentView("missions");
    const active = () => current() && pane.isConnected && lsKey(m) === key;
    ensureLoadsheet(m).then(() => { if (active()) { updateDossierTabStatus(m); planVsLoad(m); } }).catch(error => {
      const cargo = pane.querySelector("#sbCargo");
      if ((m.scheduled_demand || m.unified_persistent_cargo) && cargo && active()) cargo.textContent = error.message;
    });
  }
  const go = t => { if (tab === "book" && t !== "book") S.briefReviewed = true; S.dTab = t; renderDossier(); const top = $("#dossier").getBoundingClientRect().top; if (top < 0) $("#dossier").scrollIntoView({ behavior: "smooth", block: "start" }); $("#dpPane")?.focus({ preventScroll: true }); };
  d.querySelectorAll("[data-tab]").forEach(b => b.onclick = () => go(b.dataset.tab));
  d.querySelectorAll("[data-go]").forEach(b => b.onclick = () => go(b.dataset.go));
  d.querySelector(".dp-tabs").onkeydown = e => {
    const keys = { ArrowRight: 1, ArrowLeft: -1 }; if (!keys[e.key]) return;
    e.preventDefault(); const j = (ix + keys[e.key] + DTABS.length) % DTABS.length; go(DTABS[j][0]); $(`#dpt-${DTABS[j][0]}`)?.focus();
  };
  if (held) return;
  d.querySelectorAll("input[name=ac]").forEach(r => r.onchange = () => { S.aircraft = r.value; S.ofp = null; S.ofpErrors = []; S.airframe = defaultAirframe(m, r.value); S.cargoChange = null; renderDossier(); });
  d.querySelectorAll("input[name=af]").forEach(r => r.onchange = () => { S.airframe = r.value; S.cargoChange = null; renderDossier(); });
  d.querySelectorAll("[data-ferry]").forEach(b => b.onclick = () => ferryAirframe(b.dataset.ferry, m));
  d.querySelectorAll("[data-repo]").forEach(b => b.onclick = e => { e.preventDefault(); openReposition(b.dataset.repo, () => selectMission(m.id)); });
  if (tab !== "plan") return;
  $("#sbPlan").onclick = e => {
    if (e.currentTarget.getAttribute("aria-disabled") === "true") { e.preventDefault(); return; }
    S.planned = true; startDossierWatch();
    const current = currentView("missions"), pane = $("#dpPane");
    setTimeout(() => { if (current() && pane.isConnected) renderDossier(); }, 300);
  };
  if ($("#sbGen")) $("#sbGen").onclick = () => simbriefGenerate(m);
  wireCapBox(d);
  if ($("#sbExtra")) $("#sbExtra").oninput = e => {
    const v = Math.max(0, Math.min(Number(e.target.max) || 1e6, Math.round(Number(e.target.value) || 0)));
    S.extraFuel = v; try { localStorage.setItem("pac-extra-fuel", String(v)); } catch (_) {}
    refreshSimbriefLoad(m);
  };
  if ($("#sbGenCancel")) $("#sbGenCancel").onclick = e => { e.preventDefault(); simbriefGenStop(true); };
  if ($("#watchStop")) $("#watchStop").onclick = e => { e.preventDefault(); stopDossierWatch(); renderDossier(); };
  $("#sbFetch").onclick = () => importOfp();
  $("#ofpParse").onclick = () => importOfp($("#ofpRaw").value);
  $("#ofpFile").onchange = async e => { const f = e.target.files[0]; if (f) importOfp(await f.text()); };
  $("#request").onclick = () => requestMission(S.ofp);
  $("#requestNoOfp").onclick = () => { if (confirm("Fly without an OFP? Fuel and timing will be scored against the mission target only.")) requestMission(null); };
  if (S.ofp && !S.ofpErrors.length) wireVatsimFiling(d, m, m.charter ? m.aircraft[0] : S.aircraft, S.ofp);
}
function gravelNote(m) {
  if (!m.gravel_kit) return "";
  const names = (m.aircraft || []).map(a => S.fleet[a]?.name || a).join(" or ") || "Boeing 737-200C Advanced";
  return `<div class="notice" style="margin-bottom:10px;border-color:#b06a00;background:rgba(176,106,0,.08)">
    <b>❄ Gravel strip — gravel kit required.</b> This mission operates to or from an unpaved gravel runway. Only the <b>${esc(names)}</b> fitted with the gravel kit is cleared here, so it's the only type offered.</div>`;
}
function paneLoad(m) {
  if (m.training) return `<div class="notice">This company-funded flight carries training ballast. Use the checkride route and load when you plan in SimBrief.</div>`;
  return `<div id="lsPanel" class="ls-wrap"><span class="muted" style="font-size:13px">Building the preliminary load sheet…</span></div>`;
}
function panePlan(m) {
  const ofpOk = S.ofp && !S.ofpErrors.length;
  const step = !S.planned && !S.ofp ? 1 : !ofpOk ? 2 : 3;
  const noun = m.category === "Ferry" ? "ferry" : m.charter ? "charter" : m.category === "Scheduled" ? "flight" : "mission";
  const ls = (S.lsCache || {})[lsKey(m)];
  const ready = !(m.scheduled_demand || m.unified_persistent_cargo) || !!(ls?.ok || ls?.performance_problem);
  const sbLink = ready ? `href="${simbriefUrl(m, m.charter ? m.aircraft[0] : S.aircraft)}"` : 'aria-disabled="true"';
  return `<div class="dp-plan-grid">
    <div><h3 class="dp-h">Flight plan suggestions</h3><div id="planPanel"><span class="muted" style="font-size:13px">Working it out…</span></div></div>
    <ol class="steps">
      <li data-n="1" class="${step > 1 ? "done" : "current"}">
        <h3>Generate the plan in SimBrief</h3>
        <p class="muted" style="font-size:13px;margin:0 0 8px">Filled in for you: ${esc(S.fleet[m.charter ? m.aircraft[0] : S.aircraft]?.name || "")}${S.airframe && !m.contract ? ` (${esc(S.airframe)})` : ""}, route, callsign and <span id="sbCargo">${ls && !ls.ferry ? `<b>${fmt(ls.totals.loaded_payload_lbs ?? ls.totals.weight_lbs)} lb</b> of loaded payload from your load sheet` : "the cargo weight"}</span>.</p>
        <div class="sb-extra"><label for="sbExtra">Discretionary fuel <small>(lb, captain's call)</small></label>
          <input id="sbExtra" type="number" min="0" max="${Math.round((S.fleet[m.charter ? m.aircraft[0] : S.aircraft]?.mtow_lbs || 400000) * 0.2)}" step="500" inputmode="numeric" value="${S.extraFuel || ""}" placeholder="0">
          <small class="muted">On top of SimBrief's trip, contingency, alternate and reserve. Carrying extra is never penalized; PAC only pays for fuel you burn.</small></div>
        ${simPicker(m.charter ? m.aircraft[0] : S.aircraft)}
        ${S.settings.simbrief_api ? `
        <div class="row"><button type="button" class="btn" id="sbGen" ${S.sbGen || !ready ? "disabled" : ""}>${S.sbGen ? "Generating in SimBrief…" : S.ofp ? "Generate a new OFP" : "Generate OFP"}</button>
          <a class="btn ghost small" id="sbPlan" ${sbLink} target="_blank" rel="noopener">Or open SimBrief yourself</a></div>
        <p class="muted" style="font-size:13px;margin:6px 0 0">${S.sbGen ? "Finish in the SimBrief window. It closes by itself when the plan is ready, and the OFP comes straight in here. <a href=\"#\" id=\"sbGenCancel\">Cancel</a>" : "A small SimBrief window builds the plan with these details and closes by itself; the OFP is imported here automatically. Sign in to SimBrief in that window if it asks. Allow pop-ups for this site."}</p>`
        : `<a class="btn" id="sbPlan" ${sbLink} target="_blank" rel="noopener">Open SimBrief with this ${noun}</a>
        <p class="muted" style="font-size:13px;margin:6px 0 0">In SimBrief, click <b>Generate Flight</b>, then come back here. Filling in the form alone does not create a plan.</p>`}
        <p class="muted" style="font-size:13px;margin:4px 0 0">Flying online? Connect to VATSIM or IVAO as <b>${esc(atcCallsign(m))}</b>${m.operator ? "" : `, spoken “Pagani ${esc(scheduledNumber(m).replace(/\D/g, ""))}” (<code>CALLSIGN PAGANI</code> is already in the remarks)`}.</p>
      </li>
      <li data-n="2" class="${step > 2 ? "done" : step === 2 ? "current" : ""}">
        <h3>Import the OFP</h3>
        <div class="row"><button class="btn small" id="sbFetch">Fetch latest OFP</button><span class="muted" style="font-size:13px">${S.settings.simbrief_username || S.settings.simbrief_userid ? `SimBrief: ${esc(S.settings.simbrief_username || S.settings.simbrief_userid)}` : `Add your SimBrief login in Settings`}</span></div>
        ${S.dWatch && S.dWatch.sel === m.id ? `<p class="watch-note"><i></i>Watching SimBrief for your new plan. It's imported here automatically as soon as you generate it. <a href="#" id="watchStop">Stop</a></p>` : ""}
        <details style="margin-top:8px"><summary>Paste or upload an OFP instead</summary>
          <textarea id="ofpRaw" placeholder="Paste the SimBrief OFP as JSON or XML"></textarea>
          <div class="row" style="margin-top:6px"><input type="file" id="ofpFile" accept=".json,.xml"><button class="btn ghost small" id="ofpParse">Import pasted OFP</button></div>
        </details>
        ${ofpCard()}
        ${ofpOk ? vatsimFilingPanel(m, m.charter ? m.aircraft[0] : S.aircraft, S.ofp) : ""}
        <div id="planVsLoad"></div>
      </li>
      <li data-n="3" class="${step === 3 ? "current" : ""}">
        <h3>Request the ${noun}</h3>
        <p class="muted" style="font-size:13px;margin:0 0 8px">Reserves this flight. Your release keeps the units and positions from the load sheet, with fuel and weights from your OFP. Then review and sign it before tracking in PAC ACARS.</p>
        <div class="row"><button class="btn" id="request" ${ofpOk ? "" : "disabled"}>Request ${noun}</button>
        <button class="btn ghost small" id="requestNoOfp" title="Fly without an OFP">Request without OFP</button></div>
        ${!ofpOk ? `<p class="journey-reason" role="status">${S.ofp ? "Resolve the OFP issues listed above, then request the flight." : "Generate your flight in SimBrief, then use Fetch latest OFP to enable the main request button."} You can also use Request without OFP; booking checks still apply.</p>` : ""}
      </li>
    </ol></div>`;
}

/* The preliminary load sheet: built before SimBrief from the mission, the type and PAC's fuel estimate */
async function ensureLoadsheet(m) {
  if (m.training) return null;
  const key = lsKey(m);
  S.lsCache ||= {};
  if (S.lsCache[key]) return S.lsCache[key];
  // same mission and type with another tail: keep the same units (the seed), just a new tail on the sheet
  const prior = Object.entries(S.lsCache).find(([k]) => k.startsWith(`${m.id}|${m.charter ? m.aircraft[0] : S.aircraft}|${m.scheduled_demand?.id || (m.unified_persistent_cargo ? "warehouse" : "")}|`))?.[1];
  const savedSeed = S.planningSeedByMission?.[m.id];
  const ofp = S.ofpErrors?.length ? undefined : S.ofp ?? undefined;
  const ls = await api("/api/plan/loadsheet", { method: "POST", body: { mission_id: m.id, demand_plan: m.demand_plan, charter: m.charter, aircraft: m.charter ? m.aircraft[0] : S.aircraft, airframe: m.contract ? null : S.airframe, seed: prior?.seed ?? (savedSeed?.aircraft === S.aircraft ? savedSeed.seed : null), cargo_transfer_ids: S.cargoTransferIds?.[m.id], show_discretionary: S.showDiscretionary?.[m.id] === true, offload_units: S.offloadUnits?.[m.id] || [], ofp_block_fuel_lbs: ofp?.block_fuel_lbs, ofp } });
  return (S.lsCache[key] = ls);
}
async function loadLoadsheet(m) {
  const el = $("#lsPanel"); if (!el) return;
  const key = lsKey(m), current = currentView("missions");
  const active = () => current() && el.isConnected && lsKey(m) === key;
  try {
    const ls = await ensureLoadsheet(m);
    if (!active()) return;
    if (S.cargoPending?.missionId === m.id) {
      S.cargoChange = cargoChangeMessage(S.cargoPending, ls);
      S.cargoPending = null;
    }
    el.innerHTML = loadsheetHTML(ls, m);
    updateDossierTabStatus(m);
    savePlanningDraft();
    el.querySelectorAll("[data-pos]").forEach(c => c.onclick = () => lsFocus(el, c.dataset.pos));
    wireTransferCargo(el, ls, m);
    wireLeaveUnits(el, ls, m);
    wireCargoFolder(el, ls);
    wireLsTabs(el, ls);
  } catch (e) {
    if (!active()) return;
    S.cargoPending = null;
    const pre = S.accountPreselected;
    if (pre?.missionId === m.id && String(S.cargoTransferIds?.[m.id] || []) === String(pre.ids)) {
      // the account freight Find their freight ticked doesn't fit this aircraft or plan: leave it off and say so
      S.accountPreselected = null;
      S.cargoTransferIds[m.id] = [];
      toast(`${S.accountFocus?.shipper || "The account"}'s freight was taken off the load sheet: ${e.message}`, 9000);
      return loadLoadsheet(m);
    }
    updateDossierTabStatus(m);
    el.innerHTML = `<div class="notice">${esc(e.message)}${(S.cargoTransferIds?.[m.id] || []).length ? ' <button type="button" class="linkish" data-clear-transfers>Clear selected transfer cargo</button>' : ""}</div>`;
    el.querySelector("[data-clear-transfers]")?.addEventListener("click", () => {
      S.cargoTransferIds[m.id] = [];
      savePlanningDraft();
      loadLoadsheet(m);
    });
  }
}
function cargoChangeMessage(before, ls) {
  const transfer = Number(ls.cargo_transfer_weight_lbs || 0), payload = Number(ls.totals.loaded_payload_lbs ?? ls.totals.weight_lbs ?? 0);
  const tare = Number(ls.totals.uld_tare_lbs || 0), tareDelta = tare - (before.tare || 0);
  const change = (label, delta) => `${label} ${delta > 0 ? "increased" : delta < 0 ? "decreased" : "stayed the same"}${delta ? ` by ${fmt(Math.abs(delta))} lb` : ""}`;
  const payloadDelta = payload - before.payload;
  const freightDelta = transfer - before.transfer;
  return `${change("Transfer cargo", freightDelta)}. ${change("Other cargo", payloadDelta - freightDelta - tareDelta)}. ${tareDelta ? change("ULD tare", tareDelta) + ". " : ""}${change("Total payload", payloadDelta)} at ${fmt(payload)} lb.${payloadDelta ? " The weight and limit bars have been recalculated." : " The total weight stayed the same."}${payloadDelta && S.ofp ? " Generate your OFP again so SimBrief plans the new payload." : ""}`;
}
function lsFocus(root, pos) {
  root.querySelectorAll(".on").forEach(x => x.classList.remove("on"));
  root.querySelectorAll(`[data-pos="${CSS.escape(pos)}"]`).forEach(x => x.classList.add("on"));
  const row = root.querySelector(`tr[data-pos="${CSS.escape(pos)}"]`);
  if (row) { const box = row.closest(".ls-table-wrap"); if (box) box.scrollTop = row.offsetTop - box.clientHeight / 2; }
}
const LS_CLASS = p => p.dg ? "dg" : p.shc.some(c => ["PER", "PIL", "COL", "PES", "PEF", "CRT", "EAT"].includes(c)) ? "cool" : p.shc.includes("VAL") ? "val" : p.shc.some(c => ["AOG", "HEA", "BIG"].includes(c)) ? "heavy" : p.shc.some(c => ["AVI", "LHO", "HEG"].includes(c)) ? "avi" : "gen";
const preciseCube = new Intl.NumberFormat("en-US", {maximumFractionDigits: 2});
function uldAllocationDetails(position, link = esc, shipments = []) {
  if (!position.allocations) return "";
  return `<details><summary>${position.allocations.length} AWB${position.allocations.length === 1 ? "" : "s"}</summary>
    <ul>${position.allocations.map(a => {
      const final = shipments.find(shipment => shipment?.awb === a.awb)?.destination;
      return `<li>${link(a.awb)} · ${fmt(a.pieces)} pcs · ${fmt(a.weight_lbs)} lb · ${preciseCube.format(a.volume_m3)} m³${final ? ` · ${esc(final.icao || final)}` : ""}</li>`;
    }).join("")}</ul></details>`;
}
function uldPositionCapacity(unit, occupiedVolume) {
  const lbs = value => value == null ? "Unavailable" : preciseCube.format(value) + " lb";
  const cube = value => value == null ? "Unavailable" : preciseCube.format(value) + " m³";
  const margin = (used, limit) => used != null && limit != null ? Math.max(0, limit - used) : null;
  const utilization = (used, limit) => used != null && limit > 0 ? preciseCube.format(100 * used / limit) + "%" : "Unavailable";
  const gross = unit.loaded_weight_lbs ?? unit.weight_lbs;
  const weightLimit = unit.gross_limit_lbs, volumeLimit = unit.volume_limit_m3;
  const volume = unit.volume_m3 ?? occupiedVolume;
  return ottoDefinition([
    ["Net cargo weight", lbs(unit.weight_lbs)], ["ULD tare", lbs(unit.tare_lbs)], ["Gross loaded weight", lbs(gross)],
    ["Gross weight limit", lbs(weightLimit)], ["Remaining weight capacity", lbs(margin(gross, weightLimit))],
    ["Weight utilization", utilization(gross, weightLimit)], ["Occupied cargo volume", cube(volume)],
    ["Usable volume limit", cube(volumeLimit)], ["Estimated remaining volume", cube(margin(volume, volumeLimit))],
    ["Volume utilization", utilization(volume, volumeLimit)]
  ]) + (weightLimit != null || volumeLimit != null
    ? '<p class="muted">These margins are estimates for this position. Special handling, dimensions, compatibility, balance and aircraft limits may prevent additional loading.</p>' : "");
}
function uldConsolidationDetails(unit, consolidation, committed = false) {
  const openingReason = {
    separate: "This freight required a separate position.",
    insufficient_compatible_space: "The compatible occupied positions could not take all remaining pieces.",
    no_compatible_uld: "No compatible occupied position was available for this cargo."
  }[unit.opening_reason];
  return ottoDefinition([
    ["Consolidation", committed ? "Restricted · committed release" : consolidation?.eligible ?
      "Permitted for compatible cargo" : consolidation ? "Restricted" : "No assessment saved"],
    ...(consolidation?.restriction ? [["Restriction", consolidation.restriction]] : []),
    ...(consolidation?.limit ? [["Capacity limit", consolidation.limit]] : []),
    ...(consolidation && !committed ? [["Usable weight for consolidation", preciseCube.format(consolidation.usable_lbs) + " lb"],
      ["Usable volume for consolidation", preciseCube.format(consolidation.usable_m3) + " m³"]] : []),
    ...(openingReason ? [["Why this position opened", openingReason]] : [])
  ]);
}
function cargoLoadingBrief(brief) {
  if (!brief) return "";
  return `<details class="ls-guide"><summary>Compartment loading${brief.remarks.length ? " and dispatcher remarks" : ""}</summary>
    <div class="ls-table-wrap"><table class="ls-table"><thead><tr><th>Compartment</th><th>Positions</th><th>Loaded / modeled limit</th><th>Freight volume</th></tr></thead>
    <tbody>${brief.compartments.map(hold => `<tr><th scope="row">${esc(hold.label)}</th>
      <td>${fmt(hold.occupied)} / ${fmt(hold.positions)}</td><td>${fmt(hold.weight)} / ${fmt(hold.gross_lbs)} lb</td>
      <td>${preciseCube.format(hold.cargo_volume)} / ${preciseCube.format(hold.volume_m3)} m³</td></tr>`).join("")}</tbody></table></div>
    ${brief.remarks.length ? `<h5>Dispatcher remarks</h5><ul>${brief.remarks.map(note =>
      `<li><strong>${esc(note.positions.join(", "))}</strong> · ${esc(note.message)}</li>`).join("")}</ul>` : ""}</details>`;
}
function deckRow(list, byPos, cap, label, positionLimits = {}, inspectEmpty = false) {
  return `<div class="ls-deck-row"><span class="ls-deck-label">${label}</span><div class="ls-cells">${list.map(pos => {
    const p = byPos[pos], limit = p?.gross_limit_lbs ?? (Number(positionLimits[pos]) || cap);
    const weight = p?.loaded_weight_lbs ?? p?.weight_lbs;
    const fill = p ? Math.max(.08, Math.min(1, weight / limit)) : 0;
    return p ? `<button type="button" class="ls-cell ${LS_CLASS(p)}" data-pos="${esc(pos)}" title="${esc(`${pos} · ${p.unit} · ${p.contents} · ${fmt(weight)} lb / ${fmt(limit)} lb modeled position limit${p.dg ? " · DG " + p.dg : ""}`)}" aria-label="${esc(`${pos}, ${p.contents}, ${fmt(weight)} pounds of ${fmt(limit)} pound modeled position limit`)}"><i style="height:${Math.round(fill * 100)}%"></i><span>${esc(pos.replace(" BULK", ""))}</span></button>`
      : inspectEmpty ? `<button type="button" class="ls-cell empty" data-pos="${esc(pos)}" aria-label="${esc(pos)} available"><span>${esc(pos.replace(" BULK", ""))}</span></button>`
      : `<span class="ls-cell empty" title="${esc(pos)} · empty"><span>${esc(pos.replace(" BULK", ""))}</span></span>`;
  }).join("")}</div></div>`;
}
/* Load sheet step, in three tabs so the page stays short: load and limits, the manifest, the cargo folder */
function lsTabsHTML(ls, units) {
  if (ls.ferry || !units) return "";
  const n = (ls.shipments || []).filter(x => x.awb_doc).length, tab = S.lsTab || "load";
  const t = [["load", "Load & limits"], ["manifest", `Cargo manifest · ${units} unit${units === 1 ? "" : "s"}`], ...(n ? [["folder", `Cargo folder · ${n} air waybill${n === 1 ? "" : "s"}`]] : [])];
  return `<div class="ls-tabs" role="tablist">${t.map(([k, l]) => `<button type="button" role="tab" data-lstab="${k}" aria-selected="${k === tab}">${l}</button>`).join("")}</div>`;
}
function wireLsTabs(el, ls) {
  el.querySelectorAll("[data-lstab]").forEach(b => b.onclick = () => {
    S.lsTab = b.dataset.lstab;
    el.querySelectorAll("[data-lstab]").forEach(x => x.setAttribute("aria-selected", x === b));
    el.querySelectorAll("[data-lspane]").forEach(p => p.hidden = p.dataset.lspane !== S.lsTab);
  });
  const cells = [...el.querySelectorAll(".ls-cell[data-pos]")];
  const aircraft = ls.mission_id + "|" + ls.aircraft;
  if (el.dataset.positionAircraft !== aircraft) delete el.dataset.selectedPos;
  el.dataset.positionAircraft = aircraft;
  function inspect(pos) {
    const box = el.querySelector("#lsUnit");
    if (!box) return;
    el.dataset.selectedPos = pos;
    cells.forEach(cell => cell.setAttribute("aria-pressed", String(cell.dataset.pos === pos)));
    const unit = (ls.positions || []).find(p => p.pos === pos);
    box.innerHTML = unit ? `<h5>${esc(pos)} · ${esc(unit.unit)} · ${esc(unit.contents)}</h5>
      ${ottoDefinition([["ULD type", unit.uld || "Unavailable"], ["Commercial unloading point", ls.commercial_unload || "Unavailable"]])}
      ${uldPositionCapacity(unit)}
      ${uldConsolidationDetails(unit, ls.consolidation?.positions[unit.pos])}
      ${unit.allocations ? uldAllocationDetails(unit, trackAwb, ls.shipments) : `<p>AWB ${trackAwb(unit.awb)}</p>`}`
      : `<p>Position ${esc(pos)} is empty.</p>`;
  }
  cells.forEach(cell => {
    cell.setAttribute("aria-pressed", "false");
    cell.addEventListener("click", () => inspect(cell.dataset.pos));
  });
  if (el.dataset.selectedPos) inspect(el.dataset.selectedPos);
}
function fuelOrderHTML(order) {
  if (!order) return "";
  const lbs = n => n == null ? "Unknown" : fmt(n) + " lb";
  const cost = n => n == null ? "Unknown" : "$" + Number(n).toFixed(2);
  const rate = n => n == null ? "Unknown" : "$" + Number(n).toFixed(4) + "/lb";
  return `<section class="ls-fuel-order">
    <h3>Fuel Order · ${esc(order.registration || "Aircraft unassigned")}</h3>
    <div class="ofp-grid num">
      <div><span>Existing FOB</span>${lbs(order.existing_fob_lbs)}</div>
      <div><span>Planned block fuel</span>${lbs(order.planned_block_lbs)}</div>
      <div><span>${order.estimated_uplift_lbs != null ? "Estimated uplift (full block)" : "Required uplift"}</span>
        ${lbs(order.required_uplift_lbs ?? order.estimated_uplift_lbs)}</div>
      <div><span>Departure price</span>${rate(order.departure_usd_per_lb)} · ${cost(order.departure_usd_per_gal)}/US gal</div>
      <div><span>Estimated uplift value</span>${cost(order.uplift_value_usd)}</div>
      <div><span>Estimated retained value</span>${cost(order.retained_value_usd)}</div>
      <div><span>Estimated blended cost</span>${rate(order.blended_usd_per_lb)}</div>
      ${order.surplus_lbs ? `<div><span>Fuel above plan</span>${lbs(order.surplus_lbs)}</div>` : ""}
    </div>
    <small class="muted">${order.inventory_note ? esc(order.inventory_note) + ". " : ""}Planning estimate. Load the total planned block fuel in your simulator.</small>
  </section>`;
}

function cargoPositionOccupancy(deck, positions, canConsolidate) {
  if (!deck) return {main:null, lower:null, note:null};
  const occupied = new Set(positions.map(unit => unit.pos));
  const count = slots => ({used:slots.filter(pos => occupied.has(pos)).length, total:slots.length});
  const main = count(deck.main), lower = count(deck.lower);
  const full = main.total + lower.total > 0 && main.used === main.total && lower.used === lower.total;
  const canShare = canConsolidate && positions.some(unit => unit.allocations?.length && !unit.protected_equipment && !unit.consolidation_restriction &&
    (unit.gross_limit_lbs == null || unit.loaded_weight_lbs < unit.gross_limit_lbs) &&
    (unit.volume_limit_m3 == null || unit.volume_m3 < unit.volume_limit_m3));
  const note = full ? (canShare ? "All positions occupied — compatible space may remain." : "All positions occupied.") : null;
  return {main, lower, note};
}

function loadsheetHTML(ls, m) {
  const L = ls.loadsheet, f = ls.fuel, byPos = Object.fromEntries((ls.positions || []).map(p => [p.pos, p]));
  const gauge = c => { const pct = Math.min(100, Math.round(c.value / Math.max(1, c.limit) * 100));
    return `<div class="ls-gauge ${c.ok ? (pct > 97 ? "tight" : "") : "over"}"><div class="ls-g-top"><span>${esc(c.name)}</span><b>${fmt(c.value)}</b><small>${esc(c.code)} ${fmt(c.limit)}</small></div><div class="ls-bar"><i style="width:${pct}%"></i></div><small class="ls-margin">${c.ok ? `${fmt(c.margin)} lb margin` : `${fmt(-c.margin)} lb OVER the limit`}</small></div>`; };
  const leftLbs = (ls.offloaded || []).reduce((t, x) => t + Number(x.weight_lbs || 0), 0), plannedLbs = (ls.totals.loaded_payload_lbs ?? ls.totals.weight_lbs) + leftLbs;   // before the pilot left units behind
  const partial = !ls.ferry && ls.payload_requested > plannedLbs + 50;
  const units = (ls.positions || []).length, tail = ls.tail && ls.tail !== "—" ? ls.tail : "";
  const transferIds = new Set(ls.cargo_transfer_ids || []);
  const transferOptions = (ls.transfer_options || []).filter(item => !item.routing?.discretionary);
  const advisoryOptions = (ls.transfer_options || []).filter(item => item.routing?.discretionary);
  const advisoryPage = Math.min(S.discretionaryPage?.[m.id] || 1, Math.max(1, Math.ceil(advisoryOptions.length / 20)));
  const transferWeight = Number(ls.cargo_transfer_weight_lbs || 0);
  const totalPayload = Number(ls.totals.loaded_payload_lbs ?? ls.totals.weight_lbs ?? 0);
  const uldTare = Number(ls.totals.uld_tare_lbs || 0), ownCargo = Math.max(0, totalPayload - transferWeight - uldTare);
  const balanceIssue = ls.balance?.available && !ls.balance.within_envelope;
  const takeoffCheck = ls.checks.find(c => c.code === "MTOW" && !c.ok);
  const payloadAtLimit = ls.cargo_room_lbs != null && totalPayload >= ls.cargo_room_lbs;
  const positionNote = cargoPositionOccupancy(ls.deck, ls.positions || [], ls.ok && !payloadAtLimit && !ls.retained_buildup).note;
  return `
  <div class="ls-title"><div><span class="kicker">Preliminary load sheet</span><h3>${esc(ls.aircraft_name)}${tail ? ` · <span class="mono">${esc(tail)}</span>` : ""} · ${esc(ls.origin.icao)} → ${esc(ls.destination.icao)}</h3>
    <p class="muted">${ls.ferry ? "Ferry flight: the hold is empty." : `${units} unit${units === 1 ? "" : "s"} · ${fmt(ls.totals.pieces)} pieces · ${fmt(ls.totals.weight_lbs)} lb cargo${ls.totals.uld_tare_lbs ? ` + ${fmt(ls.totals.uld_tare_lbs)} lb ULD tare` : ""} · ${(ls.shipments || []).length} shipment${(ls.shipments || []).length === 1 ? "" : "s"}`}</p></div>
    <span class="ls-status ${ls.ok && !balanceIssue ? "ok" : "bad"}">${!ls.ok ? "Over a modeled limit" : balanceIssue ? "Balance needs review" : "Within modeled limits"}</span></div>
  ${ls.usable_cube ? `<div class="notice"><b>Usable cargo volume</b> · ${ls.usable_cube.occupied_m3.toFixed(1)} / ${ls.usable_cube.capacity_m3.toFixed(1)} m³.${ls.usable_cube.ok ? "" : " Leave units or transfers behind before planning."}</div>` : ""}
  ${cargoLoadingBrief(ls.loading_brief)}
  ${ls.range_advisory ? `<div class="notice">${esc(ls.range_advisory)}</div>` : ""}
  ${ls.performance_method === "simbrief" ? `<div class="notice">Fuel and available payload use the validated SimBrief plan for this sector.</div>` : ""}
  ${fuelOrderHTML(ls.ofp_fuel_order || ls.fuel_order)}
  <details class="ls-guide"><summary><span class="ls-guide-icon" aria-hidden="true">?</span><span><b>Why do these numbers look like this?</b><small>A quick guide to the cargo, fuel and weight checks on this flight</small></span></summary>
    <div class="ls-guide-grid">
      <section><h4>1 · Cargo makes the payload</h4><p>${fmt(ownCargo)} lb other cargo + ${fmt(transferWeight)} lb selected transfer cargo${uldTare ? ` + ${fmt(uldTare)} lb ULD equipment` : ""} = <b>${fmt(totalPayload)} lb payload</b>. Checked transfer freight rides on top of the flight's own cargo; the own cargo is trimmed only when the aircraft can't lift both.</p></section>
      <section><h4>2 · Build up the aircraft weight</h4><p>${fmt(L.dow)} lb dry operating weight + ${fmt(L.payload)} lb payload = <b>${fmt(L.zfw)} lb zero fuel weight</b>. Add ${fmt(L.tof)} lb takeoff fuel for <b>${fmt(L.tow)} lb at takeoff</b>.</p></section>
      <section><h4>3 · Fuel changes during the flight</h4><p>The ${fmt(f.block)} lb block fuel includes ${fmt(f.taxi)} lb for taxi. After taxi, ${fmt(L.tof)} lb remains for takeoff. Burning an estimated ${fmt(L.trip)} lb on the trip leaves an estimated <b>${fmt(L.law)} lb landing weight</b>.</p></section>
      <section><h4>4 · Read the green bars</h4><p>Each bar compares a planned weight with one aircraft limit. The margin is the gap to that limit. The smallest structural margin is <b>${fmt(L.underload)} lb</b>; that is not permission to add that much cargo. Check the separate MAX PL payload bar too.</p></section>
    </div>
    <p class="ls-guide-foot">These are PAC planning estimates. The dispatch release uses the fuel and weights from your SimBrief OFP when you request the flight.</p>
  </details>
  ${!ls.ferry ? `<div class="ls-payload-summary" aria-label="Payload breakdown">
    ${ownCargo || !uldTare ? `<div><span>Other cargo</span><b>${fmt(ownCargo)} lb</b><small>Assigned to this flight</small></div>` : ""}
    ${uldTare ? `<div><span>ULD equipment</span><b>${fmt(uldTare)} lb</b><small>Included in aircraft payload</small></div>` : ""}
    <div><span>Transfer cargo</span><b>${fmt(transferWeight)} lb</b><small>${transferIds.size} selected from this station</small></div>
    <div class="ls-payload-total"><span>Total payload</span><b>${fmt(totalPayload)} lb</b><small>Used in the weight and limit checks below</small></div>
  </div>` : ""}
  ${S.cargoChange ? `<p class="ls-change" role="status"><b>What changed?</b> ${esc(S.cargoChange)}</p>` : ""}
  ${cargoExclusionDetails(ls.cargo_manifest_exclusions)}
  ${ls.discretionary_enabled ? `<label><input type="checkbox" data-show-discretionary
    ${S.showDiscretionary?.[m.id] ? "checked" : ""}> Show freight without confirmed onward routing</label>` : ""}
  ${ls.discretionary_review ? `<p><label><input type="checkbox" data-discretionary-ack
    ${S.discretionaryReview === ls.discretionary_review ? "checked" : ""}> ${esc(ls.discretionary_acknowledgement)}</label></p>` : ""}
  ${advisoryOptions.length ? `<details class="ops-details" open><summary>${fmt(advisoryOptions.length)} discretionary freight options</summary>
    <div>${advisoryOptions.slice((advisoryPage-1)*20, advisoryPage*20).map(x => `<p><label>
      <input type="checkbox" data-transfer-id="${esc(x.id)}" ${transferIds.has(x.id) ? "checked" : ""}>
      <b>${esc(x.awb)}</b> · ${esc(x.commodity)} · ${fmt(x.pieces)} pcs · ${fmt(x.gross_weight_lbs)} lb · final ${esc(x.destination)}<br>
      ${x.routing?.discretionary ? `<small><b>${x.routing.classification === "discretionary_detour" ? "Commercial detour" : "Discretionary transfer"}</b> · ${esc(x.routing.reason)}
        · ${esc(x.current_station)} → ${esc(x.routing.commercial_unload)} · ${x.volume_m3 == null ? "Volume unavailable" : esc(x.volume_m3) + " m³"}
        · Deadline ${x.customer_deadline ? esc(new Date(x.customer_deadline * 1000).toLocaleString()) : "unknown"}
        ${x.routing.onward.map(route => `· ${esc(route.kind)} ${esc(route.destination || route.stations?.join(" → ") || "")}`).join("")}</small>` : ""}
    </label></p>`).join("")}</div>
    <div class="row"><button type="button" class="btn ghost small" data-discretionary-page="-1" ${advisoryPage === 1 ? "disabled" : ""}>Previous</button>
    <span>Page ${advisoryPage}</span><button type="button" class="btn ghost small" data-discretionary-page="1"
    ${advisoryPage*20 >= advisoryOptions.length ? "disabled" : ""}>Next</button></div></details>` : ""}
  ${transferOptions.length ? `<section class="ls-transfer"><h4>${ls.unified_persistent_cargo ? "Allocate warehouse cargo" : "Choose transfer cargo"} at ${esc(ls.origin.icao)}</h4><p class="muted">Select freight already at this station and routed through ${esc(ls.destination.icao)}. It keeps its original AWB and is delivered only when it reaches its final destination.</p>
    ${ls.unified_persistent_cargo ? `<button type="button" class="btn ghost small" data-auto-cargo>Allocate automatically</button>
      <p class="ls-transfer-breakdown">${fmt(transferWeight)} lb selected · ${fmt(ls.cargo_room_lbs || 0)} lb planned aircraft payload limit.</p>`
    : `<p class="ls-transfer-breakdown"><b>Included in this load:</b> ${fmt(transferWeight)} lb selected transfer freight + ${fmt(Math.max(0, totalPayload - transferWeight))} lb other cargo = <b>${fmt(totalPayload)} lb total payload</b>. Checked freight goes on top of the flight's own cargo, up to ${fmt(ls.cargo_room_lbs || 0)} lb in all (the most this aircraft lifts on this leg with the fuel planned); past that the own cargo is trimmed. ${S.ofp ? "<b>You already have an OFP: generate it again so SimBrief plans the extra weight.</b>" : ""}</p>`}
    <div class="ls-transfer-list">${transferOptions.map(x => `<label><input type="checkbox" data-transfer-id="${esc(x.id)}" ${transferIds.has(x.id) ? "checked" : ""}><span><b>${esc(x.awb)}</b> · ${esc(x.commodity || "Cargo")} · ${fmt(x.gross_weight_lbs)} lb · ${fmt(x.pieces)} pcs · final ${esc(x.destination)}${x.recovery_for ? ` <span class="tag grey">Split load from ${esc(x.recovery_for)} · ${x.recovery_prepaid_lbs ? "prepaid" : "original shipment terms"}</span>` : ""}${x.claimed_by_me ? ` <span class="tag lane-pref">Held for you</span>` : ""}${x.road_feeder ? roadFeederBadge(x.road_feeder) : x.truck_nm ? ` <span class="tag grey" title="PAC flies it to your destination; the last leg goes by road">last ${fmt(x.truck_nm)} nm by truck</span>` : ""}</span><small>${esc(x.shipper || "—")} → ${esc(x.consignee || "—")}</small>
      ${(x.notes || []).map(n => `<small class="ls-note"><b>Handover note from ${esc(n.pilot)} at ${esc(n.station || "")}:</b> ${esc(n.text)}</small>`).join("")}</label>`).join("")}</div></section>` : ""}
  ${ls.weight_cap ? `<div class="notice">Loaded to its limit: the ${esc(ls.aircraft_name)} weighs about ${fmt(ls.weight_cap.dow_lbs)} lb empty (from ${ls.weight_cap.mine ? `your last ${fmt(ls.weight_cap.flights)} SimBrief plans on this type` : `${fmt(ls.weight_cap.flights)} PAC SimBrief plans`})${ls.weight_cap.riders_lbs ? ` plus ${fmt(ls.weight_cap.riders_lbs)} lb of people flying with the cargo` : ""}, so ${fmt(ls.weight_cap.lbs)} lb of cargo reaches its ${fmt(ls.weight_cap.mzfw_lbs)} lb max zero fuel weight. You'll take ${fmt(plannedLbs)} lb of the ${fmt(ls.weight_cap.from_lbs)} lb consignment; the rest waits at the station for another flight.</div>`
    : partial && !ls.performance_problem ? `<div class="notice">With the planned fuel and available cargo space, this load sheet carries ${fmt(plannedLbs)} lb of the ${fmt(ls.payload_requested)} lb consignment.</div>` : ""}
  ${ls.performance_problem ? `<div class="notice err" role="status">${esc(ls.performance_problem)}</div>` : ls.checks.some(c => !c.ok) ? `<div class="notice err">${takeoffCheck ? `At the estimated fuel, take-off weight is ${fmt(-takeoffCheck.margin)} lb over the limit.` : "This load and fuel go over a structural limit."} Review the fuel plan, choose another aircraft, or mark units to leave on the <button type="button" class="linkish" data-lstab-go="manifest">Cargo manifest</button> tab.</div>` : ""}
  ${(ls.offloaded || []).length ? `<div class="notice">Leaving ${ls.offloaded.length} unit${ls.offloaded.length === 1 ? "" : "s"} (${fmt(ls.offloaded.reduce((t, x) => t + x.weight_lbs, 0))} lb) at ${esc(ls.origin?.icao || "the station")} for another flight. <button type="button" class="linkish" data-lstab-go="manifest">Change</button></div>` : ""}
  ${lsTabsHTML(ls, units)}
  <div class="ls-pane" data-lspane="load" ${(S.lsTab || "load") === "load" || !units ? "" : "hidden"}>
  ${ls.ferry ? "" : `${positionNote ? `<p class="muted">${positionNote}</p>` : ""}
    ${payloadAtLimit ? '<p class="muted">Planned payload limit reached.</p>' : ""}
    <div class="ls-deck" aria-label="Cargo positions, nose on the left">
    <div class="ls-nose" aria-hidden="true">NOSE</div>
    <div class="ls-decks">${deckRow(ls.deck.main, byPos, ls.deck.cap, ls.aircraft === "B738F" ? "Main deck · AAY bays + compact P12" : ls.uld_catalogue_version ? "Main deck" : `Main deck · ${esc(ls.deck.uld)}`, ls.position_limits)}${ls.deck.lower.length ? deckRow(ls.deck.lower, byPos, ls.deck.lcap, ls.uld_catalogue_version ? "Lower deck" : `Lower · ${esc(ls.deck.luld)}`, ls.position_limits) : ""}</div></div>
    <div class="ls-legend"><span class="gen">General</span><span class="cool">Temperature / perishable</span><span class="val">Valuable</span><span class="heavy">Heavy / AOG / outsize</span><span class="avi">Live animals</span><span class="dg">Dangerous goods</span><span class="muted">Bar height = planned weight against that position's modeled limit. Select a position for details.</span></div>
    <div class="ls-unit" id="lsUnit" aria-live="polite">Click a unit on the deck to see what's in it.</div>`}
  <div class="ls-grid">
    <section><h4>Weights (lb)</h4>
      <table class="ls-calc"><tbody>
        <tr><td>Dry operating weight</td><td>${fmt(L.dow)}</td></tr>
        <tr><td>+ Payload</td><td>${fmt(L.payload)}</td></tr>
        <tr class="sum"><td>Zero fuel weight</td><td>${fmt(L.zfw)}</td></tr>
        <tr><td>+ Take-off fuel</td><td>${fmt(L.tof)}</td></tr>
        <tr class="sum"><td>Take-off weight</td><td>${fmt(L.tow)}</td></tr>
        <tr><td>− Trip fuel</td><td>${fmt(L.trip)}</td></tr>
        <tr class="sum"><td>Landing weight</td><td>${fmt(L.law)}</td></tr>
        <tr class="under"><td>Smallest structural margin</td><td>${fmt(L.underload)}</td></tr></tbody></table>
      <p class="muted ls-fine">${ls.dow_source?.kind === "learned" ? (ls.dow_source.mine ? `Dry operating weight from your last ${ls.dow_source.flights} SimBrief plans on this type.` : `Dry operating weight estimated from ${ls.dow_source.flights} recent PAC SimBrief plans for this type; check your aircraft's own figures. After 3 flights on this type with an OFP, PAC uses your own SimBrief airframe's weight.`) : "Dry operating weight estimated from published limits. Recent PAC SimBrief plans may improve the estimate, but do not verify this airframe's actual weight."}</p>
    </section>
    <section><h4>Against the limits</h4>${ls.checks.map(gauge).join("")}</section>
    <section><h4>Fuel estimate (lb)</h4>
      <table class="ls-calc"><tbody>
        <tr><td>Trip</td><td>${fmt(f.trip)}</td></tr><tr><td>Contingency 5%</td><td>${fmt(f.contingency)}</td></tr>
        <tr><td>Alternate${ls.alternate ? ` ${esc(ls.alternate.icao)}` : ""}</td><td>${fmt(f.alternate)}</td></tr>
        <tr><td>Final reserve 30 min</td><td>${fmt(f.final_reserve)}</td></tr><tr><td>Taxi</td><td>${fmt(f.taxi)}</td></tr>
        <tr class="sum"><td>Block fuel</td><td>${fmt(f.block)}</td></tr>
        <tr class="under"><td>Minimum release fuel</td><td>${fmt(ls.min_release_fuel)}</td></tr></tbody></table>
    </section>
    <section><h4>Balance and trim</h4>
      <div class="ls-bal"><div><span>MAC at ZFW</span><b>${L.mac_zfw}%</b></div><div><span>MAC at TOW</span><b>${L.mac_tow}%</b></div>${L.mac_ldw != null ? `<div><span>MAC at landing</span><b>${L.mac_ldw}%</b></div>` : ""}
        <div><span>Stab trim</span><b>${esc(L.trim)}</b></div><div><span>DOI / DLI</span><b>${L.doi} / ${L.dli}</b></div>
        <div><span>Crew</span><b>${esc(L.crew)}</b></div><div><span>Cruise</span><b>FL${String(ls.cruise_fl).padStart(3, "0")}</b></div></div>
      <p class="muted ls-fine">Main deck ${fmt(ls.totals.main_lbs)} lb · lower hold ${fmt(ls.totals.lower_lbs)} lb. ${L.cg_source === "calculated" ? "CG and trim calculated from documented weight-and-balance data." : L.cg_source === "provisional" ? "CG calculated from approximate weight-and-balance data (the sources are in the load planner)." : "CG and trim are PAC estimates for this type."}${ls.balance && ls.balance.available && !ls.balance.within_envelope ? ` <b style="color:#b00000">${esc(ls.balance.advice || "")}</b>` : ""}</p>
      ${ls.balance?.loadmaster ? `<p class="ls-fine" title="${esc(ls.balance.loadmaster.items.map(i => `${i[0]}: ${i[1]}/${i[2]}`).join("\n"))}"><b>Loadmaster score ${ls.balance.loadmaster.score}/100 · ${esc(ls.balance.loadmaster.grade)}</b> <span class="muted">${esc(ls.balance.loadmaster.items.filter(i => i[1] < i[2]).map(i => i[0]).join(" · ") || "Nothing to improve.")} To improve it, request the flight, then open the load planner from My bids: drag units between positions or press Auto-load.</span></p>` : ""}
    </section>
  </div>
  ${(ls.onward || []).length ? `<section class="ls-onward"><h4>Interline: freight you carry on for partners</h4><p class="muted">Packed in <span class="mono">${esc(ls.onward[0].pos || "")}</span> and counted in the payload above. At ${esc(ls.destination?.icao || "the gateway")} it's handed to the airline that flies it the last leg, once your report is accepted. Follow it on Operations › Interline.</p><ul>${ls.onward.map(o => `<li><b>${esc(o.desc)}</b> · ${esc(o.pcs)} pc · ${fmt(o.lb)} lb${(o.shc || []).filter(x => x !== "GEN").length ? ` · ${esc(o.shc.filter(x => x !== "GEN").join(" "))}` : ""} → <span class="mono">${esc(o.dest)}</span> ${esc(o.dest_name && o.dest_name !== o.dest ? o.dest_name : "")} · <b>${esc(o.partner || "PRA")}</b>${o.partner_name ? ` ${esc(o.partner_name)}` : " Pagani Remote Aviation"}</li>`).join("")}</ul></section>` : ""}
  ${(ls.dg || []).length ? `<section class="ls-dg"><h4>Dangerous goods (NOTOC preview)</h4><ul>${ls.dg.map(g => `<li><b>${esc(g.un)}</b> ${esc(g.name)} · class ${esc(g.cls)}${g.sub ? ` (${esc(g.sub)})` : ""} · ${esc(g.net)} · <span class="mono">${esc(g.pos)}</span>${g.cao ? ' · <span class="tag">Cargo aircraft only</span>' : ""}${ls.erg?.[g.un] ? ` · ERG ${esc(ls.erg[g.un].erg)}` : ""}</li>`).join("")}</ul></section>` : ""}
  </div>
  <div class="ls-pane" data-lspane="manifest" ${S.lsTab === "manifest" && units ? "" : "hidden"}>
  ${units ? `<div class="ls-man"><p class="ls-leave-hint">Over a limit? Tick <b>Leave</b> on units to leave them at the station: the weights and balance update, and the cargo waits in the warehouse for another flight. Rearrange what's left in the load planner after you request the flight.</p><div class="ls-table-wrap"><table class="ls-table"><thead><tr><th>Leave</th><th>Pos</th><th>Unit</th><th>AWB</th><th>Contents</th><th>SHC</th><th class="r">Pcs</th><th class="r">Weight</th></tr></thead><tbody>
    ${ls.positions.map(p => `<tr data-pos="${esc(p.pos)}"><td>${p.transfer ? `<span class="muted" title="Transfer cargo: untick it in Choose transfer cargo">·</span>` : `<input type="checkbox" data-leave="${esc(p.key || p.unit)}" aria-label="Leave ${esc(p.unit)} in ${esc(p.pos)} behind" ${units <= 1 ? "disabled" : ""}>`}</td><td class="mono">${esc(p.pos)}</td><td class="mono">${esc(p.unit)}</td><td class="mono">${p.allocations ? uldAllocationDetails(p, trackAwb, ls.shipments) : trackAwb(p.awb)}</td><td>${esc(p.contents)}</td><td>${p.shc.map(c => `<span class="shc${c === p.dg ? " dg" : ""}">${esc(c)}</span>`).join(" ")}</td><td class="r">${fmt(p.pieces)}</td><td class="r">${fmt(p.loaded_weight_lbs ?? p.weight_lbs)}${p.tare_lbs ? `<br><small>incl. ${fmt(p.tare_lbs)} tare</small>` : ""}</td></tr>`).join("")}
    ${(ls.offloaded || []).map(p => `<tr class="ls-left"><td><input type="checkbox" checked data-leave="${esc(p.key || p.unit)}" aria-label="Load ${esc(p.unit)} again"></td><td class="mono">—</td><td class="mono">${esc(p.unit)}</td><td class="mono">${esc(p.awb || "")}</td><td>${esc(p.contents || "")} <span class="tag grey">Left at ${esc(ls.origin?.icao || "the station")}</span></td><td></td><td class="r">${fmt(p.pieces)}</td><td class="r">${fmt(p.weight_lbs)}</td></tr>`).join("")}
    </tbody><tfoot><tr><td colspan="6">Total aboard</td><td class="r">${fmt(ls.totals.pieces)}</td><td class="r">${fmt(ls.totals.loaded_payload_lbs ?? ls.totals.weight_lbs)}</td></tr></tfoot></table></div></div>` : ""}
  </div>
  <div class="ls-pane" data-lspane="folder" ${S.lsTab === "folder" && units ? "" : "hidden"}>
  ${cargoFolderHTML(ls)}
  </div>
  <p class="muted ls-fine">Preliminary, for planning. Fuel is PAC's estimate; when you request the flight, the dispatch release keeps these units, positions and waybills and takes fuel and weights from your SimBrief OFP. Simulation paperwork, not an aircraft weight-and-balance approval.</p>`;
}
function wireLeaveUnits(el, ls, m) {
  // Leave: units the pilot leaves at the station; the server drops them, rebalances, and tenders them at filing
  el.querySelectorAll("[data-lstab-go]").forEach(b => b.onclick = () => el.querySelector(`[data-lstab="${b.dataset.lstabGo}"]`)?.click());
  el.querySelectorAll("[data-leave]").forEach(input => input.onchange = () => {
    const ids = [...el.querySelectorAll("[data-leave]:checked")].map(x => x.dataset.leave);
    if (ids.length >= (ls.positions || []).length + (ls.offloaded || []).length) {
      input.checked = false; toast("At least one unit has to fly."); return;
    }
    (S.offloadUnits ||= {})[m.id] = ids;
    S.lsTab = "manifest";
    savePlanningDraft();
    delete S.lsCache?.[lsKey(m)];
    updateDossierTabStatus(m);
    el.querySelectorAll("[data-leave]").forEach(x => x.disabled = true);
    loadLoadsheet(m).then(() => loadDossierEcon(m));
  });
}
function wireTransferCargo(el, ls, m) {
  const visibility = el.querySelector("[data-show-discretionary]");
  if (visibility) visibility.onchange = () => {
    S.showDiscretionary ||= {};
    S.showDiscretionary[m.id] = visibility.checked;
    loadLoadsheet(m);
  };
  el.querySelectorAll("[data-discretionary-page]").forEach(button => button.onclick = () => {
    S.discretionaryPage ||= {};
    const last = Math.ceil(ls.transfer_options.filter(item => item.routing?.discretionary).length / 20);
    const page = Math.min(S.discretionaryPage[m.id] || 1, last);
    S.discretionaryPage[m.id] = page + Number(button.dataset.discretionaryPage);
    loadLoadsheet(m);
  });
  const ack = el.querySelector("[data-discretionary-ack]");
  if (ack) ack.onchange = () => { S.discretionaryReview = ack.checked ? ls.discretionary_review : null; };
  const automatic = el.querySelector("[data-auto-cargo]");
  if (automatic) automatic.onclick = () => {
    delete S.lsCache?.[lsKey(m)];
    delete S.cargoTransferIds[m.id];
    delete S.lsCache?.[lsKey(m)];
    automatic.disabled = true;
    loadLoadsheet(m).then(() => loadDossierEcon(m));
  };
  el.querySelectorAll("[data-transfer-id]").forEach(input => input.onchange = () => {
    const selected = new Set(ls.cargo_transfer_ids || []);
    if (input.checked) selected.add(input.dataset.transferId);
    else selected.delete(input.dataset.transferId);
    const ids = Array.from(selected);
    const weight = ids.reduce((sum, id) => sum + Number(ls.transfer_options.find(x => x.id === id)?.gross_weight_lbs || 0), 0);
    const limit = Number(ls.cargo_room_lbs ?? Math.min(Number(ls.payload_requested || 0), Number(ls.limits.max_payload || 0)));
    if (weight > limit) {
      input.checked = false;
      toast(`That's more than the ${ls.aircraft_name} can lift on this leg: ${fmt(limit)} lb with the fuel planned.`);
      return;
    }
    S.cargoPending = { missionId: m.id, transfer: Number(ls.cargo_transfer_weight_lbs || 0),
      tare: Number(ls.totals.uld_tare_lbs || 0), payload: Number(ls.totals.loaded_payload_lbs ?? ls.totals.weight_lbs ?? 0) };
    S.cargoChange = null;
    S.discretionaryReview = null;
    S.cargoTransferIds[m.id] = ids;
    savePlanningDraft();
    delete S.lsCache?.[lsKey(m)];
    updateDossierTabStatus(m);
    el.querySelectorAll("[data-transfer-id]").forEach(x => x.disabled = true);
    el.querySelector(".ls-change")?.remove();
    el.querySelector(".ls-payload-summary")?.insertAdjacentHTML("afterend", `<p class="ls-change" role="status">Recalculating the cargo mix and weight limits…</p>`);
    loadLoadsheet(m).then(() => loadDossierEcon(m));
  });
}
/* The cargo folder: the full air waybill, special handling, warehouse acceptance and tracking for each shipment */
const CF_KEYW = 24;
const cfLine = (k, v) => { const pad = " ".repeat(CF_KEYW); const parts = String(v ?? "-").split("\n"); return parts.map((x, i) => (i ? pad : (k + "").toUpperCase().padEnd(CF_KEYW)) + x).join("\n"); };
const cf2 = v => Number(v || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const cf1 = v => Number(v || 0).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const cf3 = v => Number.isFinite(v) ? v.toFixed(3) : "—";
const CF_SHC = { GEN: "General cargo", HUM: "Human remains", PER: "Perishable", PIL: "Pharmaceuticals", COL: "Cool goods", PES: "Fish and seafood", PEF: "Flowers",
  ICE: "Dry ice", AVI: "Live animals", VAL: "Valuable cargo", AOG: "Aircraft on ground (parts)", HEA: "Heavy cargo (150 kg or more per piece)", BIG: "Outsize cargo",
  RLI: "Lithium-ion batteries", RCM: "Corrosive", RNG: "Non-flammable gas", RFL: "Flammable liquid", RMD: "Miscellaneous dangerous goods", CAO: "Cargo aircraft only",
  EAT: "Foodstuffs", CRT: "Controlled room temperature", LHO: "Living human organs", HEG: "Hatching eggs", RXG: "Explosives 1.4G", RRY: "Radioactive material", MAL: "Mail", XPS: "Express", ELI: "Lithium-ion batteries in equipment", ELM: "Lithium metal batteries in equipment",
  SPX: "Special handling", FRO: "Frozen goods", PEM: "Meat", HUM_: "" };
const cfDims = a => (a.dims || []).map(g => `${g.n} X ${g.l} X ${g.w} X ${g.h} CM`).join("\n");
function cfAwb(ls, s) {
  const a = s.awb_doc, o = ls.origin, de = ls.destination, sh = s.shc || [], dg = (ls.dg || []).filter(g => g.awb === s.awb);
  return [
    "AIR CARGO WAYBILL  /  CONTRACT OF CARRIAGE",
    "=".repeat(78),
    cfLine("Air waybill", s.awb), cfLine("Issuing carrier", `${a.carrier} (${a.code})`), cfLine("Issued", `${a.issued} AT ${a.issued_at}`),
    ...(a.charter_customer ? [cfLine("Charter customer", a.charter_customer)] : []),
    cfLine("Shipper", s.shipper.name.toUpperCase()), cfLine("Shipper address", a.shipper_addr),
    cfLine("Consignee", s.consignee.name.toUpperCase()), cfLine("Consignee address", a.consignee_addr),
    cfLine("Freight forwarder", (s.agent || "Direct from shipper").toUpperCase()), cfLine("Notify party", (s.notify || "Consignee").toUpperCase()),
    cfLine("Origin ground handler", a.origin_handler || "-"), cfLine("Destination handler", a.dest_handler || "-"),
    "",
    cfLine("Airport of departure", `${o.icao}  ${(o.city || o.name || "").toUpperCase()}`), cfLine("Airport of destination", `${de.icao}  ${(de.city || de.name || "").toUpperCase()}`),
    cfLine("Requested flight", ls.mission_id ? `${ls.mission_id} (ON REQUEST)` : "UNASSIGNED"),
    cfLine("Pieces / gross weight", `${s.pieces} / ${cf1(a.kg)} KG  (${fmt(s.weight_lbs)} LB)`), cfLine("Chargeable weight", `${cf1(a.chg_kg)} KG  (RATE CLASS ${a.rate_class})`),
    cfLine("Dimensions / volume", cfDims(a) + `\n${cf3(a.vol_m3)} CBM  (VOLUMETRIC ${cf1(a.vol_kg)} KG AT 6,000 CM3/KG)`),
    cfLine("Rate / total", `USD ${cf2(a.rate)} PER KG / USD ${cf2(a.freight)}`),
    cfLine("Other charges", (a.others || []).map(c => `${c.code}  ${c.what.padEnd(24)} USD ${cf2(c.amt).padStart(10)}`).join("\n")),
    cfLine("AWB document total", `USD ${cf2(a.total)}`),
    "",
    cfLine("Nature and quantity", s.contents.toUpperCase()), cfLine("Customs description", a.hs_desc), cfLine("Harmonized code", a.hs || "NOT APPLICABLE (POSTAL)"),
    cfLine("Packaging", a.packaging), cfLine("Special handling", sh.join(" ") || "GEN"), cfLine("Temperature range", a.temp),
    cfLine("Dangerous goods", dg.length ? [...new Set(dg.map(g => `${g.un} ${g.name} CLASS ${g.cls}`.toUpperCase()))].join("\n") : "NOT DECLARED"),
    cfLine("Declared value carriage", a.dv_carriage), cfLine("Declared value customs", a.dv_customs),
    cfLine("Handling information", a.handling_info), cfLine("Units on board", (s.units || []).join(" ") || "-"),
  ].join("\n");
}
function cfHandling(ls, s) {
  const a = s.awb_doc, sh = s.shc || [];
  return [
    "CARGO ACCEPTANCE AND SPECIAL-HANDLING INSTRUCTIONS",
    "=".repeat(78),
    cfLine("Cargo material", s.contents.toUpperCase()), cfLine("Shipper", s.shipper.name.toUpperCase()), cfLine("Consignee", s.consignee.name.toUpperCase()),
    cfLine("Freight forwarder", (s.agent || "Direct").toUpperCase()), cfLine("Service", s.service),
    cfLine("Packaging", a.packaging), cfLine("Package dimensions", cfDims(a)),
    cfLine("Total volume", `${cf3(a.vol_m3)} CBM`), cfLine("Gross / chargeable", `${cf1(a.kg)} / ${cf1(a.chg_kg)} KG`),
    cfLine("Commodity HS code", a.hs || "-"), cfLine("Temperature", a.temp),
    "",
    "SPECIAL HANDLING CODES",
    ...(sh.length ? sh : ["GEN"]).map(c => "  " + c.padEnd(6) + (CF_SHC[c] || "See handling information").toUpperCase()),
    "",
    "HANDLING INSTRUCTIONS",
    ...((s.handling || []).length ? s.handling : [a.handling_info || "See AWB notes"]).map(h => "  - " + h.toUpperCase()),
    "",
    "WHY THIS SHIPMENT IS FLYING",
    "  " + (s.story || "-").toUpperCase(),
  ].join("\n");
}
function cfScreening(ls, s) {
  const a = s.awb_doc;
  return [
    "ORIGIN WAREHOUSE ACCEPTANCE / SECURITY RECORD",
    "=".repeat(78),
    cfLine("Air waybill", s.awb), cfLine("Route", `${ls.origin.icao} TO ${ls.destination.icao}`), cfLine("Accepted by", a.origin_handler || "-"),
    "",
    ...(a.checks || []).map(c => `[X] ${c.at}  ${c.what}\n                   ${c.note}`),
    "",
    cfLine("Security method", a.screen && `${a.screen.method}  ${a.screen.why}`), cfLine("Security status", `${a.screen?.status}  (SECURE FOR CARGO AIRCRAFT ONLY)`),
    cfLine("E-CSD reference", a.screen?.ecsd), cfLine("Screened", a.screen?.at),
    ...(a.export ? [cfLine("Export reference", a.export)] : []),
    cfLine("Warehouse release", `${a.release_at}  ALL CHECKS SIGNED OFF`),
  ].join("\n");
}
function cfTracking(ls, s) {
  const a = s.awb_doc;
  return [
    `SHIPMENT TRACKING  /  AWB ${s.awb}  /  ${ls.origin.icao} TO ${ls.destination.icao}`,
    "=".repeat(78),
    "CODE  TIME          STATION  STATUS",
    ...(a.track || []).map(t => `${t.code.padEnd(6)}${t.at.padEnd(14)}${t.where.padEnd(9)}${t.what}`),
    "",
    "PLANNED AGAINST THE SCHEDULE. CODES FOLLOW IATA CARGO-IMP:",
    "BKD BOOKED  RCS RECEIVED FROM SHIPPER  MAN MANIFESTED  DEP DEPARTED  ARR ARRIVED",
    "RCF RECEIVED FROM FLIGHT  TRS TRANSFERRED  NFD CONSIGNEE NOTIFIED  DLV DELIVERED",
  ].join("\n");
}
const CF_TABS = [["awb", "Air waybill", cfAwb], ["shc", "Special handling", cfHandling], ["scr", "Warehouse screening", cfScreening], ["trk", "Tracking", cfTracking]];
function cargoFolderHTML(ls) {
  const sh = (ls.shipments || []).filter(s => s.awb_doc);
  if (ls.ferry || !sh.length) return "";
  const i = Math.min(S.cfShip || 0, sh.length - 1), tab = S.cfTab || "awb", s = sh[i];
  const body = (CF_TABS.find(t => t[0] === tab) || CF_TABS[0])[2](ls, s);
  return `<div class="cf">
    <p class="muted ls-fine">The paperwork behind every shipment on this flight: the contract of carriage, how to handle it, what the warehouse checked before it reached your aircraft, and where it is now. Shippers and consignees are real companies that fit the cargo and the route; the shipments, values and references are fictional, for flight simulation, with no affiliation implied.</p>
    <div class="cf-bar"><label class="cf-pick">Air waybill <select data-cf-ship>${sh.map((x, j) => `<option value="${j}" ${j === i ? "selected" : ""}>${esc(x.awb)} · ${esc(x.shipper.name)} → ${esc(x.consignee.name)}</option>`).join("")}</select></label>
      <span class="cf-sum">${/^\d{3}-\d{8}$/.test(s.awb || "") ? `<a href="/track/${s.awb}" target="_blank" rel="noopener">Track ${esc(s.awb)}</a> · ` : ""}${s.pieces} pcs · ${cf1(s.awb_doc.kg)} kg · ${esc((s.shc || []).join(" ") || "GEN")} · ${esc(s.service)}</span></div>
    <div class="cf-tabs" role="tablist">${CF_TABS.map(([k, l]) => `<button type="button" role="tab" data-cf-tab="${k}" aria-selected="${k === tab}">${l}</button>`).join("")}</div>
    <pre class="cf-doc" tabindex="0">${esc(body)}</pre></div>`;
}
function wireCargoFolder(el, ls) {
  const redraw = () => { const old = el.querySelector(".cf"); if (!old) return; const t = document.createElement("div"); t.innerHTML = cargoFolderHTML(ls); old.replaceWith(t.firstElementChild); wireCargoFolder(el, ls); };
  el.querySelectorAll("[data-cf-tab]").forEach(b => b.onclick = () => { S.cfTab = b.dataset.cfTab; redraw(); });
  const sel = el.querySelector("[data-cf-ship]"); if (sel) sel.onchange = () => { S.cfShip = +sel.value; redraw(); };
}
/* After the OFP comes in: how SimBrief's plan compares with the preliminary load sheet */
function refreshSimbriefLoad(m) {
  const link = $("#sbPlan");
  if (!link) return;
  const ls = S.lsCache?.[lsKey(m)], ready = !(m.scheduled_demand || m.unified_persistent_cargo) || !!(ls?.ok || ls?.performance_problem);
  if (ready) { link.removeAttribute("aria-disabled"); link.href = simbriefUrl(m, m.charter ? m.aircraft[0] : S.aircraft); }
  else { link.setAttribute("aria-disabled", "true"); link.removeAttribute("href"); }
  if ($("#sbGen")) $("#sbGen").disabled = !!S.sbGen || !ready;
}
function planVsLoad(m) {
  const el = $("#planVsLoad"), ls = (S.lsCache || {})[lsKey(m)], o = S.ofp;
  if (ls && !ls.ferry && $("#sbCargo")) $("#sbCargo").innerHTML = `<b>${fmt(ls.totals.loaded_payload_lbs ?? ls.totals.weight_lbs)} lb</b> of loaded payload from your load sheet`;
  if ((m.scheduled_demand || m.unified_persistent_cargo) && ls && !ls.ok && $("#sbCargo")) $("#sbCargo").textContent += ls.performance_problem
    ? ". Review the routing and import a feasible OFP" : ". Review the load sheet limits to enable SimBrief";
  if (m.scheduled_demand || m.unified_persistent_cargo) refreshSimbriefLoad(m);
  if (!el || !ls) return;
  if (!o) { el.innerHTML = fuelOrderHTML(ls.fuel_order); return; }
  // Payload is the only line that has to match: the rest of the load sheet column is PAC's early estimate (its own empty
  // weight and fuel rules), and the release uses SimBrief's numbers. Rayman, 1 Dec 2026: the table looked like a list
  // of mismatches, so pilots tuned their SimBrief reserves to chase it.
  const pd = o.payload_lbs == null ? null : o.payload_lbs - ls.loadsheet.payload, off = pd != null && Math.abs(pd) > (m.unified_persistent_cargo ? 2 : 500);
  const est = [["Zero fuel weight", ls.loadsheet.zfw, o.zfw_lbs], ["Block fuel", ls.fuel.block, o.block_fuel_lbs], ["Take-off weight", ls.loadsheet.tow, o.tow_lbs]];
  const sign = (d) => d == null ? "–" : (d > 0 ? "+" : "") + fmt(d);
  el.innerHTML = fuelOrderHTML(ls.ofp_fuel_order || ls.fuel_order) + `<div class="ls-vs"><b>Load sheet vs. your OFP</b><table><thead><tr><th></th><th class="r">Load sheet</th><th class="r">OFP</th><th class="r">Diff</th><th></th></tr></thead><tbody>
    <tr class="${off ? "warn" : "ok"}"><td><b>Payload</b></td><td class="r">${fmt(ls.loadsheet.payload)}</td><td class="r">${fmt(o.payload_lbs)}</td><td class="r">${sign(pd)}</td>
      <td class="lsvs-tag">${pd == null ? "" : off ? "Check this" : "✓ Matches"}</td></tr>
    ${est.map(([k, a, b]) => `<tr class="lsvs-est"><td>${k}</td><td class="r">${fmt(a)}</td><td class="r">${fmt(b)}</td><td class="r">${sign(b == null ? null : b - a)}</td><td class="lsvs-tag">PAC estimate</td></tr>`).join("")}</tbody></table>
    <small class="muted">${off ? m.unified_persistent_cargo ? "Generate an OFP that matches the selected AWBs. " : "Your OFP's payload is different from the load sheet, so the release re-weighs the units to match SimBrief. If you didn't mean to change the load, generate the OFP again. " : "Payload matches, which is the line that counts. "}The other rows compare PAC's early estimate (its own empty weight and fuel rules) with your plan, so they'll rarely match exactly, and they don't need to: the release uses your OFP's fuel and weights. No need to change your SimBrief settings to chase them.</small></div>`;
}
async function loadDossierEcon(m) {
  const el = $("#econPanel"), chip = $("#payChip"), current = currentView("missions");
  if (!el && !chip) return;
  const active = () => current() && (el || chip).isConnected;
  const setChip = (v, t) => { if (chip) { chip.querySelector("b").textContent = v; if (t) chip.title = t; } };
  if (isTrainingMission(m)) { if (el) el.innerHTML = "<p>Company-funded training. Accepted reports earn standard flight pay and applicable skill or gear bonuses. There is no profit share, reward points or commercial cargo credit.</p>"; setChip("Training", "Company-funded: standard flight pay if accepted"); return; }
  const ac = m.charter ? m.aircraft[0] : S.aircraft, ofp = S.ofp && !S.ofpErrors?.length ? S.ofp : null;
  const loadKey = lsKey(m), seed = S.lsCache?.[loadKey]?.seed;
  const vk = volumeFitKey(m, ac);
  const key = `${loadKey}|${ofp?.request_id || ""}|${seed || ""}`;
  try {
    S.econCache ||= {};
    const e = S.econCache[key] || await api("/api/economics/estimate", { method: "POST", body: {
      mission_id: m.id, demand_plan: m.demand_plan, charter: m.charter, aircraft: ac, ofp, airframe: S.airframe, manifest_seed: seed,
      cargo_transfer_ids: planningCargoIds(m), offload_units: S.offloadUnits?.[m.id] || [],
    } });
    S.econCache[key] = e;
    S.volCap ||= {};
    const had = JSON.stringify(S.volCap[vk] || null);
    if (e.volume_cap) S.volCap[vk] = e.volume_cap; else delete S.volCap[vk];
    if (!active() || S.selected?.id !== m.id || lsKey(m) !== loadKey) return;
    if (had !== JSON.stringify(S.volCap[vk] || null)) {   // the payload that fits changed: refresh the note and the SimBrief link
      const vn = $("#volNote"); if (vn) vn.innerHTML = volNoteHtml(S.volCap[vk], m);
      refreshSimbriefLoad(m);
    }
    const me = S.me || await loadMe();
    if (!active()) return;
    const hrs = (e.block_min || m.target_block_min || 60) / 60;
    let payLine = "", total = null;
    if (me && m.contract) {
      const rate = me.pay_rate * (m.contract_rate_mult || 1.5), fly = hrs * rate; total = fly + (m.contract_bonus || 0);
      payLine = `<div class="notice" style="border-color:#1f9d55;background:var(--ok-wash);margin-top:10px"><b>Your pay:</b> ${money(fly, true)} (${hrs.toFixed(1)} h at $${Math.round(rate)}/h, ${m.contract_rate_mult || 1.5}× your rate) + ${money(m.contract_bonus || 0, true)} shortage bonus = <b>${money(total, true)}</b>, plus up to $475 in skill bonuses. Paid into your wallet when the PIREP is accepted.</div>`;
    } else if (me && m.category !== "Ferry") {
      const fly = hrs * me.pay_rate, share = Math.max(0, e.fully_allocated_profit ?? e.profit) * me.profit_share_pct / 100; total = fly + share;
      payLine = `<div class="notice" style="border-color:#1f9d55;background:var(--ok-wash);margin-top:10px"><b>Your pay:</b> ${money(fly, true)} (${hrs.toFixed(1)} h at $${me.pay_rate}/h as ${esc(me.rank)}) + ${money(share, true)} profit share (${me.profit_share_pct}% of PAC's profit) = <b>${money(total, true)}</b>, plus up to $475 in skill bonuses for flying it well. Paid into your wallet when the PIREP is accepted.</div>`;
    } else if (me) {
      total = hrs * me.pay_rate + (m.ferry_bonus || 0);
      payLine = `<div class="notice" style="border-color:#1f9d55;background:var(--ok-wash);margin-top:10px"><b>Your pay:</b> ${money(hrs * me.pay_rate, true)} (${hrs.toFixed(1)} h at $${me.pay_rate}/h)${m.ferry_bonus ? ` + ${money(m.ferry_bonus, true)} ferry bonus` : ""}. Ferry flights earn PAC nothing, but you're still paid.</div>`;
    }
    setChip(total == null ? "–" : money(total, true), "Before skill bonuses (up to $475). Details under PAC's economics on the Mission &amp; aircraft step.");
    const zq = zoneFor(m);
    if (zq && zq.level === "caution" && total != null) payLine = payLine.replace("</div>", ` <b>+ ${zq.pct}% hazard pay</b> for the caution area.</div>`);
    if (zq?.level === "restricted") setChip("$0 · not credited", "Restricted airspace: this flight is rejected automatically when filed, so it pays nothing.");
    else if (zq?.level === "caution" && total != null) setChip(money(total + hrs * (me?.pay_rate || 0) * zq.pct / 100, true), `Includes ${zq.pct}% hazard pay. Skill bonuses come on top.`);
    if (el) el.innerHTML = payLine + econBox(e, `${S.fleet[ac]?.icao || ""} plan`, ofp ? "Based on your OFP" : "Based on typical fuel burn and the mission load");
  } catch (err) { if (active()) { if (el) el.innerHTML = `<span class="muted" style="font-size:13px">${esc(err.message)}</span>`; setChip("–"); } }
}
function defaultAirframe(m, ac) {
  if(m.training)return m.training.reg||null;
  if (m.contract) return null;
  if (m.fixed_airframe) return (S.airframes || []).some(a => a.reg === m.fixed_airframe && a.commercially_committed)
    ? null : m.fixed_airframe;
  const here = (S.airframes || []).filter(a => tailTypes(ac).includes(a.type) && !a.commercially_committed && a.status === "Available" && a.location === m.origin.icao);
  if (here.length) return here[0].reg;
  if (S.settings.enforce_airframes === false && !m.soc && !m.soc_basic) return (S.airframes || []).find(a => tailTypes(ac).includes(a.type) && !a.commercially_committed && a.status === "Available")?.reg || null;
  return null;
}
function airframePicker(m, ac) {
  if(m.training)return `<p class="notice">${m.training.mode==='dedicated'?'Dedicated training aircraft · no operational tail reserved':'Training aircraft: '+esc(m.training.reg)} · $0 training cost</p>`;
  if (m.fixed_airframe) {
    const a = (S.airframes || []).find(x => x.reg === m.fixed_airframe);
    if (a?.commercially_committed) return '<p class="notice">This aircraft is commercially committed.</p>';
    return `<div class="af-pick"><label class="sel"><input type="radio" name="af" value="${m.fixed_airframe}" checked><b style="font-family:var(--mono)">${m.fixed_airframe}</b><span>at ${esc(a?.location || m.origin.icao)} · this ferry is for this aircraft</span></label></div>`;
  }
  const list = (S.airframes || []).filter(a => tailTypes(ac).includes(a.type));
  const heritageNote = heritageFor(ac).length ? `<p class="muted" style="font-size:13px;margin:0 0 8px"><b>Heritage flight.</b> You fly the ${esc(S.fleet[ac].name)}, on a real ${esc(heritageFor(ac).map(t => S.fleet[t].name).join(" or "))} tail: it gets the hours, wear and new position. The load is planned for the ${esc(S.fleet[ac].icao || ac)}'s own limits.</p>` : "";
  if (!list.length) return `<div class="notice">There are no ${esc(tailTypes(ac).map(t => S.fleet[t].name).join(" or "))} airframes in the fleet. ${S.me?.staff ? 'Add one in Staff › Airframes.' : 'Ask Dispatch to make an aircraft available.'}</div>`;
  const strict = !!(m.soc || m.soc_basic) || S.settings.enforce_airframes !== false, dep = m.origin.icao;
  const away = a => a.lat == null ? 99999 : gcnm(a, m.origin);
  const sorted = [...list].sort((a, b) => (b.location === dep) - (a.location === dep) || (b.status === "Available") - (a.status === "Available") || away(a) - away(b));
  const rows = sorted.map(a => {
    const here = a.location === dep, ok = !a.commercially_committed && a.status === "Available" && (here || !strict);
    const right = a.commercially_committed ? '<span class="tag amber">Commercially committed</span>' : a.status !== "Available" ? `<span class="tag ${a.status === "Booked" ? "dark" : "amber"}">${esc(a.status === "Booked" ? "Reserved" : a.status)}</span><span class="journey-reason">${esc(reservationSummary(a))}. ${a.status === "Booked" ? "Reserved for another flight. Choose an available tail or check again later." : "This tail is unavailable. Choose another or contact Dispatch."}</span>`
      : here ? `<span class="tag green">At ${dep}</span>` : strict ? `<button type="button" class="btn ghost small" data-ferry="${a.reg}">Fly it to ${dep}</button>${S.settings.shop_enabled === false ? `<span class="journey-reason">Aircraft delivery is unavailable while the PAC shop is closed.</span>` : S.me?.location?.icao === dep ? ` <button type="button" class="btn ghost small" data-repo="${a.reg}" title="Paid aircraft delivery to your PAC location">Have it ferried</button>` : `<span class="journey-reason">Have it ferried: travel to ${esc(dep)} first. Your PAC location is ${esc(S.me?.location?.icao || 'not loaded')}.</span>`}` : `<span class="tag grey">Moves on booking</span>`;
    return `<label class="${ok ? "" : "off"}"><input type="radio" name="af" value="${a.reg}" ${S.airframe === a.reg ? "checked" : ""} ${ok ? "" : "disabled"}><b>${a.reg}</b>${a.name ? `<i class="af-name">“${esc(a.name)}”</i>` : ""}<span>at ${a.location}${!here && a.lat != null ? ` · ${fmt(away(a))} nm away` : ""} · ${esch(a.hours || 0)} h${(a.open_items || []).length ? `<span class="af-mx" title="${esc(a.open_items.map(i => `ATA ${String(i.ata).padStart(2, "0")} ${i.description}`).join("; "))}">${a.open_items.length} deferred ${a.open_items.length === 1 ? "item" : "items"}</span>` : ""}</span>${right}</label>`;
  }).join("");
  const none = strict && !list.some(a => !a.commercially_committed && a.location === dep && a.status === "Available");
  return `${heritageNote}<div class="af-pick" role="radiogroup" aria-label="Airframe">${rows}</div>${none ? `<p class="muted" style="font-size:13px;margin:0 0 10px">${m.type_checkride ? `No ${esc(S.fleet[ac].icao)} is available at ${dep}. <button type="button" class="btn ghost small" onclick="show('career/qualifications')">Free checkride travel</button>` : `No ${esc(tailTypes(ac).map(t => S.fleet[t].icao).join(" or "))} is available at ${dep}. Ferry one in, pick another type, or ask staff to reposition one.`}</p>` : ""}`;
}
async function ferryAirframe(reg, m) {
  const a = S.airframes.find(x => x.reg === reg);
  try {
    const r = await api("/api/charter/quote", { method: "POST", body: { origin: a.location, destination: m.origin.icao, aircraft: a.type, payload_lbs: 0, cargo: "Ferry flight (no cargo)", priority: "Standard" } });
    S.charterSpec = { origin: a.location, destination: m.origin.icao, aircraft: a.type, payload_lbs: 0, cargo: "Ferry flight (no cargo)", priority: "Standard", flight_number: r.mission.charter.flight_number, _o: null, _d: null };
    S.charterMission = r.mission; S.charterWarnings = r.warnings; S.board = "charter"; S.selected = null; S.pendingAirframe = reg;
    renderMissions(); selectMission(r.mission.id);
    toast(`Ferry flight built: ${reg} from ${a.location} to ${m.origin.icao}.`);
  } catch (e) { toast(e.message); }
}
const wxCard = (label, icao, w) => {
  const m = w?.metar;
  return `<div class="wx-card"><div class="wx-top"><span><b>${esc(icao)}</b> <small>${label}</small></span><span class="fcat ${m ? m.category : "NA"}">${m ? m.category : "NO DATA"}</span></div>
    ${m ? `<div class="wx-sum">${esc(m.summary)}</div><div class="raw">${esc(m.raw)}</div>` : `<div class="wx-sum muted">No current METAR for this airport.</div>`}
    ${w?.taf ? `<details><summary>TAF</summary><div>${esc(w.taf.lines.join("\n"))}</div></details>` : ""}</div>`;
};
/* Flight planning helper: cruise level, fuel estimate, likely runways and an alternate */
async function loadPlanHelper(m) {
  const el = $("#planPanel"), current = currentView("missions"); if (!el) return;
  const ac = S.aircraft || m.aircraft[0], key = volumeFitKey(m, ac);
  S.planHelp ||= {};
  try {
    const h = S.planHelp[key] || await api("/api/plan/helper", { method: "POST", body: { mission_id: m.id, demand_plan: m.demand_plan, charter: m.charter ? S.charterSpec : undefined, aircraft: ac, airframe: S.airframe } });
    S.planHelp[key] = h;
    if (!current() || !el.isConnected) return;
    const f = h.fuel, rw = (label, r) => `<div class="ph-rwy"><span>${label} ${esc(r.icao)}</span><b>${r.runway ? "Rwy " + esc(r.runway) : "–"}</b>
        <small>${r.headwind_kt != null ? `${r.headwind_kt >= 0 ? r.headwind_kt + " kt headwind" : Math.abs(r.headwind_kt) + " kt TAILWIND"} · ${r.crosswind_kt} kt crosswind from the ${r.cross_from}${r.gust_kt ? ` · gusting ${r.gust_kt}` : ""}` : esc(r.note || "")}</small>
        ${r.wind ? `<small>Wind ${esc(r.wind)}</small>` : ""}</div>`;
    el.innerHTML = `<div class="plan-help">
      <div class="ph-row"><div><span>Cruise</span><b>FL${String(h.cruise_fl).padStart(3, "0")}</b></div><div><span>Distance</span><b>${fmt(h.distance_nm)} nm</b></div>
        <div><span>Block time</span><b>${Math.floor(f.est_block_min / 60)}h ${String(f.est_block_min % 60).padStart(2, "0")}m</b></div>
        <div><span>Alternate</span><b>${h.alternate ? esc(h.alternate.icao) : "–"}</b>${h.alternate ? `<small>${esc(h.alternate.city || "")} · ${h.alternate.distance_nm} nm</small>` : ""}</div></div>
      <p class="muted ph-why">${esc(h.cruise_why)}.</p>
      <div class="ph-fuel"><span>Fuel estimate (lb)</span>
        <div>Trip <b>${fmt(f.trip)}</b></div><div>Contingency 5% <b>${fmt(f.contingency)}</b></div><div>Alternate <b>${fmt(f.alternate)}</b></div>
        <div>Final reserve 30 min <b>${fmt(f.final_reserve)}</b></div><div>Taxi <b>${fmt(f.taxi)}</b></div><div class="tot">Block fuel <b>${fmt(f.block)}</b></div></div>
      <div class="ph-rwys">${rw("Departure", h.departure)}${rw("Arrival", h.arrival)}</div>
      <label class="ph-use"><input type="checkbox" id="usePlan" ${S.usePlanHelp !== false ? "checked" : ""}> Use the cruise level and alternate in SimBrief</label>
      <p class="muted" style="margin:0;font-size:12px">Estimates to plan with. SimBrief works out the real numbers from winds, weights and the route; runways follow the current wind${h.weather_ok ? "" : " (no live weather right now)"}, but ATC decides.</p></div>`;
    $("#usePlan").onchange = e => { S.usePlanHelp = e.target.checked; refreshSimbriefLoad(m); };
    refreshSimbriefLoad(m);
  } catch (e) { if (current() && el.isConnected) el.innerHTML = `<span class="muted" style="font-size:13px">${esc(e.message)}</span>`; }
}
async function loadDossierWx(m) {
  const el = $("#wxPanel"), current = currentView("missions"); if (!el) return;
  const alt = S.ofp?.alternate?.icao || (S.booking?.mission?.id === m.id ? S.booking.ofp?.alternate?.icao : null);
  const ids = [m.origin.icao, m.destination.icao, alt].filter(Boolean);
  const key = ids.join(",");
  try {
    const w = (S.wxCache?.[key] && Date.now() - S.wxCache[key].t < 300000) ? S.wxCache[key].d : await api("/api/weather?taf=1&ids=" + key);
    (S.wxCache ||= {})[key] = { t: Date.now(), d: w };
    if (!current() || !el.isConnected) return;
    el.innerHTML = wxCard("Departure", m.origin.icao, w[m.origin.icao]) + wxCard("Destination", m.destination.icao, w[m.destination.icao]) + (alt ? wxCard("Alternate", alt, w[alt]) : "");
  } catch (e) { if (current() && el.isConnected) el.innerHTML = `<span class="muted" style="font-size:13px">${esc(e.message)}</span>`; }
}
/* Heritage aircraft: retired types a pilot may fly in place of the modern types they stand in for. The pilot books a
   real tail of the modern type (it gets the hours, wear and new position); the flight is planned, loaded and logged as
   the heritage aircraft. heritageFor() lists the modern types ([] for any other type); tailTypes() the types whose
   tails a booking of this type uses. */
function heritageFor(ac) {
  const f = S.fleet[ac];
  return f?.retired ? (f.heritage_for || []).filter(t => S.fleet[t] && !S.fleet[t].retired) : [];
}
function tailTypes(ac) { const h = heritageFor(ac); return h.length ? h : [ac]; }
function heritageAllowed(m) {   // the server has the same rule (heritage_problem): ordinary line flying only
  return !(m.charter || m.contract || m.training || m.tour || m.rotation || m.types_only || m.gravel_kit || m.type_checkride
    || m.category === "Checkride" || m.category === "Ferry" || m.job_kind === "ferry" || m.fixed_airframe);
}
function fleetOrder(m) {
  if (m.tour || m.rotation || m.types_only || m.category === "Checkride") return m.aircraft.filter(a => S.fleet[a] && !S.fleet[a].retired);
  const all = Object.keys(S.fleet).filter(a => !S.fleet[a].retired);
  const heritage = heritageAllowed(m) ? Object.keys(S.fleet).filter(a => heritageFor(a).length) : [];
  return [...m.aircraft.filter(a => S.fleet[a] && !S.fleet[a].retired), ...all.filter(a => !m.aircraft.includes(a)), ...heritage];
}
function capacityNote(m, ac) {
  const f = S.fleet[ac];
  if (!f) return "";
  const vc = S.volCap?.[volumeFitKey(m, ac)];
  // the volume note fills in when the estimate arrives (#volNote); with it, the hold, not the weight, sets the load
  return `<div id="volNote">${volNoteHtml(vc, m)}</div>` + (vc ? "" : weightNote(m, ac, f));
}
function weightNote(m, ac, f) {
  if (f.max_payload_lbs < m.payload_lbs)
    return `<div class="notice" style="margin-bottom:10px">The ${esc(f.name)} carries up to ${fmt(f.max_payload_lbs)} lb. You'll deliver a partial load of the ${fmt(m.payload_lbs)} lb consignment.</div>`;
  if (!m.aircraft.includes(ac))
    return `<div class="notice" style="margin-bottom:10px">Not a recommended type for this mission. Check runway length and performance at ${m.origin.icao} and ${m.destination.icao} before you plan.</div>`;
  return "";
}
/* Navigraph Charts can load a SimBrief plan straight in (route, procedures, charts), as other VAs offer. */
function navigraphUrl(ofp) {
  return ofp?.request_id ? `https://charts.navigraph.com/flights/simbrief-instant-import?requestId=${encodeURIComponent(ofp.request_id)}` : null;
}
function navigraphBtn(ofp, cls = "btn ghost") {
  const u = navigraphUrl(ofp);
  return u ? `<a class="${cls} navigraph-btn" href="${u}" target="_blank" rel="noopener" title="Opens this SimBrief plan in Navigraph Charts">🗺️ Navigraph Charts</a>`
    : `<a class="${cls} navigraph-btn" href="https://charts.navigraph.com/" target="_blank" rel="noopener" title="Import your SimBrief plan into PAC to open this flight in Navigraph straight away">🗺️ Navigraph Charts</a>`;
}
function ofpCard() {
  if (!S.ofp) return "";
  const o = S.ofp;
  return `<div class="ofp-card" style="margin-top:10px">
    ${S.ofpErrors.map(e => `<div class="notice err" style="margin-bottom:6px">${esc(e)}</div>`).join("")}
    ${S.ofpWarnings.map(e => `<div class="notice" style="margin-bottom:6px">${esc(e)}</div>`).join("")}
    ${S.ofpErrors.length ? "" : capBox(o)}
    <b>${esc((o.airline||"") + (o.flight_number||""))}</b> ${o.origin?.icao}/${esc(o.origin?.runway)} to ${o.destination?.icao}/${esc(o.destination?.runway)} ${o.alternate ? "· alternate " + o.alternate.icao : ""}
    <div class="ofp-grid num">
      <div><span>Aircraft</span>${esc(o.aircraft_icao)} ${esc(o.registration)}</div>
      <div><span>Cruise</span>FL${Math.round(o.cruise_ft/100)}</div>
      <div><span>Block time</span>${hm(o.est_block_min)}</div>
      <div><span>Block fuel</span>${fmt(o.block_fuel_lbs)} lb</div>
      <div><span>Trip fuel</span>${fmt(o.trip_fuel_lbs)} lb</div>
      <div><span>Payload</span>${fmt(o.payload_lbs)} lb</div>
      <div><span>ZFW</span>${fmt(o.zfw_lbs)} lb</div>
      <div><span>TOW</span>${fmt(o.tow_lbs)} lb</div>
      <div><span>Distance</span>${fmt(o.distance_nm)} nm</div>
    </div>
    <div class="route-str">${esc(o.route)}</div>
    ${navigraphUrl(o) ? `<div class="row" style="margin-top:8px">${navigraphBtn(o, "btn ghost small")}<span class="muted" style="font-size:13px">Route, procedures and charts for this plan, in Navigraph.</span></div>` : ""}</div>`;
}
/* The OFP came back lighter than the load sheet: say why (the airframe's cargo cap, or its weight limit) and how to fix it */
function capBox(o) {
  const c = o.airframe_check;
  if (c?.status === "no_transfer") return `<div class="sb-cap" style="grid-template-columns:1fr"><div><b class="sb-cap-h">Your plan leaves out the ${fmt(c.transfer)} lb of transfer freight</b>
      <p>This OFP carries the flight's own ${fmt(c.carried)} lb, but you've ticked ${fmt(c.transfer)} lb of transfer freight on the load sheet, ${fmt(c.requested)} lb in all. Press <b>Generate a new OFP</b> above: PAC now sends SimBrief the full load sheet.</p></div></div>`;
  if (!c || !["capped", "heavy"].includes(c.status)) return "";
  const reg = c.reg ? `<b>${esc(c.reg)}</b>` : "";
  const how = `<div class="sb-cap-why"><span class="sb-cap-k">How PAC knows</span><dl>
      <dt>Load sheet cargo</dt><dd>${fmt(c.requested)} lb</dd><dt>OFP payload</dt><dd class="hi">${fmt(c.carried)} lb</dd>
      <dt>OFP zero fuel weight</dt><dd>${fmt(c.zfw)} lb</dd><dt>Airframe max ZFW</dt><dd>${fmt(c.max_zfw)} lb</dd>
      <dt class="tot">Room left under max ZFW</dt><dd class="tot ${c.room >= 1000 ? "ok" : ""}">${fmt(Math.max(c.room, 0))} lb</dd></dl>
      <small>${c.status === "capped" ? "The weight limit wasn't what stopped it, so the airframe's cargo limit was." : "The airframe is full by its own weight limit, so this is as much as it can take."}</small></div>`;
  if (c.status === "heavy") return `<div class="sb-cap"><div><b class="sb-cap-h">Your SimBrief airframe can't take the full load</b>
      <p>Your airframe ${reg} reaches its max zero fuel weight of ${fmt(c.max_zfw)} lb with ${fmt(c.carried)} lb of cargo, so ${fmt(c.short)} lb won't fit. It weighs ${fmt(c.oew)} lb empty.</p>
      <p>If that's right for your add-on, the lighter load is correct and your release follows it. If it isn't, correct <b>Empty Weight</b> or <b>Max Zero Fuel Weight</b> in the airframe and generate again.</p>
      <div class="row"><a class="btn small" href="https://dispatch.simbrief.com/airframes" target="_blank" rel="noopener">Open SimBrief airframes ↗</a><a href="#profile" data-sb-setup class="muted" style="font-size:13px">My SimBrief setup</a></div></div>${how}</div>`;
  const pacOne = pacAirframe(S.aircraft) && myAirframe(S.aircraft);
  return `<div class="sb-cap"><div><b class="sb-cap-h">SimBrief left ${fmt(c.short)} lb of your cargo behind</b>
      <p>${c.still_short > 0 ? `The aircraft had room for ${fmt(c.room)} lb more` : `The aircraft had room for all ${fmt(c.requested)} lb`}, but your SimBrief airframe ${reg} caps cargo at <b class="num">${fmt(c.carried)} lb</b>. Raise its limit and generate again: about a minute.</p>
      ${c.still_short > 0 ? `<p>After the fix your plan carries <b class="num">${fmt(c.fits)} lb</b>. The last ${fmt(c.still_short)} lb still won't fit: your airframe weighs ${fmt(c.oew)} lb empty, heavier than PAC's figure, so it reaches its max zero fuel weight first. That's fine, and your release follows the plan.</p>` : ""}
      <ol><li>In SimBrief, open Saved Airframes, edit ${reg || "your airframe"} and set <b>Max Cargo Weight</b> to <b class="num">${fmt(c.suggest_max_cargo)}</b>${c.oew ? ` (max ZFW ${fmt(c.max_zfw)} − empty ${fmt(c.oew)})` : ""}.</li>
        <li>Save Airframe.</li><li>Press <b>Generate a new OFP</b> above. The new plan is imported automatically.</li></ol>
      <div class="row"><a class="btn small" href="https://dispatch.simbrief.com/airframes" target="_blank" rel="noopener">Open SimBrief airframes ↗</a>${pacOne ? `<button type="button" class="btn ghost small" data-sb-usepac>Plan with PAC's airframe instead</button>` : ""}</div>
      <small class="muted">Lowered the freight in SimBrief yourself? Then ignore this. The same check shows on <a href="#profile" data-sb-setup>My SimBrief setup</a>.</small></div>${how}</div>`;
}
function wireCapBox(root = document) {
  root.querySelectorAll("[data-sb-setup]").forEach(a => a.onclick = e => { e.preventDefault(); openSbSetup(); });
  root.querySelectorAll("[data-sb-usepac]").forEach(b => b.onclick = async () => {
    const mine = { ...myAirframes(S.aircraft) }; mine[planSim(S.aircraft)] = "";
    try {
      const r = await api("/api/my/airframes", { method: "POST", body: { type: S.aircraft, airframes: mine } });
      S.settings.simbrief_airframes = r.simbrief_airframes;
      toast("Your next plan for this type uses PAC's airframe. Press Generate a new OFP.", 7000);
      renderDossier();
    } catch (e) { toast(e.message); }
  });
}
function openSbSetup() { S.scrollSbSetup = true; show("profile"); }
function confirmCap(c, go) {
  const dlg = $("#zoneDlg");
  $("#zoneTitle").textContent = "Fly the lighter load?";
  $("#zoneBody").innerHTML = `<p style="margin:0">Your plan carries <b>${fmt(c.carried)} lb</b> of the <b>${fmt(c.requested)} lb</b> on your load sheet, because your SimBrief airframe caps cargo. Your release and pay follow the lighter plan.</p>
    <p class="muted" style="margin:0">Fixing it takes about a minute: set Max Cargo Weight to ${fmt(c.suggest_max_cargo)} in the airframe, save, and generate a new OFP${c.still_short > 0 ? `. It then carries ${fmt(c.fits)} lb, as much as the airframe's max zero fuel weight allows` : ""}.</p>
    <div class="row"><button class="btn" id="capFix">Fix it first</button><button class="btn ghost" id="capGo">Fly the lighter load</button></div>`;
  $("#capFix").onclick = () => dlg.close();
  dlg.querySelectorAll("[data-close]").forEach(b => b.onclick = () => dlg.close());
  $("#capGo").onclick = () => { dlg.close(); go(); };
  if (!dlg.open) dlg.showModal();
}
/* Automatic OFP: after "Open SimBrief", watch for the new plan and import it the moment it's generated */
function stopDossierWatch() { if (S.dWatch) clearTimeout(S.dWatch.timer); S.dWatch = null; }
function startDossierWatch() {
  if (!(S.settings.simbrief_username || S.settings.simbrief_userid) || !S.selected) return;
  stopDossierWatch();
  const w = S.dWatch = { since: Date.now() / 1000 - 60, sel: S.selected.id, until: Date.now() + 20 * 60e3, timer: null };
  const tick = async () => {
    if (S.dWatch !== w) return;
    if (S.selected?.id !== w.sel || Date.now() > w.until || S.booking || $("#view-missions").hidden) { stopDossierWatch(); if (!$("#view-missions").hidden) renderDossier(); return; }
    try {
      const r = await api("/api/ofp/import", { method: "POST", body: { mission_id: S.selected.id, demand_plan: S.selected.demand_plan, charter: S.selected.charter, aircraft: S.aircraft, airframe: S.airframe, sim: planSim(S.aircraft), show_discretionary: S.showDiscretionary?.[S.selected.id] === true, offload_units: S.offloadUnits?.[S.selected.id] || [], cargo_transfer_ids: planningCargoIds(S.selected), loadsheet_lbs: planPayload(S.selected, S.aircraft) } });
      const gen = Number(r.ofp?.generated || 0);
      if (S.dWatch === w && r.ofp && (!gen || gen >= w.since) && r.ofp.request_id !== S.ofp?.request_id) {
        const sw = ofpAircraft(r); S.ofp = r.ofp; S.ofpErrors = r.errors; S.ofpWarnings = r.warnings; stopDossierWatch(); renderDossier();
        toast(r.errors.length ? "Your SimBrief plan doesn't match this flight: " + r.errors[0] : sw ? `Your SimBrief plan arrived. Switched to the ${S.fleet[sw].name} to match it.` : "Your SimBrief plan arrived and was imported.");
        return;
      }
    } catch (e) { /* no plan yet: keep watching */ }
    if (S.dWatch === w) w.timer = setTimeout(tick, 15000);
  };
  w.timer = setTimeout(tick, 12000);
}
function ofpAircraft(r) {   // PAC switched to the type the SimBrief plan is for (one this flight allows): follow it
  if (!r.aircraft || r.aircraft === S.aircraft || !S.fleet[r.aircraft] || S.selected?.charter) return null;
  S.aircraft = r.aircraft; S.airframe = defaultAirframe(S.selected, r.aircraft); return r.aircraft;
}
/* One-click OFP through the SimBrief API: PAC's server signs the request (the key never reaches the browser), SimBrief's
   own window generates the plan, and when that window closes the plan is fetched by its id. */
function simbriefGenStop(closeWin) {
  const g = S.sbGen; if (!g) return;
  clearInterval(g.timer); if (closeWin && g.win && !g.win.closed) g.win.close();
  S.sbGen = null; if (S.selected) renderDossier();
}
async function simbriefGenerate(m) {
  simbriefGenStop(true);
  const win = window.open("about:blank", "SBworker", "width=600,height=315");   // opened on the click, so pop-up blockers allow it
  if (!win) { toast("Allow pop-ups for this site to generate the OFP, or use Open SimBrief yourself."); return; }
  const ac = m.charter ? m.aircraft[0] : S.aircraft;
  const q = new URL(simbriefUrl(m, ac)).searchParams;
  const ts = Math.round(Date.now() / 1000), out = (location.origin + "/").replace("http://", "");
  let sig;
  try { sig = await api("/api/simbrief/apicode", { method: "POST", body: { orig: q.get("orig"), dest: q.get("dest"), type: q.get("type"), timestamp: ts, outputpage: out } }); }
  catch (e) { win.close(); toast(e.message); return; }
  const f = document.createElement("form");
  f.method = "get"; f.action = "https://www.simbrief.com/ofp/ofp.loader.api.php"; f.target = "SBworker"; f.style.display = "none";
  const add = (k, v) => { const i = document.createElement("input"); i.type = "hidden"; i.name = k; i.value = v; f.append(i); };
  q.forEach((v, k) => add(k, v));
  add("apicode", sig.apicode); add("outputpage", out); add("timestamp", String(ts));
  document.body.append(f); f.submit(); f.remove();
  const g = S.sbGen = { win, id: sig.ofp_id, sel: m.id, started: Date.now(), timer: null };
  g.timer = setInterval(() => {
    if (S.sbGen !== g) return clearInterval(g.timer);
    if (Date.now() - g.started > 15 * 60e3) { simbriefGenStop(true); toast("SimBrief took too long. Try again, or use Open SimBrief yourself."); return; }
    if (!win.closed) return;
    clearInterval(g.timer); S.sbGen = null;
    if (S.selected?.id === g.sel) importGenerated(g.id, 0); else renderDossier();
  }, 600);
  S.planned = true; renderDossier();
}
async function importGenerated(id, tries) {   // the window can close a moment before SimBrief has saved the plan
  try {
    const r = await api("/api/ofp/import", { method: "POST", body: { mission_id: S.selected.id, demand_plan: S.selected.demand_plan, charter: S.selected.charter, aircraft: S.aircraft, airframe: S.airframe, sim: planSim(S.aircraft), show_discretionary: S.showDiscretionary?.[S.selected.id] === true, offload_units: S.offloadUnits?.[S.selected.id] || [], cargo_transfer_ids: planningCargoIds(S.selected), loadsheet_lbs: planPayload(S.selected, S.aircraft), ofp_id: id } });
    const sw = ofpAircraft(r); S.ofp = r.ofp; S.ofpErrors = r.errors; S.ofpWarnings = r.warnings; S.planned = true;
    renderDossier();
    toast(r.errors.length ? "Your SimBrief plan doesn't match this flight: " + r.errors[0] : sw ? `OFP generated and imported. Switched to the ${S.fleet[sw].name} to match it.` : "OFP generated and imported.");
  } catch (e) {
    if (tries < 3 && /hasn't finished/.test(e.message)) { setTimeout(() => importGenerated(id, tries + 1), 2500); return; }
    renderDossier(); toast(e.message);
  }
}
async function importOfp(raw, ofpId) {
  try {
    const r = await api("/api/ofp/import", { method: "POST", body: { mission_id: S.selected.id, demand_plan: S.selected.demand_plan, charter: S.selected.charter, aircraft: S.aircraft, airframe: S.airframe, sim: planSim(S.aircraft), show_discretionary: S.showDiscretionary?.[S.selected.id] === true, offload_units: S.offloadUnits?.[S.selected.id] || [], cargo_transfer_ids: planningCargoIds(S.selected), loadsheet_lbs: planPayload(S.selected, S.aircraft), raw, ofp_id: ofpId } });
    const sw = ofpAircraft(r); S.ofp = r.ofp; S.ofpErrors = r.errors; S.ofpWarnings = r.warnings; S.planned = true;
    renderDossier();
    toast(r.errors.length ? "Your SimBrief plan doesn't match this flight: " + r.errors[0] : sw ? `OFP imported. Switched to the ${S.fleet[sw].name} to match your plan.` : "OFP imported.");
  } catch (e) { toast(e.message); }
}
function roadFeederLabel(feeder) {
  if (!feeder) return "";
  const distance = feeder.distance_nm == null ? "" : `, ${fmt(feeder.distance_nm)} nm`;
  return `${feeder.destination} via ${feeder.via} — Road feeder${distance}`;
}

function roadFeederBadge(feeder) {
  if (!feeder) return "";
  const estimate = feeder.transit_min ? `Estimated ground allowance ${fmt(feeder.transit_min / 60)} hr` : "Authorized ground connection";
  return ` <span class="tag grey" title="${esc(estimate)}">${esc(roadFeederLabel(feeder))}</span>`;
}

async function requestMission(ofp, zoneAck = false, capAck = false, emptyAck = false) {
  if (!capAck && ofp?.airframe_check?.status === "capped") return confirmCap(ofp.airframe_check, () => requestMission(ofp, zoneAck, true, emptyAck));
  try {
    const mission = S.selected;
    if (mission.unified_persistent_cargo && planningCargoIds(mission) === undefined) {
      await ensureLoadsheet(mission);
      if (S.selected !== mission) return;
    }
    const load = S.lsCache?.[lsKey(mission)];
    const seed = load?.seed;
    if (load?.discretionary_review && S.discretionaryReview !== load.discretionary_review) {
      toast("Acknowledge the discretionary freight on the current load sheet before requesting this flight.");
      return;
    }
    try {
      const bringHomeInstance = S.selected.bring_home === true ? S.selected.bring_home_instance ?? null : undefined;
      const ferryInstance = S.selected.job_kind === "ferry" && !S.selected.heavy_check && !S.selected.bring_home ? S.selected.ferry_instance ?? null : undefined;
      S.booking = await api("/api/booking", { method: "POST", body: { mission_id: S.selected.id, soc_revision: (S.selected.soc || S.selected.soc_basic)?.rev, rotation_version: S.selected.soc_rotation?.version, reserve_rotation: S.reserveRotationFor === S.selected.id, programme_revision: S.selected.programme_revision, bring_home_instance: bringHomeInstance, ferry_instance: ferryInstance, demand_plan: S.selected.demand_plan, charter: S.selected.charter, aircraft: S.selected.charter ? S.selected.aircraft[0] : S.aircraft, ofp, airframe: S.airframe, manifest_seed: seed, zone_ack: zoneAck, confirm_empty: emptyAck, cargo_discretionary_review: load?.discretionary_review, cargo_discretionary_ack: !!load?.discretionary_review && load.discretionary_review === S.discretionaryReview, cargo_transfer_ids: planningCargoIds(S.selected), offload_units: S.offloadUnits?.[S.selected.id] || [] } });
      clearPlanningDraft();
    } catch (e) {
      if (e.data?.needs_zone_ack) return confirmZone(e.data.zone, () => requestMission(ofp, true, true, emptyAck));
      if (e.data?.needs_empty_cargo_confirmation) {
        if (window.confirm("Eligible freight is available. Request this flight without that freight?")) {
          return requestMission(ofp, zoneAck, true, true);
        }
        return;
      }
      throw e;
    }
    paintBid();
    refreshCore();
    toast(`${S.booking.flight_number} requested. Review and sign your dispatch release before starting ACARS.`);
    show("acars");
  } catch (e) { toast(e.message); }
}

function confirmZone(z, go) {
  const dlg = $("#zoneDlg");
  $("#zoneTitle").textContent = z.level === "restricted" ? "Restricted airspace" : "Caution area";
  $("#zoneBody").innerHTML = `${zoneNotice(z)}
    <label class="switch-row" style="margin:0"><input type="checkbox" id="zoneAck"><span>${z.level === "restricted"
      ? (z.restricted_airport ? "I understand this flight isn't authorized and won't be credited." : "I understand staff review this flight, and it's only credited if they accept it. I'll plan around the restricted airspace.")
      : "I understand the risks of flying into a caution area."}</span></label>
    <div class="row"><button class="btn" id="zoneGo" disabled>${z.level === "restricted" ? "Request anyway" : "Request flight"}</button><button class="btn ghost" data-close>Cancel</button></div>`;
  $("#zoneAck").onchange = e => { $("#zoneGo").disabled = !e.target.checked; };
  $("#zoneGo").onclick = () => { dlg.close(); go(); };
  dlg.querySelectorAll("[data-close]").forEach(b => b.onclick = () => dlg.close());
  if (!dlg.open) dlg.showModal();
}

function cargoExclusionDetails(exclusions = []) {
  if (!exclusions?.length) return "";
  const categories = {route:"Commercial routing incompatibility", connection:"Missing onward connection",
    detour:"Excessive routing detour", custody:"Cargo custody restriction", loading:"Aircraft loading restriction",
    contract:"Partner contractual restriction", integrity:"Manifest record needs review", restriction:"Cargo acceptance restriction"};
  const weighed = exclusions.filter(item => Number.isFinite(item.gross_weight_lbs));
  const pounds = weighed.reduce((sum, item) => sum + item.gross_weight_lbs, 0);
  const count = `${fmt(exclusions.length)} excluded ${exclusions.length === 1 ? "AWB" : "AWBs"}`;
  const weight = weighed.length ? ` · ${fmt(pounds)} lb${weighed.length < exclusions.length ? " recorded weight" : ""}` : "";
  const pageSize = 10, pages = Math.ceil(exclusions.length / pageSize);
  return `<details class="cargo-exclusions" data-excluded-freight>
    <summary><strong>Freight not compatible with this route</strong><span>${count}${weight}</span>
      <small>These shipments need a different onward service or must meet the listed restriction.</small></summary>
    <div class="table-wrap cargo-excluded-table" tabindex="0" role="region" aria-label="Excluded freight">
      <table class="staff-table"><thead><tr><th scope="col">AWB</th><th scope="col">Commodity</th>
      <th scope="col">Final destination</th><th scope="col">Weight</th><th scope="col">Exclusion reason</th></tr></thead>
      ${Array.from({length:pages}, (_, page) => `<tbody data-exclusion-page="${page + 1}" ${page ? "hidden" : ""}>${
        exclusions.slice(page * pageSize, (page + 1) * pageSize).map(item => `<tr>
          <th scope="row">${esc(item.awb)}</th><td>${esc(item.commodity || "—")}</td><td>${esc(item.destination || "—")}</td>
          <td>${Number.isFinite(item.gross_weight_lbs) ? fmt(item.gross_weight_lbs) + " lb" : "—"}</td>
          <td><strong>${esc(categories[item.category || item.kind] || categories.restriction)}</strong>
            <small>${esc(item.reason || "")}</small></td></tr>`).join("")}</tbody>`).join("")}
      </table></div>
    ${pages > 1 ? `<div class="staff-table-pages" data-exclusion-pager>
      <button type="button" class="btn ghost small" data-exclusion-step="-1" disabled>Previous excluded AWBs</button>
      <span role="status">Page 1 of ${pages}</span>
      <button type="button" class="btn ghost small" data-exclusion-step="1">Next excluded AWBs</button></div>` : ""}
  </details>`;
}

document.addEventListener("click", event => {
  const button = event.target.closest("[data-exclusion-step]");
  if (!button) return;
  const panel = button.closest("[data-excluded-freight]");
  const pages = [...panel.querySelectorAll("[data-exclusion-page]")];
  const page = pages.findIndex(body => !body.hidden) + Number(button.dataset.exclusionStep);
  pages.forEach((body, index) => body.hidden = index !== page);
  const pager = panel.querySelector("[data-exclusion-pager]");
  pager.querySelector('[role="status"]').textContent = `Page ${page + 1} of ${pages.length}`;
  const [previous, next] = pager.querySelectorAll("button");
  previous.disabled = page === 0;
  next.disabled = page === pages.length - 1;
  if (button.disabled) (previous.disabled ? next : previous).focus();
});
