/* Staff timetable and scheduling editor. Pilot mission and booking views use their existing routes. */
async function staffSchedules(host = $("#staffBody")) {
  const root = "/api/staff/schedules";
  const owningView = currentView(host.closest("#view-operations") ? "operations" : "staff");
  const active = () => host.isConnected && owningView();
  const grants = key => hasRoleGrant("schedules." + key);
  const can = action => grants("flights." + action);
  const weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const date = new Date().toISOString().slice(0, 10);
  const afterDays = (day, count) => new Date(Date.parse(day + "T00:00:00Z") + count * 86400000).toISOString().slice(0, 10);
  const utc = seconds => new Date(seconds * 1000).toISOString().slice(0, 16).replace("T", " ") + " UTC";
  const number = row => row.namespace + row.number;
  const route = row => row.origin + " → " + row.destination;
  let workspace = {};
  let sequence = 0;
  const desk = S.scheduleDesk ||= {query: {}, time: {start: date, end: afterDays(date, 6)}, selected: new Map()};
  let selectedTab = "schedules";
  let scheduleQuery = desk.query;
  let timeQuery = desk.time;
  let timeMode = "dated";
  let recurringPage = 1;
  const selected = desk.selected;
  const selection = status => [...selected.values()].filter(row => !status || row.state === status);
  const commandRows = rows => rows.map(({id, version}) => ({id, version}));
  const applicable = value => value.filter(row => row.version !== null);
  const length = mins => `${Math.floor(mins / 60)}h ${String(mins % 60).padStart(2, "0")}m`;
  const statusName = row => row.state === "draft" && row.terms.legs.some(leg => !leg.departure) ? "Timing needed"
    : row.state === "draft" && !Object.keys(row.terms.numbers).length ? "Number needed"
      : row.state === "draft" ? "Ready for review" : row.state;
  const queries = (path, filters) => root + path + "?" + new URLSearchParams(Object.entries(filters).filter(([, value]) => value !== ""));
  const btn = (action, name, style = "ghost") => `<button type="button" class="btn ${style}" data-soc-action="${action}">${name}</button>`;
  const field = (label, name, type = "text", value = "", extra = "") =>
    `<label>${label}<input name="${name}" type="${type}" value="${esc(String(value ?? ""))}" ${extra}></label>`;
  const select = (label, name, items, chosen = "") => `<label>${label}<select name="${name}" aria-label="${esc(label)}">
    ${items.map(([key, value]) => `<option value="${esc(String(key))}" ${String(key) === String(chosen) ? "selected" : ""}>${esc(value)}</option>`).join("")}
    </select></label>`;
  const rowData = form => Object.fromEntries(new FormData(form));
  const messages = (rows, style) => rows?.length
    ? `<ul class="${style}">${rows.map(row => `<li>${esc(typeof row === "string" ? row : [row.date, row.row && `Row ${row.row}`, row.field, row.message].filter(Boolean).join(" · "))}</li>`).join("")}</ul>` : "";
  const table = (headers, rows) => `<div class="table-wrap soc-table" tabindex="0" role="region" aria-label="Schedule results"><table class="staff-table">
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
    <div class="profile-bar"><h1>Scheduled Operations Center</h1></div>
    <nav class="soc-tabs" aria-label="Scheduling views"></nav>
    <div class="soc-workstation">
      <div data-soc-panel aria-busy="true"><p role="status">Loading schedules…</p></div>
      <div data-soc-dock></div>
    </div>
    </section>`;
  const panel = host.querySelector("[data-soc-panel]");
  const dock = host.querySelector("[data-soc-dock]");
  const nav = host.querySelector(".soc nav");
  if (can("view")) {
    try { workspace = await api(root + "/workspace"); }
    catch (error) {
      if (active()) panel.textContent = error.message;
      return;
    }
  }
  if (!active()) return;
  const sections = [["schedules", "Schedules"], ["timetable", "Timetable"], ["rotations", "Rotations"]];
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

  const coverage = day => day ? `Published service dates through ${esc(day)}.` : "No timetable coverage yet.";

  async function showSchedules(current) {
    const data = await api(queries("", scheduleQuery));
    if (!current()) return;
    const q = scheduleQuery;
    const header = (key, label) => `<button class="soc-sort" type="button" data-soc-sort="${key}"
      data-direction="${q.sort === key ? q.direction || "asc" : ""}">${label}</button>`;
    const selectable = can("edit") || can("publish") || can("discard") || can("export");
    const pageRows = applicable(data.services);
    panel.innerHTML = `<div class="row soc-toolbar">
      ${can("create") ? btn("new", "New schedule", "primary") + btn("pair", "New outbound and return") + btn("convert", "From existing routes") : ""}
      </div>
      <form class="soc-search" data-soc-search>
        <div class="soc-fields soc-quick">
          ${field("Search", "q", "search", q.q, 'placeholder="Service, flight, route or airport"')}
          ${select("Status", "state", [["", "All statuses"], ["published", "Published"], ["retired", "Retired"], ...(can("view") ? [["draft", "Draft"]] : [])], q.state)}
          <button type="submit" class="btn ghost">Apply filters</button>
        </div>
        <details ${q.airport || q.weekday || q.date || q.route || q.type || q.division ? "open" : ""}><summary>More filters</summary>
        <div class="soc-fields">
          ${field("Airport ICAO", "airport", "search", q.airport, 'maxlength="4"')}
          ${field("Existing route ID", "route", "search", q.route)}
          ${field("Service date", "date", "date", q.date)}
          ${select("Operating day", "weekday", [["", "All days"], ...weekdays.map((d, i) => [i, d])], q.weekday)}
          ${field("Aircraft type", "type", "search", q.type)}
          ${field("Division", "division", "search", q.division)}
        </div></details>
      </form>
      <div class="soc-selection">
        <p class="muted" role="status">${coverage(data.coverage)} ${data.services.length} on page ${data.page}${data.more ? " (more results)" : ""}. <span data-soc-selected></span></p>
        ${selectable ? `<div class="row soc-toolbar soc-bulk-actions">
          ${can("edit") ? btn("bulk", "Shift drafts") + btn("plan-selected", "Plan rotation") : ""}
          ${can("publish") ? btn("publish-selected", "Preview selected drafts") : ""}
          ${can("discard") ? btn("discard-selected", "Discard drafts") : ""}
          ${can("export") ? btn("export-selected", "Export selected") : ""}
          ${btn("clear-selection", "Clear selection")}
        </div>` : ""}
      </div>
      ${data.services.length ? table([
        selectable ? `<input type="checkbox" aria-label="Select current page" data-soc-select-page> ${header("name", "Service")}` : header("name", "Service"),
        "Sectors", header("number", "Flight numbers"), header("start", "Season"), header("status", "Status"), "Actions"
      ], data.services.map((row, index) => [
        `${selectable && row.version !== null ? `<input type="checkbox" data-select-service="${row.id}" aria-label="Select ${esc(row.terms.name)}" ${selected.has(row.id) ? "checked" : ""}>` : ""}
          <strong>${esc(row.terms.name)}</strong>`,
        `${esc(row.terms.legs.map(route).join(" · "))}${row.terms.legs.length > 1 ? `<small>${row.terms.legs.length} sectors</small>` : ""}`,
        esc(flightDays(row.terms)),
        `${esc(row.terms.start)}<small>through ${esc(row.terms.end)}</small>`,
        `<span class="soc-status" data-state="${row.state}">${esc(row.state)}</span>${row.state === "draft" ? `<small>${esc(statusName(row))}${row.release_state ? " · release retained" : ""}</small>` : ""}`,
        `<div class="soc-row-actions">
          ${can("edit") ? `<button type="button" class="btn ghost" data-row-action="edit" data-soc-index="${index}">Edit</button>` : ""}
          <button type="button" class="btn ghost" data-row-action="inspect" data-soc-index="${index}">Inspect</button>
          ${can("create") || (can("discard") && row.state === "draft") ? `<details><summary>More</summary><div class="soc-row-menu">
            ${(can("create") ? [["copy","Copy"],["reverse","Reverse"],["season","Clone season"]] : [])
              .concat(can("discard") && row.state === "draft" ? [["discard","Discard"]] : [])
              .map(([key, label]) => `<button type="button" class="btn ghost" data-row-action="${key}" data-soc-index="${index}">${label}</button>`).join("")}
            </div></details>` : ""}</div>`
        ])) : '<p class="soc-empty">No schedules match the current filters.</p>'}
      <div class="row soc-toolbar">${data.page > 1 ? btn("previous", "Previous page") : ""}${data.more ? btn("next", "Next page") : ""}</div>`;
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
      name:row.terms.name, release_state:row.release_state, terms:row.terms});
    function refreshSelection() {
      panel.querySelector(".soc-selection").dataset.hasSelection = String(selected.size > 0);
      panel.querySelector("[data-soc-selected]").textContent = selectable ? `${selected.size} selected. Select all applies to this page.` : "";
      for (const input of rowBoxes) input.checked = selected.has(input.dataset.selectService);
      if (pageBox) {
        pageBox.checked = pageRows.length > 0 && pageRows.every(r => selected.has(r.id));
        pageBox.indeterminate = !pageBox.checked && pageRows.some(r => selected.has(r.id));
      }
      for (const [key, allowed] of [["bulk", selection("draft").length], ["publish-selected", selection("draft").length],
        ["discard-selected", selection("draft").length], ["plan-selected", selection("published").length],
        ["clear-selection", selected.size], ["export-selected", selected.size]]) {
        const button = panel.querySelector(`[data-soc-action="${key}"]`);
        if (button) button.disabled = !allowed;
      }
    }
    for (const input of rowBoxes) input.onchange = () => {
      const row = data.services.find(r => r.id === input.dataset.selectService);
      if (input.checked && selected.size < 25) remember(row);
      else if (input.checked) toast("Select no more than 25 schedules.");
      else selected.delete(row.id);
      refreshSelection();
    };
    if (pageBox) pageBox.onchange = () => {
      if (pageBox.checked) {
        if (new Set([...selected.keys(), ...pageRows.map(r => r.id)]).size > 25) {
          toast("Selecting this page would exceed 25 schedules. Clear the current selection first.");
        } else pageRows.forEach(remember);
      } else pageRows.forEach(r => selected.delete(r.id));
      refreshSelection();
    };
    refreshSelection();
    panel.querySelectorAll("[data-row-action]").forEach(button => click(button, async () => {
      const row = data.services[Number(button.dataset.socIndex)];
      const action = button.dataset.rowAction;
      if (action === "discard") return discardRows([{...row, name:row.terms.name}]);
      if (["copy","reverse","season"].includes(action)) return copyItem(row, action);
      const item = await api(root + "/service/" + row.id);
      if (current()) (action === "edit" ? editor : inspect)(item);
    }));
    clickAction(panel, "new", () => editor(null));
    clickAction(panel, "pair", pairEditor);
    clickAction(panel, "convert", convertEditor);
    clickAction(panel, "clear-selection", () => { selected.clear(); refreshSelection(); });
    clickAction(panel, "bulk", () => {
      const days = prompt("Shift the selected drafts by how many days?", "7");
      if (days !== null) return write("/edits", {selection:commandRows(selection("draft")), days})
        .then(result => { for (const row of result.schedules) selected.delete(row.id); return view("schedules"); });
    });
    clickAction(panel, "publish-selected", () => publication(commandRows(selection("draft")), "publish"));
    clickAction(panel, "discard-selected", () => discardRows(selection("draft")));
    clickAction(panel, "plan-selected", () => rotationFrom(selection("published")));
    clickAction(panel, "export-selected", () => { window.location.href = queries("/export", {ids: [...selected.keys()].join(",")}); });
    clickAction(panel, "previous", () => { scheduleQuery.page = data.page - 1; return view("schedules"); });
    clickAction(panel, "next", () => { scheduleQuery.page = data.page + 1; return view("schedules"); });
  }

  function flightDays(terms) {
    const groups = new Map();
    for (const [day, value] of Object.entries(terms.numbers)) {
      if (!groups.has(value)) groups.set(value, []);
      groups.get(value).push(weekdays[day]);
    }
    return [...groups].map(([value, days]) => `${terms.namespace}${value} · ${days.length === 7 ? "Daily" : days.join(" ")}`).join(" / ") || "Unnumbered";
  }

  function sectorTable(rows, includeService = false) {
    return table(["Flight", "Sector", "Departure UTC", "Arrival UTC", "Origin and destination local", "Status"],
      rows.map(row => [
        esc(number(row)), esc(route(row)) + (includeService ? `<br><small>${esc(row.service_day)} · Sector ${row.leg}</small>` : ""),
        esc(utc(row.dep)), esc(utc(row.arr)), `${esc(row.dep_local || "Origin local unavailable")}<br>${esc(row.arr_local || "Destination local unavailable")}`,
        esc(row.state || "projected")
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
      <p class="muted">Published service patterns. Times shown are the next represented date’s airport-local times.</p>
      ${data.services.length?table(["Service / flight numbers","Sector","Departure local","Arrival local","Eligible aircraft","Season","Status"],
        data.services.flatMap(row=>row.terms.legs.map((leg,i)=>[
          i===0?`<button type="button" class="btn ghost" data-recurring-service="${row.id}">${esc(row.terms.name)}</button><small>${esc(flightDays(row.terms))}</small>`:"",
          esc(route(leg)),esc(row.sample[i]?.dep_local || (leg.departure+" "+(row.terms.basis==="utc"?"UTC":"local")+(leg.offset?" · day "+leg.offset:""))),
          esc(row.sample[i]?.arr_local || "See dated times"),esc(row.eligible[i]?.join(", ") || ""),
          esc(row.terms.start+" – "+row.terms.end),esc(row.state)]))):'<p class="soc-empty">No published services match.</p>'}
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
        ${can("publish") ? btn("extend", "Extend timetable") : ""}
        ${can("export") ? `<a class="btn ghost" href="${esc(queries("/export", {...timeQuery, format: "timetable"}))}">Export timetable page</a>` : ""}
      </div>
      <p role="status" class="muted">${coverage(data.coverage)} ${data.sectors.length} sectors shown.</p>
      ${data.sectors.length ? sectorTable(data.sectors, true) : "<p>No dated sectors match the current filters.</p>"}
      ${data.sectors.length ? `<div class="row soc-toolbar"><label>Inspect dated sector<select data-soc-sector-select>
        ${data.sectors.map((row, index) => `<option value="${index}">${esc(number(row) + " · " + route(row) + " · " + utc(row.dep))}</option>`).join("")}
        </select></label>${btn("sector-detail", "Sector details")}</div>` : ""}
      ${data.next ? btn("more", "Next page") : ""}${timeQuery.after ? btn("first", "First page") : ""}`;
    wireTimes();
    submit(panel.querySelector("[data-soc-times]"), filters => { timeQuery = filters; return view("timetable"); });
    clickAction(panel, "week-prev", () => { timeQuery = {...timeQuery, start: afterDays(data.start, -7), end: afterDays(data.start, -1), after: ""}; return view("timetable"); });
    clickAction(panel, "week-next", () => { timeQuery = {...timeQuery, start: afterDays(data.start, 7), end: afterDays(data.start, 13), after: ""}; return view("timetable"); });
    clickAction(panel, "all-services", () => { delete timeQuery.service; delete timeQuery.after; return view("timetable"); });
    clickAction(panel, "more", () => { timeQuery.after = data.next; return view("timetable"); });
    clickAction(panel, "first", () => { delete timeQuery.after; return view("timetable"); });
    clickAction(panel, "extend", async () => {
      const result = await write("/extend", {});
      if (!current()) return;
      toast(result.complete ? `Timetable covers ${result.coverage}.` : `Extended through ${result.coverage}. Run again for the next slice.`);
      await view("timetable");
    });
    clickAction(panel, "sector-detail", () => {
      const row = data.sectors[Number(panel.querySelector("[data-soc-sector-select]").value)];
      const dlg = dialog("Dated sector");
      dlg.querySelector(".soc-dialog-body").innerHTML = `${sectorTable([row], true)}
        <p><b>Instance ID</b> ${esc(row.id)}</p><p><b>Revision</b> ${row.rev}</p><p><b>Eligible types</b> ${esc(row.types.join(", "))}</p>`;
    });
  }

  function dialog(title) {
    const node = document.createElement("section");
    node.className = "soc-workpanel";
    node.setAttribute("aria-label", title);
    node.innerHTML = `<div class="soc-workhead"><h2 tabindex="-1">${esc(title)}</h2>${btn("close", "Close")}</div><div class="soc-dialog-body"></div>`;
    node.close = () => { node.remove(); nav.querySelector('[aria-current="page"]')?.focus(); };
    dock.replaceChildren(node);
    clickAction(node, "close", node.close);
    node.querySelector("h2").focus({preventScroll:true});
    if (innerWidth < 1050) node.scrollIntoView({block:"start"});
    return node;
  }

  async function copyItem(row, mode) {
    const days = mode === "season" ? prompt("Shift the season by how many days?", "364") : undefined;
    if (days === null) return;
    const created = await write("/copy", {selection: commandRows([row]), mode, days});
    const copy = await api(root + "/service/" + created.id);
    if (active() && selectedTab === "schedules") { await view("schedules"); editor(copy); }
  }

  function discardRows(rows) {
    if (!rows.length) throw new Error("Select one or more unpublished drafts.");
    const pane = dialog("Discard unpublished drafts");
    const content = pane.querySelector(".soc-dialog-body");
    content.innerHTML = `<p>Discard ${rows.length} selected ${rows.length === 1 ? "draft" : "drafts"}?</p>
      ${messages(rows.map(row => `${row.name}${row.release_state ? " · published revision retained" : " · never published"}`), "muted")}
      <p>Published services and dated sectors are retained.</p>${btn("confirm-discard", "Confirm discard", "primary")}`;
    clickAction(content, "confirm-discard", async () => {
      const result = await write("/discard", {selection: commandRows(rows), confirmed: true});
      if (!pane.isConnected || !active()) return;
      for (const row of result.discarded) selected.delete(row.id);
      pane.close();
      toast(`${result.discarded.length} ${result.discarded.length === 1 ? "draft" : "drafts"} discarded.`);
      await view("schedules");
    });
  }

  function inspect(item) {
    const latest = item.revisions[0];
    const terms = item.draft || latest.terms;
    const dlg = dialog(terms.name);
    const body = dlg.querySelector(".soc-dialog-body");
    body.innerHTML = `<p>${esc(terms.start + " – " + terms.end)} · ${terms.basis === "utc" ? "UTC entry" : "Airport-local entry"}</p>
        ${terms.customer || terms.contract_id ? `<p>${esc([terms.customer && "Customer " + terms.customer,
          terms.contract_id && "Contract " + terms.contract_id].filter(Boolean).join(" · "))}</p>` : ""}
        ${table(["Sector", "Departure", "Block minutes", "Types and divisions", "Legacy route"], terms.legs.map(leg => [
          esc(route(leg)), esc(leg.departure + " · day " + leg.offset), leg.block, esc([...leg.types, ...leg.divisions].join(", ")), esc(leg.route || "Standalone")
        ]))}
        <div class="row soc-toolbar">
          ${can("edit") ? btn("edit", item.draft ? "Edit draft" : "Create revision draft") : ""}
          ${can("create") ? btn("copy", "Copy") + btn("reverse", "Reverse") + btn("season", "Seasonal clone") : ""}
          ${can("edit") && item.draft ? btn("validate", "Validate draft") : ""}
          ${can("discard") && item.draft ? btn("discard", "Discard draft") : ""}
          ${can("publish") && item.draft ? btn("publish", "Preview publication") : ""}
          ${can("retire") && latest?.state === "published" ? btn("retire", "Preview withdrawal") : ""}
          ${can("publish") && latest?.state === "retired" ? btn("restore", "Preview reinstatement") : ""}
          ${latest ? btn("show-in-timetable", "View in timetable") : ""}
        </div>
        <div data-soc-validation></div>
        ${item.revisions.length ? `<h3>Revision history</h3>${table(["Revision", "Effective", "Status", "Published UTC", "Reason"], item.revisions.map(r =>
          [r.rev, esc(r.effective), esc(r.state), esc(utc(r.at)), esc(r.reason || "")]))}` : ""}
        ${item.history.length ? `<h3>Audit</h3>${table(["Action", "Staff", "Time", "Dated changes"], item.history.map(r =>
          [esc(r.action), esc(r.actor), esc(utc(r.at)), r.affected]))}` : ""}`;
    const selection = [{id: item.id, version: item.version}];
    clickAction(body, "edit", () => editor(item));
    for (const mode of ["copy", "reverse", "season"]) clickAction(body, mode, () => copyItem(item, mode));
    clickAction(body, "discard", () => discardRows([{...item, name:terms.name, release_state:latest?.state}]));
    clickAction(body, "validate", async () => {
      const result = await write("/validate", {selection, effective: date, action: "publish"});
      if (dlg.isConnected && active()) body.querySelector("[data-soc-validation]").innerHTML = previewResult(result);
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

  function wireLegacy(group, changed, adopt = true) {
    const origin = group.querySelector('[name="origin"]');
    const dest = group.querySelector('[name="destination"]');
    const chosen = group.querySelector('[name="route"]');
    const notes = group.querySelector("[data-soc-route-note]");
    let request = 0;
    const refresh = async (useDefault, notify = true) => {
      const version = ++request;
      const pair = [origin.value.trim().toUpperCase(), dest.value.trim().toUpperCase()];
      if (pair.some(code => code.length !== 4)) return;
      try {
        const result = await api(queries("/catalogue", {origin:pair[0], destination:pair[1]}));
        if (request !== version || !group.isConnected || !active()) return;
        const legacy = result.routes[0];
        if (chosen) {
          const previous = chosen.value;
          chosen.replaceChildren(new Option("Standalone", ""), ...(legacy ? [new Option(
            `${legacy.id} · ${legacy.origin}–${legacy.destination} · ${length(legacy.minutes)} est.`, legacy.id)] : []));
          chosen.value = legacy && (previous === legacy.id || (useDefault && adopt)) ? legacy.id : "";
        }
        notes.innerHTML = `<span>${esc(pair.map(icao => `${icao} · ${result.zones[icao] || "Local time zone unresolved"}`).join(" / "))}</span>
          ${legacy?.minutes ? btn("estimate", `Use ${length(legacy.minutes)} block estimate`) : ""}`;
        const estimate = notes.querySelector('[data-soc-action="estimate"]');
        click(estimate, () => {
          group.querySelector('[name="block"]').value = legacy.minutes;
          changed();
        });
        if (notify) changed();
      } catch (error) { if (group.isConnected && active()) notes.textContent = error.message; }
    };
    for (const input of [origin, dest]) wireAirport(input, () => {
      if (chosen) chosen.replaceChildren(new Option("Standalone", ""));
      changed();
      return refresh(true);
    });
    if (chosen) chosen.onchange = changed;
    refresh(false, false);
  }

  function blankLeg() {
    return {origin: "", destination: "", route: "", departure: "", offset: 0,
            block: 90, turn: 0, types: [], divisions: []};
  }

  function commercialFields(terms = {}) {
    return `<details class="soc-advanced" ${terms.customer || terms.contract_id ? "open" : ""}>
      <summary>Commercial association</summary><div class="soc-fields">
        ${field("Customer (optional)", "customer", "text", terms.customer, 'maxlength="45"')}
        ${field("Contract ID (optional)", "contract_id", "text", terms.contract_id, 'maxlength="100"')}
      </div></details>`;
  }

  function blankService() {
    return {name: "", basis: "local", start: date, end: afterDays(date, 27), namespace: "PAC",
            customer: "", numbers: {}, legs: [blankLeg()], exceptions: [], suspensions: []};
  }

  function editor(item) {
    const doc = structuredClone(item?.draft || item?.revisions[0]?.terms || blankService());
    const frozen = !!item?.revisions.length;
    const dlg = dialog(item ? "Schedule editor" : "New schedule");
    const body = dlg.querySelector(".soc-dialog-body");
    let savedForm = null, saving = null;
    const legHTML = (leg, i) => `<fieldset data-soc-leg><legend>Sector ${i + 1}</legend><div class="soc-fields">
      ${airportControl("Origin ICAO", "origin", leg.origin, frozen)}
      ${airportControl("Destination ICAO", "destination", leg.destination, frozen)}
      ${select("Legacy route", "route", [["", "Standalone"], ...(leg.route ? [[leg.route, leg.route]] : [])], leg.route)}
      ${field("Departure time", "departure", "time", leg.departure, "required")}
      ${field("Day offset from first sector", "offset", "number", leg.offset, i ? 'min="-2" max="7"' : "readonly")}
      ${field("Block minutes", "block", "number", leg.block, 'required min="1" max="1440"')}
      ${field("Minimum ground time before sector", "turn", "number", leg.turn, 'min="0" max="1440"')}
      <label>Find aircraft types<input type="search" data-soc-type-filter placeholder="Code or name"></label>
      <label>Aircraft types<select name="types" size="4" multiple aria-label="Aircraft types">${Object.entries(workspace.aircraft || {}).map(([k, v]) =>
        `<option value="${esc(k)}" ${leg.types.includes(k) ? "selected" : ""}>${esc(k + " · " + v)}</option>`).join("")}</select></label>
      <label>Divisions<select name="divisions" multiple>${(workspace.divisions || []).map(k =>
        `<option value="${esc(k)}" ${leg.divisions.includes(k) ? "selected" : ""}>${esc(k)}</option>`).join("")}</select></label>
      </div>
      <p class="soc-inline-info" data-soc-route-note></p>
      <p class="soc-inline-info" data-soc-clock></p>
      <p class="soc-inline-info" data-soc-eligibility></p>
      ${!frozen ? btn("remove-leg", "Remove sector") + (i ? btn("up-leg", "Move sector up") : "") : ""}
      </fieldset>`;

    function read(form) {
      const params = rowData(form);
      const legs = [...form.querySelectorAll("[data-soc-leg]")].map(node => {
        const value = k => node.querySelector(`[name="${k}"]`).value;
        const options = k => [...node.querySelector(`[name="${k}"]`).selectedOptions].map(o => o.value);
        return {origin: value("origin"), destination: value("destination"), route: value("route"), departure: value("departure"),
                offset: value("offset"), block: value("block"), turn: value("turn"), types: options("types"), divisions: options("divisions")};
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
      return {name: params.name, namespace: params.namespace, customer: params.customer, contract_id: params.contract_id,
        basis: frozen ? doc.basis : params.basis,
        start: params.start, end: params.end, legs,
        numbers: Object.fromEntries(weekdays.map((_, i) => [i, params["day" + i]]).filter(([i,n]) => n && params["operate"+i])),
        exceptions: [...exceptions.values()], suspensions: [...form.querySelectorAll("[data-soc-suspension]")].map(row => ({
          start: row.querySelector('[name="suspensionStart"]').value, end: row.querySelector('[name="suspensionEnd"]').value
        }))};
    }

    function draw() {
      const exRows = doc.exceptions.flatMap(ex => ex.action === "skip" ? [{...ex, sector: 1}]
        : ex.timings.map(t => ({date: ex.date, action: ex.action, ...t})));
      body.innerHTML = `<form class="soc-service-editor">
        <div class="soc-editor-actions">
          <button class="btn primary" type="submit">Save draft</button>
          ${btn("validate-editor", "Validate draft")}
          ${can("publish") ? btn("preview-editor", "Preview publication") : ""}
          <span class="muted" data-soc-save-state>${item?.draft ? "Draft saved" : "Unsaved changes"}</span>
        </div>
        <div class="soc-fields">
          ${field("Service name", "name", "text", doc.name, 'required maxlength="90"')}
          ${field("Operating namespace", "namespace", "text", doc.namespace, 'required maxlength="8"')}
          ${field("Season starts", "start", "date", doc.start, "required")}
          ${field("Season ends", "end", "date", doc.end, "required")}
          ${frozen ? `<p>Published clock basis is ${doc.basis === "utc" ? "UTC" : "airport-local"}.</p>` :
              select("Departure clock basis", "basis", [["local", "Airport-local"], ["utc", "UTC"]], doc.basis)}
        </div>
        ${commercialFields(doc)}
        <fieldset><legend>Operating pattern</legend>
          <div class="row soc-toolbar">${[["daily","Daily"],["weekdays","Weekdays"],["weekend","Weekends"],["all","Select all"],["clear-days","Clear all"]]
            .map(([id,label]) => btn(id,label)).join("")}</div>
          <div class="soc-fields soc-number-line">
            ${field("Common flight number", "commonNumber", "number", doc._common, 'min="1" max="999999"')}
            ${btn("apply-number", "Apply to selected days")}
            ${select("Generator parity", "parity", [["any","Any"],["odd","Odd"],["even","Even"]])}
            ${btn("suggest", "Suggest number")}
          </div>
          <div class="soc-days">${weekdays.map((day,i) => `<div>
            <label class="soc-day-toggle"><input type="checkbox" name="operate${i}" aria-label="${day} operates"
              ${(doc._days || Object.keys(doc.numbers).map(Number)).includes(i) ? "checked" : ""}><span>${day}</span></label>
            <input type="number" aria-label="${day}" name="day${i}" min="1" max="999999" value="${esc(String(doc.numbers[i] || ""))}" placeholder="—">
          </div>`).join("")}</div>
          <div data-soc-suggestion aria-live="polite"></div>
        </fieldset>
        ${doc.legs.map(legHTML).join("")}${!frozen ? btn("add-leg", "Add sector") : ""}
        <details class="soc-advanced"><summary>Exceptions and suspensions</summary>
        <fieldset><legend>Date exceptions</legend>
          ${exRows.map(row => `<div class="soc-fields" data-soc-exception>
            ${field("Service date", "exceptionDate", "date", row.date, "required")}
            ${select("Exception", "exceptionAction", [["skip", "Suppress date"], ["retime", "Retime or choose DST fold"]], row.action)}
            ${field("Sector", "exceptionSector", "number", row.sector, 'min="1" max="8"')}
            ${field("Override departure", "exceptionTime", "time", row.departure)}
            ${select("DST fold", "exceptionFold", [["", "Select if ambiguous"], [0, "First instant"], [1, "Second instant"]], row.fold)}
            ${btn("remove-exception", "Remove exception")}</div>`).join("")}
          ${btn("add-exception", "Add date exception")}
        </fieldset>
        <fieldset><legend>Temporary suspensions</legend>
          ${doc.suspensions.map(row => `<div class="soc-fields" data-soc-suspension>
            ${field("First suspended service date", "suspensionStart", "date", row.start, "required")}
            ${field("Last suspended service date", "suspensionEnd", "date", row.end, "required")}
            ${btn("remove-suspension", "Remove suspension")}</div>`).join("")}
          ${btn("add-suspension", "Add suspension")}
        </fieldset>
        </details>
        <p role="alert" data-soc-form-error></p>
        <div data-soc-editor-check aria-live="polite"></div>
        </form><div data-soc-inline-publish></div>`;
      const form = body.querySelector("form");
      const storeInputs = () => {
        Object.assign(doc, read(form));
        doc._days = weekdays.flatMap((_,i) => form.elements["operate"+i].checked ? [i] : []);
        doc._common = form.elements.commonNumber.value;
      };
      const update = mutate => () => { storeInputs(); mutate(doc); draw(); };
      clickAction(form, "add-leg", update(data => {
        if (data.legs.length < 8) data.legs.push({...blankLeg(), origin: data.legs.at(-1).destination});
      }));
      form.querySelectorAll("[data-soc-leg]").forEach((node, i) => {
        clickAction(node, "remove-leg", update(data => { if (data.legs.length > 1) data.legs.splice(i, 1); data.legs[0].offset = 0; }));
        clickAction(node, "up-leg", update(data => { [data.legs[i - 1], data.legs[i]] = [data.legs[i], data.legs[i - 1]]; data.legs[0].offset = 0; }));
      });
      clickAction(form, "add-exception", update(data => {
        if (data.exceptions.length < 366) data.exceptions.push({date: "", action: "skip"});
      }));
      form.querySelectorAll("[data-soc-exception]").forEach((node, i) => clickAction(node, "remove-exception", () => {
        node.remove(); storeInputs(); draw();
      }));
      clickAction(form, "add-suspension", update(data => {
        if (data.suspensions.length < 25) data.suspensions.push({start: data.start, end: data.start});
      }));
      form.querySelectorAll("[data-soc-suspension]").forEach(node => clickAction(node, "remove-suspension", () => {
        node.remove(); storeInputs(); draw();
      }));
      let adviceVersion = 0, timer;
      const inline = body.querySelector("[data-soc-inline-publish]");
      const feedback = form.querySelector("[data-soc-editor-check]");
      const state = form.querySelector("[data-soc-save-state]");
      const updateClocks = result => {
        const nodes = [...form.querySelectorAll("[data-soc-leg]")];
        for (const [i,node] of nodes.entries()) {
          const mins = Number(node.querySelector('[name="block"]').value);
          const sample = result?.sample?.find(r => r.leg === i+1);
          const ground = i > 0 && sample && result.sample[i-1] ? (sample.dep-result.sample[i-1].arr)/60 : null;
          const dateDiff = sample?.dep_local && sample?.arr_local && sample.dep_local.slice(0,10) !== sample.arr_local.slice(0,10);
          node.querySelector("[data-soc-clock]").textContent = [
            mins ? "Block " + length(mins) : "Block duration required",
            sample ? `Dep ${sample.dep_local || utc(sample.dep)} → Arr ${sample.arr_local || utc(sample.arr)}` : "",
            dateDiff ? (sample.arr_local < sample.dep_local ? "Prior local arrival date" : "Overnight / local date change") : "",
            ground !== null ? `${ground} min ground before departure` : ""].filter(Boolean).join(" · ");
          node.querySelector("[data-soc-eligibility]").textContent = [...node.querySelectorAll("select[multiple]")]
            .flatMap(el => [...el.selectedOptions].map(o => o.value)).join(", ");
        }
      };
      async function check(brief = false) {
        let terms;
        try { terms = read(form); } catch (error) { if (!brief) feedback.textContent = error.message; return; }
        if (!brief) clearTimeout(timer);
        const version = ++adviceVersion;
        if (brief && (!terms.name || !Object.keys(terms.numbers).length ||
            terms.legs.some(l => !l.origin || !l.destination || !l.departure || !(l.types.length || l.divisions.length)))) return;
        try {
          const result = item?.draft && savedForm === JSON.stringify(terms) && !brief
            ? await write("/validate", {selection:commandRows([item]), effective: terms.start > date ? terms.start : date, action:"publish"})
            : await write("/editor-check", {terms, brief, service:item?.id || ""});
          if (version !== adviceVersion || !form.isConnected || !active()) return;
          if (result.counts) feedback.innerHTML = previewResult(result);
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
        group.querySelector("[data-soc-type-filter]").oninput = event => {
          const query = event.target.value.toLowerCase();
          for (const option of group.querySelectorAll('[name="types"] option')) option.hidden = !option.selected && !option.text.toLowerCase().includes(query);
        };
      });
      const pattern = selectedDays => {
        for (let i=0;i<7;i++) {
          form.elements["operate"+i].checked = selectedDays.includes(i);
          if (!selectedDays.includes(i)) form.elements["day"+i].value = "";
        }
        changed();
      };
      for (const [key,days] of [["daily",[0,1,2,3,4,5,6]],["weekdays",[0,1,2,3,4]],["weekend",[5,6]],["all",[0,1,2,3,4,5,6]],["clear-days",[]]]) {
        clickAction(form,key,()=>pattern(days));
      }
      const apply = n => {
        const days = weekdays.flatMap((_,i) => form.elements["operate"+i].checked ? [i] : []);
        if (!n || !days.length) throw new Error("Select operating days and enter a flight number.");
        for (const i of days) form.elements["day"+i].value = n;
        changed();
      };
      clickAction(form,"apply-number",()=>apply(form.elements.commonNumber.value));
      clickAction(form, "suggest", async () => {
        const selected = weekdays.flatMap((_,i)=>form.elements["operate"+i].checked ? [i] : []);
        if (!selected.length) throw new Error("Select at least one operating day.");
        const terms = read(form);
        const version = adviceVersion;
        const result = await write("/editor-number", {terms, service:item?.id || "", weekday:selected[0],
                                                     weekdays:selected, parity:form.elements.parity.value});
        if (version !== adviceVersion || !form.isConnected || !active()) return;
        const out = form.querySelector("[data-soc-suggestion]");
        out.innerHTML = result.errors ? groupIssues(result.errors,"error") :
          `<p>Suggested ${esc(result.namespace)}${result.number}${result.return_number ? ` · return candidate ${esc(result.namespace)}${result.return_number}` : ""}</p>${btn("accept-number","Use number")}`;
        clickAction(out,"accept-number",()=>{ form.elements.commonNumber.value=result.number; apply(result.number); });
      });
      async function persist(terms) {
        if (item?.draft && savedForm === JSON.stringify(terms)) return item;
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
    return `<fieldset><legend>Operating days</legend><div class="row soc-toolbar">
      ${btn("days-daily","Daily")}${btn("days-week","Weekdays")}${btn("days-end","Weekends")}${btn("days-clear","Clear all")}</div>
      <div class="soc-pattern">${weekdays.map((d,i)=>`<label><input type="checkbox" name="pattern${i}" ${initial.includes(i)?"checked":""}> ${d}</label>`).join("")}</div>
    </fieldset>`;
  }

  function wirePattern(form, changed) {
    const read = () => weekdays.flatMap((_,i)=>form.elements["pattern"+i].checked?[i]:[]);
    for (const [key,days] of [["days-daily",[0,1,2,3,4,5,6]],["days-week",[0,1,2,3,4]],["days-end",[5,6]],["days-clear",[]]]) {
      clickAction(form,key,()=>{ for (let i=0;i<7;i++) form.elements["pattern"+i].checked=days.includes(i); changed(); });
    }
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
      ${field("Departure time","departure","time","")}
      ${field("Block minutes","block","number","90","min=1 max=1440")}
      <label>Aircraft types<select name="types" multiple size="4" aria-label="Aircraft types">
        ${Object.entries(workspace.aircraft || {}).map(([k,v])=>`<option value="${esc(k)}">${esc(k+" · "+v)}</option>`).join("")}
      </select></label></div><p class="soc-inline-info" data-soc-route-note></p></fieldset>`;
    body.innerHTML = `<form>
      <div class="soc-fields">
        ${field("Service pair name","name","text","","required maxlength=70")}
        ${field("Operating namespace","namespace","text","PAC","required maxlength=8")}
        ${field("Season starts","start","date",afterDays(date,1),"required")}
        ${field("Season ends","end","date",afterDays(date,28),"required")}
        ${select("Departure clock basis","basis",[["local","Airport-local"],["utc","UTC"]],"local")}
      </div>
      ${commercialFields()}${patternField()}${side("out")}${side("back")}
      <div class="soc-fields">
        ${field("Minimum destination turnaround (minutes)","turn","number","120","min=0 max=1440")}
        ${field("Return service-day offset","offset","number","0","min=-2 max=7")}
        ${select("Generator parity","parity",[["any","Any"],["odd","Odd"],["even","Even"]])}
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
    const requestId = crypto.randomUUID();
    let version = 0;
    const changed = () => { version++; output.replaceChildren(); hint.replaceChildren(); };
    const operating = wirePattern(form,changed);
    wireLegacy(out,changed);
    wireLegacy(back,changed);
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
      const own = [...get(box,"types").selectedOptions].map(o=>o.value);
      const types = own.length || !isReturn ? own : [...get(out,"types").selectedOptions].map(o=>o.value);
      return {name:`${params.name || "Proposed service"} · ${isReturn ? "Return" : "Outbound"}`,
        namespace:params.namespace,customer:params.customer,contract_id:params.contract_id,
        basis:params.basis,start:afterDays(params.start,shift),end:afterDays(params.end,shift),
        numbers:Object.fromEntries(operating().map(day=>[((day+shift)%7+7)%7,get(box,"number").value || (placeholder ? 1 : "")])),
        legs:[{origin:get(box,"origin").value,destination:get(box,"destination").value,route:get(box,"route").value,
          departure:get(box,"departure").value,offset:0,block:get(box,"block").value,turn:0,types}]};
    };
    const payload = action => ({action,request_id:requestId,outbound:build(out,false,action==="suggest"),
      inbound:action==="suggest" ? null : build(back,true),
      turn:form.elements.turn.value,offset:form.elements.offset.value,rotation:!!form.elements.rotation?.checked});
    clickAction(form,"pair-number",async()=>{
      const days = operating(); if (!days.length) throw new Error("Select operating days first.");
      const pending = version;
      const result = await write("/editor-number",{terms:build(out,false,true),weekday:days[0],weekdays:days,parity:form.elements.parity.value});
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
          esc(r.outbound.service_day),esc(utc(r.outbound.dep)+" → "+utc(r.outbound.arr)),esc(utc(r.inbound.dep)+" → "+utc(r.inbound.arr)),r.ground+" min"])):"");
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
      <button class="btn ghost" type="submit">Find routes</button></form>
      <div data-route-results></div>
      <form data-route-convert><div class="soc-fields">
        ${field("Season starts","start","date",afterDays(date,1),"required")}
        ${field("Season ends","end","date",afterDays(date,28),"required")}
        ${field("Operating namespace","namespace","text","PAC","required maxlength=8")}
        ${select("Departure clock basis","basis",[["local","Airport-local"],["utc","UTC"]],"local")}
        ${field("Common departure time (optional)","departure","time","")}
        ${select("Number strategy","numbers",[["legacy","Reuse each route number"],["range","Suggest from allowed blocks"],["blank","Leave numbers unresolved"]])}
        ${field("First candidate","first","number","1","min=1 max=999999")}
      </div>${commercialFields()}${patternField()}<button type="submit" class="btn primary">Preview drafts</button></form>
      <div data-route-preview aria-live="polite"></div>`;
    const routes = new Set();
    const finder = body.querySelector("[data-route-search]");
    const results = body.querySelector("[data-route-results]");
    const form = body.querySelector("[data-route-convert]");
    const preview = body.querySelector("[data-route-preview]");
    let version = 0;
    const changed = () => { version++; preview.replaceChildren(); };
    const days = wirePattern(form,changed);
    form.oninput = changed;
    let run=0;
    async function lookup(query,page=1) {
      const version=++run;
      const data=await api(queries("/catalogue",{q:query,page}));
      if (version!==run || !pane.isConnected || !active()) return;
      results.innerHTML = `<p role="status" data-route-count>${routes.size} of 25 selected</p>`
        + table(["Route","Sector","Estimated block","Types"],data.routes.map(r=>[
          `<label><input type="checkbox" value="${esc(r.id)}" ${routes.has(r.id)?"checked":""}> ${esc(r.id)}</label>`,
          esc(route(r)),r.minutes ? length(r.minutes) : "Required",esc(r.types.join(", "))]))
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
    submit(form,async fields=>{
      const pending = version;
      const request={routes:[...routes],days:days(),departure:fields.departure,numbers:fields.numbers,first:fields.first,
                     terms:{start:fields.start,end:fields.end,basis:fields.basis,namespace:fields.namespace,
                            customer:fields.customer,contract_id:fields.contract_id}};
      const report=await write("/convert",{...request,action:"preview"});
      if(pending!==version||!form.isConnected||!active()) return;
      preview.innerHTML=table(["Route","Numbers","Review"],report.rows.map(item=>[esc(item.route.id+" · "+route(item.route)),
        esc([...new Set(Object.values(item.numbers))].join(", ")||"Unresolved"),esc(item.issues.join(" · ")||"Ready for draft review")]))
        +btn("create-converted","Create this draft group","primary");
      clickAction(preview,"create-converted",async()=>{
        const done=await write("/convert",{...request,action:"apply",token:report.token});
        if(!form.isConnected||!active()) return;
        toast(`${done.count} drafts created. No schedules were published.`); pane.close(); await view("schedules");
      });
    });
  }

  function previewResult(result) {
    const changes = result.counts;
    return `<p role="status">${result.total} projected sectors · ${changes.add} additions · ${changes.revise} revisions ·
      ${changes.withdraw} withdrawals · ${changes.reinstate} reinstatements · ${changes.protected} protected changes.</p>
      ${result.errors.length ? "<h3>Blocking issues</h3>" : ""}${groupIssues(result.errors, "error")}
      ${result.warnings.length ? "<h3>Advisories</h3>" : ""}${groupIssues(result.warnings, "notice")}
      ${result.sample.length ? `<h3>Changes within timetable coverage</h3>${table(["Change", "Flight and sector", "Previous departure", "Proposed UTC", "Airport-local times"], result.sample.map(row => [
        esc(row.action), esc(number(row.after) + " · " + route(row.after)) + `<small>${esc(row.after.service.slice(0,8))}</small>`,
        row.before ? esc(utc(row.before.dep)) : "—",
        row.after.state === "withdrawn" ? "Withdrawn" : esc(utc(row.after.dep)+" → "+utc(row.after.arr)),
        esc([row.after.dep_local,row.after.arr_local].filter(Boolean).join(" → ")||"Unavailable")
      ]))}` : ""}
      ${result.projected.length ? `<h3>Projected dated sectors</h3>${sectorTable(result.projected.map(row => ({...row, state: "projected"})), true)}` : ""}`;
  }

  function publication(selection, action, start = date, inline = null, auto = false) {
    const dlg = inline?.closest(".soc-workpanel") || dialog({publish: "Publication preview", retire: "Withdrawal preview", restore: "Reinstatement preview"}[action]);
    const body = inline || dlg.querySelector(".soc-dialog-body");
    body.innerHTML = `<h3>Publication review</h3><form class="soc-fields">
      ${field("Effective service date", "effective", "date", start < date ? date : start, "required")}
      ${field("Reason", "reason", "text", "", action === "publish" ? 'maxlength="300"' : 'required maxlength="300"')}
      <button class="btn ghost" type="submit">Preview changes</button></form>
      <div data-soc-preview aria-live="polite"></div>`;
    const form = body.querySelector("form");
    const preview = body.querySelector("[data-soc-preview]");
    form.oninput = () => preview.replaceChildren();
    submit(form, async fields => {
      const cmd = {selection, action, ...fields};
      const result = await write(action === "retire" ? "/withdrawal-preview" : "/publication-preview", cmd);
      if (!dlg.isConnected || !active() || JSON.stringify(fields) !== JSON.stringify(rowData(form))) return;
      preview.innerHTML = previewResult(result) + (result.token ? btn("commit",
        action === "retire" ? "Withdraw future service" : action === "restore" ? "Reinstate service" : "Publish timetable", "primary") : "");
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
    panel.innerHTML = `${can("edit") ? btn("new-rotation", "New rotation", "primary") : ""}
      <p class="muted">A preferred tail is a planning hint. Actual bookings reserve aircraft.</p>
      ${data.rotations.length ? table(["Rotation", "Effective dates", "Type", "Preferred tail", "Status", ""], data.rotations.map((row, i) => [
          esc(row.terms.name), esc(row.terms.start + " – " + row.terms.end), esc(row.terms.aircraft),
          esc(row.terms.tail || ""), row.terms.retired ? "Retired" : row.pending ? "Awaiting publication" : row.needs_review ? "Needs review" : "Planned",
          can("edit") ? `<button class="btn ghost" type="button" data-soc-rotation="${i}">Inspect plan</button>` :
            esc(row.terms.legs.length + " sectors")
        ])) : "<p>No planned rotations.</p>"}`;
    clickAction(panel, "new-rotation", () => rotationEditor(null));
    panel.querySelectorAll("[data-soc-rotation]").forEach(button => click(
      button, () => rotationEditor(data.rotations[Number(button.dataset.socRotation)])));
  }

  function rotationFrom(rows) {
    const ordered = [...rows];
    if (ordered.length > 1 && ordered[1].terms.legs[0].destination === ordered[0].terms.legs[0].origin &&
        ordered[0].terms.legs.at(-1).destination !== ordered[1].terms.legs[0].origin) ordered.reverse();
    const legs = ordered.flatMap(row => row.terms.legs.map((leg,i)=>({service:row.id,leg:i+1,offset:0,turn:leg.turn||30})));
    if (legs.length > 8) throw new Error("Select up to eight rotation sectors.");
    if (legs.length === 1) legs.push({service:"",leg:1,offset:0,turn:30});
    const start = [date,...rows.map(r=>r.terms.start)].sort().at(-1);
    const end = [afterDays(start,89),...rows.map(r=>r.terms.end)].sort()[0];
    const days = weekdays.flatMap((_,i)=>rows.every(r=>r.terms.numbers[i])?[i]:[]);
    return rotationEditor(null,{name:`${rows[0].name.slice(0,65)} rotation`,start,end:end>=start?end:start,
      weekdays:days,aircraft:"",tail:"",legs});
  }

  function rotationReport(result) {
    const metrics=result.metrics;
    const sample=result.sectors.filter(r=>r.rotation_date===result.sectors[0]?.rotation_date);
    const start=Math.min(...sample.map(r=>r.dep));
    const span=Math.max(...sample.map(r=>r.arr))-start;
    const summary = table(["Operating dates","Sectors","Block","Ground","Elapsed","Planned utilization"], [[
      result.days,metrics.sectors,length(metrics.block),length(metrics.ground),length(metrics.elapsed),metrics.utilization==null?"—":metrics.utilization+"%"]]);
    return summary+groupIssues(result.warnings,"notice")+(sample.length?`<h3>Timeline · ${esc(sample[0].rotation_date)}</h3>
      <p class="muted">Flight blocks and ground gaps on the UTC timeline.</p>
      ${sample.map((row,i)=>`<div class="soc-rotation-line">
        <span>${esc(number(row)+" · "+route(row))}</span>
        <div class="soc-rotation-track" aria-label="${esc(utc(row.dep)+" through "+utc(row.arr))}">
          <span class="soc-rotation-block" style="--left:${100*(row.dep-start)/span}%;--width:${100*(row.arr-row.dep)/span}%"></span>
        </div><small>${esc(utc(row.dep)+" → "+utc(row.arr))}${i?esc(" · "+row.ground+" min ground"+(row.ground<0?" · overlaps prior flight":"")+(row.dep-sample[i-1].arr>=6*3600?" · long/overnight gap":"")):""}</small></div>`).join("")}
      ${table(["Date","Sector","Departure UTC","Arrival UTC","Ground before sector"],result.sectors.map(row=>[
        esc(row.rotation_date),esc(route(row)),esc(utc(row.dep)),esc(utc(row.arr)),row.ground==null?"—":row.ground+" min"]))}`:"");
  }

  async function rotationEditor(item, seeded = null) {
    const terms = structuredClone(seeded || item?.terms || {name: "", start: date, end: afterDays(date, 13),
      weekdays: [0], aircraft: "", tail: "", legs: [{service: "", leg: 1, offset: 0, turn: 0},
        {service: "", leg: 2, offset: 0, turn: 45}]});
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
          offset: node.querySelector('[name="offset"]').value, turn: node.querySelector('[name="turn"]').value
        }))};
    };
    const draw = () => {
      body.innerHTML = `<form>
        <div class="soc-fields">
          ${field("Rotation name", "name", "text", terms.name, 'required maxlength="90"')}
          ${field("First operating date", "start", "date", terms.start, "required")}
          ${field("Last operating date", "end", "date", terms.end, "required")}
          ${select("Aircraft type", "aircraft", [["", "Any compatible type"], ...Object.keys(workspace.aircraft || {}).map(k => [k, k])], terms.aircraft)}
          ${field("Preferred registration (optional)", "tail", "text", terms.tail)}
        </div>
        <fieldset><legend>Operating days</legend><div class="soc-fields">
          ${weekdays.map((d, i) => `<label><span><input type="checkbox" name="rotDay${i}" ${terms.weekdays.includes(i) ? "checked" : ""}> ${d}</span></label>`).join("")}
        </div></fieldset>
        <div class="row soc-toolbar">${field("Find more published services", "find", "search")}${btn("find", "Find services")}</div>
        ${terms.legs.map((leg, i) => `<fieldset data-soc-rotleg><legend>Rotation sector ${i + 1}</legend><div class="soc-fields">
          ${select("Published service", "service", [["", "Select a service sector"], ...[...options.entries()].flatMap(([id,doc])=>
            doc.legs.map((sector,j)=>[`${id}:${j+1}`,`${doc.name} · ${route(sector)} · ${sector.departure || "TBD"} · ${flightDays(doc)}`]))], leg.service ? `${leg.service}:${leg.leg}` : "")}
          ${field("Service-day offset", "offset", "number", leg.offset, 'min="-2" max="7"')}
          ${field("Minimum ground minutes", "turn", "number", leg.turn, 'min="0" max="1440"')}
        </div>${i ? btn("rot-up", "Move up") : ""}${terms.legs.length > 2 ? btn("rot-remove", "Remove sector") : ""}</fieldset>`).join("")}
        <div class="row soc-toolbar">
          ${btn("rot-add", "Add sector")}
          ${btn("rot-days", "Use compatible days")}
          ${btn("rot-preview", "Validate rotation")}
          <button class="btn primary" type="submit">Save rotation</button>
          ${item && !item.terms.retired ? btn("rot-retire", "Retire rotation") : ""}
        </div><div data-soc-rotation-result aria-live="polite"></div>
      </form>`;
      const form = body.querySelector("form");
      const payload = action => ({action, id: item?.id, version: item?.version, terms: read(form)});
      const mutate = change => () => { Object.assign(terms, read(form)); change(terms.legs); draw(); };
      clickAction(form, "find", async () => {
        const found = await api(queries("", {state: "published", released:"1", q: form.elements.find.value}));
        if (!form.isConnected || !active()) return;
        Object.assign(terms, read(form));
        for (const row of found.services) options.set(row.id, row.terms);
        draw();
        toast(`${found.services.length} matching services added to the lists.`);
      });
      clickAction(form,"rot-days",()=>{
        Object.assign(terms,read(form));
        terms.weekdays=weekdays.flatMap((_,i)=>terms.legs.every(leg=> {
          const day=((i+Number(leg.offset))%7+7)%7;
          return options.get(leg.service)?.numbers[day];
        })?[i]:[]);
        draw();
      });
      clickAction(form, "rot-add", mutate(legs => { if (legs.length < 8) legs.push({service: "", leg: 1, offset: 0, turn: 30}); }));
      form.querySelectorAll("[data-soc-rotleg]").forEach((node, i) => {
        clickAction(node, "rot-up", mutate(legs => { [legs[i - 1], legs[i]] = [legs[i], legs[i - 1]]; }));
        clickAction(node, "rot-remove", mutate(legs => legs.splice(i, 1)));
      });
      clickAction(form, "rot-preview", async () => {
        const result = await write("/rotation", payload("preview"));
        if (!form.isConnected || !active()) return;
        form.querySelector("[data-soc-rotation-result]").innerHTML = rotationReport(result);
      });
      const save = async action => {
        await write("/rotation", payload(action));
        if (dlg.isConnected && active()) { dlg.close(); await view("rotations"); }
      };
      submit(form, () => save("save"));
      clickAction(form, "rot-retire", () => save("retire"));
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
          ["Conflicting",c.conflicting],["Invalid",c.invalid]].map(([key,n])=>`<span><b>${n}</b> ${key}</span>`).join("")}</div>
      ${table(["CSV row","Service","Sector and season","Result"], result.rows.map(row=>[
        row.row,esc(row.name || row.key || "—"),esc([row.origin && row.origin+" → "+row.destination,row.season?.join(" – ")].filter(Boolean).join(" · ")),
        esc({new:"Eligible",identical_draft:"Identical draft",identical_published:"Identical published definition",
          identical_retired:"Identical retired definition",duplicate_in_file:"Duplicate in file",
          modified:"Existing definition changed",conflicting:"Conflict",invalid:"Invalid"}[row.status] || row.status) +
          (row.existing ? ` <button type="button" class="btn ghost" data-soc-related="${row.existing}">Open schedule</button>`:"")
      ]))}
      ${c.skipped ? '<p>Open changed schedules and use the revision editor to apply changes.</p>' : ""}
      ${groupIssues(result.errors,"error")}`;
  }

  function showCSV(current) {
    panel.innerHTML = `<h2>Import and export</h2>
      ${can("import") && can("create") ? `
        <p>The CSV creates drafts after a successful dry run. Review and publish each draft from Schedules.</p>
        <div class="row soc-toolbar"><a class="btn ghost" href="${root}/template">Download CSV template</a>
          <label>Schedule CSV file<input type="file" accept=".csv,text/csv" data-soc-file></label></div>
        <form data-soc-import><label>CSV contents<textarea name="csv" rows="8" required></textarea></label>
          <button type="submit" class="btn ghost">Dry run</button></form>
        <div data-soc-import-result aria-live="polite"></div>` : ""}
      ${can("export") ? `<div class="row soc-toolbar"><a class="btn ghost" href="${esc(queries("/export", scheduleQuery))}">Export current schedule page</a>
        ${btn("export-filter","Export filtered schedules")}${btn("export-range","Export timetable date range")}</div>` : ""}`;
    clickAction(panel,"export-filter",()=>downloadCSV(queries("/export",{...scheduleQuery, scope:"filtered"}),"pac-filtered-schedules.csv"));
    clickAction(panel,"export-range",()=>downloadCSV(queries("/export",{...timeQuery,format:"timetable",scope:"range",after:""}),"pac-timetable.csv"));
    const form = panel.querySelector("[data-soc-import]");
    if (!form) return;
    const output = panel.querySelector("[data-soc-import-result]");
    const csv = form.elements.csv;
    csv.oninput = () => output.replaceChildren();
    const upload = panel.querySelector("[data-soc-file]");
    upload.onchange = async () => {
      const file = upload.files[0];
      if (!file) return;
      if (file.size > 256000) { toast("Choose a UTF-8 CSV up to 256 KB."); return; }
      try {
        const source = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
        if (current() && upload.files[0] === file) { csv.value = source; output.replaceChildren(); }
      } catch { if (current()) toast("This file is not a valid UTF-8 CSV."); }
    };
    submit(form, async ({csv: source}) => {
      const result = await write("/import", {action: "preview", csv: source});
      if (!current() || source !== csv.value) return;
      output.innerHTML = importReport(result) + (result.token ? btn("import-drafts", "Import drafts", "primary") : "");
      wireRelated(output);
      clickAction(output, "import-drafts", async () => {
        const applied = await write("/import", {action:"apply",csv:source,token:result.token});
        if (!current() || source !== csv.value) return;
        output.innerHTML = importReport(applied) + (applied.drafts.length ? btn("open-imported","View imported drafts") : "");
        wireRelated(output);
        clickAction(output,"open-imported",()=>{ scheduleQuery={ids:applied.drafts.map(row=>row.id).join(",")}; return view("schedules"); });
        toast(`${applied.count} drafts created · ${applied.summary.unchanged} unchanged.`);
      });
    });
  }

  async function showPolicy(current) {
    workspace = await api(root + "/workspace");
    if (!current()) return;
    const blocks = workspace.blocks;
    panel.innerHTML = `<h2>Scheduling policy</h2>
      <h3>Airport clocks</h3>
      <form class="soc-fields" data-soc-zone>
        ${field("Airport ICAO", "airport", "text", "", 'required maxlength="4"')}
        ${field("IANA time zone", "zone", "text", "", 'required placeholder="Europe/Rome"')}
        <button class="btn ghost" type="submit">Save airport clock</button>
      </form>
      <details><summary>${Object.keys(workspace.zones).length} configured airport clocks</summary>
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
      ${blocks.length ? table(["Namespace", "Numbers", "Purpose", "Customer", "", ""], blocks.map(block => [
        esc(block.namespace), esc(`${block.first}–${block.last}`), esc(block.reserved ? "Reserved" : "Allowed · " + block.parity), esc(block.customer),
        `<button class="btn ghost" type="button" data-soc-block="${block.id}">Edit block</button>`,
        `<button class="btn ghost" type="button" data-soc-delete-block="${block.id}">Remove block</button>`
      ])) : "<p>Add an allowed block to enable number suggestions.</p>"}`;
    const save = async (mode, fields) => {
      await write("/policy", {mode, epoch: workspace.epoch, ...fields});
      if (current()) await view("policy");
    };
    const blockForm = panel.querySelector("[data-soc-range]");
    submit(blockForm, fields => save("range", {...fields, reserved: fields.reserved === "reserved"}));
    submit(panel.querySelector("[data-soc-zone]"), fields => save("zone", fields));
    clickAction(blockForm, "clear", () => blockForm.reset());
    panel.querySelectorAll("[data-soc-block]").forEach(button => click(button, () => {
      const block = blocks.find(row => row.id === Number(button.dataset.socBlock));
      for (const key of ["id", "namespace", "first", "last", "label", "customer", "parity"]) blockForm.elements[key].value = block[key];
      blockForm.elements.reserved.value = block.reserved ? "reserved" : "allowed";
      blockForm.elements.namespace.focus();
    }));
    panel.querySelectorAll("[data-soc-delete-block]").forEach(button => click(button, () => {
      if (confirm("Remove this number block from future validation?")) return save("remove_range", {id: button.dataset.socDeleteBlock});
    }));
  }

  await view(selectedTab);
}
