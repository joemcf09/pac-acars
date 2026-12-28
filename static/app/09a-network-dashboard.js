/* Staff network review. One snapshot per visit, filter change or manual refresh. */
async function staffNetworkDashboard() {
  const host = $("#staffBody");
  const visit = staffNavigationVisit;
  host.innerHTML = `<div class="nmd">
    <div class="nmd-header"><h2>Network Dashboard</h2>
      <div class="nmd-controls">
        <label for="nmdPeriod">Reporting period
          <select id="nmdPeriod"><option value="24h">Last 24 hours</option><option value="7">Last 7 days</option>
            <option value="30">Last 30 days</option><option value="qtd">Quarter to date</option><option value="90">Last 90 days</option></select>
        </label>
        <label for="nmdSource">Operations source
          <select id="nmdSource"><option value="all">All Operations</option><option value="human">Human Flights</option>
            <option value="otto">Otto Flights</option></select>
        </label>
        <button type="button" class="btn ghost small" id="nmdRefresh">Refresh</button>
      </div>
    </div>
    <p class="muted" role="status" id="nmdStatus"></p>
    <div id="nmdResults"></div>
  </div>`;
  const picker = host.querySelector("#nmdPeriod");
  const source = host.querySelector("#nmdSource");
  const refresh = host.querySelector("#nmdRefresh");
  const status = host.querySelector("#nmdStatus");
  const results = host.querySelector("#nmdResults");
  picker.value = S.networkDashboardDays || "7";
  source.value = S.networkDashboardSource || "all";
  let request, retryTimer;
  const load = async (force = false, attempt = 0) => {
    clearTimeout(retryTimer);
    request?.abort();
    const current = request = new AbortController();
    const isCurrent = () => current === request && visit === staffNavigationVisit && results.isConnected && !$("#view-staff").hidden;
    S.networkDashboardDays = picker.value;
    S.networkDashboardSource = source.value;
    status.classList.remove("nmd-sr");
    status.textContent = "Loading network snapshot…";
    results.setAttribute("aria-busy", "true");
    if (!force && attempt === 0) results.replaceChildren();
    const retry = seconds => {
      if (attempt >= 2) return false;
      retryTimer = setTimeout(() => {
        if (isCurrent()) load(force, attempt + 1);
      }, Math.max(1, Math.min(5, Number(seconds) || 2)) * 1000);
      return true;
    };
    try {
      const params = new URLSearchParams({period: picker.value, source: source.value});
      if (force) params.set("refresh", "1");
      const data = await api("/api/staff/network-dashboard?" + params, {signal: current.signal});
      if (!isCurrent()) return;
      status.classList.toggle("nmd-sr", !data.stale && data.state !== "partial");
      status.textContent = data.stale ? "Showing the last successful snapshot. Updated data is temporarily unavailable."
        : data.state === "partial" ? "Some reporting sections are unavailable. Use Refresh to try again." : "Snapshot ready.";
      results.innerHTML = renderNetworkSnapshot(data);
      bindNetworkTables(results, data);
      if (data.stale) retry(data.retry_after);
    } catch (error) {
      if (!isCurrent()) return;
      if ([401, 403].includes(error.status)) {
        results.replaceChildren();
        status.textContent = "Staff access is required. Sign in with an authorized account.";
      } else {
        results.replaceChildren();
        status.textContent = error.status === 503 && retry(error.data?.retry_after)
          ? "Network snapshot temporarily unavailable. Retrying shortly."
          : "Network snapshot temporarily unavailable. Use Refresh to try again.";
      }
    } finally {
      if (isCurrent()) results.removeAttribute("aria-busy");
    }
  };
  picker.addEventListener("change", () => load());
  source.addEventListener("change", () => load());
  refresh.addEventListener("click", () => load(true));
  await load();
}

const nmdNumber = new Intl.NumberFormat(undefined, {maximumFractionDigits: 2});
const nmdUsd = new Intl.NumberFormat(undefined, {style: "currency", currency: "USD", maximumFractionDigits: 2});
const nmdSources = {human: "Human", otto: "Otto", system: "Automatic ferry"};
const nmdValue = (n, unit = "") => n == null ? "—" : nmdNumber.format(n) + unit;
const nmdMoney = n => n == null ? "—" : nmdUsd.format(n);
const nmdUnavailable = label => `<p class="muted">${esc(label)} is unavailable for this snapshot.</p>`;
const nmdLink = (route, label, query) => `<a href="#staff/${route}${query ? "?" + esc(new URLSearchParams(query)) : ""}">${esc(label)}</a>`;
const nmdPriorities = (station, label = "Otto Dispatch Priorities") =>
  nmdLink("otto", label, {tab:"priorities", dep:station || ""});
const nmdTile = (label, display, detail = "") =>
  `<div class="stat-tile"><span>${label}</span><b>${display}</b>${detail ? `<small>${detail}</small>` : ""}</div>`;
const nmdTiles = items => `<div class="stat-tiles">${items.map(([label, value, unit]) => nmdTile(label, nmdValue(value, unit))).join("")}</div>`;

function nmdTable(columns, rows, label) {
  return `<div class="nmd-table" tabindex="0" role="region" aria-label="${label}"><table class="fin-table" aria-label="${label}">
    <thead><tr>${columns.map((name, i) => `<th scope="col"${i ? ' class="r"' : ""}>${name}</th>`).join("")}</tr></thead>
    <tbody>${rows.map(([name, ...metrics]) => `<tr><th scope="row">${name}</th>${metrics.map(n => `<td class="r">${n}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

function nmdActivity(data) {
  const {history, activity} = data;
  if (!history) return nmdUnavailable("Flight history");
  if (!history.flights) return '<p class="muted">No completed flights in this period.</p>';
  const max = Math.max(1, ...activity.map(row => row.flights));
  const keys = Object.keys(history.sources);
  const short = t => data.period === "24h" ? aviation.stamp(t).split(" ").at(-1) : aviation.date(t);
  const label = bucket => `${aviation.stamp(bucket.start)} · ${keys.map(
    key => `${nmdSources[key]} ${nmdValue(bucket.sources[key])}`).join(", ")}${bucket.partial ? " · partial bucket" : ""}`;
  return `<div class="nmd-legend">${keys.map(key => `<span><i class="nmd-${key}"></i>${nmdSources[key]}</span>`).join("")}
    ${activity.at(-1)?.partial ? '<span><i class="nmd-partial"></i>Partial bucket</span>' : ""}
    <span class="muted">${nmdValue(history.flights)} completed legs</span></div>
    <ol class="nmd-activity" aria-label="Completed flights by ${data.period === "24h" ? "hour" : data.period === "90" ? "seven-day period" : "day"}">
    ${activity.map(bucket => `<li class="${bucket.partial ? "nmd-partial" : ""}" title="${esc(label(bucket))}">
      ${keys.map(key => `<span aria-hidden="true" class="nmd-${key}" style="--size:${100 * bucket.sources[key] / max}%"></span>`).join("")}
      <span class="nmd-sr">${esc(label(bucket))}</span></li>`).join("")}</ol>
    <div class="nmd-dates muted"><span>${esc(short(data.since))}</span><span>${esc(short(data.end))}</span></div>`;
}

function nmdContribution(history, money) {
  if (!history) return nmdUnavailable("Flight contribution");
  const sources = Object.keys(history.sources);
  const rows = [["Completed legs", "flights", ""], ["Block hours", "block_hours", " h"],
    ["Leg freight", "freight_lbs", " lb"]].map(([label, field, unit]) => {
    const total = history[field];
    const share = key => total > 0 && history.sources[key][field] != null ? 100 * history.sources[key][field] / total : null;
    return `<div class="nmd-share"><strong>${label}</strong>
      <div class="nmd-share-track" aria-hidden="true">${sources.map(key =>
        `<i class="nmd-${key}" style="width:${share(key) ?? 0}%"></i>`).join("")}</div>
      <div>${sources.map(key => `<span>${nmdSources[key]} ${nmdValue(history.sources[key][field], unit)}
        ${share(key) == null ? "" : `<small>(${nmdValue(share(key), "%")})</small>`}</span>`).join("")}</div></div>`;
  });
  if (money?.contribution != null) {
    rows.push(`<div class="nmd-share"><strong>Recorded operating contribution</strong><div>${Object.entries(money.sources).map(
      ([key, row]) => `<span>${nmdSources[key]} ${nmdMoney(row.contribution)}
        ${money.contribution > 0 && row.contribution != null ?
          `<small>(${nmdValue(row.contribution / money.contribution * 100, "%")})</small>` : ""}</span>`
    ).join("")}</div></div>`);
  }
  return rows.join("");
}

function nmdAttention(data) {
  const has = key => data.sections.includes(key);
  const items = data.attention.map(item => {
    const icao = esc(item.icao || "");
    const count = nmdValue(item.count);
    const content = {
      stranded: [`${icao} has ${nmdValue(item.waiting_lbs, " lb")} waiting and no dispatch-ready aircraft.`,
        has("otto") && item.otto_station ? nmdPriorities(item.icao) : nmdLink("cargostock", "Cargo Demand Management")],
      overdue: [`${count} waiting shipments have reached a recorded delivery deadline.`, nmdLink("cargostock", "Cargo Demand Management")],
      due: [`${count} waiting shipments have a recorded deadline within 24 hours.`, nmdLink("cargostock", "Cargo Demand Management")],
      dwell: [`The longest recorded dwell at ${icao} is ${nmdValue(item.oldest_hours, " hours")}.`, nmdLink("cargostock", "Cargo Demand Management")],
      grounded: [`${count} aircraft are in maintenance, grounded or AOG.`, nmdLink("mx-control", "Maintenance Control")],
      approaching: [`${count} aircraft are approaching a maintenance limit.`, nmdLink("mx-control", "Maintenance Control")],
      imbalance: [`${icao} recorded ${nmdValue(item.arrivals)} arrivals and ${nmdValue(item.departures)} departures this period.`,
        has("schedules") ? nmdLink("schedules", "Scheduled Operations Center") : ""],
      idle: [`${icao} has ${nmdValue(item.ready)} dispatch-ready aircraft currently positioned.`, nmdLink("airframes", "Airframes")],
      exceptions: [`${count} operational exceptions await a decision.`, nmdLink("exceptions", "Operational Exceptions")],
      acmi: [`${count} prepared ACMI plans await approval.`, nmdLink("acmi", "ACMI Contracts")],
      schedule: [`${count} dated departures expired unstarted in the past 48 hours.`, nmdLink("schedules", "Scheduled Operations Center")],
      otto_recovery: [`${count} Otto operations need recovery.`, nmdLink("otto", "Otto Cargo Flights")]
    }[item.kind];
    return content ? `<li><span class="nmd-severity ${item.level === "high" ? "nmd-high" : ""}">${item.level === "high" ? "High" : "Review"}</span>
      <span>${content[0]}</span>${content[1]}</li>` : "";
  });
  return items.length ? `<ul class="nmd-attention">${items.join("")}</ul>` :
    '<p class="muted">No management exceptions surfaced in the available data.</p>';
}

function renderNetworkSnapshot(data) {
  const {history, cargo, fleet, finance, sections} = data;
  const has = key => sections.includes(key);
  const stamp = t => esc(aviation.stamp(t));
  const split = (field, unit = "") => Object.entries(history?.sources || {}).map(
    ([key, row]) => `${nmdSources[key]} ${nmdValue(row[field], unit)}`).join(" · ");
  const financeBreakdown = Object.entries(finance?.sources || {}).map(([key, row]) =>
    [nmdSources[key], nmdMoney(row.revenue), nmdMoney(row.flight_cost), nmdMoney(row.contribution)]);
  return `<div class="nmd-meta muted">
      <span>Reporting window <strong>${stamp(data.since)} to ${stamp(data.end)}</strong>${data.partial ? " · partial interval" : ""}</span>
      <span>As of <time datetime="${new Date(data.snapshot_at * 1000).toISOString()}">${stamp(data.snapshot_at)}</time></span>
    </div>
    ${data.unavailable.length || history?.partial || history?.missing_block || history?.missing_payload ?
      '<p class="nmd-notice muted">Some figures have incomplete coverage. A dash indicates unavailable data.</p>' : ""}
    <section class="card nmd-section nmd-network">
      <h3>Network performance</h3>
      <div class="stat-tiles">
        ${nmdTile("Completed flights", nmdValue(history?.flights), split("flights"))}
        ${nmdTile("Leg-carried freight", nmdValue(history?.freight_lbs, " lb"), split("freight_lbs", " lb"))}
        ${nmdTile("Block hours", nmdValue(history?.block_hours, " h"), split("block_hours", " h"))}
        ${nmdTile("Active human pilots", nmdValue(history?.pilots))}
        ${has("cargo") ? nmdTile("Shipments delivered", nmdValue(cargo?.delivered), "Network-wide") : ""}
        ${has("cargo") ? nmdTile("On-time delivery", nmdValue(cargo?.on_time_pct, "%"),
          cargo?.deadline_deliveries ? `Known deadlines · ${nmdValue(cargo.deadline_deliveries)} deliveries` :
          cargo?.delivered == null ? "Delivery history unavailable" : "No qualifying deliveries with known deadlines") : ""}
      </div>
    </section>
    <section class="card nmd-section">
      <h3>Management Attention</h3>${nmdAttention(data)}
    </section>
    <div class="nmd-panels">
      <section class="card nmd-section"><h3>Completed flight activity</h3>${nmdActivity(data)}</section>
      <section class="card nmd-section"><h3>Operational contribution</h3>${nmdContribution(history, finance)}</section>
    </div>
    <div class="nmd-panels">
      ${has("fleet") ? `<section class="card nmd-section"><h3>Fleet readiness and utilization</h3>
        ${fleet ? `<p class="muted">Current fleet · network-wide</p>
        ${nmdTiles([["Active fleet", fleet.total], ["Dispatch ready", fleet.ready], ["Readiness", fleet.readiness_pct, "%"],
          ["Operating", fleet.operating], ["Assigned", fleet.assigned], ["Maintenance", fleet.maintenance], ["AOG", fleet.aog],
          ["Otherwise restricted", fleet.restricted], ...(fleet.acmi_reserved == null ? [] : [["ACMI reserved", fleet.acmi_reserved]])])}
        <p class="muted">${nmdValue(fleet.retired)} retired · ${nmdValue(fleet.pending_delivery)} pending delivery
          · ${nmdValue(fleet.human_active)} human flights tracking · ${nmdValue(fleet.otto_active)} Otto flights held or operating</p>
        ${has("maintenance") ? `<p class="muted">Approaching a maintenance limit ${nmdValue(fleet.approaching)} · In work ${nmdValue(fleet.in_work)}
          · Awaiting return to service ${nmdValue(fleet.awaiting_release)}</p>` : ""}
        ${fleet.committed_acmi == null ? "" : `<p class="muted">${nmdValue(fleet.committed_acmi)} current ACMI commitments across all fleet states</p>`}
        <h4>Utilization in the reporting window</h4>
        ${nmdTiles([["Current tails utilized", fleet.used], ["Current tails without recorded use", fleet.unused],
          ["Daily hours per current active tail", fleet.hours_per_aircraft_day, " h"],
          ["Positioning hours", history?.positioning_hours, " h"],
          ...(fleet.automatic_ferry_hours == null ? [] : [["Automatic ferry hours", fleet.automatic_ferry_hours, " h"]])])}
        ${nmdLink("airframes", "Airframes")}` : nmdUnavailable("Fleet reporting")}</section>` : ""}
      ${has("cargo") ? `<section class="card nmd-section"><h3>Cargo network health</h3>
        ${cargo ? `<p class="muted">Current waiting inventory · network-wide</p>
        ${nmdTiles([["Waiting freight", cargo.waiting_lbs, " lb"], ["Waiting shipments", cargo.waiting_shipments],
          ["Stations holding freight", cargo.waiting_stations], ["Deadline reached", cargo.overdue],
          ["Freight past deadline", cargo.overdue_lbs, " lb"], ["Due in 24 hours", cargo.due],
          ["Mean station dwell", cargo.dwell_hours, " h"]])}
        <h4>Cargo in the reporting window · network-wide</h4>
        ${cargo.delivered == null ? nmdUnavailable("Cargo history") : nmdTiles([["Native orders received", cargo.generated_shipments], ["Native order freight", cargo.generated_lbs, " lb"],
          ["Unique delivered freight", cargo.delivered_lbs, " lb"], ["Delivered pieces", cargo.delivered_pieces],
          ["Native delivered freight", cargo.native_lbs, " lb"], ["Interline delivered freight", cargo.interline_lbs, " lb"]])}
        <p class="muted">Historical backlog change is unavailable.${cargo.legacy_deliveries ?
          ` ${nmdValue(cargo.legacy_deliveries)} deliveries use their legacy ledger time.` : ""}</p>
        ${nmdLink("cargostock", "Cargo Demand Management")}` : nmdUnavailable("Cargo reporting")}</section>` : ""}
    </div>
    <section class="card nmd-section">
      <h3>Station overview</h3>
      <div class="nmd-controls">
        <label>Find a ranked station<input id="nmdStationSearch" type="search" maxlength="8" placeholder="ICAO"></label>
        <label>Sort stations<select id="nmdStationRank">
          ${cargo ? '<option value="waiting_lbs">Waiting freight</option><option value="waiting_shipments">Waiting shipments</option>' : ""}
          <option value="movement">Flight activity</option>${fleet ? '<option value="ready">Dispatch-ready aircraft</option>' : ""}
          <option value="imbalance">Arrival / departure imbalance</option></select></label>
      </div>
      <p class="muted">Top 20 matches. Movements cover the reporting window. Fleet and waiting cargo are current, network-wide figures.</p>
      <div data-nmd-stations></div>
    </section>
    <section class="card nmd-section">
      <div class="nmd-heading-row"><h3>Top cargo lanes</h3><label>Rank lanes
        <select id="nmdLaneRank"><option value="lbs">Transported weight</option><option value="flights">Completed cargo flights</option></select>
      </label></div>
      <div data-nmd-lanes></div>
    </section>
    ${has("finance") ? `<section class="card nmd-section"><h3>Financial operating snapshot</h3>
      ${finance ? `<p class="muted">Recorded flight settlement · simulated USD · Staff Finance population</p>
        <div class="stat-tiles">
          ${nmdTile("Flight operating revenue", nmdMoney(finance.revenue))}
          ${nmdTile("Direct operating costs", nmdMoney(finance.flight_cost))}
          ${nmdTile("Operating contribution", nmdMoney(finance.contribution))}
          ${nmdTile("Contribution margin", nmdValue(finance.flight_margin, "%"))}
          ${nmdTile("Revenue per covered pound", nmdMoney(finance.revenue_per_lb))}
          ${nmdTile("Direct cost per covered block hour", nmdMoney(finance.cost_per_bh))}
        </div>${financeBreakdown.length ? nmdTable(["Source", "Revenue", "Direct costs", "Contribution"], financeBreakdown, "Recorded settlement by source") : ""}
        <p class="muted">Revenue recorded on ${nmdValue(finance.priced)} of ${nmdValue(finance.flights)} Finance records.
        Cost recorded on ${nmdValue(finance.cost_covered)} of those priced records. Includes applicable incident costs and automatic ferry in All Operations.</p>
        ${nmdLink("finance", "Staff Finance")}` : nmdUnavailable("Financial reporting")}</section>` : ""}`;
}

function bindNetworkTables(root, data) {
  const find = root.querySelector("#nmdStationSearch");
  const ranking = root.querySelector("#nmdStationRank");
  const stationTarget = root.querySelector("[data-nmd-stations]");
  const laneRank = root.querySelector("#nmdLaneRank");
  const laneTarget = root.querySelector("[data-nmd-lanes]");
  const stationRows = () => {
    const query = find.value.trim().toUpperCase();
    const score = r => ranking.value === "movement" ? r.arrivals + r.departures : (r[ranking.value] ?? 0);
    const rows = data.stations.filter(r => r.icao.includes(query))
      .sort((a, b) => score(b) - score(a) || b.waiting_lbs - a.waiting_lbs || a.icao.localeCompare(b.icao)).slice(0, 20);
    const columns = ["Station", "Arrivals / departures", ...(data.fleet ? ["Ready / positioned"] : []),
      ...(data.cargo ? ["Waiting freight", "Shipments"] : [])];
    const pair = (n, m) => `${nmdValue(n)} / ${nmdValue(m)}`;
    const report = r => {
      const parts = Object.keys(data.history?.sources || {}).map(key =>
        `${nmdSources[key]} ${pair(r.sources[key + "_arrivals"] || 0, r.sources[key + "_departures"] || 0)}`);
      const station = data.sections.includes("otto") && r.otto_station && r.waiting_lbs > 0 ? nmdPriorities(r.icao, r.icao) : esc(r.icao);
      return [station, data.history ? `${pair(r.arrivals, r.departures)}<small>${parts.join(" · ")}</small>` : "—",
        ...(data.fleet ? [`${pair(r.ready, r.aircraft)}${r.waiting_lbs >= 10000 && !r.ready ? "<small>No ready aircraft</small>" : ""}`] : []),
        ...(data.cargo ? [nmdValue(r.waiting_lbs, " lb"), `${nmdValue(r.waiting_shipments)}${r.overdue ? `<small>${nmdValue(r.overdue)} deadline reached</small>` : ""}`] : [])];
    };
    stationTarget.innerHTML = rows.length ? nmdTable(columns, rows.map(report), "Station overview") :
      '<p class="muted">No ranked stations match.</p>';
  };
  const laneRows = () => {
    const key = laneRank.value;
    const rows = [...data.lanes].sort((a, b) => b[key] - a[key] || a.dep.localeCompare(b.dep) || a.arr.localeCompare(b.arr)).slice(0, 10);
    laneTarget.innerHTML = rows.length ? nmdTable(["Leg", "Cargo flights", "Transported weight", "Source contribution"],
      rows.map(r => [`${esc(r.dep)} → ${esc(r.arr)}`, nmdValue(r.flights), nmdValue(r.lbs, " lb"),
        Object.entries(data.history.sources).map(([key]) =>
          `${nmdSources[key]} ${nmdValue(r.sources[key]?.flights || 0)} · ${nmdValue(r.sources[key]?.lbs || 0, " lb")}`).join("<br>")]),
      "Top cargo lanes") : `<p class="muted">${data.history ? "No completed cargo lanes in this period." : "Cargo lane history is unavailable."}</p>`;
  };
  find.addEventListener("input", stationRows);
  ranking.addEventListener("change", stationRows);
  laneRank.addEventListener("change", laneRows);
  stationRows();
  laneRows();
}
