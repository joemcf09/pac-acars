/* Staff Cargo Stock and DC-02 Demand Explorer share one editable demand draft. */
const CARGO_STAFF = "/api/staff/cargo-demand";
const cargoClock = value => value ? new Date(value * 1000).toLocaleString() : "—";
const cargoPct = value => value == null ? "—" : fmt(value) + "%";
const cargoMoney = value => value == null ? "—" : "$" + fmt(value);
const cargoLb = value => value == null ? "—" : fmt(value) + " lb";
const cargoNumber = (value, digits = 2) => value == null ? "—" :
  new Intl.NumberFormat(undefined, {maximumFractionDigits: digits}).format(value);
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
  const navigation = {overview:"Overview", general:"General demand", airports:"Airport overrides",
    advanced:"Advanced", advice:"Recommended adjustments", preview:"Demand Explorer", finance:"Financial performance"};
  root.innerHTML = `<div class="cargo-heading"><div><h2>Cargo Demand Management</h2><p class="muted" data-mode></p></div>
    ${snapshot.can_manage_features ? '<a href="#staff/features" class="btn ghost small">Cargo feature controls</a>' : ""}
    </div><nav class="row cargo-navigation" aria-label="Cargo management sections">
    ${Object.entries(navigation).map(([id, label]) => `<button type="button" class="btn ghost small" data-cargo-section="${id}">${label}</button>`).join("")}</nav>
    <div class="cargo-panel"></div>
    <div class="cargo-actions row">
    ${snapshot.can_edit ? '<button type="button" class="btn small" data-cargo-save>Save changes</button><button type="button" class="btn ghost small" data-cargo-discard>Discard draft</button>' : ""}
    <span role="status" aria-live="polite" data-cargo-status></span></div>`;

  const panel = root.querySelector(".cargo-panel");
  const status = message => { root.querySelector("[data-cargo-status]").textContent = message; };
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
      const change = await api(CARGO_STAFF + "/management", {method:"POST",
        headers:{"Content-Type":"application/json", "X-Cargo-Confirmation":snapshot.confirmation}, body:{revision:snapshot.revision, ...operation}});
      if (!root.isConnected) return;
      saved = change.configuration;
      snapshot.revision = change.revision;
      snapshot.legacy = change.legacy;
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
    save({action:"save", confirmed:removing, edits:{fields:draft.fields, participation:draft.participation, overrides:draft.overrides}});
  });
  root.querySelector("[data-cargo-discard]")?.addEventListener("click", () => {
    draft = structuredClone(saved);
    render();
    status("Unsaved edits discarded.");
  });
  root.querySelector(".cargo-navigation").addEventListener("click", event => {
    const button = event.target.closest("[data-cargo-section]");
    if (!button) return;
    section = button.dataset.cargoSection;
    render();
  });

  async function overview() {
    panel.innerHTML = `<div class="cargo-summary">
      <div><span>Last successful stock</span><strong>${esc(cargoClock(snapshot.last_stocked))}</strong></div>
      <div><span>Next eligible stock</span><strong>${esc(!snapshot.modes.unified && !snapshot.legacy.enabled ? "Paused"
        : snapshot.next_eligible && snapshot.next_eligible * 1000 > Date.now() ? cargoClock(snapshot.next_eligible) : "Eligible now")}</strong></div>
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
      <div class="staff-actions">${cargoPriorityLink()}<a href="#cargo">Cargo Inventory</a></div>`;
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
      const stock = await api("/api/staff/cargo-stock");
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
        ${cargoTable(["Station", "Waiting AWBs", "Native orders", "Waiting", "Shed"], stock.stations.map(row =>
          [esc(row.icao + " " + (row.city || "")), fmt(row.waiting), fmt(row.orders), cargoLb(row.weight_lbs), cargoPct(row.shed_pct)]))}`;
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
    const selected = Object.entries(snapshot.fields).filter(([, spec]) => spec.group === group);
    const regionProposal = group === "general" && proposal?.setting === "participation" ? proposal : null;
    if (regionProposal) proposal = null;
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
      ${group === "general" ? `<h3>Regional participation</h3><p class="muted">Endpoint values are independent percentages. PAC uses their geometric mean. A zero excludes orders using that region as a commercial endpoint.</p>
      <div class="cargo-fields">${Object.entries(snapshot.regions).map(([code, label]) =>
        `<label>${esc(label)} · % <input type="number" required min="0" max="100" step="any" data-region="${code}"
        value="${regionProposal?.scope === code ? regionProposal.proposed : draft.participation[code]}" ${snapshot.can_edit ? "" : "disabled"}></label>`).join("")}</div>
      ${snapshot.can_edit ? '<button type="button" class="btn ghost small" data-region-reset>Restore neutral participation</button>' : ""}` : ""}
      ${regionProposal ? '<button type="button" class="btn ghost small" data-stage-region>Use this regional draft</button>' : ""}
      ${regionProposal?.result ? cargoProjection(regionProposal.result) : ""}`;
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
    panel.innerHTML = `<h3>Airport overrides</h3><p class="muted">100% inherits demand. Zero suppresses new native tenders in the selected role.
      Transfer airports retain their physical limits. Regional exclusions still apply.</p>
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
      table.innerHTML = cargoTable(["Airport", "Region / type", "Local origin", "Final destination", "Admission ceiling", "Reason", "Actions"],
        rows.map(([code, override]) => {
          const a = airports[code] || {};
          const group = draft.fields[a.hub ? "hub_pct" : "station_pct"];
          const effective = draft.fields.global_pct * group * override.origin_pct / 10000;
          return [esc(code + " " + (a.name || "")), esc(`${snapshot.regions[a.region] || "—"} · ${a.hub ? "Hub" : "Other"}`),
            `${cargoPct(override.origin_pct)} of inherited · ${cargoNumber(effective)}% with global and station`,
            `${cargoPct(override.dest_pct)} of inherited`, `${cargoPct(Math.min(draft.fields.admission_pct, override.admission_pct ?? 85))}`,
            esc(override.reason || "—"), snapshot.can_edit ? `<button type="button" class="btn ghost small" data-override-edit="${esc(code)}">Edit</button>
            <button type="button" class="btn ghost small" data-override-remove="${esc(code)}">Remove</button>` : "—"];
        }));
      table.querySelectorAll("[data-override-edit]").forEach(button => button.onclick = () => showEditor(button.dataset.overrideEdit));
      table.querySelectorAll("[data-override-remove]").forEach(button => button.onclick = () => {
        delete draft.overrides[button.dataset.overrideRemove];
        redraw();
        refreshChrome();
      });
    };
    function showEditor(code, suggestion = null) {
      const override = draft.overrides[code] || {origin_pct:100, dest_pct:100, admission_pct:null, reason:""};
      const values = suggestion ? {...override,[suggestion.setting]:suggestion.proposed} : override;
      editor.innerHTML = `<h4>${esc(code)} · ${esc(airports[code]?.name || "")}</h4>
        <form class="row cargo-inline"><label>Local origin % <input required type="number" min="0" max="${snapshot.airport_max}" step="any" name="origin_pct" value="${values.origin_pct}"></label>
        <label>Final destination % <input required type="number" min="0" max="${snapshot.airport_max}" step="any" name="dest_pct" value="${values.dest_pct}"></label>
        <label>Local admission cap % <input type="number" min="30" max="85" step="any" name="admission_pct" placeholder="Inherit" value="${override.admission_pct ?? ""}"></label>
        <label>Reason <input name="reason" maxlength="240" value="${esc(override.reason)}"></label>
        <button class="btn small">${draft.overrides[code] ? "Update override draft" : "Add override draft"}</button></form>
        ${suggestion?.result ? cargoProjection(suggestion.result) : ""}`;
      editor.querySelector("form").onsubmit = event => {
        event.preventDefault();
        const f = event.currentTarget.elements;
        const next = {origin_pct:f.origin_pct.valueAsNumber, dest_pct:f.dest_pct.valueAsNumber,
          admission_pct:f.admission_pct.value ? f.admission_pct.valueAsNumber : null, reason:f.reason.value};
        if (next.origin_pct === 100 && next.dest_pct === 100 && next.admission_pct === null) delete draft.overrides[code];
        else draft.overrides[code] = next;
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
    panel.innerHTML = `<h3>Demand Explorer</h3><p class="muted">Compare the saved profile with your draft. Route and service evidence use the current network. This previews unified demand in either cargo mode.
      The UTC date selects seasonal context. Tender estimates apply before random sampling and final whole-AWB fit.</p>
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
        const describe = (heading, view) => {
          const entries = view.routes;
          return `<h4>${heading} · ${esc(view.origin)} → ${esc(view.destination)}</h4>
            <p>Expected ${cargoLb(Math.round(view.tender_lbs_day))} per day · ${cargoLb(Math.round(view.tender_lbs_week))} per week.
            Origin shed factor ${cargoNumber(view.origin_shed_factor)}× · Worker visit factor ${cargoNumber(view.worker_limit_factor)}× · Native admission ${cargoPct(view.origin_admission_pct)}.</p>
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
            ${entries.map(r => `<p class="muted">${r.evidence.map(s =>
              esc(`${s.origin}–${s.destination} · ${cargoNumber(s.published_per_day)}/day published · ${s.completed} completions ·
                ${cargoNumber(s.effective_per_day)}/day effective · reputation ${s.reputation ?? "unavailable"} (${cargoNumber(s.reputation_factor)}×)`)).join(" / ")}</p>`).join("")}`;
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
      <a href="#cargo">Cargo Inventory</a></form><div data-cargo-financial>Loading retained operations…</div>`;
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
    else if (section === "preview") explorer();
    else if (section === "advice") renderCargoAdvice(panel,snapshot,reviewSuggestion,(origin,destination) => {
      explorerMarket = [origin,destination]; section = "preview"; render();
    });
    else finance();
  }
  render();
}
