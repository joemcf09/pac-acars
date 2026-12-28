/* Retained cargo analytics and read-only forecast presentation. */
const cargoPriorityLink = (dep="", arr="") => (hasGeneralStaff() || hasOttoStaff()) ? `<a href="#staff/otto?${esc(new URLSearchParams({tab:"priorities",dep,arr}))}">Otto Dispatch Priorities</a>` : "";

function cargoAnalytics(data, snapshot, airport, canOverride) {
  const f = data.scheduled, i = data.inventory_totals, traffic = data.traffic;
  const sources = data.breakdown.operators.map(r => [esc(r.key === "human" ? "Human" : "Otto"), r.flights, cargoLb(r.flown_lbs),
    cargoPct(r.utilization), r.empty, cargoMoney(r.contribution)]);
  const inventory = data.inventory.filter(r => !airport || airport === r.icao);
  const counts = (row, key) => `${fmt(row[key]?.awbs || 0)} · ${cargoLb(row[key]?.lbs || 0)}`;
  const byRole = (group, role) => data.markets[group].map(r => {
    const v = r.metrics[role] || {};
    const adjustment = r.adjustments;
    const value = adjustment ? [adjustment.regional_pct != null ? `${cargoPct(adjustment.regional_pct)} region` : "",
      adjustment.station_pct != null ? `${cargoPct(adjustment.station_pct)} station` : "",
      adjustment.origin_pct != null ? `${cargoPct(adjustment.origin_pct)} origin / ${cargoPct(adjustment.dest_pct)} final` : ""].filter(Boolean).join(" · ") : "";
    return [esc(snapshot.regions[r.key] || r.key), counts(v,"admitted"), counts(v,"sector"), counts(v,"delivered"), counts(v,"expired"), esc(value || "—")];
  });
  const groupTable = name => cargoTable(["Group","Flights","Utilization / coverage","Empty","Loaded lb","Flight contribution / block hour"],
    data.breakdown[name].map(r => [esc(r.key), `${fmt(r.flights)}${r.flights < 6 ? " · limited sample" : ""}`,
      `${cargoPct(r.utilization)} · ${r.covered}/${r.flights}`,fmt(r.empty),cargoLb(r.flown_lbs),
      `${cargoMoney(r.contribution)} / ${cargoMoney(r.contribution_hour)} ${r.priced != null ? `· ${r.priced}/${r.flights} priced` : ""}`]));
  return `<p class="muted">Retained PAC simulator records · ${esc(aviation.stamp(data.from_at))} to ${esc(aviation.stamp(data.as_of))}.
      Inventory is the current snapshot. Historical warehouse snapshots are unavailable.</p>
    <div class="cargo-summary">
      <div><span>Shed inventory</span><strong>${fmt(i.physical_awbs)} AWBs · ${cargoLb(i.physical_lbs)}</strong>${i.near_admission} sheds near or above admission threshold</div>
      <div><span>Unreserved local / transfer</span><strong>${cargoLb(i.local_lbs)} / ${cargoLb(i.transfer_lbs)}</strong></div>
      <div><span>Reserved / settling / airborne</span><strong>${cargoLb(i.reserved_lbs)} / ${cargoLb(i.settling_lbs)} / ${cargoLb(i.airborne_inbound_lbs)}</strong></div>
      ${i.awaiting_partner_lbs ? `<div><span>Awaiting partner pickup</span><strong>${cargoLb(i.awaiting_partner_lbs)}</strong></div>` : ""}
      <div><span>Known human / Otto commitments</span><strong>${cargoLb(i.human_committed_lbs)} / ${cargoLb(i.otto_committed_lbs)}</strong></div>
      <div><span>Overdue / due within 24h</span><strong>${i.overdue_awbs} / ${i.due_awbs} AWBs</strong></div>
      <div><span>Admitted / delivered / expired</span><strong>${data.admitted.awbs} / ${data.delivered.awbs} / ${data.expired.awbs} AWBs</strong>
        ${cargoLb(data.admitted.lbs)} / ${cargoLb(data.delivered.lbs)} / ${cargoLb(data.expired.lbs)}</div>
      <div><span>Manual intake / administrative withdrawals</span>
        <strong>${data.manual_admitted.awbs} / ${data.administrative_withdrawn.awbs} AWBs</strong>
        ${cargoLb(data.manual_admitted.lbs)} / ${cargoLb(data.administrative_withdrawn.lbs)}</div>
      <div><span>Flown sector payload / empty departures</span><strong>${cargoLb(f.flown_lbs)} / ${traffic.empty}</strong>${traffic.payload_covered}/${traffic.flights} sectors with retained payload</div>
      <div><span>Weighted utilization</span><strong>${cargoPct(data.utilization)}</strong>${data.utilization_covered}/${data.utilization_total} sectors with retained allowance</div>
      ${data.financial_access ? `<div><span>Scheduled revenue / cost</span><strong>${cargoMoney(f.revenue)} / ${cargoMoney(f.flight_cost)}</strong>${f.cost_covered}/${f.flights} sectors with recorded cost</div>
        <div><span>Scheduled contribution on recorded basis / recognized AWB revenue</span><strong>${cargoMoney(f.contribution)} / ${cargoMoney(f.recognized_awb_usd)}</strong></div>
        ${f.allocation_covered ? `<div><span>FIN-03 direct / fully allocated contribution</span><strong>${cargoMoney(f.direct_contribution)} / ${cargoMoney(f.fully_allocated_profit)}</strong>${fmt(f.allocation_covered)} covered sectors</div>` : ""}
        <div><span>Company operating result</span><strong>${cargoMoney(data.operating_result)}</strong>Staff Finance basis</div>` : ""}</div>
    ${data.financial_access ? financeCoverageNote(f) : ""}
    <h4>Warehouse inventory now</h4>
    <p class="muted">Known physical and airborne network freight ${cargoLb(i.network_known_lbs)}. Through freight remains in the network until final delivery or withdrawal.</p>
    <p class="muted">Shed stock includes Otto cargo in settlement and booked-on-hand loads. Known inbound obligations can overlap origin reservations.</p>
    ${cargoTable(["Airport","Local / transfer","Reserved / inbound","Occupancy / admission","Overdue / due soon","Earliest promise / oldest wait","Observed throughput","Stock / throughput"],
      [...inventory].sort((a,b) => b.occupancy_pct-a.occupancy_pct).slice(0,25).map(r => [
        `${esc(r.icao)} ${canOverride ? `<button type="button" class="btn ghost small" data-warehouse-override="${esc(r.icao)}">Override</button>` : ""}
          ${cargoPriorityLink(r.icao)}`, `${cargoLb(r.local_lbs)} / ${cargoLb(r.transfer_lbs)}`,
        `${cargoLb(r.reserved_lbs)} / ${cargoLb((r.settling_lbs||0)+(r.airborne_inbound_lbs||0)+(r.human_committed_lbs||0)+(r.otto_committed_lbs||0))}`,
        `${cargoPct(r.occupancy_pct)} / ${cargoPct(r.admission_pct)}`, `${r.overdue_awbs ?? "—"} / ${r.due_awbs ?? "—"}`,
        `${esc(r.deadline ? aviation.stamp(r.deadline) : "—")} / ${esc(r.oldest_waiting ? aviation.stamp(r.oldest_waiting) : "—")}`,
        cargoLb(r.moved_lbs), r.turnover_days == null ? "Insufficient evidence" : `${r.turnover_days} days at observed throughput`]))}
    ${!airport ? `<details><summary>Highest-inventory airports</summary>${cargoTable(["Airport","Physical cargo","Current occupancy"],
      [...inventory].sort((a,b) => b.physical_lbs-a.physical_lbs).slice(0,12).map(r=>[esc(r.icao),cargoLb(r.physical_lbs),cargoPct(r.occupancy_pct)]))}</details>` : ""}
    <details><summary>Outbound queues and original commercial endpoints</summary>
      <p class="muted">Queues use native routing. An intermediate arrival counts as a sector movement. Final delivery is recorded separately.
        Congestion and sector taper for a selected market are shown in Demand Explorer.</p>
      ${cargoTable(["Origin","Next station","Native queue"],data.outbound_queue.map(r=>[esc(r.origin),`${esc(r.next_station)} <button type="button" class="btn ghost small" data-sector-explorer="${esc(r.origin)}:${esc(r.next_station)}">Demand Explorer</button>`,cargoLb(r.lbs)]))}
      <p>Onward rollover · ${data.rollover.intermediate.shipments} qualifying · ${data.rollover.historical_intermediate.shipments} historical ·
        ${data.rollover.unconfirmed_intermediate.shipments} unconfirmed. ${i.protected_awbs} waiting AWBs have an explicit external, recovery or contract marker. Other protected or reserved loads remain outside the rollover counts.</p>
      ${Object.entries({markets:["Directional markets","OD"],regions:["Origin regions","origin"],airports:["Commercial airport origins","origin"],hubs:["Hub and non-hub origins","origin"]}).map(([key,[label,role]])=>
        `<h5>${label}</h5>${cargoTable(["Market","Admitted","Intermediate movements","Final deliveries","Expired","Current settings"],byRole(key,role))}`).join("")}
      <h5>Commercial airport destinations</h5>${cargoTable(["Airport","Admitted","Intermediate movements","Final deliveries","Expired","Current settings"],byRole("airports","final"))}</details>
    <details><summary>Scheduled capacity and flight economics</summary>
      ${cargoTable(["Operator","Flights","Freight","Weighted utilization","Empty","Flight contribution"],sources)}
      <h5>Direction</h5>${groupTable("directions")}<h5>Aircraft type</h5>${groupTable("aircraft")}<h5>Scheduled service</h5>${groupTable("services")}</details>
    ${data.strategic_exports?.length ? cargoExportAnalytics(data.strategic_exports,snapshot.regions) : ""}
    ${data.commodities ? cargoCommodityAnalytics(data.commodities, data.commodity_reference, data.financial_access) : ""}`;
}

function cargoExportAnalytics(sources, regions) {
  return `<details><summary>Strategic export performance</summary>
    <p class="muted">Gross weight of AWBs created under a strategic distribution in the selected period, including standard demand where configured. The current configuration is shown for comparison.
      Transported freight has at least one recorded flight arrival and counts once. Use the airport filter to inspect an individual source.</p>
    ${sources.map(source => `<details><summary>${esc(source.source)} · ${source.target_lbs_day ? `${cargoLb(source.target_lbs_day)}/day` : "disabled"}</summary>
      ${cargoTable(["Commercial final region","Configured share","Realized share","Generated","Supplemental","Transported","Final delivery","Outstanding","Expired","Administrative withdrawals"],
        source.regions.map(row=>[esc(regions[row.region]), cargoPct(row.configured_pct),cargoPct(row.realized_pct),
          cargoLb(row.generated_lbs),cargoLb(row.supplemental_lbs),cargoLb(row.transported_lbs),cargoLb(row.delivered_lbs),
          cargoLb(row.outstanding_lbs),cargoLb(row.expired_lbs),cargoLb(row.administrative_withdrawn_lbs)]))}
      </details>`).join("")}</details>`;
}

function cargoCommodityAnalytics(data, reference, money) {
  const names = Object.fromEntries(reference.rows.map(row => [row.id, row.name]));
  const label = key => esc(names[key] || key.replaceAll("_", " "));
  const operations = (rows, heading) => cargoTable([heading, "Generated AWBs", "Gross / chargeable kg", "Cube m³",
    "On hand / available AWBs", "On time / delivered", "Rolled",
    ...(money ? ["Declared merchandise avg / total", "Quoted transport", "Recognized native / Interline"] : [])],
    rows.map(r => [label(r.key), fmt(r.generated),
      `${cargoNumber(r.physical_kg,0)} / ${cargoNumber(r.chargeable_kg,0)}`, cargoNumber(r.cube_m3),
      `${fmt(r.on_hand)} / ${fmt(r.available)} · ${cargoNumber(r.on_hand_kg,0)} kg`,
      `${fmt(r.on_time)} / ${fmt(r.delivered)}`, fmt(r.rolled),
      ...(money ? [`${cargoMoney(r.declared_average_usd)} / ${cargoMoney(r.declared_usd)} · ${fmt(r.declared_count)} with values`,
        cargoMoney(r.quoted_usd), `${cargoMoney(r.native_recognized_usd)} / ${cargoMoney(r.interline_usd)}`] : [])]));
  const source = url => `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(new URL(url).hostname)}</a>`;
  return `<details open><summary>Commodity performance</summary>
    <p class="muted">Activity uses the selected window and original commercial endpoints. On-hand stock is current. Unclassified AWBs have no retained commodity ID.</p>
    ${operations(data.groups,"Commodity group")}
    <details><summary>Individual commodities</summary>${operations(data.items,"Commodity")}</details>
    <details><summary>Directional commodity traffic</summary>${operations(data.markets,"Origin → destination")}</details>
    ${money ? `<h5>Realized freight yields and market benchmarks</h5>
      <p class="muted">USD per chargeable kg. The matched comparison uses the same recognized native cargo intervals.
        Published market samples can include surcharges. Treasury results are shown in Staff Finance.</p>
      ${cargoTable(["Direction", "Realized native yield", "Matched realized / calibrated PAC", "Published market sample"],
        data.markets.map(r => [esc(r.key), cargoNumber(r.realized_usd_kg),
          `${cargoNumber(r.matched_realized_usd_kg)} / ${cargoNumber(r.benchmark_usd_kg)}`,
          r.published_proxy ? `${cargoNumber(r.published_proxy.low)}–${cargoNumber(r.published_proxy.high)} · ${esc(r.published_proxy.label)}` : "No comparable sample"]))}` : ""}
    ${money ? `<details><summary>Lane profitability and commercial coverage</summary>
       <label>Sort lanes <select data-commercial-sort>
        <option value="activity">Flight count</option><option value="profit">Contribution, highest first</option>
        <option value="loss">Contribution, lowest first</option><option value="unknown">Unresolved AWB legs</option>
       </select></label><div data-commercial-lanes></div>
       <div class="row">
        <button type="button" class="btn ghost small" data-commercial-back>Previous</button>
        <button type="button" class="btn ghost small" data-commercial-next>Next</button>
       </div>
     </details>` : ""}
    <details><summary>Commodity catalogue and calibration sources</summary>
      <p>Catalogue ${esc(reference.version)} · Valuations ${esc(reference.valuation_version)}</p>
      <p>Valuation evidence ${reference.valuation_sources.map(row => source(row.url)).join(" · ")}</p>
      <p>Market evidence ${Object.values(reference.tariff_sources).map(source).join(" · ")}</p>
      ${cargoTable(["Commodity", "Group", "HS reference", "Service", "Nominal kg/m³", "Valuation basis", "USD per gross kg"],
        reference.rows.map(r => [esc(r.name), label(r.group), esc(r.hs || "—"), esc(r.service), cargoNumber(r.density), label(r.basis),
          r.range ? r.range.map(value => cargoNumber(value)).join("–") : "—"]))}
    </details>
  </details>`;
}

function showCommercialLanes(target, rows) {
  const area = target.querySelector("[data-commercial-lanes]");
  if (!area) return;
  const order = target.querySelector("[data-commercial-sort]");
  const back = target.querySelector("[data-commercial-back]");
  const next = target.querySelector("[data-commercial-next]");
  const size = 15;
  let page = 0;
  function render() {
    const sorted = [...rows];
    if (order.value === "unknown") sorted.sort((a,b) => b.unresolved-a.unresolved);
    if (order.value === "profit" || order.value === "loss") {
      const direction = order.value === "profit" ? -1 : 1;
      sorted.sort((a,b) => {
        if (a.complete_contribution == null) return b.complete_contribution == null ? 0 : 1;
        if (b.complete_contribution == null) return -1;
        return direction*(a.complete_contribution-b.complete_contribution);
      });
    }
    area.innerHTML = rows.length === 0 ? "<p>No scheduled flight observations in this period.</p>" :
      cargoTable(["Sector","Flights","Complete / profitable","Unresolved AWB legs",
      "Missing coverage","Complete contribution"], sorted.slice(page*size,(page+1)*size).map(r =>
      [esc(r.key),fmt(r.flights),`${fmt(r.complete)} / ${fmt(r.profitable)}`,fmt(r.unresolved),
        fmt(r.coverage_missing),cargoMoney(r.complete_contribution)]));
    back.disabled = page === 0;
    next.disabled = (page+1)*size >= rows.length;
  }
  order.onchange = () => {page=0; render();};
  back.onclick = () => {page--; render();};
  next.onclick = () => {page++; render();};
  render();
}

function cargoProjection(result) {
  const r = result.forecast;
  const metrics = {demand:["Expected tenders",cargoLb],admitted:["Potential admissions",cargoLb],transported:["Feasible transported freight",cargoLb],
    revenue:["Estimated flight revenue",cargoMoney],expense:["Attributable expense",cargoMoney],contribution:["Operating contribution",cargoMoney],
    warehouse_lbs:["Market freight remaining",cargoLb]};
  return `<h4>Projected Financial Impact</h4><p class="muted">Seven-day scenario from ${esc(aviation.stamp(r.as_of))} ·
    ${esc(r.path.join(" → ") || `${r.origin} → ${r.destination}`)} · ${r.modeled_departures} matched departures.</p>
    ${cargoTable(["Metric","Current","Proposed","Difference"],Object.entries(metrics).map(([key,[title,format]])=>
      [title,format(r.current[key]),format(r.proposed[key]),format(r.difference[key])]))}
    ${r.finance ? `<p>${r.finance.sample_flights} comparable flights since ${esc(aviation.stamp(r.evidence_start))}. Contribution difference across observed yields
      ${cargoMoney(r.finance.contribution_range[0])} to ${cargoMoney(r.finance.contribution_range[1])}.</p>` :
      `<p class="notice">Financial impact unavailable — insufficient evidence. ${esc(r.missing.join(" "))}</p>`}
    <p>${esc(r.capacity_source)}. Current compatible offer / packed ${cargoLb(r.offered_lbs)} / ${cargoLb(r.packed_lbs)}.
      Admission room ${cargoLb(r.stage_room_lbs)}. ${esc(r.expiry_risk || "")}</p>
    <ul class="muted">${r.limitations.map(line=>`<li>${esc(line)}</li>`).join("")}</ul>
    ${r.conditional ? `<h5>Conditional additional Otto flight</h5><p>${esc(r.conditional.flight)} · ${esc(r.conditional.aircraft)} · ${cargoLb(r.conditional.payload_lbs)}
      · ${cargoMoney(r.conditional.revenue)} earned revenue estimate · ${cargoMoney(r.conditional.cost)} full flight expense
      · ${r.conditional.verified ? cargoMoney(r.conditional.contribution) + " estimated contribution" : "incomplete accounting"}.
      This alternative uses existing freight and a ready tail. It is outside the matched projection.</p>${cargoPriorityLink(r.origin,r.path[1])}` : ""}`;
}

function renderCargoAdvice(host, snapshot, review, explore) {
  host.innerHTML = '<h3>Recommended adjustments</h3><button type="button" class="btn ghost small" data-cargo-advice-refresh>Refresh evidence</button><div data-cargo-advice-list role="status"></div>';
  const area = host.querySelector("[data-cargo-advice-list]");
  let sequence = 0;
  async function load() {
    const version = ++sequence;
    area.textContent = "Reading recent service and cargo evidence…";
    try {
      const data = await api(CARGO_STAFF + "/recommendations");
      if (!area.isConnected || version !== sequence) return;
      area.innerHTML = `${data.message ? `<p>${esc(data.message)}</p>` : ""}<p class="muted">Evidence as of ${esc(aviation.stamp(data.as_of))} UTC. Recommendations are independent alternatives.</p>` +
        data.cards.map((card,i) => `<article class="staff-panel cargo-opportunity"><h4>${esc(card.origin)} → ${esc(card.destination)} · ${esc(card.action === "preset" ? "Review preset" : card.action === "finance" ? "Review route economics" : card.action === "transport" ? "Review transportation" : card.action === "increase" ? "Consider increasing demand" : "Consider decreasing demand")}</h4>
          <p>${esc(card.reason)}</p>${card.setting ? `<p>${esc(card.preset ? snapshot.presets[card.preset].label : card.setting === "dest_pct" ? "Final-destination override" : card.setting === "participation" ? "Regional participation" : "Origin override")}
            · ${esc(card.scope)} · ${cargoPct(card.current)} → ${cargoPct(card.proposed)} · ${esc(card.difference)} points (${cargoPct(card.relative_pct)} relative)</p>` : ""}
          <p>${card.evidence.flights} sectors on ${card.evidence.observed_days} days · ${cargoPct(card.evidence.utilization)} weighted utilization (${card.evidence.covered} covered) ·
            ${cargoLb(card.evidence.admitted)} admitted · ${cargoLb(card.evidence.expired)} expired ${card.evidence.contribution != null ? ` · ${cargoMoney(card.evidence.contribution)} flight contribution` : ""}.</p>
          <p class="muted">Last seven days vs. prior seven. Previous utilization ${cargoPct(card.previous.utilization)}.
            ${card.fit?.available != null ? `Current eligible / packed ${cargoLb(card.fit.available)} / ${cargoLb(card.fit.packed)}. ` : ""}
            Review shared fleet capacity and existing obligations.</p>
          <div class="staff-actions"><button type="button" class="btn ghost small" data-advice-market="${i}">Demand Explorer</button>
          ${cargoPriorityLink(card.origin,card.destination)}
          ${typeof financeSections === "function" && financeSections().length ? '<a href="#staff/finance">Staff Finance</a>' : ""}
          ${card.setting && data.forecast_access ? `<button type="button" class="btn ghost small" data-forecast="${i}">Projected Financial Impact</button>` : ""}
          ${card.setting && snapshot.can_edit ? `<button type="button" class="btn small" data-review-suggestion="${i}">Review Suggested Change</button>` : ""}
          <button type="button" class="btn ghost small" data-dismiss>Dismiss</button></div><div data-scenario aria-live="polite"></div></article>`).join("");
      const fetchForecast = index => api(CARGO_STAFF + "/recommendations/forecast?" + new URLSearchParams({
        revision:data.revision,id:data.cards[index].id}));
      area.querySelectorAll("[data-advice-market]").forEach(button => button.onclick = () => {
        const card = data.cards[Number(button.dataset.adviceMarket)];
        explore(card.origin,card.destination);
      });
      area.querySelectorAll("[data-dismiss]").forEach(button => button.onclick = () => button.closest("article").remove());
      area.querySelectorAll("[data-forecast],[data-review-suggestion]").forEach(button => button.onclick = async () => {
        const index = Number(button.dataset.forecast ?? button.dataset.reviewSuggestion);
        const target = button.closest("article").querySelector("[data-scenario]");
        button.disabled = true;
        try {
          const result = data.forecast_access ? await fetchForecast(index) : null;
          if (!target.isConnected) return;
          if (result) target.innerHTML = cargoProjection(result);
          if (button.hasAttribute("data-review-suggestion")) {
            const live = result || await api(CARGO_STAFF + "/recommendations");
            const card = result?.card || live.cards.find(item => item.id === data.cards[index].id);
            if (!card || live.revision !== data.revision) throw new Error("The recommendation changed. Refresh the advisory evidence.");
            await review(card,live.revision,result);
          }
        } catch (error) { if (target.isConnected) target.textContent = error.message; }
        finally { button.disabled = false; }
      });
    } catch (error) { if (area.isConnected && version === sequence) area.textContent = error.message; }
  }
  host.querySelector("[data-cargo-advice-refresh]").onclick = load;
  load();
}
