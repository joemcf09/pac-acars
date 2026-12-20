/* Staff > Settings. Preview drafts on the server. Lookups always use saved prices. */
async function staffFuel() {
  const pane = $("#staffBody"), path = "/api/staff/fuel";
  pane.innerHTML = '<div id="fuelDesk">Loading fuel prices…</div>';
  const host = $("#fuelDesk");
  const modes = {
    manual: "Manual",
    market_indexed: "Market Indexed",
    regional_market_indexed: "Regional Market Indexed",
    manual_regional: "Manual Regional (with variability)",
  };
  const incomplete = "Fuel economy data is incomplete. Reopen this tab to try again.";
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
    const p = d?.policy, v = p?.variability, m = d?.market;
    if (!Object.hasOwn(modes, p?.mode) || !v || !p.airports || !d.airports ||
        !Number.isFinite(d.manual) || !m?.status || !m.freshness ||
        !Array.isArray(d.regions) || !d.regions.length ||
        d.regions.some(row => !p.regions?.[row?.region]) ||
        Object.keys(d.airports).some(code => !p.airports[code] || !d.airports[code]) ||
        Object.keys(modes).some(key => typeof d.modes?.[key]?.market !== "boolean" ||
          typeof d.modes?.[key]?.regional !== "boolean")) {
      throw new Error(incomplete);
    }
    data = d;
    const manual = !d.modes[p.mode].market;
    const warning = m.freshness !== "fresh" || m.status === "failed";
    const bounds = (kind, title, hint) => `<div class="fuel-bounds">
      <div><label><input form="fuelPolicy" type="checkbox" id="fuel-${kind}" ${v[kind] ? "checked" : ""}> ${title}</label>
        <p>${hint}</p></div>
      ${["min","max"].map(k => input(`fuel-${kind}-${k}`, k === "min" ? "Minimum %" : "Maximum %",
        v[`${kind}_${k}`], -100, 100)).join("")}</div>`;
    host.innerHTML = `<div class="fuel-title"><h2>Fuel economy</h2><span class="muted">USD per US gallon</span></div>
      <div class="two-col">
        <section class="panel">
          <h2>Pricing policy</h2>
          <form id="fuelPolicy">
            <div class="field"><label for="fuelMode">Pricing mode</label>
              <select id="fuelMode">${Object.entries(modes).map(([key, label]) =>
                `<option value="${key}">${label}</option>`).join("")}</select></div>
            <div class="grid2">${input("fuelManual","Manual fuel price",d.manual,0.5,10)}
              ${input("fuelWorld","Worldwide premium",p.worldwide,0,100)}</div>
            <p>Manual uses one price worldwide. Manual Regional uses that price as the benchmark for regional and airport pricing. Market Indexed adds the worldwide premium. Without a benchmark, calculated rates fall back to the manual price. Fixed airport prices take priority in regional mode.</p>
            <label class="row"><input type="checkbox" id="fuelInventoryAccounting" ${d.fuel_inventory_accounting_enabled ? "checked" : ""}>
              Use persistent fuel inventory for financial settlement</label>
            <p class="muted">Use weighted average fuel cost on eligible newly filed flights.</p>
            <button class="btn small">Save settings</button>
          </form>
        </section>
        <section class="panel">
          <div id="fuelOffline"><h2>Staff Configured</h2>
            <p>API credential · Not Required</p><p>No external service is needed. Automatic refresh is off.</p></div>
          <div id="fuelExternal"><div class="fuel-title"><h2>Market data</h2><b class="tag ${warning ? "amber" : "green"}">${esc(m.freshness)}</b></div>
          <p>U.S. Gulf Coast jet fuel · wholesale spot price from the U.S. Energy Information Administration (EIA)</p>
          <div class="fuel-title"><strong>${usd(m.benchmark)}</strong><span>Observed ${esc(m.observation_date || "—")}</span></div>
          <div class="fuel-title"><span>Last successful sync</span>${stamp(m.retrieved_at)}</div>
          <div class="fuel-title"><span>Last attempt</span>${stamp(m.attempted_at)}</div>
          <div class="fuel-title"><span>API credential · ${d.configured ? "Configured" : "Missing"}</span><span>${manual ? "Automatic refresh off" : "Every 24 hours"}</span></div>
          <p id="fuelState">Sync status · ${esc(m.status)} ${esc(m.error || "")} ${m.benchmark && warning ? "Using the last valid observation when indexed." : ""}</p>
          </div><button class="btn ghost small" id="fuelRefresh" ${manual || m.status === "refreshing" ? "disabled" : ""}>Refresh market data</button>
        </section>
      </div>
      <div role="status" aria-live="polite">${esc(message)}</div>
      <section class="panel fuel-local">
        <div class="fuel-title"><h2>Airport variability</h2><span class="muted">Regional modes only</span></div>
        <p>PAC adds the two percentages and applies them to the regional rate before any airport adjustment. Fixed prices stay fixed. All rates are simulated.</p>
        <div class="two-col">
          <div id="fuelOptions">
            ${bounds("persistent", "Persistent airport variance", "Each airport keeps its own percentage until you change the seed or bounds.")}
            ${bounds("temporary", "Temporary fluctuations", "Each airport gets a new percentage at the start of each UTC period.")}
            <div class="fuel-seed">
              <div class="field"><label for="fuelSeed">Simulation seed</label><input id="fuelSeed" form="fuelPolicy"
                maxlength="64" required value="${esc(v.seed)}"></div>
              ${input("fuelDays","Period (UTC days)",v.days,1,365)}
            </div>
            <div class="row"><button class="btn small ghost" id="fuelRegenerate">Regenerate characteristics</button>
              <button class="btn small ghost" id="fuelCPX">Use CPX bounds</button></div>
            <p>The CPX example sets persistent bounds to −25% and +62.5%. It approximates the outer limits only. PAC uses a different distribution. Save to apply.</p>
            <button class="btn small" form="fuelPolicy" type="submit">Save settings</button>
          </div>
          <div class="fuel-preview">
            <div class="fuel-title"><h3>Catalogue preview</h3><button class="btn small ghost" id="fuelPreview">Preview price distribution</button></div>
            <p>Check the current form across all PAC airports without saving. Indexed modes use the cached market observation. Manual modes use the entered price.</p>
            <div id="fuelDistribution" aria-live="polite"></div>
          </div>
        </div>
      </section>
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
              <input id="fuelCode" required maxlength="4" placeholder="EGLL"></div><button type="submit" class="btn small ghost">Look up saved price</button></form>
            <div id="fuelResult" aria-live="polite"></div>
          </section>
        </div>
      </div>`;
    const mode = $("#fuelMode");
    mode.value = p.mode;
    function updateSource() {
      const selected = d.modes[mode.value];
      const manualRegional = selected.regional && !selected.market;
      $("#fuelOffline").hidden = !manualRegional;
      $("#fuelExternal").hidden = manualRegional;
      $("#fuelRefresh").disabled = !selected.market || manual || m.status === "refreshing";
      host.querySelector('label[for="fuelManual"]').textContent = selected.market ? "Manual fallback" :
        selected.regional ? "Manual benchmark" : "Manual fuel price";
    }
    mode.onchange = updateSource;
    updateSource();
    const form = $("#fuelPolicy");
    host.querySelectorAll("#fuelOptions input[type=number]").forEach(field => field.setAttribute("form", form.id));
    $("#fuelDays").step = "1";
    const save = async (policy, manualPrice = d.manual, inventoryAccounting) => {
      const body = { policy, manual: manualPrice };
      if (inventoryAccounting != null) body.fuel_inventory_accounting_enabled = inventoryAccounting;
      if (policy.variability.seed !== v.seed) {
        if (!confirm(`Change the simulation seed from ${v.seed} to ${policy.variability.seed}? This regenerates airport characteristics for future pricing. Signed quotes and settled flights keep their rates.`)) return;
        body.confirmed_seed = v.seed;
      }
      try {
        const saved = await post("", body);
        render(saved, "Settings saved.");
        S.settings.fuel_price_gal = saved.manual;
      } catch (e) { status(e.message); toast(e.message); }
    };
    let revision = 0;
    const changed = () => {
      revision++;
      $("#fuelDistribution").textContent = "Settings changed. Preview again to update prices.";
    };
    host.oninput = e => { if (e.target.form === form) changed(); };
    const draft = () => {
      const regions = {};
      d.regions.forEach(({region}, i) => {
        regions[region] = { multiplier: $(`#fuel-${i}-multiplier`).valueAsNumber, premium: $(`#fuel-${i}-premium`).valueAsNumber };
      });
      const variability = { seed: $("#fuelSeed").value, days: $("#fuelDays").valueAsNumber };
      for (const kind of ["persistent", "temporary"]) {
        variability[kind] = $(`#fuel-${kind}`).checked;
        for (const k of ["min", "max"]) variability[`${kind}_${k}`] = $(`#fuel-${kind}-${k}`).valueAsNumber;
      }
      return { ...p, mode: $("#fuelMode").value, worldwide: $("#fuelWorld").valueAsNumber, regions, variability };
    };
    form.onsubmit = e => { e.preventDefault(); save(draft(), $("#fuelManual").valueAsNumber, $("#fuelInventoryAccounting").checked); };
    $("#fuelCPX").onclick = () => {
      $("#fuel-persistent-min").value = -25;
      $("#fuel-persistent-max").value = 62.5;
      changed();
    };
    $("#fuelRegenerate").onclick = () => {
      $("#fuelSeed").value = Array.from(crypto.getRandomValues(new Uint8Array(8)), n => n.toString(16).padStart(2,"0")).join("");
      changed();
      $("#fuelDistribution").textContent = "New seed proposed. Preview the rates, then save and confirm to regenerate.";
    };
    $("#fuelPreview").onclick = async e => {
      if (!form.reportValidity()) return;
      const out = $("#fuelDistribution"), current = revision, button = e.currentTarget;
      button.disabled = true;
      try {
        const stats = await post("/preview", { policy: draft(), manual: $("#fuelManual").valueAsNumber });
        if (revision !== current) return;
        out.innerHTML = `<b>${fmt(stats.count)} airports</b> · ${stats.period_start ? "UTC period from " + esc(stats.period_start) : "No active fluctuation period"}
          ${stats.fallbacks ? `<p class="tag amber">${fmt(stats.fallbacks)} airports on fallback pricing</p>` : ""}
          <div class="fuel-stats">${[["Minimum","minimum"],["Maximum","maximum"],["Mean","mean"],["Median","median"],["Std. dev.","stddev"]]
            .map(([name,key]) => `<span>${name}<b>${usd(stats[key])}</b></span>`).join("")}</div>
          <table><thead><tr><th>Region</th><th>Lowest</th><th>Highest</th></tr></thead><tbody>
            ${stats.regions.map(r => `<tr><td>${esc(r.name)}</td>${[r.low,r.high].map(([price,code]) =>
              `<td>${esc(code)} ${usd(price)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
      } catch (err) { out.textContent = err.message; }
      finally { button.disabled = false; }
    };
    const clean = () => { if (revision) toast("Save the pricing policy first."); return !revision; };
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
        if (!v?.airport || !v.rule || !Number.isFinite(v.price)) {
          throw new Error("Saved airport price data is incomplete. Try the lookup again.");
        }
        out.textContent = [v.region, fuelLabel(v), v.multiplier != null ? `Benchmark × ${v.multiplier} + ${v.premium} premium` : "",
          v.algorithm ? `Persistent ${v.persistent_pct}% · temporary ${v.temporary_pct}%${v.period_start ? " from " + v.period_start + " UTC" : ""}` : "",
          v.adjustment != null ? `Airport adjustment ${v.adjustment}` : ""].filter(Boolean).join(" · ");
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
        if (!current?.market?.status) throw new Error(incomplete);
        if (current.market.status === "refreshing") setTimeout(poll, 1000);
        else if (revision) status("Refresh complete. Save your edits to see updated prices.");
        else render(current, "Refresh complete.");
      } catch (e) { status(e.message); }
    }
    if (!manual && m.status === "refreshing") setTimeout(poll, 1000);
  }
  try { render(await api(path)); }
  catch (e) {
    host.innerHTML = '<p role="alert"></p>';
    host.firstElementChild.textContent = e.message;
  }
}
