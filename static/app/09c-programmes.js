async function staffProgrammes() {
  const host = $("#staffBody"); host.innerHTML = '<p role="status">Loading Tours &amp; Rotations…</p>';
  try {
    const data = await api('/api/staff/programmes');
    if (!host.isConnected || S.staffTab !== 'programmes') return;
    const canEdit = !!data.csrf && !!S.me?.staff;
    const call = async body => {
      const r = await fetch('/api/staff/programmes', {method:'POST', headers:{'Content-Type':'application/json','X-Programme-CSRF':data.csrf}, body:JSON.stringify(body)});
      const j=await r.json(); if(!r.ok) throw new Error(j.error || 'Request failed'); return j;
    };
    let filterKind='', filterState='', query='';
    host.innerHTML=`<section class="panel programme-management staff-panel"><h2>Tours &amp; Rotations</h2><p>Manage published programmes and drafts. Published definitions appear to pilots immediately.</p>
      ${canEdit ? '<div class="staff-actions"><button class="btn" data-new="tour">Create tour</button><button class="btn" data-new="rotation">Create rotation</button></div>' : ""}
      <div class="staff-actions programme-achievement-art">${artworkButton("tour", "badge:rotation", "Rotation badge artwork")}
        ${artworkButton("tour", "badge:rotations_5", "Line pilot badge artwork")}</div>
      <div class="staff-filters programme-filters"><label>Type <select data-kind><option value="">All</option><option>tour</option><option>rotation</option></select></label>
      <label>Status <select data-state><option value="">All</option><option>draft</option><option>published</option><option>retired</option></select></label>
      <label class="staff-search">Search <input type="search" data-query></label></div>
      <p class="staff-table-count" role="status"></p><div data-list></div><dialog data-editor class="programme-editor"></dialog></section>`;
    bindArtworkEditor(host);
    const list=host.querySelector('[data-list]'), dialog=host.querySelector('dialog');
    function draw(){
      const rows=data.programmes.filter(p=>(!filterKind||p.kind===filterKind)&&(!filterState||p.state===filterState)&&
        (`${p.id} ${p.name} ${p.legs.join(' ')} ${Array.from({length:p.legs.length-1},(_,i)=>`PAC${p.series+i+1}`).join(' ')}`.toLowerCase().includes(query.toLowerCase())));
      host.querySelector(".staff-table-count").textContent = rows.length
        ? `${rows.length} of ${data.programmes.length} programmes` : "No matching programmes.";
      list.innerHTML = rows.length ? `<div class="table-wrap staff-table-scroll programme-table-wrap"
        role="region" aria-label="Programme table" tabindex="0">
        <table class="staff-table"><thead><tr><th scope="col">ID</th><th scope="col">Programme</th>
        <th scope="col">Route</th><th scope="col">Flight series</th><th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
        <tbody>${rows.map(p => `<tr><td class="mono">${esc(p.id)}</td><td><strong>${esc(p.name)}</strong>
          <small class="staff-table-meta">${p.kind === "tour" ? "Tour" : "Rotation"} · Revision ${p.revision}</small></td>
          <td class="programme-route">${p.legs.map(esc).join(" → ")}</td>
          <td class="mono">PAC${p.series + 1}${p.legs.length > 2 ? `–${p.series + p.legs.length - 1}` : ""}</td>
          <td>${esc(p.state)}</td><td><div class="staff-actions">
          <button class="btn ghost small" data-programme-inspect="${esc(p.id)}">${canEdit ? "Edit / preview" : "Inspect"}</button>
          ${p.kind === "tour" ? artworkButton("tour", p.id, "Tour badge artwork") : ""}
          ${canEdit ? `<button class="btn ghost small" data-duplicate="${esc(p.id)}">Duplicate</button>` : ""}
          </div></td></tr>`).join("")}</tbody></table></div>` : "";
      list.querySelectorAll('[data-programme-inspect]').forEach(button => button.onclick = () => {
        const row = rows.find(p => p.id === button.dataset.programmeInspect);
        if (canEdit) editor(row);
        else inspect(row);
      });
      list.querySelectorAll('[data-duplicate]').forEach(b=>b.onclick=()=>editor(rows.find(p=>p.id===b.dataset.duplicate),true));
    }
    host.querySelector('[data-kind]').onchange=e=>{filterKind=e.target.value;draw()}; host.querySelector('[data-state]').onchange=e=>{filterState=e.target.value;draw()};
    host.querySelector('[data-query]').oninput=e=>{query=e.target.value;draw()};
    host.querySelectorAll('[data-new]').forEach(b=>b.onclick=()=>editor(null,false,b.dataset.new)); draw();
    function inspect(row) {
      const aircraft = row.kind === "tour" ? row.aircraft : row.types;
      dialog.innerHTML = `<h2>${esc(row.name)}</h2>
        <p>${esc(row.id)} · ${esc(row.state)} · Revision ${row.revision}</p>
        <p>${esc(row.description)}</p>
        <p>Completion bonus ${row.bonus.toLocaleString()} points · Permitted aircraft ${aircraft.map(esc).join(", ")}</p>
        <ol>${row.legs.slice(1).map((stop, i) => `<li>PAC${row.series + i + 1} ·
          ${esc(row.legs[i])} → ${esc(stop)} · ${esc(row.cargo?.[i] || "Tour freight")}</li>`).join("")}</ol>
        <button type="button" class="btn ghost" data-programme-close>Close</button>`;
      dialog.querySelector("[data-programme-close]").onclick = () => dialog.close();
      dialog.showModal();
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
      const run=async action=>{try{const x=value(); await call({action,...x,expected:p.revision,source:duplicate?p.id:undefined}); toast('Programme updated.'); dialog.close(); await staffProgrammes();}catch(e){toast(e.message)}};
      dialog.querySelector('[data-preview-btn]').onclick=preview; dialog.querySelector('[data-close]').onclick=()=>dialog.close();
      dialog.querySelector('[data-save]').onclick=()=>run(duplicate?'duplicate':!row?'create':'save');
      for(const action of ['publish','retire','restore','delete']) dialog.querySelector(`[data-${action}]`)?.addEventListener('click',()=>run(action));
      form.oninput=()=>{++previewRequest; clearTimeout(previewTimer); previewTimer=setTimeout(preview,250);}; preview(); dialog.showModal();
    }
  } catch(e){host.textContent=e.message;}
}
