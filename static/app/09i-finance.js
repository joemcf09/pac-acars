/* Staff Finance Center */
const FINANCE_AREAS = [
  ["overview", "Overview", "Executive overview"], ["statements", "Statements", "Statements & financial position"],
  ["fleet", "Fleet", "Fleet economics"], ["network", "Network & Cargo", "Network & cargo economics"],
  ["commercial", "ACMI", "ACMI & commercial performance"], ["costs", "Costs", "Cost analysis"],
  ["trends", "Trends", "Historical trends"], ["scenario", "Scenarios", "Management scenarios"],
  ["ledger", "Ledger", "Transaction ledger"], ["enterprise", "Operating Expenses", "Operating expenses"], ["publications", "Publications", "Earnings publications"]
];
const FINANCE_OBSERVER_AREAS = ["overview", "statements", "fleet", "network", "costs", "trends"];
const FINANCE_API = "/api/staff/finance/";

async function financeRead(path, signal) {
  const options = {signal, cache: "no-store"};
  try {
    return await api(FINANCE_API + path, options);
  } catch (error) {
    if (error.data?.code !== "database_busy") throw error;
    await new Promise(resolve => setTimeout(resolve, 200));
    signal.throwIfAborted();
    return api(FINANCE_API + path, options);
  }
}

function financeCan(key) {
  return !!(S.me?.staff || S.me?.staff_ceo || hasRoleGrant(key));
}

function financeSections() {
  const report = key => financeCan(`finance.${key}.view`) || (S.me?.staff_observer && FINANCE_OBSERVER_AREAS.includes(key));
  const baseline = report("overview") || report("statements");
  return FINANCE_AREAS.filter(([key]) => key === "publications" ? !!(S.me?.staff && S.me?.staff_ceo)
    : key === "enterprise" ? report(key) || hasRoleGrant("finance.enterprise.station")
    : key === "scenario" ? baseline && financeCan("finance.scenarios.use")
    : key === "trends" ? baseline && report(key) : report(key));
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
  ["category", "Recorded cost category", [["selected_cost", "Recorded flight cost"], ["selected_cost_pct", "Cost change (%)"]]],
  ["enterprise", "Enterprise operating costs", [["enterprise_cost_delta", "Change in enterprise costs ($)"]]]
];

function financeScenarios(host, query, active, updatePeriod) {
  const modes = FINANCE_SCENARIOS.filter(([key]) => !["fuel", "category"].includes(key) ||
    financeCan("finance.costs.view") || S.me?.staff_observer);
  host.innerHTML = `<div class="finance-split finance-scenario-grid">
    <section class="finance-panel"><h3>Scenario assumptions</h3>
      <form class="finance-scenario-form">
        <label>Scenario<select name="mode">${modes.map(([key, title]) =>
          `<option value="${key}">${esc(title)}</option>`).join("")}</select></label>
        <div class="finance-inputs" data-assumptions></div>
        <button class="finance-button finance-primary" type="submit">Calculate</button>
      </form>
    </section>
    <section class="finance-panel finance-scenario-result"><h3>Baseline & modeled impact</h3>
      <div data-scenario-result role="region" aria-label="Scenario results" aria-live="polite"></div>
    </section>
  </div>`;
  const form = host.querySelector("form"), output = host.querySelector("[data-scenario-result]");
  let revision = 0;
  const fill = () => {
    revision++;
    output.innerHTML = financeState("Calculate to compare with the recorded baseline for the selected period.");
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
    output.innerHTML = financeState("Calculating…", "loading");
    try {
      const data = await api(FINANCE_API + "scenario?" + query, {method: "POST", body,
        headers: {"Content-Type": "application/json", "X-PAC-Finance": "scenario"}, cache: "no-store"});
      if (!active() || !output.isConnected || calculation !== revision) return;
      updatePeriod(data, "scenario", query.get("period"));
      const keys = ["revenue", "operating_expense", "operating_result", "operating_margin", "treasury_movement"];
      const oldMargin = data.baseline.operating_margin, newMargin = data.adjusted_operating_margin;
      const changes = {...data.changes, treasury_movement: data.changes.treasury_movement_proxy,
        operating_margin: financeNumberIsSet(oldMargin) && financeNumberIsSet(newMargin) ? newMargin - oldMargin : null};
      output.innerHTML = `<p class="finance-caption">${esc(data.period.label)} · Hypothetical change</p>`
        + financeCards(data.changes, ["operating_result", "treasury_movement_proxy"], {
          signed: true, captions: {operating_result: "Modeled change", treasury_movement_proxy: "Operating and investing effects"}})
        + financeTable("Management scenario", keys.map(key => ({metric: financeMeaning(key), metricKey: key,
          baseline: data.baseline[key], delta: changes[key]}))
          .concat({metric: "Investing movement", metricKey: "investing", delta: data.changes.investing}),
          ["metric", "baseline", "delta"], "", {layout: "statement", rowHead: true,
            labels: {metric: "Measure", baseline: "Recorded", delta: "Modeled change"}})
        + financeTable("Modeled outcomes", [{...data}], ["adjusted_operating_result", "adjusted_operating_margin",
          ...(data.break_even_load_factor != null || body.fixed_cost != null ? ["break_even_load_factor"] : [])])
        + financeDisclosure("Assumptions and limitations", `<p>${esc(data.notes[0])}</p>`);
    } catch (error) { if (active() && calculation === revision) output.innerHTML = financeState(error.message, "error"); }
  };
}

function financeOptions(name, choices, current) {
  return `<label>${esc(financeMeaning(name))}<select name="${name}">${choices.map(([key, label]) =>
    `<option value="${key}"${current === key ? " selected" : ""}>${esc(label)}</option>`).join("")}</select></label>`;
}

function financeFilters(report, selection) {
  const options = (key, items) => financeOptions(key, items, selection[key]);
  const source = [["", "All sources"], ["human", "Human flights"], ["system", "Automatic ferry"], ["otto", "Otto cargo"]];
  const input = (name, placeholder) => `<label>${esc(financeMeaning(name))}<input name="${name}" maxlength="80"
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
  host.innerHTML = `<div class="finance-center">
    <nav class="finance-areas" aria-label="Finance reports">${options.map(([key, label, title]) =>
      `<button type="button" data-fin-report="${key}" title="${esc(title)}">${esc(label)}</button>`).join("")}</nav>
    <div class="finance-mast">
      <h2 data-fin-title></h2><span class="finance-basis">Simulated USD <span aria-hidden="true">·</span> UTC</span>
    </div>
    <form class="finance-toolbar" data-fin-period>
      <div class="finance-toolbar-row">
        ${financeOptions("period", [["quarter", "Fiscal quarter"], ["ytd", "Year to date"], ["year", "Completed fiscal year"],
          ["ttm", "Trailing twelve months"], ["custom", "Custom UTC dates"]], state.period.period)}
        ${financeOptions("quarter", quarterChoices, state.period.quarter)}
        ${financeOptions("year", years.slice(1).map(y => [String(y), String(y)]), state.period.year)}
        <label>Start date<input type="date" name="start" value="${esc(state.period.start || "")}"></label>
        <label>Through date<input type="date" name="end" value="${esc(state.period.end || "")}"></label>
        ${financeOptions("compare", [["yoy", "Prior year · elapsed"], ["qoq", "Previous period · elapsed"],
          ["yoy-full", "Prior year · full"], ["qoq-full", "Previous period · full"], ["none", "No comparison"]], state.period.compare)}
        <div class="finance-toolbar-actions">
          <button class="finance-button finance-primary" type="submit">Apply / refresh</button>
          <a class="finance-button finance-secondary" data-fin-export hidden download>
            <svg aria-hidden="true" width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor"
              stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2v8m-3-3 3 3 3-3M3 11v3h10v-3"/></svg>
            Export CSV</a>
        </div>
      </div>
      <details data-fin-extra class="finance-extra">
        <summary>Report filters <span data-fin-filter-count></span></summary><div data-fin-filters class="finance-inputs"></div>
      </details>
    </form>
    <div class="finance-interval" data-fin-interval></div>
    <div data-fin-results aria-live="polite"></div>
    <dialog class="finance-dialog" aria-label="Report detail">
      <div class="finance-dialog-heading"><h3>Report detail</h3>
        <form method="dialog"><button class="finance-button finance-secondary">Close</button></form></div>
      <div data-fin-drill></div>
    </dialog>
  </div>`;
  const active = () => host.isConnected && !$("#view-staff").hidden && S.staffTab === "finance" && S.me?.id === pilot;
  const form = host.querySelector("form[data-fin-period]"), filters = host.querySelector("[data-fin-filters]");
  const output = host.querySelector("[data-fin-results]"), interval = host.querySelector("[data-fin-interval]");
  const dialog = host.querySelector("dialog"), drill = dialog.querySelector("[data-fin-drill]");
  const buttons = [...host.querySelectorAll("[data-fin-report]")];
  const title = host.querySelector("[data-fin-title]"), exportLink = host.querySelector("[data-fin-export]");
  const extra = host.querySelector("[data-fin-extra]"), filterCount = host.querySelector("[data-fin-filter-count]");
  let controller, requestNumber = 0, cursor = null, past = [], displayed, focusSort, resultKey;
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
    if (report === displayed) return;
    displayed = state.report = report;
    resultKey = null;
    cursor = null;
    past = [];
    title.textContent = options.find(([key]) => key === report)[2];
    form.elements.compare.closest("label").hidden = !["overview", "statements", "fleet", "network", "costs"].includes(report);
    buttons.forEach(button => {
      const selected = button.dataset.finReport === report;
      button.setAttribute("aria-pressed", String(selected));
      if (focus && selected) button.focus();
    });
    form.hidden = ["publications", "enterprise"].includes(report);
    interval.hidden = form.hidden;
    if (report === "enterprise") {
      controller?.abort();
      ++requestNumber;
      financeEnterprise(output, () => active() && displayed === "enterprise");
      return;
    }
    if (report === "publications") {
      controller?.abort();
      ++requestNumber;
      financePublications(output, () => active() && displayed === "publications");
      return;
    }
    const reportFilters = state.filters[report] || {};
    filters.innerHTML = financeFilters(report, reportFilters);
    extra.hidden = !filters.hasChildNodes();
    extra.open = false;
    load();
  }
  buttons.forEach((button, index) => {
    button.onclick = () => select(button.dataset.finReport);
    button.onkeydown = event => {
      const destinations = {ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: buttons.length - 1};
      if (!(event.key in destinations)) return;
      event.preventDefault();
      buttons[(destinations[event.key] + buttons.length) % buttons.length].focus();
    };
  });
  host.onclick = event => {
    const jump = event.target.closest("[data-fin-jump]");
    if (jump) {
      select(jump.dataset.finJump, true);
      title.scrollIntoView({block: "nearest"});
      return;
    }
    const sort = event.target.closest("[data-fin-sort]");
    if (!sort) return;
    if (sort.closest("table").dataset.finOrder === "server") {
      const direction = sort.closest("th").getAttribute("aria-sort");
      form.elements.sort.value = sort.dataset.finSort;
      form.elements.direction.value = direction === "ascending" ? "desc" : "asc";
      focusSort = sort.dataset.finSort;
      form.requestSubmit();
    } else financeSortTable(sort);
  };
  form.onsubmit = event => {
    event.preventDefault();
    cursor = null;
    past = [];
    load();
  };

  function showPeriod(data, report, kind) {
    const end = Math.max(Date.parse(data.period.start), Date.parse(data.period.end) - 1);
    const elapsed = data.period.incomplete && kind === "quarter" ? " · QTD" : "";
    const status = data.period.incomplete ? "Incomplete period" + elapsed :
      kind === "ttm" ? "Rolling period" : "Completed period";
    const comparison = data.comparison_period;
    const comparisonText = comparison && ["overview", "statements", "costs"].includes(report)
      ? `${comparison.label} · ${comparison.incomplete ? "elapsed" : "full"}` : "";
    interval.innerHTML = `<strong class="finance-period-label">${esc(data.period.label)}</strong>
      <span class="finance-period-state${data.period.incomplete ? " finance-period-current" : ""}">${esc(status)}</span>
      <span>${esc(financeDate.format(new Date(data.period.start)))} – ${esc(financeDate.format(new Date(end)))} UTC</span>
      ${comparisonText ? `<span title="${esc(financeDateTime(comparison.start) + " – " + financeDateTime(comparison.end) + " (end exclusive)")}">
        Compare ${esc(comparisonText)}</span>` : ""}
      <span class="finance-asof">As of ${esc(financeDateTime(data.as_of))}</span>`;
  }

  async function load() {
    controller?.abort();
    controller = new AbortController();
    const signal = controller.signal, revision = ++requestNumber, report = state.report;
    const sortToRestore = focusSort;
    focusSort = null;
    exportLink.hidden = true;
    exportLink.removeAttribute("href");
    if (dialog.open) dialog.close();
    if (!form.reportValidity()) {
      interval.replaceChildren();
      resultKey = null;
      output.innerHTML = financeState("Enter the selected reporting dates.", "error");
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
    const activeFilters = Object.keys(state.filters[report]).filter(key =>
      !["group", "sort", "direction", "trend_offset"].includes(key) && state.filters[report][key] !== "0").length;
    filterCount.textContent = activeFilters ? String(activeFilters) + " applied" : "";
    if (report === "scenario") {
      interval.innerHTML = '<span class="finance-period-label">Scenario baseline uses the selected UTC period</span>';
      financeScenarios(output, query, active, showPeriod);
      return;
    }
    if (cursor) query.set("cursor", JSON.stringify(cursor));
    const path = report + "?" + query;
    const retained = path === resultKey ? output.querySelector("[data-fin-content]") : null;
    const showStatus = (message, kind, stale) => {
      if (!stale) {
        interval.replaceChildren();
        resultKey = null;
      }
      output.innerHTML = financeState(message, kind);
      if (stale) {
        retained.inert = true;
        output.append(retained);
      }
    };
    showStatus(retained ? "Refreshing report… Showing the last successful result." : "Loading report…", "loading", retained);
    try {
      const data = await financeRead(path, signal);
      if (!active() || revision !== requestNumber) return;
      showPeriod(data, report, inputs.period);
      const exp = new URLSearchParams(query);
      exp.delete("cursor");
      exp.set("report", report);
      if (financeCan("finance.export") && data.status !== "unavailable") {
        exportLink.href = FINANCE_API + "export?" + exp;
        exportLink.hidden = false;
      }
      const navigation = report === "ledger" ? `<div class="finance-pager">
        <button class="finance-button finance-secondary" type="button" data-fin-prev${past.length ? "" : " disabled"}>Previous page</button>
        <span>Page ${past.length + 1}</span>
        <button class="finance-button finance-secondary" type="button" data-fin-next${data.cursor ? "" : " disabled"}>Next page</button></div>` : "";
      const truncation = ((data.truncated && report !== "ledger") || data.current?.truncated || data.schedule?.truncated)
        ? financeState("Showing the first 200 groups. Narrow the filters to inspect additional groups.") : "";
      const coverage = data.treasury?.source_coverage || data.source_coverage;
      const methodology = data.notes.map(note => `<p>${esc(note)}</p>`).join("")
        + (coverage?.length ? financeTable("Retained treasury source dates", coverage.map(row => ({source: financeMeaning(row.source),
          earliest: row.first_at ? financeDateTime(row.first_at) : null, latest: row.last_at ? financeDateTime(row.last_at) : null,
          undated: row.undated})), ["source", "earliest", "latest", "undated"]) : "")
        + financeTable("Metric definitions", Object.entries(data.definitions).map(([key, definition]) =>
          ({metric: financeMeaning(key), ...definition})), ["metric", "unit", "status", "basis"]);
      output.innerHTML = '<div data-fin-content>' + financeBody(report, data, query) + navigation + truncation
        + financeDisclosure("Basis, coverage and limitations", methodology) + "</div>";
      if (sortToRestore) output.querySelector(`[data-fin-sort="${sortToRestore}"]`)?.focus({preventScroll: true});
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
            const detail = await financeRead("statements?" + detailQuery, signal);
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
              const detail = await financeRead(`ledger/${encodeURIComponent(row.source)}/${encodeURIComponent(row.id)}?` +
                new URLSearchParams(state.period), signal);
              fields = detail.transaction;
            }
            if (!active() || !dialog.open || revision !== requestNumber) return;
            const {cargo_allocation: cargo, ...summary} = fields;
            drill.innerHTML = financeTable("", Object.entries(summary).map(([key, value]) =>
              ({metric: financeMeaning(key), value: financeDisplay(key, value)})), ["metric", "value"], "", {region: "Transaction or group details", rowHead: true});
            if (cargo) {
              drill.insertAdjacentHTML("beforeend", ottoEntitlementNotice(cargo));
              const coverage = cargo.shipments?.filter(item => item.awb && item.reason !== "sector_revenue");
              if (coverage?.length) {
                drill.insertAdjacentHTML("beforeend", financeTable("AWB commercial status", coverage.map(item =>
                  ({awb: item.awb, status: ottoRevenueExplanation(item)})), ["awb", "status"]));
              }
              const decisions = cargo.shipments?.filter(item => item.awb && item.review_decision);
              if (decisions?.length) {
                drill.insertAdjacentHTML("beforeend", financeTable("Approved commercial decisions on this flight", decisions.map(item =>
                  ({awb: item.awb, status: CARGO_COMMERCIAL_STATUS[item.review_decision.disposition]})), ["awb", "status"]));
              }
            }
            if (cargo?.items?.length) {
              const entries = cargo.items.map(item => ({awb: item.awb, cargo_revenue: item.amount_cents / 100}));
              drill.insertAdjacentHTML("beforeend", financeTable("AWB allocations included in this flight", entries,
                ["awb", "cargo_revenue"]));
            }
            if (!row.key || !data.comparison_period || !["fleet", "network"].includes(report)) return;
            const group = query.get("group");
            const identity = group === "route" ? {origin: row.dep, destination: row.arr} : {[group]: row.key};
            if (Object.values(identity).some(value => !value)) return;
            const compare = document.createElement("button");
            compare.type = "button";
            compare.className = "finance-button finance-secondary";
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
                const result = await financeRead(report + "?" + comparisonQuery, signal);
                if (!active() || !dialog.open || revision !== requestNumber || !comparison.isConnected) return;
                const previous = result.drill_comparison[0];
                const selected = result.rows[0];
                const comparable = selected?.expense_basis !== "mixed" && selected?.expense_basis === previous?.expense_basis;
                const costFields = new Set(["flight_cost", "contribution", "flight_margin", "cost_per_bh", "profit_per_bh",
                  "cost_per_ton_nm", "cost_per_available_ton_nm"]);
                const columns = report === "network" ? [...FINANCE_GROUP_COLS.slice(1), ...FINANCE_CARGO_COLS] : FINANCE_GROUP_COLS.slice(1);
                comparison.innerHTML = financeCoverageNote(selected) + financeCoverageNote(previous) + financeTable(result.comparison_period.label,
                  columns.filter(key => comparable || !costFields.has(key)).map(key => ({metric: financeLabel(key),
                    selected: financeValue(key, selected?.[key]), previous: financeValue(key, previous?.[key])})), ["metric", "selected", "previous"]);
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
      resultKey = path;
    } catch (error) {
      if (error.name === "AbortError" || !active() || revision !== requestNumber) return;
      const recoverable = !error.status || [429, 503].includes(error.status);
      const stale = retained && recoverable;
      showStatus(error.message + (stale ? " Showing the last successful report (stale)." : ""), "error", stale);
      if (recoverable) {
        const retry = document.createElement("button");
        retry.type = "button";
        retry.className = "finance-button finance-secondary";
        retry.textContent = "Retry report";
        retry.onclick = load;
        output.firstElementChild.after(retry);
      }
      if (error.status === 403) refreshStaffAuthorization();
    }
  }
  select(state.report);
}

async function financeEnterprise(host, active) {
  const money = cents => new Intl.NumberFormat(undefined, {style: "currency", currency: "USD"}).format(cents / 100);
  const renderOptions = values => values.map(value =>
    '<option value="' + esc(value) + '">' + esc(financeLabel(value)) + '</option>').join("");
  const dateLabel = value => value ? new Date(value * 1000).toISOString().replace("T", " ").slice(0, 16) + " UTC" : "Pending";
  const request = (action, data) => api(FINANCE_API + "enterprise/" + action, {
    method: "POST", headers: {"Content-Type": "application/json", "X-PAC-Finance": "enterprise"},
    body: data
  });
  const select = (name, title, values) => '<label>' + esc(title) + '<select name="' + name + '">' +
    renderOptions(values) + '</select></label>';
  const input = (name, title, type = "text", required = true) => '<label>' + esc(title) +
    '<input name="' + name + '" type="' + type + '"' + (required ? " required" : "") + '></label>';
  const editor = (name, title, fields, button = "Save") => '<details class="finance-panel"><summary>' +
    esc(title) + '</summary><form data-editor="' + name + '"><div class="finance-inputs">' + fields +
    '</div><button class="finance-button finance-primary">' + esc(button) + '</button><output></output></form></details>';
  const table = (title, columns, rows) => '<section class="finance-panel"><h3>' + esc(title) +
    '</h3>' + (rows.length ? '<div style="overflow:auto"><table class="finance-table"><thead><tr>' +
    columns.map(value => '<th scope="col">' + esc(value) + '</th>').join("") + '</tr></thead><tbody>' +
    rows.map(row => '<tr>' + row.map(value => '<td>' + esc(String(value)) + '</td>').join("") + '</tr>').join("") +
    '</tbody></table></div>' : '<p>No records yet.</p>') + '</section>';
  host.innerHTML = financeState("Loading operating expenses…", "loading");
  try {
    const view = await api(FINANCE_API + "enterprise", {cache: "no-store"});
    if (!active()) return;
    const {settings, centers, contracts, decisions, postings, health, presets} = view;
    const modes = ["manual", "advisory", "assisted", "managed"];
    const centerNames = Object.fromEntries(centers.map(c => [c.id, c.name]));
    const choice = (name, title, records) => '<label>' + esc(title) + '<select name="' + name +
      '"><option value="">New or select</option>' + records.map(r => '<option value="' + esc(r.id) + '">' +
        esc(r.name) + '</option>').join("") + '</select></label>';
    const refresh = () => { if (active()) financeEnterprise(host, active); };
    const actions = view.manage ? editor("settings", "Rollout and financial controls",
      select("mode", "Stage", ["disabled", "observation", "shadow", "active"]) +
      input("effective", "Initial activation (UTC)", "date", false) + select("autonomy", "Autonomy", modes) +
      input("monthly_budget", "Monthly budget (cents)", "number") +
      input("annual_budget", "Annual budget (cents)", "number") +
      input("authority", "Delegated monthly increase (cents)", "number") +
      input("poll_minutes", "Worker polling interval (minutes)", "number") +
      input("assessment_days", "Assessment interval (days)", "number") +
      input("enterprise_ground_monthly_budget", "Ground monthly budget (cents)", "number", false) +
      input("enterprise_ground_annual_budget", "Ground annual budget (cents)", "number", false) +
      input("enterprise_corporate_monthly_budget", "Corporate monthly budget (cents)", "number", false) +
      input("enterprise_corporate_annual_budget", "Corporate annual budget (cents)", "number", false) +
      '<label><input type="checkbox" name="suspended"> Suspend posting</label>' +
      '<label><input type="checkbox" name="allocate_overhead"> Show management overhead allocation</label>', "Preview financial impact") +
      editor("center", "Manage cost centers", choice("id", "Existing cost center", centers) +
        input("name", "Name") + input("description", "Description") + input("airport", "Airport ICAO", "text", false) +
        input("department", "Department") + input("manager", "Responsible role") + input("region", "Regional profile") +
        input("effective", "Initial center effective date", "date", false) +
        select("model", "Operating model", ["self_handled", "hybrid", "contracted", "ad_hoc", "inactive"]) +
        select("autonomy", "Autonomy", ["inherit", ...modes]) + input("monthly_budget", "Monthly budget (cents)", "number") +
        input("annual_budget", "Annual budget (cents)", "number") + '<label><input type="checkbox" name="active"> Active</label>') +
      editor("contract", "Manage recurring expenses and workforce", choice("id", "Existing commitment", contracts) +
        choice("center", "Cost center", centers) + input("name", "Name") +
        select("service", "Service", ["corporate_personnel", "corporate_technology", "corporate_professional",
          "specialist_screening", "temperature_control", "overflow_storage", "specialist_equipment", "specialist_staff", "specialist_facility",
          "specialist_contract_labor", "separate_security_service"]) +
        select("cadence", "Billing cadence", ["monthly", "daily", "annual", "once"]) +
        select("basis", "Rate basis", ["quantity", "annual_salary", "verified_usage"]) +
        select("workforce_group", "Workforce group (salary commitments)", ["", "ramp", "warehouse", "uld",
          "cargo_administration", "supervision", "station_administration", "station_management", "commercial",
          "equipment", "corporate_administration", "other"]) + input("effective", "Effective day", "date") +
        input("end", "End boundary", "date", false) + input("units", "Units or FTE", "number") +
        input("rate_cents", "Rate (cents)", "number") + input("burden_bps", "Burden (basis points)", "number") +
        input("regional_bps", "Regional multiplier (basis points)", "number") +
        input("maintenance_bps", "Equipment maintenance allowance (basis points)", "number") +
        input("coverage", "Coverage and evidence of distinct service")) +
      editor("director-policy", "Manage station workforce policy", choice("center", "Cost center", centers) +
        [["minimum", "Minimum FTE"], ["maximum", "Maximum FTE"], ["step", "Maximum adjustment"],
          ["productive_hours", "Productive hours per FTE per month"], ["narrow_minutes", "Narrowbody person-minutes per movement"],
          ["wide_minutes", "Widebody person-minutes per movement"], ["minimum_movements", "Minimum observed movements"],
          ["cooldown_days", "Cooldown days"], ["hire_load_pct", "Hiring load threshold (%)"],
          ["reduction_load_pct", "Reduction load threshold (%)"], ["actual_days", "Actual movement observation days"],
          ["trend_days", "Recent trend days"], ["trend_weight_pct", "Recent trend weight (%)"],
          ["movements_per_loader_day", "Widebody movements per loader day"],
          ["ulds_per_forklift_day", "Identified ULDs per forklift day"],
          ["contractor_hour_cents", "Temporary contractor hourly rate (cents)"],
          ["overtime_multiplier_pct", "Overtime rate (% of modeled hourly cost)"]].map(([key, title]) => input(key, title, "number")).join("") +
        '<label><input type="checkbox" name="manual_override"> Freeze automated changes</label>') +
      editor("usage", "Approve verified service usage", choice("id", "Usage commitment",
        contracts.filter(c => c.basis === "verified_usage")) + input("billing_day", "Billing period start", "date") +
        input("units", "Verified units", "number") + input("evidence", "Usage evidence")) +
      editor("preset", "Apply an approved preset",
        select("preset", "Preset", presets.presets.map(p => p.id)) +
        choice("corporate", "Corporate cost center", centers.filter(c => !c.airport)) +
        choice("station", "Station for specialist services", centers.filter(c => c.airport)) +
        input("effective", "Future monthly start", "date") + input("evidence", "Reviewed service coverage"),
        "Preview preset") +
      editor("retry", "Request an audited worker retry", input("reason", "Reason"), "Request retry") +
      (S.me?.id === "PAC0001" ? editor("station-access", "Assign Hub Manager station scope",
        choice("center", "Station", centers.filter(c => c.airport)) + input("pilot_id", "Pilot ID") +
        '<label><input type="checkbox" name="active"> Grant station access</label>') : "") +
      (S.me?.id === "PAC0001" ? editor("reversal", "Reverse a posted expense", choice("id", "Expense",
        postings.filter(p => !p.reversal_of && !postings.some(r => r.reversal_of === p.id))
          .map(p => ({id: p.id, name: p.billing_day + " · " + centerNames[p.center] + " · " + money(p.cents)}))) +
        input("reason", "Correction reason"), "Post reversal") : "") : "";
    const approvals = view.can_resolve ? editor("decision", "Resolve a proposal",
      choice("id", "Pending decision", decisions.filter(d => d.status === "proposed")
        .map(d => ({id: d.id, name: (centerNames[d.center] || d.center) + " · " + d.data.previous + " → " + d.data.proposed + " FTE"}))) +
      select("decision", "Decision", ["approve", "reject"])) : "";
    host.innerHTML = table("Overview", ["Rollout", "Autonomy", "Posted this month", "Forecast 30 days", "Forecast 90 days", "Forecast 365 days"],
      [[financeLabel(settings.mode) + (settings.suspended ? " · Suspended" : ""), financeLabel(settings.autonomy),
        money(view.posted_cents), money(view.forecast[30]), money(view.forecast[90]), money(view.forecast[365])]]) +
      '<p>Approved virtual workforce ' + esc(String(view.workforce)) + ' FTE · Fixed commitments over 30 days ' +
        esc(money(view.committed[30])) + ' · Usage limit over 30 days ' + esc(money(view.forecast[30] - view.committed[30])) + '</p>' +
      (settings.effective ? '<p>Initial posting boundary ' + esc(settings.effective) + ' UTC</p>' : "") +
      table("Cost centers and station economics", ["Name", "Airport", "Operating model", "Observed movements", "Posted this month", "30-day forecast", "Monthly budget"],
        centers.map(c => [c.name, c.airport || "Corporate", financeLabel(c.model), c.activity.reduce((sum, r) => sum + r.movements, 0),
          money(c.posted_cents), money(c.forecast_30), money(c.monthly_budget)])) +
      table("Cargo workload evidence · trailing 90 days", ["Station", "Custody arrivals", "Through shipments", "Identified ULD arrivals"],
        centers.filter(c => c.airport).map(c => [c.airport, c.cargo.custody_arrivals ?? "Unavailable",
          c.cargo.retained_through_shipments ?? "Unavailable", c.cargo.identified_uld_arrivals ?? "Unavailable"])) +
      table("Equipment recommendations · 30-day evidence", ["Station", "Peak widebody movements", "Peak identified ULD arrivals", "High loaders", "Forklifts"],
        centers.filter(c => c.equipment).map(c => [c.airport, c.equipment.peak_widebody_movements ?? "Unavailable",
          c.equipment.peak_identified_uld_arrivals ?? "Unavailable", c.equipment.high_loaders ?? "Review evidence",
          c.equipment.forklifts ?? "Review evidence"])) +
      table("Warehouse capacity recommendations", ["Station", "Current occupancy", "Recommendation"],
        centers.filter(c => c.warehouse).map(c => [c.airport, c.warehouse.occupancy_pct + "%", c.warehouse.recommendation])) +
      (view.budgets.length ? table("Expense category budgets", ["Period", "Category", "Approved", "Posted", "Projected", "Variance"],
        view.budgets.map(b => [financeLabel(b.period), b.category, b.approved == null ? "Unset" : money(b.approved),
          money(b.posted), money(b.forecast), b.variance == null ? "Unavailable" : money(b.variance)])) : "") +
      table("Approved commitments", ["Name", "Cost center", "Cadence", "Workforce group", "Units or FTE", "Next billing date", "Expense"],
        contracts.map(c => [c.name, centerNames[c.center], financeLabel(c.cadence),
          c.workforce_group ? financeLabel(c.workforce_group) : "—", c.units, c.next_day || "None", money(c.cents) + (c.basis === "verified_usage" ? " limit" : "")])) +
      table("Ground Operations Director", ["Cost center", "Status", "Current FTE", "Proposed FTE", "Evidence", "Surge hours", "Temporary labor estimate", "Reason"],
        decisions.map(d => [centerNames[d.center], financeLabel(d.status), d.data.previous, d.data.proposed,
          d.data.evidence.covered_days + " days · " + d.data.evidence.confidence,
          d.data.surge_hours ?? "Unavailable",
          d.data.contractor_estimate_cents != null ? money(d.data.contractor_estimate_cents) + " contractor" :
            d.data.overtime_estimate_cents != null ? money(d.data.overtime_estimate_cents) + " overtime" : "Unavailable",
          d.data.reason || "Movement-based assessment"])) +
      '<p>Last assessment ' + esc(dateLabel(view.last_assessment)) + ' · Worker last succeeded ' +
        esc(dateLabel(health?.last_ok)) + ' · Next check ' +
        esc(dateLabel(view.worker.tasks?.["Assessment and settlement"]?.next_at)) +
        (health?.error ? ' · ' + esc(health.error) : '') + '</p>' +
      (view.allocation ? table("Corporate overhead allocation · management only", ["Station", "Allocated cost"],
        [...Object.entries(view.allocation.stations).filter(([, cents]) => cents).map(([airport, cents]) => [airport, money(cents)]),
          ["Unallocated", money(view.allocation.unallocated_cents)]]) : "") +
      table("Expense history", ["Cost center", "Service", "Billing day", "Ledger entry", "Amount", "Explanation"],
        postings.map(p => [centerNames[p.center], financeLabel(p.service), p.billing_day, p.ledger_id, money(p.cents),
          p.reason || p.terms.coverage])) +
      table("Illustrative preset comparison", ["Preset", "Monthly", "Annual", "Assumptions"],
        presets.presets.map(p => [p.name, money(p.monthly_cents), money(p.annual_cents), p.basis])) + actions + approvals;
    if (!view.manage && !view.can_resolve) return;
    const fill = (form, values) => {
      Array.from(form.elements).forEach(field => {
        if (!field.name || !(field.name in values)) return;
        if (field.type === "checkbox") field.checked = values[field.name];
        else field.value = values[field.name] ?? "";
      });
    };
    const defaults = {
      settings: {poll_minutes: 15, assessment_days: 7, ...settings}, center: {name: "", description: "", airport: "", region: "", department: "", manager: "", effective: "",
        model: "contracted", autonomy: "inherit", monthly_budget: 0, annual_budget: 0, active: true},
      contract: {center: "", name: "", coverage: "", cadence: "monthly", service: "corporate_technology", basis: "quantity", workforce_group: "",
        units: 1, rate_cents: 0, burden_bps: 0, regional_bps: 10000, maintenance_bps: 0, effective: "", end: ""},
      "director-policy": {minimum: 0, maximum: 10, step: 1, productive_hours: 130, narrow_minutes: 120,
        wide_minutes: 240, minimum_movements: 30, cooldown_days: 45, hire_load_pct: 85, reduction_load_pct: 45,
        actual_days: 90, trend_days: 30, trend_weight_pct: 50,
        movements_per_loader_day: 8, ulds_per_forklift_day: 30, contractor_hour_cents: 0,
        overtime_multiplier_pct: 150, manual_override: false}
    };
    host.querySelectorAll("[data-editor]").forEach(form => {
      const kind = form.dataset.editor;
      fill(form, defaults[kind] || {});
      const selector = kind === "director-policy" ? form.elements.center : form.elements.id;
      const selected = () => (kind === "contract" ? contracts : centers).find(record => record.id === selector?.value);
      if (["center", "contract", "director-policy"].includes(kind)) selector.onchange = () => {
        const record = selected();
        if (kind === "director-policy") fill(form, {...defaults[kind], ...record?.director_policy});
        else {
          fill(form, {...defaults[kind], ...record});
          if (kind === "contract" && record) {
            form.elements.effective.value = "";
            form.elements.maintenance_bps.value = record.maintenance_bps ?? 0;
          }
        }
      };
      form.onsubmit = async event => {
        event.preventDefault();
        const body = Object.fromEntries(new FormData(form));
        for (const field of form.elements) {
          if (field.type === "number") body[field.name] = field.value === "" ? null : Number(field.value);
          if (field.type === "checkbox") body[field.name] = field.checked;
        }
        if (kind === "settings") body.revision = view.revision;
        if (["center", "contract"].includes(kind)) body.revision = selected()?.revision || 0;
        if (kind === "director-policy") body.revision = selected()?.director_revision || 0;
        const output = form.querySelector("output"), button = event.submitter;
        button.disabled = true;
        output.textContent = "";
        try {
          if (kind === "settings" || kind === "preset") {
            const preview = await request(kind === "preset" ? "preset-preview" : "preview", body);
            if (!active()) return;
            output.textContent = kind === "preset" ? preview.expenses.length + " proposed commitments · Monthly " +
              money(preview.monthly) + " · Annual " + money(preview.annual) + " " :
              "Projected commitments · 30 days " + money(preview.forecast[30]) +
              " · 90 days " + money(preview.forecast[90]) + " · 365 days " + money(preview.forecast[365]) +
              " · Past-due fixed commitments " + money(preview.arrears_cents) + " ";
            const confirm = document.createElement("button");
            confirm.type = "button";
            confirm.className = "finance-button finance-secondary";
            confirm.textContent = "Confirm preview";
            confirm.onclick = async () => {
              confirm.disabled = true;
              try {
                await request(kind, {...body, token: preview.token});
                refresh();
              } catch (error) {
                output.textContent = error.message;
              }
            };
            output.append(confirm);
          } else {
            await request(kind, body);
            refresh();
          }
        } catch (error) {
          output.textContent = error.message;
        } finally {
          button.disabled = false;
        }
      };
    });
  } catch (error) {
    if (active()) host.innerHTML = financeState(error.message, "error");
  }
}
