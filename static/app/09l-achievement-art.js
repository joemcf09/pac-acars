/* Artwork controls share PAC's image validator and media store across modules. */
const achievementArtRoutes = {
  campaign: "/api/staff/cargo-campaign-art",
  relief: "/api/staff/relief-art",
  tour: "/api/staff/programme-art"
};

function artworkButton(kind, key, label = "Patch artwork") {
  return `<button class="btn ghost small" type="button" data-artwork-inspect="${esc(kind)}"
    data-artwork-key="${esc(key)}">${esc(label)}</button>`;
}

const artworkEditors = new WeakSet();
function bindArtworkEditor(host) {
  if (artworkEditors.has(host)) return;
  artworkEditors.add(host);
  host.addEventListener("click", async event => {
    const button = event.target.closest("[data-artwork-inspect]");
    if (!button) return;
    const path = achievementArtRoutes[button.dataset.artworkInspect] + "/" + encodeURIComponent(button.dataset.artworkKey);
    button.disabled = true;
    let dialog = host.querySelector(".achievement-art-dialog");
    if (!dialog) {
      dialog = document.createElement("dialog");
      dialog.className = "achievement-art-dialog";
      dialog.setAttribute("aria-labelledby", "achievementArtTitle");
      host.append(dialog);
    }
    try {
      const data = await api(path);
      if (!host.isConnected || dialog.open) return;
      draw(data);
      dialog.showModal();
    } catch (error) {
      toast(error.message);
    } finally { if (button.isConnected) button.disabled = false; }

    function draw(data, message = "") {
      const figure = (label, href, current = false) => `<figure>${current ? achievementImage(href, label)
        : `<img src="${esc(href)}" alt="${esc(label)}">`}<figcaption>${label}</figcaption></figure>`;
      dialog.innerHTML = `<h2 id="achievementArtTitle">${esc(data.title)} artwork</h2>
        <p><b>Current source</b> · <span data-current-art-source>${esc(data.source)}</span></p>
        <div class="achievement-art-previews">${figure("Current artwork", data.current, true)}
          ${figure("Generated fallback", data.generated)}
          ${data.custom ? figure("Custom artwork", data.custom) : ""}</div>
        <div class="row">
          <a download href="${esc(data.current + (data.current.includes("?") ? "&" : "?") + "download=1")}">Download current artwork</a>
          <a download href="${esc(data.generated)}?download=1">Download generated fallback</a>
        </div>
        ${data.can_manage ? `<form>
          <label class="field">Image file <input type="file" name="image" required accept="image/png,image/jpeg,image/webp"></label>
          <p class="muted">PNG, WebP or JPEG up to 10 MB. A square 1024 × 1024 image with transparency works well for patches.</p>
          <div class="row"><button class="btn" type="submit">${data.revision ? "Replace custom artwork" : "Upload custom artwork"}</button>
            ${data.revision ? '<button type="button" class="btn ghost" data-artwork-restore>Restore original artwork</button>' : ""}</div>
        </form>` : ""}
        <p role="status">${esc(message)}</p>
        <button class="btn ghost" type="button" data-artwork-close>Close</button>`;
      dialog.querySelector("[data-artwork-close]").onclick = () => dialog.close();
      if (!data.can_manage) return;
      const save = async action => {
        const form = dialog.querySelector("form");
        const fields = action === "upload" ? new FormData(form) : new FormData();
        fields.set("action", action);
        fields.set("revision", data.revision || "");
        const controls = [...form.querySelectorAll("button,input")];
        controls.forEach(el => { el.disabled = true; });
        try {
          const reply = await fetch(path, {method: "POST", headers: {"X-Artwork-Confirmation": data.confirmation}, body: fields});
          const updated = await reply.json().catch(() => ({}));
          if (!reply.ok) throw new Error(updated.error || "Unable to save artwork.");
          const change = {kind: button.dataset.artworkInspect, key: button.dataset.artworkKey, source: updated.source};
          refreshAchievementArtwork(change);
          if (updated.published) achievementArtworkChannel?.postMessage(change);
          if (dialog.open && host.isConnected) {
            draw(updated, action === "upload" ? "Custom artwork saved." : "Original artwork restored.");
            dialog.querySelector("[data-artwork-close]").focus();
          }
        } catch (error) {
          dialog.querySelector("[role=status]").textContent = error.message;
        } finally { controls.forEach(el => { el.disabled = false; }); }
      };
      dialog.querySelector("form").onsubmit = event => { event.preventDefault(); save("upload"); };
      const restore = dialog.querySelector("[data-artwork-restore]");
      if (restore) restore.onclick = () => {
        if (confirm("Restore the original artwork for this achievement?")) save("restore");
      };
    }
  });
}

function earnedBadgeArtwork(badge) {
  return badge.artwork ? achievementImage(badge.artwork, "", "earned-artwork") : "PAC";
}

function achievementImage(src, alt, cssClass = "", size = 0) {
  return `<img src="${esc(src)}" data-achievement-current="${esc(src)}" alt="${esc(alt)}" class="${esc(cssClass)}"
    ${size ? `width="${size}" height="${size}" loading="lazy"` : ""}>`;
}

function reliefPatchDetails(patch) {
  const date = value => new Date(value * 1000).toLocaleDateString(undefined, { dateStyle: "medium", timeZone: "UTC" });
  return `<small>${esc(patch.region)} · ${esc(date(patch.operation_date))}</small>
    <small>${fmt(patch.flights)} ${patch.flights === 1 ? "flight" : "flights"} · ${fmt(patch.cargo_lbs)} lb delivered</small>
    <small>First earned ${esc(date(patch.first_earned))}</small>`;
}

function reliefPatchShelf(patches, customize = false) {
  if (!patches?.length) return "";
  return `<section class="ce-awards relief-awards"><h3>Earned humanitarian operation patches</h3>
    <div>${patches.map(p => `<figure>${achievementImage(p.artwork, p.name + " patch", "relief-patch-image", 80)}
      <figcaption><b>${esc(p.name)}</b>${reliefPatchDetails(p)}</figcaption></figure>`).join("")}</div>
    ${customize ? `<button type="button" class="btn ghost small" onclick="S.shopTab='mine'; show('shop')">Choose featured patches</button>` : ""}</section>`;
}

function reloadAchievementImage(img) {
  const url = new URL(img.dataset.achievementCurrent, location.href);
  delete img.dataset.achievementFallback;
  url.searchParams.set("v", Date.now());
  img.src = url.href;
}

function refreshAchievementArtwork(change) {
  if (!change || !Object.hasOwn(achievementArtRoutes, change.kind) || typeof change.key !== "string") return;
  const key = encodeURIComponent(change.key);
  const paths = [`${achievementArtRoutes[change.kind]}/${key}/current`, `/media/achievement/${change.kind}/${key}/current`];
  for (const img of document.querySelectorAll("img[data-achievement-current]")) {
    if (paths.includes(img.dataset.achievementCurrent.split("?")[0])) reloadAchievementImage(img);
  }
  const id = `${change.kind}:${change.key}`;
  for (const status of document.querySelectorAll("[data-artwork-source]")) {
    if (status.dataset.artworkSource === id) status.textContent = change.source;
  }
}

let achievementArtworkChannel;
try {
  achievementArtworkChannel = new BroadcastChannel("pac-achievement-artwork");
  achievementArtworkChannel.onmessage = event => refreshAchievementArtwork(event.data);
} catch (_) { /* The active page can still update its own images. */ }

window.addEventListener("focus", () => {
  for (const img of document.querySelectorAll("img[data-achievement-current]")) {
    if (img.getClientRects().length) reloadAchievementImage(img);
  }
});

document.addEventListener("error", event => {
  const img = event.target;
  if (!(img instanceof HTMLImageElement) || !img.dataset.achievementCurrent) return;
  if (img.dataset.achievementFallback === "generic") return;
  const status = img.closest(".cargo-campaign, .achievement-art-dialog")
    ?.querySelector("[data-artwork-source], [data-current-art-source]");
  if (img.dataset.achievementFallback === "generated") {
    img.dataset.achievementFallback = "generic";
    img.src = "/static/pac-logo.png";
    if (status) status.textContent = "Generic";
  } else {
    img.dataset.achievementFallback = "generated";
    img.src = img.dataset.achievementCurrent.replace(/\/current(?:\?.*)?$/, "/generated");
    if (status) status.textContent = "Generated";
  }
}, true);
