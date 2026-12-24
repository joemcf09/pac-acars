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

const artworkEditors = new WeakMap();
function bindArtworkEditor(host, onChange) {
  const bound = artworkEditors.has(host);
  artworkEditors.set(host, onChange);
  if (bound) return;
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
      const figure = (label, href) => `<figure><img src="${esc(href)}" alt="${esc(label)}"><figcaption>${label}</figcaption></figure>`;
      dialog.innerHTML = `<h2 id="achievementArtTitle">${esc(data.title)} artwork</h2>
        <p><b>Current source</b> · ${esc(data.source)}</p>
        <div class="achievement-art-previews">${figure("Current artwork", data.current)}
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
            ${data.revision ? '<button type="button" class="btn ghost" data-artwork-restore>Restore generated artwork</button>' : ""}</div>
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
          if (dialog.open && host.isConnected) {
            draw(updated, action === "upload" ? "Custom artwork saved." : "Original artwork restored.");
            dialog.querySelector("[data-artwork-close]").focus();
            artworkEditors.get(host)?.(button.dataset.artworkKey, updated);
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
  return badge.artwork ? `<img src="${esc(badge.artwork)}" alt="" class="earned-artwork">` : "PAC";
}

document.addEventListener("error", event => {
  const img = event.target;
  if (!(img instanceof HTMLImageElement) || !img.dataset.achievementFallback) return;
  const fallback = img.dataset.achievementFallback;
  delete img.dataset.achievementFallback;
  img.src = fallback;
}, true);
