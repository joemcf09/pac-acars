async function databaseMaintenance(root) {
  const url = "/api/staff/database-maintenance";
  const actions = {
    analyze: ["Analyze historical PIREPs", "ANALYZE"],
    pirep_audit: ["Analyze PIREP storage", "ANALYZE PIREP STORAGE"],
    preview: ["Preview telemetry migration", "PREVIEW"],
    backup: ["Create and verify a maintenance backup", "BACK UP"],
    start: ["Start historical migration", "START MIGRATION"],
    pause: ["Pause after this batch", "PAUSE MIGRATION"],
    resume: ["Resume migration", "RESUME MIGRATION"],
    approve: ["Approve compaction window", "APPROVE COMPACTION"],
    cancel: ["Cancel compaction window", "CANCEL COMPACTION"],
  };
  const states = {running: "Running", pausing: "Pausing after this batch", approved: "Approved",
    complete: "Complete", paused: "Paused", interrupted: "Interrupted", expired: "Window expired",
    failed: "Failed", offline: "Offline", recovery: "Recovery required", recovered: "Recovered",
    cancelled: "Cancelled", migrating: "Migration interrupted", restored: "Re-inlined",
    restoring: "Offline rollback in progress", "not started": "Not started"};
  const titles = {analyze: "Historical analysis", preview: "Migration preview", backup: "Verified backup",
    migration: "Historical migration", compaction: "Compaction", pirep_audit: "PIREP storage analysis",
    documents_enable: "Enable PIREP document compression", documents_disable: "Disable PIREP document compression",
    documents_migrate: "Historical document conversion", "documents_restore-inline": "Re-inline PIREP documents"};
  const when = value => value ? new Date(value * 1000).toLocaleString() : "Unavailable";
  const bytes = backupBytes;
  const count = value => Number(value || 0).toLocaleString();
  const duration = value => {
    const seconds = Math.floor(Math.max(0, value));
    return seconds < 60 ? seconds + " s" : Math.floor(seconds / 60) + " min " + seconds % 60 + " s";
  };
  const button = (key, disabled = false) => `<button class="btn small" type="button"
    data-maintenance-action="${key}" ${disabled ? "disabled" : ""}>${actions[key][0]}</button>`;

  root.innerHTML = `<h3>Database Maintenance</h3>
    <p role="status" data-maintenance-state>Loading maintenance status…</p>
    <div data-maintenance-report></div>
    <dialog aria-label="Confirm database maintenance" data-maintenance-dialog>
      <form>
        <h4 data-maintenance-title></h4>
        <div data-maintenance-fields></div>
        <div class="row"><button class="btn" type="submit">Confirm</button>
          <button class="btn ghost" type="button" data-maintenance-cancel>Cancel</button></div>
      </form>
    </dialog>`;
  const output = root.querySelector("[data-maintenance-report]");
  const status = root.querySelector("[data-maintenance-state]");
  const dialog = root.querySelector("dialog");
  const form = dialog.querySelector("form");
  const fields = dialog.querySelector("[data-maintenance-fields]");
  let report, action, timer, pending, cursor = 0;

  function draw() {
    const {jobs, storage: s, migration: m, history, document_storage: documents} = report;
    const run = jobs.migration;
    const preview = jobs.preview;
    const plan = jobs.compaction;
    const active = Object.values(jobs).some(job => ["running", "pausing"].includes(job?.state));
    const blocked = active || ["offline", "recovery"].includes(plan?.state);
    const canResume = m.state === "migrating" || ["paused", "interrupted"].includes(run?.state);
    const migrationStatus = ["running", "pausing", "paused", "interrupted"].includes(run?.state) ? run.state : m.state;
    const saving = preview?.state === "complete" ? preview.details.before_bytes - preview.details.after_bytes : null;
    const elapsed = run?.details.elapsed ?? (run ? run.updated - run.started : 0);
    const savings = (before, after) => before >= after ? bytes(before - after) : `+${bytes(after - before)} used`;
    const conversion = documents?.conversion;
    const documentPending = ["migrating", "restoring"].includes(conversion?.state);
    output.innerHTML = `
      ${cargoTable(["Storage or recovery metric", "Value"], [
        ["Database allocated", bytes(s.allocated)], ["Active storage", bytes(s.active)],
        ["Reusable pages", count(s.reusable_pages) + " (" + bytes(s.recoverable) + ")"],
        ["Physical SQLite files", bytes(s.physical)], ["Available filesystem space", bytes(s.free)],
        ["Last successful verified backup", esc(when(report.verified_at))],
      ])}
      <p class="muted">Live storage sampled ${esc(when(s.sampled_at))}.</p>
      ${s.free < s.backup_required ? '<p role="alert">Low storage for a verified backup.</p>' : ""}
      <h4>Historical PIREP telemetry</h4>
      <p>${esc(states[migrationStatus] || migrationStatus)} · ${count(m.separated)} separated records</p>
      <p>${count(m.processed)} records processed · ${count(m.moved)} migrated · ${count(m.skipped)} skipped ·
        ${duration(elapsed)} elapsed</p>
      ${run?.details.total && m.state !== "complete" ? `<progress aria-label="Migration progress" value="${m.processed || 0}"
        max="${Math.max(run.details.total, m.processed || 0)}"></progress>` : ""}
      <p>Estimated logical savings ${saving == null ? "available after preview" : savings(preview.details.before_bytes, preview.details.after_bytes)}.
        Measured logical savings ${savings(m.before_bytes || 0, m.after_bytes || 0)}.</p>
      <div class="row">
        ${button("analyze", blocked)} ${button("preview", blocked)} ${button("backup", blocked)}
        ${canResume ? button("resume", blocked || !report.backup_ready || plan?.state === "approved") :
          button("start", blocked || !report.migration_backup_ready || !preview?.details.candidates || preview.state !== "complete" || plan?.state === "approved")}
        ${run?.state === "running" ? button("pause") : ""}
      </div>
      ${jobs.analyze?.state === "complete" ? `<p>${count(jobs.analyze.details.processed)} records without separated telemetry ·
        ${bytes(jobs.analyze.details.before_bytes)} inline detail · analyzed ${esc(when(jobs.analyze.updated))}.</p>` : ""}
      ${preview?.state === "complete" ? `<p>Previewed ${count(preview.details.processed)} records ·
        ${count(preview.details.candidates)} eligible · ${count(preview.details.skipped)} would be skipped ·
        previewed ${esc(when(preview.updated))}.</p>` : ""}
      ${jobs.backup?.state === "complete" ? `<p>Verified maintenance archive · ${bytes(jobs.backup.details.bytes)} ·
        ${duration(jobs.backup.details.elapsed)} · verified ${esc(when(jobs.backup.updated))}.</p>` : ""}
      ${Object.entries(jobs).filter(([, job]) => job && (["running", "pausing", "interrupted", "failed"].includes(job.state)))
        .map(([key, job]) => `<p>${titles[key]} · ${states[job.state]}
          ${job.details.processed ? " · " + count(job.details.processed) + " records processed" : ""}
          ${job.details.message ? " · " + esc(job.details.message) : ""}</p>`).join("")}
      ${run?.details.storage_before && run.details.storage_after ? `<details><summary>Storage across this migration</summary>
        ${cargoTable(["Measurement", "Main file", "Active pages", "Reusable pages"], [
          ["Before · " + esc(when(run.details.storage_before.measured_at)), bytes(run.details.storage_before.main_bytes),
            count(run.details.storage_before.active_pages), count(run.details.storage_before.reusable_pages)],
          ["After · " + esc(when(run.details.storage_after.measured_at)), bytes(run.details.storage_after.main_bytes),
            count(run.details.storage_after.active_pages), count(run.details.storage_after.reusable_pages)],
        ])}</details>` : ""}
      ${report.skipped.length ? `<h4>Skipped records</h4>
        ${cargoTable(["PIREP", "Reason"], report.skipped.map(entry => [count(entry.pirep_id), esc(entry.reason)]))}
        ${cursor ? '<button type="button" class="btn ghost small" data-skip-first>First page</button>' : ""}
        ${report.next ? '<button type="button" class="btn ghost small" data-skip-next>Next page</button>' : ""}` : ""}
      ${documents ? `<h4>PIREP evidence documents</h4>
        <p>Compression for new filings is ${documents.enabled ? "enabled" : "disabled"}.
          Historical conversion ${documentPending ? "has a saved cursor" : esc((states[conversion.state] || conversion.state).toLowerCase())}.
          ${count(conversion.processed)} examined · ${count(conversion.moved)} changed · ${count(conversion.skipped)} skipped.</p>
        ${documentPending ? `<p>Last committed PIREP ${count(conversion.last_id)} of upper bound ${count(conversion.end_id)}.
          <button class="btn ghost small" type="button" data-document-refresh>Refresh progress</button></p>` : ""}
        ${documents.components.length ? cargoTable(["Evidence", "Documents", "Logical bytes", "Stored payload bytes"],
          documents.components.map(item => [item.component === "dispatch" ? "Signed dispatch snapshot" : "Operational flight plan",
            count(item.documents), bytes(item.logical_bytes), bytes(item.compressed_bytes)])) : ""}` : ""}
      ${pirepStorageAnalysis(report.pirep_analysis, jobs.pirep_audit, button("pirep_audit", blocked))}
      <h4>SQLite compaction</h4>
      <p>Estimated recoverable disk space ${bytes(s.recoverable)} · Required free space ${bytes(s.compact_required)}.</p>
      ${s.free < s.compact_required ? '<p role="alert">Low storage for compaction.</p>' : ""}
      <p>The deployment operator stops PAC during the approved window, verifies a rollback copy, compacts the database,
        checks its integrity and restarts PAC.</p>
      ${plan ? `<p>${esc(states[plan.state] || plan.state)} · ${esc(when(plan.details.starts))} to ${esc(when(plan.details.ends))}
        ${plan.state === "complete" ? " · " + bytes(plan.details.before) + " before and " + bytes(plan.details.after) + " after" : ""}</p>` : ""}
      ${plan?.state === "approved" ? button("cancel", blocked) : button("approve", blocked || !report.backup_ready ||
        !s.recoverable || s.free < s.compact_required || documentPending || ["migrating", "restoring"].includes(m.state))}
      <h4>Maintenance audit history</h4>
      ${history.length ? cargoTable(["When", "Administrator", "Operation", "Result"], history.map(item =>
        [esc(when(item.at)), esc(item.actor), esc(titles[item.kind] || item.kind), esc(states[item.event] || item.event)]))
        : "<p>No maintenance activity yet.</p>"}`;
    bindPirepStorageFields(output, report.pirep_analysis);
  }

  async function refresh() {
    clearTimeout(timer);
    if (!root.isConnected || pending) return;
    pending = true;
    try {
      report = await api(url + "?after=" + cursor);
      draw();
      status.textContent = "";
      if (Object.values(report.jobs).some(work => ["running", "pausing"].includes(work?.state))) {
        timer = setTimeout(refresh, 3000);
      }
    } catch (error) {
      status.textContent = error.message;
    } finally {
      pending = false;
    }
  }

  output.onclick = event => {
    if (event.target.closest("[data-document-refresh]")) {
      refresh();
      return;
    }
    if (event.target.closest("[data-skip-first], [data-skip-next]")) {
      cursor = event.target.closest("[data-skip-next]") ? report.next : 0;
      refresh();
      return;
    }
    action = event.target.closest("[data-maintenance-action]")?.dataset.maintenanceAction;
    if (!action) return;
    dialog.querySelector("[data-maintenance-title]").textContent = actions[action][0];
    fields.innerHTML = action === "approve" ? `<p>Estimated recoverable disk space ${bytes(report.storage.recoverable)}.</p>
      <label>Window starts (local time) <input name="starts" type="datetime-local" required></label>
      <label>Window length <select name="minutes"><option>30</option><option>60</option><option>120</option><option>180</option></select> minutes</label>
      <label>Type APPROVE COMPACTION <input name="phrase" autocomplete="off" required pattern="APPROVE COMPACTION"></label>` :
      action === "pirep_audit" ? `<p>The scan runs once and saves its results. Add deployment dates in UTC to compare older and newer cohorts.</p>
        <label>FIN-03A deployed <input type="date" name="fin03a"></label>
        <label>ULD consolidation deployed <input type="date" name="uld"></label>` :
      action === "start" ? "<p>Migrate the reviewed historical records using the verified maintenance backup.</p>" : "";
    dialog.showModal();
  };
  dialog.querySelector("[data-maintenance-cancel]").onclick = () => dialog.close();
  form.onsubmit = async event => {
    event.preventDefault();
    const body = {action, confirm: actions[action][1]};
    if (action === "approve") {
      body.starts = new Date(form.elements.starts.value).getTime() / 1000;
      body.ends = body.starts + 60 * Number(form.elements.minutes.value);
      body.confirm = form.elements.phrase.value;
    }
    if (action === "pirep_audit") {
      body.fin03a = form.elements.fin03a.value;
      body.uld = form.elements.uld.value;
    }
    if (action === "pause") body.started = report.jobs.migration.started;
    dialog.close();
    try {
      await api(url, {method:"POST", body, headers:{"Content-Type":"application/json", "X-Maintenance-Confirmation":report.confirmation}});
      await refresh();
    } catch (error) {
      status.textContent = error.message;
    }
  };
  await refresh();
}
