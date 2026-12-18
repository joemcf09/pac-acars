/* Profile › Cockpit tablet: the pilot's personal key for reading their dispatch release as JSON (tablet.py) */
async function loadTabletKey(fresh) {
  const box = $("#tabletKey"), current = currentView("profile"); if (!box) return;
  const active = () => current() && box.isConnected;
  let d = fresh;
  if (!d) { try { d = await api("/api/profile/tablet-key"); } catch (e) { if (active()) box.innerHTML = `<h2>Cockpit tablet</h2><p class="panel-sub">${esc(e.message)}</p>`; return; } }
  if (!active()) return;
  const base = location.origin;
  const k = d.key, when = t => t ? new Date(t * 1000).toLocaleString() : "never";
  box.innerHTML = `<h2>Cockpit tablet</h2>
    <p class="panel-sub">Load your dispatch release (weights, units, shipments, transfers and the NOTOC) on a cockpit tablet or EFB.
      Your key reads your own flights only, and can't sign in or change anything. Treat it like a password.</p>
    <div style="padding:0 16px 16px">
      ${d.new_key ? `<div style="margin-bottom:12px;padding:10px 12px;border:1px solid var(--line, #E1E4E8);border-left:4px solid var(--red, #C80000);border-radius:4px"><b>Your new key.</b> Copy it now: PAC shows it only this once.
        <div class="row" style="margin-top:8px;gap:8px;flex-wrap:wrap"><code id="tkValue" style="user-select:all;overflow-wrap:anywhere">${esc(d.new_key)}</code>
        <button class="btn ghost" id="tkCopy" type="button">Copy</button></div></div>` : ""}
      <p style="margin:0 0 10px">${k ? `Key ending <b>…${esc(k.hint)}</b> · made ${esc(when(k.created))} · last used ${esc(when(k.last_used))}` : "You have no tablet key yet."}</p>
      <div class="row" style="gap:8px;flex-wrap:wrap">
        <button class="btn" id="tkMake" type="button">${k ? "Make a new key" : "Make a tablet key"}</button>
        ${k ? `<button class="btn ghost" id="tkRevoke" type="button">Revoke key</button>` : ""}
      </div>
      <p class="muted" style="font-size:13px;margin:12px 0 0">Send the key as the header <code>Authorization: Bearer &lt;key&gt;</code>, never in the address.<br>
        Your booked flight: <code>GET ${esc(base)}/api/tablet/release/current</code><br>
        A flight by number (booked or filed): <code>GET ${esc(base)}/api/tablet/release/PAC9644</code></p>
    </div>`;
  const copy = box.querySelector("#tkCopy");
  if (copy) copy.onclick = async () => {
    try { await navigator.clipboard.writeText(d.new_key); toast("Key copied."); }
    catch (e) { if (!active() || !copy.isConnected) return; const r = document.createRange(); r.selectNodeContents(box.querySelector("#tkValue")); const s = getSelection(); s.removeAllRanges(); s.addRange(r); toast("Press Ctrl+C to copy the key."); }
  };
  box.querySelector("#tkMake").onclick = async () => {
    if (k && !confirm("Make a new key? Your current key stops working at once.")) return;
    try {
      const data = await api("/api/profile/tablet-key", { method: "POST" });
      if (active()) loadTabletKey(data);
    } catch (e) { toast(e.message); }
  };
  const revoke = box.querySelector("#tkRevoke");
  if (revoke) revoke.onclick = async () => {
    if (!confirm("Revoke your tablet key? Your tablet stops loading the release until you make a new key.")) return;
    try {
      const data = await api("/api/profile/tablet-key", { method: "DELETE" });
      if (active()) loadTabletKey(data);
      toast("Tablet key revoked.");
    } catch (e) { toast(e.message); }
  };
}
