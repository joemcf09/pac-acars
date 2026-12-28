/* ---------------------------------------------------------------- company: P&L, CEO desk, fleet market, complaints, roles */
function plStatement(list) {
  if (!list || !list.length) return "";
  const m = list[0], rows = (obj, sign) => Object.entries(obj).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="r ${moneyCls(sign * v)}">${money(sign * v)}</td></tr>`).join("");
  const opts = list.map((x, i) => `<option value="${i}">${new Date(x.month + "-02").toLocaleString("en-US", { month: "long", year: "numeric" })}</option>`).join("");
  return `<section class="panel pl-panel"><h2>Profit and loss statement <select id="plMonth" class="pl-pick">${opts}</select></h2><div id="plBody">${plTable(m)}</div></section>`;
}
function plTable(m) {
  const line = (obj, sign) => Object.entries(obj).map(([k, v]) => `<tr><td class="ind">${esc(k)}</td><td class="r">${money(sign * v)}</td></tr>`).join("");
  const sum = o => Object.values(o).reduce((a, b) => a + b, 0);
  return `<table class="fin-table pl-table"><tbody>
    <tr class="pl-h"><td>Freight revenue <span class="muted">(${m.flights} flights)</span></td><td class="r"><b>${money(m.revenue)}</b></td></tr>
    <tr class="pl-h"><td>Operating costs</td><td class="r">${money(-sum(m.operating))}</td></tr>${line(m.operating, -1)}
    ${m.ferries ? `<tr><td class="muted">${m.ferries} automatic ferries included in operating costs</td><td class="r muted">${money(m.ferry_cost)}</td></tr>` : ""}
    <tr class="pl-t"><td>Operating profit</td><td class="r ${moneyCls(m.operating_profit)}"><b>${money(m.operating_profit)}</b></td></tr>
    ${Object.keys(m.people).length ? `<tr class="pl-h"><td>Paid to pilots</td><td class="r">${money(-sum(m.people))}</td></tr>${line(m.people, -1)}` : ""}
    ${Object.keys(m.other).length ? `<tr class="pl-h"><td>Fleet and company</td><td class="r">${money(sum(m.other))}</td></tr>${line(m.other, 1)}` : ""}
    <tr class="pl-t"><td>Net result</td><td class="r ${moneyCls(m.net)}"><b>${money(m.net)}</b></td></tr></tbody></table>`;
}
document.addEventListener("change", e => { if (e.target.id === "plMonth" && S.fin) $("#plBody").innerHTML = plTable(S.fin.statements[+e.target.value]); });
const cDate = t => t ? new Date(t * 1000).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }) : "never";
async function loadCrewRest() {
  const el = $("#crewRestNote"); if (!el) return;
  try {
    const d = await api("/api/crew-rest"), m = d.me;
    el.innerHTML = m.away ? `<div class="notice crew-rest ${m.kind === "own" && m.night > 1 ? "warn" : ""}"><b>🛏 Crew rest · ${esc(m.station)}</b> ${esc(m.text)}</div>` : "";
  } catch (e) { el.innerHTML = ""; }
}
async function staffCeo() {
  const body = $("#staffBody"); body.innerHTML = `<p class="muted">Loading the CEO desk…</p>`;
  let d; try { d = await api("/api/staff/ceo"); } catch (e) { body.innerHTML = `<div class="notice err">${esc(e.message)}</div>`; return; }
  if (!body.isConnected) return;   // another tab was opened while this one loaded
  const hubs = d.hubs.map(h => `<div class="ceo-hub${h.visited_this_quarter ? " done" : ""}"><div class="ceo-hub-h"><b>${esc(h.icao)}</b> ${esc(h.city)}${h.visited_this_quarter ? '<span class="tag green">Visited this quarter</span>' : '<span class="tag amber">Visit due</span>'}</div>
    <div class="ceo-hub-s"><span>Waiting<b>${h.waiting} · ${fmt(h.waiting_lbs)} lb</b></span><span>On time (30 days)<b>${h.on_time_pct == null ? "–" : h.on_time_pct + "%"}</b></span><span>Arrivals<b>${h.arrivals_30d}</b></span></div>
    <div class="muted">Aircraft here: ${Object.entries(h.aircraft).map(([k, v]) => `${v} ${esc(k.toLowerCase())}`).join(", ") || "none"} · last visit ${cDate(h.last_visit)}</div>
    ${d.location === h.icao ? `<div class="ceo-here">📍 You're here</div>` : `<button class="btn ghost small" type="button" data-travel="${esc(h.icao)}">Travel here</button>`}<div class="ceo-travel" data-travel-box="${esc(h.icao)}"></div></div>`).join("");
  const acc = d.accounts.length ? d.accounts.map(a => `<tr><td><b>${esc(a.shipper)}</b></td><td><span class="tag ${a.tier === "At risk" ? "" : "amber"}">${esc(a.tier)}</span> ${a.score}</td><td>${a.on_time} on time · ${a.late} late · ${a.failed} failed${a.rolled ? ` · <span title="Orders nobody flew before their deadline: −${a.rolled_cost ?? 0} points in total (capped)">${a.rolled} not flown</span>` : ""}</td><td>${a.station ? `Fly to <b>${esc(a.station)}</b>` : "–"}</td></tr>`).join("")
    : `<tr><td colspan="4" class="muted">Every shipper is in good standing. Nobody needs a visit.</td></tr>`;
  body.innerHTML = `<p class="muted">Your work as CEO. You're at <b>${esc(d.location || "–")}</b>. Arriving at a hub counts as a hub visit, however you get there: fly a PAC flight, ride along on a freighter, buy a commercial ticket or charter a jet (use <b>Travel here</b>). Arriving at a struggling shipper's home station and their standing goes up by ${d.visit_bonus} for ${d.visit_days} days. Company cash: <b>${money(d.cash)}</b>.</p>
    <h3>Hub visits <span class="muted">(aim for every hub each quarter)</span></h3><div class="ceo-hubs">${hubs}</div>
    <div id="ceoRest"></div>
    ${(() => { const n = d.hub_network; if (!n) return "";
      return `<h3>Hub network <span class="muted">(${n.count} of ${n.max} hubs · opening one costs ${money(n.open_cost)} up front and ${money(n.monthly_cost)} a month)</span></h3>
      ${n.opened.length ? `<p class="muted">Opened by PAC: ${n.opened.map(o => `<b>${esc(o.icao)}</b> ${esc(o.city)} <button class="btn ghost small" type="button" data-hub-close="${esc(o.icao)}">Close</button>`).join(" · ")}</p>` : ""}
      <p class="muted" style="margin:4px 0">Where PAC already flies most (last 90 days):</p>
      <div class="row" style="flex-wrap:wrap;gap:8px">${n.candidates.length ? n.candidates.map(c => `<button class="btn ghost small" type="button" data-hub-open="${esc(c.icao)}" title="${c.arrivals_90d} arrivals by ${c.pilots} pilots in 90 days">Open ${esc(c.icao)} · ${esc(c.city)} (${c.arrivals_90d} arr.)</button>`).join("") : `<span class="muted">No candidates yet.</span>`}</div>
      <div class="row" style="gap:8px;margin-top:8px"><input id="hubIcao" placeholder="Or any airport ICAO" maxlength="4" style="max-width:170px;text-transform:uppercase"><button class="btn small" type="button" id="hubOpenBtn">Open hub</button></div>`; })()}
    <h3>Key accounts that need you</h3><div class="table-wrap"><table class="fin-table"><thead><tr><th>Shipper</th><th>Standing</th><th>Last 90 days</th><th>Visit</th></tr></thead><tbody>${acc}</tbody></table></div>
    <h3>Letter from the CEO <span class="muted">(${new Date(d.letter.month + "-02").toLocaleString("en-US", { month: "long", year: "numeric" })})</span></h3>
    ${d.letter.posted ? `<p class="notice">Posted ${cDate(d.letter.posted)}${d.letter.discord_at ? ` and announced in Discord ${cDate(d.letter.discord_at)}` : ""}. This is the letter as you posted it: edit and post it again to replace it.${d.letter.fresh_draft ? ` <button class="btn ghost small" id="ceoFresh" type="button">Start over from a fresh draft</button>` : ""}</p>` : `<p class="muted">Drafted from last month's real numbers. Edit it to sound like you, then post it.</p>`}
    <textarea id="ceoLetter" rows="18" style="width:100%">${esc(d.letter.draft)}</textarea>
    <p class="row" style="align-items:center;gap:14px"><button class="btn" id="ceoPost" type="button">${d.letter.posted ? "Post the changes" : "Post the letter"}</button>
      ${d.letter.discord_ready ? `<label><input type="checkbox" id="ceoDiscord"${d.letter.discord_at ? "" : " checked"}> Announce it in Discord${d.letter.discord_at ? " again" : ""}</label>` : `<span class="muted">Discord: the PAC bot isn't connected, so the letter goes on the site only.</span>`}</p>
    <p class="muted" style="font-size:13px">A posted letter is pinned at the top of the home page for 3 weeks (pilots and visitors), and stays in Company news after that.</p>
    <h3>Pilot of the month</h3>${d.awards.length ? `<ul>${d.awards.map(a => `<li><b>${esc(new Date(a.month + "-02").toLocaleString("en-US", { month: "long", year: "numeric" }))}:</b> ${a.name ? `${esc(a.name)} · ${a.flights} flights, ${a.hours} h, ${a.smooth} smooth landings` : "nobody flew enough that month"}</li>`).join("")}</ul>` : `<p class="muted">Chosen automatically on the 1st of each month and announced in the news.</p>`}
    <h3>Recent visits</h3>${d.visits.length ? `<ul>${d.visits.map(v => `<li>${cDate(v.time)}: ${v.kind === "hub" ? `hub visit, ${esc(v.place)}` : `account visit to ${esc(v.shipper)} at ${esc(v.place)}`}</li>`).join("")}</ul>` : `<p class="muted">None yet.</p>`}`;
  const openHub = async icao => {
    icao = String(icao || "").toUpperCase().trim(); if (!icao) return;
    const n = d.hub_network || {};
    if (!confirm(`Open a PAC hub at ${icao}? It costs ${money(n.open_cost)} now and ${money(n.monthly_cost)} a month in station costs.`)) return;
    try { const r = await api("/api/staff/ceo/hub", { method: "POST", body: { icao } }); toast(`${r.city} is now a PAC hub.`); location.reload(); }
    catch (e) { toast(e.message); }
  };
  body.querySelectorAll("[data-hub-open]").forEach(b => b.onclick = () => openHub(b.dataset.hubOpen));
  if ($("#hubOpenBtn")) $("#hubOpenBtn").onclick = () => openHub($("#hubIcao").value);
  body.querySelectorAll("[data-hub-close]").forEach(b => b.onclick = async () => {
    if (!confirm(`Close the ${b.dataset.hubClose} hub? Its monthly station costs stop; the setup cost isn't refunded.`)) return;
    try { await api("/api/staff/ceo/hub", { method: "POST", body: { action: "close", icao: b.dataset.hubClose } }); location.reload(); } catch (e) { toast(e.message); }
  });
  body.querySelectorAll("[data-travel]").forEach(btn => btn.onclick = async () => {
    const to = btn.dataset.travel, box = body.querySelector(`[data-travel-box="${to}"]`);
    box.innerHTML = `<p class="muted">Your assistant is checking the options…</p>`;
    try {
      const q = await api(`/api/staff/ceo/travel?to=${encodeURIComponent(to)}`);
      box.innerHTML = `<p class="muted" style="margin:6px 0">${esc(q.from)} → ${esc(q.to)} · ${fmt(q.distance_nm)} nm</p>` + q.options.map(o => `<button class="ceo-trip" type="button" data-how="${esc(o.kind)}">
        <span><b>${esc(o.label)}</b><small>${esc(o.note)}</small></span><em>${o.cost ? money(o.cost) : "Free"}</em></button>`).join("");
      box.querySelectorAll("[data-how]").forEach(b2 => b2.onclick = async () => {
        try {
          const r = await api("/api/staff/ceo/travel", { method: "POST", body: { to, how: b2.dataset.how } });
          toast(`Arrived at ${r.location}${r.cost ? ` · ${money(r.cost)} executive travel` : ""}${r.visits.some(v => v.kind === "hub") ? " · hub visit logged" : ""}.`);
          staffCeo();
        } catch (e) { toast(e.message); }
      });
    } catch (e) { box.innerHTML = `<div class="notice err">${esc(e.message)}</div>`; }
  });
  api("/api/crew-rest").then(r => { const h = r.hq, el = $("#ceoRest"); if (el) el.innerHTML = `<h3>KCVG crew rest rooms <span class="muted">(${h.used} of ${h.rooms} beds in use${h.used ? ` · saving $${fmt(h.saved_per_night)} a night in hotels` : ""})</span></h3><p class="muted">${h.guests.length ? h.guests.map(g => esc(g.name || g.pilot_id)).join(", ") : "All rooms free tonight."}</p>`; }).catch(() => { });
  body.insertAdjacentHTML("beforeend", `<div id="growthBox"><p class="muted">Loading network and safety…</p></div>`);
  staffGrowth();
  $("#ceoPost").onclick = async () => {
    try {
      const r = await api("/api/staff/ceo/letter", { method: "POST", body: { month: d.letter.month, body: $("#ceoLetter").value, discord: !!$("#ceoDiscord")?.checked } });
      S.news = null; toast(r.discord ? "Letter posted on the home page and announced in Discord." : "Letter posted on the home page."); staffCeo();
    } catch (e) { toast(e.message); }
  };
  if ($("#ceoFresh")) $("#ceoFresh").onclick = () => { $("#ceoLetter").value = d.letter.fresh_draft; };
}
async function staffGrowth() {
  const box = $("#growthBox"); if (!box) return;
  let d; try { d = await api("/api/staff/growth"); } catch (e) { box.innerHTML = `<div class="notice err">${esc(e.message)}</div>`; return; }
  if (!box.isConnected) return;   // another tab was opened while this one loaded
  const a = d.audit;
  const ST = { proposed: '<span class="tag amber">Waiting for its proving flight</span>', proven: '<span class="tag green">Proven: on the schedule</span>', cancelled: '<span class="tag dark">Cancelled</span>' };
  box.innerHTML = `
    <h3>Safety audit <span class="muted">(last 12 months)</span> ${a.flights < 10 ? '<span class="tag">Not enough flights yet</span>' : a.passed ? '<span class="tag green">Passed</span>' : '<span class="tag">Needs work</span>'}</h3>
    <div class="ceo-hub-s"><span>Flights<b>${a.flights}</b></span><span>Avg landing<b>${a.avg_rate == null ? "–" : a.avg_rate + " fpm"}</b></span><span>Hard landings<b>${a.hard_pct}%</b></span><span>On time<b>${a.on_time == null ? "–" : a.on_time + "%"}</b></span><span>Groundings<b>${a.aog}</b></span><span>Ramp findings<b>${a.findings} in ${a.inspections}</b></span></div>
    <ul class="audit">${a.checks.map(c => `<li>${c.ok ? "✓" : "✗"} ${esc(c.text)}</li>`).join("")}</ul>
    <h3>Open a new route <span class="muted">(the first flight anyone files between the two airports proves it)</span></h3>
    <div class="mkt-order"><label>From <input id="prO" placeholder="KCVG" maxlength="4" size="6"></label><label>To <input id="prD" placeholder="EGNX" maxlength="4" size="6"></label><button class="btn" id="prGo" type="button">Propose route</button></div>
    ${d.proposals.length ? `<div class="table-wrap"><table class="fin-table"><tbody>${d.proposals.map(p => `<tr><td><b>${esc(p.origin)}–${esc(p.dest)}</b></td><td>${ST[p.status] || esc(p.status)}</td><td class="muted">${cDate(p.proposed)}</td><td>${p.status === "proposed" ? `<button class="btn ghost" type="button" data-prx="${p.id}">Cancel</button>` : ""}</td></tr>`).join("")}</tbody></table></div>` : ""}
    <h3>Next hub candidates <span class="muted">(busiest non-hub stations, last 90 days)</span></h3>
    ${d.candidates.length ? `<ol>${d.candidates.map(c => `<li><b>${esc(c.icao)}</b>: ${c.arrivals_90d} arrivals by ${c.pilots} pilot${c.pilots === 1 ? "" : "s"}</li>`).join("")}</ol>` : `<p class="muted">Not enough traffic yet.</p>`}
    <h3>Ramp inspections</h3>
    ${d.ramp.length ? `<ul>${d.ramp.map(r => `<li>${cDate(r.time)} · ${esc(r.station)} · ${esc(r.pilot || "")}: ${r.findings.length ? r.findings.map(esc).join(" ") : "no findings"}</li>`).join("")}</ul>` : `<p class="muted">About one arrival in ${12} gets a ramp inspection. None yet.</p>`}
    <h3>Mentoring <span class="muted">(both pilots get $${d.mentor_bonus} after the mentee's first ${d.mentor_flights} flights)</span></h3>
    <div class="mkt-order"><label>Mentor <input id="mnA" placeholder="PAC0001" size="9"></label><label>New pilot <input id="mnB" placeholder="PAC0007" size="9"></label><button class="btn" id="mnGo" type="button">Pair them</button></div>
    ${d.mentors.length ? `<ul>${d.mentors.map(m => `<li>${esc(m.mentor_name || m.mentor)} → ${esc(m.mentee_name || m.mentee)}: ${m.status === "done" ? "complete" : `${m.flights} of ${d.mentor_flights} flights`}</li>`).join("")}</ul>` : ""}
    <h3>Seniority <span class="muted">(senior pilots get first pick on new trips for 12 hours)</span></h3>
    <ol>${d.seniority.map(p => `<li>${esc(p.name || p.pilot_id)} <span class="muted">${staffPilotLink(p.pilot_id, {current:true})}</span></li>`).join("")}</ol>`;
  const post = async (act, x) => { try { await api(`/api/staff/growth/${act}`, { method: "POST", body: x }); staffGrowth(); return true; } catch (e) { toast(e.message); } };
  $("#prGo").onclick = async () => { if (await post("propose", { origin: $("#prO").value, dest: $("#prD").value })) toast("Route proposed: it opens after its proving flight."); };
  box.querySelectorAll("[data-prx]").forEach(b => b.onclick = () => post("cancel_route", { id: +b.dataset.prx }));
  $("#mnGo").onclick = async () => { if (await post("mentor", { mentor: $("#mnA").value, mentee: $("#mnB").value })) toast("Mentoring pair set up."); };
}
async function staffMarket() {
  const body = $("#staffBody"); body.innerHTML = `<p class="muted">Loading the fleet market…</p>`;
  let d; try { d = await api("/api/staff/market"); } catch (e) { body.innerHTML = `<div class="notice err">${esc(e.message)}</div>`; return; }
  if (!body.isConnected) return;   // another tab was opened while this one loaded
  const WAY = { new: "Buy new", conversion: "Buy used + convert", used: "Buy used", lease: "Lease", wet: "Wet lease (ACMI)" };
  const filter = S.mktWay || "all";
  const list = d.offers.filter(o => filter === "all" || o.way === filter);
  const price = o => o.price ? money(o.price) : o.monthly ? `${money(o.monthly)} <small>/ month</small>` : `${money(o.weekly)} <small>/ week</small>`;
  const card = o => `<div class="mkt-card"><div class="mkt-co">${o.logo ? `<img src="${esc(o.logo)}" alt="${esc(o.company_name)}">` : `<span class="mkt-name">${esc(o.company_name || "Second-hand market")}</span>`}<small>${esc(o.company_kind || "Used aircraft")}${o.company_country ? " · " + esc(o.company_country) : ""}</small></div>
    <div class="mkt-ac"><b>${esc(o.aircraft_name)}</b><span class="tag dark">${esc(WAY[o.way])}</span></div><p class="muted">${esc(o.what)}</p>
    <div class="mkt-foot"><span class="mkt-price">${price(o)}</span><span class="muted">ready in ${o.lead_days} days</span><button class="btn" type="button" data-offer="${esc(o.id)}">Choose</button></div></div>`;
  const owned = d.fleet.map(f => `<tr><td><b>${esc(f.reg)}</b></td><td>${esc(f.type)}</td><td>${esc(f.status)}</td><td>${esc(f.ownership === "wet_lease" ? "Wet lease" : f.ownership === "leased" ? "Leased" : f.ownership === "owned" ? "Bought" : "Original fleet")}${f.owner_company ? " · " + esc(d.companies[f.owner_company]?.name || "") : ""}</td><td>${f.lease_rate ? money(f.lease_rate) + (f.ownership === "wet_lease" ? "/wk" : "/mo") : ""}</td><td><button class="btn ghost" type="button" data-back="${esc(f.reg)}">${f.sale_value != null ? "Sell · " + money(f.sale_value) : "Return"}</button></td></tr>`).join("");
  body.innerHTML = `<p class="muted">How real cargo airlines get aircraft. Company cash: <b>${money(d.cash)}</b>. Purchases are paid now; leases are charged monthly; wet leases are paid up front by the week.</p>
    <div class="mkt-filter">${["all", "new", "conversion", "used", "lease", "wet"].map(k => `<button type="button" class="btn ${filter === k ? "" : "ghost"}" data-way="${k}">${k === "all" ? "All" : WAY[k]}</button>`).join("")}</div>
    ${filter === "new" || filter === "all" ? `<p class="notice">${esc(d.companies.airbus.note)}</p>` : ""}
    <div class="mkt-grid">${list.map(card).join("") || `<p class="muted">No offers of this kind for PAC's types.</p>`}</div>
    <div id="mktForm"></div>
    ${owned ? `<h3>PAC's aircraft</h3><p class="muted">Selling the last aircraft of a type takes that type out of the fleet; buying or leasing one brings it back.</p><div class="table-wrap"><table class="fin-table"><thead><tr><th>Reg</th><th>Type</th><th>Status</th><th>How</th><th>Rate</th><th></th></tr></thead><tbody>${owned}</tbody></table></div>` : ""}
    <p class="muted mkt-disc">${esc(d.disclaimer)}</p>`;
  body.querySelectorAll("[data-way]").forEach(b => b.onclick = () => { S.mktWay = b.dataset.way; staffMarket(); });
  body.querySelectorAll("[data-back]").forEach(b => b.onclick = async () => { if (!b.dataset.armed) { b.dataset.armed = 1; b.textContent = "Tap again to confirm"; return; }
    try { const r = await api(`/api/staff/market/return/${encodeURIComponent(b.dataset.back)}`, { method: "POST" }); toast(`${b.dataset.back} ${r.note}.`); staffMarket(); } catch (e) { toast(e.message); } });
  body.querySelectorAll("[data-offer]").forEach(b => b.onclick = () => {
    const o = d.offers.find(x => x.id === b.dataset.offer);
    $("#mktForm").innerHTML = `<section class="panel mkt-order"><h3>${esc(WAY[o.way])}: ${esc(o.aircraft_name)}${o.company_name ? " from " + esc(o.company_name) : ""}</h3>
      <label>Registration <input id="mktReg" placeholder="N306PC" maxlength="8"></label>
      ${o.way === "wet" ? `<label>Deliver to <input id="mktHub" list="mktPlaces" value="${esc((d.campaign_airports || [])[0]?.icao || d.hubs[0])}" maxlength="4" style="text-transform:uppercase;width:7em"></label>
        <datalist id="mktPlaces">${(d.campaign_airports || []).map(a => `<option value="${esc(a.icao)}">${esc(a.campaign)}</option>`).join("")}${d.hubs.map(h => `<option value="${h}">PAC hub</option>`).join("")}</datalist>
        <label>Weeks <input id="mktWeeks" type="number" min="1" max="12" value="4"></label>
        <label><input type="checkbox" id="mktRush"> Rush: ready in 24 hours (+${money(Math.round(o.weekly * d.positioning.rush_share))})</label>
        <p class="muted" id="mktCost"></p>
        <p class="muted">The operator flies it to any airport with a long enough runway: a PAC hub, or where the work is (campaign airports are suggested). Away from a hub there is a positioning fee. It goes back to the operator from wherever it is when the lease ends.</p>`
      : `<label>Based at <select id="mktHub">${d.hubs.map(h => `<option>${h}</option>`).join("")}</select></label>
      <p class="muted">${o.way === "new" ? "Delivered at the factory: you fly it home." : `Delivered at your chosen hub in ${o.lead_days} days.`}</p>`}
      <button class="btn" id="mktGo" type="button">Confirm</button> <button class="btn ghost" id="mktX" type="button">Cancel</button></section>`;
    $("#mktForm").scrollIntoView({ behavior: "smooth" });
    $("#mktX").onclick = () => { $("#mktForm").innerHTML = ""; };
    const cost = async () => {
      const el = $("#mktCost"); if (!el) return;
      const to = $("#mktHub").value.trim().toUpperCase(), wk = Math.max(1, Math.min(12, +$("#mktWeeks").value || 1)), rush = $("#mktRush").checked;
      let pos = 0, where = "";
      if (to.length === 4) { try { const p = await api(`/api/staff/market/positioning?to=${encodeURIComponent(to)}`); pos = p.fee; where = p.hub ? ` at the ${to} hub` : ` at ${to} (${esc(p.name)}, ${fmt(p.rwy_ft)} ft runway), positioned ${fmt(p.nm)} nm from ${p.from} for ${money(p.fee)}`; } catch (e) { el.textContent = e.message; return; } }
      const total = o.weekly * wk + pos + (rush ? Math.round(o.weekly * d.positioning.rush_share) : 0);
      el.innerHTML = `<b>${money(total)} now</b> for ${wk} ${wk === 1 ? "week" : "weeks"}${where}. Ready ${rush ? "in 24 hours" : `in ${o.lead_days} days`}.`;
    };
    if (o.way === "wet") { ["#mktHub", "#mktWeeks", "#mktRush"].forEach(id => $(id).addEventListener(id === "#mktRush" ? "change" : "input", () => { clearTimeout(S._mktT); S._mktT = setTimeout(cost, 250); })); cost(); }
    $("#mktGo").onclick = async () => { try { const r = await api("/api/staff/market/order", { method: "POST", body: { offer: o.id, reg: $("#mktReg").value, hub: $("#mktHub").value, weeks: $("#mktWeeks")?.value, rush: !!$("#mktRush")?.checked } });
      toast(`${r.reg} ordered: ready at ${r.deliver_to} on ${cDate(r.deliver_at)}.`); staffMarket(); } catch (e) { toast(e.message); } };
  });
}
async function staffComplaints(body = $("#staffBody")) {
  body.innerHTML = `<p class="muted">Loading complaints…</p>`;
  let d; try { d = await api("/api/staff/complaints"); } catch (e) { body.innerHTML = `<div class="notice err">${esc(e.message)}</div>`; return; }
  if (d.queue_changed) refreshStaffNotifications(true);
  const R = Object.fromEntries(d.responses.map(r => [r.key, r]));
  body.innerHTML = `<p class="muted">Shippers write in after a late or failed delivery. How PAC answers changes their standing for 90 days. Goodwill costs come out of company cash.</p>
    ${d.complaints.map(c => `<div class="cmp ${c.status}"><div><b>${esc(c.shipper)}</b> <span class="tag ${c.kind === "failed" ? "" : "amber"}">${c.kind === "failed" ? "Failed shipment" : "Late delivery"}</span> <span class="muted">AWB ${esc(c.awb)} · ${esc(c.station || "")} · ${cDate(c.created)}</span></div>
      <p>${c.kind === "failed" ? `"Our shipment never arrived. We need to understand what happened and whether we can keep relying on PAC."` : `"Our shipment arrived late and our customer noticed. Please make sure it doesn't happen again."`}</p>
      ${c.standing ? `<p class="muted">Account standing: ${esc(c.standing.tier)} (${c.standing.score})</p>` : ""}
      ${c.status === "open" ? `<div class="cmp-acts">${d.responses.map(r => `<button class="btn ${r.key === "apology" ? "ghost" : ""}" type="button" data-c="${c.id}" data-r="${r.key}">${esc(r.label)} <small>+${r.delta}${r.cost ? " · " + money(r.cost) : ""}</small></button>`).join("")}</div>`
        : `<p class="tag green">Answered: ${esc(R[c.response]?.label || c.response)}</p>`}</div>`).join("") || `<p class="muted">No complaints. Keep the freight on time.</p>`}`;
  body.querySelectorAll("[data-c]").forEach(b => b.onclick = async () => { try { const r = await api(`/api/staff/complaints/${b.dataset.c}`, { method: "POST", body: { response: b.dataset.r } }); refreshStaffNotifications(true); toast(`${r.shipper}: standing +${r.delta}.`); staffComplaints(body); } catch (e) { toast(e.message); } });
}
/* ---------------- Commercial (scoped: Commercial Director + full admin) ---------------- */
async function loadCommercial() {
  const root = $("#commercialRoot");
  if (!root) return;
  const tabs = [["complaints", "Complaints", "company.complaints.manage"], ["accounts", "Shipper accounts", "company.accounts.view"],
    ["lanes", "Lane reputation", "company.accounts.view"], ["featured", "Featured shipments", "cargo.featured.manage"]]
    .filter(([, , key]) => hasRoleGrant(key));
  if (!tabs.length) return;
  if (!tabs.some(([key]) => key === S.commercialTab)) S.commercialTab = tabs[0][0];
  root.innerHTML = `<div class="profile-bar"><h1>Commercial</h1><span class="muted">Shipper relations and freight marketing: answer complaints, watch account standing and lane reputation, and spotlight featured shipments.</span></div>
    <div class="msg-tabs" style="margin-bottom:16px">${tabs.map(([k, t]) => `<button class="${S.commercialTab === k ? "on" : ""}" data-xtab="${k}">${t}</button>`).join("")}</div>
    <div id="commercialBody"></div>`;
  root.querySelectorAll("[data-xtab]").forEach(b => b.onclick = () => { S.commercialTab = b.dataset.xtab; loadCommercial(); });
  const body = $("#commercialBody");
  if (S.commercialTab === "accounts") commAccounts(body);
  else if (S.commercialTab === "lanes") commLanes(body);
  else if (S.commercialTab === "featured") { body.innerHTML = `<div id="commShipments"></div>`; loadShipmentEditor($("#commShipments")); }
  else staffComplaints(body);
}
const TIER_TAG = { "Preferred": "green", "Good": "grey", "Under review": "amber", "At risk": "" };
function tierTag(t) { return `<span class="tag ${TIER_TAG[t] || "grey"}" style="margin:0">${esc(t)}</span>`; }
async function commAccounts(body) {
  body.innerHTML = `<p class="muted">Loading shipper accounts…</p>`;
  let d; try { d = await api("/api/staff/accounts"); } catch (e) { body.innerHTML = `<div class="notice err">${esc(e.message)}</div>`; return; }
  const row = a => `<tr><td><b>${esc(a.shipper)}</b></td><td>${tierTag(a.tier)} <span class="muted">${a.score}</span></td><td class="r">${fmt(a.on_time)}</td><td class="r">${fmt(a.late)}</td><td class="r">${fmt(a.failed)}</td><td class="r">${fmt(a.rolled)}</td><td class="r">${fmt(a.shipments)}</td></tr>`;
  body.innerHTML = `<p class="muted" style="max-width:90ch">Every shipper's standing over the last 90 days. On-time deliveries raise it; late, failed and rolled shipments lower it. Answering complaints well and keeping freight on time wins an account back.</p>
    ${d.needs_attention.length ? `<div class="notice" style="border-left:3px solid var(--red)"><b>Needs attention (${d.needs_attention.length}):</b> ${d.needs_attention.map(a => esc(a.shipper) + " · " + esc(a.tier)).join(" &nbsp;|&nbsp; ")}</div>` : ""}
    ${d.accounts.length ? `<div class="table-wrap"><table class="fin-table"><thead><tr><th>Shipper</th><th>Standing</th><th class="r">On time</th><th class="r">Late</th><th class="r">Failed</th><th class="r">Rolled</th><th class="r">Shipments</th></tr></thead><tbody>${d.accounts.map(row).join("")}</tbody></table></div>` : `<p class="muted">No shipper activity in the last 90 days yet.</p>`}`;
}
async function commLanes(body) {
  body.innerHTML = `<p class="muted">Loading lane reputation…</p>`;
  let d; try { d = await api("/api/staff/lanes"); } catch (e) { body.innerHTML = `<div class="notice err">${esc(e.message)}</div>`; return; }
  body.innerHTML = `<p class="muted" style="max-width:90ch">How PAC performs on each route in customers' eyes over the last 90 days. Strong lanes attract more orders; weak ones get fewer. Weakest lanes first.</p>
    ${d.lanes.length ? `<div class="table-wrap"><table class="fin-table"><thead><tr><th>Lane</th><th>Reputation</th><th class="r">Flights</th><th class="r">On time</th><th class="r">Late</th><th class="r">Care issues</th><th class="r">Failed</th></tr></thead><tbody>${d.lanes.map(l => `<tr><td><b>${esc(l.origin)} → ${esc(l.destination)}</b></td><td>${tierTag(l.tier)} <span class="muted">${l.score}</span></td><td class="r">${fmt(l.flights)}</td><td class="r">${fmt(l.on_time)}</td><td class="r">${fmt(l.late)}</td><td class="r">${fmt(l.care_issues)}</td><td class="r">${fmt(l.failed)}</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted">No lane activity in the last 90 days yet.</p>`}`;
}
const roleMoney = cents => (cents / 100).toLocaleString("en-US", {style: "currency", currency: "USD"});
const roleDate = date => date ? new Date(date * 1000).toLocaleString() : "—";

async function staffRoles() {
  const host = $("#staffBody");
  host.innerHTML = '<p class="muted">Loading roles…</p>';
  let data;
  try { data = await api("/api/staff/roles"); }
  catch (e) { host.innerHTML = `<div class="notice err">${esc(e.message)}</div>`; return; }
  if (!host.isConnected || S.staffTab !== "roles") return;
  const {roles, holders, permissions, capabilities, can_assign: admin} = data;
  const byKey = new Map(roles.map(role => [role.key, role]));
  const caps = new Map(capabilities.filter(cap => cap.delegable).map(cap => [cap.key, cap]));
  const capNames = keys => keys.map(key => caps.get(key)?.title || key).join(", ");
  const count = key => holders.filter(holder => holder.role === key).length;
  const labels = {none: "None", read: "Read-only", manage: "Manage", conditional: "Restricted / conditional"};
  const badge = level => `<span class="tag ${level === "manage" ? "green" : level === "conditional" ? "amber" : "grey"}">${labels[level]}</span>`;
  const groups = ["Company", "Pilots", "Operations", "Cargo", "Fleet", "Settings", "Other scoped management"];
  const tabs = [["catalogue", "Manage Roles"], ["matrix", "Permissions Matrix"], ["assignments", "Assignments"]];
  if (admin && data.csrf_token) tabs.push(["authority", "Account Authority"]);
  const tabsHTML = tabs.map(([key, label]) => `<button type="button" data-role-tab="${key}" aria-pressed="${S.rolesTab === key}">${label}</button>`).join("");
  host.innerHTML = `<section class="staff-roles"><div class="profile-bar"><h2>Staff Roles</h2><span class="muted">Manage positions, weekly stipends and access to Staff functions.</span></div>
    <nav class="msg-tabs role-tabs" aria-label="Role management">${tabsHTML}</nav><div id="roleWorkspace"></div></section>`;
  const root = host.querySelector("#roleWorkspace");
  const selectTab = key => {
    S.rolesTab = key;
    host.querySelectorAll("[data-role-tab]").forEach(button => {
      const selected = button.dataset.roleTab === key;
      button.setAttribute("aria-pressed", String(selected));
      button.classList.toggle("on", selected);
    });
    ({catalogue: renderCatalogue, matrix: renderMatrix, assignments: renderAssignments, authority: renderAuthority})[key]();
  };
  host.querySelectorAll("[data-role-tab]").forEach(button => button.onclick = () => selectTab(button.dataset.roleTab));

  function changeRole(body, path = "/api/staff/roles/catalogue") {
    return api(path, {method: "POST", body,
      headers: {"Content-Type": "application/json", "X-Role-CSRF": data.csrf_token}});
  }

  function dialog(html) {
    let dlg = $("#staffRoleDialog");
    if (!dlg) {
      dlg = document.createElement("dialog");
      dlg.id = "staffRoleDialog";
      dlg.className = "role-dialog";
      dlg.setAttribute("aria-labelledby", "roleDialogTitle");
      document.body.appendChild(dlg);
    }
    dlg.innerHTML = html;
    dlg.querySelectorAll("[data-role-close]").forEach(button => button.onclick = () => dlg.close());
    if (!dlg.open) dlg.showModal();
    return dlg;
  }

  function renderAuthority() {
    root.innerHTML = `<h3>Site Administrator</h3>
      <p>Site Administrators can manage most website operations. CEO authority is assigned separately. Use functional roles for specific responsibilities.</p>
      <form class="row role-toolbar" id="authoritySearch">
        <label>Pilot name or ID <input name="pilot" type="search" maxlength="100" required></label>
        <button class="btn" type="submit">Search pilots</button>
      </form>
      <div id="authorityMatches" aria-live="polite"></div><div id="authorityDetails" aria-live="polite"></div>`;
    const form = root.querySelector("#authoritySearch");
    const matches = root.querySelector("#authorityMatches");
    const details = root.querySelector("#authorityDetails");
    let search = 0;
    let selection = 0;
    form.onsubmit = async event => {
      event.preventDefault();
      const current = ++search;
      ++selection;
      details.replaceChildren();
      matches.textContent = "Searching…";
      try {
        const {pilots} = await api("/api/staff/roles/authority?q=" + encodeURIComponent(form.elements.pilot.value.trim()));
        if (current !== search || !matches.isConnected) return;
        matches.innerHTML = pilots.map(p => `<button class="btn ghost small" type="button" data-authority-pilot="${esc(p.id)}">
          ${esc(p.name)} · ${esc(p.id)}</button>`).join(" ") || '<p class="muted">No matching pilots.</p>';
        matches.querySelectorAll("button").forEach(button => button.onclick = () => inspect(button.dataset.authorityPilot));
      } catch (e) {
        if (current === search) matches.textContent = e.message;
      }
    };

    async function inspect(pid, saved = "") {
      const current = ++selection;
      details.textContent = "Loading account authority…";
      try {
        const p = await api("/api/staff/roles/access/" + encodeURIComponent(pid));
        if (current !== selection || !details.isConnected) return;
        const roles = p.assignments.filter(r => r.role !== "ceo" && r.role !== "staff_observer");
        details.innerHTML = `<section class="role-preview-summary"><div>
          <h3>${esc(p.pilot.name)} · ${staffPilotLink(pid, {current:true})}</h3><p>Account status ${esc(p.pilot.status || "Unknown")}${p.can_sign_in ? "" : " · Sign-in unavailable"}</p>
          <dl><dt>Site Administrator</dt><dd>${p.full_staff ? "Granted" : "Not granted"}</dd>
          <dt>CEO</dt><dd>${p.ceo ? "Assigned" : "Not assigned"}</dd>
          <dt>Staff Observer</dt><dd>${p.observer_assigned ? "Assigned" : "Not assigned"}</dd></dl>
          <h4>Functional roles</h4><p>${roles.length ? roles.map(r => esc(r.title + (r.status === "active" ? "" : ` (${r.status})`))).join(", ") : "None assigned"}</p></div><div>
          <h3>Effective access</h3><p>${esc(authorityAccess(p, p.full_staff))}</p>
          ${Object.keys(p.grants).length ? `<p><strong>Scoped grants</strong> ${esc(capNames(Object.keys(p.grants)))}</p>` : ""}
          ${p.authority_revoke_blocked ? '<p>Establish another eligible CEO with Site Administrator authority before revoking this grant.</p>' : ""}
          <button class="btn ${p.full_staff ? "ghost" : ""}" type="button" id="authorityChange"
            ${!p.authority_revision || p.authority_revoke_blocked || (!p.can_sign_in && !p.full_staff) ? "disabled" : ""}>
            ${p.full_staff ? "Revoke" : "Grant"} Site Administrator</button>
          ${saved ? `<p role="status">${esc(saved)}</p>` : ""}</div></section>`;
        details.querySelector("#authorityChange").onclick = () => confirmAuthority(p, inspect);
      } catch (e) {
        if (current === selection) details.textContent = e.message;
      }
    }
  }

  function authorityAccess(p, staff) {
    if (!p.can_sign_in) return "This account cannot sign in.";
    const access = [];
    if (staff) access.push("Broad website administration");
    if (p.ceo && staff) access.push("CEO executive controls and authority management");
    if (p.ceo && !staff) access.push("CEO role retained. Executive controls require Site Administrator authority.");
    if (p.observer_assigned && !staff) access.push("Staff Observer read-only access");
    if (Object.keys(p.grants).length) access.push("Independently assigned functional access");
    return access.join(" · ") || "Standard pilot access";
  }

  function confirmAuthority(p, inspect) {
    const staff = !p.full_staff;
    const action = staff ? "Grant" : "Revoke";
    const dlg = dialog(`<h2 id="roleDialogTitle">${action} Site Administrator</h2>
      <p><strong>${esc(p.pilot.name)} · ${staffPilotLink(p.pilot.id, {current:true})}</strong></p>
      <p>Current authority ${p.full_staff ? "Granted" : "Not granted"} → ${staff ? "Granted" : "Revoked"}</p>
      <p>${esc(authorityAccess(p, staff))}</p>
      <p>${staff ? "This grants broad access to website operations." : "Subsequent protected requests use the updated authority."}
        CEO and functional role assignments stay in place.</p>
      <form id="authorityConfirm"><label>Administrative reason <textarea name="reason" rows="3" maxlength="500" required></textarea></label>
        <label class="row"><input type="checkbox" name="confirmed" required> I confirm this authority change.</label>
        <p id="roleDialogError" class="notice err" role="alert" hidden></p>
        <div class="row role-dialog-footer"><button class="btn ghost" type="button" data-role-close>Cancel</button>
        <button class="btn" type="submit">${action} Site Administrator</button></div></form>`);
    const form = dlg.querySelector("#authorityConfirm");
    form.onsubmit = async event => {
      event.preventDefault();
      const submit = form.querySelector('[type="submit"]');
      const error = form.querySelector("#roleDialogError");
      submit.disabled = true;
      error.hidden = true;
      try {
        await changeRole({pilot_id: p.pilot.id, staff, revision: p.authority_revision,
          confirmed: form.elements.confirmed.checked, reason: form.elements.reason.value.trim()}, "/api/staff/roles/authority");
        dlg.close();
        if (p.pilot.id === S.me?.id) await refreshStaffAuthorization();
        else if (S.rolesTab === "authority" && root.isConnected) inspect(p.pilot.id, `Site Administrator ${staff ? "granted" : "revoked"}.`);
      } catch (e) {
        error.textContent = e.message;
        error.hidden = false;
        submit.disabled = false;
      }
    };
  }

  function roleSummary(role) {
    if (role.protected) return role.key === "ceo" ? "CEO authority · Staff administration also requires Site Administrator" : "Staff panel — read-only";
    if (role.status === "retired") return "Grants paused while retired";
    return capNames(role.grants) || "No additional software permissions";
  }

  function renderCatalogue() {
    const status = S.roleFilter || "all";
    root.innerHTML = `<div class="row role-toolbar" data-role-inspect>
      <label>Search roles <input type="search" id="rolesSearch" value="${esc(S.rolesSearch || "")}" placeholder="Title or responsibility"></label>
      <label>Status <select id="rolesFilter">${[["all", "All roles"], ["active", "Active"], ["retired", "Retired"], ["protected", "Protected"]].map(([key, title]) =>
        `<option value="${key}" ${status === key ? "selected" : ""}>${title}</option>`).join("")}</select></label>
      ${admin ? '<button class="btn" type="button" id="roleCreate">Create role</button><button class="btn ghost" type="button" id="roleAudit">Audit history</button>' : ""}
      </div>${admin ? "" : '<p class="muted">Role changes require CEO and Site Administrator on the same account.</p>'}
      <div class="table-wrap"><table id="staffRoleTable" class="fin-table role-table ${admin ? "role-editable" : ""}"><thead><tr><th>Role</th><th>Status</th><th>Permissions</th><th>Weekly stipend</th><th>Assigned</th>${admin ? "<th>Actions</th>" : ""}</tr></thead><tbody></tbody></table></div>
      <p class="muted" id="rolesEmpty" hidden>No roles match the current filters.</p>`;
    const renderRows = () => {
      const query = (S.rolesSearch || "").trim().toLowerCase();
      const filter = S.roleFilter || "all";
      const filtered = roles.filter(role => (filter === "all" || role.status === filter || (filter === "protected" && role.protected)) &&
        [role.title, role.description, role.watch, role.action].some(text => text.toLowerCase().includes(query)));
      root.querySelector("tbody").innerHTML = filtered.map(role => `<tr>
        <td><strong>${esc(role.title)}</strong><p>${esc(role.description)}</p>
          ${role.watch || role.action ? `<details><summary>Responsibilities and playbook</summary><p>${esc(role.watch)}</p><p>${esc(role.action)}</p></details>` : ""}</td>
        <td><span class="tag ${role.status === "active" ? "green" : "amber"}">${role.status === "active" ? "Active" : "Retired"}</span>
          ${role.protected ? '<span class="tag">Protected</span>' : ""}</td>
        <td>${esc(roleSummary(role))}</td><td>${roleMoney(role.stipend_cents)}</td><td>${count(role.key)}</td>
        ${admin ? `<td>${role.protected ? '<small class="muted">Protected authority and settings are locked.</small>' :
          `<div class="role-actions"><button class="btn ghost small" data-role-edit="${esc(role.key)}">Edit</button>
          <button class="btn ghost small" data-role-change="duplicate" data-role="${esc(role.key)}">Duplicate</button>
          <button class="btn ghost small" data-role-change="${role.status === "active" ? "retire" : "reactivate"}" data-role="${esc(role.key)}">${role.status === "active" ? "Retire" : "Reactivate"}</button>
          <button class="btn ghost small" data-role-change="delete" data-role="${esc(role.key)}" ${count(role.key) ? 'disabled title="Revoke retained assignments first"' : ""}>Delete</button></div>`}</td>` : ""}</tr>`).join("");
      root.querySelector("#rolesEmpty").hidden = !!filtered.length;
      bindEditors();
      root.querySelectorAll("[data-role-change]").forEach(b => b.onclick = () => confirmLifecycle(byKey.get(b.dataset.role), b.dataset.roleChange));
    };
    root.querySelector("#rolesSearch").oninput = e => { S.rolesSearch = e.target.value; renderRows(); };
    root.querySelector("#rolesFilter").onchange = e => { S.roleFilter = e.target.value; renderRows(); };
    if (admin) {
      root.querySelector("#roleCreate").onclick = () => editRole();
      root.querySelector("#roleAudit").onclick = () => showAudit();
    }
    renderRows();
  }

  function bindEditors() {
    root.querySelectorAll("[data-role-edit]").forEach(b => b.onclick = () => editRole(byKey.get(b.dataset.roleEdit)));
  }

  function renderMatrix() {
    const {columns, groups} = permissions;
    root.innerHTML = `<section id="rolePermissionMatrix">
      <p class="muted">Each column shows one role. Combined roles add their grants. Site Administrator is a separate account flag. Retired roles have no effective access.</p>
      <p>${Object.keys(labels).map(badge).join(" ")}</p>
      <div class="table-wrap role-matrix" tabindex="0" role="region" aria-label="Staff permissions matrix">
      <table class="fin-table" id="rolePermissionTable"><thead><tr><th scope="col">Function and restrictions</th>${columns.map(c =>
        `<th scope="col">${admin && c.status && !c.protected ? `<button type="button" class="btn ghost small" data-role-edit="${esc(c.key)}">${esc(c.title)}</button>` : esc(c.title)}${c.status === "retired" ? '<br><small>Retired</small>' : ""}</th>`).join("")}</tr></thead>
      ${groups.map(g => `<tbody><tr><th colspan="${columns.length + 1}" scope="rowgroup"><span>${esc(g.title)}</span></th></tr>${g.rows.map(row =>
        `<tr><th scope="row">${esc(row.title)}<p class="muted">${esc(row.note)}</p></th>${columns.map(c => `<td>${badge(row.access[c.key])}</td>`).join("")}</tr>`).join("")}</tbody>`).join("")}</table></div></section>`;
    bindEditors();
  }

  function impactHTML(p) {
    const list = (label, keys) => keys.length ? `<li><b>${label}</b> ${esc(capNames(keys))}</li>` : "";
    const grants = list("Gains", p.gained) + list("Loses", p.lost) + list("Keeps through another role", p.retained);
    const pay = p.pay_change_cents ? `<p>Weekly stipend change ${p.pay_change_cents > 0 ? "+" : ""}${roleMoney(p.pay_change_cents)}</p>` : "";
    const protectedChange = p.protected_role ? `<p>${p.operation === "revoke" ? "Remove" : "Assign"} protected ${esc(byKey.get(p.protected_role)?.title || p.protected_role)} authority. Site Administrator remains an account setting.</p>` : "";
    return `${grants ? `<ul>${grants}</ul>` : '<p>No change to scoped role grants.</p>'}${pay}${protectedChange}`;
  }

  function roleImpactHTML(p) {
    return `<h3>Impact on ${p.pilots.length} assigned pilot${p.pilots.length === 1 ? "" : "s"}</h3>${p.pilots.length ?
      `<div class="role-impact-list">${p.pilots.map(pilot => `<div><b>${esc(pilot.name || pilot.pilot_id)} <span class="muted">${staffPilotLink(pilot.pilot_id, {current:true})}</span></b>${impactHTML(pilot)}</div>`).join("")}</div>`
      : "<p>There are no retained assignments.</p>"}`;
  }

  function editRole(role) {
    const dlg = dialog(`<form id="roleEditor">
      <div class="profile-bar"><h2 id="roleDialogTitle">${role ? `Edit ${esc(role.title)}` : "Create role"}</h2></div>
      <div class="role-form-fields">
        <label>Display title <input name="title" maxlength="100" required value="${esc(role?.title)}"></label>
        <label>Weekly stipend (USD) <input name="stipend" type="number" min="0" max="1000000" step="0.01" required value="${((role?.stipend_cents || 0) / 100).toFixed(2)}"></label>
        <label class="full">Position description <textarea name="description" rows="2" maxlength="600">${esc(role?.description)}</textarea></label>
        <label>Operational responsibilities <textarea name="watch" rows="3" maxlength="1600">${esc(role?.watch)}</textarea></label>
        <label>Playbook guidance <textarea name="action" rows="3" maxlength="1600">${esc(role?.action)}</textarea></label>
      </div>
      <h3>Capability grants</h3><p class="muted">Select the capabilities this position needs, including any listed prerequisites.</p>
      <div class="role-cap-groups">${groups.map(group => `<fieldset><legend>${group}</legend>
        ${capabilities.filter(c => c.group === group).map(c => `<label class="role-cap"><input type="checkbox" name="grant" value="${esc(c.key)}"
          ${!c.delegable ? "disabled" : (role?.grants.includes(c.key) ? "checked" : "")}><span><strong>${esc(c.title)}</strong>
          <span class="tag">${esc(c.delegable ? c.access : "Restricted")}</span><small>${esc(c.note)}</small>
          ${c.prerequisites?.length ? `<small>Requires ${esc(capNames(c.prerequisites))}</small>` : ""}</span></label>`).join("")}</fieldset>`).join("")}</div>
      ${role ? `<div class="notice" id="roleImpact">Assigned pilots <b>${count(role.key)}</b>. Review the impact to save changes.</div>` : ""}
      <p id="roleDialogError" class="notice err" role="alert" hidden></p>
      <div class="row role-dialog-footer"><button class="btn ghost" type="button" data-role-close>Cancel</button>
        <button class="btn" type="submit">${role ? "Review changes" : "Create role"}</button></div></form>`);
    const form = dlg.querySelector("form"), button = form.querySelector("button[type=submit]");
    let reviewed = false;
    form.oninput = () => {
      if (!role || !reviewed) return;
      reviewed = false;
      button.textContent = "Review changes";
      dlg.querySelector("#roleImpact").textContent = "Review the updated changes before saving.";
    };
    form.onsubmit = async event => {
      event.preventDefault();
      const fd = new FormData(form);
      const body = {operation: role ? "edit" : "create", ...(role ? {role: role.key, revision: role.revision} : {}),
        ...Object.fromEntries(["title", "description", "watch", "action"].map(key => [key, fd.get(key)])),
        stipend_cents: Math.round(Number(fd.get("stipend")) * 100), grants: fd.getAll("grant")};
      const error = dlg.querySelector("#roleDialogError");
      error.hidden = true;
      button.disabled = true;
      try {
        if (role && !reviewed) {
          const impact = await changeRole({...body, preview: true});
          if (!form.isConnected || !dlg.open) return;
          const current = new FormData(form);
          if (JSON.stringify([...current]) !== JSON.stringify([...fd])) return;
          dlg.querySelector("#roleImpact").innerHTML = roleImpactHTML(impact);
          button.textContent = "Save changes";
          reviewed = true;
        } else {
          await changeRole(body);
          if (form.isConnected) dlg.close();
          toast(role ? "Role updated." : "Role created.");
          if (host.isConnected) staffRoles();
        }
      } catch (e) { error.textContent = e.message; error.hidden = false; }
      finally { button.disabled = false; }
    };
  }

  async function confirmLifecycle(role, operation) {
    const verbs = {duplicate: "Duplicate", retire: "Retire", reactivate: "Reactivate", delete: "Delete"};
    const explain = {duplicate: "Copies details, stipend and grants into a new role with no assignments.",
      retire: "Retained assignments lose access and future compensation until this role is reactivated.",
      reactivate: "Retained assignments regain their configured permissions and weekly stipend.",
      delete: "Deletes this definition and its grants. Historical audit and payroll entries remain."};
    const lifecycleBody = {operation, role: role.key, revision: role.revision};
    const dlg = dialog(`<h2 id="roleDialogTitle">${verbs[operation]} ${esc(role.title)}</h2><p>${explain[operation]}</p>
      <div id="roleLifecycleImpact"></div><p id="roleDialogError" class="notice err" role="alert" hidden></p>
      <div class="row role-dialog-footer"><button type="button" class="btn ghost" data-role-close>Cancel</button>
      <button type="button" class="btn" id="roleLifecycleConfirm">${verbs[operation]} role</button></div>`);
    const button = dlg.querySelector("#roleLifecycleConfirm");
    const error = dlg.querySelector("#roleDialogError");
    if (operation === "retire" || operation === "reactivate") {
      button.disabled = true;
      try {
        const impact = await changeRole({...lifecycleBody, preview: true});
        if (!button.isConnected) return;
        dlg.querySelector("#roleLifecycleImpact").innerHTML = roleImpactHTML(impact);
        button.disabled = false;
      } catch (e) { error.textContent = e.message; error.hidden = false; }
    }
    button.onclick = async () => {
      button.disabled = true;
      try {
        await changeRole({...lifecycleBody, ...(["retire", "reactivate", "delete"].includes(operation) ? {confirmed: true} : {})});
        dlg.close();
        if (host.isConnected) staffRoles();
      } catch (e) { error.textContent = e.message; error.hidden = false; button.disabled = false; }
    };
  }

  function renderAssignments() {
    const unknown = holders.filter(h => h.status === "legacy" || h.status === "deleted" || !h.name);
    root.innerHTML = `${unknown.length ? `<p class="notice">${unknown.length} unresolved assignment${unknown.length === 1 ? "" : "s"}. Review the pilot and role identifiers below.</p>` : ""}
      ${admin ? `<form id="roleAssign" class="panel role-assign-form">
        <label>Pilot ID <input name="pilot_id" required maxlength="50" placeholder="PAC0002" value="${esc(S.rolePreviewPilot || "")}"></label>
        <label>Role <select name="role"><option value="">Choose a role</option>${roles.filter(r => r.status === "active").map(r =>
          `<option value="${esc(r.key)}">${esc(r.title)}</option>`).join("")}</select></label>
        <label class="full">Assignment note <input name="note" maxlength="500"></label>
        <div class="row full"><button type="submit" class="btn" id="roGo">Review assignment</button>
        <button type="button" class="btn ghost" id="roleAccess">Preview pilot access</button></div>
      </form>` : ""}
      <div class="table-wrap"><table class="fin-table role-table"><thead><tr><th>Pilot</th><th>Role</th><th>Since</th>
      ${admin ? "<th>Assignment note</th>" : ""}<th>Weekly contribution</th>${admin ? "<th>Actions</th>" : ""}</tr></thead><tbody>
      ${holders.map(h => `<tr><td><strong>${esc(h.name || "Unknown pilot")}</strong> <span class="muted">${staffPilotLink(h.pilot_id, {current:true})}</span></td>
        <td>${esc(h.title)}${h.status === "active" ? "" : ` <span class="tag amber">${esc(h.status)}</span>`}</td><td>${roleDate(h.since)}</td>
        ${admin ? `<td>${esc(h.note || "—")}</td>` : ""}<td>${roleMoney(Math.round(h.pay * 100))}</td>
        ${admin ? `<td><div class="role-actions"><button class="btn ghost small" data-access-pilot="${esc(h.pilot_id)}">Preview</button>
        <button class="btn ghost small" data-revoke-pilot="${esc(h.pilot_id)}" data-revoke-role="${esc(h.role)}">Revoke</button></div></td>` : ""}</tr>`).join("")}</tbody></table></div>
      ${holders.length ? "" : '<p class="muted">No roles have been assigned.</p>'}`;
    if (!admin) return;
    const form = root.querySelector("#roleAssign");
    form.onsubmit = e => {
      e.preventDefault();
      const body = Object.fromEntries(new FormData(form));
      if (!body.role) { toast("Choose a role to assign."); return; }
      body.pilot_id = body.pilot_id.trim().toUpperCase();
      previewPilot(body.pilot_id, body);
    };
    root.querySelector("#roleAccess").onclick = () => {
      if (form.elements.pilot_id.reportValidity()) previewPilot(form.elements.pilot_id.value.trim().toUpperCase());
    };
    root.querySelectorAll("[data-access-pilot]").forEach(b => b.onclick = () => previewPilot(b.dataset.accessPilot));
    root.querySelectorAll("[data-revoke-pilot]").forEach(b => b.onclick = () =>
      previewPilot(b.dataset.revokePilot, {pilot_id: b.dataset.revokePilot, role: b.dataset.revokeRole, remove: true}));
  }

  async function previewPilot(pid, proposed) {
    if (!pid) return;
    S.rolePreviewPilot = pid;
    const query = proposed ? "?" + new URLSearchParams({role: proposed.role, operation: proposed.remove ? "revoke" : "assign"}) : "";
    const dlg = dialog('<h2 id="roleDialogTitle">Effective access preview</h2><p data-role-loading class="muted">Loading pilot access…</p><button class="btn ghost" data-role-close>Close</button>');
    const loading = dlg.querySelector("[data-role-loading]");
    let p;
    try { p = await api("/api/staff/roles/access/" + encodeURIComponent(pid) + query); }
    catch (e) {
      // Orphaned legacy assignments can be revoked even if their pilot account is gone.
      if (e.status === 404 && proposed?.remove &&
          holders.some(h => h.pilot_id === proposed.pilot_id && h.role === proposed.role && !h.name)) {
        if (loading.isConnected && dlg.open) showOrphanRevocation(proposed);
      } else loading.textContent = e.message;
      return;
    }
    if (!loading.isConnected || !dlg.open) return;
    const roleName = key => byKey.get(key)?.title || key;
    const authority = [p.full_staff && "Site Administrator account", p.ceo && "CEO role", p.observer_assigned && "Staff Observer (assigned)",
      p.role_admin && "Role administration"].filter(Boolean);
    const submit = proposed && !p.projection.blocked;
    dialog(`<h2 id="roleDialogTitle">Effective access preview</h2>
      <p><strong>${esc(p.pilot.name)}</strong> · ${staffPilotLink(p.pilot.id, {current:true})}${p.can_sign_in ? "" : " · Sign-in unavailable"}</p>
      <div class="role-preview-summary"><div><h3>Protected authority</h3><p>${authority.join(" · ") || "None"}</p></div>
      <div><h3>Weekly role compensation</h3><p>${roleMoney(p.pay_cents)}</p></div></div>
      <h3>Assigned roles</h3>${p.assignments.length ? `<ul>${p.assignments.map(r => `<li><strong>${esc(r.title)}</strong>
        · ${esc(r.status)} · ${roleMoney(Math.round(r.pay * 100))}/wk · ${roleDate(r.since)}${r.note ? `<br><span class="muted">${esc(r.note)}</span>` : ""}</li>`).join("")}</ul>`
        : '<p class="muted">No assignments.</p>'}
      <h3>Effective scoped grants</h3>
      ${Object.keys(p.grants).length ? `<ul class="role-preview-grants">${Object.entries(p.grants).map(([key, roles]) => {
        const c = caps.get(key);
        return `<li><b>${esc(c.title)}</b> <span class="tag">${esc(c.access)}</span><br>
          <span>From ${esc(roles.map(roleName).join(", "))}</span><small class="muted">${esc(c.note)}</small></li>`;
      }).join("")}</ul>` : '<p class="muted">No scoped role grants.</p>'}
      ${p.projection ? `<div class="notice"><h3>${proposed.remove ? "Revoke" : "Assign"} ${esc(roleName(proposed.role))}</h3>
        ${p.projection.blocked ? "<p>Transfer CEO to another authorized Site Administrator account first.</p>" : impactHTML(p.projection)}</div>` : ""}
      <p id="roleDialogError" class="notice err" role="alert" hidden></p>
      <div class="row role-dialog-footer"><button type="button" class="btn ghost" data-role-close>${submit ? "Cancel" : "Close"}</button>
      ${submit ? `<button type="button" class="btn" id="roleAssignmentConfirm">${proposed.remove ? "Revoke role" : "Assign role"}</button>` : ""}</div>`);
    if (submit) bindAssignment(dlg, proposed);
  }

  function showOrphanRevocation(body) {
    const dlg = dialog(`<h2 id="roleDialogTitle">Revoke unresolved assignment</h2>
      <p>Remove ${esc(body.role)} from ${esc(body.pilot_id)}?</p>
      <p id="roleDialogError" class="notice err" role="alert" hidden></p>
      <div class="row role-dialog-footer"><button class="btn ghost" type="button" data-role-close>Cancel</button>
        <button class="btn" type="button" id="roleAssignmentConfirm">Revoke role</button></div>`);
    bindAssignment(dlg, body);
  }

  function bindAssignment(dlg, body) {
    const button = dlg.querySelector("#roleAssignmentConfirm");
    button.onclick = async () => {
      button.disabled = true;
      try {
        await changeRole(body, "/api/staff/roles");
        dlg.close();
        if (body.pilot_id === S.me?.id) await refreshStaffAuthorization();
        if (host.isConnected) staffRoles();
      } catch (e) {
        const error = dlg.querySelector("#roleDialogError");
        error.textContent = e.message; error.hidden = false; button.disabled = false;
      }
    };
  }

  async function showAudit(before) {
    const dlg = dialog('<h2 id="roleDialogTitle">Role audit history</h2><p data-role-loading class="muted">Loading audit history…</p><button class="btn ghost" data-role-close>Close</button>');
    const loading = dlg.querySelector("[data-role-loading]");
    const actions = {grant_site_administrator: "Grant Site Administrator", revoke_site_administrator: "Revoke Site Administrator",
      publish_acars_build: "Publish ACARS build", replace_acars_build: "Replace ACARS build",
      remove_acars_build: "Remove ACARS build", restore_acars_release: "Restore ACARS releases"};
    const subjects = {full_staff: "Account authority", acars_release: "ACARS software releases"};
    try {
      const d = await api("/api/staff/roles/audit" + (before ? "?before=" + before : ""));
      if (!loading.isConnected || !dlg.open) return;
      dialog(`<h2 id="roleDialogTitle">Role audit history</h2>${d.entries.length ? d.entries.map(entry =>
        `<details class="role-audit-entry"><summary><b>${esc(actions[entry.action] || entry.action)}</b> · ${esc(subjects[entry.role_id] || byKey.get(entry.role_id)?.title || entry.role_id)} · ${staffPilotLink(entry.actor_pilot_id, {at:entry.occurred_at})} · ${roleDate(entry.timestamp)}</summary>
          ${entry.pilot_id ? `<p>Pilot ${staffPilotLink(entry.pilot_id, {at:entry.occurred_at})}</p>` : ""}<div class="role-audit-values"><div><b>Before</b><pre>${esc(JSON.stringify(entry.before_state, null, 2) || "—")}</pre></div>
          <div><b>After</b><pre>${esc(JSON.stringify(entry.after_state, null, 2) || "—")}</pre></div></div></details>`).join("") :
        '<p class="muted">No role changes recorded.</p>'}
        <div class="row role-dialog-footer"><button class="btn ghost" data-role-close>Close</button>
        ${d.next ? '<button class="btn" id="roleAuditOlder">Older entries</button>' : ""}</div>`);
      if (d.next) dlg.querySelector("#roleAuditOlder").onclick = () => showAudit(d.next);
    } catch (e) { loading.textContent = e.message; }
  }

  selectTab(tabs.some(([key]) => key === S.rolesTab) ? S.rolesTab : "catalogue");
}

async function staffRelief(host = $("#staffBody"), page = 1) {
  const body = host;
  body.innerHTML = `<p class="muted">Checking disaster alerts…</p>`;
  let d;
  try { d = await api(`/api/staff/relief?page=${page}`); } catch (e) { body.innerHTML = `<div class="notice err">${esc(e.message)}</div>`; return; }
  const when = t => t ? new Date(t * 1000).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "never";
  const tag = { draft: '<span class="tag amber">Waiting for review</span>', later: '<span class="tag amber">Remind later</span>', posted: '<span class="tag green">Posted</span>',
    held: '<span class="tag">Held</span>', dismissed: '<span class="tag dark">Dismissed</span>', closed: '<span class="tag dark">Closed</span>',
    archived: '<span class="tag dark">Archived</span>' };
  const checks = [["facts", "The facts match the linked source, and nothing is exaggerated or guessed."],
    ["help", "The affected country has asked for, or accepted, international relief flights, so an airlift from a UN depot is realistic."],
    ["tone", "The wording is calm and respectful: no hype, nothing that makes it sound exciting."],
    ["links", "The “How to help” links go to real, active appeals."],
    ["timing", "The timing is right: the event is active or recent and relief flights are relevant now. For something that just happened and may not need an airlift yet, waiting a day or two is fine."]];
  const draftHTML = x => {
    const open = x.status === "draft" || x.status === "later";
    const completed = x.participation;
    const artwork = `/api/staff/relief-art/${encodeURIComponent(x.id)}/current`;
    return `<details class="relief-draft" ${open && x === d.drafts.find(y => y.status === "draft" || y.status === "later") ? "open" : ""}>
    <summary><b>${esc(x.label || x.title)}</b> <span class="muted mono">· ${esc(x.alert)} · drafted ${esc(when(x.created))}</span> ${tag[x.status] || ""}</summary>
    <div class="relief-draft-body">
      <div class="relief-patch-preview">
        ${achievementImage(artwork, "Operation patch preview", "relief-patch-image", 80)}
        <div>${artworkButton("relief", x.id, "Relief mission artwork")}<small>Recommended · 1024 × 1024 with transparency</small></div>
      </div>
      <div class="relief-facts"><div><small>Participating pilots</small><b>${fmt(completed.pilots)}</b></div>
        <div><small>Qualifying flights</small><b>${fmt(completed.flights)}</b></div>
        <div><small>Cargo delivered</small><b>${fmt(completed.cargo_lbs)} lb</b></div>
        <div><small>Event patches earned</small><b>${fmt(completed.patches)}</b></div></div>
        ${completed.recognition_enabled === 0 ? '<p class="muted">Operation patches were disabled at publication.</p>' : ""}
      ${x.held ? `<p><b>Held:</b> ${esc(x.reason)}</p>` : `
      <div class="relief-facts"><div><small>Route</small><b class="mono">${esc(x.origin)} → ${esc(x.destination)}</b></div><div><small>Distance</small><b>${fmt(x.distance_nm)} nm</b></div>
        <div><small>Aircraft</small><b>${esc(S.fleet[x.aircraft]?.name || x.aircraft)}</b></div><div><small>Payload</small><b>${fmt(x.payload_kg)} kg</b></div></div>
      <p class="muted" style="font-size:14px">From the humanitarian depot at ${esc(x.depot_city)} to ${esc(x.dest_name || x.dest_city)}, ${fmt(x.event_to_airport_nm)} nm from the event. ${esc(x.severity || "")}</p>
      <p style="font-size:14px">Cargo: ${(x.cargo || []).map(i => `${esc(i.item)} (${esc(i.pieces)})`).join(" · ")}</p>`}
      <p style="font-size:14px">Source: <a href="${esc(x.report_url)}" target="_blank" rel="noopener">GDACS alert</a>${x.mission_id ? ` · Mission <b class="mono">${esc(x.mission_id)}</b>` : ""}${x.status === "later" && x.post_after ? ` · Remind after ${esc(when(x.post_after))}` : ""}</p>
      ${open ? `<form class="relief-form" data-id="${esc(x.id)}">
        <label>Aircraft <select name="aircraft">${(x.aircraft_options || []).map(t => `<option value="${esc(t)}" ${t === x.aircraft ? "selected" : ""}>${esc(S.fleet[t]?.name || t)}</option>`).join("")}</select></label>
        <label>Note added to the briefing (optional)<textarea name="note" rows="2" maxlength="600">${esc(x.note || "")}</textarea></label>
        <fieldset><legend>How to help links (title | https:// link, one per line)</legend><textarea name="helplinks" rows="3">${esc(x.help.map(h => h.join(" | ")).join("\n"))}</textarea></fieldset>
        <label><input type="checkbox" name="recognition" ${x.recognition_enabled === false ? "" : "checked"}> Award an operation patch to each qualifying pilot</label>
        <button class="btn ghost small" type="button" data-act="edit">Save changes</button>
        <fieldset class="relief-checks"><legend>Before you post: all five must be ticked</legend>${checks.map(([k, t]) => `<label><input type="checkbox" name="${k}"> ${t}</label>`).join("")}</fieldset>
        <div class="row" style="gap:10px;flex-wrap:wrap"><button class="btn small" type="button" data-act="post" disabled>Post mission</button>
          <button class="btn ghost small" type="button" data-act="later">Remind me in 24 hours</button><button class="btn ghost small" type="button" data-act="dismiss">Dismiss</button></div>
        <p class="muted" style="font-size:13px">Dismissed drafts never come back for the same event.</p></form>`
      : x.status === "posted" ? `<button class="btn ghost small" type="button" data-close="${esc(x.id)}">Close this mission now</button>` : ""}
    </div></details>`;
  };
  body.innerHTML = `<p class="muted" style="max-width:90ch">Drafts come from real <a href="https://www.gdacs.org/" target="_blank" rel="noopener">GDACS</a> alerts at Orange or Red level for earthquakes, tropical cyclones, floods and volcanoes from the last two weeks. Nothing is posted until you review it. Events that ended more than three days ago are skipped, and events in PAC's conflict zones are held. Last checked: ${esc(when(d.fetched))}.</p>
    <div class="row">${artworkButton("relief", "badge:relief_10", "Relief pilot badge artwork")}</div>
    ${d.error ? `<div class="notice err">Couldn't reach GDACS on the last check (${esc(d.error)}). It tries again within the hour.</div>` : ""}
    ${d.drafts.length ? d.drafts.map(draftHTML).join("") : `<p>No drafts on this page.</p>`}
    ${d.page > 1 || d.has_more ? `<div class="row">
      <button class="btn ghost small" data-relief-page="${d.page - 1}" ${d.page <= 1 ? "disabled" : ""}>Newer events</button>
      <button class="btn ghost small" data-relief-page="${d.page + 1}" ${d.has_more ? "" : "disabled"}>Older events</button></div>` : ""}`;
  bindArtworkEditor(body);
  body.querySelectorAll("[data-relief-page]").forEach(b => b.onclick = () => staffRelief(host, Number(b.dataset.reliefPage)));
  const send = async (id, act, payload) => {
    try { await api(`/api/staff/relief/${encodeURIComponent(id)}/${act}`, { method: "POST", body: payload || {} }); return true; } catch (e) { toast(e.message); return false; }
  };
  body.querySelectorAll(".relief-form").forEach(f => {
    const id = f.dataset.id, post = f.querySelector('[data-act="post"]');
    const ready = () => { post.disabled = !checks.every(([k]) => f[k].checked); };
    checks.forEach(([k]) => f[k].onchange = ready);
    const edits = () => ({ aircraft: f.aircraft.value, note: f.note.value, recognition_enabled: f.recognition.checked,
      help: f.helplinks.value.split("\n").map(l => l.split("|").map(x => x.trim())).filter(p => p.length >= 2).map(p => [p[0], p.slice(1).join("|")]) });
    f.querySelector('[data-act="edit"]').onclick = async () => { if (await send(id, "edit", edits())) { toast("Draft saved."); staffRelief(host); } };
    post.onclick = async () => {
      if (!(await send(id, "edit", edits()))) return;
      const checksOn = Object.fromEntries(checks.map(([k]) => [k, f[k].checked]));
      if (await send(id, "post", { checks: checksOn })) { toast("Relief mission posted."); staffRelief(host); }
    };
    f.querySelector('[data-act="later"]').onclick = async () => { if (await send(id, "later", { hours: 24 })) { toast("We'll keep it for later."); staffRelief(host); } };
    f.querySelector('[data-act="dismiss"]').onclick = async () => { if (await send(id, "dismiss")) { toast("Dismissed."); staffRelief(host); } };
  });
  body.querySelectorAll("[data-close]").forEach(b => b.onclick = async () => { if (await send(b.dataset.close, "close")) { toast("Mission closed."); staffRelief(host, page); } });
}
