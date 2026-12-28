/* Airport selection and unscheduled releases in the Otto workspace. */
function ottoAirport(input, label, search, changed = () => {}) {
  const list = document.createElement("div");
  const group = input.parentElement;
  group.classList.add("otto-airport");
  group.append(list);
  list.id = "otto-airport-" + input.name;
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-label", "Matching airports");
  list.className = "otto-airport-options";
  list.hidden = true;
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-label", label);
  input.setAttribute("aria-autocomplete", "list");
  input.setAttribute("aria-controls", list.id);
  input.setAttribute("aria-expanded", "false");
  input.autocomplete = "off";
  let matches = [], focus = -1, timer, sequence = 0;

  function close() {
    ++sequence;
    clearTimeout(timer);
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }
  function choose(airport) {
    input.value = airport.icao;
    input.setCustomValidity("");
    close();
    changed(airport.icao);
  }
  function highlight(index) {
    focus = index;
    Array.from(list.children).forEach((node, i) => node.setAttribute("aria-selected", String(i === index)));
    if (index >= 0) {
      input.setAttribute("aria-activedescendant", list.children[index].id);
      list.children[index].scrollIntoView({block:"nearest"});
    }
  }
  function exact(query, options) {
    const q = query.trim().toUpperCase();
    return options.find(a => [a.icao, a.iata, a.name, a.city].some(v => v && v.toUpperCase() === q));
  }
  async function lookup() {
    const ticket = ++sequence, query = input.value.trim();
    try {
      const airports = query ? await search(query) : [];
      if (ticket !== sequence || !input.isConnected || input.value.trim() !== query) return;
      matches = airports;
      focus = -1;
      list.replaceChildren();
      input.removeAttribute("aria-activedescendant");
      for (const [i, airport] of matches.entries()) {
        const option = document.createElement("div");
        option.id = list.id + "-" + i;
        option.setAttribute("role", "option");
        option.setAttribute("aria-selected", "false");
        option.textContent = airport.icao + " — " + airport.name + (airport.iata ? " (" + airport.iata + ")" : "");
        option.onmousedown = event => event.preventDefault();
        option.onclick = () => choose(airport);
        list.append(option);
      }
      list.hidden = !matches.length;
      input.setAttribute("aria-expanded", String(!list.hidden));
    } catch { if (ticket === sequence) close(); }
  }
  input.addEventListener("input", () => {
    close();
    input.setCustomValidity("");
    if (/^[a-zA-Z0-9]{4}$/.test(input.value)) input.value = input.value.toUpperCase();
    changed();
    timer = setTimeout(lookup, 150);
  });
  input.addEventListener("blur", close);
  input.addEventListener("keydown", async event => {
    if (event.key === "Escape") { close(); return; }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (list.hidden) { clearTimeout(timer); await lookup(); }
      if (list.hidden) return;
      const next = event.key === "ArrowDown" ? (focus + 1) % matches.length
        : (focus < 0 ? matches.length - 1 : (focus + matches.length - 1) % matches.length);
      highlight(next);
    }
    if (event.key === "Enter" && !list.hidden) {
      const match = matches[focus] || exact(input.value, matches);
      if (match) { event.preventDefault(); choose(match); }
    }
  });
  return async () => {
    const query = input.value.trim();
    if (!query && !input.required) return true;
    try {
      const match = exact(query, await search(query));
      if (match && input.value.trim() === query) {
        input.value = match.icao;
        input.setCustomValidity("");
        close();
        return true;
      }
    } catch { /* An unavailable catalogue cannot confirm the selected airport. */ }
    input.setCustomValidity("Enter a valid airport code or choose an airport from the results.");
    input.reportValidity();
    return false;
  };
}

function ottoAirportMatches(airports, query) {
  const q = query.trim().toUpperCase(), ranked = [];
  if (q.length < 2) return [];
  const words = q.split(/\s+/);
  for (const row of airports) {
    const iata = (row.iata || "").toUpperCase();
    const rank = row.icao === q ? 0 : iata === q ? 1 :
      row.icao.includes(q) || iata.includes(q) ? 2 :
      words.every(word => `${row.name || ""} ${row.city || ""}`.toUpperCase().includes(word)) ? 3 : -1;
    const name = (row.name || "").toUpperCase(), city = (row.city || "").toUpperCase();
    const order = [name, city].includes(q) ? 0 : name.startsWith(words[0]) ? 1 : 2;
    if (rank >= 0) ranked.push([rank, order, row]);
  }
  return ranked.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2].icao.localeCompare(b[2].icao))
    .slice(0, 15).map(([, , row]) => row);
}

async function ottoGenerateSimBrief(post, input, active) {
  const win = window.open("about:blank", "OttoSimBrief", "width=660,height=350");
  if (!win) throw new Error("Allow the SimBrief window and try again.");
  try {
    const launch = await post(OTTO_API + "/plan", {...input, action:"generate"});
    const params = new URLSearchParams(launch.params);
    if (!active()) { win.close(); return null; }
    if (!launch.signed) {
      win.location = "https://www.simbrief.com/system/dispatch.php?" + params;
      return "";
    }
    const timestamp = launch.timestamp, outputpage = (location.origin + "/").replace("http://", "");
    const signature = await api("/api/simbrief/apicode", {method:"POST", body:{...launch.params, timestamp, outputpage}});
    if (!active()) { win.close(); return null; }
    params.set("apicode", signature.apicode);
    params.set("timestamp", timestamp);
    params.set("outputpage", outputpage);
    win.location = "https://www.simbrief.com/ofp/ofp.loader.api.php?" + params;
    return signature.ofp_id;
  } catch (error) { win.close(); throw error; }
}

function ottoItinerary(summary, zones = null) {
  if (!summary) return "";
  const cargo = summary.loading_mode === "commercial";
  return `<h4>${cargo ? "Unscheduled Cargo" : "Positioning"} itinerary · ${esc(summary.origin)} → ${esc(summary.destination)}</h4>
    <ol>${summary.sectors.map(s => `<li>${esc(s.flight_number)} · ${esc(s.origin)} → ${esc(s.destination)} ·
      ${aviation.stamp(s.planned_out)}–${aviation.stamp(s.planned_in)} · ${aviation.block(s.block_min)}
       ${s.block_fuel_lbs == null ? "" : " · " + ottoPounds(s.block_fuel_lbs) + " block fuel"}
      ${s.fuel_used_lbs == null ? "" : " · " + ottoPounds(s.fuel_used_lbs) + " burn"}
      ${s.finance ? `<details><summary>Sector economics · ${ottoMoney(s.finance.fully_allocated_expenses ?? s.finance.recorded_cost)} expenses</summary>
        ${ottoDefinition(ottoFinancialRows(s.finance))}</details>` : s.cost == null ? "" : ` · ${ottoMoney(s.cost)} recorded expenses`}
      ${zones ? `<small class="otto-itinerary-local">${esc(s.origin)} · ${esc(ottoLocalTime(s.planned_out, zones[s.origin]))}
        <br>${esc(s.destination)} · ${esc(ottoLocalTime(s.planned_in, zones[s.destination],
          aviation.zoned(s.planned_out, zones[s.origin])?.day))}</small>` : ""}
      ${ottoRangeAdvisory(s.range_advisory, s.ofp_validated)}
      ${s.requires_ofp ? '<p class="muted">PAC could not estimate a workable fuel and weight plan. Validate a SimBrief OFP to continue.</p>' : ""}
      ${ottoEntitlementNotice(s)}${s.shipments?.length ? `<details><summary>Sector AWB estimates</summary>${ottoShipmentRevenue(s.shipments)}</details>` : ""}
      </li>`).join("")}</ol>
    ${summary.stops?.length ? `<p>Technical stops · ${summary.stops.map(s => esc(s.icao + " (" + s.classification.replaceAll("_"," ") + ")")).join(", ")}</p>` : ""}
    ${cargo && summary.sectors.length > 1 ? "<p>AWBs continue through each technical stop until their planned unloading airport.</p>" : ""}
    ${summary.finance ? `<h5>Itinerary totals · ${aviation.block(summary.block_min)}</h5>${ottoDefinition(ottoFinancialRows(summary.finance))}` :
      summary.cost == null ? "" : `<p>Retained itinerary expenses · ${ottoMoney(summary.cost)}</p>`}`;
}

function wireOttoPositioning(form, fleet, lookup, post, finished, now) {
  const {aircraft, airport_zones} = fleet, zones = {...airport_zones};
  const fields = form.elements, result = form.querySelector("[data-positioning-plan]");
  const feedback = form.querySelector("[data-positioning-status]");
  const departure = fields.departure.closest("label");
  const tail = form.querySelector("[data-positioning-aircraft]");
  const cargo = form.querySelector("[data-positioning-cargo]");
  const warehouse = document.createElement("div");
  cargo.before(warehouse);
  const summary = form.querySelector("[data-release-summary]");
  let revision = 0, inventory = 0, picker = null, cargoLimits, estimate, quote = null, stale = false;
  const rangeAdvisory = form.querySelector("[data-range-advisory]");
  const airportTimes = form.querySelector("[data-airport-times]");
  const frameForRelease = () => aircraft.find(f => f.reg === fields.registration.value);
  const updateTimes = () => {
    const at = departure.hidden ? now() : Date.parse(fields.departure.value + "Z") / 1000;
    const itinerary = quote?.positioning;
    ottoAirportTimes(airportTimes, {origin:frameForRelease()?.location, destination:fields.destination.value,
      zones:quote?.airport_zones || zones, now:now(),
      out:itinerary?.sectors[0]?.planned_out ?? estimate?.[0]?.planned_out ?? (Number.isFinite(at) ? at : null),
      arrival:itinerary?.sectors.at(-1)?.planned_in ?? estimate?.at(-1)?.planned_in});
  };
  fields.departure.addEventListener("input", updateTimes);
  const commercial = () => fields.loading_mode.value === "commercial";
  function updateSummary() {
    updateTimes();
    const frame = frameForRelease();
    const selected = picker?.measure(), first = estimate?.[0], last = estimate?.at(-1);
    const itinerary = quote?.positioning;
    rangeAdvisory.innerHTML = estimate ? "" : ottoRangeAdvisory(picker && cargoLimits?.range_advisory);
    const route = frame && fields.destination.value ? frame.location + " → " + fields.destination.value : "";
    ottoReleaseSummary(summary, {route: first ? first.flight_number + " · " + route : route,
      aircraft:frame ? frame.reg + " · " + frame.type : "",
      count:selected?.count, pounds:selected?.pounds, cubic:quote?.volume_m3 ?? selected?.cubic,
      room:quote?.room_lbs ?? first?.room_lbs ?? (picker ? cargoLimits?.room : null),
      volume:quote?.available_volume_m3 ?? (picker ? cargoLimits?.volume : null),
      fuel:quote?.fuel?.block ?? first?.block_fuel_lbs, fob:quote?.onboard_fuel_lbs, uplift:quote?.uplift_lbs,
      block:itinerary?.block_min ?? first?.block_min, arrival:itinerary?.sectors.at(-1)?.planned_in ?? last?.planned_in,
      review:itinerary, stale, load:quote?.loadsheet, loadState:quote ? "valid" : undefined});
  }
  function invalidate() {
    ++revision;
    stale ||= !!quote;
    quote = null;
    estimate = null;
    result.replaceChildren();
    feedback.textContent = "";
    updateSummary();
  }
  function resetCargo() {
    ++inventory;
    picker = null;
    cargo.hidden = !commercial();
    updateSummary();
    warehouse.replaceChildren();
    if (!commercial()) { cargo.replaceChildren(); return; }
    cargo.innerHTML = '<div class="staff-actions"><button class="btn ghost" type="button">Load available cargo</button></div><div></div>';
    const button = cargo.querySelector("button"), table = cargo.lastElementChild;
    button.onclick = async () => {
      if (!fields.registration.value || !await destination() || !form.isConnected) {
        feedback.textContent = "Choose an aircraft and destination airport.";
        return;
      }
      const request = ++inventory;
      button.disabled = true;
      try {
        const query = new URLSearchParams({network:"positioning", registration:fields.registration.value,
          destination:fields.destination.value, cargo_scope:"all_available"});
        const choices = await api(OTTO_API + "/options?" + query);
        if (!form.isConnected || request !== inventory) return;
        warehouse.innerHTML = ottoWarehouseSpace(choices.warehouses);
        cargoLimits = {room:choices.max_payload_lbs, volume:choices.volume_m3, range_advisory:choices.range_advisory};
        picker = wireOttoCargo(table, choices, () => cargoLimits, invalidate);
        button.closest("div").hidden = true;
        invalidate();
      } catch (error) {
        if (request === inventory) feedback.textContent = error.message;
      } finally { button.disabled = false; }
    };
  }
  const destination = ottoAirport(fields.destination, "Destination airport", async query => {
    const airports = await lookup(query);
    for (const airport of airports) zones[airport.icao] = airport.time_zone;
    updateTimes();
    return airports;
  }, () => {
    ++inventory;
    invalidate();
    if (picker) resetCargo();
  });
  fields.registration.onchange = () => {
    const frame = frameForRelease();
    tail.innerHTML = frame ? `<p class="otto-station">Current station <b>${esc(frame.location)}</b></p>` : "";
  };
  form.onchange = event => {
    if (result.contains(event.target) || cargo.contains(event.target)) return;
    departure.hidden = fields.departure_mode.value !== "later";
    fields.departure.required = !departure.hidden;
    invalidate();
    if (event.target === fields.loading_mode)
      form.querySelector("button:not([type])").textContent = commercial() ? "Plan cargo itinerary" : "Plan positioning route";
    if (["registration", "loading_mode"].includes(event.target.name)) resetCargo();
  };
  form.onsubmit = async event => {
    event.preventDefault();
    if (!await destination() || !form.isConnected) return;
    if (commercial() && (!picker?.selected().length || picker.update())) {
      feedback.textContent = picker?.update() || "Load available cargo and select at least one AWB.";
      return;
    }
    const ticket = ++revision;
    const method = fields.planning_method.value;
    const load = commercial() ? {...picker.input(), loading_mode:"commercial"} : {loading_mode:"positioning"};
    const button = event.submitter;
    button.disabled = true;
    stale ||= !!quote;
    quote = null;
    estimate = null;
    updateSummary();
    result.replaceChildren();
    feedback.textContent = "Planning the unscheduled itinerary…";
    try {
      const plan = await post(OTTO_API + "/plan", {action:"route", network:"positioning",
        registration:fields.registration.value, destination:fields.destination.value, planning_method:method, ...load,
        departure:departure.hidden ? null : fields.departure.value + "Z"});
      if (ticket !== revision || !form.isConnected) return;
      feedback.textContent = "";
      Object.assign(zones, plan.airport_zones);
      const setEstimate = sectors => { estimate = sectors; updateSummary(); };
      const setQuote = reviewed => { stale ||= !!quote; quote = reviewed; updateSummary(); };
      renderPositioningPlan(result, plan, method, post, () => ticket === revision && form.isConnected, finished,
        load, picker?.selected() || [], setQuote, setEstimate, id => picker?.remove(id));
    } catch (error) {
      if (ticket === revision && form.isConnected) feedback.textContent = error.message;
    } finally { button.disabled = false; }
  };
  updateSummary();
  return updateTimes;
}

function renderPositioningPlan(host, planned, method, post, active, finished, load, shipments, setQuote, setEstimate, remove) {
  const commercial = load.loading_mode === "commercial";
  const input = {network:"positioning", route_token:planned.token, confirm_empty:!commercial, planning_method:method, ...load};
  const tokens = {}, acknowledgements = {}, generated = {}, validatedPlans = {};
  const useSimBrief = method === "simbrief";
  const stops = planned.route.sectors.slice(0, -1);
  host.innerHTML = `<div data-draft-itinerary></div>
    <section aria-label="Preliminary loadsheets"><p role="status" data-itinerary-load-status></p><div data-itinerary-load></div></section>
    ${commercial && stops.length ? `<details class="otto-unload"><summary>Plan intermediate cargo unloading</summary>
      <div class="otto-config-grid">${shipments.map(awb => `<label class="field">Unload AWB ${esc(awb.awb)} · for ${esc(awb.destination)}
        <select data-unload="${esc(awb.id)}"><option value="">${esc(planned.route.destination)} · itinerary destination</option>
          ${stops.map((sector, index) => `<option value="${index}">${esc(sector.destination)} · technical stop ${index+1}</option>`).join("")}</select>
      </label>`).join("")}</div></details>` : ""}
    ${useSimBrief ? `<section class="otto-plan-section"><h4>SimBrief plans by sector</h4>
      <label class="field">Positioning sector <select data-sector>${planned.route.sectors.map((s, i) =>
        `<option value="${i}">${i + 1} · ${esc(s.origin)} → ${esc(s.destination)} · Filing ${esc(s.filing_number)}</option>`).join("")}</select></label>
      <div class="staff-actions"><button type="button" class="btn ghost" data-generate>Generate SimBrief OFP</button>
        <button type="button" class="btn ghost" data-import="generated" disabled>Import generated OFP</button>
        <button type="button" class="btn ghost" data-import="latest">Import my latest OFP</button></div>
      <details class="ops-details"><summary>Manual OFP import</summary><label class="field">SimBrief OFP ID <input data-position-ofp-id maxlength="32"></label>
      <label class="field">SimBrief JSON or XML <textarea data-position-ofp rows="3"></textarea></label>
      <button type="button" class="btn ghost" data-import="manual">Validate imported OFP</button></details>
      <p role="status" data-ofp-status></p></section>` : ""}
    ${commercial ? `<p>${ottoPounds(planned.route.payload_lbs)} of selected cargo</p>` :
      '<label class="otto-check"><input type="checkbox" data-confirm-empty> Confirm empty positioning with zero cargo</label>'}
    <p role="status" data-review-status></p><div data-positioning-caution></div>
    <button type="button" class="btn" data-review-positioning>Review release</button>
    <div data-positioning-review></div>`;
  const review = host.querySelector("[data-positioning-review]"), status = host.querySelector("[data-review-status]");
  const draft = host.querySelector("[data-draft-itinerary]");
  const reviewButton = host.querySelector("[data-review-positioning]"), empty = host.querySelector("[data-confirm-empty]");
  let busy = false, version = 0, updatePlans = () => {};
  const draftLoads = host.querySelector("[data-itinerary-load]");
  const loadStatus = host.querySelector("[data-itinerary-load-status]");
  let loadTimer, loadVersion = 0, loadBusy = false, loadQueued = false;
  function queueLoads(error) {
    clearTimeout(loadTimer);
    ++loadVersion;
    loadQueued = false;
    const affected = new Set(error?.data?.loading?.awbs || []);
    loadStatus.textContent = (error ? error.message : "Packing the itinerary…") +
      (draftLoads.childElementCount ? " Last valid preview · current itinerary not packed." : "");
    const previous = host.querySelector("[data-itinerary-load-errors]");
    previous?.remove();
    if (affected.size) loadStatus.insertAdjacentHTML("afterend", `<div class="otto-load-saved" data-itinerary-load-errors>
      ${shipments.filter(item => affected.has(item.awb)).map(item =>
        `<button type="button" class="btn ghost small" data-id="${esc(item.id)}">Deselect ${esc(item.awb)}</button>`).join("")}</div>`);
    host.querySelectorAll("[data-itinerary-load-errors] button").forEach(button => button.onclick = () => remove(button.dataset.id));
    if (!error) loadTimer = setTimeout(loadSectors, 220);
  }
  async function loadSectors() {
    if (!active()) return;
    if (loadBusy) { loadQueued = true; return; }
    const requested = loadVersion;
    loadBusy = true;
    try {
      const result = await post(OTTO_API + "/loadsheet", {...input, plan_tokens:{...tokens}});
      if (!active() || requested !== loadVersion) return;
      loadStatus.textContent = useSimBrief && !result.sectors.every(s => s.ofp_validated)
        ? "Preliminary loadsheets include estimated fuel for sectors awaiting a SimBrief OFP."
        : "Preliminary loadsheets valid for the current itinerary.";
      draftLoads.innerHTML = result.sectors.map(sector => `<details data-itinerary-sector>
        <summary>${esc(sector.origin)} → ${esc(sector.destination)} · Load &amp; Limits and Cargo Manifest</summary>
        ${ottoLoadDeck(sector.loadsheet, "", commercial)}<h5>Cargo manifest</h5>
        ${ottoLoadManifest(sector.loadsheet, commercial)}</details>`).join("");
      draftLoads.querySelectorAll("[data-itinerary-sector]").forEach((element, index) =>
        wireOttoLoad(element, result.sectors[index].loadsheet, commercial ? remove : null));
    } catch (error) {
      if (active() && requested === loadVersion) queueLoads(error);
    } finally {
      loadBusy = false;
      if (loadQueued) { loadQueued = false; loadSectors(); }
    }
  }
  queueLoads();

  function updateTiming() {
    const original = planned.route.sectors;
    let out = original[0].planned_out;
    const sectors = original.map((sector, index) => {
      const plan = validatedPlans[index];
      const block_min = plan?.block_min ?? sector.block_min;
      const time = {...sector, block_min, planned_out:out, planned_in:out+block_min*60};
      if (plan) Object.assign(time, {room_lbs:plan.room_lbs, block_fuel_lbs:plan.fuel.block,
        range_advisory:plan.range_advisory, ofp_validated:true, requires_ofp:false, finance:null});
      if (index + 1 < original.length) out = time.planned_in + original[index+1].planned_out - sector.planned_in;
      return time;
    });
    draft.innerHTML = ottoItinerary(
      {...planned.route, sectors, finance:sectors.every(sector => sector.finance) ? planned.route.finance : null,
        stops:planned.route.stop_policy.stops}, planned.airport_zones);
    setEstimate(sectors);
  }
  updateTiming();
  const readiness = () => {
    reviewButton.disabled = busy || (!commercial && !empty.checked)
      || (useSimBrief && Object.keys(tokens).length !== planned.route.sectors.length);
  };
  const clearReview = () => { review.replaceChildren(); draft.hidden = false; setQuote(null); };
  if (empty) empty.onchange = () => { clearReview(); readiness(); };
  host.querySelector(".otto-unload")?.addEventListener("change", () => {
    input.cargo_unloads = Object.fromEntries([...host.querySelectorAll("[data-unload]")]
      .filter(control => control.value !== "").map(control => [control.dataset.unload, Number(control.value)]));
    input.cargo_scope = Object.keys(input.cargo_unloads).length ? "all_available" : load.cargo_scope;
    version++;
    for (const entries of [tokens, generated, acknowledgements, validatedPlans]) {
      for (const key of Object.keys(entries)) delete entries[key];
    }
    clearReview();
    host.querySelector("[data-positioning-caution]").replaceChildren();
    status.textContent = useSimBrief ? "Validate each sector's OFP for the new unloading plan." : "";
    updatePlans();
    updateTiming();
    queueLoads();
    readiness();
  });
  readiness();
  if (useSimBrief) {
    const sector = host.querySelector("[data-sector]"), ofpStatus = host.querySelector("[data-ofp-status]");
    const generatedButton = host.querySelector('[data-import="generated"]');
    const update = () => {
      generatedButton.disabled = !generated[sector.value];
      ofpStatus.textContent = tokens[sector.value] ? "Validation passed for this sector." : "Awaiting an OFP for this sector.";
    };
    updatePlans = update;
    sector.onchange = () => {
      host.querySelector("[data-position-ofp-id]").value = "";
      host.querySelector("[data-position-ofp]").value = "";
      update();
    };
    update();
    host.querySelector("[data-generate]").onclick = async () => {
      const index = Number(sector.value), attempt = version;
      try {
        const id = await ottoGenerateSimBrief(post, {...input, sector:index}, () => active() && attempt === version);
        if (id == null || !active() || attempt !== version) return;
        generated[index] = id;
        if (index === Number(sector.value)) {
          generatedButton.disabled = !id;
          ofpStatus.textContent = "Finish in SimBrief, then import the OFP for this sector.";
        }
      } catch (error) { if (active()) ofpStatus.textContent = error.message; }
    };
    host.querySelectorAll("[data-import]").forEach(button => button.onclick = async () => {
      const index = Number(sector.value), mode = button.dataset.import, attempt = version;
      button.disabled = true;
      delete tokens[index];
      delete acknowledgements[index];
      delete validatedPlans[index];
      clearReview();
      updateTiming();
      clearTimeout(loadTimer);
      loadVersion++;
      loadQueued = false;
      loadStatus.textContent = draftLoads.childElementCount ? "Last valid preview · validating the replacement OFP…" : "";
      readiness();
      try {
        const response = await post(OTTO_API + "/plan", {...input, action:"import", sector:index,
          ofp_id: mode === "generated" ? generated[index] : mode === "manual" ? host.querySelector("[data-position-ofp-id]").value.trim() : "",
          raw: mode === "manual" ? host.querySelector("[data-position-ofp]").value.trim() : ""});
        if (!active() || attempt !== version) return;
        tokens[index] = response.plan_token;
        validatedPlans[index] = response.plan;
        queueLoads();
        updateTiming();
        if (index === Number(sector.value)) update();
      } catch (error) {
        if (active() && attempt === version) {
          queueLoads(error);
          if (index === Number(sector.value)) ofpStatus.textContent = error.message;
        }
      } finally {
        button.disabled = mode === "generated" && !generated[sector.value];
        readiness();
      }
    });
  }
  reviewButton.onclick = async () => {
    busy = true;
    readiness();
    status.textContent = "";
    clearReview();
    const caution = host.querySelector("[data-positioning-caution]");
    caution.replaceChildren();
    const attempt = version;
    const packet = {...input, plan_tokens:{...tokens}, zone_acks:{...acknowledgements}};
    try {
      const reviewed = await post(OTTO_API + "/dispatch", {...packet, action:"preview"});
      if (!active() || attempt !== version) return;
      setQuote(reviewed);
      draft.hidden = true;
      const offer = reviewed.positioning.ferry_offer;
      review.innerHTML = `<h3>${commercial ? "Review Unscheduled Cargo release" : "Review positioning release"}</h3>
        ${ottoDefinition([["Registration", reviewed.registration], ["Aircraft type", reviewed.aircraft],
          ["Current station", reviewed.origin], ["Serviceability", "Available"],
          ["Planning method", useSimBrief ? "SimBrief OFP" : "PAC estimated"],
          ["Fuel onboard", reviewed.onboard_fuel_lbs == null ? reviewed.fuel_reason : ottoPounds(reviewed.onboard_fuel_lbs)],
          ["First-sector block fuel including reserves", ottoPounds(reviewed.fuel.block)]])}
        ${ottoItinerary(reviewed.positioning, reviewed.airport_zones)}
        ${reviewed.positioning.sectors.map(sector => `<div><h4>${esc(sector.origin)} → ${esc(sector.destination)}</h4>
          ${ottoFrozenLoad(sector.loadsheet)}</div>`).join("")}
        ${offer ? `<p class="notice">Confirming this release will withdraw unclaimed ferry ${esc(offer.id)} · ${esc(offer.from)} → ${esc(offer.to)}. A pilot can still book it before you confirm.</p>` : ""}
        <button type="button" class="btn" data-dispatch-positioning>${offer ? "Confirm Otto dispatch and withdraw ferry" : "Confirm Otto dispatch"}</button><p role="status"></p>`;
      wireOttoFrozenLoads(review, reviewed.positioning.sectors.flatMap(sector => sector.loadsheet ? [sector.loadsheet] : []));
      const confirm = review.querySelector("[data-dispatch-positioning]"), key = browserUUID();
      confirm.onclick = async () => {
        if (!commercial && !empty.checked) return;
        confirm.disabled = true;
        try {
          await post(OTTO_API + "/dispatch", {...packet, action:"commit", review:reviewed.review, request_key:key,
            withdraw_mission:offer?.id});
          if (active()) await finished();
        } catch (error) {
          if (confirm.isConnected) review.querySelector("[role=status]").textContent = error.message;
        } finally { confirm.disabled = false; }
      };
    } catch (error) {
      if (!active() || attempt !== version) return;
      status.textContent = error.message;
      if (error.data?.zone_confirmation && Number.isInteger(error.data.sector)) {
        const i = error.data.sector;
        caution.innerHTML = `<label class="otto-check"><input type="checkbox"> Acknowledge airspace caution for sector ${i + 1}</label>`;
        caution.querySelector("input").onchange = event => {
          if (event.target.checked) acknowledgements[i] = error.data.zone_confirmation;
          else delete acknowledgements[i];
        };
      }
    } finally { busy = false; readiness(); }
  };
}
