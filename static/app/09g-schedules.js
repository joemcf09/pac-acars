/* Staff timetable and scheduling editor. Pilot mission and booking views use their existing routes. */
async function staffSchedules(host = $("#staffBody")) {
  const root = "/api/staff/schedules";
  const owningView = currentView(host.closest("#view-operations") ? "operations" : "staff");
  const active = () => host.isConnected && owningView();
  const grants = key => !!S.me?.staff_ceo || hasRoleGrant("schedules." + key);
  const can = action => grants("flights." + action);
  const weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const date = aviation.day(Date.now()/1000);
  const afterDays = aviation.shift;
  const utc = aviation.stamp;
  const number = row => row.namespace + row.number;
  const route = row => row.origin + " → " + row.destination;
  const cancellationReason = reason => ({NO_PILOT_ASSIGNED:"No pilot assigned",BOOKING_EXPIRED:"Booking expired"})[reason] || reason;
  const validity = terms => terms.validity || (!terms.end ? "indefinite" : terms.start === terms.end ? "once" : "seasonal");
  const dateLabel = terms => !terms.start ? (terms.end ? "Through " + aviation.date(terms.end) : "Indefinite")
    : validity(terms) === "once" ? aviation.date(terms.start)
    : aviation.date(terms.start) + (terms.end ? " – " + aviation.date(terms.end) : " onward");
  const weekdayOf = day => (new Date(day + "T00:00:00Z").getUTCDay() + 6) % 7;
  let workspace = {};
  const airportCities = {};
  let sequence = 0;
  const desk = S.scheduleDesk ||= {query: {}, time: {start: date, end: afterDays(date, 6)}, selected: new Map()};
  const entry = new URLSearchParams(location.hash.split("?")[1]);
  const legacyEntry = entry.get("legacy");
  let selectedTab = legacyEntry || entry.get("tab") === "rotations" ? "rotations" : "schedules";
  let scheduleQuery = desk.query;
  let timeQuery = desk.time;
  let timeMode = "dated";
  let recurringPage = 1;
  const selected = desk.selected;
  const selection = status => [...selected.values()].filter(row => !status || row.state === status);
  const commandRows = rows => rows.map(({id, version}) => ({id, version}));
  const applicable = value => value.filter(row => row.version !== null);
  const bulkLimit = 5000, ordinaryLimit = 25;
  const length = mins => [Math.floor(mins / 60), mins % 60].map(part=>String(part).padStart(2,"0")).join(":");
  const blockMinutes = value => {
    const parts = /^(\d{2}):([0-5]\d)$/.exec(value);
    const minutes = parts ? Number(parts[1]) * 60 + Number(parts[2]) : 0;
    return minutes >= 1 && minutes <= 1440 ? minutes : "";
  };
  const basic = terms => terms.scheduling_model === "basic";
  const statusName = row => row.state === "draft" && !basic(row.terms) && row.terms.legs.some(leg => !leg.departure) ? "Timing needed"
    : row.state === "draft" && !Object.keys(row.terms.numbers).length ? "Number needed"
      : row.state === "draft" ? "Ready for review" : row.state;
  const queries = (path, filters) => root + path + "?" + new URLSearchParams(Object.entries(filters).filter(([, value]) => value !== ""));
  const btn = (action, name, style = "ghost") => `<button type="button" class="btn ${style}" data-soc-action="${action}">${name}</button>`;
  const help = {
    editor_model: "Basic lets pilots depart flexibly without dated timetable sectors. Advanced creates dated departures from operating days and published times.",
    scheduling_model: "Basic services have flexible departures. Advanced services use a dated timetable.",
    group: "A schedule group is an optional label used to organize, filter and bulk-edit related services.",
    block_id: "Blocks limit numbers by operating namespace, range, parity and customer. Reserved or already assigned numbers may be unavailable.",
    allocation_block: "Numbers come from this namespace and range, subject to parity, reservations and existing assignments.",
    validity: "Indefinite services continue until revised or withdrawn. Seasonal services end on the selected date. One-time services run on one date.",
    offset: "The departure day relative to the first sector’s service date. Use 0 for the same day and 1 for the following day.",
    route: "The legacy route must match these airports. Linking it preserves the route association used by existing planning and booking flows.",
    legacy_route: "An optional existing route ID with the same origin and destination.",
    block: "Enter elapsed gate-to-gate time. With automatic estimation selected, changing aircraft or route can refresh the value.",
    aircraft_assignment: "Restricted assignment admits only designated equipment. Flexible assignment prefers listed types and can offer other eligible aircraft.",
    contract_id: "ACMI schedules require restricted aircraft assignment. Managed agreements use the commercial workflow for publication.",
    turn: "Minimum elapsed minutes after the previous sector arrives before this sector can depart."
  };
  const fieldHelp = (label, name, control) => help[name]
    ? staffHelpField(label, control, help[name]) : `<label>${label}${control}</label>`;
  const field = (label, name, type = "text", value = "", extra = "") =>
    fieldHelp(label, name, `<input name="${name}" type="${type}" value="${esc(String(value ?? ""))}" ${extra}>`);
  const select = (label, name, items, chosen = "") => fieldHelp(label, name, `<select name="${name}" aria-label="${esc(label)}">
    ${items.map(([key, value]) => `<option value="${esc(String(key))}" ${String(key) === String(chosen) ? "selected" : ""}>${esc(value)}</option>`).join("")}
    </select>`);
  const labelPicker = (label, name, value, values, help = "") =>
    field(label, name, "text", value, `list="soc-label-${name}" maxlength="${name.includes("group") ? 60 : 48}"`) +
    `<datalist id="soc-label-${name}">${values.map(text => `<option value="${esc(text)}"></option>`).join("")}</datalist>` +
    (help ? `<small>${esc(help)}</small>` : "");
  const groupPicker = value => labelPicker("Schedule group", "group", value, workspace.groups || []);
  const rowData = form => Object.fromEntries(new FormData(form));
  const messages = (rows, style) => rows?.length
    ? `<ul class="${style}">${rows.map(row => `<li>${esc(typeof row === "string" ? row : [row.date, row.row && `Row ${row.row}`, row.field, row.message].filter(Boolean).join(" · "))}</li>`).join("")}</ul>` : "";
  const table = (headers, rows, label = "Schedule results") => `<div class="table-wrap soc-table" tabindex="0" role="region" aria-label="${esc(label)}"><table class="staff-table">
    <thead><tr>${headers.map(h => `<th scope="col">${h}</th>`).join("")}</tr></thead><tbody>
    ${rows.map(row => `<tr>${row.map(cell => `<td>${cell}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  const click = (target, handler) => {
    if (!target) return;
    target.onclick = async () => {
      if (target.disabled) return;
      target.disabled = true;
      try { await handler(); } catch (error) { if (active()) toast(error.message); }
      finally { if (target.isConnected) target.disabled = false; }
    };
  };
  const clickAction = (container, key, handler) => click(container.querySelector(`[data-soc-action="${key}"]`), handler);
  const submit = (form, handler) => {
    form.onsubmit = async event => {
      event.preventDefault();
      const src = event.submitter;
      if (src?.disabled) return;
      if (src) src.disabled = true;
      try { await handler(rowData(form)); } catch (error) { if (active()) toast(error.message); }
      finally { if (src?.isConnected) src.disabled = false; }
    };
  };

  async function write(path, body) {
    try {
      return await api(root + path, {method: "POST", body, headers: {
        "Content-Type": "application/json", "X-Schedule-CSRF": workspace.csrf || ""
      }});
    } catch (error) {
      if (error.status === 403) refreshStaffAuthorization();
      throw error;
    }
  }

  host.innerHTML = `<section class="soc">
    <div class="profile-bar"><h1>Scheduled Operations Center</h1>
      ${hasRoleGrant("company.acmi.view")
        ? '<button type="button" class="btn ghost small" data-soc-acmi hidden>ACMI Contracts</button>' : ""}</div>
    <nav class="soc-tabs" aria-label="Scheduling views"></nav>
    <div class="soc-workstation">
      <div data-soc-dock></div>
      <div data-soc-panel aria-busy="true"><p role="status">Loading schedules…</p></div>
    </div>
    </section>`;
  const panel = host.querySelector("[data-soc-panel]");
  const dock = host.querySelector("[data-soc-dock]");
  const nav = host.querySelector(".soc nav");
  const acmiLink = host.querySelector("[data-soc-acmi]");
  if (acmiLink) {
    click(acmiLink, () => { show("staff/acmi"); });
    staffAcmiAvailable().then(available => {
      if (active() && acmiLink.isConnected) acmiLink.hidden = !available;
    });
  }
  if (can("view")) {
    try { workspace = await api(root + "/workspace"); }
    catch (error) {
      if (active()) panel.textContent = error.message;
      return;
    }
  }
  if (!active()) return;
  const sections = [["schedules", "Schedules"], ["timetable", "Timetable"], ["rotations", workspace.operating_mode === "soc" ? "Operational Rotations" : "Rotations"]];
  if ((can("import") && can("create")) || can("export")) sections.push(["csv", "Import and export"]);
  if (grants("policy.manage")) sections.push(["policy", "Scheduling policy"]);

  async function view(section, focus = false) {
    const request = ++sequence;
    if (selectedTab !== section) dock.replaceChildren();
    selectedTab = section;
    desk.query = scheduleQuery;
    desk.time = timeQuery;
    nav.innerHTML = sections.map(([id, label]) => `<button class="btn ghost" type="button" data-soc-tab="${id}" aria-current="${id === section ? "page" : "false"}">${label}</button>`).join("");
    nav.querySelectorAll("button").forEach(button => click(button, () => view(button.dataset.socTab, true)));
    if (focus) nav.querySelector(`[data-soc-tab="${section}"]`)?.focus();
    panel.setAttribute("aria-busy", "true");
    const current = () => active() && sequence === request;
    try {
      await ({schedules: showSchedules, timetable: showTimetable, rotations: showRotations,
              csv: showCSV, policy: showPolicy})[section](current);
    } catch (error) {
      if (current()) panel.innerHTML = `<p role="alert" class="error">${esc(error.message)}</p>`;
    } finally {
      if (current()) panel.removeAttribute("aria-busy");
    }
  }

  const coverage = day => day ? `Dated timetable through ${esc(aviation.date(day))}.` : "No dated timetable coverage yet.";
  const maintenance = info => info?.message ? `<p class="soc-issue notice" role="alert">${esc(info.message)}</p>` : "";

  async function showSchedules(current) {
    const data = await api(queries("", scheduleQuery));
    if (!current()) return;
    Object.assign(airportCities, data.cities);
    const q = scheduleQuery;
    const header = (key, label) => `<button class="soc-sort" type="button" data-soc-sort="${key}"
      data-direction="${q.sort === key ? q.direction || "asc" : ""}">${label}</button>`;
    const selectable = can("edit") || can("publish") || can("discard") || can("export");
    const pageRows = applicable(data.services);
    panel.innerHTML = `<div class="row soc-toolbar">
      ${can("create") ? btn("new", "New schedule", "primary") + fleetActions("schedule creation",
        fleetCommand("pair", "New outbound and return") + fleetCommand("convert", "From existing routes"), "More creation options", "More creation options") : ""}
      ${can("edit") && data.matching ? btn("regenerate-matching", "Regenerate Service Names") : ""}
      ${can("view") ? btn("network-health", "Network Health") : ""}
      </div>
      <form class="soc-search" data-soc-search>
        <div class="soc-fields soc-quick">
          ${field("Search", "q", "search", q.q, 'placeholder="Service, flight, route or airport"')}
          ${select("Scheduling model", "scheduling_model", [["", "All services"], ["basic", "Basic"], ["advanced", "Advanced"]], q.scheduling_model)}
          ${select("Status", "state", [["", "All statuses"], ["published", "Published"], ["retired", "Retired"], ...(can("view") ? [["draft", "Draft"]] : [])], q.state)}
          <button type="submit" class="btn ghost">Apply filters</button>
        </div>
        <details ${["airport","weekday","date","route","type","division","expiry","origin","destination","migration","group",
                    "origin_country", "destination_country",
                    "assignment","grandfathered","number_first","number_last","namespace","valid_from","valid_through",
                    "effective_from","effective_through","category","flight"].some(key=>q[key]) ? "open" : ""}><summary>More filters</summary>
        <div class="soc-fields">
          ${field("Flight number", "flight", "search", q.flight)}
          ${field("Operating namespace", "namespace", "search", q.namespace, 'maxlength="8"')}
          ${field("First flight number", "number_first", "number", q.number_first, 'min="1" max="999999"')}
          ${field("Last flight number", "number_last", "number", q.number_last, 'min="1" max="999999"')}
          ${field("From ICAO", "origin", "search", q.origin)}
          ${field("To ICAO", "destination", "search", q.destination)}
          ${workspace.countries?.length ? select("Origin country","origin_country",
            [["","Any country"],...workspace.countries.map(country=>[country,country])],q.origin_country) : ""}
          ${workspace.countries?.length ? select("Destination country","destination_country",
            [["","Any country"],...workspace.countries.map(country=>[country,country])],q.destination_country) : ""}
          ${field("Service category", "category", "search", q.category)}
          ${field("Schedule group", "group", "search", q.group)}
          ${can("view") ? field("Customer reference", "customer_ref", "search", q.customer_ref) : ""}
          ${hasRoleGrant("company.acmi.view") ? field("Contract reference", "contract_id", "search", q.contract_id) : ""}
          ${field("Airport ICAO", "airport", "search", q.airport, 'maxlength="4"')}
          ${field("Existing route ID", "route", "search", q.route)}
          ${field("Service date", "date", "date", q.date)}
          ${select("Operating day", "weekday", [["", "All days"], ...weekdays.map((d, i) => [i, d])], q.weekday)}
          ${field("Aircraft type", "type", "search", q.type)}
          ${field("Division", "division", "search", q.division)}
          ${select("Assignment policy", "assignment", [["","Any policy"],["flexible","Flexible"],["restricted","Restricted"]], q.assignment)}
          ${select("Legacy migration","migration",[["","Any source"],["migrated","Migrated"],["linked","Linked"],
            ["standalone","Standalone"],["review","Mapping review"]],q.migration)}
          ${select("Grandfathered number", "grandfathered", [["","Any number"],["yes","Grandfathered"],["no","Current policy"]],q.grandfathered)}
          ${field("Valid from", "valid_from", "date", q.valid_from)}
          ${field("Valid through", "valid_through", "date", q.valid_through)}
          ${field("Revision effective from", "effective_from", "date", q.effective_from)}
          ${field("Revision effective through", "effective_through", "date", q.effective_through)}
          ${select("Validity", "expiry", [["","Current and upcoming"],["expired","Expired"],["all","All dates"]],q.expiry)}
        </div></details>
      </form>
      ${maintenance(data.maintenance)}<div class="soc-selection">
        <p class="muted" role="status">${coverage(data.coverage)} ${data.services.length} on page ${data.page}${data.more ? " (more results)" : ""}. <span data-soc-selected></span></p>
        ${can("edit") && pageRows.length ? `<div class="row soc-toolbar">${btn("select-matches", `Select all ${data.matching} matching services`)}</div>` : ""}
        ${selectable ? `<div class="row soc-toolbar soc-bulk-actions">
          ${can("edit") ? btn("bulk-edit", "Bulk Edit") + btn("bulk", "Shift schedule dates") +
            btn("validate-selected", "Validate selected drafts") + btn("plan-selected", "Plan rotation") : ""}
          ${can("publish") ? btn("publish-selected", "Preview selected drafts") : ""}
          ${can("discard") ? btn("discard-selected", "Discard drafts") : ""}
          ${can("edit") ? btn("regenerate-selected", "Regenerate selected names") : ""}
          ${can("export") ? btn("export-selected", "Export selected") : ""}
          ${btn("clear-selection", "Clear selection")}
        </div>` : ""}
      </div>
      ${data.services.length ? table([
        selectable ? `<input type="checkbox" aria-label="Select current page" title="Select all ${pageRows.length} services on this page" data-soc-select-page> ${header("name", "Service")}` : header("name", "Service"),
        "Sectors", header("number", "Flight numbers"), header("start", "Season"), header("status", "Status"), "Actions"
      ], data.services.map((row, index) => [
        `${selectable && row.version !== null ? `<input type="checkbox" data-select-service="${row.id}" aria-label="Select ${esc(row.terms.name)}" ${selected.has(row.id) ? "checked" : ""}>` : ""}
          <button class="soc-service-link" type="button" data-row-action="inspect" data-soc-index="${index}">${esc(row.terms.name)}</button>
          <small>${basic(row.terms) ? "Basic" : "Advanced"}</small>`,
        `<strong>${esc(socRouteName(row.terms.legs))}</strong>${routeCities(row.terms.legs)}`,
        esc(flightDays(row.terms)),
        esc(dateLabel(row.terms)),
        `<span class="soc-status" data-state="${row.state}">${esc(row.state)}</span>${row.state === "draft" ? `<small>${esc(statusName(row))}${row.release_state ? " · release retained" : ""}</small>` : ""}
        ${managedTerms(row.terms) ? "<small>ACMI · staff preparation</small>" : ""}`,
        `<div class="soc-row-actions" data-soc-menu-index="${index}">
          ${can("edit") ? `<button type="button" class="btn ghost" data-row-action="edit" data-soc-index="${index}">Edit</button>` : ""}
          ${can("create") || (can("discard") && row.state === "draft") ? fleetActions(row.terms.name,
            (can("create") ? fleetCommand("copy", "Copy") + fleetCommand("reverse", "Reverse") +
             fleetCommand("season", "Copy to new season") : "") +
            (can("discard") && row.state === "draft" ? fleetCommand("discard", "Discard draft") : "")) : ""}</div>`
        ])) : '<p class="soc-empty">No schedules match the current filters.</p>'}
      <div class="row soc-toolbar">${data.page > 1 ? btn("previous", "Previous page") : ""}${data.more ? btn("next", "Next page") : ""}</div>
      <div class="fleet-actions-menu" popover></div>`;
    submit(panel.querySelector("[data-soc-search]"), filters => {
      scheduleQuery = {...filters, sort:q.sort || "name", direction:q.direction || "asc"};
      return view("schedules");
    });
    panel.querySelectorAll("[data-soc-sort]").forEach(button => {
      const key = button.dataset.socSort;
      const direction = q.sort === key ? q.direction || "asc" : "";
      button.closest("th").setAttribute("aria-sort", {asc:"ascending", desc:"descending"}[direction] || "none");
      click(button, () => { scheduleQuery = {...q, sort:key, direction:direction === "asc" ? "desc" : "asc", page:1}; return view("schedules"); });
    });
    panel.querySelector(".soc-table")?.classList.add("soc-schedule-table");
    const pageBox = panel.querySelector("[data-soc-select-page]");
    const rowBoxes = [...panel.querySelectorAll("[data-select-service]")];
    const remember = row => selected.set(row.id, {id:row.id, version:row.version, state:row.state,
      name:row.terms.name, release_state:row.release_state, terms:row.terms, migrated:row.migrated});
    const migrationBatch = rows => can("import") && rows.length > 0 &&
      rows.every(row => row.migrated && !row.release_state && basic(row.terms));
    function refreshSelection() {
      panel.querySelector(".soc-selection").dataset.hasSelection = String(selected.size > 0);
      panel.querySelector("[data-soc-selected]").textContent = selectable ?
        `${selected.size} selected. Select all ${pageRows.length} services on this page using the table checkbox.` : "";
      for (const input of rowBoxes) input.checked = selected.has(input.dataset.selectService);
      if (pageBox) {
        pageBox.checked = pageRows.length > 0 && pageRows.every(r => selected.has(r.id));
        pageBox.indeterminate = !pageBox.checked && pageRows.some(r => selected.has(r.id));
      }
      const drafts = selection("draft"), bounded = selected.size <= ordinaryLimit;
      for (const [key, allowed] of [["bulk-edit",selection().some(row=>!row.terms.contract_id)],
        ["validate-selected", drafts.length && drafts.length === selected.size && (bounded || migrationBatch(drafts)) &&
          drafts.every(row => !managedTerms(row.terms))],
        ["bulk", bounded && drafts.length], ["publish-selected", drafts.length && drafts.length === selected.size &&
          (bounded || migrationBatch(drafts)) && drafts.every(row => !managedTerms(row.terms))],
        ["discard-selected", bounded && drafts.length], ["plan-selected", bounded && selected.size && selection().every(row=>row.state!=="retired")],
        ["clear-selection", selected.size], ["export-selected", bounded && selected.size]]) {
        const button = panel.querySelector(`[data-soc-action="${key}"]`);
        if (button) { button.disabled = !allowed; button.hidden = !allowed && key !== "clear-selection"; }
      }
    }
    for (const input of rowBoxes) input.onchange = () => {
      const row = data.services.find(r => r.id === input.dataset.selectService);
      if (input.checked && selected.size < bulkLimit) remember(row);
      else if (input.checked) toast("Select no more than 5,000 schedules.");
      else selected.delete(row.id);
      refreshSelection();
    };
    if (pageBox) pageBox.onchange = () => {
      if (pageBox.checked) {
        if (new Set([...selected.keys(), ...pageRows.map(r => r.id)]).size > bulkLimit) {
          toast("Selecting this page would exceed 5,000 schedules. Clear the current selection first.");
        } else pageRows.forEach(remember);
      } else pageRows.forEach(r => selected.delete(r.id));
      refreshSelection();
    };
    refreshSelection();
    panel.querySelectorAll("[data-row-action]").forEach(button => click(button, async () => {
      const row = data.services[Number(button.dataset.socIndex)];
      const action = button.dataset.rowAction;
      const item = await api(root + "/service/" + row.id);
      if (current()) {
        if (action === "edit") editor(item, undefined, {returnTo:button});
        else inspect(item, button);
      }
    }));
    clickAction(panel, "new", () => editor(null));
    clickAction(panel, "network-health", () => networkHealth(panel.querySelector('[data-soc-action="network-health"]')));
    bindFleetActions(panel, (action, _, trigger) => {
      const index = trigger.closest("[data-soc-menu-index]")?.dataset.socMenuIndex;
      return socSecondary(action, data.services[Number(index)]);
    });
    clickAction(panel, "regenerate-matching", () => regenerateNames(q, selection()));
    clickAction(panel, "regenerate-selected", () => regenerateNames(q, selection(), "selected"));
    clickAction(panel, "clear-selection", () => { selected.clear(); refreshSelection(); });
    clickAction(panel, "select-matches", async () => {
      const result = await write("/bulk-selection", {filters:{...q}});
      if (!current()) return;
      if (new Set([...selected.keys(),...result.services.map(row=>row.id)]).size > bulkLimit)
        throw new Error("Clear the current selection before selecting this result set.");
      result.services.forEach(remember);
      refreshSelection();
      if (result.excluded) toast(`${result.excluded} contracted services require their commercial workflow.`);
    });
    clickAction(panel, "bulk-edit", () => bulkEditor(selection()));
    clickAction(panel, "bulk", () => shiftDates(selection("draft")));
    clickAction(panel, "validate-selected", () => publication(commandRows(selection("draft")), "publish", date, null, false,
      selection("draft").length > ordinaryLimit && migrationBatch(selection("draft")), true));
    clickAction(panel, "publish-selected", () => publication(commandRows(selection("draft")), "publish", date, null, false,
      selection("draft").length > ordinaryLimit && migrationBatch(selection("draft"))));
    clickAction(panel, "discard-selected", () => discardRows(selection("draft")));
    clickAction(panel, "plan-selected", () => rotationFrom(selection()));
    clickAction(panel, "export-selected", () => { window.location.href = queries("/export", {ids: [...selected.keys()].join(",")}); });
    clickAction(panel, "previous", () => { scheduleQuery.page = data.page - 1; return view("schedules"); });
    clickAction(panel, "next", () => { scheduleQuery.page = data.page + 1; return view("schedules"); });
  }

  async function socSecondary(action, row) {
    try {
      if (action === "pair") return pairEditor();
      if (action === "convert") return convertEditor();
      if (action === "discard") return discardRows([{...row, name:row.terms?.name || row.draft?.name}]);
      await copyItem(row, action);
    } catch (error) { if (active()) toast(error.message); }
  }

  const routeSequence = legs => [legs[0]?.origin, ...legs.map(leg => leg.destination)];
  const socRouteName = legs => {
    if (!legs.length || legs.some((leg, index) => !/^[A-Z0-9]{1,4}$/i.test(leg.origin.trim()) ||
        !/^[A-Z0-9]{1,4}$/i.test(leg.destination.trim()) || leg.origin.trim().toUpperCase() === leg.destination.trim().toUpperCase() ||
        (index && legs[index - 1].destination.trim().toUpperCase() !== leg.origin.trim().toUpperCase()))) return "";
    return routeSequence(legs).map(code => code.trim().toUpperCase()).join(" – ");
  };
  const routeCities = legs => {
    const codes = routeSequence(legs), cities = codes.map(code => airportCities[code] || code);
    return cities.some((city, index) => city !== codes[index]) ? `<small>${esc(cities.join(" · "))}</small>` : "";
  };

  function regenerateNames(filters, retained, initial = "matching") {
    const dlg = dialog("Regenerate Service Names", document.activeElement);
    const body = dlg.querySelector(".soc-dialog-body");
    body.innerHTML = `<form class="soc-fields">
      ${select("Services to review", "scope", [...(retained.length ? [["selected", `${retained.length} selected across pages`]] : []),
        ["matching", "All services matching current filters"]], initial)}
      <label><input type="checkbox" name="approve_all"> Include custom and unclassified names</label>
      <button class="btn primary" type="submit">Preview name changes</button>
      <p role="status" data-name-status></p>
      </form><div data-name-review></div>`;
    const form = body.querySelector("form"), feedback = body.querySelector("[data-name-status]");
    const review = body.querySelector("[data-name-review]"), approved = new Set();
    let preview, page = 0, request = 0;

    function render() {
      const {result, command} = preview;
      const total = Math.max(1, Math.ceil(result.rows.length / ordinaryLimit));
      const rows = result.rows.slice(page * ordinaryLimit, (page + 1) * ordinaryLimit);
      review.innerHTML = `<p>${result.counts.changed} will change · ${result.counts.unchanged} unchanged ·
        ${result.counts.skipped} skipped · ${result.counts.blocked} failed validation</p>
        ${table(["Current name", "Proposed name", "Classification", "Outcome", "Additional approval"],
          rows.map(row => [esc(row.before.name), esc(row.after.name || "—"), esc(row.classification), esc(row.note),
            row.note.startsWith("Explicit approval") ?
              `<label><input type="checkbox" data-name-approve="${esc(row.id)}" ${approved.has(row.id) ? "checked" : ""}>
              Approve ${esc(row.before.name)}</label>` : "—"]))}
        <div class="row soc-toolbar">${page ? btn("name-prev","Previous preview page") : ""}
          <span>Page ${page + 1} of ${total}</span>${page + 1 < total ? btn("name-next","Next preview page") : ""}
          ${result.token ? btn("apply-names", "Review and confirm", "primary") : ""}</div>`;
      clickAction(review, "name-prev", () => {page--; render();});
      clickAction(review, "name-next", () => {page++; render();});
      const approvalChanged = [...approved].sort().join() !== [...command.approved_names].sort().join();
      const apply = review.querySelector('[data-soc-action="apply-names"]');
      if (apply) apply.disabled = approvalChanged;
      review.querySelectorAll("[data-name-approve]").forEach(input => input.onchange = () => {
        if (input.checked) approved.add(input.dataset.nameApprove);
        else approved.delete(input.dataset.nameApprove);
        if (apply) apply.disabled = true;
        feedback.textContent = "Refresh the preview to include your additional approvals.";
      });
      clickAction(review, "apply-names", () => confirmAction("Confirm service name regeneration",
        `<p>Save ${result.counts.changed} proposed names as drafts? Published names change through the regular publication review.</p>`,
        "Regenerate service names", async () => {
          const saved = await write("/bulk-apply", {...command, token:result.token, confirmed:true});
          const changes = new Map(result.rows.map(row => [row.id, row.after.name]));
          for (const record of saved.schedules) {
            const row = selected.get(record.id);
            if (row) Object.assign(row, {version:record.version, state:"draft", name:changes.get(record.id),
              terms:{...row.terms, name:changes.get(record.id), name_mode:"auto"}});
          }
          await view("schedules");
          form.hidden = true;
          review.innerHTML = `<p role="status">${saved.updated} drafts updated · ${saved.unchanged} unchanged ·
            ${saved.skipped} skipped · ${saved.failed} failed. Audit reference ${esc(saved.audit)}.</p>`;
        }));
    }

    form.onchange = event => {
      if (event.target.name === "scope") approved.clear();
      request++; preview = null; review.replaceChildren(); feedback.textContent = "";
    };
    submit(form, async fields => {
      const serial = ++request;
      feedback.textContent = "Reviewing service names…";
      review.replaceChildren();
      try {
        const rows = fields.scope === "selected" ? retained :
          (await write("/bulk-selection", {filters, for_names:true})).services;
        if (serial !== request || !dlg.isConnected) return;
        if (!rows.length) { feedback.textContent = "No services match these filters."; return; }
        const command = {selection:commandRows(rows), regenerate_names:true,
          approved_names:[...approved], approve_additional_names:!!fields.approve_all};
        const result = await write("/bulk-preview", command);
        if (serial !== request || !dlg.isConnected) return;
        preview = {result, command}; page = 0; render();
      } finally {
        if (serial === request && feedback.textContent === "Reviewing service names…") feedback.textContent = "";
      }
    });
  }

  function bulkEditor(rows) {
    const dlg = dialog("Bulk Edit schedules");
    const body = dlg.querySelector(".soc-dialog-body");
    const namespaces = new Set(rows.map(row => row.terms.namespace));
    const blocks = workspace.blocks.filter(block=>!block.reserved && namespaces.has(block.namespace));
    const actions = [
      ["group","Schedule group",["set","clear"],labelPicker("Group name","value_group","",workspace.groups)],
      ["category","Service category",["set"],labelPicker("Category name","value_category","",workspace.categories)],
      ["types","Aircraft types",["add","remove","replace"],aircraftChoices({types:[],divisions:[]})],
      ["divisions","Fleet divisions",["add","remove","replace","clear"]],
      ["aircraft_assignment","Aircraft assignment policy",["set"],
        select("Assignment policy","value_aircraft_assignment",[["flexible","Flexible"],["restricted","Restricted"]])],
      ["start","Service validity start",["set","clear"],field("Validity starts","value_start","date")],
      ["end","Service validity end",["set","clear"],field("Validity ends","value_end","date")],
    ];
    const labels = {group:"Group",category:"Category",types:"Aircraft",divisions:"Divisions",
      aircraft_assignment:"Assignment",start:"Valid from",end:"Valid through",numbers:"Flight numbers"};
    const actionNames = {keep:"No Change",set:"Set or replace",clear:"Clear",add:"Add",remove:"Remove",replace:"Replace"};
    body.innerHTML = `<p>${rows.length} services selected. Confirmation saves drafts for separate publication.</p>
      <form data-bulk-form><div class="soc-fields">
      ${field("Revision effective UTC date","effective","date",date,"required")}
      ${field("Bulk edit reason","reason","text","","maxlength=300")}
      </div><fieldset><legend>Fields to change</legend><div class="soc-fields">
      ${actions.map(([key,label,options,control])=>`<div>
        ${select(label,"action_"+key,["keep",...options].map(action=>[action,actionNames[action]]))}
        ${control && key !== "types" ? `<div data-bulk-input="${key}" hidden>${control}</div>` : ""}
      </div>`).join("")}</div>
      <div data-bulk-input="types" hidden>
        <label>Find aircraft types<input type="search" data-bulk-type-search placeholder="Code or name"></label>
        <div class="soc-check-list" role="group" aria-label="Aircraft types">
        ${[...Object.entries(workspace.aircraft),...Object.entries(workspace.retired_aircraft || {})].map(([code,name])=>`
          <label data-retired-type="${code in (workspace.retired_aircraft || {})}"><input type="checkbox" name="bulk_type"
            value="${esc(code)}"> ${esc(code + " · " + name)}${code in (workspace.retired_aircraft || {}) ? " (retired)" : ""}</label>`).join("")}</div>
      </div>
      <div data-bulk-input="divisions" hidden>
        <label>Find fleet divisions<input type="search" data-bulk-division-search></label>
        <div class="soc-check-list" role="group" aria-label="Fleet divisions">
        ${workspace.divisions.map(name=>`<label><input type="checkbox" name="bulk_division" value="${esc(name)}"> ${esc(name)}</label>`).join("")}
        </div>
      </div>
      </fieldset><fieldset><legend>Bulk flight-number allocation</legend><div class="soc-fields">
      ${select("Flight number action","number_action",[["keep","No Change"],["block","Allocate from a block"]])}
      <div data-number-controls class="soc-fields" hidden>
        ${select("Allocation block","allocation_block",[["","Choose a block"],...blocks.map(block=>
          [block.id,`${block.label || block.namespace} · ${block.namespace}${block.first}–${block.last} · ${block.parity}`])])}
        ${field("Preferred starting number","number_start","number","","min=1 max=999999")}
        ${select("Allocation order","number_order",[["number","Current flight number"],["name","Service name"],["route","Origin and destination"]])}
        <label><input name="pair" type="checkbox">Prefer paired outbound and return numbers</label>
        ${btn("check-capacity","Check block capacity")}
        <p data-block-capacity role="status"></p>
      </div></div></fieldset>
      <button type="submit" class="btn primary">Preview bulk changes</button><span data-bulk-progress role="status"></span>
      </form><div data-bulk-review></div>`;
    const form = body.querySelector("form");
    const review = body.querySelector("[data-bulk-review]");
    const progress = body.querySelector("[data-bulk-progress]");
    const capacityOutput = body.querySelector("[data-block-capacity]");
    const manual = new Map(), excluded = new Set();
    let cached, request = 0, page = 0, filter = "", changedPlan = false;
    const typeSearch = form.querySelector("[data-bulk-type-search]");
    const divisionSearch = form.querySelector("[data-bulk-division-search]");
    function controls() {
      for (const [key] of actions) {
        const box = form.querySelector(`[data-bulk-input="${key}"]`);
        const action = form.elements["action_" + key].value;
        box.hidden = ["keep","clear"].includes(action);
      }
      const remove = form.elements.action_types.value === "remove";
      form.querySelectorAll("[data-retired-type]").forEach(label => {
        const input = label.querySelector("input");
        input.disabled = label.dataset.retiredType === "true" && !remove;
        const matches = label.textContent.toLowerCase().includes(typeSearch.value.toLowerCase());
        label.hidden = input.disabled || !matches && !input.checked;
      });
      form.querySelectorAll("[name=bulk_division]").forEach(input => {
        input.closest("label").hidden = !input.checked &&
          !input.value.toLowerCase().includes(divisionSearch.value.toLowerCase());
      });
      form.querySelector("[data-number-controls]").hidden = form.elements.number_action.value !== "block";
    }
    form.oninput = event => {
      controls();
      if (event.target === typeSearch || event.target === divisionSearch) return;
      request++;
      progress.textContent = "";
      capacityOutput.textContent = "";
      review.replaceChildren();
    };
    controls();
    const printable = (row, key, value) => {
      if (key === "numbers") return Object.entries(value || {}).map(([day, num])=>
        (day === "basic" ? "" : weekdays[Number(day)] + " ") + row.namespace + num).join(", ") || "—";
      if (Array.isArray(value)) return value.map((leg, i) => (value.length > 1 ? `Sector ${i+1}: ` : "") + (leg.join(", ") || "—")).join("; ");
      return value || "—";
    };
    function packet(fields) {
      const changes = {};
      for (const [key] of actions) {
        const action = fields["action_" + key];
        if (action === "keep") continue;
        const value = key === "types" || key === "divisions" ? [...form.querySelectorAll(
          `[name="bulk_${key === "types" ? "type" : "division"}"]:checked:not(:disabled)`)].map(input=>input.value)
          : fields["value_" + key];
        changes[key] = {action, ...(action !== "clear" ? {value} : {})};
      }
      return {selection:commandRows(rows), changes, effective:fields.effective, reason:fields.reason,
        ...(fields.number_action === "block" ? {renumber:{block:fields.allocation_block,start:fields.number_start,
          order:fields.number_order,pair:!!fields.pair,manual:Object.fromEntries(manual),exclude:[...excluded]}} : {})};
    }
    const capacityText = capacity => `${capacity.name || capacity.namespace} · ${capacity.namespace}${capacity.first}–${capacity.last}
      · ${capacity.total} total · ${capacity.occupied} occupied · ${capacity.restricted} restricted · ${capacity.protected} protected
      · ${capacity.available} available · ${capacity.required} assignments required`;
    clickAction(form,"check-capacity",async()=>{
      const cmd = packet(rowData(form)), serial = ++request;
      cmd.renumber.capacity_only = true;
      capacityOutput.textContent = "Checking block capacity…";
      try {
        const result = await write("/bulk-preview",cmd);
        if (serial !== request || !dlg.isConnected) return;
        capacityOutput.textContent = capacityText(result.capacity) + "." +
          (result.blocked ? ` ${result.blocked} selections require review.` : "");
      } catch (error) {
        if (serial === request) capacityOutput.textContent = "";
        throw error;
      }
    });
    function draw() {
      const {report, cmd} = cached, {counts, capacity} = report;
      const matching = report.rows.filter(row => !filter || row.status === filter);
      const size = 25, pageTotal = Math.max(1, Math.ceil(matching.length / size));
      page = Math.max(0, Math.min(page, pageTotal - 1));
      const visible = matching.slice(page * size, (page + 1) * size);
      const fieldRows = (row, keys) => keys.map(key=>`<div><b>${labels[key]}</b> ${esc(printable(row,key,row.before[key]))}
        → ${esc(printable(row,key,row.after[key]))}</div>`).join("");
      review.innerHTML = `<h3>Bulk change preview</h3>
        <p role="status">${counts.selected} selected · ${counts.changed} changed · ${counts.unchanged} unchanged ·
        ${counts.valid} valid · ${counts.review} with advisories · ${counts.blocked} blocked · ${counts.protected} protected commitments.</p>
        ${capacity ? `<p>${esc(capacityText(capacity))} · ${capacity.remaining} remaining.
          ${capacity.shortfall ? `<strong>${capacity.shortfall} unassigned. Reduce the selection, retain numbers, or choose another block or start number.</strong>` : ""}</p>` : ""}
        <div class="row soc-toolbar">${select("Validation status","bulk_status",[["","All results"],["valid","Valid"],
          ["review","With advisories"],["blocked","Blocked"],["unchanged","Unchanged"]],filter)}
          ${can("export") ? btn("export-bulk","Export change plan CSV") : ""}
          ${report.token ? btn("confirm-bulk","Confirm bulk edits","primary") : ""}
        </div>
        <p data-bulk-preview-message role="status"></p>
        ${table(["Service","Status","Proposed changes"],visible.map((row,i)=>[
          `<b>${esc(row.name)}</b><small>${esc(row.route.map(sector=>sector.join(" → ")).join(" · "))}</small>
           <small>${esc(row.model + " · " + row.state)} · ${esc(row.id)}</small>`,
          `<span class="soc-status" data-state="${esc(row.status)}">${esc(row.status)}</span>` +
            messages(row.errors,"error") + messages(row.notices,"notice"),
          fieldRows(row,row.fields) + (row.before.numbers ? `<details><summary>All service terms</summary>
             ${fieldRows(row,Object.keys(labels))}</details>` : "") +
            (cmd.renumber && row.model && row.route.length ? `<div class="soc-fields" data-bulk-number-row="${i}">
              ${field("Override proposed number","override_number","number",manual.get(row.id) || "","min=1 max=999999")}
              <label><input type="checkbox" name="retain_number" ${excluded.has(row.id) ? "checked" : ""}>Retain existing number</label></div>` : ""),
        ]))}
        <div class="row soc-toolbar">${page > 0 ? btn("bulk-prev","Previous results") : ""}
          <span>${matching.length} results · Page ${page+1} of ${pageTotal}</span>
          ${page + 1 < pageTotal ? btn("bulk-next","Next results") : ""}</div>`;
      review.querySelector("[name=bulk_status]").onchange = event => {filter = event.target.value; page=0; draw();};
      clickAction(review,"bulk-prev",()=>{page--;draw();});
      clickAction(review,"bulk-next",()=>{page++;draw();});
      const updateMessage = () => {
        const message = review.querySelector("[data-bulk-preview-message]");
        message.textContent = changedPlan ? "Preview again to review these number adjustments." : "";
        for (const action of ["confirm-bulk","export-bulk"]) {
          const button = review.querySelector(`[data-soc-action="${action}"]`);
          if (button) button.disabled = changedPlan;
        }
      };
      review.querySelectorAll("[data-bulk-number-row]").forEach(node => {
        const service = visible[Number(node.dataset.bulkNumberRow)].id;
        node.oninput = () => {
          const number = node.querySelector("[name=override_number]").value;
          const retain = node.querySelector("[name=retain_number]").checked;
          if (number && !retain) manual.set(service,number); else manual.delete(service);
          if (retain) excluded.add(service); else excluded.delete(service);
          changedPlan = true;
          updateMessage();
        };
      });
      updateMessage();
      clickAction(review,"export-bulk",async()=>{
        const result = await write("/bulk-export",{...cmd,review:report.review});
        const url = URL.createObjectURL(new Blob([result.csv],{type:"text/csv;charset=utf-8"}));
        const link = document.createElement("a");
        link.href=url; link.download="pac-soc-bulk-plan.csv"; link.click();
        setTimeout(()=>URL.revokeObjectURL(url),1000);
      });
      clickAction(review,"confirm-bulk",async()=>{
        const saved = await write("/bulk-apply",{...cmd,token:report.token,confirmed:true});
        for (const result of saved.schedules) {
          const entry = selected.get(result.id);
          if (entry) Object.assign(entry,{version:result.version,state:"draft"});
        }
        workspace.groups = (await api(root + "/workspace")).groups;
        await view("schedules");
        if (!dlg.isConnected) return;
        form.hidden = true;
        review.innerHTML = `<p role="status">${saved.updated} drafts saved · ${saved.unchanged} unchanged ·
          ${saved.excluded} retained numbers · ${saved.failed} failed. Audit reference ${esc(saved.audit)}.</p>
          ${can("publish") && saved.updated ? btn("review-publication","Review publication") : ""}`;
        clickAction(review,"review-publication",()=>{
          const drafts=saved.schedules.map(row=>selected.get(row.id));
          const migration=drafts.length > ordinaryLimit && can("import") &&
            drafts.every(row=>row?.migrated && !row.release_state && basic(row.terms));
          if (drafts.length > ordinaryLimit && !migration)
            throw new Error("Select up to 25 ordinary drafts for each publication preview.");
          dlg.close();
          publication(saved.schedules,"publish",cmd.effective,null,false,migration);
        });
      });
    }
    submit(form,async fields=>{
      const serial = ++request, cmd = packet(fields);
      progress.textContent = `Reviewing ${rows.length} services…`;
      review.replaceChildren();
      try {
        const report = await write("/bulk-preview",cmd);
        if (!dlg.isConnected || serial !== request) return;
        cached = {report, cmd}; page = 0; filter = ""; changedPlan = false;
        draw();
      } finally {
        if (serial === request) progress.textContent = "";
      }
    });
  }

  function managedTerms(terms) {
    return !!(terms?.contract_id && terms.customer_ref?.startsWith("acmi:"));
  }

  function flightDays(terms) {
    if (basic(terms)) return terms.numbers.basic ? terms.namespace + terms.numbers.basic : "Unnumbered";
    const groups = new Map();
    for (const [day, value] of Object.entries(terms.numbers)) {
      if (!groups.has(value)) groups.set(value, []);
      groups.get(value).push(weekdays[day]);
    }
    return [...groups].map(([value, days]) => `${terms.namespace}${value} · ${days.length === 7 ? "Daily" : days.join(" ")}`).join(" / ") || "Unnumbered";
  }

  function sectorTable(rows, includeService = false, inspect = false) {
    return table(["Flight", "Sector", "Departure UTC", "Arrival UTC", "Block", "Origin and destination local", "Status", ...(inspect?[""]:[])],
      rows.map(row => [
        esc(number(row)), esc(route(row)) + (includeService ? `<br><small>${esc(aviation.date(row.service_day))} · Sector ${row.leg}</small>` : ""),
        esc(utc(row.dep)), esc(utc(row.arr)),hm((row.arr-row.dep)/60),
        `${esc(aviation.local(row.dep_local,aviation.day(row.dep)))}<br>${esc(aviation.local(row.arr_local,aviation.day(row.arr)))}`,
        esc(row.state || "projected"),
        ...(inspect ? [`<button type="button" class="btn ghost small" data-sector-id="${esc(row.id)}"
          aria-label="${esc(`Details for ${number(row)}, ${row.service_day}, sector ${row.leg}`)}">Details</button>`] : [])
      ]));
  }

  const timetableTabs = () => `<div class="row soc-toolbar">${btn("time-dated","Dated timetable")}${btn("time-recurring","Recurring timetable")}</div>`;
  function wireTimes() {
    for (const mode of ["dated","recurring"]) {
      const key="time-"+mode;
      panel.querySelector(`[data-soc-action="${key}"]`)?.setAttribute("aria-pressed",String(timeMode===mode));
      clickAction(panel,key,()=>{timeMode=mode; return view("timetable");});
    }
  }
  async function showRecurring(current) {
    const data=await api(queries("",{mode:"recurring",page:recurringPage,q:timeQuery.recurringSearch||""}));
    if(!current())return;
    panel.innerHTML=timetableTabs()+`<form class="soc-fields" data-soc-recurring>
      ${field("Find recurring service","q","search",timeQuery.recurringSearch)}
      <button type="submit" class="btn ghost">Apply filters</button></form>
      <p class="muted">Published definitions include future services beyond dated timetable coverage. Sample times are airport-local.</p>
      ${data.services.length?table(["Service / flight numbers","Sector","Departure local","Arrival local","Eligible aircraft","Season","Status"],
        data.services.flatMap(row=>row.terms.legs.map((leg,i)=>[
          i===0?`<button type="button" class="btn ghost" data-recurring-service="${row.id}">${esc(row.terms.name)}</button><small>${esc(flightDays(row.terms))}</small>`:"",
          esc(route(leg)),esc(row.sample[i]?.dep_local ? aviation.local(row.sample[i].dep_local) : (leg.departure+" "+(row.terms.basis==="utc"?"UTC":"local")+(leg.offset?" · day "+leg.offset:""))),
          esc(row.sample[i]?.arr_local ? aviation.local(row.sample[i].arr_local) : "See dated times"),esc(row.eligible[i]?.join(", ") || ""),
          esc(dateLabel(row.terms)),esc(row.state)]))):'<p class="soc-empty">No published services match.</p>'}
      <div class="row soc-toolbar">${data.page>1?btn("recurring-prev","Previous page"):""}${data.more?btn("recurring-next","Next page"):""}</div>`;
    wireTimes();
    submit(panel.querySelector("[data-soc-recurring]"),fields=>{timeQuery.recurringSearch=fields.q;recurringPage=1;return view("timetable");});
    clickAction(panel,"recurring-prev",()=>{recurringPage--;return view("timetable");});
    clickAction(panel,"recurring-next",()=>{recurringPage++;return view("timetable");});
    panel.querySelectorAll("[data-recurring-service]").forEach(button=>click(button,async()=>{
      const result=await api(root+"/service/"+button.dataset.recurringService); if(current())inspect(result);
    }));
  }

  async function showTimetable(current) {
    if (timeMode === "recurring") return showRecurring(current);
    const data = await api(queries("/timetable", timeQuery));
    if (!current()) return;
    panel.innerHTML = timetableTabs() + `<form class="soc-fields" data-soc-times>
      ${field("From (UTC date)", "start", "date", data.start, "required")}
      ${field("Through (UTC date)", "end", "date", data.end, "required")}
      ${field("Origin ICAO", "origin", "search", timeQuery.origin, 'maxlength="4"')}
      ${field("Destination ICAO", "destination", "search", timeQuery.destination, 'maxlength="4"')}
      ${field("Flight number", "number", "search", timeQuery.number)}
      ${select("Departure order","order",[["asc","Earliest first"],["desc","Latest first"]],timeQuery.order)}
      ${timeQuery.service ? '<input type="hidden" name="service" value="' + esc(timeQuery.service) + '">' : ""}
      <button type="submit" class="btn ghost">Apply filters</button>
      </form>
      <div class="row soc-toolbar" aria-label="Timetable controls">
        ${btn("week-prev", "Previous week")}${btn("week-next", "Next week")}${timeQuery.service ? btn("all-services", "All services") : ""}
        ${can("export") ? `<a class="btn ghost" href="${esc(queries("/export", {...timeQuery, format: "timetable"}))}">Export timetable page</a>` : ""}
      </div>
      <p role="status" class="muted">${coverage(data.coverage)} ${data.sectors.length} sectors shown.</p>
      ${maintenance(data.maintenance)}
      ${data.sectors.length ? sectorTable(data.sectors, true, true) : "<p>No dated sectors match the current filters.</p>"}
      ${data.next ? btn("more", "Next page") : ""}${timeQuery.after ? btn("first", "First page") : ""}`;
    wireTimes();
    submit(panel.querySelector("[data-soc-times]"), filters => { timeQuery = filters; return view("timetable"); });
    clickAction(panel, "week-prev", () => { timeQuery = {...timeQuery, start: afterDays(data.start, -7), end: afterDays(data.start, -1), after: ""}; return view("timetable"); });
    clickAction(panel, "week-next", () => { timeQuery = {...timeQuery, start: afterDays(data.start, 7), end: afterDays(data.start, 13), after: ""}; return view("timetable"); });
    clickAction(panel, "all-services", () => { delete timeQuery.service; delete timeQuery.after; return view("timetable"); });
    clickAction(panel, "more", () => { timeQuery.after = data.next; return view("timetable"); });
    clickAction(panel, "first", () => { delete timeQuery.after; return view("timetable"); });
    const sectors = new Map(data.sectors.map(row=>[row.id,row]));
    for (const button of panel.querySelectorAll("[data-sector-id]")) click(button,()=>{
      const row = sectors.get(button.dataset.sectorId);
      const dlg = dialog("Dated sector",button);
      const originZone = aviation.storedLocal(row.dep_local)?.timezone || "—";
      const destinationZone = aviation.storedLocal(row.arr_local)?.timezone || "—";
      dlg.querySelector(".soc-dialog-body").innerHTML = `${sectorTable([row], true)}
        <p><b>Instance ID</b> ${esc(row.id)}</p><p><b>Revision</b> ${row.rev}</p>
        <p><b>Airport time zones</b> ${esc(row.origin)} ${esc(originZone)} · ${esc(row.destination)} ${esc(destinationZone)}</p>
        ${row.cancelled_at ? `<p><b>Cancelled</b> ${esc(utc(row.cancelled_at))} · ${esc(cancellationReason(row.cancellation_reason))}</p>` : ""}
        <p><b>Eligible types</b> ${esc(row.types.join(", "))}</p>`;
    });
  }

  function dialog(title, returnTo = null) {
    const scroll = returnTo ? [window.scrollX,window.scrollY] : null;
    const table = returnTo?.closest(".soc-table");
    const tableScroll = table?.scrollLeft;
    const node = document.createElement("section");
    node.className = "soc-workpanel";
    node.setAttribute("aria-label", title);
    node.innerHTML = `<div class="soc-workhead"><h2 tabindex="-1">${esc(title)}</h2>${btn("close", "Close")}</div><div class="soc-dialog-body"></div>`;
    node.close = () => {
      node.remove();
      (returnTo?.isConnected ? returnTo : nav.querySelector('[aria-current="page"]'))?.focus({preventScroll:!!scroll});
      if (scroll && returnTo.isConnected) {
        window.scrollTo({left:scroll[0],top:scroll[1],behavior:"instant"});
        if (table) table.scrollLeft=tableScroll;
      }
    };
    dock.replaceChildren(node);
    clickAction(node, "close", node.close);
    node.querySelector("h2").focus({preventScroll:true});
    node.scrollIntoView({block:"start"});
    return node;
  }

  async function networkHealth(returnTo) {
    const pane = dialog("Network Health", returnTo);
    pane.classList.add("soc-network-health");
    const body = pane.querySelector(".soc-dialog-body");
    body.innerHTML = `<form class="soc-fields" aria-label="Network analysis filters">
      ${select("Network", "scope", [["published", "Published services"], ["proposed", "Proposed network"]], "published")}
      ${select("Scheduling model", "scheduling_model", [["", "Basic and Advanced"], ["basic", "Basic"], ["advanced", "Advanced"]])}
      ${select("Aircraft type", "type", [["", "All active types"], ...Object.keys(workspace.aircraft || {}).sort().map(code => [code, code])])}
      ${select("Fleet division", "division", [["", "All divisions"], ...(workspace.divisions || []).map(name => [name, name])])}
      ${field("Analysis start", "start", "date", date, 'required')}
      ${field("Days", "days", "number", 7, 'required min="1" max="31"')}
      <button type="submit" class="btn primary">Run audit</button>
      </form><div class="staff-help-caption"><small>Advisory · Scheduled connectivity</small>${staffHelp("Network Health",
        "The audit counts distinct directed airport pairs. Advanced services use their anchor service date and include every scheduled sector. Proposed drafts replace the released service from their proposed effective date. Findings can reflect intentional one-way flights. Bookings, real-time aircraft availability, managed ACMI preparations and unrestricted ferry options are outside the audit.")}</div>
      <p role="status" data-network-status></p><div data-network-report></div>`;
    const form = body.querySelector("form"), report = body.querySelector("[data-network-report]");
    const status = body.querySelector("[data-network-status]");
    const advisories = {
      no_entry: "No entry", no_exit: "No exit", limited: "Limited connectivity", isolated: "Isolated network",
      directional_isolation: "No scheduled path back to the main network", aircraft_exceptions: "Aircraft type has no eligible departure"
    };
    const metrics = {
      airports: "Airports served", connections: "Directed connections", both: "Inbound and outbound",
      no_entry: "No inbound", no_exit: "No outbound", limited: "Limited connectivity",
      aircraft_exceptions: "Airports with aircraft-type exceptions", isolated_components: "Isolated components",
      directional_isolation: "Directionally isolated airports"
    };
    async function run(filters) {
      status.textContent = "Analyzing scheduled connections…";
      report.replaceChildren();
      let data;
      try { data = await api(queries("/network-health", filters)); }
      catch (error) {
        if (pane.isConnected) status.textContent = error.message;
        if (error.status === 403) refreshStaffAuthorization();
        return;
      }
      if (!active() || !pane.isConnected) return;
      const start = aviation.date(data.start), end = aviation.date(data.end);
      status.textContent = (data.scope === "proposed" ? "Proposed network" : "Published services") +
        " · " + (start === end ? start : start + " – " + end);
      const summary = data.summary;
      report.innerHTML = `<dl class="soc-summary soc-network-metrics">${Object.entries(metrics).map(([key, label]) =>
        `<div><dt>${label}</dt><dd>${summary[key].toLocaleString()}</dd></div>`).join("")}</dl>
        <p class="muted">${summary.services.toLocaleString()} schedules · ${summary.scheduled_sectors.toLocaleString()} scheduled sectors in the period</p>
        ${data.omitted_drafts ? `<p>${data.omitted_drafts} incomplete or ineligible drafts were omitted. Their applicable published services were retained.</p>` : ""}
        ${data.isolated_components.length ? `<details class="soc-advanced"><summary>Isolated network components</summary>
          <ul>${data.isolated_components.map(codes => `<li>${codes.map(airportLink).join(" ")}</li>`).join("")}</ul></details>` : ""}
        <div class="staff-help-caption"><h3>Connectivity exceptions</h3>${staffHelp("connectivity exceptions",
          "Limited means exactly one distinct inbound or outbound airport. Aircraft exceptions list types that can arrive but have no eligible scheduled departure in this period. An isolated component has no connection in either direction to the largest network. Directionally isolated airports can be reached from the main network’s largest mutually connected group, but have no scheduled path back to it.")}</div>
        <div data-network-exceptions></div>`;
      const here = report.querySelector("[data-network-exceptions]");
      const pageSize = 15;
      const show = (page, focus = false) => {
        const total = data.exceptions.length;
        const offset = page * pageSize;
        const rows = data.exceptions.slice(offset, offset + pageSize);
        here.innerHTML = rows.length ? table(["Airport", "Inbound", "Outbound", "Affected aircraft", "Advisories"], rows.map(row => [
          airportLink(row.airport), row.inbound, row.outbound, esc(row.types.join(", ") || "—"),
          esc(row.advisories.map(key => advisories[key]).join(" · "))
        ]), "Connectivity exceptions") +
          `<div class="row soc-toolbar"><span tabindex="-1" data-network-count>${offset + 1}–${offset + rows.length} of ${total} airports</span>
          ${page ? btn("network-back", "Previous exceptions") : ""}${offset + pageSize < total ? btn("network-next", "Next exceptions") : ""}</div>` :
          `<p class="muted">${summary.airports ? "No connectivity exceptions in this period." : "No eligible scheduled sectors match these filters."}</p>`;
        clickAction(here, "network-back", () => show(page - 1, true));
        clickAction(here, "network-next", () => show(page + 1, true));
        if (focus) here.querySelector("[data-network-count]")?.focus();
      };
      report.onclick = async event => {
        const code = event.target.closest("[data-network-airport]")?.dataset.networkAirport;
        if (!code) return;
        scheduleQuery = {airport:code, expiry:"all", sort:scheduleQuery.sort || "name", direction:scheduleQuery.direction || "asc"};
        if (data.scope === "published") Object.assign(scheduleQuery, {released:"1", state:"published"});
        pane.close();
        await view("schedules");
        panel.querySelector('input[name="airport"]')?.focus();
      };
      show(0);
    }
    function airportLink(airport) {
      return `<button class="soc-service-link" type="button" data-network-airport="${esc(airport)}" aria-label="Filter schedules to ${esc(airport)}">${esc(airport)}</button>`;
    }
    submit(form, run);
    await run(rowData(form));
  }

  async function copyItem(row, mode) {
    const terms=row.terms || row.draft || row.revisions[0].terms;
    const create = async fields => {
      const created = await write("/copy", {selection: commandRows([row]), mode, ...fields});
      const copy = await api(root + "/service/" + created.id);
      if (active() && selectedTab === "schedules") { await view("schedules"); editor(copy); }
    };
    if (mode !== "season") return create({});
    const first = terms.start < date ? date : afterDays(terms.start,364);
    confirmAction("Copy to new season", `<p>${esc(row.name || terms.name)} · ${esc(dateLabel(terms))}. The original is retained.</p>
      <div class="soc-fields">${field("New start","start","date",first,"required")}
      ${field("New end","end","date",afterDays(first,27),"required")}</div>`, "Create seasonal draft", create);
  }

  function confirmAction(title, content, label, handler, action = "confirm-action") {
    const origin = document.activeElement;
    const pane = document.createElement("dialog");
    pane.className = "soc-confirm";
    pane.setAttribute("aria-labelledby","soc-confirm-title");
    pane.innerHTML = `<h2 id="soc-confirm-title">${esc(title)}</h2><form>${content}
      <div class="row soc-toolbar"><button type="button" class="btn ghost" autofocus data-cancel>Cancel</button>
      <button type="submit" class="btn primary" data-soc-action="${action}">${label}</button></div></form>`;
    panel.closest(".soc").append(pane);
    const form = pane.querySelector("form");
    const cancel = pane.querySelector("[data-cancel]");
    cancel.onclick = () => pane.close();
    pane.addEventListener("close", () => {
      pane.remove();
      if (origin?.isConnected) origin.focus({preventScroll:true});
    }, {once:true});
    pane.addEventListener("cancel", event => { if (cancel.disabled) event.preventDefault(); });
    submit(form, async fields => {
      cancel.disabled = true;
      try { await handler(fields); pane.close(); }
      finally { cancel.disabled = false; }
    });
    pane.showModal();
    return form;
  }

  function shiftDates(rows) {
    const form = confirmAction("Shift schedule dates", `<p>Move ${rows.length} selected drafts. Published dates are retained until review.</p>
      ${field("Days to shift","days","number","7",'required min="-366" max="366"')}
      <div data-date-changes></div>`, "Shift drafts", async fields => {
        const result = await write("/edits", {selection:commandRows(rows), days:fields.days});
        for (const row of result.schedules) selected.delete(row.id);
        await view("schedules");
      });
    const draw = () => {
      const days = form.elements.days.valueAsNumber || 0;
      form.querySelector("[data-date-changes]").innerHTML = messages(rows.slice(0,5).map(r =>
        `${r.name} · ${dateLabel(r.terms)} → ${dateLabel({...r.terms,start:afterDays(r.terms.start,days),end:r.terms.end && afterDays(r.terms.end,days)})}`),"muted");
    };
    form.oninput = draw;
    draw();
  }

  function discardRows(rows) {
    if (!rows.length) throw new Error("Select one or more unpublished drafts.");
    const names = rows.map(row => `${row.name}${row.release_state ? " · published revision retained" : " · never published"}`);
    const scroll = panel.querySelector(".soc-table");
    const position = [scroll?.scrollLeft || 0, scroll?.scrollTop || 0];
    confirmAction("Discard unpublished drafts", `<p>Discard ${rows.length} selected ${rows.length === 1 ? "draft" : "drafts"}?</p>
      ${names.length > 5 ? `<details><summary>Show all ${names.length} drafts</summary>${messages(names,"muted")}</details>`
                          : messages(names,"muted")}
      <p>Published services and dated sectors are retained.</p>`, "Confirm discard", async () => {
      const result = await write("/discard", {selection: commandRows(rows), confirmed: true});
      if (!active()) return;
      for (const row of result.discarded) selected.delete(row.id);
      toast(`${result.discarded.length} ${result.discarded.length === 1 ? "draft" : "drafts"} discarded.`);
      await view("schedules");
      panel.querySelector(".soc-table")?.scrollTo(...position);
      (panel.querySelector('[data-row-action="inspect"]') || nav.querySelector('[aria-current="page"]'))?.focus({preventScroll:true});
    }, "confirm-discard");
  }

  function inspect(item, returnTo = null) {
    const latest = item.revisions[0];
    const terms = item.draft || latest.terms;
    const managed = managedTerms(terms);
    const dlg = dialog(terms.name, returnTo);
    const body = dlg.querySelector(".soc-dialog-body");
    const retirementAudit = item.history.some(row => row.action === "legacy_retirement_remediation" || row.excluded_retired_aircraft?.length);
    body.innerHTML = `<dl class="soc-summary">
        <div><dt>Route</dt><dd>${esc(socRouteName(terms.legs))}${routeCities(terms.legs)}</dd></div>
        <div><dt>Flight numbers</dt><dd>${esc(flightDays(terms))}</dd></div>
        <div><dt>Scheduling model</dt><dd>${basic(terms) ? "Basic · Flexible departure" : `Advanced · ${terms.basis === "utc" ? "UTC entry" : "Airport-local entry"}`}</dd></div>
        <div><dt>Validity</dt><dd>${esc(dateLabel(terms))}</dd></div>
        <div><dt>Publication</dt><dd>${item.draft ? latest ? "Draft revision · " + esc(latest.state) + " release retained" : "Unpublished draft" :
          esc(latest.state) + " · Revision " + latest.rev}</dd></div></dl>
        ${terms.customer || terms.contract_id ? `<p>${esc([terms.customer && "Customer " + terms.customer,
          terms.contract_id && "Contract " + terms.contract_id].filter(Boolean).join(" · "))}</p>` : ""}
        ${table(["Sector", "Departure", "Block time", "Types and divisions", "Legacy route"], terms.legs.map(leg => [
          esc(route(leg)), esc(basic(terms) ? "Flexible" : (leg.departure || "Unscheduled") + " · day " + leg.offset), leg.block ? hm(leg.block) : "—",
          esc([...leg.types, ...leg.divisions].join(", ")), esc(leg.route || "Standalone")
        ]))}
        <div class="row soc-toolbar">
          ${can("edit") ? btn("edit", item.draft ? "Edit draft" : "Create revision draft") : ""}
          ${can("create") || (can("discard") && item.draft) ? fleetActions(terms.name,
            (can("create") ? fleetCommand("copy", "Copy") + fleetCommand("reverse", "Reverse") +
             fleetCommand("season", "Copy to new season") : "") +
            (can("discard") && item.draft ? fleetCommand("discard", "Discard draft") : "")) : ""}
          ${can("edit") && item.draft ? btn("validate", "Validate draft") : ""}
          ${managed && hasRoleGrant("company.acmi.view") ? btn("acmi-plan", "Open ACMI operational planning") : ""}
          ${!managed && can("publish") && item.draft ? btn("publish", "Preview publication") : ""}
          ${can("retire") && latest?.state === "published" ? btn("retire", "Preview withdrawal") : ""}
          ${can("publish") && latest?.state === "retired" ? btn("restore", "Preview reinstatement") : ""}
          ${latest ? btn("show-in-timetable", "View in timetable") : ""}
        </div>
        <div data-soc-validation></div>
        ${item.operations?.length ? `<h3>Completed service operations</h3>${table(["Source","Reported flight number","Flights"],item.operations.map(r =>
          [r.source === "otto" ? "Otto" : "Pilot",esc(r.flight_number),r.flights]))}` : ""}
        ${item.revisions.length ? `<h3>Revision history</h3>${table(["Revision", "Effective UTC", "Flight numbers", "Status", "Published UTC", "Staff", "Reason"], item.revisions.map(r =>
          [r.rev, esc(aviation.date(r.effective)), esc(flightDays(r.terms)), esc(r.state), esc(utc(r.at)), staffPilotLink(r.actor, {at:r.at}), esc(r.reason || "")]))}` : ""}
        ${item.cancellations?.length ? `<h3>Cancelled departures</h3>${table(["Flight","Sector","Scheduled departure","Cancelled","Reason"],
          item.cancellations.map(r => [esc(r.flight),esc(route(r)),esc(utc(r.dep)),esc(utc(r.cancelled_at)),esc(cancellationReason(r.reason))]))}` : ""}
        ${item.history.length ? `<details class="soc-advanced"><summary>Audit history (${item.history.length})</summary>${table(
          ["Action", "Staff", "Time", "Dated changes", ...(retirementAudit ? ["Retired types excluded"] : [])],
          item.history.map(r => [esc(r.action === "legacy_retirement_remediation" ? "Retired aircraft remediation" : r.action),
            typeof staffPilotLink === "function" ? staffPilotLink(r.actor, {at:r.at}) : esc(r.actor), esc(utc(r.at)), r.affected,
            ...(retirementAudit ? [esc((r.excluded_retired_aircraft || []).join(", "))] : [])]))}</details>` : ""}
        <div class="fleet-actions-menu" popover></div>`;
    const selection = [{id: item.id, version: item.version}];
    clickAction(body, "edit", () => editor(item, undefined, {returnTo}));
    bindFleetActions(body, action => socSecondary(action, {...item, name:terms.name, release_state:latest?.state}));
    clickAction(body, "validate", async () => {
      const result = await write("/validate", {selection, effective: date, action: "publish"});
      if (dlg.isConnected && active()) previewResult(body.querySelector("[data-soc-validation]"),result);
    });
    for (const mode of ["publish", "retire", "restore"]) {
      clickAction(body, mode, () => publication(selection, mode, terms.start));
    }
    clickAction(body, "show-in-timetable", () => {
      dlg.close();
      timeMode = "dated";
      timeQuery = {start: terms.start, end: afterDays(terms.start, 6), service: item.id};
      return view("timetable");
    });
    clickAction(body, "acmi-plan", () => { S.pendingAcmiContract = terms.contract_id; show("staff/acmi"); });
  }

  let airportSequence = 0;
  function airportControl(label, key, val, fixed = false) {
    const list = "soc-airports-" + ++airportSequence;
    return `${field(label, key, "text", val, `required list="${list}" autocomplete="off" placeholder="ICAO, IATA or name"${fixed ? " readonly" : ""}`)}
      <datalist id="${list}"></datalist>`;
  }

  function wireAirport(input, changed) {
    let timer, version = 0;
    const list = input.parentElement.nextElementSibling;
    input.addEventListener("input", () => {
      clearTimeout(timer);
      const request = ++version;
      const q = input.value.trim();
      if (q.length < 2) { list.replaceChildren(); return; }
      timer = setTimeout(async () => {
        try {
          const result = await api(queries("/catalogue", {kind:"airports", q}));
          if (request !== version || !input.isConnected || !active()) return;
          list.replaceChildren(...result.airports.map(row => new Option(
            `${row.iata || row.icao} · ${row.name} · ${row.zone || "Time zone unresolved"}`, row.icao)));
        } catch { if (input.isConnected && active()) list.replaceChildren(); }
      }, 240);
    });
    input.addEventListener("change", () => {
      input.value = input.value.trim().toUpperCase();
      changed();
    });
  }

  const sectorEligibility = group => ({types:checked(group,"types"), divisions:checked(group,"divisions")});
  function blockControls(leg) {
    return `<div class="soc-block-controls">
      ${field("Block time (HH:MM)","block","text",leg.blockText ?? (leg.block ? length(leg.block) : ""),
        'required maxlength="5" pattern="(?:[01][0-9]|2[0-3]):[0-5][0-9]|24:00" placeholder="02:36" title="Enter a duration from 00:01 to 24:00"')}
      <label class="soc-compact-check"><input type="checkbox" name="estimateBlock" ${leg.autoBlock ? "checked" : ""}>
        Use estimated block time</label>
      <small data-block-estimate aria-live="polite"></small>
    </div>`;
  }

  function departureControls(leg, first, basis) {
    return `<div class="soc-departure-controls">
      ${first ? `<label class="soc-compact-check"><input type="checkbox" name="utc" ${basis==="utc" ? "checked" : ""}>
        Use UTC times <small>(all sectors)</small></label>${staffHelp("Airport-local and UTC times", "Airport-local entry follows the origin’s local clock and daylight saving. UTC entry keeps the same UTC clock time across operating dates.")}` : ""}
      ${field("Departure time","departure","time",leg.departure,"required").replace("<label>Departure time",
        '<label><span data-clock-label>Departure time</span>')}
    </div>`;
  }

  function wireLegacy(group, changed, eligibility = () => sectorEligibility(group)) {
    const origin = group.querySelector('[name="origin"]');
    const dest = group.querySelector('[name="destination"]');
    const chosen = group.querySelector('[name="route"]');
    const notes = group.querySelector("[data-soc-route-note]");
    const block = group.querySelector('[name="block"]');
    const automatic = group.querySelector('[name="estimateBlock"]');
    const status = group.querySelector("[data-block-estimate]");
    const airports = () => [origin,dest].map(input=>input.value.trim().toUpperCase());
    let request = 0, estimateVersion = 0, estimateTimer;
    function estimate(waitingForRoute = false) {
      const pending = ++estimateVersion;
      clearTimeout(estimateTimer);
      if (automatic.checked) {
        block.value = "";
        block.setCustomValidity("");
      }
      const [origin,destination] = airports();
      const ready = origin.length===4 && destination.length===4;
      status.textContent = ready ? "Calculating estimate…" : "Choose two airports to estimate.";
      if (!ready || waitingForRoute) return;
      const {types,divisions} = eligibility();
      const params = new URLSearchParams({kind:"estimate",origin,destination,route:chosen.value});
      for (const type of types) params.append("types",type);
      for (const division of divisions) params.append("divisions",division);
      estimateTimer = setTimeout(async()=>{
        try {
          const result = await api(root+"/catalogue?"+params);
          if (pending!==estimateVersion || !group.isConnected || !active()) return;
          const estimate = result.estimate;
          status.textContent = estimate ? `${hm(estimate.minutes)} estimated · ${estimate.source}` : "Estimate unavailable. Enter a block time.";
          if (estimate && automatic.checked) {
            block.value = length(estimate.minutes);
            changed();
          }
        } catch {
          if (pending===estimateVersion && group.isConnected && active()) status.textContent="Estimate unavailable. Enter a block time.";
        }
      },120);
    }
    const refresh = async (useDefault, notify = true) => {
      const version = ++request;
      const pair = airports();
      if (pair.some(code => code.length !== 4)) return;
      try {
        const result = await api(queries("/catalogue", {origin:pair[0], destination:pair[1]}));
        if (request !== version || !group.isConnected || !active()) return;
        const legacy = result.routes[0];
        group.dataset.zone = result.zones[pair[0]] || "";
        const label=group.querySelector("[data-clock-label]");
        if (label) label.textContent="Departure time · "+(group.closest("form").elements.utc.checked
          ?"UTC":group.dataset.zone || "airport local");
        if (chosen) {
          const previous = chosen.value;
          chosen.replaceChildren(new Option("Standalone", ""), ...(legacy ? [new Option(
            `${legacy.id} · ${legacy.origin}–${legacy.destination}${legacy.minutes ? " · " + hm(legacy.minutes) + " est." : ""}`, legacy.id)] : []));
          chosen.value = legacy && (previous === legacy.id || useDefault) ? legacy.id : "";
        }
        notes.innerHTML = `<span>${esc(pair.map(icao => `${icao} · ${result.zones[icao] || "Local time zone unresolved"}`).join(" / "))}</span>
          ${grants("policy.manage") ? pair.filter(icao=>!result.zones[icao]).map(icao=>
            `<button type="button" class="btn ghost" data-clock-airport="${esc(icao)}">Set ${esc(icao)} clock</button>`).join("") : ""}`;
        for (const button of notes.querySelectorAll("[data-clock-airport]")) click(button,()=>airportClock(button.dataset.clockAirport,refresh));
        estimate();
        if (notify) changed();
      } catch (error) {
        if (request===version && group.isConnected && active()) {
          notes.textContent=error.message;
          status.textContent="Estimate unavailable. Enter a block time.";
        }
      }
    };
    for (const input of [origin,dest]) {
      input.addEventListener("input",()=>{
        request++;
        group.dataset.zone="";
        chosen.replaceChildren(new Option("Standalone",""));
        notes.replaceChildren();
        estimate(true);
      });
      wireAirport(input,()=>{
        estimate(true);
        changed();
        return refresh(true);
      });
    }
    chosen.onchange=()=>{estimate(); changed();};
    automatic.onchange=()=>{estimate(); changed();};
    block.oninput=()=>{
      automatic.checked=false;
      block.setCustomValidity(block.value && !blockMinutes(block.value) ? "Enter a block time from 00:01 to 24:00 as HH:MM." : "");
    };
    group.addEventListener("change",event=>{
      if (["types","divisions"].includes(event.target.name)) estimate();
    });
    estimate(true);
    refresh(false, false);
    return estimate;
  }

  function blankLeg() {
    return {origin: "", destination: "", route: "", departure: "", offset: 0,
            block: "", autoBlock:true, turn: 0, types: [], divisions: []};
  }

  function airportClock(airport, reload) {
    const form = confirmAction(`Set ${airport} airport clock`,
      field("IANA time zone","zone","search","",'required list="soc-clock-zones"')+'<datalist id="soc-clock-zones"></datalist>',
      "Save airport clock", async fields=>{
        const result=await write("/policy",{mode:"zone",airport,zone:fields.zone,epoch:workspace.epoch});
        Object.assign(workspace,result);
        await reload(false);
      });
    wireZoneSearch(form);
  }
  function wireZoneSearch(form) {
    const input=form.elements.zone;
    let sequence=0;
    input.oninput=async()=>{
      const pending=++sequence;
      try {
        const result=await api(queries("/catalogue",{kind:"zones",q:input.value}));
        if (input.isConnected && pending===sequence) form.querySelector("datalist").replaceChildren(
          ...result.matches.map(zone=>new Option(zone,zone)));
      } catch (error) { if (input.isConnected) toast(error.message); }
    };
  }

  function commercialFields(terms = {}, contracts = true) {
    return `<details class="soc-advanced" ${terms.customer || terms.contract_id ? "open" : ""}>
      <summary>Commercial association</summary><div class="soc-fields">
        ${field("Find registered customer", "customerSearch", "search", "", 'placeholder="Name or customer code"')}
        ${select("Registered customer (optional)", "customer_ref", [["","No registered customer"],
          ...(terms.customer_ref ? [[terms.customer_ref, terms.customer || terms.customer_ref]] : [])],
          terms.customer_ref || "")}
        ${field("Ordinary planning label", "customer_label", "text", terms.customer, 'maxlength="45"')}
        ${contracts ? field("Contract ID (optional)", "contract_id", "text", terms.contract_id, 'maxlength="100"') :
          '<input type="hidden" name="contract_id">'}
        <small class="muted">${contracts ? "Select a registered customer before linking one of its contracts." :
          "The customer label is for planning. Contract flying uses ACMI preparation."}</small>
      </div></details>`;
  }

  const commercialTerms = params => ({customer_ref: params.customer_ref,
    customer: params.customer_label || "", contract_id: params.contract_id});
  function wireCustomer(form) {
    const input = form.elements.customerSearch;
    const choices = form.elements.customer_ref;
    const label = form.elements.customer_label;
    const contract = form.elements.contract_id;
    if (contract.type !== "hidden") contract.setAttribute("aria-label","Contract ID (optional)");
    const assignment = form.elements.aircraft_assignment;
    const syncAssignment = () => {
      const flexible = assignment?.querySelector('[value="flexible"]');
      if (!flexible) return;
      const linked = !!contract.value.trim();
      flexible.disabled = linked;
      if (linked) assignment.value = "restricted";
    };
    // Each editor can coexist with other staff panes or paired drafts.
    const list = document.createElement("datalist");
    list.id = "soc-contract-" + browserUUID();
    contract.setAttribute("list", list.id);
    contract.after(list);
    let version = 0, timer, contractVersion = 0;
    const available = () => form.isConnected && active();
    async function search(current) {
      const result = await api(queries("/catalogue",{kind:"customers",q:input.value.trim()}));
      if (!available() || current !== version) return;
      const keep = choices.selectedOptions[0];
      choices.replaceChildren(new Option("No registered customer",""),
        ...(keep?.value && !result.matches.some(row=>row.ref===keep.value) ? [keep] : []),
        ...result.matches.map(row=>new Option(row.name+" · "+(row.code || row.source),row.ref)));
      choices.value = keep?.value || "";
    }
    function searchContracts(query = "") {
      const current = ++contractVersion;
      const ref = choices.value;
      label.closest("label").hidden = !!ref;
      list.replaceChildren();
      if (!ref.startsWith("acmi:")) return;
      api(queries("/catalogue",{kind:"contracts",customer_ref:ref,q:query.slice(0,60)})).then(result=>{
        if (available() && current === contractVersion) list.replaceChildren(
          ...result.matches.map(row => new Option(row.name+" · "+row.status,row.id)));
      }).catch(error=>{ if (available()) toast(error.message); });
    }
    const run = () => {
      const current = ++version;
      clearTimeout(timer);
      timer = setTimeout(()=>search(current).catch(error=>{ if (available()) toast(error.message); }),170);
    };
    input.oninput = run;
    input.onfocus = run;
    choices.onchange = () => {
      label.value = "";
      searchContracts();
    };
    contract.onfocus = () => searchContracts();
    contract.oninput = () => { syncAssignment(); searchContracts(contract.value); };
    syncAssignment();
    searchContracts();
  }

  const modes = [["indefinite","Indefinite"],["seasonal","Seasonal"],["once","One-time"]];
  function validityFields(terms) {
    return select("Service validity","validity",modes,validity(terms)) +
      field("Service starts","start","date",terms.start,"required") +
      field("Season ends","end","date",terms.end);
  }
  function wireValidity(form) {
    const refresh = () => {
      const mode = form.elements.validity.value;
      const end = form.elements.end;
      end.closest("label").hidden = mode !== "seasonal";
      end.required = mode === "seasonal";
      if (end.required && !end.value && form.elements.start.value) end.value = afterDays(form.elements.start.value,27);
      form.querySelector("[data-recurring-days]").hidden = mode === "once";
    };
    form.elements.validity.onchange = refresh;
    refresh();
  }

  function blockSelector() {
    return select("Number block","block_id",[["","Automatic"]]);
  }
  function refreshBlocks(form) {
    const selectBox = form.elements.block_id;
    const value = selectBox.value;
    const choices = (workspace.blocks || []).filter(block=>!block.reserved &&
      block.namespace === form.elements.namespace.value.trim().toUpperCase() &&
      (!block.customer || block.customer.toLowerCase() === form.elements.customer_label.value.toLowerCase()));
    selectBox.replaceChildren(new Option("Automatic",""),...choices.map(row=>
      new Option(`${row.label || row.namespace} · ${row.first}–${row.last}`,row.id)));
    selectBox.value = choices.some(row=>String(row.id)===value) ? value : "";
  }

  function aircraftChoices(leg) {
    const list = (name, options, chosen) => `<div class="soc-check-list" role="group" aria-label="${name==="types" ? "Aircraft types" : "Divisions"}">
      ${options.map(([key,label])=>`<label><input type="checkbox" name="${name}" value="${esc(key)}" ${chosen.includes(key)?"checked":""}> ${esc(label)}</label>`).join("")}</div>`;
    return `<div class="soc-eligibility"><div><label>Aircraft types
      <input type="search" data-soc-type-filter placeholder="Code or name"></label>
      ${list("types",Object.entries(workspace.aircraft || {}).map(([key,label])=>[key,key+" · "+label]),leg.types)}
      </div><div><label>Divisions</label>${list("divisions",(workspace.divisions || []).map(key=>[key,key]),leg.divisions || [])}</div></div>`;
  }
  function wireAircraft(group) {
    const search = group.querySelector("[data-soc-type-filter]");
    search.oninput = () => {
      const query = search.value.toLowerCase();
      for (const input of group.querySelectorAll('[name="types"]')) {
        input.closest("label").hidden = !input.checked && !input.closest("label").textContent.toLowerCase().includes(query);
      }
    };
  }
  const checked = (node,key) => [...node.querySelectorAll(`[name="${key}"]:checked`)].map(input=>input.value);

  function blankService() {
    return {name: "", name_mode:"auto", basis: "local", start: date, end: "", validity:"indefinite", namespace: "PAC",
            customer: "", aircraft_assignment: "flexible", numbers: {}, _days:[0,1,2,3,4,5,6],
            legs: [blankLeg()], exceptions: [], suspensions: []};
  }

  function assignmentField(doc) {
    const restricted = ["restricted", "Restricted · designated types only"];
    const options = doc.contract_id ? [restricted] : [["flexible", "Flexible · prefer listed types"], restricted];
    return select("Aircraft assignment", "aircraft_assignment", options, doc.aircraft_assignment || "restricted");
  }

  async function legacyMigration() {
    const dlg = dialog("Legacy route migration");
    const body = dlg.querySelector(".soc-dialog-body");
    const labels = {new:"Ready to migrate to Basic", grandfathered:"Ready with grandfathered number",
      linked_advanced:"Covered by Advanced", linked_basic:"Covered by Basic", draft:"Draft awaiting publication",
      modified:"Source changed", ambiguous:"Ambiguous existing mapping", conflict:"Genuine number conflict",
      invalid:"Invalid reference or aircraft restriction", review:"Other review required", out_of_scope:"Other operating category"};
    const pageSize = 50;
    let status = "", search = "", page = 1;
    async function render() {
      const report = await write("/legacy-migration", {action:"preview"});
      if (!dlg.isConnected) return;
      body.innerHTML = `<p>${report.total} source routes · ${report.uncovered} without published SOC coverage ·
        ${report.publishable} migration drafts ready for publication</p>
        ${table(["Status","Routes"],Object.entries(report.counts).map(([key,n])=>[esc(labels[key]),n]))}
        <div class="row">${btn("report","Export migration CSV")}
        ${report.prepared ? btn("prepare","Prepare Basic drafts","primary") : ""}</div>
        <p data-migration-results role="status"></p>
        ${can("publish") && report.publishable ? `<form data-migration-publish class="soc-fields">
          ${field("Publication reason","reason","text","","required maxlength=300")}
          <button class="btn ghost">Validate migration drafts</button>
          </form><div data-migration-validation></div>` : ""}
        ${can("edit") && can("publish") ? `<details><summary>Retired aircraft remediation</summary>
          <form data-retirement-remediation class="soc-fields">
            ${field("Remediation reason","reason","text","","required maxlength=300")}
            <button class="btn ghost">Preview retired aircraft remediation</button>
          </form><div data-retirement-review></div></details>` : ""}
        ${can("publish") ? `<details><summary>Confirm a published mapping</summary><form data-legacy-confirm class="soc-fields">
          ${field("Legacy route","route","text","","required maxlength=24")}
          ${field("SOC service ID","service","text","","required maxlength=32")}
          ${field("Reason","reason","text","","required maxlength=300")}
          <button class="btn ghost">Confirm mapping</button></form></details>` : ""}
        <div class="soc-fields">
          ${field("Search routes","migration_search","search",search)}
          ${select("Migration status","migration_status",[["","All statuses"],...Object.entries(labels)],status)}
        </div><div data-migration-rows></div><div data-migration-repair></div>`;
      const validation = body.querySelector("[data-migration-validation]");
      const publish = body.querySelector("[data-migration-publish]");
      if (publish) {
        publish.oninput = () => validation.replaceChildren();
        submit(publish, async ({reason}) => {
          const result = await write("/legacy-migration",{action:"validate_publication",reason});
          if (!validation.isConnected || rowData(publish).reason !== reason) return;
          validation.innerHTML = `<p>${result.count} drafts reviewed for ${esc(result.effective)} UTC.</p>
            ${messages(result.warnings,"notice")}${messages(result.errors,"error")}
            ${result.token ? btn("publish-approved",`Publish ${result.count} validated Basic services`,"primary") : ""}`;
          clickAction(validation,"publish-approved",async () => {
            const saved = await write("/legacy-migration",{action:"publish_all",token:result.token,reason,confirmed:true});
            await render();
            await view("csv");
            if (dlg.isConnected) body.querySelector("[data-migration-results]").textContent =
              `${Object.keys(saved.revisions).length} Basic services published.`;
          });
        });
      }
      const remediation = body.querySelector("[data-retirement-remediation]");
      if (remediation) {
        const review = body.querySelector("[data-retirement-review]");
        remediation.oninput = () => review.replaceChildren();
        submit(remediation, async ({reason}) => {
          const result = await write("/legacy-migration", {action:"preview_remediation", reason});
          if (!review.isConnected || rowData(remediation).reason !== reason) return;
          review.innerHTML = `<p>${result.ready} services ready for an aircraft-only revision on ${esc(result.effective)} UTC.
            ${result.blocked} require review.</p>
            ${table(["Legacy route","Current number","Retired types","Remaining eligibility","Review"], result.rows.map(r =>
              [esc(r.route),esc(r.number),esc(r.excluded_retired_aircraft.join(", ")),esc(r.eligible.join(", ")),esc(r.detail)]))}
            ${result.token ? btn("apply-remediation", `Confirm ${result.ready} aircraft-only revisions`, "primary") : ""}`;
          clickAction(review, "apply-remediation", async () => {
            const saved = await write("/legacy-migration", {action:"remediate", token:result.token, reason, confirmed:true});
            await render();
            await view("csv");
            if (dlg.isConnected) body.querySelector("[data-migration-results]").textContent =
              `${Object.keys(saved.revisions).length} aircraft-only revisions published.`;
          });
        });
      }
      const confirmation = body.querySelector("[data-legacy-confirm]");
      if (confirmation) submit(confirmation, async fields => {
        await write("/legacy-migration",{action:"confirm_mapping",token:report.token,...fields});
        await render();
        if (dlg.isConnected) body.querySelector("[data-migration-results]").textContent = "Mapping confirmed.";
      });
      clickAction(body,"report",() => {
        const quote = value => {
          const cell = String(value ?? "");
          return '"' + (/^[=+@-]/.test(cell) ? "'" : "") + cell.replaceAll('"','""') + '"';
        };
        const columns = ["Route","From","To","Assigned aircraft","Publication eligible","Status","Covered","Grandfathered","Detail","Alternatives","Service","Warnings","Retired aircraft excluded","Issue category"];
        const rows = report.rows.map(r=>[r.route,r.origin,r.destination,r.aircraft.join(" "),(r.eligible || []).join(" "),labels[r.status],r.covered,
          r.grandfathered || false,r.detail,(r.alternatives || []).join(" "),r.service || r.services.join(" "),
          (r.warnings || []).join(" "),(r.excluded_retired_aircraft || []).join(" "),r.issue_kind]);
        const csv = [columns,...rows].map(row=>row.map(quote).join(",")).join("\r\n");
        const url = URL.createObjectURL(new Blob([csv],{type:"text/csv;charset=utf-8"}));
        const link = document.createElement("a");
        link.href=url; link.download="pac-legacy-migration-report.csv"; link.click();
        setTimeout(()=>URL.revokeObjectURL(url),1000);
      });
      clickAction(body,"prepare",async () => {
        const result = await write("/legacy-migration", {action:"apply",token:report.token});
        await render();
        await view("csv");
        if (dlg.isConnected) body.querySelector("[data-migration-results]").textContent = `${result.count} Basic drafts prepared.`;
      });
      const rowsHost = body.querySelector("[data-migration-rows]");
      const repair = body.querySelector("[data-migration-repair]");
      function drawRows() {
        repair.replaceChildren();
        const matching = report.rows.filter(r=>(!status || r.status === status) &&
          [r.route,r.origin,r.destination,...r.aircraft].some(value=>value.toLowerCase().includes(search.toLowerCase())));
        const last = Math.max(1,Math.ceil(matching.length/pageSize));
        page = Math.min(page,last);
        const rows = matching.slice((page-1)*pageSize,page*pageSize);
        rowsHost.innerHTML = table(["Route","Airports","Assigned types","Status","Detail","Retired types excluded","Eligible alternatives"], rows.map((r,i)=>[
          esc(r.route),esc(`${r.origin} → ${r.destination}`),esc(r.aircraft.join(", ")),esc(labels[r.status]),
          esc([r.detail || r.service || r.services.join(", "),...(r.warnings || [])].filter(Boolean).join(" ")),
          esc((r.excluded_retired_aircraft || []).join(", ")),
          esc((r.alternatives || []).join(", ")) + (r.status === "invalid" && !r.service && r.alternatives?.length
            ? ` <button class="btn ghost small" type="button" data-repair-row="${i}">Review aircraft correction</button>` : "")
        ])) + `<div class="row"><span>${matching.length} routes · Page ${page} of ${last}</span>
          ${page > 1 ? btn("prev","Previous") : ""}${page < last ? btn("next","Next") : ""}</div>`;
        clickAction(rowsHost,"prev",()=>{page--;drawRows();});
        clickAction(rowsHost,"next",()=>{page++;drawRows();});
        for (const button of rowsHost.querySelectorAll("[data-repair-row]")) click(button,()=>{
          const row = rows[Number(button.dataset.repairRow)];
          repair.innerHTML = `<form class="soc-fields"><h3>Correct ${esc(row.route)} aircraft</h3>
            ${select("Eligible aircraft","aircraft",row.alternatives.map(code=>[code,code]),row.alternatives[0])}
            ${field("Correction reason","reason","text","","required maxlength=300")}
            <button class="btn ghost">Prepare corrected Basic draft</button></form>`;
          repair.querySelector("select").focus();
          submit(repair.querySelector("form"),async fields => {
            await write("/legacy-migration",{action:"repair",route:row.route,aircraft:[fields.aircraft],reason:fields.reason,token:report.token});
            await render();
            if (dlg.isConnected) body.querySelector("[data-migration-results]").textContent = `${row.route} draft prepared with its original number.`;
            await view("csv");
          });
        });
      }
      body.querySelector('[name="migration_status"]').onchange = e => {status=e.target.value;page=1;drawRows();};
      body.querySelector('[name="migration_search"]').oninput = e => {search=e.target.value;page=1;drawRows();};
      drawRows();
    }
    await render();
  }

  function customName(doc) {
    return doc.name_mode === "auto" ? "" : doc.name || "";
  }

  const nameSummary = () => '<p class="soc-name-summary"><span data-name-kind>Automatic name</span> <strong data-service-name></strong></p>';
  const customNameField = doc => `<div class="soc-fields"><div class="staff-help-field">
    ${field("Custom service name", "name", "text", customName(doc), `maxlength="90" placeholder="Optional"
      data-legacy-name="${esc(doc.name_mode ? "" : doc.name)}" ${doc.contract_id && customName(doc) ? "required" : ""}`)}
    ${staffHelp("Automatic service name", "An automatic name follows the airport sequence. Enter a name here to keep it when the route changes.")}
    </div>${btn("automatic-name", "Reset to automatic")}</div>`;
  const named = (form, legs) => {
    const input = form.elements.name, name = input.value.trim();
    return name ? {name, name_mode:input.dataset.legacyName === name ? "" : "custom"} :
      {name:socRouteName(legs), name_mode:"auto"};
  };
  function wireName(form, readLegs, changed = () => {}) {
    const display = form.querySelector("[data-service-name]");
    const kind = form.querySelector("[data-name-kind]");
    const reset = form.querySelector('[data-soc-action="automatic-name"]');
    const draw = () => {
      const result = named(form, readLegs());
      kind.textContent = {custom:"Custom name", auto:"Automatic name"}[result.name_mode] || "Existing name";
      display.textContent = result.name || "Choose a complete airport sequence";
      reset.disabled = result.name_mode === "auto" || form.elements.name.required;
    };
    clickAction(form, "automatic-name", () => {
      form.elements.name.value = "";
      form.elements.name.dispatchEvent(new Event("input", {bubbles:true}));
      changed();
      form.elements.name.focus();
    });
    form.addEventListener("input", draw);
    form.addEventListener("change", draw);
    draw();
  }

  function modeChange(form, item, current, opening, read, dlg) {
    const select = form.elements.editor_model;
    if (!select) return;
    select.onchange = () => {
      const target = select.value;
      select.value = current;
      try {
        opening.drafts[current] = read();
        dlg.close();
        editor(item, target, opening);
      } catch (error) { toast(error.message); }
    };
  }

  function confirmModelChange(item, next) {
    const saved = item?.draft || item?.revisions[0]?.terms;
    if (saved && basic(saved) !== basic(next) &&
        !confirm(`Save this draft as ${basic(next) ? "Basic" : "Advanced"}? The previous draft settings specific to its model will be replaced.`)) {
      throw new Error("Scheduling model change cancelled.");
    }
  }

  function basicEditor(item, source, opening) {
    const doc = structuredClone(source || blankService()), leg = doc.legs[0];
    if (!source) doc.start = "";
    const dlg = dialog(item ? "Basic service editor" : "New Basic service", opening.returnTo);
    const body = dlg.querySelector(".soc-dialog-body"), frozen = !!item?.revisions.length;
    const conversion = Boolean(frozen && !basic(item.revisions[0].terms));
    const periods = basic(doc) ? [...doc.suspensions] : [];
    body.innerHTML = `<form class="soc-service-editor">
      <fieldset><legend>Service details</legend>${nameSummary()}<div class="soc-fields">
        ${!doc.contract_id ? select("Scheduling model", "editor_model", [["basic","Basic"],["advanced","Advanced"]], "basic") : ""}
        ${field("Service category","category","text",doc.category || "Mainline",'required maxlength="48"')}
        ${groupPicker(doc.group)}
      </div></fieldset>
      <fieldset><legend>Flight numbering</legend><div class="soc-fields">
        ${field("Operating namespace","namespace","text",doc.namespace,'required maxlength="8"')}
        ${field("Flight number","flight_number","number",doc.numbers.basic || "",'required min="1" max="999999"')}
        ${blockSelector()}${btn("suggest","Generate flight number")}
      </div></fieldset>
      <fieldset><legend>Operating schedule</legend><div class="soc-fields">
        ${airportControl("Departure airport","origin",leg.origin,frozen)}
        ${airportControl("Arrival airport","destination",leg.destination,frozen)}
        ${field("Estimated block","block","text",leg.blockText ?? (leg.block ? length(leg.block) : ""),'required placeholder="HH:MM"')}
        ${btn("estimate","Estimate block")}
      </div></fieldset>
      <fieldset data-basic-aircraft><legend>Aircraft eligibility</legend>
        ${assignmentField(doc)}${aircraftChoices(leg)}
      </fieldset>
      <fieldset><legend>Effective dates and seasonal validity</legend><div class="soc-fields">
        ${field("Effective from","start","date",doc.start || "")}
        ${field("Effective until","end","date",doc.end || "")}
      </div></fieldset>
      ${conversion ? "<p>Publishing this revision converts the service. Review dated departures and retained commitments before confirming.</p>" : ""}
      <details class="soc-advanced"><summary>Advanced settings</summary>
        ${customNameField(doc)}
        ${field("Staff notes","notes","text",doc.notes,'maxlength="500"')}
        <details ${leg.route ? "open" : ""}><summary>Legacy association</summary>
          ${field("Legacy route ID","legacy_route","text",leg.route,'maxlength="24"')}</details>
        <details><summary>Temporary suspension</summary><div data-basic-periods></div>${btn("add-period","Add suspension")}</details>
      </details>
      ${commercialFields(doc)}
      <fieldset><legend>Validation and publication review ${staffHelp("Validation and publication", "Validation checks the draft. Publishing requires its own preview, permissions and confirmation.")}</legend>
        <div class="soc-toolbar row">${btn("validate-editor","Validate draft")}<button class="btn primary">Save draft</button>
        ${can("create") ? btn("reverse-basic","Generate return service") : ""}
        ${can("publish") ? btn("preview-editor","Preview publication") : ""}</div>
        <p role="status" data-basic-feedback></p></fieldset></form><div data-soc-inline-publish></div>`;
    const form = body.querySelector("form"), feedback = body.querySelector("[data-basic-feedback]");
    const modelChoice = form.elements.editor_model;
    if (modelChoice) modelChoice.querySelector('[value="advanced"]').disabled =
      !workspace.allow_new_advanced && (!item?.revisions[0] || basic(item.revisions[0].terms));
    const inline = body.querySelector("[data-soc-inline-publish]");
    form.addEventListener("input",()=>inline.replaceChildren());
    for (const key of ["origin","destination"]) wireAirport(form.elements[key],()=>{});
    wireAircraft(form.querySelector("[data-basic-aircraft]"));
    wireCustomer(form);
    refreshBlocks(form);
    form.addEventListener("input", event => {
      if (["namespace", "customer_label", "customer_ref"].includes(event.target.name)) refreshBlocks(form);
    });
    const periodBox = form.querySelector("[data-basic-periods]");
    function renderPeriods() {
      periodBox.innerHTML = periods.map((period,index)=>`<div class="soc-fields" data-period="${index}">
        ${field("Suspension from","suspend_from","date",period.start,"required")}
        ${field("Suspension through","suspend_through","date",period.end,"required")}
        ${btn("remove-period","Remove suspension")}</div>`).join("");
      for (const row of periodBox.querySelectorAll("[data-period]")) {
        const index = Number(row.dataset.period);
        row.oninput = () => { periods[index] = {start:row.querySelector('[name="suspend_from"]').value,
                                               end:row.querySelector('[name="suspend_through"]').value}; };
        clickAction(row,"remove-period",()=>{periods.splice(index,1);renderPeriods();inline.replaceChildren();});
      }
    }
    clickAction(form,"add-period",()=>{periods.push({start:"",end:""});renderPeriods();inline.replaceChildren();});
    renderPeriods();
    const basicRoute = () => [{origin:form.elements.origin.value, destination:form.elements.destination.value}];
    wireName(form, basicRoute);
    modeChange(form, item, "basic", opening, () => terms(true), dlg);
    function terms(partial = false) {
      const {namespace,flight_number,origin,destination,category,start,end,group,notes,block,legacy_route,
             aircraft_assignment} = rowData(form);
      const minutes = blockMinutes(block);
      if (!minutes && !partial) throw new Error("Enter estimated block in HH:MM.");
      return {scheduling_model:"basic", ...named(form, basicRoute()),namespace,start,end,category,group,notes,aircraft_assignment,
        ...commercialTerms(rowData(form)), contract_id:doc.contract_id || "",
        numbers:flight_number ? {basic:flight_number} : {}, exceptions:[], suspensions:periods,
        legs:[{origin,destination,route:legacy_route,
          block:minutes,...(partial ? {blockText:block} : {}),types:checked(form,"types"),divisions:checked(form,"divisions")}]};
    }
    async function save() {
      const doc = terms();
      confirmModelChange(item, doc);
      const result = await write(item ? "/edits" : "/drafts", item ? {terms:doc,selection:commandRows([item])} : {terms:doc});
      item = await api(root + "/service/" + (result.id || item.id));
      if (doc.group && !workspace.groups.some(group => group.toLowerCase() === doc.group.trim().toLowerCase()))
        workspace.groups.push(doc.group.trim());
      feedback.textContent = "Draft saved.";
      await view("schedules");
      return doc;
    }
    submit(form,()=>save());
    clickAction(form,"reverse-basic",async()=>{
      const block_id = form.elements.block_id.value;
      await save();
      const saved = await write("/copy",{mode:"reverse",selection:commandRows([item]),block_id,generate_number:true});
      if (saved.notice) toast(saved.notice);
      if (dlg.isConnected) {
        dlg.close();
        editor(await api(root + "/service/" + saved.id));
      }
    });
    clickAction(form,"estimate", async () => {
      const f = form.elements;
      const result = await api(queries("/catalogue",{kind:"estimate",origin:f.origin.value,destination:f.destination.value,
        types:checked(form,"types")[0] || "",divisions:checked(form,"divisions")[0] || ""}));
      if (!result.estimate) throw new Error("Choose eligible aircraft and both airports.");
      f.block.value = length(result.estimate.minutes);
    });
    clickAction(form,"suggest",async()=>{
      const result = await write("/editor-number",{terms:terms(),service:item?.id || "",block_id:form.elements.block_id.value});
      form.elements.flight_number.value = result.number;
    });
    clickAction(form,"validate-editor",async()=>{
      const result = await write("/editor-check",{terms:terms(),service:item?.id || ""});
      feedback.textContent = [...result.errors.map(r=>r.message),...result.warnings].join(" · ") || "Draft validated.";
    });
    clickAction(form,"preview-editor",async()=>{
      const doc = await save();
      if (dlg.isConnected) publication(commandRows([item]),"publish",doc.start || date,inline);
    });
  }

  function editor(item, override, opening = {}) {
    const saved = opening.seed || item?.draft || item?.revisions[0]?.terms;
    const model = override || saved?.scheduling_model || (saved ? "advanced" : workspace.default_scheduling_model);
    opening.drafts ||= {};
    const source = opening.drafts[model] || opening.drafts[model === "basic" ? "advanced" : "basic"] || saved;
    if (model === "basic") return basicEditor(item, source, opening);
    const doc = structuredClone(source && !basic(source) ? source : blankService());
    if (source && basic(source)) {
      Object.assign(doc, {name:source.name, name_mode:source.name_mode, namespace:source.namespace, customer:source.customer,
        customer_ref:source.customer_ref, aircraft_assignment:source.aircraft_assignment,
        group:source.group, category:source.category, notes:source.notes, end:source.end,
        validity:source.end ? "seasonal" : "indefinite", start:source.start || date, _days:[],
        legs:source.legs.map(leg => ({...blankLeg(), ...leg}))});
    }
    const frozen = !!item?.revisions.length;
    const dlg = dialog(item ? "Schedule editor" : "New schedule", opening.returnTo);
    const body = dlg.querySelector(".soc-dialog-body");
    let savedForm = null, saving = null;
    const legHTML = (leg, i) => `<fieldset data-soc-leg><legend>Sector ${i + 1}</legend><div class="soc-fields">
      ${airportControl("Origin ICAO", "origin", leg.origin, frozen)}
      ${airportControl("Destination ICAO", "destination", leg.destination, frozen)}
      ${select("Legacy route", "route", [["", "Standalone"], ...(leg.route ? [[leg.route, leg.route]] : [])], leg.route)}
      ${departureControls(leg,i===0,doc.basis)}
      ${field("Day offset from first sector", "offset", "number", leg.offset, i ? 'min="-2" max="7"' : "readonly")}
      ${blockControls(leg)}
      ${field("Minimum ground time before sector", "turn", "number", leg.turn, 'min="0" max="1440"')}
      </div><details class="soc-sector-eligibility" open><summary>Aircraft eligibility for sector ${i + 1}</summary>
      ${aircraftChoices(leg)}</details>
      <p class="soc-inline-info" data-soc-route-note></p>
      <p class="soc-inline-info" data-soc-clock></p>
      <p class="soc-inline-info" data-soc-eligibility></p>
      ${!frozen ? btn("remove-leg", "Remove sector") + (i ? btn("up-leg", "Move sector up") : "") : ""}
      </fieldset>`;

    function read(form) {
      const params = rowData(form);
      const legs = [...form.querySelectorAll("[data-soc-leg]")].map(node => {
        const value = k => node.querySelector(`[name="${k}"]`).value;
        return {origin: value("origin"), destination: value("destination"), route: value("route"), departure: value("departure"),
                offset: value("offset"), block: blockMinutes(value("block")), turn: value("turn"),
                ...sectorEligibility(node)};
      });
      const exceptions = new Map();
      for (const row of form.querySelectorAll("[data-soc-exception]")) {
        const value = k => row.querySelector(`[name="${k}"]`).value;
        const day = value("exceptionDate");
        const action = value("exceptionAction");
        const existing = exceptions.get(day);
        if (existing && (existing.action !== "retime" || action !== "retime")) {
          throw new Error("A suppressed date cannot also have another exception.");
        }
        const event = existing || {date: day, action, timings: []};
        if (action === "retime") event.timings.push({sector: value("exceptionSector"), departure: value("exceptionTime"),
                                                    fold: value("exceptionFold")});
        exceptions.set(day, event);
      }
      return {scheduling_model:"advanced", ...named(form, legs), namespace: params.namespace, group: params.group, notes:params.notes,
        ...(params.category ? {category: params.category} : {}), ...commercialTerms(params), basis: doc.basis,
        aircraft_assignment: params.aircraft_assignment,
        start: params.start, end: params.validity === "seasonal" ? params.end : params.validity === "once" ? params.start : "",
        validity:params.validity, legs,
        numbers: params.validity === "once" ? (params.commonNumber && params.start ? {[weekdayOf(params.start)]:params.commonNumber} : {})
          : Object.fromEntries(weekdays.map((_, i) => [i, params["day" + i]]).filter(([i,n]) => n && params["operate"+i])),
        exceptions: [...exceptions.values()], suspensions: [...form.querySelectorAll("[data-soc-suspension]")].map(row => ({
          start: row.querySelector('[name="suspensionStart"]').value, end: row.querySelector('[name="suspensionEnd"]').value
        }))};
    }

    function draw() {
      const exceptionsOpen = body.querySelector("[data-soc-exceptions]")?.open;
      const advancedOpen = body.querySelector("[data-soc-advanced-settings]")?.open;
      const exRows = doc.exceptions.flatMap(ex => ex.action === "skip" ? [{...ex, sector: 1}]
        : ex.timings.map(t => ({date: ex.date, action: ex.action, ...t})));
      body.innerHTML = `<form class="soc-service-editor">
        <div class="soc-editor-actions">
          <button class="btn primary" type="submit">Save draft</button>
          ${btn("validate-editor", "Validate draft")}
          ${can("publish") ? btn("preview-editor", "Preview publication") : ""}
          <span class="muted" data-soc-save-state>${item?.draft ? "Draft saved" : "Unsaved changes"}</span>
        </div>
        <fieldset><legend>Service details</legend>${nameSummary()}<div class="soc-fields">
          ${!source?.contract_id && doc.legs.length === 1 ?
            select("Scheduling model", "editor_model", [["basic","Basic"],["advanced","Advanced"]], "advanced") : ""}
          ${groupPicker(doc.group)}
          ${labelPicker("Service category", "category", doc.category, workspace.categories || [])}
        </div></fieldset>
        <fieldset><legend>Flight numbering</legend><div class="soc-fields soc-inline-namespace">
          ${field("Operating namespace", "namespace", "text", doc.namespace, 'required maxlength="8"')}
        </div>
          <div data-recurring-days><div class="row soc-toolbar">${[["daily","Daily"],["weekdays","Weekdays"],["weekend","Weekends"],["clear-days","Clear"]]
            .map(([id,label]) => btn(id,label)).join("")}</div>
          <div class="soc-days">${weekdays.map((day,i) => `<div>
            <label class="soc-day-toggle"><input type="checkbox" name="operate${i}" aria-label="${day} operates"
              ${(doc._days || Object.keys(doc.numbers).map(Number)).includes(i) ? "checked" : ""}><span>${day}</span></label>
            <input type="number" aria-label="${day}" name="day${i}" min="1" max="999999" value="${esc(String(doc.numbers[i] || ""))}" placeholder="—">
          </div>`).join("")}</div></div>
          <div class="soc-fields soc-number-line">
            ${field("Common flight number", "commonNumber", "number", doc._common ?? (validity(doc)==="once" ? Object.values(doc.numbers)[0] : ""), 'min="1" max="999999"')}
            ${btn("apply-number", "Apply to days")}
            ${blockSelector()}
            ${select("Generator parity", "parity", [["any","Any"],["odd","Odd"],["even","Even"]])}
            ${btn("suggest", "Suggest number")}
          </div>
          <div data-soc-suggestion aria-live="polite"></div>
        </fieldset>
        <section class="soc-editor-section"><h3>Operating schedule</h3>
          ${doc.legs.map(legHTML).join("")}${!frozen ? btn("add-leg", "Add sector") : ""}</section>
        <fieldset><legend>Aircraft assignment</legend>${assignmentField(doc)}</fieldset>
        <fieldset><legend>Effective dates and seasonal validity</legend><div class="soc-fields">${validityFields(doc)}</div></fieldset>
        ${commercialFields(doc)}
        <details class="soc-advanced" data-soc-advanced-settings ${advancedOpen ? "open" : ""}><summary>Advanced settings</summary>
        ${customNameField(doc)}
        ${field("Staff notes", "notes", "text", doc.notes, 'maxlength="500"')}
        </details>
        <details class="soc-advanced" data-soc-exceptions ${exceptionsOpen ? "open" : ""}><summary>Exceptions and suspensions</summary>
        <fieldset><legend>Date exceptions</legend>
          ${exRows.map(row => `<div class="soc-fields" data-soc-exception>
            ${field("Service date", "exceptionDate", "date", row.date, "required")}
            ${select("On this date", "exceptionAction", [["skip", "Do not operate"], ["retime", "Change departure time"]], row.action)}
            ${field("Sector", "exceptionSector", "number", row.sector, 'min="1" max="8"')}
            ${field("Override departure", "exceptionTime", "time", row.departure)}
            ${select("Repeated local time", "exceptionFold", [["", "Choose departure occurrence"],
                [0, "First occurrence"], [1, "Second occurrence"]], row.fold)}
            ${btn("remove-exception", "Remove exception")}</div>`).join("")}
          ${btn("add-exception", "Add date exception")}
        </fieldset>
        <fieldset><legend>Temporary suspensions</legend>
          <p class="muted">Departures are suspended on both dates and all dates between them. The normal pattern resumes afterward.</p>
          ${doc.suspensions.map(row => `<div class="soc-fields" data-soc-suspension>
            ${field("First suspended service date", "suspensionStart", "date", row.start, "required")}
            ${field("Last suspended service date", "suspensionEnd", "date", row.end, "required")}
            ${btn("remove-suspension", "Remove suspension")}</div>`).join("")}
          ${btn("add-suspension", "Add suspension")}
        </fieldset>
        </details>
        <fieldset><legend>Validation and publication review ${staffHelp("Validation and publication", "Validate to check policy, timings and aircraft eligibility. Publication requires a separate preview and confirmation.")}</legend>
        <p role="alert" data-soc-form-error></p>
        <div data-soc-editor-check aria-live="polite"></div></fieldset>
        </form><div data-soc-inline-publish></div>`;
      const form = body.querySelector("form");
      wireValidity(form);
      wireCustomer(form);
      refreshBlocks(form);
      const storeInputs = () => {
        Object.assign(doc, read(form));
        [...form.querySelectorAll("[data-soc-leg]")].forEach((node,index)=>{
          doc.legs[index].blockText=node.querySelector('[name="block"]').value;
          doc.legs[index].autoBlock=node.querySelector('[name="estimateBlock"]').checked;
        });
        doc._days = weekdays.flatMap((_,i) => form.elements["operate"+i].checked ? [i] : []);
        doc._common = form.elements.commonNumber.value;
      };
      const update = mutate => () => { storeInputs(); mutate(doc); draw(); };
      wireName(form, () => [...form.querySelectorAll("[data-soc-leg]")].map(leg => ({
        origin: leg.querySelector('[name="origin"]').value, destination: leg.querySelector('[name="destination"]').value
      })));
      modeChange(form, item, "advanced", opening, () => { storeInputs(); return structuredClone(doc); }, dlg);
      clickAction(form, "add-leg", update(data => {
        if (data.legs.length < 8) data.legs.push({...blankLeg(), origin: data.legs.at(-1).destination});
      }));
      form.querySelectorAll("[data-soc-leg]").forEach((node, i) => {
        clickAction(node, "remove-leg", () => {
          if (doc.legs.length > 1) confirmAction("Remove sector",`<p>Remove sector ${i+1} from this draft?</p>`,"Remove sector",
            update(data => { data.legs.splice(i, 1); data.legs[0].offset = 0; }));
        });
        clickAction(node, "up-leg", update(data => { [data.legs[i - 1], data.legs[i]] = [data.legs[i], data.legs[i - 1]]; data.legs[0].offset = 0; }));
      });
      clickAction(form, "add-exception", update(data => {
        if (data.exceptions.length < 366) data.exceptions.push({date: "", action: "skip"});
      }));
      form.querySelectorAll("[data-soc-exception]").forEach(node => clickAction(node, "remove-exception", () =>
        confirmAction("Remove date exception","<p>The normal operating pattern will apply on this date.</p>","Remove exception",
          ()=>{node.remove(); storeInputs(); draw();})));
      clickAction(form, "add-suspension", update(data => {
        if (data.suspensions.length < 25) data.suspensions.push({start: data.start, end: data.start});
      }));
      form.querySelectorAll("[data-soc-suspension]").forEach(node => clickAction(node, "remove-suspension", () =>
        confirmAction("Remove suspension","<p>The normal operating pattern will apply during this interval.</p>","Remove suspension",
          ()=>{node.remove(); storeInputs(); draw();})));
      let adviceVersion = 0, timer;
      const inline = body.querySelector("[data-soc-inline-publish]");
      const feedback = form.querySelector("[data-soc-editor-check]");
      const state = form.querySelector("[data-soc-save-state]");
      const updateClocks = result => {
        const nodes = [...form.querySelectorAll("[data-soc-leg]")];
        for (const [i,node] of nodes.entries()) {
          const mins = blockMinutes(node.querySelector('[name="block"]').value);
          const sample = result?.sample?.find(r => r.leg === i+1);
          const zone = node.dataset.zone;
          node.querySelector("[data-clock-label]").textContent = "Departure time · " +
            (doc.basis === "utc" ? "UTC" : zone || "airport local");
          const ground = i > 0 && sample && result.sample[i-1] ? (sample.dep-result.sample[i-1].arr)/60 : null;
          const dateDiff = sample?.dep_local && sample?.arr_local && sample.dep_local.slice(0,10) !== sample.arr_local.slice(0,10);
          node.querySelector("[data-soc-clock]").textContent = [
            mins ? "Block " + hm(mins) : "Block duration required",
            sample ? `Dep ${utc(sample.dep)} → Arr ${utc(sample.arr)}` : "",
            sample?.dep_local || sample?.arr_local ? `Local ${aviation.local(sample.dep_local,aviation.day(sample.dep))} → ${aviation.local(sample.arr_local,aviation.day(sample.arr))}` : "",
            dateDiff ? (sample.arr_local < sample.dep_local ? "Prior local arrival date" : "Overnight / local date change") : "",
            ground !== null ? `${ground} min ground before departure` : ""].filter(Boolean).join(" · ");
          node.querySelector("[data-soc-eligibility]").textContent = [...checked(node,"types"),...checked(node,"divisions")].join(", ");
        }
      };
      async function check(brief = false) {
        let terms;
        try { terms = read(form); } catch (error) { if (!brief) feedback.textContent = error.message; return; }
        if (!brief) clearTimeout(timer);
        const version = ++adviceVersion;
        if (brief && (!terms.name || !Object.keys(terms.numbers).length ||
            terms.legs.some(l => !l.origin || !l.destination || !l.departure || !l.block || !(l.types.length || l.divisions.length)))) return;
        try {
          const result = item?.draft && savedForm === JSON.stringify(terms) && !brief
            ? await write("/validate", {selection:commandRows([item]), effective: terms.start > date ? terms.start : date, action:"publish"})
            : await write("/editor-check", {terms, brief, service:item?.id || ""});
          if (version !== adviceVersion || !form.isConnected || !active()) return;
          if (result.counts) previewResult(feedback,result);
          else {
            updateClocks(result);
            if (!brief || result.errors.length) feedback.innerHTML = `${!brief ? `<p role="status">${result.total} projected sectors</p>` : ""}${groupIssues(result.errors,"error")}${groupIssues(result.warnings,"notice")}`;
          }
        } catch (error) { if (!brief && version === adviceVersion && form.isConnected) feedback.textContent = error.message; }
      }
      const changed = () => {
        inline.replaceChildren();
        adviceVersion++;
        feedback.replaceChildren();
        form.querySelector("[data-soc-suggestion]").replaceChildren();
        state.textContent = "Unsaved changes";
        refreshBlocks(form);
        form.querySelector('[data-soc-action="apply-number"]').hidden = form.elements.validity.value === "once";
        for (const [key, days] of editorPresets) {
          const activeDays = weekdays.flatMap((_,i)=>form.elements["operate"+i].checked?[i]:[]);
          form.querySelector(`[data-soc-action="${key}"]`).setAttribute("aria-pressed",String(String(days)===String(activeDays)));
        }
        updateClocks();
        clearTimeout(timer);
        timer = setTimeout(() => { if (form.isConnected && active()) check(true); }, 650);
      };
      // Capture the live value even when a number is entered before its day toggle.
      form.addEventListener("input", event => {
        const name = event.target.name || "";
        if (/^day[0-6]$/.test(name) && event.target.value) form.elements["operate"+name.at(-1)].checked = true;
        if (/^operate[0-6]$/.test(name) && !event.target.checked) form.elements["day"+name.at(-1)].value = "";
        changed();
      });
      form.querySelectorAll("[data-soc-leg]").forEach(group => {
        wireLegacy(group, changed);
        wireAircraft(group);
      });
      form.elements.customer_ref.addEventListener("change",changed);
      form.elements.validity.addEventListener("change",changed);
      form.elements.utc.onchange=()=>{
        const target=form.elements.utc.checked?"utc":"local";
        form.elements.utc.checked=doc.basis==="utc";
        if (target===doc.basis) return;
        const terms=read(form);
        const first=terms.start || date;
        const sampleDay=Array.from({length:7},(_,i)=>afterDays(first,i)).find(day=>terms.numbers[weekdayOf(day)]) || first;
        confirmAction("Change departure clock basis", `<p>Convert preserves the departure instant on the reference date. Reinterpret keeps the entered clock time. Future departures may differ when local clocks change.</p>
          ${item?.revisions.length ? "<p>Review and publish the resulting revision to change future sectors.</p>" : ""}
          ${select("Change method","method",[["reinterpret","Keep entered clock times"],["convert","Convert the reference-date instants"]],"convert")}
          ${field("Reference service date","reference","date",sampleDay,"required")}`, "Apply clock basis", async fields=>{
            storeInputs();
            if (fields.method==="convert") {
              if (doc.exceptions.length || doc.suspensions.length) throw new Error("Review date exceptions and suspensions separately before converting their clock pattern.");
              const result=await write("/editor-check",{clock:{date:fields.reference,basis:doc.basis,legs:doc.legs,convert:true}});
              result.legs.forEach((leg,index)=>Object.assign(doc.legs[index],leg));
              if (result.shift) {
                doc.start=afterDays(doc.start,result.shift);
                if (doc.end) doc.end=afterDays(doc.end,result.shift);
                const move=weekday=>((Number(weekday)+result.shift)%7+7)%7;
                doc.numbers=Object.fromEntries(Object.entries(doc.numbers).map(([key,value])=>[move(key),value]));
                doc._days=doc._days.map(move);
              }
            }
            doc.basis=target;
            draw();
          });
      };
      for (const row of form.querySelectorAll("[data-soc-exception]")) {
        let version=0;
        const contextual = async () => {
          const pending=++version;
          const suppress=row.querySelector('[name="exceptionAction"]').value==="skip";
          const sector=row.querySelector('[name="exceptionSector"]');
          const departure=row.querySelector('[name="exceptionTime"]');
          const fold=row.querySelector('[name="exceptionFold"]');
          sector.closest("label").hidden=departure.closest("label").hidden=suppress;
          fold.closest("label").hidden=true;
          const groups=[...form.querySelectorAll("[data-soc-leg]")];
          const group=groups[Number(sector.value)-1];
          const ref=row.querySelector('[name="exceptionDate"]').value;
          const time=departure.value || group?.querySelector('[name="departure"]').value;
          if (suppress || doc.basis==="utc" || !ref || !time || !group) return;
          const origin=group.querySelector('[name="origin"]').value;
          const offset=group.querySelector('[name="offset"]').value;
          try {
            const result=await write("/editor-check",{clock:{date:ref,basis:doc.basis,legs:[{origin,offset,departure:time}]}});
            if (!row.isConnected || pending!==version) return;
            const keep=fold.value;
            fold.replaceChildren(new Option("Choose departure occurrence",""),...result.folds[0].map(choice=>
              new Option(`${choice.fold ? "Second · after" : "First · before"} clock change · ${choice.local} · ${choice.utc}`,choice.fold)));
            fold.value=keep;
            fold.closest("label").hidden=!result.folds[0].length;
          } catch { /* Authoritative validation reports clock errors. */ }
        };
        row.addEventListener("change",contextual);
        for (const leg of form.querySelectorAll("[data-soc-leg]")) leg.addEventListener("change",event=>{
          if (["origin","departure","offset"].includes(event.target.name)) contextual();
        });
        contextual();
      }
      const pattern = selectedDays => {
        for (let i=0;i<7;i++) {
          form.elements["operate"+i].checked = selectedDays.includes(i);
          if (!selectedDays.includes(i)) form.elements["day"+i].value = "";
        }
        changed();
      };
      const editorPresets = [["daily",[0,1,2,3,4,5,6]],["weekdays",[0,1,2,3,4]],["weekend",[5,6]],["clear-days",[]]];
      for (const [key,days] of editorPresets) {
        clickAction(form,key,()=>pattern(days));
      }
      const apply = n => {
        if (form.elements.validity.value==="once") { changed(); return; }
        const days = weekdays.flatMap((_,i) => form.elements["operate"+i].checked ? [i] : []);
        if (!n || !days.length) throw new Error("Select operating days and enter a flight number.");
        for (const i of days) form.elements["day"+i].value = n;
        changed();
      };
      clickAction(form,"apply-number",()=>apply(form.elements.commonNumber.value));
      clickAction(form, "suggest", async () => {
        const selected = form.elements.validity.value==="once" ? [weekdayOf(form.elements.start.value)]
          : weekdays.flatMap((_,i)=>form.elements["operate"+i].checked ? [i] : []);
        if (!selected.length) throw new Error("Select at least one operating day.");
        const terms = read(form);
        const version = adviceVersion;
        const result = await write("/editor-number", {terms, service:item?.id || "", weekday:selected[0],
                                                     weekdays:selected, parity:form.elements.parity.value, block_id:form.elements.block_id.value});
        if (version !== adviceVersion || !form.isConnected || !active()) return;
        const out = form.querySelector("[data-soc-suggestion]");
        out.innerHTML = result.errors ? groupIssues(result.errors,"error") :
          `<p>Suggested ${esc(result.namespace)}${result.number}${result.return_number ? ` · return candidate ${esc(result.namespace)}${result.return_number}` : ""}</p>${btn("accept-number","Use number")}`;
        clickAction(out,"accept-number",()=>{ form.elements.commonNumber.value=result.number; apply(result.number); });
      });
      async function persist(terms) {
        if (item?.draft && savedForm === JSON.stringify(terms)) return item;
        confirmModelChange(item, terms);
        const result = !item ? await write("/drafts",{terms}) :
          await write("/edits",{terms,selection:commandRows([item])});
        const saved = await api(root + "/service/" + (result.id || item.id));
        if (!form.isConnected || !active()) return;
        item = saved;
        savedForm = JSON.stringify(terms);
        if (selected.has(item.id)) selected.delete(item.id);
        dlg.querySelector("h2").textContent = terms.name;
        state.textContent = JSON.stringify(read(form)) === savedForm ? "Draft saved" : "Unsaved changes";
        await view("schedules");
        return item;
      }
      async function save() {
        if (saving) await saving;
        const terms = read(form);
        if (!saving) saving = persist(terms).finally(() => { saving = null; });
        return saving;
      }
      submit(form, async () => {
        try { await save(); }
        catch (error) { if (form.isConnected) form.querySelector("[data-soc-form-error]").textContent = error.message; }
      });
      clickAction(form,"validate-editor",()=>check(false));
      clickAction(form,"preview-editor",async()=>{
        const saved = await save();
        if (saved && inline.isConnected && active()) publication(commandRows([saved]),"publish",saved.draft.start,inline,true);
      });
      if (item?.draft && savedForm === null) savedForm = JSON.stringify(read(form));
      for (const [key,days] of editorPresets) form.querySelector(`[data-soc-action="${key}"]`).setAttribute(
        "aria-pressed", String(String(days)===String(doc._days || Object.keys(doc.numbers).map(Number))));
      form.querySelector('[data-soc-action="apply-number"]').hidden=validity(doc)==="once";
      updateClocks();
    }
    draw();
  }

  function groupIssues(rows, style) {
    const groups = new Map();
    for (const entry of rows || []) {
      const row = typeof entry === "string" ? {message:entry} : entry;
      const datePrefix = /^(\d{4}-\d{2}-\d{2}): /.exec(row.message);
      const day = row.date || datePrefix?.[1];
      const message = row.message.slice(datePrefix?.[0].length || 0).replace(/ on \d{4}-\d{2}-\d{2}(?=[.])/g,"");
      const key = [message,row.field,row.sector,row.service,row.other_service,row.row].join("|");
      if (!groups.has(key)) groups.set(key,{...row,message,days:new Set()});
      if (day) groups.get(key).days.add(day);
    }
    return [...groups.values()].map(row => `<div class="soc-issue ${style}">
      ${esc([row.row && "Row " + row.row,row.field,row.sector && "Sector " + row.sector,row.message].filter(Boolean).join(" · "))}
      ${row.other_service && /^[0-9a-f]{32}$/.test(row.other_service) ? `<button class="btn ghost" type="button" data-soc-related="${row.other_service}">Inspect conflict</button>` : ""}
      ${row.days.size ? `<details><summary>${row.days.size} reported ${row.days.size === 1 ? "date" : "dates"}</summary>
      <span>${esc([...row.days].sort().join(", "))}</span></details>` : ""}</div>`).join("");
  }

  function wireRelated(container) {
    container.querySelectorAll("[data-soc-related]").forEach(button => click(button,async()=>{
      const item = await api(root + "/service/" + button.dataset.socRelated);
      if (button.isConnected && active()) inspect(item);
    }));
  }

  function patternField(initial = [0,1,2,3,4]) {
    return `<fieldset data-recurring-days><legend>Operating days</legend><div class="row soc-toolbar">
      ${btn("days-daily","Daily")}${btn("days-week","Weekdays")}${btn("days-end","Weekends")}${btn("days-clear","Clear")}</div>
      <div class="soc-pattern">${weekdays.map((d,i)=>`<label><input type="checkbox" name="pattern${i}" ${initial.includes(i)?"checked":""}> ${d}</label>`).join("")}</div>
    </fieldset>`;
  }

  function wirePattern(form, changed) {
    const read = () => form.elements.validity?.value==="once" ? [weekdayOf(form.elements.start.value)]
      : weekdays.flatMap((_,i)=>form.elements["pattern"+i].checked?[i]:[]);
    const presets = [["days-daily",[0,1,2,3,4,5,6]],["days-week",[0,1,2,3,4]],["days-end",[5,6]],["days-clear",[]]];
    const reflect=()=> { for (const [key,days] of presets) form.querySelector(`[data-soc-action="${key}"]`)
      .setAttribute("aria-pressed",String(String(days)===String(read()))); };
    for (const [key,days] of presets) {
      clickAction(form,key,()=>{ for (let i=0;i<7;i++) form.elements["pattern"+i].checked=days.includes(i); reflect(); changed(); });
    }
    form.addEventListener("input",reflect);
    reflect();
    return read;
  }

  function pairEditor() {
    const pane = dialog("New outbound and return");
    const body = pane.querySelector(".soc-dialog-body");
    const side = label => `<fieldset data-pair-side="${label}"><legend>${label === "out" ? "Outbound" : "Return"}</legend>
      <div class="soc-fields">
      ${airportControl("Origin ICAO","origin","",label==="back")}
      ${airportControl("Destination ICAO","destination","",label==="back")}
      ${select("Legacy route","route",[["","Standalone"]])}
      ${field("Flight number","number","number","","min=1 max=999999")}
      ${departureControls({departure:""},label==="out","local")}
      ${blockControls({autoBlock:true})}
      </div><p class="soc-name-summary"><span>${label === "out" ? "Outbound name" : "Return name"}</span> <strong data-pair-name></strong></p>
      ${aircraftChoices({types:[],divisions:[]})}<p class="soc-inline-info" data-soc-route-note></p></fieldset>`;
    body.innerHTML = `<form>
      <div class="soc-fields">
        ${field("Operating namespace","namespace","text","PAC","required maxlength=8")}
        ${validityFields({start:afterDays(date,1)})}
      </div>
      ${commercialFields()}${patternField([0,1,2,3,4,5,6])}${side("out")}${side("back")}
      <details class="soc-advanced"><summary>Advanced settings</summary>
      ${field("Service pair name","name","text","","maxlength=70 placeholder=Optional")}
      ${staffHelp("Service pair name", "Leave blank for directional airport names. A custom pair name is stored with an Outbound or Return suffix.")}</details>
      <div class="soc-fields">
        ${field("Minimum destination turnaround (minutes)","turn","number","120","min=0 max=1440")}
        ${field("Return service-day offset","offset","number","0","min=-2 max=7")}
        ${select("Generator parity","parity",[["any","Any"],["odd","Odd"],["even","Even"]])}
        ${blockSelector()}
        ${btn("pair-number","Suggest numbers")}${btn("pair-time","Suggest return time")}
      </div>
      ${can("edit") ? '<label><input type="checkbox" name="rotation"> Prepare a planned aircraft rotation</label>' : ""}
      <div class="soc-editor-actions"><button class="btn primary" type="submit">Create draft pair</button>${btn("pair-preview","Review pair")}</div>
      <div data-soc-pair-advice aria-live="polite"></div><div data-soc-pair-preview aria-live="polite"></div></form>`;
    const form = body.querySelector("form");
    const output = body.querySelector("[data-soc-pair-preview]");
    const hint = body.querySelector("[data-soc-pair-advice]");
    const out = form.querySelector('[data-pair-side="out"]');
    const back = form.querySelector('[data-pair-side="back"]');
    const get = (box,key) => box.querySelector(`[name="${key}"]`);
    const requestId = browserUUID();
    let basis = "local";
    let version = 0;
    const pairName = box => {
      const prefix = form.elements.name.value.trim();
      return prefix ? {name_mode:"custom", name:`${prefix} · ${box === out ? "Outbound" : "Return"}`} :
        {name_mode:"auto", name:socRouteName([{origin:get(box,"origin").value, destination:get(box,"destination").value}])};
    };
    const changed = () => {
      version++; output.replaceChildren(); hint.replaceChildren(); refreshBlocks(form);
      for (const box of [out,back]) {
        box.querySelector("[data-clock-label]").textContent =
          "Departure time · " + (basis==="utc" ? "UTC" : box.dataset.zone || "airport local");
        box.querySelector("[data-pair-name]").textContent = pairName(box).name || "Choose both airports";
      }
    };
    wireValidity(form); wireCustomer(form); refreshBlocks(form);
    form.elements.customer_ref.addEventListener("change",changed);
    const operating = wirePattern(form,changed);
    function pairEligibility(box) {
      const own = sectorEligibility(box);
      return box===back && !own.types.length && !own.divisions.length ? sectorEligibility(out) : own;
    }
    wireLegacy(out,changed);
    const estimateReturn = wireLegacy(back,changed,()=>pairEligibility(back));
    out.addEventListener("change",event=>{
      const own=sectorEligibility(back);
      if (["types","divisions"].includes(event.target.name) && !own.types.length && !own.divisions.length) estimateReturn();
    });
    wireAircraft(out); wireAircraft(back);
    for (const [key, reverse] of [["origin","destination"],["destination","origin"]]) {
      get(out,key).addEventListener("change",()=>{
        get(back,reverse).value = get(out,key).value;
        get(back,reverse).dispatchEvent(new Event("change"));
      });
    }
    form.addEventListener("input",changed);
    const build = (box,isReturn,placeholder=false) => {
      const params = rowData(form);
      const shift = isReturn ? Number(params.offset) : 0;
      const start=afterDays(params.start,shift);
      return {...pairName(box),
        namespace:params.namespace,...commercialTerms(params), validity:params.validity,
        basis,start,end:params.validity==="seasonal" ? afterDays(params.end,shift) : params.validity==="once" ? start : "",
        numbers:Object.fromEntries(operating().map(day=>[((day+shift)%7+7)%7,get(box,"number").value || (placeholder ? 1 : "")])),
        legs:[{origin:get(box,"origin").value,destination:get(box,"destination").value,route:get(box,"route").value,
          departure:get(box,"departure").value,offset:0,block:blockMinutes(get(box,"block").value),turn:0,
          ...pairEligibility(box)}]};
    };
    form.elements.utc.onchange=()=>{
      const target=form.elements.utc.checked?"utc":"local";
      form.elements.utc.checked=basis==="utc";
      if (![out,back].some(box=>get(box,"departure").value)) { basis=target; form.elements.utc.checked=target==="utc"; changed(); return; }
      confirmAction("Change departure clock basis", `<p>Convert preserves each departure instant on the reference date. Reinterpret keeps the entered clock times.</p>
        ${select("Change method","method",[["reinterpret","Keep entered clock times"],["convert","Convert the reference-date instants"]],"convert")}
        ${field("Reference service date","reference","date",form.elements.start.value,"required")}`, "Apply clock basis", async fields=>{
          if (fields.method==="convert") {
            const result=await write("/editor-check",{clock:{date:fields.reference,basis,convert:true,legs:[out,back].map((box,index)=>({
              origin:get(box,"origin").value,departure:get(box,"departure").value,offset:index?form.elements.offset.value:0}))}});
            result.legs.forEach((leg,index)=> { get(index?back:out,"departure").value=leg.departure; });
            form.elements.offset.value=result.legs[1].offset;
            if (result.shift) {
              const days=operating();
              form.elements.start.value=afterDays(form.elements.start.value,result.shift);
              if (form.elements.end.value) form.elements.end.value=afterDays(form.elements.end.value,result.shift);
              for (let i=0;i<7;i++) form.elements["pattern"+i].checked=days.includes((i-result.shift+7)%7);
            }
          }
          basis=target; form.elements.utc.checked=target==="utc"; changed();
        });
    };
    changed();
    const payload = action => ({action,request_id:requestId,outbound:build(out,false,action==="suggest"),
      inbound:action==="suggest" ? null : build(back,true),
      turn:form.elements.turn.value,offset:form.elements.offset.value,rotation:!!form.elements.rotation?.checked});
    clickAction(form,"pair-number",async()=>{
      const days = operating(); if (!days.length) throw new Error("Select operating days first.");
      const pending = version;
      const result = await write("/editor-number",{terms:build(out,false,true),weekday:days[0],weekdays:days,
        parity:form.elements.parity.value,block_id:form.elements.block_id.value});
      if (pending !== version || !form.isConnected || !active()) return;
      hint.innerHTML = result.errors ? groupIssues(result.errors,"error") : `<p>Outbound ${esc(result.namespace)}${result.number}${result.return_number ? ` · return candidate ${esc(result.namespace)}${result.return_number}`:""}</p>${btn("use-pair-number","Use suggested numbers")}`;
      clickAction(hint,"use-pair-number",()=>{
        get(out,"number").value=result.number;
        if(result.return_number) get(back,"number").value=result.return_number;
        changed();
      });
    });
    clickAction(form,"pair-time",async()=>{
      const pending = version;
      const result = await write("/pair",payload("suggest"));
      if (pending !== version || !form.isConnected || !active()) return;
      hint.innerHTML = `<p>Earliest sample return: ${esc(result.departure_local || utc(result.departure_utc))} · service-day offset ${result.offset}.</p>
        <p>Outbound arrives ${esc(result.outbound.arr_local || utc(result.outbound.arr))}.</p>${btn("use-pair-time","Use return suggestion")}`;
      clickAction(hint,"use-pair-time",()=>{
        get(back,"departure").value=result.departure;
        form.elements.offset.value=result.offset;
        changed();
      });
    });
    function showPair(result) {
      output.innerHTML = groupIssues(result.errors,"error")+groupIssues(result.warnings,"notice")+
        (result.examples.length ? table(["Service date","Outbound","Return","Destination turn"],result.examples.map(r=>[
          esc(r.outbound.service_day),...[r.outbound,r.inbound].map(leg=>esc(utc(leg.dep)+" → "+utc(leg.arr))
            + `<small>${esc((leg.dep_local || "Unresolved")+" → "+(leg.arr_local || "Unresolved"))}</small>`),r.ground+" min"])):"");
    }
    clickAction(form,"pair-preview",async()=>{
      const pending = version;
      const result = await write("/pair",payload("preview"));
      if (pending === version && form.isConnected && active()) showPair(result);
    });
    submit(form,async()=>{
      try {
        const result = await write("/pair",payload("create"));
        if (!form.isConnected || !active()) return;
        pane.close(); await view("schedules");
        toast(result.rotation ? "Two drafts saved. The planned rotation awaits publication." : "Two drafts saved.");
      } catch (error) { if (error.data?.examples && form.isConnected) showPair(error.data); else throw error; }
    });
  }

  function convertEditor() {
    const pane = dialog("Draft from existing routes");
    const body = pane.querySelector(".soc-dialog-body");
    body.innerHTML = `<form class="soc-fields" data-route-search>${field("Find existing routes","q","search","","placeholder=ICAO")}
      <label><input type="checkbox" name="unlinked"> Unlinked only</label>
      <button class="btn ghost" type="submit">Find routes</button></form>
      <div data-route-results></div>
      <form data-route-convert><div class="soc-fields">
        ${validityFields({start:afterDays(date,1)})}
        ${field("Operating namespace","namespace","text","PAC","required maxlength=8")}
        ${select("Departure clock basis","basis",[["local","Airport-local"],["utc","UTC"]],"local")}
        ${field("Common departure time (optional)","departure","time","")}
        ${select("Number strategy","numbers",[["legacy","Reuse each route number"],["range","Suggest from allowed blocks"],["blank","Leave numbers unresolved"]])}
        ${field("First candidate","first","number","1","min=1 max=999999")}
      </div>${commercialFields()}${patternField([0,1,2,3,4,5,6])}<button type="submit" class="btn primary">Preview drafts</button></form>
      <div data-route-preview aria-live="polite"></div>`;
    const routes = new Set();
    const finder = body.querySelector("[data-route-search]");
    const results = body.querySelector("[data-route-results]");
    const form = body.querySelector("[data-route-convert]");
    const preview = body.querySelector("[data-route-preview]");
    let version = 0;
    const changed = () => { version++; preview.replaceChildren(); };
    wireValidity(form); wireCustomer(form);
    const days = wirePattern(form,changed);
    form.oninput = changed;
    let run=0;
    async function lookup(query,page=1) {
      const version=++run;
      const data=await api(queries("/catalogue",{kind:"routes",q:query,page,unlinked:finder.elements.unlinked.checked?"1":""}));
      if (version!==run || !pane.isConnected || !active()) return;
      results.innerHTML = `<p role="status" data-route-count>${routes.size} of 25 selected</p>`
        + table(["Route","Sector","Estimated block","Types","SOC"],data.routes.map(r=>[
          `<label><input type="checkbox" value="${esc(r.id)}" ${routes.has(r.id)?"checked":""}> ${esc(r.id)}</label>`,
          esc(route(r)),r.minutes ? hm(r.minutes) : "Required",esc(r.types.join(", ")),r.linked?"Linked":"Available"]))
        + (page>1?btn("route-prev","Previous page"):"") + (data.more?btn("route-next","Next page"):"");
      results.querySelectorAll('input[type="checkbox"]').forEach(input=>{
        input.onchange=()=>{
          if(input.checked && routes.size<25) routes.add(input.value);
          else if(!input.checked) routes.delete(input.value);
          else { input.checked=false; toast("Select no more than 25 routes per group."); }
          results.querySelector("[data-route-count]").textContent=`${routes.size} of 25 selected`;
          changed();
        };
      });
      clickAction(results,"route-prev",()=>lookup(query,page-1));
      clickAction(results,"route-next",()=>lookup(query,page+1));
    }
    submit(finder,fields=>lookup(fields.q));
    lookup("").catch(error=>{ if(pane.isConnected&&active()) results.textContent=error.message; });
    async function previewDrafts(request) {
      const pending = version;
      const report=await write("/convert",{...request,action:"preview"});
      if(pending!==version||!form.isConnected||!active()) return;
      preview.innerHTML=table(["Route","Departure","Flight number","Review"],report.rows.map(item=>[
        esc(item.route.id+" · "+route(item.route)),
        `<input type="time" aria-label="${esc(item.route.id)} departure" data-route-departure="${esc(item.route.id)}" value="${esc(item.departure)}">`,
        `<input type="number" min="1" max="999999" aria-label="${esc(item.route.id)} number" data-route-number="${esc(item.route.id)}" value="${esc(Object.values(item.numbers)[0] || "")}">`,
        esc(item.issues.join(" · ")||"Ready for draft review")]))
        +btn("review-converted","Recheck changes")+btn("create-converted","Create this draft group","primary");
      const create=preview.querySelector('[data-soc-action="create-converted"]');
      preview.oninput=()=>{ create.disabled=true; };
      clickAction(preview,"review-converted",()=>previewDrafts({...request,overrides:Object.fromEntries(report.rows.map(item=>{
        const id=item.route.id;
        return [id,{departure:preview.querySelector(`[data-route-departure="${CSS.escape(id)}"]`).value,
                    number:preview.querySelector(`[data-route-number="${CSS.escape(id)}"]`).value}];
      }))}));
      clickAction(preview,"create-converted",async()=>{
        const done=await write("/convert",{...request,action:"apply",token:report.token});
        if(!form.isConnected||!active()) return;
        toast(`${done.count} drafts created. No schedules were published.`); pane.close(); await view("schedules");
      });
    }
    submit(form,fields=>previewDrafts({
      routes:[...routes],days:days(),departure:fields.departure,numbers:fields.numbers,first:fields.first,
      terms:{start:fields.start,end:fields.end,basis:fields.basis,namespace:fields.namespace,validity:fields.validity,
             ...commercialTerms(fields)}
    }));
  }

  function datePages(target, rows, dateKey, render) {
    const groups = new Map();
    for (const row of rows) {
      const day = dateKey(row);
      if (!groups.has(day)) groups.set(day,[]);
      groups.get(day).push(row);
    }
    const dates = [...groups.keys()].sort();
    const size = 7;
    let page = 0;
    target.innerHTML = `<div class="row soc-toolbar">
      ${btn("results-prev","Previous dates")}${btn("results-next","Next dates")}<span aria-live="polite"></span>
      </div><div data-date-results></div>`;
    const previous=target.querySelector('[data-soc-action="results-prev"]');
    const next=target.querySelector('[data-soc-action="results-next"]');
    const label=target.querySelector("[aria-live]");
    const result=target.querySelector("[data-date-results]");
    function draw() {
      const slice=dates.slice(page*size,(page+1)*size);
      previous.disabled=page===0;
      next.disabled=(page+1)*size>=dates.length;
      previous.hidden=next.hidden=dates.length<=size;
      label.textContent=`${aviation.date(slice[0])}${slice.length>1?" – "+aviation.date(slice.at(-1)):""} · ${page*size+1}–${page*size+slice.length} of ${dates.length} dates`;
      render(result,slice.flatMap(day=>groups.get(day)),slice);
    }
    previous.onclick=()=>{page--;draw(); if (previous.disabled) next.focus({preventScroll:true});};
    next.onclick=()=>{page++;draw(); if (next.disabled) previous.focus({preventScroll:true});};
    draw();
  }

  function previewResult(target, result) {
    const changes = result.counts;
    const changeCount=changes.add+changes.revise+changes.withdraw+changes.reinstate;
    target.innerHTML = `<p role="status">${result.total} projected sectors · ${changes.add} additions · ${changes.revise} revisions ·
      ${changes.withdraw} withdrawals · ${changes.reinstate} reinstatements · ${changes.protected} protected changes.</p>
      ${Object.keys(result.renumbered || {}).length ? `<p>${Object.keys(result.renumbered).length} services will change flight number.
        Booked and committed operations keep their original numbers.</p>` : ""}
      ${result.basic_services?.length > 25 ? `<p>${result.basic_services.length} Basic services reviewed. Showing the first 25 below.</p>` : ""}
      ${result.basic_services?.length ? table(["Basic service","Availability","Status"],result.basic_services.slice(0,25).map(row=>[
        esc(row.name),esc(dateLabel(row)),esc(row.state)])) : ""}
      ${result.retained?.length ? `<h3>Protected departures retained</h3>${sectorTable(result.retained)}` : ""}
      ${result.errors.length ? "<h3>Blocking issues</h3>" : ""}${groupIssues(result.errors, "error")}
      ${result.warnings.length ? "<h3>Advisories</h3>" : ""}${groupIssues(result.warnings, "notice")}
      ${result.sample.length ? `<h3>Changes within timetable coverage</h3>${result.sample.length<changeCount
        ? `<p class="muted">Preview shows ${result.sample.length} of ${changeCount} changes.</p>` : ""}<div data-date-changes></div>` : ""}
      ${result.projected.length ? `<h3>Projected dated sectors</h3>${result.projected.length<result.total
        ? `<p class="muted">Preview shows ${result.projected.length} of ${result.total} sectors.</p>` : ""}<div data-date-projection></div>` : ""}`;
    if (result.sample.length) datePages(target.querySelector("[data-date-changes]"),result.sample,row=>row.after.service_day,(node,rows)=>{
      node.innerHTML=table(["Change", "Flight and sector", "Previous departure", "Proposed UTC", "Airport-local times"],rows.map(row=>[
        esc(row.action), esc(number(row.after) + " · " + route(row.after)) + `<small>${esc(row.after.service.slice(0,8))}</small>`,
        row.before ? esc(utc(row.before.dep)) : "—",
        row.after.state === "withdrawn" ? "Withdrawn" : esc(utc(row.after.dep)+" → "+utc(row.after.arr)),
        esc(aviation.local(row.after.dep_local,aviation.day(row.after.dep))+" → "+aviation.local(row.after.arr_local,aviation.day(row.after.arr)))
      ]));
    });
    if (result.projected.length) datePages(target.querySelector("[data-date-projection]"),result.projected,row=>row.service_day,
      (node,rows)=>{node.innerHTML=sectorTable(rows.map(row=>({...row,state:"projected"})),true);});
  }

  function publication(selection, action, start = date, inline = null, auto = false, migration = false, validateOnly = false) {
    const dlg = inline?.closest(".soc-workpanel") || dialog(validateOnly ? "Validate selected drafts" :
      {publish: "Publication preview", retire: "Withdrawal preview", restore: "Reinstatement preview"}[action]);
    const body = inline || dlg.querySelector(".soc-dialog-body");
    body.innerHTML = `<h3>Publication review</h3><form class="soc-fields">
      ${field("Effective service date", "effective", "date", !start || start < date ? date : start, "required")}
      ${field("Reason", "reason", "text", "", action === "publish" ? 'maxlength="300"' : 'required maxlength="300"')}
      <button class="btn ghost" type="submit">${validateOnly ? "Validate drafts" : "Preview changes"}</button></form>
      <div data-soc-preview aria-live="polite"></div>`;
    const form = body.querySelector("form");
    const preview = body.querySelector("[data-soc-preview]");
    form.oninput = () => preview.replaceChildren();
    submit(form, async fields => {
      const cmd = {selection, action, ...fields, ...(migration ? {migration:true} : {}),
        ...(selection.length > 1 ? {bulk_review:true} : {})};
      const result = await write(validateOnly ? "/validate" : action === "retire" ? "/withdrawal-preview" : "/publication-preview", cmd);
      if (!dlg.isConnected || !active() || JSON.stringify(fields) !== JSON.stringify(rowData(form))) return;
      previewResult(preview,result);
      if (result.conversions?.length) preview.insertAdjacentHTML("afterbegin", "<p>Scheduling model conversion · review protected and withdrawn operations.</p>");
      if (result.token) preview.insertAdjacentHTML("beforeend",btn("commit",
        action === "retire" ? "Withdraw future service" : action === "restore" ? "Reinstate service" :
        migration ? `Publish ${selection.length} schedules` : result.total ? "Publish timetable" : "Publish service", "primary"));
      if (action === "publish" && result.earliest && result.earliest !== fields.effective) {
        preview.insertAdjacentHTML("afterbegin", `<p>First eligible future service date: ${esc(result.earliest)} ${btn("use-effective","Use date")}</p>`);
        clickAction(preview,"use-effective",()=>{form.elements.effective.value=result.earliest;form.requestSubmit();});
      }
      wireRelated(preview);
      clickAction(preview, "commit", async () => {
        await write(action === "retire" ? "/withdraw" : "/publish", {...cmd, token: result.token});
        if (dlg.isConnected && active()) {
          dlg.close(); selected.clear();
          await view("schedules");

        }
      });
    });
    if (auto) form.requestSubmit();
  }

  async function showRotations(current) {
    const data = await api(root + "/rotations");
    if (!current()) return;
    panel.innerHTML = `${can("edit") ? `<div class="staff-actions">${btn("new-rotation", "New rotation", "primary")}
      ${btn("convert-legacy-rotation", "Prepare from legacy programme")}</div>` : ""}
      <p class="muted">Published rotations appear on the Schedule Network. Aircraft are allocated when a sector is booked.</p>
      ${data.rotations.length ? table(["Rotation", "Effective dates", "Type", "Assigned airframe", "Status", "Execution", ""], data.rotations.map((row, i) => [
          esc(row.terms.name) + (row.terms.legacy_source ? `<small>Legacy ${esc(row.terms.legacy_source.id)} · revision ${row.terms.legacy_source.revision}</small>` : ""),
          esc(dateLabel(row.terms)), esc(row.terms.aircraft || row.terms.aircraft_types?.join(", ")),
          esc(row.terms.tail || ""), esc(({published: "Published", inactive: "Inactive", archived: "Archived",
            draft: "Draft", planning: row.pending ? "Awaiting service publication" : row.needs_review ? "Needs review" : "Planned"})[row.status] +
            (row.has_draft ? " · Draft edits" : "")),
          row.execution ? `${Number(row.execution.allocations).toLocaleString()} allocated ·
            ${Number(row.execution.flown_sector_lbs).toLocaleString()} lb flown by sector` : "—",
          can("edit") ? `<button class="btn ghost" type="button" data-soc-rotation="${i}">Inspect plan</button>` :
            esc(row.terms.legs.length + " sectors")
        ])) : "<p>No planned rotations.</p>"}`;
    clickAction(panel, "new-rotation", () => rotationEditor(null));
    clickAction(panel, "convert-legacy-rotation", () => legacyConversion());
    panel.querySelectorAll("[data-soc-rotation]").forEach(button => click(
      button, () => rotationEditor(data.rotations[Number(button.dataset.socRotation)])));
  }

  async function legacyConversion(programme = "") {
    const {programmes} = await write("/rotation", {action:"legacy_sources"});
    if (!active()) return;
    const window = dialog("Prepare SOC rotation draft");
    const body = window.querySelector(".soc-dialog-body");
    body.innerHTML = `<form class="soc-fields">
      ${select("Published legacy rotation", "programme", [["", "Choose a programme"], ...programmes.map(row =>
        [row.id, `${row.name} · ${row.id}${row.reviewed ? "" : " · Review needed"}`])], programme)}
      ${field("SOC operating date", "start", "date", date, "required")}
      <button class="btn ghost" type="submit">Preview service mappings</button>
      </form><div data-legacy-mappings aria-live="polite"></div>`;
    const form = body.querySelector("form");
    const output = body.querySelector("[data-legacy-mappings]");
    let sequence = 0;
    form.onchange = () => { sequence++; output.replaceChildren(); };
    async function preview(fields, mappings = {}) {
      const requested = ++sequence;
      if (!fields.programme) { output.textContent = "Choose a published legacy rotation."; return; }
      output.textContent = "Matching published services…";
      try {
        const result = await write("/rotation", {action:"legacy_preview", ...fields, mappings});
        if (requested !== sequence || !window.isConnected) return;
        if (result.existing) {
          output.innerHTML = `<p>This programme already has an SOC rotation.</p>${btn("open-existing", "Open SOC rotation")}`;
          clickAction(output, "open-existing", async () => {
            const rows = await api(root + "/rotations");
            window.close();
            const item = rows.rotations.find(row => row.id === result.existing.id);
            if (item) await rotationEditor(item);
          });
          return;
        }
        output.innerHTML = `<h3>${esc(result.name)}</h3><p>Aircraft · ${esc(result.aircraft.join(", "))}</p>
          ${table(["Sector", "Arrival stop", "Ground before sector", "Published SOC service"],result.mappings.map((row,i) => [
            esc(row.origin + " → " + row.destination), esc(row.stop), esc(row.turn + " min"),
            row.choices.length ? `<select aria-label="SOC service for sector ${i+1}" data-legacy-mapping="${i}">
              <option value="">${row.choices.length > 1 ? "Choose among matching services" : "Choose a matching service"}</option>
              ${row.choices.map(c => `<option value="${esc(c.id)}" ${row.selected === c.id ? "selected" : ""}>
              ${esc(c.number + " · " + c.name + " · " + c.model + (c.offset ? " · Day " + c.offset : "") +
                (c.dep == null ? "" : " · " + utc(c.dep)))}</option>`).join("")}</select>
                ${row.resolved_offset ? `<small>Basic service day offset ${row.resolved_offset}</small>` : ""}` :
              `<span class="notice">Missing published service</span> ${can("create") ?
                `<button type="button" class="btn ghost small" data-sector-draft="${i}">Prepare schedule draft</button>` : ""}`
          ]), "Legacy to SOC rotation mappings")}
          ${groupIssues(result.warnings || [], "notice")}
          ${result.review ? btn("legacy-save", "Create SOC rotation draft", "primary") : ""}`;
        const choices = () => Object.fromEntries([...output.querySelectorAll("[data-legacy-mapping]")]
          .filter(node => node.value).map(node => [node.dataset.legacyMapping, node.value]));
        output.querySelectorAll("[data-legacy-mapping]").forEach(control => control.onchange = () => preview(fields, choices()));
        output.querySelectorAll("[data-sector-draft]").forEach(button => click(button, () => {
          const row = result.mappings[Number(button.dataset.sectorDraft)];
          const seed = blankService();
          seed.start = result.start;
          seed.legs = [{...blankLeg(), origin:row.origin, destination:row.destination, types:result.aircraft}];
          return editor(null, "advanced", {seed});
        }));
        clickAction(output, "legacy-save", async () => {
          const saved = await write("/rotation", {action:"legacy_convert", ...fields, mappings:choices(), review:result.review});
          if (!window.isConnected) return;
          window.close(); await view("rotations");
          toast(saved.existing ? "This programme already has an SOC rotation." : "SOC rotation draft created.");
        });
      } catch (error) {
        if (requested === sequence) output.textContent = error.message;
      }
    }
    submit(form, preview);
  }

  async function rotationFrom(rows) {
    const selectedRows=commandRows(rows);
    const seed=await write("/rotation",{action:"suggest",selection:selectedRows});
    if (!active() || selectedTab!=="schedules") return;
    if (seed.legs.length===1) seed.legs.push({service:"",leg:1,offset:0,turn:30});
    return rotationEditor(null,seed,rows.some(row=>row.state==="draft"));
  }

  function rotationTimeline(sample) {
    const start=Math.min(...sample.map(r=>r.dep));
    const span=Math.max(...sample.map(r=>r.arr))-start;
    return `<h3>Timeline · ${esc(aviation.date(sample[0].rotation_date))}</h3>
      <p class="muted">Flight blocks and ground gaps on the UTC timeline.</p>
      ${sample.map((row,i)=>`<div class="soc-rotation-line">
        <span>${esc(number(row)+" · "+route(row))}</span>
        <div class="soc-rotation-track" aria-label="${esc(utc(row.dep)+" through "+utc(row.arr))}">
          <span class="soc-rotation-block" style="--left:${100*(row.dep-start)/span}%;--width:${100*(row.arr-row.dep)/span}%"></span>
        </div><small>${esc(utc(row.dep)+" → "+utc(row.arr))}${row.ground!=null?esc(" · "+row.ground+" min ground"+
          (row.ground<0?" · overlaps prior flight":"")+(i && row.dep-sample[i-1].arr>=6*3600?" · long/overnight gap":"")):""}</small></div>`).join("")}`;
  }

  function rotationReport(target,result) {
    const metrics=result.metrics;
    const routeSummary = result.routing?.length ? `<h3>${esc(result.routing.join(" → "))}</h3>
      <p>${esc({basic:"Basic · daily on demand", advanced:"Advanced · timed", mixed:"Mixed · timed with Basic sectors"}[result.scheduling_model])}
      · ${esc(hm(result.sectors[0] ? result.sectors.filter(row => row.rotation_date === result.sectors[0].rotation_date)
        .reduce((sum, row) => sum + row.block, 0) : 0))} flight time per sample
      · ${esc(result.eligible.join(", "))}</p>
      <p>Commercial service ${esc(result.markets.map(pair => pair.join("–")).join(", "))}.
      Estimated maximum ${Number(result.estimated_payload_lbs).toLocaleString()} lb per opportunity.</p>` : "";
    target.innerHTML = routeSummary + table(["Complete operating dates","Sectors","Block","Ground","Elapsed","Block hours / day"], [[
      result.days+" of "+metrics.operating_days,metrics.sectors,hm(metrics.block),hm(metrics.ground),hm(metrics.elapsed),
      metrics.block_hours_per_day ?? "—"]])+
      `<p class="muted">${metrics.calendar_days} calendar days · ${esc(aviation.date(metrics.from_utc))} through ${esc(aviation.date(metrics.through_utc))} UTC.
        ${!result.sectors.length ? "No projected sectors." : result.days<metrics.operating_days ? "Totals use available sectors. Some operating dates are incomplete." : ""}</p>`+
      groupIssues(result.warnings,"notice")+
      (result.warning_count>result.warnings.length ?
        `<p class="soc-issue notice">Showing ${result.warnings.length} of ${result.warning_count} advisories. Narrow the plan dates to review the rest.</p>` : "")+
      (result.sectors.length ? "<div data-rotation-dates></div>" : "");
    if (!result.sectors.length) return;
    datePages(target.querySelector("[data-rotation-dates]"),result.sectors,row=>row.rotation_date,(node,rows,dates)=>{
      node.innerHTML = select("Timeline date","timeline",dates.map(day=>[day,aviation.date(day)]),dates[0])+
        "<div data-rotation-timeline></div>"+table(["Date","Sector","Departure UTC","Arrival UTC","Block","Ground before sector","Arrival stop"],rows.map(row=>[
          esc(aviation.date(row.rotation_date)),esc(number(row)+" · "+route(row)),
          row.dep == null ? "On demand" : esc(utc(row.dep)),row.arr == null ? "On demand" : esc(utc(row.arr)),
          hm(row.block ?? (row.arr-row.dep)/60), row.ground==null?"—":row.ground+" min",
          esc(row.stop === "technical" ? "Technical" : "Commercial")]));
      const day=node.querySelector('[name="timeline"]');
      const timeline=node.querySelector("[data-rotation-timeline]");
      const draw=()=>{const sample=rows.filter(row=>row.rotation_date===day.value);
        timeline.innerHTML=sample[0]?.dep == null ? "" : rotationTimeline(sample);};
      day.onchange=draw;
      draw();
    });
  }

  async function rotationEditor(item, seeded = null, pending = false) {
    const terms = structuredClone(seeded || item?.terms || {name: "", start: date, end: afterDays(date, 13),
      weekdays: [0], aircraft: "", tail: "", legs: [{service: "", leg: 1, offset: 0, turn: 0},
        {service: "", leg: 2, offset: 0, turn: 45}]});
    const advisory = item?.status === "planning";
    const dlg = dialog("Rotation plan");
    const body = dlg.querySelector(".soc-dialog-body");
    const recent = await api(queries("", {state: "published",released:"1"}));
    if (!dlg.isConnected || !active()) return;
    const options = new Map(recent.services.map(row => [row.id, row.terms]));
    for (const leg of terms.legs) {
      if (leg.service && !options.has(leg.service)) {
        try {
          const row = await api(root + "/service/" + leg.service);
          options.set(leg.service,row.revisions[0]?.terms || row.draft);
        } catch (error) {
          if(error.status!==404) throw error;
          options.set(leg.service,{name:"Discarded draft",legs:[{origin:"?",destination:"?"}],numbers:{}});
        }
      }
    }
    if (!dlg.isConnected || !active()) return;
    const read = form => {
      const fields = rowData(form);
      return {name: fields.name, start: fields.start, end: fields.end, aircraft: fields.aircraft, tail: fields.tail,
        weekdays: weekdays.flatMap((_, i) => fields["rotDay" + i] ? [i] : []),
        legs: [...form.querySelectorAll("[data-soc-rotleg]")].map(node => ({
          service: node.querySelector('[name="service"]').value.split(":")[0],
          leg: node.querySelector('[name="service"]').value.split(":")[1],
          offset: node.querySelector('[name="offset"]').value, turn: node.querySelector('[name="turn"]').value,
          stop: node.querySelector('[name="stop"]').value
        }))};
    };
    const draw = () => {
      body.innerHTML = `<form>
        <div class="soc-fields">
          ${field("Rotation name", "name", "text", terms.name, 'required maxlength="90"')}
          ${field("First operating date", "start", "date", terms.start, "required")}
          ${field("Last operating date", "end", "date", terms.end, "required")}
          ${select("Aircraft type", "aircraft", [["", "Any compatible type"], ...Object.keys(workspace.aircraft || {}).map(k => [k, k])], terms.aircraft)}
          ${field("Airframe assignment (optional)", "tail", "text", terms.tail)}
        </div>
        <fieldset><legend>Operating days</legend><div class="soc-fields">
          ${weekdays.map((d, i) => `<label><span><input type="checkbox" name="rotDay${i}" ${terms.weekdays.includes(i) ? "checked" : ""}> ${d}</span></label>`).join("")}
        </div></fieldset>
        ${pending || item?.pending ? '<p class="muted">Draft services are included. The plan awaits their publication.</p>' : ""}
        <div class="row soc-toolbar">${field("Find services", "find", "search")}${btn("find", "Search")}</div>
        ${terms.legs.map((leg, i) => `<fieldset data-soc-rotleg><legend>Rotation sector ${i + 1} ${i === 0 ? staffHelp("Rotation sequencing", "Build the rotation in flying order. Each sector must depart from the previous sector’s arrival airport with enough ground time between them.") : ""}</legend><div class="soc-fields">
          ${select("Schedule sector", "service", [["", "Select a service sector"], ...[...options.entries()].flatMap(([id,doc])=>
            doc.legs.map((sector,j)=>[`${id}:${j+1}`,`${doc.name} · ${route(sector)} · ${doc.scheduling_model === "basic" ? "Basic on demand" : sector.departure || "TBD"} · ${flightDays(doc)}`]))], leg.service ? `${leg.service}:${leg.leg}` : "")}
          ${field("Service-day offset", "offset", "number", leg.offset, 'min="-2" max="7"')}
          ${select("Arrival stop", "stop", i === terms.legs.length - 1 ? [["commercial", "Commercial"]] :
            [["commercial", "Commercial"], ["technical", "Technical · cargo stays aboard"]], leg.stop || "commercial")}
          ${i ? field("Minimum ground minutes", "turn", "number", leg.turn, 'min="0" max="1440"') : '<input type="hidden" name="turn" value="0">'}
        </div>${i ? btn("rot-up", "Move up") : ""}${terms.legs.length > 2 ? btn("rot-remove", "Remove sector") : ""}</fieldset>`).join("")}
        <div class="row soc-toolbar">
          ${btn("rot-add", "Add sector")}
          ${btn("rot-days", "Use compatible days")}
          ${btn("rot-preview", "Validate rotation")}
          ${item?.status !== "archived" ? `<button class="btn" type="submit">${advisory ? "Save rotation" : "Save draft"}</button>` : ""}
          ${can("publish") && item?.status !== "archived" ? btn("rot-publish", "Publish", "primary") : ""}
          ${item ? btn("rot-duplicate", "Duplicate") : ""}
          ${can("retire") && item?.status === "published" ? btn("rot-deactivate", "Deactivate") : ""}
          ${can("retire") && item && item.status !== "archived" ? btn("rot-archive", "Archive") : ""}
        </div><div data-soc-rotation-result aria-live="polite"></div>
      </form>`;
      const form = body.querySelector("form");
      const payload = action => {
        const terms = read(form);
        const operational = !advisory || terms.legs.some(leg => leg.stop === "technical");
        return {action, operational, id:item?.id, version:item?.version, terms};
      };
      const mutate = change => () => { Object.assign(terms, read(form)); change(terms.legs); draw(); };
      clickAction(form, "find", async () => {
        const found = await api(queries("", {q: form.elements.find.value}));
        if (!form.isConnected || !active()) return;
        Object.assign(terms, read(form));
        for (const row of found.services) if (row.state!=="retired") options.set(row.id, row.terms);
        draw();
        toast(`${found.services.length} matching services added to the lists.`);
      });
      clickAction(form,"rot-days",()=>{
        Object.assign(terms,read(form));
        terms.weekdays=weekdays.flatMap((_,i)=>terms.legs.every(leg=> {
          const day=((i+Number(leg.offset))%7+7)%7;
          const service = options.get(leg.service);
          return service?.scheduling_model === "basic" || service?.numbers[day];
        })?[i]:[]);
        draw();
      });
      clickAction(form, "rot-add", mutate(legs => { if (legs.length < 8) legs.push({service: "", leg: 1, offset: 0, turn: 30}); }));
      form.querySelectorAll("[data-soc-rotleg]").forEach((node, i) => {
        clickAction(node, "rot-up", mutate(legs => { [legs[i - 1], legs[i]] = [legs[i], legs[i - 1]]; }));
        clickAction(node, "rot-remove", () => confirmAction("Remove rotation sector",`<p>Remove sector ${i+1} from this plan?</p>`,
          "Remove sector",mutate(legs => legs.splice(i,1))));
      });
      clickAction(form, "rot-preview", async () => {
        const result = await write("/rotation", payload("preview"));
        if (!form.isConnected || !active()) return;
        rotationReport(form.querySelector("[data-soc-rotation-result]"),result);
      });
      const save = async action => {
        await write("/rotation", payload(action));
        if (dlg.isConnected && active()) { dlg.close(); await view("rotations"); }
      };
      submit(form, () => save("save"));
      clickAction(form, "rot-publish", () => confirmAction("Publish rotation",
        "<p>Make this rotation available to pilots and cargo planning for the selected dates?</p>", "Publish", () => save("publish")));
      clickAction(form, "rot-deactivate", () => confirmAction("Deactivate rotation",
        "<p>Close future opportunities. Booked rotations can continue.</p>", "Deactivate", () => save("deactivate")));
      clickAction(form, "rot-archive", () => confirmAction("Archive rotation",
        "<p>Close future opportunities and keep the rotation in history.</p>", "Archive", () => save("archive")));
      clickAction(form, "rot-duplicate", () => save("duplicate"));
      if (item?.needs_review && !body.dataset.autoReview) {
        body.dataset.autoReview = "1";
        form.querySelector('[data-soc-action="rot-preview"]').click();
      }
    };
    draw();
  }

  async function downloadCSV(path, name) {
    const response = await fetch(path);
    if (!response.ok) throw new Error((await response.json()).error || "Could not export this selection.");
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href=url; link.download=name; link.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }

  function importReport(result) {
    const c=result.summary;
    return `<div class="soc-import-counts" role="status">
      ${[["New",c.new],["Created",c.created],["Unchanged",c.unchanged],["Skipped changes",c.skipped],
          ["Automatically reassigned",c.reassigned || 0],["Conflicting",c.conflicting],["Invalid",c.invalid]]
        .map(([key,n])=>`<span><b>${n}</b> ${key}</span>`).join("")}</div>
      ${table(["CSV row","Service","Sector and season","Flight numbers","Import disposition"], result.rows.map(row=>[
        row.row,esc(row.name || row.key || "—"),esc([row.origin && row.origin+" → "+row.destination,
          row.season && (row.season[1] ? row.season.join(" – ") : row.season[0]+" onward")].filter(Boolean).join(" · ")),
        (row.numbers || []).map(number=>`<div><b>${esc(number.requested)}${number.proposed && number.proposed !== number.requested
          ? ` → ${esc(number.proposed)}` : ""}</b>${number.days.length ? `<small>${esc(number.days.join(", "))}</small>` : ""}
          ${number.reason ? `<small>${esc(number.reason)}</small>` : ""}</div>`).join("") || "—",
        esc({new:row.renumbered ? "Automatically reassigned" : c.created ? "Draft created" : "Eligible",
          identical_draft:"Identical draft",identical_published:"Identical published definition",identical_retired:"Identical retired definition",
          duplicate_in_file:"Duplicate in file",modified:"Existing definition changed",
          conflicting:c.created ? "Skipped unresolved conflict" : "Unresolved conflict",invalid:"Invalid"}[row.status] || row.status) +
          (row.unresolved?.length ? `<small>${esc(row.unresolved.join(" and ") + " required")}</small>` : "") +
          (row.existing ? ` <button type="button" class="btn ghost" data-soc-related="${row.existing}">Open schedule</button>`:"")
      ]))}
      ${c.skipped ? '<p>Open changed schedules and use the revision editor to apply changes.</p>' : ""}
      ${result.partial && !c.created ? `<p class="notice">${c.conflicting} unresolved ${c.conflicting === 1 ? "service needs" : "services need"} review. You can explicitly import the eligible drafts and leave these rows out.</p>` : ""}
      ${groupIssues(result.errors,"error")}${result.warnings?.length ? `<h3>Advisories</h3>${groupIssues(result.warnings,"notice")}` : ""}`;
  }

  function showCSV(current) {
    panel.innerHTML = `<h2>Import and export</h2>
      ${can("import") && can("create") ? `
        <p>The CSV creates drafts after a successful dry run. Review and publish each draft from Schedules.</p>
        <div class="row soc-toolbar"><a class="btn ghost" href="${root}/template">Download CSV template</a>
          ${btn("legacy-basic", "Legacy migration")}
          <label>Schedule CSV file<input type="file" accept=".csv,text/csv" data-soc-file></label></div>
        <form data-soc-import><label>CSV contents<textarea name="csv" rows="8" required></textarea></label>
          <label><input name="resolve_conflicts" type="checkbox" checked> Automatically resolve flight-number conflicts</label>
          <button type="submit" class="btn ghost">Dry run</button></form>
        <div data-soc-import-result aria-live="polite"></div>` : ""}
      ${can("export") ? `<div class="row soc-toolbar"><a class="btn ghost" href="${esc(queries("/export", scheduleQuery))}">Export current schedule page</a>
        ${btn("export-filter","Export filtered schedules")}${btn("export-range","Export timetable date range")}</div>
        <details class="soc-advanced"><summary>Legacy route export</summary>
          <p class="muted">Download Mainline and Feeder routes as separately reviewable CSV groups. Leave departures blank unless Staff have approved a common airport-local time.</p>
          <form data-legacy-export class="soc-fields">
            ${field("Service starts","start","date",date,"required")}
            ${field("Approved departure default (optional)","departure","time","")}
            <button type="submit" class="btn ghost">Download legacy CSV groups</button>
          </form></details>` : ""}`;
    clickAction(panel,"legacy-basic",legacyMigration);
    clickAction(panel,"export-filter",()=>downloadCSV(queries("/export",{...scheduleQuery, scope:"filtered"}),"pac-filtered-schedules.csv"));
    clickAction(panel,"export-range",()=>downloadCSV(queries("/export",{...timeQuery,format:"timetable",scope:"range",after:""}),"pac-timetable.csv"));
    const legacy=panel.querySelector("[data-legacy-export]");
    if (legacy) submit(legacy,fields=>downloadCSV(queries("/export",{format:"legacy",...fields}),"pac-legacy-schedules.zip"));
    const form = panel.querySelector("[data-soc-import]");
    if (!form) return;
    const output = panel.querySelector("[data-soc-import-result]");
    const csv = form.elements.csv, resolve = form.elements.resolve_conflicts;
    let inputVersion = 0;
    function invalidate() { inputVersion++; output.replaceChildren(); }
    csv.oninput = invalidate;
    resolve.onchange = invalidate;
    const upload = panel.querySelector("[data-soc-file]");
    upload.onchange = async () => {
      const file = upload.files[0];
      if (!file) return;
      if (file.size > 256000) { toast("Choose a UTF-8 CSV up to 256 KB."); return; }
      try {
        const source = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
        if (current() && upload.files[0] === file) { csv.value = source; invalidate(); }
      } catch { if (current()) toast("This file is not a valid UTF-8 CSV."); }
    };
    submit(form, async ({csv: source}) => {
      const version = inputVersion, command = {csv: source, resolve_conflicts: resolve.checked};
      const result = await write("/import", {...command, action: "preview"});
      const applicable = () => current() && version === inputVersion;
      if (!applicable()) return;
      const confirmLabel = result.partial
        ? `Import ${result.count} eligible ${result.count === 1 ? "draft" : "drafts"} and skip ${result.summary.conflicting} unresolved`
        : "Import drafts";
      output.innerHTML = importReport(result) + (result.token ? btn("import-drafts", confirmLabel, "primary") : "");
      wireRelated(output);
      clickAction(output, "import-drafts", async () => {
        let applied;
        try {
          applied = await write("/import", {...command, action:"apply", token:result.token, skip_conflicts:result.partial});
        } catch (error) {
          if (error.status !== 409 || !applicable()) throw error;
          output.innerHTML = `<p role="alert" class="error">${esc(error.message)}</p>`;
          return;
        }
        if (!applicable()) return;
        output.innerHTML = importReport(applied) + (applied.drafts.length ? btn("open-imported","View imported drafts") : "");
        wireRelated(output);
        clickAction(output,"open-imported",()=>{ scheduleQuery={ids:applied.drafts.map(row=>row.id).join(",")}; return view("schedules"); });
        toast(`${applied.count} drafts created · ${applied.summary.unchanged} unchanged${applied.partial ? ` · ${applied.summary.conflicting} unresolved skipped` : ""}.`);
      });
    });
  }

  async function showPolicy(current) {
    workspace = await api(root + "/workspace");
    if (!current()) return;
    const blocks = workspace.blocks;
    panel.innerHTML = `<h2>Scheduling policy</h2>
      <h3>Airport clock overrides</h3>
      <p class="muted">Airport clocks resolve from the offline catalogue. Add or correct a mapping when needed. Published timestamps retain their recorded clocks.</p>
      <form class="soc-fields" data-soc-zone>
        ${airportControl("Airport", "airport", "")}
        ${field("IANA time zone", "zone", "search", "", 'required readonly list="soc-policy-clock-zones" placeholder="Choose an airport"')}
        <datalist id="soc-policy-clock-zones"></datalist>
        <p data-clock-source aria-live="polite"></p>
        <div class="row soc-toolbar">
          ${btn("correct-zone","Correct zone")}${btn("clear-zone","Clear")}
          <button class="btn ghost" type="submit" disabled>Save override</button>
        </div>
      </form>
      <details><summary>${Object.keys(workspace.zones).length} stored overrides</summary>
        ${table(["Airport", "IANA time zone"], Object.entries(workspace.zones).sort().map(([a, z]) => [esc(a), esc(z)]))}
      </details>
      <h3>Flight-number blocks</h3>
      <form class="soc-fields" data-soc-range>
        <input type="hidden" name="id">
        ${field("Operating namespace", "namespace", "text", "PAC", 'required maxlength="8"')}
        ${field("First number", "first", "number", "", 'required min="1" max="999999"')}
        ${field("Last number", "last", "number", "", 'required min="1" max="999999"')}
        ${field("Range label (optional)", "label", "text", "")}
        ${field("Customer filter (optional)", "customer", "text", "")}
        ${select("Block purpose", "reserved", [["allowed", "Allowed"], ["reserved", "Reserved"]])}
        ${select("Number parity", "parity", [["any", "Any"], ["odd", "Odd"], ["even", "Even"]])}
        <button class="btn ghost" type="submit">Save number block</button>
        ${btn("clear", "Clear form")}
      </form>
      ${blocks.length ? table(["Block", "Namespace", "Range", "Purpose", "Parity", "Customer", "", ""], blocks.map(block => [
        esc(block.label || "—") + (block.positioning_capacity === undefined ? "" :
          `<div class="muted">${block.positioning_available} of ${block.positioning_capacity} available ·
          ${block.positioning_drafts} reserved · ${block.positioning_upcoming} upcoming · ${block.positioning_active} active</div>`), esc(block.namespace), esc(`${block.first}–${block.last}`), block.reserved ? "Reserved" : "Allowed",
        esc(block.parity), esc(block.customer || "Any"),
        `<button class="btn ghost" type="button" data-soc-block="${block.id}">Edit block</button>`,
        `<button class="btn ghost" type="button" data-soc-delete-block="${block.id}">Remove block</button>`
      ])) : "<p>Add an allowed block to enable number suggestions.</p>"}`;
    const save = async (mode, fields) => {
      await write("/policy", {mode, epoch: workspace.epoch, ...fields});
      if (current()) await view("policy");
    };
    const blockForm = panel.querySelector("[data-soc-range]");
    submit(blockForm, fields => save("range", {...fields, reserved: fields.reserved === "reserved"}));
    const clockForm = panel.querySelector("[data-soc-zone]");
    const {airport,zone}=clockForm.elements;
    const source=clockForm.querySelector("[data-clock-source]");
    const correct=clockForm.querySelector('[data-soc-action="correct-zone"]');
    const saveZone=clockForm.querySelector('[type="submit"]');
    let selectedAirport=null, lookupVersion=0;
    function clearZone() {
      lookupVersion++;
      selectedAirport=null;
      zone.value="";
      zone.readOnly=true;
      correct.disabled=saveZone.disabled=true;
      source.textContent="";
    }
    airport.addEventListener("input",clearZone);
    clearZone();
    wireAirport(airport,async()=>{
      clearZone();
      const query=airport.value;
      if (!query) return;
      const pending=lookupVersion;
      source.textContent="Looking up airport…";
      try {
        const {airports}=await api(queries("/catalogue",{kind:"airports",q:query}));
        if (pending!==lookupVersion || !current()) return;
        selectedAirport=airports.find(row=>row.icao===query) ||
          airports.find(row=>[row.iata,row.name].some(value=>value?.toUpperCase()===query));
        if (!selectedAirport) { source.textContent="Select an airport from the search results."; return; }
        airport.value=selectedAirport.icao;
        zone.value=selectedAirport.zone || "";
        source.textContent=selectedAirport.zone ? (selectedAirport.override ? "Stored override" : "Offline airport catalogue") : "Airport clock unresolved.";
        correct.disabled=false;
      } catch (error) { if (pending===lookupVersion && current()) source.textContent=error.message; }
    });
    clickAction(clockForm,"correct-zone",()=>{zone.readOnly=false; zone.focus();});
    clickAction(clockForm,"clear-zone",()=>{airport.value=""; clearZone(); airport.focus();});
    zone.addEventListener("input",()=>{
      saveZone.disabled=!selectedAirport || zone.readOnly || !zone.value.trim() || zone.value.trim()===selectedAirport.zone;
    });
    submit(clockForm,fields=>{
      if (selectedAirport && !zone.readOnly && fields.zone.trim() && fields.zone.trim()!==selectedAirport.zone) {
        return save("zone",{airport:selectedAirport.icao,zone:fields.zone});
      }
    });
    wireZoneSearch(clockForm);
    clickAction(blockForm, "clear", () => blockForm.reset());
    panel.querySelectorAll("[data-soc-block]").forEach(button => click(button, () => {
      const block = blocks.find(row => row.id === Number(button.dataset.socBlock));
      for (const key of ["id", "namespace", "first", "last", "label", "customer", "parity"]) blockForm.elements[key].value = block[key];
      blockForm.elements.reserved.value = block.reserved ? "reserved" : "allowed";
      blockForm.elements.namespace.focus();
    }));
    panel.querySelectorAll("[data-soc-delete-block]").forEach(button => click(button, () =>
      confirmAction("Remove number block","<p>Remove this block from future number validation?</p>","Remove block",
                    ()=>save("remove_range",{id:button.dataset.socDeleteBlock}))));
  }

  await view(selectedTab);
  if (legacyEntry && can("edit") && active()) await legacyConversion(legacyEntry);
  if (S.pendingAcmiSocSeed) {
    const seed = S.pendingAcmiSocSeed;
    S.pendingAcmiSocSeed = null;
    if (active() && can("create")) {
      const number = seed.block?.suggestions[0];
      const days = weekdays.map((_, i) => i).filter(i => seed.days & (1 << i));
      const base = {...blankService(), scheduling_model:"advanced", basis:"utc",
        name:seed.name.slice(0,90), contract_id:seed.contract, customer:seed.customer.name, customer_ref:"acmi:" + seed.customer.id,
        start:new Date(seed.first).toISOString().slice(0,10), namespace:seed.block?.namespace || "PAC",
        aircraft_assignment:"restricted", _days:days, numbers:Object.fromEntries(days.filter(() => number).map(day => [day,number])),
        legs:[{...blankLeg(), origin:seed.route?.origin || "", destination:seed.route?.destination || "",
          block:seed.route?.planned_minutes || "", types:seed.types}]};
      editor(null, "advanced", {seed:base});
    }
  }
  if (S.pendingAcmiSoc) {
    const id = S.pendingAcmiSoc;
    S.pendingAcmiSoc = null;
    try { if (active()) inspect(await api(root + "/service/" + encodeURIComponent(id))); }
    catch (error) { if (active()) toast(error.message); }
  }
}
