function ottoRangeAdvisory(advisory, ofpValidated = false) {
  if (!advisory) return "";
  const kind = ofpValidated ? "OFP route distance" : "Estimated route distance";
  const recommendation = ofpValidated ? "Validated SimBrief OFP in use." : "Use SimBrief for detailed flight planning.";
  return `<p class="notice"><b>Nominal range advisory.</b> ${kind} ${fmt(Math.round(advisory.distance_nm))} nm.
    Nominal aircraft range ${fmt(Math.round(advisory.nominal_nm))} nm. ${recommendation}</p>`;
}

function ottoLocalTime(at, zone, reference) {
  const local = aviation.zoned(at, zone);
  if (!local) return "Local time unavailable";
  const day = aviation.date(local.day) + aviation.rollover(local.day, reference);
  const abbreviation = /^(GMT|UTC)[+-]/.test(local.zone) ? "" : local.zone + " ";
  return `${day} ${local.clock} ${abbreviation}${local.offset}`;
}

function ottoTimeFact(label, at, zone) {
  const local = aviation.zoned(at, zone);
  const localZone = local && (/^(GMT|UTC)(?:[+-]|$)/.test(local.zone) ? local.offset : local.zone);
  const localTime = local ? `${local.clock} ${localZone}${aviation.rollover(local.day, aviation.day(at))}` : "Local time unavailable";
  return `<div><dt>${esc(label)}</dt><dd>${esc(aviation.stamp(at))}</dd>
    ${at == null ? "" : `<dd class="otto-time-local">${esc(localTime)}</dd>`}</div>`;
}

function ottoAirportTimes(host, info) {
  if (!host.isConnected) return;
  const {origin, destination, out, arrival, zones, now} = info;
  const reference = aviation.zoned(out, zones[origin])?.day;
  const station = (code, label, at, day) => code ? `<div><dt>${esc(code)} · ${label}</dt>
    <dd>Local now · ${esc(ottoLocalTime(now, zones[code]))}</dd>
    ${at == null ? '<dd>Pending plan</dd>' :
      `<dd>${esc(aviation.stamp(at))}</dd><dd>${esc(ottoLocalTime(at, zones[code], day))}</dd>`}</div>` : "";
  host.innerHTML = station(origin, "Planned departure", out) + station(destination, "Estimated arrival", arrival, reference);
  host.hidden = !origin && !destination;
}

function ottoFinancialRows(finance, prefix = "Estimated") {
  if (!finance) return [["Financial estimate", "Pending review"]];
  const amount = value => value == null ? "Unavailable" : ottoMoney(value);
  const rows = [[finance.incomplete ? "Known freight revenue · incomplete" : `${prefix} freight revenue`, amount(finance.recognized_revenue)],
    ["Direct operating expenses", amount(finance.direct_expenses)], ["Direct contribution", amount(finance.direct_contribution)]];
  if (finance.basis === "fin03") rows.push(["Aircraft allocation", amount(finance.aircraft_allocation)],
    ["Fully allocated expenses", amount(finance.fully_allocated_expenses)],
    ["Fully allocated contribution", amount(finance.fully_allocated_contribution)]);
  else rows.push([finance.basis === "mixed" ? "Recorded expenses · mixed basis" : "Recorded expenses · legacy basis", amount(finance.recorded_cost)],
    ["Contribution on recorded basis", amount(finance.recorded_contribution)]);
  if (prefix === "Estimated") rows.push(["Estimated break-even revenue", amount(finance.break_even_revenue)],
    ["Direct contribution per block hour", amount(finance.direct_per_block_hour)],
    ...(finance.basis === "fin03" ? [["Fully allocated contribution per block hour", amount(finance.allocated_per_block_hour)]] : []));
  return rows;
}

function ottoFlightPlanningDetails(host, {plan, capacity, review, stale}) {
  const pounds = value => value == null ? "Unavailable" : ottoPounds(value);
  host.innerHTML = ottoDefinition([
    ["Planning source", review?.plan?.provenance || plan?.planning_source || null],
    ["Planning method", (review?.planning_method || plan?.planning_method) ?
      ottoPlanningMethod(review?.planning_method || plan.planning_method) : null],
    ["Fallback", plan?.estimated_fallback ? "Using PAC estimated planning" : null],
    ["Estimated block", aviation.block(review?.block_min ?? plan?.block_min)],
    ["Fuel onboard", pounds(review?.onboard_fuel_lbs ?? plan?.onboard_fuel_lbs)],
    ["Estimated block fuel", pounds(review?.fuel?.block ?? plan?.fuel?.block)],
    ["Estimated uplift", pounds(review?.uplift_lbs ?? plan?.uplift_lbs)],
    ["Main deck", capacity?.main ? `${capacity.main.used} of ${capacity.main.total} occupied` : null],
    ["Lower deck", capacity?.lower ? `${capacity.lower.used} of ${capacity.lower.total} occupied` : null],
    ["Financial estimate", review ? "Current release review" : stale ?
      "Inputs changed. Review the release again." : "Awaiting release review"]
  ]) + (review?.finance ? `<div class="otto-summary-finance">${ottoEntitlementNotice(review)}
    ${ottoFinanceBrief(review.finance, {positioning:review.loading_mode === "positioning", breakEven:review.break_even})}</div>` : "");
}

function ottoReleaseSummary(host, info = {}) {
  const {route, aircraft, count, pounds, eligible, room, fuel, fob, uplift, block, arrival,
    review, stale, load, loadState, loadError} = info;
  const expanded = host.querySelector("[data-release-extra]")?.open;
  const capacity = load ? ottoLoadCapacity(load) : null;
  const loaded = load?.totals.loaded_payload_lbs ?? load?.totals.weight_lbs;
  const moneyState = review ? (review.finance?.incomplete ? "Current release review · commercial entitlement incomplete" : "Current release review") :
    stale ? "Inputs changed. Review the release again." : "Awaiting release review";
  host.innerHTML = `<h3>Release summary</h3>
    <p class="otto-summary-route">${[route, aircraft].filter(Boolean).map(part => `<span>${esc(part)}</span>`).join("") ||
      '<span>Choose a route and aircraft</span>'}${route && !aircraft ? '<span class="muted">Choose an aircraft</span>' : ""}</p>
    ${ottoDefinition([
      ["Route-compatible inventory", eligible ? `${fmt(eligible.count)} AWBs · ${ottoPounds(eligible.pounds)}` : "Awaiting cargo inventory"],
      ["Selected freight", count == null || pounds == null ? "Awaiting selection" : `${fmt(count)} AWBs · ${ottoPounds(pounds)}`],
      ...(loaded == null || loaded === pounds ? [] : [["Gross loaded payload", ottoPounds(loaded)]]),
      ["Maximum allowable payload", room == null ? "Awaiting plan" : ottoPounds(room)],
      ["Unused weight allowance", room == null || loaded == null ? "Awaiting plan" : ottoPounds(Math.max(0,room-loaded))],
      ["Preliminary loadsheet", {valid:"Valid", invalid:"Needs review", pending:"Packing…", stale:"Stale"}[loadState] || "Awaiting inputs"],
      ["Financial estimate", moneyState]])}
    <div class="otto-utilization-grid">${ottoUtilization("Payload utilization", loaded, room)}
      ${ottoUtilization("Volume utilization", load?.volume_m3, load?.available_volume_m3)}</div>
    <details class="ops-details" data-release-extra ${expanded ? "open" : ""}><summary>Fuel, timing and financial details</summary>
      ${ottoDefinition([
        ["Fuel onboard", fob == null ? "Unavailable" : ottoPounds(fob)],
        ["Estimated block fuel", fuel == null ? "Pending plan" : ottoPounds(fuel)],
        ["Estimated uplift", uplift == null ? "Unavailable" : ottoPounds(uplift)],
        ["Estimated block", block == null ? "Pending plan" : aviation.block(block)],
        ["Estimated arrival", arrival == null ? "Pending plan" : aviation.stamp(arrival)],
        ...(capacity ? [["ULD positions", capacity.main && capacity.lower ?
          `${capacity.main.used + capacity.lower.used} occupied / ${capacity.main.total + capacity.lower.total - capacity.main.used - capacity.lower.used} available` : null],
          ["Main deck", capacity.main ? `${capacity.main.used} of ${capacity.main.total} occupied` : null],
          ["Lower deck", capacity.lower ? `${capacity.lower.used} of ${capacity.lower.total} occupied` : null],
          ...(load.consolidation ? [["Compatible space in occupied positions",
            `${preciseCube.format(load.consolidation.compatible_lbs)} lb · ${preciseCube.format(load.consolidation.compatible_m3)} m³`]] : []),
          ...(capacity.note ? [["Position occupancy", capacity.note]] : []),
          ...(capacity.constraint ? [["Limiting constraint", capacity.constraint]] : [])] :
          loadError ? [["Limiting constraint", loadError.message, true]] : [])])}
      ${review ? `<div class="otto-summary-finance"><h4>Financial estimate</h4>${ottoEntitlementNotice(review)}
        ${ottoFinanceBrief(review.finance, {positioning:review.loading_mode === "positioning", breakEven:review.break_even})}</div>` : ""}
    </details>`;
}
