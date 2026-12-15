/* Staff > Settings. Prices and previews always come from the saved server policy. */
async function staffFuel() {
  const pane = $("#staffBody"), path = "/api/staff/fuel";
  pane.innerHTML = '<div id="fuelDesk">Loading fuel prices…</div>';
  const host = $("#fuelDesk");
  const usd = v => v == null ? "—" : "$" + Number(v).toFixed(3);
  const stamp = t => t ? new Date(t * 1000).toISOString().slice(0, 16).replace("T", " ") + " UTC" : "Never";
  const input = (id, label, value, min, max) => `<div class="field"><label for="${id}">${label}</label>
    <input type="number" step="any" required id="${id}" min="${min}" max="${max}" value="${esc(value)}"></div>`;
  let data;
  function post(suffix, body) {
    return api(path + suffix, { method: "POST", headers: { "Content-Type": "application/json", "X-Fuel-CSRF": data.csrf }, body });
  }
  const status = message => { host.querySelector("[role=status]").textContent = message; };
  function render(d, message = "") {
    if (!host.isConnected) return;
    data = d;
    const p = d.policy, m = d.market, manual = p.mode === "manual";
    const warning = m.freshness !== "fresh" || m.status === "failed";
    host.innerHTML = `<div class="fuel-title"><h2>Fuel economy</h2><span class="muted">USD per US gallon</span></div>
      <div class="two-col">
        <section class="panel">
          <h2>Pricing policy</h2>
          <form id="fuelPolicy">
            <div class="field"><label for="fuelMode">Pricing mode</label>
              <select id="fuelMode"><option value="manual">Manual</option><option value="market_indexed">Market Indexed</option>
                <option value="regional_market_indexed">Regional Market Indexed</option></select></div>
            <div class="grid2">${input("fuelManual","Manual fuel price",d.manual,0.5,10)}
              ${input("fuelWorld","Worldwide premium",p.worldwide,0,100)}</div>
            <p>Manual uses one price worldwide. Market Indexed adds the worldwide premium. Without a benchmark, calculated rates fall back to the manual price. Fixed airport prices take priority in regional mode.</p>
            <button class="btn small">Save settings</button>
          </form>
        </section>
        <section class="panel">
          <div class="fuel-title"><h2>Market data</h2><b class="tag ${warning ? "amber" : "green"}">${esc(m.freshness)}</b></div>
          <p>U.S. Gulf Coast jet fuel · wholesale spot price from the U.S. Energy Information Administration (EIA)</p>
          <div class="fuel-title"><strong>${usd(m.benchmark)}</strong><span>Observed ${esc(m.observation_date || "—")}</span></div>
          <div class="fuel-title"><span>Last successful sync</span>${stamp(m.retrieved_at)}</div>
          <div class="fuel-title"><span>Last attempt</span>${stamp(m.attempted_at)}</div>
          <div class="fuel-title"><span>API credential · ${d.configured ? "Configured" : "Missing"}</span><span>${manual ? "Automatic refresh off" : "Every 24 hours"}</span></div>
          <p id="fuelState">Sync status · ${esc(m.status)} ${esc(m.error || "")} ${m.benchmark && warning ? "Using the last valid observation when indexed." : ""}</p>
          <button class="btn ghost small" id="fuelRefresh" ${manual || m.status === "refreshing" ? "disabled" : ""}>Refresh market data</button>
        </section>
      </div>
      <div role="status" aria-live="polite">${esc(message)}</div>
      <div class="two-col">
        <section class="panel">
          <h2>Regional pricing</h2>
          <p>Benchmark × multiplier + premium. These simulated prices use saved settings. EIA does not provide or endorse PAC airport rates.</p>
          <div class="fuel-region muted"><span>Region</span><span>Multiplier</span><span>Premium</span><span>Price</span></div>
          ${d.regions.map(({ region, price, fallback }, i) => `<div class="fuel-region"><span>${esc(region)}</span>
            ${["multiplier","premium"].map(k => `<input form="fuelPolicy" type="number" required step="any" min="${k === "premium" ? 0 : 0.01}"
              max="${k === "premium" ? 100 : 10}" id="fuel-${i}-${k}" aria-label="${esc(region)} ${k}" value="${p.regions[region][k]}">`).join("")}
            <b>${fallback === "no benchmark" ? "—" : usd(price)}</b></div>`).join("")}
        </section>
        <div>
          <section class="panel">
            <h2>Airport overrides</h2>
            <p>Adjust the regional price up or down, or set an absolute price. Remove a rule to inherit. Only regional mode uses these rules.</p>
            <form id="airportRule">
              <div class="fuel-rule">
                <div class="field"><label for="fuelAirport">ICAO</label><input required maxlength="4" id="fuelAirport" placeholder="PANC"></div>
                <div class="field"><label for="fuelKind">Rule</label><select id="fuelKind"><option value="adjustment">Adjustment</option><option value="fixed">Fixed price</option></select></div>
                ${input("fuelAmount","USD / gal","",-100,100)}
              </div><button class="btn ghost small">Save airport rule</button>
            </form>
            ${Object.entries(d.airports).map(([code, v]) => `<div class="fuel-title fuel-entry">
              <span><b>${esc(code)}</b> · ${esc(v.region)}<br>${p.airports[code].fixed != null ? "Fixed " + usd(p.airports[code].fixed) : "Adjustment " + p.airports[code].adjustment} · ${usd(v.price)} effective${v.fallback ? " · " + esc(v.fallback) : ""}</span>
              <button class="btn small ghost" data-edit="${esc(code)}">Edit</button><button class="btn small ghost" data-remove="${esc(code)}">Remove</button></div>`).join("") || "<p>No airport rules saved.</p>"}
          </section>
          <section class="panel">
            <h2>Price lookup</h2>
            <form id="fuelLookup" class="row"><div class="field"><label for="fuelCode">Departure ICAO</label>
              <input id="fuelCode" required maxlength="4" placeholder="EGLL"></div><button class="btn small ghost">Look up saved price</button></form>
            <div id="fuelResult" aria-live="polite"></div>
          </section>
        </div>
      </div>`;
    $("#fuelMode").value = p.mode;
    const save = async (policy, manualPrice = d.manual) => {
      try {
        const saved = await post("", { policy, manual: manualPrice });
        S.settings.fuel_price_gal = saved.manual;
        render(saved, "Settings saved.");
      } catch (e) { status(e.message); toast(e.message); }
    };
    const form = $("#fuelPolicy");
    let dirty = false;
    host.oninput = e => { if (e.target.form === form) dirty = true; };
    form.onsubmit = e => {
      e.preventDefault();
      const regions = {};
      d.regions.forEach(({region}, i) => {
        regions[region] = { multiplier: $(`#fuel-${i}-multiplier`).valueAsNumber, premium: $(`#fuel-${i}-premium`).valueAsNumber };
      });
      save({ ...p, mode: $("#fuelMode").value, worldwide: $("#fuelWorld").valueAsNumber, regions }, $("#fuelManual").valueAsNumber);
    };
    const clean = () => { if (dirty) toast("Save the pricing policy first."); return !dirty; };
    $("#airportRule").onsubmit = e => {
      e.preventDefault();
      if (!clean()) return;
      const code = $("#fuelAirport").value.trim().toUpperCase();
      save({ ...p, airports: { ...p.airports, [code]: { [$("#fuelKind").value]: $("#fuelAmount").valueAsNumber } } });
    };
    host.querySelectorAll("[data-edit]").forEach(b => b.onclick = () => {
      const code = b.dataset.edit, rule = p.airports[code];
      $("#fuelAirport").value = code;
      $("#fuelKind").value = Object.keys(rule)[0];
      $("#fuelAmount").value = Object.values(rule)[0];
      $("#fuelAmount").focus();
    });
    host.querySelectorAll("[data-remove]").forEach(b => b.onclick = () => {
      if (!clean()) return;
      const airports = { ...p.airports };
      delete airports[b.dataset.remove];
      save({ ...p, airports });
    });
    $("#fuelLookup").onsubmit = async e => {
      e.preventDefault();
      const out = $("#fuelResult");
      try {
        const v = await api(path + "?icao=" + encodeURIComponent($("#fuelCode").value));
        out.textContent = [v.region, fuelLabel(v), v.multiplier != null ? `Benchmark × ${v.multiplier} + ${v.premium} premium · airport adjustment ${v.adjustment}` : ""].filter(Boolean).join(" · ");
      } catch (e) { out.textContent = e.message; }
    };
    $("#fuelRefresh").onclick = async e => {
      if (!clean()) return;
      e.target.disabled = true;
      try {
        await post("/refresh", {});
        status("Refreshing market data…");
        poll();
      } catch (err) { status(err.message); e.target.disabled = false; }
    };
    async function poll() {
      if (!host.isConnected) return;
      try {
        const current = await api(path);
        if (current.market.status === "refreshing") setTimeout(poll, 1000);
        else if (dirty) status("Refresh complete. Save your edits to see updated prices.");
        else render(current, "Refresh complete.");
      } catch (e) { status(e.message); }
    }
    if (m.status === "refreshing") setTimeout(poll, 1000);
  }
  try { render(await api(path)); } catch (e) { host.textContent = e.message; }
}
