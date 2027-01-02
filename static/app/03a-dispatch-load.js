const CARGO_HANDLING_NAMES = {...CF_SHC, COU:"Courier / express", ECC:"E-commerce", DGR:"Dangerous-goods classification requires review"};
const DANGEROUS_HANDLING_CODES = new Set(["RMD", "RLI", "RNG", "RCM", "RXG", "RFL", "RRY", "ICE", "CAO"]);
const CARGO_BATTERY_LABELS = {none:"Battery-free", contained_declared:"Installed batteries · modeled DG",
  packed_declared:"Batteries packed separately · modeled DG", standalone_declared:"Standalone batteries · modeled DG",
  wet_declared:"Wet lead-acid batteries · modeled DG"};

function cargoHandlingDetails(item) {
  const codes = [], extra = [];
  for (const value of item.shc || []) {
    (Object.hasOwn(CARGO_HANDLING_NAMES, value) || /^[A-Z]{3}$/.test(value) ? codes : extra).push(value);
  }
  const doc = item.handling_document || {};
  const notes = [...new Set([...extra, doc.native || doc.electronics, CARGO_BATTERY_LABELS[doc.battery],
    doc.temp, doc.security, doc.required_uld ? `Required equipment · ${doc.required_uld}` : null,
    doc.review, doc.native ? null : doc.handling_info, doc.provenance].filter(Boolean))];
  const indicators = codes.map(code => `<abbr title="${esc(CARGO_HANDLING_NAMES[code] || code)}"
    ${DANGEROUS_HANDLING_CODES.has(code) ? 'class="cargo-handling-danger"' : ""}>${esc(code)}</abbr>`).join("");
  return {indicators, notes};
}

function cargoSelectionHandling(item) {
  const {indicators, notes} = cargoHandlingDetails(item);
  if (!indicators && !notes.length && !item.notes?.length) return "—";
  const hasDetails = notes.length || item.notes?.length;
  const labels = `<span class="otto-handling-codes">${indicators}</span>`;
  if (!hasDetails) return labels;
  return `<details class="cargo-handling-details"><summary aria-label="Handling instructions for AWB ${esc(item.awb)}">
    ${labels}<span>Instructions</span></summary>
    ${notes.map(note => `<p>${esc(note)}</p>`).join("")}
    ${(item.notes || []).map(note => `<p><strong>Handover note from ${esc(note.pilot)} at ${esc(note.station || "")}</strong><br>${esc(note.text)}</p>`).join("")}
    </details>`;
}

function cargoConsolidationDetails(status) {
  if (!status) return "";
  const label = status.eligible ? (status.partial ? "Some groups eligible" : "Eligible for compatible space")
    : !status.restriction_kinds?.length || status.restriction_kinds.includes("dedicated") ? "Separate position required"
    : status.classification_review ? "Classification review required"
    : status.restriction_kinds.includes("review") ? "Evidence review required" : "Compatible handling required";
  const details = [...(status.reasons || []), status.compatible_with].filter(Boolean);
  return details.length
    ? `<details><summary>${esc(label)}</summary>${details.map(reason => `<small>${esc(reason)}</small>`).join("")}</details>`
    : `<small>${esc(label)}</small>`;
}

const DISPATCH_LOAD_STATES = {
  awaiting:"Awaiting inputs", calculating:"Calculating", valid:"Valid", stale:"Stale", invalid:"Invalid", unavailable:"Unavailable"
};

function renderDispatchLoadSummary(host, {aircraft, route, state, selected, totals, room, cube, volume, deck, positions,
  consolidation, constraint, retained = false} = {}) {
  const previous = host.dataset.loadState;
  host.dataset.loadState = state;
  if (previous !== state) host.querySelector("[data-summary-status]").textContent = DISPATCH_LOAD_STATES[state];
  host.querySelector("[data-summary-flight]").textContent = [aircraft, route].filter(Boolean).join(" · ");
  const loaded = totals?.loaded_payload_lbs ?? totals?.weight_lbs;
  const margin = Number.isFinite(loaded) && Number.isFinite(room) ? Math.max(0, room - loaded) : null;
  const canShare = consolidation ? Object.values(consolidation.positions).some(position => position.eligible) :
    state === "valid" && margin > 0 && !retained;
  const {main, lower, note} = cargoPositionOccupancy(deck, positions || [], canShare);
  const occupied = main ? main.used + lower.used : null;
  const available = main ? main.total + lower.total - occupied : null;
  const lbs = value => Number.isFinite(value) ? `${fmt(value)} lb` : "—";
  const figure = (label, value, key) => `<div><dt>${label}</dt><dd data-load-figure="${key}">${value}</dd></div>`;
  host.querySelector("[data-summary-metrics]").innerHTML = `
    <div class="dispatch-load-gauges">
      ${ottoUtilization("Payload utilization", loaded, room)}
      ${ottoUtilization("Volume utilization", cube, volume)}
    </div>
    <dl class="dispatch-load-figures">
      ${figure("Selected AWBs", Number.isInteger(selected) ? fmt(selected) : "—", "awbs")}
      ${figure("Net revenue freight", lbs(totals?.weight_lbs), "net")}
      ${figure("Gross payload incl. tare", lbs(loaded), "gross")}
      ${figure("Maximum allowable payload", lbs(room), "maximum")}
      ${figure("Payload remaining", lbs(margin), "remaining")}
      ${figure("ULD positions", occupied != null ? `${occupied} occupied · ${available} available` : "—", "positions")}
    </dl>
    ${state === "valid" && consolidation && occupied ? `<p class="dispatch-load-share">
      Compatible occupied space (aggregate) · ${lbs(consolidation.compatible_lbs)} · ${preciseCube.format(consolidation.compatible_m3)} m³.
      Each AWB must match the handling and unloading group and fit by whole pieces.</p>` : ""}
    ${note ? `<p class="dispatch-load-share">${esc(note)}</p>` : ""}
    ${constraint ? `<p class="dispatch-load-share"><strong>Limiting constraint</strong> · ${esc(constraint)}</p>` : ""}`;
}

function dispatchLoadSummary() {
  return `<section class="dispatch-load-summary" data-dispatch-load-summary aria-label="Load summary">
    <div class="dispatch-load-heading"><strong data-summary-flight></strong><span role="status" data-summary-status></span></div>
    <div data-summary-metrics></div>
  </section>`;
}

// Observe the existing sticky staff toolbar so wrapped navigation and open
// menus leave the right clearance. The current toolbar replaces the old one.
let dispatchStaffToolbar;
const dispatchToolbarSize = window.ResizeObserver && new ResizeObserver(([entry]) => {
  entry.target.parentElement?.style.setProperty("--dispatch-staff-toolbar-height", `${entry.target.offsetHeight}px`);
});

function observeDispatchStaffToolbar(workspace) {
  if (!dispatchToolbarSize || !workspace) return;
  const toolbar = workspace.querySelector(".staff-toolbar");
  if (toolbar === dispatchStaffToolbar) return;
  if (dispatchStaffToolbar) dispatchToolbarSize.unobserve(dispatchStaffToolbar);
  dispatchStaffToolbar = toolbar;
  if (toolbar) dispatchToolbarSize.observe(toolbar, {box:"border-box"});
}
