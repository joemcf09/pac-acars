/* Navigation reference staging and activation. */
async function ottoNavigationWorkspace(root, post, confirmation, current) {
  const path = OTTO_API + "/navigation";
  const data = await api(path);
  if (!current()) return;
  function versionCard(title,dataset) {
    if (!dataset) return `<section><h4>${title}</h4><p>No dataset.</p></section>`;
    const r = dataset.report;
    return `<section class="otto-routing-section"><h4>${title} · ${esc(dataset.name)}</h4>
      ${ottoDefinition([["Status",dataset.validated ? "Validated" : "Pending"],
        ["Sources",dataset.mixed ? "Mixed sources" : "Single source"],["Indexed size",fmt(dataset.size_bytes) + " bytes"],
        ["Imported",dataset.imported],["Fixes",r.fixes],["Unique fix identifiers",r.unique_fixes],
        ["Navaids",r.navaids],["Airways",r.airways],["Segments",r.segments],["Duplicate identifiers",r.duplicate_identifiers],
        ["Occupied 30° geographic cells",Object.keys(r.distribution).length]])}
      ${dataset.sources.map(source => ottoDefinition([["Source",source.source],["Version",source.version],
        ["License",source.license],["Effective date",source.effective_date || "Unknown"],["Cycle",source.cycle || "Unknown"],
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
    <div class="otto-config-grid">${versionCard("Active dataset",data.active)}
    ${versionCard("Previous dataset",data.previous)}</div>
    ${data.can_manage ? `${versionCard("Staged dataset",data.staged)}
      <form class="staff-form otto-routing-section" data-nav-form>
        <h4>Import reference data</h4><p>Upload a ZIP containing the source files. Add authorized supplemental sources to build a composite.</p>
        <div data-nav-packages></div>
        <div class="otto-header-actions"><button type="button" class="btn ghost small" data-add-source>Add source</button>
          <button class="btn" type="submit">Validate and stage</button></div>
      </form>
      <details class="otto-routing-section"><summary>Recent dataset changes</summary>
        <ul>${data.audit.map(row => `<li>${esc(row.at)} · ${esc(row.actor)} · ${esc(row.action)} · ${esc(row.version)}</li>`).join("")}</ul>
      </details>` : ""}`;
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
        <option value="nasr">FAA NASR CSV</option><option value="ourairports">OurAirports navaids CSV</option>
        <option value="pac-csv">PAC normalized CSV</option></select></label>
      ${[["name","Dataset name"],["source","Provider or source"],["version","Source revision"],["license","Reuse license"],
        ["url","Source URL"],["coverage","Geographic coverage"],["coverage_summary","Coverage assessment"],["attribution","Attribution"],["cycle","AIRAC or source cycle"]]
        .map(([key,label],i) => `<label class="field">${label} <input name="${key}" maxlength="${key === "cycle" ? 12 : 1000}" ${i<4 ? "required" : ""}></label>`).join("")}
      <label class="field">Effective date <input name="effective_date" type="date"></label>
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
  root.querySelectorAll("[data-nav-action]").forEach(button => button.onclick = () => {
    const action = button.dataset.navAction, dataset = action === "activate" ? data.staged : data.previous;
    if (window.confirm(`${action === "activate" ? "Activate" : "Restore"} ${dataset.name}?`)) {
      act(() => post(path,{action,id:dataset.id,revision:data.revision,confirmed:true}),"Updating the active reference…");
    }
  });
}
