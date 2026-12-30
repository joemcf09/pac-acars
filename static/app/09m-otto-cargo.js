const ottoCargoLabels = {direct:"Direct delivery", onward:"Onward air transfer", ground:"Ground transfer",
  consolidation:"Consolidation", partner:"Partner handoff", scheduled:"Published onward route",
  inferred:"Inferred connection", discretionary_transfer:"Discretionary transfer", discretionary_detour:"Commercial detour"};

function ottoCargoRouting(routing) {
  if (!routing) return "—";
  const warning = [
    routing.partner ? `Onward with ${routing.partner}` : "",
    routing.discretionary ? routing.reason : !routing.route_compatible ? "Onward connection unconfirmed" : "",
    routing.farther_from_destination ? "Indirect routing · moves farther from destination" : "",
    routing.technical_stop ? "Continues aboard" : routing.unload_station ? `Unload at ${routing.unload_station}` : ""
  ].filter(Boolean).join(" · ");
  return (routing.road_feeder ? roadFeederBadge(routing.road_feeder) : esc(ottoCargoLabels[routing.classification])) + (warning ? `<small>${esc(warning)}</small>` : "");
}

const ottoHandlingNames = {...CF_SHC, COU:"Courier / express", ECC:"E-commerce"};

function ottoCargoHandling(item) {
  const values = item.shc || [];
  const codes = values.filter(value => Object.hasOwn(ottoHandlingNames, value));
  const doc = item.handling_document || {};
  const stored = [doc.temp, doc.handling_info];
  const notes = [...new Set([...values.filter(value => !codes.includes(value)), ...stored].filter(Boolean))];
  return codes.length || notes.length ? `<div class="otto-handling">
    ${codes.length ? `<div class="otto-handling-codes">${codes.map(code =>
      `<abbr title="${esc(ottoHandlingNames[code])}">${esc(code)}</abbr>`).join("")}</div>` : ""}
    ${notes.map(note => `<p>${esc(note)}</p>`).join("")}</div>` : "—";
}

function wireOttoCargo(host, choices, getLimits, onSelection) {
  const options = (values) => values.map(([value, label]) =>
    `<option value="${esc(value)}">${esc(label)}</option>`).join("");
  const destinations = [...new Set(choices.cargo.map(item => item.destination))].sort();
  host.innerHTML = `<div class="staff-page-bar otto-cargo-heading"><h4>Cargo Transfer</h4>
    <label>Cargo selection <select data-cargo-view><option value="route">Route-compatible cargo</option>
      <option value="all">${choices.discretionary_enabled ? "Show freight without confirmed onward routing" : "All available cargo"}</option></select></label></div>
    <p class="muted" data-cargo-selection></p>
    <div data-cargo-exclusions>${cargoExclusionDetails(choices.cargo_manifest_exclusions)}</div>
    <div class="staff-filters ops-filters otto-cargo-primary-filters">
      <label>Filter cargo <input type="search" data-cargo-filter placeholder="AWB or cargo description"></label>
      <label>Final destination <select data-cargo-destination>${options([["","All destinations"], ...destinations.map(d => [d,d])])}</select></label>
    </div><details class="ops-details otto-cargo-secondary"><summary>More cargo filters</summary>
    <div class="staff-filters ops-filters">
      <label>Cargo source <select data-cargo-source><option value="">All cargo</option>
        <option value="native">Native PAC cargo</option><option value="interline">Interline cargo</option></select></label>
      <label>Routing classification <select data-cargo-routing>${options([["","All classifications"], ...Object.entries(ottoCargoLabels)])}</select></label>
      <label>Sort cargo <select data-cargo-sort>${options([["stock","Station inventory order"],["deadline","Delivery deadline"],
        ["weight","Weight, heaviest first"],["awb","AWB number"],["commodity","Cargo description"],["destination","Final destination"],
        ["routing","Routing classification"]])}</select></label>
      <label class="otto-check"><input type="checkbox" data-cargo-overdue> Overdue only</label>
    </div></details>
    <div class="staff-table-scroll otto-cargo-scroll" tabindex="0" role="region" aria-label="Cargo Transfer inventory">
      <table class="staff-table otto-table otto-cargo-table"><thead><tr>
      <th scope="col"><input type="checkbox" data-bulk aria-label="Select filtered AWBs"></th><th scope="col">AWB / cargo</th>
      <th scope="col">Weight / pieces</th><th scope="col">Destination / routing</th><th scope="col">Handling</th>
      <th scope="col">Consolidation</th><th scope="col">Deadline</th></tr></thead><tbody>
      </tbody></table></div>
    <div class="staff-table-pages">
      <button type="button" class="btn ghost small" data-cargo-page="-1">Previous cargo page</button>
      <span data-cargo-pages></span>
      <button type="button" class="btn ghost small" data-cargo-page="1">Next cargo page</button>
    </div>
    <p class="muted" data-cargo-hidden hidden></p>
    <label data-otto-cargo-ack hidden><input type="checkbox">
      I understand that this freight may require an unscheduled onward flight. Moving it does not extend the customer delivery deadline.</label>
    <p role="status" data-bulk-status></p>`;
  const get = selector => host.querySelector(selector);
  const body = get(".otto-cargo-table tbody"), bulk = get("[data-bulk]");
  const previous = get('[data-cargo-page="-1"]'), next = get('[data-cargo-page="1"]');
  const view = get("[data-cargo-view]"), filter = get("[data-cargo-filter]"), destination = get("[data-cargo-destination]");
  const source = get("[data-cargo-source]");
  const routing = get("[data-cargo-routing]"), sort = get("[data-cargo-sort]"), overdue = get("[data-cargo-overdue]");
  const items = choices.cargo.map(item => ({
    ...item, search:`${item.awb} ${item.commodity} ${item.destination}`.toUpperCase()
  }));
  const byId = new Map(items.map(item => [item.id, item]));
  const picked = new Set();
  const pageSize = 40;
  let matches = [], count = 0, page = 1;
  const selected = () => [...picked].map(id => byId.get(id));
  const acknowledgement = get("[data-otto-cargo-ack]");
  const consent = acknowledgement.querySelector("input");
  const totals = items => ({
    pounds:items.reduce((total,item) => total + item.gross_weight_lbs, 0),
    cubic:items.reduce((total,item) => total + (Number(item.volume_m3) || 0), 0),
    knownVolume:items.every(item => item.volume_m3 != null)
  });
  const stationStock = totals(items);
  const compatible = items.filter(item => item.routing?.route_compatible);
  const eligible = {count:compatible.length, ...totals(compatible)};
  const limitMessage = (count, pounds, cubic, limits) => count > 100 ? "Select at most 100 AWBs." :
    limits.room != null && pounds > limits.room ? "Selected freight exceeds the payload limit." :
    limits.volume && cubic > limits.volume + .01 ? "Selected freight exceeds the volume limit." : "";

  function update() {
    const load = selected(), limits = getLimits();
    const {pounds, cubic} = totals(load);
    acknowledgement.hidden = !selected().some(item => item.routing.discretionary)
      && !(choices.discretionary_enabled && choices.positioning && picked.size);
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
      </td><td class="otto-shipment-weight">${ottoPounds(item.gross_weight_lbs)}<small>${esc(item.pieces ?? "—")} pieces</small></td>
      <td><b>${esc(item.destination)}</b><div class="muted">${ottoCargoRouting(item.routing)}</div></td>
      <td>${ottoCargoHandling(item)}</td>
      <td>${item.consolidation?.eligible ? (item.consolidation.partial ? "Some groups eligible" : "Eligible for compatible space") : "Separate position required"}
        ${item.consolidation?.reasons.map(reason => `<small>${esc(reason)}</small>`).join("") || ""}</td>
      <td>${ottoDeadline(item.customer_deadline, choices.now, at => ottoUtc(at, choices.now))}</td></tr>`).join("")
      || '<tr><td colspan="7">No eligible freight matches this view.</td></tr>';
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
    if (target === view) get("[data-cargo-exclusions]").innerHTML = cargoExclusionDetails(
      (choices.cargo_manifest_exclusions || []).filter(item => view.value === "route" || item.kind !== "route"));
    status.textContent = "";
    if (target === consent) { onSelection(update()); return; }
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
    consent.checked = false;
    onSelection(update());
  };
  filterRows();
  return {
    selected, update, eligible,
    setSelection(ids) {
      picked.clear();
      consent.checked = false;
      for (const id of ids) if (byId.has(id)) picked.add(id);
      syncChecks();
      update();
    },
    remove(id) {
      if (!picked.delete(id)) return;
      consent.checked = false;
      syncChecks();
      onSelection(update());
    },
    measure:() => ({count:selected().length, ...totals(selected())}),
    input:() => {
      const items = selected();
      return {cargo_ids:items.map(item => item.id), cargo_discretionary_ack:consent.checked,
        cargo_scope:items.some(item => !item.routing.route_compatible) ? "all_available" : "route_compatible"};
    },
    clear:() => { picked.clear(); consent.checked = false; syncChecks(); update(); }
  };
}

const ottoLoadDecimal = new Intl.NumberFormat("en-US", {maximumFractionDigits:1});

function ottoLoadCapacity(sheet) {
  const {deck, positions, totals, room_lbs, volume_m3, available_volume_m3} = sheet;
  const remaining = room_lbs == null ? null : room_lbs - (totals.loaded_payload_lbs ?? totals.weight_lbs ?? 0);
  const volumeAtLimit = available_volume_m3 > 0 && volume_m3 >= available_volume_m3;
  const mainAtLimit = sheet.main_deck_limit_lbs != null && (totals.loaded_main_lbs ?? totals.main_lbs) >= sheet.main_deck_limit_lbs;
  const constraints = [
    remaining != null && remaining <= 0 ? "Planned payload limit reached" : null,
    volumeAtLimit ? "Usable cargo volume limit reached" : null,
    mainAtLimit ? "Main deck weight limit reached" : null,
    sheet.balance?.available && !sheet.balance.ok ? "Weight and balance needs review" : null
  ].filter(Boolean);
  const canShare = sheet.consolidation ? Object.values(sheet.consolidation.positions).some(position => position.eligible) :
    !constraints.length && !sheet.retained_buildup;
  return {...cargoPositionOccupancy(deck, positions, canShare),
    remaining, constraint:constraints.join(" · ") || null};
}

function ottoLoadDestination(item) {
  return item?.destination?.icao || item?.destination || "—";
}

function ottoLoadManifest(sheet, editable = false) {
  const rows = sheet.shipments.map(item => `<tr>
    <th scope="row">${esc(item.awb)}</th><td>${esc(item.contents || "—")}</td>
    <td class="otto-shipment-weight">${esc(item.pieces ?? "—")}</td><td class="otto-shipment-weight">${ottoPounds(item.weight_lbs)}</td>
    <td class="otto-shipment-weight">${item.volume_m3 == null ? "—" : ottoLoadDecimal.format(item.volume_m3) + " m³"}</td>
    <td>${esc(ottoLoadDestination(item))}</td><td>${ottoCargoHandling(item)}</td>
    ${editable ? `<td>${ottoLoadRemove(item)}</td>` : ""}</tr>`).join("");
  return rows ? `<div class="staff-table-scroll otto-cargo-scroll" tabindex="0" role="region" aria-label="Cargo manifest">
    <table class="staff-table otto-table otto-manifest-table"><thead><tr><th>AWB</th><th>Cargo</th><th>Pieces</th>
    <th>Gross weight</th><th>Volume</th><th>Final destination</th><th>Handling</th>
    ${editable ? "<th>Selection</th>" : ""}</tr></thead><tbody>${rows}</tbody></table></div>` :
    '<p class="muted">No cargo on this flight.</p>';
}

function ottoLoadRemove(item) {
  return item?.id ? `<button type="button" class="btn ghost small" data-remove-awb="${esc(item.id)}"
    aria-label="Remove AWB ${esc(item.awb)} from this load">Deselect AWB</button>` : "";
}

function ottoLoadInspector(sheet, pos, editable, committed = false) {
  const profile = sheet.position_profiles?.[pos], unit = sheet.positions.find(p => p.pos === pos);
  const item = unit && sheet.shipments.find(item => item.awb === unit.awb);
  const estimatedVolume = item?.volume_m3 != null && item.weight_lbs && unit ? item.volume_m3 * unit.weight_lbs / item.weight_lbs : null;
  const cargo = unit?.allocations ? unit.allocations.map(a => sheet.shipments.find(s => s.awb === a.awb)) : [item];
  const unload = [...new Set(cargo.map(awb => awb?.commercial_unload || sheet.commercial_unload).filter(Boolean))];
  const consolidation = sheet.consolidation?.positions[pos];
  return `<h5>Position ${esc(pos)}</h5>
    ${ottoDefinition([["ULD type", unit?.uld || profile?.uld || "Unavailable"], ["ULD identifier", unit?.unit || "Available"],
      ...(!unit && profile ? [["Position weight limit", ottoPounds(profile.cap_lbs)]] : []),
      ...(unit ? [...(unit.allocations ? [] : [["AWB", unit.awb], ["Final destination", ottoLoadDestination(item)]]),
        ["Cargo", unit.contents], ["Pieces", String(unit.pieces)],
        ["Commercial unloading point", unload.join(", ") || "Unavailable"],
        ...(unit.indivisible ? [["Piece handling", "Indivisible"]] : [])] : [])])}
    ${unit ? `<h5>Special handling</h5>${ottoCargoHandling(unit)}${cargo.filter(Boolean).filter(awb => awb.handling_document &&
      Object.keys(awb.handling_document).length).map(awb => `<div><b>${esc(awb.awb)}</b>${ottoCargoHandling(awb)}</div>`).join("")}` : ""}
    ${unit ? uldPositionCapacity(unit, estimatedVolume) : ""}
    ${unit ? uldConsolidationDetails(unit, consolidation, committed) : ""}
    ${unit ? uldAllocationDetails(unit, esc, cargo) : ""}
    ${editable ? cargo.map(ottoLoadRemove).join(" ") : ""}`;
}

function ottoLoadDeck(sheet, selectedPos = "", editable = false) {
  const {deck, positions, totals, room_lbs, figures, checks, balance, volume_m3, available_volume_m3} = sheet;
  const {main, lower, remaining, constraint, note} = ottoLoadCapacity(sheet);
  const byPos = Object.fromEntries(positions.map(p => [p.pos, {...p, shc:p.shc || []}]));
  const limits = Object.fromEntries(Object.entries(sheet.position_profiles || {}).map(([pos, profile]) => [pos, profile.cap_lbs]));
  const deckLabel = ({used,total}) => `${used} occupied / ${total-used} available`;
  const consolidation = sheet.consolidation;
  const formattedCube = available_volume_m3 != null && volume_m3 != null
    ? `${ottoLoadDecimal.format(volume_m3)} / ${ottoLoadDecimal.format(available_volume_m3)} m³ · ${ottoLoadDecimal.format(volume_m3/available_volume_m3*100)}%` : "Unavailable";
  return `<h5>Payload and loading capacity</h5>
    ${ottoDefinition([["AWBs", fmt(sheet.shipments.length)], ["Pieces", totals.pieces == null ? "—" : fmt(totals.pieces)],
      ["Net freight", ottoPounds(totals.weight_lbs)], ["ULD tare", totals.uld_tare_lbs == null ? null : ottoPounds(totals.uld_tare_lbs)],
      ["Loaded payload", ottoPounds(totals.loaded_payload_lbs ?? totals.weight_lbs)], ["Maximum allowable payload", ottoPounds(room_lbs)],
      ...(sheet.cargo_weights?.chargeable_kg == null ? [] : [["Commercial chargeable weight", preciseCube.format(sheet.cargo_weights.chargeable_kg) + " kg"]]),
      ["Unused weight allowance", ottoPounds(remaining)], ["Cargo volume", formattedCube],
      ["Main deck", main ? `${deckLabel(main)} · ${ottoPounds(totals.loaded_main_lbs ?? totals.main_lbs)}` : null],
      ["Lower deck", lower ? `${deckLabel(lower)} · ${ottoPounds(totals.loaded_lower_lbs ?? totals.lower_lbs)}` : null],
      ...(consolidation ? [["ULD positions", `${consolidation.occupied} occupied / ${consolidation.available} empty`],
        ["Compatible space in occupied positions", `${preciseCube.format(consolidation.compatible_lbs)} lb · ${preciseCube.format(consolidation.compatible_m3)} m³`]] : []),
      ...(note ? [["Position occupancy", note]] : []),
      ["Main deck structural limit", sheet.main_deck_limit_lbs == null ? null : ottoPounds(sheet.main_deck_limit_lbs)],
      ...(constraint ? [["Limiting constraint", constraint]] : [])])}
    <div class="otto-utilization-grid">
      ${ottoUtilization("Payload utilization", totals.loaded_payload_lbs ?? totals.weight_lbs, room_lbs)}
      ${ottoUtilization("Volume utilization", volume_m3, available_volume_m3)}
    </div>
    ${cargoLoadingBrief(sheet.loading_brief)}
    ${deck ? `<div class="ls-deck otto-load-deck"><div class="ls-deck-scroll">
        ${deckRow(deck.main, byPos, deck.cap, "MAIN", limits, true)}
        ${deck.lower.length ? deckRow(deck.lower, byPos, deck.lcap, "LOWER", limits, true) : ""}
      </div></div>` : positions.length ? `<div class="otto-load-saved">${positions.map(p =>
        `<button type="button" class="btn ghost small" data-pos="${esc(p.pos)}">${esc(p.pos)}</button>`).join("")}</div>` :
      '<p class="muted">No position layout was saved with this release.</p>'}
    <div class="otto-load-inspector" data-load-inspector aria-live="polite">${selectedPos ? ottoLoadInspector(sheet, selectedPos, editable) :
      deck || positions.length ? '<p class="muted">Choose a position to inspect its load and weight limit.</p>' : ""}</div>
    ${figures ? `<h5>Structural weights</h5>${ottoDefinition(checks.map(check => [check.name,
      `${ottoPounds(check.value)} / ${ottoPounds(check.limit)}${check.ok ? "" : " · Limit exceeded"}`]))}
      <h5>Weight and balance</h5>${balance?.available ? ottoDefinition([
        ["Envelope", balance.within_envelope ? "Within modeled envelope" : "Outside modeled envelope · review"],
        ["Profile", balance.provisional ? "Provisional" : "Calculated"],
        ["Zero fuel CG", figures.mac_zfw + "% MAC"], ["Take-off CG", figures.mac_tow + "% MAC"],
        ["Landing CG", figures.mac_ldw + "% MAC"], ["Take-off trim", figures.trim]]) +
        (balance.warnings?.length ? `<ul class="notice">${balance.warnings.map(warning => `<li>${esc(warning)}</li>`).join("")}</ul>` : "") :
        '<p class="muted">Aircraft balance is unavailable for this load.</p>'}
      <p class="muted">PAC checks modeled position weights and cargo volume. Individual piece dimensions and door clearance are unavailable.</p>` :
      '<p class="muted">Structural and balance figures were not saved with this release.</p>'}`;
}

function wireOttoLoad(host, sheet, remove, committed = false) {
  const markSelected = () => host.querySelectorAll("[data-pos]").forEach(button =>
    button.setAttribute("aria-pressed", String(button.dataset.pos === host.dataset.selectedPos)));
  markSelected();
  host.onclick = event => {
    const position = event.target.closest("[data-pos]");
    const deselect = event.target.closest("[data-remove-awb]");
    if (position) {
      host.querySelector("[data-load-inspector]").innerHTML = ottoLoadInspector(sheet, position.dataset.pos, !!remove, committed);
      host.dataset.selectedPos = position.dataset.pos;
      markSelected();
    }
    if (deselect && remove) remove(deselect.dataset.removeAwb);
  };
}

function ottoFrozenLoad(sheet) {
  return sheet ? `<details class="otto-load-frozen" data-frozen-load>
    <summary>Flight loadsheet and cargo manifest</summary>
    ${ottoLoadDeck({...sheet, consolidation: null})}<h5>Cargo manifest</h5>${ottoLoadManifest(sheet)}</details>` : "";
}

function wireOttoFrozenLoads(host, sheets) {
  host.querySelectorAll("[data-frozen-load]").forEach((target, index) => wireOttoLoad(target, sheets[index], null, true));
}
