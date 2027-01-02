/* Staff Finance presentation. All values come from the selected report. */
const financeMoney = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD", maximumFractionDigits: 2});
const financeNumber = new Intl.NumberFormat("en-US", {maximumFractionDigits: 2});
const financeTime = new Intl.DateTimeFormat("en-GB", {dateStyle: "medium", timeStyle: "short", timeZone: "UTC"});
const financeDate = new Intl.DateTimeFormat("en-GB", {dateStyle: "medium", timeZone: "UTC"});
const financeDateTime = value => financeTime.format(new Date(typeof value === "number" ? value * 1000 : value)) + " UTC";

const FINANCE_FIELDS = {
  pilot_capital: ["Starting capital", "$"], pilot_month: ["Flight profit this month", "$"],
  pilot_profit: ["Flight profit all time", "$"], pilot_shared: ["Total shared with pilots", "$"],
  pilot_share: ["Your profit share", "$"], pilot_rate: ["Profit-sharing rate", "%"],
  pilot_accepted: ["Your accepted flights"], pilot_operations: ["Operations this month"],

  revenue: ["Operating revenue", "$"], flight_cost: ["Flight cost", "$"], contribution: ["Flight contribution", "$"],
  direct_contribution: ["Direct operating contribution", "$"], aircraft_allocation: ["Aircraft allocation", "$"],
  direct_expenses: ["Direct operating expenses", "$"], expense_basis: ["Expense basis"], legacy_flights: ["Legacy flights"],
  fin03_flights: ["FIN-03 flights"], unresolved_commercial_flights: ["Unresolved commercial flights"],
  fully_allocated_profit: ["Fully allocated flight profit", "$"],
  flight_margin: ["Flight margin", "%"], operating_expense: ["Operating expense", "$"],
  operating_result: ["Management operating result", "$"], operating_margin: ["Operating margin", "%"],
  treasury_movement: ["Treasury movement", "$"], opening: ["Opening treasury", "$"], closing: ["Closing treasury", "$"],
  current_legacy_treasury: ["Current treasury on legacy basis", "$"], bridge_difference: ["Unexplained bridge difference", "$"],
  outside_as_of: ["Undated or future-dated legacy movements", "$"], stored_profit: ["Stored flight profit", "$"],
  fixed_fleet_expense: ["Fixed fleet and contractual expenses", "$"],
  ground_expense: ["Ground operations expenses", "$"],
  corporate_expense: ["Corporate and administrative expenses", "$"],
  other_company_operating_expense: ["Other company operating expenses", "$"],
  enterprise_ground: ["Enterprise ground operations", "$"],
  enterprise_corporate: ["Enterprise corporate overhead", "$"],
  profit_variance: ["Stored profit variance", "$"], operating_ledger: ["Signed operating postings", "$"],
  treasury_wallet: ["Treasury pilot and staff payouts", "$"], monthly_only_wallet: ["Legacy monthly-only payouts", "$"],
  investing: ["Signed investing movements", "$"], unclassified: ["Unclassified company postings", "$"],
  legacy_monthly_basis: ["Result on legacy monthly basis", "$"], reserve_months: ["Treasury reserve proxy", "months"],
  average_monthly_expense: ["Average monthly operating expense", "$"], revenue_per_bh: ["Revenue / block h", "$"],
  cost_per_bh: ["Cost / block h", "$"], profit_per_bh: ["Contribution / block h", "$"], flights: ["Flights"],
  priced: ["Priced"], cost_covered: ["Cost recorded"], block_hours: ["Block hours", "h"],
  average_block_hours: ["Average block hours", "h"], block_covered: ["Flights with block time"], fuel_covered: ["Burn covered"],
  fuel_burn_lbs: ["Fuel burn", "lb"], fuel_lbs_per_bh: ["Fuel / block h", "lb"], ferry_legs: ["Ferry legs"],
  ferry_cost: ["Ferry cost", "$"], system_operations: ["Automated relocations"], failed: ["Failed"], diverted: ["Diverted"],
  observed_mission_ids: ["Observed completed mission IDs"], cargo_lbs: ["Cargo carried", "lb"], capacity_lbs: ["Covered capacity", "lb"],
  cargo_ton_nm: ["Cargo transport", "short ton-nm"], cargo_tonne_km: ["Cargo transport", "tonne-km"],
  available_ton_nm: ["Available short ton-nm", "short ton-nm"], load_factor: ["Freight load factor (excludes ULD tare)", "%"],
  cargo_legs: ["Cargo legs"], capacity_legs: ["Capacity covered"], distance_legs: ["Distance covered"],
  yield_per_kg: ["Yield / kg", "$"], yield_per_ton_nm: ["Yield / short ton-nm", "$"],
  cost_per_ton_nm: ["Cost / short ton-nm", "$"], cost_per_available_ton_nm: ["Cost / available short ton-nm", "$"],
  fuel_lbs_per_ton_nm: ["Fuel / short ton-nm", "lb"], cargo_revenue: ["Covered cargo revenue", "$"],
  lease_rate: ["Recorded lease rate", "$"], next_payment: ["Next payment", "date"], lease_until: ["Scheduled expiry", "date"],
  amount: ["Signed amount", "$"], treasury_amount: ["Treasury amount", "$"], ts: ["Posted or filed (UTC)", "date"],
  starts_at: ["Starts (UTC)", "date"], ends_at: ["Expires (UTC)", "date"], hourly_rate: ["Block-hour rate", "$"],
  planned_target_value: ["Conditional target value", "$"], target_hours: ["Tier target hours", "h"],
  fuel: ["Fuel", "$"], crew: ["Modeled crew", "$"], maintenance: ["Maintenance", "$"], ownership_cost: ["Ownership", "$"],
  landing_fees: ["Landing fees", "$"], navigation: ["Navigation", "$"], handling: ["Handling", "$"],
  incidents: ["Incidents", "$"], unclassified_flight_cost: ["Unclassified flight cost", "$"], fuel_cost_per_lb: ["Fuel cost / lb", "$"],
  days_since_operation: ["Days since recorded operation"], status: ["Status"], source: ["Source"],
  completion: ["Completion rate", "%"], treasury: ["Closing treasury", "$"], quantity_effect: ["Activity effect", "$"],
  unit_effect: ["Unit cost effect", "$"], change: ["Total change", "$"], fuel_value: ["Observed fuel value", "$"],
  stock_lbs: ["Observed stock", "lb"], delivered_weight_lbs: ["Delivered recorded weight", "lb"], planned_share: ["Share of covered planned value", "%"], availability: ["Current availability", "%"], total: ["Signed amount", "$"],
  treasury_total: ["Treasury amount", "$"], adjusted_operating_result: ["Scenario operating result", "$"],
  adjusted_operating_margin: ["Scenario operating margin", "%"], break_even_load_factor: ["Break-even load factor", "%"]
};
const financeLabel = key => FINANCE_FIELDS[key]?.[0] || key.replaceAll("_", " ").replace(/^./, c => c.toUpperCase());
function financeValue(key, value) {
  if (value == null) return "—";
  if (typeof value !== "number") return String(value);
  const unit = FINANCE_FIELDS[key]?.[1];
  if (unit === "date") return value > 0 ? financeDateTime(value) : "—";
  if (unit === "$") return financeMoney.format(value);
  return financeNumber.format(value) + (unit === "%" ? "%" : unit ? " " + unit : "");
}


const FINANCE_LABELS = {
  enterprise_ground: "Enterprise ground operations",
  enterprise_corporate: "Enterprise corporate overhead",
  key: "Group", reg: "Registration", aircraft: "Aircraft type", type: "Type", contribution: "Contribution",
  flight_margin: "Contribution margin", operating_result: "Operating profit / loss", operating_expense: "Operating expenses",
  current_legacy_treasury: "Treasury balance", reserve_months: "Treasury reserve", load_factor: "Cargo load factor",
  revenue_per_bh: "Revenue / block hour", cost_per_bh: "Cost / block hour", profit_per_bh: "Contribution / block hour",
  flights: "Completed flights", covered: "With amounts", aircraft_commitment: "Commitment", detail_covered: "Cost detail recorded",
  recorded_promises: "Recorded deadlines", overdue_promises: "Past deadline", dwell_hours: "Mean dwell", ts: "Date (UTC)",
  late_awbs: "Late delivered AWBs", late_weight_lbs: "Late delivered weight (lb)",
  treasury_amount: "Treasury movement", planned_target_value: "Conditional target value", planned_share: "Share of covered value",
  approved_aircraft_count: "Approved aircraft", in_service: "Aircraft in service", available: "Available aircraft",
  covered_contracts: "Contracts with rates", quantity_effect: "Activity effect", unit_effect: "Unit rate effect",
  kind: "Type", class: "Classification", report: "Report", trend_offset: "History window", dataset: "Dataset",
  delta: "Variance", amount_count: "With amounts", owned: "Owned", human: "Crewed flights", system: "Automated ferries", otto: "Otto flights", otto_cargo: "Otto cargo flight", otto_positioning: "Otto positioning",
  otto_cargo_expedited: "Otto cargo (expedited)", otto_positioning_expedited: "Otto positioning (expedited)",
  otto_unscheduled_cargo: "Unscheduled Cargo", otto_unscheduled_cargo_expedited: "Unscheduled Cargo (expedited)"
};
const FINANCE_OTHER_UNITS = {
  dwell_hours: "h", matched_fuel_lbs: "lb", matched_fuel_cost: "$", treasury_movement_proxy: "$",
  revenue_delta: "$", expense_delta: "$", currency: "$"
};
const FINANCE_UNIT_RATES = new Set(["revenue_per_bh", "cost_per_bh", "profit_per_bh", "hourly_rate"]);
const FINANCE_RESULTS = new Set(["contribution", "operating_result", "operating_margin", "flight_margin",
  "profit_per_bh", "adjusted_operating_result", "adjusted_operating_margin", "pilot_month", "pilot_profit"]);
const FINANCE_SIGNED = new Set(["amount", "treasury_amount", "treasury_total", "treasury_movement", "treasury_movement_proxy",
  "delta", "quantity_effect", "unit_effect", "change", "profit_variance", "bridge_difference", "investing", "operating_ledger", "treasury_wallet", "unclassified"]);
const financeCompactMoney = [1, 2].map(digits => new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: digits
}));
const financeShortNumber = new Intl.NumberFormat("en-US", {notation: "compact", maximumFractionDigits: 1});
const financeWholeMoney = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD", maximumFractionDigits: 0});
const financeCollator = new Intl.Collator("en", {numeric: true, sensitivity: "base"});
const financeNumberIsSet = value => typeof value === "number" && Number.isFinite(value);
const financeUnit = key => FINANCE_FIELDS[key]?.[1] || FINANCE_OTHER_UNITS[key];

function financeMeaning(key) {
  return FINANCE_LABELS[key] || financeLabel(key);
}

function financeDisplay(key, value, {compact = false, signed = false} = {}) {
  if (value == null) return "N/A";
  if (!financeNumberIsSet(value)) return String(value);
  if (financeUnit(key) === "date") return value > 0 ? financeDateTime(value) : "N/A";
  let formatted;
  if (financeUnit(key) === "$" && compact) {
    if (FINANCE_UNIT_RATES.has(key)) formatted = financeWholeMoney.format(value) + "/hr";
    else if (Math.abs(value) >= 1000) formatted = financeCompactMoney[Math.abs(value) >= 1e6 ? 1 : 0].format(value);
  }
  return (signed && value > 0 ? "+" : "") + (formatted || financeValue(key, value));
}

function financeTone(key, value) {
  if (!financeNumberIsSet(value)) return "missing";
  if (key === "bridge_difference" || key === "profit_variance") return value === 0 ? "neutral" : "caution";
  if (FINANCE_RESULTS.has(key) || ["amount", "treasury_amount", "treasury_total", "treasury_movement", "treasury_movement_proxy"].includes(key))
    return value < 0 ? "loss" : value > 0 ? "gain" : "neutral";
  if (key === "current_legacy_treasury" && value < 0) return "loss";
  return "neutral";
}

function financeVarianceTone(key, value) {
  const favor = FINANCE_RESULTS.has(key) ? value : key === "cost_per_bh" ? -value : 0;
  return favor > 0 ? "gain" : favor < 0 ? "loss" : "neutral";
}

function financeVariance(key, delta) {
  if (!delta || !financeNumberIsSet(delta.difference)) return "";
  const value = delta.difference;
  const tone = financeVarianceTone(key, value);
  const change = key.endsWith("_margin") ?
    (value > 0 ? "+" : "") + financeNumber.format(value) + " pp" :
    financeDisplay(key, value, {compact: true, signed: true});
  const relative = financeNumberIsSet(delta.percent) ? ` · ${financeNumber.format(Math.abs(delta.percent))}%` : "";
  const movement = value > 0 ? "Increase" : value < 0 ? "Decrease" : "Unchanged";
  return `<small class="finance-variance" data-tone="${tone}"
    title="${esc(movement + " versus comparison period" + (tone === "gain" ? ", favorable" : tone === "loss" ? ", adverse" : ""))}">
    <span aria-hidden="true">${value > 0 ? "↑" : value < 0 ? "↓" : "–"}</span>
    <span class="finance-sr">${movement}. </span>${esc(change + relative)}</small>`;
}

function financeCards(values, keys, {changes = {}, definitions = {}, captions = {}, columns = keys.length, compact = true, signed = false} = {}) {
  return `<div class="finance-kpis" style="--fin-columns:${columns}">${keys.map(key => {
    const value = values[key], missing = value == null;
    const full = financeDisplay(key, value, {signed: signed || FINANCE_SIGNED.has(key)});
    const abbreviation = financeDisplay(key, value, {compact, signed: signed || FINANCE_SIGNED.has(key)});
    const note = captions[key] || (missing ? "Unavailable for this selection" : "");
    return `<div class="finance-kpi" data-fin-metric="${key}" data-tone="${financeTone(key, value)}"
      title="${esc([financeMeaning(key), full, definitions[key]?.basis].filter(Boolean).join(" · "))}">
      <span class="finance-kpi-label">${esc(financeMeaning(key))}</span>
      <strong><span aria-hidden="true">${esc(abbreviation)}</span><span class="finance-sr">${esc(full)}</span></strong>
      ${note ? `<small>${esc(note)}</small>` : ""}${financeVariance(key, changes[key])}</div>`;
  }).join("")}</div>`;
}

function financeState(text, kind = "empty") {
  const role = kind === "error" ? "alert" : kind === "loading" ? "status" : "note";
  return `<p class="finance-state${kind === "unavailable" ? " notice" : ""}" data-state="${kind}" role="${role}">${esc(text)}</p>`;
}

function financeDisclosure(title, html, attrs = "") {
  return `<details class="finance-disclosure" ${attrs}><summary>${esc(title)}</summary><div class="finance-disclosure-body">${html}</div></details>`;
}

function financeTable(title, rows, cols, action = "", opts = {}) {
  const label = opts.labels || {};
  const styles = (opts.layout ? ` finance-table-${opts.layout}` : "") + (opts.pinned ? " finance-table-pinned" : "");
  const scrollHint = opts.pinned ? '<p class="finance-scroll-note">Scroll for more columns</p>' : "";
  const heading = title ? `<h3>${esc(title)}</h3>` : "";
  if (!rows?.length) return `<section class="finance-panel">${heading}${financeState(opts.empty || "No matching retained records.")}</section>`;
  const sortable = opts.server || (opts.sortable ? Object.fromEntries(cols.map(key => [key, key])) : {});
  const numeric = new Set(cols.filter(key => rows.some(row => financeNumberIsSet(row[key])) || financeUnit(key)));
  const descriptions = opts.description ? `<p class="finance-caption">${esc(opts.description)}</p>` : "";
  return `<section class="finance-panel">${heading}${descriptions}${scrollHint}
    <div class="finance-table${styles}" role="region" aria-label="${esc(title || opts.region || "Report table")}" tabindex="0">
      <table${opts.server ? ' data-fin-order="server"' : ""}>
        <thead><tr>${cols.map(key => {
          const name = label[key] || financeMeaning(key), sort = sortable[key];
          const direction = sort && opts.sort === sort ? opts.direction === "asc" ? "ascending" : "descending" : null;
          return `<th scope="col"${direction ? ` aria-sort="${direction}"` : ""}
            class="${numeric.has(key) ? "finance-numeric" : ""}">${sort ?
              `<button type="button" data-fin-sort="${esc(sort)}" data-numeric="${numeric.has(key)}" aria-label="Sort by ${esc(name)}">
                ${esc(name)} <span aria-hidden="true">${direction === "ascending" ? "↑" : direction === "descending" ? "↓" : "↕"}</span></button>`
              : esc(name)}</th>`;
        }).join("")}${action ? '<th scope="col" class="finance-row-action"><span class="finance-sr">Detail</span></th>' : ""}</tr></thead>
        <tbody>${rows.map((row, index) => `<tr${row.emphasis ? ` class="finance-${esc(row.emphasis)}"` : ""}>${cols.map((key, column) => {
          const value = row[key], field = row.metricKey && key !== "metric" ? row.metricKey : key;
          const cell = column === 0 && opts.rowHead ? "th" : "td";
          const tone = key === "delta" ? financeVarianceTone(field, value) : financeTone(field, value);
          const signed = FINANCE_SIGNED.has(field) || key === "delta" || opts.signed?.includes(key);
          const displayed = key === "delta" && field.endsWith("_margin") && financeNumberIsSet(value)
            ? `${value > 0 ? "+" : ""}${financeNumber.format(value)} pp` : financeDisplay(field, value, {signed});
          return `<${cell}${cell === "th" ? ' scope="row"' : ""} class="${numeric.has(key) ? "finance-numeric" : ""}"
            data-tone="${tone}" data-value="${esc(value ?? "")}">${["actor", "pilot_id", "pilot", "subject"].includes(key) && PILOT_ID_PATTERN.test(String(value))
              ? staffPilotLink(value, {at:row.time || row.at, label:displayed}) : esc(displayed)}</${cell}>`;
        }).join("")}${action ? `<td class="finance-row-action"><button type="button" class="finance-button finance-quiet"
          data-fin-detail="${index}">${esc(action)}</button></td>` : ""}</tr>`).join("")}</tbody>
      </table></div></section>`;
}

function financeSortTable(button) {
  const head = button.closest("th"), table = head.closest("table");
  const index = head.cellIndex, numeric = button.dataset.numeric === "true";
  const ascending = head.getAttribute("aria-sort") !== "ascending";
  const rows = [...table.tBodies[0].rows];
  const valueOf = row => row.cells[index].dataset.value;
  rows.sort((a, b) => {
    const first = valueOf(a), second = valueOf(b);
    if (!first || !second) return Number(!first) - Number(!second);
    const order = numeric ? Number(first) - Number(second) : financeCollator.compare(first, second);
    return ascending ? order : -order;
  });
  table.tHead.querySelectorAll("[aria-sort]").forEach(cell => cell.removeAttribute("aria-sort"));
  table.tHead.querySelectorAll("[data-fin-sort] span").forEach(symbol => { symbol.textContent = "↕"; });
  head.setAttribute("aria-sort", ascending ? "ascending" : "descending");
  button.querySelector("span").textContent = ascending ? "↑" : "↓";
  table.tBodies[0].append(...rows);
}

function financeSeries(key, value) {
  if (key === "operating_result" || key === "contribution") return value < 0 ? "loss" : "gain";
  if (["operating_expense", "flight_cost", "fuel", "maintenance", "cost_per_bh"].includes(key)) return "expense";
  if (["operating_margin", "capacity_lbs", "treasury"].includes(key)) return "secondary";
  return "revenue";
}

function financePlot(title, rows, keys, {kind = "line", detail = false, chartUnit = "USD", timeKey = null} = {}) {
  const points = rows.flatMap(row => keys.map(key => row[key]).filter(financeNumberIsSet));
  if (!points.length) return `<figure class="finance-panel finance-plot"><figcaption><h3>${esc(title)}</h3></figcaption>
    ${financeState("No recorded values in this interval.")}</figure>`;
  const rawMin = Math.min(0, ...points), rawMax = Math.max(0, ...points);
  const span = rawMax - rawMin || 1;
  const magnitude = 10 ** Math.floor(Math.log10(span / 4));
  const step = [1, 2, 2.5, 5, 10].find(factor => factor * magnitude >= span / 4) * magnitude;
  const min = Math.floor(rawMin / step) * step, max = Math.max(min + step, Math.ceil(rawMax / step) * step);
  const left = 69, right = 612, top = 13, bottom = 183;
  const y = value => bottom - (value - min) / (max - min) * (bottom - top);
  const stride = (right - left) / rows.length;
  const duration = timeKey ? rows.at(-1)[timeKey] - rows[0][timeKey] : 0;
  const x = index => duration ? left + 30 + (right - left - 60) *
    (rows[index][timeKey] - rows[0][timeKey]) / duration : left + stride * (index + .5);
  const barWidth = Math.min(32, stride * .65 / keys.length);
  const ticks = [];
  for (let index = 0; index <= Math.round((max - min) / step); index++) {
    const value = min + index * step, point = y(value);
    ticks.push(`<line x1="${left}" x2="${right}" y1="${point}" y2="${point}" class="${Math.abs(value) < step / 100 ? "finance-axis" : "finance-gridline"}"/>
      <text x="${left - 10}" y="${point + 4}" text-anchor="end">${esc(financeShortNumber.format(value))}</text>`);
  }
  const marks = keys.map((key, series) => rows.map((row, index) => {
    const value = row[key];
    if (!financeNumberIsSet(value)) return "";
    const tone = financeSeries(key, value), mark = `${row.label} · ${financeMeaning(key)} · ${financeDisplay(key, value)}`;
    const px = x(index), py = y(value), css = `finance-mark finance-${tone}${row.incomplete ? " finance-incomplete" : ""}`;
    if (kind === "bar") {
      const zero = y(0), bx = px + (series - keys.length / 2) * barWidth;
      return value === 0 ?
        `<line class="${css} finance-zero" x1="${bx + 2}" x2="${bx + barWidth - 2}" y1="${zero}" y2="${zero}" data-value="0"><title>${esc(mark)}</title></line>` :
        `<rect class="${css}" x="${bx + 1}" y="${Math.min(py, zero)}" width="${barWidth - 2}"
          height="${Math.abs(py - zero)}" rx="2" data-value="${value}"><title>${esc(mark)}</title></rect>`;
    }
    const previous = rows[index - 1]?.[key];
    let segment = "";
    if (financeNumberIsSet(previous)) {
      const line = (startX, startY, endX, endY, segmentTone) =>
        `<line class="finance-mark finance-line finance-${segmentTone}${row.incomplete ? " finance-incomplete" : ""}"
          x1="${startX}" y1="${startY}" x2="${endX}" y2="${endY}"/>`;
      const previousX = x(index - 1), previousTone = financeSeries(key, previous);
      if (previousTone !== tone && value !== previous) {
        const crossing = previousX + (px - previousX) * previous / (previous - value);
        segment = line(previousX, y(previous), crossing, y(0), previousTone) + line(crossing, y(0), px, py, tone);
      } else segment = line(previousX, y(previous), px, py, tone);
    }
    return segment + `<circle class="${css} finance-point" cx="${px}" cy="${py}" r="4.4" data-value="${value}"><title>${esc(mark)}</title></circle>`;
  }).join("")).join("");
  const labelIndexes = duration && rows.length > 5
    ? new Set(Array.from({length: 5}, (_, i) => Math.round(i * (rows.length - 1) / 4))) : null;
  let lastLabel = -100;
  const labels = rows.map((r, i) => {
    if (labelIndexes && (!labelIndexes.has(i) || x(i) - lastLabel < 65)) return "";
    lastLabel = x(i);
    const label = r.label.replace(/^(20)(\d{2}) (Q\d)$/, "$3 ’$2");
    return `<text x="${x(i)}" y="208" text-anchor="middle" class="${r.incomplete ? "finance-tick-partial" : ""}">${esc(label)}${r.incomplete ? "*" : ""}</text>`;
  });
  const legend = keys.map(key => `<span><i class="finance-${financeSeries(key, 1)}"></i>${esc(financeMeaning(key))}${key === "operating_result" ? ' <small>(loss in red)</small>' : ""}</span>`);
  return `<figure class="finance-panel finance-plot"><figcaption><h3>${esc(title)}</h3><span>${esc(chartUnit)}</span></figcaption>
    <div class="finance-legend">${legend.join("")}</div>
    <svg viewBox="0 0 625 220" role="img" aria-label="${esc(title + ", " + chartUnit + ". Values available in the report table.")}">
      ${ticks.join("")}${marks}${labels.join("")}</svg>
    ${rows.some(r => r.incomplete) ? '<small class="finance-chart-note">* Incomplete or elapsed period</small>' : ""}
    ${detail ? financeDisclosure("Chart values", financeTable("", rows.map(r => ({...r, period_label: r.label +
      (r.incomplete ? " · elapsed" : "")})), ["period_label", ...keys], "", {region: "Chart values", labels: {period_label: "Period"}})) : ""}</figure>`;
}

function financeBars(title, rows, key, {expense = false, note = ""} = {}) {
  const covered = rows.filter(row => financeNumberIsSet(row[key]));
  if (!covered.length) return `<section class="finance-panel"><h3>${esc(title)}</h3>${financeState("No recorded values.")}</section>`;
  const min = Math.min(0, ...covered.map(r => r[key])), max = Math.max(0, ...covered.map(r => r[key]));
  const span = max - min || 1, zero = -min / span * 100;
  return `<section class="finance-panel finance-breakdown"><h3>${esc(title)}</h3>
    ${note ? `<p class="finance-caption">${esc(note)}</p>` : ""}
    <ul>${covered.map(row => {
      const value = row[key], width = Math.abs(value) / span * 100;
      const tone = value === 0 ? "secondary" : expense ? value < 0 ? "gain" : "expense" : value < 0 ? "loss" : "gain";
      return `<li><span class="finance-bar-label" title="${esc(row.label)}">${esc(row.label)}</span>
        <span class="finance-bar-track" aria-hidden="true" style="--fin-zero:${zero}%"><i class="finance-${tone}"
          style="--fin-start:${value < 0 ? zero - width : zero}%;--fin-size:${width}%"></i></span>
        <strong title="${esc(financeDisplay(key, value, {signed: !expense}))}">${esc(financeDisplay(key, value, {compact: true, signed: !expense}))}</strong></li>`;
    }).join("")}</ul></section>`;
}

const FINANCE_GROUP_COLS = ["key", "flights", "priced", "block_hours", "revenue", "flight_cost", "contribution",
  "flight_margin", "revenue_per_bh", "cost_per_bh", "profit_per_bh"];
const FINANCE_CARGO_COLS = ["cargo_lbs", "capacity_lbs", "capacity_legs", "load_factor", "cargo_ton_nm", "available_ton_nm",
  "yield_per_kg", "yield_per_ton_nm", "cost_per_ton_nm", "cost_per_available_ton_nm"];
const FINANCE_COST_COLS = ["source", "priced", "detail_covered", "fuel", "crew", "maintenance", "ownership_cost", "landing_fees",
  "navigation", "handling", "incidents", "unclassified_flight_cost", "inventory_settlements", "fuel_fallbacks", "fuel_cost_per_lb"];
const FINANCE_POSTINGS = ["kind", "class", "count", "amount_count", "amount"];
const FINANCE_PRIMARY = ["revenue", "operating_expense", "operating_result", "operating_margin"];

function financeCoverageNote(data) {
  if (!data || !((data.fin03_flights || 0) + (data.legacy_flights || 0))) return "";
  return `<p class="finance-caption">Expense basis · ${fmt(data.legacy_flights || 0)} legacy flights · ${fmt(data.fin03_flights || 0)} FIN-03 flights.
    ${data.legacy_flights && data.fin03_flights ? "Recorded totals combine legacy costs and FIN-03 direct expenses." : ""}
    ${data.fin03_flights ? "FIN-03 aircraft allocations are management figures. Contractual rent remains in company postings." : ""}
    ${data.unresolved_commercial_flights ? `${fmt(data.unresolved_commercial_flights)} flights have unresolved commercial entitlement.` : ""}</p>`;
}

function financeOverview(data) {
  const current = {...data.metrics, label: data.period.label, incomplete: data.period.incomplete};
  const compatible = !data.comparison || data.metrics.expense_basis === data.comparison.expense_basis && data.metrics.expense_basis !== "mixed";
  const prior = compatible && data.comparison && FINANCE_PRIMARY.some(key => financeNumberIsSet(data.comparison[key])) ?
    {...data.comparison, label: data.comparison_period.label, incomplete: data.comparison_period.incomplete} : null;
  const missingPrior = data.comparison_period && !prior ? '<p class="finance-caption">No comparable prior-period observations.</p>' : "";
  const operations = data.operations.map(row => ({...row, source: financeMeaning(row.source)}));
  const available = financeSections().map(([key]) => key);
  const jump = (key, title) => available.includes(key) ? `<button type="button" class="finance-inline-link" data-fin-jump="${key}">${title} →</button>` : "";
  return financeCoverageNote(data.metrics) + financeCards(data.metrics, FINANCE_PRIMARY, {changes: data.changes, definitions: data.definitions})
    + `<div class="finance-split finance-executive">
        <div>${financePlot("Operating comparison", prior ? [prior, current] : [current],
          FINANCE_PRIMARY.slice(0, 3), {kind: "bar", detail: true})}${missingPrior}</div>
        <section class="finance-panel finance-liquidity"><h3>Treasury & liquidity</h3>
          ${financeCards({...data.treasury, treasury_movement: data.metrics.treasury_movement},
            ["current_legacy_treasury", "treasury_movement", "reserve_months"], {columns: 1, changes: data.changes,
              captions: {current_legacy_treasury: "Legacy treasury basis", treasury_movement: "Includes investing",
                        reserve_months: "Modeled expense coverage at period close"}})}</section>
      </div>
      <section class="finance-panel finance-operations"><div class="finance-section-heading"><h3>Flight activity</h3>
        <div>${jump("network", "Cargo metrics")}${jump("fleet", "Fleet utilization")}</div></div>
        ${financeCards(data.metrics, ["flights", "block_hours", "revenue_per_bh", "cost_per_bh", "profit_per_bh"],
          {changes: data.changes, definitions: data.definitions})}</section>
      ${financeTable("Human and modeled operations", operations,
        ["source", "flights", "block_hours", "revenue", "flight_cost", "contribution"],
        "", {labels: {source: "Operation type"}})}
      ${data.metrics.allocation_covered ? `<section class="finance-panel"><h3>Covered flight economics</h3>
        <p class="finance-caption">${fmt(data.metrics.allocation_covered)} flights with approved hourly profiles.
        Aircraft allocations are management figures. Contractual rent remains in company postings.</p>
        ${financeCards(data.metrics, ["direct_expenses", "direct_contribution", "aircraft_allocation", "fully_allocated_profit"],
          {definitions: data.definitions})}</section>` : ""}
      ${financeDisclosure("Flight coverage and efficiency", financeTable("Operational detail", operations,
        ["source", "priced", "cost_covered", "block_covered", "average_block_hours", "revenue_per_bh",
          "cost_per_bh", "profit_per_bh", "fuel_burn_lbs", "fuel_lbs_per_bh", "ferry_legs", "ferry_cost",
          "system_operations", "failed", "diverted", "observed_mission_ids"]))}`;
}

function financeStatementRows(keys, current, prior = null) {
  const totals = new Set(["contribution", "operating_result", "opening", "closing", "treasury_movement"]);
  const sublines = new Set(["flight_cost", "operating_ledger", "treasury_wallet", "investing", "unclassified", "profit_variance"]);
  return keys.map(key => {
    const selected = current[key], previous = prior?.[key];
    return {metric: financeMeaning(key), metricKey: key, selected, previous,
      delta: financeNumberIsSet(selected) && financeNumberIsSet(previous) ? selected - previous : null,
      emphasis: totals.has(key) ? "total-row" : sublines.has(key) ? "sub-row" : ""};
  });
}

function financeStatements(data) {
  const statement = ["revenue", "flight_cost", "contribution", "operating_ledger", "treasury_wallet", "operating_expense",
    "operating_result", "operating_margin"];
  for (const key of ["enterprise_ground", "enterprise_corporate"]) {
    if (financeNumberIsSet(data.metrics[key]) || financeNumberIsSet(data.comparison?.[key])) {
      statement.splice(statement.indexOf("operating_ledger") + 1, 0, key);
    }
  }
  const prior = data.metrics.expense_basis !== "mixed" && data.metrics.expense_basis === data.comparison?.expense_basis ? data.comparison : null;
  const columns = prior ? ["metric", "selected", "previous", "delta"] : ["metric", "selected"];
  const options = {layout: "statement", rowHead: true, labels: {metric: "Line item", selected: "Selected period",
    previous: data.comparison_period?.label || "Comparison", delta: "Variance"}};
  const movement = ["opening", "contribution", "profit_variance", "operating_ledger", "treasury_wallet", "investing",
    "unclassified", "treasury_movement", "bridge_difference", "closing"];
  const balances = {...data.metrics, ...data.treasury};
  const rollout = data.enterprise_activation
    ? '<p class="finance-caption">Enterprise posting began ' + esc(data.enterprise_activation) +
      ' UTC. Enterprise lines are included in signed operating postings.</p>' : "";
  const breakdown = ["fixed_fleet_expense", "ground_expense", "corporate_expense", "other_company_operating_expense"];
  const enterpriseBreakdown = financeNumberIsSet(data.metrics.ground_expense)
    ? financeTable("Company operating expense breakdown", financeStatementRows(breakdown, data.metrics, prior),
      columns, "", options) : "";
  return financeCoverageNote(data.metrics) + rollout + financeCards(balances, ["current_legacy_treasury", "closing", "reserve_months"], {
    captions: {current_legacy_treasury: "Legacy treasury basis", closing: "Selected period ending balance", reserve_months: "Modeled expense coverage"}
  }) + `<div class="finance-split finance-statements">
      ${financeTable("Management statement", financeStatementRows(statement, data.metrics, prior), columns, "", options)}
      ${financeTable("Simulated treasury bridge", financeStatementRows(movement, balances), ["metric", "selected"], "",
        {...options, description: "Investing includes acquisitions, conversions and sales."})}</div>`
    + enterpriseBreakdown
    + financeTable("Financial position · current fleet", data.position.holdings, ["ownership", "status", "aircraft", "fuel_observed", "fuel_value"],
      "", {description: "Current fleet and observed fuel inventory. Historical valuations and liabilities are unavailable."})
    + financeDisclosure("Revenue by operating activity", "", 'data-fin-statement="activity"')
    + financeDisclosure("Flight cost breakdown", "", 'data-fin-statement="costs"')
    + financeDisclosure("Company postings, payroll and reconciliation", financeTable("Company postings", data.company_ledger, FINANCE_POSTINGS)
      + financeTable("Pilot wallet treatment", data.wallet, ["kind", "count", "amount"])
      + financeTable("Reporting basis adjustments", financeStatementRows(["stored_profit", "monthly_only_wallet", "legacy_monthly_basis",
        "average_monthly_expense", "outside_as_of"], balances), ["metric", "selected"], "", options)
      + `<p class="finance-caption">Current starting capital ${esc(financeMoney.format(data.treasury.starting_capital))}.
        Undated treasury records ${data.treasury.undated}. Linked payroll entries with missing PIREPs ${data.orphaned_payroll}.</p>`);
}

function financeGroup(report, data, query) {
  const fleet = report === "fleet";
  const rows = data.rows.map(r => ({...r, key: fleet ? r.registration || r.key || "Unallocated" :
    r.dep && r.arr ? `${r.dep} → ${r.arr}` : r.key || "Unallocated"}));
  const bestAndWorst = rows.filter(r => financeNumberIsSet(r.contribution)).sort((a, b) => b.contribution - a.contribution);
  const ranking = [...new Set([...bestAndWorst.slice(0, 3), ...bestAndWorst.slice(-3)])]
    .map(row => ({label: row.key, contribution: row.contribution}));
  const origin = fleet ? "Historical fleet economics" : "Historical network economics";
  const group = query.get("group");
  const columns = ["key", ...(fleet && group === "asset" ? ["aircraft"] : []), "flights", "expense_basis", "fin03_flights", "block_hours",
    ...(fleet ? ["cost_per_bh"] : ["load_factor"]), "revenue", "flight_cost", "contribution", "fully_allocated_profit"];
  const sort = {key: "key", flights: "flights", block_hours: "hours", revenue: "revenue", flight_cost: "cost", contribution: "contribution"};
  const qualifier = fleet ? "Contribution before unallocated company spend. Inspect a row for recorded unit economics and coverage." :
    "Directional flown activity. Inspect a row for weight, distance, yield and capacity coverage.";
  const tables = financeTable(origin, rows, columns, "Inspect", {server: sort, sort: query.get("sort"),
    direction: query.get("direction"), pinned: true, labels: {key: {type: "Aircraft type", asset: "Aircraft", ownership: "Ownership",
      route: "Route", service: "Service", activity: "Activity"}[group] || "Group"}, description: qualifier});
  const chart = financeBars("Contribution on recorded expense basis", ranking, "contribution",
    {note: data.truncated ? "Highest and lowest contributions on the displayed page." : "Highest and lowest recorded contributions."});
  const unallocated = financeDisclosure("Unallocated company postings",
    financeTable("Company postings", data.unallocated_breakdown, FINANCE_POSTINGS));
  if (fleet) {
    return financeCards(data.position, ["in_service", "available", "availability", "fuel_observed", "fuel_value"], {
      captions: {availability: "Current observation", fuel_value: "Covered owned aircraft"}
    }) + tables + chart
      + financeTable("Fleet and lease terms · current snapshot", data.current.rows,
        ["reg", "type", "status", "ownership", "days_since_operation", "lease_rate", "next_payment", "lease_until"],
        "", {sortable: true, description: "Historical aircraft can appear in the economics table even after leaving the current fleet."})
      + unallocated;
  }
  return tables + chart + financeTable("Dated service completion", data.schedule.rows,
      ["service", "mature", "completed", "completion", "pending", "immature", "cancelled", "withdrawn", "pruned", "documented"],
      "", {sortable: true, empty: data.schedule.reason, description: data.schedule.rows?.length ? data.schedule.reason : ""})
    + `<div class="finance-split finance-even">
        ${financeTable("Current unreserved station stock", data.stock,
          ["status", "shipment_records", "stock_lbs", "recorded_promises", "overdue_promises", "dwell_covered", "dwell_hours", "dwell_over_72h"],
          "", {empty: "No current stock for this view.", description: "Current inventory and covered delivery promises."})}
        ${financeTable("Retained delivery records", data.retained_deliveries ? [data.retained_deliveries] : [],
          ["shipment_records", "delivered_weight_lbs", "late_awbs", "late_weight_lbs"], "", {empty: "No retained delivery records for this view."})}
      </div>` + unallocated;
}

function financeCommercial(data) {
  const contracts = data.rows || [], customers = data.customers || [];
  const portfolio = data.totals ? financeCards(data.totals, ["contracts", "customers", "covered_contracts", "planned_target_value"], {
    captions: {planned_target_value: "Recorded rate × tier target"}
  }) + financeTable("Awarded ACMI terms", contracts,
    ["customer", "contract", "status", "ends_at", "approved_aircraft_count", "target_hours", "hourly_rate", "planned_target_value"],
    "Inspect", {sortable: true, labels: {ends_at: "Expiry", approved_aircraft_count: "Aircraft"},
      description: "Applicable awarded terms. Inspect an agreement for aircraft types, effective dates and cost responsibilities."})
    + financeTable("Conditional exposure by customer", customers,
      ["customer", "contracts", "covered_contracts", "planned_target_value", "planned_share"], "", {sortable: true})
    + `<p class="finance-caption">${esc(data.reason)}</p>` : financeState(data.reason, "unavailable");
  return portfolio + financeTable("Partner crew placement activity", data.crew_placement,
    ["flights", "block_hours", "revenue", "flight_cost", "contribution"],
    "", {description: "Separate from managed ACMI contract terms."});
}

function financeCosts(data) {
  const lines = data.flight_costs.map(row => ({...row, ownership_cost: row.ownership, source: financeMeaning(row.source)}));
  const coverage = Object.fromEntries(["fin03_flights", "legacy_flights", "unresolved_commercial_flights"].map(key =>
    [key, lines.reduce((sum, row) => sum + (row[key] || 0), 0)]));
  const variance = data.variances.flatMap(row => [["Operating cost", row.flight], ["Fuel", row.fuel]]
    .filter(([, values]) => values).map(([driver, values]) => ({source: financeMeaning(row.source), driver, ...values})));
  const keys = ["fuel", "crew", "maintenance", "ownership_cost", "landing_fees", "navigation", "handling", "incidents", "unclassified_flight_cost"];
  const categories = keys.flatMap(key => {
    const values = lines.map(row => row[key]).filter(financeNumberIsSet);
    return values.length ? [{label: financeMeaning(key), flight_cost: values.reduce((a, b) => a + b)}] : [];
  }).sort((a, b) => b.flight_cost - a.flight_cost);
  return financeCoverageNote(coverage) + `<div class="finance-split finance-cost-grid">
    ${financeBars("Recorded flight cost by category", categories, "flight_cost", {expense: true,
      note: "Covered flight costs. Company postings and treasury payroll are shown separately."})}
    ${financeTable("Comparable-period cost drivers", variance, ["source", "driver", "quantity_effect", "unit_effect", "change"],
      "", {empty: "Insufficient comparable hours or fuel observations.", layout: "drivers", description: "Arithmetic effects on covered records."})}</div>`
    + financeTable("Company adjustments", data.company_ledger, FINANCE_POSTINGS,
      "", {sortable: true, description: "Signed postings include leases, insurance, repair offsets and investing."})
    + financeDisclosure("Flight cost breakdown and coverage", financeTable("Recorded flight cost breakdown", lines, FINANCE_COST_COLS))
    + financeDisclosure("Payroll reporting basis", financeTable("Wallet postings relevant to the two reporting bases",
      data.wallet, ["kind", "count", "amount"]));
}

function financeTrends(data) {
  const rows = data.rows.map(row => ({...row, ...row.period, quarter: row.period.label + (row.period.incomplete ? " · partial" : "")}));
  if (data.dataset === "costs") return financePlot("Fuel and maintenance", rows, ["fuel", "maintenance"], {kind: "bar"})
    + financeTable("Quarterly recorded costs", rows, ["quarter", "fuel", "maintenance"]);
  if (data.dataset === "network") return financePlot("Cargo carried and covered capacity", rows, ["cargo_lbs", "capacity_lbs"],
    {kind: "bar", chartUnit: "lb"}) + financeTable("Quarterly cargo productivity", rows, ["quarter", ...FINANCE_CARGO_COLS]);
  return `<p class="finance-caption">Quarterly results use the expense basis recorded in each period. Review model coverage before comparing margins.</p>
    <div class="finance-split finance-even">
      ${financePlot("Quarterly operating results", rows, ["revenue", "operating_expense", "operating_result"])}
      ${financePlot("Quarterly reconstructed treasury", rows, ["treasury"])}
      ${financePlot("Operating margin", rows, ["operating_margin"], {chartUnit: "%"})}
      ${financePlot("Cost per block hour", rows, ["cost_per_bh"], {chartUnit: "USD / block hour"})}</div>`
    + financeDisclosure("Quarterly values", financeTable("Quarterly metrics", rows,
      ["quarter", "flights", "expense_basis", "fin03_flights", "priced", "block_hours", "revenue", "operating_expense", "operating_result", "operating_margin",
        "cost_per_bh", "profit_per_bh", "treasury"]));
}

function financeLedger(data) {
  const rows = data.rows.map(row => ({...row, source: financeMeaning(row.source), kind: row.kind == null ? null : financeLabel(row.kind)}));
  return `<section class="finance-panel finance-ledger-summary"><h3>Full matching set</h3>
    ${financeCards(data.totals, ["transactions", "total", "treasury_total", "unclassified"],
      {captions: {total: "Includes enabled wallet memos", treasury_total: "Across all matching pages"}})}</section>`
    + financeTable("Transactions", rows, ["ts", "treasury_amount", "kind", "source", "class", "amount"], "Inspect",
      {pinned: true, description: `Newest first · ${financeDisplay("covered", data.totals.covered)} matching records with an amount · simulated USD.`});
}

function financeBody(report, data, query) {
  return ({
    overview: financeOverview, statements: financeStatements, fleet: () => financeGroup("fleet", data, query),
    network: () => financeGroup("network", data, query), commercial: financeCommercial, costs: financeCosts,
    trends: financeTrends, ledger: financeLedger
  })[report](data);
}
