/* Hoppie station operations use only Staff endpoints. Journal refresh never polls a station. */
let activeStaffHoppie = null;
let occConversationLaunch = null;

function launchOccConversation(flight, compose = false) {
  if (!hasCap("hoppie_comms") || !hccBooking(flight)) return;
  occConversationLaunch = { booking: hccBooking(flight), compose };
  show("hoppie");
}
let hoppieCenterPreferences = { mode: "all", auto: false, filters: {} };
const HCC_LABELS = { pending: "Pending", processing: "Processing", done: "Processed", ignored: "Ignored",
  review: "Requires review", reviewed: "Reviewed", sent: "Relay accepted", failed: "Transmission failed", unconfirmed: "Delivery unconfirmed",
  printer: "Printer only", available: "Available to native client", processed: "Processed locally" };
const COMMS_TRANSPORTS = { native: "Native PAC ACARS", hoppie: "Hoppie ACARS" };
const HCC_ORIGINS = { pilot: "Pilot", staff: "Staff", automated: "Automated", external: "External Hoppie sender" };
const hccRef = item => `${item.journal}:${item.ref}`;
const hccBooking = item => item?.pilot_id && item.booking_at > 0 ? JSON.stringify([item.pilot_id, item.booking_at]) : "";

function hccTransport(transport) {
  return Object.hasOwn(COMMS_TRANSPORTS, transport)
    ? `<span class="hcc-transport" data-transport="${transport}">${COMMS_TRANSPORTS[transport]}</span>` : "";
}

function hccSnippet(body) {
  if (body == null) return "Message content unavailable";
  const chars = Array.from(body.trim().replace(/\s+/g, " "));
  return chars.length > 96 ? chars.slice(0, 96).join("").trimEnd() + "…" : chars.join("") || "Empty message";
}

function hccSender(item) {
  if (item.origin === "staff") return `Staff · ${item.actor || item.station}`;
  if (item.origin === "pilot") return `Pilot · ${item.pilot_id || item.callsign}`;
  if (item.origin === "external") return `Hoppie sender · ${item.callsign}`;
  return `Automated · ${item.station}`;
}
const HCC_VIEWS = { all: "All traffic", inbox: "Incoming", outbox: "Outgoing", conversations: "Flight conversations", ops: "PACOPS acknowledgments", printer: "Flight printer", stations: "Stations" };
const HCC_COPY = { all: "Saved company traffic from PAC ACARS and Hoppie.",
  inbox: "Pilot downlinks and inbound Hoppie messages.",
  outbox: "Company uplinks and relay attempts. Aircraft receipt is unconfirmed.",
  conversations: "Messages for one booking, from earliest to latest.",
  ops: "Departure and arrival outcomes, including after filing. Older records may lack text or callsign.",
  printer: "Messages on active bookings. Filing or canceling a booking clears its active printer.",
  stations: "Polling and relay health for company stations. Automatic outbound services have their own settings." };
const HCC_PATH = "/api/staff/hoppie";

function closeStaffHoppie(forget = false) {
  if (activeStaffHoppie) activeStaffHoppie.close();
  activeStaffHoppie = null;
  if (forget) hoppieCenterPreferences = { mode: "all", auto: false, filters: {} };
}

function hccUtc(value) {
  return value == null ? "—" : aviation.stamp(Number(value));
}

function staffHoppieCenter(host = $("#staffBody")) {
  const view = host?.closest(".view");
  if (!view || view.hidden || !(hasCap("hoppie_comms") || S.me?.staff_observer)) return;
  closeStaffHoppie();
  const context = "Native PAC ACARS and Hoppie";
  const canConverse = hasCap("hoppie_comms");
  const state = hoppieCenterPreferences;
  host.innerHTML = `<section class="hcc" id="hccCenter" aria-labelledby="hccTitle">
    <div class="hcc-head"><div><h2 id="hccTitle">Communications Center</h2><p class="muted">${context}</p></div>
      <button class="btn" type="button" id="hccCompose" disabled>Compose message</button></div>
    <div class="hcc-station-strip" id="hccStationStrip" aria-live="polite"></div>
    <div class="hcc-nav" aria-label="Communications views">${Object.entries(HCC_VIEWS).filter(([key]) => canConverse || key !== "conversations").map(([key, label]) => `<button class="chip" type="button" data-hcc-view="${key}" aria-pressed="false">${label}</button>`).join("")}</div>
    <div class="hcc-toolbar"><p class="muted" id="hccDescription"></p><div class="row"><label class="hcc-check"><input id="hccAuto" type="checkbox"> Auto-refresh</label>
      <button class="btn small ghost" id="hccRefresh" type="button">Refresh</button></div></div>
    <p id="hccNotice" class="hcc-notice" role="status" aria-live="polite"></p>
    <form id="hccFilters" class="hcc-filters" aria-label="Filter journal">
      <label>Transport<select name="transport" aria-label="Transport"><option value="">All transports</option>${Object.entries(COMMS_TRANSPORTS).map(([key,label]) => `<option value="${key}">${label}</option>`).join("")}</select></label>
      <label id="hccDirection">Direction<select name="direction"><option value="">Both</option><option value="in">Incoming</option><option value="out">Outgoing</option></select></label>
      <label>Station<select name="station"><option value="">Any station</option><option>PACLD</option><option>PACOPS</option><option>PAC OCC</option><option>WX</option></select></label>
      <label>Callsign or flight number<input name="callsign" maxlength="24" placeholder="PGI402"></label>
      <label>Source<select name="origin"><option value="">Any source</option>${Object.entries(HCC_ORIGINS).map(([key,label]) => `<option value="${key}">${label}</option>`).join("")}</select></label>
      <label>Review state<select name="review_state"><option value="">Any review state</option><option value="unreviewed">Unreviewed</option><option value="reviewed">Reviewed</option></select></label>
      <label>Status<select name="status"><option value="">Any status</option>${Object.entries(HCC_LABELS).map(([key,v]) => `<option value="${key}">${v}</option>`).join("")}</select></label>
      <label>Message type<input name="kind" maxlength="24" pattern="[A-Za-z0-9_]{0,24}" placeholder="telex"></label>
      <label>From UTC<input name="after" type="datetime-local"></label><label>Through UTC<input name="through" type="datetime-local"></label>
      <label>Pilot ID<input name="pilot_id" maxlength="24" placeholder="PAC0001"></label>
      <label class="hcc-check"><input name="attention" value="1" type="checkbox"> Needs attention</label>
      <div class="row"><button class="btn small" type="submit">Apply</button><button class="btn small ghost" id="hccReset" type="button">Reset</button></div>
    </form>
    <div id="hccStations" class="hcc-station-grid" hidden></div>
    <div id="hccConversationPicker" class="hcc-conversation-picker" hidden>
      <label for="hccConversation">Flight booking</label>
      <select id="hccConversation"></select>
      <div class="row" id="hccFlightsNav" hidden>
        <button class="btn small ghost" id="hccFlightsPrev" type="button">Previous bookings</button>
        <span class="muted" id="hccFlightsPage" aria-live="polite"></span>
        <button class="btn small ghost" id="hccFlightsNext" type="button">Next bookings</button>
      </div>
    </div>
    <section id="hccFlightInfo" class="hcc-detail occ-flight-info" aria-label="Flight context" hidden></section>
    <div id="hccJournal" class="hcc-grid">
      <div><div id="hccTable" class="hcc-table" tabindex="0" role="region" aria-label="Message results"><table><thead><tr><th scope="col">UTC</th><th scope="col">Message</th><th scope="col">Status</th></tr></thead><tbody id="hccRows"></tbody></table></div>
      <ol id="hccTimeline" class="hcc-timeline" aria-label="Flight conversation history" hidden></ol>
      <div class="hcc-page row"><button class="btn small ghost" id="hccPrev" type="button">Previous</button><span id="hccPage" aria-live="polite"></span><button class="btn small ghost" id="hccNext" type="button">Next</button></div></div>
      <section id="hccDetail" class="hcc-detail" aria-label="Message details"></section>
    </div>
    <dialog id="hccDialog" class="hcc-dialog" aria-labelledby="hccDialogTitle"></dialog>
  </section>`;
  const root = host.querySelector("#hccCenter");
  const el = id => root.querySelector("#" + id);
  const dialog = el("hccDialog"), filters = el("hccFilters"), rows = el("hccRows"), notice = el("hccNotice");
  const lifetime = new AbortController();
  const launch = occConversationLaunch;
  occConversationLaunch = null;
  let composeOnLoad = launch?.compose;
  let listPage = 1, conversation = "", flightInfoKey = "", flightInfoRequest;
  let page = state.page || 1, controller, closed = false, timer, stations = [], canConfigure = false, csrf, selected, records = [];
  const valid = () => !closed && root.isConnected && !view.hidden && (hasCap("hoppie_comms") || S.me?.staff_observer);
  const lookup = record => record.direction === "in" ? `${record.callsign || "—"} → ${record.station}` : `${record.station} → ${record.callsign || "—"}`;
  const status = record => HCC_LABELS[record.status] || record.status || "Unavailable";
  function statusMarkup(record, detail = false) {
    if (record.reviewed_at != null) {
      const reviewed = `<span class="tag grey">${HCC_LABELS.reviewed}</span>`;
      if (record.direction === "in" && record.status === "review") return reviewed;
      return `${esc(status(record))} ${reviewed}`;
    }
    const label = esc(status(record));
    if (record.journal === "native" && record.direction === "in") return `${label} <span class="tag amber">Requires review</span>`;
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
    el("hccCompose").disabled = !csrf;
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
    const detail = el("hccDetail"), item = records.find(record => hccRef(record) === selected);
    detail.toggleAttribute("data-message", !!item);
    if (!item) { detail.innerHTML = '<p class="muted">Select a message to read its details.</p>'; return; }
    const reviewable = item.reviewed_at == null && (item.status === "review" ||
      (["outbox", "ops"].includes(item.journal) && ["failed", "unconfirmed"].includes(item.status)) ||
      (item.journal === "native" && item.direction === "in" && item.attention !== 0));
    const replyable = item.direction === "in" && (item.transport === "native" ||
      (item.kind === "telex" && /^[A-Z0-9]{1,8}$/.test(item.callsign || "")));
    const offerNative = item.transport === "hoppie" && item.direction === "out" && item.pilot_id &&
      ["failed", "unconfirmed"].includes(item.status);
    const booking = canConverse && state.mode !== "conversations" && hccBooking(item);
    detail.innerHTML = `<h3>Message details</h3><p class="hcc-route">${esc(lookup(item))}</p>
      <div class="row">${hccTransport(item.transport)}${statusMarkup(item, true)}<span class="muted">${esc(item.classification || item.kind || "Unavailable")}</span></div>
      ${item.body == null ? '<p class="muted">Message content unavailable in this journal.</p>' : item.body === "" ? '<p class="muted">Empty message.</p>' : `<pre>${esc(item.body)}</pre>`}
      <dl class="hcc-facts"><dt>Recorded UTC</dt><dd>${hccUtc(item.at)}</dd><dt>Attempt UTC</dt><dd>${hccUtc(item.attempt_at)}</dd>
      <dt>Pilot</dt><dd>${item.pilot_id ? staffPilotLink(item.pilot_id, {at:item.booking_at || item.at}) : "Unavailable"}</dd><dt>Booking UTC</dt><dd>${hccUtc(item.booking_at)}</dd>
      <dt>Source</dt><dd>${esc(HCC_ORIGINS[item.origin])}</dd>
      ${item.flight_number ? `<dt>Flight</dt><dd>${esc(item.flight_number)}${item.registration ? " · " + esc(item.registration) : ""}</dd>` : ""}
      ${item.sector_id ? `<dt>Dated sector</dt><dd>${esc(item.sector_id)}</dd>` : ""}
      ${item.contract_id ? `<dt>Contract</dt><dd>${esc(item.contract_id)}</dd>` : ""}
      <dt>Staff sender</dt><dd>${item.actor ? staffPilotLink(item.actor, {at:item.at}) : "Unavailable"}</dd><dt>Reference</dt><dd>${esc(item.ref)}</dd>
      ${item.native_reply_to || item.reply_to ? `<dt>In reply to</dt><dd>${esc(item.native_reply_to || item.reply_to)}</dd>` : ""}
      ${item.transport === "native" && item.direction === "out" && item.status === "available" ? `
        <dt>Priority</dt><dd>${item.priority === "urgent" ? "Urgent" : "Normal"}</dd>
        <dt>Pilot response</dt><dd>${item.response_requested ? "Requested" : "Optional"}</dd>
        <dt>Client receipt UTC</dt><dd>${hccUtc(item.received_at)}</dd><dt>Pilot read UTC</dt><dd>${hccUtc(item.read_at)}</dd>` : ""}
      ${item.printer_status && item.transport === "hoppie" ? "<dt>Native printer</dt><dd>Available to native client</dd>" : ""}
      ${item.detail ? `<dt>Diagnostic</dt><dd>${esc(item.detail)}</dd>` : ""}
      ${item.reviewed_at != null ? `<dt>Reviewed</dt><dd>${staffPilotLink(item.reviewed_by, {at:item.reviewed_at})} · ${hccUtc(item.reviewed_at)}</dd><dt>Resolution</dt><dd>${esc(item.resolution || "No note")}</dd>` : ""}</dl>
      <div class="row">${replyable ? '<button class="btn small" type="button" id="hccReply">Reply</button>' : ""}
      ${offerNative ? '<button class="btn small ghost" type="button" id="hccAlternative">Review native alternative</button>' : ""}
      ${reviewable ? '<button class="btn small ghost" type="button" id="hccReview">Mark reviewed</button>' : ""}
      ${booking ? '<button class="btn small ghost" type="button" id="hccOpenConversation">Open flight conversation</button>' : ""}</div>`;
    if (el("hccReply")) el("hccReply").onclick = () => compose(item);
    if (el("hccAlternative")) el("hccAlternative").onclick = () => compose(item, "native");
    if (el("hccReview")) el("hccReview").onclick = () => review(item);
    if (booking) el("hccOpenConversation").onclick = () => switchView("conversations", booking);
  }

  function paintRows(data) {
    records = data?.rows || [];
    if (!records.some(r => hccRef(r) === selected)) selected = null;
    const inConversation = state.mode === "conversations";
    const target = inConversation ? el("hccTimeline") : rows;
    const routeButton = item => `<button class="hcc-open" type="button" data-hcc-ref="${esc(hccRef(item))}"
      aria-pressed="${selected === hccRef(item)}">${esc(lookup(item))}</button>`;
    target.innerHTML = records.map(item => inConversation ? `
      <li class="hcc-detail ${selected === hccRef(item) ? "hcc-selected" : ""}">
        <div class="hcc-event-head"><strong>${esc(hccSender(item))}</strong><time class="mono">${esc(hccUtc(item.at))}</time></div>
        <div class="row">${hccTransport(item.transport)}${statusMarkup(item, true)}${item.priority === "urgent" ? '<span class="tag red">Urgent</span>' : ""}${item.response_requested ? '<span class="tag amber">Response requested</span>' : ""}</div>
        ${item.body ? `<pre>${esc(item.body)}</pre>` : `<p class="muted">${esc(hccSnippet(item.body))}</p>`}
        ${routeButton(item)}
      </li>` : `
      <tr class="${selected === hccRef(item) ? "hcc-selected" : ""}">
        <td class="mono">${esc(hccUtc(item.at))}</td>
        <td>${routeButton(item)}<div class="hcc-message-meta">${hccTransport(item.transport)}
          <small class="muted">${esc(item.kind || "Unavailable")}</small>${item.priority === "urgent" ? '<span class="tag red">Urgent</span>' : ""}</div>
          <p class="hcc-snippet" data-hcc-preview>${esc(hccSnippet(item.body))}</p></td>
        <td>${statusMarkup(item)}</td>
      </tr>`).join("");
    target.querySelectorAll("button").forEach(button => { button.onclick = () => {
      selected = button.dataset.hccRef;
      paintRows(data);
      Array.from(target.querySelectorAll("button")).find(b => b.dataset.hccRef === selected)?.focus({ preventScroll: true });
      if (matchMedia("(max-width: 830px)").matches) el("hccDetail").scrollIntoView({ block: "start" });
    }; });
    el("hccPage").textContent = data ? `Page ${data.page}` : "";
    el("hccPrev").disabled = !data || data.page <= 1;
    el("hccNext").disabled = !data?.has_more || data.page >= 1000;
    paintDetail();
  }

  function showFlightInfo(flight) {
    const root = el("hccFlightInfo"), key = hccBooking(flight);
    if (key === flightInfoKey) return;
    flightInfoKey = key;
    flightInfoRequest?.abort();
    root.replaceChildren();
    root.hidden = !key;
    if (!key) return;
    const current = flightInfoRequest = new AbortController();
    root.textContent = "Loading flight context…";
    api(OCC_FLIGHT_API + occFlightParams(flight), { signal: current.signal, cache: "no-store" }).then(data => {
      if (valid() && !current.signal.aborted) renderOccFlight(root, data);
    }).catch(error => {
      if (valid() && !current.signal.aborted) root.textContent = error.message;
    });
  }

  function paintConversations(data) {
    const picker = el("hccConversation");
    const options = [...data.flights];
    if (data.flight && !options.some(item => hccBooking(item) === conversation)) options.unshift(data.flight);
    picker.replaceChildren(new Option("Select a flight booking", ""));
    for (const flight of options) {
      const route = flight.dep && flight.arr ? `${flight.dep} → ${flight.arr}` : "Route unavailable";
      picker.add(new Option(`${hccUtc(flight.booking_at)} · ${flight.flight_number || "Flight number unavailable"} · ${route} · ${flight.pilot_id} · ${flight.active ? "Active" : "Historical"}`, hccBooking(flight)));
    }
    picker.value = hccBooking(data.flight);
    picker.disabled = !options.length;
    el("hccFlightsPage").textContent = `Bookings page ${data.list_page}`;
    el("hccFlightsNav").hidden = data.list_page <= 1 && !data.more_flights;
    el("hccFlightsPrev").disabled = data.list_page <= 1;
    el("hccFlightsNext").disabled = !data.more_flights || data.list_page >= 1000;
    paintRows(data.history);
    showFlightInfo(data.flight);
    if (composeOnLoad) {
      composeOnLoad = false;
      if (data.flight?.active) compose(null, "", hccBooking(data.flight), true);
      else toast("This booking is no longer available for a new company message.");
    }
  }

  async function load(refreshStations = false, quiet = false) {
    if (!valid()) return;
    controller?.abort();
    const current = controller = new AbortController();
    const opts = { signal: current.signal, cache: "no-store" };
    if (!quiet) say("Loading saved records…");
    el("hccPrev").disabled = el("hccNext").disabled = true;
    el("hccFlightsPrev").disabled = el("hccFlightsNext").disabled = true;
    const mode = state.mode;
    try {
      const params = new URLSearchParams({ ...state.filters[mode], source: mode, page: String(page) });
      if (mode !== "all") params.delete("direction");
      let path = mode === "stations" ? "" : "/audit?" + params;
      if (mode === "conversations") {
        const booking = new URLSearchParams({ page, list_page: listPage });
        if (conversation) {
          const [pilot, at] = JSON.parse(conversation);
          booking.set("pilot_id", pilot);
          booking.set("booking_at", at);
        }
        path = "/conversations?" + booking;
      }
      const results = await Promise.all([
        (refreshStations || !csrf || mode === "stations") ? api(HCC_PATH + "/stations", opts) : null,
        path ? api(HCC_PATH + path, opts) : null
      ]);
      if (!valid() || current.signal.aborted) return;
      if (results[0]) { stations = results[0].stations; canConfigure = results[0].can_configure; csrf = results[0].csrf_token; paintStations(); }
      if (mode === "conversations") {
        const missingBooking = conversation && !results[1].flight;
        if (missingBooking) { conversation = ""; page = 1; }
        paintConversations(results[1]);
        say(missingBooking ? "That booking no longer has a retained conversation." :
          results[1].flight && !records.length ? "No messages on this page." : "");
      } else {
        if (results[1]) paintRows(results[1]);
        say(results[1] && !records.length ? "No matching journal entries." : results[0]?.staging ? "Test site · relay transport is disabled." : "");
      }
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
      paintRows(null);
    }
  }

  function switchView(mode, booking = "", restore = false) {
    if (!canConverse && mode === "conversations") mode = "all";
    state.mode = mode;
    page = restore ? state.page || 1 : 1;
    listPage = restore ? state.listPage || 1 : 1;
    selected = restore ? state.selected : null;
    conversation = restore && mode === "conversations" ? state.conversation || "" : booking;
    root.querySelectorAll("[data-hcc-view]").forEach(button => button.setAttribute("aria-pressed", button.dataset.hccView === mode));
    el("hccDescription").textContent = HCC_COPY[mode];
    const inConversation = mode === "conversations";
    showFlightInfo(null);
    el("hccJournal").hidden = mode === "stations";
    filters.hidden = mode === "stations" || inConversation;
    el("hccDirection").hidden = filters.elements.direction.disabled = mode !== "all";
    el("hccStations").hidden = mode !== "stations";
    el("hccTable").hidden = inConversation;
    el("hccTimeline").hidden = el("hccConversationPicker").hidden = !inConversation;
    el("hccConversation").replaceChildren();
    el("hccFlightsPage").textContent = "";
    el("hccFlightsNav").hidden = true;
    el("hccFlightsPrev").disabled = el("hccFlightsNext").disabled = true;
    paintRows(null);
    for (const field of filters.elements) if (field.name) option(field.name, state.filters[mode]?.[field.name]);
    load(true);
  }

  function openDialog(title, content) {
    dialog.innerHTML = `<div class="hcc-dialog-head"><h3 id="hccDialogTitle">${title}</h3><button class="btn small ghost" id="hccClose" type="button">Close</button></div>${content}`;
    el("hccClose").onclick = () => dialog.close();
    dialog.showModal();
  }

  function compose(item, alternative, booking = "", exact = false) {
    const reply = item?.direction === "in";
    const eligible = stations.filter(s => s.can_send);
    openDialog(reply ? "Reply to company message" : "Compose company message", `
      <form id="hccDraft" class="hcc-draft">
        <label>Flight<select name="flight" aria-label="Flight" disabled><option value="">External Hoppie address</option></select></label>
        <label>Transport<select name="transport" aria-label="Transport">
          <option value="auto">${reply ? "Reply on originating transport" : "Use flight preference"}</option>
          ${Object.entries(COMMS_TRANSPORTS).map(([key,label]) => `<option value="${key}">${label}</option>`).join("")}
        </select></label>
        <p id="hccFlightContext" class="muted hcc-notice"></p>
        <div class="row" id="hccHoppieFields"><label>Sending station<select name="station">${eligible.map(s =>
          `<option ${s.station === item?.station ? "selected" : ""}>${esc(s.station)}</option>`).join("")}</select></label>
          <label id="hccCallsignField">Aircraft callsign<input name="recipient" maxlength="8" pattern="[A-Za-z0-9]{1,8}"
            value="${esc(reply ? item.callsign : "")}" ${reply ? "readonly" : ""}></label></div>
        <label>Message<textarea name="message" required maxlength="1000" rows="5">${esc(alternative ? item.body || "" : "")}</textarea></label>
        <div id="hccNativeOptions" hidden>
          <div class="row"><label>Priority<select name="priority" aria-label="Priority"><option value="normal">Normal</option><option value="urgent">Urgent</option></select></label>
            <label><input type="checkbox" name="responseRequested"> Request a pilot response</label></div>
          <div class="row"><label>Message template<select name="template" aria-label="Message template"><option value="">New or no template</option></select></label>
            <label>Template name<input name="templateName" maxlength="60"></label>
            <button class="btn small ghost" id="hccSaveTemplate" type="button">Save template</button></div>
        </div>
        <div class="row"><button class="btn small" id="hccPreviewButton" type="submit" disabled>Review transmission</button></div>
      </form>
      <div id="hccConfirm" hidden><p class="hcc-route" id="hccConfirmRoute"></p><p id="hccConfirmOptions" class="muted" hidden></p><pre id="hccPreview"></pre>
        <p class="muted">Confirm that the destination and message are correct. Aircraft receipt is unconfirmed.</p>
        <div class="row"><button class="btn small" type="button" id="hccSend">Confirm &amp; send</button>
          <button class="btn small ghost" type="button" id="hccEdit">Edit</button>
          <button class="btn small ghost" type="button" id="hccTryNative" hidden>Review native alternative</button></div>
      </div>
      <p id="hccResult" class="hcc-notice" role="status" aria-live="polite"></p>`);
    const form = el("hccDraft"), fields = form.elements, confirmBox = el("hccConfirm");
    const submit = el("hccSend"), edit = el("hccEdit"), result = el("hccResult"), close = el("hccClose");
    const preview = el("hccPreviewButton"), tryNative = el("hccTryNative");
    let packet, flights = [], templates = [];
    const flight = () => flights.find((_, i) => String(i) === fields.flight.value);
    const matchingFlight = f => hccBooking(f) === (item ? hccBooking(item) : booking);
    const updateRoute = () => {
      const f = flight();
      const resolved = fields.transport.value === "auto" ? (reply ? item.transport : f?.effective_preference) : fields.transport.value;
      el("hccHoppieFields").hidden = resolved !== "hoppie";
      el("hccNativeOptions").hidden = resolved !== "native";
      el("hccCallsignField").hidden = !!f && !reply;
      fields.recipient.disabled = resolved !== "hoppie" || (!!f && !reply);
      fields.recipient.required = resolved === "hoppie" && !f;
      fields.station.disabled = reply && resolved === "hoppie" && item.transport === "hoppie";
      el("hccFlightContext").textContent = f ?
        `Flight preference: ${COMMS_TRANSPORTS[f.effective_preference]}${f.preference_override ? " (flight override)" : ""}. ` +
        `Native tracking: ${f.native_tracking === "connected" ? "connected" : "offline or unknown"}. ` +
        (f.hoppie_associated ? `Hoppie callsign: ${f.callsign}. Relay connectivity and cockpit receipt are unknown.` :
          "No unique Hoppie callsign is associated with this booking.") : "";
    };
    fields.transport.value = alternative || (reply ? "auto" : "hoppie");
    fields.flight.onchange = () => {
      fields.transport.value = flight() ? "auto" : "hoppie";
      updateRoute();
    };
    fields.transport.onchange = updateRoute;
    const selectedTemplate = () => templates.find(t => t.id === fields.template.value);
    const paintTemplates = (items, selectedId = "") => {
      if (!form.isConnected) return;
      templates = items;
      fields.template.replaceChildren(new Option("New or no template", ""), ...items.map(t => new Option(t.name, t.id)));
      fields.template.value = selectedId;
    };
    fields.template.onchange = () => {
      const template = selectedTemplate();
      fields.templateName.value = template?.name || "";
      if (template) {
        fields.message.value = template.body;
        fields.priority.value = template.priority;
        fields.responseRequested.checked = template.response_requested;
      }
    };
    const loadTemplates = () => api(HCC_PATH + "/templates", { signal: lifetime.signal, cache: "no-store" });
    loadTemplates().then(({templates}) => paintTemplates(templates)).catch(() => {});
    el("hccSaveTemplate").onclick = async event => {
      const button = event.currentTarget, selected = selectedTemplate();
      button.disabled = true;
      try {
        const { template } = await write("/templates", {id: selected?.id, updated_at: selected?.updated_at,
          name: fields.templateName.value.trim(), body: fields.message.value.trim(), priority: fields.priority.value,
          response_requested: fields.responseRequested.checked});
        const refreshed = await loadTemplates();
        paintTemplates(refreshed.templates, template.id);
        result.textContent = "Template saved.";
      } catch (error) { if (form.isConnected) result.textContent = error.message; }
      finally { button.disabled = false; }
    };
    updateRoute();
    const [pilot_id, booking_at] = exact ? JSON.parse(booking) : [];
    const query = exact ? "?" + new URLSearchParams({ pilot_id, booking_at }) : "";
    api(HCC_PATH + "/flights" + query, { signal: lifetime.signal, cache: "no-store" }).then(data => {
      if (!valid() || !form.isConnected) return;
      flights = data.flights;
      const selected = flights.findIndex(matchingFlight);
      for (const [index, f] of flights.entries()) {
        fields.flight.add(new Option(`${f.flight_number || f.callsign} · ${f.dep || "—"}–${f.arr || "—"} · ${f.pilot_id}`, index));
      }
      if (selected >= 0) {
        fields.flight.value = String(selected);
        if (!item) fields.transport.value = "auto";
      }
      if (exact && selected < 0) {
        result.textContent = "The selected booking is no longer available. Choose a current flight.";
        return;
      }
      fields.flight.disabled = exact || reply || !!alternative;
      fields.transport.querySelector('[value="native"]').disabled = reply && selected < 0;
      updateRoute();
      preview.disabled = false;
    }).catch(error => {
      if (form.isConnected) result.textContent = error.message;
      if (error.status === 403 && valid()) load(true, true);
    });
    form.onsubmit = async event => {
      event.preventDefault();
      const f = flight();
      const draft = { transport: fields.transport.value, station: fields.station.value,
        recipient: fields.recipient.value.trim().toUpperCase(),
        message: fields.message.value.replace(/\r\n/g, "\n").trim(),
        pilot_id: reply ? (item.pilot_id ?? null) : (f?.pilot_id ?? null),
        booking_at: reply ? (item.booking_at ?? null) : (f?.booking_at ?? null) };
      if (reply) draft.reply_ref = hccRef(item);
      if (!el("hccNativeOptions").hidden) {
        draft.priority = fields.priority.value;
        draft.response_requested = fields.responseRequested.checked;
      }
      if (!draft.message) { result.textContent = "Enter a message."; return; }
      result.textContent = "Checking the destination…";
      preview.disabled = true;
      try {
        const { route } = await write("/preview", draft);
        if (!form.isConnected) return;
        packet = { ...draft, route, confirmed: true, request_id: browserUUID().replaceAll("-", "") };
        form.hidden = true; confirmBox.hidden = false; result.textContent = "";
        const booking = route.pilot_id ? ` · ${route.pilot_id} · ${route.flight_number || "original booking"}` : "";
        el("hccConfirmRoute").textContent = `${COMMS_TRANSPORTS[route.transport]} · ${route.station} → ${route.recipient}${booking}`;
        const options = el("hccConfirmOptions");
        options.hidden = route.transport !== "native";
        options.textContent = `${packet.priority === "urgent" ? "Urgent" : "Normal"} priority · ${packet.response_requested ? "Response requested" : "Response optional"}`;
        el("hccPreview").textContent = packet.message;
        submit.focus();
      } catch (error) {
        if (form.isConnected) result.textContent = error.message;
      } finally { preview.disabled = false; }
    };
    edit.onclick = () => { form.hidden = false; confirmBox.hidden = true; result.textContent = ""; fields.message.focus(); };
    tryNative.onclick = () => {
      tryNative.hidden = true;
      submit.disabled = edit.disabled = false;
      fields.transport.value = "native";
      updateRoute();
      edit.onclick();
    };
    submit.onclick = async () => {
      submit.disabled = edit.disabled = close.disabled = true;
      result.textContent = "Recording the message…";
      try {
        const outcome = await write("/send", packet);
        if (!valid() || !form.isConnected) return;
        result.textContent = `${HCC_LABELS[outcome.status] || outcome.status}${outcome.detail ? ". " + outcome.detail : "."}${outcome.status === "sent" ? " Aircraft receipt is unknown." : ""}`;
        tryNative.hidden = !(flight() && packet.route.transport === "hoppie" && ["failed", "unconfirmed"].includes(outcome.status));
        load(true, true);
      } catch (error) {
        if (!valid() || !form.isConnected) return;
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
      try { await write("/review", { source: item.journal, ref: item.ref, note: form.elements.note.value });
        refreshStaffNotifications(true);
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
  filters.onsubmit = event => {
    event.preventDefault();
    state.filters[state.mode] = Object.fromEntries(new FormData(filters));
    page = 1;
    paintRows(null);
    load();
  };
  el("hccConversation").onchange = event => {
    conversation = event.target.value;
    showFlightInfo(null);
    page = 1;
    paintRows(null);
    load();
  };
  el("hccFlightsPrev").onclick = () => { if (listPage > 1) { listPage--; load(); } };
  el("hccFlightsNext").onclick = () => { listPage++; load(); };
  el("hccReset").onclick = () => { delete state.filters[state.mode]; switchView(state.mode); };
  el("hccRefresh").onclick = () => { showFlightInfo(null); load(true); };
  el("hccAuto").onchange = event => { state.auto = event.target.checked; schedule(); };
  el("hccPrev").onclick = () => { if (page > 1) { page--; load(); } };
  el("hccNext").onclick = () => { page++; load(); };
  el("hccCompose").onclick = () => compose(null, "", conversation);
  document.addEventListener("visibilitychange", schedule);
  const leavePage = () => closeStaffHoppie();
  window.addEventListener("pagehide", leavePage);
  activeStaffHoppie = { close() {
    Object.assign(state, {page, listPage, selected, conversation});
    closed = true; clearInterval(timer); controller?.abort(); flightInfoRequest?.abort(); lifetime.abort(); document.removeEventListener("visibilitychange", schedule);
    window.removeEventListener("pagehide", leavePage);
    csrf = selected = null; records = []; stations = [];
    if (dialog.open) dialog.close(); root.remove();
  } };
  switchView(launch ? "conversations" : state.mode, launch?.booking, !launch);
  schedule();
}
