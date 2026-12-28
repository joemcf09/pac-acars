const maintenanceApi = "/api/staff/mx";
let maintenanceConfirmation;
const canMaintain = key => !!S.me?.staff_ceo || hasRoleGrant("fleet.mx." + key);
const mxDate = value => value == null ? "—" : aviation.stamp(value);
const mxNumber = value => value == null ? "—" : new Intl.NumberFormat(undefined, {maximumFractionDigits: 1}).format(value);
const mxState = value => value.replaceAll("_", " ").replace(/^./, ch => ch.toUpperCase());
const mxBtn = (label, attr = "") => `<button type="button" class="btn ghost small" ${attr}>${label}</button>`;
const mxInput = (name, value = "", type = "text") => `<input name="${esc(name)}" type="${type}" value="${esc(String(value ?? ""))}" ${type === "number" ? 'step="any" min="0"' : ""}>`;
const mxField = (label, control) => `<label class="mx-field"><span>${esc(label)}</span>${control}</label>`;
const mxBox = (name, value) => `<input name="${esc(name)}" type="checkbox" ${value ? "checked" : ""}>`;
const mxSelect = (name, options, value, label) => `<select name="${name}"${label ? ` aria-label="${esc(label)}"` : ""}>${options.map(([key, label]) =>
  `<option value="${esc(key)}" ${key === value ? "selected" : ""}>${esc(label)}</option>`).join("")}</select>`;
const mxTable = (columns, rows, empty) => rows.length ? `<div class="table-wrap"><table class="fin-table mx-table">
  <thead><tr>${columns.map(label => `<th scope="col">${esc(label)}</th>`).join("")}</tr></thead>
  <tbody>${rows.map(row => "<tr>" + row.map(field => `<td>${field}</td>`).join("") + "</tr>").join("")}</tbody></table></div>`
  : `<p class="muted">${esc(empty)}</p>`;

function mxPager(host, data, render) {
  if (data.total <= data.per_page) return;
  const nav = document.createElement("div");
  nav.className = "row mx-toolbar";
  nav.innerHTML = `${mxBtn("Previous", `data-mx-prev ${data.page <= 1 ? "disabled" : ""}`)}
    <span>Page ${data.page} of ${Math.ceil(data.total / data.per_page)}</span>
    ${mxBtn("Next", `data-mx-next ${data.page * data.per_page >= data.total ? "disabled" : ""}`)}`;
  host.appendChild(nav);
  nav.querySelector("[data-mx-prev]").onclick = () => render(data.page - 1);
  nav.querySelector("[data-mx-next]").onclick = () => render(data.page + 1);
}

function mxError(host, err) {
  host.innerHTML = `<p class="notice err" role="alert">${esc(err.message)}</p>`;
}

async function mxPost(path, body) {
  return api(maintenanceApi + path, {method: "POST", body,
    headers: {"Content-Type": "application/json", "X-Maintenance-Confirmation": maintenanceConfirmation}});
}

function mxForm(form, action) {
  form.onsubmit = async event => {
    event.preventDefault();
    const feedback = form.querySelector("[role=alert]");
    const submit = form.querySelector("button[type=submit]");
    submit.disabled = true;
    feedback.textContent = "";
    try { await action(new FormData(form)); }
    catch (error) { feedback.textContent = error.message; }
    finally { submit.disabled = false; }
  };
}

function mxSubmit(label) {
  return `<div class="row mx-toolbar"><button type="submit" class="btn small">${label}</button>
    <span role="alert" class="mx-error"></span></div>`;
}

function mxWindow(title, markup) {
  let dlg = $("#mxDialog");
  if (!dlg) {
    dlg = document.createElement("dialog");
    dlg.id = "mxDialog";
    dlg.className = "mx-dialog";
    document.body.appendChild(dlg);
  }
  dlg.innerHTML = `<header class="staff-page-bar"><h2>${esc(title)}</h2>${mxBtn("Close", "data-mx-close")}</header>${markup}`;
  dlg.querySelector("[data-mx-close]").onclick = () => dlg.close();
  if (!dlg.open) dlg.showModal();
  return dlg;
}

function mxCheckRows(frame) {
  return frame.checks.map(check => [
    `<b>${esc(check.name)}</b><br><small>${esc(check.description)}</small>`,
    `<span class="tag ${["Due", "Overdue"].includes(check.status) ? "red" : check.status === "Approaching due" ? "amber" : "grey"}">${esc(check.status)}</span>
     ${check.order ? `<br><small>${mxState(check.order.state)} · ${esc(check.order.id)}</small>` : ""}`,
    `${mxNumber(check.hours_left)} h<br>${mxNumber(check.cycles_left)} cycles`,
    `${mxDate(check.calendar_due)}<br><small>${check.calendar_left_days == null ? "" : `${mxNumber(check.calendar_left_days)} days left`}</small>`,
    check.forecast_due == null ? "Unavailable" : `${mxDate(check.forecast_due)}<br><small>${check.forecast_basis === "Calendar"
      ? check.basis === "simulated initialization" ? "Calendar from simulated baseline" : "Calendar limit"
      : check.forecast_basis === "Limit reached" ? "Utilization limit reached"
      : `Estimated from recent ${esc(check.forecast_basis.toLowerCase())}`}</small>`,
    check.last_completed ? mxDate(check.last_completed) : esc(check.basis)
  ]);
}

async function mxAirframe(asset, label, page = 1) {
  const dlg = mxWindow(label + " maintenance", '<p role="status">Loading aircraft maintenance…</p>');
  try {
    const data = await api(maintenanceApi + "/aircraft/" + encodeURIComponent(asset) + "?page=" + page);
    if (!dlg.open || dlg.querySelector("h2").textContent !== label + " maintenance") return;
    const frame = data.aircraft;
    const table = mxTable(["Check", "Status", "Remaining", "Calendar due", "Forecast", "Last completion / basis"],
      frame ? mxCheckRows(frame) : [], "No applicable checks.");
    const history = mxTable(["Recorded", "Event", "Registration", "Recorded by", "Scope / reason"], data.history.map(e => [
      mxDate(e.recorded), esc(mxState(e.kind)), esc(e.registration || "—"), esc(e.actor),
      `${esc((e.data.completed_checks || e.data.checks || []).join(", "))} ${esc(e.data.order || "")}
        ${esc(e.data.reason || e.data.approval_notes || e.data.notes || "")}
        ${e.data.facility ? "<br>" + esc(e.data.facility) : ""}`]), "No recorded maintenance events.");
    const content = document.createElement("section");
    content.innerHTML = `${frame ? `<p><b>${esc(frame.program)} · revision ${frame.program_revision}</b> ·
      ${esc(frame.type)} at ${esc(frame.location)} · ${mxNumber(frame.hours)} h / ${mxNumber(frame.cycles)} cycles</p>
      ${frame.restrictions.length ? `<p class="notice">${esc(frame.restrictions.join(" "))}</p>` : ""}
      ${table}<h3>Open defects</h3>${frame.defects.length ? `<ul>${frame.defects.map(d =>
        `<li>ATA ${d.ata} · ${esc(d.description)} · ${esc(d.severity)}${d.due ? " · " + mxDate(d.due) : ""}</li>`).join("")}</ul>` : "<p>None</p>"}
      ${canMaintain("adjust") ? `<details><summary>Adjust check counters</summary><form class="mx-adjust mx-form">
        ${mxField("Check", mxSelect("check", frame.checks.map(c => [c.code, c.name])))}
        ${mxField("Hours since baseline", mxInput("hours", 0, "number"))}
        ${mxField("Cycles since baseline", mxInput("cycles", 0, "number"))}
        ${mxField("Calendar days since baseline", mxInput("days", 0, "number"))}
        ${mxField("Reason", '<textarea name="reason" required maxlength="500"></textarea>')}
        ${mxSubmit("Record adjustment")}</form></details>` : ""}` : "<p>Archived aircraft</p>"}
      <h3>Maintenance history</h3>${history}`;
    dlg.querySelector("[role=status]").replaceWith(content);
    mxPager(content, {page, total: data.history_count, per_page: 25}, target => mxAirframe(asset, label, target));
    const form = content.querySelector(".mx-adjust");
    if (form) mxForm(form, async fd => {
      await mxPost("/aircraft/" + encodeURIComponent(asset) + "/adjust", {check: fd.get("check"),
        hours: Number(fd.get("hours")), cycles: Number(fd.get("cycles")), days: Number(fd.get("days")), reason: fd.get("reason")});
      await mxAirframe(asset, label);
    });
  } catch (error) {
    if (dlg.querySelector("[role=status]")) dlg.querySelector("[role=status]").textContent = error.message;
  }
}

async function staffMaintenanceControl(host = $("#staffBody"), page = 1, query = "", horizon = 30) {
  host.classList.add("staff-fleet-page");
  host.innerHTML = '<p role="status">Loading Maintenance Control…</p>';
  const pending = host.firstElementChild;
  try {
    const [data, archive] = await Promise.all([api(maintenanceApi + `?page=${page}&q=${encodeURIComponent(query)}`),
      query ? api(maintenanceApi + "/history?q=" + encodeURIComponent(query)) : Promise.resolve({aircraft: []})]);
    if (!pending.isConnected) return;
    maintenanceConfirmation = data.confirmation;
    const soon = check => check.status !== "Current" || check.forecast_due != null && check.forecast_due <= data.as_of + horizon * 86400;
    const rows = data.aircraft.map(frame => [
      `<button type="button" class="btn ghost small" data-mx-tail="${esc(frame.asset_id)}" data-label="${esc(frame.reg)}">${esc(frame.reg)}</button>
       <br><small>${esc(frame.type)} · ${esc(frame.location)}</small>`,
      `${fleetTag(frame.status, frame.restrictions.length ? "amber" : frame.status === "Available" ? "green" : "grey")}
       ${frame.restrictions.length ? `<small class="fleet-meta fleet-mx-restriction">${esc(frame.restrictions.join(" "))}</small>` : ""}`,
      frame.checks.filter(soon).map(c => `<b>${esc(c.name)}</b> · ${esc(c.status)}${c.forecast_due ? " · " + mxDate(c.forecast_due) : ""}`).join("<br>") || "—",
      esc(String(frame.defects.length)), mxDate(frame.estimated_return)
    ]);
    for (const tail of archive.aircraft) rows.push([
      `<button type="button" class="btn ghost small" data-mx-tail="${esc(tail.asset_id)}" data-label="${esc(tail.reg)}">${esc(tail.reg)}</button>`,
      "Archived", "—", "—", "—"]);
    const stats = [
      [data.aircraft.filter(f => f.status === "Available").length, "Available"],
      [data.aircraft.filter(f => f.restrictions.length).length, "Maintenance restrictions"],
      [data.aircraft.filter(f => f.checks.some(soon)).length, "Upcoming or due"],
      [data.aircraft.filter(f => ["Heavy check", "MX work order"].includes(f.physical_status)).length, "In maintenance"],
      [data.aircraft.reduce((n, f) => n + f.defects.length, 0), "Open defects"]
    ];
    host.innerHTML = `<div class="staff-page-bar fleet-toolbar"><h2>Maintenance Control</h2>
      <span class="tag ${data.enabled ? "green" : "grey"}">${data.enabled ? "Enforcement active" : "Legacy enforcement"}</span></div>
      <div class="mx-summary" aria-label="Aircraft on this page">${stats.map(([number, label]) =>
        `<div class="panel"><strong>${number}</strong><span>${label}</span></div>`).join("")}</div>
      <form class="fleet-toolbar mx-toolbar"><label>Aircraft <input type="search" name="q" value="${esc(query)}" placeholder="Registration, type or airport"></label>
      <label>Forecast ${mxSelect("horizon", [7, 30, 90].map(n => [String(n), n + " days"]), String(horizon))}</label>
      <button class="btn ghost small" type="submit">Apply</button></form>
      ${mxTable(["Aircraft", "Availability", "Upcoming checks", "Open defects", "Estimated return"], rows, "No aircraft match this search.")}`;
    host.querySelector("form").onsubmit = event => {
      event.preventDefault();
      const fd = new FormData(event.currentTarget);
      staffMaintenanceControl(host, 1, fd.get("q"), Number(fd.get("horizon")));
    };
    host.querySelectorAll("[data-mx-tail]").forEach(btn => btn.onclick = () => mxAirframe(btn.dataset.mxTail, btn.dataset.label));
    mxPager(host, data, target => staffMaintenanceControl(host, target, query, horizon));
  } catch (error) { if (pending.isConnected) mxError(host, error); }
}

async function staffMaintenancePlanning(host = $("#staffBody"), page = 1, closed = false) {
  host.classList.add("staff-fleet-page");
  host.innerHTML = '<p role="status">Loading Maintenance Planning…</p>';
  const pending = host.firstElementChild;
  try {
    const [control, data] = await Promise.all([api(maintenanceApi), api(maintenanceApi + `/planning?page=${page}&closed=${closed ? 1 : 0}`)]);
    if (!pending.isConnected) return;
    maintenanceConfirmation = control.confirmation;
    const refresh = () => staffMaintenancePlanning(host, page, closed);
    const total = data.orders.reduce((n, order) => n + (order.downtime_hours || 0), 0);
    const upcoming = control.aircraft.flatMap(frame => frame.checks.filter(c => c.code !== "UNSCHEDULED" &&
      (c.status !== "Current" || c.forecast_due != null && c.forecast_due <= control.as_of + 90 * 86400))
      .map(c => [esc(frame.reg), esc(c.name), esc(c.status), mxDate(c.forecast_due), esc(c.order?.id || "Unplanned")]));
    const rows = data.orders.map(order => [
      `<b>${esc(order.registration)}</b><br><small>${esc(order.id)} · ${esc(order.check_code)}</small>`,
      `${esc(order.facility)}<br><small>${esc(order.provider)} · ${esc(order.airport)}</small>`,
      `<b>${esc(mxState(order.display_status))}</b>${order.slot_expired ? "<br><small>Reschedule expired slot</small>" : ""}
        ${order.capacity_conflict ? '<br><span class="tag amber">Bay conflict</span>' : ""}
        ${order.overrun ? '<br><span class="tag amber">Past return estimate</span>' : ""}
        ${order.location && order.location !== order.airport && !closed ? "<br><small>Position from " + esc(order.location) + "</small>" : ""}`,
      `${mxDate(order.starts)}<br><small>Return ${mxDate(order.completed || order.ends)}</small>`,
      `${order.estimate_usd == null ? "—" : money(order.estimate_usd)}`,
      order.commitments.length ? esc(order.commitments.join(" · ")) : "—",
      mxBtn("Open", `data-mx-order="${esc(order.id)}"`)
    ]);
    host.innerHTML = `<div class="staff-page-bar fleet-toolbar"><h2>Maintenance Planning</h2>
       <div class="staff-actions">${mxBtn(closed ? "Active visits" : "Completed and cancelled", "data-mx-toggle")}
       ${canMaintain("work") ? mxBtn("Plan maintenance", "data-mx-new") : ""}</div></div>
       <p class="muted">${mxNumber(total)} estimated downtime hours across visits on this page. All dates use UTC.</p>
       ${mxTable(["Aircraft", "Facility", "Status", "Induction / return", "Estimated cost", "Commitments", ""], rows, "No maintenance visits.")}
       <details><summary>Upcoming checks within 90 days</summary>${mxTable(["Aircraft", "Check", "Status", "Forecast", "Work order"],
         upcoming, "No upcoming checks on the current fleet page.")}</details>
       <h3>Facility capacity</h3>${mxTable(["Facility", "Occupied", "Available now", "Next 1-hour opening"], data.facilities.map(f => [
         `${esc(f.name)} · ${esc(f.airport)}${!f.active || !f.provider.active ? " · Inactive" : ""}`, String(f.occupied),
         `${f.available_bays} / ${f.bays}`, mxDate(f.next_opening)]), "No facilities configured.")}`;
    host.querySelector("[data-mx-toggle]").onclick = () => staffMaintenancePlanning(host, 1, !closed);
    if (canMaintain("work")) host.querySelector("[data-mx-new]").onclick = () => mxRecommend(control.aircraft, refresh);
    host.querySelectorAll("[data-mx-order]").forEach(button => button.onclick = () =>
      mxOrder(data.orders.find(order => order.id === button.dataset.mxOrder), refresh));
    mxPager(host, data, target => staffMaintenancePlanning(host, target, closed));
  } catch (error) { if (pending.isConnected) mxError(host, error); }
}

function mxRecommend(frames, refresh) {
  const dlg = mxWindow("Plan maintenance", `<form class="mx-form">
    ${mxField("Aircraft registration", '<input name="reg" required maxlength="10" placeholder="Enter a fleet registration">')}
    ${mxField("Check", mxSelect("check", [["", "Choose a requirement"], ...["LINE", "A", "B", "C", "D", "UNSCHEDULED"].map(c => [c, c])]))}
    ${mxSubmit("Compare facilities")}</form><div data-mx-comparison></div>`);
  mxForm(dlg.querySelector("form"), async fd => {
    const reg = fd.get("reg").trim().toUpperCase(), code = fd.get("check");
    const frame = frames.find(f => f.reg === reg) || (await api(maintenanceApi + "?q=" + encodeURIComponent(reg))).aircraft.find(f => f.reg === reg);
    if (!frame || !code) throw new Error("Choose an aircraft and a check.");
    const data = await api(maintenanceApi + `/recommend?asset=${encodeURIComponent(frame.asset_id)}&check=${encodeURIComponent(code)}`);
    const eligible = data.recommendations.filter(option => option.eligible);
    const comparison = dlg.querySelector("[data-mx-comparison]");
    comparison.innerHTML = `<h3>Facility comparison</h3>
      ${data.commitments.length ? `<p class="notice">${esc(data.commitments.join(" · "))}</p>` : ""}
      ${mxTable(["Facility", "Positioning", "Next opening", "Downtime", "Estimated cost", "Eligibility"], data.recommendations.map(r => [
        `<b>${esc(r.facility)}</b><br><small>${esc(r.airport)} · ${esc(r.provider)}</small>`,
        r.route ? `${r.route.distance_nm} NM · ${mxNumber(r.route.positioning_hours)} h` : "—", mxDate(r.opening),
        mxNumber(r.downtime_hours) + " h", r.estimate_usd == null ? "—" : money(r.estimate_usd), esc(r.exclusion || "Eligible")
      ]), "No facilities configured.")}
      ${eligible.length ? `<form class="mx-form">
        ${mxField("Facility", mxSelect("facility", eligible.map(f => [f.facility_id, f.facility])))}
        ${frame.defects.length ? `<fieldset><legend>Associated defects</legend>${frame.defects.map(d =>
          `<label><input name="defect" type="checkbox" value="${d.id}"> ATA ${d.ata} · ${esc(d.description)}</label>`).join("")}</fieldset>` : ""}
        ${mxField("Work notes", '<textarea name="notes" maxlength="1000"></textarea>')}${mxSubmit("Create work order")}</form>` : ""}`;
    const form = comparison.querySelector("form");
    if (form) mxForm(form, async values => {
      const order = await mxPost("/orders", {asset_id: frame.asset_id, check_code: code, facility_id: values.get("facility"),
        defects: values.getAll("defect"), notes: values.get("notes")});
      refresh();
      mxOrder(order, refresh);
    });
  });
}

function mxOrder(order, refresh) {
  const preInduction = ["draft", "planned", "reserved"].includes(order.state);
  const actions = [
    ...(canMaintain("plan") && order.state === "draft" ? [["plan", "Mark planned", "/plan"]] : []),
    ...(canMaintain("plan") && preInduction ? [["reserve", order.state === "reserved" ? "Reschedule" : "Reserve slot", "/plan"], ["cancel", "Cancel order", "/plan"]] : []),
    ...(canMaintain("work") && order.state === "reserved" ? [["induct", "Induct aircraft", "/work"]] : []),
    ...(canMaintain("work") && order.state === "in_maintenance" ? [["record_scope", "Record scope", "/work"]] : []),
    ...(canMaintain("approve") && order.state === "awaiting_approval" ? [["approve", "Approve return to service", "/approve"]] : [])
  ];
  const dlg = mxWindow(order.id, `<p><b>${esc(order.registration || order.registration_at_creation)} · ${esc(order.facility)}</b>
    <br>${esc(order.airport)} · ${esc(order.program_name)} revision ${order.program_revision}</p>
    <p>${mxState(order.display_status || order.state)} · ${esc(order.planned_checks.join(", "))} · ${mxNumber(order.downtime_hours)} estimated hours</p>
    ${order.starts ? `<p>Induction ${mxDate(order.starts)} · Return ${mxDate(order.completed || order.ends)}</p>` : ""}
    ${order.completed_checks ? `<p>Completed scope ${esc(order.completed_checks.join(", "))} · ${esc(order.scope_notes || "")}</p>` : ""}
    ${order.approved_by ? `<p>Approved by ${esc(order.approved_by)} · ${esc(order.approval_notes)}</p>` : ""}
    ${order.notes ? `<p>${esc(order.notes)}</p>` : ""}
    ${order.commitments?.length ? `<p class="notice">${esc(order.commitments.join(" · "))}</p>` : ""}
    ${actions.map(([action, name, path]) => `<details ${action === "reserve" ? "open" : ""}><summary>${name}</summary>
      <form class="mx-form" data-mx-action="${action}" data-path="${path}">
      ${action === "reserve" ? mxField("Induction (UTC)", mxInput("starts", order.starts ? new Date(order.starts * 1000).toISOString().slice(0, 16) : "", "datetime-local")) : ""}
      ${action === "record_scope" ? `<fieldset><legend>Checks completed</legend>${order.planned_checks.map(c =>
        `<label><input type="checkbox" name="check" value="${esc(c)}" ${c === order.check_code ? "checked" : ""}> ${esc(c)}</label>`).join("")}</fieldset>` : ""}
      ${mxField(["record_scope", "approve", "cancel"].includes(action) ? "Required notes" : "Notes", '<textarea name="notes" maxlength="1000"></textarea>')}
      ${mxSubmit(name)}</form></details>`).join("")}`);
  dlg.querySelectorAll("form").forEach(form => mxForm(form, async fd => {
    const action = form.dataset.mxAction;
    const starts = fd.get("starts");
    await mxPost("/orders/" + encodeURIComponent(order.id) + form.dataset.path, {action,
      starts: starts ? Date.parse(starts + "Z") / 1000 : null, notes: fd.get("notes"), checks: fd.getAll("check")});
    dlg.close();
    refresh();
  }));
}

async function staffMaintenanceConfiguration(host = $("#staffBody")) {
  host.classList.add("staff-fleet-page");
  host.innerHTML = '<p role="status">Loading maintenance configuration…</p>';
  const pending = host.firstElementChild;
  try {
    const [control, programs, data] = await Promise.all([
      api(maintenanceApi), api(maintenanceApi + "/programs"), api(maintenanceApi + "/planning")]);
    if (!pending.isConnected) return;
    maintenanceConfirmation = control.confirmation;
    const refresh = () => staffMaintenanceConfiguration(host);
    host.innerHTML = `<div class="staff-page-bar fleet-toolbar"><h2>Maintenance Configuration</h2></div>
      <section><div class="staff-page-bar"><h3>Programs</h3>${canMaintain("program") ? mxBtn("New type or family program", "data-mx-program") : ""}</div>
      ${mxTable(["Program", "Aircraft assignment", "Revision", ""], programs.programs.map(p => [
        esc(p.name), esc(p.selector === "*" ? "Fleet default" : p.selector), String(p.revision),
        canMaintain("program") ? mxBtn("Edit", `data-mx-program="${esc(p.id)}"`) : ""
      ]), "No programs available.")}</section>
      <section><div class="staff-page-bar"><h3>Providers</h3>${canMaintain("registry") ? mxBtn("Add provider", "data-mx-provider") : ""}</div>
      ${mxTable(["Provider", "Type", "Relationship", "Status", ""], data.providers.map(p => [
        esc(p.name), esc(p.kind), esc(p.relationship || "—"), p.active ? "Active" : "Inactive",
        canMaintain("registry") ? mxBtn("Edit", `data-mx-provider="${esc(p.id)}"`) : ""
      ]), "No providers available.")}</section>
      <section><div class="staff-page-bar"><h3>Facilities</h3>${canMaintain("registry") ? mxBtn("Add facility", "data-mx-facility") : ""}</div>
      ${mxTable(["Facility", "Airport", "Provider", "Capabilities", "Bays", "Status", ""], data.facilities.map(f => [
        esc(f.name), esc(f.airport), esc(f.provider.name), esc(f.checks.join(", ")), String(f.bays),
        f.active && f.provider.active ? "Active" : "Inactive",
        canMaintain("registry") ? mxBtn("Edit", `data-mx-facility="${esc(f.id)}"`) : ""
      ]), "No facilities available.")}</section>`;
    host.querySelectorAll("[data-mx-program]").forEach(btn => btn.onclick = () =>
      mxEditProgram(programs.programs.find(p => p.id === btn.dataset.mxProgram), programs, refresh));
    host.querySelectorAll("[data-mx-provider]").forEach(btn => btn.onclick = () =>
      mxEditRegistry("provider", data.providers.find(p => p.id === btn.dataset.mxProvider) || {}, data, refresh));
    host.querySelectorAll("[data-mx-facility]").forEach(btn => btn.onclick = () =>
      mxEditRegistry("facility", data.facilities.find(f => f.id === btn.dataset.mxFacility) || {}, data, refresh));
  } catch (error) { if (pending.isConnected) mxError(host, error); }
}

const mxCheckFields = [["hours", "Flight-hour interval"], ["cycles", "Flight-cycle interval"], ["months", "Calendar months"],
  ["days", "Additional calendar days"], ["warning_hours", "Warning hours"], ["warning_cycles", "Warning cycles"],
  ["warning_days", "Warning days"], ["downtime_hours", "Estimated downtime hours"]];
const mxList = value => String(value || "").split(",").map(v => v.trim()).filter(Boolean);

function mxEditProgram(program, config, refresh) {
  const current = program || config.defaults;
  const selectors = [["*", "Fleet default"], ...config.types.map(t => [t, t]), ...config.families.map(f => ["family:" + f, f + " family"])];
  const dlg = mxWindow(program ? "Revise " + program.name : "New maintenance program", `<form class="mx-form">
    ${mxField("Program name", mxInput("name", program ? program.name : ""))}
    ${mxField("Aircraft assignment", program ? `<b>${esc(program.selector)}</b>` : mxSelect("selector", selectors.slice(1)))}
    ${mxField("Downtime multiplier", mxInput("compression", current.compression, "number"))}
    ${current.checks.map(check => `<details ${check.code === "C" ? "open" : ""}><summary>${esc(check.name)}</summary>
      <fieldset data-mx-check="${esc(check.code)}"><legend>${esc(check.code)}</legend>
      ${mxField("Enabled", mxBox("enabled", check.enabled))}
      ${mxField("Check name", mxInput("name", check.name))}
      ${mxField("Description", mxInput("description", check.description))}
      ${mxCheckFields.map(([key, title]) => mxField(title, mxInput(key, check[key], "number"))).join("")}
      ${mxField("Facility capability code", mxInput("capability", check.capability))}
      ${mxField("Applicable types (comma separated, blank for all)", mxInput("types", check.types.join(", ")))}
      ${mxField("Included checks (comma separated)", mxInput("includes", check.includes.join(", ")))}
      </fieldset></details>`).join("")}
    ${mxSubmit("Save program revision")}</form>`);
  const form = dlg.querySelector("form");
  mxForm(form, async fd => {
    const checks = [...form.querySelectorAll("[data-mx-check]")].map(group => {
      const get = name => group.querySelector(`[name="${name}"]`);
      return {code: group.dataset.mxCheck, enabled: get("enabled").checked, name: get("name").value,
        description: get("description").value, capability: get("capability").value, types: mxList(get("types").value),
        includes: mxList(get("includes").value),
        ...Object.fromEntries(mxCheckFields.map(([name]) => [name, Number(get(name).value)]))};
    });
    await mxPost("/programs", {name: fd.get("name"), selector: program?.selector || fd.get("selector"),
      revision: program?.revision, compression: Number(fd.get("compression")), checks});
    dlg.close();
    refresh();
  });
}

function mxEditRegistry(kind, record, data, refresh) {
  const provider = kind === "provider";
  const numbers = [["bays", "Simultaneous bays", 1], ["lead_hours", "Advance booking hours", 0],
    ["turnaround_hours", "Standard turnaround hours (0 uses program)", 0], ["turnaround", "Turnaround multiplier", 1],
    ["hourly_cost", "Estimated hourly USD (0 leaves blank)", 0], ["cost_multiplier", "Cost multiplier", 1]];
  const dlg = mxWindow((record.id ? "Edit " : "Add ") + kind, `<form class="mx-form">
    ${mxField("Name", mxInput("name", record.name))}
    ${mxField("Active", mxBox("active", record.active ?? true))}
    ${provider ? `
      ${mxField("Provider type", mxSelect("kind", ["PAC", "Commercial MRO", "Contracted line maintenance", "Specialized"].map(x => [x, x]), record.kind))}
      ${mxField("Contract or relationship", mxInput("relationship", record.relationship))}
      ${mxField("Contact or description", mxInput("contact", record.contact))}` : `
      ${mxField("Provider", mxSelect("provider_id", data.providers.map(p => [p.id, p.name]), record.provider_id))}
      ${mxField("Airport ICAO", mxInput("airport", record.airport))}
      ${mxField("Check capability codes (comma separated)", mxInput("checks", record.checks?.join(", ")))}
      ${mxField("Aircraft types (comma separated, * for all)", mxInput("types", record.types?.join(", ")))}
      ${mxField("Aircraft families (comma separated)", mxInput("families", record.families?.join(", ")))}
      ${["narrowbody", "widebody"].map(size => mxField(mxState(size), mxBox(size, record.sizes?.includes(size)))).join("")}
      ${numbers.map(([name, label, fallback]) => mxField(label, mxInput(name, record[name] ?? fallback, "number"))).join("")}
      ${mxField("AOG support", mxBox("aog", record.aog))}`}
    ${mxField("Administrative notes", `<textarea name="notes" maxlength="1000">${esc(record.notes || "")}</textarea>`)}
    ${mxSubmit("Save " + kind)}</form>`);
  mxForm(dlg.querySelector("form"), async fd => {
    const values = {id: record.id, name: fd.get("name"), active: fd.has("active"), notes: fd.get("notes")};
    const fields = provider ? {kind: fd.get("kind"), relationship: fd.get("relationship"), contact: fd.get("contact")}
      : {provider_id: fd.get("provider_id"), airport: fd.get("airport").trim().toUpperCase(), checks: mxList(fd.get("checks")),
        types: mxList(fd.get("types")), families: mxList(fd.get("families")), aog: fd.has("aog"),
        sizes: ["narrowbody", "widebody"].filter(size => fd.has(size)),
        ...Object.fromEntries(numbers.map(([name]) => [name, Number(fd.get(name))]))};
    await mxPost(provider ? "/providers" : "/facilities", {...values, ...fields});
    dlg.close();
    refresh();
  });
}

async function renderMaintenanceActivation(host) {
  host.innerHTML = '<p role="status">Loading migration preview…</p>';
  const pending = host.firstElementChild;
  try {
    const data = await api(maintenanceApi + "/activation");
    if (!pending.isConnected) return;
    maintenanceConfirmation = data.confirmation;
    host.innerHTML = `<p><b>${data.enabled ? "Expanded enforcement enabled" : "Legacy enforcement enabled"}</b></p>
      <p>${data.newly_unavailable} newly unavailable aircraft · ${data.additional_restrictions} aircraft with additional restrictions.
      Calendar and cycle baselines without legacy records use simulated initialization.</p>
      ${mxTable(["Aircraft", "Current restrictions", "Projected restrictions", "Commitments"], data.aircraft.map(row =>
        [esc(row.reg), esc(row.current.join(" ") || "—"), esc(row.projected.join(" ") || "—"), esc(row.commitments.join(" · ") || "—")]),
        "No migration restrictions identified.")}
      <form class="mx-form">${mxField("Reason", '<textarea name="reason" maxlength="500" required></textarea>')}
      ${mxField("I reviewed the preview and approve this change", '<input type="checkbox" name="confirmed" required>')}
      ${mxSubmit(data.enabled ? "Restore legacy enforcement" : "Enable expanded maintenance")}</form>`;
    mxForm(host.querySelector("form"), async fd => {
      await mxPost("/activation", {revision: data.revision, enabled: !data.enabled, reason: fd.get("reason"), confirmed: fd.has("confirmed")});
      await renderMaintenanceActivation(host);
    });
  } catch (error) { if (pending.isConnected) mxError(host, error); }
}
