/* Staff network review. Only a visit or a period change requests a snapshot. */
async function staffNetworkDashboard() {
  if ($("#view-staff").hidden) return;
  const host = $("#staffBody");
  host.innerHTML = `<div class="nmd">
    <div class="profile-bar nmd-header"><h2>Network Dashboard</h2>
      <label class="nmd-period" for="nmdPeriod">Reporting period
        <select id="nmdPeriod"><option value="7">7 days</option><option value="30">30 days</option><option value="90">90 days</option></select>
      </label>
    </div>
    <p class="muted" role="status" id="nmdStatus"></p>
    <div id="nmdResults"></div>
  </div>`;
  const picker = host.querySelector("#nmdPeriod");
  const status = host.querySelector("#nmdStatus");
  const results = host.querySelector("#nmdResults");
  picker.value = S.networkDashboardDays || "30";
  let request;
  const load = async () => {
    request?.abort();
    const current = request = new AbortController();
    const isCurrent = () => current === request && host.isConnected && !$("#view-staff").hidden;
    S.networkDashboardDays = picker.value;
    status.classList.remove("nmd-sr");
    status.textContent = "Loading network snapshot…";
    results.replaceChildren();
    try {
      const data = await api(`/api/staff/network-dashboard?days=${picker.value}`, { signal: current.signal });
      if (!isCurrent()) return;
      status.classList.toggle("nmd-sr", !data.stale);
      status.textContent = data.stale ? "Showing the last successful snapshot. Updated data is temporarily unavailable." : "Snapshot ready.";
      results.innerHTML = renderNetworkSnapshot(data);
    } catch (error) {
      if (!isCurrent()) return;
      status.textContent = [401, 403].includes(error.status) ? "Staff access is required. Sign in with an authorized account." :
        "Network snapshot temporarily unavailable. Please revisit the dashboard later.";
    }
  };
  picker.addEventListener("change", load);
  await load();
}

function renderNetworkSnapshot(data) {
  const { history, cargo, fleet, activity, lanes, stations, attention } = data;
  const date = value => new Date(value * 1000);
  const utcDate = value => date(value).toLocaleDateString("en-US", { timeZone: "UTC", year: "numeric", month: "short", day: "numeric" });
  const utcTime = value => date(value).toISOString().slice(11, 16) + " UTC";
  const value = (n, suffix = "") => n == null ? "–" : fmt(n) + suffix;
  const tile = (label, display) => `<div class="stat-tile"><span>${label}</span><b>${display}</b></div>`;
  const tiles = items => `<div class="stat-tiles">${items.map(([label, n, unit]) => tile(label, value(n, unit))).join("")}</div>`;
  const table = (columns, rows, label) => `<div class="nmd-table" tabindex="0" role="region" aria-label="${label}">
    <table class="fin-table" aria-label="${label}"><thead><tr>${columns.map((name, i) => `<th scope="col"${i ? ' class="r"' : ""}>${name}</th>`).join("")}</tr></thead>
    <tbody>${rows.map(([name, ...metrics]) => `<tr><th scope="row">${name}</th>${metrics.map(n => `<td class="r">${n}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  const maxFlights = Math.max(1, ...activity.map(bucket => bucket.flights));
  const chart = history?.flights ? `<ol class="nmd-activity" aria-label="Completed flights by ${data.days === 90 ? "seven-day period" : "day"}">${activity.map(bucket => {
    const label = `${utcDate(bucket.start)}${bucket.days > 1 ? ` to ${utcDate(bucket.start + (bucket.days - 1) * 86400)}` : ""} · ${fmt(bucket.flights)} flights`;
    return `<li title="${esc(label)}"><span aria-hidden="true" style="--size:${100 * bucket.flights / maxFlights}%"></span><span class="nmd-sr">${esc(label)}</span></li>`;
  }).join("")}</ol><div class="nmd-dates muted"><span>${esc(utcDate(data.since))}</span><span>${esc(utcDate(data.snapshot_at))}</span></div>` :
    `<p class="muted">${history ? "No completed flights in this period." : "Flight history is unavailable."}</p>`;
  const percent = n => n == null ? "–" : esc(n) + "%";
  const observationText = item => {
    switch (item.kind) {
      case "cargo": return `${esc(item.icao)} holds ${percent(item.share)} of recorded waiting freight.`;
      case "maintenance": return `${fmt(item.maintenance)} aircraft in maintenance categories${item.aog == null ? "" : ` and ${fmt(item.aog)} aircraft with open AOG cases`}.`;
      case "imbalance": return `${esc(item.icao)} recorded ${fmt(item.arrivals)} arrivals and ${fmt(item.departures)} departures this period.`;
      case "fleet": return `${fmt(item.aircraft)} of ${fmt(item.total)} active aircraft are positioned at ${esc(item.icao)}.`;
      default: return "";
    }
  };
  const partial = !history || !cargo || !fleet || fleet.aog == null || history?.missing_block || history?.missing_payload;
  const maxLane = lanes[0]?.lbs || 1;
  return `<p class="muted">As of <time datetime="${date(data.snapshot_at).toISOString()}">${esc(utcDate(data.snapshot_at))} at ${esc(utcTime(data.snapshot_at))}</time></p>
    ${partial ? '<p class="muted">Some records or data sources are unavailable. Figures may be partial. A dash indicates an unavailable value.</p>' : ""}
    <section class="card nmd-section nmd-network">
      <h3>Network performance</h3>
      <p class="muted">${esc(utcDate(data.since))} through the snapshot time. Human flight activity and shipment deliveries.</p>
      <div class="stat-tiles">
        ${tile("Completed flights", value(history?.flights))}
        ${tile("Freight carried across flight legs", value(history?.freight_lbs, " lb"))}
        ${tile("Official block hours", history?.block_hours == null ? "–" : esc(history.block_hours.toLocaleString("en-US", { maximumFractionDigits: 2 })))}
        ${tile("Active pilots", value(history?.pilots))}
        ${tile("Shipments delivered", value(cargo?.delivered))}
        ${tile("On-time delivery", percent(cargo?.on_time_pct))}
      </div>
      ${cargo?.delivered === 0 ? '<p class="muted">On-time delivery is unavailable for periods with zero recorded deliveries.</p>' : ""}
      <h4>Completed flight activity</h4>${chart}
    </section>
    <section class="card nmd-section">
      <h3>Current fleet and waiting freight</h3>
      ${tiles([["Active aircraft", fleet?.total], ["Available", fleet?.available], ["Assigned", fleet?.assigned],
        ["Maintenance", fleet?.maintenance], ["AOG", fleet?.aog], ["Other", fleet?.other],
        ["Waiting freight", cargo?.waiting_lbs, " lb"], ["Waiting shipments", cargo?.waiting_shipments]])}
    </section>
    <section class="card nmd-section">
      <h3>Top cargo lanes</h3>
      ${lanes.length ? table(["Lane", "Cargo flights", "Freight (lb)"], lanes.map(row => [
        `${esc(row.dep)} → ${esc(row.arr)} <span aria-hidden="true" class="nmd-lane" style="--size:${100 * row.lbs / maxLane}%"></span>`, value(row.flights), value(row.lbs)]), "Top cargo lanes") :
        `<p class="muted">${history ? "No completed cargo lanes in this period." : "Cargo lane history is unavailable."}</p>`}
    </section>
    <section class="card nmd-section">
      <h3>Station overview</h3>
      <p class="muted">Up to 20 stations, ranked by waiting freight, then flight activity. Arrivals and departures cover the selected period.</p>
      ${stations.length ? table(["Station", "Arrivals", "Departures", "Aircraft now", "Waiting freight (lb)", "Waiting shipments"],
        stations.map(row => [esc(row.icao), value(row.arrivals), value(row.departures), value(row.aircraft), value(row.waiting_lbs), value(row.waiting_shipments)]), "Station overview") :
        '<p class="muted">No station activity or inventory available.</p>'}
    </section>
    <section class="card nmd-section">
      <h3>Management Attention</h3>
      ${attention.length ? `<ul>${attention.map(item => `<li>${observationText(item)}</li>`).join("")}</ul>` :
        '<p class="muted">No observations are available for this snapshot.</p>'}
    </section>`;
}
