const ottoCargoLabels = {direct:"Direct delivery", onward:"Onward air transfer", ground:"Ground transfer",
  consolidation:"Consolidation", partner:"Partner handoff"};

function ottoCargoRouting(routing) {
  if (!routing) return "—";
  const warning = [
    routing.partner ? `Onward with ${routing.partner}` : "",
    !routing.route_compatible ? "Onward connection unconfirmed" : "",
    routing.farther_from_destination ? "Indirect routing · moves farther from destination" : "",
    routing.technical_stop ? "Continues aboard" : routing.unload_station ? `Unload at ${routing.unload_station}` : ""
  ].filter(Boolean).join(" · ");
  return esc(ottoCargoLabels[routing.classification]) + (warning ? `<small>${esc(warning)}</small>` : "");
}

function wireOttoCargo(host, choices, getLimits, onSelection) {
  const options = (values) => values.map(([value, label]) =>
    `<option value="${esc(value)}">${esc(label)}</option>`).join("");
  const destinations = [...new Set(choices.cargo.map(item => item.destination))].sort();
  host.innerHTML = `<div class="staff-page-bar"><h4>Cargo Transfer</h4>
    <label>Cargo selection <select data-cargo-view><option value="route">Route-compatible cargo</option>
      <option value="all">All available cargo</option></select></label></div>
    <p class="muted" data-cargo-selection></p>
    ${choices.cargo_manifest_exclusions?.length ? `<details class="notice warn"><summary>${choices.cargo_manifest_exclusions.length} AWBs need manifest review</summary>
      <ul>${choices.cargo_manifest_exclusions.map(item => `<li>${esc(item.reason)}</li>`).join("")}</ul></details>` : ""}
    <div class="staff-filters ops-filters">
      <label>Filter cargo <input type="search" data-cargo-filter placeholder="AWB or cargo description"></label>
      <label>Final destination <select data-cargo-destination>${options([["","All destinations"], ...destinations.map(d => [d,d])])}</select></label>
      <label>Cargo source <select data-cargo-source><option value="">All cargo</option>
        <option value="native">Native PAC cargo</option><option value="interline">Interline cargo</option></select></label>
      <label>Routing classification <select data-cargo-routing>${options([["","All classifications"], ...Object.entries(ottoCargoLabels)])}</select></label>
      <label>Sort cargo <select data-cargo-sort>${options([["stock","Station inventory order"],["deadline","Delivery deadline"],
        ["weight","Weight, heaviest first"],["awb","AWB number"],["commodity","Cargo description"],["destination","Final destination"],
        ["routing","Routing classification"]])}</select></label>
      <label class="otto-check"><input type="checkbox" data-cargo-overdue> Overdue only</label>
    </div>
    <div class="staff-table-scroll otto-cargo-scroll" tabindex="0" aria-label="Cargo Transfer inventory">
      <table class="staff-table otto-table otto-cargo-table"><thead><tr>
      <th scope="col"><input type="checkbox" data-bulk aria-label="Select filtered AWBs"></th><th>AWB / cargo</th>
      <th>Weight / pieces</th><th>Final destination</th><th>Onward movement</th><th>Deadline</th></tr></thead><tbody>
      </tbody></table></div>
    <div class="staff-table-pages">
      <button type="button" class="btn ghost small" data-cargo-page="-1">Previous cargo page</button>
      <span data-cargo-pages></span>
      <button type="button" class="btn ghost small" data-cargo-page="1">Next cargo page</button>
    </div>
    <p class="muted" data-cargo-hidden hidden></p>
    <p role="status" data-bulk-status></p>`;
  const get = selector => host.querySelector(selector);
  const body = get("tbody"), bulk = get("[data-bulk]");
  const previous = get('[data-cargo-page="-1"]'), next = get('[data-cargo-page="1"]');
  const view = get("[data-cargo-view]"), filter = get("[data-cargo-filter]"), destination = get("[data-cargo-destination]");
  const source = get("[data-cargo-source]");
  const routing = get("[data-cargo-routing]"), sort = get("[data-cargo-sort]"), overdue = get("[data-cargo-overdue]");
  const items = choices.cargo.map(item => ({
    ...item, search:`${item.awb} ${item.commodity} ${item.destination}`.toUpperCase()
  }));
  const picked = new Set();
  const pageSize = 40;
  let matches = [], count = 0, page = 1;
  const selected = () => items.filter(item => picked.has(item.id));
  const totals = items => ({
    pounds:items.reduce((total,item) => total + item.gross_weight_lbs, 0),
    cubic:items.reduce((total,item) => total + (Number(item.volume_m3) || 0), 0),
    knownVolume:items.every(item => item.volume_m3 != null)
  });
  const stationStock = totals(items);
  const limitMessage = (count, pounds, cubic, limits) => count > 100 ? "Select at most 100 AWBs." :
    limits.room != null && pounds > limits.room ? "Selected freight exceeds the payload limit." :
    limits.volume && cubic > limits.volume + .01 ? "Selected freight exceeds the volume limit." : "";

  function update() {
    const load = selected(), limits = getLimits();
    const {pounds, cubic} = totals(load);
    get("[data-cargo-selection]").textContent = `${fmt(load.length)} selected AWBs · ${ottoPounds(pounds)} selected · ${fmt(items.length)} eligible at station · ${ottoPounds(stationStock.pounds)}`;
    const matchingSelected = matches.reduce((sum, item) => sum + Number(picked.has(item.id)), 0);
    const hidden = load.length - matchingSelected;
    const hint = get("[data-cargo-hidden]");
    hint.hidden = !hidden;
    hint.textContent = `${hidden} selected AWB${hidden === 1 ? "" : "s"} outside this view will remain on the release.`;
    bulk.disabled = !matches.length || limits.room == null;
    bulk.checked = matches.length > 0 && matchingSelected === matches.length;
    bulk.indeterminate = !bulk.checked && matchingSelected > 0;
    return limitMessage(load.length, pounds, cubic, limits);
  }

  function renderPage() {
    count = Math.max(1, Math.ceil(matches.length / pageSize));
    page = Math.min(count, Math.max(1, page));
    const subset = matches.slice((page-1)*pageSize, page*pageSize);
    body.innerHTML = subset.map(item => `<tr><td><input type="checkbox" name="cargo" value="${esc(item.id)}"
      aria-label="Select AWB ${esc(item.awb)}" ${picked.has(item.id) ? "checked" : ""}></td>
      <td><b>${esc(item.awb)}</b><small>${esc(item.commodity)}</small>
        ${item.interline ? `<small>Interline · ${esc(item.interline.from_name || item.interline.from_va || "Partner")}</small>` : ""}
        ${item.commercial ? `<small>${item.commercial.amount_cents == null ? "Unknown · " : esc(ottoMoney(item.commercial.amount_cents / 100, 2)) + " · "}${esc(ottoRevenueExplanation(item.commercial))}</small>` : ""}
      </td><td>${ottoPounds(item.gross_weight_lbs)}<small>${esc(item.pieces ?? "—")} pieces</small></td><td>${esc(item.destination)}</td><td>${ottoCargoRouting(item.routing)}</td>
      <td>${ottoDeadline(item.customer_deadline, choices.now, at => ottoUtc(at, choices.now))}</td></tr>`).join("")
      || '<tr><td colspan="6">No eligible freight matches this view.</td></tr>';
    previous.disabled = page === 1;
    next.disabled = page === count;
    get("[data-cargo-pages]").textContent = `Cargo page ${page} of ${count} · ${fmt(matches.length)} shipments`;
    update();
  }

  function filterRows() {
    const query = filter.value.trim().toUpperCase();
    const selectedDestination = destination.value, selectedRouting = routing.value;
    const routeOnly = view.value === "route", overdueOnly = overdue.checked;
    matches = items.filter(item => (!routeOnly || item.routing.route_compatible)
      && (!source.value || (source.value === "interline") === !!item.interline)
      && (!selectedDestination || item.destination === selectedDestination)
      && (!selectedRouting || item.routing.classification === selectedRouting)
      && (!overdueOnly || item.customer_deadline != null && item.customer_deadline < choices.now)
      && item.search.includes(query));
    const key = sort.value;
    const comparators = {
      deadline:(a,b) => (a.customer_deadline ?? Infinity) - (b.customer_deadline ?? Infinity),
      weight:(a,b) => b.gross_weight_lbs-a.gross_weight_lbs,
      routing:(a,b) => ottoCargoLabels[a.routing.classification].localeCompare(ottoCargoLabels[b.routing.classification])
    };
    if (key !== "stock") matches.sort(comparators[key] || ((a,b) => String(a[key]).localeCompare(String(b[key]))));
    page = 1;
    renderPage();
  }
  filter.oninput = filterRows;
  previous.onclick = () => { page--; renderPage(); };
  next.onclick = () => { page++; renderPage(); };
  const syncChecks = () => {
    for (const input of body.querySelectorAll("[name=cargo]")) input.checked = picked.has(input.value);
  };
  host.onchange = event => {
    event.stopPropagation();
    const target = event.target, status = get("[data-bulk-status]");
    status.textContent = "";
    if (target === bulk) {
      const adding = bulk.checked, limits = getLimits();
      const {pounds, cubic} = totals(selected());
      let weight = pounds, cube = cubic, skipped = 0;
      for (const item of matches) {
        if (!adding) picked.delete(item.id);
        else if (!picked.has(item.id)) {
          const nextWeight = weight + item.gross_weight_lbs, nextCube = cube + (Number(item.volume_m3) || 0);
          if (limitMessage(picked.size+1, nextWeight, nextCube, limits)) { skipped++; continue; }
          picked.add(item.id);
          weight = nextWeight; cube = nextCube;
        }
      }
      syncChecks();
      if (skipped) status.textContent = `${skipped} matching AWBs left unselected to stay within the current limits.`;
    } else if (target.name === "cargo") {
      if (target.checked) picked.add(target.value);
      else picked.delete(target.value);
    } else { filterRows(); return; }
    onSelection(update());
  };
  filterRows();
  return {
    selected, update,
    setSelection(ids) {
      const wanted = new Set(ids);
      picked.clear();
      for (const item of items) if (wanted.has(item.id)) picked.add(item.id);
      syncChecks();
      update();
    },
    measure:() => ({count:selected().length, ...totals(selected())}),
    input:() => {
      const items = selected();
      return {cargo_ids:items.map(item => item.id),
        cargo_scope:items.some(item => !item.routing.route_compatible) ? "all_available" : "route_compatible"};
    },
    clear:() => { picked.clear(); syncChecks(); update(); }
  };
}
