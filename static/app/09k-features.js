/* Feature Management controls only the settings returned by the Staff endpoint. */
async function staffFeatureManagement() {
  const root = $("#staffBody");
  const endpoint = "/api/staff/features";
  root.innerHTML = '<p class="muted" role="status">Loading Feature Management…</p>';
  const active = () => root.isConnected && !$("#view-staff").hidden && S.staffTab === "features";
  const ottoWorkflow = `<details class="staff-otto-feature"><summary>Otto cargo flights</summary>
    <div id="staffFeatureOtto"></div></details>`;
  const wireOttoWorkflow = () => {
    const otto = root.querySelector("#staffFeatureOtto");
    otto.parentElement.addEventListener("toggle", () => {
      if (otto.parentElement.open && !otto.dataset.loaded) {
        otto.dataset.loaded = "true";
        renderOttoPolicy(otto);
      }
    });
  };
  const maintenanceWorkflow = `<details class="staff-maintenance-feature" data-maintenance-workflow>
    <summary>Expanded aircraft maintenance</summary><div data-maintenance-activation></div></details>`;
  const wireMaintenanceWorkflow = () => {
    root.querySelector("#staffFeatureSchedule").parentElement.insertAdjacentHTML("afterend", maintenanceWorkflow);
    const section = root.querySelector("[data-maintenance-workflow]");
    section.addEventListener("toggle", () => {
      if (section.open) renderMaintenanceActivation(section.querySelector("[data-maintenance-activation]"));
    });
  };
  const scheduleWorkflow = `<details class="staff-feature-workflow"><summary>Scheduled flight booking and policy</summary>
    <div id="staffFeatureSchedule"></div></details>`;
  const wireScheduleWorkflow = () => {
    const workflow = root.querySelector("#staffFeatureSchedule").parentElement;
    workflow.addEventListener("toggle", () => {
      if (workflow.open && !workflow.dataset.loaded) {
        workflow.dataset.loaded = "true";
        renderScheduledMode(workflow.querySelector("#staffFeatureSchedule"));
      }
    });
  };
  let data;
  try { data = await api(endpoint); }
  catch (error) {
    if (active() && !S.me?.staff && S.me?.staff_ceo) {
      root.innerHTML = `<div class="staff-page-bar"><h2>Feature Management</h2></div>${scheduleWorkflow}${ottoWorkflow}`;
      wireOttoWorkflow();
      wireScheduleWorkflow();
      wireMaintenanceWorkflow();
      return;
    }
    if (active()) {
      root.innerHTML = '<p class="notice err" role="alert"></p>';
      root.firstElementChild.textContent = error.message;
    }
    return;
  }
  if (!active()) return;

  const labels = Object.fromEntries(data.features.map(feature => [feature.id, feature.label]));
  const state = value => value === true ? "Enabled" : value === false ? "Disabled" : "Unknown";
  const configured = feature => feature.configured ?? feature.effective;
  const sections = S.me?.staff ? ["Flight Operations", "Cargo & Commercial", "Finance"] : ["Flight Operations", "Cargo & Commercial"];
  function render(message = "") {
    root.innerHTML = `<div class="staff-features">
      <div class="staff-page-bar"><h2>Feature Management</h2></div>
      <p class="staff-feature-feedback" role="status">${esc(message)}</p>
      ${sections.map(group => `<section class="panel staff-feature-group">
        <h3>${esc(group)}</h3>
        ${data.features.filter(f => f.group === group).map(f => `<article class="staff-feature">
          <div><h4>${esc(f.label)}</h4><p>${esc(f.impact)}</p>
            <p class="muted">Default ${state(f.default).toLowerCase()} · ${f.restart ? "Restart required" : "Applies without restart"}
            ${f.configured !== f.effective ? " · Configured " + state(f.configured).toLowerCase() : ""}</p>
            ${f.requires.length ? `<p>Requires ${esc(f.requires.map(id => labels[id]).join(", "))}</p>` : ""}
            ${f.activates_with?.length ? `<p>Applies with ${esc(f.activates_with.map(id => labels[id]).join(", "))}.</p>` : ""}
          </div>
          <div class="staff-actions">
            ${f.id === "acmi_enabled" ? '<div class="staff-actions" data-feature-acmi></div>'
              : `<span class="tag ${f.effective === true ? "green" : "grey"}">${state(f.effective)}</span>
                ${f.mode === "direct" ? `<button type="button" class="btn ghost small" data-feature-change="${esc(f.id)}"
                  aria-label="${configured(f) === true ? "Disable" : "Enable"} ${esc(f.label)}">${configured(f) === true ? "Disable" : "Enable"}</button>` : ""}`}
            ${f.page && (f.mode === "direct" || f.effective === true) ? `<a href="${staffLocation(f.page)}">Open workspace</a>` : ""}
          </div></article>`).join("")}
        ${group === "Flight Operations" ? scheduleWorkflow + ottoWorkflow : ""}
        ${S.me?.staff && group === "Cargo & Commercial" ? `<p><a href="#staff/site?section=interline">Interline Bridge settings</a></p>` : ""}
        ${group === "Finance" ? `<p><a href="#staff/fuel">Fuel pricing and inventory settlement</a></p>` : ""}
      </section>`).join("")}
      ${S.me?.staff ? `<section class="panel staff-feature-group"><h3>Site & Integrations</h3>
        <p><a href="#staff/site">Site settings, integrations and backups</a></p>
        <p class="muted">Deployment and service startup settings are managed on the server.</p>
      </section>` : ""}
      <details class="panel staff-feature-group"><summary>Recent feature changes</summary>
        ${data.history.length ? `<ol class="staff-feature-history">${data.history.map(item => `<li>
          <b>${esc(labels[item.id] || item.id)}</b> · ${state(item.before.effective)} → ${state(item.after.effective)}
          <span class="muted"> · ${esc(aviation.stamp(item.timestamp))} UTC · ${staffPilotLink(item.actor, {at:item.timestamp})}</span>
          ${item.after.reason ? `<div>${esc(item.after.reason)}</div>` : ""}</li>`).join("")}</ol>` : '<p class="muted">No changes recorded yet.</p>'}
      </details>
      <dialog class="staff-feature-dialog" aria-labelledby="staffFeatureDialogTitle"></dialog>
    </div>`;
    wireScheduleWorkflow();
    wireMaintenanceWorkflow();
    wireOttoWorkflow();
    root.querySelectorAll("[data-feature-change]").forEach(button => {
      button.onclick = () => confirmChange(data.features.find(f => f.id === button.dataset.featureChange));
    });
    const acmi = data.features.find(f => f.id === "acmi_enabled");
    if (acmi) staffAcmiSettings(root.querySelector("[data-feature-acmi]"), {
      enabled: acmi.effective,
      onChange: async () => {
        await loadStaff("features", false);
        $("#acmiSettingsReview")?.focus({preventScroll: true});
      }
    }).then(() => {
      if (active() && new URLSearchParams(location.hash.split("?")[1]).get("section") === "acmi") {
        const control = $("#acmiSettingsReview");
        control?.closest(".staff-feature")?.scrollIntoView({block:"nearest"});
        control?.focus({preventScroll:true});
      }
    });
  }

  function confirmChange(feature) {
    const dialog = root.querySelector(".staff-feature-dialog");
    const enabled = configured(feature) !== true;
    dialog.innerHTML = `<form><h3 id="staffFeatureDialogTitle">${enabled ? "Enable" : "Disable"} ${esc(feature.label)}?</h3>
      <p>${esc(feature.impact)}</p>
      <label class="field">Reason <textarea name="reason" required maxlength="240" rows="3"></textarea></label>
      <p data-feature-error role="status"></p>
      <div class="row"><button class="btn" type="submit">Confirm change</button>
        <button class="btn ghost" type="button" data-feature-cancel>Cancel</button></div></form>`;
    const form = dialog.querySelector("form");
    dialog.querySelector("[data-feature-cancel]").onclick = () => dialog.close();
    form.onsubmit = async event => {
      event.preventDefault();
      const submit = event.submitter;
      submit.disabled = true;
      try {
        await api(endpoint, {method: "POST", headers: {"Content-Type": "application/json",
          "X-Staff-Feature-Confirmation": data.confirmation},
          body: {id: feature.id, enabled, confirmed: true, reason: form.elements.reason.value, revision: feature.revision}});
        data = await api(endpoint);
        if (!active()) return;
        if (Object.hasOwn(S.settings, feature.id)) S.settings[feature.id] = enabled;
        dialog.close();
        render(feature.label + (enabled ? " enabled." : " disabled."));
        root.querySelector(`[data-feature-change="${CSS.escape(feature.id)}"]`)?.focus({preventScroll: true});
      } catch (error) {
        if (active()) form.querySelector("[data-feature-error]").textContent = error.message;
      } finally { submit.disabled = false; }
    };
    dialog.showModal();
  }

  render();
}
