async function staffProgrammes() {
  const host = $("#staffBody"); host.innerHTML = '<p role="status">Loading Tours &amp; Rotations…</p>';
  try {
    const data = await api('/api/staff/programmes');
    if (!host.isConnected || S.staffTab !== 'programmes') return;
    const canEdit = !!data.csrf;
    const call = async body => {
      const r = await fetch('/api/staff/programmes', {method:'POST', headers:{'Content-Type':'application/json','X-Programme-CSRF':data.csrf}, body:JSON.stringify(body)});
      const j=await r.json(); if(!r.ok) throw new Error(j.error || 'Request failed'); return j;
    };
    const params = new URLSearchParams(location.hash.split("?")[1]);
    const requested = params.get("rotation");
    let kind = params.has("rotation") ? "rotation" : S.programmeTab || "tour";
    const preferences = S.programmeFilters ||= {};
    let {status = "", query = "", sort = "catalogue", page = 1} = preferences[kind] || {};
    if (requested) { query = requested; status = ""; page = 1; }
    const models = [["tour", "Tours"], ["rotation", "Legacy Rotations"]];
    const mode = data.mode || S.scheduledMode;
    const heading = "Tours &amp; Rotations";
    const pageSize = 10;
    host.innerHTML = `<section class="panel programme-management staff-panel">
      <div class="staff-page-bar"><h2>${heading}</h2><div class="staff-actions" data-programme-actions></div></div>
      <div class="programme-navigation"><div role="tablist" aria-label="Programme types" class="ls-tabs programme-filters">${models.map(([key,label]) =>
        `<button type="button" role="tab" data-programme-tab="${key}" aria-selected="${key === kind}">${label}</button>`).join("")}</div>
        ${mode === "soc" ? '<a href="#staff/schedules?tab=rotations">SOC operational rotations</a>' : ""}</div>
      <dl class="programme-counts" data-programme-counts></dl>
      <div class="staff-filters programme-filters">
        <label>Status <select data-state><option value="">All statuses</option><option value="published">Published</option>
          <option value="draft">Draft</option><option value="retired">Retired</option></select></label>
        <label class="staff-search">Search <input type="search" data-query value="${esc(query)}" placeholder="Name, ICAO, or flight number"></label>
        <label>Sort <select data-sort><option value="catalogue">Display order</option><option value="name">Programme name</option>
          <option value="series">Flight-number series</option><option value="revision">Latest revision</option></select></label>
      </div>
      <p class="staff-table-count" role="status"></p><div data-list></div>
      <div class="staff-table-pages programme-filters" data-programme-pages></div>
      <dialog data-editor class="programme-editor"></dialog></section>`;
    bindArtworkEditor(host);
    const list = host.querySelector("[data-list]"), dialog = host.querySelector("dialog");
    const actions = host.querySelector("[data-programme-actions]");
    const sorters = {name:(a,b) => a.name.localeCompare(b.name), series:(a,b) => a.series-b.series,
      revision:(a,b) => b.revision-a.revision};
    const typesFor = row => row.kind === "tour" ? row.aircraft : row.types;
    const currentReview = row => row.published_revision && row.operation_review?.revision === row.published_revision;
    const route = codes => `<span class="programme-route">${codes.map(code => `<span>${esc(code)}</span>`).join("<i aria-hidden='true'>→</i>")}</span>`;
    function draw() {
      host.querySelector("[data-state]").value = status;
      host.querySelector("[data-sort]").value = sort;
      host.querySelector("[data-query]").value = query;
      const catalogue = data.programmes.filter(row => row.kind === kind);
      const rows = catalogue.filter(row => (!status || row.state === status) &&
        [row.id, row.name, ...row.legs, ...row.legs.slice(1).map((_,i) => `PAC${row.series+i+1}`)]
          .join(" ").toLowerCase().includes(query.trim().toLowerCase()));
      if (sorters[sort]) rows.sort(sorters[sort]);
      const pages = Math.max(1, Math.ceil(rows.length / pageSize));
      page = Math.min(page, pages);
      preferences[kind] = {status, query, sort, page};
      actions.innerHTML = (canEdit ? `<button class="btn" data-new="${kind}">Create ${kind}</button>` : "") +
        (kind === "rotation" ? `<details class="programme-artwork"><summary>Rotation achievements</summary>
          <div class="staff-actions">${artworkButton("tour", "badge:rotation", "Rotation badge artwork")}
          ${artworkButton("tour", "badge:rotations_5", "Line pilot badge artwork")}</div></details>` : "");
      actions.querySelector("[data-new]")?.addEventListener("click", () => editor(null, false, kind));
      host.querySelector("[data-programme-counts]").innerHTML = [["Total programmes",catalogue.length],
        ["Published",catalogue.filter(row => row.current_state === "published").length],
        ["Drafts",catalogue.filter(row => row.state === "draft").length],
        ["Retired",catalogue.filter(row => row.current_state === "retired").length]]
        .map(([label,n]) => `<div><dt>${label}</dt><dd>${fmt(n)}</dd></div>`).join("");
      host.querySelector(".staff-table-count").textContent = rows.length
        ? `${rows.length} of ${catalogue.length} programmes` : "No matching programmes.";
      list.innerHTML = rows.length ? `<div class="staff-table-scroll programme-table-wrap" tabindex="0" role="region" aria-label="Programme table">
        <table class="staff-table"><thead><tr><th>Programme</th><th>Route</th><th>Flight series</th>
        <th>Aircraft</th><th>Status</th><th>Actions</th></tr></thead>
        <tbody>${rows.slice((page-1)*pageSize,page*pageSize).map(row => `<tr>
          <th scope="row"><strong>${esc(row.name)}</strong><small class="staff-table-meta">${esc(row.id)} · Revision ${row.revision}</small></th>
          <td>${route(row.legs)}<small class="staff-table-meta">${row.legs.length-1} sectors</small></td>
          <td class="mono">PAC${row.series+1}–${row.series + row.legs.length-1}</td>
          <td>${esc([...new Set(row.sector_details.flatMap(leg => leg.aircraft))].join(", ") || "Unavailable")}</td>
          <td><span class="status-pill ${row.state === "published" ? "" : "off"}">${esc(row.state)}</span>${kind === "rotation" && row.published_revision ? `<small class="staff-table-meta">Otto ·
            ${currentReview(row) ? "Operating terms reviewed" : "Review required"}</small>` : ""}</td>
          <td><div class="staff-actions"><button class="btn ghost small" data-programme-inspect="${esc(row.id)}">Inspect</button>
            ${canEdit ? `<button class="btn ghost small" data-programme-edit="${esc(row.id)}">Edit / preview</button>` : ""}</div></td></tr>`).join("")}
        </tbody></table></div>` : "";
      const nav = host.querySelector("[data-programme-pages]");
      nav.innerHTML = pages > 1 ? `<button class="btn ghost small" type="button" data-page="-1" ${page === 1 ? "disabled" : ""}>Previous</button>
        <span>Page ${page} of ${pages}</span><button class="btn ghost small" type="button" data-page="1"
          ${page === pages ? "disabled" : ""}>Next</button>` : "";
      nav.querySelectorAll("[data-page]").forEach(button => button.onclick = () => { page += Number(button.dataset.page); draw(); });
      list.querySelectorAll("[data-programme-inspect]").forEach(button => button.onclick = () =>
        inspect(rows.find(row => row.id === button.dataset.programmeInspect)));
      list.querySelectorAll("[data-programme-edit]").forEach(button => button.onclick = () =>
        editor(rows.find(row => row.id === button.dataset.programmeEdit)));
    }
    host.querySelectorAll("[data-programme-tab]").forEach(tab => tab.onclick = () => {
      kind = S.programmeTab = tab.dataset.programmeTab;
      ({status = "", query = "", sort = "catalogue", page = 1} = preferences[kind] || {});
      host.querySelectorAll("[data-programme-tab]").forEach(button =>
        button.setAttribute("aria-selected", String(button === tab)));
      draw();
    });
    host.querySelector("[data-state]").onchange = event => { status = event.target.value; page = 1; draw(); };
    host.querySelector("[data-sort]").onchange = event => { sort = event.target.value; page = 1; draw(); };
    host.querySelector("[data-query]").oninput = event => { query = event.target.value; page = 1; draw(); };
    draw();

    function inspect(row) {
      const stops = currentReview(row) ? row.operation_review.stops : [];
      const sectors = row.legs.slice(1).map((destination, i) => {
        const leg = row.sector_details[i], stop = stops[i];
        return `<tr><th scope="row">PAC${row.series+i+1}</th><td>${route([row.legs[i], destination])}</td>
          <td>${esc(leg?.cargo || row.cargo?.[i] || "Tour freight")}</td><td>${leg?.distance_nm != null ? fmt(leg.distance_nm) + " nm" : "—"}</td>
          ${row.kind === "rotation" ? `<td>${stop ? esc(stop.kind + " · " + stop.minutes + " min")
            : i === row.legs.length-2 ? "Commercial arrival" : "Review required"}</td>` : ""}</tr>`;
      });
      dialog.innerHTML = `<div class="staff-page-bar"><h2>${esc(row.name)}</h2>
        <button type="button" class="btn ghost" data-programme-close>Close</button></div>
        <p>${esc(row.id)} · ${esc(row.state)} · Revision ${row.revision}</p><p>${esc(row.description)}</p>
        <p>${fmt(row.bonus)} completion points · ${esc(typesFor(row).join(", "))}
          ${row.sector_details.length ? " · " + fmt(row.sector_details.reduce((total,leg) => total + leg.distance_nm, 0)) + " nm total" : ""}</p>
        <div class="staff-table-scroll" tabindex="0" aria-label="Programme sectors"><table class="staff-table">
        <thead><tr><th>Flight</th><th>Sector</th><th>Cargo</th><th>Distance</th>${row.kind === "rotation" ? "<th>Arrival stop</th>" : ""}</tr></thead>
        <tbody>${sectors.join("")}</tbody></table></div>
        <details><summary>Revision history</summary><ul>${row.revisions.map(rev =>
          `<li>Revision ${rev.revision} · ${esc(rev.state)} · ${esc(aviation.stamp(rev.occurred))}</li>`).join("")}</ul></details>
        <div class="staff-actions">
          ${row.kind === "tour" ? artworkButton("tour", row.id, "Tour badge artwork") : ""}
          ${canEdit ? '<button class="btn ghost" data-duplicate>Duplicate</button>' : ""}
          ${canEdit && row.kind === "rotation" && row.published_revision ? `<button class="btn" data-operation>Review operating terms</button>
            ${currentReview(row) ? `<a class="btn ghost" href="#staff/schedules?legacy=${encodeURIComponent(row.id)}">Prepare SOC rotation draft</a>
            ${mode === "legacy" ? '<a class="btn ghost" href="#staff/otto?tab=rotations">Otto rotation dispatch</a>' : ""}` : ""}` : ""}
        </div>`;
      dialog.querySelector("[data-programme-close]").onclick = () => dialog.close();
      dialog.querySelector("[data-duplicate]")?.addEventListener("click", () => editor(row, true));
      dialog.querySelector("[data-operation]")?.addEventListener("click", () => operationReview(row));
      if (!dialog.open) dialog.showModal();
    }

    function operationReview(row) {
      const prior = row.operation_review;
      const current = currentReview(row);
      dialog.innerHTML = `<form class="staff-form">
        <h2>Review operating terms · ${esc(row.name)}</h2>
        <p>Published programme revision ${row.published_revision}. Review each intermediate stop. Freight stays aboard at technical stops.</p>
        ${row.legs.slice(1,-1).map((code, i) => `<fieldset data-operation-stop><legend>Stop ${i+1} · ${esc(code)}</legend>
          <div class="programme-operation-grid"><label class="field">Stop type <select name="kind" required>
            <option value="">Choose stop type</option>${["commercial","technical"].map(value =>
              `<option value="${value}" ${current && prior.stops[i].kind === value ? "selected" : ""}>${value}</option>`).join("")}
            </select></label><label class="field">Minimum ground minutes <input name="minutes" type="number" min="0" max="1440"
              value="${current ? prior.stops[i].minutes : ""}" required></label></div></fieldset>`).join("")}
        <fieldset><legend>Eligible aircraft restrictions</legend><p class="muted">Leave all types clear to use the published programme types.</p>
          <div class="programme-operation-types">${row.types.map(code => `<label class="otto-check">
            <input type="checkbox" name="type" value="${esc(code)}" ${current && prior.types.includes(code) ? "checked" : ""}> ${esc(code)}</label>`).join("")}</div>
        </fieldset>
        ${row.programme_only_sectors.length ? `<p>Programme-only sectors · ${esc(row.programme_only_sectors.map(pair=>pair.join("–")).join(", "))}</p>
          <label class="otto-check"><input name="programme_only" type="checkbox" required ${current && prior.programme_only ? "checked" : ""}>
            Confirm these published programme sectors may carry commercial freight on this duty.</label>` : ""}
        <div class="staff-actions"><button class="btn" type="submit">Save operating review</button>
          <button class="btn ghost" type="button" data-programme-close>Back</button></div><p role="status"></p>
      </form>`;
      const form = dialog.querySelector("form");
      dialog.querySelector("[data-programme-close]").onclick = () => inspect(row);
      form.onsubmit = async event => {
        event.preventDefault();
        const button = event.submitter;
        button.disabled = true;
        try {
          await call({action:"operational_review", id:row.id, revision:row.published_revision, expected_review:prior?.updated ?? null,
            stops:[...form.querySelectorAll("[data-operation-stop]")].map(stop => ({
              kind:stop.querySelector("select").value, minutes:Number(stop.querySelector("input").value)})),
            types:new FormData(form).getAll("type"), programme_only:form.elements.programme_only?.checked === true});
          toast("Operating terms saved."); dialog.close(); await staffProgrammes();
        } catch (error) { form.querySelector("[role=status]").textContent = error.message; }
        finally { button.disabled = false; }
      };
    }

    function editor(row,duplicate=false,newKind='tour'){
      const freshSeries = data.series_suggestions[duplicate ? row.legs.length - 1 : 2] ?? "";
      const p=row||{id:'',kind:newKind,series:freshSeries,revision:0,state:'draft',position:100,name:'',description:'',bonus:0,legs:['KCVG','KMIA','KCVG'],aircraft:[],types:[],cargo:[]};
      let types=p.kind==='tour'?(p.aircraft||[]):(p.types||[]);
      dialog.innerHTML=`<form method="dialog"><h2>${duplicate?'Duplicate':row?'Edit / preview':'Create'} ${esc(p.kind)}</h2>
        <label>Programme ID <input name="id" required maxlength="8" pattern="[A-Z][A-Z0-9]{1,7}" value="${duplicate?'':esc(p.id)}" ${row&&!duplicate?'readonly':''}></label>
        <label>Mission number series <input name="series" type="number" min="6000" max="9998" required value="${esc(duplicate?freshSeries:p.series)}" ${row&&!duplicate?'readonly':''}></label>
        <label>Name <input name="name" required maxlength="100" value="${esc(p.name)}"></label>
        <label>Description <textarea name="description" required maxlength="1000">${esc(p.description)}</textarea></label>
        <label>Completion bonus <input name="bonus" type="number" min="0" max="100000" value="${p.bonus}"></label>
        <label>Ordered airport stops</label><div data-stop-list></div><div class="row"><button type="button" class="btn ghost" data-add-stop>Add stop</button><button type="button" class="btn ghost" data-remove-stop>Remove last stop</button></div>
        <label>Permitted aircraft types, comma separated <input name="types" value="${esc(types.join(', '))}" placeholder="B77F, B748F"></label>
        ${p.kind==='rotation'?`<label>Cargo descriptions, one per sector in order <textarea name="cargo">${esc((p.cargo||[]).join('\n'))}</textarea></label>`:''}
        <label>Display order <input name="position" type="number" min="0" max="100000" value="${p.position}"></label>
        <h3>Preview</h3><div data-preview></div>
        <div class="row"><button type="button" class="btn ghost" data-preview-btn>Refresh preview</button><button type="button" class="btn" data-save>Save draft</button>
        ${row&&!duplicate&&p.state==='draft'?'<button type="button" class="btn" data-publish>Publish</button>':''}
        ${row&&!duplicate&&p.current_state==='published'?'<button type="button" class="btn" data-retire>Retire</button>':''}
        ${row&&!duplicate&&p.state==='retired'?'<button type="button" class="btn" data-restore>Restore</button>':''}
        ${row&&!duplicate&&p.state==='draft'?'<button type="button" class="btn ghost" data-delete>Delete draft</button>':''}
        <button type="button" class="btn ghost" data-close>Close</button></div></form>`;
      const form=dialog.querySelector('form'), previewBox=dialog.querySelector('[data-preview]');
      let stops=p.legs.slice();
      const drawStops=()=>{dialog.querySelector('[data-stop-list]').innerHTML=stops.map((icao,i)=>`<div class="row"><b>${i+1}.</b><input aria-label="Airport stop ${i+1}" name="airportStop" maxlength="4" value="${esc(icao)}"><button type="button" class="btn ghost small" data-up="${i}" ${i===0?'disabled':''}>↑</button><button type="button" class="btn ghost small" data-down="${i}" ${i===stops.length-1?'disabled':''}>↓</button></div>`).join('');};
      const syncStops=()=>{stops=Array.from(dialog.querySelectorAll('[name=airportStop]'),x=>x.value.toUpperCase());};
      dialog.querySelector('[data-add-stop]').onclick=()=>{syncStops();stops.push('');drawStops();};
      dialog.querySelector('[data-remove-stop]').onclick=()=>{syncStops();if(stops.length)stops.pop();drawStops();};
      dialog.querySelector('[data-stop-list]').onclick=e=>{const up=e.target.closest('[data-up]'),down=e.target.closest('[data-down]');if(up||down){syncStops();const i=Number((up||down).dataset[up?'up':'down']);if(up)[stops[i-1],stops[i]]=[stops[i],stops[i-1]];else[stops[i],stops[i+1]]=[stops[i+1],stops[i]];drawStops();}};
      drawStops();
      const value=()=>{const v=Object.fromEntries(new FormData(form)), legs=Array.from(form.querySelectorAll('[name=airportStop]'),x=>x.value.trim().toUpperCase()).filter(Boolean), aircraft=v.types.split(',').map(x=>x.trim()).filter(Boolean); return {id:v.id,kind:p.kind,series:Number(v.series),position:Number(v.position),terms:{name:v.name,description:v.description,bonus:Number(v.bonus),legs,...(p.kind==='tour'?{aircraft}:{types:aircraft,cargo:v.cargo.split('\n').map(x=>x.trim())})}}};
      let previewRequest = 0, previewTimer;
      const preview=async()=>{const requestId=++previewRequest; try{const result=await call({action:'preview',...value(),source:duplicate?p.id:undefined}),total=result.legs.reduce((n,m)=>n+m.distance_nm,0); if(requestId!==previewRequest) return; previewBox.innerHTML=`<p><b>Total distance:</b> ${total.toLocaleString()} nm · <b>Completion bonus:</b> ${Number(result.bonus).toLocaleString()}</p><p><b>Permitted aircraft:</b> ${result.permitted_aircraft.map(esc).join(', ')} · <b>Currently flyable:</b> ${[...new Set(result.legs.flatMap(m=>m.aircraft))].map(esc).join(', ')||'None'}</p>`+(result.legs.map(m=>`<p><b>${esc(m.id)}</b> · Leg ${m.leg}: ${esc(m.origin)} → ${esc(m.destination)} · ${Number(m.distance_nm).toLocaleString()} nm · ${esc(m.cargo)} · ${m.aircraft.map(esc).join(', ')}</p>`).join('')||'<p>No usable legs. Check the airports and aircraft.</p>');}catch(e){if(requestId!==previewRequest) return; previewBox.innerHTML=`<p class="error">${esc(e.message)}</p>`;}};
      const run = async action => {
        try {
          const x = value();
          await call({action,...x,expected:p.revision,source:duplicate?p.id:undefined});
          if (["create", "duplicate"].includes(action)) preferences[kind] = {query:x.id};
          toast("Programme updated.");
          dialog.close();
          await staffProgrammes();
        } catch (error) { toast(error.message); }
      };
      dialog.querySelector('[data-preview-btn]').onclick=preview; dialog.querySelector('[data-close]').onclick=()=>dialog.close();
      dialog.querySelector('[data-save]').onclick=()=>run(duplicate?'duplicate':!row?'create':'save');
      for(const action of ['publish','retire','restore','delete']) dialog.querySelector(`[data-${action}]`)?.addEventListener('click',()=>run(action));
      form.oninput=()=>{++previewRequest; clearTimeout(previewTimer); previewTimer=setTimeout(preview,250);}; preview(); if (!dialog.open) dialog.showModal();
    }
  } catch(e){host.textContent=e.message;}
}
