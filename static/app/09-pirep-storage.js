function pirepStorageAnalysis(report, job, auditButton) {
  const size = backupBytes;
  const number = value => value == null ? "Unavailable" : Number(value).toLocaleString();
  const date = value => new Date(value * 1000).toLocaleString();
  const result = [];
  if (job?.state === "running") {
    result.push(job.details.total
      ? `<p role="status">Analyzed ${number(job.details.processed)} of ${number(job.details.total)} PIREPs.</p>
        <progress aria-label="PIREP storage analysis" value="${job.details.processed}" max="${job.details.total}"></progress>`
      : '<p role="status">Capturing a consistent SQLite copy…</p>');
  }
  if (report) {
    const {totals, objects, pages, cohorts, source_files: files} = report;
    const allocated = table => objects?.find(object => object.name === table)?.allocated_bytes;
    const all = cohorts["All reports"];
    const completed = cohorts["Completed flights"];
    const problems = Object.entries(report.errors);
    const backupLabels = {startup:"Startup", manual:"Manual", "before-restore":"Pre-restore",
      other_application:"Other application copies", verified_maintenance:"Maintenance archives",
      protected_compaction:"Protected compaction images"};
    result.push(`
      <p>Snapshot captured ${esc(date(report.captured_at))} · ${number(totals.scanned || 0)} of ${number(report.total)} PIREPs analyzed.
        ${report.complete ? "" : "The scan reached its row limit. Document totals cover the analyzed records."}</p>
      ${cargoTable(["Metric", "Value"], [
        ["Core PIREP table allocation", size(allocated("pireps"))],
        ["Separate recorder table allocation", size(allocated("pirep_telemetry"))],
        ["PIREP evidence table allocation", size(allocated("pirep_documents"))],
        ["Total active SQLite storage at capture", size(pages.active_bytes)],
        ["Reusable SQLite space at capture", size(pages.reusable_bytes)],
        ["Inline detail documents", size(totals.inline_bytes ?? 0)],
        ["Reconstructed detail, excluding recorder", size(totals.logical_inline_bytes ?? totals.inline_bytes ?? 0)],
        ["Separated recorder documents, decoded", size(totals.decoded_bytes ?? 0)],
        ["Separated recorder payloads, compressed", size(totals.compressed_bytes ?? 0)],
        ["Average / median bytes per PIREP", size(all?.average) + " / " + size(all?.median)],
        ["Average bytes per completed flight", size(completed?.average)],
        ["Estimated lossless whitespace savings", size(totals.compact_savings ?? 0)],
      ])}
      ${Object.keys(report.evidence || {}).length ? cargoTable(["Separated evidence", "Documents", "Logical bytes", "Stored payload bytes"],
        Object.entries(report.evidence).map(([component, item]) => [esc(component), number(item.documents),
          size(item.logical_bytes), size(item.compressed_bytes)])) : ""}
      <p class="muted">Per-flight values estimate stored columns and compressed payloads. SQLite pages, indexes, and reusable
        space are measured separately. Whitespace savings describe logical bytes.</p>
      <details><summary>SQLite allocation and backup footprint</summary>
        <p>${number(pages.page_count)} pages at ${size(pages.page_size)} each · ${number(pages.active_pages)} active ·
          ${number(pages.reusable_pages)} reusable · estimated compaction recovery ${size(pages.reusable_bytes)}.</p>
        ${files ? `<p>Live files sampled near capture at ${esc(date(report.source_measured_at))}.</p>${
          cargoTable(["File", "Length", "Filesystem allocation"], Object.entries(files).map(([label, item]) =>
            [esc(label), size(item.bytes), size(item.physical)]))}` : ""}
        ${objects ? cargoTable(["Object", "Type", "Allocated", "Overflow"], objects.map(item =>
          [esc(item.name), esc(item.type), size(item.allocated_bytes), size(item.overflow_bytes)]))
          : "<p>SQLite dbstat is unavailable on this server.</p>"}
        ${report.backup_inventory ? `<p>Local backup inventory measured ${esc(date(report.backup_measured_at))}.</p>${
          cargoTable(["Recovery point", "Copies", "Stored file bytes"], Object.entries(report.backup_inventory).map(([label, item]) =>
            [esc(backupLabels[label] || label), number(item.count), size(item.bytes)]))}` : "<p>Backup inventory unavailable.</p>"}
      </details>
      <details><summary>Historical and newly filed report sizes</summary>
        ${Object.keys(report.cuts).length ? "" : "<p>Enter deployment dates in the analysis dialog to compare pre- and post-release cohorts.</p>"}
        ${cargoTable(["Cohort", "Reports", "Average", "Median", "95th percentile", "Bytes per flight hour"],
          Object.entries(cohorts).map(([label, item]) =>
            [esc(label), number(item.count), size(item.average), size(item.median), size(item.p95), size(item.bytes_per_hour)]))}
      </details>
      <details><summary>Largest PIREPs and data quality</summary>
        <p>References are row ordinals within this snapshot.</p>
        ${cargoTable(["Snapshot reference", "Estimated stored bytes", "Inline detail", "Compressed payloads"],
          report.largest.map(item => [number(item.reference), size(item.stored_bytes), size(item.inline_bytes), size(item.compressed_bytes)]))}
        ${problems.length ? cargoTable(["Issue", "Count"], problems.map(([label, count]) =>
          [esc(label.replaceAll("_", " ")), number(count)])) : "<p>No unreadable documents encountered.</p>"}
        <p>${size(totals.unclassified_bytes ?? 0)} of inline or decoded document bytes could not be attributed.</p>
      </details>
      <details><summary>Field-level storage breakdown</summary>
        ${cargoTable(["Category", "Logical value bytes"], Object.entries(report.categories).sort((a, b) => b[1] - a[1]).map(([label, value]) =>
          [esc(label), size(value)]))}
        <p>Exact repeated field tokens of 1 KiB and larger account for ${size(report.duplicate_estimate.field_bytes ?? 0)}
          of measured top-level value bytes. Nested matches can overlap with these totals.</p>
        ${report.duplicate_estimate.within_record_paths?.length ? cargoTable(["Repeated field paths within a PIREP", "Repeated logical bytes"],
          report.duplicate_estimate.within_record_paths.slice(0, 8).map(item =>
            [esc(item.fields.join(" · ")), size(item.bytes)])) : ""}
        ${Object.values(report.field_limits).some(value => value.count) || totals.nested_limited || report.duplicate_estimate.untracked
          ? "<p>Analysis reached a field, nested inspection, or fingerprint budget. The detailed totals cover measured entries.</p>" : ""}
        <label>Field level <select data-pirep-field-scope><option value="top">Top level</option><option value="nested">Nested in large fields</option></select></label>
        <div data-pirep-field-rows></div>
      </details>`);
  }
  return `<section aria-label="PIREP Storage Analysis"><h4>PIREP Storage Analysis</h4>
    <p>Measure field sizes on a private database copy.</p>${auditButton}${result.join("")}</section>`;
}

function bindPirepStorageFields(parent, report) {
  const selector = parent.querySelector("[data-pirep-field-scope]");
  if (!report || !selector) return;
  const box = parent.querySelector("[data-pirep-field-rows]");
  const pageSize = 12;
  let page = 0;
  const draw = () => {
    const fields = report[selector.value];
    const from = page * pageSize;
    const rows = fields.slice(from, from + pageSize);
    if (!rows.length) {
      box.innerHTML = "<p>No fields were measured in this view.</p>";
      return;
    }
    box.innerHTML = cargoTable(["Field", "Count", "Total", "Average", "Median", "95th percentile", "Maximum", "Share of detail", "zlib sample"],
      rows.map(field => [esc(field.field), fmt(field.count), backupBytes(field.bytes), backupBytes(field.average),
        backupBytes(field.median), backupBytes(field.p95), backupBytes(field.max), field.share + "%",
        backupBytes(field.sample_raw) + " → " + backupBytes(field.sample_zlib)])) +
      `<div class="row"><button class="btn ghost small" data-field-previous type="button" ${page ? "" : "disabled"}>Previous</button>
        <span>${from+1}–${from+rows.length} of ${fields.length}</span>
        <button class="btn ghost small" data-field-next type="button" ${from+rows.length < fields.length ? "" : "disabled"}>Next</button></div>`;
    box.querySelector("[data-field-previous]").onclick = () => { page -= 1; draw(); };
    box.querySelector("[data-field-next]").onclick = () => { page += 1; draw(); };
  };
  selector.onchange = () => { page = 0; draw(); };
  draw();
}
