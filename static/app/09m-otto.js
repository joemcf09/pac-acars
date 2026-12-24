const OTTO_API = "/api/staff/otto";

async function renderOttoPolicy(host) {
  const endpoint = "/api/staff/otto-policy";
  try {
    const policy = await api(endpoint);
    if (!host.isConnected) return;
    host.innerHTML = `<form class="panel"><p>Disabling Otto stops new releases. Committed flights continue to settlement.</p>
      <label class="field"><input type="checkbox" name="enabled" ${policy.enabled ? "checked" : ""}> Enable Otto dispatch</label>
      <label class="field">Maximum committed flights <input name="maximum" type="number" min="1" max="100" value="${policy.maximum}" required></label>
      <label class="field">Reason <input name="reason" maxlength="240" required></label>
      <button class="btn">Save Otto policy</button><p role="status"></p></form>`;
    const form = host.querySelector("form");
    form.onsubmit = async event => {
      event.preventDefault();
      const button = event.submitter;
      button.disabled = true;
      try {
        const changed = await api(endpoint, {
          method: "POST", headers: {"Content-Type": "application/json", "X-Otto-Confirmation": policy.confirmation},
          body: {enabled: form.elements.enabled.checked, maximum: Number(form.elements.maximum.value),
                 revision: policy.revision, reason: form.elements.reason.value, confirmed: true}
        });
        policy.revision = changed.revision;
        form.elements.reason.value = "";
        form.querySelector("[role=status]").textContent = "Otto policy saved.";
      } catch (error) {
        form.querySelector("[role=status]").textContent = error.message;
      } finally {
        button.disabled = false;
      }
    };
  } catch (error) {
    if (host.isConnected) host.textContent = error.message;
  }
}

async function staffOtto(filters = {}) {
  const root = $("#staffBody");
  const active = () => root.isConnected && !$("#view-staff").hidden && S.staffTab === "otto";
  const utc = value => value == null ? "—" : aviation.stamp(value) + " UTC";
  root.innerHTML = '<p role="status">Loading Otto flights…</p>';
  let data;
  try { data = await api(OTTO_API + "?" + new URLSearchParams(filters)); }
  catch (error) { if (active()) root.textContent = error.message; return; }
  if (!active()) return;
  const post = (url, body) => api(url, {method: "POST", headers: {"Content-Type": "application/json", "X-Otto-Confirmation": data.confirmation}, body});
  const eta = f => f.arrived_at || f.status === "Cancelled" ? "" :
    " · " + Math.max(0, Math.ceil((f.in_at - data.now) / 60)) + " min to arrival";
  const dollars = n => n == null ? "—" : new Intl.NumberFormat("en-US", {style:"currency", currency:"USD", maximumFractionDigits:0}).format(n);
  const network = data.network === "soc" ? "Dated SOC" : "Legacy scheduled";
  root.innerHTML = `<section class="panel"><div class="staff-page-bar"><h2>Otto Cargo Flights</h2>
    <button class="btn ghost small" data-refresh>Refresh</button></div>
    <p>${esc(network)} · ${data.count} of ${data.config.maximum} committed · Dispatch ${data.config.enabled ? "enabled" : "disabled"}</p>
    <p role="status" data-feedback></p>
    ${data.can_dispatch && data.config.enabled ? `<form data-search class="row">
      <label class="field">Flight or airport <input name="query" maxlength="40"></label>
      <button class="btn">Find scheduled flights</button></form><div data-work></div>` : ""}
    <form class="row" data-filters>
      <label class="field">Status <select name="status">
        <option value="">All statuses</option>
        ${["Committed", "Enroute", "Settling", "Completed", "Cancelled"].map(status =>
          `<option ${filters.status === status ? "selected" : ""}>${status}</option>`).join("")}
      </select></label>
      <label class="field">Origin <input name="dep" maxlength="4" value="${esc(filters.dep || "")}"></label>
      <label class="field">Destination <input name="arr" maxlength="4" value="${esc(filters.arr || "")}"></label>
      <label class="field">Tail or type <input name="aircraft" maxlength="24" value="${esc(filters.aircraft || "")}"></label>
      <button class="btn ghost">Filter flights</button>
    </form>
    <div class="table-wrap"><table class="staff-table"><thead><tr><th>Flight</th><th>Aircraft and load</th>
    <th>Departure / Arrival</th><th>Status</th><th>Revenue / Expense</th><th>Staff</th></tr></thead>
    <tbody>${data.flights.map((f, i) => `<tr><td>${esc(f.flight_number)} · ${esc(f.dep)} → ${esc(f.arr)}
      <small>${f.network === "soc" ? "SOC" : "Legacy"} · ${esc(f.source_id)}</small></td>
      <td>${esc(f.registration)} · ${esc(f.aircraft)} · ${f.payload_lbs.toLocaleString()} lb</td>
      <td>${utc(f.departed_at ?? f.out_at)} / ${utc(f.arrived_at ?? f.in_at)}</td>
      <td>${esc(f.status)}${eta(f)}${f.issue ? ` <small>${esc(f.issue)}</small>` : ""}
      ${data.can_dispatch && f.status === "Committed" && data.now < f.out_at ? `<button class="btn ghost small" data-flight="${i}" data-action="cancel">Cancel</button>` : ""}
      ${data.can_dispatch && f.issue ? `<button class="btn ghost small" data-flight="${i}" data-action="retry">Retry</button>` : ""}</td>
      <td>${dollars(f.revenue)} / ${dollars(f.cost)}</td><td>${esc(f.actor)} <button class="btn ghost small" data-details="${i}">Details</button></td></tr>`).join("") ||
    '<tr><td colspan="6">No Otto flights have been released.</td></tr>'}</tbody></table></div>
    <dialog data-recovery></dialog></section>`;

  const feedback = root.querySelector("[data-feedback]");
  root.querySelector("[data-refresh]").onclick = () => staffOtto(filters);
  root.querySelector("[data-filters]").onsubmit = event => {
    event.preventDefault();
    staffOtto(Object.fromEntries(new FormData(event.currentTarget)));
  };
  root.querySelectorAll("[data-details]").forEach(button => {
    button.onclick = async () => {
      const flight = data.flights[Number(button.dataset.details)];
      try {
        const record = await api(OTTO_API + "/" + encodeURIComponent(flight.id));
        if (!active()) return;
        const dialog = root.querySelector("[data-recovery]");
        const release = record.release;
        dialog.innerHTML = `<h3>${esc(flight.flight_number)} · ${esc(flight.status)}</h3>
          <p>Release ${esc(record.id)} · estimated revenue ${dollars(release.revenue)} · expense ${dollars(release.cost)}</p>
          <ul>${release.shipments.map(item => `<li>${esc(item.awb)} · ${esc(item.contents)} · ${item.weight_lbs.toLocaleString()} lb</li>`).join("")}</ul>
          <ul>${record.events.map(item => `<li>${utc(item.occurred_at)} · ${esc(item.event)}${item.actor ? " · " + esc(item.actor) : ""}</li>`).join("")}</ul>
          <button type="button" class="btn ghost">Close</button>`;
        dialog.querySelector("button").onclick = () => dialog.close();
        dialog.showModal();
      } catch (error) { if (active()) feedback.textContent = error.message; }
    };
  });
  root.querySelectorAll("[data-action]").forEach(button => {
    button.onclick = () => {
      const dialog = root.querySelector("[data-recovery]");
      const action = button.dataset.action;
      const flight = data.flights[Number(button.dataset.flight)];
      dialog.innerHTML = `<form><h3>${action === "cancel" ? "Cancel Otto release" : "Retry Otto transition"}</h3>
        <p>${esc(flight.flight_number)} · ${esc(flight.registration)}</p>
        <label class="field">Reason <input name="reason" maxlength="240" required></label>
        <p role="status"></p>
        <button class="btn">Confirm</button> <button class="btn ghost" type="button" data-close>Close</button></form>`;
      dialog.querySelector("[data-close]").onclick = () => dialog.close();
      dialog.querySelector("form").onsubmit = async event => {
        event.preventDefault();
        event.submitter.disabled = true;
        try {
          await post(OTTO_API + "/" + encodeURIComponent(flight.id) + "/recovery",
                     {action, reason: event.currentTarget.elements.reason.value});
          dialog.close();
          if (active()) staffOtto(filters);
        } catch (error) { dialog.querySelector("[role=status]").textContent = error.message; }
        finally { event.submitter.disabled = false; }
      };
      dialog.showModal();
    };
  });
  const search = root.querySelector("[data-search]");
  if (!search) return;
  const work = root.querySelector("[data-work]");
  let session = 0;
  async function find() {
    const run = ++session;
    feedback.textContent = "";
    try {
      const results = await api(OTTO_API + "/schedules?" + new URLSearchParams({q: search.elements.query.value}));
      if (!active() || run !== session) return;
      work.innerHTML = results.schedules.length ? `<ul>${results.schedules.map((f, i) => `<li>
        ${esc(f.flight)} · ${esc(f.dep)} → ${esc(f.arr)} ${f.out ? "· " + utc(f.out) : ""}
        <button class="btn ghost small" data-source="${i}">Dispatch with Otto</button></li>`).join("")}</ul>`
        : '<p>No eligible departures match that search.</p>';
      work.querySelectorAll("[data-source]").forEach(button => {
        button.onclick = () => details(results.schedules[Number(button.dataset.source)], results.network);
      });
    } catch (error) { if (active() && run === session) feedback.textContent = error.message; }
  }
  async function details(source, selectedNetwork) {
    const run = ++session;
    const spec = {network: selectedNetwork, source_id: source.id};
    try {
      const choices = await api(OTTO_API + "/options?" + new URLSearchParams(spec));
      if (!active() || run !== session) return;
      work.innerHTML = `<form data-dispatch class="panel"><h3>${esc(choices.flight)} · ${esc(source.dep)} → ${esc(source.arr)}</h3>
        ${choices.scheduled_out ? `<p>Published departure ${utc(choices.scheduled_out)} · arrival ${utc(choices.scheduled_in)}</p>`
          : '<label class="field">Future departure UTC (leave empty for immediate) <input name="departure" type="datetime-local"></label>'}
        <label class="field">Aircraft <select name="registration" required>${choices.aircraft.map(f =>
          `<option value="${esc(f.reg)}">${esc(f.reg)} · ${esc(f.type)}${f.fuel == null ? "" : " · " + Math.round(f.fuel) + " lb fuel"}</option>`).join("")}</select></label>
        <fieldset><legend>Cargo Transfer</legend>${choices.cargo.map(item => `<label class="field">
          <input type="checkbox" name="cargo" value="${esc(item.id)}">
          ${esc(item.awb)} · ${esc(item.commodity)} · ${item.gross_weight_lbs.toLocaleString()} lb · ${esc(item.destination)}
          ${item.truck ? " · Road onward" : ""}</label>`).join("") || "<p>No eligible freight at this station.</p>"}</fieldset>
        <button class="btn" ${!choices.aircraft.length || !choices.cargo.length ? "disabled" : ""}>Review release</button>
        <div data-review></div></form>`;
      const form = work.querySelector("form");
      const review = form.querySelector("[data-review]");
      form.onchange = () => { review.replaceChildren(); ++session; };
      form.onsubmit = async event => {
        event.preventDefault();
        const attempt = ++session;
        const formData = new FormData(form);
        const departure = formData.get("departure");
        const input = {...spec, departure: departure ? departure + "Z" : null,
                       registration: formData.get("registration"), cargo_ids: formData.getAll("cargo")};
        try {
          const result = await post(OTTO_API + "/dispatch", {...input, action:"preview"});
          if (!active() || attempt !== session) return;
          review.innerHTML = `<p>${result.payload_lbs.toLocaleString()} lb selected of ${result.room_lbs.toLocaleString()} lb permitted ·
            ${result.block_min} min · ${result.fuel.block.toLocaleString()} lb block fuel</p>
            <p>Estimated revenue ${dollars(result.revenue)} · expense ${dollars(result.cost)} · contribution ${dollars(result.profit)}</p>
            <button class="btn" type="button">Confirm Otto dispatch</button><p role="status"></p>`;
          const requestKey = crypto.randomUUID();
          const confirm = review.querySelector("button");
          confirm.onclick = async () => {
            confirm.disabled = true;
            try {
              await post(OTTO_API + "/dispatch", {...input, action:"commit", review:result.review, request_key:requestKey});
              if (active() && attempt === session) staffOtto(filters);
            } catch (error) { if (confirm.isConnected) review.querySelector("[role=status]").textContent = error.message; }
            finally { confirm.disabled = false; }
          };
        } catch (error) { if (active() && attempt === session) review.textContent = error.message; }
      };
    } catch (error) { if (active() && run === session) feedback.textContent = error.message; }
  }
  search.onsubmit = event => { event.preventDefault(); find(); };
}
