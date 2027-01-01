/* Shared presentation for retained Otto flight records and release planning. */
function ottoRoutePanel(route, {copy = false} = {}) {
  const hasRoute = typeof route === "string" && route.trim();
  return `<section class="otto-route-panel" aria-label="Filed route">
    <div class="otto-route-panel-head"><h4>Filed route</h4>
      ${hasRoute && copy ? '<button type="button" class="btn ghost small" data-copy-flight-route>Copy Route</button>' : ""}</div>
    ${hasRoute ? `<p class="otto-filed-route" data-filed-route>${esc(route).replace(/\S+/g, token => `<span>${token}</span>`)}</p>`
      : '<p class="muted">No filed route was saved for this flight.</p>'}
    ${hasRoute && copy ? '<output data-copy-result></output>' : ""}</section>`;
}

function ottoUtilization(label, value, limit, detail = "") {
  const percent = limit > 0 && Number.isFinite(value) ? Math.round(100 * value / limit) : null;
  return `<div class="otto-utilization"><span>${esc(label)}</span>
    <strong>${percent == null ? "Unavailable" : percent + "%"}</strong>
    ${percent == null ? "" : `<progress max="100" value="${Math.max(0, Math.min(100, percent))}"
      aria-label="${esc(label)}" aria-valuetext="${percent}%"></progress>`}
    ${detail ? `<small>${esc(detail)}</small>` : ""}</div>`;
}

function ottoDetailUtilization(r) {
  const payload = r.loadsheet?.cargo_weights?.loaded_payload_lbs ?? r.payload_lbs;
  const ratio = (value, limit, display) => value == null || !(limit > 0) ? "" : `${display(value)} / ${display(limit)}`;
  const cube = value => `${cargoNumber(value, 1)} m³`;
  return `<div class="otto-utilization-grid">
    ${ottoUtilization("Payload utilization", payload, r.room_lbs, ratio(payload, r.room_lbs, ottoPounds))}
    ${ottoUtilization("Volume utilization", r.volume_m3, r.available_volume_m3, ratio(r.volume_m3, r.available_volume_m3, cube))}
  </div>`;
}

const ottoEmptyFreight = '<p class="otto-brief-note">Empty positioning flight. No commercial freight is loaded.</p>';
const ottoEmptyEconomics = '<p class="otto-brief-note">Empty positioning incurs operating expenses without commercial freight revenue.</p>';

function ottoDetailOverview(record) {
  const {release:r, timing:t} = record;
  const finance = record.can_view_finance ? r.finance : null;
  return `${r.loading_mode === "positioning" ? ottoEmptyFreight : ""}
    ${ottoDefinition([["Commercial freight", ottoPounds(r.payload_lbs)],
      ["Gross loaded payload", ottoPounds(r.loadsheet?.cargo_weights?.loaded_payload_lbs ?? r.payload_lbs)],
      ["Planned block fuel", ottoPounds(r.fuel?.block)], ["Modeled airborne", aviation.block(r.flight_min)],
      ["Planning method", ottoPlanningMethod(r.planning_method)], ["Schedule network", ottoScheduleNetwork(r.schedule.network)],
      ...(finance?.direct_contribution == null ? [] : [["Estimated direct contribution", ottoSignedMoney(finance.direct_contribution)]])])}
    ${ottoDetailUtilization(r)}
    ${t.actor ? `<p class="otto-brief-note">Dispatched by ${staffPilotLink(t.actor, {at:t.committed_at})}</p>` : ""}
    ${t.issue ? `<p class="notice">${esc(t.issue)}</p>` : ""}`;
}

function ottoDetailLoad(record) {
  const {release:r, settlement} = record;
  const weights = r.loadsheet?.cargo_weights, allocation = r.payload_reconciliation;
  const block = r.fuel?.block, burn = r.fuel_used_lbs;
  const remaining = block == null || burn == null ? null : Math.max(0, block - burn);
  const percent = block > 0 && Number.isFinite(burn) && burn >= 0 && burn <= block ? 100 * burn / block : null;
  const fuelMethod = settlement?.fuel_settlement?.method;
  const fuelReceipt = settlement?.modeled_arrival_fuel_lbs ?? settlement?.fuel_settlement?.in_fob_lbs;
  return `<div class="otto-load-brief"><section class="otto-brief-section"><h4>Payload</h4>
    ${r.loading_mode === "positioning" ? ottoEmptyFreight : ""}
    ${ottoDefinition([["Commercial freight", ottoPounds(r.payload_lbs)], ["ULD tare", ottoPounds(weights?.uld_tare_lbs)],
      ["Gross loaded payload", ottoPounds(weights?.loaded_payload_lbs ?? r.payload_lbs)], ["Maximum applicable payload", ottoPounds(r.room_lbs)],
      ...(allocation ? [["Eligible freight", ottoPounds(allocation.eligible_lbs)], ["Reserved payload", ottoPounds(allocation.reserved_lbs)],
        ["Through payload", ottoPounds(allocation.through_lbs)], ["Unused capacity", ottoPounds(allocation.unused_lbs)],
        ["Allocation result", allocation.constraint, true]] : [])])}
    ${ottoDetailUtilization(r)}${ottoFrozenLoad(r.loadsheet)}</section>
    <section class="otto-brief-section"><h4>Fuel</h4>
    ${ottoDefinition([
      ["Fuel onboard", r.onboard_fuel_lbs == null ? r.fuel_reason || "Unavailable" : ottoPounds(r.onboard_fuel_lbs),
        r.onboard_fuel_lbs == null && !!r.fuel_reason],
      ["Estimated uplift", r.uplift_lbs == null ? "Unavailable" : ottoPounds(r.uplift_lbs)],
      ["Planned block fuel", ottoPounds(block)], ["Modeled fuel consumption", ottoPounds(burn)],
      ["Modeled fuel after airborne burn", ottoPounds(remaining)],
      ...(fuelMethod ? [["Settled fuel method", ({departure_price:"Departure price", weighted_average:"Weighted average"})[fuelMethod] || fuelMethod]] : []),
      ...(fuelReceipt != null ? [["Recorded arrival fuel · modeled", ottoPounds(fuelReceipt)]] : [])])}
    ${percent == null ? "" : `<div class="otto-fuel-model">
      <div class="otto-fuel-bar" aria-hidden="true"><span style="inline-size:${percent}%"></span></div>
      <p><b>${ottoPounds(burn)}</b> modeled consumption <span><b>${ottoPounds(remaining)}</b> modeled remaining</span></p>
      <small>Model based on planned block fuel and modeled consumption.</small></div>`}
    ${settlement?.fuel_settlement?.fallback_reason ? `<p class="otto-brief-note">${esc(settlement.fuel_settlement.fallback_reason)}</p>` : ""}
    </section></div>
    ${record.movements?.length ? `<details class="ops-details"><summary>Recorded cargo movements</summary>
      <ul>${record.movements.map(item => `<li>${trackAwb(item.awb)} · ${esc(item.from_station)} → ${esc(item.to_station)} ·
        ${esc(item.status.replaceAll("_", " ").toLowerCase())} · ${esc(aviation.stamp(item.event_time))}</li>`).join("")}</ul></details>` : ""}`;
}

function ottoDetailRouting(record, route) {
  const r = record.release, plan = r.plan;
  const sector = r.positioning ? {number:r.positioning.sequence, count:r.positioning.sectors.length} : record.rotation_sector;
  return `${ottoRoutePanel(route, {copy:true})}
    ${ottoDefinition([
      ["Planning method", ottoPlanningMethod(r.planning_method)], ["Schedule network", ottoScheduleNetwork(r.schedule.network)],
      ["Modeled airborne", aviation.block(r.flight_min)],
      ...(sector ? [["Itinerary sector", sector.count != null ? `${sector.number} of ${sector.count}` : sector.number]] : []),
      ...(r.planning_method === "simbrief" ? [["SimBrief OFP identifier", plan?.identity]] : []),
      ...(plan?.generated != null ? [["Generated", aviation.stamp(plan.generated)]] : []),
      ...(plan?.provenance ? [["Source", plan.provenance]] : [])])}
    ${ottoPlanningAdvisories(r)}
    ${r.positioning ? ottoItinerary(r.positioning, r.airport_zones, {compact:true, showFinance:false}) : ""}`;
}

async function ottoCopyFiledRoute(route, routeText) {
  if (navigator.clipboard?.writeText) {
    try { await navigator.clipboard.writeText(route); return true; }
    catch { /* The selection also supports browsers that restrict clipboard access. */ }
  }
  const selection = window.getSelection(), range = document.createRange();
  range.selectNodeContents(routeText);
  selection.removeAllRanges();
  selection.addRange(range);
  let copied = false;
  const onCopy = event => {
    if (!event.clipboardData) return;
    event.clipboardData.setData("text/plain", route);
    event.preventDefault();
    copied = true;
  };
  document.addEventListener("copy", onCopy, {once:true});
  try { document.execCommand("copy"); }
  catch { /* Keep the route selected for manual copying. */ }
  finally { document.removeEventListener("copy", onCopy); }
  if (copied) selection.removeAllRanges();
  return copied;
}

function ottoSignedMoney(value) {
  return value == null ? "Unavailable" : (value > 0 ? "+" : "") + ottoMoney(value);
}

function ottoFinanceBrief(finance, {recorded = false, positioning = false, breakEven = null, pricing, cargo, costs} = {}) {
  const basis = recorded ? "Recognized" : "Estimated";
  const primary = [
    [finance?.incomplete ? "Known freight revenue · incomplete" : `${basis} freight revenue`, finance?.recognized_revenue, false],
    ["Direct operating expenses", finance?.direct_expenses, false],
    ["Direct contribution", finance?.direct_contribution, true]
  ];
  const secondary = finance ? ottoFinancialRows(finance, basis).slice(3).map(([label, value]) =>
    positioning && label === "Estimated break-even revenue" ? [label, "Not applicable"] : [label, value]) : [];
  if (!recorded && !positioning) secondary.push(...ottoBreakEvenRows(breakEven));
  if (!recorded && positioning) secondary.push(["Additional cargo revenue needed", "Not applicable"], ["Break-even payload", "Not applicable"]);
  return `${positioning ? ottoEmptyEconomics : ""}
    <dl class="otto-finance-primary">${primary.map(([label, value, signed]) => `<div><dt>${label}</dt>
      <dd${signed && value != null ? ` class="${value > 0 ? "otto-good" : value < 0 ? "otto-alert" : ""}"` : ""}>
        ${signed ? ottoSignedMoney(value) : value == null ? "Unavailable" : ottoMoney(value)}</dd></div>`).join("")}</dl>
    ${pricing ? ottoDefinition([["Calculation", pricing]]) : ""}
    ${finance?.incomplete ? '<p class="notice">Commercial entitlement is incomplete. Contribution is unavailable until it is resolved.</p>' : ""}
    ${ottoDefinition([...secondary, ...(cargo?.interline_revenue_cents == null ? [] :
      [["Internal Interline revenue", ottoMoney(cargo.interline_revenue_cents / 100, 2)]])])}
    ${breakEven ? `<p class="otto-brief-note">${positioning ? "" : esc(breakEven.payload_reason) + " "}
      Allocation basis: ${esc(breakEven.allocation_basis)}.</p>` : ""}
    ${costs && Object.keys(costs).length ? `<details class="ops-details"><summary>${recorded ? "Settled" : "Itemized"} operating expenses</summary>
      ${ottoDefinition(Object.entries(costs).map(([key,value]) =>
        [ottoCostNames[key] || ottoDisplayKey(key), ottoMoney(value, recorded ? 2 : 0)]))}</details>` : ""}`;
}

function ottoDetailFinance(record) {
  const {release:r, settlement, status} = record;
  const positioning = r.loading_mode === "positioning";
  if (settlement || status === "Completed") {
    const shipments = (settlement?.cargo_revenue?.shipments || []).flatMap(result => {
      const shipment = r.shipments.find(item => item.shipment_id === result.shipment_id);
      return shipment ? [{...shipment, sector_revenue:result}] : [];
    });
    return `<h4>Settlement</h4>${ottoEntitlementNotice(record.settlement_entitlement)}
      ${status === "Completed" && !positioning && !record.settlement_entitlement ? "<p>Retained AWB entitlement coverage is unavailable.</p>" : ""}
      ${settlement ? ottoFinanceBrief(settlement.finance, {recorded:true, positioning, cargo:settlement.cargo_revenue, costs:settlement.costs,
        breakEven:r.break_even ? {allocation_basis:r.break_even.allocation_basis, payload_reason:""} : null})
        : "<p>No retained settlement breakdown for this flight.</p>"}
      ${ottoShipmentRevenue(shipments, true)}`;
  }
  return `<h4>Financial estimate${status === "Settling" ? " · settlement pending" : status === "Cancelled" ? " · release cancelled" : ""}</h4>
    ${ottoEntitlementNotice(r)}
    ${ottoFinanceBrief(r.finance, {positioning, breakEven:r.break_even, pricing:r.pricing, cargo:r.cargo_revenue, costs:r.costs})}
    ${!positioning && r.break_even?.fully_allocated_profit < 0 ? '<p class="notice">Estimated expenses exceed revenue.</p>' : ""}
    ${!positioning && r.zero_reason ? `<p class="muted">${esc(r.zero_reason)}</p>` : ""}
    ${ottoShipmentRevenue(r.shipments)}`;
}

function ottoDisplayKey(key) {
  const label = String(key).replaceAll("_", " ");
  return label ? label[0].toUpperCase() + label.slice(1) : "";
}

function ottoDetailHistory(record) {
  const {status, timing:t, release:r} = record;
  const stamp = aviation.stamp;
  const stages = [
    ...(t.committed_at != null ? [["Committed", stamp(t.committed_at)]] : []),
    ...(status === "Committed" ? [["Awaiting departure", stamp(t.out_at)]] : []),
    ...(t.departed_at != null ? [["Departed", stamp(t.departed_at)]] : []),
    ...(status === "Enroute" ? [["Enroute", "Modeled flight in progress"]] : []),
    ...(t.arrived_at != null ? [["Arrived", stamp(t.arrived_at)]] : []),
    ...(status === "Settling" ? [["Settlement pending", "Awaiting settlement"]] : []),
    ...(status === "Completed" ? [[t.completed_at != null || record.settlement ? "Settled" : "Completed", stamp(t.completed_at)]] : []),
    ...(t.issue ? [["Recovery required", t.issue]] : []),
    ...(status === "Cancelled" ? [["Cancelled", "Release closed"]] : [])
  ];
  const events = [...record.events].sort((a, b) => a.occurred_at - b.occurred_at);
  const eventRows = events.map(item => {
    const {reason, issue, ...references} = item.detail || {};
    const details = Object.entries(references).filter(([, value]) => value != null &&
      (!Array.isArray(value) || value.length > 0));
    return `<li><time>${esc(stamp(item.occurred_at))}</time><div><b>${esc(ottoDisplayKey(item.event))}</b>
      <small>${item.actor ? staffPilotLink(item.actor, {at:item.occurred_at}) : "Otto system"}</small>
      ${reason || issue ? `<p>${esc([reason, issue].filter(Boolean).join(" · "))}</p>` : ""}
      ${details.length ? `<details><summary>Audit details</summary>${ottoDefinition(details.map(([key,value]) =>
        [ottoDisplayKey(key), ["planned_arrival","original_ready_at","revised_ready_at"].includes(key) ? stamp(value) :
          typeof value === "object" ? JSON.stringify(value) : value, true]))}</details>` : ""}</div></li>`;
  });
  return `<h4>Flight lifecycle</h4><ol class="otto-sector-timeline otto-lifecycle">${stages.map(([label, detail]) =>
    `<li><b>${esc(label)}</b><small>${esc(detail)}</small></li>`).join("")}</ol>
    ${ottoDefinition([["Planned departure", stamp(t.out_at)], ["Recorded departure", stamp(t.departed_at)],
      ["Estimated arrival", stamp(t.in_at)], ["Recorded arrival", stamp(t.arrived_at)], ["Settlement completed", stamp(events.find(event => event.event === "completed")?.processed_at ?? t.completed_at)],
      ...(t.expedited_at ? [["Expedited arrival requested", stamp(t.expedited_at)]] : []),
      ...(record.turnaround ? [["Ground turnaround", record.turnaround.minutes + " min · " +
          (record.turnaround.profile === "positioning" ? "empty positioning" : record.turnaround.profile)],
        ["Scheduled aircraft ready", stamp(record.turnaround.scheduled_ready_at)],
        ...(record.turnaround.ready_at !== record.turnaround.scheduled_ready_at ?
          [["Turnaround completed early", stamp(record.turnaround.ready_at)]] : [])] : [])])}
    ${t.expedited_at && !events.some(item => item.event === "expedited_arrival_requested") ?
      `<p>Expedited arrival${t.expedited_by ? " · " + staffPilotLink(t.expedited_by, {at:t.expedited_at}) : ""}
        ${t.expedite_reason ? " · " + esc(t.expedite_reason) : ""}</p>` : ""}
    <h4>Operational events</h4>${eventRows.length ? `<ol class="otto-audit-timeline">${eventRows.join("")}</ol>` : "<p>No audit events were retained.</p>"}
    <details><summary>Release identifiers</summary>${ottoDefinition([["Release", record.id, true],
      ["Schedule", r.schedule.id, true], ...(record.settlement?.id ? [["Settlement", record.settlement.id, true]] : [])])}</details>`;
}
