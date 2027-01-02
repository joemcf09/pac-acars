/* Profile artwork management for the Fleet Types workspace. */
const fleetArtworkSource = {packaged:"Packaged Default", custom:"Custom Upload", missing:"No Artwork"};

function fleetArtworkThumb(art, label) {
  return art ? `<img class="fleet-art-thumb" src="${esc(art.small || art.master)}" alt="${esc(label)}"
    width="108" height="72" loading="lazy" decoding="async">` : '<span class="muted">No artwork</span>';
}

function fleetArtworkPreview(row, alt) {
  return row?.preview ? `<img src="data:image/webp;base64,${esc(row.preview)}" alt="${esc(alt)}" width="480" height="320">` : "";
}

async function manageFleetArtwork(host, code, render) {
  const endpoint = "/api/staff/fleet-types/artwork";
  const trigger = document.activeElement;
  let workspace;
  try { workspace = await api(endpoint); }
  catch (error) { toast(error.message); return; }
  if (!host.isConnected || !trigger?.isConnected) return;
  const type = workspace.types[code];
  if (code && !type) { toast("This aircraft type no longer exists."); return; }

  const uploadControl = `<label class="field"><span>${code ? "New image" : "Source images"}</span>
      <input type="file" data-art-files accept="image/png,image/webp,image/jpeg" ${code ? "" : "multiple"}></label>
    <small class="muted">PNG, WebP or JPEG · up to ${fmt(workspace.file_limit / 1048576)} MB each.
      ${code ? "Recommended 1536 × 1024 with transparency." : `Up to ${workspace.max_files} images and ${fmt(workspace.batch_limit / 1048576)} MB per batch.`}</small>`;
  const download = (art, name, suffix) => art ?
    `<a class="btn ghost small" href="${esc(art.master)}" download="${esc(code + suffix)}.png">${name}</a>` : "";
  const tile = (title, art, label) => `<section class="fleet-art-tile"><h4>${title}</h4>
    <div class="fleet-art-canvas">${art ? `<img src="${esc(art.medium || art.master)}" alt="${esc(label)}" width="960" height="640">` :
      '<span class="muted">No artwork</span>'}</div>
    ${art ? `<p class="muted">${art.width} × ${art.height} px · ${fmt(art.bytes / 1024)} KB</p>` : ""}</section>`;
  const single = type ? `<p class="fleet-art-model"><b>${esc(code)}</b> · ${esc(type.name)}</p>
    <dl class="fleet-art-meta"><div><dt>Source</dt><dd>${fleetArtworkSource[type.source]}</dd></div>
      ${type.updated_at ? `<div><dt>Last modified</dt><dd>${esc(whenLocal(type.updated_at))} · ${esc(type.actor)}</dd></div>` : ""}</dl>
    ${type.custom_revision && type.source !== "custom" ? '<p class="notice">The custom upload is unavailable. This view shows the effective fallback.</p>' : ""}
    <div class="fleet-art-panels">
      ${tile("Current artwork", type.effective, `Current ${code} artwork`)}
      ${tile("Packaged default", type.packaged, `Packaged ${code} artwork`)}
      <section class="fleet-art-tile"><h4>Proposed replacement</h4><div class="fleet-art-canvas" data-art-single-preview>
        <span class="muted">Choose a source image</span></div><p class="muted" data-art-source-size></p></section>
    </div><div class="staff-actions">
      ${download(type.effective, "Download Current Artwork", "")}
      ${download(type.packaged, "Download Packaged Default", "-packaged")}
      ${type.custom_revision ? `<button class="btn ghost small" type="button" data-art-restore>
        ${type.packaged ? "Restore Packaged Default" : "Remove Custom Artwork"}</button>` : ""}
    </div>` : "";
  const dlg = fleetDialog(host, code ? "Manage Profile Artwork" : "Bulk Upload Profile Artwork", `${single}
    <form class="fleet-form fleet-art-form">${uploadControl}
      <p class="fleet-form-error" role="alert"></p><p role="status" data-art-status></p>
      ${code ? "" : '<div data-art-review></div><label class="fleet-art-confirm" hidden><input type="checkbox"> I confirm the assignments and any replacements shown.</label>'}
      <div class="staff-actions"><button type="submit" class="btn small" disabled>${code ? "Upload and Apply" : "Apply batch"}</button>
        ${fleetClose("Cancel")}</div>
    </form>`);
  dlg.classList.add("fleet-art-dialog");
  if (!code) dlg.classList.add("fleet-art-bulk");
  const form = dlg.querySelector("form");
  const upload = form.querySelector("[data-art-files]");
  const submit = form.querySelector("button[type=submit]");
  const close = form.querySelector("[data-fleet-close]");
  const restore = dlg.querySelector("[data-art-restore]");
  const error = form.querySelector("[role=alert]");
  const status = form.querySelector("[data-art-status]");
  const confirmation = form.querySelector(".fleet-art-confirm");
  const reviewed = form.querySelector("[data-art-review]");
  const headers = {"X-Fleet-Art-CSRF": workspace.csrf};
  let sequence = 0, files = [], plan = null, choices = [], busy = false, changed = false;
  dlg.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
  dlg.addEventListener("close", () => {
    if (changed && host.isConnected) render(code).then(() => {
      if (!code) host.querySelector("#fleetArtworkBulk")?.focus({preventScroll:true});
    });
  }, {once:true});

  function setBusy(value) {
    busy = value;
    upload.disabled = close.disabled = value;
    if (restore) restore.disabled = value;
    if (confirmation) confirmation.querySelector("input").disabled = value;
    reviewed?.querySelectorAll("select").forEach(control => { control.disabled = value; });
    refreshSubmit();
  }

  function assignments() {
    return choices.flatMap((choice, index) => choice && choice !== "_" && !plan.rows[index].error ? [[index, choice]] : []);
  }

  function refreshSubmit() {
    const selected = plan ? assignments() : [];
    const duplicates = new Set(selected.map(([, type]) => type)).size !== selected.length;
    const unassigned = plan?.rows.some(row => !row.error && !choices[row.index]);
    const confirmed = !confirmation || confirmation.querySelector("input").checked;
    submit.disabled = busy || !selected.length || duplicates || unassigned || !confirmed;
    if (confirmation) submit.textContent = selected.length ? `Apply ${selected.length} profile${selected.length === 1 ? "" : "s"}` : "Apply batch";
  }

  function paintResults() {
    const targetCount = choices.reduce((counts, value) => {
      if (value && value !== "_") counts.set(value, (counts.get(value) || 0) + 1);
      return counts;
    }, new Map());
    for (const row of plan.rows) {
      const line = reviewed.querySelector(`[data-art-row="${row.index}"]`);
      const choice = choices[row.index];
      const type = plan.types[choice];
      if (line.dataset.type !== choice) {
        line.querySelector("[data-art-current]").innerHTML = type ? fleetArtworkThumb(type.effective, `Current ${choice} artwork`) : "—";
        line.dataset.type = choice;
      }
      line.querySelector("[data-art-replaces]").textContent = type ? (type.custom_revision ? "Yes" : "No") : "—";
      const outcome = line.querySelector("[data-art-validation]");
      outcome.textContent = row.error || (choice === "_" ? "Skipped" : !choice ? "Choose an aircraft type" :
        targetCount.get(choice) > 1 ? "Duplicate assignment" : row.opaque ? "Ready · opaque background" : "Ready");
    }
    const skipped = plan.rows.filter(row => row.error || choices[row.index] === "_").length;
    status.textContent = skipped ? `${skipped} file${skipped === 1 ? "" : "s"} will be skipped.` : "";
    refreshSubmit();
  }

  function bulkTable() {
    const types = Object.entries(plan.types).sort(([a], [b]) => a.localeCompare(b));
    reviewed.innerHTML = `<div class="table-wrap fleet-art-review" role="region" aria-label="Artwork review" tabindex="0">
      <table class="staff-table"><thead><tr><th scope="col">Source filename</th><th scope="col">Aircraft type</th>
      <th scope="col">Current artwork</th><th scope="col">Proposed replacement</th><th scope="col">Validation</th>
      <th scope="col">Replaces custom</th></tr></thead><tbody>
      ${plan.rows.map(row => `<tr data-art-row="${row.index}"><th scope="row">${esc(row.filename)}</th>
        <td>${row.error ? "—" : `<select aria-label="Aircraft type for ${esc(row.filename)}" data-art-assignment="${row.index}">
        <option value="">Choose aircraft type</option><option value="_">Skip this file</option>
        ${types.map(([key, value]) => `<option value="${esc(key)}" ${key === choices[row.index] ? "selected" : ""}>${esc(key + " · " + value.name)}</option>`).join("")}</select>`}</td>
        <td data-art-current>—</td><td class="fleet-art-preview-thumb">${fleetArtworkPreview(row, `Proposed ${row.filename}`) || "—"}</td>
        <td data-art-validation></td><td data-art-replaces></td></tr>`).join("")}</tbody></table></div>`;
    for (const select of reviewed.querySelectorAll("[data-art-assignment]")) {
      select.onchange = () => {
        choices[+select.dataset.artAssignment] = select.value;
        confirmation.querySelector("input").checked = false;
        paintResults();
      };
    }
    confirmation.hidden = false;
    confirmation.querySelector("input").checked = false;
    paintResults();
  }

  upload.onchange = async () => {
    const pending = ++sequence;
    files = [...upload.files];
    plan = null;
    error.textContent = status.textContent = "";
    if (reviewed) {
      reviewed.replaceChildren();
      confirmation.hidden = true;
    } else {
      dlg.querySelector("[data-art-single-preview]").innerHTML = '<span class="muted">Choose a source image</span>';
      dlg.querySelector("[data-art-source-size]").textContent = "";
    }
    refreshSubmit();
    if (!files.length) return;
    if (files.length > workspace.max_files || files.reduce((sum, file) => sum + file.size, 0) > workspace.batch_limit) {
      error.textContent = "Select a smaller artwork batch.";
      return;
    }
    const body = new FormData();
    files.forEach(file => body.append("images", file));
    if (code) body.set("code", code);
    status.textContent = "Preparing artwork previews…";
    try {
      const response = await api(endpoint + "/preview", {method:"POST", headers, body});
      if (!dlg.open || pending !== sequence) return;
      plan = response;
      choices = plan.rows.map(row => row.error ? "_" : row.match);
      status.textContent = "";
      if (!code) { bulkTable(); return; }
      const row = plan.rows[0];
      dlg.querySelector("[data-art-single-preview]").innerHTML = fleetArtworkPreview(row, `Proposed ${code} artwork`) ||
        '<span class="muted">Preview unavailable</span>';
      if (row.error) error.textContent = row.error;
      else {
        dlg.querySelector("[data-art-source-size]").textContent = `Source ${row.source_size.join(" × ")} px`;
        status.textContent = row.opaque ? "This image has an opaque background." : "Preview ready.";
      }
      refreshSubmit();
    } catch (failure) {
      if (dlg.open && pending === sequence) { status.textContent = ""; error.textContent = failure.message; }
    }
  };
  if (confirmation) confirmation.onchange = refreshSubmit;

  form.onsubmit = async event => {
    event.preventDefault();
    if (submit.disabled) return;
    const selected = assignments();
    const body = new FormData();
    body.set("confirmed", "1");
    body.set("assignments", JSON.stringify(selected));
    body.set("token", plan.token);
    for (const [index] of selected) body.append(`image_${index}`, files[index]);
    error.textContent = "";
    setBusy(true);
    status.textContent = "Applying reviewed artwork…";
    try {
      const result = await api(endpoint + "/apply", {method:"POST", headers, body});
      const applied = result.results.filter(row => row.revision).length;
      const failed = result.results.length - applied;
      changed ||= applied > 0;
      if (code && applied) {
        toast(`${code} profile artwork applied.`);
        dlg.close();
        return;
      }
      status.textContent = `${applied} applied · ${failed} failed · ${files.length - selected.length} skipped`;
      if (code) error.textContent = result.results[0].error || "";
      else {
        for (const resultRow of result.results) {
          reviewed.querySelector(`[data-art-row="${resultRow.index}"] [data-art-validation]`).textContent =
            resultRow.revision ? "Applied" : resultRow.error;
        }
        reviewed.querySelectorAll("[data-art-assignment]").forEach(select => { select.closest("td").textContent = select.value; });
        confirmation.hidden = true;
        close.textContent = "Done";
      }
      plan = null;
    } catch (failure) {
      status.textContent = "";
      error.textContent = failure.message;
    } finally { setBusy(false); }
  };

  if (restore) restore.onclick = async () => {
    const action = type.packaged ? "Restore the packaged default" : "Remove the custom upload";
    if (!confirm(`${action} for ${code}?`)) return;
    error.textContent = "";
    setBusy(true);
    try {
      await api(endpoint + "/restore", {method:"POST", headers:{...headers, "Content-Type":"application/json"},
        body:{code, expected:type.custom_revision}});
      changed = true;
      toast(type.packaged ? `${code} packaged artwork restored.` : `${code} custom artwork removed.`);
      dlg.close();
    } catch (failure) { error.textContent = failure.message; }
    finally { setBusy(false); }
  };
}
