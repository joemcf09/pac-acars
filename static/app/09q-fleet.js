const TYPE_FIELDS = [
  ["code", "Type code", "text", "e.g. B744F"], ["name", "Name", "text", "Boeing 747-400F"], ["icao", "ICAO type", "text", "B744"],
  ["simbrief_type", "SimBrief type", "text", "B744"], ["simbrief_airframe", "SimBrief airframe ID (optional)", "text", "277074_1793915409207"], ["simbrief_airframe_xp", "X-Plane SimBrief airframe ID (optional, for types flown in both sims)", "text", "277074_1796176546866"], ["sim", "Simulator", "select", ["MSFS", "X-Plane", "MSFS and X-Plane"]],
  ["sim_model", "Add-on aircraft", "text", ""], ["division", "Division", "text", "PAC"], ["role", "Role", "text", ""],
  ["unlock_rank", "Unlocked at rank", "rank", ""], ["max_payload_lbs", "Max payload (lb)", "number", ""], ["mtow_lbs", "MTOW (lb)", "number", ""],
  ["range_nm", "Nominal range (NM)", "number", ""], ["min_rwy_ft", "Runway needed (ft)", "number", ""], ["cruise_ktas", "Cruise speed (kt TAS)", "number", ""],
  ["mach", "Cruise Mach", "number", ""], ["tailstrike_pitch", "Tail-clearance reference pitch (°)", "number", ""], ["fuel_burn_pph", "Fuel burn (lb/h)", "number", ""],
  ["usable_fuel_lbs", "Usable fuel capacity (lb)", "number", ""],
  ["maint_per_bh", "Maintenance ($/block h)", "number", ""], ["ownership_per_bh", "Ownership ($/block h)", "number", ""],
  ["engines", "Engines", "text", ""], ["crew", "Flight crew", "text", ""], ["main_deck", "Main deck", "text", ""], ["entered_service", "Type in service since", "number", ""],
  ["cargo_volume_ft3", "Cargo volume, main + lower (ft³)", "number", ""], ["volume_source", "Volume source", "text", ""],
  ["description", "Description", "textarea", ""]];

const fleetTag = (label, tone, detail = "") =>
  `<span class="tag ${tone}"${detail ? ` title="${esc(detail)}"` : ""}>${esc(label)}</span>`;
const fleetCommand = (action, label) =>
  `<button type="button" data-fleet-command="${action}">${label}</button>`;
const fleetActions = (label, commands, caption = "Actions", accessible = "Actions for " + label) =>
  `<button class="btn ghost small fleet-action" type="button" data-fleet-actions aria-label="${esc(accessible)}"
    aria-expanded="false">${caption} <span aria-hidden="true">▾</span></button><template>${commands}</template>`;

function bindFleetActions(host, run) {
  const menu = host.querySelector(".fleet-actions-menu");
  const table = host.querySelector(".table-wrap");
  let trigger;
  const placeMenu = () => {
    const rect = trigger.getBoundingClientRect();
    const left = Math.max(8, rect.right - menu.offsetWidth);
    const top = rect.bottom + menu.offsetHeight + 10 > innerHeight ? rect.top - menu.offsetHeight - 4 : rect.bottom + 4;
    Object.assign(menu.style, {left: left + "px", top: Math.max(8, top) + "px"});
  };
  menu.addEventListener("toggle", () => {
    if (!menu.matches(":popover-open")) trigger?.setAttribute("aria-expanded", "false");
  });
  table?.addEventListener("scroll", () => {
    if (!menu.matches(":popover-open")) return;
    const anchor = trigger.getBoundingClientRect(), viewport = table.getBoundingClientRect();
    if (anchor.right <= viewport.left || anchor.left >= viewport.right ||
        anchor.bottom <= viewport.top || anchor.top >= viewport.bottom) menu.hidePopover();
    else placeMenu();
  });
  host.onclick = event => {
    const button = event.target.closest("[data-fleet-actions]");
    if (button) {
      if (trigger === button && menu.matches(":popover-open")) { menu.hidePopover(); return; }
      if (menu.matches(":popover-open")) menu.hidePopover();
      trigger?.setAttribute("aria-expanded", "false");
      trigger = button;
      menu.replaceChildren(button.nextElementSibling.content.cloneNode(true));
      menu.showPopover({source: button});
      placeMenu();
      button.setAttribute("aria-expanded", "true");
      menu.querySelector("button").focus({preventScroll: true});
      return;
    }
    const command = event.target.closest("[data-fleet-command]");
    if (command && trigger) {
      menu.hidePopover();
      trigger.focus({preventScroll: true});
      run(command.dataset.fleetCommand, trigger.closest("tr"), trigger);
    }
  };
}

function fleetDialog(host, title, content) {
  host.querySelector(".fleet-dialog")?.remove();
  const dlg = document.createElement("dialog");
  dlg.className = "fleet-dialog";
  dlg.setAttribute("aria-label", title);
  dlg.innerHTML = `<h3>${esc(title)}</h3>${content}`;
  host.appendChild(dlg);
  dlg.querySelector("[data-fleet-close]").onclick = () => dlg.close();
  dlg.addEventListener("close", () => dlg.remove(), {once: true});
  dlg.showModal();
  return dlg;
}

const fleetClose = label => `<button class="btn ghost small" type="button" data-fleet-close>${label}</button>`;
const fleetSubmit = label => `<p class="fleet-form-error" role="alert"></p><div class="staff-actions">
  <button class="btn small" type="submit">${label}</button>${fleetClose("Cancel")}</div>`;

async function staffTypes(host = $("#staffBody")) {
  host.classList.add("staff-fleet-page");
  let data;
  try { data = await api("/api/staff/fleet-types"); }
  catch (error) { host.innerHTML = `<p class="notice err" role="alert">${esc(error.message)}</p>`; return; }
  if (!host.isConnected) return;
  const canEdit = hasRoleGrant("fleet.types.manage");
  const render = async code => {
    await staffTypes(host);
    if (code) [...host.querySelectorAll("[data-type]")].find(row => row.dataset.type === code)
      ?.querySelector("[data-fleet-actions]")?.focus({preventScroll: true});
  };
  const edit = type => {
    const adding = !type;
    const dlg = fleetDialog(host, adding ? "Add aircraft type" : `Edit ${type.code}`,
      `<form class="fleet-form"><div class="fleet-type-fields">
      ${TYPE_FIELDS.map(([key, label, kind, options]) => {
        const value = type?.[key] ?? (key === "sim" ? "MSFS" : "");
        const choices = kind === "rank" ? [["", type ? `Default (${type.unlock_rank_effective})` : "Second Officer (default)"],
          ...data.ranks.map(rank => [rank, rank])] : kind === "select" ? options.map(option => [option, option]) : null;
        const input = choices ? mxSelect(key, choices, value)
          : kind === "textarea" ? `<textarea name="${key}" rows="3">${esc(value)}</textarea>`
          : `<input name="${key}" type="${kind}" ${kind === "number" ? 'step="any"' : ""}
              value="${esc(value)}" placeholder="${esc(options)}" ${key === "code" && !adding ? "readonly" : ""}>`;
        const field = `<label class="field ${kind === "textarea" ? "full" : ""}"><span>${label}</span>${input}</label>`;
        const explanation = {
          division: "Division-based schedules use this classification to determine which active types can be assigned.",
          range_nm: "A planning reference. Sectors above this figure can be scheduled. Release depends on the fuel and weight plan.",
          usable_fuel_lbs: "Enter the verified capacity for the simulated variant. Release block fuel must fit in the usable tanks."
        }[key];
        return explanation ? `<div class="staff-help-field">${field}${staffHelp(label, explanation)}</div>` : field;
      }).join("")}
      ${adding ? '<p class="muted full">Blank fuel burn and cost fields are estimated from payload. A photo can be added after saving.</p>'
        : '<label class="field"><span>Photo</span><input name="photo" type="file" accept="image/png,image/jpeg,image/webp"></label>'}</div>
      ${fleetSubmit(adding ? "Add type" : "Save type")}</form>`);
    dlg.classList.add("fleet-type-dialog");
    mxForm(dlg.querySelector("form"), async fields => {
      const photo = fields.get("photo");
      fields.delete("photo");
      const result = await api("/api/staff/fleet-types", {method: "POST", body: Object.fromEntries(fields)});
      if (photo?.size) {
        const upload = new FormData();
        upload.append("photo", photo);
        const response = await fetch(`/api/fleet/${encodeURIComponent(result.code)}/photo`, {method: "POST", body: upload});
        if (!response.ok) throw new Error(`${result.code} saved. Photo upload failed (${response.status}).`);
      }
      dlg.close();
      toast(result.new ? `${result.code} added. Add registrations in Airframes.` : `${result.code} saved.`);
      refreshCore();
      await render(result.code);
    });
  };
  const heritage = async (code, button) => {
    button.disabled = true;
    try {
      const latest = await api("/api/staff/fleet-types");
      if (!host.isConnected || !button.isConnected) return;
      const type = latest.types.find(entry => entry.code === code);
      if (!type?.retired) { toast("Retire this aircraft type before configuring Heritage."); await render(code); return; }
      const selected = new Set(type.heritage_for || []);
      const active = latest.types.filter(entry => !entry.retired);
      const unavailable = [...selected].filter(saved => !active.some(entry => entry.code === saved));
      const choices = [...active, ...unavailable.map(saved => ({code: saved, name: "Unavailable · clear before saving"}))];
      const dlg = fleetDialog(host, `Configure Heritage · ${code}`, `<form class="fleet-form">
        <p class="muted">Choose the active fleet types this aircraft may replace on eligible line flights. Clear every selection to keep it retired without replacements.</p>
        <fieldset class="fleet-heritage-options"><legend>Replacement aircraft types ${staffHelp("Heritage replacements", "Pilots book a real tail of an eligible replacement type, then plan and fly the Heritage aircraft within its own limits. The assigned tail keeps the hours and cycles.")}</legend>
        ${choices.map(entry => `<label><input type="checkbox" name="heritage_for" value="${esc(entry.code)}" ${selected.has(entry.code) ? "checked" : ""}>
          <b>${esc(entry.code)}</b><span>${esc(entry.name)}</span></label>`).join("") || '<p class="muted">No replacement types are available.</p>'}
        </fieldset>${fleetSubmit("Save")}</form>`);
      button.disabled = false;
      mxForm(dlg.querySelector("form"), async fields => {
        const saved = await api(`/api/staff/fleet-types/${encodeURIComponent(code)}/heritage`, {
          method: "POST", body: {heritage_for: fields.getAll("heritage_for")}
        });
        dlg.close();
        toast(saved.heritage_for.length ? `${code} Heritage replacements saved.` : `${code} Heritage replacements cleared.`);
        refreshCore();
        await render(code);
      });
    } catch (error) { toast(error.message); }
    finally { button.disabled = false; }
  };
  const types = [...data.types].sort((a, b) => a.code.localeCompare(b.code));
  host.innerHTML = `<div class="staff-page-bar fleet-toolbar"><div class="staff-help-caption"><h2>Fleet Types</h2>
      ${staffHelp("Fleet types", "A type defines equipment and performance for a model. An airframe is an individual registration with its own location, hours and maintenance records.")}</div>
      <div class="staff-actions"><span class="muted">${types.length} aircraft types</span>
      ${canEdit ? '<button class="btn ghost small" type="button" id="typeBulkArtwork">Bulk Upload Profile Artwork</button><button class="btn small" type="button" id="typeNew">Add aircraft type</button>' : ""}</div></div>
    <div class="table-wrap fleet-table-wrap" role="region" aria-label="Fleet Types" tabindex="0">
    <table class="staff-table fleet-table"><thead><tr>
      <th scope="col">Type</th><th scope="col">Aircraft</th><th scope="col">Profile Artwork</th><th scope="col">Simulator</th><th scope="col" class="fleet-number">Payload</th>
      <th scope="col" class="fleet-number">Nominal range</th><th scope="col">Unlock rank</th><th scope="col" class="fleet-number">Airframes</th>
      <th scope="col" class="fleet-number">Flights</th><th scope="col">Status</th>${canEdit ? '<th scope="col">Actions</th>' : ""}
    </tr></thead><tbody>${types.map(type => {
      const replacements = type.heritage_for || [];
      const status = type.retired ? replacements.length ? fleetTag("Heritage", "blue") : fleetTag("Retired", "grey") : fleetTag("Active", "green");
      return `<tr data-type="${esc(type.code)}"><th scope="row"><b>${esc(type.code)}</b>
        <small class="fleet-meta">ICAO ${esc(type.icao)} · SB ${esc(type.simbrief_type)}${type.simbrief_airframe ? " · Custom" : ""}</small></th>
        <td>${esc(type.name)}${type.custom_type ? '<small class="fleet-meta">Staff-created</small>' : ""}</td><td>${fleetProfileThumb(type.profile_artwork)}</td><td>${esc(type.sim || "MSFS")}</td>
        <td class="fleet-number">${fmt(type.max_payload_lbs)} lb</td><td class="fleet-number">${fmt(type.range_nm)} nm</td>
        <td>${esc(type.unlock_rank_effective)}</td><td class="fleet-number">${type.airframes}</td><td class="fleet-number">${type.pireps}</td>
        <td>${status}${type.retired && replacements.length ? `<small class="fleet-meta">For ${esc(replacements.join(", "))}</small>` : ""}</td>
        ${canEdit ? `<td>${fleetActions(type.code, fleetCommand("edit", "Edit aircraft type") + fleetCommand("profileArtwork", "Manage Profile Artwork") +
          (type.retired ? fleetCommand("heritage", "Configure Heritage") : "") +
          fleetCommand(type.retired ? "restore" : "retire", type.retired ? "Restore aircraft type" : "Retire aircraft type") +
          (!type.airframes && !type.pireps ? fleetCommand("delete", "Delete aircraft type") : ""))}</td>` : ""}</tr>`;
    }).join("")}</tbody></table></div><div class="fleet-actions-menu" popover></div>`;
  if (canEdit) {
    host.insertAdjacentHTML("beforeend", '<details class="staff-panel ops-details"><summary>Fleet economics</summary><div id="fleetEconomics"></div></details>');
    const panel = host.querySelector("#fleetEconomics");
    const details = panel.parentElement;
    details.addEventListener("toggle", function load() {
      if (!details.open) return;
      details.removeEventListener("toggle", load);
      staffFleetEconomics(panel, host);
    });
  }
  host.querySelector("#typeNew")?.addEventListener("click", () => edit(null));
  host.querySelector("#typeBulkArtwork")?.addEventListener("click", () => fleetProfileBulk(host, types, render));
  if (!canEdit) return;
  bindFleetActions(host, async (action, row, button) => {
    const code = row.dataset.type;
    if (action === "edit") { edit(types.find(type => type.code === code)); return; }
    if (action === "profileArtwork") { await fleetProfileEditor(host, code, render); return; }
    if (action === "heritage") { await heritage(code, button); return; }
    const retire = action === "retire";
    const deleting = action === "delete";
    if (retire && !confirm(`Retire the ${code}? It can't be booked until you restore it.`)) return;
    if (deleting && !confirm(`Delete the ${code} type completely?`)) return;
    const endpoint = `/api/staff/fleet-types/${encodeURIComponent(code)}`;
    try {
      if (deleting) await api(endpoint, {method: "DELETE"});
      else await api(endpoint + "/retire", {method: "POST", body: {retired: retire}});
      toast(deleting ? "Type deleted." : retire ? "Type retired." : "Type restored.");
      refreshCore();
      await render(code);
    } catch (error) { toast(error.message); }
  });
}

// Profile artwork is distinct from the legacy type photograph. All URLs and
// revision tokens come from the server; files are retained locally until Apply.
const fleetProfilePath = code => `/api/staff/fleet-types/${encodeURIComponent(code)}/profile-artwork`;
function fleetProfileThumb(profile) {
  const art = profile?.effective;
  return `<div class="fleet-profile-thumb">${art ? `<img src="${esc(art.small || art.master)}" alt="" loading="lazy">` : '<span class="muted">—</span>'}
    <small>${esc(profile?.source || "No Artwork")}</small></div>`;
}

function fleetProfileImage(art, alt) {
  return art ? `<img src="${esc(art.medium || art.master)}" alt="${esc(alt)}">` : '<span class="muted">No artwork</span>';
}

function fleetProfileDownload(art, label, code) {
  return art ? `<a class="btn ghost small" href="${esc(art.master)}" download="${esc(code)}.png">${label}</a>` : "";
}

async function fleetProfilePreview(file, limit) {
  if (!file || file.size > limit) throw new Error("Image exceeds the upload size limit.");
  if (!/\.(png|webp|jpe?g)$/i.test(file.name)) throw new Error("Choose a PNG, WebP or JPEG image.");
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    img.src = url;
    await img.decode();
    const w = img.naturalWidth, h = img.naturalHeight;
    if (!w || !h || Math.max(w,h) > 4096 || w*h > 16000000) throw new Error("Images must fit within 4096 pixels per side and 16 megapixels.");
    const canvas = document.createElement("canvas");
    canvas.width = w; canvas.height = h;
    const ctx = canvas.getContext("2d", {willReadFrequently: true});
    ctx.drawImage(img, 0, 0);
    const pixels = ctx.getImageData(0,0,w,h).data;
    let opaque = true;
    for (let i = 3; i < pixels.length; i += 4) if (pixels[i] < 255) { opaque = false; break; }
    return {url, w, h, opaque};
  } catch (error) {
    URL.revokeObjectURL(url);
    throw new Error(error.message || "Image could not be decoded.");
  }
}

async function fleetProfileApply(code, meta, action, file, mode = "single", revision = meta.revision) {
  const body = new FormData();
  body.append("action", action);
  body.append("revision", revision || "");
  body.append("mode", mode);
  if (file) body.append("image", file);
  const response = await fetch(fleetProfilePath(code), {
    method: "POST", headers: {"X-Artwork-Confirmation": meta.confirmation || ""}, body
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || `Upload failed (HTTP ${response.status}).`);
  return result;
}

async function fleetProfileEditor(host, code, render) {
  let meta;
  try { meta = await api(fleetProfilePath(code)); }
  catch (error) { toast(error.message); return; }
  if (!host.isConnected) return;
  const current = meta.effective;
  const restored = meta.default ? "Restore Packaged Default" : "Remove Custom Artwork";
  const dlg = fleetDialog(host, `Profile Artwork · ${code}`, `
    <p>${esc(meta.title)} · <strong>${esc(meta.source)}</strong></p>
    ${meta.modified ? `<p class="muted">Last modified ${esc(new Date(meta.modified * 1000).toLocaleString())} by ${esc(meta.actor)}</p>` : ""}
    ${meta.unavailable ? '<p class="notice err">Custom artwork is unavailable. A fallback is displayed.</p>' : ""}
    <div class="fleet-profile-previews">
      <section><h4>Current artwork</h4><div class="fleet-profile-preview">${fleetProfileImage(current, "Current profile artwork")}</div>
        ${current ? `<p class="muted">${current.width} × ${current.height} · ${esc(fileSize(current.bytes))}</p>` : ""}
        ${fleetProfileDownload(current, "Download Current Artwork", code)}</section>
      <section><h4>Packaged default</h4><div class="fleet-profile-preview">${fleetProfileImage(meta.default, "Packaged default profile artwork")}</div>
        ${fleetProfileDownload(meta.default, "Download Packaged Default", code)}</section>
    </div>
    <label class="field"><span>New profile image</span><input type="file" data-profile-file accept=".png,.webp,.jpg,.jpeg,image/png,image/webp,image/jpeg"></label>
    <p class="muted">Recommended 1536 × 1024, transparent PNG · up to ${esc(fileSize(meta.max_bytes))}. Existing margins and proportions are preserved.</p>
    <section data-proposed hidden><h4>Proposed replacement</h4><div class="fleet-profile-preview"><img alt="Proposed profile artwork"></div><p data-profile-dimensions></p></section>
    <p class="fleet-form-error" role="alert"></p>
    <div class="staff-actions"><button class="btn small" type="button" data-profile-apply disabled>Upload and Apply</button>
      ${meta.revision ? `<button class="btn ghost small" type="button" data-profile-restore>${restored}</button>` : ""}
      ${fleetClose("Cancel")}</div>`);
  dlg.classList.add("fleet-type-dialog");
  const input = dlg.querySelector("[data-profile-file]"), apply = dlg.querySelector("[data-profile-apply]");
  const errorBox = dlg.querySelector(".fleet-form-error"), proposed = dlg.querySelector("[data-proposed]");
  const restore = dlg.querySelector("[data-profile-restore]");
  let preview, selecting = 0, busy = false;
  const dispose = () => { if (preview) URL.revokeObjectURL(preview.url); preview = null; };
  dlg.addEventListener("close", () => { selecting++; dispose(); });
  dlg.addEventListener("cancel", e => { if (busy) e.preventDefault(); });
  input.onchange = async () => {
    const version = ++selecting;
    dispose(); apply.disabled = true; proposed.hidden = true; errorBox.textContent = "";
    if (!input.files[0]) return;
    try {
      const result = await fleetProfilePreview(input.files[0], meta.max_bytes);
      if (!dlg.isConnected || version !== selecting) { URL.revokeObjectURL(result.url); return; }
      preview = result; proposed.hidden = false;
      proposed.querySelector("img").src = preview.url;
      proposed.querySelector("[data-profile-dimensions]").textContent =
        `${preview.w} × ${preview.h}${preview.opaque ? " · Opaque image: its background will be retained." : " · Transparency detected."}`;
      apply.disabled = false;
    } catch (error) { if (version === selecting) errorBox.textContent = error.message; }
  };
  const run = async action => {
    if (busy) return;
    busy = true; input.disabled = true; apply.disabled = true;
    if (restore) restore.disabled = true;
    dlg.querySelector("[data-fleet-close]").disabled = true; errorBox.textContent = "";
    try {
      await fleetProfileApply(code, meta, action, action === "upload" ? input.files[0] : null);
      dlg.close(); toast(`${code} profile artwork updated.`); await render(code);
    } catch (error) {
      errorBox.textContent = error.message; input.disabled = false; apply.disabled = !preview;
      if (restore) restore.disabled = false;
      dlg.querySelector("[data-fleet-close]").disabled = false;
    } finally { busy = false; }
  };
  apply.onclick = () => run("upload");
  if (restore) restore.onclick = () => { if (confirm(`${restored} for ${code}?`)) run("restore"); };
}

async function fleetProfileBulk(host, types, render) {
  if (!types.length) return;
  let token;
  try { token = await api(fleetProfilePath(types[0].code)); }
  catch (error) { toast(error.message); return; }
  if (!host.isConnected) return;
  const byCode = new Map(types.map(type => [type.code, type]));
  const dlg = fleetDialog(host, "Bulk Upload Profile Artwork", `
    <label class="field"><span>Choose master images</span><input type="file" multiple data-bulk-files accept=".png,.webp,.jpg,.jpeg,image/png,image/webp,image/jpeg"></label>
    <p class="muted">Match by aircraft type code (e.g. B738F.png). Review each assignment, then explicitly apply the batch.</p>
    <div class="table-wrap fleet-profile-review"><table class="staff-table"><thead><tr><th>Filename / assignment</th><th>Current artwork</th><th>Proposed artwork</th><th>Status</th></tr></thead><tbody></tbody></table></div>
    <p data-bulk-summary role="status"></p>
    <div class="staff-actions"><button class="btn small" type="button" data-bulk-apply disabled>Apply reviewed uploads</button>${fleetClose("Cancel")}</div>`);
  dlg.classList.add("fleet-profile-bulk-dialog");
  const input = dlg.querySelector("[data-bulk-files]"), tbody = dlg.querySelector("tbody"), apply = dlg.querySelector("[data-bulk-apply]");
  const summary = dlg.querySelector("[data-bulk-summary]"), close = dlg.querySelector("[data-fleet-close]");
  let entries = [], selecting = 0, busy = false, applied = false;
  const dispose = () => entries.forEach(e => { if (e.preview) URL.revokeObjectURL(e.preview.url); });
  dlg.addEventListener("close", () => { selecting++; dispose(); if (applied && host.isConnected) render(); });
  dlg.addEventListener("cancel", e => { if (busy) e.preventDefault(); });
  function renderRows() {
    const counts = new Map();
    entries.forEach(e => { if (e.code) counts.set(e.code, (counts.get(e.code) || 0) + 1); });
    let ready = 0;
    tbody.innerHTML = entries.map((e, i) => {
      const type = byCode.get(e.code), duplicate = counts.get(e.code) > 1;
      const profile = type?.profile_artwork;
      const status = e.result || e.error || (!e.preview ? "Validating…" : !type ? "Assign aircraft type" :
        duplicate ? "Duplicate assignment" : `Ready · ${profile?.revision ? "replaces custom artwork" : "new override"}${e.preview.opaque ? " · opaque background" : ""}`);
      e.ready = !e.error && !!e.preview && !!type && !duplicate && !e.result;
      if (e.ready) ready++;
      return `<tr><td><strong>${esc(e.file.name)}</strong><select data-bulk-assignment="${i}" aria-label="Aircraft type for ${esc(e.file.name)}" ${busy || applied ? "disabled" : ""}>
        <option value="">Select aircraft type</option>${types.map(t => `<option value="${esc(t.code)}" ${t.code === e.code ? "selected" : ""}>${esc(t.code)} · ${esc(t.name)}</option>`).join("")}</select></td>
        <td>${fleetProfileThumb(profile)}</td><td>${e.preview ? `<img class="fleet-profile-bulk-image" src="${esc(e.preview.url)}" alt="Proposed replacement"><small>${e.preview.w} × ${e.preview.h}</small>` : "—"}</td>
        <td>${esc(status)}</td></tr>`;
    }).join("");
    apply.disabled = busy || applied || !entries.length || ready !== entries.length;
    tbody.querySelectorAll("[data-bulk-assignment]").forEach(select => select.onchange = () => {
      entries[Number(select.dataset.bulkAssignment)].code = select.value;
      renderRows();
      tbody.querySelector(`[data-bulk-assignment="${select.dataset.bulkAssignment}"]`)?.focus();
    });
    if (!applied) summary.textContent = `${ready} of ${entries.length} ready for upload`;
  }
  input.onchange = async () => {
    const version = ++selecting; dispose();
    applied = false;
    entries = [...input.files].map(file => {
      const code = file.name.replace(/\.[^.]+$/, "").toUpperCase();
      return {file, code: byCode.has(code) ? code : ""};
    });
    renderRows();
    for (const e of entries) {
      try {
        const result = await fleetProfilePreview(e.file, token.max_bytes);
        if (!dlg.isConnected || version !== selecting) { URL.revokeObjectURL(result.url); return; }
        e.preview = result;
      } catch (error) { e.error = error.message; }
      if (!dlg.isConnected || version !== selecting) return;
      renderRows();
    }
  };
  apply.onclick = async () => {
    if (!entries.length || !entries.every(e => e.ready) || !confirm(`Apply ${entries.length} reviewed profile artwork uploads?`)) return;
    busy = true; applied = true; apply.disabled = true; input.disabled = true; close.disabled = true;
    let successes = 0; renderRows();
    for (const e of entries) {
      try {
        await fleetProfileApply(e.code, token, "upload", e.file, "bulk", byCode.get(e.code).profile_artwork?.revision);
        e.result = "Applied"; successes++;
      } catch (error) { e.result = "Failed: " + error.message; }
      renderRows();
    }
    busy = false; close.disabled = false; close.textContent = "Close";
    summary.textContent = `${successes} applied · ${entries.length - successes} failed. Failed uploads retained the previous artwork.`;
  };
}

const AF_STATUS = ["Available", "Maintenance", "Inspection", "A-check due", "Damaged", "Stored"];
const FLEET_OWNERSHIP = {owned: "Owned", leased: "Dry lease", wet_lease: "Wet lease", unclassified: "Unclassified"};
const ownershipKey = frame => frame.ownership || "unclassified";
const ownershipLabel = frame => FLEET_OWNERSHIP[ownershipKey(frame)] || "Unknown";

const AF_MX_STATUS = new Set(["Maintenance", "Inspection", "A-check due", "Heavy check due", "Heavy check", "Damaged", "MX work order"]);

function fleetAvailability(frame, type) {
  const recorded = frame.recorded_status || frame.status || "Unknown";
  const commercial = frame.commercially_committed || frame.commercial_assignment;
  const busy = recorded === "Booked" || frame.reservation || frame.liveOperation;
  const grounded = AF_MX_STATUS.has(recorded) || frame.maintenance_hold || frame.aog ||
    frame.open_items?.some(item => item.severity === "grounding" || item.overdue) ||
    (frame.maintenance_restriction && !["Stored", "Retired", "Delivery", "On order"].includes(recorded));
  const states = [];
  if (grounded) states.push(["Grounded", "amber", frame.maintenance_restriction || frame.aog?.title || frame.note || recorded]);
  if (commercial) states.push(["ACMI committed", "blue",
    [frame.commercial_assignment?.name, "Ordinary fleet restricted"].filter(Boolean).join(" · ")]);
  if (busy) states.push([frame.liveOperation ? "Operating" : "Booked", "dark",
    reservationSummary({...frame, commercially_committed: false})]);
  if (recorded === "Retired") states.push(["Airframe retired", "grey", ""]);
  else if (type?.retired) states.push(["Type retired", "grey", ""]);
  else if (!type) states.push(["Unknown type", "grey", ""]);
  if (!states.length) states.push([recorded, recorded === "Available" ? "green" : "grey", frame.note]);
  return {recorded, commercial, busy, grounded, states};
}

function fleetFuelDetails(frame) {
  const pounds = frame.fuel_onboard_lbs, value = frame.fuel_value_usd;
  const details = [
    ["Fuel onboard", pounds == null ? "Unknown" : `${fmt(pounds)} lb`],
    ["Observation status", pounds == null ? "No quantity observed" : frame.fuel_continuity ? "Observed" : "Prior observation"],
    ["Estimated value", value == null ? "Unknown" : value.toLocaleString("en-US", {style: "currency", currency: "USD"})],
    ["Average unit cost", value != null && pounds > 0 ? "$" + (value / pounds).toFixed(4) + "/lb" : "Unknown"],
    ["Observed at", frame.fuel_updated_at == null ? "Unknown" : aviation.stamp(frame.fuel_updated_at)],
    ["Source", frame.fuel_observation_pirep_id ? `PIREP ${frame.fuel_observation_pirep_id}` :
      frame.fuel_observation_otto_id ? `Otto flight ${frame.fuel_observation_otto_id}` : "Unknown"]
  ];
  return `<dl class="fleet-facts">${details.map(([label, detail]) => `<dt>${label}</dt><dd>${esc(detail)}</dd>`).join("")}</dl>
    ${frame.fuel_inventory_note ? `<p class="muted">${esc(frame.fuel_inventory_note)}</p>` : ""}
    <p class="muted">This inventory display is informational and does not affect financial settlement.</p>${fleetClose("Close")}`;
}

async function staffAirframes(host = $("#staffBody"), focusReg) {
  host.classList.add("staff-fleet-page");
  let data, operations;
  try {
    [data, operations] = await Promise.all([api("/api/staff/airframes"), api("/api/fleet-reservations").catch(() => ({}))]);
  } catch (error) { host.innerHTML = `<p class="notice err" role="alert">${esc(error.message)}</p>`; return; }
  if (!host.isConnected) return;
  const frames = data.airframes || [];
  const types = data.types;
  const canEdit = hasRoleGrant("fleet.airframes.manage");
  const canSignOff = canEdit && hasRoleGrant("fleet.maintenance.manage");
  const selectable = frame => canEdit && frame.economics &&
    (!frame.ownership || data.ownership_contracts && (frame.ownership === "owned" || frame.economics.contract_unresolved));
  const costSummary = frame => {
    const terms = frame.economics;
    if (!terms?.active) return "";
    const rate = `${fleetRate(terms.allocation_rate)}/h · ${esc(terms.source)}`;
    const rent = terms.ownership === "leased" && frame.lease_rate != null ? ` · ${fleetRate(frame.lease_rate)}/month contracted` : "";
    return ` · <span title="${rate}${rent}">${rate}${rent}</span>`;
  };
  const activeTypes = Object.keys(types).filter(code => !types[code].retired);
  const typeCodes = Object.keys(types).sort();
  const availability = new Map(frames.map(frame => {
    frame.reservation = operations.reservations?.[frame.reg];
    frame.liveOperation = operations.active_airframes?.[frame.reg];
    return [frame.reg, fleetAvailability(frame, types[frame.type])];
  }));
  const busy = frame => availability.get(frame.reg).busy;
  const retired = frame => availability.get(frame.reg).recorded === "Retired" || types[frame.type]?.retired;
  const commitments = frame => busy(frame) || availability.get(frame.reg).commercial || frame.aog?.mission_id || frame.maintenance_hold;
  const columns = [
    ["reg", "Registration"], ["type", "Type"], ["location", "Location"], ["status", "Availability"],
    ["hours", "Hours", true], ["cycles", "Cycles", true], ["check_due_in", "A-check", true],
    ["heavy_due_in", "C-check", true], ["last_flight", "Last flight"], ["fuel_onboard_lbs", "Fuel onboard", true]
  ];
  const typeLabel = frame => types[frame.type]?.icao || frame.type;
  const interval = value => value == null ? "—" : value <= 0 ? fleetTag("Due", "amber") : `${mxNumber(value)} h`;
  const toolbarSelect = (name, label, options, help) => {
    const select = mxSelect(name, options, S.afFilters?.[name], label);
    return help ? staffHelpField(label, select, help) : `<label><span>${label}</span>${select}</label>`;
  };
  const locations = [...new Set(frames.map(frame => frame.location).filter(Boolean))].sort();
  const states = [...new Set([...availability.values()].flatMap(item => item.states.map(([state]) => state)))].sort();
  const rosterTypes = [...new Set(frames.map(frame => frame.type).filter(Boolean))].sort();
  S.afSort ??= {key: "reg", dir: "asc"};
  host.innerHTML = `<h2 class="sr-only">Airframes</h2><div class="fleet-toolbar airframe-filters">
      <label class="fleet-search"><span>Search</span>
        <input type="search" aria-label="Search aircraft" placeholder="Registration, type or airport" value="${esc(S.afSearch)}"></label>
      ${toolbarSelect("type", "Aircraft type", [["", "All types"], ...rosterTypes.map(code => [code, code])])}
      ${toolbarSelect("location", "Location", [["", "All locations"], ...locations.map(location => [location, location])])}
      ${toolbarSelect("status", "Operational status", [["", "All statuses"], ...states.map(state => [state, state])])}
      ${toolbarSelect("ownership", "Ownership", [["", "All ownership"], ...Object.entries(FLEET_OWNERSHIP)],
        "Owned aircraft belong to PAC. A dry lease provides the aircraft only. A wet lease provides an aircraft and crew under a commercial arrangement.")}
      <label class="fleet-toggle"><input type="checkbox" ${S.afShowRetired ? "checked" : ""}> Show retired aircraft</label>
      <div class="staff-actions fleet-roster-result">
        <p class="muted airframe-count" role="status"></p>
        ${frames.some(selectable) ? `<button class="btn small" type="button" data-af-select-mode aria-pressed="false">Select aircraft</button>
          <button class="btn small" type="button" data-af-classify hidden disabled>Classify selected</button>` : ""}
        ${canEdit ? `<button class="btn small" type="button" data-af-add ${activeTypes.length ? "" : "disabled"}>Add airframe</button>` : ""}
      </div>
    </div>
    <div data-airframe-economics></div>
    <div class="table-wrap fleet-table-wrap airframe-table-wrap" role="region" aria-label="Airframes" tabindex="0">
    <table class="staff-table fleet-table"><thead><tr>${columns.map(([key, label, numeric]) =>
      `<th scope="col" class="${numeric ? "fleet-number" : ""}"><button type="button" data-afsort="${key}">${label}<span aria-hidden="true"></span></button></th>`).join("")}
      <th scope="col" class="fleet-action-cell">Actions</th></tr></thead><tbody>
    ${frames.map(frame => {
      const {recorded, commercial, grounded, states} = availability.get(frame.reg);
      const reg = esc(frame.reg);
      const mutable = canEdit && !busy(frame) && !commercial && !frame.maintenance_hold;
      const commands = fleetCommand("record", "View airframe record") + fleetCommand("fuel", "View fuel inventory") +
        fleetCommand("details", "View availability and intervals") +
        (canEdit && !frame.economics?.active && FLEET_RATE_LABELS[frame.ownership] ? fleetCommand("economics", "Costs") : "") +
        (frame.asset_id && canMaintain("view") ? fleetCommand("maintenance", "Open maintenance record") : "") +
        (mutable ? fleetCommand("edit", "Edit airframe") : "") +
        (canEdit && !busy(frame) ? fleetCommand("rename", "Rename registration") : "") +
        (mutable && canSignOff && !frame.physical_status && !frame.aog && recorded !== "Retired" && !["Stored", "On order", "Delivery", "Heavy check due", "Heavy check"].includes(recorded)
          ? fleetCommand("check", "Sign off A-check") : "") +
        (mutable && !grounded && recorded === "Available" ? fleetCommand("retire", "Retire airframe") : "") +
        (mutable && !grounded && recorded === "Retired" ? fleetCommand("restore", "Restore airframe") : "") +
        (S.me?.staff && frame.name ? fleetCommand("unname", "Remove aircraft name") : "") +
        (mutable && !frame.aog ? fleetCommand("delete", "Delete airframe") : "");
      return `<tr data-reg="${reg}">
        <th scope="row"><a href="#" data-af-open="${reg}">${reg}</a>${frame.name ? `<small class="fleet-meta">${esc(frame.name)}</small>` : ""}</th>
        <td title="${esc(types[frame.type]?.name || "")}">${esc(frame.type || "Unknown")}<small class="fleet-meta">${esc(ownershipLabel(frame))}${types[frame.type]?.retired ? " · Type retired" : ""}${costSummary(frame)}</small></td>
        <td>${esc(frame.location || "—")}</td>
        <td><div class="fleet-status">${states.map(([label, tone, detail]) => fleetTag(label, tone, detail)).join("")}</div>
          ${recorded !== states[0][0] ? `<small class="fleet-meta">Recorded: ${esc(recorded)}</small>` : ""}</td>
        <td class="fleet-number">${esch(frame.hours || 0)}</td><td class="fleet-number">${fmt(frame.cycles || 0)}</td>
        <td class="fleet-number">${interval(frame.check_due_in)}</td><td class="fleet-number">${interval(frame.heavy_due_in)}</td>
        <td>${esc(frame.last_flight || "—")}</td>
        <td class="fleet-number">${frame.fuel_onboard_lbs == null ? '<span class="muted">Unknown</span>' :
          `${fmt(frame.fuel_onboard_lbs)} lb<small class="fleet-meta" title="${frame.fuel_continuity ? "Observed" : "Prior observation"}">${frame.fuel_continuity ? "Observed" : "Prior obs."}</small>`}</td>
        <td class="fleet-action-cell">${frame.economics?.active && canEdit && FLEET_RATE_LABELS[frame.ownership] ?
          '<button type="button" class="btn ghost small fleet-action" data-af-econ>Costs</button> ' : ""}${fleetActions(frame.reg, commands)}</td></tr>`;
    }).join("")}
    <tr class="airframe-empty"><td colspan="${columns.length + 1}" class="muted"></td></tr></tbody></table></div>
    <div class="fleet-actions-menu" popover></div>`;

  const tbody = host.querySelector("tbody");
  const rows = new Map([...tbody.querySelectorAll("[data-reg]")].map(row => [row.dataset.reg, row]));
  const empty = tbody.querySelector(".airframe-empty");
  empty.firstElementChild.textContent = frames.length ? "No aircraft match the current filters." : "No airframes in the fleet.";
  const count = host.querySelector(".airframe-count");
  const search = host.querySelector("input[type=search]");
  const classify = host.querySelector("[data-af-classify]");
  const selectMode = host.querySelector("[data-af-select-mode]");
  const selectedFrames = () => frames.filter(frame =>
    rows.get(frame.reg).querySelector("[data-af-select]")?.checked && rows.get(frame.reg).isConnected);
  const updateSelection = () => {
    if (classify) classify.disabled = classify.hidden || !selectedFrames().length;
  };
  tbody.addEventListener("change", updateSelection);
  if (selectMode) selectMode.onclick = () => {
    const selecting = selectMode.getAttribute("aria-pressed") !== "true";
    selectMode.setAttribute("aria-pressed", String(selecting));
    classify.hidden = !selecting;
    for (const frame of frames.filter(selectable)) {
      const cell = rows.get(frame.reg).firstElementChild;
      if (selecting) {
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.setAttribute("data-af-select", "");
        checkbox.setAttribute("aria-label", `Select ${frame.reg}`);
        cell.prepend(checkbox);
      } else {
        cell.querySelector("[data-af-select]")?.remove();
      }
    }
    if (!selecting) host.querySelector("[data-airframe-economics]").replaceChildren();
    updateSelection();
  };
  const showRetired = host.querySelector(".fleet-toggle input");
  const filters = Object.fromEntries([...host.querySelectorAll(".airframe-filters select")].map(select => [select.name, select]));
  const headers = host.querySelectorAll("[data-afsort]");
  const registrations = new Intl.Collator("en", {numeric: true});
  const alphabetical = new Intl.Collator("en", {sensitivity: "base"});
  const updateTable = () => {
    const query = search.value.trim().toLowerCase();
    const {key, dir} = S.afSort;
    const numeric = columns.find(([column]) => column === key)[2];
    const sortValue = frame => {
      if (key === "status") return availability.get(frame.reg).states[0][0];
      return frame[key] ?? null;
    };
    const visible = frames.filter(frame => {
      const states = availability.get(frame.reg).states.map(([state]) => state);
      return (showRetired.checked || !retired(frame) || commitments(frame)) &&
        (!filters.type.value || frame.type === filters.type.value) &&
        (!filters.location.value || frame.location === filters.location.value) &&
        (!filters.status.value || states.includes(filters.status.value)) &&
        (!filters.ownership.value || ownershipKey(frame) === filters.ownership.value) &&
        (!query || [frame.reg, frame.name, frame.type, typeLabel(frame), types[frame.type]?.name, frame.location,
          frame.last_flight, frame.commercial_assignment?.name, ...states].some(value => String(value ?? "").toLowerCase().includes(query)));
    }).sort((a, b) => {
      const left = sortValue(a), right = sortValue(b);
      if ((left === null) !== (right === null)) return left === null ? 1 : -1;
      const order = left === null ? 0 : numeric ? left - right : (key === "reg" ? registrations : alphabetical).compare(left, right);
      return order * (dir === "asc" ? 1 : -1) || registrations.compare(a.reg, b.reg) || a.reg.localeCompare(b.reg);
    });
    tbody.replaceChildren(...(visible.length ? visible.map(frame => rows.get(frame.reg)) : [empty]));
    count.textContent = `Showing ${visible.length} of ${frames.length} airframes`;
    updateSelection();
    headers.forEach(button => {
      const active = button.dataset.afsort === key;
      if (active) button.parentElement.setAttribute("aria-sort", dir === "asc" ? "ascending" : "descending");
      else button.parentElement.removeAttribute("aria-sort");
      button.firstElementChild.textContent = active ? (dir === "asc" ? "▲" : "▼") : "";
    });
  };
  search.oninput = () => { S.afSearch = search.value; updateTable(); };
  showRetired.onchange = () => { S.afShowRetired = showRetired.checked; updateTable(); };
  for (const select of Object.values(filters)) select.onchange = () => {
    (S.afFilters ||= {})[select.name] = select.value;
    updateTable();
  };
  headers.forEach(button => button.onclick = () => {
    const key = button.dataset.afsort;
    S.afSort = {key, dir: S.afSort.key === key && S.afSort.dir === "asc" ? "desc" : "asc"};
    updateTable();
  });

  const reload = (reg, refresh = true) => {
    if (refresh) refreshCore();
    return staffAirframes(host, reg);
  };
  const save = body => api("/api/staff/airframes", {method: "POST", body});
  const economicsEditor = host.querySelector("[data-airframe-economics]");
  if (classify) classify.onclick = () => staffOwnershipEditor(
    economicsEditor, selectedFrames(), data.ownership_contracts, () => reload());
  const editEconomics = frame => {
    const current = frame.economics;
    fleetEconomicsPreview(economicsEditor, "/api/staff/airframes/economics", current.revision,
      `<h3 class="full">${esc(frame.reg)} economics</h3><p class="full muted">${FLEET_RATE_LABELS[current.ownership]} ·
        Maintenance ${fleetRate(current.maintenance)}/h · Crew ${fleetRate(current.crew)}/h</p>
        <label class="field full">Aircraft allocation override ($/h)
          <input type="number" name="rate" min="0" step=".01" value="${current.override ?? ""}" placeholder="Inherit type rate"></label>`,
      values => ({action:"tail", reg:frame.reg, asset_id:frame.asset_id, rate:values.rate === "" ? null : Number(values.rate)}),
      () => reload(frame.reg), true);
    economicsEditor.scrollIntoView({block:"nearest"});
  };
  tbody.addEventListener("click", event => {
    const button = event.target.closest("[data-af-econ]");
    if (button) editEconomics(frames.find(item => item.reg === button.closest("tr").dataset.reg));
  });
  const edit = frame => {
    const adding = !frame;
    const currentStatus = frame && availability.get(frame.reg).recorded;
    const allowedTypes = (adding ? activeTypes : typeCodes).map(code => [code, `${code} · ${types[code].name}${types[code].retired ? " (retired)" : ""}`]);
    const statuses = currentStatus === "Retired" ? [currentStatus] :
      AF_STATUS.includes(currentStatus) ? AF_STATUS : [currentStatus, ...AF_STATUS];
    const dlg = fleetDialog(host, adding ? "Add airframe" : `Edit airframe · ${frame.reg}`, `<form class="fleet-form">
      <label class="field"><span>Registration</span><input name="reg" required maxlength="10" value="${esc(frame?.reg)}"
        ${adding ? 'placeholder="N805PC"' : "readonly"}></label>
      <label class="field"><span>Aircraft type</span>${mxSelect("type", [...(frame && !types[frame.type] ? [["", "Choose type"]] : []), ...allowedTypes], frame?.type, "Aircraft type")}</label>
      <label class="field"><span>Location (ICAO)</span><input name="location" required maxlength="4" value="${esc(frame?.location ?? "KCVG")}"></label>
      ${adding ? "" : `<label class="field"><span>Recorded status</span>${mxSelect("status", statuses.map(status => [status, status]), currentStatus, "Recorded status")}</label>`}
      ${adding ? `<label class="field"><span>Ownership</span><select name="ownership" aria-label="Ownership" required>
        <option value="">Choose ownership</option><option value="owned">Owned</option>
        ${data.ownership_contracts ? '<option value="leased">Dry lease</option>' : ""}</select></label>
        <fieldset data-new-lease hidden><legend>Existing dry lease</legend><div></div></fieldset>` : ""}
      ${fleetSubmit(adding ? "Add airframe" : "Save airframe")}</form>`);
    const form = dlg.querySelector("form");
    const lease = form.querySelector("[data-new-lease]");
    if (adding) form.elements.ownership.onchange = () => {
      lease.hidden = form.elements.ownership.value !== "leased";
      lease.querySelector("div").innerHTML = lease.hidden ? "" : fleetLeaseFields();
    };
    mxForm(form, async fields => {
      const body = Object.fromEntries(fields);
      body.reg = body.reg.trim().toUpperCase();
      body.location = body.location.trim().toUpperCase();
      if (adding) {
        body.create_only = true;
        if (body.ownership === "leased") {
          body.agreement = fleetLeaseValues(lease);
          lease.querySelectorAll("[name]").forEach(input => delete body[input.name]);
        }
      }
      const updated = await save(body);
      if (S.staff) S.staff.airframes = updated;
      dlg.close();
      toast(`${body.reg} ${adding ? "added" : "saved"}.`);
      await reload(body.reg);
    });
  };
  host.querySelector("[data-af-add]")?.addEventListener("click", () => edit(null));
  host.querySelectorAll("[data-af-open]").forEach(link => link.onclick = event => {
    event.preventDefault();
    openAirframe(link.dataset.afOpen);
  });
  bindFleetActions(host, async (action, row) => {
    const reg = row.dataset.reg;
    const frame = frames.find(entry => entry.reg === reg);
    const endpoint = `/api/staff/airframes/${encodeURIComponent(reg)}`;
    if (action === "record") { openAirframe(reg); return; }
    if (action === "edit") { edit(frame); return; }
    if (action === "economics") { editEconomics(frame); return; }
    if (action === "fuel") { fleetDialog(host, `Fuel inventory · ${reg}`, fleetFuelDetails(frame)); return; }
    if (action === "details") {
      const info = availability.get(reg);
      const intervals = frame.maintenance_intervals || [
        {code: "A", hours_left: frame.check_due_in}, {code: "C", hours_left: frame.heavy_due_in}
      ];
      fleetDialog(host, `Availability and intervals · ${reg}`, `<dl class="fleet-facts">
        <dt>Recorded status</dt><dd>${esc(info.recorded)}</dd>
        <dt>Ownership</dt><dd>${esc(ownershipLabel(frame))}</dd>
        ${frame.owner_company ? `<dt>Owner or lessor</dt><dd>${esc(frame.owner_company)}</dd>` : ""}
        ${frame.lease_until ? `<dt>Lease ends</dt><dd>${esc(aviation.stamp(frame.lease_until))}</dd>` : ""}
        <dt>Availability</dt><dd>${info.states.map(([label, , detail]) => esc(label + (detail ? " · " + detail : ""))).join("<br>")}</dd>
        ${frame.commercial_assignment ? `<dt>ACMI base</dt><dd>${esc(frame.commercial_assignment.base)}</dd>` : ""}
        ${frame.named_by ? `<dt>Named by</dt><dd>${esc(frame.named_by_name || frame.named_by)}</dd>` : ""}
        ${frame.note ? `<dt>Airframe note</dt><dd>${esc(frame.note)}</dd>` : ""}</dl>
        <h4>Maintenance intervals</h4><dl class="fleet-facts">${intervals.map(check =>
          `<dt>${esc(check.code)}</dt><dd>${[
            check.status, check.hours_left == null ? "" : fmt(check.hours_left) + " h left",
            check.cycles_left == null ? "" : fmt(check.cycles_left) + " cycles left",
            check.calendar_due == null ? "" : "Due " + aviation.stamp(check.calendar_due)
          ].filter(Boolean).map(esc).join(" · ") || "—"}</dd>`).join("") || '<dd>No scheduled intervals.</dd>'}</dl>${fleetClose("Close")}`);
      return;
    }
    try {
      if (action === "maintenance") {
        const control = await api(maintenanceApi);
        if (host.isConnected) { maintenanceConfirmation = control.confirmation; mxAirframe(frame.asset_id, reg); }
      } else if (action === "rename") {
        const to = (prompt(`New registration for ${reg}?\nIts hours, cycles, flight history and write-ups move with it.`) || "").trim().toUpperCase();
        if (!to || to === reg) return;
        const {renamed, airframes} = await api(endpoint + "/rename", {method: "POST", body: {to}});
        if (S.staff) S.staff.airframes = airframes;
        toast(`${renamed.from} is now ${renamed.to}${renamed.flights ? ` · ${renamed.flights} flight${renamed.flights === 1 ? "" : "s"} moved` : ""}${renamed.write_ups ? ` · ${renamed.write_ups} write-up${renamed.write_ups === 1 ? "" : "s"} moved` : ""}.`);
        await reload(renamed.to);
      } else if (action === "unname") {
        if (!confirm(`Remove the name from ${reg}? The pilot isn't refunded.`)) return;
        await api("/api/staff/shop/name", {method: "POST", body: {reg}});
        toast("Name removed.");
        await reload(reg, false);
      } else {
        const messages = {
          check: [`Sign off an A-check and return ${reg} to service?`, `${reg} A-check signed off.`],
          retire: [`Retire ${reg} from the fleet?`, `${reg} retired.`],
          restore: [`Restore ${reg} to the fleet?`, `${reg} restored.`],
          delete: [`Remove ${reg} from the fleet?`, `${reg} removed.`]
        };
        const [question, message] = messages[action];
        if (!confirm(question)) return;
        const result = action === "delete" ? await api(endpoint, {method: "DELETE"}) :
          await save(action === "check" ? {reg, type: frame.type, location: frame.location, status: "Available", reset_check: true} :
            {reg, lifecycle: action});
        if (S.staff) S.staff.airframes = result;
        toast(message);
        await reload(reg);
      }
    } catch (error) { toast(error.message); }
  });
  updateTable();
  if (focusReg) {
    const row = rows.get(focusReg);
    const focus = row?.isConnected ? row.querySelector("[data-fleet-actions]") : host.querySelector("[data-af-add]");
    focus?.focus({preventScroll: true});
  }
}
