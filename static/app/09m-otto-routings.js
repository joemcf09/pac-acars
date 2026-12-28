/* Preferred routing library and editor. */
async function ottoRoutingWorkspace(root, post, refresh, editable, searchAirports, current) {
  const path = OTTO_API + "/routings";
  const {routings, airports, fleet} = await api(path + "?view=library");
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
    </div>
    <p data-routing-feedback role="status"></p>
    <p data-routing-count class="staff-table-count" aria-live="polite"></p>
    <div class="staff-table-scroll" tabindex="0" role="region" aria-label="Preferred routing results">
      <table class="staff-table otto-table otto-routing-table" aria-label="Preferred routings"><thead></thead><tbody></tbody></table>
    </div>`;
  const dialog = document.createElement("dialog");
  dialog.className = "otto-dialog otto-routing-dialog";
  dialog.setAttribute("aria-labelledby", "ottoRoutingTitle");
  root.append(dialog);
  const table = root.querySelector("table"), feedback = root.querySelector("[data-routing-feedback]");
  const filters = {query:"", origin:"", destination:"", type:"", status:"", sort:"updated", dir:"desc"};
  const columns = [["name","Routing name"], ["origin","Origin"], ["destination","Destination"],
    ["types","Aircraft"], ["distance_nm","Distance"], ["waypoint_count","Waypoints"], ["status","Status"],
    ["is_default","Default"], ["updated","Last updated"]];
  const airportCell = code => `<strong>${esc(code)}</strong><small class="staff-table-meta">${esc(airports[code] || "")}</small>`;
  let viewRequest = 0;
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
    table.tBodies[0].innerHTML = rows.map((row,i) => `<tr>
      <td><strong>${esc(row.name)}</strong></td><td>${airportCell(row.origin)}</td><td>${airportCell(row.destination)}</td>
      <td>${esc(row.types.join(", ") || "All aircraft types")}</td>
      <td>${row.distance_nm == null ? "—" : fmt(Math.round(row.distance_nm)) + " nm"}</td><td>${row.waypoint_count ?? "—"}</td>
      <td>${esc(row.status[0].toUpperCase() + row.status.slice(1))}</td><td>${row.is_default ? "Yes" : "—"}</td>
      <td>${esc(aviation.stamp(row.updated))}</td><td><div class="otto-header-actions">
        <button class="btn ghost small" type="button" data-route="${i}">${editable && row.status !== "archived" ? "View or edit" : "View"}</button>
        ${editable ? `<button class="btn ghost small" type="button" data-duplicate="${i}">Duplicate</button>` : ""}
      </div></td></tr>`).join("") || '<tr><td colspan="10">No matching routings.</td></tr>';
    root.querySelector("[data-routing-count]").textContent = rows.length + (rows.length === 1 ? " routing" : " routings");
    wireOttoTable(table, filters, () => {
      render();
      table.querySelector(`[data-sort="${filters.sort}"]`)?.focus();
    });
    table.querySelectorAll("[data-route]").forEach(button => button.onclick = () => open(rows[button.dataset.route], false));
    table.querySelectorAll("[data-duplicate]").forEach(button => button.onclick = () => open(rows[button.dataset.duplicate], true));
  }
  root.querySelectorAll("[data-filter]").forEach(input => input.oninput = () => {
    filters[input.dataset.filter] = input.value;
    render();
  });
  root.querySelector("[data-add-routing]")?.addEventListener("click", () => open(null, false));
  render();
}

function ottoRoutingEditor(dialog, saved, duplicate, {post, path, refresh, editable, searchAirports, fleet, airports}) {
  const row = saved?.routing, values = row?.data || {};
  const canSave = editable && (duplicate || row?.status !== "archived");
  const duration = minutes => minutes == null ? "" :
    String(Math.floor(minutes / 60)).padStart(2,"0") + ":" + String(minutes % 60).padStart(2,"0");
  const airportField = (key, label) => `<label class="field">${label} <span class="muted">(required)</span>
    <input name="${key}" aria-describedby="ottoRouting-${key}-detail" required value="${esc(row?.[key] || "")}" placeholder="ICAO, IATA, city or airport">
    <small id="ottoRouting-${key}-detail" data-airport-detail="${key}">${esc(airports[row?.[key]] || "Search the PAC airport catalogue.")}</small></label>`;
  dialog.innerHTML = `<form class="staff-form otto-routing-form" novalidate>
    <div class="staff-page-bar otto-routing-title"><h3 id="ottoRoutingTitle">${duplicate ? "Duplicate preferred routing" : row ?
      canSave ? "Edit preferred routing" : "View preferred routing" : "Add preferred routing"}</h3>
      <button type="button" data-close class="btn ghost small">Close</button></div>
    <fieldset class="otto-routing-section"><legend>Route details</legend>
      <div class="otto-config-grid">${airportField("origin","Origin")}${airportField("destination","Destination")}</div>
      <label class="field">Routing name <span class="muted">(required)</span>
        <input name="name" required maxlength="80" value="${esc(duplicate ? values.name.slice(0,73) + " (copy)" : values.name || "")}">
        <small>Use the suggested airport pair or enter a name Staff will recognize at dispatch.</small></label>
      <div class="otto-config-grid">
        <div class="otto-routing-options">
          <label class="otto-routing-check"><input type="checkbox" name="all_types" ${!row?.types.length ? "checked" : ""}> All aircraft types</label>
          <label class="field" data-aircraft-scope>Applicable aircraft types
            <select name="types" multiple size="4" aria-describedby="ottoRouting-aircraft-help">
              ${Object.keys(fleet).sort().map(code => `<option value="${esc(code)}" ${row?.types.includes(code) ? "selected" : ""}>${esc(code + " — " + fleet[code])}</option>`).join("")}
            </select><small id="ottoRouting-aircraft-help">Select one or more types. Hold Ctrl or Command to select multiple entries.</small></label>
        </div>
        <div class="otto-routing-options">
          <label class="otto-routing-check"><input type="checkbox" name="default_route" ${row?.is_default && !duplicate ? "checked" : ""}> Set as default</label>
          <small>Otto uses this default for the selected direction and aircraft scope where applicable.</small>
        </div>
      </div>
    </fieldset>
    <fieldset class="otto-routing-section"><legend>Enroute waypoints <span class="muted">(required)</span></legend>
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
      <ul data-waypoint-errors class="otto-waypoint-errors" aria-live="polite" hidden></ul>
      <div class="otto-header-actions"><button class="btn ghost small" type="${canSave ? "submit" : "button"}" name="preview">Map preview</button></div>
      <p data-map-status role="status"></p><div data-preview-map class="otto-route-map" role="region" aria-label="Route preview map" hidden></div>
    </fieldset>
    <fieldset class="otto-routing-section"><legend>Source and permissions</legend>
      <div class="otto-config-grid">
        <label class="field">Source <span class="muted">(required)</span><select name="source" required><option>Staff-authored</option>
          <option ${values.source === "Independently licensed" ? "selected" : ""}>Independently licensed</option></select>
          <small>Choose how you obtained reusable coordinates.</small></label>
        <label class="field">Source description <span class="muted">(required)</span><input name="provenance" required maxlength="250" value="${esc(values.source_ref || "")}">
          <small>Record who authored the fixes or the dataset and permission. For example, “PAC dispatch training route, authored in-house” or “Waypoint dataset licensed to PAC, license reference 2026-01”.</small></label>
      </div>
      <label class="otto-routing-check"><input type="checkbox" name="rights" ${row && !duplicate ? "checked" : ""} required>
        <span>Confirm authority to reuse these enroute coordinates <span class="muted">(required)</span></span></label>
      <p class="muted">Keep SimBrief OFPs in the per-flight import. Save coordinates here only when you have separate rights to reuse them.</p>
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
  const active = () => dialog.open && form.isConnected;
  const stale = () => {
    ++version;
    if (previewed) mapStatus.textContent = "Preview is out of date. Update the map to review these changes.";
  };
  dialog.onclose = () => {
    ++version;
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
    stale();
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
    stale();
    if (event.target === e.fixes || tbody.contains(event.target)) inspect(readRows());
  };
  inspect(readRows());

  function show(route, risk) {
    previewed = true;
    mapHost.hidden = !route;
    const distance = route ? `${fmt(Math.round(route.distance_nm))} nm · ` : "";
    mapStatus.textContent = distance + (route ? risk?.text || "No applicable airspace advisory." : "Airport geometry is unavailable.");
    if (!route) return;
    if (map) removeMap(map);
    const base = makeBaseMap(mapHost, {theme:"dark", style:S.settings.map_style || "dark"});
    map = base.map;
    const points = unwrap(route.points);
    L.polyline(points, {color:"#22b8cf", weight:3}).addTo(map);
    points.forEach((point, i) => {
      const airport = !i || i === points.length-1;
      L.circleMarker(point, {radius:airport ? 7 : 4, color:airport ? "#f5b74e" : "#22b8cf"})
        .addTo(map).bindTooltip(esc(route.points[i][2]), {permanent:airport, direction:"top"});
    });
    map.fitBounds(points, {padding:[22,26], maxZoom:7});
    mapHost.scrollIntoView({block:"nearest"});
  }

  dialog.showModal();
  dialog.scrollTop = 0;
  if (!canSave) {
    form.querySelectorAll("input,select,textarea").forEach(node => { node.disabled = true; });
    form.querySelector("[name=preview]").onclick = () => show(saved.route, saved.assessment);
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
    const fixes = inspect(readRows(), true);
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
        permission_confirmed:e.rights.checked, default:e.default_route.checked});
      if (!active()) return;
      if (action === "save") { dialog.close(); await refresh(); }
      else if (ticket === version) show(response.route,response.assessment);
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
