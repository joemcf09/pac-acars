const ottoCargoLabels = {direct:"Direct delivery", onward:"Onward air transfer", ground:"Ground transfer",
  consolidation:"Consolidation"};

function ottoCargoRouting(routing) {
  if (!routing) return "—";
  const warning = [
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
    <div class="staff-filters">
      <label>Filter cargo <input type="search" data-cargo-filter placeholder="AWB or cargo description"></label>
      <label>Final destination <select data-cargo-destination>${options([["","All destinations"], ...destinations.map(d => [d,d])])}</select></label>
      <label>Routing classification <select data-cargo-routing>${options([["","All classifications"], ...Object.entries(ottoCargoLabels)])}</select></label>
      <label>Sort cargo <select data-cargo-sort>${options([["stock","Station inventory order"],["deadline","Delivery deadline"],
        ["weight","Weight, heaviest first"],["awb","AWB number"],["commodity","Cargo description"],["destination","Final destination"],
        ["routing","Routing classification"]])}</select></label>
      <label class="otto-check"><input type="checkbox" data-cargo-overdue> Overdue only</label>
    </div>
    <div class="staff-table-scroll"><table class="staff-table otto-table"><thead><tr>
      <th scope="col"><input type="checkbox" data-bulk aria-label="Select visible AWBs"></th><th>AWB</th><th>Cargo</th>
      <th>Weight</th><th>Pieces</th><th>Final destination</th><th>Onward movement</th><th>Deadline</th></tr></thead><tbody>
      ${choices.cargo.map(item => `<tr><td><input type="checkbox" name="cargo" value="${esc(item.id)}"
        aria-label="Select AWB ${esc(item.awb)}"></td><td>${esc(item.awb)}</td><td>${esc(item.commodity)}</td>
        <td>${ottoPounds(item.gross_weight_lbs)}</td><td>${esc(item.pieces ?? "—")}</td><td>${esc(item.destination)}</td>
        <td>${ottoCargoRouting(item.routing)}</td><td>${ottoDeadline(item.customer_deadline, choices.now, aviation.stamp)}</td></tr>`).join("")}
      <tr data-cargo-empty hidden><td colspan="8">No eligible freight matches this view.</td></tr></tbody></table></div>
    <p class="muted" data-cargo-hidden hidden></p>
    <p role="status" data-bulk-status></p>`;
  const get = selector => host.querySelector(selector);
  const empty = get("[data-cargo-empty]"), bulk = get("[data-bulk]");
  const view = get("[data-cargo-view]"), filter = get("[data-cargo-filter]"), destination = get("[data-cargo-destination]");
  const routing = get("[data-cargo-routing]"), sort = get("[data-cargo-sort]"), overdue = get("[data-cargo-overdue]");
  const entries = [...host.querySelectorAll("[name=cargo]")].map((input, index) =>
    ({input, row:input.closest("tr"), item:choices.cargo[index]}));
  const selected = () => entries.filter(entry => entry.input.checked).map(entry => entry.item);
  const visible = () => entries.filter(entry => !entry.row.hidden);
  const totals = items => ({
    pounds:items.reduce((total,item) => total + item.gross_weight_lbs, 0),
    cubic:items.reduce((total,item) => total + (Number(item.volume_m3) || 0), 0),
    knownVolume:items.every(item => item.volume_m3 != null)
  });
  const limitMessage = (count, pounds, cubic, limits) => count > 100 ? "Select at most 100 AWBs." :
    limits.room != null && pounds > limits.room ? "Selected freight exceeds the payload limit." :
    limits.volume && cubic > limits.volume + .01 ? "Selected freight exceeds the volume limit." : "";

  function update() {
    const items = selected(), limits = getLimits(), shown = visible();
    const {pounds, cubic} = totals(items);
    const hidden = entries.filter(entry => entry.row.hidden && entry.input.checked).length;
    const hint = get("[data-cargo-hidden]");
    hint.hidden = !hidden;
    hint.textContent = `${hidden} selected AWB${hidden === 1 ? "" : "s"} outside this view will remain on the release.`;
    bulk.disabled = !shown.length || limits.room == null;
    bulk.checked = shown.length > 0 && shown.every(entry => entry.input.checked);
    bulk.indeterminate = !bulk.checked && shown.some(entry => entry.input.checked);
    return limitMessage(items.length, pounds, cubic, limits);
  }

  function filterRows() {
    const query = filter.value.trim().toUpperCase();
    entries.forEach(({row,item}) => {
      row.hidden = (view.value === "route" && !item.routing.route_compatible)
        || (destination.value && item.destination !== destination.value)
        || (routing.value && item.routing.classification !== routing.value)
        || (overdue.checked && !(item.customer_deadline != null && item.customer_deadline < choices.now))
        || !`${item.awb} ${item.commodity} ${item.destination}`.toUpperCase().includes(query);
    });
    empty.hidden = visible().length > 0;
    update();
  }
  function sortRows() {
    const comparators = {
      deadline:(a,b) => (a.customer_deadline ?? Infinity) - (b.customer_deadline ?? Infinity),
      weight:(a,b) => b.gross_weight_lbs-a.gross_weight_lbs,
      routing:(a,b) => ottoCargoLabels[a.routing.classification].localeCompare(ottoCargoLabels[b.routing.classification])
    };
    const compare = comparators[sort.value] || ((a,b) => String(a[sort.value]).localeCompare(String(b[sort.value])));
    const ordered = sort.value === "stock" ? entries : [...entries].sort((a,b) => compare(a.item,b.item));
    empty.before(...ordered.map(entry => entry.row));
  }
  filter.oninput = filterRows;
  host.onchange = event => {
    event.stopPropagation();
    const target = event.target, status = get("[data-bulk-status]");
    status.textContent = "";
    if (target === sort) { sortRows(); return; }
    if (target === bulk) {
      const adding = bulk.checked, limits = getLimits();
      const {pounds, cubic} = totals(selected());
      let weight = pounds, cube = cubic, count = selected().length, skipped = 0;
      for (const {input,item} of visible()) {
        if (!adding) input.checked = false;
        else if (!input.checked) {
          const nextWeight = weight + item.gross_weight_lbs, nextCube = cube + (Number(item.volume_m3) || 0);
          if (limitMessage(count+1, nextWeight, nextCube, limits)) { skipped++; continue; }
          input.checked = true;
          weight = nextWeight; cube = nextCube; count++;
        }
      }
      if (skipped) status.textContent = `${skipped} visible AWBs left unselected to stay within the current limits.`;
    } else if (target.name !== "cargo") { filterRows(); return; }
    onSelection(update());
  };
  filterRows();
  return {
    selected, update,
    measure:() => ({count:selected().length, ...totals(selected())}),
    input:() => {
      const items = selected();
      return {cargo_ids:items.map(item => item.id),
        cargo_scope:items.some(item => !item.routing.route_compatible) ? "all_available" : "route_compatible"};
    },
    clear:() => { entries.forEach(entry => { entry.input.checked = false; }); update(); }
  };
}
