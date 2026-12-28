/* Preferred routing library and editor. */
async function ottoRoutingWorkspace(root, post, refresh, editable, searchAirports, current) {
  const path = OTTO_API + "/routings";
  const {routings, airports, fleet, active_dataset, airspace_enabled} = await api(path + "?view=library");
  if (!current()) return;
  const fieldOptions = (entries, empty) => '<option value="">' + empty + "</option>" +
    entries.map(([value, label]) => `<option value="${esc(value)}">${esc(label)}</option>`).join("");
  const airportOptions = field => [...new Set(routings.map(row => row[field]))].sort()
    .map(code => [code, `${code} — ${airports[code] || code}`]);
  root.innerHTML = `<div class="staff-page-bar"><h3>Preferred routings</h3>
    ${editable ? '<button class="btn" type="button" data-add-routing>Add routing</button>' : ""}</div>
    <div class="otto-routing-filters otto-config-grid">
      <label class="field">Search routings<input data-filter="query" type="search" placeholder="Name, airport or aircraft"></label>
      <label class="field">Origin<select data-filter="origin">${fieldOptions(airportOptions("origin"), "All origins")}</select></label>
      <label class="field">Destination<select data-filter="destination">${fieldOptions(airportOptions("destination"), "All destinations")}</select></label>
      <label class="field">Aircraft type<select data-filter="type">${fieldOptions(Object.keys(fleet).sort().map(code => [code, code]), "Any aircraft type")}</select></label>
      <label class="field">Status<select data-filter="status">${fieldOptions([["active","Active"],["inactive","Inactive"],["archived","Archived"]], "All statuses")}</select></label>
      <label class="field">Source<select data-filter="source">${fieldOptions([...new Set(routings.map(r => r.source).filter(Boolean))].sort().map(v => [v,v]),"All sources")}</select></label>
      <label class="field">Navigation cycle<select data-filter="cycle">${fieldOptions([...new Set(routings.map(r => r.cycle).filter(Boolean))].sort().map(v => [v,v]),"All cycles")}</select></label>
      <label class="field">Default<select data-filter="default"><option value="">Any default status</option><option value="yes">Default</option><option value="no">Non-default</option></select></label>
    </div>
    <p data-routing-feedback role="status"></p>
    <p data-routing-count class="staff-table-count" aria-live="polite"></p>
    <div class="staff-table-scroll" tabindex="0" role="region" aria-label="Preferred routing results">
      <table class="staff-table otto-table otto-routing-table" aria-label="Preferred routings"><thead></thead><tbody></tbody></table>
    </div><div class="otto-header-actions"><button class="btn ghost small" data-routing-page="-1">Previous</button>
      <button class="btn ghost small" data-routing-page="1">Next</button></div>`;
  const dialog = document.createElement("dialog");
  dialog.className = "otto-dialog otto-routing-dialog";
  dialog.setAttribute("aria-labelledby", "ottoRoutingTitle");
  root.append(dialog);
  const table = root.querySelector("table"), feedback = root.querySelector("[data-routing-feedback]");
  const filters = {query:"", origin:"", destination:"", type:"", status:"", default:"", source:"", cycle:"", page:0, sort:"updated", dir:"desc"};
  const columns = [["name","Routing name"], ["origin","Origin"], ["destination","Destination"],
    ["types","Aircraft"], ["distance_nm","Distance"], ["waypoint_count","Waypoints"], ["source","Navigation source / cycle"], ["status","Status"],
    ["is_default","Default"], ["updated","Last updated"]];
  const airportCell = code => `<strong>${esc(code)}</strong><small class="staff-table-meta">${esc(airports[code] || "")}</small>`;
  let viewRequest = 0, airspaceRequest = 0;
  async function open(row, duplicate) {
    const ticket = ++viewRequest;
    feedback.textContent = "";
    try {
      const saved = row ? await api(path + "?" + new URLSearchParams({id:row.id})) : null;
      if (!current() || ticket !== viewRequest) return;
      ottoRoutingEditor(dialog, saved, duplicate, {post, path, refresh, editable, searchAirports, fleet, airports});
    } catch (error) {
      if (current() && ticket === viewRequest) feedback.textContent = error.message;
    }
  }
  function render() {
    const query = filters.query.toLowerCase().trim();
    const rows = routings.filter(row => (!filters.origin || row.origin === filters.origin)
      && (!filters.destination || row.destination === filters.destination)
      && (!filters.type || !row.types.length || row.types.includes(filters.type))
      && (!filters.status || row.status === filters.status)
      && (!filters.source || row.source === filters.source) && (!filters.cycle || row.cycle === filters.cycle)
      && (!filters.default || (filters.default === "yes") === Boolean(row.is_default))
      && [row.name, row.origin, airports[row.origin], row.destination, airports[row.destination],
        ...row.types, ...row.types.map(code => fleet[code]), row.types.length ? "" : "All aircraft types"]
        .filter(Boolean).join(" ").toLowerCase().includes(query));
    const key = filters.sort;
    rows.sort((a,b) => {
      const order = typeof a[key] === "number" && typeof b[key] === "number" ? a[key]-b[key] :
        String(a[key] ?? "").localeCompare(String(b[key] ?? ""), undefined, {numeric:true});
      return (filters.dir === "desc" ? -order : order) || a.id.localeCompare(b.id);
    });
    table.tHead.innerHTML = `<tr>${columns.map(([field,label]) => ottoHeader(field,label,filters)).join("")}<th scope="col">Actions</th></tr>`;
    const start = filters.page * 25;
    const shown = rows.slice(start, start + 25);
    root.querySelector('[data-routing-page="-1"]').disabled = !start;
    root.querySelector('[data-routing-page="1"]').disabled = start + 25 >= rows.length;
    table.tBodies[0].innerHTML = shown.map((row,i) => `<tr>
      <td><strong>${esc(row.name)}</strong></td><td>${airportCell(row.origin)}</td><td>${airportCell(row.destination)}</td>
      <td>${esc(row.types.join(", ") || "All aircraft types")}</td>
      <td>${row.distance_nm == null ? "—" : fmt(Math.round(row.distance_nm)) + " nm"}${row.enroute_min || row.block_min ? `<small class="staff-table-meta">${row.enroute_min ? aviation.block(row.enroute_min) : "—"} airborne / ${row.block_min ? aviation.block(row.block_min) : "—"} block</small>` : ""}</td><td>${row.waypoint_count ?? "—"}</td>
      <td>${esc(row.source || "—")}${row.cycle ? `<small class="staff-table-meta">${esc(row.cycle)}</small>` : ""}</td>
      <td>${esc(row.status[0].toUpperCase() + row.status.slice(1))}
      <small class="staff-table-meta" data-airspace-routing="${row.id}" ${row.airspace_revalidation ? "" : "hidden"}>Airspace revalidation required</small>
      ${row.validation_status === "partial" ? '<small class="staff-table-meta">Terminal review needed</small>' :
        row.dataset && row.dataset !== active_dataset ? '<small class="staff-table-meta">Previous reference · review</small>' :
        row.dataset ? '<small class="staff-table-meta">Validated with active reference</small>' : ""}</td><td>${row.is_default ? "Yes" : "—"}</td>
      <td>${esc(aviation.stamp(row.updated))}</td><td><div class="otto-header-actions">
        <button class="btn ghost small" type="button" data-route="${i}">${editable && row.status !== "archived" ? "View or edit" : "View"}</button>
        ${editable ? `<button class="btn ghost small" type="button" data-duplicate="${i}">Duplicate</button>` : ""}
      </div></td></tr>`).join("") || '<tr><td colspan="11">No matching routings.</td></tr>';
    const airspaceTicket = ++airspaceRequest;
    const visibleIds = shown.filter(row => row.status === "active").map(row => row.id);
    if (airspace_enabled && visibleIds.length) {
      api(path + "?airspace=" + visibleIds.join(",")).then(({assessments}) => {
        if (!current() || airspaceTicket !== airspaceRequest) return;
        table.querySelectorAll("[data-airspace-routing]").forEach(label => {
          const assessment = assessments[label.dataset.airspaceRouting];
          if (assessment) {
            label.hidden = false;
            label.textContent = assessment.level === "restricted" ? "Airspace revalidation required" : "Airspace caution";
          }
        });
      }).catch(() => { /* Keep the published impact flag when live assessment is unavailable. */ });
    }
    root.querySelector("[data-routing-count]").textContent = rows.length ? `${start + 1}–${start + shown.length} of ${rows.length} routings` : "0 routings";
    wireOttoTable(table, filters, () => {
      render();
      table.querySelector(`[data-sort="${filters.sort}"]`)?.focus();
    });
    table.querySelectorAll("[data-route]").forEach(button => button.onclick = () => open(shown[button.dataset.route], false));
    table.querySelectorAll("[data-duplicate]").forEach(button => button.onclick = () => open(shown[button.dataset.duplicate], true));
  }
  root.querySelectorAll("[data-filter]").forEach(input => input.oninput = () => {
    filters[input.dataset.filter] = input.value;
    filters.page = 0;
    render();
  });
  root.querySelectorAll("[data-routing-page]").forEach(button => button.onclick = () => {
    filters.page += Number(button.dataset.routingPage);
    render();
  });
  root.querySelector("[data-add-routing]")?.addEventListener("click", () => open(null, false));
  render();
}

function ottoRoutingEditor(dialog, saved, duplicate, {post, path, refresh, editable, searchAirports, fleet, airports, seed}) {
  const row = saved?.routing, values = row?.data || {};
  const canSave = editable && (duplicate || row?.status !== "archived");
  const duration = minutes => minutes == null ? "" :
    String(Math.floor(minutes / 60)).padStart(2,"0") + ":" + String(minutes % 60).padStart(2,"0");
  const airportField = (key, label) => `<label class="field">${label} <span class="muted">(required)</span>
    <input name="${key}" aria-describedby="ottoRouting-${key}-detail" required value="${esc(row?.[key] || seed?.[key] || "")}" placeholder="ICAO, IATA, city or airport">
    <small id="ottoRouting-${key}-detail" data-airport-detail="${key}">${esc(airports[row?.[key] || seed?.[key]] || "Search the PAC airport catalogue.")}</small></label>`;
  dialog.innerHTML = `<form class="staff-form otto-routing-form" novalidate>
    <div class="staff-page-bar otto-routing-title"><h3 id="ottoRoutingTitle">${duplicate ? "Duplicate preferred routing" : row ?
      canSave ? "Edit preferred routing" : "View preferred routing" : "Add preferred routing"}</h3>
      <button type="button" data-close class="btn ghost small">Close</button></div>
    <fieldset class="otto-routing-section"><legend>Route details</legend>
      <div class="otto-config-grid">${airportField("origin","Origin")}${airportField("destination","Destination")}</div>
      <label class="field">Routing name <span class="muted">(required)</span>
        <input name="name" required maxlength="80" value="${esc(duplicate ? values.name.slice(0,73) + " (copy)" : values.name || seed?.name || "")}">
        <small>Use the suggested airport pair or enter a name Staff will recognize at dispatch.</small></label>
      <div class="otto-config-grid">
        <div class="otto-routing-options">
          <label class="otto-routing-check"><input type="checkbox" name="all_types" ${!row?.types.length && !seed?.type ? "checked" : ""}> All aircraft types</label>
          <label class="field" data-aircraft-scope>Applicable aircraft types
            <select name="types" multiple size="4" aria-describedby="ottoRouting-aircraft-help">
              ${Object.keys(fleet).sort().map(code => `<option value="${esc(code)}" ${(row?.types.includes(code) || seed?.type === code) ? "selected" : ""}>${esc(code + " — " + fleet[code])}</option>`).join("")}
            </select><small id="ottoRouting-aircraft-help">Select one or more types. Hold Ctrl or Command to select multiple entries.</small></label>
        </div>
        <div class="otto-routing-options">
          <label class="otto-routing-check"><input type="checkbox" name="default_route" ${row?.is_default && !duplicate ? "checked" : ""}> Set as default</label>
          <small>Otto uses this default for the selected direction and aircraft scope where applicable.</small>
        </div>
      </div>
    </fieldset>
    <fieldset class="otto-routing-section"><legend>Enroute waypoints <span class="muted">(required)</span></legend>
      ${seed?.plan_token || seed?.flight_id ? `<details data-ofp-source class="otto-routing-section"><summary>Use authorized SimBrief OFP data</summary>
        <p>Record written authorization covering shared storage and map display before retrieving reusable route fields.</p>
        <label class="field">Written authorization reference<input name="ofp_rights" maxlength="250"></label>
        <button type="button" class="btn ghost small" data-read-ofp>Load authorized route fields</button>
        <label hidden class="otto-routing-check" data-ofp-geometry><input type="checkbox" name="ofp_geometry">
          Retain original OFP geometry instead of resolving the route locally</label></details>` : ""}
      <label class="field">Flight plan route<textarea name="route_string" rows="3" maxlength="2048" spellcheck="false"
        placeholder="FIXA DCT FIXB J60 FIXC 52N020W">${esc(values.input_route || "")}</textarea>
        <small>Enter an authorized route, including SID and STAR designators when available.</small></label>
      ${canSave ? `<div class="otto-header-actions">
        <button type="button" class="btn ghost small" data-resolve>Resolve waypoints</button>
        <button type="button" class="btn ghost small" data-manual-mode>Use coordinate entry</button></div>
        <label class="field">Search type<select name="navigation_search_kind"><option value="autocomplete">Fix or navaid</option><option value="airway">Airway</option>
          <option value="SID">Departure SID</option><option value="STAR">Arrival STAR</option></select></label>
        <label class="field">Find a reference waypoint <input type="search" name="waypoint_search" maxlength="15" autocomplete="off"></label>
        <div data-nav-suggestions class="otto-header-actions"></div>` : ""}
      <div data-resolution aria-live="polite"></div><div data-candidates></div>
      <label class="otto-routing-check" data-defer-terminal hidden><input type="checkbox" name="defer_terminal">
        Retain unresolved terminal procedures separately and validate the enroute geometry</label>
      <div class="otto-header-actions" data-similar-routings hidden></div>
      <label class="otto-routing-check" data-duplicate-choice hidden><input type="checkbox" name="allow_duplicate">
        Save as a separate route even if a similar routing exists</label>
      <p data-route-differences class="muted" aria-live="polite"></p>
      <div data-coordinate-entry>
      <p id="ottoRouting-waypoint-help" class="muted">Paste 1–128 fixes, one per line. Use decimal degrees and omit airports and procedures.
        <br>Format <code>name, latitude, longitude</code> · Example <code>PACFIX, 41.1, 168.1</code></p>
      <div class="otto-header-actions" aria-label="Waypoint editor mode">
        <button type="button" class="btn ghost small" data-mode="paste" aria-pressed="true">Paste waypoints</button>
        <button type="button" class="btn ghost small" data-mode="table" aria-pressed="false">Waypoint table</button>
        <span data-waypoint-count aria-live="polite"></span>
      </div>
      <label class="field" data-waypoint-paste>Enroute fixes<textarea name="fixes" required rows="5" spellcheck="false" aria-describedby="ottoRouting-waypoint-help">${esc((values.fixes || []).map(([lat,lon,name]) => `${name}, ${lat}, ${lon}`).join("\n"))}</textarea></label>
      <div data-waypoint-table hidden>
        <div class="table-wrap otto-waypoint-scroll">
          <table class="staff-table otto-waypoint-table"><thead><tr><th scope="col">Line</th><th scope="col">Fix name</th>
            <th scope="col">Latitude</th><th scope="col">Longitude</th><th scope="col">Actions</th></tr></thead><tbody></tbody></table></div>
        ${canSave ? '<button type="button" class="btn ghost small" data-add-fix>Add waypoint</button>' : ""}</div>
      </div><ul data-waypoint-errors class="otto-waypoint-errors" aria-live="polite" hidden></ul>
      <div class="otto-header-actions"><button class="btn ghost small" type="${canSave ? "submit" : "button"}" name="preview">Map preview</button></div>
      <p data-map-status role="status"></p><div data-map-layers class="otto-header-actions"></div><p data-map-source class="muted" aria-live="polite"></p><div data-preview-map class="otto-route-map" role="region" aria-label="Route preview map" hidden></div>
    </fieldset>
    <fieldset class="otto-routing-section" data-routing-source><legend>Source and permissions</legend>
      <div class="otto-config-grid">
        <label class="field">Source <span class="muted">(required)</span><select name="source" required><option>Staff-authored</option>
          <option ${values.source === "Independently licensed" ? "selected" : ""}>Independently licensed</option></select>
          <small>Choose how you obtained reusable coordinates.</small></label>
        <label class="field">Source description <span class="muted">(required)</span><input name="provenance" required maxlength="250" value="${esc(values.source_ref || "")}">
          <small>Record who authored the fixes or the dataset and permission. For example, “PAC dispatch training route, authored in-house” or “Waypoint dataset licensed to PAC, license reference 2026-01”.</small></label>
      </div>
      <label class="otto-routing-check"><input type="checkbox" name="rights" ${row && !duplicate ? "checked" : ""} required>
        <span>Confirm authority to reuse these enroute coordinates <span class="muted">(required)</span></span></label>
      <p data-automatic-source aria-live="polite" hidden></p><p class="muted">Keep SimBrief OFPs in the per-flight import. Save coordinates here only when you have separate rights to reuse them.</p>
    </fieldset>
    <details class="otto-routing-section">
      <summary>Advanced reference information</summary>
      <p class="muted">These fields are optional and do not override Otto’s normal flight-time calculations.</p>
      <div class="otto-config-grid">
        <label class="field">Navigation cycle<input name="cycle" maxlength="12" value="${esc(values.navigation_cycle || "")}">
          <small>Record the source data cycle, if known (for example, 2612).</small></label>
        <label class="field">Reference airborne time<input name="enroute" placeholder="HH:MM" maxlength="5" value="${duration(values.reference?.enroute_min)}">
          <small>Time from takeoff to landing, such as 09:35.</small></label>
        <label class="field">Reference block time<input name="block" placeholder="HH:MM" maxlength="5" value="${duration(values.reference?.block_min)}">
          <small>Gate-to-gate time, such as 10:00.</small></label>
      </div>
    </details>
    <p data-editor-feedback role="alert"></p>
    <div class="otto-header-actions">
      ${canSave ? '<button class="btn" name="save">Save and validate</button>' : ""}
      ${canSave && row && !duplicate ? `${row.status === "active" ? '<button class="btn ghost small" type="button" data-state="deactivate">Deactivate</button>' : ""}
        ${row.is_default ? '<button class="btn ghost small" type="button" data-state="remove_default">Remove default</button>' : ""}
        <button class="btn ghost small" type="button" data-state="archive">Archive</button>` : ""}
    </div>
  </form>`;
  const form = dialog.querySelector("form"), e = form.elements;
  const feedback = form.querySelector("[data-editor-feedback]"), mapStatus = form.querySelector("[data-map-status]");
  const mapHost = form.querySelector("[data-preview-map]");
  const paste = form.querySelector("[data-waypoint-paste]"), table = form.querySelector("[data-waypoint-table]");
  const tbody = table.querySelector("tbody"), errors = form.querySelector("[data-waypoint-errors]");
  let map, version = 0, previewed = false, mode = "paste", submitting = false;
  let lastSuggestion = "";
  let resolution, validation, selections = {}, manual = {}, selectionDataset, searchTimer;
  let keepReference = Boolean((values.navigation_reference || values.ofp_reference) && !duplicate);
  let ofpToken, ofpSeed;
  let routeMode = Boolean(seed || duplicate && values.input_route);
  let manualCycle = e.cycle.value;
  const navPath = OTTO_API + "/navigation";
  const resolutionStatus = form.querySelector("[data-resolution]"), candidateHost = form.querySelector("[data-candidates]");
  const manualHost = form.querySelector("[data-coordinate-entry]");
  const sourceFields = form.querySelector("[data-routing-source]");
  const autoSource = form.querySelector("[data-automatic-source]");
  const manualButton = form.querySelector("[data-manual-mode]");
  const resolveButton = form.querySelector("[data-resolve]");
  const layerHost = form.querySelector("[data-map-layers]");
  const mapSource = form.querySelector("[data-map-source]");
  const routeInput = () => ({origin:e.origin.value, destination:e.destination.value, route_string:e.route_string.value,
    selections, manual, dataset:selectionDataset, defer_terminal:e.defer_terminal.checked,
    runways:ofpSeed ? Object.fromEntries([["SID",ofpSeed.metadata.departure_runway],["STAR",ofpSeed.metadata.arrival_runway]]
      .filter(pair => /^(?:0[1-9]|[12]\d|3[0-6])[LCR]?$/.test(pair[1]))) : undefined});
  const manualFields = [...sourceFields.querySelectorAll(".otto-config-grid,.otto-routing-check")];
  function syncRouteMode() {
    manualHost.hidden = keepReference || Boolean(ofpToken && e.ofp_geometry.checked) || Boolean(routeMode && e.route_string.value.trim());
    e.fixes.required = !manualHost.hidden;
    if (manualButton) manualButton.textContent = routeMode || keepReference ? "Use coordinate entry" : "Use route string";
    const automatic = keepReference || !Object.keys(manual).length && (Boolean(ofpToken) || routeMode && (resolution?.complete || resolution?.partial));
    manualFields.forEach(field => field.hidden = automatic);
    [e.provenance,e.rights].forEach(input => input.required = !automatic);
    autoSource.hidden = !automatic;
    const source = keepReference ? values.navigation_reference?.dataset : resolution?.dataset;
    const usingReference = Boolean(source && (routeMode || keepReference));
    e.cycle.disabled = !canSave || usingReference;
    e.cycle.value = usingReference ? source.cycle : manualCycle;
    autoSource.textContent = automatic ? source ? (keepReference ? "Saved navigation snapshot · " : "") + source.name +
      (source.mixed ? " · mixed sources" : source.cycle ? " · cycle " + source.cycle : "") :
      ofpSeed ? `SimBrief OFP ${ofpSeed.ofp_id} · ${ofpSeed.provenance}` : values.source_ref || "" : "";
  }
  function clearResolution() {
    resolution = validation = selectionDataset = undefined;
    selections = {};
    manual = {};
    resolutionStatus.textContent = "";
    candidateHost.replaceChildren();
    e.defer_terminal.checked = false;
    form.querySelector("[data-defer-terminal]").hidden = true;
    syncRouteMode();
    stale();
  }
  form.querySelector("[data-read-ofp]")?.addEventListener("click",async () => {
    if (!e.ofp_rights.value.trim()) { feedback.textContent = "Enter the written authorization reference."; return; }
    try {
      const result = await post(path,{action:"ofp_seed",plan_token:seed.plan_token,flight_id:seed.flight_id,
        rights_reference:e.ofp_rights.value,permission_confirmed:true});
      if (!active()) return;
      ofpToken = result.ofp_reference;
      ofpSeed = result.seed;
      e.route_string.value = ofpSeed.route;
      e.enroute.value = duration(ofpSeed.enroute_min);
      e.block.value = duration(ofpSeed.block_min);
      manualCycle = ofpSeed.metadata.cycle || "";
      form.querySelector("[data-ofp-geometry]").hidden = false;
      routeMode = true;
      clearResolution();
      resolutionStatus.textContent = "Resolve the authorized OFP route locally or retain the original geometry. Preview before saving.";
    } catch (error) { if (active()) feedback.textContent = error.message; }
  });
  if (e.ofp_geometry) e.ofp_geometry.onchange = () => { syncRouteMode(); stale(); };
  if (manualButton) manualButton.onclick = () => {
    const wasSnapshot = keepReference;
    keepReference = false;
    routeMode = wasSnapshot ? false : !routeMode;
    if (!routeMode) { ofpToken = ofpSeed = undefined; if (e.ofp_geometry) e.ofp_geometry.checked = false; }
    if (!routeMode && values.navigation_reference) e.rights.checked = false;
    clearResolution();
  };
  if (resolveButton) resolveButton.onclick = async () => {
    keepReference = false;
    routeMode = true;
    await resolveRoute();
  };
  async function resolveRoute() {
    const ticket = ++version;
    validation = undefined;
    if (previewed) mapStatus.textContent = "Preview is out of date. Update the map to review these changes.";
    try {
      const valid = await Promise.all(confirmAirports.map(confirm => confirm()));
      if (!active() || ticket !== version || !valid.every(Boolean)) return;
      suggestName();
      const result = await post(path, {...routeInput(), action:"resolve"});
      if (!active() || ticket !== version) return;
      resolution = result;
      selectionDataset = result.dataset.id;
      const ambiguous = result.elements.filter(item => item.status === "ambiguous").length;
      const missing = result.elements.filter(item => item.status === "missing").length;
      form.querySelector("[data-defer-terminal]").hidden = !result.partial;
      const airways = result.elements.filter(item => item.kind === "airway" && item.expansion);
      resolutionStatus.textContent = `${result.complete ? result.fixes.length : result.elements.filter(item =>
        item.status === "resolved" && ["waypoint","coordinate","manual"].includes(item.kind)).length} resolved waypoints ·
        ${ambiguous} need selection · ${missing} unresolved · ${airways.length} expanded airways`;
      candidateHost.innerHTML = result.elements.filter(item => item.status !== "resolved" || item.expansion || item.procedure).map(item =>
        `<div class="otto-routing-element"><strong>${esc(item.token)}</strong>
          <span>${esc(item.message || item.expansion?.join(" → ") || (item.procedure ? [item.stage,item.procedure.runway,item.procedure.transition].filter(Boolean).join(" · ") : ""))}</span>
          ${item.status === "ambiguous" ? `<div>${item.candidates.map(p => `<button type="button" class="btn ghost small"
            data-candidate="${item.index}" data-point="${p.id}">${esc(item.kind==="procedure" ? [p.name,p.runway,p.transition,p.source].filter(Boolean).join(" · ") : ottoNavigationLabel(p,result.dataset.sources))}</button>`).join("")}</div>` : ""}
          ${item.status === "missing" && item.kind === "waypoint" && /^[A-Z0-9]{1,10}$/.test(item.token) ?
            `<button type="button" class="btn ghost small" data-manual-fix="${item.index}">Enter manual coordinates</button>` : ""}</div>`).join("");
      if (!result.complete && (ambiguous || result.partial)) show({points:result.endpoints}, null, result);
      syncRouteMode();
    } catch (error) {
      if (!active() || ticket !== version) return;
      clearResolution();
      resolutionStatus.textContent = error.message;
    }
  }
  function pickCandidate(index, id) {
    selections[index] = id;
    resolveRoute();
  }
  candidateHost.onclick = event => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.dataset.candidate !== undefined) {
      pickCandidate(button.dataset.candidate, Number(button.dataset.point));
    } else if (button.dataset.manualFix !== undefined) {
      const box = document.createElement("div");
      box.className = "otto-header-actions";
      box.innerHTML = '<label>Latitude <input aria-label="Manual fix latitude" type="number" min="-90" max="90" step="any"></label>' +
        '<label>Longitude <input aria-label="Manual fix longitude" type="number" min="-180" max="180" step="any"></label>' +
        '<button type="button" class="btn ghost small">Apply coordinates</button>';
      const inputs = [...box.querySelectorAll("input")];
      box.querySelector("button").onclick = () => {
        if (!inputs.every(input => input.value && input.reportValidity())) return;
        manual[button.dataset.manualFix] = inputs.map(input => Number(input.value));
        resolveRoute();
      };
      button.replaceWith(box);
      inputs[0].focus();
    }
  };
  function appendPoint(ident, stage) {
    const tokens = e.route_string.value.trim().split(/\s+/).filter(Boolean);
    const destination = e.destination.value.trim().toUpperCase();
    const origin = e.origin.value.trim().toUpperCase();
    const index = stage==="SID" ? Number(tokens[0]?.toUpperCase()===origin) :
      tokens.at(-1)?.toUpperCase()===destination ? tokens.length-1 : tokens.length;
    tokens.splice(index,0,ident);
    e.route_string.value = tokens.join(" ");
    keepReference = false;
    routeMode = true;
    clearResolution();
    if (previewed) mapStatus.textContent = "Waypoint added. Resolve and preview the edited route.";
  }
  if (e.waypoint_search) e.waypoint_search.oninput = () => {
    clearTimeout(searchTimer);
    const query = e.waypoint_search.value.trim();
    const host = form.querySelector("[data-nav-suggestions]");
    host.replaceChildren();
    if (!query) return;
    searchTimer = setTimeout(async () => {
      try {
        const kind = e.navigation_search_kind.value;
        const procedure = kind==="SID" || kind==="STAR";
        const result = await api(navPath + "?" + new URLSearchParams({lookup:procedure ? "procedure" : kind, q:query,
          ...(procedure ? {kind,airport:e[kind==="SID"?"origin":"destination"].value.toUpperCase()} : {})}));
        const options = procedure ? result.results.map(p => kind==="SID" ? [p.name,p.transition].filter(Boolean).join(".") :
          [p.transition,p.name].filter(Boolean).join(".")) : kind==="airway" ? result.results : result.points;
        if (!active() || e.waypoint_search.value.trim() !== query) return;
        host.replaceChildren(...[...new Set(options)].map(p => {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "btn ghost small";
          button.textContent = typeof p==="string" ? p : ottoNavigationLabel(p);
          button.onclick = () => { appendPoint(p.ident || p, procedure ? kind : null); e.waypoint_search.value = ""; host.replaceChildren(); };
          return button;
        }));
      } catch (error) { if (active()) host.textContent = error.message; }
    }, 200);
  };
  const active = () => dialog.open && form.isConnected;
  const stale = () => {
    ++version;
    validation = undefined;
    if (previewed) mapStatus.textContent = "Preview is out of date. Update the map to review these changes.";
  };
  dialog.onclose = () => {
    ++version;
    clearTimeout(searchTimer);
    if (map) removeMap(map);
    map = null;
  };
  form.querySelector("[data-close]").onclick = () => dialog.close();

  function suggestName() {
    const from = e.origin.value.trim().toUpperCase(), to = e.destination.value.trim().toUpperCase();
    if (from.length === 4 && to.length === 4 && from !== to && (!e.name.value.trim() || e.name.value === lastSuggestion)) {
      e.name.value = lastSuggestion = `${from} to ${to}`;
    }
  }
  function airportChanged(key, airport) {
    form.querySelector(`[data-airport-detail="${key}"]`).textContent =
      airport?.name || airports[e[key].value.trim().toUpperCase()] || "Search the PAC airport catalogue.";
    suggestName();
    clearResolution();
  }
  const airportKeys = ["origin", "destination"];
  const confirmAirports = airportKeys.map(key => canSave ?
    ottoAirport(e[key], key === "origin" ? "Origin" : "Destination", searchAirports, (_, airport) => {
      if (airport) airports[airport.icao] = airport.name;
      airportChanged(key, airport);
    }) : null);
  function syncScope() {
    form.querySelector("[data-aircraft-scope]").hidden = e.all_types.checked;
    e.types.disabled = !canSave || e.all_types.checked;
  }
  e.all_types.onchange = syncScope;
  syncScope();

  function readRows() {
    if (mode === "table") return [...tbody.rows].map((row,i) => ({
      line:i+1, values:[...row.querySelectorAll("input")].map(input => input.value.trim())
    }));
    return e.fixes.value.split(/\r?\n/).flatMap((line,i) =>
      line.trim() ? [{line:i+1, values:line.split(",").map(value => value.trim())}] : []);
  }

  function inspect(rows, force = false) {
    const messages = [], points = [];
    if ((force && !rows.length) || rows.length > 128) messages.push("Enter between 1 and 128 waypoints.");
    for (const {line, values} of rows) {
      const [name, lat, lon] = values;
      const decimal = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/;
      if (values.length !== 3) messages.push(`Line ${line}: enter a fix name, latitude and longitude separated by commas.`);
      else if (!/^[a-z0-9]{1,10}$/i.test(name) ||
          [e.origin.value, e.destination.value].some(code => code.trim().toUpperCase() === name.toUpperCase())) {
        messages.push(`Line ${line}: enter an enroute fix name of 1–10 letters or digits, other than the selected airports.`);
      } else if (!decimal.test(lat) || Math.abs(Number(lat)) > 90 || !decimal.test(lon) || Math.abs(Number(lon)) > 180) {
        messages.push(`Line ${line}: use latitude from −90 to 90 and longitude from −180 to 180.`);
      } else points.push([Number(lat), Number(lon), name.toUpperCase()]);
    }
    form.querySelector("[data-waypoint-count]").textContent = rows.length + (rows.length === 1 ? " waypoint" : " waypoints");
    errors.replaceChildren(...messages.map(message => Object.assign(document.createElement("li"), {textContent:message})));
    errors.hidden = !messages.length;
    return messages.length ? null : points;
  }

  function renderRows(rows, focusIndex) {
    tbody.innerHTML = rows.map(({values},i) => `<tr><th scope="row">${i+1}</th>
      ${["Fix name","Latitude","Longitude"].map((label,j) =>
        `<td><input aria-label="Waypoint ${i+1} ${label.toLowerCase()}" ${j ? 'inputmode="decimal"' : 'maxlength="10"'}
          value="${esc(values[j] || "")}" ${canSave ? "" : "disabled"}></td>`).join("")}
      <td><div class="otto-header-actions">${canSave ? `
        <button class="btn ghost small" type="button" data-move="-1" aria-label="Move waypoint ${i+1} up" ${i === 0 ? "disabled" : ""}>Up</button>
        <button class="btn ghost small" type="button" data-move="1" aria-label="Move waypoint ${i+1} down" ${i === rows.length-1 ? "disabled" : ""}>Down</button>
        <button class="btn ghost small" type="button" data-remove aria-label="Remove waypoint ${i+1}">Remove</button>` : "—"}</div></td></tr>`).join("");
    inspect(readRows());
    if (focusIndex != null) (tbody.rows[focusIndex]?.querySelector("input") || form.querySelector("[data-add-fix]"))?.focus();
  }

  form.querySelectorAll("[data-mode]").forEach(button => button.onclick = () => {
    if (mode === button.dataset.mode) return;
    const rows = readRows();
    if (button.dataset.mode === "table" && rows.some(row => row.values.length !== 3)) {
      inspect(rows);
      feedback.textContent = "Correct the comma format before switching to the waypoint table.";
      return;
    }
    mode = button.dataset.mode;
    feedback.textContent = "";
    table.hidden = mode !== "table";
    paste.hidden = mode === "table";
    e.fixes.disabled = !canSave || mode === "table";
    form.querySelectorAll("[data-mode]").forEach(control => control.setAttribute("aria-pressed", String(control === button)));
    if (mode === "table") renderRows(rows);
    else {
      e.fixes.value = rows.map(row => row.values.join(", ")).join("\n");
      inspect(readRows());
    }
  });
  form.querySelector("[data-add-fix]")?.addEventListener("click", () => {
    const rows = readRows();
    if (rows.length >= 128) { feedback.textContent = "The route already has 128 waypoints."; return; }
    rows.push({values:["","",""]});
    stale();
    renderRows(rows, rows.length-1);
  });
  tbody.onclick = event => {
    const button = event.target.closest("[data-move],[data-remove]");
    if (!button) return;
    const rows = readRows(), index = button.closest("tr").sectionRowIndex;
    let next;
    if (button.hasAttribute("data-remove")) {
      rows.splice(index,1);
      next = Math.min(index,rows.length-1);
    } else {
      next = index + Number(button.dataset.move);
      [rows[index],rows[next]] = [rows[next],rows[index]];
    }
    stale();
    renderRows(rows,next);
  };
  form.oninput = event => {
    if (event.target === e.waypoint_search || event.target === e.navigation_search_kind || event.target === e.allow_duplicate || candidateHost.contains(event.target)
        || layerHost.contains(event.target) || mapHost.contains(event.target)) return;
    if (event.target === e.route_string) {
      keepReference = false;
      routeMode = Boolean(e.route_string.value.trim());
      clearResolution();
    }
    else if (airportKeys.some(key => e[key] === event.target)) clearResolution();
    else stale();
    if (event.target === e.cycle) manualCycle = e.cycle.value;
    if (event.target === e.fixes || tbody.contains(event.target)) inspect(readRows());
  };
  inspect(readRows());

  function show(route, risk, result) {
    previewed = true;
    mapHost.hidden = !route;
    mapStatus.textContent = route?.distance_nm == null ? "Select the intended waypoint to complete the route." :
      `${fmt(Math.round(route.distance_nm))} nm · ${risk?.text || "No applicable airspace advisory."}`;
    if (!route) return;
    if (map) removeMap(map);
    map = makeOttoNavigationMap(mapHost);
    ottoNavigationMap(map, layerHost, mapSource, route, result, canSave ? appendPoint : null, pickCandidate);
    mapHost.scrollIntoView({block:"nearest"});
  }

  syncRouteMode();
  dialog.showModal();
  dialog.scrollTop = 0;
  if (!canSave) {
    form.querySelectorAll("input,select,textarea").forEach(node => { node.disabled = true; });
    form.querySelector("[name=preview]").onclick = () => show(saved.route, saved.assessment, values.navigation_reference ?
      {elements:values.navigation_reference.airways.concat(values.navigation_reference.procedures || []),dataset:values.navigation_reference.dataset} : null);
  }
  form.onsubmit = async event => {
    event.preventDefault();
    if (!canSave || submitting) return;
    submitting = true;
    try { await submitRouting(event.submitter); }
    finally { submitting = false; }
  };
  async function submitRouting(submit) {
    const valid = await Promise.all(confirmAirports.map(confirm => confirm()));
    if (!active() || !valid.every(Boolean)) return;
    for (const key of airportKeys) {
      if (!airports[e[key].value]) {
        const code = e[key].value;
        try {
          const match = (await searchAirports(code)).find(airport => airport.icao === code);
          if (match) airports[code] = match.name;
        } catch { /* The airport was already validated. */ }
        if (!active() || e[key].value !== code) return;
      }
      form.querySelector(`[data-airport-detail="${key}"]`).textContent = airports[e[key].value] || e[key].value;
    }
    suggestName();
    const action = submit?.name || "save";
    const original = Boolean(ofpToken && e.ofp_geometry.checked);
    if (routeMode && !original && !(resolution?.complete || resolution?.partial && e.defer_terminal.checked)) {
      feedback.textContent = "Resolve route elements or explicitly defer unresolved terminal procedures."; return;
    }
    const fixes = routeMode || keepReference || original ? [] : inspect(readRows(), true);
    if (!fixes) { feedback.textContent = "Correct the waypoint lines before continuing."; return; }
    if (e.origin.value === e.destination.value) { feedback.textContent = "Choose two different PAC airports."; return; }
    if (!e.all_types.checked && !e.types.selectedOptions.length) {
      feedback.textContent = "Select at least one aircraft type, or choose All aircraft types.";
      e.types.focus();
      return;
    }
    if (!form.reportValidity()) return;
    function reference(input) {
      const value = input.value.trim();
      if (!value) return null;
      if (/^\d{2}:[0-5]\d$/.test(value)) {
        const [hours,minutes] = value.split(":").map(Number);
        const total = hours * 60 + minutes;
        if (total >= 1 && total <= 1500) return total;
      }
      input.closest("details").open = true;
      input.focus();
      throw new Error("Enter reference times as HH:MM between 00:01 and 25:00.");
    }
    const ticket = ++version;
    feedback.textContent = "";
    if (submit) submit.disabled = true;
    try {
      const response = await post(path, {id:duplicate ? undefined : row?.id, version:duplicate ? undefined : row?.version,
        action, name:e.name.value, origin:e.origin.value, destination:e.destination.value,
        aircraft:e.all_types.checked ? [] : [...e.types.selectedOptions].map(option => option.value),
        source:e.source.value, source_ref:e.provenance.value, fixes, navigation_cycle:e.cycle.value.trim(),
        enroute_min:reference(e.enroute), block_min:reference(e.block),
        permission_confirmed:e.rights.checked, default:e.default_route.checked,
        ofp_reference:ofpToken, use_ofp_geometry:original, allow_duplicate:e.allow_duplicate.checked,
        ...(routeMode && !original ? {...routeInput(),validation} : keepReference ? {keep_reference:true,validation} : {validation})});
      if (!active()) return;
      if (action === "save") { dialog.close(); await refresh(); }
      else if (ticket === version) {
        validation = response.validation;
        const similar = ofpToken ? response.similar || [] : [];
        form.querySelector("[data-duplicate-choice]").hidden = !similar.length;
        const duplicates = form.querySelector("[data-similar-routings]");
        duplicates.hidden = !similar.length;
        duplicates.replaceChildren();
        for (const match of similar) {
          const existing = document.createElement("button"), update = document.createElement("button");
          for (const button of [existing,update]) {
            button.type = "button";
            button.className = "btn ghost small";
            duplicates.append(button);
          }
          existing.textContent = "Keep " + match.name;
          existing.onclick = () => { dialog.close(); seed?.onExisting?.(); };
          update.textContent = "Review or edit " + match.name;
          update.onclick = async () => {
            try {
              const saved = await api(path + "?" + new URLSearchParams({id:match.id}));
              if (active()) {
                map = removeMap(map);
                clearTimeout(searchTimer);
                ottoRoutingEditor(dialog,saved,false,{post,path,refresh,editable,searchAirports,fleet,airports});
              }
            } catch (error) { if (active()) feedback.textContent = error.message; }
          };
        }
        const changes = [response.difference?.geometry_changed ?
          `Geometry changed · ${fmt(Math.round(response.difference.previous_nm || 0))} → ${fmt(Math.round(response.difference.new_nm))} nm` : "",
          response.comparison ? `OFP ${fmt(Math.round(response.comparison.ofp_nm))} nm (${response.comparison.ofp_cycle || "cycle unavailable"}) · PAC ${fmt(Math.round(response.comparison.local_nm))} nm (${response.comparison.local_cycle || "cycle unavailable"})` : "",
          response.similar?.length && ofpToken ? `Similar routing: ${response.similar.map(row => row.name).join(", ")}` : ""];
        form.querySelector("[data-route-differences]").textContent = changes.filter(Boolean).join(" · ");
        show(response.route,response.assessment,response.navigation);
      }
    } catch (error) { if (active() && ticket === version) feedback.textContent = error.message; }
    finally { if (submit) submit.disabled = false; }
  }
  form.querySelectorAll("[data-state]").forEach(button => button.onclick = async () => {
    const action = button.dataset.state;
    if (action === "archive" && !window.confirm("Archive this preferred routing?")) return;
    button.disabled = true;
    try { await post(path,{id:row.id,version:row.version,action}); dialog.close(); await refresh(); }
    catch (error) { if (active()) feedback.textContent = error.message; }
    finally { button.disabled = false; }
  });
}


async function ottoRoutingFromDispatch(host, button, status, seed, searchAirports, post, current) {
  button.disabled = true;
  try {
    const path = OTTO_API + "/routings";
    const {fleet,airports} = await api(path + "?view=library");
    if (!current()) return;
    const editor = document.createElement("dialog");
    editor.className = "otto-dialog otto-routing-dialog";
    editor.setAttribute("aria-labelledby","ottoRoutingTitle");
    host.append(editor);
    ottoRoutingEditor(editor,null,false,{post,path,editable:true,searchAirports,fleet,airports,
      seed:{...seed,name:`${seed.origin} to ${seed.destination}`,
        onExisting:() => { if (current()) status.textContent = "Existing preferred routing kept. The dispatch plan is ready for review."; }},
      refresh:async () => { if (current()) status.textContent = "Preferred routing saved. The validated dispatch plan is ready for review."; }});
    editor.addEventListener("close",() => editor.remove(),{once:true});
    editor.querySelector("[data-resolution]").textContent =
      "Enter an independent route, or load authorized fields from the validated OFP.";
  } catch (error) { if (current()) status.textContent = error.message; }
  finally { button.disabled = false; }
}
