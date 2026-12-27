/* Live pilot Finance. The legacy timeline remains in the API for older clients. */
function pilotFinanceSummary(f) {
  const ownShare = f.my_share_exact ?? f.my_share;
  const rate = f.profit_share_pct ?? S.me?.profit_share_pct;
  const history = f.treasury_history;
  const movements = (count, detail) => count ? `${fmt(count)} movement${count === 1 ? "" : "s"} ${detail}. ` : "";
  const coverage = history && (history.invalid_dates || history.future_dates || history.current_difference) ?
    `<p class="finance-state" data-state="unavailable">
      Current treasury differs from the dated reconstruction by ${esc(financeMoney.format(history.current_difference ?? 0))}.
      ${movements(history.invalid_dates, history.invalid_dates === 1 ? "has a missing or invalid date" : "have missing or invalid dates")}
      ${movements(history.future_dates, history.future_dates === 1 ? "is dated after this snapshot" : "are dated after this snapshot")}
      ${!history.invalid_dates && !history.future_dates ? "Retained movements leave a reconciliation difference. " : ""}
      The chart excludes movements outside the dated history.</p>` : "";
  return `<div class="finance-center pilot-finance">
    <div class="finance-mast"><h1>Finance</h1><span class="finance-basis">Live simulated results · UTC</span></div>
    <section class="finance-panel"><div class="finance-section-heading"><h3>Company performance</h3>
      <a class="finance-button finance-secondary" href="/investor-relations/">Investor Relations ↗</a></div>
      ${financeCards({current_legacy_treasury: f.cash_exact ?? f.cash, pilot_capital: f.starting_capital, pilot_month: f.this_month.profit,
        pilot_profit: f.totals.profit}, ["current_legacy_treasury", "pilot_capital", "pilot_month", "pilot_profit"],
      {captions: {current_legacy_treasury: "Authoritative simulated treasury", pilot_month: "Recorded flight-profit basis",
        pilot_profit: "Stored flight profit before company postings"}})}
      <p class="finance-caption">${fmt(f.this_month.flights)} recorded operations this month${f.this_month.ferries ? `, including ${fmt(f.this_month.ferries)} modeled ferry legs` : ""}.
        ${f.summary ? "" : `Revenue this month ${esc(financeMoney.format(f.this_month.revenue))}. Lifetime revenue ${esc(financeMoney.format(f.totals.revenue))} and flight costs ${esc(financeMoney.format(f.totals.cost))}.`}</p>
      ${financeCoverageNote(f.economics_coverage)}
    </section>
    <section class="finance-panel"><h3>Your profit sharing</h3>
      ${financeCards({pilot_share: ownShare, pilot_accepted: f.my_flights, pilot_rate: rate,
        pilot_shared: f.profit_share_paid_exact ?? f.profit_share_paid},
        ["pilot_share", "pilot_accepted", "pilot_rate", "pilot_shared"])}
      <p class="finance-caption">${rate == null ? "Eligible pilots earn a share of positive flight profit" :
        `Eligible pilots earn ${esc(financeNumber.format(rate))}% of positive flight profit`} in addition to flight pay.
        For FIN-03 releases this uses fully allocated contribution. Earlier flights keep their recorded basis.
        Automatic ferries earn zero revenue.
        ${f.best_type ? `The highest recorded contribution by aircraft type is from the <strong>${esc(S.fleet[f.best_type.aircraft]?.name || f.best_type.aircraft)}</strong>.` : ""}</p>
    </section>
    <section class="finance-panel">
      <div class="finance-section-heading"><h3>Simulated company treasury history</h3>
        <label class="finance-basis pilot-treasury-window">History window <select data-pilot-treasury-window>
          <option value="all">All retained history</option><option value="365">Last 12 months</option><option value="90">Last 90 days</option>
        </select></label>
      </div>
      <p class="finance-caption">Reconstructed from retained UTC movements and current starting capital. Recent points use daily buckets; older points use monthly buckets.</p>
      ${coverage}<div data-pilot-treasury-plot aria-live="polite"></div>
    </section>
  </div>`;
}

function pilotTreasuryControls(root, history) {
  const plot = root.querySelector("[data-pilot-treasury-plot]");
  const selector = root.querySelector("[data-pilot-treasury-window]");
  const points = history?.points || [];
  function draw() {
    const window = Number(selector.value);
    const limit = window && history ? history.as_of_day - (window - 1) * 86400 : 0;
    const axisDate = new Intl.DateTimeFormat("en", {timeZone: "UTC", month: "short",
      ...(window === 90 ? {day: "numeric"} : {year: "2-digit"})});
    const rows = points.filter(point => point[0] >= limit).map(([ts, treasury, grain]) => ({
      ts, treasury, grain, label: axisDate.format(new Date(ts * 1000))
    }));
    if (!rows.length) { plot.innerHTML = financeState("No timestamped treasury movements in this window."); return; }
    // Keep extrema in each consecutive bin and retain both endpoints.
    const stride = Math.ceil(rows.length / 96);
    const shown = [rows[0]];
    for (let start = 1; start < rows.length - 1; start += stride) {
      const bin = rows.slice(start, Math.min(start + stride, rows.length - 1));
      const min = bin.reduce((a, b) => a.treasury <= b.treasury ? a : b);
      const max = bin.reduce((a, b) => a.treasury >= b.treasury ? a : b);
      shown.push(...(min === max ? [min] : [min, max].sort((a, b) => a.ts - b.ts)));
    }
    if (rows.length > 1) shown.push(rows.at(-1));
    plot.innerHTML = financePlot("Recorded bucket closes", shown, ["treasury"], {timeKey: "ts"})
      + financeDisclosure("Exact values", "", 'data-pilot-amounts');
    const detail = plot.querySelector("[data-pilot-amounts]");
    detail.ontoggle = () => {
      if (!detail.open || detail.dataset.loaded) return;
      detail.dataset.loaded = "true";
      detail.lastElementChild.innerHTML = financeTable("Retained treasury values", rows.slice().reverse(), ["ts", "grain", "treasury"],
        "", {labels: {ts: "Last movement (UTC)", grain: "Bucket", treasury: "Reconstructed treasury"}});
    };
  }
  selector.disabled = !points.length;
  selector.onchange = draw;
  draw();
}
