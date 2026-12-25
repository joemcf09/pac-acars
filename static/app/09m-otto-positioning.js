/* Airport selection and the empty positioning release in the Otto workspace. */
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

function ottoItinerary(summary) {
  if (!summary) return "";
  return `<h4>Positioning itinerary · ${esc(summary.origin)} → ${esc(summary.destination)}</h4>
    <ol>${summary.sectors.map(s => `<li>${esc(s.flight_number)} · ${esc(s.origin)} → ${esc(s.destination)} ·
      ${aviation.stamp(s.planned_out)}–${aviation.stamp(s.planned_in)} UTC · ${aviation.block(s.block_min)}
       ${s.block_fuel_lbs == null ? "" : " · " + ottoPounds(s.block_fuel_lbs) + " block fuel"}
      ${s.fuel_used_lbs == null ? "" : " · " + ottoPounds(s.fuel_used_lbs) + " burn"}
      ${s.cost == null ? "" : " · " + ottoMoney(s.cost)}</li>`).join("")}</ol>
    ${summary.stops?.length ? `<p>Technical stops · ${summary.stops.map(s => esc(s.icao + " (" + s.classification.replaceAll("_"," ") + ")")).join(", ")}</p>` : ""}
    ${summary.cost == null ? "" : `<p><b>Estimated total operating expenses ${ottoMoney(summary.cost)}</b> · Zero freight revenue</p>`}`;
}

function wireOttoPositioning(form, aircraft, lookup, post, finished) {
  const fields = form.elements, result = form.querySelector("[data-positioning-plan]");
  const feedback = form.querySelector("[data-positioning-status]");
  const departure = fields.departure.closest("label");
  const tail = form.querySelector("[data-positioning-aircraft]");
  let revision = 0;
  function invalidate() { ++revision; result.replaceChildren(); feedback.textContent = ""; }
  const destination = ottoAirport(fields.destination, "Destination airport", lookup, invalidate);
  fields.registration.onchange = () => {
    const frame = aircraft.find(f => f.reg === fields.registration.value);
    tail.innerHTML = frame ? ottoDefinition([["Registration", frame.reg], ["Aircraft type", frame.type],
      ["Current station", frame.location], ["Serviceability", frame.status]]) : "";
  };
  form.onchange = event => {
    if (result.contains(event.target)) return;
    departure.hidden = fields.departure_mode.value !== "later";
    fields.departure.required = !departure.hidden;
    invalidate();
  };
  form.onsubmit = async event => {
    event.preventDefault();
    const ticket = ++revision;
    if (!await destination() || !form.isConnected || ticket !== revision) return;
    const method = fields.planning_method.value;
    const button = event.submitter;
    button.disabled = true;
    result.replaceChildren();
    feedback.textContent = "Planning the positioning itinerary…";
    try {
      const plan = await post(OTTO_API + "/plan", {action:"route", network:"positioning",
        registration:fields.registration.value, destination:fields.destination.value, planning_method:method,
        departure:departure.hidden ? null : fields.departure.value + "Z"});
      if (ticket !== revision || !form.isConnected) return;
      feedback.textContent = "";
      renderPositioningPlan(result, plan, method, post, () => ticket === revision && form.isConnected, finished);
    } catch (error) {
      if (ticket === revision && form.isConnected) feedback.textContent = error.message;
    } finally { button.disabled = false; }
  };
}

function renderPositioningPlan(host, planned, method, post, active, finished) {
  const input = {network:"positioning", route_token:planned.token, confirm_empty:true, planning_method:method};
  const tokens = {}, acknowledgements = {}, generated = {};
  const useSimBrief = method === "simbrief";
  host.innerHTML = `${ottoItinerary({...planned.route, stops:planned.route.stop_policy.stops})}
    ${useSimBrief ? `<section class="otto-plan-section"><h4>SimBrief plans by sector</h4>
      <label class="field">Positioning sector <select data-sector>${planned.route.sectors.map((s, i) =>
        `<option value="${i}">${i + 1} · ${esc(s.origin)} → ${esc(s.destination)} · Filing ${esc(s.filing_number)}</option>`).join("")}</select></label>
      <div class="staff-actions"><button type="button" class="btn ghost" data-generate>Generate SimBrief OFP</button>
        <button type="button" class="btn ghost" data-import="generated" disabled>Import generated OFP</button>
        <button type="button" class="btn ghost" data-import="latest">Import my latest OFP</button></div>
      <label class="field">SimBrief OFP ID <input data-position-ofp-id maxlength="32"></label>
      <label class="field">SimBrief JSON or XML <textarea data-position-ofp rows="3"></textarea></label>
      <button type="button" class="btn ghost" data-import="manual">Validate imported OFP</button>
      <p role="status" data-ofp-status></p></section>` : ""}
    <label class="otto-check"><input type="checkbox" data-confirm-empty> Confirm empty positioning with zero cargo</label>
    <p role="status" data-review-status></p><div data-positioning-caution></div>
    <button type="button" class="btn" data-review-positioning disabled>Review release</button>
    <div data-positioning-review></div>`;
  const review = host.querySelector("[data-positioning-review]"), status = host.querySelector("[data-review-status]");
  const reviewButton = host.querySelector("[data-review-positioning]"), empty = host.querySelector("[data-confirm-empty]");
  let busy = false;
  const readiness = () => {
    reviewButton.disabled = busy || !empty.checked || (useSimBrief && Object.keys(tokens).length !== planned.route.sectors.length);
  };
  empty.onchange = () => { review.replaceChildren(); readiness(); };
  if (useSimBrief) {
    const sector = host.querySelector("[data-sector]"), ofpStatus = host.querySelector("[data-ofp-status]");
    const generatedButton = host.querySelector('[data-import="generated"]');
    const update = () => {
      generatedButton.disabled = !generated[sector.value];
      ofpStatus.textContent = tokens[sector.value] ? "Validation passed for this sector." : "Awaiting an OFP for this sector.";
    };
    sector.onchange = () => {
      host.querySelector("[data-position-ofp-id]").value = "";
      host.querySelector("[data-position-ofp]").value = "";
      update();
    };
    update();
    host.querySelector("[data-generate]").onclick = async () => {
      const index = Number(sector.value);
      try {
        const id = await ottoGenerateSimBrief(post, {...input, sector:index}, active);
        if (id == null || !active()) return;
        generated[index] = id;
        if (index === Number(sector.value)) {
          generatedButton.disabled = !id;
          ofpStatus.textContent = "Finish in SimBrief, then import the OFP for this sector.";
        }
      } catch (error) { if (active()) ofpStatus.textContent = error.message; }
    };
    host.querySelectorAll("[data-import]").forEach(button => button.onclick = async () => {
      const index = Number(sector.value), mode = button.dataset.import;
      button.disabled = true;
      delete tokens[index];
      delete acknowledgements[index];
      review.replaceChildren();
      readiness();
      try {
        const response = await post(OTTO_API + "/plan", {...input, action:"import", sector:index,
          ofp_id: mode === "generated" ? generated[index] : mode === "manual" ? host.querySelector("[data-position-ofp-id]").value.trim() : "",
          raw: mode === "manual" ? host.querySelector("[data-position-ofp]").value.trim() : ""});
        if (!active()) return;
        tokens[index] = response.plan_token;
        if (index === Number(sector.value)) update();
      } catch (error) {
        if (active() && index === Number(sector.value)) ofpStatus.textContent = error.message;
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
    review.replaceChildren();
    const caution = host.querySelector("[data-positioning-caution]");
    caution.replaceChildren();
    const packet = {...input, plan_tokens:{...tokens}, zone_acks:{...acknowledgements}};
    try {
      const reviewed = await post(OTTO_API + "/dispatch", {...packet, action:"preview"});
      if (!active()) return;
      const offer = reviewed.positioning.ferry_offer;
      review.innerHTML = `<h3>Review positioning release</h3>
        ${ottoDefinition([["Registration", reviewed.registration], ["Aircraft type", reviewed.aircraft],
          ["Current station", reviewed.origin], ["Serviceability", "Available"],
          ["Planning method", useSimBrief ? "SimBrief OFP" : "PAC estimated"],
          ["Fuel onboard", reviewed.onboard_fuel_lbs == null ? reviewed.fuel_reason : ottoPounds(reviewed.onboard_fuel_lbs)],
          ["First-sector block fuel including reserves", ottoPounds(reviewed.fuel.block)]])}
        ${ottoItinerary(reviewed.positioning)}
        ${offer ? `<p class="notice">Confirming this release will withdraw unclaimed ferry ${esc(offer.id)} · ${esc(offer.from)} → ${esc(offer.to)}. A pilot can still book it before you confirm.</p>` : ""}
        <button type="button" class="btn" data-dispatch-positioning>${offer ? "Confirm Otto dispatch and withdraw ferry" : "Confirm Otto dispatch"}</button><p role="status"></p>`;
      const confirm = review.querySelector("button"), key = browserUUID();
      confirm.onclick = async () => {
        if (!empty.checked) return;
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
      if (!active()) return;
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
