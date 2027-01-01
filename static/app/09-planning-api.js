/* Dedicated service credential management, opened from the Staff administration workspace. */
async function staffPlanningApi() {
  const path = "/api/staff/planning-api";
  $("#staffBody").innerHTML = `<section data-planning-admin>
    <div class="staff-page-bar"><h2>Planning API</h2><a href="#staff/site">Site &amp; Rules</a></div>
    <p role="status" data-planning-status>Loading Planning API settings…</p>
    <div data-planning-content></div>
    <dialog aria-labelledby="planningCredentialTitle" data-planning-editor>
      <form aria-label="Planning credential" data-planning-form>
        <h3 id="planningCredentialTitle"></h3>
        <div class="field"><label>Name <input name="name" maxlength="80" required></label></div>
        <div class="field"><label>Description <textarea name="description" maxlength="500" rows="3"></textarea></label></div>
        <div class="field"><label>Expires (local time) <input name="expiry" type="datetime-local"></label></div>
        <fieldset><legend>Dataset scopes</legend><div data-planning-scopes></div></fieldset>
        <p><label><input type="checkbox" name="enabled"> Credential enabled</label></p>
        <p role="status" data-planning-editor-status></p>
        <div class="row"><button class="btn" type="submit">Save credential</button>
          <button class="btn ghost" type="button" data-planning-editor-close>Cancel</button></div>
      </form>
    </dialog>
    <dialog aria-labelledby="planningTokenTitle" data-planning-token>
      <h3 id="planningTokenTitle">Copy the issued API key</h3>
      <p>The key is displayed once. Save it in the planning client’s secret store.</p>
      <div class="field"><label>Planning API key <input name="issued" readonly autocomplete="off" spellcheck="false"></label></div>
      <p role="status" data-planning-token-status></p>
      <div class="row"><button class="btn" type="button" data-planning-copy>Copy key</button>
        <button class="btn ghost" type="button" data-planning-test>Test connectivity</button>
        <button class="btn ghost" type="button" data-planning-token-close>Done</button></div>
    </dialog>
  </section>`;
  const root = $("[data-planning-admin]");
  const content = root.querySelector("[data-planning-content]");
  const status = root.querySelector("[data-planning-status]");
  const editor = root.querySelector("[data-planning-editor]");
  const form = root.querySelector("[data-planning-form]");
  const tokenView = root.querySelector("[data-planning-token]");
  const tokenInput = tokenView.querySelector("input");
  const tokenStatus = root.querySelector("[data-planning-token-status]");
  const testButton = root.querySelector("[data-planning-test]");
  const editorStatus = root.querySelector("[data-planning-editor-status]");
  let report, editing, testPath, busy = false;

  const format = value => value ? new Date(value).toLocaleString() : "—";
  const localTime = value => {
    if (!value) return "";
    const date = new Date(value);
    return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  };

  function render() {
    const pathHint = report.manifest_path || report.base_path + "/manifest";
    content.innerHTML = `<section class="panel staff-feature-group"><div class="staff-page-bar">
      <h3>${report.enabled ? "Enabled" : "Disabled"} · API ${esc(report.api_version)}</h3>
      <button class="btn ghost small" type="button" data-planning-toggle>${report.enabled ? "Disable API" : "Enable API"}</button>
    </div>
    <dl class="planning-onboarding"><dt>PAC base URL</dt><dd>${esc(location.origin)}</dd>
      <dt>Planning API path</dt><dd><code>${esc(report.base_path)}</code></dd>
      <dt>Manifest endpoint</dt><dd><code>${esc(pathHint)}</code></dd>
      <dt>Authentication</dt><dd>Authorization header with a Bearer key</dd></dl>
    ${report.contract_path ? `<a href="${esc(report.contract_path)}" target="_blank" rel="noopener">Open API documentation</a>` : ""}
    <details><summary>Available datasets</summary><ul>${report.catalogue.map(item =>
      `<li>${esc(item.label || item.dataset)} <code>${esc(item.scope)}</code></li>`).join("")}</ul></details>
    </section>
    <section class="panel staff-feature-group"><div class="staff-page-bar"><h3>Credentials</h3>
      <button class="btn small" type="button" data-planning-new>Create API key</button></div>
      ${report.credentials.length ? `<div class="staff-table-scroll" data-planning-key-list><table class="staff-table" aria-label="Planning credentials">
        <thead><tr><th scope="col">Credential</th><th scope="col">Status</th><th scope="col">Dates</th><th scope="col">Actions</th></tr></thead>
        <tbody>${report.credentials.map(item => `<tr><td><strong>${esc(item.name)}</strong>
          ${item.description ? `<div>${esc(item.description)}</div>` : ""}
          <small>${item.scopes.map(esc).join(", ")}</small></td>
          <td>${esc(item.status)}</td><td>Created ${esc(format(item.created_at))}<br>
          Expires ${esc(format(item.expires_at))}<br>Last used ${esc(format(item.last_used_at))}
          ${item.last_source ? `<br><small>${esc(item.last_source)}</small>` : ""}</td>
          <td>${item.status === "revoked" ? "—" : `<div class="row">
            <button class="btn ghost small" type="button" data-planning-action="edit" data-key="${esc(item.id)}">Edit</button>
            <button class="btn ghost small" type="button" data-planning-action="${item.enabled ? "disable" : "enable"}" data-key="${esc(item.id)}">${item.enabled ? "Disable" : "Enable"}</button>
            <button class="btn ghost small" type="button" data-planning-action="rotate" data-key="${esc(item.id)}" ${item.status === "expired" ? "disabled" : ""}>Rotate</button>
            <button class="btn ghost small" type="button" data-planning-action="revoke" data-key="${esc(item.id)}">Revoke</button>
          </div>`}</td></tr>`).join("")}</tbody></table></div>` : "<p>No credentials have been issued.</p>"}
    </section>
    <section class="panel staff-feature-group"><h3>Request summary</h3>
      <p>${report.request_summary.authorized || 0} authorized · ${report.request_summary.denied || 0} denied ·
        ${report.request_summary.rate_limited || 0} rate limited since service start</p>
      ${report.request_summary.history_limited || report.request_summary.snapshot_capacity ||
        report.request_summary.snapshot_limited || report.request_summary.snapshot_read_failed ?
        `<p>${report.request_summary.history_limited || 0} snapshots with history unavailable ·
          ${report.request_summary.snapshot_capacity || 0} capture slot or cache limits ·
          ${report.request_summary.snapshot_limited || 0} network capture limits ·
          ${report.request_summary.snapshot_read_failed || 0} source read failures</p>` : ""}
      <details><summary>Credential audit history</summary>
        ${report.audit.length ? `<div class="staff-table-scroll"><table class="staff-table" aria-label="Credential audit history">
          <thead><tr><th scope="col">Time</th><th scope="col">Administrator</th><th scope="col">Action</th><th scope="col">Credential</th></tr></thead>
          <tbody>${report.audit.map(event => `<tr><td>${esc(format(event.at))}</td><td>${esc(event.actor)}</td>
            <td>${esc(event.action.replaceAll("_", " "))}</td>
            <td>${esc(report.credentials.find(key => key.id === event.credential_id)?.name || event.credential_id || "—")}</td></tr>`).join("")}</tbody></table></div>`
          : "<p>No credential activity yet.</p>"}
      </details>
    </section>`;
  }

  async function refresh(message = "") {
    report = await api(path);
    if (!root.isConnected) return;
    render();
    status.textContent = message;
  }

  function openEditor(item) {
    editing = item;
    root.querySelector("#planningCredentialTitle").textContent = item ? "Edit credential" : "Create API key";
    form.elements.name.value = item?.name || "";
    form.elements.description.value = item?.description || "";
    form.elements.expiry.value = localTime(item?.expires_at);
    form.elements.enabled.checked = item?.enabled ?? true;
    const scopes = new Map();
    for (const dataset of report.catalogue) {
      if (!scopes.has(dataset.scope)) scopes.set(dataset.scope, []);
      scopes.get(dataset.scope).push(dataset.label || dataset.dataset);
    }
    editorStatus.textContent = "";
    form.querySelector("[data-planning-scopes]").innerHTML = [...scopes].map(([scope, labels]) =>
      `<div><label><input type="checkbox" name="scope" value="${esc(scope)}" ${item?.scopes.includes(scope) ? "checked" : ""}>
        ${esc(labels.join(", "))} <small>${esc(scope)}</small></label></div>`).join("");
    editor.showModal();
    form.elements.name.focus();
  }

  function showToken({token, credential}) {
    const canDiscover = credential.scopes.includes("planning:manifest");
    testPath = report.manifest_path;
    testButton.disabled = !report.enabled || credential.status !== "enabled" || !canDiscover;
    tokenInput.value = token;
    tokenStatus.textContent = !canDiscover ? "Manifest scope is required to test connectivity."
      : testButton.disabled ? "Enable the API and credential before testing connectivity." : "";
    tokenView.showModal();
    tokenInput.select();
  }

  root.querySelector("[data-planning-editor-close]").onclick = () => editor.close();
  root.querySelector("[data-planning-token-close]").onclick = () => tokenView.close();
  tokenView.addEventListener("close", () => {
    tokenInput.value = "";
    tokenStatus.textContent = "";
    testPath = null;
  });
  root.querySelector("[data-planning-copy]").onclick = async () => {
    try {
      await navigator.clipboard.writeText(tokenInput.value);
      tokenStatus.textContent = "Key copied.";
    } catch (_) {
      tokenInput.select();
      tokenStatus.textContent = "Use your browser’s Copy command to copy the selected key.";
    }
  };
  testButton.onclick = async () => {
    testButton.disabled = true;
    try {
      const response = await fetch(testPath, {headers: {Authorization: "Bearer " + tokenInput.value},
        cache: "no-store", credentials: "omit", redirect: "error"});
      tokenStatus.textContent = response.ok ? "The Planning API accepted this key." : `The API returned HTTP ${response.status}.`;
      if (response.ok) refresh().catch(() => {});
    } catch (_) {
      tokenStatus.textContent = "The Planning API connection could not be completed.";
    } finally {
      testButton.disabled = false;
    }
  };

  form.onsubmit = async event => {
    event.preventDefault();
    if (busy) return;
    const fields = new FormData(form);
    const scopes = fields.getAll("scope");
    if (!scopes.length) {
      editorStatus.textContent = "Choose at least one dataset scope.";
      return;
    }
    const expiry = fields.get("expiry");
    const body = {name: fields.get("name"), description: fields.get("description"), scopes,
      expires_at: expiry === localTime(editing?.expires_at) ? editing?.expires_at ?? null : expiry ? new Date(expiry).toISOString() : null,
      enabled: fields.has("enabled"), ...(editing ? {version: editing.version} : {})};
    busy = event.submitter.disabled = true;
    try {
      const result = await api(editing ? `${path}/keys/${editing.id}` : path,
        {method: editing ? "PATCH" : "POST", body});
      if (!root.isConnected) return;
      editor.close();
      if (result.token) showToken(result);
      await refresh("Credential saved.");
    } catch (error) {
      (editor.open ? editorStatus : status).textContent = error.message;
    } finally {
      busy = event.submitter.disabled = false;
    }
  };

  content.onclick = async event => {
    const button = event.target.closest("button");
    if (!button || busy) return;
    if (button.hasAttribute("data-planning-new")) return openEditor(null);
    const key = report.credentials.find(item => item.id === button.dataset.key);
    const action = button.dataset.planningAction;
    if (action === "edit") return openEditor(key);
    if (action === "revoke" && !confirm(`Permanently revoke the “${key.name}” credential?`)) return;
    if (action === "rotate" && !confirm(`Rotate “${key.name}”? Existing requests will need the replacement key.`)) return;
    busy = button.disabled = true;
    try {
      if (button.hasAttribute("data-planning-toggle")) {
        await api(path + "/config", {method: "PATCH", body: {enabled: !report.enabled}});
      } else if (action === "enable" || action === "disable") {
        const {name, description, scopes, expires_at, version} = key;
        await api(`${path}/keys/${key.id}`, {method: "PATCH",
          body: {name, description, scopes, expires_at, version, enabled: action === "enable"}});
      } else if (action === "rotate" || action === "revoke") {
        const result = await api(`${path}/keys/${key.id}/${action}`, {method: "POST", body: {version: key.version}});
        if (result.token && root.isConnected) showToken(result);
      }
      await refresh("Planning API settings updated.");
    } catch (error) {
      status.textContent = error.message;
    } finally {
      busy = button.disabled = false;
    }
  };

  try { await refresh(); }
  catch (error) { status.textContent = error.message; }
}
