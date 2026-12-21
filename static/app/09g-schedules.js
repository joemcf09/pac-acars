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
  let selectedTab = "schedules";
  let scheduleQuery = {};
  let timeQuery = {start: date, end: afterDays(date, 6)};
  const selected = new Map();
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
  const values = text => String(text || "").split("|").map(part => part.trim()).filter(Boolean);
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
    <nav class="staff-tabs" aria-label="Scheduling views"></nav>
    <div data-soc-panel aria-busy="true"><p role="status">Loading schedules…</p></div>
    </section>`;
  const panel = host.querySelector("[data-soc-panel]");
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
    selectedTab = section;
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
    panel.innerHTML = `<div class="row soc-toolbar">
      ${can("create") ? btn("new", "New schedule", "primary") : ""}
      ${can("edit") ? btn("bulk", "Shift selected drafts") : ""}
      ${can("publish") ? btn("publish-selected", "Preview selected drafts") : ""}
      </div>
      <form class="soc-fields" data-soc-search>
        ${field("Search", "q", "search", q.q)}
        ${field("Airport ICAO", "airport", "search", q.airport, 'maxlength="4"')}
        ${field("Existing route ID", "route", "search", q.route)}
        ${field("Service date", "date", "date", q.date)}
        ${select("Operating day", "weekday", [["", "All days"], ...weekdays.map((d, i) => [i, d])], q.weekday)}
        ${field("Aircraft type", "type", "search", q.type)}
        ${select("Division", "division", [["", "All divisions"], ...(workspace.divisions || []).map(d => [d, d])], q.division)}
        ${select("Status", "state", [["", "All statuses"], ["published", "Published"], ["retired", "Retired"], ...(can("view") ? [["draft", "Draft"]] : [])], q.state)}
        ${select("Sort by", "sort", [["name", "Service"], ["start", "Season start"], ["number", "Flight number"], ["status", "Status"]], q.sort)}
        ${select("Order", "direction", [["asc", "Ascending"], ["desc", "Descending"]], q.direction)}
        <button type="submit" class="btn ghost">Apply filters</button>
      </form>
      <p class="muted" role="status">${coverage(data.coverage)} ${data.services.length} shown.</p>
      ${data.services.length ? table(["Service", "Sectors", "Flight numbers", "Season", "Status", ""],
        data.services.map(row => [
          `${row.state === "draft" && (can("edit") || can("publish")) ? `<input type="checkbox" data-select-service="${row.id}" aria-label="Select ${esc(row.terms.name)}" ${selected.has(row.id) ? "checked" : ""}>` : ""} ${esc(row.terms.name)}`,
          esc(row.terms.legs.map(route).join(" · ")),
          esc(Object.entries(row.terms.numbers).map(([d, n]) => weekdays[d] + " " + row.terms.namespace + n).join(", ")),
          esc(row.terms.start + " – " + row.terms.end),
          esc(row.state + (row.state === "draft" && row.release_state ? " · " + row.release_state + " revision" : "")),
          `<button type="button" class="btn ghost" data-soc-service="${row.id}">Inspect</button>`
        ])) : '<p>No schedules match the current filters.</p>'}
      <div class="row soc-toolbar">${data.page > 1 ? btn("previous", "Previous page") : ""}${data.more ? btn("next", "Next page") : ""}</div>`;
    submit(panel.querySelector("[data-soc-search]"), filters => {
      scheduleQuery = filters;
      selected.clear();
      return view("schedules");
    });
    panel.querySelectorAll("[data-select-service]").forEach(input => {
      input.onchange = () => {
        const row = data.services.find(item => item.id === input.dataset.selectService);
        if (input.checked && selected.size >= 25) { input.checked = false; toast("Select no more than 25 drafts."); return; }
        if (input.checked) selected.set(row.id, {id: row.id, version: row.version});
        else selected.delete(row.id);
      };
    });
    panel.querySelectorAll("[data-soc-service]").forEach(button => click(button, async () => {
      const result = await api(root + "/service/" + button.dataset.socService);
      if (current()) inspect(result);
    }));
    clickAction(panel, "new", () => editor(null));
    clickAction(panel, "bulk", () => {
      if (!selected.size) throw new Error("Select one or more saved drafts.");
      const days = prompt("Shift the selected drafts by how many days? Use a negative value to move earlier.", "7");
      if (days !== null) return write("/edits", {selection: [...selected.values()], days}).then(() => {
        selected.clear(); return view("schedules");
      });
    });
    clickAction(panel, "publish-selected", () => {
      if (!selected.size) throw new Error("Select the drafts to publish.");
      publication([...selected.values()], "publish");
    });
    clickAction(panel, "previous", () => { scheduleQuery.page = data.page - 1; return view("schedules"); });
    clickAction(panel, "next", () => { scheduleQuery.page = data.page + 1; return view("schedules"); });
  }

  function sectorTable(rows, includeService = false) {
    return table(["Flight", "Sector", "Departure UTC", "Arrival UTC", "Origin and destination local", "Status"],
      rows.map(row => [
        esc(number(row)), esc(route(row)) + (includeService ? `<br><small>${esc(row.service_day)} · Sector ${row.leg}</small>` : ""),
        esc(utc(row.dep)), esc(utc(row.arr)), `${esc(row.dep_local || "Origin local unavailable")}<br>${esc(row.arr_local || "Destination local unavailable")}`,
        esc(row.state || "projected")
      ]));
  }

  async function showTimetable(current) {
    const data = await api(queries("/timetable", timeQuery));
    if (!current()) return;
    panel.innerHTML = `<form class="soc-fields" data-soc-times>
      ${field("From (UTC date)", "start", "date", data.start, "required")}
      ${field("Through (UTC date)", "end", "date", data.end, "required")}
      ${field("Origin ICAO", "origin", "search", timeQuery.origin, 'maxlength="4"')}
      ${field("Destination ICAO", "destination", "search", timeQuery.destination, 'maxlength="4"')}
      ${field("Flight number", "number", "search", timeQuery.number)}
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
    host.querySelector(".soc-dialog")?.close();
    const node = document.createElement("dialog");
    node.className = "soc-dialog";
    node.innerHTML = `<div class="profile-bar"><h2>${esc(title)}</h2>${btn("close", "Close")}</div><div class="soc-dialog-body"></div>`;
    node.addEventListener("close", () => node.remove(), {once: true});
    host.append(node);
    clickAction(node, "close", () => node.close());
    node.showModal();
    return node;
  }

  function inspect(item) {
    const latest = item.revisions[0];
    const terms = item.draft || latest.terms;
    const dlg = dialog(terms.name);
    const body = dlg.querySelector(".soc-dialog-body");
    body.innerHTML = `<p>${esc(terms.start + " – " + terms.end)} · ${terms.basis === "utc" ? "UTC entry" : "Airport-local entry"}</p>
        ${table(["Sector", "Departure", "Block minutes", "Types and divisions", "Legacy route"], terms.legs.map(leg => [
          esc(route(leg)), esc(leg.departure + " · day " + leg.offset), leg.block, esc([...leg.types, ...leg.divisions].join(", ")), esc(leg.route || "Standalone")
        ]))}
        <div class="row soc-toolbar">
          ${can("edit") ? btn("edit", item.draft ? "Edit draft" : "Create revision draft") : ""}
          ${can("create") ? btn("copy", "Copy") + btn("reverse", "Reverse") + btn("season", "Seasonal clone") : ""}
          ${can("edit") && item.draft ? btn("validate", "Validate draft") : ""}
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
    for (const mode of ["copy", "reverse", "season"]) {
      clickAction(body, mode, async () => {
        const days = mode === "season" ? prompt("Shift the season by how many days?", "364") : undefined;
        if (days === null) return;
        const created = await write("/copy", {selection, mode, days});
        const copy = await api(root + "/service/" + created.id);
        if (dlg.isConnected && active()) editor(copy);
      });
    }
    clickAction(body, "validate", async () => {
      const result = await write("/validate", {selection, effective: date, action: "publish"});
      if (dlg.isConnected && active()) body.querySelector("[data-soc-validation]").innerHTML = previewResult(result);
    });
    for (const mode of ["publish", "retire", "restore"]) {
      clickAction(body, mode, () => publication(selection, mode, terms.start));
    }
    clickAction(body, "show-in-timetable", () => {
      dlg.close();
      timeQuery = {start: terms.start, end: afterDays(terms.start, 6), service: item.id};
      return view("timetable");
    });
  }

  function blankLeg() {
    return {origin: "", destination: "", route: "", departure: "12:00", offset: 0,
            block: 90, turn: 0, types: [], divisions: []};
  }

  function blankService() {
    return {name: "", basis: "local", start: date, end: afterDays(date, 27), namespace: "PAC",
            customer: "", numbers: {}, legs: [blankLeg()], exceptions: [], suspensions: []};
  }

  function editor(item) {
    const newDraft = !item;
    const doc = structuredClone(item?.draft || item?.revisions[0]?.terms || blankService());
    const frozen = !!item?.revisions.length;
    const dlg = dialog(newDraft ? "New schedule" : "Schedule editor");
    const body = dlg.querySelector(".soc-dialog-body");
    const legHTML = (leg, i) => `<fieldset data-soc-leg><legend>Sector ${i + 1}</legend><div class="soc-fields">
      ${field("Origin ICAO", "origin", "text", leg.origin, 'required maxlength="4"' + (frozen ? " readonly" : ""))}
      ${field("Destination ICAO", "destination", "text", leg.destination, 'required maxlength="4"' + (frozen ? " readonly" : ""))}
      ${field("Existing route ID (optional)", "route", "text", leg.route)}
      ${field("Departure time", "departure", "time", leg.departure, "required")}
      ${field("Day offset from first sector", "offset", "number", leg.offset, i ? 'min="-2" max="7"' : "readonly")}
      ${field("Block minutes", "block", "number", leg.block, 'required min="1" max="1440"')}
      ${field("Minimum ground time before sector", "turn", "number", leg.turn, 'min="0" max="1440"')}
      <label>Aircraft types<select name="types" multiple>${Object.entries(workspace.aircraft || {}).map(([k, v]) =>
        `<option value="${esc(k)}" ${leg.types.includes(k) ? "selected" : ""}>${esc(k + " · " + v)}</option>`).join("")}</select></label>
      <label>Divisions<select name="divisions" multiple>${(workspace.divisions || []).map(k =>
        `<option value="${esc(k)}" ${leg.divisions.includes(k) ? "selected" : ""}>${esc(k)}</option>`).join("")}</select></label>
      </div>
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
      return {name: params.name, namespace: params.namespace, customer: params.customer, basis: frozen ? doc.basis : params.basis,
        start: params.start, end: params.end, legs,
        numbers: Object.fromEntries(weekdays.map((_, i) => [i, params["day" + i]]).filter(([, n]) => n)),
        exceptions: [...exceptions.values()], suspensions: [...form.querySelectorAll("[data-soc-suspension]")].map(row => ({
          start: row.querySelector('[name="suspensionStart"]').value, end: row.querySelector('[name="suspensionEnd"]').value
        }))};
    }

    function draw() {
      const exRows = doc.exceptions.flatMap(ex => ex.action === "skip" ? [{...ex, sector: 1}]
        : ex.timings.map(t => ({date: ex.date, action: ex.action, ...t})));
      body.innerHTML = `<form>
        <div class="soc-fields">
          ${field("Service name", "name", "text", doc.name, 'required maxlength="90"')}
          ${field("Operating namespace", "namespace", "text", doc.namespace, 'required maxlength="8"')}
          ${field("Customer (optional)", "customer", "text", doc.customer, 'maxlength="45"')}
          ${field("Season starts", "start", "date", doc.start, "required")}
          ${field("Season ends", "end", "date", doc.end, "required")}
          ${frozen ? `<p>Published clock basis is ${doc.basis === "utc" ? "UTC" : "airport-local"}.</p>` :
              select("Departure clock basis", "basis", [["local", "Airport-local"], ["utc", "UTC"]], doc.basis)}
        </div>
        <fieldset><legend>Operating day and flight number</legend>
          <p class="muted">Leave the number empty on days this service does not operate.</p>
          <div class="soc-fields">${weekdays.map((day, i) => field(day, "day" + i, "number", doc.numbers[i], 'min="1" max="999999"')).join("")}</div>
          ${item?.draft && can("edit") ? `<div class="soc-fields">
            ${select("Suggest a number for", "suggestDay", weekdays.map((d, i) => [i, d]))}
            ${select("Outbound parity", "parity", [["any", "Any"], ["odd", "Odd"], ["even", "Even"]])}
            ${btn("suggest", "Preview number suggestion")}</div><p data-soc-suggestion role="status"></p>` : ""}
        </fieldset>
        ${doc.legs.map(legHTML).join("")}${!frozen ? btn("add-leg", "Add sector") : ""}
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
        <button class="btn primary" type="submit">Save draft</button>
        <p role="alert" data-soc-form-error></p>
        </form>`;
      const form = body.querySelector("form");
      const update = mutate => () => { Object.assign(doc, read(form)); mutate(doc); draw(); };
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
        node.remove(); Object.assign(doc, read(form)); draw();
      }));
      clickAction(form, "add-suspension", update(data => {
        if (data.suspensions.length < 25) data.suspensions.push({start: data.start, end: data.start});
      }));
      form.querySelectorAll("[data-soc-suspension]").forEach(node => clickAction(node, "remove-suspension", () => {
        node.remove(); Object.assign(doc, read(form)); draw();
      }));
      clickAction(form, "suggest", async () => {
        const pick = rowData(form);
        const result = await write("/numbers", {selection: [{id: item.id, version: item.version}],
                                                weekday: Number(pick.suggestDay), parity: pick.parity});
        if (!form.isConnected || !active()) return;
        const out = form.querySelector("[data-soc-suggestion]");
        if (result.errors) { out.textContent = result.errors.map(r => r.message).join(" "); return; }
        out.textContent = `Suggested ${result.namespace}${result.number}${result.return_number ? ` · return candidate ${result.namespace}${result.return_number}` : ""}`;
        const use = document.createElement("button"); use.type = "button"; use.className = "btn ghost"; use.textContent = "Use number";
        out.append(" ", use);
        click(use, () => { form.elements["day" + result.weekday].value = result.number; });
      });
      submit(form, async () => {
        const terms = read(form);
        try {
          const result = newDraft ? await write("/drafts", {terms}) :
            await write("/edits", {terms, selection: [{id: item.id, version: item.version}]});
          const saved = await api(root + "/service/" + (result.id || item.id));
          if (dlg.isConnected && active()) {
            await view("schedules");
            if (active()) inspect(saved);
          }
        } catch (error) {
          if (form.isConnected && active()) form.querySelector("[data-soc-form-error]").textContent = error.message;
        }
      });
    }
    draw();
  }

  function previewResult(result) {
    const changes = result.counts;
    return `<p role="status">${result.total} projected sectors · ${changes.add} additions · ${changes.revise} revisions ·
      ${changes.withdraw} withdrawals · ${changes.reinstate} reinstatements · ${changes.protected} protected changes.</p>
      ${messages(result.errors, "error")}${messages(result.warnings, "notice")}
      ${result.sample.length ? `<h3>Changes within timetable coverage</h3>${table(["Change", "Sector", "Before", "After"], result.sample.map(row => [
        esc(row.action), esc(route(row.after)), row.before ? esc(utc(row.before.dep)) : "—",
        row.after.state === "withdrawn" ? "Withdrawn" : esc(utc(row.after.dep))
      ]))}` : ""}
      ${result.projected.length ? `<h3>Projected dated sectors</h3>${sectorTable(result.projected.map(row => ({...row, state: "projected"})), true)}` : ""}`;
  }

  function publication(selection, action, start = date) {
    const dlg = dialog({publish: "Publication preview", retire: "Withdrawal preview", restore: "Reinstatement preview"}[action]);
    const body = dlg.querySelector(".soc-dialog-body");
    body.innerHTML = `<form class="soc-fields">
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
      clickAction(preview, "commit", async () => {
        await write(action === "retire" ? "/withdraw" : "/publish", {...cmd, token: result.token});
        if (dlg.isConnected && active()) {
          dlg.close(); selected.clear();
          await view("schedules");
        }
      });
    });
  }

  async function showRotations(current) {
    const data = await api(root + "/rotations");
    if (!current()) return;
    panel.innerHTML = `${can("edit") ? btn("new-rotation", "New rotation", "primary") : ""}
      <p class="muted">A preferred tail is a planning hint. Actual bookings reserve aircraft.</p>
      ${data.rotations.length ? table(["Rotation", "Effective dates", "Type", "Preferred tail", "Status", ""], data.rotations.map((row, i) => [
          esc(row.terms.name), esc(row.terms.start + " – " + row.terms.end), esc(row.terms.aircraft),
          esc(row.terms.tail || ""), row.terms.retired ? "Retired" : "Planned",
          can("edit") ? `<button class="btn ghost" type="button" data-soc-rotation="${i}">Inspect plan</button>` :
            esc(row.terms.legs.length + " sectors")
        ])) : "<p>No planned rotations.</p>"}`;
    clickAction(panel, "new-rotation", () => rotationEditor(null));
    panel.querySelectorAll("[data-soc-rotation]").forEach(button => click(
      button, () => rotationEditor(data.rotations[Number(button.dataset.socRotation)])));
  }

  async function rotationEditor(item) {
    const terms = structuredClone(item?.terms || {name: "", start: date, end: afterDays(date, 13),
      weekdays: [0], aircraft: "", tail: "", legs: [{service: "", leg: 1, offset: 0, turn: 0},
        {service: "", leg: 2, offset: 0, turn: 45}]});
    const dlg = dialog("Rotation plan");
    const body = dlg.querySelector(".soc-dialog-body");
    const recent = await api(queries("", {state: "published"}));
    if (!dlg.isConnected || !active()) return;
    const options = new Map(recent.services.map(row => [row.id, row.terms.name]));
    for (const leg of terms.legs) {
      if (leg.service && !options.has(leg.service)) {
        const row = await api(root + "/service/" + leg.service);
        options.set(leg.service, row.revisions[0].terms.name);
      }
    }
    if (!dlg.isConnected || !active()) return;
    const read = form => {
      const fields = rowData(form);
      return {name: fields.name, start: fields.start, end: fields.end, aircraft: fields.aircraft, tail: fields.tail,
        weekdays: weekdays.flatMap((_, i) => fields["rotDay" + i] ? [i] : []),
        legs: [...form.querySelectorAll("[data-soc-rotleg]")].map(node => ({
          service: node.querySelector('[name="service"]').value, leg: node.querySelector('[name="leg"]').value,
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
          ${select("Published service", "service", [["", "Select a service"], ...options.entries()], leg.service)}
          ${field("Sector number in service", "leg", "number", leg.leg, 'min="1" max="8"')}
          ${field("Service-day offset", "offset", "number", leg.offset, 'min="-2" max="7"')}
          ${field("Minimum ground minutes", "turn", "number", leg.turn, 'min="0" max="1440"')}
        </div>${i ? btn("rot-up", "Move up") : ""}${terms.legs.length > 2 ? btn("rot-remove", "Remove sector") : ""}</fieldset>`).join("")}
        <div class="row soc-toolbar">
          ${btn("rot-add", "Add sector")}
          ${btn("rot-preview", "Validate rotation")}
          <button class="btn primary" type="submit">Save rotation</button>
          ${item && !item.terms.retired ? btn("rot-retire", "Retire rotation") : ""}
        </div><div data-soc-rotation-result aria-live="polite"></div>
      </form>`;
      const form = body.querySelector("form");
      const payload = action => ({action, id: item?.id, version: item?.version, terms: read(form)});
      const mutate = change => () => { Object.assign(terms, read(form)); change(terms.legs); draw(); };
      clickAction(form, "find", async () => {
        const found = await api(queries("", {state: "published", q: form.elements.find.value}));
        if (!form.isConnected || !active()) return;
        Object.assign(terms, read(form));
        for (const row of found.services) options.set(row.id, row.terms.name);
        draw();
        toast(`${found.services.length} matching services added to the lists.`);
      });
      clickAction(form, "rot-add", mutate(legs => { if (legs.length < 8) legs.push({service: "", leg: 1, offset: 0, turn: 30}); }));
      form.querySelectorAll("[data-soc-rotleg]").forEach((node, i) => {
        clickAction(node, "rot-up", mutate(legs => { [legs[i - 1], legs[i]] = [legs[i], legs[i - 1]]; }));
        clickAction(node, "rot-remove", mutate(legs => legs.splice(i, 1)));
      });
      clickAction(form, "rot-preview", async () => {
        const result = await write("/rotation", payload("preview"));
        if (!form.isConnected || !active()) return;
        form.querySelector("[data-soc-rotation-result]").innerHTML = `
          <p>${result.days} operating dates with dated sectors.</p>${messages(result.warnings, "notice")}
          ${result.sectors.length ? table(["Date", "Sector", "Departure UTC", "Arrival UTC", "Ground before sector"],
            result.sectors.map(row => [esc(row.rotation_date), esc(route(row)), esc(utc(row.dep)),
              esc(utc(row.arr)), row.ground == null ? "—" : row.ground + " min"])) : ""}`;
      });
      const save = async action => {
        await write("/rotation", payload(action));
        if (dlg.isConnected && active()) { dlg.close(); await view("rotations"); }
      };
      submit(form, () => save("save"));
      clickAction(form, "rot-retire", () => save("retire"));
    };
    draw();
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
      ${can("export") ? `<p><a class="btn ghost" href="${esc(queries("/export", scheduleQuery))}">Export current schedule page</a>
        <a class="btn ghost" href="${esc(queries("/export", {...timeQuery, format: "timetable"}))}">Export current timetable page</a></p>` : ""}`;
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
      output.innerHTML = `<p>${result.count} candidate drafts.</p>${messages(result.errors, "error")}
        ${messages(result.services, "muted")}${result.token ? btn("import-drafts", "Import drafts", "primary") : ""}`;
      clickAction(output, "import-drafts", async () => {
        const applied = await write("/import", {action: "apply", csv: source, token: result.token});
        if (current()) { toast(`${applied.count} drafts imported.`); scheduleQuery = {state: "draft"}; await view("schedules"); }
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
