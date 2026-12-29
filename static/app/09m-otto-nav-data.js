/* Navigation reference staging and activation. */
async function ottoNavigationWorkspace(root, post, confirmation, current) {
  const path = OTTO_API + "/navigation";
  const data = await api(path);
  if (!current()) return;
  function versionCard(title,dataset) {
    if (!dataset) return "";
    const r = dataset.report;
    return `<section class="otto-routing-section otto-nav-release" ${dataset === data.staged ? "data-nav-staged" : ""}><h4>${title} · ${esc(dataset.name)}</h4>
      <p class="muted">${esc(dataset.mixed ? "Multiple sources" : dataset.cycle ? "AIRAC " + dataset.cycle : dataset.sources[0]?.source || "")}
        · ${fmt(r.fixes)} fixes · ${fmt(r.airways)} airways</p>
      <details><summary>Release details and validation</summary>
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
      <h5>Geographic cells and validation exceptions</h5>
        ${ottoDefinition(Object.entries(r.issues).map(([key,value]) => [key.replaceAll("_"," "),value]))}
        ${ottoDefinition(Object.entries(r.distribution))}</details>
      ${data.can_manage && dataset === data.staged ? '<button type="button" class="btn" data-nav-action="activate">Activate validated dataset</button>' : ""}
      ${data.can_manage && dataset === data.previous ? '<button type="button" class="btn ghost" data-nav-action="rollback">Restore this version</button>' : ""}</section>`;
  }
  root.innerHTML = `<div class="otto-nav-workspace">
    <div class="otto-nav-title"><h3>Navigation Data</h3><p class="muted">Manage the navigation reference Otto uses to resolve routes.</p></div>
    ${data.active || data.staged ? "" : `<p class="otto-nav-empty"><strong>No active dataset</strong>
      <span>${data.can_manage ? "Upload an authorized source to get started." : "A site administrator can stage and activate a source."}</span></p>`}
    ${versionCard("Active dataset",data.active)}
    ${data.can_manage ? `${versionCard("Staged dataset",data.staged)}
      ${data.count_changes ? `<details class="otto-routing-section"><summary>Staged versus active record count changes</summary>
        ${ottoDefinition(Object.entries(data.count_changes).map(([key,value]) => [key.replaceAll("_"," "),value>0 ? "+"+value : value]))}</details>` : ""}
      <p role="status" data-nav-status></p>
      <form class="staff-form otto-routing-section otto-nav-import" data-nav-form>
        <h4>Import navigation data</h4>
        <div data-nav-packages></div>
        <div class="otto-header-actions"><button class="btn" type="submit">Validate and stage</button>
          <button type="button" class="btn ghost small" data-add-source>Add another source</button></div>
        <p class="muted">Staging lets you review the import before activation.</p>
      </form>` : ""}
    <details class="otto-routing-section" data-airport-inspector>
      <summary>Airport reference inspector</summary>
      <div class="otto-nav-inspector">
        <label class="field">PAC airport identifier <input name="nav_airport" maxlength="5" placeholder="KCVG"></label>
        <button type="button" class="btn ghost small" data-inspect-airport>Inspect airport</button>
      </div><div data-airport-reference aria-live="polite"></div>
    </details>
    ${data.previous || data.can_manage && (data.audit.length || data.inactive?.length) ? `
      <details class="otto-routing-section"><summary>Previous releases and activity</summary>
        ${versionCard("Previous dataset",data.previous)}
        ${data.can_manage ? `${(data.inactive || []).map(id => `<p>${esc(id)} <button type="button" class="btn ghost small"
          data-nav-remove="${esc(id)}">Remove</button></p>`).join("")}
        <ul>${data.audit.map(row => `<li>${esc(row.at)} · ${esc(row.actor)} · ${esc(row.action)} · ${esc(row.version)}</li>`).join("")}</ul>` : ""}
      </details>` : ""}
  </div>`;
  wireAirportReference(root.querySelector("[data-airport-inspector]"),path,current);
  if (!data.can_manage) return;
  const status = root.querySelector("[data-nav-status]"), form = root.querySelector("[data-nav-form]");
  const host = form.querySelector("[data-nav-packages]");
  const add = form.querySelector("[data-add-source]");
  const formats = {
    fsbuild: ["FSBuild 2.4.1 text export", "ZIP all 12 files from one release, including cycle.json and the .txt files."],
    nasr: ["FAA NASR CSV", "ZIP FIX_BASE.csv, NAV_BASE.csv, AWY_BASE.csv and AWY_SEG_ALT.csv from one FAA release.", "FAA NASR", "2026-12-24"],
    xplane: ["FlightGear / X-Plane", "ZIP the fix, nav and airway data files. The importer supports .dat and .dat.gz.", "FlightGear", "Snapshot date or release tag"],
    ourairports: ["OurAirports navaids CSV", "ZIP the downloaded navaids.csv file.", "OurAirports", "2026-12-24"],
    "pac-csv": ["PAC normalized CSV", "ZIP waypoints.csv and any supplemental CSVs in PAC format.", "PAC Staff", "2026-12-24"]
  };
  function sourceForm() {
    const field = document.createElement("fieldset");
    const supplemental = host.children.length > 0;
    field.className = "otto-nav-source";
    field.setAttribute("aria-label", supplemental ? "Additional source" : "Primary source");
    field.innerHTML = `
      ${supplemental ? '<div class="otto-nav-source-heading"><h5>Additional source</h5><button type="button" class="btn ghost small" data-remove-source>Remove source</button></div>' : ""}
      <div class="otto-nav-fields">
        <label class="field">Format <select name="format" required><option value="">Choose your data format</option>
          ${Object.entries(formats).map(([key,[label]]) => `<option value="${key}">${label}</option>`).join("")}</select></label>
        <label class="field">ZIP package <input required type="file" name="package" accept=".zip"></label>
      </div>
      <p class="otto-nav-help" data-package-help>Choose the format to see which files to put in the ZIP. Upload limit is 32 MiB total.</p>
      <div data-nav-source-details hidden>
        <div class="otto-nav-fields" data-manual-metadata>
          <label class="field">Provider or source <input name="source" maxlength="1000"></label>
          <label class="field">Release date or version <input name="version" maxlength="1000"></label>
        </div>
        <p class="otto-nav-help" data-fsbuild-help hidden>PAC reads the provider, AIRAC cycle, revision and validity dates from the ZIP.</p>
        <section class="otto-nav-permission" aria-label="Reuse permission">
          <h5>Reuse permission</h5>
          <div class="otto-nav-fields">
            <label class="field">License or permission terms
              <input name="license" maxlength="1000" placeholder="License name or agreement title"></label>
            <label class="field" data-fsbuild-rights hidden>Written authorization reference
              <input name="rights_reference" maxlength="1000" placeholder="Agreement ID or dated permission letter"></label>
          </div>
          <p class="otto-nav-help" data-rights-help>Use the terms that allow PAC to store and share this data.</p>
          <label class="otto-routing-check"><input type="checkbox" name="reuse_confirmed">
            I have confirmed PAC can store, display and reuse this data.</label>
        </section>
        <details class="otto-nav-optional"><summary>Optional details</summary>
          <div class="otto-nav-fields">
            <label class="field">Dataset display name <input name="name" maxlength="1000" placeholder="Leave blank to use provider and release"></label>
            <label class="field" data-fsbuild-source hidden>Provider label override <input name="source_override" maxlength="1000"></label>
            ${[["url","Source URL"],["coverage","Geographic coverage"],["coverage_summary","Coverage assessment"],
              ["attribution","Attribution"],["cycle","AIRAC or source cycle"]]
              .map(([key,label]) => `<label class="field" ${key === "cycle" ? "data-manual-cycle" : ""}>${label}
                <input name="${key}" maxlength="${key === "cycle" ? 12 : 1000}"></label>`).join("")}
            <label class="field" data-manual-cycle>Effective date <input name="effective_date" type="date"></label>
            <label class="field" data-manual-cycle>Valid through <input name="valid_through" type="date"></label>
            <label class="field" data-source-priority hidden>Source precedence <input name="priority" type="number" min="0" max="100" value="0"></label>
          </div>
          <p class="otto-nav-help" data-source-priority hidden>Set a higher precedence only when a source should rank above overlapping data.</p>
        </details>
      </div>`;
    host.append(field);
    field.querySelector("[data-remove-source]")?.addEventListener("click", () => { field.remove(); syncSources(); });
    const format = field.querySelector("[name=format]");
    format.onchange = () => {
      const fsbuild = format.value === "fsbuild";
      const info = formats[format.value];
      field.querySelector("[data-package-help]").textContent = info ?
        info[1] + " Upload limit is 32 MiB total." : "Choose the format to see which files to put in the ZIP. Upload limit is 32 MiB total.";
      field.querySelector("[data-nav-source-details]").hidden = !info;
      field.querySelector("[data-manual-metadata]").hidden = fsbuild;
      field.querySelector("[data-fsbuild-rights]").hidden = !fsbuild;
      field.querySelector("[data-fsbuild-help]").hidden = !fsbuild;
      field.querySelector("[data-fsbuild-source]").hidden = !fsbuild;
      field.querySelectorAll("[data-manual-cycle]").forEach(node => { node.hidden = fsbuild; });
      for (const [i,key] of ["source","version"].entries()) {
        const input = field.querySelector(`[name=${key}]`);
        input.required = Boolean(info) && !fsbuild;
        input.disabled = fsbuild;
        input.placeholder = info?.[i+2] || "";
      }
      field.querySelector("[name=license]").required = Boolean(info);
      field.querySelector("[name=reuse_confirmed]").required = Boolean(info);
      field.querySelector("[name=source_override]").disabled = !fsbuild;
      field.querySelector("[name=rights_reference]").required = fsbuild;
      field.querySelector("[data-rights-help]").textContent = fsbuild ?
        "Enter written permission for PAC to host the data and show it to Staff on maps. A personal subscription alone does not grant this permission." :
        "Enter the license or agreement that allows PAC to use the package. Include required credit in Optional details.";
    };
    syncSources();
  }
  function syncSources() {
    add.disabled = host.children.length >= 8;
    host.querySelectorAll("[data-source-priority]").forEach(node => {
      node.hidden = host.children.length < 2;
      if (node.hidden && node.matches("label")) node.querySelector("input").value = 0;
    });
  }
  add.onclick = sourceForm;
  sourceForm();
  let busy = false;
  async function act(send, pending, reveal) {
    if (busy) return;
    busy = true;
    status.textContent = pending;
    try {
      await send();
      if (current()) {
        await ottoNavigationWorkspace(root,post,confirmation,current);
        if (reveal) root.querySelector(reveal)?.scrollIntoView({block:"nearest"});
      }
    } catch (error) {
      if (current()) {
        status.textContent = error.message;
        status.scrollIntoView({block:"nearest"});
      }
    }
    finally { busy = false; }
  }
  form.onsubmit = event => {
    event.preventDefault();
    const body = new FormData(), sources = [];
    [...host.children].forEach((fieldset,i) => {
      const source = {};
      fieldset.querySelectorAll("input,select").forEach(input => {
        if (input.disabled || input.closest("[hidden]")) return;
        if (input.type === "file") body.set(String(i),input.files[0]);
        else source[input.name === "source_override" ? "source" : input.name] = input.type === "checkbox" ? input.checked :
          input.type === "number" ? Number(input.value) : input.value;
      });
      sources.push(source);
    });
    body.set("sources",JSON.stringify(sources));
    body.set("revision",data.revision);
    act(() => api(path,{method:"POST",headers:{"X-Otto-Confirmation":confirmation},body}),
      "Validating and building the staged reference…","[data-nav-staged]");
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
