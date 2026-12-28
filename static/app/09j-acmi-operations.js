/* Staff-only operational preparation within the ACMI contract inspector. */
function acmiOperationalWorkspace({dialog, modal, post, inspect, report, can, pager}) {
  const button = acmiButton;
  const link = (action, label, id) => `<button type="button" class="btn ghost small" data-acmi-action="op-${action}"
    data-op-id="${esc(id)}">${esc(label)}</button>`;
  const date = () => new Date().toISOString().slice(0, 10);
  const label = kind => kind === "positioning" ? "Positioning" : acmiServices[kind]?.[0] || kind;
  const status = row => row.successor ? "Superseded" : row.withdrawn ? "Withdrawn" : row.approved ? "Approved preparation" : "Proposal";
  const field = (title, name, type, val = "", attrs = "") =>
    `<label>${title}<input name="${name}" type="${type}" value="${esc(val ?? "")}" ${attrs}></label>`;
  const select = (title, name, values, val, attrs = "") =>
    `<label>${title}<select name="${name}" ${attrs}>${acmiOptions(values, val)}</select></label>`;
  const reason = '<label>Administrative reason <textarea name="reason" maxlength="500" required></textarea></label>';
  const confirmation = title => `<label class="acmi-check"><input type="checkbox" name="confirmed" required> ${title}</label>`;
  let current;

  function summary(result) {
    const c = result.coverage;
    const counts = c.routes ? `<ul>${c.routes.map(r => `<li><b>${esc(r.route_id)}</b> · ${r.authorized} authorized ·
      ${r.existing} previously prepared · ${r.proposed} proposed · ${r.remaining} unallocated</li>`).join("")}</ul>
      <p>${acmiBlock(c.minutes)} indicative planned block time</p>`
      : c.required !== undefined ? `<p>${c.prepared} of ${c.required} ${esc(acmiUnits[c.unit])} obligations
          · ${c.sectors} constituent sectors · ${c.unallocated} unallocated</p>
          <p>${esc(c.period_start)} to ${esc(c.period_end)} (exclusive)${c.partial ? " · Partial period" : ""}</p>
          ${c.partial_reason ? `<p>${esc(c.partial_reason)}</p>` : ""}
          ${c.preferred_window ? `<p>Advisory UTC window · ${esc(c.preferred_window.join("–"))}</p>` : ""}`
        : `<p>${c.positioning ? "One positioning requirement" : "One customer-requested assignment"}</p>`;
    return `<section><h3>Commercial coverage</h3>${counts}
      ${result.warnings.length ? `<h4>Planning warnings</h4><ul>${result.warnings.map(w => `<li>${esc(w)}</li>`).join("")}</ul>` : ""}
      <details><summary>Ordered sectors (${result.rows.length})</summary><div class="table-wrap"><table class="staff-table">
        <thead><tr><th>Number</th><th>Route</th><th>UTC departure or window</th><th>Aircraft types</th><th>Identity</th></tr></thead>
        <tbody>${result.rows.map(r => `<tr><td>${esc(r.number ? r.namespace + r.number : "—")}</td>
          <td>${r.fulfillment ? `Trip ${r.fulfillment}, leg ${r.ordinal} · ` : ""}${esc(r.origin)} → ${esc(r.destination)}</td>
          <td>${acmiUtc(r.dep)}${r.service ? "" : " to " + acmiUtc(r.arr)}</td>
          <td>${esc(r.types.join(", "))}</td><td><small>${esc(r.id)}</small></td></tr>`).join("")}</tbody></table></div></details>
      ${result.revisions.filter(r => r.id).map(r => link("soc", "Open SOC draft " + r.name, r.id)).join(" ")}</section>`;
  }

  function numberForm(row, action, id) {
    const item = row.operational_planning.blocks.find(b => b.id === id) || {};
    const verb = {allocate: "Allocate", amend: "Amend", release: "Release"}[action];
    modal(verb + " number block", `<p class="acmi-brand">${acmiLogo(row.customer.logo_url)} ${esc(row.customer.name)} · ${esc(row.proposal.name)}</p><form class="acmi-grid" data-acmi-operational>
      ${action === "release" ? `<p>${esc(item.namespace)}${item.first}–${esc(item.namespace)}${item.last}</p>`
        : field("Operating namespace", "namespace", "text", item.namespace || row.customer.number_namespace || "PAC", "required maxlength=8") +
          field("First number", "first", "number", item.first || row.customer.number_start, "required min=1 max=999999") +
          field("Last number", "last", "number", item.last, "required min=1 max=999999") +
          select("Number parity", "parity", [["any","Any"],["odd","Odd"],["even","Even"]], item.parity || "any") +
          field("Requested usable numbers", "capacity", "number", 1, "min=1 max=500") +
          (action === "allocate" ? button("op-suggest", "Find available blocks") : "")}
      <div class="acmi-aircraft-picker" data-op-suggestions></div>
      <div data-op-preview></div>${reason}${confirmation("Confirm number allocation decision")}</form>`,
      button("op-validate", "Review number block") + button("op-submit", verb + " number block", true) + button("back", "Cancel"));
    current = {id: row.id, suffix: "/numbers", form: dialog.querySelector("[data-acmi-operational]"),
      input(fields) {
        const payload = {operation: action};
        if (id) payload.block_id = id;
        if (action !== "release") Object.assign(payload, {namespace: fields.get("namespace"),
          first: Number(fields.get("first")), last: Number(fields.get("last")), parity: fields.get("parity")});
        return payload;
      }};
    connect();
  }

  function planForm(row, kind, prior, template = false) {
    const p = row.proposal;
    const plan = row.operational_planning;
    const tier = p.tiers.find(t => t.ordinal === p.current_tier);
    const matching = plan.detail?.id === prior ? plan.detail : null;
    const base = {...matching?.input};
    if (template && matching) {
      const next = new Date(matching.window_end * 1000).toISOString().slice(0,10);
      base.start = [date(), next].sort().at(-1);
      const contractLast = new Date((p.ends_at - 1) * 1000).toISOString().slice(0,10);
      const span = Math.min(29, Math.max(0, Math.ceil((matching.window_end - matching.window_start) / 86400) - 1));
      const nextEnd = new Date(Date.parse(base.start + "T00:00:00Z") + span * 86400000).toISOString().slice(0,10);
      base.end = [contractLast, nextEnd].sort()[0];
      base.partial_confirmed = false;
      delete base.partial_reason;
      delete base.count;
    }
    const start = base.start || [date(), new Date(p.starts_at * 1000).toISOString().slice(0,10)].sort().at(-1);
    const blocks = plan.blocks;
    const namespace = [...new Set(blocks.map(b => b.namespace))];
    const currentAircraft = row.aircraft_commitments.current || [];
    const preferred = kind === "fixed_timetable" && currentAircraft.length
      ? select("Preferred committed airframe", "preferred_asset", [["","No preferred aircraft"], ...currentAircraft.map(a =>
          [a.asset_id, `${a.aircraft?.reg || a.registration} · ${a.aircraft?.location || "Unknown"}`])], base.preferred_asset) : "";
    let model;
    if (kind === "fixed_timetable") model = `<fieldset class="acmi-aircraft-picker"><legend>Contract-linked SOC drafts</legend>
      ${plan.drafts.filter(d => d.model === "advanced").map(d => `<label class="acmi-check"><input type="checkbox" name="services" value="${esc(d.id)}"
        ${base.services?.some(s => s.id === d.id) ? "checked" : ""}> ${esc(d.name)} · revision ${d.version}</label>`).join("")
        || '<p>Save a contract-linked draft in SOC before preparing sectors.</p>'}
      ${plan.drafts.filter(d => d.model === "basic").map(d => `<p>${esc(d.name)} · Basic is incompatible with Fixed Timetable.</p>`).join("")}
      ${plan.drafts.some(d => d.model === "advanced") ? '<label class="acmi-check"><input type="checkbox" name="all_services"> Select all Advanced drafts</label>' : ""}
      ${link("soc", "Open Scheduled Operations Center", "")}
      ${hasRoleGrant("schedules.flights.create") ? link("seed-soc", "Prepare Advanced SOC draft", "") : ""}</fieldset>${preferred}
      ${field("Advisory SOC rotation ID (optional)", "rotation_id", "text", base.rotation_id, "maxlength=40")}`;
    else if (kind === "flexible_frequency") model = select("Commitment", "commitment_id",
      tier.commitments.map(c => [c.commitment_id, `${acmiUnits[c.unit]} · ${c.required_count} per ${acmiPeriods[c.period]}`]), base.commitment_id)
      + '<div class="acmi-aircraft-picker" data-op-flex></div>'
      + confirmation("Approve an explicit count for a partial period").replace('name="confirmed" required', 'name="partial_confirmed"')
      + field("Partial-period count", "count", "number", base.count, "min=1")
      + field("Partial-period reason", "partial_reason", "text", base.partial_reason, "maxlength=500")
      + field("Advisory UTC window opens", "preferred_from", "time", base.preferred_from)
      + field("Advisory UTC window closes", "preferred_to", "time", base.preferred_to);
    else if (kind === "positioning") model = select("Committed aircraft", "assignment_id",
      currentAircraft.filter(a => a.aircraft?.positioning).map(a => [a.id, `${a.aircraft.reg} · ${a.aircraft.location} → ${p.base}`]),
      base.assignment_id, "required") + field("Positioning purpose", "purpose", "text", base.purpose, "required maxlength=500");
    else model = select("Authorized route", "route_id", tier.routes.map(r => {
      const route = p.routes.find(k => k.route_id === r.route_id);
      return [r.route_id, `${route.origin} → ${route.destination}`];
    }), base.route_id) + select("Operating namespace", "namespace", namespace.map(n => [n,n]), base.namespace, "required")
      + field("Flight number", "number", "number", base.number, 'required min=1 max=999999 list="acmi-number-suggestions"')
      + field("Estimated block minutes (optional)", "minutes", "number", base.minutes, "min=1 max=1440")
      + field("Customer request reference (optional)", "customer_request", "text", base.customer_request, "maxlength=100")
      + field("Operational notes (optional)", "notes", "text", base.notes, "maxlength=500")
      + select("Advanced one-time SOC draft (optional)", "one_time", [["", "No timed SOC association"],
        ...plan.drafts.filter(d => d.model === "advanced").map(d => [d.id,d.name])], base.services?.[0]?.id);
    modal(kind === "positioning" ? "Plan positioning" : "Prepare " + label(kind), `<p class="acmi-brand">${acmiLogo(row.customer.logo_url)} <b>${esc(p.name)}</b> · Tier ${p.current_tier}</p>
      <form class="acmi-grid" data-acmi-operational>
        ${field(kind === "flexible_frequency" ? "Date in operating period (UTC)" : "First operating date (UTC)",
                "start","date",start,"required")}
        ${kind === "flexible_frequency" ? "" : field("Last operating date (UTC)", "end", "date", base.end || start, "required")}
        ${model}
        <datalist id="acmi-number-suggestions">${[...new Set(blocks.flatMap(b => b.suggestions))].map(n => `<option value="${n}"></option>`).join("")}</datalist>
        <div class="acmi-aircraft-picker" data-op-preview></div>${reason}${confirmation("Confirm preparation and operational assumptions")}
      </form>`, button("op-validate", "Preview operational plan") + button("op-submit", "Prepare plan", true) + button("back", "Cancel"));
    const form = dialog.querySelector("[data-acmi-operational]");
    if (form.elements.all_services) form.elements.all_services.onchange = event => {
      form.querySelectorAll('[name="services"]').forEach(option => { option.checked = event.target.checked; });
    };
    if (kind === "flexible_frequency") {
      const update = () => {
        const c = tier.commitments.find(item => item.commitment_id === form.elements.commitment_id.value);
        form.querySelector("[data-op-flex]").innerHTML = `<fieldset><legend>Ordered sector numbers</legend><div class="acmi-grid">
          ${c.route_ids.map((key, i) => {
            const r = p.routes.find(x => x.route_id === key);
            return `<p>Sector ${i+1} · ${esc(r.origin)} → ${esc(r.destination)}</p>` +
              select("Namespace " + (i+1), "ns", namespace.map(n => [n,n]), base.numbers?.[i]?.namespace, "required") +
              field("Flight number " + (i+1), "number", "number", base.numbers?.[i]?.number, 'required min=1 max=999999 list="acmi-number-suggestions"') +
              select("Basic SOC route " + (i+1) + " (optional)", "basic_route", [["", "No linked route"],
                ...plan.drafts.filter(d => d.model === "basic").map(d => [d.id,d.name])], base.services?.[i]?.id);
          }).join("")}</div></fieldset>`;
      };
      update();
      form.elements.commitment_id.onchange = update;
    }
    current = {id:row.id, suffix:"/operations", form, request_key:acmiKey("plan"), input(fields) {
      const proposal = {kind, start:fields.get("start")};
      if (prior && !template) proposal.supersedes = prior;
      for (const key of ["end","preferred_asset","rotation_id","commitment_id","partial_reason","route_id",
        "customer_request","notes","assignment_id","purpose","namespace","preferred_from","preferred_to"]) {
        if (fields.get(key)) proposal[key] = fields.get(key);
      }
      for (const key of ["minutes","count"]) if (fields.get(key)) proposal[key] = Number(fields.get(key));
      if (kind === "fixed_timetable") proposal.services = fields.getAll("services").map(id => ({id,version:plan.drafts.find(d => d.id === id).version}));
      if (kind === "flexible_frequency") {
        proposal.numbers = fields.getAll("ns").map((value,i) => ({namespace:value,number:Number(fields.getAll("number")[i])}));
        proposal.partial_confirmed = fields.get("partial_confirmed") === "on";
      }
      if (kind === "on_demand") proposal.number = Number(fields.get("number"));
      const linked = kind === "flexible_frequency" ? fields.getAll("basic_route") : [fields.get("one_time")];
      if (linked.some(Boolean)) {
        if (!linked.every(Boolean)) throw new Error("Select a Basic route for every sector or clear all associations.");
        proposal.services = linked.map(id => ({id,version:plan.drafts.find(d => d.id === id).version}));
      }
      return {proposal, request_key:current.request_key};
    }};
    connect();
  }

  function connect() {
    const submit = dialog.querySelector('[data-acmi-action="op-submit"]');
    submit.disabled = true;
    current.form.onsubmit = event => event.preventDefault();
    current.form.oninput = event => {
      if (["reason","confirmed"].includes(event.target.name)) return;
      current.token = null;
      submit.disabled = true;
      current.form.querySelector("[data-op-preview]").replaceChildren();
    };
  }

  function section(row, page) {
    const plan = row.operational_planning;
    if (!plan) return "";
    const view = plan.detail;
    const p = row.proposal;
    return `<section><h3>Operational Planning</h3>
      <p>${acmiLogo(row.customer.logo_url)} ${esc(row.customer.name)} · ${esc(acmiService(p))} · ${esc(acmiFleet(p))} · Tier ${p.current_tier}</p>
      <div class="acmi-actions">${can("operations.prepare") ? button("op-new", "Prepare operational plan", true) : ""}
        ${can("operations.prepare") && p.aircraft_commitment === "dedicated" ? button("op-position", "Plan positioning") : ""}
        ${can("numbers.manage") ? button("op-allocate", "Allocate number block") : ""}
        ${hasRoleGrant("schedules.flights.view") ? link("soc", "Open Scheduled Operations Center", "") : ""}</div>
      <h4>Flight-number blocks</h4>
      ${plan.blocks.length ? `<ul class="acmi-route-list">${plan.blocks.map(b => `<li><b>${esc(b.namespace)}${b.first}–${esc(b.namespace)}${b.last}</b>
        · ${esc(b.parity)} parity · ${b.remaining} unused ${b.used.length ? `· Referenced ${b.used.join(", ")}` : ""}
        ${can("numbers.manage") && !b.used.length ? link("amend", "Amend block", b.id) + link("release", "Release block", b.id) : ""}</li>`).join("")}</ul>` : "<p>No allocated blocks.</p>"}
      ${plan.plans.length ? `<h4>Plan history</h4><ul class="acmi-route-list">${plan.plans.map(a => `<li>
        <b>${esc(label(a.kind))}</b> · ${status(a)} · ${acmiUtc(a.created)} · Tier ${a.tier}
        ${a.needs_review && !a.successor ? " · Commercial changes require review" : ""}
        ${link("inspect", "Inspect plan", a.id)} </li>`).join("")}</ul>` : "<p>No operational plans prepared.</p>"}
      <div class="acmi-paging">${pager(page, plan.more, "op-history")}</div>
      ${view ? `<section data-op-detail><h4>${esc(label(view.kind))}</h4>
        <p>${view.withdrawal ? "Withdrawn" : view.approval ? "Approved preparation · " + staffPilotLink(view.approval.actor, {at:view.approval.approved}) : "Proposal · Awaiting approval"}
        · Terms version ${view.terms_version} · Tier ${view.tier} · ${esc(view.reason)}</p>
        ${summary(view.result)}
        <div class="acmi-actions">${can("operations.prepare") && !view.withdrawal ? link("revise", "Revise plan", view.id) : ""}
          ${can("operations.prepare") && view.approval && ["fixed_timetable", "flexible_frequency"].includes(view.kind) ?
            link("template", view.kind === "fixed_timetable" ? "Extend rolling window" : "Use for next period", view.id) : ""}
          ${can("operations.approve") && !view.approval && !view.withdrawal ? link("approve", "Approve operational plan", view.id) : ""}
          ${can("operations.approve") && !view.withdrawal ? link("withdraw", "Withdraw preparation", view.id) : ""}</div>
      </section>` : ""}</section>`;
  }

  async function action(name, row, id) {
    const plan = row.operational_planning;
    if (name === "soc" || name === "seed-soc") {
      if (name === "seed-soc") {
        const p = row.proposal, tier = p.tiers.find(t => t.ordinal === p.current_tier);
        const route = p.routes.find(r => r.route_id === tier.routes[0]?.route_id);
        S.pendingAcmiSocSeed = {name:p.name, contract:row.id, customer:row.customer,
          route, types:p.eligible_types, first:Math.max(p.starts_at * 1000, Date.now()),
          days:tier.routes[0]?.operating_days, block:plan.blocks.find(b => b.suggestions.length)};
      }
      S.pendingAcmiSoc = id || null;
      if (S.me?.staff) show("staff/schedules");
      else show("operations");
      return;
    }
    if (name === "inspect" || name.startsWith("history-")) {
      const page = name.startsWith("history-") ? dialog.acmiOperationsPage + (name.endsWith("next") ? 1 : -1) : dialog.acmiOperationsPage;
      await inspect(row.id, "", 1, 1, page, name === "inspect" ? id : "");
      dialog.querySelector("[data-op-detail]")?.scrollIntoView({block:"start"});
      return;
    }
    if (["allocate","amend","release"].includes(name)) return numberForm(row, name, id);
    if (["new","position","revise","template"].includes(name)) {
      const fromPrior = ["revise","template"].includes(name);
      const kind = name === "position" ? "positioning" : fromPrior ? plan.detail.kind : row.proposal.service_model;
      return planForm(row, kind, fromPrior ? id : null, name === "template");
    }
    if (name === "approve" || name === "withdraw") {
      modal(name === "withdraw" ? "Withdraw preparation" : "Approve operational plan", `<p>${esc(row.proposal.name)} · ${esc(label(plan.detail.kind))}</p>
        <form class="acmi-grid" data-acmi-operational>${reason}${confirmation("Confirm staff-only prepared status")}</form>`,
        button("op-confirm", name === "withdraw" ? "Withdraw preparation" : "Approve preparation", true) + button("back", "Cancel"));
      current = {id, decision:name, form:dialog.querySelector("[data-acmi-operational]")};
      return;
    }
    const fields = new FormData(current.form);
    const path = "/contracts/" + encodeURIComponent(row.id);
    const confirmed = fields.get("confirmed") === "on";
    if (name === "confirm") {
      if (!current.form.reportValidity()) return;
      const saved = await post(path + "/operations/" + current.decision,
        {id:current.id, revision:row.revision, confirmed, reason:fields.get("reason")});
      await inspect(row.id, "", 1, 1, 1, saved.id);
      report(current.decision === "approve" ? "Operational preparation approved." : "Operational preparation withdrawn.");
      return;
    }
    if (name === "suggest") {
      const result = await post(path + "/numbers", {operation:"suggest", action:"validate", revision:row.revision,
        namespace:fields.get("namespace"), first:Number(fields.get("first")) || undefined,
        parity:fields.get("parity"), capacity:Number(fields.get("capacity"))});
      const format = r => `${esc(result.namespace)}${r.first}–${r.last}`;
      const host = current.form.querySelector("[data-op-suggestions]");
      host.innerHTML = `<p>Available in searched ranges</p>
        ${result.available.map((r,i) => `<button type="button" class="btn ghost small" data-pick-block="${i}">
          ${format(r)} · ${r.capacity} usable</button>`).join("") || "<p>No matching block found.</p>"}
        <p>Allocated · ${result.allocated.map(format).join(", ") || "None"}</p>
        <p>Reserved by SOC policy · ${result.reserved.map(format).join(", ") || "None"}</p>`;
      host.querySelectorAll("[data-pick-block]").forEach(button => button.onclick = () => {
        const block = result.available[Number(button.dataset.pickBlock)];
        current.form.elements.first.value = block.first;
        current.form.elements.last.value = block.last;
        current.form.elements.first.dispatchEvent(new Event("input", {bubbles:true}));
      });
      return;
    }
    const input = current.input(fields);
    if (name === "validate") {
      const result = await post(path + current.suffix, {...input, revision:row.revision, action:"validate"});
      current.token = result.token;
      current.form.querySelector("[data-op-preview]").innerHTML = result.result
        ? summary(result.result) : '<p>Number-block decision validated. Confirm to save.</p>';
      dialog.querySelector('[data-acmi-action="op-submit"]').disabled = false;
      report("Preview validated.");
    } else if (name === "submit" && current.token && current.form.reportValidity()) {
      const saved = await post(path + current.suffix, {...input, revision:row.revision, token:current.token,
        action:current.suffix === "/operations" ? "prepare" : "apply", confirmed, reason:fields.get("reason")});
      await inspect(row.id, "", 1, 1, 1, current.suffix === "/operations" ? saved.id : "");
      report("Preparation saved.");
    }
  }
  return {section, action};
}
