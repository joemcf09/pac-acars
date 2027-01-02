/* Staff Cargo Stock and DC-02 Demand Explorer share one editable demand draft. */
const CARGO_STAFF = "/api/staff/cargo-demand";
const cargoClock = value => value ? new Date(value * 1000).toLocaleString() : "—";
const cargoPct = value => value == null ? "—" : fmt(value) + "%";
const cargoMoney = value => value == null ? "—" : "$" + fmt(value);
const cargoLb = value => value == null ? "—" : fmt(value) + " lb";
const cargoNumber = (value, digits = 2) => value == null ? "—" :
  new Intl.NumberFormat(undefined, {maximumFractionDigits: digits}).format(value);
const pressurePct = value => value == null ? "—" : cargoNumber(value) + "%";
const pressureSource = source => ({airport:"Airport override", hub:"PAC hubs", outstation:"Other stations",
  default:"Network default", fallback:"Legacy fallback", experiment:"Staging experiment"}[source] || "");
const pressureLabel = profile => profile ? `${profile.name} · ${pressureSource(profile.source)}` : "Hard admission";
const cargoTable = (labels, rows) => `<div class="aar-wrap"><table class="aar-table"><thead><tr>
  ${labels.map(label => `<th scope="col">${esc(label)}</th>`).join("")}</tr></thead><tbody>
  ${rows.map(row => `<tr>${row.map(cell => `<td>${cell}</td>`).join("")}</tr>`).join("")}
  ${rows.length ? "" : `<tr><td colspan="${labels.length}">No records in this view.</td></tr>`}</tbody></table></div>`;

async function staffCargoStock() {
  const host = $("#staffBody");
  const visit = staffNavigationVisit;
  const current = () => host.isConnected && visit === staffNavigationVisit;
  host.innerHTML = '<p class="muted">Loading cargo management…</p>';
  let snapshot;
  try { snapshot = await api(CARGO_STAFF + "/management"); }
  catch (error) { if (current()) host.innerHTML = `<p class="notice err">${esc(error.message)}</p>`; return; }
  if (!current()) return;
  const root = document.createElement("div");
  root.className = "cargo-management";
  host.replaceChildren(root);
  let saved = snapshot.configuration;
  let draft = structuredClone(saved);
  let section = "overview", proposal = null, explorerMarket = ["VHHH","KCVG"];
  let airports = {...snapshot.airports};
  let busy = false;
  const navigation = {overview:"Overview", general:"General demand", airports:"Airport overrides", pressure:"Warehouse Pressure",
    advanced:"Advanced", advice:"Recommended adjustments", preview:"Demand Explorer", finance:"Financial performance", integrity:"Cargo Integrity"};
  root.innerHTML = `<div class="cargo-heading"><div><h2>Cargo Demand Management</h2><p class="muted" data-mode></p></div>
    ${snapshot.can_manage_features ? '<a href="#staff/features" class="btn ghost small">Cargo feature controls</a>' : ""}
    </div><nav class="row cargo-navigation" aria-label="Cargo management sections">
    ${Object.entries(navigation).map(([id, label]) => `<button type="button" class="btn ghost small" data-cargo-section="${id}">${label}</button>`).join("")}</nav>
    <section data-stock-health aria-label="Cargo stocking status"><p role="status">Loading cargo worker status…</p></section>
    <div class="cargo-panel"></div>
    <div class="cargo-actions row">
    ${snapshot.can_edit ? '<button type="button" class="btn small" data-cargo-save>Save changes</button><button type="button" class="btn ghost small" data-cargo-discard>Discard draft</button>' : ""}
    <span role="status" aria-live="polite" data-cargo-status></span></div>`;

  const stockHealth = root.querySelector("[data-stock-health]");
  let stockHealthPending = false;
  const refreshStockHealth = async () => {
    if (!current() || !root.isConnected || document.hidden || stockHealthPending) return;
    stockHealthPending = true;
    try {
      const data = await api(CARGO_STAFF + "/status");
      if (!current() || !root.isConnected) return;
      const states = {legacy:"Legacy · On demand", disabled:"Stocking disabled", error:"Last attempt failed",
        paused:"New freight paused", overdue:"Background stock overdue", running:"Stocking", ready:"Waiting for worker pass",
        waiting:"Waiting for next eligibility window"};
      const worker = workerActivityLabel(data.worker.activity || data.worker.state);
      const attempt = data.last_attempt;
      const cycle = data.last_cycle;
      const failure = attempt?.result === "error" ? attempt.failure : null;
      const strategicRows = Object.entries(cycle?.strategic_allowances || {}).flatMap(([origin, source]) =>
        Object.entries(source.distribution).filter(([, region]) => region.configured_pct > 0).map(([code, region]) => [
          esc(origin), esc(snapshot.regions?.[code] || code), cargoLb(Math.round(region.allocated_lbs_day)),
          cargoLb(Math.round(region.eligible_existing_lbs_day)),
          cargoLb(Math.round(Math.max(0, region.supplemental_lbs_day - (source.remaining_lbs[code] || 0)))),
          cargoLb(Math.round(Math.max(0, source.remaining_lbs[code] || 0))),
          cargoLb(Math.round(region.origin_pressure_lbs_day || 0)), cargoLb(Math.round(region.transfer_pressure_lbs_day || 0)),
          cargoLb(Math.round(region.queue_pressure_lbs_day || 0)), cargoLb(source.origin_headroom_lbs)]));
      const stamp = value => esc(cargoClock(value));
      const heartbeatAge = data.worker.heartbeat_age_seconds;
      const stockCheck = data.worker.stocking || {};
      const checkAt = stockCheck.next_at;
      const needsAttention = value => ["stopped","delayed","failed","retry"].includes(value);
      const check = [attempt?.at ? `Last attempt ${stamp(attempt.at)} · ${esc({running:"Running",success:"Completed",error:"Failed"}[attempt.result] || "")}` : "",
        needsAttention(data.worker.otto_activity) ? `Otto · ${esc(workerActivityLabel(data.worker.otto_activity))}`
          : data.worker.otto_checked_at ? `Otto ${data.worker.otto_error ? "reported an error" : "checked"} ${stamp(data.worker.otto_checked_at)}` : "",
        needsAttention(data.interline.activity) ? `Interline · ${esc(workerActivityLabel(data.interline.activity))}`
          : data.interline.error ? `Interline reported an error · attempted ${stamp(data.interline.last_attempt)}`
            : data.interline.last_sync ? `Interline synchronized ${stamp(data.interline.last_sync)}` : ""
      ].filter(Boolean);
      const stage = {eligibility:"Eligibility", market_discovery:"Published markets", market_calculation:"Daily targets",
        ordinary_planning:"Ordinary planning", strategic_planning:"Strategic planning", revalidation:"Admission revalidation",
        admission:"Admission", checkpoint:"Final checkpoint"};
      const categories = {database_busy:"SQLite contention", database_schema:"Database schema", database_storage:"Database storage",
        database_error:"Database error", writer_budget:"Writer time limit", inputs_changed:"Stocking inputs changed",
        invalid_input:"Invalid input", missing_dependency:"Missing dependency", system_error:"System error", unexpected:"Unexpected error"};
      const failureDetails = failure ? [
        categories[failure.category] || "Stocking error", stage[failure.stage] || "Stocking",
        failure.mode === "dedicated" ? "Dedicated worker" : "Integrated worker",
        failure.origin, failure.failed_at && `Failed ${cargoClock(failure.failed_at)}`,
        failure.cycle != null && `Cycle ${new Date(failure.cycle * 1000).toISOString()}`,
        failure.completed_batches != null && `${fmt(failure.completed_batches)} batches and ${fmt(failure.committed_awbs)} AWBs committed`,
        failure.remaining_batches != null && `${fmt(failure.remaining_batches)} planned batches remaining`
      ].filter(Boolean).map(esc).join(" · ") : "";
      stockHealth.innerHTML = `<div class="cargo-summary">
        <div><span>Cargo stocking</span><strong class="${["error","overdue"].includes(data.state) ? "cgo-late" : ""}">${esc(states[data.state] || "Unavailable")}</strong></div>
        <div><span>Maintenance worker</span><strong>${esc(worker)}</strong>
          <small>${data.worker.current_task ? esc(data.worker.current_task) + " · " : ""}Last heartbeat ${stamp(data.worker.heartbeat_at)}
            ${heartbeatAge == null ? "" : " · " + fmt(Math.floor(heartbeatAge)) + " s ago"}</small></div>
        <div><span>Last successful stock</span><strong>${stamp(data.last_stocked)}</strong>
          ${cycle ? `<small>${cycle.created ? fmt(cycle.created) + " admitted" : "Completed with zero admissions"} · ${fmt(cycle.withdrawn)} withdrawn · ${fmt(cycle.stations_visited)} stations visited</small>` : ''}
          ${cycle?.daily_markets_budget_deferred ? `<small>${fmt(cycle.daily_markets_budget_deferred)} markets deferred</small>` : ''}</div>
        <div><span>Next eligible stock</span><strong>${data.state === "disabled" ? "Disabled" : data.state === "legacy" ? "On demand" : data.next_eligible ? stamp(data.next_eligible) : "First worker pass"}</strong>
          ${checkAt && !["disabled","legacy"].includes(data.state) ? `<small>Next worker check ${stamp(checkAt)}</small>` : ""}
          ${stockCheck.state === "retry" && stockCheck.last_error ? `<small>${esc(stockCheck.last_error)}</small>` : ""}</div>
        </div>${failureDetails ? `<p class="notice warn">
          <strong>${failure.completed_batches ? "Partial stocking saved · awaiting retry" : "Stocking failed · retry pending"}</strong>
          <small>${failureDetails}</small></p>` : ""}
        ${check.length ? `<p class="muted">${check.join(" · ")}</p>` : ""}
        ${strategicRows.length ? `<details><summary>Strategic allowances at last stock</summary>${cargoTable([
          "Source", "Final region", "Allocated per day", "Credited stock", "Admitted today", "Supplement remaining",
          "Origin pressure", "Transfer pressure", "Queue pressure", "Origin headroom"], strategicRows)}</details>` : ""}`;
    } catch (error) {
      if (current() && root.isConnected) stockHealth.innerHTML = `<p class="notice warn">Cargo worker status is temporarily unavailable.</p>`;
    } finally { stockHealthPending = false; }
  };
  const healthTimer = setInterval(() => {
    if (!current() || !root.isConnected) clearInterval(healthTimer);
    else refreshStockHealth();
  }, 60_000);
  refreshStockHealth();

  const panel = root.querySelector(".cargo-panel");
  const status = message => { root.querySelector("[data-cargo-status]").textContent = message; };
  let airportError = null;
  const clearAirportError = () => {
    if (airportError === root.querySelector("[data-cargo-status]").textContent) status("");
    airportError = null;
  };
  const dirty = () => JSON.stringify(draft) !== JSON.stringify(saved);
  const dirtyFields = () => Object.keys(snapshot.fields).some(key => draft.fields[key] !== saved.fields[key]);
  const name = code => snapshot.presets[code]?.label || "Custom";
  const refreshChrome = () => {
    root.querySelector("[data-mode]").textContent = `
      ${snapshot.modes.unified ? "Unified Persistent Cargo" : snapshot.legacy.enabled ? "Legacy stocking" : "Legacy stocking paused"} · ${name(saved.profile)} saved
      ${dirtyFields() ? " · Custom draft" : dirty() ? " · Unsaved changes" : ""}`;
    for (const button of root.querySelectorAll("[data-cargo-section]"))
      button.setAttribute("aria-pressed", String(button.dataset.cargoSection === section));
    for (const button of root.querySelectorAll("[data-cargo-save],[data-cargo-discard]"))
      button.disabled = busy || !dirty();
  };

  async function save(operation) {
    if (busy) return;
    busy = true;
    refreshChrome();
    try {
      const submit = (confirmedCapacity = false) => api(CARGO_STAFF + "/management", {method:"POST",
        headers:{"Content-Type":"application/json", "X-Cargo-Confirmation":snapshot.confirmation},
        body:{revision:snapshot.revision, ...operation, ...(confirmedCapacity ? {confirm_capacity:true} : {})}});
      let change;
      try {
        change = await submit();
      } catch (error) {
        const warnings = error.data?.capacity_warnings;
        if (!warnings?.length || !root.isConnected) throw error;
        const details = warnings.map(row => `${row.icao} · ${cargoPct(row.occupancy_pct)} physical occupancy · ${cargoLb(row.admission_used_lbs)} counted against a ${cargoLb(row.soft_admission_lbs ?? row.admission_lbs)} native ceiling`).join("\n");
        if (!window.confirm(`Review the proposed capacity reduction. New native admission will pause where the ceiling is reached. Existing cargo and commitments stay in place.\n\n${details}`)) return;
        change = await submit(true);
      }
      if (!root.isConnected) return;
      saved = change.configuration;
      snapshot.revision = change.revision;
      snapshot.legacy = change.legacy;
      snapshot.warehouse_mode = change.warehouse_mode;
      draft = structuredClone(saved);
      render();
      status("Saved. New demand uses these values on the next eligible stocking cycle.");
    } catch (error) {
      status(error.message);
    } finally {
      busy = false;
      refreshChrome();
    }
  }

  root.querySelector("[data-cargo-save]")?.addEventListener("click", () => {
    const removing = Object.keys(saved.overrides).some(code => !(code in draft.overrides));
    if (removing && !window.confirm("Remove the selected airport overrides and use inherited values?")) return;
    const strategyFields = ["organic_export_enabled", "organic_export_lbs_day",
      "organic_export_gateways", "organic_export_apply_standard", "organic_export_redistribute", "organic_export_additional"];
    const changedSources = Object.entries(draft.overrides).filter(([code, proposed]) => {
      const previous = saved.overrides[code] || {};
      const changedShare = snapshot.organic_export_regions.some(region =>
        previous.organic_export_distribution?.[region] !== proposed.organic_export_distribution?.[region]);
      return (previous.organic_export_enabled || proposed.organic_export_enabled)
        && (changedShare || strategyFields.some(key => JSON.stringify(previous[key]) !== JSON.stringify(proposed[key])));
    }).map(([code]) => code);
    if (changedSources.length && !window.confirm(`Apply strategic export changes for ${changedSources.join(", ")}?`)) return;
    const edits = {};
    for (const key of ["fields", "participation", "overrides", "warehouse_pressure_profiles"])
      if (JSON.stringify(draft[key]) !== JSON.stringify(saved[key])) edits[key] = draft[key];
    if (snapshot.warehouse_experiment?.available && draft.warehouse_pressure
        && JSON.stringify(draft.warehouse_pressure) !== JSON.stringify(saved.warehouse_pressure))
      edits.warehouse_pressure = draft.warehouse_pressure;
    save({action:"save", confirmed:removing, edits});
  });
  root.querySelector("[data-cargo-discard]")?.addEventListener("click", () => {
    draft = structuredClone(saved);
    render();
    status("Unsaved edits discarded.");
  });
  root.querySelector(".cargo-navigation").addEventListener("click", event => {
    const button = event.target.closest("[data-cargo-section]");
    if (!button) return;
    clearAirportError();
    section = button.dataset.cargoSection;
    render();
  });

  async function overview() {
    const warehouse = snapshot.warehouse_mode;
    panel.innerHTML = `<div class="cargo-summary">
      <div><span>Warehouse admission</span><strong>${warehouse.active ? "Soft" : "Hard"}</strong>
        ${warehouse.configured && !warehouse.active ? "<small>Soft capacity configured. Applies when simplified daily demand is enabled.</small>" : ""}
        ${warehouse.experimental ? "<small>Isolated staging experiment</small>" : ""}</div>
      <div><span>Onward rollover</span><strong>${snapshot.modes.rollover ? "On" : "Off"}</strong></div>
      <div><span>Saved global / hub / other</span><strong>${cargoPct(saved.fields.global_pct)} / ${cargoPct(saved.fields.hub_pct)} / ${cargoPct(saved.fields.station_pct)}</strong></div>
      </div>
      ${snapshot.invalid_profile ? '<p class="notice warn">Legacy regional settings could not be read. The current profile uses neutral participation.</p>' : ""}
      <h3>Operating presets</h3>
      <p class="muted">Benchmark evidence uses 246 scheduled departures, 14 warm-up days, seed 231 and neutral regional participation.</p>
      <div class="cargo-presets">${Object.entries(snapshot.presets).map(([id, preset]) => `<article class="card">
      <h4>${esc(preset.label)} ${id === saved.profile ? '<span class="tag green">Active</span>' : ""}</h4>
      <p>${esc(preset.purpose)}</p><p class="muted">${preset.fields.global_pct}% global · ${preset.fields.hub_pct}% hub ·
        ${preset.fields.station_pct}% other · ${preset.fields.profile}× established</p>
      ${preset.evidence ? `<p class="muted">${esc(preset.evidence)}</p>` : ""}
      ${snapshot.can_edit ? `<button type="button" class="btn ghost small" data-preset="${id}">Preview ${esc(preset.label)}</button>` : ""}
      </article>`).join("")}</div>
      <div data-preset-preview></div><div data-stock></div>
      <div class="staff-actions">${cargoPriorityLink()}<a href="#cargo">Cargo Operations</a></div>`;
    panel.querySelectorAll("[data-preset]").forEach(button => button.onclick = () => {
      const id = button.dataset.preset;
      const preset = snapshot.presets[id];
      const deltas = Object.entries(preset.fields).filter(([key, value]) => saved.fields[key] !== value);
      const target = panel.querySelector("[data-preset-preview]");
      target.innerHTML = `<div class="notice"><h4>Apply ${esc(preset.label)} v${preset.version}</h4>
        ${deltas.length ? cargoTable(["Setting", "Saved", "Proposed"], deltas.map(([key, value]) =>
          [esc(snapshot.fields[key].label), esc(saved.fields[key]), esc(value)])) : "<p>Saved commercial settings already match this preset.</p>"}
        <p>Regional participation, overrides and feature switches stay as configured.${dirty() ? " Applying this preset discards unsaved edits." : ""}</p>
        <button type="button" class="btn small" data-apply-preset>Confirm ${esc(id === "balanced" ? "recommended profile" : preset.label)}</button>
        <button type="button" class="btn ghost small" data-cancel-preset>Cancel</button></div>`;
      target.querySelector("[data-apply-preset]").onclick = () => save({action:"preset", preset:id, confirmed:true});
      target.querySelector("[data-cancel-preset]").onclick = () => target.replaceChildren();
      if (proposal?.result) target.insertAdjacentHTML("beforeend",cargoProjection(proposal.result));
      target.querySelector("[data-apply-preset]").focus();
    });
    if (proposal?.preset) {
      panel.querySelector(`[data-preset="${proposal.preset}"]`)?.click();
      proposal = null;
    }
    const container = panel.querySelector("[data-stock]");
    try {
      const stock = await api("/api/staff/cargo-stock?page=1");
      if (!container.isConnected) return;
      container.innerHTML = `<h3>Warehouse stock</h3>
        <p class="muted">${fmt(stock.intermediate_rollover?.intermediate?.shipments || 0)} overdue transfer AWBs eligible under the onward rule.
        Full inventory breakdown is available under Financial performance.</p>
        ${!snapshot.modes.unified ? `<form data-legacy class="row">
          <label>Legacy hub shipment target <input name="hub_target" type="number" min="0" max="40" value="${stock.policy.hub_target}" ${snapshot.can_edit_legacy ? "" : "disabled"}></label>
          <label>Legacy other-station target <input name="station_target" type="number" min="0" max="20" value="${stock.policy.station_target}" ${snapshot.can_edit_legacy ? "" : "disabled"}></label>
          <label>Legacy other stations <input name="stations" type="number" min="0" max="60" value="${stock.policy.stations}" ${snapshot.can_edit_legacy ? "" : "disabled"}></label>
          ${snapshot.can_edit_legacy ? '<button class="btn small">Save legacy targets</button>' : ""}
          ${S.me?.staff ? '<button type="button" data-restock class="btn ghost small">Restock now</button>' : ""}</form>` : ""}
        <div data-warehouse-stock></div>`;
      wireWarehouseStock(container.querySelector("[data-warehouse-stock]"), "/api/staff/cargo-stock", stock);
      const legacy = container.querySelector("[data-legacy]");
      if (legacy && snapshot.can_edit_legacy) {
        legacy.onsubmit = async event => {
          event.preventDefault();
          if (dirty() && !window.confirm("Save legacy targets and discard your unsaved unified edits?")) return;
          await save({action:"legacy", edits:Object.fromEntries([...new FormData(legacy)].map(([k,v]) => [k, Number(v)]))});
        };
        legacy.querySelector("[data-restock]")?.addEventListener("click", async event => {
          const button = event.currentTarget;
          button.disabled = true;
          try { await api("/api/staff/cargo-stock/restock", {method:"POST"}); await overview(); status("Restock request completed."); }
          catch (error) { status(error.message); button.disabled = false; }
        });
      }
    } catch (error) { if (container.isConnected) container.textContent = error.message; }
  }

  function fields(group) {
    const selected = Object.entries(snapshot.fields).filter(([key, spec]) => snapshot.modes.daily
      ? group === "general" ? spec.group === "daily" || key === "departure_target_pct"
      : ["admission_pct", "shed_power", "season_pct"].includes(key)
      : spec.group === group && spec.group !== "daily");
    const regionProposal = group === "general" && proposal?.setting === "participation" ? proposal : null;
    if (regionProposal) proposal = null;
    const experiment = group === "advanced" && snapshot.warehouse_experiment?.available;
    const warehouse = draft.warehouse_pressure || {mode:"hard", curve:snapshot.warehouse_experiment?.default_curve};
    panel.innerHTML = `<h3>${group === "general" ? "General demand" : "Advanced demand and warehouse controls"}</h3>
      <p class="muted">These settings apply prospectively to native unified tenders. Existing AWBs and commitments keep their terms.</p>
      <details open><summary>${group === "general" ? "Demand adjustments" : "Model calibration"}</summary>
      <div class="cargo-fields">${selected.map(([key, spec]) => `<div class="cargo-field">
      <label for="cargo-setting-${key}">${esc(spec.label)} · ${esc(spec.unit)}</label>
      <span class="row"><input id="cargo-setting-${key}" data-cargo-field="${key}" type="number" required
        value="${draft.fields[key]}" min="${spec.low}" max="${spec.high}" step="${key.endsWith("_days") ? 1 : "any"}" ${snapshot.can_edit ? "" : "disabled"}
        aria-describedby="cargo-help-${key}">
      ${snapshot.can_edit ? `<button type="button" class="btn ghost small" data-field-reset="${key}" aria-label="Reset ${esc(spec.label)}">Reset</button>` : ""}</span>
      <small id="cargo-help-${key}" class="muted">Default ${spec.default} · Range ${spec.low}–${spec.high}. ${esc(spec.help)}</small>
      </div>`).join("")}</div>
      ${snapshot.can_edit ? '<button type="button" class="btn ghost small" data-section-reset>Reset this section</button>' : ""}</details>
      ${experiment ? `<details open><summary>Experimental warehouse admission</summary>
        <label>Admission mode <select data-warehouse-mode ${snapshot.can_edit ? "" : "disabled"}>
          <option value="hard" ${warehouse.mode === "hard" ? "selected" : ""}>Existing ceiling</option>
          <option value="soft" ${warehouse.mode === "soft" ? "selected" : ""}>Soft capacity</option></select></label>
        <label>Curve breakpoints [occupancy %, generation factor]
          <textarea rows="3" data-warehouse-curve ${snapshot.can_edit ? "" : "disabled"}>${esc(JSON.stringify(warehouse.curve))}</textarea></label>
        <p class="muted">The last full-generation breakpoint sets the taper start. The last breakpoint sets the emergency ceiling.</p>
      </details>` : ""}
      ${group === "general" ? `<h3>Regional participation</h3><p class="muted">Endpoint values are independent percentages. PAC uses their geometric mean. A zero excludes orders using that region as a commercial endpoint.</p>
      <div class="cargo-fields">${Object.entries(snapshot.regions).map(([code, label]) =>
        `<label>${esc(label)} · % <input type="number" required min="0" max="100" step="any" data-region="${code}"
        value="${regionProposal?.scope === code ? regionProposal.proposed : draft.participation[code]}" ${snapshot.can_edit ? "" : "disabled"}></label>`).join("")}</div>
      ${snapshot.can_edit ? '<button type="button" class="btn ghost small" data-region-reset>Restore neutral participation</button>' : ""}` : ""}
      ${regionProposal ? '<button type="button" class="btn ghost small" data-stage-region>Use this regional draft</button>' : ""}
      ${regionProposal?.result ? cargoProjection(regionProposal.result) : ""}`;
    if (experiment && snapshot.can_edit) {
      const mode = panel.querySelector("[data-warehouse-mode]");
      const curve = panel.querySelector("[data-warehouse-curve]");
      const update = () => {
        let points;
        try { points = JSON.parse(curve.value); }
        catch { status("Enter warehouse breakpoints as a JSON array of pairs."); return; }
        draft.warehouse_pressure = {mode:mode.value, curve:points};
        status("");
        refreshChrome();
      };
      mode.onchange = curve.onchange = update;
    }
    panel.querySelector("[data-stage-region]")?.addEventListener("click", () => {
      const input = panel.querySelector(`[data-region="${CSS.escape(regionProposal.scope)}"]`);
      if (input.reportValidity()) { draft.participation[regionProposal.scope] = input.valueAsNumber; refreshChrome(); }
    });
    panel.querySelectorAll("[data-cargo-field],[data-region]").forEach(input => input.onchange = () => {
      if (!input.reportValidity()) return;
      if (input.dataset.cargoField) draft.fields[input.dataset.cargoField] = input.valueAsNumber;
      else draft.participation[input.dataset.region] = input.valueAsNumber;
      refreshChrome();
    });
    panel.querySelectorAll("[data-field-reset]").forEach(button => button.onclick = () => {
      const key = button.dataset.fieldReset;
      draft.fields[key] = snapshot.fields[key].default;
      render();
    });
    panel.querySelector("[data-section-reset]")?.addEventListener("click", () => {
      for (const [key, spec] of selected) draft.fields[key] = spec.default;
      render();
    });
    panel.querySelector("[data-region-reset]")?.addEventListener("click", () => {
      if (window.confirm("Set all regions to 100% and discard any unsaved edits?"))
        save({action:"reset_regions", confirmed:true});
    });
  }

  function airportOverrides() {
    panel.innerHTML = `<h3>Airport overrides</h3><p class="muted">Endpoint percentages control new commercial demand. Regional participation still applies.</p>
      <p class="muted">Physical warehouse capacity is PAC’s modeled storage at the station. Intermediate pressure influence controls how strongly congestion affects new connecting demand. Physical admission and operating safeguards apply at every setting.</p>
      <form data-airport-search class="row cargo-inline">
        <label>Find airport by ICAO, IATA or name <input required minlength="2" maxlength="60" name="query"></label>
        <button class="btn small">Search airports</button></form>
      <div data-airport-result aria-live="polite"></div><div data-airport-editor></div>
      <div class="row cargo-inline"><label>Filter overrides <input data-airport-filter placeholder="ICAO or name"></label>
        <label>Region <select data-airport-region><option value="">All regions</option>${Object.entries(snapshot.regions)
          .map(([key, label]) => `<option value="${key}">${esc(label)}</option>`).join("")}</select></label>
        <label>Station type <select data-airport-hub><option value="">All stations</option><option value="hub">Hubs</option><option value="other">Other stations</option></select></label></div>
      <div data-airport-table></div>${snapshot.can_edit ? '<button type="button" class="btn ghost small" data-airport-reset>Remove all overrides</button>' : ""}`;
    const table = panel.querySelector("[data-airport-table]");
    const editor = panel.querySelector("[data-airport-editor]");
    const redraw = () => {
      const query = panel.querySelector("[data-airport-filter]").value.trim().toLowerCase();
      const region = panel.querySelector("[data-airport-region]").value;
      const hub = panel.querySelector("[data-airport-hub]").value;
      const rows = Object.entries(draft.overrides).sort(([a],[b]) => a.localeCompare(b)).filter(([code]) => {
        const a = airports[code] || {};
        return `${code} ${a.iata || ""} ${a.name || ""}`.toLowerCase().includes(query)
          && (!region || a.region === region) && (!hub || Boolean(a.hub) === (hub === "hub"));
      });
      table.innerHTML = cargoTable(["Airport", "Commercial participation", "Warehouse controls", "Reason", "Actions"],
        rows.map(([code, override]) => {
          const a = airports[code] || {};
          const group = draft.fields[a.hub ? "hub_pct" : "station_pct"];
          const effective = draft.fields.global_pct * group * override.origin_pct / 10000;
          const cap = override.capacity_lbs ?? a.inherited_capacity_lbs;
          const admission = Math.min(draft.fields.admission_pct, override.admission_pct ?? 85);
          const distribution = Object.entries(override.organic_export_distribution || {})
            .filter(([, pct]) => pct).map(([region, pct]) => `${region} ${pct}%`).join(" · ");
          return [`<strong>${esc(code + " " + (a.name || ""))}</strong><br><small>${esc(snapshot.regions[a.region] || "—")} · ${a.hub ? "Hub" : "Other"}</small>`,
            `Local ${cargoPct(override.origin_pct)} · Effective ${cargoNumber(effective)}%<br>Final destination ${cargoPct(override.dest_pct)}${override.organic_export_lbs_day || distribution ? `<br><small>Strategic export ${override.organic_export_enabled ? `${cargoLb(override.organic_export_lbs_day)}/day` : "disabled"}${distribution ? ` · ${esc(distribution)}` : ""}</small>` : ""}`,
            `${cargoLb(cap)}${override.capacity_lbs == null ? " inherited" : ""}<br>Native ceiling ${cargoPct(admission)} · Intermediate influence ${cargoPct(override.intermediate_pressure_pct ?? 100)}`,
            esc(override.reason || "—"), snapshot.can_edit ? `<button type="button" class="btn ghost small" data-override-edit="${esc(code)}">Edit</button>
            <button type="button" class="btn ghost small" data-override-remove="${esc(code)}">Remove</button>` : "—"];
        }));
      table.querySelectorAll("[data-override-edit]").forEach(button => button.onclick = async () => {
        const code = button.dataset.overrideEdit;
        try { airports[code] = await api(CARGO_STAFF + "/airport/" + encodeURIComponent(code)); }
        catch (error) { status(error.message); return; }
        if (editor.isConnected) showEditor(code);
      });
      table.querySelectorAll("[data-override-remove]").forEach(button => button.onclick = () => {
        delete draft.overrides[button.dataset.overrideRemove];
        redraw();
        refreshChrome();
      });
    };
    function showEditor(code, suggestion = null) {
      clearAirportError();
      const override = draft.overrides[code] || {origin_pct:100, dest_pct:100, admission_pct:null, reason:""};
      const values = suggestion ? {...override,[suggestion.setting]:suggestion.proposed} : override;
      const airport = airports[code] || {};
      const savedExport = saved.overrides[code] || {};
      const regions = snapshot.organic_export_regions;
      const colors = ["#447cbd","#458971","#bd791e","#7564a8","#af5969","#53747c","#9a7c4d"];
      const activationLocked = snapshot.can_manage_features ? "" : "disabled";
      const locked = values.organic_export_enabled ? activationLocked : "";
      const savedShareList = regions.filter(region => savedExport.organic_export_distribution?.[region]).map(region =>
        `${snapshot.regions[region]} ${cargoPct(savedExport.organic_export_distribution[region])}`).join(" · ");
      const shares = values.organic_export_distribution || {};
      const help = message => ` <span tabindex="0" title="${esc(message)}" aria-label="${esc(message)}">ⓘ</span>`;
      editor.innerHTML = `<h4>${esc(code)} · ${esc(airport.name || "")}</h4>
        <form class="cargo-override-form">
        <div class="staff-filters ops-filters">
          <label>Local origin % <input required type="number" min="0" max="${snapshot.airport_max}" step="any" name="origin_pct" value="${values.origin_pct}"></label>
          <label>Final destination % <input required type="number" min="0" max="${snapshot.airport_max}" step="any" name="dest_pct" value="${values.dest_pct}"></label>
          <label>Physical warehouse capacity override (lb) <input type="number" min="${snapshot.capacity_min_lbs}" max="${snapshot.capacity_max_lbs}" step="1" name="capacity_lbs" placeholder="Inherit" value="${override.capacity_lbs ?? ""}"></label>
          <label>Local admission cap % <input type="number" min="30" max="85" step="any" name="admission_pct" placeholder="Inherit" value="${override.admission_pct ?? ""}"></label>
          <label>Intermediate warehouse pressure influence (%) <input type="number" min="0" max="100" step="any" name="intermediate_pressure_pct" placeholder="Inherit (100%)" value="${override.intermediate_pressure_pct ?? ""}"></label>
          <label>Override reason <input name="reason" maxlength="240" value="${esc(override.reason)}"></label>
        </div>
        <details class="cargo-export-editor" data-export-editor ${values.organic_export_enabled ? "open" : ""}>
          <summary><strong>Strategic Export Source</strong>${help("A Site Administrator or CEO saves activation through the existing audit workflow.")}</summary>
          <p class="muted">Saved source ${savedExport.organic_export_enabled ? "enabled" : "disabled"} · Saved target ${cargoLb(savedExport.organic_export_lbs_day || null)}/day${savedShareList ? ` · ${esc(savedShareList)}` : ""}</p>
          <div class="staff-filters ops-filters">
            <label class="cargo-export-switch"><input type="checkbox" name="organic_export_enabled" ${values.organic_export_enabled ? "checked" : ""} ${activationLocked}> Enable strategic export source</label>
            <label>Daily organic export target (lb/day)${help("One airport-wide floor. Lower demand settings can reduce this figure. Higher percentages leave it at the entered weight.")}
              <input type="number" min="0" max="${snapshot.organic_export_max_lbs_day}" step="1" name="organic_export_lbs_day" value="${values.organic_export_lbs_day ?? ""}" ${locked}></label>
            <label>Commercial justification <input name="organic_export_justification" maxlength="240" value="${esc(values.organic_export_justification || "")}" ${locked}></label>
            <label>Distribution template <select name="organic_export_preset" ${locked}><option value="">Choose a template</option>${Object.keys(snapshot.organic_export_presets).map(name=>`<option>${esc(name)}</option>`).join("")}</select></label>
            <button type="button" class="btn ghost small" data-export-reset ${locked}>Reset source to inherited</button>
          </div>
          <div class="cargo-export-grid">
          ${regions.map((region,i) => `<div data-export-region="${region}">
            <label><span class="cargo-export-swatch" aria-hidden="true" style="background:${colors[i]}"></span>${esc(snapshot.regions[region])}
              <input type="range" min="0" max="100" step="0.01" aria-label="${esc(snapshot.regions[region])} slider" value="${shares[region] ?? 0}" ${locked}>
            </label>
            <label class="row cargo-inline"><input type="number" min="0" max="100" step="0.01" aria-label="${esc(snapshot.regions[region])} percent" value="${shares[region] ?? 0}" ${locked}> % <small data-export-weight></small></label>
          </div>`).join("")}
          </div>
          <div class="cargo-export-bar" data-export-bar role="img"></div>
          <p class="muted" data-export-total aria-live="polite"></p>
          <details><summary>Advanced export settings</summary>
            <div class="staff-filters ops-filters">
              <label><input type="checkbox" name="organic_export_apply_standard" ${values.organic_export_apply_standard ? "checked" : ""} ${locked}> Apply distribution to standard native demand${help("Applies to new public freight originating here. Committed and dedicated freight keep their terms.")}</label>
              <label>Export allowance <select name="organic_export_additional" ${locked}>
                <option value="minimum">Minimum regional export target</option>
                <option value="additional" ${values.organic_export_additional ? "selected" : ""}>Additional strategic exports</option>
              </select></label>
              <label><input type="checkbox" name="organic_export_redistribute" ${values.organic_export_redistribute ? "checked" : ""} ${locked}> Redistribute unused regional allocations${help("Unused shares may move to eligible regions with a nonzero share.")}</label>
              <label>Preferred distribution gateways${help("Comma-separated ICAOs. PAC checks route and aircraft feasibility before using a preferred gateway.")}
                <input name="organic_export_gateways" maxlength="40" placeholder="Automatic" value="${esc((values.organic_export_gateways || []).join(", "))}" ${locked}></label>
            </div>
          </details>
        </details>
        <p data-override-summary class="muted" aria-live="polite"></p>
        <div class="row cargo-inline"><button class="btn small">${draft.overrides[code] ? "Update override draft" : "Add override draft"}</button>
          <button type="button" class="btn ghost small" data-inherit="capacity_lbs">Inherit capacity</button>
          <button type="button" class="btn ghost small" data-inherit="intermediate_pressure_pct">Inherit pressure</button></div></form>
        ${suggestion?.result ? cargoProjection(suggestion.result) : ""}
        ${snapshot.can_manage_features ? '<div data-station-inventory></div>' : ""}`;
      const form = editor.querySelector("form");
      const station = editor.querySelector("[data-station-inventory]");
      if (station) cargoStationInventory(station, code, snapshot);
      const f = form.elements;
      const nullable = field => field.value === "" ? null : field.valueAsNumber;
      const summary = form.querySelector("[data-override-summary]");
      let configuredShares = Boolean(values.organic_export_distribution);
      const regionEditors = [...form.querySelectorAll("[data-export-region]")];
      const readShares = () => Object.fromEntries(regionEditors.map(row =>
        [row.dataset.exportRegion, nullable(row.querySelector('input[type="number"]')) ?? 0]));
      const paintExport = () => {
        const allocation = readShares();
        const total = Math.round(Object.values(allocation).reduce((sum,pct)=>sum+(pct || 0),0)*100)/100;
        const target = nullable(f.organic_export_lbs_day) || 0;
        const bar = form.querySelector("[data-export-bar]");
        bar.setAttribute("aria-label", regions.map(r=>`${snapshot.regions[r]} ${allocation[r] ?? 0}%`).join(", "));
        bar.innerHTML = regions.map((region,i) => `<span style="flex:0 0 ${Math.max(0,Math.min(100,allocation[region] || 0))}%;background:${colors[i]}"></span>`).join("");
        const label = form.querySelector("[data-export-total]");
        label.textContent = `Draft ${f.organic_export_enabled.checked ? "enabled" : "disabled"} · Draft target ${cargoLb(target || null)}/day · Total distribution ${cargoPct(total)}`;
        label.classList.toggle("cgo-late", (f.organic_export_enabled.checked || total > 0) && total !== 100);
        regionEditors.forEach(row => {
          row.querySelector("[data-export-weight]").textContent = `${cargoLb(Math.round(target*(allocation[row.dataset.exportRegion] || 0)/100))}/day`;
        });
        f.organic_export_justification.required = f.organic_export_enabled.checked && !f.organic_export_justification.disabled;
      };
      const setShares = allocation => {
        regionEditors.forEach(row => {
          const pct = allocation[row.dataset.exportRegion];
          row.querySelector('input[type="number"]').value = pct ?? 0;
          row.querySelector('input[type="range"]').value = pct ?? 0;
        });
        paintExport();
      };
      regionEditors.forEach(row => {
        const number = row.querySelector('input[type="number"]');
        const slider = row.querySelector('input[type="range"]');
        slider.oninput = () => { configuredShares = true; number.value = slider.value; paintExport(); };
        number.oninput = () => { configuredShares = true; slider.value = number.value || 0; paintExport(); };
        number.onblur = () => { if (!number.value && !number.validity.badInput) number.value = 0; };
      });
      f.organic_export_preset.onchange = () => {
        const preset = snapshot.organic_export_presets[f.organic_export_preset.value];
        if (preset) { configuredShares = true; setShares(preset); }
        clearAirportError();
        f.organic_export_preset.value = "";
      };
      form.querySelector("[data-export-reset]").onclick = () => {
        for (const field of [f.organic_export_enabled, f.organic_export_apply_standard, f.organic_export_redistribute]) field.checked = false;
        f.organic_export_lbs_day.value = f.organic_export_gateways.value = f.organic_export_justification.value = "";
        configuredShares = false;
        clearAirportError();
        setShares({});
      };
      f.organic_export_enabled.oninput = f.organic_export_lbs_day.oninput = paintExport;
      paintExport();
      const project = () => {
        f.organic_export_lbs_day.required = f.organic_export_enabled.checked && !f.organic_export_lbs_day.disabled;
        f.organic_export_lbs_day.min = f.organic_export_enabled.checked ? 1 : 0;
        const capacity = nullable(f.capacity_lbs) ?? airport.inherited_capacity_lbs;
        const limit = snapshot.modes.unified ? Math.min(draft.fields.admission_pct, nullable(f.admission_pct) ?? 85) : 85;
        const occupancy = capacity > 0 && airport.physical_lbs != null ? 100*airport.physical_lbs/capacity : null;
        const proposedAdmission = capacity > 0 ? capacity*limit/100 : null;
        const reduction = capacity > 0 && capacity < airport.capacity_lbs;
        const blocked = reduction && (occupancy >= 100 || airport.admission_used_lbs >= proposedAdmission);
        summary.classList.toggle("cgo-late", blocked);
        summary.textContent = `Inherited ${cargoLb(airport.inherited_capacity_lbs)} · Saved ${cargoLb(airport.capacity_lbs)} · Draft ${cargoLb(capacity)}
          · On hand ${cargoLb(airport.physical_lbs)} · Current occupancy ${cargoPct(airport.occupancy_pct)}
          · Projected occupancy ${cargoPct(occupancy == null ? null : Math.round(occupancy*10)/10)}
          · Native ceiling ${cargoPct(limit)} (${cargoLb(proposedAdmission == null ? null : Math.round(proposedAdmission))})${snapshot.modes.unified ? "" : " in Legacy"}
          · Intermediate influence ${cargoPct(nullable(f.intermediate_pressure_pct) ?? 100)}.${blocked ? " Saving this reduction requires confirmation." : ""}`;
      };
      form.addEventListener("input", () => { clearAirportError(); project(); });
      form.querySelectorAll("[data-inherit]").forEach(button => button.onclick = () => {
        f[button.dataset.inherit].value = "";
        project();
      });
      project();
      form.onsubmit = event => {
        event.preventDefault();
        const next = {origin_pct:f.origin_pct.valueAsNumber, dest_pct:f.dest_pct.valueAsNumber,
          admission_pct:nullable(f.admission_pct), reason:f.reason.value};
        for (const key of ["capacity_lbs","intermediate_pressure_pct"]) {
          if (nullable(f[key]) != null) next[key] = nullable(f[key]);
        }
        const allocation = readShares();
        const enteredShares = Object.values(allocation);
        const hasShares = configuredShares || f.organic_export_enabled.checked || f.organic_export_apply_standard.checked;
        const invalid = regionEditors.some(row => !row.querySelector('input[type="number"]').validity.valid);
        if (hasShares && (invalid || enteredShares.reduce((sum, pct) => sum + Math.round(pct*100), 0) !== 10000)) {
          status(airportError = "Enter regional percentages totaling exactly 100%, with up to two decimal places.");
          editor.querySelector("[data-export-editor]").open = true;
          return;
        }
        const gateways = f.organic_export_gateways.value.toUpperCase().split(/[ ,]+/).filter(Boolean);
        if (gateways.length > snapshot.organic_export_max_gateways || new Set(gateways).size !== gateways.length
            || gateways.some(gateway => !/^[A-Z0-9]{4}$/.test(gateway) || gateway === code)) {
          status(airportError = "Enter distinct four-character gateway ICAOs outside the source airport.");
          return;
        }
        const target = nullable(f.organic_export_lbs_day) ?? 0;
        if (f.organic_export_enabled.checked && (target <= 0 || !f.organic_export_justification.value.trim())) {
          status(airportError = "Enter a positive daily export target and a commercial justification.");
          return;
        }
        if (target || hasShares || gateways.length || f.organic_export_redistribute.checked
            || f.organic_export_apply_standard.checked) {
          Object.assign(next,{organic_export_enabled:f.organic_export_enabled.checked, organic_export_lbs_day:target,
            organic_export_distribution:hasShares ? allocation : null, organic_export_gateways:gateways,
            organic_export_justification:f.organic_export_justification.value,
            organic_export_apply_standard:f.organic_export_apply_standard.checked,
            organic_export_redistribute:f.organic_export_redistribute.checked,
            organic_export_additional:f.organic_export_additional.value === "additional"});
        }
        if (next.origin_pct === 100 && next.dest_pct === 100 && next.admission_pct === null
            && next.capacity_lbs == null && next.intermediate_pressure_pct == null
            && next.organic_export_lbs_day == null) delete draft.overrides[code];
        else draft.overrides[code] = next;
        clearAirportError();
        editor.replaceChildren();
        redraw();
        refreshChrome();
      };
    }
    if (!snapshot.can_edit) panel.querySelector("[data-airport-search]").hidden = true;
    panel.querySelector("[data-airport-search]").onsubmit = async event => {
      event.preventDefault();
      const target = panel.querySelector("[data-airport-result]");
      try {
        const matches = await api("/api/airports/search?q=" + encodeURIComponent(event.currentTarget.elements.query.value));
        if (!target.isConnected) return;
        if (!matches.length) { target.textContent = "No matching airport."; return; }
        target.innerHTML = `<label>Choose airport <select>${matches.map(item =>
          `<option value="${esc(item.icao)}">${esc(item.icao + " " + (item.iata || "") + " " + item.name)}</option>`).join("")}
          </select></label> <button type="button" class="btn ghost small">Edit selected airport</button>`;
        target.querySelector("button").onclick = async () => {
          const selection = matches.find(item => item.icao === target.querySelector("select").value);
          airports[selection.icao] = {...selection, hub:false};
          try { airports[selection.icao] = await api(CARGO_STAFF + "/airport/" + encodeURIComponent(selection.icao)); }
          catch (error) { status(error.message); return; }
          if (target.isConnected) showEditor(selection.icao);
        };
      } catch (error) { target.textContent = error.message; }
    };
    panel.querySelectorAll("[data-airport-filter],[data-airport-region],[data-airport-hub]").forEach(input => input.oninput = redraw);
    panel.querySelector("[data-airport-reset]")?.addEventListener("click", () => {
      if (window.confirm("Remove all saved airport overrides and discard any unsaved edits?"))
        save({action:"reset_overrides", confirmed:true});
    });
    redraw();
    if (proposal?.scope && !proposal.preset) {
      showEditor(proposal.scope,proposal.setting ? proposal : null);
      proposal = null;
    }
  }

  async function reviewSuggestion(card, revision, result) {
    const currentState = await api(CARGO_STAFF + "/management");
    if (!root.isConnected || section !== "advice") return;
    if (currentState.revision !== revision || snapshot.revision !== revision) throw new Error("Saved settings changed. Reload Cargo Demand Management before reviewing advice.");
    if (dirty()) throw new Error("Save or discard your existing draft before reviewing a suggested change.");
    if (!card.preset && card.setting !== "participation") airports[card.scope] = await api(CARGO_STAFF + "/airport/" + encodeURIComponent(card.scope));
    if (!root.isConnected || section !== "advice" || dirty()) return;
    proposal = {...card,result};
    section = card.preset ? "overview" : card.setting === "participation" ? "general" : "airports";
    render();
    status("Suggested change opened as an unsaved proposal.");
  }

  function explorer() {
    panel.innerHTML = `<h3>Demand Explorer</h3><p class="muted">${snapshot.modes.daily ? "Review the saved UTC market roll and see how much warehouse freight is available now." : `Compare the saved profile with your draft. Route and service evidence use the current network. On-demand availability shows which markets PAC can reach. Established service uses dated departures and completions. Confirmed lift depends on dispatch and aircraft availability. This previews unified demand in either cargo mode.
      The UTC date selects seasonal context. Tender estimates apply before random sampling and final whole-AWB fit.`}</p>
      <form data-demand-compare class="row cargo-inline">
      <label>Origin ICAO <input required name="origin" maxlength="4" value="${esc(explorerMarket[0])}"></label>
      <label>Final destination ICAO <input required name="destination" maxlength="4" value="${esc(explorerMarket[1])}"></label>
      <label>Seasonal date UTC <input required name="date" type="date" value="${new Date().toISOString().slice(0,10)}"></label>
      <button class="btn small">Compare demand</button></form><div id="cargoDemandResult" aria-live="polite"></div>`;
    panel.querySelector("form").onsubmit = async event => {
      event.preventDefault();
      const form = event.currentTarget;
      const target = panel.querySelector("#cargoDemandResult");
      target.textContent = "Calculating demand…";
      const query = Object.fromEntries(new FormData(form));
      form.querySelector("button").disabled = true;
      try {
        const compared = snapshot.can_edit
          ? await api(CARGO_STAFF + "/preview", {method:"POST", body:{...query, edits:{fields:draft.fields, participation:draft.participation, overrides:draft.overrides}}})
          : await api(CARGO_STAFF + "/preview?" + new URLSearchParams(query));
        if (!target.isConnected) return;
        if (compared.daily) {
          const view = compared.daily, roll = view.market;
          const diagnostics = roll?.diagnostics || {};
          const factors = Object.entries(diagnostics.factors || {}).map(([name, factor]) => `${esc(name)} ${cargoPct(factor * 100)}`);
          target.innerHTML = `<h4>${esc(view.origin)} → ${esc(view.destination)}</h4>
            <p>${cargoLb(view.available_lbs)} eligible stock · ${cargoLb(view.reserved_lbs)} reserved or held</p>
            <p><strong>${esc(pressureLabel(view.warehouse.pressure_profile))}</strong> · ${cargoLb(view.warehouse.capacity_lbs)} modeled capacity
              · ${cargoLb(view.warehouse.physical_lbs)} physically occupied (${pressurePct(view.warehouse.occupancy_pct)})
              · ${pressurePct(view.warehouse.projected_pct)} projected · ${cargoLb(view.warehouse.admission_used_lbs)} counted for admission</p>
            <p>${pressurePct(view.warehouse.soft_admission_pct ?? view.warehouse.admission_pct)} total native ceiling
              (${cargoLb(view.warehouse.soft_admission_lbs ?? view.warehouse.admission_lbs)})
              · ${cargoLb(view.warehouse.overflow_lbs)} additional overflow
              ${view.warehouse.generation_factor == null ? "" : ` · ${pressurePct(100 * view.warehouse.generation_factor)} current generation factor`}
              · ${cargoLb(view.admission_headroom_lbs)} native headroom</p>
            ${roll ? `<p>${cargoLb(roll.reference_lbs)} reference lift · ${cargoPct(roll.roll)} roll · ${fmt(roll.directional)}× directional · ${fmt(roll.seasonal)}× seasonal</p>
              <p>${cargoLb(roll.target_lbs)} ordinary daily target · ${cargoLb(view.allowance.before_pressure_lbs)} daily allowance before pressure
                · ${cargoLb(view.allowance.after_pressure_lbs)} after pressure · ${cargoLb(view.allowance.admitted_lbs)} admitted today</p>
              <p>${cargoLb(view.allowance.remaining_lbs)} remaining before pressure · ${cargoLb(view.allowance.admissible_lbs)} estimated remaining for admission
                · ${cargoLb(view.allowance.pressure_withheld_lbs)} suppressed by pressure
                · ${cargoLb(view.allowance.headroom_withheld_lbs)} limited by headroom</p>
              ${diagnostics.warehouse_pressure_factor == null ? "" : `<p>Last stocked at ${pressurePct(100 * diagnostics.warehouse_pressure_factor)} warehouse factor · ${cargoLb(diagnostics.effective_admission_remaining_lbs)} admissible · ${cargoLb(diagnostics.warehouse_withheld_lbs)} constrained then</p>`}
              <p>${esc(roll.reason)} · ${esc(roll.schedules.join(", "))}</p>
              <p>${factors.join(" · ")}${view.proposed && view.proposed.target_lbs !== roll.target_lbs ? ` · Draft target ${cargoLb(view.proposed.target_lbs)}` : ""}</p>
              <details><summary>Capacity and stocking evidence</summary>
              <p>${fmt(diagnostics.attempts || 0)} AWB attempts · ${fmt(roll.generated_awbs || 0)} admitted · ${esc(roll.completion || "")}</p>
              ${cargoTable(["Physical route", "Reference type", "Net capacity", "Selection"], (diagnostics.references || []).map(reference => [
                esc(reference.path.map(leg => leg.join("–")).join(" / ")), esc(reference.aircraft || "None"), cargoLb(reference.net_lbs), esc(reference.rationale)]))}
              ${cargoTable(["Tender rejections", "Total"], Object.entries(diagnostics.rejection_reasons || {}).map(([name, count]) => [esc(name.replaceAll("_", " ")), fmt(count)]))}</details>`
              : "<p>No eligible published opportunity for this market today.</p>"}
            ${cargoTable(["Generation source","Received today"], Object.entries(view.intake).map(([name, lbs]) => [esc(name.replaceAll("_", " ")),cargoLb(lbs)]))}`;
          return;
        }
        const describe = (heading, view) => {
          const entries = view.routes;
          const strategic = view.strategic_export;
          const weight = lbs => cargoLb(lbs == null ? null : Math.round(lbs));
          const exportDetail = strategic ? `<details ${strategic.enabled ? "open" : ""}><summary>Strategic Export Source</summary>
            <p>${strategic.enabled ? "Enabled" : "Disabled"} · Configured ${weight(strategic.configured_lbs_day)}/day
            ${strategic.airport_lbs_day == null ? "" : `· Eligible airport target ${weight(strategic.airport_lbs_day)}/day
              · Standard demand ${weight(strategic.standard_lbs_day)}/day · Standard after pressure ${weight(strategic.standard_after_pressure_lbs_day)}/day
              · Expected intake ${weight(strategic.expected_admitted_lbs_day)}/day`}</p>
            ${cargoTable(["Commercial final region","Share","Allocation / day","Eligible existing / day","Supplement / day","Combined / day",
              "Queue and transfer pressure / day","Expected supplemental intake / day","Uncaptured / day"],
              Object.entries(strategic.distribution).map(([region,d]) => [
                esc(snapshot.regions[region]),cargoPct(d.configured_pct), weight(d.allocated_lbs_day),
                weight(d.eligible_existing_lbs_day),weight(d.supplemental_lbs_day),weight(d.combined_lbs_day),
                weight(d.queue_and_transfer_lbs_day),weight(d.expected_supplemental_lbs_day),weight(d.uncaptured_lbs_day)]))}
            ${strategic.feasible_gateways ? `<p class="muted">Feasible gateways ${esc(strategic.feasible_gateways.join(", ") || "None")}
              · Preferences ${esc(strategic.preferred_gateways.join(", ") || "Automatic")}</p>` : ""}</details>` : "";
          const stock = row => `${cargoLb(row.capacity_lbs)} capacity · ${cargoPct(row.occupancy_pct)} occupied (${cargoLb(row.physical_lbs)} on hand) · ${cargoLb(row.admission_used_lbs)} counted for admission · ${cargoPct(row.admission_pct)} native ceiling · ${cargoLb(row.admission_headroom_lbs)} headroom`;
          return `<h4>${heading} · ${esc(view.origin)} → ${esc(view.destination)}</h4>
            <p>Expected ${cargoLb(Math.round(view.tender_lbs_day))} per day · ${cargoLb(Math.round(view.tender_lbs_week))} per week.
            Origin shed factor ${cargoNumber(view.origin_shed_factor)}× · Worker visit factor ${cargoNumber(view.worker_limit_factor)}× · Native admission ${cargoPct(view.origin_admission_pct)}.</p>
            ${view.origin_inventory ? `<p class="muted">${esc(view.origin)} · ${stock(view.origin_inventory)}</p>` : ""}
            ${exportDetail}
            ${strategic?.enabled && view.schedule_independent ?
              '<p class="muted">The export projection credits ordinary tenders within the worker limit. The worker also credits freight already admitted today.</p>' : ""}
            <p class="muted">Global ${cargoNumber(view.factors.global)}× · Origin group ${cargoNumber(view.factors.group)}× ·
              Local origin ${cargoNumber(view.factors.origin)}× · Final destination ${cargoNumber(view.factors.destination)}× ·
              Combined ${cargoNumber(view.combined_adjustment)}× · DC-02 regional participation ${cargoNumber(view.dc02.participation)}×.
              Seed rate before adjustments ${cargoLb(Math.round(view.before_lbs_day))} per day.</p>
            ${cargoTable(["Routing / customer", "DC-02 / season", "Baseline / established lb/day", "Queue / transfer shed", "Shared lb/day"],
              entries.map(r => [esc(`${r.path.join(" → ")} · ${r.commodity || "General"}${r.customer ? " · " + r.customer : ""}`),
                esc(`${cargoNumber(r.demand.weight,3)} · Trade ${cargoNumber(r.demand.trade_factor)}× · Season ${cargoNumber(r.demand.seasonal_factor)}×`),
                `${cargoNumber(r.baseline_lbs_day,0)} / ${cargoNumber(r.profiled_lbs_day,0)}`,
                `${cargoLb(r.queue_lbs)} queued · ${cargoNumber(r.queue_factor)}× / ${cargoNumber(r.transfer_shed_factor)}×`,
                r.in_worker_portfolio ? (r.weight_ceiling_available ? cargoNumber(r.shared_lbs_day,0) : "No eligible payload room") : "Outside current tender portfolio"]))}
            ${entries.length ? "" : '<p>No compatible scheduled market is present in this network snapshot.</p>'}
            ${entries.map(r => `<details class="ops-details" ${r.intermediate_inventory ? "open" : ""}><summary>${esc(r.path.join(" → "))} demand evidence</summary>
              ${r.intermediate_inventory ? `<p>${esc(r.intermediate)} · ${stock(r.intermediate_inventory)}</p>
                <p>Original pressure factor ${cargoNumber(r.original_transfer_shed_factor,3)}× · Influence ${cargoPct(r.intermediate_pressure_pct)} · Adjusted factor ${cargoNumber(r.transfer_shed_factor,3)}×</p>` : ""}
              ${r.constraints?.length ? `<p class="muted">${esc(r.constraints.join(" · "))}</p>` : ""}
              <p class="muted">${r.evidence.map(s => esc(`${s.origin}–${s.destination} · ${s.daily_available ? "Daily on-demand · " : ""}${cargoNumber(s.published_per_day)}/day dated · ${s.completed} completions ·
                ${cargoNumber(s.effective_per_day)} established service factor · reputation ${s.reputation ?? "unavailable"} (${cargoNumber(s.reputation_factor)}×)`)).join(" / ")}</p></details>`).join("")}`;
        };
        target.innerHTML = describe("Saved", compared.current) +
          (snapshot.can_edit ? describe("Proposed", compared.proposed) : "");
      } catch (error) { target.textContent = error.message; }
      finally { form.querySelector("button").disabled = false; }
    };
  }

  function finance() {
    panel.innerHTML = `<h3>Financial performance and operations</h3><form class="row cargo-inline">
      <label>Reporting window <select name="days"><option value="1">Last 24 hours</option><option value="7" selected>Last 7 days</option><option value="30">Last 30 days</option></select></label>
      <label>Filter to airport ICAO <input name="airport" maxlength="4"></label>
      <label>Region report filter <select name="region"><option value="">All regions</option>
        ${Object.entries(snapshot.regions).map(([key,label])=>`<option value="${esc(key)}">${esc(label)}</option>`).join("")}</select></label>
      <button class="btn ghost small">Refresh report</button>
      <button type="button" class="btn ghost small" data-general>Regional participation</button>
      ${typeof financeSections === "function" && financeSections().length ? '<a href="#staff/finance">Open Staff Finance</a>' : ""}
      <a href="#cargo">Cargo Operations</a></form><div data-cargo-financial>Loading retained operations…</div>`;
    const form = panel.querySelector("form"), target = panel.querySelector("[data-cargo-financial]");
    form.querySelector("[data-general]").onclick = () => { section = "general"; render(); };
    let request = 0;
    const load = async () => {
      const ticket = ++request;
      target.textContent = "Loading retained operations…";
      const filters = new URLSearchParams(new FormData(form));
      filters.set("detail","1");
      try {
        const data = await api(CARGO_STAFF + "/performance?" + filters);
        if (!target.isConnected || ticket !== request) return;
        target.innerHTML = cargoAnalytics(data,snapshot,form.elements.airport.value.trim().toUpperCase(),snapshot.can_edit);
        showCommercialLanes(target, data.commodities?.financial_lanes || []);
        target.querySelectorAll("[data-sector-explorer]").forEach(button => button.onclick = () => {
          explorerMarket = button.dataset.sectorExplorer.split(":");
          section = "preview"; render();
        });
        target.querySelectorAll("[data-warehouse-override]").forEach(button => button.onclick = async () => {
          const scope = button.dataset.warehouseOverride;
          try { airports[scope] = await api(CARGO_STAFF + "/airport/" + encodeURIComponent(scope)); }
          catch (error) { status(error.message); return; }
          if (!target.isConnected) return;
          proposal = {scope}; section = "airports"; render();
        });
      } catch (error) { if (target.isConnected && ticket === request) target.textContent = error.message; }
    };
    form.onsubmit = event => { event.preventDefault(); load(); };
    form.elements.days.onchange = load;
    form.elements.region.onchange = load;
    load();
  }

  function render() {
    refreshChrome();
    if (section === "overview") overview();
    else if (section === "general" || section === "advanced") fields(section);
    else if (section === "airports") airportOverrides();
    else if (section === "pressure") renderWarehousePressure(panel, snapshot, draft, refreshChrome);
    else if (section === "preview") explorer();
    else if (section === "advice") renderCargoAdvice(panel,snapshot,reviewSuggestion,(origin,destination) => {
      explorerMarket = [origin,destination]; section = "preview"; render();
    });
    else if (section === "integrity") renderCargoIntegrity(panel);
    else finance();
  }
  render();
}

function renderWarehousePressure(panel, snapshot, draft, refreshChrome) {
  const {presets, groups, min_points:minimum, max_points:maximum, max_custom:maxCustom} = snapshot.pressure_profiles;
  const canEdit = snapshot.can_edit;
  const settings = structuredClone(draft.warehouse_pressure_profiles || {default:null, groups:{}, airports:{}, custom:{}});
  const profiles = () => ({...presets, ...settings.custom});
  const options = (selected, inherit) => (inherit ? `<option value="">${inherit}</option>` : "") +
    Object.entries(profiles()).map(([id, row]) =>
      `<option value="${esc(id)}" ${id === selected ? "selected" : ""}>${esc(row.name)}</option>`).join("");
  const mode = snapshot.warehouse_mode;
  const locked = canEdit ? "" : "disabled";
  panel.innerHTML = `<section class="warehouse-pressure"><h3>Warehouse Pressure</h3>
    <p>${mode.experimental ? "The isolated staging experiment is active. These profiles are saved for production soft admission."
      : mode.active ? "Soft admission is active. Saved profiles apply at the next eligible stocking decision."
      : "Hard admission is active. Profiles apply when Soft warehouse capacity and simplified daily demand are enabled."}</p>
    <p class="muted">An airport override takes precedence over its group, the network default, and the legacy fallback.</p>
    <div class="warehouse-pressure-columns">
      <section class="cargo-field"><h4>Curve profiles</h4>
        <div class="row cargo-inline">
          <label>Pressure profile <select aria-label="Pressure profile" data-pressure-profile>${options("legacy")}</select></label>
          ${canEdit ? `<button class="btn ghost small" type="button" data-pressure-create
            ${Object.keys(settings.custom).length >= maxCustom ? "disabled" : ""}>Create custom from profile</button>` : ""}
        </div><div data-pressure-editor></div>
      </section>
      <section class="cargo-field"><h4>Assignments</h4>
        <div class="warehouse-pressure-assignments">
          <label>Network default <select aria-label="Network default" data-pressure-assignment="default" ${locked}>${options(settings.default, "Legacy fallback")}</select></label>
          ${Object.entries(groups).map(([id, label]) =>
            `<label>${esc(label)} <select aria-label="${esc(label)}" data-pressure-assignment="${esc(id)}" ${locked}>${options(settings.groups[id], "Inherit network default")}</select></label>`).join("")}
        </div>
        ${canEdit ? `<form class="row cargo-inline" data-pressure-airport>
          <label>Airport ICAO <input name="airport" required maxlength="4" minlength="4" autocomplete="off" autocapitalize="characters"></label>
          <label>Airport profile <select name="profile">${options(null, "Inherit group or network")}</select></label>
          <button type="submit" class="btn ghost small">Set airport assignment</button>
        </form>` : ""}
        <div data-pressure-overrides></div>
        ${canEdit ? '<button type="button" class="btn ghost small" data-pressure-restore>Restore legacy assignments in draft</button>' : ""}
      </section>
    </div>
    ${canEdit ? `<h4>Inventory preview</h4><p class="muted">Estimates use current inventory and today's visited market ledgers. Strategic allocations, changing inventory and whole-AWB fit can affect actual admissions.</p>
      <form class="row cargo-inline" data-pressure-preview>
        <label>Filter preview airports <input name="airport" type="search" maxlength="80" placeholder="ICAO or name"></label>
        <label class="warehouse-pressure-check"><input name="affected" type="checkbox"> Changed airports only</label>
        <button type="submit" class="btn small">Preview draft</button>
      </form><p role="status" data-pressure-status></p><div data-pressure-results></div>` : ""}
    </section>`;
  const editor = panel.querySelector("[data-pressure-editor]");
  const chooser = panel.querySelector("[data-pressure-profile]");
  const results = panel.querySelector("[data-pressure-results]");
  const status = panel.querySelector("[data-pressure-status]");
  let request = 0;
  function changed() {
    draft.warehouse_pressure_profiles = structuredClone(settings);
    refreshChrome();
    ++request;
    if (results) results.replaceChildren();
    if (status) status.textContent = "";
  }
  function refreshOptions(selected = chooser.value) {
    chooser.innerHTML = options(selected);
    for (const item of panel.querySelectorAll("[data-pressure-assignment]")) {
      const group = item.dataset.pressureAssignment;
      item.innerHTML = group === "default" ? options(settings.default, "Legacy fallback")
        : options(settings.groups[group], "Inherit network default");
    }
    const airportSelect = panel.querySelector("[data-pressure-airport] select");
    if (airportSelect) airportSelect.innerHTML = options(airportSelect.value, "Inherit group or network");
    const create = panel.querySelector("[data-pressure-create]");
    if (create) create.disabled = Object.keys(settings.custom).length >= maxCustom;
  }
  const overrideList = panel.querySelector("[data-pressure-overrides]");
  function drawOverrides() {
    const codes = Object.keys(settings.airports).sort();
    overrideList.innerHTML = codes.length ? `<details open><summary>${codes.length} airport override${codes.length === 1 ? "" : "s"}</summary>
      <ul>${codes.map(code => `<li>${esc(code)} · ${esc(profiles()[settings.airports[code]].name)}
        ${canEdit ? `<button type="button" class="btn ghost small" data-pressure-remove-airport="${esc(code)}"
          aria-label="Remove ${esc(code)} pressure override">Inherit</button>` : ""}</li>`).join("")}</ul></details>` : '<p class="muted">No individual airport overrides.</p>';
  }
  function drawEditor() {
    const id = chooser.value;
    const row = profiles()[id];
    const editable = canEdit && !!settings.custom[id];
    const last = row.curve.length - 1;
    const assigned = [settings.default, ...Object.values(settings.groups), ...Object.values(settings.airports)].includes(id);
    editor.innerHTML = `${editable ? `<label>Custom profile name <input type="text" maxlength="60" data-pressure-name value="${esc(row.name)}"></label>` : ""}
      <figure class="warehouse-pressure-chart"><svg viewBox="0 0 380 162" role="img" aria-label="Generation factor by warehouse occupancy">
        <path d="M40 14V124H354 M40 14H354 M40 69H354" class="warehouse-pressure-grid"/>
        <path d="M165.6 14V124" class="warehouse-pressure-normal"/>
        <polyline data-pressure-line fill="none" stroke="currentColor" stroke-width="2.5" />
        <text x="34" y="18" text-anchor="end">100%</text><text x="34" y="73" text-anchor="end">50%</text>
        <text x="34" y="128" text-anchor="end">0%</text><text x="40" y="142" text-anchor="middle">0%</text>
        <text x="166" y="142" text-anchor="middle">100% modeled</text><text x="354" y="142" text-anchor="end">250%</text>
        <text x="197" y="158" text-anchor="middle">Warehouse occupancy</text>
      </svg><figcaption data-pressure-taper></figcaption></figure>
      <label>Total native admission ceiling (%)
        <input type="number" step="any" min="100" max="250" ${editable ? "" : "readonly"} data-pressure-ceiling value="${row.curve[last][0] ?? ""}">
      </label>
      <div class="warehouse-pressure-points"><span>Occupancy (%)</span><span>Generation (%)</span><span></span>
      ${row.curve.slice(0, last).map(([pct, factor], index) => `
        <input type="number" aria-label="Occupancy breakpoint ${index + 1}" step="any" min="0" max="250"
          ${editable && index ? "" : "readonly"} data-pressure-point="${index}" value="${pct ?? ""}">
        <input type="number" aria-label="Generation breakpoint ${index + 1}" step="any" min="0" max="100"
          ${editable && index ? "" : "readonly"} data-pressure-factor="${index}" value="${factor == null ? "" : Number((factor * 100).toPrecision(14))}">
        ${editable && index && row.curve.length > minimum ? `<button class="btn ghost small" type="button" data-pressure-remove-point="${index}"
          aria-label="Remove breakpoint ${index + 1}">Remove</button>` : "<span></span>"}`).join("")}
      </div>
      <p class="muted">Generation reaches zero at the ceiling. The ceiling is a percentage of normal modeled capacity.</p>
      ${editable ? `<div class="row cargo-inline">
        <button type="button" class="btn ghost small" data-pressure-add ${row.curve.length >= maximum ? "disabled" : ""}>Add breakpoint</button>
        <label>Built-in curve <select data-pressure-template>${Object.entries(presets).map(([key, preset]) =>
          `<option value="${esc(key)}">${esc(preset.name)}</option>`).join("")}</select></label>
        <button type="button" class="btn ghost small" data-pressure-reset>Load preset into custom</button>
        <button type="button" class="btn ghost small" data-pressure-delete ${assigned ? "disabled" : ""}>Remove custom profile</button>
      </div>` : ""}`;
    chart(row.curve);
  }
  function chart(curve) {
    const line = editor.querySelector("[data-pressure-line]");
    const taper = editor.querySelector("[data-pressure-taper]");
    const valid = curve.every(([x,y], index) => Number.isFinite(x) && Number.isFinite(y) && x >= 0 && x <= 250
      && y >= 0 && y <= 1 && (!index || (x > curve[index-1][0] && y <= curve[index-1][1]))
      && (index === curve.length - 1 || y > 0)) && curve.at(-1)[0] > 100;
    line.setAttribute("points", valid ? curve.map(([x,y]) => `${40+x*1.256},${14+(1-y)*110}`).join(" ") : "");
    const first = curve.findIndex(([, factor]) => factor < 1);
    taper.textContent = valid ? `Generation starts to taper above ${pressurePct(curve[first-1][0])} occupancy.`
      : "Enter increasing occupancies and decreasing generation factors to preview the curve.";
  }
  chooser.onchange = drawEditor;
  panel.querySelector("[data-pressure-create]")?.addEventListener("click", () => {
    let count = 1;
    while (settings.custom[`custom-${count}`] ||
        Object.values(settings.custom).some(profile => profile.name.toLowerCase() === `custom pressure ${count}`)) ++count;
    const id = `custom-${count}`;
    settings.custom[id] = {name:`Custom pressure ${count}`, curve:structuredClone(profiles()[chooser.value].curve)};
    changed();
    refreshOptions(id);
    drawEditor();
    editor.querySelector("[data-pressure-name]").focus();
  });
  editor.oninput = event => {
    const input = event.target;
    const row = settings.custom[chooser.value];
    if (!row || !canEdit) return;
    const value = Number.isFinite(input.valueAsNumber) ? input.valueAsNumber : null;
    if (input.hasAttribute("data-pressure-name")) {
      row.name = input.value;
      refreshOptions();
      drawOverrides();
    } else if (input.hasAttribute("data-pressure-ceiling")) row.curve.at(-1)[0] = value;
    else if (input.dataset.pressurePoint != null) row.curve[Number(input.dataset.pressurePoint)][0] = value;
    else if (input.dataset.pressureFactor != null) row.curve[Number(input.dataset.pressureFactor)][1] = value == null ? null : value / 100;
    else return;
    chart(row.curve);
    changed();
  };
  editor.onclick = event => {
    const button = event.target.closest("button");
    const row = settings.custom[chooser.value];
    if (!button || !row || !canEdit) return;
    if (button.hasAttribute("data-pressure-add")) {
      const [lastX, lastY] = row.curve.at(-2), [ceiling] = row.curve.at(-1);
      row.curve.splice(-1, 0, [lastX == null || ceiling == null ? null : (lastX+ceiling)/2,
        lastY == null ? null : lastY/2]);
    } else if (button.dataset.pressureRemovePoint) row.curve.splice(Number(button.dataset.pressureRemovePoint),1);
    else if (button.hasAttribute("data-pressure-reset"))
      row.curve = structuredClone(presets[editor.querySelector("[data-pressure-template]").value].curve);
    else if (button.hasAttribute("data-pressure-delete")) {
      delete settings.custom[chooser.value];
      refreshOptions("legacy");
    } else return;
    changed();
    drawEditor();
  };
  for (const control of panel.querySelectorAll("[data-pressure-assignment]")) control.onchange = () => {
    const group = control.dataset.pressureAssignment;
    if (group === "default") settings.default = control.value || null;
    else if (control.value) settings.groups[group] = control.value;
    else delete settings.groups[group];
    changed();
    drawEditor();
  };
  panel.querySelector("[data-pressure-restore]")?.addEventListener("click", () => {
    Object.assign(settings, {default:null, groups:{}, airports:{}});
    changed();
    refreshOptions("legacy");
    drawEditor();
    drawOverrides();
  });
  panel.querySelector("[data-pressure-airport]")?.addEventListener("submit", async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const code = form.elements.airport.value.trim().toUpperCase();
    const profile = form.elements.profile.value;
    try {
      await api(CARGO_STAFF + "/airport/" + encodeURIComponent(code));
      if (!form.isConnected) return;
      if (profile && !profiles()[profile]) return;
      if (profile) settings.airports[code] = profile;
      else delete settings.airports[code];
      changed();
      drawOverrides();
      drawEditor();
      status.textContent = `${code} assignment updated in the draft.`;
    } catch (error) { if (form.isConnected) status.textContent = error.message; }
  });
  overrideList.onclick = event => {
    const code = event.target.closest("[data-pressure-remove-airport]")?.dataset.pressureRemoveAirport;
    if (!code || !canEdit) return;
    delete settings.airports[code];
    changed();
    drawOverrides();
    drawEditor();
  };
  drawEditor();
  drawOverrides();
  const form = panel.querySelector("[data-pressure-preview]");
  if (!form) return;
  async function preview(page) {
    const attempt = ++request;
    status.textContent = "Reading warehouse inventory…";
    results.replaceChildren();
    try {
      const data = await api(CARGO_STAFF + "/warehouse-pressure/preview", {method:"POST", body:{
        revision:snapshot.revision, profiles:settings, page, airport:form.elements.airport.value,
        affected_only:form.elements.affected.checked}});
      if (!form.isConnected || attempt !== request) return;
      status.textContent = `Estimate · ${data.affected} of ${data.stations} airports affected · ${data.total} matching${data.active_production ? "" : " · Proposed soft admission requires feature activation"}`;
      const limits = row => `${esc(pressureLabel(row.profile))}<br>Generation ${row.factor == null ? "—" : pressurePct(row.factor*100)}
        · ${pressurePct(row.ceiling_pct)} total ceiling (${cargoLb(row.ceiling_lbs)})<br>${cargoLb(row.overflow_lbs)} additional overflow
        · ${cargoLb(row.headroom_lbs)} headroom`;
      results.innerHTML = cargoTable(["Airport", "Current", "Proposed", "Remaining ordinary allowance"],
        data.rows.map(row => [`${esc(row.icao)}<br>${cargoLb(row.capacity_lbs)} modeled<br>${cargoLb(row.admission_used_lbs)} counted`,
        limits(row.current), limits(row.proposed), row.change_lbs == null ? "No visited market ledger"
          : `${cargoLb(row.current.remaining_lbs)} → ${cargoLb(row.proposed.remaining_lbs)}<br>${row.change_lbs > 0 ? "+" : ""}${cargoLb(row.change_lbs)}`]))
        + (data.pages > 1 ? `<div class="row cargo-inline"><button type="button" class="btn ghost small" data-pressure-page="-1"
          ${data.page === 1 ? "disabled" : ""}>Previous</button><span>Page ${data.page} of ${data.pages}</span>
          <button type="button" class="btn ghost small" data-pressure-page="1" ${data.page === data.pages ? "disabled" : ""}>Next</button></div>` : "");
      results.querySelectorAll("[data-pressure-page]").forEach(button => {
        button.onclick = () => preview(data.page + Number(button.dataset.pressurePage));
      });
    } catch (error) { if (form.isConnected && attempt === request) status.textContent = error.message; }
  }
  form.onsubmit = event => {
    event.preventDefault();
    preview(1);
  };
}

async function renderCargoIntegrity(panel) {
  const endpoint = CARGO_STAFF + "/integrity";
  const section = document.createElement("section");
  panel.replaceChildren(section);
  const classes = ["Repairable","Incomplete","Conflicting","Protected","Historical"];
  section.innerHTML = `<h3>Cargo Integrity</h3>
    <form class="row staff-filters" data-integrity-filters>
      <label>Search AWB or station <input type="search" name="q"></label>
      <label>Station <input name="station" maxlength="4" size="5"></label>
      <label>Classification <select name="classification"><option value="">All findings</option>
        ${classes.map(value => `<option>${value}</option>`).join("")}</select></label>
      <label>Source <select name="source"><option value="">All sources</option></select></label>
      <label>Sort <select name="sort"><option value="awb">AWB</option><option value="station">Station</option>
        <option value="source">Cargo source</option><option value="classification">Classification</option>
        <option value="weight">Heaviest freight</option></select></label>
      <button type="submit" class="btn small">Filter</button>
      <details><summary>More filters</summary>
        <label>Finding <select name="finding"><option value="">All findings</option></select></label>
        <label>Minimum weight (lb) <input type="number" min="0" name="min_weight"></label>
        <label>Maximum weight (lb) <input type="number" min="0" name="max_weight"></label>
        <label>Evidence from <input type="date" name="from_at"></label>
        <label>Evidence through <input type="date" name="to_at"></label>
      </details>
    </form>
    <p class="muted" data-integrity-summary></p>
    <div class="row">
      <button type="button" class="btn small" data-integrity-scan disabled>Run audit</button>
      <a class="btn ghost small" data-integrity-export>Export findings CSV</a>
    </div>
    <p role="status" data-integrity-status></p>
    <details data-classification-review hidden><summary>Historical handling review by station</summary>
      <form class="staff-filters">
        <label>Station ICAO <input name="station" maxlength="4" pattern="[A-Za-z0-9]{4}" required></label>
        <button class="btn small">Review handling evidence</button>
      </form>
      <p role="status" data-classification-status></p><div data-classification-results></div>
    </details>
    <div data-integrity-results></div>
    <div data-integrity-repair></div>
    <div data-integrity-bulk></div>
    <div class="row" aria-label="Finding pages">
      <button type="button" class="btn ghost small" data-integrity-prev disabled>Previous</button>
      <span data-integrity-page></span>
      <button type="button" class="btn ghost small" data-integrity-next disabled>Next</button>
    </div>`;
  const get = selector => section.querySelector(selector);
  const form = get("[data-integrity-filters]"), scan = get("[data-integrity-scan]");
  const previous = get("[data-integrity-prev]"), next = get("[data-integrity-next]");
  const status = get("[data-integrity-status]");
  const classification = get("[data-classification-review]");
  const stationForm = classification.querySelector("form");
  const classificationStatus = get("[data-classification-status]"), classificationResults = get("[data-classification-results]");
  let classificationRequest = 0;
  async function loadClassification(station, page = 1) {
    const requested = ++classificationRequest;
    classificationStatus.textContent = `Reading retained evidence at ${station}…`;
    classificationResults.replaceChildren();
    try {
      const result = await api(endpoint + "/classification?" + new URLSearchParams({station, page}));
      if (!section.isConnected || requested !== classificationRequest) return;
      classificationStatus.textContent = `${result.station} · ${fmt(result.awbs)} potentially affected AWBs · ${cargoLb(result.pounds)}`;
      classificationResults.innerHTML = cargoTable(
        ["Commodity", "Recorded handling", "Packaging", "Custody", "Restriction evidence", "AWBs / weight", "Disposition"],
        result.rows.map(row => [
          esc(`${row.commodity} · ${row.profile} · ${row.version}`), esc(row.codes.join(", ") || "Unrecorded"), esc(row.packaging.join(", ")),
          esc(row.custody), esc([row.classification, row.policy_version, row.evidence, ...row.reasons].join(" · ")),
          `${fmt(row.awbs)} · ${cargoLb(row.pounds)}`, esc(row.disposition)
        ])) + (result.pages > 1 ? `<div class="staff-table-pages">
        <button type="button" class="btn ghost small" data-classification-page="${result.page - 1}" ${result.page === 1 ? "disabled" : ""}>Previous</button>
        <span>Page ${result.page} of ${result.pages}</span>
        <button type="button" class="btn ghost small" data-classification-page="${result.page + 1}" ${result.page === result.pages ? "disabled" : ""}>Next</button>
      </div>` : "");
      classificationResults.querySelectorAll("[data-classification-page]").forEach(button => {
        button.onclick = () => loadClassification(station, Number(button.dataset.classificationPage));
      });
    } catch (error) {
      if (section.isConnected && requested === classificationRequest) classificationStatus.textContent = error.message;
    }
  }
  stationForm.onsubmit = event => {
    event.preventDefault();
    loadClassification(stationForm.elements.station.value.toUpperCase());
  };
  let page = 1, confirmation, filters = new URLSearchParams(), revision = 0;
  let bulk;
  const picked = new Set();
  const load = async () => {
    const requestRevision = ++revision;
    try {
      const data = await api(endpoint + "?" + new URLSearchParams({...Object.fromEntries(filters), page}));
      if (!section.isConnected || requestRevision !== revision) return;
      confirmation = data.confirmation;
      scan.disabled = !confirmation;
      classification.hidden = !confirmation;
      const summary = data.summary;
      get("[data-integrity-summary]").textContent = summary
        ? `Last completed audit ${cargoClock(summary.completed_at)} · ${fmt(summary.examined)} AWBs examined · ${fmt(summary.affected)} affected`
        : "No completed audit.";
      const chosen = form.elements.source.value;
      form.elements.source.replaceChildren(new Option("All sources", ""),
        ...Object.keys(summary?.sources || {}).sort().map(source => new Option(source, source)));
      form.elements.source.value = chosen;
      const finding = form.elements.finding.value;
      form.elements.finding.replaceChildren(new Option("All findings", ""),
        ...Object.keys(summary?.discrepancies || {}).sort().map(code => new Option(code.replaceAll("_", " "), code)));
      form.elements.finding.value = finding;
      get("[data-integrity-results]").innerHTML = cargoTable(
        [...(data.can_repair ? ["Verify"] : []), "AWB", "Station", "Cargo source", "Weight", "Classification", "Findings", "Next action",
         ...(data.financial_access ? ["Commercial disposition", "Recognized revenue"] : [])],
        data.findings.map(row => [...(data.can_repair ? [
          `<input type="checkbox" data-verify-awb="${esc(row.shipment_id)}" aria-label="Verify ${esc(row.awb)}"
            ${picked.has(row.shipment_id) ? "checked" : ""}>`] : []), /^[a-f0-9]{32}$/.test(row.shipment_id)
          ? `<button type="button" class="linkish mono" data-shipment="${esc(row.shipment_id)}" aria-expanded="false">${esc(row.awb)}</button>`
          : esc(row.awb), esc(row.station), esc(row.source), cargoLb(row.gross_weight_lbs),
          esc(row.classification), renderEvidence(row), esc(row.action), ...(data.financial_access ? [esc([
            CARGO_COMMERCIAL_STATUS[row.commercial_disposition] || row.commercial_disposition,
            ottoRevenueReasons[row.commercial_movement]].filter(Boolean).join(" · ") || "—"),
            row.recognized_cents == null ? "Unavailable" : cargoMoney(row.recognized_cents / 100)] : [])]));
      section.querySelectorAll("[data-shipment]").forEach(button => button.onclick = async () => {
        const row = button.closest("tr");
        row.dataset.cargoId = button.dataset.shipment;
        await toggleCargoHistory(row);
        button.setAttribute("aria-expanded", row.getAttribute("aria-expanded"));
      });
      if (data.can_repair && !bulk) {
        wireRepair();
        bulk = cargoBulkReconciliation(get("[data-integrity-bulk]"), endpoint + "/bulk",
          () => confirmation, () => Object.fromEntries(filters), picked);
      }
      section.querySelectorAll("[data-verify-awb]").forEach(input => input.onchange = () => {
        if (input.checked) picked.add(input.dataset.verifyAwb);
        else picked.delete(input.dataset.verifyAwb);
        bulk?.selection();
      });
      page = data.page;
      get("[data-integrity-page]").textContent = `Page ${page} of ${data.pages} · ${fmt(data.count)} findings`;
      previous.disabled = page <= 1;
      next.disabled = page >= data.pages;
      get("[data-integrity-export]").href = endpoint + "?" + new URLSearchParams({...Object.fromEntries(filters), format:"csv"});
    } catch (error) {
      if (requestRevision === revision) status.textContent = error.message;
    }
  };
  const label = value => esc(String(value ?? "—").replaceAll("_", " "));
  function renderEvidence(row) {
    const findings = Object.keys(row.findings).map(label).join(", ");
    const movements = (row.events || []).map(event => `<li>${label(event.event_type)} · ${esc(cargoClock(event.event_time))} ·
      ${esc([event.from_station,event.to_station].filter(Boolean).join(" → "))}</li>`).join("");
    const archives = (row.archives || []).map(record => `<li>${esc(record.source)} · ${esc(cargoClock(record.at))} ·
      ${esc(record.status)} · ${(record.checks || []).map(label).join(", ")}</li>`).join("");
    return `<details><summary>${findings || "Restricted finding"}</summary>
      <p>${label(row.status)} · ${label(row.custody?.category)}</p>
      ${row.custody?.recovery ? `<p>Verified recovery available · ${label(row.custody.recovery)}</p>` : ""}
      ${movements || archives ? `<ul>${movements}${archives}</ul>` : ""}</details>`;
  }
  const quantities = values => Object.entries(values || {}).map(([key,value]) =>
    label(key) + " " + label(typeof value === "object" && value !== null ? JSON.stringify(value) : value)).join(" · ") || "—";
  function wireRepair() {
    const box = get("[data-integrity-repair]");
    box.innerHTML = `<details><summary>Review a repair or reversal</summary>
      <form class="row">
        <label>AWBs (up to 25, separated by spaces or commas) <input name="awbs"></label>
        <label>Original operation ID for a reversal <input name="reverse"></label>
        <button type="submit" class="btn small">Preview</button>
      </form><div data-comparison></div><p role="status" data-repair-result></p></details>
      <details data-repair-history><summary>Administrative repair history</summary><div data-history-results></div></details>`;
    const review = box.querySelector("form");
    const comparison = box.querySelector("[data-comparison]");
    const result = box.querySelector("[data-repair-result]");
    const repair = body => api(endpoint + "/repair", {method:"POST",
      headers:{"Content-Type":"application/json", "X-Cargo-Confirmation":confirmation}, body});
    const history = box.querySelector("[data-repair-history]");
    const historyResults = history.querySelector("[data-history-results]");
    async function loadHistory(pageNumber = 1) {
      try {
        const data = await api(endpoint + "/history?page=" + pageNumber);
        historyResults.innerHTML = data.history.length ? cargoTable(["Recorded", "Administrator", "Operation", "Reason", "Changes"],
          data.history.map(row => [esc(cargoClock(row.recorded_at)), esc(row.actor), esc(row.operation),
            esc(row.reason || "—"), `<details><summary>${row.changes.length} AWBs</summary><ul>${row.changes.map(change =>
              `<li>${esc(change.awb)} · ${quantities(change.before)} → ${quantities(change.after)}</li>`).join("")}</ul></details>`]))
          : "<p>No recorded repairs.</p>";
        if (data.pages > 1) {
          const controls = document.createElement("div");
          controls.className = "row";
          controls.innerHTML = `<button type="button" class="btn ghost small" ${data.page <= 1 ? "disabled" : ""}>Previous</button>
            <span>Page ${data.page} of ${data.pages}</span>
            <button type="button" class="btn ghost small" ${data.page >= data.pages ? "disabled" : ""}>Next</button>`;
          historyResults.append(controls);
          const [previousPage, nextPage] = controls.querySelectorAll("button");
          previousPage.onclick = () => loadHistory(data.page - 1);
          nextPage.onclick = () => loadHistory(data.page + 1);
        }
      } catch (error) {
        historyResults.textContent = error.message;
      }
    }
    history.ontoggle = () => { if (history.open) loadHistory(); };
    review.onsubmit = async event => {
      event.preventDefault();
      const button = review.querySelector("button");
      button.disabled = true;
      comparison.replaceChildren();
      result.textContent = "";
      const reverse = review.elements.reverse.value.trim();
      try {
        const data = await repair(reverse ? {reverse} : {awbs:review.elements.awbs.value.trim().split(/[\s,]+/)});
        comparison.innerHTML = cargoTable(["AWB", "Before", "Proposed", "Review"], data.comparison.map(row =>
          [esc(row.awb), quantities(row.before), quantities(row.after), label(row.recovery || row.action || row.classification)]));
        if (data.preview) {
          const approval = document.createElement("form");
          approval.className = "row";
          approval.innerHTML = `<label>Administrative reason <input name="reason" required maxlength="240"></label>
            <button type="submit" class="btn small">${reverse ? "Confirm reversal" : "Confirm repair"}</button>`;
          comparison.append(approval);
          const approve = approval.querySelector("button");
          const operation = data.operation;
          approval.onsubmit = async event => {
            event.preventDefault();
            approve.disabled = true;
            button.disabled = true;
            try {
              await repair({apply:true, confirmed:true, reason:approval.elements.reason.value,
                operation, approved:data.comparison, preview:data.preview, ...(reverse ? {reverse} : {})});
              comparison.replaceChildren();
              if (history.open) loadHistory();
              result.textContent = `Recorded operation ${operation}. Run the audit to refresh the findings.`;
            } catch (error) {
              result.textContent = error.message;
              approve.disabled = false;
            } finally {
              button.disabled = false;
            }
          };
        }
      } catch (error) {
        result.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    };
  }
  form.onsubmit = event => {
    event.preventDefault();
    filters = new URLSearchParams(new FormData(form));
    for (const field of ["from_at", "to_at"]) {
      const date = filters.get(field);
      if (date) filters.set(field, Date.parse(date) / 1000 + (field === "to_at" ? 86399.999 : 0));
    }
    page = 1;
    load();
  };
  previous.onclick = () => { page -= 1; load(); };
  next.onclick = () => { page += 1; load(); };
  scan.onclick = async () => {
    scan.disabled = true;
    status.textContent = "Auditing warehouse manifests and retained commercial records…";
    try {
      await api(endpoint + "/scan", {method:"POST", headers:{"X-Cargo-Confirmation": confirmation}});
      status.textContent = "Audit completed.";
      page = 1;
      await load();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      scan.disabled = !confirmation;
    }
  };
  await load();
}

function cargoBulkReconciliation(host, endpoint, confirmation, filters, picked) {
  const outcomes = {A:"Verified withdrawal", B:"Verified restoration", C:"Verified completed-operation reconciliation",
    D:"Already reconciled", E:"Protected", F:"Insufficient evidence", G:"Administrative Legacy Withdrawal"};
  host.innerHTML = `<details data-bulk-tools><summary>Bulk Reconciliation</summary>
    <p class="muted">Verification checks each AWB against current records. Run the audit first to refresh finding selections.
      Completed flights with unresolved custody require separate review.</p>
    <div class="row">
      <button type="button" data-verify="selected" class="btn small"></button>
      <button type="button" data-verify="filtered" class="btn small">Verify all matching findings</button>
      <button type="button" data-verify="orphans" class="btn small">Verify orphaned bookings</button>
      <button type="button" data-verify="legacy" class="btn small">Verify legacy withdrawal candidates</button>
    </div>
    <p role="status" data-bulk-message></p>
    <div data-bulk-operation></div>
    <details data-bulk-history><summary>Bulk reconciliation history</summary><div data-bulk-history-results></div></details>
    </details>`;
  const view = host.querySelector("[data-bulk-operation]");
  const message = host.querySelector("[data-bulk-message]");
  const tools = host.querySelector("[data-bulk-tools]");
  const history = host.querySelector("[data-bulk-history]");
  const verifyButton = host.querySelector('[data-verify="selected"]');
  const chosen = new Map();
  let operation, resultPage = 1, outcomeFilter = "", statusFilter = "";
  let busy = false, processing = false, pause = false, cancelAfterBatch = false;
  const json = value => esc(JSON.stringify(value ?? {}, null, 2));
  const pounds = value => cargoLb(Math.round(value || 0));
  const send = (path, body) => api(endpoint + path, {method:"POST",
    headers:{"Content-Type":"application/json", "X-Cargo-Confirmation":confirmation()}, body});
  function selection() {
    verifyButton.textContent = `Verify selected findings (${fmt(picked.size)})`;
    verifyButton.disabled = busy || !picked.size;
  }
  async function attempt(work) {
    if (busy) return;
    busy = true;
    host.querySelectorAll("[data-verify]").forEach(button => button.disabled = true);
    message.textContent = "";
    try {
      await work();
    } catch (error) {
      message.textContent = error.message;
    } finally {
      busy = false;
      host.querySelectorAll("[data-verify]").forEach(button => button.disabled = false);
      selection();
    }
  }
  const load = async () => {
    const query = new URLSearchParams({page:resultPage, outcome:outcomeFilter, status:statusFilter});
    const data = await api(endpoint + "/" + operation + "?" + query);
    resultPage = data.page;
    draw(data);
    return data;
  };
  function draw(data) {
    const actions = data.may_modify && data.state === "verified";
    const running = data.may_modify && data.state === "approved";
    const review = data.preview;
    const administrative = review?.outcome === "G";
    const counts = data.counts;
    const outcomeOptions = Object.entries(outcomes).map(([code, name]) => `<option value="${code}"
      ${code === outcomeFilter ? "selected" : ""}>${esc(name)}</option>`).join("");
    view.innerHTML = `<h4>Verification and recovery</h4>
      <p>${fmt(data.examined)} examined · ${fmt((data.outcomes.A?.count || 0) + (data.outcomes.B?.count || 0))} verified eligible ·
        ${data.outcomes.G ? `${fmt(data.outcomes.G.count)} eligible for administrative withdrawal ·` : ""}
        ${fmt(data.outcomes.E?.count || 0)} protected · ${fmt(data.outcomes.F?.count || 0)} require review ·
        ${fmt(data.outcomes.D?.count || 0)} already reconciled</p>
      ${cargoTable(["Recommended outcome", "AWBs", "Gross weight"], Object.entries(data.outcomes).map(([code, part]) =>
        [esc(outcomes[code]), fmt(part.count), pounds(part.weight_lbs)]))}
      <p>${esc(data.state)} · ${fmt(data.approved)} approved · ${fmt(data.processed)} processed ·
        ${fmt(counts.applied || 0)} reconciled · ${fmt(counts.skipped || 0)} skipped ·
        ${fmt(counts.queued || 0)} remaining · ${pounds(data.weight_reconciled_lbs)} reconciled
        ${counts.cancelled ? ` · ${fmt(counts.cancelled)} cancelled` : ""}</p>
      ${counts.applied ? `<p>${fmt(data.applied_outcomes.A || 0)} provisional AWBs withdrawn ·
        ${fmt(data.applied_outcomes.B || 0)} reservations or claims restored
        ${data.applied_outcomes.G ? ` · ${fmt(data.applied_outcomes.G)} administratively withdrawn` : ""}</p>` : ""}
      ${data.reason ? `<p>Administrative reason ${esc(data.reason)}</p>` : ""}
      <a class="btn ghost small" href="${endpoint}/${data.id}?format=csv">Export reconciliation CSV</a>
      ${data.may_modify && ["verified", "approved", "building"].includes(data.state) ?
        '<button type="button" class="btn ghost small" data-bulk-cancel>Cancel remaining work</button>' : ""}
      ${running ? '<button type="button" class="btn small" data-bulk-run>Process approved AWBs</button><button type="button" class="btn ghost small" data-bulk-pause hidden>Pause after current batch</button>' : ""}
      ${Object.keys(data.actual_changes).length ? `<details><summary>Committed warehouse changes</summary>${cargoTable(
        ["Station", "Physical change (lb)", "Available change (lb)", "Admission weight change (lb)", "Reserved change (lb)"],
        Object.entries(data.actual_changes).map(([code, change]) => [esc(code), fmt(change.physical_lbs || 0),
          fmt(change.available_lbs || 0), fmt(change.admission_used_lbs || 0), fmt(change.reserved_lbs || 0)]))}</details>` : ""}
      ${actions ? `<form class="row" data-bulk-preview>
        <label>Recovery action <select name="outcome"><option value="A">Withdraw verified provisional cargo</option>
          <option value="B">Restore verified reservations or claims</option>
          ${data.outcomes.G ? '<option value="G" selected>Administrative Legacy Withdrawal</option>' : ""}</select></label>
        <label>Eligible AWBs <select name="selection"><option value="all">All eligible for this action</option>
          <option value="stations">Eligible at selected stations</option><option value="selected">Individually selected</option></select></label>
        <label>Station codes <input name="stations" placeholder="LIMC HAAB"></label>
        <button type="submit" class="btn small">Preview bulk reconciliation</button></form>` : ""}
      ${review ? `<details ${actions ? "open" : ""}><summary>Reviewed recovery group</summary>
        <p>${administrative ? "Administratively withdraw" : review.outcome === "A" ? "Withdraw" : "Restore"}
          ${fmt(review.count)} ${administrative ? "eligible legacy AWBs" : "independently verified AWBs"},
          totaling ${pounds(review.weight_lbs)}, across ${fmt(review.stations.length)} stations.</p>
        ${administrative ? "<p>Historical cancellation may be unrecorded. This decision records an administrative withdrawal.</p>" : ""}
        <p>${esc(review.financial_impact)} ${esc(review.warning)}</p>
        ${cargoTable(["Station", "Physical lb before → after", "Available lb before → after", "Reserved lb before → after",
          "Admission headroom lb before → after"], review.stations.map(row => [esc(row.station),
          ...["physical_lbs", "available_lbs", "reserved_lbs", "admission_headroom_lbs"].map(key =>
            `${fmt(Math.round(row.before[key]))} → ${fmt(Math.round(row.after[key]))}`)]))}
        ${actions ? `<form class="row" data-bulk-confirm><label>Administrative reason <input name="reason" required maxlength="240"></label>
          ${administrative ? '<label><input type="checkbox" name="acknowledged" required> I acknowledge that historical cancellation evidence may be unavailable</label>' : ""}
          <label><input type="checkbox" required> Approve this exact recovery group</label>
          <button type="submit" class="btn small">Confirm ${administrative ? "administrative withdrawal" :
            review.outcome === "A" ? "withdrawal" : "restoration"}</button></form>
          <p class="muted">Preview expires ${esc(cargoClock(data.expires_at))}.</p>` : ""}</details>` : ""}
      <div class="row"><label>Recommended action <select data-bulk-outcome><option value="">All outcomes</option>${outcomeOptions}</select></label>
        <label>Verification status <select data-bulk-status><option value="">All statuses</option>
          ${["verified", "queued", "applied", "skipped", "cancelled"].map(value =>
            `<option ${value === statusFilter ? "selected" : ""}>${value}</option>`).join("")}</select></label></div>
      ${cargoTable(["Select", "AWB", "Station", "Cargo source", "Weight", "Outcome", "Status", "Evidence"],
        data.records.map(row => [actions && ["A","B","G"].includes(row.outcome)
          ? `<input type="checkbox" data-bulk-pick="${row.ordinal}" data-outcome="${row.outcome}" aria-label="Select ${esc(row.awb)}"
              ${chosen.has(row.ordinal) ? "checked" : ""}>` : "—",
          esc(row.awb), esc(row.station), esc(row.evidence.source || "—"), pounds(row.lbs), esc(outcomes[row.outcome]),
          esc(row.status), `<details><summary>${esc(row.result?.reason || row.evidence.review)}</summary>
            <pre>${json(row.result || row.evidence)}</pre></details>`]))}
      <div class="row"><button type="button" class="btn ghost small" data-bulk-prev ${data.page <= 1 ? "disabled" : ""}>Previous</button>
        <span>Verification page ${data.page} of ${data.pages}</span>
        <button type="button" class="btn ghost small" data-bulk-next ${data.page >= data.pages ? "disabled" : ""}>Next</button></div>`;
    for (const input of view.querySelectorAll("[data-bulk-pick]")) input.onchange = () => {
      const ordinal = Number(input.dataset.bulkPick);
      if (input.checked) chosen.set(ordinal, input.dataset.outcome);
      else chosen.delete(ordinal);
    };
    const on = (selector, event, fn) => view.querySelector(selector)?.addEventListener(event, fn);
    on("[data-bulk-prev]", "click", () => attempt(async () => { resultPage -= 1; await load(); }));
    on("[data-bulk-next]", "click", () => attempt(async () => { resultPage += 1; await load(); }));
    on("[data-bulk-outcome]", "change", event => attempt(async () => { outcomeFilter = event.target.value; resultPage = 1; await load(); }));
    on("[data-bulk-status]", "change", event => attempt(async () => { statusFilter = event.target.value; resultPage = 1; await load(); }));
    on("[data-bulk-preview]", "submit", event => {
      event.preventDefault();
      attempt(async () => {
        const form = event.target;
        const outcome = form.elements.outcome.value;
        const body = {outcome};
        if (form.elements.selection.value === "selected") body.ordinals = [...chosen].filter(([, code]) => code === outcome).map(([ordinal]) => ordinal);
        if (form.elements.selection.value === "stations") {
          body.stations = form.elements.stations.value.trim().toUpperCase().split(/[\s,]+/).filter(Boolean);
          if (!body.stations.length) throw new Error("Enter at least one station.");
        }
        await send("/" + operation + "/preview", body);
        await load();
      });
    });
    on("[data-bulk-confirm]", "submit", event => {
      event.preventDefault();
      attempt(async () => {
        await send("/" + operation + "/approve", {token:review.token, reason:event.target.elements.reason.value,
          confirmed:true, acknowledged:event.target.elements.acknowledged?.checked === true});
        await load();
      });
    });
    on("[data-bulk-cancel]", "click", () => {
      if (!window.confirm("Cancel remaining work? Committed batches remain in effect.")) return;
      if (processing) {
        pause = true;
        cancelAfterBatch = true;
        return;
      }
      attempt(async () => {
        await send("/" + operation + "/cancel", {});
        await load();
      });
    });
    on("[data-bulk-run]", "click", () => attempt(async () => {
      pause = false;
      cancelAfterBatch = false;
      processing = true;
      try {
        let processed = data.processed;
        while (host.isConnected && tools.open && !pause) {
          view.querySelector("[data-bulk-pause]").hidden = false;
          view.querySelector("[data-bulk-run]").disabled = true;
          const progress = await send("/" + operation + "/step", {processed});
          processed = progress.processed;
          message.textContent = `${fmt(processed)} of ${fmt(data.approved)} approved AWBs processed.`;
          if (progress.state !== "approved") break;
          // Let ACARS, stocking and Otto writers acquire SQLite between repair batches.
          await new Promise(resolve => setTimeout(resolve, 75));
        }
      } finally {
        processing = false;
        if (cancelAfterBatch) await send("/" + operation + "/cancel", {});
        if (host.isConnected) await load();
      }
    }));
    on("[data-bulk-pause]", "click", () => { pause = true; });
  }
  async function openOperation(id) {
    operation = id;
    chosen.clear();
    resultPage = 1;
    outcomeFilter = statusFilter = "";
    await load();
  }
  for (const button of host.querySelectorAll("[data-verify]")) button.onclick = () => attempt(async () => {
    message.textContent = "Verifying booking, custody and movement evidence…";
    const response = await send("/verify", {mode:button.dataset.verify, ids:[...picked], filters:filters()});
    await openOperation(response.operation);
    message.textContent = "Verification completed.";
  });
  async function loadHistory(page = 1) {
    const box = history.querySelector("[data-bulk-history-results]");
    try {
      const data = await api(endpoint + "?page=" + page);
      box.innerHTML = data.history.length ? cargoTable(["Recorded", "Administrator", "Status", "Reason", "Review"], data.history.map(row =>
        [esc(cargoClock(row.created_at)), esc(row.actor), esc(row.state), esc(row.reason || "—"),
          `<button type="button" class="btn ghost small" data-open-bulk="${row.id}">Open operation</button>`])) : "<p>No bulk operations recorded.</p>";
      box.querySelectorAll("[data-open-bulk]").forEach(button => button.onclick = () => attempt(() => openOperation(button.dataset.openBulk)));
      if (data.pages > 1) {
        const nav = document.createElement("div");
        nav.className = "row";
        nav.innerHTML = `<button type="button" class="btn ghost small" ${data.page <= 1 ? "disabled" : ""}>Previous</button>
          <span>Page ${data.page} of ${data.pages}</span>
          <button type="button" class="btn ghost small" ${data.page >= data.pages ? "disabled" : ""}>Next</button>`;
        box.append(nav);
        const [previous, next] = nav.querySelectorAll("button");
        previous.onclick = () => loadHistory(data.page - 1);
        next.onclick = () => loadHistory(data.page + 1);
      }
    } catch (error) {
      box.textContent = error.message;
    }
  }
  history.ontoggle = () => { if (history.open) loadHistory(); };
  selection();
  return {selection};
}

function cargoStationInventory(host, code, snapshot, {actions, onComplete} = {}) {
  const buttons = `<button type="button" class="btn small" data-station-stock ${code ? "" : "disabled"}>Stock Station</button>
    <button type="button" class="btn ghost small" data-station-clear ${code ? "" : "disabled"}>Clear Station Inventory</button>`;
  const panels = `<div data-station-summary></div><div data-station-operation></div><div data-station-result aria-live="polite"></div>`;
  if (actions) {
    actions.innerHTML = buttons;
    host.innerHTML = code ? panels : "";
  } else {
    host.innerHTML = `<details class="cargo-export-editor" data-station-tools>
    <summary><strong>Station Inventory Management</strong></summary>
    ${snapshot.modes.unified ? `<p class="muted">These actions use saved settings for ${esc(code)}.</p>
      <div class="row cargo-inline">${buttons}</div>${panels}`
      : '<p class="muted">Station inventory management requires Unified Persistent Cargo.</p>'}
    </details>`;
  }
  if (!code || !snapshot?.modes.unified) return;
  const section = host.querySelector("details");
  const summary = host.querySelector("[data-station-summary]");
  const operation = host.querySelector("[data-station-operation]");
  const result = host.querySelector("[data-station-result]");
  const stock = (actions || host).querySelector("[data-station-stock]");
  const clear = (actions || host).querySelector("[data-station-clear]");
  const endpoint = CARGO_STAFF + "/airport/" + encodeURIComponent(code) + "/inventory";
  const amounts = row => `${fmt(row.awbs)} ${row.awbs === 1 ? "AWB" : "AWBs"} · ${cargoLb(Math.round(row.lbs))}`;
  const position = row => `${cargoLb(Math.round(row.physical_lbs))} on hand · ${cargoPct(row.occupancy_pct)} occupied
    · ${cargoLb(row.soft_admission_headroom_lbs ?? row.admission_headroom_lbs)} admission headroom`;
  const regions = weights => Object.entries(weights).map(([region, pounds]) =>
    `${esc(snapshot.regions[region] || region)} ${cargoLb(Math.round(pounds))}`).join(" · ");
  const post = body => api(endpoint, {method:"POST",
    headers:{"Content-Type":"application/json", "X-Cargo-Confirmation":snapshot.confirmation}, body});
  let pending = false;
  let loaded = false;
  let custodyCategory = "available", custodyPage = 1;
  async function refresh() {
    summary.innerHTML = '<p class="muted">Reading station custody…</p>';
    stock.disabled = clear.disabled = true;
    try {
      const data = await api(`${endpoint}?${new URLSearchParams({category:custodyCategory, page:custodyPage})}`);
      if (!summary.isConnected) return;
      summary.innerHTML = `<p>${position(data)} · ${cargoLb(data.capacity_lbs)} normal modeled capacity
        · ${cargoLb(data.soft_admission_lbs ?? data.admission_lbs)} native ceiling (${cargoPct(data.soft_admission_pct ?? data.admission_pct)})
        · ${cargoLb(data.admission_used_lbs)} counted for admission</p>
        ${data.warehouse_pressure_factor == null ? "" : `<p>${esc(pressureLabel(data.pressure_profile))}
          · ${pressurePct(100 * data.warehouse_pressure_factor)} generation factor · ${cargoLb(data.soft_admission_lbs - data.capacity_lbs)} additional overflow
          · ${cargoLb(data.contracted_overflow_used_lbs)} overflow filled · ${cargoLb(data.contracted_overflow_headroom_lbs)} overflow headroom</p>`}
        <p>Local eligible ${amounts(data.eligible_local)} · Eligible transfers ${amounts(data.eligible_transfer)}
        · Protected ${amounts(data.protected)}</p>
        <p>Saved strategic source ${data.strategic.enabled ? "enabled" : "disabled"} ·
          ${cargoLb(data.strategic.target_lbs_day)}/day</p>
        <label class="cargo-custody-filter">Inventory category <select data-custody-category>${Object.entries(data.custody.categories).map(([key, group]) =>
          `<option value="${esc(key)}" ${key === data.custody.category ? "selected" : ""}>${esc(group.label)} · ${amounts(group)}</option>`).join("")}</select></label>
        <p class="muted">${cargoLb(data.custody.categories[data.custody.category].physical_lbs)} in this category counts toward physical occupancy.</p>
        ${data.custody.rows.length ? `<div class="cgo-table-wrap"><table class="ops-table"><thead><tr><th>Air waybill</th><th>Commercial journey</th><th>Gross weight</th><th>Custody</th></tr></thead><tbody>${data.custody.rows.map(awb =>
          `<tr><td>${trackAwb(awb.awb)}</td><td>${esc(awb.origin)} → ${esc(awb.destination)}</td><td>${cargoLb(awb.gross_weight_lbs)}</td><td>${esc(awb.note || awb.status)}</td></tr>`).join("")}</tbody></table></div>` : '<p class="muted">No AWBs in this category.</p>'}
        ${data.custody.pages > 1 ? `<div class="row cargo-inline"><button type="button" class="btn ghost small" data-custody-step="-1" ${data.custody.page === 1 ? "disabled" : ""}>Previous AWBs</button><span>Page ${data.custody.page} of ${data.custody.pages}</span><button type="button" class="btn ghost small" data-custody-step="1" ${data.custody.page === data.custody.pages ? "disabled" : ""}>Next AWBs</button></div>` : ""}`;
      custodyPage = data.custody.page;
      summary.querySelector("[data-custody-category]").onchange = event => { custodyCategory = event.target.value; custodyPage = 1; refresh(); };
      summary.querySelectorAll("[data-custody-step]").forEach(button => button.onclick = () => {
        custodyPage += Number(button.dataset.custodyStep);
        refresh();
      });
      loaded = true;
      stock.disabled = clear.disabled = false;
    } catch (error) {
      if (summary.isConnected) summary.innerHTML = `<p class="notice err">${esc(error.message)}</p>`;
    } finally {
      if (summary.isConnected && !pending) stock.disabled = clear.disabled = false;
    }
  }
  section?.addEventListener("toggle", () => { if (section.open && !loaded) refresh(); });
  const start = async action => {
    if (actions && !loaded) await refresh();
    if (operation.isConnected && (!actions || loaded)) openForm(action);
  };
  stock.onclick = () => start("stock");
  clear.onclick = () => start("clear");

  function openForm(action) {
    if (pending) return;
    const intake = action === "stock";
    operation.innerHTML = `<form class="${intake ? "staff-filters ops-filters" : "row cargo-inline"}">
      ${intake ? `<label>Inventory target<select name="mode">
        <option value="occupancy">Warehouse occupancy (%)</option>
        <option value="pounds">Total gross pounds</option>
        <option value="ceiling">Fill to native admission ceiling</option>
      </select></label><label data-target>Target <input name="target" type="number" min="0" max="100" step="any" value="50"></label>`
      : '<label class="cargo-station-scope"><input name="transfer" type="checkbox"><span>Include eligible native transfer cargo</span></label>'}
      <button class="btn small" type="submit">${intake ? "Preview stocking" : "Preview clearing"}</button>
    </form><div data-station-preview aria-live="polite"></div>`;
    result.replaceChildren();
    const form = operation.querySelector("form");
    const display = operation.querySelector("[data-station-preview]");
    const fields = form.elements;
    if (intake) fields.mode.onchange = () => {
      const percent = fields.mode.value === "occupancy";
      const ceiling = fields.mode.value === "ceiling";
      fields.target.disabled = ceiling;
      fields.target.parentElement.hidden = ceiling;
      fields.target.max = percent ? 100 : snapshot.capacity_max_lbs;
      fields.target.step = percent ? "any" : 1;
      fields.target.value = percent ? 50 : "";
    };
    form.oninput = () => { display.replaceChildren(); };
    form.onsubmit = async event => {
      event.preventDefault();
      if (pending) return;
      const body = intake ? {action, mode:fields.mode.value}
        : {action, include_transfers:fields.transfer.checked};
      if (intake && body.mode !== "ceiling") {
        if (fields.target.value === "") {
          display.textContent = "Enter an inventory target.";
          return;
        }
        body.target = fields.target.valueAsNumber;
      }
      const button = form.querySelector("button");
      button.disabled = stock.disabled = clear.disabled = pending = true;
      display.textContent = "Preparing preview…";
      try {
        const {preview, token} = await post(body);
        if (!display.isConnected) return;
        const inv = preview.inventory;
        display.innerHTML = `<div class="notice">
          <h4>${intake ? "Stocking preview" : "Clearing preview"} · ${esc(code)}</h4>
          <p>${position(inv)} · ${cargoLb(inv.capacity_lbs)} physical capacity · ${cargoLb(inv.admission_lbs)} native ceiling</p>
          ${intake ? `<p>Requested ${cargoLb(Math.round(preview.requested_lbs))} · ${cargoPct(preview.requested_occupancy_pct)}
            · Up to ${cargoLb(Math.floor(preview.maximum_additional_lbs))} additional</p>
            <p>Saved strategic source ${inv.strategic.enabled ? "enabled" : "disabled"} ·
              ${fmt(preview.eligible_destinations)} eligible commercial destinations${inv.strategic.preferred_gateways.length ? ` · Preferred gateways ${esc(inv.strategic.preferred_gateways.join(", "))}` : ""}</p>
            <p>Anticipated destinations ${regions(preview.destination_lbs) || "—"}</p>
            <ul>${preview.limitations.map(note => `<li>${esc(note)}</li>`).join("")}</ul>`
          : `<p>Selected ${amounts(preview.selected)} · Local ${amounts(preview.local)} · Transfers ${amounts(preview.transfer)}</p>
            <p>Expected remaining ${cargoLb(Math.round(preview.remaining_lbs))} · ${cargoPct(preview.remaining_occupancy_pct)} occupied</p>
            <p>Protected ${amounts(inv.protected)}${preview.available.awbs > preview.selected.awbs ?
              ` · Up to ${fmt(preview.batch_limit)} AWBs per confirmation` : ""}</p>
            ${inv.protection.length ? `<ul>${inv.protection.map(row => `<li>${esc(row.reason)} · ${amounts(row)}</li>`).join("")}</ul>` : ""}`}
          ${(intake ? preview.maximum_additional_lbs > 0 && preview.eligible_destinations : preview.selected.awbs) ? `
            <form class="row cargo-inline">
              <label>Administrative reason <input name="reason" maxlength="240" required></label>
              <button class="btn small">${intake ? "Confirm Stock Station" : "Confirm Clear Station Inventory"}</button>
            </form><p role="status" data-station-message></p>` : ""}
        </div>`;
        const confirmForm = display.querySelector("form");
        if (!confirmForm) return;
        confirmForm.onsubmit = async confirmEvent => {
          confirmEvent.preventDefault();
          if (pending) return;
          const reason = confirmForm.elements.reason.value.trim();
          const message = confirmForm.parentElement.querySelector("[data-station-message]");
          if (!reason) { message.textContent = "Enter an administrative reason."; return; }
          const prompt = intake ? `Stock ${code} up to the reviewed inventory target?`
            : `Withdraw ${amounts(preview.selected)} from ${code}${body.include_transfers ? ", including eligible transfers" : ""}?`;
          if (!window.confirm(prompt)) return;
          const submit = confirmForm.querySelector("button");
          submit.disabled = button.disabled = stock.disabled = clear.disabled = pending = true;
          try {
            const response = await post({preview:token, confirmed:true, reason});
            if (!operation.isConnected) { await onComplete?.(); return; }
            const outcome = response.result;
            operation.replaceChildren();
            result.innerHTML = `<div class="notice"><h4>${intake ? "Stocking result" : "Clearing result"} · ${esc(code)}</h4>
              <p>${amounts(outcome)} ${intake ? "admitted" : "withdrawn"}${response.replayed ? " · Previously recorded result" : ""}</p>
              <p>${position(outcome.after)}</p>
              ${intake ? `<p>${cargoLb(Math.round(outcome.shortfall_lbs))} below the requested inventory ·
                ${regions(outcome.regions) || "No destinations stocked"}</p>
                ${outcome.shortfall_lbs > 0 ? `<ul>${outcome.reasons.map(note => `<li>${esc(note)}</li>`).join("")}</ul>` : ""}`
              : `<p>Protected freight remaining ${amounts(outcome.protected)} ·
                ${fmt(outcome.remaining_eligible_awbs)} eligible AWBs remaining in the selected scope</p>
                <button type="button" class="btn small" data-stock-after-clear disabled>Stock Station</button>`}
            </div>`;
            result.querySelector("[data-stock-after-clear]")?.addEventListener("click", () => openForm("stock"));
            await refresh();
            await onComplete?.();
          } catch (error) {
            if (message.isConnected) message.textContent = error.message;
          } finally {
            submit.disabled = button.disabled = stock.disabled = clear.disabled = pending = false;
            const followup = result.querySelector("[data-stock-after-clear]");
            if (followup) followup.disabled = false;
          }
        };
      } catch (error) {
        if (display.isConnected) display.textContent = error.message;
      } finally {
        button.disabled = stock.disabled = clear.disabled = pending = false;
      }
    };
  }
}
