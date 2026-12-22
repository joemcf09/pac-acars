/* Staff ACMI Contracts */
const acmiEndpoint = "/api/staff/acmi";
const acmiCosts = {fuel: "Fuel", landing_fees: "Landing fees", handling: "Handling", navigation: "Navigation"};
const acmiDays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const acmiStatuses = {draft: "Draft proposal", awarded: "Awarded contract", positioning: "Positioning", active: "Active",
  suspended: "Suspended", draining: "Draining", completed: "Completed", terminated: "Terminated"};
const acmiCurrency = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD"});
const acmiDateTime = new Intl.DateTimeFormat("en-GB", {dateStyle: "medium", timeStyle: "short", timeZone: "UTC"});
const acmiRate = cents => acmiCurrency.format(cents / 100);
const acmiUtc = value => value ? acmiDateTime.format(new Date(value * 1000)) + "Z" : "—";
const acmiTime = minutes => `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
const acmiBlock = minutes => `${Math.floor(minutes / 60).toLocaleString()}h ${String(minutes % 60).padStart(2, "0")}m`;
const acmiOptions = (items, current) => items.map(([value, label]) =>
  `<option value="${esc(value)}"${String(value) === String(current) ? " selected" : ""}>${esc(label)}</option>`).join("");
const acmiButton = (action, label, primary = false) =>
  `<button type="button" class="btn small${primary ? "" : " ghost"}" data-acmi-action="${action}">${label}</button>`;

async function staffAcmiAvailable() {
  try { return (await api(acmiEndpoint + "?availability=1")).available === true; }
  catch (err) { if (![403, 404].includes(err.status)) console.warn(err.message); return false; }
}

async function staffAcmi() {
  const host = $("#staffBody");
  host.innerHTML = '<p role="status">Loading ACMI Contracts…</p>';
  const active = () => host.isConnected && !$("#view-staff").hidden && S.staffTab === "acmi";
  let data, filters = {query: "", status: "", customer: ""}, busy = false;
  const contractPath = id => "/contracts/" + encodeURIComponent(id);
  const customer = id => data.customers.find(c => c.id === id);
  const customerName = id => customer(id)?.name || id;
  const load = () => api(acmiEndpoint);
  const post = (path, body) => api(acmiEndpoint + path, {
    method: "POST", headers: {"Content-Type": "application/json", "X-ACMI-CSRF": data.csrf}, body
  });

  try { data = await load(); }
  catch (err) { if (active()) host.textContent = err.message; return; }
  if (!active()) return;

  host.innerHTML = `<section class="panel acmi-management">
    <div class="profile-bar"><div><h2>ACMI Contracts</h2><p class="muted">Commercial proposals and awards. Operational activation is unavailable.</p></div>
      <div class="acmi-actions">${acmiButton("refresh", "Refresh")}${data.can_edit ? acmiButton("new", "New draft", true) : ""}</div></div>
    <div class="row acmi-filters">
      <label>Search contracts <input type="search" name="query" placeholder="Contract, customer, base or type"></label>
      <label>Lifecycle <select name="status">${acmiOptions([["", "All statuses"], ...data.statuses.map(s => [s, acmiStatuses[s]])], "")}</select></label>
      <label>Customer <select name="customer"></select></label>
    </div>
    <div data-acmi-catalogue></div>
    <section class="acmi-customers"><div class="profile-bar"><h3>Customers</h3>
      ${data.full_staff ? acmiButton("add-customer", "New customer") : ""}</div><div data-acmi-customers></div></section>
    <p data-acmi-page-status role="status"></p>
    <dialog class="acmi-dialog wide" aria-labelledby="acmiDialogTitle"></dialog>
  </section>`;
  const dialog = host.querySelector("dialog");
  const customerFilter = host.querySelector('[name="customer"]');
  const pageStatus = host.querySelector("[data-acmi-page-status]");

  function draw() {
    const needle = filters.query.trim().toLowerCase();
    const visible = data.contracts.filter(row =>
      (!filters.status || row.status === filters.status) && (!filters.customer || row.customer_id === filters.customer)
      && [row.id, row.name, customerName(row.customer_id), customer(row.customer_id)?.code, row.base, ...row.eligible_types]
        .join(" ").toLowerCase().includes(needle));
    host.querySelector("[data-acmi-catalogue]").innerHTML = visible.length ? `<div class="table-wrap acmi-table-wrap"><table class="staff-table">
      <thead><tr><th>Contract / customer</th><th>Status</th><th>Base / dates (UTC)</th><th>Eligible fleet</th><th>Service tier</th><th></th></tr></thead>
      <tbody>${visible.map(r => `<tr><td><b>${esc(r.name)}</b><small>${esc(customerName(r.customer_id))}</small></td>
        <td><span class="tag">${esc(acmiStatuses[r.status])}</span></td>
        <td><b>${esc(r.base)}</b><small>${acmiUtc(r.starts_at)}<br>to ${acmiUtc(r.ends_at)}</small></td>
        <td>${esc(r.eligible_types.join(", ") || "—")}<small>${r.approved_aircraft_count} approved</small></td>
        <td>${r.tier ? `<b>${esc(r.tier.name)}</b><small>${acmiRate(r.tier.rate_cents)} / BH<br>${acmiBlock(r.tier.target_minutes)} / month</small>` : "—"}</td>
        <td><button type="button" class="btn small ghost" data-acmi-inspect="${esc(r.id)}" aria-label="Inspect ${esc(r.name)}">Inspect</button></td></tr>`).join("")}
      </tbody></table></div>` : '<p class="muted">No matching contracts.</p>';
  }

  function drawCustomers() {
    customerFilter.innerHTML = acmiOptions([["", "All customers"], ...data.customers.map(c => [c.id, c.name])], filters.customer);
    host.querySelector("[data-acmi-customers]").innerHTML = data.customers.length ? `<div class="acmi-customer-grid">
      ${data.customers.map(c => {
        const count = data.contracts.filter(r => r.customer_id === c.id).length;
        return `<article><b>${esc(c.name)}</b><small>${esc(c.code)} · ${c.active ? "Available" : "Unavailable"} ·
          ${count} contract${count === 1 ? "" : "s"}</small>
          <button type="button" class="btn small ghost" data-acmi-customer="${esc(c.id)}" aria-label="Inspect customer ${esc(c.name)}">Inspect</button></article>`;
      }).join("")}</div>` : '<p class="muted">No customers yet.</p>';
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
    const fresh = await load();
    if (!active()) return;
    if (fresh.can_edit !== data.can_edit || fresh.full_staff !== data.full_staff) {
      await staffAcmi();
      return;
    }
    data = fresh;
    draw(); drawCustomers(); report(message);
  }

  function showCustomer(row) {
    const linked = data.contracts.filter(r => r.customer_id === row.id);
    modal(row.name, `<p>${esc(row.code)} · ${row.active ? "Available for new contracts" : "Unavailable for new contracts"}</p>
      ${row.branding ? `<p>Brand label · ${esc(row.branding)}</p>` : ""}
      <h3>Associated contracts</h3>
      ${linked.length ? `<ul>${linked.map(r => `<li><button type="button" class="btn ghost small" data-acmi-inspect="${esc(r.id)}">${esc(r.name)}</button> ${esc(acmiStatuses[r.status])}</li>`).join("")}</ul>`
        : '<p class="muted">No associated contracts.</p>'}`,
      data.full_staff ? acmiButton("edit-customer", "Edit customer", true) : "", true);
    dialog.dataset.customerId = row.id;
  }

  function customerEditor(row) {
    modal(row ? "Edit customer" : "New customer", `<form data-customer-form class="acmi-grid">
      <label>Customer code <input name="code" required maxlength="20" value="${esc(row?.code || "")}" ${row ? "readonly" : ""}></label>
      <label>Display name <input name="name" required maxlength="120" value="${esc(row?.name || "")}"></label>
      <label>Brand label (optional) <input name="branding" maxlength="100" value="${esc(row?.branding || "")}"></label>
      <label class="acmi-check"><input name="active" type="checkbox" ${!row || row.active ? "checked" : ""}> Available for new contracts</label>
    </form>`, acmiButton("save-customer", "Save customer", true) + acmiButton("close", "Cancel"));
    dialog.dataset.customerId = row?.id || "";
  }

  async function inspect(id, proposalRevision = "") {
    const row = await api(acmiEndpoint + contractPath(id) + (proposalRevision ? "?proposal_revision=" + proposalRevision : ""));
    if (!active()) return;
    const p = row.proposal, historical = row.proposal_revision != null;
    const draft = historical || row.status === "draft";
    const routes = new Map(p.routes.map(r => [r.route_id, r]));
    const routeName = r => r ? r.origin + " → " + r.destination : "Unknown route";
    modal(p.name, `<p class="muted">${historical ? "Historical draft proposal" : esc(acmiStatuses[row.status])} · Revision ${row.proposal_revision ?? row.revision}
      ${!historical && row.current_version ? ` · Terms version ${row.current_version}` : ""}</p>
      <dl class="acmi-facts"><div><dt>Customer</dt><dd>${esc(customerName(p.customer_id))}</dd></div>
        <div><dt>Operating base</dt><dd>${esc(p.base)}</dd></div>
        <div><dt>Effective from</dt><dd>${acmiUtc(p.starts_at)}</dd></div>
        <div><dt>Expires (exclusive)</dt><dd>${acmiUtc(p.ends_at)}</dd></div>
        <div><dt>Approved aircraft</dt><dd>${p.approved_aircraft_count} · ${esc(p.eligible_types.join(", ") || "—")}</dd></div>
        <div><dt>Contract ID</dt><dd>${esc(row.id)}</dd></div>
        ${p.livery ? `<div><dt>Livery</dt><dd>${esc(data.liveries?.[p.livery] || p.livery)}</dd></div>` : ""}</dl>
      <h3>Operating cost responsibility</h3>
      <dl class="acmi-facts">${Object.entries(acmiCosts).map(([key, label]) =>
        `<div><dt>${label}</dt><dd>${p.cost_policy[key] === "customer" ? "Customer" : p.cost_policy[key] === "pac" ? "PAC" : "Unspecified"}</dd></div>`).join("")}</dl>
      <h3>Commercial route requirements</h3>
      ${p.routes.length ? `<ul class="acmi-route-list">${p.routes.map(r => `<li><b>${esc(routeName(r))}</b> · ${acmiBlock(r.planned_minutes)}
        ${r.payload_profile ? ` · Payload profile ${esc(r.payload_profile)}` : ""}
        ${r.flight_number ? ` · Historical number ${esc(r.flight_number)}` : ""}</li>`).join("")}</ul>`
        : '<p class="muted">No route requirements configured.</p>'}
      <h3>Service tiers</h3>
      <div class="acmi-tiers">${p.tiers.map(t => `<article><h4>${t.ordinal}. ${esc(t.name)} ${p.current_tier === t.ordinal
        ? `<span class="tag">${draft ? "Proposed initial tier" : "Current tier"}</span>` : ""}</h4>
        <p><b>${acmiRate(t.rate_cents)} / BH</b> · ${acmiBlock(t.target_minutes)} monthly target</p>
        <p class="muted">${row.summaries[t.ordinal].weekly_departures} departures per week ·
        ${acmiBlock(row.summaries[t.ordinal].weekly_minutes)} indicative planned block time per week</p>
        <ul>${t.routes.map(r => `<li><b>${esc(routeName(routes.get(r.route_id)))}</b> · ${r.frequency} per selected day ·
          ${acmiDays.filter((_, day) => (r.operating_days & (1 << day))).join(", ")} · ${acmiTime(r.start_minute)}–${acmiTime(r.end_minute)}Z</li>`).join("")}</ul>
        </article>`).join("") || '<p class="muted">No tiers configured.</p>'}</div>
      <h3>Administrative history</h3>
      ${row.history.length ? `<ol class="acmi-history">${row.history.map(e => `<li>
        <b>${esc(({create: "Draft created", edit: "Draft edited", duplicate: "Draft duplicated", award: "Commercial award",
          tier_change: "Service tier changed"})[e.action] || e.action)}</b> · ${acmiUtc(e.at)} · ${esc(e.actor)}
        ${e.action === "tier_change" ? `<small>Terms version ${e.new_state?.version} · Tier ${e.old_state?.tier} → ${e.new_state?.tier}</small>` : ""}
        ${e.new_state?.revision != null ? `<small>Revision ${e.new_state.revision}</small>` : ""}
        <p>${esc(e.reason)}</p>
        ${["create", "edit", "duplicate"].includes(e.action) && e.new_state?.revision != null
          ? `<button type="button" class="btn small ghost" data-acmi-inspect="${esc(row.id)}"
               data-acmi-revision="${e.new_state.revision}">Inspect proposal revision ${e.new_state.revision}</button>` : ""}</li>`).join("")}</ol>` : '<p class="muted">No history recorded.</p>'}`,
      `${!historical && draft && data.can_edit ? acmiButton("edit", "Edit draft") + acmiButton("duplicate", "Duplicate draft") + acmiButton("validate-saved", "Validate draft") : ""}
       ${!historical && draft && data.full_staff ? acmiButton("discard", "Delete draft") + acmiButton("award", "Award contract", true) : ""}
       ${!historical && row.status === "awarded" && data.full_staff && p.tiers.length > 1 ? acmiButton("tier", "Change service tier", true) : ""}
       ${historical ? acmiButton("back", "Current contract") : ""}`, true);
    dialog.acmiRecord = row;
  }

  function offerEditor(row, duplicate = false) {
    const initial = {customer_id: "", name: "", base: "", starts_at: 0, ends_at: 0, approved_aircraft_count: 1,
      eligible_types: [], cost_policy: {}, livery: "", routes: [], tiers: [], current_tier: 1};
    const p = row?.proposal || initial;
    const input = (label, key, value, args = "") =>
      `<label>${label}<input name="${key}" value="${esc(value ?? "")}" ${args}></label>`;
    const select = (label, key, values, current, required = "") =>
      `<label>${label}<select name="${key}" aria-label="${label}" ${required}>${acmiOptions(values, current)}</select></label>`;
    const iso = v => v ? new Date(v * 1000).toISOString().slice(0, 19) : "";
    const available = data.customers.filter(c => c.active || c.id === p.customer_id);
    const types = {...data.fleet};
    p.eligible_types.forEach(code => { types[code] ||= code + " (unavailable)"; });
    const ratePolicy = data.rate_limits ? `${acmiRate(data.rate_limits[0])}–${acmiRate(data.rate_limits[1])} per block hour` : data.rate_error;
    const livery = {...data.liveries};
    if (p.livery && !livery[p.livery]) livery[p.livery] = p.livery + " (unavailable)";
    modal(duplicate ? "Duplicate draft" : row ? "Edit draft" : "New draft", `<form data-acmi-offer>
      <div class="acmi-grid">
        ${input("Contract name", "name", duplicate ? (p.name.slice(0, 113) + " (copy)") : p.name, "required maxlength=120")}
        ${select("Customer", "customer_id", [["", "Select customer"], ...available.map(c => [c.id, c.name + (c.active ? "" : " (unavailable)")])], p.customer_id, "required")}
        ${input("Operating base (ICAO)", "base", p.base, "required maxlength=4")}
        ${select("Approved aircraft count", "approved_aircraft_count", [[1, "1 aircraft"], [2, "2 aircraft"]], p.approved_aircraft_count)}
        ${input("Effective from (UTC)", "starts_at", iso(p.starts_at), "type=datetime-local step=1 required")}
        ${input("Expires (UTC, exclusive)", "ends_at", iso(p.ends_at), "type=datetime-local step=1 required")}
        ${select("Livery (optional)", "livery", [["", "No livery"], ...Object.entries(livery)], p.livery)}
      </div>
      <fieldset><legend>Eligible aircraft types</legend><div class="acmi-checks">${Object.entries(types).map(([code, name]) =>
        `<label class="acmi-check" title="${esc(name)}"><input type="checkbox" name="eligible_types" value="${esc(code)}"
          ${p.eligible_types.includes(code) ? "checked" : ""}> ${esc(code)}</label>`).join("")}</div></fieldset>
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
    const routes = () => [...routeList.children];
    const tiers = () => [...tierList.children];
    const value = (el, name) => el.querySelector(`[name="${name}"]`).value.trim();
    function addRoute(route = {}) {
      const id = route.route_id || "route-" + Array.from(crypto.getRandomValues(new Uint32Array(3)), n => n.toString(16).padStart(8, "0")).join("");
      routeList.insertAdjacentHTML("beforeend", `<div class="acmi-editor-item" data-route-id="${esc(id)}">
        <div class="acmi-grid">
          ${input("Origin ICAO", "origin", route.origin, "required maxlength=4")}
          ${input("Destination ICAO", "destination", route.destination, "required maxlength=4")}
          ${input("Planned block minutes", "planned_minutes", route.planned_minutes, "type=number min=1 step=1 required")}
          ${input("Payload profile reference (optional)", "payload_profile", route.payload_profile, "maxlength=100")}
        </div>${acmiButton("remove-route", "Remove route")}</div>`);
      syncRoutes();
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
    function addLink(tier, route = {}) {
      tier.querySelector("[data-acmi-links]").insertAdjacentHTML("beforeend", `<div class="acmi-link">
        <div class="acmi-grid">${select("Authorized route", "route_id", [["", "Select route"], ...routeOptions()], route.route_id || "", "required")}
          ${input("Departures per selected day", "frequency", route.frequency ?? 1, "type=number min=1 step=1 required")}
          ${input("Window opens (UTC)", "start_minute", acmiTime(route.start_minute ?? 0), "placeholder=00:00 required")}
          ${input("Window closes (UTC)", "end_minute", acmiTime(route.end_minute ?? 1440), "placeholder=24:00 required")}</div>
        <fieldset><legend>Operating weekdays</legend><div class="acmi-checks">${acmiDays.map((day, i) =>
          `<label class="acmi-check"><input type="checkbox" name="day" value="${1 << i}" ${(route.operating_days ?? 31) & (1 << i) ? "checked" : ""}> ${day}</label>`).join("")}</div></fieldset>
        ${acmiButton("remove-link", "Remove tier route")}</div>`);
    }
    function addTier(tier = {}, checked = !tierList.children.length) {
      tierList.insertAdjacentHTML("beforeend", `<article class="acmi-editor-item" data-acmi-tier>
        <div class="profile-bar"><h4 data-tier-index></h4><div class="acmi-actions">
          ${acmiButton("tier-up", "Move tier up")}${acmiButton("tier-down", "Move tier down")}</div></div>
        <div class="acmi-grid">
          ${input("Tier name", "tier_name", tier.name, "required maxlength=80")}
          ${input("Monthly target (HH:MM)", "target_minutes", tier.target_minutes ? acmiTime(tier.target_minutes) : "", "placeholder=100:00 required")}
          ${input("Rate per block hour (USD)", "rate_cents", tier.rate_cents != null ? (tier.rate_cents / 100).toFixed(2) : "", "inputmode=decimal required")}
          <label class="acmi-check"><input type="radio" name="initial_tier" ${checked ? "checked" : ""}> Initial service tier</label>
        </div>
        <div data-acmi-links></div><div class="acmi-actions">${acmiButton("add-link", "Add tier route")}${acmiButton("remove-tier", "Remove tier")}</div></article>`);
      const added = tierList.lastElementChild;
      (tier.routes?.length ? tier.routes : [{}]).forEach(link => addLink(added, link));
      orderTiers();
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
    function minutes(raw) {
      if (!/^\d+:[0-5]\d$/.test(raw)) throw new Error("Enter block targets and operating windows as hours:minutes.");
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
    function payload() {
      const fields = new FormData(form);
      return {name: fields.get("name"), base: fields.get("base").trim().toUpperCase(), customer_id: fields.get("customer_id"),
        approved_aircraft_count: Number(fields.get("approved_aircraft_count")),
        starts_at: Date.parse(fields.get("starts_at") + "Z") / 1000, ends_at: Date.parse(fields.get("ends_at") + "Z") / 1000,
        eligible_types: fields.getAll("eligible_types"), livery: fields.get("livery") || null,
        cost_policy: Object.fromEntries(Object.keys(acmiCosts).map(key => [key, fields.get(key)])),
        routes: routes().map(r => ({route_id: r.dataset.routeId, origin: value(r, "origin").toUpperCase(),
          destination: value(r, "destination").toUpperCase(), planned_minutes: Number(value(r, "planned_minutes")),
          payload_profile: value(r, "payload_profile") || null})),
        tiers: tiers().map((t, i) => ({ordinal: i + 1, name: value(t, "tier_name"), rate_cents: cents(value(t, "rate_cents")),
          target_minutes: minutes(value(t, "target_minutes")), routes: [...t.querySelectorAll(".acmi-link")].map(link =>
            ({route_id: value(link, "route_id"), frequency: Number(value(link, "frequency")),
              operating_days: [...link.querySelectorAll('[name="day"]:checked')].reduce((mask, day) => mask | Number(day.value), 0),
              start_minute: minutes(value(link, "start_minute")), end_minute: minutes(value(link, "end_minute"))}))})),
        current_tier: tiers().findIndex(t => t.querySelector('[name="initial_tier"]').checked) + 1};
    }

    (p.routes.length ? p.routes : [{}]).forEach(addRoute);
    (p.tiers.length ? p.tiers : [{}]).forEach((t, i) => addTier(t, p.current_tier === i + 1));
    form.oninput = event => { if (event.target.closest("[data-acmi-routes]")) syncRoutes(); report(""); };
    form.onsubmit = e => e.preventDefault();
    dialog.acmiEditor = {form, row, payload, action: duplicate ? "duplicate" : row ? "edit" : "create",
      edit(action, button) {
        const tier = button.closest("[data-acmi-tier]");
        if (action === "add-route") addRoute();
        if (action === "add-tier") addTier();
        if (action === "remove-route") { button.closest("[data-route-id]").remove(); syncRoutes(); }
        if (action === "remove-tier") tier.remove();
        if (action === "add-link") addLink(tier);
        if (action === "remove-link") button.closest(".acmi-link").remove();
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
      tier: "The selected tier becomes the current commercial tier. SOC services are unaffected."}[action];
    modal(label, `<p><b>${esc(p.name)}</b></p><p>${explanation}</p><form data-acmi-confirm="${action}" class="acmi-grid">
      ${action === "tier" ? `<label>Target service tier <select name="tier" required>${acmiOptions([["", "Choose a tier"],
        ...p.tiers.filter(t => t.ordinal !== p.current_tier).map(t => [t.ordinal, t.name])], "")}</select></label>` : ""}
      ${action !== "discard" ? '<label>Administrative reason <textarea name="reason" required maxlength="500" rows="3"></textarea></label>' : ""}
      <label class="acmi-check"><input type="checkbox" name="confirmed" required> Confirm ${label.toLowerCase()}</label>
      </form>`, acmiButton("apply", label, true) + acmiButton("back", "Back"));
    dialog.acmiRecord = row;
  }

  host.querySelector(".acmi-filters").oninput = event => {
    filters[event.target.name] = event.target.value;
    draw();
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
      else if (button.dataset.acmiCustomer) showCustomer(customer(button.dataset.acmiCustomer));
      else if (action === "close") dialog.close();
      else if (action === "refresh") await refresh("Catalogue refreshed.");
      else if (action === "new") offerEditor(null);
      else if (action === "edit" || action === "duplicate") offerEditor(row, action === "duplicate");
      else if (action === "add-customer") customerEditor(null);
      else if (action === "edit-customer") customerEditor(customer(dialog.dataset.customerId));
      else if (action === "back") await inspect(row.id);
      else if (["award", "discard", "tier"].includes(action)) confirmAction(row, action);
      else if (action === "save-customer") {
        const form = dialog.querySelector("[data-customer-form]");
        if (!form.reportValidity()) return;
        const body = Object.fromEntries(new FormData(form));
        const existing = customer(dialog.dataset.customerId);
        const saved = await post("/customers", {...body, active: body.active === "on", id: existing?.id, revision: existing?.revision});
        await refresh();
        if (active()) showCustomer(customer(saved.id));
      } else if (action === "apply") {
        const form = dialog.querySelector("[data-acmi-confirm]");
        if (!form.reportValidity()) return;
        const fields = new FormData(form), type = form.dataset.acmiConfirm;
        await post(contractPath(row.id) + "/" + type, {revision: row.revision, confirmed: true,
          reason: fields.get("reason"), tier: Number(fields.get("tier"))});
        if (type === "discard") dialog.close();
        await refresh(type === "discard" ? "Draft deleted." : "");
        if (type !== "discard") await inspect(row.id);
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
}
