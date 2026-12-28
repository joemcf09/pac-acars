/* Navigation reference staging and activation. */
async function ottoNavigationWorkspace(root, post, confirmation, current) {
  const path = OTTO_API + "/navigation";
  const data = await api(path);
  if (!current()) return;
  function versionCard(title,dataset) {
    if (!dataset) return `<section><h4>${title}</h4><p>No dataset.</p></section>`;
    const r = dataset.report;
    return `<section class="otto-routing-section"><h4>${title} · ${esc(dataset.name)}</h4>
      ${ottoDefinition([["Status",dataset === data.staged ? "Ready for activation" : dataset.health],["Integrity",dataset.validated ? "Validated" : "Pending"],
        ["Activated by",dataset.activated_by],["Activation time",dataset.activated_at],
        ["Sources",dataset.mixed ? "Mixed sources" : "Single source"],["Indexed size",fmt(dataset.size_bytes) + " bytes"],
        ["Imported",dataset.imported],["Fixes",r.fixes],["Unique fix identifiers",r.unique_fixes],
        ["Navaids",r.navaids],["Airways",r.airways],["Segments",r.segments],["Airports",r.airports ?? 0],["Runways",r.runways ?? 0],
        ["SIDs",r.sids ?? 0],["STARs",r.stars ?? 0],["Approaches",r.approaches ?? 0],
        ["Communications",r.communications ?? 0],["MSA sectors",r.msa_sectors ?? 0],["Duplicate identifiers",r.duplicate_identifiers],
        ["Occupied 30° geographic cells",Object.keys(r.distribution).length]])}
      ${dataset.sources.map(source => ottoDefinition([["Source",source.source],["Version",source.version],
        ["License",source.license],["Effective date",source.effective_date || "Unknown"],["Valid through",source.valid_through],
        ["Cycle",source.cycle || "Unknown"],["Package revision",source.revision],["Published provider",source.provider],
        ["Coverage",source.coverage || "See geographic distribution"],
        ["Coverage assessment",source.coverage_summary || "No source assessment attached"],["Attribution",source.attribution || "—"]])).join("")}
      <details><summary>Geographic cells and validation exceptions</summary>
        ${ottoDefinition(Object.entries(r.issues).map(([key,value]) => [key.replaceAll("_"," "),value]))}
        ${ottoDefinition(Object.entries(r.distribution))}</details>
      ${data.can_manage && dataset === data.staged ? '<button type="button" class="btn" data-nav-action="activate">Activate validated dataset</button>' : ""}
      ${data.can_manage && dataset === data.previous ? '<button type="button" class="btn ghost" data-nav-action="rollback">Restore this version</button>' : ""}</section>`;
  }
  root.innerHTML = `<h3>Navigation Data</h3><p class="muted">Flight simulation reference for PAC routing.
    Activating a dataset applies to new resolutions. Saved routings keep their validated geometry.</p>
    <p role="status" data-nav-status></p>
    <details class="otto-routing-section" data-airport-inspector>
      <summary>Airport reference inspector</summary>
      <label class="field">PAC airport identifier <input name="nav_airport" maxlength="5" placeholder="KCVG"></label>
      <button type="button" class="btn ghost small" data-inspect-airport>Inspect airport</button>
      <div data-airport-reference aria-live="polite"></div>
    </details>
    <div class="otto-config-grid">${versionCard("Active dataset",data.active)}
    ${versionCard("Previous dataset",data.previous)}</div>
    ${data.can_manage ? `${versionCard("Staged dataset",data.staged)}
      ${data.count_changes ? `<details class="otto-routing-section"><summary>Staged versus active record count changes</summary>
        ${ottoDefinition(Object.entries(data.count_changes).map(([key,value]) => [key.replaceAll("_"," "),value>0 ? "+"+value : value]))}</details>` : ""}
      ${data.inactive?.length ? `<details class="otto-routing-section"><summary>Inactive releases</summary>
        ${data.inactive.map(id => `<p>${esc(id)} <button type="button" class="btn ghost small" data-nav-remove="${esc(id)}">Remove</button></p>`).join("")}</details>` : ""}
      <form class="staff-form otto-routing-section" data-nav-form>
        <h4>Import reference data</h4><p>Upload a ZIP containing the source files. Add authorized supplemental sources to build a composite.</p>
        <div data-nav-packages></div>
        <div class="otto-header-actions"><button type="button" class="btn ghost small" data-add-source>Add source</button>
          <button class="btn" type="submit">Validate and stage</button></div>
      </form>
      <details class="otto-routing-section"><summary>Recent dataset changes</summary>
        <ul>${data.audit.map(row => `<li>${esc(row.at)} · ${esc(row.actor)} · ${esc(row.action)} · ${esc(row.version)}</li>`).join("")}</ul>
      </details>` : ""}`;
  wireAirportReference(root.querySelector("[data-airport-inspector]"),path,current);
  if (!data.can_manage) return;
  const status = root.querySelector("[data-nav-status]"), form = root.querySelector("[data-nav-form]");
  const host = form.querySelector("[data-nav-packages]");
  const add = form.querySelector("[data-add-source]");
  function sourceForm() {
    const field = document.createElement("fieldset");
    field.className = "otto-routing-section";
    field.innerHTML = `<legend>Source ${host.children.length + 1}</legend><div class="otto-config-grid">
      <label class="field">ZIP package <input required type="file" name="package" accept=".zip"></label>
      <label class="field">Format <select name="format"><option value="xplane">FlightGear / X-Plane</option>
        <option value="fsbuild">FSBuild 2.4.1 and above</option><option value="nasr">FAA NASR CSV</option><option value="ourairports">OurAirports navaids CSV</option>
        <option value="pac-csv">PAC normalized CSV</option></select></label>
      ${[["name","Dataset name"],["source","Provider or source"],["version","Source revision"],["license","Reuse license"],
        ["url","Source URL"],["coverage","Geographic coverage"],["coverage_summary","Coverage assessment"],["attribution","Attribution"],["cycle","AIRAC or source cycle"]]
        .map(([key,label],i) => `<label class="field">${label} <input name="${key}" maxlength="${key === "cycle" ? 12 : 1000}" ${i<4 ? "required" : ""}></label>`).join("")}
      <label class="field">Effective date <input name="effective_date" type="date"></label>
      <label class="field">Valid through <input name="valid_through" type="date"></label>
      <label class="field" data-fsbuild-rights hidden>Written authorization reference
        <input name="rights_reference" maxlength="1000"><small>Required for FSBuild. Cover hosted storage, staff access and map display.</small></label>
      <label class="field">Source precedence <input name="priority" type="number" min="0" max="100" value="0"></label>
      </div><label class="otto-routing-check"><input required type="checkbox" name="reuse_confirmed">
        I have confirmed PAC's rights to store, display and reuse this source.</label>`;
    if (host.children.length) {
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "btn ghost small";
      remove.textContent = "Remove source";
      remove.onclick = () => { field.remove(); add.disabled = false; };
      field.append(remove);
    }
    host.append(field);
    const format = field.querySelector("[name=format]");
    format.onchange = () => {
      const rights = field.querySelector("[data-fsbuild-rights]");
      rights.hidden = format.value!=="fsbuild";
      rights.querySelector("input").required = !rights.hidden;
    };
    add.disabled = host.children.length >= 8;
  }
  add.onclick = sourceForm;
  sourceForm();
  let busy = false;
  async function act(send, pending) {
    if (busy) return;
    busy = true;
    status.textContent = pending;
    try {
      await send();
      if (current()) await ottoNavigationWorkspace(root,post,confirmation,current);
    } catch (error) { if (current()) status.textContent = error.message; }
    finally { busy = false; }
  }
  form.onsubmit = event => {
    event.preventDefault();
    const body = new FormData(), sources = [];
    [...host.children].forEach((fieldset,i) => {
      const source = {};
      fieldset.querySelectorAll("input,select").forEach(input => {
        if (input.type === "file") body.set(String(i),input.files[0]);
        else source[input.name] = input.type === "checkbox" ? input.checked :
          input.type === "number" ? Number(input.value) : input.value;
      });
      sources.push(source);
    });
    body.set("sources",JSON.stringify(sources));
    body.set("revision",data.revision);
    act(() => api(path,{method:"POST",headers:{"X-Otto-Confirmation":confirmation},body}),
      "Validating and building the staged reference…");
  };
  root.querySelectorAll("[data-nav-remove]").forEach(button => button.onclick = () => {
    if (window.confirm("Permanently remove this inactive navigation release?")) {
      act(() => post(path,{action:"delete",id:button.dataset.navRemove,revision:data.revision,confirmed:true}),"Removing the inactive reference…");
    }
  });
  root.querySelectorAll("[data-nav-action]").forEach(button => button.onclick = () => {
    const action = button.dataset.navAction, dataset = action === "activate" ? data.staged : data.previous;
    if (window.confirm(`${action === "activate" ? "Activate" : "Restore"} ${dataset.name}?`)) {
      act(() => post(path,{action,id:dataset.id,revision:data.revision,confirmed:true}),"Updating the active reference…");
    }
  });
}

function wireAirportReference(root,path,current) {
  const input = root.querySelector("[name=nav_airport]"), host = root.querySelector("[data-airport-reference]");
  let ticket = 0;
  async function show(offset=0,variant) {
    const attempt = ++ticket;
    try {
      const params = new URLSearchParams({lookup:"airport",airport:input.value.trim().toUpperCase(),offset});
      if (variant) params.set("variant",variant);
      const {airport} = await api(path+"?"+params);
      if (!current() || attempt!==ticket) return;
      const text = fields => fields.filter(v => v!==undefined && v!==null && v!=="").join(" · ");
      const list = (title,rows,describe) => `<details open><summary>${title}</summary><ul>
        ${rows.slice(0,50).map(row => `<li>${esc(describe(row))}</li>`).join("") || "<li>No records available.</li>"}</ul></details>`;
      const proc = airport.procedures.slice(0,50);
      host.innerHTML = `<h4>${esc(airport.pac ? text([airport.pac.icao,airport.pac.name]) : input.value)}</h4>
        ${list("Imported airport references",airport.airports,r => text([r.source,r.name,r.lat,r.lon,
          r.pac_offset_nm==null ? "" : r.pac_offset_nm+" NM from PAC"]))}
        ${list("PAC runway references",airport.pac_runways || [],r => text([r.id,r.length_ft ? r.length_ft+" ft" : "",r.hdg]))}
        ${list("Imported runways",airport.runways,r => text([r.ident,r.length_ft ? r.length_ft+" ft" : "",r.heading_deg,r.source]))}
        ${list("Frequencies",airport.communications,r => text([r.service,r.frequency_mhz+" MHz",r.attributes,r.source]))}
        ${list("Minimum sector altitudes",airport.msa,r => text([r.reference,r.start_deg==null ? "Source bearing "+r.end_deg+"°" : r.start_deg+"°–"+r.end_deg+"°",r.altitude_ft+" ft",r.radius_nm==null ? "" : r.radius_nm+" NM",r.source]))}
        <details open><summary>Terminal procedures and approaches</summary><div class="otto-header-actions">${proc.map(row =>
          `<button type="button" class="btn ghost small" data-variant="${row.id}">${esc(text([row.kind,row.name,row.runway,row.transition,row.source]))}</button>`).join("") || "No records available."}</div>
        ${airport.legs ? list("Procedure legs",airport.legs,row => text([row.sequence,row.ident,row.lat,row.lon,row.directive,row.altitude,row.attributes])) : ""}</details>
        <div class="otto-header-actions"><button type="button" class="btn ghost small" data-airport-page="-50" ${offset===0 ? "disabled" : ""}>Previous</button>
          <button type="button" class="btn ghost small" data-airport-page="50" ${Object.values(airport).some(v => Array.isArray(v) && v.length>50) ? "" : "disabled"}>Next</button></div>`;
      host.querySelectorAll("[data-variant]").forEach(button => button.onclick = () => show(offset,button.dataset.variant));
      host.querySelectorAll("[data-airport-page]").forEach(button => button.onclick = () => show(offset+Number(button.dataset.airportPage)));
    } catch (error) { if (current() && attempt===ticket) host.textContent = error.message; }
  }
  root.querySelector("[data-inspect-airport]").onclick = () => show();
}
