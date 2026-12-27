/* ================= Operations › Interline: freight PAC carries with the other Interline airlines ================= */
const IL_COLORS = { PRA: "#C80000", ARC: "#2F5DA8", PNW: "#3C7A3A", FAE: "#0B6E7A", HVA: "#7A4B12" };
function ilColor(code) {
  if (IL_COLORS[code]) return IL_COLORS[code];
  let h = 0; for (const c of String(code || "")) h = (h * 31 + c.charCodeAt(0)) % 360;
  return `hsl(${h} 45% 34%)`;
}
const ilBadge = code => `<span class="il-va" style="background:${ilColor(code)}">${esc(code || "?")}</span>`;
function ilSpan(s) {
  s = Math.max(0, Number(s) || 0);
  return s < 3600 ? `${Math.max(1, Math.round(s / 60))} min` : s < 86400 * 2 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} d`;
}
const ilDay = t => { const d = typeof t === "number" ? new Date(t * 1000) : new Date(t); return isNaN(d) ? "" : d.toLocaleDateString("en-US", { month: "short", day: "numeric" }); };
const ilWhat = x => `<b>${esc(x.description)}</b><div class="il-sub">${[x.pcs ? `${x.pcs} pc${x.pcs === 1 ? "" : "s"}` : "", x.lb ? `${fmt(x.lb)} lb` : "", (x.shc || []).join(" ")].filter(Boolean).map(esc).join(" · ")}</div>`;

async function loadInterline() {
  const root = $("#interlineRoot");
  if (!root) return;
  if (!S.interline) root.innerHTML = `<p class="muted">Loading Interline freight…</p>`;
  try { S.interline = await api("/api/interline"); } catch (e) { root.innerHTML = `<p class="muted">${esc(e.message)}</p>`; return; }
  renderInterline();
}
function renderInterline() {
  const root = $("#interlineRoot"), d = S.interline;
  if (!root || !d) return;
  const onlyMine = !!S.interlineMine;
  const out = (d.outbound || []).filter(x => !onlyMine || x.mine);
  const st = d.stats || {};
  root.innerHTML = `<div class="il-head">
      <div><div class="kicker">Operations › Interline</div><h1>Interline freight</h1>
        <p class="muted">PAC carries freight across the network; partner airlines take it the last mile, and hand theirs to us. Everything here comes from the Interline Bridge${d.updated ? `, last checked ${ilSpan(Date.now() / 1000 - d.updated)} ago` : ""}.</p></div>
      <div class="il-stats">
        <div><span>Delivered this month</span><b>${fmt(st.delivered_month || 0)}</b></div>
        <div><span>On the network now</span><b>${fmt(st.moving || 0)}</b></div>
        <div><span>Member airlines</span><b>${fmt(st.members || 0)}</b></div>
      </div></div>
    ${d.enabled ? "" : `<div class="notice">The Interline Bridge is switched off right now, so nothing new comes in or goes out. What's below is from the last time it ran.</div>`}

    <section class="il-card">
      <div class="il-card-h"><div><h2>Awaiting PAC transport</h2><p class="il-sub">Track partner freight in PAC custody, from warehouse acceptance through delivery or onward handoff.</p></div></div>
      ${(d.waiting || []).length ? `<div class="il-scroll"><table class="il-table"><thead><tr><th class="il-w30">Freight</th><th>At</th><th>Going to</th><th>From</th><th>Status</th><th class="il-r">Carry it</th></tr></thead><tbody>
        ${d.waiting.map(x => `<tr><td>${ilWhat(x)}<div class="il-sub">${esc(x.awb)}</div></td>
          <td><b class="il-mono">${esc(x.at)}</b><div class="il-sub">${esc(x.at_name)}</div></td>
          <td><b class="il-mono">${esc(x.dest)}</b><div class="il-sub">${esc(x.dest_name)}${x.route?.via ? ` · 1 stop via ${esc(x.route.via)}` : ""}</div></td>
          <td>${ilBadge(x.from_va)}<div class="il-sub">${esc(x.arrived_flight || x.from_name || "")}</div></td>
          <td>${esc({awaiting:"Awaiting PAC transport",intermediate:"At intermediate station",reserved:"Reserved",
                     in_transit:"In transit",delivered:"Delivered",sync_pending:"Bridge synchronization pending"}[x.phase] || "")}
             ${x.giveback_s != null ? `<div class="il-sub">Giveback in ${ilSpan(x.giveback_s)}</div>` : ""}</td>
          <td class="il-r">${!["awaiting","intermediate"].includes(x.phase) ? "—" : x.route ? `<button type="button" class="btn small" data-il-carry="${esc(x.id)}" data-il-route="${esc(x.route.id)}">${esc(x.route.id)} ${esc(x.route.from)} → ${esc(x.route.to)}</button>`
            : `<button type="button" class="btn ghost small" data-il-from="${esc(x.at)}">Flights from ${esc(x.at)}</button>`}</td></tr>`).join("")}
      </tbody></table></div>` : `<p class="il-empty">Nothing waiting right now. When a partner leaves freight at a PAC station for somewhere PAC flies, it shows up here.</p>`}
    </section>

    <section class="il-card">
      <div class="il-card-h"><div><h2>Your freight's onward journey</h2><p class="il-sub">What PAC flights left at partner gateways, and where it is now. Yours are highlighted.</p></div>
        <div class="il-toggle" role="group" aria-label="Whose freight"><button type="button" data-il-mine="0" aria-pressed="${!onlyMine}">All PAC</button><button type="button" data-il-mine="1" aria-pressed="${onlyMine}">Only mine</button></div></div>
      ${out.length ? `<div class="il-scroll"><table class="il-table"><thead><tr><th class="il-w30">Freight</th><th>Route</th><th>PAC flight</th><th>Onward by</th><th>Status</th></tr></thead><tbody>
        ${out.map(x => `<tr class="${x.mine ? "il-mine" : ""}"><td>${ilWhat(x)}</td>
          <td><b class="il-mono">${esc(x.gateway || "?")} → ${esc(x.dest)}</b><div class="il-sub">${esc(x.dest_name)}</div></td>
          <td>${esc(x.flight || "")}${x.pilot ? ` · ${x.mine ? "<b>you</b>" : esc(x.pilot)}` : ""}<div class="il-sub">${ilDay(x.flown_at)}</div></td>
          <td>${x.carrier ? `${ilBadge(x.carrier)}<div class="il-sub">${esc(x.carrier_name)}${x.carrier_flight ? ` · ${esc(x.carrier_flight)}` : ""}</div>` : `<span class="muted">—</span>`}</td>
          <td>${x.status === "delivered" ? `<span class="il-pill done">Delivered</span><div class="il-sub">${ilDay(x.delivered_at)}</div>`
            : x.status === "on_way" ? `<span class="il-pill way">On its way</span><div class="il-sub">claimed ${ilDay(x.updated)}</div>`
            : x.status === "handoff_pending" || x.status === "sync_pending"
              ? `<span class="il-pill wait">${x.status === "sync_pending" ? "Bridge synchronization pending" : "Awaiting partner handoff"}</span>`
              : `<span class="il-pill wait">Waiting for partner acceptance</span><div class="il-sub">${(x.fly_there || []).length ? `${esc(x.fly_there.join(" and "))} fl${x.fly_there.length === 1 ? "ies" : "y"} there` : "for a partner pilot"}</div>`}</td></tr>`).join("")}
      </tbody></table></div>` : `<p class="il-empty">${onlyMine ? "None of yours yet. Fly a PAC leg into a partner gateway (the network below) and the freight you carry on for them shows up here." : "No freight handed on in the last six weeks."}</p>`}
    </section>

    <section class="il-card il-pad">
      <div class="il-card-h il-nopad"><div><h2>The network</h2><p class="il-sub">Who takes freight on from where. A PAC flight into one of these gateways carries a little freight on for that airline.</p></div>
        ${d.bridge_url ? `<a class="btn ghost small" href="${esc(d.bridge_url)}" target="_blank" rel="noopener">Interline Bridge ↗</a>` : ""}</div>
      <div class="il-net">
        ${(d.members || []).map(m => `<div class="il-member"><div class="il-member-h">${ilBadge(m.code)}<b>${esc(m.name)}</b></div>
          <div class="il-sub">${(m.gateways || []).map(g => `<b class="il-mono">${esc(g.icao)}</b> ${g.dests.length ? `→ ${esc(g.dests.join(" "))}${g.more ? ` +${g.more}` : ""}` : esc(g.name || "")}`).join(" · ") || "No gateways listed yet"}</div>
          ${m.code !== "PRA" && !(m.gateways || []).some(g => g.dests.length) ? `<div class="il-gap">No onward airports listed yet, so PAC flights can't carry anything on for ${esc(m.name)}. They add them on their Bridge Network page, after each gateway.</div>`
            : m.code !== "PRA" && (m.gateways || []).some(g => !g.dests.length) ? `<div class="il-gap">${esc((m.gateways || []).filter(g => !g.dests.length).map(g => g.icao).join(", "))}: no onward airports listed yet.</div>` : ""}</div>`).join("")}
        <div class="il-member il-invite">Know a cargo VA? ${d.bridge_url ? `<a href="${esc(d.bridge_url)}" target="_blank" rel="noopener">Tell them about Interline</a>` : "Tell them about Interline"}</div>
      </div>
    </section>`;
  root.querySelectorAll("[data-il-mine]").forEach(b => b.onclick = () => { S.interlineMine = b.dataset.ilMine === "1"; renderInterline(); });
  root.querySelectorAll("[data-il-carry]").forEach(b => b.onclick = () => ilCarry(b.dataset.ilRoute, b.dataset.ilCarry));
  root.querySelectorAll("[data-il-from]").forEach(b => b.onclick = () => ilFlightsFrom(b.dataset.ilFrom));
}
function ilCarry(routeId, shipmentId) {
  // open the PAC flight with this freight already ticked on the load sheet as transfer cargo (the pilot can untick it)
  if (!(S.routes || []).some(r => r.id === routeId)) { toast("That flight isn't on the board right now. Try Missions › Network."); return; }
  resetMissionFilters();
  S.interlinePick = { missionId: routeId, id: shipmentId };
  S.board = "network"; S.region = "All"; S.netSearch = routeId; S.netLimit = 40; S.selected = null;
  show("missions");
  setTimeout(() => selectMission(routeId), 120);
}
function ilFlightsFrom(icao) {
  resetMissionFilters();
  S.board = "network"; S.region = "All"; S.netSearch = icao; S.netLimit = 40; S.selected = null;
  show("missions");
}
function interlinePreselect(m) {
  // after the saved planning draft is applied, so a draft from an earlier visit doesn't untick it
  const p = S.interlinePick;
  if (!p || p.missionId !== m.id) return;
  S.interlinePick = null;
  const ids = S.cargoTransferIds[m.id] || [];
  if (!ids.includes(p.id)) S.cargoTransferIds[m.id] = [...ids, p.id].slice(0, 50);
  toast("The partner freight is ticked on the load sheet as transfer cargo. Untick it there if it doesn't fit.", 7000);
}
