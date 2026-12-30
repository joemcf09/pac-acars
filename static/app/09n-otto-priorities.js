/* Dispatch priorities are a read-only shortlist until normal Otto confirmation. */
function renderOttoPriorities(host, filters, reload, plan, unscheduled) {
  host.innerHTML = `<form class="staff-filters" aria-label="Dispatch priority filters">
    <label>Origin ICAO<input name="dep" maxlength="4" value="${esc(filters.dep || "")}"></label>
    <label>Destination ICAO<input name="arr" maxlength="4" value="${esc(filters.arr || "")}"></label>
    <label>Aircraft type<input name="type" maxlength="12" value="${esc(filters.type || "")}"></label>
    <label>Schedule<select name="mode"><option value="">Active network</option><option value="legacy">Legacy</option>
      <option value="basic">Basic SOC</option><option value="advanced">Advanced SOC</option></select></label>
    <label>Departure horizon<select name="hours">${[24,48,72,168].map(h => `<option value="${h}">${h===168 ? "7 days" : h+" hours"}</option>`).join("")}</select></label>
    <label data-profit-filter>Financial result<select name="outcome"><option value="all">All estimates</option><option value="positive">Positive contribution</option>
      <option value="nonpositive">Loss or zero contribution</option><option value="uncertain">Incomplete estimates</option></select></label>
    <label>Rank by<select name="sort"><option value="contribution">Fully allocated contribution</option><option value="direct">Direct contribution</option>
      <option value="hour">Fully allocated contribution per block hour</option><option value="utilization">Payload utilization</option>
      <option value="weight">Transportable freight</option><option value="urgency">Overdue and due-soon freight</option>
      <option value="relief">Warehouse relief as share of capacity</option><option value="congestion">Origin shed occupancy</option></select></label>
    <label class="otto-check"><input type="checkbox" name="ready" value="1" ${filters.ready ? "checked" : ""}> Only ready aircraft in results</label>
    <button class="btn">Find dispatch priorities</button></form><p role="status" data-priority-scope></p><div data-priority-results></div>`;
  const form = host.querySelector("form");
  for (const key of ["mode", "hours", "outcome", "sort"]) form.elements[key].value = filters[key];
  form.onsubmit = event => {
    event.preventDefault();
    Object.assign(filters,{ready:""},Object.fromEntries(new FormData(form)),{page:1});
    reload();
  };
  return data => {
    const c = data.coverage;
    host.querySelector("[data-priority-scope]").textContent = `${aviation.stamp(data.as_of)} · ${data.horizon_hours}h horizon · ` +
      `${c.airports} freight stations${c.airports_limited ? " (largest in scope)" : ""} · ${c.assessed} of ${c.in_scope} departures screened · ` +
      `${c.quoted} of up to ${c.max_quotes} tail estimates. ${data.dispatch_enabled ? "" : "Otto releases are disabled. "}` +
      "Ready tails at origin only. Shared tails or AWBs make these alternatives.";
    if (!data.money) {
      host.querySelector("[data-profit-filter]").hidden = true;
      for (const option of form.elements.sort.options) option.hidden = ["contribution","direct","hour"].includes(option.value);
      if (["contribution","direct","hour"].includes(form.elements.sort.value)) form.elements.sort.value = "weight";
    }
    const shed = s => `${cargoPct(s.capacity_lbs ? Math.round(1000*s.occupied_lbs/s.capacity_lbs)/10 : null)} occupied · ${ottoPounds(s.capacity_lbs)} capacity · ${cargoPct(s.admission_pct)} admission limit`;
    const root = host.querySelector("[data-priority-results]");
    const options = (data.groups || []).flat();
    const indexes = new Map(options.map((row, index) => [row, index]));
    const alternative = (r, index) => `<div class="otto-alternative">
      <div class="otto-alternative-head"><strong>${esc(r.registration)} · ${esc(r.aircraft)}</strong>
        ${index === 0 ? '<span class="otto-status otto-good">Top ranked</span>' : ""}
        ${data.can_plan ? `<button type="button" class="btn ${index ? "ghost " : ""}small" data-plan-priority="${indexes.get(r)}">Plan Flight</button>` : ""}</div>
      <div class="otto-alternative-metrics">
        <div><small>Selected load</small><b>${ottoPounds(r.payload_lbs)} · ${cargoPct(r.utilization)}</b>
          <progress aria-label="Payload utilization" value="${Math.min(100,r.utilization || 0)}" max="100"></progress></div>
        <div><small>Overdue / due within 24h</small><b>${ottoPounds(r.overdue_lbs)} / ${ottoPounds(r.due_soon_lbs)}</b></div>
        ${data.money ? `<div><small>${r.finance?.basis === "fin03" ? "Fully allocated" : "Legacy"} · direct contribution</small>
          <b>${r.finance?.incomplete ? "Incomplete" : `${ottoMoney(r.profit)} · ${ottoMoney(r.finance?.direct_contribution)}`}</b></div>` : ""}
        <div><small>Relief at origin</small><b>${ottoPounds(r.payload_lbs)}</b></div>
        ${r.recovery_awbs ? `<div><small>Scheduled recovery</small><b>${fmt(r.recovery_awbs)} AWBs</b></div>` : ""}
      </div>
      <details class="ops-details"><summary>Load, connection and estimate details</summary>
      ${data.money ? ottoEntitlementNotice(r) : ""}
      ${ottoDefinition([["Modeled block", aviation.block(r.block_min)], ["Selected payload", `${ottoPounds(r.payload_lbs)} · ${cargoPct(r.utilization)} · ${fmt(r.awbs)} AWBs`],
        ["Eligible / left at origin", `${ottoPounds(r.eligible_lbs)} / ${ottoPounds(r.unallocated_lbs)}`],
        ["Local / transfer payload", `${ottoPounds(r.local_lbs)} / ${ottoPounds(r.transfer_lbs)}`],
        ["Final / air onward / road", `${ottoPounds(r.final_lbs)} / ${ottoPounds(r.connecting_lbs)} / ${ottoPounds(r.road_lbs)}`],
        ["Earliest original promise", r.earliest_deadline ? aviation.stamp(r.earliest_deadline) : null],
        ["Oldest shipment created", r.oldest_created ? aviation.stamp(r.oldest_created) : null],
        ["Overdue / due within 24h", `${ottoPounds(r.overdue_lbs)} / ${ottoPounds(r.due_soon_lbs)}`],
        ["Projected late final delivery", ottoPounds(r.direct_late_lbs)], ["Origin shed / relief", `${shed(r.origin_shed)} · ${ottoPounds(r.payload_lbs)} off shed`],
        ["Destination shed / known inbound", `${shed(r.destination_shed)} · ${ottoPounds(r.destination_shed.inbound_lbs)}`],
        ["Destination admission inventory / retained aboard", `${ottoPounds(r.destination_shed.admission_used_lbs)} / ${ottoPounds(r.destination_shed.onboard_lbs)}`],
        ["Connecting AWBs with onward evidence", `${r.onward_covered_awbs}/${r.onward_awbs}`],
        ...(data.money ? [...ottoFinancialRows(r.finance), ...ottoBreakEvenRows(r.break_even)] : []),
        ["Other eligible ready tails", r.alternatives.map(f => f.registration + " " + f.aircraft).join(", ") || null]])}
      ${data.money && r.break_even ? `<p class="muted">${esc(r.break_even.payload_reason)} Allocation basis: ${esc(r.break_even.allocation_basis)}.</p>` : ""}
      ${r.interline_revenue_cents != null ? `<p class="muted">Estimated internal Interline revenue · ${esc(ottoMoney(r.interline_revenue_cents / 100, 2))}</p>` : ""}
      ${typeof ottoRangeAdvisory === "function" ? ottoRangeAdvisory(r.range_advisory) : ""}
      ${r.qualifications.length ? `<ul class="muted">${r.qualifications.map(q => `<li>${esc(q)}</li>`).join("")}</ul>` : ""}
      <p class="muted">${r.estimate === "positive" ? "Positive estimated sector contribution with freight that fits." : "This sector can move the selected freight."}
        ${r.destination_pressure || r.stranded ? " Recovery depends on onward handling or shed space." : ""}
        ${data.money && !r.finance?.incomplete && r.revenue===0 ? " No new recognized revenue in this estimate." : ""}</p>
      ${data.money ? `<details><summary>Expense and sector recognition detail</summary>
        ${ottoDefinition([...Object.entries(r.costs).map(([k,v]) => [ottoCostNames[k] || k,ottoMoney(v)]),
          ...Object.entries(r.revenue_reasons).map(([k,v]) => [ottoRevenueReasons[k] || k,`${v} AWBs`])])}</details>` : ""}</details></div>`;
    root.innerHTML = (data.groups || []).map(group => {
      const r = group[0];
      return `<article class="staff-panel cargo-opportunity">
        <div class="staff-page-bar"><h4>${esc(r.flight_number)} · ${esc(r.origin)} → ${esc(r.destination)}</h4>
          ${group.some(row => row.competing) ? '<span class="otto-status">Shared tail or freight</span>' : ""}</div>
        <p class="muted">${r.schedule.out ? "Published" : "Proposed"} ${aviation.stamp(r.planned_out)}
          · Origin shed ${shed(r.origin_shed)} · ${group.length} aircraft estimate${group.length === 1 ? "" : "s"}</p>
        ${group.map(alternative).join("")}</article>`;
    }).join("") || '<p>No opportunities match these filters. Try all estimates or a specific origin.</p>';
    root.insertAdjacentHTML("beforeend", `<div class="staff-actions">
      <button type="button" class="btn ghost small" data-priority-page="${data.page-1}" ${data.page<=1 ? "disabled" : ""}>Previous</button>
      <span>Page ${data.page} · ${data.total} results</span>
      <button type="button" class="btn ghost small" data-priority-page="${data.page+1}" ${data.page*data.size>=data.total ? "disabled" : ""}>Next</button></div>
      ${data.blocked.length ? `<details><summary>Blocked or positioning-dependent</summary><ul>${data.blocked.map(r =>
        `<li>${esc(r.flight)} · ${esc(r.dep)} → ${esc(r.arr)} · ${esc(r.reason)} ${r.positioning_dependent ?
          'Compatible equipment may be elsewhere. <a href="#staff/otto?tab=positioning">Review positioning and costs</a>.' : ""}</li>`).join("")}</ul></details>` : ""}`);
    if (data.recovery?.reviewed_awbs) {
      const rows = data.recovery.unscheduled;
      root.insertAdjacentHTML("afterbegin", `<details class="staff-panel"><summary>Freight recovery · ${fmt(data.recovery.scheduled_awbs)} scheduled AWBs</summary>
        ${cargoTable(["Sector","Opportunity","Recovery AWBs", "Plan"], rows.map((r, index) =>
          [`${esc(r.origin)} → ${esc(r.destination)}`,
          r.kind === "unavailable" ? "No feasible option in this search" : r.kind === "direct" ? "Unscheduled direct" :
            `Unscheduled via ${esc(r.stops.join(", "))}`,
          fmt(r.recovery_awbs), r.registration && data.can_plan ?
            `<button class="btn ghost small" type="button" data-unscheduled-recovery="${index}">${esc(r.registration)} · Plan flight</button>` : "—"]))}</details>`);
      root.querySelectorAll("[data-unscheduled-recovery]").forEach(button => button.onclick = () => unscheduled(rows[Number(button.dataset.unscheduledRecovery)]));
    }
    root.querySelectorAll("[data-plan-priority]").forEach(button => button.onclick = () => plan(options[Number(button.dataset.planPriority)]));
    root.querySelectorAll("[data-priority-page]").forEach(button => button.onclick = () => { filters.page=button.dataset.priorityPage; reload(); });
  };
}
