const SHOP_KINDS = {patch: "Patches", collectible: "Collectibles", frame: "Badge frames",
  gear: "Pilot gear", perk: "Consumable passes", timed: "Timed passes", service: "Aircraft services"};
const SHOP_STATES = ["draft", "active", "disabled", "retired", "deleted"];
const SHOP_EFFECT_NAMES = {jumpseat_pass: "Jumpseat", ferry_discount_pass: "Ferry discount",
  hard_landing_pass: "Hard landing review", fleet: "Fleet access"};

async function staffShop() {
  const host = $("#staffBody");
  const url = "/api/staff/shop/products";
  const state = S.shopManagement ||= {query: "", kind: "", status: "", sort: "order", availability: ""};
  host.innerHTML = '<p role="status">Loading Shop Management…</p>';
  try {
    const data = await api(url);
    if (!host.isConnected || S.staffTab !== "shopadmin") return;
    renderShopManagement(host, data, state, url);
  } catch (e) {
    host.textContent = e.message;
  }
}

function shopOptions(values, selected) {
  return Object.entries(values).map(([key, label]) =>
    `<option value="${esc(key)}" ${key === selected ? "selected" : ""}>${esc(label)}</option>`).join("");
}

function shopFallback(row) {
  const p = {id: row.id, ...row.terms};
  if (row.kind === "patch") return patchSVG(p, 96);
  if (row.kind === "collectible") return collectibleArt(p);
  if (row.kind === "frame") {
    return `<div class="frame-demo frame-${esc(p.style || p.id)}"><img src="/static/pilot-photo-default.svg" alt="Badge frame preview"></div>`;
  }
  if (row.kind === "perk" || row.kind === "timed") return shopTicket(p, esc(p.icon));
  return `<div class="gear-art">${esc(p.icon)}</div>`;
}

function renderShopManagement(host, data, state, url) {
  const filter = (name, title, options) => `<label>${title}<select name="${name}">${shopOptions(options, state[name])}</select></label>`;
  const statusOptions = Object.fromEntries(SHOP_STATES.map(s => [s, s[0].toUpperCase() + s.slice(1)]));
  host.innerHTML = `<section class="panel shop-management"><h2>Shop Management</h2>
    <p>${data.enabled ? "Shop open" : "Shop closed"} · ${data.products.filter(p => p.available).length} available ·
      ${data.products.filter(p => p.state === "draft").length} drafts</p>
    <div class="row"><button class="btn" data-shop-new>Create product</button>
      <button class="btn ghost" data-shop-preview>Shop preview</button></div>
    <div class="shop-management-filters">
      <label>Search products<input type="search" name="query" value="${esc(state.query)}"></label>
      ${filter("kind", "Category", {"": "All categories", ...SHOP_KINDS})}
      ${filter("status", "Status", {"": "All current products", ...statusOptions})}
      ${filter("availability", "Availability", {"": "Any availability", yes: "On sale", no: "Unavailable"})}
      ${filter("sort", "Sort by", {order: "Display order", name: "Name", price: "Price"})}
    </div><div data-shop-results></div></section>
    <dialog class="shop-management-dialog" aria-labelledby="shopEditorTitle"></dialog>`;
  const results = host.querySelector("[data-shop-results]");
  const dialog = host.querySelector("dialog");
  const price = p => p.terms.price ?? p.terms.base;
  const priceLabel = p => p.id === "reposition"
    ? `${money(p.terms.base)} + ${money(p.terms.per_nm * 100)} per 100 nm` : money(price(p));
  function showList() {
    const query = state.query.trim().toLowerCase();
    const rows = data.products.filter(p =>
      (state.status ? p.state === state.status : p.state !== "deleted") &&
      (!state.kind || state.kind === p.kind) &&
      (!state.availability || p.available === (state.availability === "yes")) &&
      `${p.terms.name} ${p.id}`.toLowerCase().includes(query));
    rows.sort((a, b) => (state.sort === "name" ? a.terms.name.localeCompare(b.terms.name)
      : state.sort === "price" ? price(a) - price(b) : a.position - b.position) || a.id.localeCompare(b.id));
    results.innerHTML = rows.length ? `<div class="table-wrap"><table>
      <thead><tr><th>Artwork</th><th>Product</th><th>Category</th><th>Price</th><th>Status</th><th>Owners</th></tr></thead>
      <tbody>${rows.map(p => `<tr><td><div class="shop-management-thumb">${shopFallback(p)}</div><small>Generated</small></td><td><button class="btn ghost small" data-edit-shop="${esc(p.id)}">${esc(p.terms.name)}</button>
      <small>${esc(p.id)}</small></td><td>${SHOP_KINDS[p.kind]}</td><td>${priceLabel(p)}</td>
      <td>${statusOptions[p.state]}${p.state === "draft" && p.published_state ? ` · live version ${p.published_state}` : ""}
      <small>${p.available ? "On sale" : "Unavailable"}</small></td><td>${p.owners}</td></tr>`).join("")}</tbody></table></div>`
      : '<p role="status">No products match your filters.</p>';
    results.querySelectorAll("[data-edit-shop]").forEach(b => b.onclick =
      () => editor(data.products.find(p => p.id === b.dataset.editShop)));
  }
  host.querySelector(".shop-management-filters").oninput = e => {
    state[e.target.name] = e.target.value;
    showList();
  };
  host.querySelector("[data-shop-new]").onclick = () => editor(null);
  host.querySelector("[data-shop-preview]").onclick = () => {
    dialog.innerHTML = `<h2 id="shopEditorTitle">Shop preview</h2>
      <div class="row"><button class="btn ghost" data-close-shop>Close</button></div>
      <div class="shop-grid">${data.products.filter(p => p.live).map(p => {
        const live = {...p, terms: p.live};
        return `<article class="shop-item"><div class="shop-art">${shopFallback(live)}</div>
          <h3>${esc(live.terms.name)}</h3><p>${esc(live.terms.blurb)}</p><p>${priceLabel(live)} · ${p.available ? "On sale" : "Unavailable"}</p></article>`;
      }).join("")}</div>`;
    dialog.querySelector("[data-close-shop]").onclick = () => dialog.close();
    dialog.showModal();
  };
  showList();

  function editor(row) {
    const fresh = !row;
    const locked = row?.state === "deleted";
    const kind = row?.kind || "collectible";
    const initial = row || {kind, id: "", position: 0, terms: {name: "", blurb: "", price: 100, ...data.defaults[kind]}};
    dialog.innerHTML = `<h2 id="shopEditorTitle">${fresh ? "Create product" : esc(row.terms.name)}</h2>
      <form><div class="shop-management-fields"></div>
      <section class="shop-management-art"><h3>Generated artwork</h3><div class="shop-art" data-preview></div></section>
      <p role="status" data-shop-message></p>
      <div class="row">
        ${locked ? "" : '<button class="btn" value="save">Save draft</button>'}
        ${fresh || locked ? "" : '<button class="btn" value="publish">Publish</button>'}
        ${row?.published_state && !locked ? '<button class="btn ghost" value="disable" formnovalidate>Disable</button><button class="btn ghost" value="retire" formnovalidate>Retire</button>' : ""}
        ${!fresh && !locked && !row.published_state ? '<button class="btn ghost" value="delete" formnovalidate>Delete draft</button>' : ""}
        <button class="btn ghost" type="button" data-close-shop>Close</button>
      </div>
      ${row && row.kind !== "service" && !locked ? '<div class="row"><label>New product ID<input name="duplicate_id"></label><button class="btn ghost" value="duplicate" formnovalidate>Duplicate as draft</button></div>' : ""}
      ${row ? '<details><summary>Audit history</summary><div data-shop-history></div></details>' : ""}
      </form>`;
    const form = dialog.querySelector("form");
    const fields = form.querySelector(".shop-management-fields");
    const message = form.querySelector("[data-shop-message]");
    const select = (name, label, entries, value, disabled = false) =>
      `<label>${label}<select name="${name}" ${disabled ? "disabled" : ""}>${shopOptions(entries, value)}</select></label>`;
    const input = (name, label, value, settings = "") =>
      `<label>${label}<input name="${name}" value="${esc(value ?? "")}" ${settings}></label>`;
    const date = value => value == null ? "" : new Date(value * 1000).toISOString().slice(0, 19);
    function drawFields(item) {
      const p = item.terms;
      const extra = item.kind === "service" ? [] : Object.keys(data.defaults[item.kind]);
      fields.innerHTML = `<fieldset ${locked ? "disabled" : ""}>
        ${input("id", "Product ID", item.id, fresh ? 'required pattern="[a-z][a-z0-9_\\-]{0,63}"' : "readonly")}
        ${select("kind", "Category", fresh ? Object.fromEntries(Object.entries(SHOP_KINDS).filter(([k]) => k !== "service")) : SHOP_KINDS, item.kind, !fresh)}
        ${input("name", "Name", p.name, "required maxlength=80")}
        <label>Description<textarea name="blurb" required maxlength="500">${esc(p.blurb)}</textarea></label>
        ${item.id === "reposition" ? input("base", "Base fee (wallet dollars)", p.base, "type=number min=0 max=100 required") +
          input("per_nm", "Fee per NM (wallet dollars)", p.per_nm, "type=number min=0 max=0.2 step=any required") :
          input("price", "Price (wallet dollars)", p.price, "type=number min=0 required")}
        ${input("position", "Display order", item.position, "type=number min=0 max=100000 required")}
        ${input("start", "Sale starts (UTC)", date(p.start), "type=datetime-local step=1")}
        ${input("end", "Sale ends (UTC, exclusive)", date(p.end), "type=datetime-local step=1")}
        ${p.until ? `<p>Original sale end · ${esc(p.until)} inclusive UTC</p>` : ""}
        ${extra.map(key => {
          const labels = {colour: "Background colour", accent: "Accent colour", mark: "SVG symbol",
            art: "Illustration", style: "Frame style", bonus: "Pay bonus (%)", days: "Duration (days)",
            max: "Maximum owned", icon: "Fallback icon", effect: "Operational effect"};
          if (data.choices[key]) {
            return select(key, labels[key], Object.fromEntries(data.choices[key].map(v => [v, v])), p[key]);
          }
          if (key === "effect") {
            const effects = item.kind === "timed" ? ["fleet"] : Object.keys(data.effects);
            return select(key, labels[key], Object.fromEntries(effects.map(v => [v, SHOP_EFFECT_NAMES[v]])), p[key], !fresh);
          }
          return input(key, labels[key], p[key], ["colour", "accent"].includes(key) ? "type=color" : "type=number min=1 required");
        }).join("")}</fieldset>
        ${row ? `<p>${statusOptions[row.state]} · Revision ${row.revision} · ${row.owners} owners</p>` : ""}`;
    }
    function read() {
      const values = Object.fromEntries(new FormData(form));
      const {id, kind: chosenKind, position, duplicate_id, ...terms} = values;
      for (const key of ["price", "base", "per_nm", "bonus", "days", "max"]) if (key in terms) terms[key] = Number(terms[key]);
      for (const key of ["start", "end"]) terms[key] = terms[key] ? Date.parse(terms[key] + "Z") / 1000 : null;
      if (row?.terms.effect) terms.effect = row.terms.effect;
      return {id, kind: chosenKind || row?.kind, position: Number(position), terms, duplicate_id};
    }
    function preview() {
      const values = locked ? row : read();
      const safe = {...values.terms};
      for (const key of ["colour", "accent"]) if (!/^#[0-9a-f]{6}$/i.test(safe[key])) safe[key] = "#182536";
      safe.icon ||= row?.terms.icon;
      dialog.querySelector("[data-preview]").innerHTML = shopFallback({...values, terms: safe});
    }
    drawFields(initial);
    preview();
    form.oninput = e => {
      if (e.target.name === "kind") {
        const values = read();
        drawFields({...values, terms: {name: values.terms.name, blurb: values.terms.blurb, price: values.terms.price, ...data.defaults[values.kind]}});
      }
      preview();
    };
    form.onsubmit = async e => {
      e.preventDefault();
      const requested = e.submitter.value;
      const action = fresh ? "create" : requested;
      const values = read();
      if (["publish", "disable", "retire", "delete"].includes(action) &&
          !confirm(`${e.submitter.textContent} this product?${row?.state === "draft" && ["disable", "retire"].includes(action) ? " This discards the unpublished changes." : ""}`)) return;
      const payload = {...values, id: action === "duplicate" ? values.duplicate_id : values.id,
        action, expected: row?.revision, source: row?.id};
      form.querySelectorAll("button").forEach(b => b.disabled = true);
      try {
        await api(url, {method: "POST", headers: {"Content-Type": "application/json", "X-Shop-CSRF": data.csrf}, body: payload});
        dialog.close();
        toast("Shop catalogue saved.");
        await staffShop();
      } catch (error) {
        message.textContent = error.message;
      } finally {
        form.querySelectorAll("button").forEach(b => b.disabled = false);
      }
    };
    form.querySelector("[data-close-shop]").onclick = () => dialog.close();
    if (row) {
      const details = form.querySelector("details");
      details.ontoggle = async () => {
        if (!details.open) return;
        const history = details.querySelector("[data-shop-history]");
        try {
          const result = await api("/api/staff/shop/history?id=" + encodeURIComponent(row.id));
          history.innerHTML = result.history.map(a =>
            `<p>${esc(new Date(a.occurred * 1000).toISOString())} · ${esc(a.actor)} · ${esc(a.action)} · revision ${a.revision}</p>`).join("")
            || "<p>No staff changes recorded.</p>";
        } catch (e) {
          history.textContent = e.message;
        }
      };
    }
    dialog.showModal();
  }
}
