async function staffAirspace() {
  const host = $("#staffBody"), path = "/api/staff/airspace";
  const state = await api(path);
  if (!host.isConnected) return;
  const when = value => value == null ? "—" : value < 0 ? "Legacy policy" :
    new Date(value * 1000).toISOString().replace("T", " ").slice(0, 16) + " UTC";
  const shortTime = value => value == null || value < 0 ? "" : new Date(value * 1000).toISOString().slice(0, 16);
  const label = row => ({published: row.effective * 1000 > Date.now() ? "Scheduled" :
    row.expires != null && row.expires * 1000 <= Date.now() ?
      (row.expiry_mode === "hold" ? "Review due" : "Expired") : "Active",
    draft: "Draft", disabled: "Disabled", archived: "Archived"})[row.state];
  host.innerHTML = `
    <div class="airspace-workspace">
    <h2>Airspace Management</h2>
    <div class="notice" role="status">${state.enabled ? "Airspace enforcement is on." : "Airspace enforcement is off."}
      ${state.permissions.approve ? ` <button type="button" class="btn ghost small" data-airspace-toggle>${state.enabled ? "Turn off" : "Turn on"}</button>` : ""}
    </div>
    <div class="staff-toolbar" role="group" aria-label="Airspace sections">
      ${["Active", "Scheduled", "Boundary library", "History"].map(tab =>
        `<button class="btn ghost small" type="button" data-airspace-tab="${esc(tab)}">${esc(tab)}</button>`).join("")}
      ${state.permissions.prepare ? '<button class="btn primary small" type="button" data-airspace-new>New restriction</button>' : ""}
    </div>
    <div data-airspace-view></div>
    <div data-airspace-details></div></div>`;
  const view = host.querySelector("[data-airspace-view]"), detail = host.querySelector("[data-airspace-details]");
  let map, drawn, overlay;
  function clearMap() {
    if (map) removeMap(map);
    map = drawn = overlay = null;
  }
  function setupMap(target, geometry) {
    clearMap();
    map = makeOttoNavigationMap(target, "offline");
    map.setView([22, -80], 3);
    observeMapSize(map);
    overlay = L.featureGroup().addTo(map);
    airspaceMapGeometry(geometry);
  }
  function airspaceMapGeometry(geometry) {
    overlay.clearLayers();
    if (!geometry) return;
    const layer = L.geoJSON(geometry, {style:{color:"#38c7df",weight:2,fillOpacity:.18}}).addTo(overlay);
    if (layer.getBounds().isValid()) map.fitBounds(layer.getBounds(), {padding:[14,14],maxZoom:7,animate:false});
  }
  async function reload() {
    if (host.isConnected) await staffAirspace();
  }
  async function mutate(action, body) {
    try {
      const result = await api(path + "/" + action, {method:"POST",body});
      await reload();
      return result;
    } catch (error) {
      toast(error.message);
      return null;
    }
  }
  async function showRestriction(id) {
    const {history} = await api(path + "?id=" + encodeURIComponent(id));
    const row = history[0];
    clearMap();
    detail.innerHTML = `<section class="card" aria-label="Restriction details">
      <h3>${esc(row.name)}</h3><p>${esc(row.note)}</p>
      <p>${esc(label(row))} · ${esc(row.level)} · ${esc(when(row.effective))} to ${esc(when(row.expires))}</p>
      ${row.authority || row.source_reference ? `<p>${esc([row.authority,row.source_reference].filter(Boolean).join(" · "))}</p>` : ""}
      ${row.references?.length ? `<p>${esc(row.references.map(ref => ref.name + " · " + ref.source + " " + ref.version).join(", "))}</p>` : ""}
      ${row.operational_notes ? `<p>${esc(row.operational_notes)}</p>` : ""}
      <div class="staff-toolbar">
        <button class="btn ghost small" type="button" data-impact>Preview impact</button>
        ${state.permissions.prepare ? '<button class="btn ghost small" type="button" data-edit>Edit or extend</button><button class="btn ghost small" type="button" data-duplicate>Duplicate</button>' : ""}
        ${state.permissions.approve && row.state === "draft" ? '<button class="btn primary small" type="button" data-publish disabled>Publish reviewed draft</button>' : ""}
        ${state.permissions.approve && row.state !== "archived" ? '<button class="btn ghost small" type="button" data-disable>Disable</button><button class="btn ghost small" type="button" data-archive>Archive</button>' : ""}
      </div>
      <div data-airspace-impact role="status"></div>
      ${row.geometry ? '<div data-airspace-map class="airspace-map"></div>' : ""}
      <h4>Revision history</h4>
      <ul>${history.map(r => `<li>${esc(when(r.recorded))} · ${esc(r.actor)} · ${esc(r.action)} · Revision ${r.revision}</li>`).join("")}</ul>
    </section>`;
    if (row.geometry) setupMap(detail.querySelector("[data-airspace-map]"), row.geometry);
    const identity = {id:row.id,revision:row.revision};
    let approval;
    for (const action of ["duplicate","publish","disable","archive"]) {
      detail.querySelector("[data-" + action + "]")?.addEventListener("click", async () => {
        if (["publish","disable","archive"].includes(action) && !window.confirm(action + " " + row.name + "?")) return;
        const result = await mutate(action, {...identity,approval});
        if (action === "duplicate" && result) host.querySelector('[data-airspace-tab="History"]')?.click();
      });
    }
    detail.querySelector("[data-edit]")?.addEventListener("click", () => openEditor(row));
    detail.querySelector("[data-impact]").onclick = async () => {
      const resultHost = detail.querySelector("[data-airspace-impact]");
      resultHost.textContent = "Checking local operations…";
      try {
        const preview = await api(path + "?impact=" + encodeURIComponent(id) + "&revision=" + row.revision);
        const {impact} = preview;
        approval = preview.approval;
        resultHost.innerHTML = `
          <p>${impact.airport_count} affected airports${impact.airports.length ? " · " + esc(impact.airports.join(", ")) : ""}</p>
          ${[["routings","Preferred routings"],["schedules","Schedules"],["flights","Otto operations"]].map(([key,title]) =>
            `<p><b>${title}</b> · ${impact[key].length}${impact.truncated[key] ? " in the first 100 records" : ""}</p>
             ${impact[key].length ? `<ul>${impact[key].map(item => `<li>${esc([item.name,item.origin,item.destination,item.status].filter(Boolean).join(" · "))}</li>`).join("")}</ul>` : ""}`).join("")}`;
        const publish = detail.querySelector("[data-publish]");
        if (publish) publish.disabled = false;
      } catch (error) { resultHost.textContent = error.message; }
    };
  }
  function openEditor(row = {}) {
    clearMap();
    detail.innerHTML = `<form class="card" data-airspace-form>
      <h3>${row.id ? "Prepare a revision" : "New restriction"}</h3>
      <div class="airspace-fields">
        <label>Name <input name="name" required maxlength="120" value="${esc(row.name || "")}"></label>
        <label>Classification <select name="level"><option value="restricted">Restricted</option><option value="caution" ${row.level === "caution" ? "selected" : ""}>Caution</option></select></label>
        <label>Hazard pay % <input name="pct" type="number" min="0" max="50" value="${row.pct || 0}"></label>
        <label>Effective UTC <input name="effective" type="datetime-local" value="${esc(shortTime(row.effective))}"></label>
        <label>Expiration UTC <input name="expires" type="datetime-local" value="${esc(shortTime(row.expires))}"></label>
        <label>At expiration <select name="expiry_mode"><option value="automatic">Expire</option><option value="hold" ${row.expiry_mode === "hold" ? "selected" : ""}>Hold for Staff review</option></select></label>
        <label>Lower altitude (ft) <input name="lower_ft" type="number" value="${row.lower_ft ?? ""}"></label>
        <label>Upper altitude (ft) <input name="upper_ft" type="number" value="${row.upper_ft ?? ""}"></label>
        <label>Issuing authority <input name="authority" value="${esc(row.authority || "")}"></label>
        <label>Source reference <input name="source_reference" value="${esc(row.source_reference || "")}"></label>
        <label>Source URL <input name="source_url" type="url" value="${esc(row.source_url || "")}"></label>
        <label>Airports <input name="airports" value="${esc((row.airports || []).join(", "))}"></label>
        <label>ICAO prefixes <input name="prefixes" value="${esc((row.prefixes || []).join(", "))}"></label>
      </div>
      <label>Description <textarea name="note" rows="2">${esc(row.note || "")}</textarea></label>
      <label>Operational notes <textarea name="operational_notes" rows="2">${esc(row.operational_notes || "")}</textarea></label>
      <div class="staff-toolbar">
        <label>Find boundary <input type="search" data-boundary-search placeholder="Country, FIR or identifier"></label>
        <button class="btn ghost small" type="button" data-search>Search</button>
        <select aria-label="Boundary search results" data-boundary-results></select>
        <button class="btn ghost small" type="button" data-add>Add boundary</button>
      </div>
      <div data-selected-boundaries aria-label="Selected boundaries" class="staff-toolbar"></div>
      <label>Custom GeoJSON <textarea name="geometry" rows="3">${row.geometry ? esc(JSON.stringify(row.geometry)) : ""}</textarea></label>
      <div class="staff-toolbar">
        <button class="btn ghost small" type="button" data-draw>Draw polygon</button>
        <button class="btn ghost small" type="button" data-finish disabled>Close polygon</button>
      </div>
      <div data-edit-map class="airspace-map"></div>
      <p class="notice" role="status" hidden></p>
      <button class="btn primary" type="submit">Save draft</button>
      <button class="btn ghost" type="submit" data-save-boundary>Save reusable boundary</button>
    </form>`;
    const form = detail.querySelector("form"), chosen = new Map();
    setupMap(form.querySelector("[data-edit-map]"), row.geometry);
    const message = text => {
      const el = form.querySelector('[role="status"]');
      el.hidden = !text;
      el.textContent = text;
    };
    async function search() {
      try {
        const {entries} = await api(path + "?library=" + encodeURIComponent(form.querySelector("[data-boundary-search]").value));
        form.querySelector("[data-boundary-results]").replaceChildren(...entries.map(item =>
          new Option(item.id.split(":")[1] + " · " + item.name, item.id)));
      } catch (error) { message(error.message); }
    }
    form.querySelector("[data-search]").onclick = search;
    form.querySelector("[data-add]").onclick = async () => {
      const key = form.querySelector("[data-boundary-results]").value;
      if (!key || chosen.has(key)) return;
      try {
        const item = await api(path + "?library=&boundary=" + encodeURIComponent(key));
        if (!item.geometry && !item.airports?.length && !item.prefixes?.length) {
          message(item.coverage);
          return;
        }
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "btn ghost small";
        remove.textContent = item.name + " ×";
        remove.onclick = () => { chosen.delete(key); remove.remove(); };
        chosen.set(key, item);
        form.querySelector("[data-selected-boundaries]").append(remove);
        airspaceMapGeometry(item.geometry);
        message(item.coverage);
      } catch (error) { message(error.message); }
    };
    let drawing = false, points = [];
    form.querySelector("[data-draw]").onclick = () => {
      if (drawn) drawn.remove();
      points = [];
      drawing = true;
      form.querySelector("[data-finish]").disabled = false;
      message("Click the map to add at least three corners, then close the polygon.");
    };
    map.on("click", event => {
      if (!drawing) return;
      points.push([event.latlng.lat, event.latlng.lng]);
      if (drawn) drawn.remove();
      drawn = L.polyline(points, {color:"#f5b74e"}).addTo(map);
    });
    form.querySelector("[data-finish]").onclick = () => {
      if (points.length < 3) { message("Add at least three corners."); return; }
      drawing = false;
      form.querySelector("[data-finish]").disabled = true;
      const ring = [...points,points[0]].map(([lat,lon]) => [((lon+540)%360)-180,lat]);
      const polygon = {type:"Polygon",coordinates:[ring]};
      form.elements.geometry.value = JSON.stringify(polygon);
      drawn.remove();
      airspaceMapGeometry(polygon);
      message("");
    };
    form.onsubmit = async event => {
      event.preventDefault();
      try {
        const body = Object.fromEntries(new FormData(form));
        if (row.id) Object.assign(body,{id:row.id,revision:row.revision});
        body.boundaries = [...chosen.keys()];
        for (const key of ["airports","prefixes"]) body[key] = body[key].split(/[\s,]+/).filter(Boolean);
        for (const key of ["effective","expires"]) body[key] = body[key] ? body[key] + ":00Z" : null;
        for (const key of ["pct","lower_ft","upper_ft"]) body[key] = body[key] === "" ? null : Number(body[key]);
        body.geometry = body.geometry.trim() ? JSON.parse(body.geometry) : null;
        const boundary = event.submitter?.hasAttribute("data-save-boundary");
        if (boundary) body.boundaries = [];
        const result = await mutate(boundary ? "boundary" : "prepare",body);
        if (result) host.querySelector('[data-airspace-tab="' + (boundary ? 'Boundary library' : 'History') + '"]')?.click();
      } catch (error) { message(error.message); }
    };
  }
  async function libraryView() {
    view.innerHTML = `<label>Search boundaries <input type="search" data-library-search></label>
      <label>Type <select data-library-kind><option value="">All</option><option value="country">Countries</option>
        <option value="fir">FIRs</option><option value="sector">VATSpy sectors</option><option value="custom">PAC polygons</option></select></label>
      <div data-library-results></div>
      ${state.permissions.approve ? `<form class="card" data-reference-refresh>
        <h3>Refresh reference release</h3>
        <label>Source <select name="source"><option value="country">Natural Earth</option><option value="fir">VATSpy</option></select></label>
        <label>Validated release JSON <input type="file" name="dataset" accept=".json,application/json" required></label>
        <button class="btn ghost" type="submit">Import release</button>
      </form>` : ""}`;
    const refresh = view.querySelector("[data-reference-refresh]");
    if (refresh) refresh.onsubmit = async event => {
      event.preventDefault();
      try {
        const file = refresh.elements.dataset.files[0];
        if (file.size > 16 * 1024 * 1024) throw new Error("The reference file exceeds 16 MB.");
        await mutate("refresh",{source:refresh.elements.source.value,dataset:JSON.parse(await file.text())});
      } catch (error) { toast(error.message); }
    };
    const field = view.querySelector("[data-library-search]"), kind = view.querySelector("[data-library-kind]");
    let version = 0;
    const render = async () => {
      const sequence = ++version;
      const result = await api(path + "?library=" + encodeURIComponent(field.value) + "&kind=" + kind.value);
      const target = view.querySelector("[data-library-results]");
      if (sequence !== version || !target) return;
      target.innerHTML = `<p role="status">${result.total} boundaries${result.total > result.entries.length ? " · Refine the search to see more" : ""}</p>
        <ul>${result.entries.map(row => `<li><button class="btn ghost small" type="button" data-boundary="${esc(row.id)}">
          ${esc(row.id.split(":")[1] + " · " + row.name)}</button> ${esc(row.coverage)}</li>`).join("")}</ul>`;
      target.querySelectorAll("[data-boundary]").forEach(button => button.onclick = async () => {
        const row = await api(path + "?library=&boundary=" + encodeURIComponent(button.dataset.boundary));
        clearMap();
        detail.innerHTML = `<section class="card"><h3>${esc(row.name)}</h3><p>${esc(row.coverage)}</p>
          <p>${esc([row.attribution,row.version,row.retrieved,row.license].filter(Boolean).join(" · "))}</p>
          ${row.geometry ? '<div data-airspace-map class="airspace-map"></div>' : ""}</section>`;
        if (row.geometry) setupMap(detail.querySelector("[data-airspace-map]"), row.geometry);
      });
    };
    let timer;
    field.oninput = () => { clearTimeout(timer); timer = setTimeout(() => render().catch(e => toast(e.message)), 220); };
    kind.onchange = () => render().catch(e => toast(e.message));
    await render();
  }
  function select(tab) {
    clearMap();
    detail.replaceChildren();
    host.querySelectorAll("[data-airspace-tab]").forEach(button =>
      button.setAttribute("aria-pressed", String(button.dataset.airspaceTab === tab)));
    if (tab === "Boundary library") {
      libraryView().catch(error => toast(error.message));
      return;
    }
    const rows = {Active:state.active,Scheduled:state.scheduled,History:state.restrictions}[tab];
    view.innerHTML = `${tab === "Active" && state.upcoming.length ?
      '<p class="notice">Expiration review due within seven days · ' + esc(state.upcoming.map(r => r.name).join(", ")) + '</p>' : ""}
      ${tab === "Active" && state.impacts.length ? `<section class="card">
        <h3>Operational exceptions</h3>
        <ul>${state.impacts.flatMap(item =>
          [["routings","Preferred routing requires revalidation"],["schedules","Review scheduled departure"],
           ["flights","Review flight"]].flatMap(([key,title]) => item[key].map(entry =>
            `<li>${title} · ${esc([entry.name,entry.origin,entry.destination].filter(Boolean).join(" · "))}</li>`))).join("")}</ul>
      </section>` : ""}
      ${rows.length ? `<ul>${rows.map(row => `<li><button class="btn ghost small" type="button" data-restriction="${esc(row.id)}">
        ${esc(row.name)}</button> ${esc(label(row))} · ${esc(row.level)} · ${esc(when(row.effective))}</li>`).join("")}</ul>` : '<p class="muted">No restrictions in this section.</p>'}
      ${tab === "History" ? `<h3>Audit history</h3><ul>${state.audit.map(row =>
        `<li>${esc(when(row.recorded))} · ${esc(row.actor)} · ${esc(row.action.replaceAll("_", " "))}</li>`).join("")}</ul>` : ""}`;
    view.querySelectorAll("[data-restriction]").forEach(button =>
      button.onclick = () => showRestriction(button.dataset.restriction).catch(error => toast(error.message)));
  }
  host.querySelector("[data-airspace-toggle]")?.addEventListener("click", async () => {
    if (window.confirm((state.enabled ? "Disable" : "Enable") + " PAC airspace enforcement?")) {
      await mutate("enforcement", {enabled:!state.enabled});
      await loadZones();
    }
  });
  host.querySelectorAll("[data-airspace-tab]").forEach(button => button.onclick = () => select(button.dataset.airspaceTab));
  host.querySelector("[data-airspace-new]")?.addEventListener("click", () => openEditor());
  select("Active");
}
