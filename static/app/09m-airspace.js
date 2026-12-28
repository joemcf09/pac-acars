const AIRSPACE_PATH = "/api/staff/airspace";
const AIRSPACE_PAGE_SIZE = 12;

function airspaceWhen(seconds) {
  if (seconds == null) return "—";
  if (seconds < 0) return "Legacy policy";
  return new Date(seconds * 1000).toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

function airspaceStatus(row, now) {
  if (row.state !== "published") return {draft:"Draft", disabled:"Disabled", archived:"Archived"}[row.state];
  if (row.effective > now) return "Scheduled";
  if (row.expires != null && row.expires <= now) return row.expiry_mode === "hold" ? "Review due" : "Expired";
  return "Active";
}

function airspaceTable(label, columns, rows) {
  return `<div class="airspace-table-wrap"><table class="staff-table airspace-table" role="table" aria-label="${label}">
    <thead role="rowgroup"><tr role="row">${columns.map(column => `<th role="columnheader" scope="col">${column}</th>`).join("")}</tr></thead>
    <tbody role="rowgroup">${rows.map(row => `<tr role="row">${row.map((cell, index) =>
      `<td role="cell"><span class="airspace-mobile-label" aria-hidden="true">${columns[index]}</span>${cell}</td>`).join("")}</tr>`).join("")}</tbody>
  </table></div>`;
}

function airspacePaging(count, page) {
  const first = page * AIRSPACE_PAGE_SIZE;
  return `<div class="airspace-pagebar" aria-label="Pagination">
    <span role="status" class="muted">${count ? `${first + 1}–${Math.min(first + AIRSPACE_PAGE_SIZE, count)} of ${count}` : "0 results"}</span>
    <div class="staff-actions">
      <button class="btn ghost small" type="button" data-airspace-page="-1" ${page === 0 ? "disabled" : ""}>Previous</button>
      <button class="btn ghost small" type="button" data-airspace-page="1" ${first + AIRSPACE_PAGE_SIZE >= count ? "disabled" : ""}>Next</button>
    </div>
  </div>`;
}

function airspaceRevisionHistory(history) {
  if (!history.length) return "";
  return `<details class="card staff-panel airspace-disclosure"><summary>Revision history <span class="muted">(${history.length})</span></summary>
    <ul>${history.map(row => `<li>Revision ${row.revision} · ${esc(row.action.replaceAll("_", " "))} ·
      ${esc(row.actor)} · ${esc(airspaceWhen(row.recorded))}</li>`).join("")}</ul></details>`;
}

function airspaceMap(target) {
  const map = makeOttoNavigationMap(target, "offline");
  map.setView([22, -80], 3);
  observeMapSize(map);
  const overlay = L.featureGroup().addTo(map);

  return {
    map,
    show(geometries) {
      overlay.clearLayers();
      for (const geometry of geometries.filter(Boolean)) {
        L.geoJSON(geometry, {style:{color:"#38c7df", weight:2, fillOpacity:.2}}).addTo(overlay);
      }
      const bounds = overlay.getBounds();
      if (bounds.isValid()) map.fitBounds(bounds, {padding:[18, 18], maxZoom:7, animate:false});
    }
  };
}

function airspaceMessage(target, message, error = false) {
  target.hidden = !message;
  target.classList.toggle("notice", error);
  target.setAttribute("role", error ? "alert" : "status");
  target.textContent = message;
}

async function staffAirspace() {
  const host = $("#staffBody");
  host.innerHTML = '<p role="status" class="muted">Loading airspace restrictions…</p>';
  let state = await api(AIRSPACE_PATH);
  if (!host.isConnected) return;

  const tabs = ["Restrictions", "Boundary Library", "Audit History"];
  const lifecycle = ["All", "Active", "Scheduled", "Draft", "Expired", "Archived", "Disabled"];
  const filters = {query:"", level:"", status:"All", page:0};
  let section = "Restrictions", screen = 0, map, reviewTimer;
  host.innerHTML = '<div class="airspace-workspace"></div>';
  const root = host.firstElementChild;
  const live = ticket => root.isConnected && ticket === screen;
  const get = query => api(AIRSPACE_PATH + "?" + new URLSearchParams(query));
  const post = (action, body) => api(AIRSPACE_PATH + "/" + action, {method:"POST", body});

  function replace(html, focus = true) {
    clearTimeout(reviewTimer);
    if (map) removeMap(map.map);
    map = null;
    const ticket = ++screen;
    root.innerHTML = html;
    if (focus) {
      const heading = root.querySelector("h2");
      heading?.focus();
      heading?.scrollIntoView({block:"start"});
    }
    return ticket;
  }

  function mountMap(target, geometries) {
    map = airspaceMap(target);
    map.show(geometries);
    return map;
  }

  async function refresh(ticket) {
    const updated = await api(AIRSPACE_PATH);
    if (!live(ticket)) return false;
    state = updated;
    return true;
  }

  function screenHeader(title, step) {
    return `<div class="staff-page-bar">
      <div><button class="btn ghost small airspace-back" type="button" data-airspace-back>← Restrictions</button>
      <h2 tabindex="-1">${esc(title)}</h2></div>
      ${step ? `<ol class="airspace-steps" aria-label="Publication workflow">
        ${["Prepare","Review Impact","Publish"].map((name, index) =>
          `<li ${index + 1 === step ? 'aria-current="step"' : ""}>${name}</li>`).join("")}</ol>` : ""}
    </div>`;
  }

  function restrictions() {
    const view = root.querySelector("[data-airspace-view]");
    const metrics = [
      ["Restricted", state.active.filter(row => row.level === "restricted").length, "restricted"],
      ["Caution", state.active.filter(row => row.level === "caution").length, "caution"],
      ["Pending publication", state.restrictions.filter(row => row.state === "draft").length, ""],
      ["Upcoming expirations", state.upcoming.filter(row => row.expires > Date.now() / 1000).length, ""]
    ];
    view.innerHTML = `<dl class="airspace-metrics">${metrics.map(([label,count,tone]) =>
      `<div class="card" data-tone="${tone}"><dt>${label}</dt><dd>${count}</dd></div>`).join("")}</dl>
      <div class="staff-filters">
        <label class="staff-search">Search restrictions <input type="search" data-airspace-search placeholder="Name, authority or reference"></label>
        <label>Lifecycle <select data-airspace-status>${lifecycle.map(value => `<option>${value}</option>`).join("")}</select></label>
        <label>Classification <select data-airspace-level><option value="">All classifications</option>
          <option value="restricted">Restricted</option><option value="caution">Caution</option></select></label>
      </div>
      <div data-airspace-results></div>
      ${operationalExceptions()}`;
    const search = view.querySelector("[data-airspace-search]");
    const status = view.querySelector("[data-airspace-status]");
    const level = view.querySelector("[data-airspace-level]");
    search.value = filters.query;
    status.value = filters.status;
    level.value = filters.level;
    const update = () => {
      Object.assign(filters, {query:search.value, status:status.value, level:level.value, page:0});
      renderRows();
    };
    search.oninput = status.onchange = level.onchange = update;

    function renderRows() {
      const now = Date.now() / 1000;
      const query = filters.query.trim().toLowerCase();
      const rows = [...new Map([...state.active, ...state.scheduled, ...state.restrictions].map(row =>
        [row.revision, row])).values()].filter(row => {
        const status = airspaceStatus(row, now);
        const lifecycleMatch = filters.status === "All" || filters.status === status
          || filters.status === "Active" && status === "Review due";
        return lifecycleMatch && (!filters.level || row.level === filters.level)
          && [row.name, row.authority, row.source_reference, ...(row.references || []).map(ref => ref.id)]
            .some(value => value?.toLowerCase().includes(query));
      }).sort((a,b) => a.name.localeCompare(b.name) || b.revision - a.revision);
      filters.page = Math.min(filters.page, Math.max(0, Math.ceil(rows.length / AIRSPACE_PAGE_SIZE) - 1));
      const start = filters.page * AIRSPACE_PAGE_SIZE;
      const visible = rows.slice(start, start + AIRSPACE_PAGE_SIZE);
      const results = view.querySelector("[data-airspace-results]");
      results.innerHTML = visible.length ? airspaceTable("Airspace restrictions",
        ["Restriction", "Classification", "Lifecycle", "Effective", "Expiration", "Issuing authority", "Actions"],
        visible.map((row,index) => {
          const status = airspaceStatus(row, now);
          const latest = state.restrictions.find(item => item.id === row.id)?.revision === row.revision;
          const action = status === "Draft" ? "Review impact" : "View details";
          return [
            `<strong>${esc(row.name)}</strong>${row.source_reference ? `<small class="staff-table-meta">${esc(row.source_reference)}</small>` : ""}`,
            `<span class="airspace-tag" data-tone="${esc(row.level)}">${row.level === "restricted" ? "Restricted" : row.level === "caution" ? "Caution" : "Off"}</span>`,
            `<span class="airspace-tag" data-status="${status}">${status}</span>`,
            esc(airspaceWhen(row.effective)), esc(airspaceWhen(row.expires)), esc(row.authority || "—"),
            `<div class="staff-actions"><button class="btn ghost small" data-airspace-row="${index}" type="button"
              aria-label="${action} for ${esc(row.name)}">${action}</button>
              ${state.permissions.prepare && latest && status !== "Archived" ?
                `<button class="btn ghost small" data-airspace-edit="${index}" type="button" aria-label="Edit ${esc(row.name)}">Edit</button>` : ""}</div>`
          ];
        })) : '<p class="card staff-panel muted">No restrictions match these filters.</p>';
      results.insertAdjacentHTML("beforeend", airspacePaging(rows.length, filters.page));
      results.querySelectorAll("[data-airspace-page]").forEach(button => button.onclick = () => {
        filters.page += Number(button.dataset.airspacePage);
        renderRows();
        results.querySelector(`[data-airspace-page="${button.dataset.airspacePage}"]:not(:disabled)`)?.focus();
      });
      for (const [selector, edit] of [["[data-airspace-row]",false],["[data-airspace-edit]",true]]) {
        results.querySelectorAll(selector).forEach(button => button.onclick = () => {
          const row = visible[Number(edit ? button.dataset.airspaceEdit : button.dataset.airspaceRow)];
          showRecord(row.id, {revision:row.revision, mode:edit ? "edit" : row.state === "draft" ? "review" : "detail"});
        });
      }
    }
    renderRows();
  }

  function operationalExceptions() {
    const entries = state.impacts.flatMap(item => [
      ["routings", "Preferred routing requires revalidation"], ["schedules", "Review scheduled departure"], ["flights", "Review flight"]
    ].flatMap(([key,title]) => item[key].map(entry => [title, [entry.name,entry.origin,entry.destination].filter(Boolean).join(" · ")])));
    if (!state.upcoming.length && !entries.length) return "";
    return `<details class="card staff-panel airspace-disclosure"><summary>Operational exceptions
      <span class="muted">(${state.upcoming.length + entries.length})</span></summary>
      ${state.upcoming.length ? `<p>Expiration review · ${esc(state.upcoming.map(row => row.name).join(", "))}</p>` : ""}
      ${entries.length ? `<ul>${entries.map(([title,name]) => `<li>${title} · ${esc(name)}</li>`).join("")}</ul>` : ""}
    </details>`;
  }

  function showWorkspace(next = section, focus = true) {
    section = next;
    const ticket = replace(`
      <div class="staff-page-bar">
        <h2 tabindex="-1">Airspace Management</h2>
        <div class="staff-actions">
          <span class="status-pill ${state.enabled ? "" : "off"}">Enforcement ${state.enabled ? "on" : "off"}</span>
          ${state.permissions.approve ? `<button class="btn ghost small" type="button" data-airspace-toggle>
            ${state.enabled ? "Turn off" : "Turn on"}</button>` : ""}
          ${state.permissions.prepare && next === "Restrictions" ?
            '<button class="btn primary small" type="button" data-airspace-new>New restriction</button>' : ""}
        </div>
      </div>
      <div class="airspace-sections" role="group" aria-label="Airspace sections">
        ${tabs.map(tab => `<button class="btn ghost small" type="button" aria-pressed="${tab === next}" data-airspace-tab="${tab}">${tab}</button>`).join("")}
      </div>
      <p data-workspace-message hidden></p>
      <div data-airspace-view></div>`, focus);
    root.querySelectorAll("[data-airspace-tab]").forEach(button => button.onclick = () => {
      showWorkspace(button.dataset.airspaceTab, false);
      root.querySelector('[data-airspace-tab][aria-pressed="true"]')?.focus();
    });
    root.querySelector("[data-airspace-new]")?.addEventListener("click", () => openEditor());
    root.querySelector("[data-airspace-toggle]")?.addEventListener("click", async event => {
      const enabled = !state.enabled;
      if (!window.confirm((enabled ? "Enable" : "Disable") + " PAC airspace enforcement?")) return;
      event.currentTarget.disabled = true;
      try {
        const result = await post("enforcement", {enabled});
        if (live(ticket)) {
          state.enabled = result.enabled;
          showWorkspace();
        }
        await loadZones();
      } catch (error) {
        if (live(ticket)) {
          airspaceMessage(root.querySelector("[data-workspace-message]"), error.message, true);
          root.querySelector("[data-airspace-toggle]").disabled = false;
        }
      }
    });
    if (next === "Restrictions") restrictions();
    if (next === "Boundary Library") libraryView(ticket);
    if (next === "Audit History") auditView();
  }

  async function backToRestrictions() {
    const ticket = replace(`${screenHeader("Airspace Management")}
      <p role="status">Refreshing restrictions…</p>`, false);
    try {
      if (await refresh(ticket)) showWorkspace("Restrictions");
    } catch (error) {
      if (live(ticket)) {
        showWorkspace("Restrictions");
        airspaceMessage(root.querySelector("[data-workspace-message]"), error.message, true);
      }
    }
  }

  async function showRecord(id, {revision, mode = "detail"} = {}) {
    const ticket = replace(`${screenHeader("Restriction details")}<p role="status">Loading restriction…</p>`);
    root.querySelector("[data-airspace-back]").onclick = backToRestrictions;
    try {
      const {history} = await get({id});
      if (!live(ticket)) return;
      const row = revision == null ? history[0] : history.find(item => item.revision === revision);
      if (!row) throw new Error("This revision is unavailable. Reopen the restriction from the table.");
      if (mode === "edit") {
        if (history[0].revision !== row.revision) throw new Error("A newer revision exists. Reopen the latest revision to edit it.");
        openEditor(row, history);
      } else {
        showRecordPage(row, history, mode === "review");
      }
    } catch (error) {
      if (live(ticket)) airspaceMessage(root.querySelector('[role="status"]'), error.message, true);
    }
  }

  function showRecordPage(row, history, autoReview) {
    const latest = row.revision === history[0].revision;
    const isDraft = row.state === "draft";
    const canPublish = latest && isDraft && state.permissions.approve;
    const hasActions = !latest || state.permissions.prepare || (state.permissions.approve && row.state !== "archived");
    const initialReason = !latest ? "This is a previous revision. Open the latest revision to run a new impact preview."
      : isDraft && !state.permissions.approve ? "Airspace approval permission is required to publish this draft."
      : isDraft ? "Run an impact preview for this revision before publishing."
      : "";
    const ticket = replace(`${screenHeader(row.name, isDraft ? 2 : null)}
      <div class="airspace-detail-grid">
        <section class="card staff-panel airspace-facts" aria-label="Restriction details">
          <div class="staff-actions"><span class="airspace-tag" data-tone="${esc(row.level)}">${esc(row.level)}</span>
            <span class="airspace-tag">${esc(airspaceStatus(row, Date.now() / 1000))}</span>
            <span class="muted">Revision ${row.revision}</span></div>
          <dl>
            <div><dt>Effective</dt><dd>${esc(airspaceWhen(row.effective))}</dd></div>
            <div><dt>Expiration</dt><dd>${esc(airspaceWhen(row.expires))}</dd></div>
            ${row.authority ? `<div><dt>Issuing authority</dt><dd>${esc(row.authority)}</dd></div>` : ""}
            ${row.source_reference ? `<div><dt>Source reference</dt><dd>${esc(row.source_reference)}</dd></div>` : ""}
          </dl>
          ${row.note ? `<p>${esc(row.note)}</p>` : ""}
          ${row.operational_notes ? `<p class="muted">${esc(row.operational_notes)}</p>` : ""}
          ${boundarySummary(row)}
          ${hasActions ? `<details class="airspace-disclosure" ${isDraft && latest ? "" : "open"}><summary>Restriction actions</summary>
          <div class="staff-actions">
            ${latest && state.permissions.prepare ? '<button class="btn ghost small" type="button" data-record-action="edit">Edit or extend</button><button class="btn ghost small" type="button" data-record-action="duplicate">Duplicate</button>' : ""}
            ${latest && state.permissions.approve && !["disabled","archived"].includes(row.state) ?
              '<button class="btn ghost small" type="button" data-record-action="disable">Disable</button>' : ""}
            ${latest && state.permissions.approve && row.state !== "archived" ?
              '<button class="btn ghost small" type="button" data-record-action="archive">Archive</button>' : ""}
            ${!latest ? '<button class="btn ghost small" type="button" data-record-action="latest">Open latest revision</button>' : ""}
          </div></details>` : ""}
        </section>
        <section class="card staff-panel airspace-review" aria-label="Impact review">
          <h3>Impact review</h3>
          <p data-review-status role="status">${latest ? "Review the affected operations for this revision." : "Impact preview is available on the latest revision."}</p>
          <div data-impact-summary></div>
          <div class="staff-actions">
            ${latest ? '<button class="btn ghost small" type="button" data-preview-impact>Preview impact</button>' : ""}
            <button class="btn ghost small" type="button" data-reopen-revision hidden>Open latest revision</button>
            ${isDraft ? '<button class="btn primary small" type="button" data-publish aria-describedby="airspace-publish-reason" disabled>Publish reviewed draft</button>' : ""}
          </div>
          <p id="airspace-publish-reason" class="muted" ${initialReason ? "" : "hidden"}>${initialReason}</p>
          <p data-review-error hidden></p>
        </section>
      </div>
      ${row.geometry ? '<div data-record-map class="airspace-map airspace-record-map" role="region" aria-label="Restriction map"></div>' : ""}
      ${airspaceRevisionHistory(history)}`);
    root.querySelector("[data-airspace-back]").onclick = backToRestrictions;
    if (row.geometry) mountMap(root.querySelector("[data-record-map]"), [row.geometry]);
    const status = root.querySelector("[data-review-status]");
    const issue = root.querySelector("[data-review-error]");
    const summary = root.querySelector("[data-impact-summary]");
    const reason = root.querySelector("#airspace-publish-reason");
    const preview = root.querySelector("[data-preview-impact]");
    const publish = root.querySelector("[data-publish]");
    const reopen = root.querySelector("[data-reopen-revision]");
    reopen.onclick = () => showRecord(row.id, {mode:isDraft ? "review" : "detail"});
    const identity = {id:row.id, revision:row.revision};
    let approval = null;

    function publication(message) {
      reason.textContent = message;
      reason.hidden = !message;
      if (publish) publish.disabled = !canPublish || !approval;
    }

    async function fetchImpact() {
      approval = null;
      clearTimeout(reviewTimer);
      publication(isDraft ? initialReason : "");
      airspaceMessage(issue, "");
      status.textContent = "Checking affected operations…";
      preview.disabled = true;
      summary.replaceChildren();
      try {
        const result = await get({impact:row.id, revision:row.revision});
        if (!live(ticket)) return;
        renderImpact(summary, result.impact);
        status.textContent = "Impact preview complete.";
        preview.textContent = "Refresh impact preview";
        if (canPublish) {
          approval = result.approval;
          publication(approval ? "" : "A fresh impact preview is required to publish.");
          if (approval) reviewTimer = setTimeout(() => {
            approval = null;
            publication("The impact preview expired. Refresh it before publishing.");
          }, 30 * 60 * 1000);
        }
      } catch (error) {
        if (live(ticket)) {
          status.textContent = "Impact preview unavailable.";
          airspaceMessage(issue, error.message, true);
          if (error.status === 409) {
            reopen.hidden = false;
            publication("Open the latest revision to review its impact.");
          }
        }
      } finally {
        if (live(ticket)) preview.disabled = false;
      }
    }

    if (preview) preview.onclick = fetchImpact;
    if (autoReview && preview) void fetchImpact();

    async function change(action, button) {
      if (action !== "duplicate" && !window.confirm(
        `${action[0].toUpperCase() + action.slice(1)} “${row.name}”?`)) return;
      if (action === "publish" && !approval) return;
      button.disabled = true;
      const steps = root.querySelectorAll(".airspace-steps li");
      if (action === "publish") {
        steps[1]?.removeAttribute("aria-current");
        steps[2]?.setAttribute("aria-current", "step");
      }
      if (preview) preview.disabled = true;
      airspaceMessage(issue, "");
      try {
        const result = await post(action, action === "publish" ? {...identity, approval} : identity);
        if (!live(ticket)) return;
        await showRecord(result.id, {revision:result.revision});
        if (action === "publish") {
          toast("Restriction published.");
          await loadZones();
        }
      } catch (error) {
        if (!live(ticket)) return;
        airspaceMessage(issue, error.message, true);
        if (action === "publish") {
          approval = null;
          steps[2]?.removeAttribute("aria-current");
          steps[1]?.setAttribute("aria-current", "step");
          if (/restriction changed/i.test(error.message)) {
            reopen.hidden = false;
            publication("Open the latest revision to review its impact.");
          } else {
            publication(error.status === 403 ? "Airspace approval permission is required to publish this draft."
              : "Run a fresh impact preview before trying to publish again.");
          }
        } else button.disabled = false;
        if (preview) preview.disabled = false;
      }
    }

    if (publish) publish.onclick = () => change("publish", publish);
    root.querySelectorAll("[data-record-action]").forEach(button => button.onclick = () => {
      const action = button.dataset.recordAction;
      if (action === "edit") openEditor(row, history);
      else if (action === "latest") showRecord(row.id);
      else void change(action, button);
    });
  }

  function boundarySummary(row) {
    const labels = (row.references || []).map(ref => ref.name);
    if (row.geometry && !labels.length) labels.push("Saved geographic outline");
    labels.push(...(row.airports || []), ...(row.prefixes || []).map(prefix => prefix + " prefix"));
    return labels.length ? `<p class="airspace-summary-text"><strong>Boundaries</strong> · ${esc(labels.join(", "))}</p>` : "";
  }

  function renderImpact(target, impact) {
    const groups = [
      ["Airports", impact.airport_count, impact.airports, impact.airport_count > impact.airports.length],
      ["Schedules", impact.schedules.length, impact.schedules, impact.truncated.schedules],
      ["Preferred routings", impact.routings.length, impact.routings, impact.truncated.routings],
      ["Active operations", impact.flights.length, impact.flights, impact.truncated.flights]
    ];
    target.innerHTML = `<div class="airspace-impact-grid">${groups.map(([label,count,items,truncated], index) => {
      const contents = items.map(item => typeof item === "string" ? item :
        [item.name || item.id, [item.origin,item.destination].filter(Boolean).join(" → "), item.status].filter(Boolean).join(" · "));
      const heading = `<strong>${count}</strong><span>${label}</span>`;
      return contents.length || truncated ? `<details class="airspace-impact-item"><summary>${heading}</summary>
        ${truncated ? `<p class="muted">${index === 0 ? "The preview lists up to 150 airports." : "The review sampled up to 100 source records."}</p>` : ""}
        ${contents.length ? `<ul>${contents.map(name => `<li>${esc(name)}</li>`).join("")}</ul>` : ""}
        </details>` : `<div class="airspace-impact-item"><div>${heading}</div></div>`;
    }).join("")}</div>`;
  }

  function openEditor(row = {}, history = []) {
    const shortTime = value => value == null || value < 0 ? "" : new Date(value * 1000).toISOString().slice(0, 16);
    const ticket = replace(`${screenHeader(row.id ? "Prepare a revision" : "New restriction", 1)}
      <form class="staff-form airspace-editor" data-airspace-form>
        <div class="airspace-editor-actions staff-page-bar">
          <p class="muted">Save a draft to review its impact before publication.</p>
          <div class="staff-actions">
            <button class="btn ghost" name="save" value="draft" type="submit">Save Draft</button>
            <button class="btn primary" name="save" value="review" type="submit">Save and Review</button>
          </div>
        </div>
        <p data-editor-error tabindex="-1" hidden></p>
        <fieldset class="card staff-panel airspace-fields">
          <legend>Restriction identity</legend>
          <label class="airspace-wide">Name <input name="name" required maxlength="120" value="${esc(row.name || "")}"></label>
          <label>Classification <select name="level"><option value="restricted">Restricted</option>
            <option value="caution" ${row.level === "caution" ? "selected" : ""}>Caution</option></select></label>
          <label>Hazard pay % <input name="pct" type="number" min="0" max="50" value="${row.pct || 0}"></label>
          <label class="airspace-span">Description <textarea name="note" rows="2" maxlength="2000">${esc(row.note || "")}</textarea></label>
        </fieldset>
        <fieldset class="card staff-panel airspace-boundaries">
          <legend>Geographic boundaries</legend>
          <div class="airspace-map-panel">
            <div data-edit-map class="airspace-map" role="region" aria-label="Interactive boundary map"></div>
            <div class="staff-actions">
              <button class="btn ghost small" type="button" data-draw>Draw polygon</button>
              <button class="btn ghost small" type="button" data-close-polygon hidden>Close polygon</button>
              <button class="btn ghost small" type="button" data-cancel-drawing hidden>Cancel drawing</button>
            </div>
            <p class="muted" data-map-message role="status" hidden></p>
          </div>
          <div class="airspace-boundary-controls">
            <div class="staff-actions">
              <label class="airspace-grow">Find boundary <input type="search" data-boundary-search placeholder="Country, FIR or identifier"></label>
              <button class="btn ghost small" type="button" data-search>Search</button>
            </div>
            <div class="staff-actions">
              <select class="airspace-grow" aria-label="Boundary search results" data-boundary-results><option value="">Search for a boundary</option></select>
              <button class="btn ghost small" type="button" data-add disabled>Add boundary</button>
            </div>
            <p data-boundary-feedback role="status" class="muted" hidden></p>
            <div class="airspace-fields">
              <label>Airports <input name="airports" placeholder="e.g. MUHA, MUCL" value="${esc((row.airports || []).join(", "))}"></label>
              <label>ICAO prefixes <input name="prefixes" placeholder="e.g. MU" value="${esc((row.prefixes || []).join(", "))}"></label>
            </div>
            <div>
              <h3>Selected boundaries</h3>
              <ul data-selected-boundaries aria-label="Selected boundaries" class="airspace-selection"></ul>
              <p class="muted" data-selection-empty>Choose a boundary, enter an airport, or draw an outline.</p>
            </div>
            <details class="airspace-disclosure">
              <summary>Advanced · Import or edit GeoJSON</summary>
              <label>Custom GeoJSON <textarea name="geometry" rows="4" spellcheck="false">${row.geometry ? esc(JSON.stringify(row.geometry)) : ""}</textarea></label>
              <button type="button" class="btn ghost small" data-preview-geometry>Preview GeoJSON</button>
            </details>
            <details class="airspace-disclosure"><summary>Save a reusable boundary</summary>
              <p class="muted">Use the name, entered airport codes or custom geometry to save a library entry.</p>
              <button class="btn ghost small" name="save" value="boundary" type="submit">Save reusable boundary</button>
            </details>
          </div>
        </fieldset>
        <div class="airspace-editor-grid">
          <fieldset class="card staff-panel airspace-fields">
            <legend>Effective period and altitude limits</legend>
            <label>Effective UTC <input name="effective" type="datetime-local" value="${esc(shortTime(row.effective))}"></label>
            <label>Expiration UTC <input name="expires" type="datetime-local" value="${esc(shortTime(row.expires))}"></label>
            <label class="airspace-span">At expiration <select name="expiry_mode"><option value="automatic">Expire</option>
              <option value="hold" ${row.expiry_mode === "hold" ? "selected" : ""}>Hold for Staff review</option></select></label>
            <label>Lower altitude (ft) <input name="lower_ft" type="number" min="-2000" max="100000" value="${row.lower_ft ?? ""}"></label>
            <label>Upper altitude (ft) <input name="upper_ft" type="number" min="-2000" max="100000" value="${row.upper_ft ?? ""}"></label>
          </fieldset>
          <fieldset class="card staff-panel airspace-fields">
            <legend>Issuing authority and reference</legend>
            <label>Issuing authority <input name="authority" maxlength="160" value="${esc(row.authority || "")}"></label>
            <label>Source reference <input name="source_reference" maxlength="250" value="${esc(row.source_reference || "")}"></label>
            <label class="airspace-span">Source URL <input name="source_url" maxlength="1000" type="url" value="${esc(row.source_url || "")}"></label>
          </fieldset>
        </div>
        <fieldset class="card staff-panel airspace-fields">
          <legend>Operational notes</legend>
          <label class="airspace-span">Notes for Staff <textarea name="operational_notes" rows="2" maxlength="4000">${esc(row.operational_notes || "")}</textarea></label>
        </fieldset>
      </form>
      ${airspaceRevisionHistory(history)}`);

    const form = root.querySelector("form");
    const errorBox = root.querySelector("[data-editor-error]");
    const search = form.querySelector("[data-boundary-search]");
    const results = form.querySelector("[data-boundary-results]");
    const add = form.querySelector("[data-add]");
    const selected = form.querySelector("[data-selected-boundaries]");
    const feedback = form.querySelector("[data-boundary-feedback]");
    const mapFeedback = form.querySelector("[data-map-message]");
    const chosen = new Map();
    const editorMap = mountMap(form.querySelector("[data-edit-map]"), [row.geometry]);
    let customGeometry = row.geometry, searchVersion = 0, drawing = false, points = [], previewLine;
    let dirty = false;
    function codes(name) {
      return form.elements[name].value.split(/[\s,]+/).filter(Boolean).map(code => code.toUpperCase());
    }
    function boundaryType(id) {
      return {country:"Country", fir:"FIR", sector:"Sector", custom:"Custom boundary"}[id.split(":")[0]] || "Boundary";
    }
    function drawSelection() {
      const snapshot = JSON.stringify(customGeometry) === JSON.stringify(row.geometry);
      const retained = snapshot ? (row.references || []).map(ref => [ref.name, boundaryType(ref.id) + " · saved"]) : [];
      if (customGeometry && !retained.length) retained.push([snapshot ? "Saved outline" : "Custom outline", "Geographic area"]);
      retained.push(...codes("airports").map(code => [code, "Airport"]), ...codes("prefixes").map(code => [code, "ICAO prefix"]));
      selected.innerHTML = retained.map(([name,kind]) => `<li><span>${esc(name)} <small>${esc(kind)}</small></span></li>`).join("")
        + [...chosen.values()].map(item => `<li><span>${esc(item.name)} <small>${esc(boundaryType(item.id))}</small></span>
          <button type="button" class="btn ghost small" data-remove-boundary="${esc(item.id)}"
            aria-label="Remove ${esc(item.name)}">Remove</button></li>`).join("");
      form.querySelector("[data-selection-empty]").hidden = retained.length + chosen.size > 0;
      selected.querySelectorAll("[data-remove-boundary]").forEach(button => button.onclick = () => {
        dirty = true;
        chosen.delete(button.dataset.removeBoundary);
        drawSelection();
        refreshGeometry();
        search.focus();
      });
      add.disabled = !results.value || chosen.has(results.value);
    }
    function refreshGeometry() {
      editorMap.show([customGeometry, ...[...chosen.values()].map(item => item.geometry)]);
    }
    function readGeometry() {
      const value = form.elements.geometry.value.trim();
      if (!value) return null;
      const geometry = JSON.parse(value);
      if (!geometry || !["Polygon","MultiPolygon","Feature","FeatureCollection"].includes(geometry.type)) {
        throw new Error("Enter GeoJSON polygon or multipolygon geometry.");
      }
      return geometry;
    }
    form.querySelector("[data-preview-geometry]").onclick = () => {
      try {
        const geometry = readGeometry();
        editorMap.show([geometry, ...[...chosen.values()].map(item => item.geometry)]);
        customGeometry = geometry;
        drawSelection();
        airspaceMessage(mapFeedback, geometry ? "Custom geometry previewed." : "Custom geometry removed from the draft.");
      } catch (error) {
        airspaceMessage(mapFeedback, error.message, true);
      }
    };
    async function searchBoundaries() {
      const version = ++searchVersion;
      airspaceMessage(feedback, "Searching boundary library…");
      results.replaceChildren(new Option("Searching…", ""));
      add.disabled = true;
      try {
        const {entries, total} = await get({library:search.value.trim()});
        if (!live(ticket) || version !== searchVersion) return;
        results.replaceChildren(...(entries.length ? entries.map(item =>
          new Option(item.id.split(":")[1] + " · " + item.name, item.id)) : [new Option("No matching boundaries", "")]));
        airspaceMessage(feedback, !entries.length ? "No matching boundaries." :
          total > entries.length ? "Refine the search to see more matches." : "");
        add.disabled = !results.value || chosen.has(results.value);
      } catch (error) {
        if (!live(ticket) || version !== searchVersion) return;
        results.replaceChildren(new Option("Search unavailable", ""));
        airspaceMessage(feedback, error.message, true);
      }
    }
    form.querySelector("[data-search]").onclick = searchBoundaries;
    search.onkeydown = event => {
      if (event.key === "Enter") { event.preventDefault(); void searchBoundaries(); }
    };
    search.oninput = () => {
      ++searchVersion;
      results.replaceChildren(new Option("Search for a boundary", ""));
      airspaceMessage(feedback, "");
      add.disabled = true;
    };
    results.onchange = () => { add.disabled = !results.value || chosen.has(results.value); };
    add.onclick = async () => {
      const key = results.value;
      if (!key || chosen.has(key)) return;
      add.disabled = true;
      try {
        const item = await get({library:"", boundary:key});
        if (!live(ticket)) return;
        if (!item.geometry && !item.airports?.length && !item.prefixes?.length) {
          throw new Error(item.coverage || "This reference has no selectable boundaries.");
        }
        dirty = true;
        chosen.set(key, item);
        drawSelection();
        refreshGeometry();
        airspaceMessage(feedback, item.coverage || "");
      } catch (error) {
        if (live(ticket)) airspaceMessage(feedback, error.message, true);
      } finally {
        if (live(ticket)) add.disabled = !results.value || chosen.has(results.value);
      }
    };

    const closeDrawing = form.querySelector("[data-close-polygon]");
    const cancelDrawing = form.querySelector("[data-cancel-drawing]");
    function stopDrawing() {
      drawing = false;
      closeDrawing.hidden = cancelDrawing.hidden = true;
      previewLine?.remove();
      previewLine = null;
    }
    form.querySelector("[data-draw]").onclick = () => {
      stopDrawing();
      drawing = true;
      points = [];
      closeDrawing.hidden = cancelDrawing.hidden = false;
      closeDrawing.disabled = true;
      airspaceMessage(mapFeedback, "Select at least three corners on the map, then close the polygon. Closing replaces the custom outline.");
    };
    editorMap.map.on("click", event => {
      if (!drawing) return;
      points.push([event.latlng.lat, event.latlng.lng]);
      if (previewLine) previewLine.setLatLngs(points);
      else previewLine = L.polyline(points, {color:"#f5b74e"}).addTo(editorMap.map);
      closeDrawing.disabled = points.length < 3;
    });
    closeDrawing.onclick = () => {
      const ring = [...points,points[0]].map(([lat,lon]) => [((lon+540)%360)-180,lat]);
      customGeometry = {type:"Polygon", coordinates:[ring]};
      form.elements.geometry.value = JSON.stringify(customGeometry);
      dirty = true;
      stopDrawing();
      drawSelection();
      refreshGeometry();
      airspaceMessage(mapFeedback, "Custom outline added to the draft.");
    };
    cancelDrawing.onclick = () => {
      stopDrawing();
      airspaceMessage(mapFeedback, "");
    };
    form.addEventListener("input", event => {
      if (event.target.name) dirty = true;
      if (["airports","prefixes"].includes(event.target.name)) drawSelection();
    });
    root.querySelector("[data-airspace-back]").onclick = () => {
      if (!dirty || window.confirm("Discard unsaved changes?")) void backToRestrictions();
    };

    form.onsubmit = async event => {
      event.preventDefault();
      const mode = event.submitter?.value || "draft";
      const actions = [...form.querySelectorAll('button[type="submit"]')];
      actions.forEach(button => { button.disabled = true; });
      airspaceMessage(errorBox, "");
      const saveProgress = event.submitter;
      const label = saveProgress?.textContent;
      if (saveProgress) saveProgress.textContent = "Saving…";
      try {
        if (drawing) throw new Error("Close the polygon or cancel drawing before saving.");
        const body = Object.fromEntries(new FormData(form));
        const reusable = mode === "boundary";
        if (row.id && !reusable) Object.assign(body, {id:row.id, revision:row.revision});
        body.boundaries = reusable ? [] : [...chosen.keys()];
        body.airports = codes("airports");
        body.prefixes = codes("prefixes");
        for (const key of ["effective","expires"]) {
          body[key] = !body[key] ? null : body[key] === shortTime(row[key]) ?
            new Date(row[key] * 1000).toISOString() : body[key] + ":00Z";
        }
        for (const key of ["pct","lower_ft","upper_ft"]) body[key] = body[key] === "" ? null : Number(body[key]);
        body.geometry = readGeometry();
        const result = await post(reusable ? "boundary" : "prepare", body);
        if (!live(ticket)) return;
        if (reusable) {
          showWorkspace("Boundary Library");
          airspaceMessage(root.querySelector("[data-workspace-message]"), "Reusable boundary saved.");
        } else {
          filters.status = "Draft";
          filters.page = 0;
          await showRecord(result.id, {revision:result.revision, mode:mode === "review" ? "review" : "detail"});
        }
      } catch (error) {
        if (live(ticket)) {
          airspaceMessage(errorBox, error.message, true);
          errorBox.focus();
        }
      } finally {
        if (live(ticket)) {
          actions.forEach(button => { button.disabled = false; });
          if (saveProgress) saveProgress.textContent = label;
        }
      }
    };
    drawSelection();
  }

  function libraryView(ticket) {
    const view = root.querySelector("[data-airspace-view]");
    view.innerHTML = `<div class="staff-filters">
      <label class="staff-search">Search boundaries <input type="search" data-library-search placeholder="Country, FIR or identifier"></label>
      <label>Type <select data-library-kind><option value="">All types</option><option value="country">Countries</option>
        <option value="fir">FIRs</option><option value="sector">VATSpy sectors</option><option value="custom">Custom boundaries</option></select></label>
    </div>
    <p data-library-feedback role="status" class="muted"></p>
    <div class="airspace-library-grid">
      <div data-library-results></div><div data-library-preview></div>
    </div>
    ${state.permissions.approve ? `<details class="card staff-panel airspace-disclosure">
      <summary>Refresh reference release</summary>
      <form class="staff-form" data-reference-refresh>
        <div class="airspace-fields">
          <label>Source <select name="source"><option value="country">Natural Earth</option><option value="fir">VATSpy</option></select></label>
          <label>Validated release JSON <input type="file" name="dataset" accept=".json,application/json" required></label>
        </div>
        <div class="staff-actions"><button class="btn ghost small" type="submit">Import release</button></div>
        <p data-import-status hidden></p>
      </form>
    </details>` : ""}`;
    const field = view.querySelector("[data-library-search]");
    const kind = view.querySelector("[data-library-kind]");
    const feedback = view.querySelector("[data-library-feedback]");
    const results = view.querySelector("[data-library-results]");
    const detail = view.querySelector("[data-library-preview]");
    let searchVersion = 0, detailVersion = 0, timer, entries = [], page = 0, selectedKey;

    function showResults() {
      const first = page * AIRSPACE_PAGE_SIZE;
      results.innerHTML = entries.length ? airspaceTable("Boundary references", ["Boundary", "Coverage"],
        entries.slice(first, first + AIRSPACE_PAGE_SIZE).map(row => [
          `<button class="btn ghost small" type="button" data-library-boundary="${esc(row.id)}"
            aria-pressed="${row.id === selectedKey}">${esc(row.id.split(":")[1] + " · " + row.name)}</button>`,
          esc(row.coverage)
        ])) + airspacePaging(entries.length, page) : '<p class="card staff-panel muted">No matching boundary references.</p>';
      results.querySelectorAll("[data-airspace-page]").forEach(button => button.onclick = () => {
        page += Number(button.dataset.airspacePage);
        showResults();
        results.querySelector(`[data-airspace-page="${button.dataset.airspacePage}"]:not(:disabled)`)?.focus();
      });
      results.querySelectorAll("[data-library-boundary]").forEach(button =>
        button.onclick = () => showBoundary(button.dataset.libraryBoundary));
    }

    async function readLibrary() {
      const version = ++searchVersion;
      airspaceMessage(feedback, "Searching boundary library…");
      try {
        const result = await get({library:field.value, kind:kind.value});
        if (!live(ticket) || version !== searchVersion) return;
        entries = result.entries;
        page = 0;
        showResults();
        airspaceMessage(feedback, result.total > entries.length ?
          `${result.total} matches. Refine the search to see results beyond the first ${entries.length}.` : "");
      } catch (error) {
        if (live(ticket) && version === searchVersion) airspaceMessage(feedback, error.message, true);
      }
    }

    async function showBoundary(key) {
      const version = ++detailVersion;
      selectedKey = key;
      results.querySelectorAll("[data-library-boundary]").forEach(button =>
        button.setAttribute("aria-pressed", String(button.dataset.libraryBoundary === key)));
      if (map) removeMap(map.map);
      map = null;
      detail.innerHTML = '<p class="card staff-panel" role="status">Loading boundary…</p>';
      try {
        const row = await get({library:"", boundary:key});
        if (!live(ticket) || version !== detailVersion) return;
        detail.innerHTML = `<section class="card staff-panel airspace-facts">
          <h3 tabindex="-1">${esc(row.name)}</h3><p>${esc(row.coverage)}</p>
          <p class="muted">${esc([row.attribution,row.version,row.retrieved,row.license].filter(Boolean).join(" · "))}</p>
          ${row.geometry ? '<div data-library-map class="airspace-map" role="region" aria-label="Boundary map"></div>' : boundarySummary(row)}
        </section>`;
        if (row.geometry) mountMap(detail.querySelector("[data-library-map]"), [row.geometry]);
        detail.querySelector("h3").focus();
      } catch (error) {
        if (live(ticket) && version === detailVersion) airspaceMessage(detail.firstElementChild, error.message, true);
      }
    }

    field.oninput = () => {
      ++searchVersion;
      clearTimeout(timer);
      timer = setTimeout(() => { if (live(ticket)) void readLibrary(); }, 220);
    };
    kind.onchange = () => { clearTimeout(timer); void readLibrary(); };
    const form = view.querySelector("[data-reference-refresh]");
    if (form) form.onsubmit = async event => {
      event.preventDefault();
      const button = form.querySelector("button");
      const status = form.querySelector("[data-import-status]");
      button.disabled = true;
      airspaceMessage(status, "Validating reference release…");
      try {
        const file = form.elements.dataset.files[0];
        if (!file || file.size > 16 * 1024 * 1024) throw new Error("Choose a reference release JSON file up to 16 MB.");
        const {count} = await post("refresh", {source:form.elements.source.value, dataset:JSON.parse(await file.text())});
        if (!live(ticket)) return;
        airspaceMessage(status, `Reference release imported · ${count} boundaries.`);
        form.reset();
        if (selectedKey) void showBoundary(selectedKey);
        await readLibrary();
      } catch (error) {
        if (live(ticket)) airspaceMessage(status, error.message, true);
      } finally {
        if (live(ticket)) button.disabled = false;
      }
    };
    void readLibrary();
  }

  function auditView() {
    const view = root.querySelector("[data-airspace-view]");
    let page = 0;
    function render() {
      const first = page * AIRSPACE_PAGE_SIZE;
      const rows = state.audit.slice(first, first + AIRSPACE_PAGE_SIZE).map(row => {
        let detail;
        try { detail = JSON.parse(row.detail); } catch { detail = {}; }
        const restriction = state.restrictions.find(item => item.id === detail.id);
        const subject = restriction?.name || detail.name || detail.source || detail.id || "";
        return [esc(airspaceWhen(row.recorded)), esc(row.actor), esc(row.action.replaceAll("_"," ")),
          subject ? esc(subject + (detail.revision ? " · Revision " + detail.revision : "")) : "—"];
      });
      view.innerHTML = rows.length ? airspaceTable("Audit history", ["Recorded", "Staff", "Action", "Subject"], rows)
        + airspacePaging(state.audit.length, page) : '<p class="card staff-panel muted">No audit records to display.</p>';
      view.querySelectorAll("[data-airspace-page]").forEach(button => button.onclick = () => {
        page += Number(button.dataset.airspacePage);
        render();
        view.querySelector(`[data-airspace-page="${button.dataset.airspacePage}"]:not(:disabled)`)?.focus();
      });
    }
    render();
  }

  showWorkspace("Restrictions", false);
}
