/* Hoppie station operations use only Staff endpoints. Journal refresh never polls a station. */
let activeStaffHoppie = null;
let hoppieCenterPreferences = { mode: "inbox", auto: false, filters: {} };
const HCC_LABELS = { pending: "Pending", processing: "Processing", done: "Processed", ignored: "Ignored",
  review: "Requires review", reviewed: "Reviewed", sent: "Relay accepted", failed: "Transmission failed", unconfirmed: "Delivery unconfirmed",
  printer: "Printer only" };
const HCC_VIEWS = { inbox: "Incoming", outbox: "Outgoing", ops: "PACOPS acknowledgments", printer: "Flight printer", stations: "Stations" };
const HCC_COPY = { inbox: "PACLD and PACOPS receipts and automatic service requests.",
  outbox: "Saved relay attempts. Relay acceptance means Hoppie accepted the transmission. Aircraft receipt is unknown.",
  ops: "Departure and arrival outcomes, including after filing. Older records may lack text or callsign.",
  printer: "Messages on active bookings. Filing or canceling a booking clears its active printer.",
  stations: "Polling and relay health for company stations. Automatic outbound services have their own settings." };
const HCC_PATH = "/api/staff/hoppie";

function closeStaffHoppie(forget = false) {
  if (activeStaffHoppie) activeStaffHoppie.close();
  activeStaffHoppie = null;
  if (forget) hoppieCenterPreferences = { mode: "inbox", auto: false, filters: {} };
}

function hccUtc(value) {
  if (value == null || !Number.isFinite(Number(value))) return "Unavailable";
  const date = new Date(Number(value) * 1000);
  return Number.isNaN(date.getTime()) ? "Unavailable" : date.toISOString().replace("T", " ").slice(0, 19) + "Z";
}

function staffHoppieCenter(host = $("#staffBody")) {
  const view = host?.closest(".view");
  if (!view || view.hidden || !(hasCap("hoppie_comms") || S.me?.staff_observer)) return;
  closeStaffHoppie();
  const context = S.me.staff ? "Company TELEX and saved ACARS activity" : "Dispatcher workspace · Company TELEX and station health";
  const state = hoppieCenterPreferences;
  host.innerHTML = `<section class="hcc" id="hccCenter" aria-labelledby="hccTitle">
    <div class="hcc-head"><div><h2 id="hccTitle">Hoppie Communications Center</h2><p class="muted">${context}</p></div>
      <button class="btn" type="button" id="hccCompose" disabled>Compose TELEX</button></div>
    <div class="hcc-station-strip" id="hccStationStrip" aria-live="polite"></div>
    <div class="hcc-nav" aria-label="Communications views">${Object.entries(HCC_VIEWS).map(([key, label]) => `<button class="chip" type="button" data-hcc-view="${key}" aria-pressed="false">${label}</button>`).join("")}</div>
    <div class="hcc-toolbar"><p class="muted" id="hccDescription"></p><div class="row"><label class="hcc-check"><input id="hccAuto" type="checkbox"> Auto-refresh</label>
      <button class="btn small ghost" id="hccRefresh" type="button">Refresh</button></div></div>
    <p id="hccNotice" class="hcc-notice" role="status" aria-live="polite"></p>
    <form id="hccFilters" class="hcc-filters" aria-label="Filter journal">
      <label>Station<select name="station"><option value="">Any station</option><option>PACLD</option><option>PACOPS</option></select></label>
      <label>Callsign<input name="callsign" maxlength="8" pattern="[A-Za-z0-9]{0,8}" placeholder="PGI402"></label>
      <label>Status<select name="status"><option value="">Any status</option>${Object.entries(HCC_LABELS).map(([key,v]) => `<option value="${key}">${v}</option>`).join("")}</select></label>
      <label>Message type<input name="kind" maxlength="24" pattern="[A-Za-z0-9_]{0,24}" placeholder="telex"></label>
      <label>From UTC<input name="after" type="date"></label><label>Through UTC<input name="through" type="date"></label>
      <label>Pilot ID<input name="pilot_id" maxlength="24" placeholder="PAC0001"></label>
      <label class="hcc-check"><input name="attention" value="1" type="checkbox"> Needs attention</label>
      <div class="row"><button class="btn small" type="submit">Apply</button><button class="btn small ghost" id="hccReset" type="button">Reset</button></div>
    </form>
    <div id="hccStations" class="hcc-station-grid" hidden></div>
    <div id="hccJournal" class="hcc-grid">
      <div><div class="hcc-table" tabindex="0" role="region" aria-label="Message results"><table><thead><tr><th scope="col">UTC</th><th scope="col">Route</th><th scope="col">Type</th><th scope="col">Status</th></tr></thead><tbody id="hccRows"></tbody></table></div>
      <div class="hcc-page row"><button class="btn small ghost" id="hccPrev" type="button">Previous</button><span id="hccPage" aria-live="polite"></span><button class="btn small ghost" id="hccNext" type="button">Next</button></div></div>
      <section id="hccDetail" class="hcc-detail" aria-label="Message details"></section>
    </div>
    <dialog id="hccDialog" class="hcc-dialog" aria-labelledby="hccDialogTitle"></dialog>
  </section>`;
  const root = host.querySelector("#hccCenter");
  const el = id => root.querySelector("#" + id);
  const dialog = el("hccDialog"), filters = el("hccFilters"), rows = el("hccRows"), notice = el("hccNotice");
  const lifetime = new AbortController();
  let page = 1, controller, closed = false, timer, stations = [], canConfigure = false, csrf, selected, records = [];
  const valid = () => !closed && root.isConnected && !view.hidden && (hasCap("hoppie_comms") || S.me?.staff_observer);
  const available = station => stations.some(item => item.station === station && item.can_send);
  const lookup = record => record.direction === "in" ? `${record.callsign || "—"} → ${record.station}` : `${record.station} → ${record.callsign || "—"}`;
  const status = record => HCC_LABELS[record.status] || record.status || "Unavailable";
  function statusMarkup(record, detail = false) {
    if (record.reviewed_at != null) {
      const reviewed = `<span class="tag grey">${HCC_LABELS.reviewed}</span>`;
      if (record.direction === "in" && record.status === "review") return reviewed;
      return `${esc(status(record))} ${reviewed}`;
    }
    const label = esc(status(record));
    return detail ? `<span class="tag ${record.status === "sent" ? "green" : "amber"}">${label}</span>` : label;
  }
  const say = (text, error = false) => { notice.textContent = text; notice.classList.toggle("err", error); };
  async function write(path, body) {
    try {
      return await api(HCC_PATH + path, { method: "POST", signal: lifetime.signal,
        headers: { "Content-Type": "application/json", "X-Hoppie-CSRF": csrf }, body });
    } catch (error) {
      // A rejected write can also mean an expired CSRF token. Check read access before closing.
      if (error.status === 403 && valid()) await load(true, true);
      throw error;
    }
  }
  const option = (key, val) => { const field = filters.elements[key]; if (field.type === "checkbox") field.checked = val === "1"; else field.value = val || ""; };
  el("hccAuto").checked = state.auto;

  function paintStations() {
    el("hccCompose").disabled = !stations.some(s => s.can_send);
    el("hccCompose").title = el("hccCompose").disabled ? "No company station is available to send TELEX" : "";
    el("hccStationStrip").innerHTML = stations.map(s => `<span><strong>${esc(s.station)}</strong> ${s.enabled ? "Polling enabled" : "Polling disabled"}
      <span class="muted">· ${s.review} awaiting review</span></span>`).join("");
    el("hccStations").innerHTML = stations.map(s => `<article class="hcc-detail"><h3>${esc(s.station)} <span class="muted">${esc(s.role)}</span></h3>
      <div class="row"><span class="tag ${s.configured ? "green" : "amber"}">${s.configured ? "Configured" : "Hoppie logon missing"}</span>
      <span class="tag ${s.enabled ? "green" : "amber"}">${s.enabled ? "Polling enabled" : "Polling disabled"}</span></div>
      <dl class="hcc-facts"><dt>Last poll</dt><dd>${hccUtc(s.last_attempt)}</dd><dt>Last successful poll</dt><dd>${hccUtc(s.last_success)}</dd>
      <dt>Relay status</dt><dd>${s.last_error ? "Latest poll failed" : s.last_success ? "Last poll succeeded" : "Unknown"}</dd>
      <dt>Last error</dt><dd>${esc(s.last_error || "None recorded")}</dd><dt>Next eligible poll</dt><dd>${s.enabled && s.configured && s.next_poll_at ? hccUtc(s.next_poll_at) : "Unavailable"}</dd>
      <dt>Pending inbox</dt><dd>${s.pending}</dd><dt>Awaiting review</dt><dd>${s.review}${s.review_backlog ? " · High backlog" : ""}</dd>
      <dt>Outbound issues</dt><dd>${s.outbound_issues} · ${s.outbound_unresolved} unresolved</dd></dl>
      ${canConfigure ? `<button class="btn small ghost" type="button" data-hcc-station="${esc(s.station)}" ${s.enabled || s.configured ? "" : "disabled"}>${s.enabled ? "Disable polling and Staff TELEX" : "Enable polling and Staff TELEX"}</button>` : ""}</article>`).join("");
    el("hccStations").querySelectorAll("[data-hcc-station]").forEach(button => {
      button.onclick = async () => {
        const station = stations.find(item => item.station === button.dataset.hccStation);
        if (!station.enabled && !confirm(`Enable ${station.station} only if PAC is authorized to use this station.`)) return;
        button.disabled = true;
        try { await write("/stations/" + station.station, { enabled: !station.enabled }); await load(true); }
        catch (error) { if (valid()) { say(error.message, true); button.disabled = false; } }
      };
    });
  }

  function paintDetail() {
    const detail = el("hccDetail"), item = records.find(record => record.ref === selected);
    detail.toggleAttribute("data-message", !!item);
    if (!item) { detail.innerHTML = '<p class="muted">Select a message to read its details.</p>'; return; }
    const reviewable = item.reviewed_at == null && (item.status === "review" ||
      (["outbox", "ops"].includes(state.mode) && ["failed", "unconfirmed"].includes(item.status)));
    detail.innerHTML = `<h3>Message details</h3><p class="hcc-route">${esc(lookup(item))}</p>
      <div class="row">${statusMarkup(item, true)}<span class="muted">${esc(item.classification || item.kind || "Unavailable")}</span></div>
      ${item.body == null ? '<p class="muted">Message content unavailable in this journal.</p>' : item.body === "" ? '<p class="muted">Empty message.</p>' : `<pre>${esc(item.body)}</pre>`}
      <dl class="hcc-facts"><dt>Recorded UTC</dt><dd>${hccUtc(item.at)}</dd><dt>Attempt UTC</dt><dd>${hccUtc(item.attempt_at)}</dd>
      <dt>Pilot</dt><dd>${esc(item.pilot_id || "Unavailable")}</dd><dt>Booking UTC</dt><dd>${hccUtc(item.booking_at)}</dd>
      <dt>Staff sender</dt><dd>${esc(item.actor || "Unavailable")}</dd><dt>Reference</dt><dd>${esc(item.ref)}</dd>
      ${item.reply_to ? `<dt>In reply to</dt><dd>Incoming #${esc(item.reply_to)}</dd>` : ""}
      ${item.detail ? `<dt>Diagnostic</dt><dd>${esc(item.detail)}</dd>` : ""}
      ${item.reviewed_at != null ? `<dt>Reviewed</dt><dd>${esc(item.reviewed_by)} · ${hccUtc(item.reviewed_at)}</dd><dt>Resolution</dt><dd>${esc(item.resolution || "No note")}</dd>` : ""}</dl>
      <div class="row">${state.mode === "inbox" && item.kind === "telex" && /^[A-Z0-9]{1,8}$/.test(item.callsign || "") ? `<button class="btn small" type="button" id="hccReply" ${available(item.station) ? "" : "disabled"}>Reply</button>` : ""}
      ${reviewable ? '<button class="btn small ghost" type="button" id="hccReview">Mark reviewed</button>' : ""}</div>`;
    if (el("hccReply")) el("hccReply").onclick = () => compose(item);
    if (el("hccReview")) el("hccReview").onclick = () => review(item);
  }

  function paintRows(data) {
    records = data.rows;
    if (!records.some(r => r.ref === selected)) selected = null;
    rows.innerHTML = records.map(record => `<tr class="${selected === record.ref ? "hcc-selected" : ""}">
      <td class="mono">${esc(hccUtc(record.at))}</td><td><button class="hcc-open" type="button" data-hcc-ref="${esc(record.ref)}" aria-pressed="${selected === record.ref}">${esc(lookup(record))}</button></td>
      <td>${esc(record.kind || "Unavailable")}</td><td>${statusMarkup(record)}</td></tr>`).join("");
    rows.querySelectorAll("button").forEach(button => { button.onclick = () => {
      selected = button.dataset.hccRef;
      paintRows(data);
      const newButton = Array.from(rows.querySelectorAll("button")).find(b => b.dataset.hccRef === selected);
      newButton?.focus({ preventScroll: true });
      if (matchMedia("(max-width: 830px)").matches) el("hccDetail").scrollIntoView({ block: "start" });
    }; });
    el("hccPage").textContent = `Page ${data.page}`;
    el("hccPrev").disabled = data.page <= 1;
    el("hccNext").disabled = !data.has_more;
    paintDetail();
  }

  async function load(refreshStations = false, quiet = false) {
    if (!valid()) return;
    controller?.abort();
    const current = controller = new AbortController();
    const opts = { signal: current.signal, cache: "no-store" };
    if (!quiet) say("Loading saved records…");
    try {
      const params = new URLSearchParams({ ...state.filters[state.mode], source: state.mode, page: String(page) });
      const results = await Promise.all([
        (refreshStations || !csrf || state.mode === "stations") ? api(HCC_PATH + "/stations", opts) : null,
        state.mode !== "stations" ? api(HCC_PATH + "/audit?" + params, opts) : null
      ]);
      if (!valid() || current.signal.aborted) return;
      if (results[0]) { stations = results[0].stations; canConfigure = results[0].can_configure; csrf = results[0].csrf_token; paintStations(); }
      if (results[1]) paintRows(results[1]);
      say(results[1] && !records.length ? "No matching journal entries." : results[0]?.staging ? "Test site · relay transport is disabled." : "");
    } catch (error) {
      if (current.signal.aborted || !valid()) return;
      if (error.status === 403) {
        closeStaffHoppie(true);
        const signedIn = S.authPilot;
        show("dashboard");
        toast("Your Communications Center access has ended.");
        const auth = await api("/api/auth/me", { cache: "no-store" }).catch(() => null);
        if (auth && S.authPilot === signedIn) { S.me = S.authPilot = auth.pilot; applyAuth(); }
        return;
      }
      say(error.message, true);
      rows.replaceChildren(); records = []; selected = null; paintDetail();
    }
  }

  function switchView(mode) {
    state.mode = mode; page = 1; selected = null; records = [];
    root.querySelectorAll("[data-hcc-view]").forEach(button => button.setAttribute("aria-pressed", button.dataset.hccView === mode));
    el("hccDescription").textContent = HCC_COPY[mode];
    el("hccJournal").hidden = filters.hidden = mode === "stations";
    el("hccStations").hidden = mode !== "stations";
    rows.replaceChildren(); paintDetail();
    el("hccPage").textContent = "";
    el("hccPrev").disabled = el("hccNext").disabled = true;
    for (const field of filters.elements) if (field.name) option(field.name, state.filters[mode]?.[field.name]);
    load(true);
  }

  function openDialog(title, content) {
    dialog.innerHTML = `<div class="hcc-dialog-head"><h3 id="hccDialogTitle">${title}</h3><button class="btn small ghost" id="hccClose" type="button">Close</button></div>${content}`;
    el("hccClose").onclick = () => dialog.close();
    dialog.showModal();
  }

  function compose(item) {
    if (item ? !available(item.station) : !stations.some(s => s.can_send)) return;
    const eligible = stations.filter(s => s.can_send);
    openDialog(item ? "Reply to incoming TELEX" : "Compose TELEX", `<form id="hccDraft" class="hcc-draft">
      <div class="row"><label>Sending station<select name="station">${eligible.map(s => `<option ${s.station === item?.station ? "selected" : ""}>${esc(s.station)}</option>`).join("")}</select></label>
      <label>Aircraft callsign<input name="recipient" required maxlength="8" pattern="[A-Za-z0-9]{1,8}" value="${esc(item?.callsign || "")}" ${item ? "readonly" : ""}></label></div>
      <label>Message<textarea name="message" required maxlength="1000" rows="5" placeholder="CONTACT DISPATCH ON ARRIVAL."></textarea></label>
      <div class="row"><span class="muted">Printable ASCII and line breaks. Up to 1,000 characters.</span><button class="btn small" type="submit">Review transmission</button></div></form>
      <div id="hccConfirm" hidden><p class="hcc-route" id="hccConfirmRoute"></p><pre id="hccPreview"></pre>
      <p class="muted">Confirm that the station, callsign and text are correct.</p><div class="row"><button class="btn small" type="button" id="hccSend">Confirm &amp; send</button><button class="btn small ghost" type="button" id="hccEdit">Edit</button></div></div>
      <p id="hccResult" class="hcc-notice" role="status" aria-live="polite"></p>`);
    const form = el("hccDraft"), confirmBox = el("hccConfirm"), submit = el("hccSend"), edit = el("hccEdit"), result = el("hccResult");
    const close = el("hccClose");
    let packet;
    if (item) form.elements.station.disabled = true;
    form.onsubmit = event => {
      event.preventDefault();
      packet = { station: item?.station || form.elements.station.value, recipient: form.elements.recipient.value.trim().toUpperCase(),
        message: form.elements.message.value.replace(/\r\n/g, "\n").replace(/^[ \n]+|[ \n]+$/g, ""),
        request_id: crypto.randomUUID().replaceAll("-", ""), confirmed: true };
      if (item) packet.reply_to = Number(item.ref);
      form.hidden = true; confirmBox.hidden = false; result.textContent = "";
      el("hccConfirmRoute").textContent = `${packet.station} → ${packet.recipient}`;
      el("hccPreview").textContent = packet.message;
      submit.focus();
    };
    edit.onclick = () => { form.hidden = false; confirmBox.hidden = true; result.textContent = ""; form.elements.message.focus(); };
    submit.onclick = async () => {
      submit.disabled = edit.disabled = close.disabled = true;
      result.textContent = "Recording and submitting to Hoppie…";
      try {
        const outcome = await write("/send", packet);
        if (!valid() || !dialog.open) return;
        result.textContent = `${HCC_LABELS[outcome.status] || outcome.status}${outcome.detail ? ". " + outcome.detail : "."}${outcome.status === "sent" ? " Aircraft receipt is unknown." : ""}`;
        load(true, true);
      } catch (error) {
        if (!valid() || !dialog.open) return;
        result.textContent = error.message;
        submit.disabled = false; // The exact confirmed request ID is reused.
        if (error.status && error.status < 500) edit.disabled = false;
      } finally { close.disabled = false; }
    };
  }

  function review(item) {
    openDialog("Review message outcome", `<p class="hcc-route">${esc(lookup(item))}</p><p class="muted">${esc(status(item))}. Reviewing preserves the outcome and sends no message.</p>
      <form id="hccReviewForm" class="hcc-draft"><label>Resolution note (optional)<textarea name="note" rows="3" maxlength="500"></textarea></label><button type="submit" class="btn small">Save review</button></form><p class="hcc-notice" id="hccResult" role="status"></p>`);
    el("hccReviewForm").onsubmit = async event => {
      event.preventDefault();
      const form = event.currentTarget;
      const button = form.querySelector("button"); button.disabled = true;
      try { await write("/review", { source: state.mode, ref: item.ref, note: form.elements.note.value });
        if (valid()) { dialog.close(); load(true); } }
      catch (error) { if (valid()) { el("hccResult").textContent = error.message; button.disabled = false; } }
    };
  }

  function schedule() {
    clearInterval(timer);
    if (state.auto && valid() && !document.hidden) timer = setInterval(() => load(true, true), 12000);
  }
  dialog.addEventListener("close", () => { dialog.replaceChildren(); });
  dialog.addEventListener("cancel", event => { if (el("hccClose")?.disabled) event.preventDefault(); });
  root.querySelectorAll("[data-hcc-view]").forEach(button => button.onclick = () => switchView(button.dataset.hccView));
  filters.onsubmit = event => { event.preventDefault(); state.filters[state.mode] = Object.fromEntries(new FormData(filters)); page = 1; selected = null; load(); };
  el("hccReset").onclick = () => { delete state.filters[state.mode]; switchView(state.mode); };
  el("hccRefresh").onclick = () => load(true);
  el("hccAuto").onchange = event => { state.auto = event.target.checked; schedule(); };
  el("hccPrev").onclick = () => { if (page > 1) { page--; load(); } };
  el("hccNext").onclick = () => { page++; load(); };
  el("hccCompose").onclick = () => compose(null);
  document.addEventListener("visibilitychange", schedule);
  const leavePage = () => closeStaffHoppie();
  window.addEventListener("pagehide", leavePage);
  activeStaffHoppie = { close() {
    closed = true; clearInterval(timer); controller?.abort(); lifetime.abort(); document.removeEventListener("visibilitychange", schedule);
    window.removeEventListener("pagehide", leavePage);
    csrf = selected = null; records = []; stations = [];
    if (dialog.open) dialog.close(); root.remove();
  } };
  switchView(state.mode);
  schedule();
}
