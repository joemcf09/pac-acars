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

function ottoAirportTimes(host, info) {
  if (!host.isConnected) return;
  const {origin, destination, out, arrival, zones, now} = info;
  const reference = aviation.zoned(out, zones[origin])?.day;
  const station = (code, label, at, day) => code ? `<div><dt>${esc(code)} · ${label}</dt>
    <dd>Local now · ${esc(ottoLocalTime(now, zones[code]))}</dd>
    <dd>${at == null ? "Pending plan" : `${aviation.stamp(at)} · ${esc(ottoLocalTime(at, zones[code], day))}`}</dd></div>` : "";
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

function ottoReleaseSummary(host, info = {}) {
  const {route, aircraft, count = 0, pounds = 0, cubic, room, volume, fuel, fob, uplift, block, arrival, review, stale, load, loadState, loadError} = info;
  const capacity = load ? ottoLoadCapacity(load) : null;
  const loaded = load?.totals.loaded_payload_lbs ?? pounds;
  const stamp = aviation.stamp;
  const bar = (label, selected, allowed) => {
    const percent = allowed > 0 && selected != null ? Math.round(100*selected/allowed) : null;
    return `<div class="otto-load-bar"><span>${label}</span><b class="${percent > 100 ? "otto-alert" : ""}">
      ${percent == null ? "Unavailable" : percent + "%"}</b>
      <progress aria-label="${label} utilization" max="100" value="${percent == null ? 0 : Math.min(100, percent)}"
        aria-valuetext="${percent == null ? "Unavailable" : percent + "%"}"></progress></div>`;
  };
  host.innerHTML = `<h3>Release summary</h3>
    <p class="otto-summary-route"><b>${esc(route || "Choose a route")}</b><small>${esc(aircraft || "Choose an aircraft")}</small></p>
    ${ottoDefinition([["Selected AWBs", count], ["Selected weight", ottoPounds(pounds)],
      ...(loaded === pounds ? [] : [["Loaded payload", ottoPounds(loaded)]]),
      ["Maximum allowable payload", ottoPounds(room)], ["Unused weight allowance", room == null ? "Unavailable" : ottoPounds(Math.max(0,room-loaded))]])}
    ${bar("Payload", loaded, room)}${bar("Cargo volume", cubic, volume)}
    ${loadState != null ? ottoDefinition([
      ["Preliminary loadsheet", {valid:"Valid", invalid:"Needs review", pending:"Packing…"}[loadState] || "Awaiting inputs"],
      ...(capacity ? [["ULD positions", capacity.main && capacity.lower ?
        `${capacity.main.used + capacity.lower.used} occupied / ${capacity.main.total + capacity.lower.total - capacity.main.used - capacity.lower.used} available` : null],
        ["Main deck", capacity.main ? `${capacity.main.used} of ${capacity.main.total} occupied` : null],
        ["Lower deck", capacity.lower ? `${capacity.lower.used} of ${capacity.lower.total} occupied` : null],
        ...(load.consolidation ? [["Compatible space in occupied positions",
          `${preciseCube.format(load.consolidation.compatible_lbs)} lb · ${preciseCube.format(load.consolidation.compatible_m3)} m³`]] : []),
        ...(capacity.note ? [["Position occupancy", capacity.note]] : []),
        ...(capacity.constraint ? [["Limiting constraint", capacity.constraint]] : [])] : loadError ? [["Limiting constraint", loadError.message]] : [])
    ]) : ""}
    ${ottoDefinition([["Fuel onboard", fob == null ? "Unavailable" : ottoPounds(fob)],
      ["Estimated block fuel", fuel == null ? "Pending plan" : ottoPounds(fuel)],
      ["Estimated uplift", uplift == null ? "Unavailable" : ottoPounds(uplift)],
      ["Estimated block", block == null ? "Pending plan" : aviation.block(block)],
      ["Estimated arrival", arrival == null ? "Pending plan" : stamp(arrival)]])}
    <div class="otto-summary-finance">
      <h4>Financial estimate</h4>
      ${ottoEntitlementNotice(review)}
      ${ottoDefinition(ottoFinancialRows(review?.finance))}
      ${review?.finance?.incomplete ? '<p class="notice">Some commercial entitlement or planning inputs are unresolved.</p>' : ""}
      <small class="${stale ? "otto-alert" : "muted"}">${review ? "Current release review" : stale ? "Inputs changed. Review the release again." : "Calculated when you review the release."}</small>
    </div>`;
}
