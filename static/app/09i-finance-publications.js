/* CEO review and approval. Browsing the public site never uses this API. */
const PAC_PUBLICATION_API = "/api/staff/finance/publications";

async function financePublications(host, active) {
  host.innerHTML = '<div data-ir-publications></div>';
  const desk = host.firstElementChild;
  const open = () => active() && desk.isConnected;
  let index, current, period = "", busy = false;
  const now = new Date(), year = now.getUTCFullYear(), quarter = Math.floor(now.getUTCMonth() / 3) + 1;
  const quarters = [], years = [];
  for (let y = year; y >= 2000; y--) {
    if (y < year) years.push([String(y), String(y)]);
    for (let q = 4; q >= 1; q--) if (y < year || q < quarter) quarters.push([`${y}-Q${q}`, `${y} Q${q}`]);
  }
  const planned = () => index?.publications[period];
  const reportTitle = key => key.replace("-Q", " Q");

  function layout() {
    desk.innerHTML = `<section class="finance-panel"><h3>Choose a completed period</h3>
      <p class="finance-caption">Published editions appear on the public Investor Relations site.</p>
      <form data-ir-period class="finance-inputs">
        <label>Report type<select name="type"><option value="quarter">Quarterly earnings</option><option value="year">Annual earnings</option></select></label>
        <label>Fiscal period<select name="key"></select></label>
        <button class="finance-button finance-secondary" type="submit">Open period</button>
        <a class="finance-button finance-secondary" href="/investor-relations/" target="_blank" rel="noopener">Investor Relations ↗</a>
      </form></section>
      <div data-ir-message role="status" aria-live="polite"></div><div data-ir-editor></div><div data-ir-history></div>`;
    const form = desk.querySelector("[data-ir-period]");
    if (period && !period.includes("-Q")) form.elements.type.value = "year";
    const options = () => {
      form.elements.key.innerHTML = (form.elements.type.value === "year" ? years : quarters).map(([key, name]) =>
        `<option value="${key}"${key === period ? " selected" : ""}>${esc(name)}</option>`).join("");
    };
    options();
    form.elements.type.onchange = options;
    form.onsubmit = event => {
      event.preventDefault();
      run(async () => { period = form.elements.key.value; await loadPeriod(); });
    };
    drawHistory(index.history, index.cursor);
    if (period && current) drawPeriod();
  }

  function message(text, kind = "loading") {
    const slot = desk.querySelector("[data-ir-message]");
    if (slot) slot.innerHTML = text ? financeState(text, kind) : "";
    else desk.innerHTML = financeState(text, kind);
  }

  async function run(action) {
    if (busy) return;
    busy = true;
    message("Working…");
    const controls = [...desk.querySelectorAll("button:not(:disabled)")];
    controls.forEach(control => { control.disabled = true; });
    try {
      await action();
      if (open()) message("");
    } catch (error) {
      if (open()) message(error.message, "error");
    } finally {
      controls.forEach(control => { control.disabled = false; });
      busy = false;
    }
  }

  async function refresh() {
    const data = await api(PAC_PUBLICATION_API, {cache: "no-store"});
    if (!open()) return;
    index = data;
    layout();
  }

  async function loadPeriod() {
    current = await api(PAC_PUBLICATION_API + "/" + encodeURIComponent(period), {cache: "no-store"});
    if (open()) drawPeriod();
  }

  function drawHistory(rows, next) {
    const body = desk.querySelector("[data-ir-history]");
    body.innerHTML = financeTable("Publication history", rows.map(
      row => ({...row, at: financeDateTime(row.at), fiscal_period: reportTitle(row.key)})),
      ["at", "fiscal_period", "revision", "action", "actor", "reason"], "Inspect", {labels: {at: "Changed (UTC)"}});
    body.querySelectorAll("[data-fin-detail]").forEach(button => {
      const event = rows[Number(button.dataset.finDetail)];
      if (!event.artifact) { button.hidden = true; return; }
      button.onclick = () => run(async () => {
        const {report} = await api(PAC_PUBLICATION_API + "/" + encodeURIComponent(event.key) +
          "?revision=" + encodeURIComponent(event.id), {cache: "no-store"});
        if (open()) {
          body.querySelector("[data-ir-edition]")?.remove();
          body.insertAdjacentHTML("beforeend", `<div data-ir-edition>${projection(report,
            `Recorded edition ${event.revision} · ${reportTitle(event.key)}`)}</div>`);
        }
      });
    });
    if (next) {
      body.insertAdjacentHTML("beforeend", '<button type="button" class="finance-button finance-secondary" data-ir-older>Older history</button>');
      body.querySelector("[data-ir-older]").onclick = () => run(async () => {
        const data = await api(PAC_PUBLICATION_API + "?cursor=" + encodeURIComponent(next), {cache: "no-store"});
        if (open()) drawHistory(data.history, data.cursor);
      });
    }
  }

  function projection(report, heading) {
    return financeTable(heading, Object.entries(report.metrics).map(([key, value]) => ({
      metric: index.metrics[key][0], value: Array.isArray(value) ? value.join(", ") :
        (key === "destinations" || key === "aircraft_operated" ? financeDisplay("flights", value) :
         key === "service_completion" ? financeDisplay("completion", value) : financeDisplay(key, value))
    })), ["metric", "value"], "", {rowHead: true})
      + (report.commentary ? `<p class="finance-caption ir-comment">${esc(report.commentary)}</p>` : "");
  }

  async function change(body) {
    const target = PAC_PUBLICATION_API + "/" + encodeURIComponent(period);
    const result = await api(target, {method: "POST", body, cache: "no-store",
      headers: {"Content-Type": "application/json", "X-PAC-Publication": index.csrf}});
    if (!open()) return;
    if (result.draft) { current.draft = result.draft; drawPeriod(); return; }
    await refresh();
    await loadPeriod();
  }

  function drawPeriod() {
    const editor = desk.querySelector("[data-ir-editor]");
    const draft = current.draft, latest = planned(), revision = (latest?.revision || 0) + 1;
    const heading = reportTitle(period);
    editor.innerHTML = `<section class="finance-panel"><h3>${esc(heading)} · publication status</h3>
      <p class="finance-caption">${latest?.active ? "Published edition " + latest.revision : latest ? "Withdrawn" : "Unpublished"}</p>
      <button type="button" class="finance-button finance-primary" data-ir-generate>${draft ? "Regenerate from retained records" : latest ? "Generate a revised draft" : "Generate draft"}</button>
      ${latest?.active ? `<a class="finance-button finance-secondary" target="_blank" rel="noopener" href="/investor-relations/${period}">View public edition ↗</a>` : ""}
      </section>
      ${draft ? `<section class="finance-panel"><h3>Unpublished draft · edition ${draft.based_on + 1}</h3>
        <form data-ir-edit class="finance-scenario-form">
          <fieldset class="finance-pub-metrics"><legend>Public metrics</legend>${draft.eligible.map(key =>
            `<label><input type="checkbox" name="metric" value="${esc(key)}"${key in draft.report.metrics ? " checked" : ""}>
              ${esc(index.metrics[key][0])}</label>`).join("")}</fieldset>
          <label>Management commentary <textarea name="commentary" maxlength="4000" rows="4">${esc(draft.report.commentary)}</textarea></label>
          ${latest ? `<label>Correction explanation <textarea name="correction" maxlength="500" rows="2">${esc(draft.report.correction)}</textarea></label>` : ""}
          <div class="finance-toolbar-actions">
            <button type="submit" class="finance-button finance-secondary">Save draft</button>
            <a href="${PAC_PUBLICATION_API}/${period}?preview=1" target="_blank" rel="noopener" class="finance-button finance-secondary" data-ir-preview>Preview saved draft ↗</a>
            <button type="button" class="finance-button finance-primary" data-ir-publish>Publish edition ${revision}</button>
            <button type="button" class="finance-button finance-secondary" data-ir-delete>Delete draft</button>
          </div>
        </form></section>` : ""}
      ${current.published ? projection(current.published, "Current approved figures") +
        `<section class="finance-panel"><h3>Withdraw publication</h3><form data-ir-withdraw class="finance-scenario-form">
          <label>Withdrawal explanation <textarea name="reason" maxlength="500" required rows="2"></textarea></label>
          <button type="submit" class="finance-button finance-secondary">Withdraw from public archive</button>
        </form></section>` : ""}`;
    editor.querySelector("[data-ir-generate]").onclick = () => run(() => change({action: "generate", token: draft?.token || null}));
    const form = editor.querySelector("[data-ir-edit]");
    if (form) {
      const publish = form.querySelector("[data-ir-publish]");
      form.oninput = () => { publish.disabled = true; };
      form.onsubmit = event => {
        event.preventDefault();
        run(() => change({action: "edit", token: draft.token, metrics: new FormData(form).getAll("metric"),
          commentary: form.elements.commentary.value, correction: form.elements.correction?.value || ""}));
      };
      publish.onclick = () => {
        const names = Object.keys(draft.report.metrics).map(key => index.metrics[key][0]).join(", ");
        const action = latest ? "Replace the published edition with" : "Publish";
        if (window.confirm(`${action} ${heading}, edition ${revision}?\n\nPublic fields: ${names}`))
          run(() => change({action: "publish", token: draft.token, confirm: period, revision}));
      };
      form.querySelector("[data-ir-delete]").onclick = () => {
        if (window.confirm(`Delete the unpublished draft for ${heading}?`))
          run(() => change({action: "delete", token: draft.token, confirm: period}));
      };
    }
    const withdrawal = editor.querySelector("[data-ir-withdraw]");
    if (withdrawal) withdrawal.onsubmit = event => {
      event.preventDefault();
      if (window.confirm(`Withdraw ${heading}, edition ${latest.revision}, from public access?`))
        run(() => change({action: "withdraw", confirm: period, revision: latest.revision, reason: withdrawal.elements.reason.value}));
    };
  }

  await run(refresh);
}
