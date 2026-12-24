/* Staff Finance Center */
const FINANCE_AREAS = [
  ["overview", "Executive overview"], ["statements", "Statements & position"], ["fleet", "Fleet economics"],
  ["network", "Network & cargo"], ["commercial", "ACMI & commercial"], ["costs", "Cost analysis"],
  ["trends", "Historical trends"], ["scenario", "Management scenarios"], ["ledger", "Transaction ledger"]
];
const FINANCE_OBSERVER_AREAS = ["overview", "statements", "fleet", "network", "costs", "trends"];
const FINANCE_API = "/api/staff/finance/";

function financeCan(key) {
  return !!(S.me?.staff || S.me?.staff_ceo || hasRoleGrant(key));
}

function financeSections() {
  const report = key => financeCan(`finance.${key}.view`) || (S.me?.staff_observer && FINANCE_OBSERVER_AREAS.includes(key));
  const baseline = report("overview") || report("statements");
  return FINANCE_AREAS.filter(([key]) => key === "scenario" ? baseline && financeCan("finance.scenarios.use")
    : key === "trends" ? baseline && report(key) : report(key));
}

const financeMoney = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD", maximumFractionDigits: 2});
const financeNumber = new Intl.NumberFormat("en-US", {maximumFractionDigits: 2});
const financeTime = new Intl.DateTimeFormat("en-GB", {dateStyle: "medium", timeStyle: "short", timeZone: "UTC"});
const financeDate = new Intl.DateTimeFormat("en-GB", {dateStyle: "medium", timeZone: "UTC"});
const financeDateTime = value => financeTime.format(new Date(typeof value === "number" ? value * 1000 : value)) + " UTC";

const FINANCE_FIELDS = {
  revenue: ["Operating revenue", "$"], flight_cost: ["Flight cost", "$"], contribution: ["Flight contribution", "$"],
  flight_margin: ["Flight margin", "%"], operating_expense: ["Operating expense", "$"],
  operating_result: ["Management operating result", "$"], operating_margin: ["Operating margin", "%"],
  treasury_movement: ["Treasury movement", "$"], opening: ["Opening treasury", "$"], closing: ["Closing treasury", "$"],
  current_legacy_treasury: ["Current treasury on legacy basis", "$"], bridge_difference: ["Unexplained bridge difference", "$"],
  outside_as_of: ["Undated or future-dated legacy movements", "$"], stored_profit: ["Stored flight profit", "$"],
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
  available_ton_nm: ["Available short ton-nm", "short ton-nm"], load_factor: ["Payload load factor", "%"],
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

function financeTable(title, rows, cols, action = "") {
  if (!rows?.length) return `<div class="finance-panel"><h3>${esc(title)}</h3><p class="muted">No matching retained records.</p></div>`;
  return `<div class="finance-panel"><h3>${esc(title)}</h3><div class="finance-table" role="region" aria-label="${esc(title)}" tabindex="0">
    <table><thead><tr>${cols.map(key => `<th scope="col">${esc(financeLabel(key))}</th>`).join("")}${action ? "<th scope=\"col\">Detail</th>" : ""}</tr></thead>
    <tbody>${rows.map((row, index) => `<tr>${cols.map(key => `<td>${esc(financeValue(key, row[key]))}</td>`).join("")}
      ${action ? `<td><button type="button" class="btn sm" data-fin-detail="${index}">${esc(action)}</button></td>` : ""}</tr>`).join("")}</tbody></table></div></div>`;
}

function financeCards(values, keys, differences = {}, definitions = {}) {
  return `<div class="finance-kpis">${keys.map(key => {
    const delta = differences[key];
    const change = delta ? `${delta.difference > 0 ? "+" : ""}${key.endsWith("_margin")
      ? financeNumber.format(delta.difference) + " points" : financeValue(key, delta.difference)}
      ${delta.percent != null ? ` · ${financeNumber.format(delta.percent)}%` : ""}` : "";
    return `<div class="finance-kpi" title="${esc(definitions[key]?.basis || "")}"><span>${esc(financeLabel(key))}</span>
      <strong>${esc(financeValue(key, values[key]))}</strong>${change ? `<small>${esc(change)}</small>` : ""}</div>`;
  }).join("")}</div>`;
}

function financeChart(title, rows, keys) {
  const max = Math.max(1, ...rows.flatMap(r => keys.map(k => Math.abs(r[k] || 0))));
  return `<div class="finance-panel finance-chart"><h3>${esc(title)}</h3>${rows.map(row => `<div class="finance-chart-row">
    <strong>${esc(row.label)}${row.incomplete ? " · partial" : ""}</strong>
    <div>${keys.map((key, index) => {
      const value = row[key], width = value == null ? 0 : Math.abs(value) * 50 / max;
      return `<div class="finance-chart-item"><span>${esc(financeLabel(key))}</span><div class="finance-bars" aria-hidden="true">
        <i class="finance-series-${index}${row.incomplete ? " finance-partial" : ""}" style="width:${width}%;left:${value < 0 ? 50 - width : 50}%"></i></div>
        <span>${esc(financeValue(key, value))}</span></div>`;
    }).join("")}</div></div>`).join("")}</div>`;
}

const FINANCE_GROUP_COLS = ["key", "flights", "priced", "block_hours", "revenue", "flight_cost", "contribution",
  "flight_margin", "revenue_per_bh", "cost_per_bh", "profit_per_bh"];
const FINANCE_CARGO_COLS = ["cargo_lbs", "capacity_lbs", "capacity_legs", "load_factor", "cargo_ton_nm", "available_ton_nm",
  "yield_per_kg", "yield_per_ton_nm", "cost_per_ton_nm", "cost_per_available_ton_nm"];
const FINANCE_COST_COLS = ["source", "priced", "detail_covered", "fuel", "crew", "maintenance", "ownership_cost", "landing_fees",
  "navigation", "handling", "incidents", "unclassified_flight_cost", "inventory_settlements", "fuel_fallbacks", "fuel_cost_per_lb"];
const FINANCE_TREASURY = ["opening", "treasury_movement", "closing", "current_legacy_treasury", "bridge_difference", "outside_as_of", "reserve_months"];

function financeBody(report, data) {
  const values = data.metrics;
  const treasury = {...data.treasury, treasury_movement: values?.treasury_movement};
  const totals = ["revenue", "operating_expense", "operating_result", "operating_margin"];
  const series = data.comparison ? [{...data.comparison, label: data.comparison_period.label, incomplete: data.comparison_period.incomplete}] : [];
  const postings = () => financeTable("Company postings", data.company_ledger || data.unallocated_breakdown, ["kind", "class", "count", "amount_count", "amount"]);
  const flightCosts = () => financeTable("Recorded flight cost breakdown", data.flight_costs?.map(row => ({...row, ownership_cost: row.ownership})), FINANCE_COST_COLS);
  if (report === "overview") {
    return financeCards({...values, ...treasury}, [...totals, "current_legacy_treasury", "treasury_movement", "flights", "block_hours"],
      data.changes, data.definitions) + financeChart("Operating comparison", [...series, {...values, ...data.period}],
        ["revenue", "operating_expense", "operating_result"]) + financeTable("Human and modeled operations", data.operations,
        ["source", "flights", "priced", "cost_covered", "block_covered", "block_hours", "average_block_hours", "revenue_per_bh",
          "cost_per_bh", "profit_per_bh", "fuel_burn_lbs", "fuel_lbs_per_bh", "ferry_legs", "ferry_cost", "system_operations",
          "failed", "diverted", "observed_mission_ids"]);
  }
  if (report === "statements") {
    const lines = [...totals, "flight_cost", "contribution", "operating_ledger", "treasury_wallet", "investing", "unclassified",
      "stored_profit", "profit_variance", "monthly_only_wallet", "legacy_monthly_basis", "average_monthly_expense"];
    return financeTable("Management statement", lines.map(key => ({metric: financeLabel(key), selected: financeValue(key, values[key]),
      comparison: financeValue(key, data.comparison?.[key])})), ["metric", "selected", "comparison"])
      + financeCards(treasury, FINANCE_TREASURY)
      + `<details class="finance-panel" data-fin-statement="activity"><summary>Revenue by operating activity</summary><div></div></details>
        <details class="finance-panel" data-fin-statement="costs"><summary>Flight cost breakdown</summary><div></div></details>`
      + postings() + financeTable("Pilot wallet treatment", data.wallet, ["kind", "count", "amount"])
      + financeTable("Financial position · current fleet", data.position.holdings, ["ownership", "status", "aircraft", "fuel_observed", "fuel_value"])
      + `<p class="muted">Treasury uses current starting capital (${esc(financeMoney.format(data.treasury.starting_capital))}).
        Undated treasury records ${data.treasury.undated}. Linked payroll entries with missing PIREPs ${data.orphaned_payroll}.</p>`;
  }
  if (report === "fleet" || report === "network") {
    const fleet = report === "fleet", rows = data.rows.map(r => ({...r, key: r.key ?
      [fleet && r.registration, r.key].filter(Boolean).join(" · ") : "Unallocated"}));
    return financeTable(fleet ? "Historical fleet economics" : "Historical network economics", rows,
      fleet ? [...FINANCE_GROUP_COLS, "fuel_burn_lbs", "fuel_lbs_per_bh", "ferry_legs", "ferry_cost"] :
        [...FINANCE_GROUP_COLS, ...FINANCE_CARGO_COLS], "Inspect")
      + `<details class="finance-panel"><summary>Unallocated company postings</summary>${postings()}</details>`
      + (fleet ? financeCards(data.position, ["in_service", "available", "availability", "fuel_observed", "fuel_value"])
        + financeTable("Fleet and lease terms · current snapshot", data.current.rows,
          ["reg", "type", "status", "ownership", "days_since_operation", "lease_rate", "next_payment", "lease_until"])
        : financeTable("Dated service completion · observed cohort", data.schedule.rows,
          ["service", "documented", "mature", "completed", "completion", "pending", "immature", "cancelled", "withdrawn", "pruned"])
        + `<p class="muted">${esc(data.schedule.reason)}</p>`
        + (data.stock ? financeTable("Current unreserved station stock", data.stock,
          ["status", "shipment_records", "stock_lbs", "recorded_promises", "overdue_promises", "dwell_covered", "dwell_hours", "dwell_over_72h"]) : "")
        + financeTable("Retained delivery records", data.retained_deliveries ? [data.retained_deliveries] : [],
          ["shipment_records", "delivered_weight_lbs"]));
  }
  if (report === "commercial") {
    return `<p class="notice">${esc(data.reason)}</p>`
      + (data.totals ? financeCards(data.totals, ["contracts", "customers", "covered_contracts", "planned_target_value"])
        + financeTable("Conditional exposure by customer", data.customers,
          ["customer", "contracts", "covered_contracts", "planned_target_value", "planned_share"])
        + financeTable("Awarded ACMI terms", data.rows,
        ["customer", "contract", "status", "starts_at", "ends_at", "base", "approved_aircraft_count", "eligible_types",
          "service_model", "aircraft_commitment", "tier", "target_hours", "hourly_rate", "planned_target_value", "cost_policy"], "Inspect") : "")
      + financeTable("Partner crew placement activity", data.crew_placement, FINANCE_GROUP_COLS.slice(1));
  }
  if (report === "costs") {
    const variance = data.variances.flatMap(row => [["Flight costs", row.flight], ["Fuel", row.fuel]]
      .filter(([, values]) => values).map(([driver, values]) => ({source: row.source, driver, ...values})));
    return flightCosts() + financeTable("Comparable-period cost drivers", variance, ["source", "driver", "quantity_effect", "unit_effect", "change"])
      + postings() + financeTable("Wallet postings relevant to the two reporting bases", data.wallet, ["kind", "count", "amount"]);
  }
  if (report === "trends") {
    const rows = data.rows.map(row => ({...row, ...row.period, quarter: row.period.label + (row.period.incomplete ? " · partial" : "")}));
    if (data.dataset === "costs") return financeChart("Fuel and maintenance", rows, ["fuel", "maintenance"])
      + financeTable("Quarterly recorded costs", rows, ["quarter", "fuel", "maintenance"]);
    if (data.dataset === "network") return financeChart("Cargo carried and covered capacity", rows, ["cargo_lbs", "capacity_lbs"])
      + financeTable("Quarterly cargo productivity", rows, ["quarter", ...FINANCE_CARGO_COLS]);
    return financeChart("Quarterly operating results", rows, ["revenue", "operating_expense", "operating_result"])
      + financeChart("Quarterly reconstructed treasury", rows, ["treasury"])
      + financeTable("Quarterly metrics", rows, ["quarter", "flights", "priced", "block_hours", "revenue", "operating_expense",
        "operating_result", "operating_margin", "cost_per_bh", "profit_per_bh", "treasury"]);
  }
  if (report === "ledger") {
    return financeTable("Full matching set", [data.totals], ["transactions", "covered", "total", "treasury_total", "unclassified"])
      + financeTable("Transactions", data.rows, ["ts", "source", "id", "kind", "class", "treasury_amount"], "Inspect");
  }
  return "";
}

const FINANCE_SCENARIOS = [
  ["fuel", "Fuel price", [["fuel_pct", "Fuel price change (%)"]]],
  ["hours", "Utilization or frequency", [["hours_delta", "Block-hour change"], ["revenue_per_hour", "Revenue per added hour ($)"],
    ["variable_cost_per_hour", "Variable cost per added hour ($)"]]],
  ["load", "Cargo load factor", [["available_ton_nm", "Available short ton-nm"], ["load_factor_before_pct", "Baseline load factor (%)"],
    ["load_factor_after_pct", "New load factor (%)"], ["yield_per_ton_nm", "Yield ($/short ton-nm)"],
    ["marginal_cost_per_ton_nm", "Marginal cost ($/short ton-nm)"], ["fixed_cost", "Fixed costs for break-even ($)"]]],
  ["fleet", "Aircraft purchase, leasing or retirement", [["capital_outlay", "Upfront cash outlay ($)"], ["sale_proceeds", "Sale proceeds ($)"],
    ["lease_cost", "Additional operating lease expense ($)"]]],
  ["acmi", "New or lost ACMI customer", [["acmi_hours_delta", "Contract block-hour change"], ["acmi_rate", "Assumed revenue per hour ($)"],
    ["acmi_cost_per_hour", "Assumed PAC cost per hour ($)"]]],
  ["cost", "Other operating cost", [["other_operating_cost_delta", "Operating expense change ($)"]]],
  ["category", "Recorded cost category", [["selected_cost", "Recorded flight cost"], ["selected_cost_pct", "Cost change (%)"]]]
];

function financeScenarios(host, query, active) {
  const modes = FINANCE_SCENARIOS.filter(([key]) => !["fuel", "category"].includes(key) ||
    financeCan("finance.costs.view") || S.me?.staff_observer);
  host.innerHTML = `<form class="finance-filters"><label>Scenario<select name="mode">${modes.map(([key, title]) =>
    `<option value="${key}">${esc(title)}</option>`).join("")}</select></label><div class="finance-filters" data-assumptions></div>
    <button class="btn primary" type="submit">Calculate</button></form><div data-scenario-result aria-live="polite"></div>`;
  const form = host.querySelector("form"), output = host.querySelector("[data-scenario-result]");
  let revision = 0;
  const fill = () => {
    revision++;
    output.replaceChildren();
    form.querySelector("[data-assumptions]").innerHTML = modes.find(([key]) => key === form.elements.mode.value)[2].map(([key, label]) =>
      `<label>${esc(label)}${key === "selected_cost" ? `<select name="${key}">${["crew", "maintenance", "ownership", "landing_fees",
        "navigation", "handling", "incidents"].map(k => `<option value="${k}">${esc(financeLabel(k))}</option>`).join("")}</select>` :
        `<input name="${key}" type="number" step="any" required value="0">`}</label>`).join("");
  };
  form.elements.mode.onchange = fill;
  fill();
  form.onsubmit = async event => {
    event.preventDefault();
    const calculation = ++revision;
    const body = Object.fromEntries(Array.from(new FormData(form)).filter(([key]) => key !== "mode")
      .map(([key, value]) => [key, key === "selected_cost" ? value : Number(value)]));
    output.textContent = "Calculating…";
    try {
      const data = await api(FINANCE_API + "scenario?" + query, {method: "POST", body,
        headers: {"Content-Type": "application/json", "X-PAC-Finance": "scenario"}, cache: "no-store"});
      if (!active() || !output.isConnected || calculation !== revision) return;
      output.innerHTML = `<p class="muted">${esc(data.period.label)} · ${esc(data.notes[0])}</p>`
        + financeTable("Management scenario", Object.entries(data.changes).map(([key, value]) => ({metric: financeLabel(key),
          baseline: financeValue(key, data.baseline[key]), change: financeMoney.format(value)})), ["metric", "baseline", "change"])
        + financeCards(data, ["adjusted_operating_result", "adjusted_operating_margin", "break_even_load_factor"]);
    } catch (error) { if (active() && calculation === revision) output.textContent = error.message; }
  };
}

function financeOptions(name, choices, current) {
  return `<label>${esc(financeLabel(name))}<select name="${name}">${choices.map(([key, label]) =>
    `<option value="${key}"${current === key ? " selected" : ""}>${esc(label)}</option>`).join("")}</select></label>`;
}

function financeFilters(report, selection) {
  const options = (key, items) => financeOptions(key, items, selection[key]);
  const source = [["", "All sources"], ["human", "Human flights"], ["system", "Automatic ferry"]];
  const input = (name, placeholder) => `<label>${esc(financeLabel(name))}<input name="${name}" maxlength="80"
    placeholder="${esc(placeholder)}" value="${esc(selection[name] || "")}"></label>`;
  if (report === "fleet" || report === "network") {
    const fleet = report === "fleet";
    return options("group", fleet ? [["asset", "Aircraft asset"], ["type", "Aircraft type"], ["ownership", "Recorded ownership"]]
      : [["route", "Directional route"], ["service", "Dated service"], ["activity", "Activity"]])
      + options("sort", [["contribution", "Contribution"], ["revenue", "Revenue"], ["cost", "Flight cost"], ["flights", "Flights"],
        ["hours", "Block hours"], ["key", "Group"]]) + options("direction", [["asc", "Lowest first"], ["desc", "Highest first"]])
      + options("source", source)
      + (fleet ? input("asset", "Asset ID") + input("type", "Aircraft type") + input("ownership", "e.g. owned")
        : input("origin", "e.g. KCVG") + input("destination", "e.g. KSEA") + input("service", "Dated service ID") + input("category", "Recorded category"));
  }
  if (report === "costs") return options("source", source);
  if (report === "commercial") return input("customer", "Customer code") + input("contract", "Contract ID");
  if (report === "trends") {
    const areas = financeSections().map(([key]) => key);
    const datasets = [["summary", "Financial summary"]];
    if (areas.includes("costs")) datasets.push(["costs", "Fuel and maintenance"]);
    if (areas.includes("network")) datasets.push(["network", "Cargo productivity"]);
    return financeOptions("dataset", datasets, selection.cost_trend === "1" ? "costs" :
      selection.cargo_trend === "1" ? "network" : "summary") + options("trend_offset",
      [["0", "Latest two quarters"], ["1", "3rd and 4th most recent"], ["2", "5th and 6th most recent"], ["3", "7th and 8th most recent"]]);
  }
  if (report === "ledger") return options("source", [...source, ["wallet", "Pilot wallet"], ["company", "Company postings"]])
    + options("class", [["", "All classes"], ...["flight", "payroll", "operating", "investing", "unclassified", "memo"].map(k => [k, financeLabel(k)])])
    + input("kind", "e.g. aircraft_sale") + options("memo", [["0", "Treasury only"], ["1", "Include wallet memos"]]);
  return "";
}

function staffFinance() {
  const host = $("#staffBody"), pilot = S.me?.id;
  const options = financeSections();
  if (!host || !options.length) return;
  if (S.financeCenter?.pilot !== pilot) S.financeCenter = {pilot, report: "overview", period: {}, filters: {}};
  const state = S.financeCenter;
  if (!options.some(([key]) => key === state.report)) state.report = options[0][0];
  const today = new Date(), currentYear = today.getUTCFullYear();
  const years = Array.from({length: currentYear - 2000 + 1}, (_, index) => currentYear - index);
  const quarterChoices = [["", "Current quarter"]];
  years.forEach(year => [4, 3, 2, 1].forEach(quarter => {
    if (year < currentYear || quarter <= Math.floor(today.getUTCMonth() / 3) + 1)
      quarterChoices.push([`${year}-Q${quarter}`, `${year} Q${quarter}`]);
  }));
  host.innerHTML = `<div class="finance-center"><div class="profile-bar"><h2>Finance</h2><span class="muted">Simulated USD · UTC</span></div>
    <nav class="finance-areas" aria-label="Finance reports">${options.map(([key, label]) =>
      `<button type="button" class="btn sm" data-fin-report="${key}">${esc(label)}</button>`).join("")}</nav>
    <form class="finance-filters" data-fin-period>
      ${financeOptions("period", [["quarter", "Fiscal quarter"], ["ytd", "Year to date"], ["year", "Completed fiscal year"],
        ["ttm", "Trailing twelve months"], ["custom", "Custom UTC dates"]], state.period.period)}
      ${financeOptions("quarter", quarterChoices, state.period.quarter)}
      ${financeOptions("year", years.slice(1).map(y => [String(y), String(y)]), state.period.year)}
      <label>Start date<input type="date" name="start" value="${esc(state.period.start || "")}"></label>
      <label>Through date<input type="date" name="end" value="${esc(state.period.end || "")}"></label>
      ${financeOptions("compare", [["yoy", "Prior year · comparable elapsed"], ["qoq", "Previous period · comparable elapsed"],
        ["yoy-full", "Prior year · full"], ["qoq-full", "Previous period · full"], ["none", "No comparison"]], state.period.compare)}
      <div data-fin-filters class="finance-filters"></div><button class="btn primary" type="submit">Apply / refresh</button>
    </form><p class="muted" data-fin-interval></p><div data-fin-results aria-live="polite"></div>
    <dialog class="finance-dialog" aria-label="Report detail"><form method="dialog"><button class="btn sm">Close</button></form>
      <div data-fin-drill></div></dialog></div>`;
  const active = () => host.isConnected && !$("#view-staff").hidden && S.staffTab === "finance" && S.me?.id === pilot;
  const form = host.querySelector("form[data-fin-period]"), filters = host.querySelector("[data-fin-filters]");
  const output = host.querySelector("[data-fin-results]"), interval = host.querySelector("[data-fin-interval]");
  const dialog = host.querySelector("dialog"), drill = dialog.querySelector("[data-fin-drill]");
  const buttons = [...host.querySelectorAll("[data-fin-report]")];
  let controller, requestNumber = 0, cursor = null, past = [];
  const primaryKeys = new Set(["period", "quarter", "year", "start", "end", "compare"]);
  const dates = () => {
    const value = form.elements.period.value;
    const visible = {quarter: value === "quarter", year: value === "year", start: value === "custom", end: value === "custom"};
    Object.entries(visible).forEach(([key, showField]) => {
      form.elements[key].disabled = !showField;
      form.elements[key].required = showField && ["start", "end"].includes(key);
      form.elements[key].closest("label").hidden = !showField;
    });
  };
  form.elements.period.onchange = dates;
  dates();

  function select(report, focus = false) {
    state.report = report;
    cursor = null;
    past = [];
    buttons.forEach(button => {
      const selected = button.dataset.finReport === report;
      button.setAttribute("aria-pressed", selected);
      if (focus && selected) button.focus();
    });
    filters.innerHTML = financeFilters(report, state.filters[report] || {});
    load();
  }
  buttons.forEach(button => { button.onclick = () => select(button.dataset.finReport); });
  form.onsubmit = event => {
    event.preventDefault();
    cursor = null;
    past = [];
    load();
  };

  async function load() {
    controller?.abort();
    controller = new AbortController();
    const signal = controller.signal, revision = ++requestNumber, report = state.report;
    interval.textContent = "";
    if (!form.reportValidity()) {
      output.textContent = "Enter the selected reporting dates.";
      return;
    }
    const inputs = Object.fromEntries([...new FormData(form)].filter(([, value]) => value !== ""));
    if (report === "trends") {
      if (inputs.dataset === "costs") inputs.cost_trend = "1";
      if (inputs.dataset === "network") inputs.cargo_trend = "1";
      delete inputs.dataset;
    }
    const selections = Object.entries(inputs);
    state.period = Object.fromEntries(selections.filter(([key]) => primaryKeys.has(key)));
    state.filters[report] = Object.fromEntries(selections.filter(([key]) => !primaryKeys.has(key)));
    const query = new URLSearchParams(inputs);
    if (report === "scenario") {
      financeScenarios(output, query, active);
      return;
    }
    if (cursor) query.set("cursor", JSON.stringify(cursor));
    output.innerHTML = '<p class="muted" role="status">Loading report…</p>';
    try {
      const data = await api(FINANCE_API + report + "?" + query, {signal, cache: "no-store"});
      if (!active() || revision !== requestNumber) return;
      const end = Date.parse(data.period.end) - 1;
      interval.textContent = `${data.period.label} · ${financeDate.format(new Date(data.period.start))} to
        ${financeDate.format(new Date(end))} UTC · ${data.period.incomplete ? "Incomplete period" : "Completed period"} ·
        As of ${financeDateTime(data.as_of)}${data.comparison_period && ["overview", "statements", "costs"].includes(report) ?
          " · Comparison: " + data.comparison_period.label : ""}`;
      const exp = new URLSearchParams(query);
      exp.delete("cursor");
      exp.set("report", report);
      const exportLink = financeCan("finance.export") && data.status !== "unavailable"
        ? `<a class="btn sm" href="${FINANCE_API}export?${esc(exp.toString())}" download>Export CSV</a>` : "";
      const navigation = report === "ledger" ? `<div class="finance-actions">
        <button class="btn sm" type="button" data-fin-prev${past.length ? "" : " disabled"}>Previous page</button>
        <button class="btn sm" type="button" data-fin-next${data.cursor ? "" : " disabled"}>Next page</button></div>` : "";
      const truncation = ((data.truncated && report !== "ledger") || data.current?.truncated || data.schedule?.truncated)
        ? '<p class="notice">The table is limited to the first 200 groups. Narrow the filters or export the matching report.</p>' : "";
      const coverage = data.treasury?.source_coverage || data.source_coverage;
      output.innerHTML = `<div class="finance-actions">${exportLink}</div>${financeBody(report, data)}${navigation}${truncation}
        <details class="finance-panel"><summary>Basis, coverage and limitations</summary>${data.notes.map(note => `<p>${esc(note)}</p>`).join("")}
        ${coverage?.length ? financeTable("Retained treasury source dates", coverage.map(row => ({source: row.source, earliest: row.first_at ?
          financeDateTime(row.first_at) : "—", latest: row.last_at ? financeDateTime(row.last_at) : "—", undated: row.undated})),
          ["source", "earliest", "latest", "undated"]) : ""}
        ${financeTable("Metric definitions", Object.entries(data.definitions).map(([key, definition]) =>
          ({metric: financeLabel(key), ...definition})), ["metric", "unit", "status", "basis"])}
        </details>`;
      output.querySelectorAll("[data-fin-statement]").forEach(section => {
        section.ontoggle = async () => {
          if (!section.open || section.dataset.loaded) return;
          section.dataset.loaded = "pending";
          const body = section.querySelector("div");
          body.textContent = "Loading breakdown…";
          const detailQuery = new URLSearchParams(query);
          const kind = section.dataset.finStatement;
          detailQuery.set("detail", kind);
          try {
            const detail = await api(FINANCE_API + "statements?" + detailQuery, {signal, cache: "no-store"});
            if (!active() || revision !== requestNumber) return;
            body.innerHTML = kind === "activity" ? financeTable("Operating activities", detail.activities,
              [...FINANCE_GROUP_COLS, "cargo_revenue"]) : financeTable("Recorded flight cost breakdown",
              detail.flight_costs.map(row => ({...row, ownership_cost: row.ownership})), FINANCE_COST_COLS);
          } catch (error) {
            if (!active() || revision !== requestNumber) return;
            delete section.dataset.loaded;
            body.textContent = error.message;
          }
        };
      });
      output.querySelectorAll("[data-fin-detail]").forEach(button => {
        button.onclick = async () => {
          const row = data.rows[Number(button.dataset.finDetail)];
          if (!row) return;
          dialog.showModal();
          drill.textContent = "Loading detail…";
          try {
            let fields = row;
            if (report === "ledger") {
              const detail = await api(FINANCE_API + `ledger/${encodeURIComponent(row.source)}/${encodeURIComponent(row.id)}?` +
                new URLSearchParams(state.period), {signal, cache: "no-store"});
              fields = detail.transaction;
            }
            if (!active() || !dialog.open || revision !== requestNumber) return;
            drill.innerHTML = financeTable("Report detail", Object.entries(fields).map(([key, value]) =>
              ({metric: financeLabel(key), value: financeValue(key, value)})), ["metric", "value"]);
            if (!row.key || !data.comparison_period || !["fleet", "network"].includes(report)) return;
            const group = query.get("group");
            const identity = group === "route" ? {origin: row.dep, destination: row.arr} : {[group]: row.key};
            if (Object.values(identity).some(value => !value)) return;
            const compare = document.createElement("button");
            compare.type = "button";
            compare.className = "btn sm";
            compare.textContent = "Compare with prior period";
            drill.prepend(compare);
            const comparison = document.createElement("div");
            compare.after(comparison);
            compare.onclick = async () => {
              compare.disabled = true;
              comparison.textContent = "Loading comparison…";
              const comparisonQuery = new URLSearchParams(query);
              Object.entries(identity).forEach(([key, value]) => comparisonQuery.set(key, value));
              comparisonQuery.set("drill", "1");
              try {
                const result = await api(FINANCE_API + report + "?" + comparisonQuery, {signal, cache: "no-store"});
                if (!active() || !dialog.open || revision !== requestNumber || !comparison.isConnected) return;
                const previous = result.drill_comparison[0];
                comparison.innerHTML = financeTable(result.comparison_period.label,
                  (report === "network" ? [...FINANCE_GROUP_COLS.slice(1), ...FINANCE_CARGO_COLS] : FINANCE_GROUP_COLS.slice(1))
                    .map(key => ({metric: financeLabel(key), selected: financeValue(key, result.rows[0]?.[key]),
                      previous: financeValue(key, previous?.[key])})), ["metric", "selected", "previous"]);
              } catch (error) {
                if (dialog.open && comparison.isConnected) {
                  comparison.textContent = error.message;
                  compare.disabled = false;
                }
              }
            };
          } catch (error) { if (dialog.open) drill.textContent = error.message; }
        };
      });
      if (report === "ledger") {
        output.querySelector("[data-fin-prev]").onclick = () => { cursor = past.pop(); load(); };
        output.querySelector("[data-fin-next]").onclick = () => { past.push(cursor); cursor = data.cursor; load(); };
      }
    } catch (error) {
      if (error.name === "AbortError" || !active() || revision !== requestNumber) return;
      output.innerHTML = `<p class="notice" role="alert">${esc(error.message)}</p>`;
      if (error.status === 403) refreshStaffAuthorization();
    }
  }
  select(state.report);
}
