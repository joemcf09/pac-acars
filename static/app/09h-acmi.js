/* Staff ACMI Contracts */
const acmiEndpoint = "/api/staff/acmi";
const acmiCosts = {fuel: "Fuel", landing_fees: "Landing fees", handling: "Handling", navigation: "Navigation"};
const acmiDays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const acmiStatuses = {draft: "Draft proposal", awarded: "Awarded contract", positioning: "Positioning", active: "Active",
  suspended: "Suspended", draining: "Draining", completed: "Completed", terminated: "Terminated"};
const acmiServices = {
  fixed_timetable: ["Fixed Timetable", "Use Advanced SOC drafts for operating days, departure times and dated sectors."],
  flexible_frequency: ["Flexible Frequency", "Prepare an agreed number of services in a UTC day, week or month. Basic SOC routes can supply route definitions."],
  on_demand: ["On Demand", "Prepare individual assignments. Link an Advanced one-time schedule when a departure time is required."]
};
const acmiAircraft = {
  dedicated: ["Dedicated Aircraft", "Approve one or two aircraft for the contract."],
  shared_fleet: ["Shared Fleet", "Use available, compatible company aircraft for contracted transportation."]
};
const acmiUnits = {sector: "One-way sector", round_trip: "Round trip", sequence: "Multi-sector sequence"};
const acmiPeriods = {daily: "day", weekly: "week", monthly: "month"};
const acmiService = p => acmiServices[p.service_model || "fixed_timetable"][0];
const acmiFleet = p => acmiAircraft[p.aircraft_commitment || "dedicated"][0];
const acmiDisplayStatus = row => !["draft", "completed", "terminated"].includes(row.status) &&
  Number(row.ends_at ?? row.proposal?.ends_at) * 1000 <= Date.now() ? "Expired · " + acmiStatuses[row.status] : acmiStatuses[row.status];
const acmiKey = prefix => prefix + "-" + Array.from(crypto.getRandomValues(new Uint32Array(3)), n => n.toString(16).padStart(8, "0")).join("");
const acmiCurrency = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD"});
const acmiDateTime = new Intl.DateTimeFormat("en-GB", {dateStyle: "medium", timeStyle: "short", timeZone: "UTC"});
const acmiRate = cents => acmiCurrency.format(cents / 100);
const acmiUtc = value => value ? acmiDateTime.format(new Date(value * 1000)) + "Z" : "—";
const acmiTime = minutes => `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
const acmiBlock = minutes => `${Math.floor(minutes / 60).toLocaleString()}h ${String(minutes % 60).padStart(2, "0")}m`;
const acmiMonthlyTarget = minutes => minutes % 60 ? acmiBlock(minutes) : (minutes / 60).toLocaleString() + "h";
const acmiOptions = (items, current) => items.map(([value, label]) =>
  `<option value="${esc(value)}"${String(value) === String(current) ? " selected" : ""}>${esc(label)}</option>`).join("");
const acmiButton = (action, label, primary = false) =>
  `<button type="button" class="btn small${primary ? "" : " ghost"}" data-acmi-action="${action}">${label}</button>`;

async function staffAcmiAvailable() {
  try { return (await api(acmiEndpoint + "?availability=1")).available === true; }
  catch (err) { if (![403, 404].includes(err.status)) console.warn(err.message); return false; }
}

async function staffAcmiSettings(host = $("#staffBody"), {enabled, onChange} = {}) {
  const endpoint = acmiEndpoint + "/settings";
  const warning = "This setting controls ACMI administration only. It does not activate ACMI flying or financial settlement. Existing aircraft commitments and number reservations, where applicable, remain protected when disabled.";
  const inline = typeof enabled === "boolean";
  const active = () => host.isConnected && !$("#view-staff").hidden;
  const controls = `
    <span id="acmiSettingsStatus" role="status">Loading ACMI settings…</span>
    <button id="acmiSettingsReview" class="btn ghost small" type="button" hidden></button>
    <dialog id="acmiSettingsConfirm" class="acmi-dialog" aria-labelledby="acmiSettingsConfirmTitle">
      <form>
        <h2 id="acmiSettingsConfirmTitle"></h2>
        <p>${warning}</p>
        <p class="notice err" role="alert" hidden></p>
        <div class="staff-actions">
          <button class="btn ghost" type="button">Cancel</button>
          <button class="btn" type="submit"></button>
        </div>
      </form>
    </dialog>`;
  host.innerHTML = inline ? controls : `<section class="panel staff-panel" aria-labelledby="acmiSettingsTitle">
    <h2 id="acmiSettingsTitle" style="padding: 0; margin: 0">ACMI Contract Administration</h2>
    <p>Enable staff access to ACMI customer contracts and the administrative workflows supported by the installed version.</p>
    <p class="notice">${warning}</p>
    <div class="staff-actions">${controls}</div>
  </section>`;
  const status = host.querySelector("#acmiSettingsStatus");
  const review = host.querySelector("#acmiSettingsReview");
  const dialog = host.querySelector("dialog");
  const form = dialog.querySelector("form");
  const cancel = form.querySelector('button[type="button"]');
  const submit = form.querySelector('button[type="submit"]');
  const error = form.querySelector('[role="alert"]');
  let current = {enabled};
  function draw() {
    status.textContent = current.enabled ? "Administration is enabled." : "Administration is disabled.";
    review.textContent = current.enabled ? "Disable administration" : "Enable administration";
    review.hidden = false;
  }

  if (!inline) {
    try { current = await api(endpoint); }
    catch (err) { if (active()) status.textContent = err.message; return; }
    if (!active()) return;
  }
  draw();

  review.onclick = async () => {
    review.disabled = true;
    try { current = await api(endpoint); }
    catch (err) {
      if (active()) status.textContent = err.message;
      return;
    } finally { review.disabled = false; }
    if (!active()) return;
    draw();
    form.querySelector("h2").textContent = review.textContent + "?";
    submit.textContent = "Confirm " + (current.enabled ? "disable" : "enable");
    error.hidden = true;
    submit.disabled = false;
    dialog.showModal();
  };
  cancel.onclick = () => dialog.close();
  dialog.oncancel = event => { if (cancel.disabled) event.preventDefault(); };
  async function updateAvailability(enabled, message) {
    S.staffAcmiAvailable = enabled;
    dialog.close();
    draw();
    toast(message);
    if (onChange) await onChange(message);
    else if (typeof staffPageRoute === "function") {
      await loadStaff("acmiSettings", false);
      $("#acmiSettingsReview")?.focus({preventScroll: true});
    }
    refreshStaffNotifications(true);
  }

  form.onsubmit = async event => {
    event.preventDefault();
    submit.disabled = cancel.disabled = true;
    error.hidden = true;
    try {
      const {enabled} = await api(endpoint, {
        method: "POST",
        headers: {"Content-Type": "application/json", "X-ACMI-Settings-CSRF": current.csrf_token},
        body: {enabled: !current.enabled, previous: current.enabled, confirmed: true}
      });
      if (!active()) return;
      current.enabled = enabled;
      await updateAvailability(enabled, enabled ? "ACMI administration enabled." : "ACMI administration disabled.");
    } catch (err) {
      if (!active()) return;
      if (err.status === 409) {
        try {
          current = await api(endpoint);
          if (active()) await updateAvailability(current.enabled, "Review the current ACMI setting and confirm again.");
        } catch (reloadError) {
          error.textContent = reloadError.message;
          error.hidden = false;
        }
      } else {
        error.textContent = err.message;
        error.hidden = false;
      }
    } finally {
      submit.disabled = cancel.disabled = false;
    }
  };
}

function acmiLogo(url) {
  return url ? `<img class="acmi-logo" src="${esc(url)}" alt="" loading="lazy">`
    : '<span class="acmi-logo acmi-logo-empty" aria-hidden="true">◇</span>';
}

function acmiLiveryLabel(row) {
  return [row.title || row.id, row.sim, row.model, row.registration, row.version, row.painter].filter(Boolean).join(" · ");
}

async function staffAcmi() {
  const host = $("#staffBody");
  host.innerHTML = '<p role="status">Loading ACMI Contracts…</p>';
  const active = () => host.isConnected && !$("#view-staff").hidden && S.staffTab === "acmi";
  let data, filters = {q: "", status: "", customer: "", page: 1, customer_page: 1, customer_q: ""};
  let busy = false, pendingFilters = 0, filterTimer, filteredCustomer;
  const query = fields => "?" + new URLSearchParams(fields);
  const contractPath = id => "/contracts/" + encodeURIComponent(id);
  const customer = id => data.customers.find(c => c.id === id);
  const can = action => data.permissions.includes("company.acmi." + action);
  const load = () => api(acmiEndpoint + query(filters));
  const post = (path, body) => api(acmiEndpoint + path, {
    method: "POST", headers: {"Content-Type": "application/json", "X-ACMI-CSRF": data.csrf}, body
  }).then(result => {
    if (path.startsWith("/contracts/") && body.action !== "validate") refreshStaffNotifications(true);
    return result;
  }).catch(async err => {
    if (err.status === 403 && active()) {
      try { await refresh(); } catch { /* Show the original denial. */ }
    }
    throw err;
  });

  try { data = await load(); }
  catch (err) { if (active()) host.textContent = err.message; return; }
  if (!active()) return;

  host.innerHTML = `<section class="panel acmi-management">
    <div class="profile-bar"><div><h2>ACMI Contracts</h2><p class="muted">Commercial proposals and awards. Operational activation is unavailable.</p></div>
      <div class="acmi-actions">${acmiButton("refresh", "Refresh")}${data.can_edit ? acmiButton("new", "New draft", true) : ""}</div></div>
    <div class="row acmi-filters">
      <label>Search contracts <input type="search" name="q" placeholder="Contract, customer, base or type"></label>
      <label>Lifecycle <select name="status">${acmiOptions([["", "All statuses"], ...data.statuses.map(s => [s, acmiStatuses[s]]), ["expired", "Expired"]], "")}</select></label>
      <label>Customer <select name="customer"></select></label>
    </div>
    <div data-acmi-catalogue></div><div class="acmi-paging" data-contract-pages></div>
    <section class="acmi-customers"><div class="profile-bar"><h3>Customers</h3>
      ${can("customers.manage") ? acmiButton("add-customer", "New customer") : ""}</div>
      <div class="acmi-filters"><label>Search customers <input type="search" name="customer_q" placeholder="Name or code"></label></div>
      <div data-acmi-customers></div><div class="acmi-paging" data-customer-pages></div></section>
    <p data-acmi-page-status role="status"></p>
    <dialog class="acmi-dialog wide" aria-labelledby="acmiDialogTitle"></dialog>
    <dialog class="acmi-dialog" data-inline-customer aria-labelledby="acmiInlineCustomerTitle"></dialog>
  </section>`;
  const dialog = host.querySelector("dialog");
  const operationUI = acmiOperationalWorkspace({dialog, modal, post, inspect, report, can, pager});
  const customerFilter = host.querySelector('[name="customer"]');
  const pageStatus = host.querySelector("[data-acmi-page-status]");

  function pager(page, more, prefix) {
    return (page > 1 ? acmiButton(prefix + "-previous", "Previous") : "") +
      (more ? acmiButton(prefix + "-next", "Next") : "");
  }

  function draw() {
    host.querySelector("[data-acmi-catalogue]").innerHTML = data.contracts.length ? `<div class="table-wrap acmi-table-wrap"><table class="staff-table">
      <thead><tr><th>Contract / customer</th><th>Status</th><th>Base / dates (UTC)</th><th>Commitments / fleet</th><th>Service tier</th><th></th></tr></thead>
      <tbody>${data.contracts.map(r => `<tr><td><b>${esc(r.name)}</b><small class="acmi-brand">${acmiLogo(r.customer_logo_url)} ${esc(r.customer_name)} · ${esc(r.customer_code)}</small></td>
        <td><span class="tag">${esc(acmiDisplayStatus(r))}</span></td>
        <td><b>${esc(r.base)}</b><small>${acmiUtc(r.starts_at)}<br>to ${acmiUtc(r.ends_at)}</small></td>
        <td><b>${esc(acmiService(r))}</b><small>${esc(acmiFleet(r))}${r.approved_aircraft_count ? " · " + r.approved_aircraft_count + " approved" : ""}
          <br>${esc(r.eligible_types.join(", ") || "—")}</small></td>
        <td>${r.tier ? `<b>${esc(r.tier.name)}</b><small>${acmiRate(r.tier.rate_cents)} / BH<br>${acmiMonthlyTarget(r.tier.target_minutes)} / month</small>` : "—"}</td>
        <td><button type="button" class="btn small ghost" data-acmi-inspect="${esc(r.id)}" aria-label="Inspect ${esc(r.name)}">Inspect</button></td></tr>`).join("")}
      </tbody></table></div>` : '<p class="muted">No matching contracts.</p>';
    host.querySelector("[data-contract-pages]").innerHTML = pager(filters.page, data.more, "contracts");
  }

  function drawCustomers() {
    const choices = [...data.customers];
    if (filteredCustomer && !choices.some(c => c.id === filteredCustomer.id)) choices.push(filteredCustomer);
    customerFilter.innerHTML = acmiOptions([["", "All customers"], ...choices.map(c => [c.id, c.name + " · " + c.code])], filters.customer);
    host.querySelector("[data-acmi-customers]").innerHTML = data.customers.length ? `<div class="acmi-customer-grid">
      ${data.customers.map(c => `<article><b class="acmi-brand">${acmiLogo(c.logo_url)} ${esc(c.name)}</b><small>${esc(c.code)} · ${c.active ? "Available" : "Unavailable"} ·
          ${c.contract_count} contract${c.contract_count === 1 ? "" : "s"}</small>
          <button type="button" class="btn small ghost" data-acmi-customer="${esc(c.id)}" aria-label="Inspect customer ${esc(c.name)}">Inspect</button></article>`).join("")}</div>`
      : '<p class="muted">No matching customers.</p>';
    host.querySelector("[data-customer-pages]").innerHTML = pager(filters.customer_page, data.customers_more, "customers");
  }

  function modal(title, content, actions, close = false) {
    dialog.innerHTML = `<div class="profile-bar"><h2 id="acmiDialogTitle">${esc(title)}</h2>
      ${close ? acmiButton("close", "Close") : ""}</div>
      ${content}<p data-acmi-result role="status"></p><div class="acmi-actions acmi-footer">${actions}</div>`;
    if (!dialog.open) dialog.showModal();
    dialog.scrollTop = 0;
  }

  function report(message, error = false) {
    const status = dialog.open ? dialog.querySelector("[data-acmi-result]") : pageStatus;
    status.textContent = message;
    status.classList.toggle("error", error);
  }

  async function refresh(message = "") {
    pageStatus.textContent = "";
    const current = ++pendingFilters;
    let fresh;
    try { fresh = await load(); }
    catch (err) {
      if (active() && [403, 404].includes(err.status)) {
        host.textContent = err.message;
        if (err.status === 403) refreshStaffAuthorization();
      }
      throw err;
    }
    if (!active() || current !== pendingFilters) return;
    if (fresh.permissions.join() !== data.permissions.join()) {
      await staffAcmi();
      return;
    }
    data = fresh;
    draw(); drawCustomers(); report(message);
  }

  async function showCustomer(row, page = 1) {
    const {contracts, more} = await api(acmiEndpoint + query({customer: row.id, page, contracts_only: 1}));
    if (!active()) return;
    modal(row.name, `<p class="acmi-brand">${acmiLogo(row.logo_url)} ${esc(row.code)} · ${row.active ? "Available for new contracts" : "Unavailable for new contracts"}</p>
      ${row.branding ? `<p>Brand label · ${esc(row.branding)}</p>` : ""}
      <h3>Associated contracts</h3>
      ${contracts.length ? `<ul>${contracts.map(r => `<li><button type="button" class="btn ghost small" data-acmi-inspect="${esc(r.id)}">${esc(r.name)}</button> ${esc(acmiDisplayStatus(r))} · ${esc(acmiService(r))}</li>`).join("")}</ul>`
        : '<p class="muted">No associated contracts.</p>'}
      <div class="acmi-paging">${pager(page, more, "associated")}</div>`,
      (data.can_edit && row.active ? acmiButton("draft-for-customer", "New draft for this customer", true) : "") +
      (can("customers.manage") ? acmiButton("edit-customer", "Edit customer") : ""), true);
    dialog.acmiCustomer = row;
    dialog.acmiCustomerPage = page;
  }

  function customerFields(row) {
    return `<label>Customer code <input name="code" required maxlength="20" value="${esc(row?.code || "")}" ${row ? "readonly" : ""}></label>
      <label>Display name <input name="name" required maxlength="120" value="${esc(row?.name || "")}"></label>
      <label>Brand label (optional) <input name="branding" maxlength="100" value="${esc(row?.branding || "")}"></label>
      <label>Customer logo <input name="logo" type="file" accept="image/png,image/jpeg,image/webp"></label>
      ${row?.logo_url ? `<label class="acmi-check">${acmiLogo(row.logo_url)}<input type="checkbox" name="remove_logo"> Remove existing logo</label>` : ""}
      <label>Preferred flight-number namespace <input name="number_namespace" maxlength="8" value="${esc(row?.number_namespace || "")}"></label>
      <label>Preferred first flight number <input name="number_start" type="number" min="1" max="999999" value="${esc(row?.number_start || "")}"></label>
      <label class="acmi-check"><input name="active" type="checkbox" ${!row || row.active ? "checked" : ""}> Available for new contracts</label>
      <div data-duplicate-name hidden><label class="acmi-check">
        <input name="confirm_duplicate_name" type="checkbox"> Confirm this is a distinct organization</label></div>`;
  }

  function customerEditor(row) {
    modal(row ? "Edit customer" : "New customer", `<form data-customer-form class="acmi-grid">${customerFields(row)}</form>`,
      acmiButton("save-customer", "Save customer", true) + acmiButton("close", "Cancel"));
    dialog.acmiCustomer = row;
  }

  async function saveCustomer(form, row, feedback) {
    if (!form.reportValidity()) return null;
    const fields = new FormData(form);
    const body = Object.fromEntries(fields);
    delete body.logo;
    Object.assign(body, {active: body.active === "on", remove_logo: body.remove_logo === "on",
      confirm_duplicate_name: body.confirm_duplicate_name === "on", id: row?.id, revision: row?.revision});
    try {
      const logo = fields.get("logo");
      if (!logo?.size) return await post("/customers", body);
      if (logo.size > 10 * 1024 * 1024) throw new Error("Images must be 10 MB or smaller.");
      const upload = new FormData();
      upload.set("customer", JSON.stringify(body));
      upload.set("logo", logo);
      return await api(acmiEndpoint + "/customers", {method:"POST", headers:{"X-ACMI-CSRF":data.csrf}, body:upload});
    } catch (err) {
      if (err.data?.code === "duplicate_customer_name") form.querySelector("[data-duplicate-name]").hidden = false;
      feedback(err.message);
      return null;
    }
  }

  function createInlineCustomer(onSave) {
    const child = host.querySelector("[data-inline-customer]");
    child.innerHTML = `<h2 id="acmiInlineCustomerTitle">New customer</h2><form class="acmi-grid">
      ${customerFields(null)}<p class="error" role="status"></p>
      <div class="acmi-actions"><button class="btn small" type="submit">Save customer</button>
      <button class="btn ghost small" type="button" data-inline-cancel>Cancel</button></div></form>`;
    const form = child.querySelector("form");
    form.querySelector("[data-inline-cancel]").onclick = () => child.close();
    form.onsubmit = async event => {
      event.preventDefault();
      const button = form.querySelector('[type="submit"]');
      button.disabled = true;
      try {
        const saved = await saveCustomer(form, null, message => { form.querySelector('[role="status"]').textContent = message; });
        if (!saved) return;
        onSave(saved.customer);
        child.close();
        refresh().catch(err => report(err.message, true));
      } finally { button.disabled = false; }
    };
    child.showModal();
  }

  function tierEntitlements(p, tier) {
    const routes = new Map(p.routes.map(r => [r.route_id, r]));
    const label = id => {
      const route = routes.get(id);
      return route ? route.origin + " → " + route.destination : "Unknown route";
    };
    if (p.service_model === "flexible_frequency") {
      return `<ul>${(tier.commitments || []).map(c => `<li><b>${esc(acmiUnits[c.unit])}</b> · ${c.required_count} per ${esc(acmiPeriods[c.period])}
        <small>${c.route_ids.map(id => esc(label(id))).join(" / ")}</small></li>`).join("")}</ul>`;
    }
    return `<ul>${tier.routes.map(r => `<li><b>${esc(label(r.route_id))}</b>${p.service_model === "on_demand" ? "" :
      ` · ${r.frequency} per selected day · ${acmiDays.filter((_, day) => (r.operating_days & (1 << day))).join(", ")}
      · ${acmiTime(r.start_minute)}–${acmiTime(r.end_minute)}Z`}</li>`).join("")}</ul>`;
  }

  const ownership = frame => ({ owned: "PAC owned", leased: "Dry lease", wet_lease: "Wet lease" })[frame.ownership] || frame.ownership;
  const frameStatus = frame => `${frame.status}${frame.readiness && frame.readiness !== frame.status + "." ? " · " + frame.readiness : ""}`;

  function aircraftSummary(frame, base) {
    return `<b>${esc(frame.reg)} · ${esc(frame.type)}</b>
      <small>${esc(ownership(frame))}${frame.lease_until ? " through " + acmiUtc(frame.lease_until) : ""} · ${esc(frame.location)}
        · ${esc(frameStatus(frame))}</small>
      ${frame.positioning ? `<small>Positioning required to ${esc(base)}</small>` : ""}
      ${frame.restriction ? `<small>${esc(frame.restriction)}</small>` : ""}`;
  }

  function aircraftCommitments(row, page) {
    const c = row.aircraft_commitments;
    if (!c) return "";
    if (c.model === "shared_fleet") return `<section><h3>Aircraft Commitments</h3>
      <p>Shared Fleet · Indicative availability. Capacity is unreserved.</p>
      ${c.divisions.length ? `<p>Fleet divisions · ${esc(c.divisions.join(", "))}</p>` : ""}
      ${c.lifecycle_problem ? `<p class="notice">${esc(c.lifecycle_problem)}</p>` : ""}
      <dl class="acmi-facts">${Object.entries(c.counts).map(([type, count]) =>
        `<div><dt>${esc(type)}</dt><dd>${count} eligible</dd></div>`).join("")}</dl>
      ${Object.keys(c.exclusions).length ? `<details><summary>Eligibility restrictions</summary><ul>
        ${Object.entries(c.exclusions).map(([reason, count]) => `<li>${count} · ${esc(reason)}</li>`).join("")}</ul></details>` : ""}</section>`;
    const manage = can("aircraft.manage");
    return `<section><div class="profile-bar"><h3>Aircraft Commitments</h3>
      ${manage && !c.lifecycle_problem && c.remaining ? acmiButton("aircraft-assign", "Assign aircraft", true) : ""}</div>
      <p>${c.approved} approved · ${c.assigned} assigned · ${c.remaining} remaining · Operating base ${esc(c.base)}</p>
      ${c.lifecycle_problem ? `<p class="notice">${esc(c.lifecycle_problem)} Review current aircraft for explicit release.</p>` : ""}
      ${c.current.length ? `<ul class="acmi-route-list acmi-aircraft-current">${c.current.map(a => `<li>
        ${a.aircraft ? aircraftSummary(a.aircraft, c.base) : `<b>${esc(a.registration)}</b><small>Fleet asset unavailable</small>`}
        <small>Ordinary fleet availability restricted</small>
        ${manage ? `<div class="acmi-actions">
          ${!c.lifecycle_problem ? `<button type="button" class="btn ghost small" data-acmi-action="aircraft-substitute"
            data-assignment="${esc(a.id)}">Substitute ${esc(a.aircraft?.reg || a.registration)}</button>` : ""}
          <button type="button" class="btn ghost small" data-acmi-action="aircraft-release"
            data-assignment="${esc(a.id)}">Release ${esc(a.aircraft?.reg || a.registration)}</button></div>` : ""}</li>`).join("")}</ul>`
        : '<p class="muted">No aircraft assigned.</p>'}
      <details ${page > 1 ? "open" : ""}><summary>Assignment history</summary>
      ${c.history.length ? `<ol class="acmi-history">${c.history.map(a => `<li>
        <b>${esc(a.registration)}</b> · Terms version ${a.version}
        <small>Assigned ${acmiUtc(a.assigned_at)} by ${esc(a.assigned_by)} · ${esc(a.assignment_reason)}</small>
        ${a.replaces_id ? '<small>Replacement assignment</small>' : ""}
        ${a.released_at ? `<small>Released ${acmiUtc(a.released_at)} by ${esc(a.released_by)} · ${esc(a.release_reason)}</small>` : ""}
        </li>`).join("")}</ol>` : '<p class="muted">No assignments recorded.</p>'}
      <div class="acmi-paging">${pager(page, c.history_more, "aircraft-log")}</div></details></section>`;
  }

  function aircraftCommand(row, action, assignment) {
    const c = row.aircraft_commitments;
    const current = c.current.find(a => a.id === assignment);
    const verb = {assign: "Assign", substitute: "Substitute", release: "Release"}[action];
    modal(verb + " aircraft", `<p><b>${esc(row.proposal.name)}</b> · Operating base ${esc(c.base)}</p>
      ${current?.aircraft ? `<ul class="acmi-route-list"><li>${aircraftSummary(current.aircraft, c.base)}</li></ul>` : ""}
      <form class="acmi-grid" data-aircraft-command="${action}">
        ${action === "release" ? "" : `<label>Search aircraft <input type="search" name="search" placeholder="Registration, type or airport"></label>
          <label>Eligibility <select name="eligibility"><option value="">All candidates</option><option value="eligible">Eligible</option><option value="unavailable">Unavailable</option></select></label>
          <fieldset class="acmi-aircraft-picker"><legend>${action === "substitute" ? "Replacement aircraft" : "Candidate aircraft"}</legend>
            <div class="af-pick" data-aircraft-candidates></div><p data-aircraft-count role="status"></p></fieldset>`}
        <label>Administrative reason <textarea name="reason" required maxlength="500"></textarea></label>
        <label class="acmi-check"><input name="confirmed" type="checkbox" required> Confirm ${verb.toLowerCase()} for ${esc(row.proposal.name)}</label>
      </form>`, acmiButton("aircraft-apply", verb + " aircraft", true) + acmiButton("back", "Cancel"));
    const form = dialog.querySelector("[data-aircraft-command]");
    form.dataset.assignment = assignment || "";
    form.onsubmit = event => event.preventDefault();
    if (action === "release") return;
    const candidates = form.querySelector("[data-aircraft-candidates]");
    candidates.innerHTML = c.candidates.map(f => `<label data-candidate="${esc(f.asset_id)}" class="${f.eligible ? "" : "off"}">
      <input type="radio" name="asset_id" value="${esc(f.asset_id)}" aria-label="${esc(f.reg)}" ${f.eligible ? "required" : "disabled"}>
      <span>${aircraftSummary(f, c.base)}</span></label>`).join("");
    function filter() {
      const search = form.elements.search.value.trim().toLowerCase();
      const eligibility = form.elements.eligibility.value;
      let visible = 0;
      [...candidates.children].forEach((candidate, i) => {
        const f = c.candidates[i];
        candidate.hidden = ![f.reg, f.type, f.location, f.division, ownership(f)].some(v => String(v || "").toLowerCase().includes(search))
          || (eligibility === "eligible" && !f.eligible) || (eligibility === "unavailable" && f.eligible);
        if (candidate.hidden) candidate.querySelector("input").checked = false;
        else visible += 1;
      });
      form.querySelector("[data-aircraft-count]").textContent = visible ? `${visible} aircraft` : "No matching aircraft.";
    }
    form.elements.search.oninput = filter;
    form.elements.eligibility.onchange = filter;
    filter();
  }

  function coverage(row) {
    const info = row.coverage;
    if (!info) return "";
    const count = r => `${r.sectors} · ${acmiBlock(r.minutes)}${r.unknown_minutes ? " + unestimated time" : ""}`;
    return `<section id="acmi-coverage"><h3>Operational coverage</h3>
      <label>Evaluation month (UTC) <input type="month" name="coverage_month" value="${esc(info.month.slice(0,7))}"></label>
      ${acmiButton("coverage-month", "View month")}
      <p>${esc(info.tier)} · ${acmiMonthlyTarget(info.target_minutes)} monthly block-hour target</p>
      <dl class="acmi-facts"><div><dt>Prepared sectors · block time</dt><dd>${count(info.prepared)}</dd></div>
        <div><dt>Approved sectors · block time</dt><dd>${count(info.approved)}</dd></div>
        <div><dt>Published</dt><dd>${info.published} sectors</dd></div>
        <div><dt>Completed</dt><dd>Unavailable</dd></div>
        <div><dt>Block-hour gap</dt><dd>${info.block_gap == null ? "Unavailable for this month" : acmiBlock(info.block_gap)}</dd></div></dl>
      <div class="table-wrap"><table class="staff-table"><thead><tr><th>Route</th><th>Required sectors</th><th>Prepared</th><th>Approved</th><th>Coverage gap</th></tr></thead>
        <tbody>${info.routes.map(r => `<tr><td>${esc(r.origin)} → ${esc(r.destination)}</td>
          <td>${r.required ?? "On demand"}</td><td>${count(r.prepared)}</td><td>${count(r.approved)}</td><td>${r.gap ?? "—"}</td></tr>`).join("")}</tbody></table></div>
      ${info.periods.length ? `<details><summary>Flexible Frequency obligations by period</summary><ul>${info.periods.map(p =>
        `<li>${esc(p.start)} to ${esc(p.end)} UTC (exclusive) · ${esc(acmiUnits[p.unit])} · ${p.prepared} prepared · ${p.approved} approved · ${p.required} required</li>`).join("")}</ul></details>` : ""}
      ${Object.keys(info.excluded).length ? `<p>${Object.entries(info.excluded).map(([kind, n]) => `${n} ${esc(kind.replace("_", " "))}`).join(" · ")}</p>` : ""}
      ${info.warnings.length ? `<details><summary>Planning conflicts and warnings</summary><ul>${info.warnings.map(w => `<li>${esc(w)}</li>`).join("")}</ul></details>` : ""}</section>`;
  }

  function readiness(row) {
    if (!row.readiness) return "";
    return `<section><h3>Contract readiness</h3><ul class="acmi-readiness">${row.readiness.map(item =>
      `<li><span class="tag acmi-state-${esc(item.state)}">${esc(item.state.replaceAll("_", " "))}</span>
        <div><b>${esc(item.label)}</b><small>${esc(item.message)}</small></div>
        ${item.target ? `<button type="button" class="btn ghost small" data-acmi-action="jump-${item.target}">Review</button>` : ""}</li>`).join("")}</ul></section>`;
  }

  function lifecycle(row) {
    const deps = row.lifecycle_dependencies;
    const links = row.commercial_links || [];
    if (!deps && !links.length) return "";
    return `<section id="acmi-lifecycle"><h3>Commercial lifecycle</h3>
      ${deps ? `<p>${deps.aircraft} aircraft commitments · ${deps.numbers} allocated number blocks · ${deps.approved} future approved plans${deps.protected ? " · Protected operations present" : ""}</p>` : ""}
      ${links.length ? `<ul>${links.map(link => `<li>${esc(link.kind)} ${esc(link.relation)} · <button type="button" class="btn ghost small" data-acmi-inspect="${esc(link.id)}">${esc(link.name)}</button> · ${esc(link.status)}</li>`).join("")}</ul>` : ""}
      ${deps && can("contracts.lifecycle") ? acmiButton("lifecycle", "Manage lifecycle") : ""}</section>`;
  }

  function lifecycleForm(row) {
    const open = ["awarded", "active", "positioning"].includes(row.status);
    const options = [open && ["suspend","Suspend agreement"],
      row.status === "suspended" && ["resume","Resume agreement"],
      (open || row.status === "suspended") && row.proposal.ends_at * 1000 <= Date.now() && ["expire","Record expiration"],
      (open || ["suspended","draining"].includes(row.status)) && ["terminate","Terminate early"],
      ["draining","terminated"].includes(row.status) && ["close","Close agreement"],
      ["renewal","Propose renewal"], ["extension","Propose extension"],
      row.status !== "completed" && ["amendment","Propose amendment"]].filter(Boolean);
    modal("Manage lifecycle", `<p>${esc(row.proposal.name)}</p><form class="acmi-grid" data-lifecycle>
      <label>Commercial action <select name="action">${acmiOptions(options, "")}</select></label>
      <label>Administrative reason <textarea name="reason" required maxlength="500"></textarea></label>
      <label class="acmi-check"><input type="checkbox" name="confirmed" required> Confirm this lifecycle decision</label>
      </form>`, acmiButton("lifecycle-apply", "Apply decision", true) + acmiButton("back", "Cancel"));
  }

  async function inspect(id, proposalRevision = "", historyPage = 1, aircraftPage = 1, operationsPage = 1, plan = "", coverageDate = "") {
    const options = {history_page: historyPage, aircraft_page: aircraftPage, operations_page: operationsPage};
    if (plan) options.operational_plan = plan;
    if (coverageDate) options.coverage_date = coverageDate;
    if (proposalRevision) options.proposal_revision = proposalRevision;
    const row = await api(acmiEndpoint + contractPath(id) + query(options));
    if (!active()) return;
    const p = row.proposal, historical = row.proposal_revision != null;
    const draft = historical || row.status === "draft";
    const routeName = r => r.origin + " → " + r.destination;
    modal(p.name, `<p class="muted">${historical ? "Historical draft proposal" : esc(acmiDisplayStatus(row))} · Revision ${row.proposal_revision ?? row.revision}
      ${!historical && row.current_version ? ` · Terms version ${row.current_version}` : ""}</p>
      <dl class="acmi-facts" id="acmi-terms"><div><dt>Customer</dt><dd class="acmi-brand">${acmiLogo(row.customer.logo_url)} ${esc(row.customer.name)} · ${esc(row.customer.code)}</dd></div>
        <div><dt>Service commitment</dt><dd>${esc(acmiService(p))}</dd></div>
        <div><dt>Aircraft commitment</dt><dd>${esc(acmiFleet(p))}</dd></div>
        <div><dt>Operating base</dt><dd>${esc(p.base)}</dd></div>
        <div><dt>Effective from</dt><dd>${acmiUtc(p.starts_at)}</dd></div>
        <div><dt>Expires (exclusive)</dt><dd>${acmiUtc(p.ends_at)}</dd></div>
        <div><dt>Eligible aircraft</dt><dd>${esc(p.eligible_types.join(", ") || "—")}</dd></div>
        ${p.approved_aircraft_count ? `<div><dt>Approved dedicated quantity</dt><dd>${p.approved_aircraft_count}</dd></div>` : ""}
        ${p.operating_divisions?.length ? `<div><dt>Operating divisions</dt><dd>${esc(p.operating_divisions.join(", "))}</dd></div>` : ""}
        <div><dt>Contract ID</dt><dd>${esc(row.id)}</dd></div>
        <div><dt>Livery requirements</dt><dd>${row.selected_liveries.length ? row.selected_liveries.map(l =>
          `<div>${esc(l.aircraft_type || "Historical reference")} · ${esc(acmiLiveryLabel(l))}
            ${l.issue ? `<small class="error">${esc(l.issue)}</small>` : ""}</div>`).join("") : "None"}</dd></div></dl>
      ${hasRoleGrant("liveries.manage") ? '<a href="#liverylib">Staff livery library</a>' : ""}
      ${lifecycle(row)}
      ${coverage(row)}
      ${readiness(row)}
      ${p.operating_restrictions ? `<p><b>Operating restrictions</b> · ${esc(p.operating_restrictions)}</p>` : ""}
      <div id="acmi-aircraft">${aircraftCommitments(row, aircraftPage)}</div>
      <div id="acmi-planning">${operationUI.section(row, operationsPage)}</div>
      <h3>Operating cost responsibility</h3>
      <dl class="acmi-facts">${Object.entries(acmiCosts).map(([key, label]) =>
        `<div><dt>${label}</dt><dd>${p.cost_policy[key] === "customer" ? "Customer" : p.cost_policy[key] === "pac" ? "PAC" : "Unspecified"}</dd></div>`).join("")}</dl>
      <h3>Commercial route requirements</h3>
      ${p.routes.length ? `<ul class="acmi-route-list">${p.routes.map(r => `<li><b>${esc(routeName(r))}</b>${r.planned_minutes ? " · " + acmiBlock(r.planned_minutes) : ""}
        ${r.payload_profile ? ` · Payload profile ${esc(r.payload_profile)}` : ""}
        ${r.flight_number ? ` · Historical number ${esc(r.flight_number)}` : ""}</li>`).join("")}</ul>`
        : '<p class="muted">No route requirements configured.</p>'}
      <h3>Service tiers</h3>
      <div class="acmi-tiers">${p.tiers.map(t => `<article><h4>${t.ordinal}. ${esc(t.name)} ${p.current_tier === t.ordinal
        ? `<span class="tag">${draft ? "Proposed initial tier" : "Current tier"}</span>` : ""}</h4>
        <p><b>${acmiRate(t.rate_cents)} / BH</b> · ${acmiMonthlyTarget(t.target_minutes)} monthly target</p>
        ${p.service_model === "fixed_timetable" ? `<p class="muted">${row.summaries[t.ordinal].weekly_departures} departures per week ·
        ${acmiBlock(row.summaries[t.ordinal].weekly_minutes)} indicative planned block time per week</p>` : ""}
        ${tierEntitlements(p, t)}
        </article>`).join("") || '<p class="muted">No tiers configured.</p>'}</div>
      <h3>Administrative history</h3>
      ${row.history.length ? `<ol class="acmi-history">${row.history.map(e => `<li>
        <b>${esc(({create: "Draft created", edit: "Draft edited", duplicate: "Draft duplicated", award: "Commercial award",
          tier_change: "Service tier changed", aircraft_assign: "Aircraft assigned",
          aircraft_substitute: "Aircraft substituted", aircraft_release: "Aircraft released",
          number_allocate: "Number block allocated", number_amend: "Number block amended", number_release: "Number block released",
          operations_prepared: "Operational proposal saved", operations_approved: "Operational preparation approved"})[e.action] || e.action)}</b> · ${acmiUtc(e.at)} · ${staffPilotLink(e.actor, {at:e.at})}
        ${e.action === "tier_change" ? `<small>Terms version ${e.new_state?.version} · Tier ${e.old_state?.tier} → ${e.new_state?.tier}</small>` : ""}
        ${e.new_state?.revision != null ? `<small>Revision ${e.new_state.revision}</small>` : ""}
        <p>${esc(e.reason)}</p>
        ${["create", "edit", "duplicate"].includes(e.action) && e.new_state?.revision != null
          ? `<button type="button" class="btn small ghost" data-acmi-inspect="${esc(row.id)}"
               data-acmi-revision="${e.new_state.revision}">Inspect proposal revision ${e.new_state.revision}</button>` : ""}</li>`).join("")}</ol>` : '<p class="muted">No history recorded.</p>'}
      <div class="acmi-paging">${pager(historyPage, row.history_more, "history")}</div>`,
      `${!historical && draft && data.can_edit ? acmiButton("edit", "Edit draft") + acmiButton("duplicate", "Duplicate draft") + acmiButton("validate-saved", "Validate draft") : ""}
       ${!historical && draft && can("drafts.discard") ? acmiButton("discard", "Delete draft") : ""}
       ${!historical && draft && can("contracts.award") ? acmiButton("award", "Award contract", true) : ""}
       ${!historical && row.status === "awarded" && can("tiers.manage") && p.tiers.length > 1 ? acmiButton("tier", "Change service tier", true) : ""}
       ${historical ? acmiButton("back", "Current contract") : ""}`, true);
    dialog.acmiRecord = row;
    dialog.acmiHistoryPage = historyPage;
    dialog.acmiAircraftPage = aircraftPage;
    dialog.acmiOperationsPage = operationsPage;
  }

  function offerEditor(row, duplicate = false, selectedCustomer = row?.customer) {
    const initial = {customer_id: selectedCustomer?.id || "", name: "", base: "", starts_at: 0, ends_at: 0, approved_aircraft_count: 1,
      eligible_types: [], cost_policy: {}, livery: "", routes: [], tiers: [], current_tier: 1,
      service_model: "fixed_timetable", aircraft_commitment: "dedicated", operating_divisions: []};
    const p = row?.proposal || initial;
    const input = (label, key, value, args = "") =>
      `<label>${label}<input name="${key}" value="${esc(value ?? "")}" ${args}></label>`;
    const select = (label, key, values, current, required = "") =>
      `<label>${label}<select name="${key}" aria-label="${label}" ${required}>${acmiOptions(values, current)}</select></label>`;
    const iso = v => v ? new Date(v * 1000).toISOString().slice(0, 19) : "";
    const optionBoxes = (legend, name, options) => `<fieldset><legend>${legend}</legend><div class="acmi-options">
      ${Object.entries(options).map(([value, [label, description]]) => `<label class="acmi-option">
        <input type="radio" name="${name}" value="${value}" aria-label="${label}" ${p[name] === value ? "checked" : ""}>
        <span><b>${label}</b><small>${description}</small></span></label>`).join("")}</div></fieldset>`;
    const customerChoices = rows => [["", "Select customer"], ...rows.map(c =>
      [c.id, c.name + " · " + c.code + (c.active ? "" : " (unavailable)")])];
    let customers = data.customers.filter(c => c.active);
    if (selectedCustomer && !customers.some(c => c.id === selectedCustomer.id)) customers = [selectedCustomer, ...customers];
    const types = {...data.fleet};
    p.eligible_types.forEach(code => { types[code] ||= code + " (unavailable)"; });
    const ratePolicy = data.rate_limits ? `${acmiRate(data.rate_limits[0])}–${acmiRate(data.rate_limits[1])} per block hour` : data.rate_error;
    const catalogue = Object.values(data.liveries || {});
    const selectedLiveries = {...p.type_liveries};
    const legacyLivery = p.livery || "";
    modal(duplicate ? "Duplicate draft" : row ? "Edit draft" : "New draft", `<form data-acmi-offer>
      <div class="acmi-grid">
        ${input("Contract name", "name", duplicate ? (p.name.slice(0, 113) + " (copy)") : p.name, "required maxlength=120")}
        ${input("Find registered customer", "customer_search", "", 'type=search placeholder="Name or customer code"')}
        ${select("Customer", "customer_id", customerChoices(customers), p.customer_id, "required")}
        ${can("customers.manage") ? `<div class="acmi-inline-action">${acmiButton("inline-customer", "Create customer")}</div>` : ""}
        ${input("Operating base (ICAO)", "base", p.base, "required maxlength=4")}
        ${input("Effective from (UTC)", "starts_at", iso(p.starts_at), "type=datetime-local step=1 required")}
        ${input("Expires (UTC, exclusive)", "ends_at", iso(p.ends_at), "type=datetime-local step=1 required")}

      </div>
      ${optionBoxes("Service commitment", "service_model", acmiServices)}
      <p class="muted" data-acmi-fixed-note>Link an Advanced SOC draft to this agreement. The airline-wide default can remain Basic.</p>
      <label>Operating restrictions (optional)
        <textarea name="operating_restrictions" maxlength="500" rows="2">${esc(p.operating_restrictions)}</textarea></label>
      ${optionBoxes("Aircraft commitment", "aircraft_commitment", acmiAircraft)}
      ${select("Approved aircraft count", "approved_aircraft_count", [[1, "1 aircraft"], [2, "2 aircraft"]], p.approved_aircraft_count ?? 1)}
      <fieldset data-acmi-divisions><legend>Operating divisions (optional)</legend><div class="acmi-checks">
        ${data.divisions.map(d => `<label class="acmi-check"><input type="checkbox" name="operating_divisions"
           value="${esc(d)}" ${p.operating_divisions?.includes(d) ? "checked" : ""}> ${esc(d)}</label>`).join("")}
      </div></fieldset>
      <fieldset><legend>Eligible aircraft types</legend><div class="acmi-checks">${Object.entries(types).map(([code, name]) =>
        `<label class="acmi-check" title="${esc(name)}"><input type="checkbox" name="eligible_types" value="${esc(code)}"
          ${p.eligible_types.includes(code) ? "checked" : ""}> ${esc(code)}</label>`).join("")}</div></fieldset>
      <fieldset><legend>Aircraft liveries</legend>
        ${input("Search livery catalogue", "livery_search", "", 'type=search placeholder="Name, simulator, variant or registration"')}
        <div data-acmi-livery-options class="acmi-grid"></div>
      </fieldset>
      <fieldset><legend>Operating cost responsibility</legend><div class="acmi-grid">
        ${Object.entries(acmiCosts).map(([key, label]) => select(label, key, [["pac", "PAC pays"], ["customer", "Customer pays"]], p.cost_policy[key] || "pac")).join("")}
      </div></fieldset>
      <fieldset><legend>Commercial routes</legend><div data-acmi-routes></div>${acmiButton("add-route", "Add route")}</fieldset>
      <fieldset><legend>Ordered service tiers</legend><p class="muted">Rate policy · ${esc(ratePolicy || "")}</p>
        <div data-acmi-tiers></div>${acmiButton("add-tier", "Add tier")}</fieldset>
    </form>`, acmiButton("validate", "Validate proposal") + acmiButton("save", "Save draft", true) + acmiButton("close", "Cancel"));

    const form = dialog.querySelector("form");
    const routeList = form.querySelector("[data-acmi-routes]");
    const tierList = form.querySelector("[data-acmi-tiers]");
    const service = () => form.querySelector('[name="service_model"]:checked').value;
    const aircraft = () => form.querySelector('[name="aircraft_commitment"]:checked').value;
    const picker = form.elements.customer_id;
    let customerSearch = 0, searchTimer;
    const setCustomers = (results, keep = customers.find(c => c.id === picker.value)) => {
      customers = results.slice();
      if (keep && !customers.some(c => c.id === keep.id)) customers.unshift(keep);
      picker.innerHTML = acmiOptions(customerChoices(customers), keep?.id || "");
    };
    form.elements.customer_search.oninput = event => {
      const current = ++customerSearch, q = event.target.value.trim();
      clearTimeout(searchTimer);
      searchTimer = setTimeout(async () => {
        try {
          const found = await api(acmiEndpoint + query({customer_lookup: 1, customer_q: q}));
          if (form.isConnected && current === customerSearch) setCustomers(found.customers);
        } catch (err) { if (form.isConnected) report(err.message, true); }
      }, 180);
    };
    const routes = () => [...routeList.children];
    const tiers = () => [...tierList.children];
    const value = (el, name) => el.querySelector(`[name="${name}"]`).value.trim();
    function addRoute(route = {}) {
      const id = route.route_id || acmiKey("route");
      routeList.insertAdjacentHTML("beforeend", `<div class="acmi-editor-item" data-route-id="${esc(id)}">
        <div class="acmi-grid">
          ${input("Origin ICAO", "origin", route.origin, "required maxlength=4")}
          ${input("Destination ICAO", "destination", route.destination, "required maxlength=4")}
          ${input("Planned block minutes", "planned_minutes", route.planned_minutes, "type=number min=1 step=1 required")}
          ${input("Payload profile reference (optional)", "payload_profile", route.payload_profile, "maxlength=100")}
        </div>${acmiButton("remove-route", "Remove route")}</div>`);
      syncRoutes();
      showModels();
    }
    function routeOptions() {
      return routes().map((r, i) => [r.dataset.routeId,
        `${value(r, "origin").toUpperCase() || "Origin"} → ${value(r, "destination").toUpperCase() || "Destination"} · Route ${i + 1}`]);
    }
    function syncRoutes() {
      const options = routeOptions();
      tierList.querySelectorAll('[name="route_id"]').forEach(el => {
        const current = el.value;
        el.innerHTML = acmiOptions([["", "Select route"], ...options], current);
      });
    }
    const tierPanel = (tier, model = service()) => tier.querySelector(`[data-service-panel="${model}"]`);
    const routeSelect = (label, key = "") => select(label, "route_id", [["", "Select route"], ...routeOptions()], key, "required");
    function addLink(tier, route = {}, model = service()) {
      const fixed = model === "fixed_timetable";
      tierPanel(tier, model).querySelector("[data-acmi-links]").insertAdjacentHTML("beforeend", `<div class="acmi-link">
        <div class="acmi-grid">${routeSelect("Authorized route", route.route_id)}
          ${fixed ? input("Departures per selected day", "frequency", route.frequency ?? 1, "type=number min=1 step=1 required")
            + input("Window opens (UTC)", "start_minute", acmiTime(route.start_minute ?? 0), "placeholder=00:00 required")
            + input("Window closes (UTC)", "end_minute", acmiTime(route.end_minute ?? 1440), "placeholder=24:00 required") : ""}</div>
        ${fixed ? `<fieldset><legend>Operating weekdays</legend><div class="acmi-checks">${acmiDays.map((day, i) =>
          `<label class="acmi-check"><input type="checkbox" name="day" value="${1 << i}" ${(route.operating_days ?? 31) & (1 << i) ? "checked" : ""}> ${day}</label>`).join("")}</div></fieldset>` : ""}
        ${acmiButton("remove-link", "Remove tier route")}</div>`);
    }
    function sequenceFields(box, saved) {
      const unit = value(box, "unit"), legs = box.querySelector("[data-acmi-sequence]");
      const previous = saved || [...legs.querySelectorAll("select")].map(el => el.value);
      const count = unit === "sector" ? 1 : unit === "round_trip" ? 2 : Math.max(2, previous.length);
      legs.innerHTML = Array.from({length: count}, (_, i) => `<div class="acmi-sequence-row">
        ${routeSelect("Sector " + (i + 1), previous[i])}
        ${unit === "sequence" && count > 2 ? acmiButton("remove-leg", "Remove sector") : ""}</div>`).join("");
      box.querySelector('[data-acmi-action="add-leg"]').hidden = unit !== "sequence";
    }
    function addCommitment(tier, item = {}) {
      const panel = tierPanel(tier, "flexible_frequency").querySelector("[data-acmi-links]");
      const id = item.commitment_id || acmiKey("commitment");
      panel.insertAdjacentHTML("beforeend", `<div class="acmi-link" data-commitment-id="${esc(id)}"><div class="acmi-grid">
        ${select("Fulfillment unit", "unit", Object.entries(acmiUnits), item.unit || "sector")}
        ${select("Operating period (UTC)", "period", [["daily","Daily"],["weekly","Weekly"],["monthly","Monthly"]], item.period || "weekly")}
        ${input("Required fulfillments", "required_count", item.required_count ?? 1, "required type=number min=1 step=1")}
      </div><div data-acmi-sequence></div><div class="acmi-actions">${acmiButton("add-leg", "Add sector")}
      ${acmiButton("remove-link", "Remove commitment")}</div></div>`);
      sequenceFields(panel.lastElementChild, item.route_ids);
    }
    function addTier(tier = {}, checked = !tierList.children.length) {
      const savedMinutes = tier.target_minutes || 0;
      const hasPartialHour = savedMinutes % 60 !== 0;
      const targetHours = savedMinutes && !hasPartialHour ? savedMinutes / 60 : "";
      tierList.insertAdjacentHTML("beforeend", `<article class="acmi-editor-item" data-acmi-tier>
        <div class="profile-bar"><h4 data-tier-index></h4><div class="acmi-actions">
          ${acmiButton("tier-up", "Move tier up")}${acmiButton("tier-down", "Move tier down")}</div></div>
        <div class="acmi-grid">
          ${input("Tier name", "tier_name", tier.name, "required maxlength=80")}
          <label>Monthly target (hours)
            <input name="target_hours" aria-label="Monthly target (hours)" inputmode="numeric" pattern="[0-9]+"
              placeholder="40" value="${targetHours}" ${hasPartialHour ? `data-saved-minutes="${savedMinutes}"` : "required"}>
            ${hasPartialHour ? `<small class="muted">Leave blank to keep the saved target of ${acmiBlock(savedMinutes)}.</small>` : ""}
          </label>
          ${input("Rate per block hour (USD)", "rate_cents", tier.rate_cents != null ? (tier.rate_cents / 100).toFixed(2) : "", "inputmode=decimal required")}
          <label class="acmi-check"><input type="radio" name="initial_tier" ${checked ? "checked" : ""}> Initial service tier</label>
        </div>
        ${Object.keys(acmiServices).map(model => `<div data-service-panel="${model}"><div data-acmi-links></div>
          ${model === "flexible_frequency" ? acmiButton("add-commitment", "Add commitment") : acmiButton("add-link", "Add tier route")}</div>`).join("")}
        <div class="acmi-actions">${acmiButton("remove-tier", "Remove tier")}</div></article>`);
      const added = tierList.lastElementChild;
      for (const model of ["fixed_timetable", "on_demand"]) {
        const initialRoutes = p.service_model === model && tier.routes?.length ? tier.routes : [{}];
        initialRoutes.forEach(link => addLink(added, link, model));
      }
      (tier.commitments?.length ? tier.commitments : [{}]).forEach(c => addCommitment(added, c));
      orderTiers();
      showModels();
    }
    function showModels() {
      const selected = service(), shared = aircraft() === "shared_fleet";
      const set = (box, hidden) => {
        box.hidden = hidden;
        box.querySelectorAll("input, select").forEach(el => { el.disabled = hidden; });
      };
      tierList.querySelectorAll("[data-service-panel]").forEach(box => set(box, box.dataset.servicePanel !== selected));
      set(form.elements.approved_aircraft_count.closest("label"), shared);
      set(form.querySelector("[data-acmi-divisions]"), !shared);
      form.querySelector("[data-acmi-fixed-note]").hidden = selected !== "fixed_timetable";
      routeList.querySelectorAll('[name="planned_minutes"]').forEach(el => {
        el.required = selected === "fixed_timetable";
      });
    }
    function orderTiers() {
      tiers().forEach((tier, i, all) => {
        tier.querySelector("[data-tier-index]").textContent = "Tier " + (i + 1);
        tier.querySelector('[data-acmi-action="tier-up"]').disabled = i === 0;
        tier.querySelector('[data-acmi-action="tier-down"]').disabled = i === all.length - 1;
      });
      if (!tierList.querySelector('[name="initial_tier"]:checked') && tierList.firstElementChild)
        tierList.firstElementChild.querySelector('[name="initial_tier"]').checked = true;
    }
    function targetMinutes(field) {
      if (field.value === "" && field.dataset.savedMinutes) return Number(field.dataset.savedMinutes);
      const total = Number(field.value) * 60;
      if (total < 60 || !Number.isSafeInteger(total)) throw new Error("Enter the monthly target in positive whole hours.");
      return total;
    }
    function minutes(raw) {
      if (!/^\d+:[0-5]\d$/.test(raw)) throw new Error("Enter operating windows as hours:minutes.");
      const [hours, mins] = raw.split(":");
      return Number(hours) * 60 + Number(mins);
    }
    function cents(raw) {
      if (!/^\d+(\.\d{1,2})?$/.test(raw)) throw new Error("Enter the rate in USD with up to two decimal places.");
      const [dollars, fraction = ""] = raw.split(".");
      const total = Number(dollars) * 100 + Number(fraction.padEnd(2, "0"));
      if (!Number.isSafeInteger(total)) throw new Error("The rate is too large.");
      return total;
    }
    function drawLiveries() {
      const types = new FormData(form).getAll("eligible_types");
      const query = form.elements.livery_search.value.trim().toLowerCase();
      const allTypes = [...new Set([...types, ...Object.keys(selectedLiveries).filter(k => selectedLiveries[k])])];
      const legacy = legacyLivery && !Object.hasOwn(selectedLiveries, "") ? legacyLivery : selectedLiveries[""];
      form.querySelector("[data-acmi-livery-options]").innerHTML = (legacy ? `<label>Historical selection
        <select data-livery-type=""><option value="">Clear historical selection</option><option value="${esc(legacy)}" selected>
        ${esc(catalogue.find(l => l.id === legacy)?.title || legacy)}</option></select></label>` : "") +
        allTypes.map(code => {
          const selected = selectedLiveries[code];
          const matches = catalogue.filter(l => l.type === code && types.includes(code) && acmiLiveryLabel(l).toLowerCase().includes(query));
          const previous = selected && !matches.some(l => l.id === selected) ? [[selected,
            (catalogue.find(l => l.id === selected) ? acmiLiveryLabel(catalogue.find(l => l.id === selected)) : selected + " (unavailable)") +
            (types.includes(code) ? "" : " · Aircraft no longer eligible")]] : [];
          return `<label>${esc(code)}<select data-livery-type="${esc(code)}">${acmiOptions([["", "No livery requirement"],
            ...previous, ...matches.map(l => [l.id, acmiLiveryLabel(l)])], selected)}</select></label>`;
        }).join("") + (allTypes.length ? "" : '<p>Select eligible aircraft types to see their liveries.</p>');
      form.querySelectorAll("[data-livery-type]").forEach(field => field.onchange = () => {
        selectedLiveries[field.dataset.liveryType] = field.value;
        drawLiveries();
      });
    }

    function payload() {
      const fields = new FormData(form);
      return {name: fields.get("name"), base: fields.get("base").trim().toUpperCase(), customer_id: fields.get("customer_id"),
        service_model: service(), aircraft_commitment: aircraft(),
        approved_aircraft_count: aircraft() === "dedicated" ? Number(fields.get("approved_aircraft_count")) : null,
        operating_divisions: fields.getAll("operating_divisions"), operating_restrictions: fields.get("operating_restrictions"),
        starts_at: Date.parse(fields.get("starts_at") + "Z") / 1000, ends_at: Date.parse(fields.get("ends_at") + "Z") / 1000,
        eligible_types: fields.getAll("eligible_types"), livery: (selectedLiveries[""] ?? legacyLivery) || null,
        type_liveries: Object.fromEntries(Object.entries(selectedLiveries).filter(([type, id]) => type && id)),
        cost_policy: Object.fromEntries(Object.keys(acmiCosts).map(key => [key, fields.get(key)])),
        routes: routes().map(r => ({route_id: r.dataset.routeId, origin: value(r, "origin").toUpperCase(),
          destination: value(r, "destination").toUpperCase(), planned_minutes: value(r, "planned_minutes") ? Number(value(r, "planned_minutes")) : null,
          payload_profile: value(r, "payload_profile") || null})),
        tiers: tiers().map((t, i) => {
          const links = [...tierPanel(t).querySelectorAll(".acmi-link")];
          const terms = {ordinal: i + 1, name: value(t, "tier_name"), rate_cents: cents(value(t, "rate_cents")),
            target_minutes: targetMinutes(t.querySelector('[name="target_hours"]')), routes: []};
          if (service() === "flexible_frequency") {
            terms.commitments = links.map(link => ({commitment_id: link.dataset.commitmentId,
              unit: value(link, "unit"), period: value(link, "period"), required_count: Number(value(link, "required_count")),
              route_ids: [...link.querySelectorAll('[name="route_id"]')].map(field => field.value)}));
          } else {
            terms.routes = links.map(link => ({route_id: value(link, "route_id"), ...(service() === "fixed_timetable" ? {
              frequency: Number(value(link, "frequency")),
              operating_days: [...link.querySelectorAll('[name="day"]:checked')].reduce((mask, day) => mask | Number(day.value), 0),
              start_minute: minutes(value(link, "start_minute")), end_minute: minutes(value(link, "end_minute"))
            } : {})}));
          }
          return terms;
        }),
        current_tier: tiers().findIndex(t => t.querySelector('[name="initial_tier"]').checked) + 1};
    }

    (p.routes.length ? p.routes : [{}]).forEach(addRoute);
    (p.tiers.length ? p.tiers : [{}]).forEach((t, i) => addTier(t, p.current_tier === i + 1));
    drawLiveries();
    form.oninput = event => {
      if (["eligible_types", "livery_search"].includes(event.target.name)) drawLiveries();
      if (event.target.closest("[data-acmi-routes]")) syncRoutes();
      if (event.target.name === "unit") sequenceFields(event.target.closest("[data-commitment-id]"));
      if (["service_model", "aircraft_commitment"].includes(event.target.name)) showModels();
      report("");
    };
    form.onsubmit = e => e.preventDefault();
    dialog.acmiEditor = {form, row, payload, action: duplicate ? "duplicate" : row ? "edit" : "create",
      edit(action, button) {
        const tier = button.closest("[data-acmi-tier]");
        if (action === "add-route") addRoute();
        if (action === "add-tier") addTier();
        if (action === "remove-route") { button.closest("[data-route-id]").remove(); syncRoutes(); }
        if (action === "remove-tier") tier.remove();
        if (action === "add-link") addLink(tier);
        if (action === "add-commitment") addCommitment(tier);
        if (action === "remove-link") button.closest(".acmi-link").remove();
        if (action === "add-leg" || action === "remove-leg") {
          const box = button.closest("[data-commitment-id]");
          const fields = [...box.querySelectorAll('[name="route_id"]')];
          const removed = button.closest(".acmi-sequence-row")?.querySelector("select");
          const ids = fields.filter(field => field !== removed).map(field => field.value);
          if (action === "add-leg") ids.push("");
          sequenceFields(box, ids);
        }
        if (action === "inline-customer") createInlineCustomer(created => setCustomers(customers, created));
        const selected = tierList.querySelector('[name="initial_tier"]:checked');
        if (action === "tier-up") tier.previousElementSibling?.before(tier);
        if (action === "tier-down") tier.nextElementSibling?.after(tier);
        if (selected?.isConnected) selected.checked = true;
        orderTiers();
      }};
  }

  function confirmAction(row, action) {
    const label = {award: "Award contract", discard: "Delete draft", tier: "Change service tier"}[action];
    const p = row.proposal;
    const explanation = {award: "Award fixes the initial commercial terms and records this decision. Operational activation remains unavailable.",
      discard: "This permanently removes the draft and its proposal history.",
      tier: "Review the effect on future preparations before confirming the new commercial tier."}[action];
    const initialTier = p.tiers.find(t => t.ordinal === p.current_tier);
    const summary = action === "award" && initialTier ? `<div class="acmi-award-summary">
      <p><b>${esc(row.customer.name)}</b> · ${esc(row.customer.code)}<br>${esc(acmiService(p))} · ${esc(acmiFleet(p))}
      ${p.approved_aircraft_count ? " · " + p.approved_aircraft_count + " approved" : ""}</p>
      <p>${acmiUtc(p.starts_at)} to ${acmiUtc(p.ends_at)} · ${esc(p.eligible_types.join(", "))}</p>
      <p>Initial tier <b>${esc(initialTier.name)}</b> · ${acmiRate(initialTier.rate_cents)} / BH · ${acmiMonthlyTarget(initialTier.target_minutes)} monthly target</p>
      ${tierEntitlements(p, initialTier)}</div>` : "";
    modal(label, `<p><b>${esc(p.name)}</b></p><p>${explanation}</p>${summary}<form data-acmi-confirm="${action}" class="acmi-grid">
      ${action === "tier" ? `<label>Target service tier <select name="tier" required>${acmiOptions([["", "Choose a tier"],
        ...p.tiers.filter(t => t.ordinal !== p.current_tier).map(t => [t.ordinal, t.name])], "")}</select></label>` : ""}
      ${action !== "discard" ? '<label>Administrative reason <textarea name="reason" required maxlength="500" rows="3"></textarea></label>' : ""}
      <label class="acmi-check"><input type="checkbox" name="confirmed" required> Confirm ${label.toLowerCase()}</label>
      <div data-tier-impact></div></form>`, (action === "tier" ? acmiButton("tier-preview", "Preview planning impact") : "") +
      acmiButton("apply", label, true) + acmiButton("back", "Back"));
    dialog.acmiRecord = row;
    dialog.tierToken = null;
    if (action === "tier") {
      const submit = dialog.querySelector('[data-acmi-action="apply"]');
      submit.disabled = true;
      dialog.querySelector('[name="tier"]').onchange = () => {
        dialog.tierToken = null;
        submit.disabled = true;
        dialog.querySelector("[data-tier-impact]").replaceChildren();
      };
    }
  }

  host.oninput = event => {
    if (!event.target.closest(".acmi-filters")) return;
    const name = event.target.name;
    filters[name] = event.target.value.trim();
    if (name === "customer") filteredCustomer = customer(filters.customer);
    if (name === "customer_q") filters.customer_page = 1;
    else filters.page = 1;
    clearTimeout(filterTimer);
    filterTimer = setTimeout(() => refresh().catch(err => report(err.message, true)), event.target.type === "search" ? 180 : 0);
  };
  host.onclick = async event => {
    const button = event.target.closest("button");
    if (!button || busy) return;
    const action = button.dataset.acmiAction;
    const row = dialog.acmiRecord;
    const editor = dialog.acmiEditor;
    if (button.closest("[data-acmi-offer]")) {
      editor.edit(action, button);
      report("");
      return;
    }
    if (!(action || button.dataset.acmiInspect || button.dataset.acmiCustomer)) return;
    busy = true;
    try {
      if (button.dataset.acmiInspect) await inspect(button.dataset.acmiInspect, button.dataset.acmiRevision);
      else if (button.dataset.acmiCustomer) await showCustomer(customer(button.dataset.acmiCustomer));
      else if (action === "close") dialog.close();
      else if (action === "refresh") {
        clearTimeout(filterTimer);
        await refresh("Catalogue refreshed.");
      }
      else if (action === "new") offerEditor(null);
      else if (action === "draft-for-customer") offerEditor(null, false, dialog.acmiCustomer);
      else if (action?.startsWith("associated-")) {
        await showCustomer(dialog.acmiCustomer, dialog.acmiCustomerPage + (action.endsWith("next") ? 1 : -1));
      } else if (action?.startsWith("history-")) {
        await inspect(row.id, row.proposal_revision, dialog.acmiHistoryPage + (action.endsWith("next") ? 1 : -1));
      } else if (["contracts-next", "contracts-previous", "customers-next", "customers-previous"].includes(action)) {
        filters[action.startsWith("contracts") ? "page" : "customer_page"] += action.endsWith("next") ? 1 : -1;
        await refresh();
      }
      else if (action === "edit" || action === "duplicate") offerEditor(row, action === "duplicate");
      else if (action === "add-customer") customerEditor(null);
      else if (action === "edit-customer") customerEditor(dialog.acmiCustomer);
      else if (action?.startsWith("jump-")) {
        if (action === "jump-customer") await showCustomer(row.customer);
        else dialog.querySelector("#acmi-" + action.slice(5))?.scrollIntoView({block:"start"});
      } else if (action === "coverage-month") {
        const month = dialog.querySelector('[name="coverage_month"]').value;
        if (month) await inspect(row.id, "", 1, 1, 1, "", month + "-01");
        dialog.querySelector("#acmi-coverage")?.scrollIntoView({block:"start"});
      } else if (action === "lifecycle") lifecycleForm(row);
      else if (action === "lifecycle-apply") {
        const form = dialog.querySelector("[data-lifecycle]");
        if (!form.reportValidity()) return;
        const fields = new FormData(form);
        const result = await post(contractPath(row.id) + "/lifecycle", {
          action:fields.get("action"), reason:fields.get("reason"), revision:row.revision, confirmed:true});
        await refresh();
        await inspect(result.id);
      } else if (action === "tier-preview") {
        const tier = dialog.querySelector('[name="tier"]');
        if (!tier.reportValidity()) return;
        const result = await post(contractPath(row.id) + "/tier", {action:"validate", tier:Number(tier.value), revision:row.revision});
        dialog.tierToken = result.token;
        const {added, retained, removed, superseded} = result.impact;
        dialog.querySelector("[data-tier-impact]").innerHTML = `<p>${added.length} newly eligible routes · ${retained.length} stable sector identities · ${removed.length} removed sectors · ${superseded.length} sectors to revise.</p>
          ${retained.length ? "<p>Reprepare stable identities under the new tier for Staff approval.</p>" : ""}`;
        dialog.querySelector('[data-acmi-action="apply"]').disabled = false;
      }
      else if (action === "back") await inspect(row.id);
      else if (action?.startsWith("op-")) await operationUI.action(action.slice(3), row, button.dataset.opId);
      else if (action?.startsWith("aircraft-log-")) {
        await inspect(row.id, "", dialog.acmiHistoryPage, dialog.acmiAircraftPage + (action.endsWith("next") ? 1 : -1));
        dialog.querySelector("details[open]")?.scrollIntoView({block: "nearest"});
      } else if (["aircraft-assign", "aircraft-substitute", "aircraft-release"].includes(action)) {
        aircraftCommand(row, action.slice(9), button.dataset.assignment);
      } else if (action === "aircraft-apply") {
        const form = dialog.querySelector("[data-aircraft-command]");
        if (!form.reportValidity()) return;
        const fields = new FormData(form);
        if (form.dataset.aircraftCommand !== "release" && !fields.get("asset_id")) {
          report("Choose an eligible aircraft.", true);
          return;
        }
        await post(contractPath(row.id) + "/aircraft", {action: form.dataset.aircraftCommand,
          assignment_id: form.dataset.assignment, asset_id: fields.get("asset_id"),
          revision: row.revision, confirmed: fields.get("confirmed") === "on", reason: fields.get("reason")});
        await inspect(row.id);
        report("Aircraft commitments updated.");
        refreshCore().catch(() => {});
      }
      else if (["award", "discard", "tier"].includes(action)) confirmAction(row, action);
      else if (action === "save-customer") {
        const form = dialog.querySelector("[data-customer-form]");
        const saved = await saveCustomer(form, dialog.acmiCustomer, message => report(message, true));
        if (!saved) return;
        await refresh();
        if (active()) await showCustomer(saved.customer);
      } else if (action === "apply") {
        const form = dialog.querySelector("[data-acmi-confirm]");
        if (!form.reportValidity()) return;
        const fields = new FormData(form), type = form.dataset.acmiConfirm;
        await post(contractPath(row.id) + "/" + type, {revision: row.revision, confirmed: true,
          reason: fields.get("reason"), tier: Number(fields.get("tier")), token: dialog.tierToken});
        await refresh();
        if (type === "discard") {
          dialog.close();
          report("Draft deleted.");
        } else await inspect(row.id);
      } else if (action === "validate-saved") {
        await post("/drafts", {action: "validate", id: row.id, revision: row.revision});
        report("Draft is valid under the current commercial policy.");
      } else if (action === "save" || action === "validate") {
        if (!editor.form.reportValidity()) return;
        const saved = await post("/drafts", {action: action === "save" ? editor.action : action,
          id: editor.row?.id, revision: editor.row?.revision, proposal: editor.payload()});
        if (action === "validate") report("Proposal is valid under the current commercial policy.");
        else { await refresh(); await inspect(saved.id); }
      }
    } catch (err) {
      if (active()) report(err.message, true);
    } finally { busy = false; }
  };
  dialog.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
  draw(); drawCustomers();
  if (S.pendingAcmiContract) {
    const id = S.pendingAcmiContract;
    S.pendingAcmiContract = null;
    try { await inspect(id); } catch (error) { if (active()) report(error.message, true); }
  }
}
