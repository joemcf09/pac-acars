/* Staff personnel directory, Pilot Record and contextual account links. */
const PERSONNEL_API = "/api/staff/personnel";
const PILOT_ID_PATTERN = /^PAC[0-9]{4,}$/;
const PERSONNEL_SECTIONS = {
  overview: "Overview", flights: "Flight History", qualifications: "Qualifications",
  finance: "Finance", account: "Account Administration"
};
const staffReturnRoutes = /^(staff(?:\/[a-zA-Z][\w-]*(?:\?[^#]*)?)?|academy|commercial|operations|fleetmgr|hoppie)$/;
const personnelViewState = new Map();
let staffLinkScope, staffLinkObserver, staffLinkScheduled, staffLinkLookups;
let staffRecordHash;

function canOpenPilotRecord() {
  return hasGeneralStaff() || hasRoleGrant("personnel.pireps.audit");
}

function pilotRecordLocation(subject, {from, section, report} = {}) {
  const params = new URLSearchParams({pilot: subject});
  if (section && section !== "overview") params.set("section", section);
  if (report) params.set("report", report);
  if (from && staffReturnRoutes.test(from) && !from.startsWith("staff/pilot-record")) params.set("from", from);
  return "#staff/pilot-record?" + params;
}

function staffPilotLink(id, {at, subject, label = id, current = false} = {}) {
  const text = esc(label || "—");
  if (!PILOT_ID_PATTERN.test(String(id)) || !canOpenPilotRecord()) return text;
  if (subject) return `<a class="staff-pilot-link" href="${esc(pilotRecordLocation(subject, {from: location.hash.slice(1)}))}">${text}</a>`;
  const when = typeof at === "number" ? at : Number(at) || Date.parse(at) / 1000;
  const reference = id + (current ? "@current" : Number.isFinite(when) && when > 0 ? "@" + when : "");
  return `<span data-staff-pilot="${esc(reference)}">${text}</span>`;
}

function watchStaffPilotLinks(root) {
  staffLinkObserver?.disconnect();
  if (!root || !canOpenPilotRecord()) return;
  const scope = staffLinkScope = {root, auth: staffNotificationIdentity()};
  staffLinkLookups = new Map();
  const refresh = () => {
    if (staffLinkScheduled === scope) return;
    staffLinkScheduled = scope;
    queueMicrotask(async () => {
      if (staffLinkScheduled === scope) staffLinkScheduled = undefined;
      if (staffLinkScope !== scope || !root.isConnected || staffNotificationIdentity() !== scope.auth) return;
      const elements = [...root.querySelectorAll("[data-staff-pilot]")];
      const ids = [...new Set(elements.map(element => element.dataset.staffPilot))].filter(id => !staffLinkLookups.has(id));
      for (let index = 0; index < ids.length; index += 150) {
        const batch = ids.slice(index, index + 150);
        const params = new URLSearchParams(batch.map(id => ["id", id]));
        batch.forEach(id => staffLinkLookups.set(id, null));
        try {
          const {pilots} = await api(PERSONNEL_API + "/links?" + params);
          if (staffLinkScope !== scope || staffNotificationIdentity() !== scope.auth) return;
          for (const [id, data] of Object.entries(pilots)) staffLinkLookups.set(id, data);
        } catch (_) { /* Keep the human-readable reference. */ }
      }
      for (const element of root.querySelectorAll("[data-staff-pilot]")) {
        const subject = staffLinkLookups.get(element.dataset.staffPilot);
        if (!subject) continue;
        const link = document.createElement("a");
        link.className = "staff-pilot-link";
        link.href = pilotRecordLocation(subject, {from: location.hash.slice(1)});
        link.textContent = element.textContent;
        element.replaceWith(link);
      }
    });
  };
  staffLinkObserver = new MutationObserver(refresh);
  staffLinkObserver.observe(root, {childList: true, subtree: true});
  refresh();
}

function personnelState(key, defaults) {
  const identity = staffNotificationIdentity();
  const scoped = identity + ":" + key;
  if (!personnelViewState.has(scoped)) personnelViewState.set(scoped, defaults);
  return personnelViewState.get(scoped);
}

document.addEventListener("click", event => {
  const link = event.target.closest("a.staff-pilot-link");
  if (!link || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  personnelState("return:" + location.hash, {}).scroll = scrollY;
  link.closest("dialog")?.close();
  event.stopPropagation();
}, true);

function restorePersonnelOrigin() {
  const {scroll} = personnelState("return:" + location.hash, {});
  if (scroll) requestAnimationFrame(() => scrollTo({top: scroll}));
}

function rosterValue(value) { return value === null || value === undefined || value === "" ? "—" : esc(value); }

function personnelDate(value) { return value ? aviation.stamp(value) : "—"; }

function personnelOptions(values, label = "Any") {
  return `<option value="">${esc(label)}</option>` + values.map(value =>
    `<option value="${esc(value)}">${esc(value)}</option>`).join("");
}

function personnelPager(state, total, label) {
  const pages = Math.max(1, Math.ceil(total / state.size));
  return `<div class="staff-table-pages personnel-pages">
    <p role="status">${total} ${esc(label)} · Page ${state.page} of ${pages}</p>
    <label>Per page <select data-personnel-size aria-label="${esc(label)} per page">${[25, 50, 100].map(size =>
      `<option ${state.size === size ? "selected" : ""}>${size}</option>`).join("")}</select></label>
    <button class="btn ghost small" data-personnel-page="${state.page - 1}" ${state.page === 1 ? "disabled" : ""}>Previous</button>
    <button class="btn ghost small" data-personnel-page="${state.page + 1}" ${state.page === pages ? "disabled" : ""}>Next</button>
  </div>`;
}

function bindPersonnelPager(root, state, paint) {
  root.querySelector("[data-personnel-size]").onchange = event => {
    state.size = +event.target.value;
    state.page = 1;
    paint();
  };
  root.querySelectorAll("[data-personnel-page]").forEach(button => button.onclick = () => {
    state.page = +button.dataset.personnelPage;
    paint();
  });
}

function personnelHeading(title, key, state) {
  const attributes = state.sort === key ? ` aria-sort="${state.direction === "asc" ? "ascending" : "descending"}"` : "";
  return `<th scope="col"${attributes}><button type="button" data-personnel-sort="${key}">${esc(title)}${state.sort === key ?
    ` <span aria-hidden="true">${state.direction === "asc" ? "↑" : "↓"}</span>` : ""}</button></th>`;
}

function bindPersonnelSort(root, state, paint) {
  root.querySelectorAll("[data-personnel-sort]").forEach(button => button.onclick = () => {
    const key = button.dataset.personnelSort;
    state.direction = key === state.sort && state.direction === "asc" ? "desc" : "asc";
    state.sort = key;
    state.page = 1;
    paint();
  });
}

async function staffRoster() {
  const host = $("#staffBody");
  host.innerHTML = '<p role="status" class="muted">Loading Pilot Roster…</p>';
  const {pilots, export: csv} = await api(PERSONNEL_API + "/directory");
  if (!host.isConnected) return;
  const state = personnelState("roster", {search: "", hub: "", rank: "", status: "", assignment: "", network: "",
    sort: "id", direction: "asc", page: 1, size: 25});
  const list = (key) => [...new Set(pilots.map(p => p[key]).filter(Boolean))].sort();
  const active = pilots.filter(p => p.status === "Active");
  const missing = active.filter(p => !p.vatsim_linked).length;
  const statuses = list("status");
  host.innerHTML = `<section class="personnel">
    <div class="row personnel-toolbar"><h2>Pilot Roster</h2>
      ${csv ? '<a class="btn ghost small" href="/api/staff/roster.csv" download>Download Audit Roster (CSV)</a>' : ""}
    </div>
    <div class="row personnel-counts"><span><b>${pilots.length}</b> total</span>
      ${statuses.map(status => `<span><b>${pilots.filter(p => p.status === status).length}</b> ${esc(status.toLowerCase())}</span>`).join("")}
    </div>
    ${missing ? `<p class="notice"><button type="button" class="btn ghost small" data-missing-vatsim>${missing} active ${missing === 1 ? "pilot has" : "pilots have"} no VATSIM CID</button> Pilots can add their CID in Settings.</p>`
      : '<p class="muted">Every active pilot has a VATSIM CID on file.</p>'}
    <form class="personnel-filters" autocomplete="off" aria-label="Roster filters">
      <label>Search pilots<input type="search" name="search" placeholder="Name or pilot ID"></label>
      <label>Hub<select name="hub" aria-label="Hub">${personnelOptions(list("hub"), "All hubs")}</select></label>
      <label>Rank<select name="rank" aria-label="Rank">${personnelOptions(list("rank"), "All ranks")}</select></label>
      <label>Status<select name="status" aria-label="Status">${personnelOptions(statuses, "All statuses")}</select></label>
      <label>Staff assignment<select name="assignment" aria-label="Staff assignment"><option value="">Any</option><option value="staff">Staff assigned</option><option value="none">No Staff assignment</option></select></label>
      <label>Network identifiers<select name="network" aria-label="Network identifiers"><option value="">Any</option><option value="vatsim">Missing VATSIM CID</option><option value="ivao">Missing IVAO ID</option></select></label>
      <button type="reset" class="btn ghost small">Clear filters</button>
    </form>
    <div data-personnel-results></div></section>`;
  const form = host.querySelector("form");
  const filters = ["search", "hub", "rank", "status", "assignment", "network"];
  for (const key of filters) form.elements[key].value = state[key];
  const paint = () => {
    const term = state.search.trim().toLocaleLowerCase();
    const rows = pilots.filter(p => (!term || [p.id, p.name].some(v => (v || "").toLocaleLowerCase().includes(term))) &&
      (!state.hub || p.hub === state.hub) && (!state.rank || p.rank === state.rank) && (!state.status || p.status === state.status) &&
      (!state.assignment || !!p.staff_assignment === (state.assignment === "staff")) &&
      (!state.network || !p[state.network + "_linked"]));
    rows.sort((a, b) => {
      const x = a[state.sort], y = b[state.sort];
      const comparison = typeof x === "number" && typeof y === "number" ? x - y : String(x ?? "").localeCompare(String(y ?? ""));
      return comparison * (state.direction === "asc" ? 1 : -1) || a.id.localeCompare(b.id);
    });
    state.page = Math.min(state.page, Math.max(1, Math.ceil(rows.length / state.size)));
    const start = (state.page - 1) * state.size;
    const headings = [["Pilot", "id"], ["Rank", "rank"], ["Hub", "hub"], ["Hours", "hours"], ["Flights", "flights"],
      ["Average score", "avg_score"], ["Status", "status"]];
    const result = host.querySelector("[data-personnel-results]");
    result.innerHTML = `<div class="table-wrap personnel-table" role="region" aria-label="Pilot directory" tabindex="0">
      <table class="staff-table"><thead><tr>${headings.map(([title, key]) => personnelHeading(title, key, state)).join("")}</tr></thead>
      <tbody>${rows.slice(start, start + state.size).map(p => `<tr><td><b>${esc(p.name || p.id)}</b>
        <small>${staffPilotLink(p.id, {subject: p.subject})}${p.staff ? ' <span class="tag dark">Site Administrator</span>' :
          p.staff_assignment ? ' <span class="tag dark">Staff</span>' : ""}</small></td>
        <td>${rosterValue(p.rank)}</td><td>${rosterValue(p.hub)}</td><td>${esch(p.hours)}</td><td>${p.flights}</td>
        <td>${rosterValue(p.avg_score)}</td><td>${rosterValue(p.status)}</td></tr>`).join("") ||
        '<tr><td colspan="7" class="empty">No pilots match these filters.</td></tr>'}</tbody></table></div>
      ${personnelPager(state, rows.length, "pilots")}`;
    bindPersonnelSort(result, state, paint);
    bindPersonnelPager(result, state, paint);
  };
  const applyFilters = () => {
    for (const key of filters) state[key] = form.elements[key].value;
    state.page = 1;
    paint();
  };
  form.addEventListener("input", applyFilters);
  form.onsubmit = event => event.preventDefault();
  form.onreset = event => {
    event.preventDefault();
    for (const key of filters) form.elements[key].value = "";
    applyFilters();
  };
  host.querySelector("[data-missing-vatsim]")?.addEventListener("click", () => {
    form.elements.status.value = "Active";
    form.elements.network.value = "vatsim";
    applyFilters();
    form.elements.network.focus();
  });
  paint();
}

function staffRecordCanLeave(next) {
  const form = document.querySelector("#staffBody [data-personnel-dirty]");
  if (!form || !staffRecordHash || next === staffRecordHash) return true;
  return confirm("Leave this Pilot Record without saving your changes?");
}

window.addEventListener("beforeunload", event => {
  if (!$("#view-staff").hidden && document.querySelector("#staffBody [data-personnel-dirty]")) {
    event.preventDefault();
    event.returnValue = "";
  }
});

function personnelForm(form, save) {
  const initial = new FormData(form);
  const stamp = data => JSON.stringify([...data]);
  form.addEventListener("input", () => form.toggleAttribute("data-personnel-dirty", stamp(initial) !== stamp(new FormData(form))));
  form.onsubmit = async event => {
    event.preventDefault();
    const button = event.submitter;
    button.disabled = true;
    try {
      if (await save(new FormData(form)) === false) return;
      form.removeAttribute("data-personnel-dirty");
      toast("Pilot Record updated.");
      if (form.isConnected) staffPilotRecord();
    } catch (error) { toast(error.message); }
    finally { button.disabled = false; }
  };
}

function personnelHeaders(subject) {
  return subject ? {"Content-Type": "application/json", "X-PAC-Pilot-Record": subject} : {"Content-Type": "application/json"};
}

function personnelFields(fields) {
  return `<dl class="personnel-fields">${fields.map(([label, value]) =>
    `<div><dt>${esc(label)}</dt><dd>${rosterValue(value)}</dd></div>`).join("")}</dl>`;
}

function editPilot(body, pilot, subject, markup, translate = values => values) {
  body.insertAdjacentHTML("beforeend", `<form class="personnel-filters"><fieldset><legend>Edit pilot details</legend>
    ${markup}<button class="btn small" type="submit">Save</button></fieldset></form>`);
  personnelForm(body.querySelector("form"), async fields => {
    await api("/api/staff/roster/" + encodeURIComponent(pilot.id), {
      method: "POST", headers: personnelHeaders(subject), body: translate(Object.fromEntries(fields))
    });
    refreshStaffNotifications(true);
    refreshCore();
  });
}

function personnelChoice(name, title, values, current, optional) {
  return `<label>${esc(title)}<select name="${name}" aria-label="${esc(title)}">${optional ? `<option value="">${esc(optional)}</option>` : ""}
    ${values.map(value => `<option value="${esc(value)}" ${value === current ? "selected" : ""}>${esc(value)}</option>`).join("")}</select></label>`;
}

async function staffPilotRecord() {
  const host = $("#staffBody");
  const route = location.hash;
  staffRecordHash = route;
  const params = new URLSearchParams(route.split("?")[1]);
  const subject = params.get("pilot"), section = params.get("section") || "overview", report = params.get("report");
  const referrer = params.get("from");
  const from = referrer && staffReturnRoutes.test(referrer) && !referrer.startsWith("staff/pilot-record") ? referrer : "staff/roster";
  const base = PERSONNEL_API + "/record/" + encodeURIComponent(subject || "");
  const url = (next, id) => pilotRecordLocation(subject, {section: next, from, report: id});
  const back = `<a data-personnel-return href="#${esc(from)}">← ${from === "staff/roster" ? "Pilot Roster" : "Return to previous Staff page"}</a>`;
  host.innerHTML = back + '<p role="status" class="muted">Loading Pilot Record…</p>';
  try {
    if (!/^[a-f0-9]{32}$/.test(subject || "")) throw new Error("Pilot Record unavailable.");
    const profile = await api(base);
    if (location.hash !== route || !host.isConnected) return;
    const p = profile.pilot;
    const nav = profile.sections.map(key => `<a class="btn ${key === section ? "" : "ghost"} small" href="${esc(url(key))}" ${key === section ? 'aria-current="page"' : ""}>${esc(PERSONNEL_SECTIONS[key])}</a>`).join("");
    host.innerHTML = `<article class="personnel"><div class="row personnel-toolbar">${back}
      ${profile.support ? `<a href="#staff/support?pilot=${encodeURIComponent(p.id)}">Pilot Support View</a>` : ""}</div>
      <h2>${esc(p.name || p.id)} <small class="muted">${esc(p.id)}</small></h2>
      <p class="muted">${[p.rank,p.hub,p.status,p.staff ? "Site Administrator" : ""].filter(Boolean).map(esc).join(" · ")}</p>
      <nav class="personnel-tabs row" aria-label="Pilot Record sections">${nav}</nav>
      <section data-personnel-section><h3>${esc(PERSONNEL_SECTIONS[section] || "Pilot Record")}</h3></section></article>`;
    const panel = host.querySelector("[data-personnel-section]");
    if (!profile.sections.includes(section)) {
      panel.innerHTML += '<p role="alert">That section requires additional Staff authority.</p>';
      return;
    }
    if (section === "overview") {
      panel.innerHTML += personnelFields([
        ["Pilot ID", p.id], ["Email", p.email], ["Home hub", p.hub], ["Secondary base", p.secondary_base], ["Current location", p.location],
        ["VATSIM CID", p.vatsim_cid], ["IVAO ID", p.ivao_vid], ["Joined", personnelDate(p.joined)],
        ["Flight hours", esch(p.hours)], ["Flights", p.flights], ["Average score", p.avg_score],
        ["Last recorded flight", personnelDate(p.last_flight)], ["Staff appointments", p.appointments?.join(", ")]
      ].filter(([label, value]) => value !== undefined));
      if (profile.manage) editPilot(panel, p, subject, personnelChoice("hub", "Home hub", Object.keys(S.hubs || {}), p.hub));
    }
    else if (section === "flights") {
      if (report) await staffPirepAudit(panel, base, report, url("flights"), profile.manage);
      else await staffPilotFlights(panel, base, subject, url);
    } else if (section === "finance") {
      if (profile.manage) await staffPilotWallet(panel, base, p, subject);
      else {
        const {balance} = await api(base + "/finance");
        if (panel.isConnected) panel.innerHTML += personnelFields([["Wallet balance", money(balance, true)]]);
      }
    } else {
      const data = await api(base + "/" + section);
      if (!panel.isConnected) return;
      if (section === "qualifications") paintPilotQualifications(panel, p, subject, data, profile.manage);
      else paintPilotAccount(panel, p, subject, data);
    }
  } catch (error) {
    if (location.hash === route && host.isConnected) host.innerHTML = back + `<p role="alert" class="notice">${esc(error.message)}</p>`;
  }
}

function paintPilotQualifications(panel, pilot, subject, data, manage) {
  panel.innerHTML += personnelFields([["Earned rank", data.earned_rank], ["Appointed rank", data.appointed_rank],
    ["Checkride", data.checkride], ["Transfer hours", esch(data.transfer_hours)], ["PRA authorization", data.pra ? "Yes" : "No"]]);
  const ratings = Object.entries(data.ratings || {});
  if (ratings.length) panel.insertAdjacentHTML("beforeend", "<h4>Aircraft ratings</h4>" +
    personnelFields(ratings.map(([family, rating]) => [family, rating.source])));
  panel.insertAdjacentHTML("beforeend", '<p class="row"><a href="#staff/transfers">Transfer Hours</a>' +
    (hasCap("academy") ? ' <a href="#academy">Academy Desk</a>' : '') + '</p>');
  if (!manage) return;
  panel.insertAdjacentHTML("beforeend", '<button type="button" class="btn ghost small" data-pilot-ratings>Manage type ratings</button>');
  panel.querySelector("[data-pilot-ratings]").onclick = () => staffRatings(pilot.id, subject);
  editPilot(panel, pilot, subject,
    personnelChoice("checkride", "Checkride", ["Pending", "Passed", "Waived"], data.checkride) +
    personnelChoice("rank_override", "Appointed rank", (S.ranks || []).map(rank => rank.name), data.rank_override, "Earned by flying") +
    `<label>Transfer hours<input type="number" min="0" step="0.1" name="transfer_hours" value="${data.transfer_hours || 0}"></label>
      <label class="personnel-checkbox"><input type="checkbox" name="pra" ${data.pra ? "checked" : ""}> PRA authorization</label>
      <p class="muted">Use transfer hours here for corrections. Review new requests in Transfer Hours.</p>`,
    fields => ({...fields, pra: fields.pra === "on"}));
}

function paintPilotAccount(panel, pilot, subject, data) {
  panel.innerHTML += personnelFields([["Account status", data.status]]);
  const statuses = ["Active", "On leave", "Inactive"];
  editPilot(panel, pilot, subject, personnelChoice("status", "Status",
    statuses.includes(data.status) ? statuses : [data.status, ...statuses], data.status));
  panel.insertAdjacentHTML("beforeend", `<div class="row personnel-actions">
    <button class="btn ghost small" type="button" data-pilot-signin>Sign-in link</button>
    <button class="btn ghost small" type="button" data-pilot-letter>Letter</button></div>
    ${data.self_account ? "" : '<section class="notice personnel-danger"><h4>Remove account</h4><button class="btn ghost small danger" type="button" data-pilot-remove>Remove this pilot</button></section>'}`);
  panel.querySelector("[data-pilot-signin]").onclick = () => showSigninLink(pilot.id, subject);
  panel.querySelector("[data-pilot-letter]").onclick = () => openLetter("reminder", {pid: pilot.id, subject});
  panel.querySelector("[data-pilot-remove]")?.addEventListener("click", () => removePilot(pilot.id, subject, pilot.name));
}

async function staffPilotWallet(panel, base, pilot, subject) {
  const state = personnelState(subject + ":wallet", {page: 1, size: 25});
  panel.insertAdjacentHTML("beforeend", `<div data-wallet-results></div>
    <form class="personnel-filters"><fieldset><legend>Adjust wallet</legend>
      <label>Wallet adjustment<input required type="number" name="amount" step="0.01" placeholder="±$"></label>
      <button class="btn ghost small" type="submit">Adjust</button></fieldset></form>`);
  const results = panel.querySelector("[data-wallet-results]");
  const paint = async () => {
    try {
      const data = await api(base + "/finance?" + new URLSearchParams(state));
      if (!results.isConnected) return;
      state.page = data.page;
      results.innerHTML = personnelFields([["Wallet balance", money(data.balance, true)]]) +
        `<div class="table-wrap personnel-table" role="region" aria-label="Wallet transactions" tabindex="0"><table class="staff-table">
        <thead><tr><th>Date</th><th>Type</th><th>Amount</th><th>Description</th></tr></thead>
        <tbody>${data.rows.map(row => `<tr><td>${personnelDate(row.time)}</td><td>${esc(row.kind)}</td>
          <td>${money(row.amount, true)}</td><td>${esc(row.description || "—")}${row.pirep_id ?
            ` · <a href="${esc(pilotRecordLocation(subject, {section:"flights", report:row.pirep_id, from:"staff/roster"}))}">PIREP #${row.pirep_id}</a>` : ""}</td></tr>`).join("") ||
          '<tr><td colspan="4" class="empty">No recorded wallet transactions.</td></tr>'}</tbody></table></div>
        ${personnelPager(state, data.total, "transactions")}`;
      bindPersonnelPager(results, state, paint);
    } catch (error) { if (results.isConnected) results.textContent = error.message; }
  };
  personnelForm(panel.querySelector("form"), async fields => {
    const amount = Number(fields.get("amount"));
    if (!amount) throw new Error("Enter an amount, negative to deduct.");
    if (!confirm(`Adjust ${pilot.id}'s wallet by ${money(amount, true)}?`)) return false;
    await api("/api/staff/wallet/" + pilot.id, {method:"POST", headers:personnelHeaders(subject),
      body:{amount, note:amount > 0 ? "Staff advance / bonus" : "Staff deduction"}});
    loadMe();
  });
  await paint();
}

async function staffPilotFlights(panel, base, subject, url) {
  const state = personnelState(subject + ":flights", {page: 1, size: 25, sort: "filed_at", direction: "desc", filters: {}});
  const fields = [["start","From","date"],["end","Through","date"],["flight","Flight number","text"],["dep","Departure","text"],
    ["arr","Arrival","text"],["aircraft","Aircraft type","text"],["registration","Registration","text"],
    ["min_score","Minimum score","number"],["max_score","Maximum score","number"]];
  panel.insertAdjacentHTML("beforeend", `<form class="personnel-filters" aria-label="Flight history filters">
    ${fields.map(([key, label, type]) => `<label>${label}<input name="${key}" type="${type}" ${type === "number" ?
      'min="0" max="100"' : 'maxlength="32"'}></label>`).join("")}
    <label>PIREP status<select name="status" aria-label="PIREP status">${personnelOptions(["Pending","Accepted","Rejected"])}</select></label>
    <label>Source<input name="source" type="text" placeholder="Manual or ACARS source" maxlength="32"></label>
    <button class="btn small" type="submit">Apply filters</button><button class="btn ghost small" type="reset">Clear filters</button>
    </form><div data-flight-results><p role="status">Loading flight history…</p></div>`);
  const form = panel.querySelector("form");
  for (const [key,value] of Object.entries(state.filters)) form.elements[key].value = value;
  const results = panel.querySelector("[data-flight-results]");
  let visit = 0;
  const paint = async () => {
    const request = ++visit;
    try {
      const {filters, ...pagination} = state;
      const args = new URLSearchParams({...pagination, ...filters});
      const data = await api(base + "/flights?" + args);
      if (!results.isConnected || request !== visit) return;
      state.page = data.page;
      results.innerHTML = `<div class="table-wrap personnel-table" role="region" aria-label="Pilot flight history" tabindex="0">
        <table class="staff-table"><thead><tr>
          ${personnelHeading("Date","filed_at",state)}${personnelHeading("Flight","flight_number",state)}
          <th>Route</th>${personnelHeading("Aircraft","aircraft",state)}${personnelHeading("Block","block_min",state)}
          <th>Cargo</th>${personnelHeading("Score","score",state)}${personnelHeading("Review","review_status",state)}
        </tr></thead><tbody>${data.rows.map(flight => `<tr><td>${personnelDate(flight.filed_at)}</td>
          <td><a href="${esc(url("flights",flight.id))}">${rosterValue(flight.flight_number || "#" + flight.id)}</a>
            <small>${rosterValue(flight.source)}</small></td>
          <td>${rosterValue(flight.dep)} → ${rosterValue(flight.arr)}</td>
          <td>${rosterValue(flight.aircraft)}<small>${rosterValue(flight.registration || flight.airframe)}</small></td>
          <td>${flight.block_min == null ? "—" : hm(flight.block_min)}</td>
          <td>${flight.payload_lbs == null ? "—" : fmt(flight.payload_lbs) + " lb"}</td>
          <td>${rosterValue(flight.score)}</td><td>${rosterValue(flight.review_status)}<small>${rosterValue(flight.status)}</small></td></tr>`).join("") ||
          '<tr><td colspan="8" class="empty">No flights match these filters.</td></tr>'}</tbody></table></div>
        ${personnelPager(state, data.total, "flight reports")}`;
      bindPersonnelSort(results, state, paint);
      bindPersonnelPager(results, state, paint);
    } catch (error) {
      if (results.isConnected && request === visit) results.innerHTML = `<p role="alert">${esc(error.message)}</p>`;
    }
  };
  form.onsubmit = event => {
    event.preventDefault();
    state.filters = Object.fromEntries(new FormData(form));
    state.page = 1;
    paint();
  };
  form.onreset = () => {
    state.filters = {};
    state.page = 1;
    paint();
  };
  await paint();
}

function personnelRecordedList(items, render) {
  return items?.length ? "<ul>" + items.map(item => `<li>${render(item)}</li>`).join("") + "</ul>"
    : '<p class="muted">No information was recorded.</p>';
}

async function staffPirepAudit(panel, base, report, returnHref, reviewAccess) {
  if (!/^\d+$/.test(report)) throw new Error("Flight report unavailable.");
  const d = await api(base + "/flights/" + report);
  if (!panel.isConnected) return;
  const r = d.recorded, plan = d.plan;
  const time = (key) => r.oooi?.[key] ? personnelDate(r.oooi[key]) : "—";
  const section = (heading, html) => `<section class="card personnel-audit-card"><h4>${heading}</h4>${html}</section>`;
  const track = (r.track || []).filter(point => Array.isArray(point) && Number.isFinite(point[0]) && Number.isFinite(point[1]));
  const currency = amount => typeof amount === "number" ? money(amount, true) : undefined;
  const allocation = d.cargo_allocation;
  panel.innerHTML = `<p><a href="${esc(returnHref)}">← Flight History</a></p>
    <h3>PIREP audit · ${esc(d.flight_number || "#" + report)}</h3>
    <p class="muted">${esc(d.source || "Source unavailable")} · ${personnelDate(d.filed_at)} · ${esc(d.review_status || "Review status unavailable")}</p>
    <div class="personnel-audit-grid">
    ${section("Flight details", personnelFields([["Report ID", report], ["Departure",d.dep],["Arrival",d.arr],["Planned arrival",d.planned_arr],
      ["Aircraft",d.aircraft],["Registration",d.registration || d.airframe],["Flight outcome",d.status],
      ["Block time",d.block_min == null ? undefined : hm(d.block_min)],["Flight time",d.flight_min == null ? undefined : hm(d.flight_min)],
      ["Distance",d.distance_nm == null ? undefined : fmt(d.distance_nm) + " NM"],["Recorded fuel burn",d.fuel_used_lbs == null ?
        undefined : fmt(d.fuel_used_lbs) + " lb"],["Filed route",plan.route],["Alternate",plan.alternate],
      ["Planned block",plan.est_block_min == null ? undefined : hm(plan.est_block_min)],
      ["Manual departure",d.manual?.departed ? personnelDate(d.manual.departed) : undefined]]))}
    ${section("ACARS and scoring", personnelFields([["Out",time("out")],["Off",time("off")],["On",time("on")],["In",time("in")],
      ["Score",d.score],["Grade",d.grade],["Landing rate",d.landing_rate],["Landing G",d.landing_g]]) +
      '<h5>Recorded events</h5>' + personnelRecordedList(r.events, event => `${event.t ? personnelDate(event.t) + " · " : ""}${esc(event.text || event.kind || "")}`) +
      (r.timeline?.length ? '<details><summary>Recorded phase log</summary>' + personnelRecordedList(r.timeline, item =>
        `${personnelDate(item.t)} · ${esc(item.phase || "")}`) + '</details>' : '') +
      '<h5>Score breakdown and warnings</h5>' + personnelRecordedList([...(r.breakdown || []), ...(d.flags || [])], line =>
        Array.isArray(line) ? `${esc(line[0])} · ${esc(line[1])}` : esc(typeof line === "string" ? line : line.text || line.kind || "")))}
    ${section("Cargo records", personnelFields([["Recorded cargo weight",d.payload_lbs == null ? undefined : fmt(d.payload_lbs) + " lb"]]) +
      "<h5>Filed manifest</h5>" + personnelRecordedList(d.manifest, item => [item.awb,item.description || item.desc || item.commodity,
        item.gross_weight_lbs || item.lb ? (item.gross_weight_lbs || item.lb) + " lb" : "",item.destination].filter(Boolean).map(esc).join(" · ")) +
      "<h5>Recorded movements</h5>" + personnelRecordedList(d.movements, item => `${esc(item.awb)} · ${personnelDate(item.event_time)} ·
        ${esc(item.event_type.replaceAll("_"," "))} · ${rosterValue(item.from_station)} → ${rosterValue(item.to_station)} · ${rosterValue(item.status)}`))}
    ${section("Review history", personnelFields([["Review status",d.review_status],
      ["Review timestamp",personnelDate(d.reviewed_at)],["Review notes",d.review_note],["Filed remarks",d.remarks],
      ["Manual evidence note",d.manual?.evidence_note]]) +
      (d.reviewer ? `<p>Recorded reviewer · ${staffPilotLink(d.reviewer, {at:d.reviewed_at})}</p>` : '') +
      (reviewAccess && d.manual?.has_screenshot ? `<p><a href="/api/manual-pireps/${report}/evidence" target="_blank" rel="noopener">Open filed evidence</a></p>` : '') +
      (reviewAccess && d.review_status === "Pending" ? '<p><a href="#staff/reviews">Open active PIREP Review queue</a></p>' : ""))}
    ${d.financial ? section("Recorded financials", personnelFields([
      ["Revenue",currency(d.financial.revenue)],["Operating costs",currency(d.financial.cost ?? d.financial.total_cost ?? d.financial.operating_cost)],
      ["Fuel cost",currency(d.financial.fuel_cost ?? d.financial.costs?.fuel)],["Profit",currency(d.financial.profit)],
      ["Cargo revenue",currency(allocation?.revenue_cents != null ? allocation.revenue_cents / 100 : d.financial.cargo_revenue)],
      ["Cargo settlement status",d.settlement.status]]) + "<h5>Wallet entries tied to this PIREP</h5>" +
      personnelRecordedList(d.compensation, item => `${personnelDate(item.time)} · ${esc(item.kind)} · ${esc(money(item.amount,true))} · ${esc(item.description || "")}`) +
      (allocation?.items?.length ? '<details><summary>Retained AWB settlement</summary>' + personnelRecordedList(allocation.items, item =>
        [item.awb, currency(item.amount_cents == null ? undefined : item.amount_cents / 100), item.status, item.reason].filter(Boolean).map(esc).join(" · ")) + '</details>' : '')) : ""}
    </div>
    <section class="card personnel-audit-card"><h4>Recorded track</h4>${track.length > 1 ?
      '<div class="personnel-track" role="region" aria-label="Flight track" tabindex="0"></div>' :
      '<p class="muted">No flight track was recorded.</p>'}</section>`;
  if (track.length > 1 && typeof L !== "undefined") {
    const {map} = makeBaseMap(panel.querySelector(".personnel-track"), {theme:document.documentElement.dataset.theme, style:"offline"});
    const points = track.map(([lat,lon]) => [lat,lon]);
    const line = L.polyline(points, {color:"#bc242c", weight: 3}).addTo(map);
    map.fitBounds(line.getBounds(), {maxZoom: 11, padding:[20,20]});
    const observer = new ResizeObserver(() => map.invalidateSize());
    observer.observe(panel);
    const cleanup = new MutationObserver(() => {
      if (!panel.isConnected) { observer.disconnect(); removeMap(map); cleanup.disconnect(); }
    });
    cleanup.observe($("#staffRoot"), {childList:true, subtree:true});
  }
}


// The original Otto table keeps the dispatcher next to the release details.
function linkLegacyOttoDispatchers(table, flights) {
  for (const details of table?.querySelectorAll("tbody [data-record]") || []) {
    const flight = flights[Number(details.dataset.record)];
    const cells = details.closest("tr").cells;
    cells[cells.length - 2].innerHTML = staffPilotLink(flight.actor, {at: flight.committed_at});
  }
}
