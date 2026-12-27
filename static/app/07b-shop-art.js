/* Custom art uses the same reserved display box as the generated fallback. */
function shopArtImage(source, variant, alt, sizes = "") {
  if (!/^\/(?:media\/shop|api\/staff\/shop\/artwork)\/[a-f0-9]{64}$/.test(source || "")) return "";
  const responsive = sizes ? ` srcset="${source}/small 192w, ${source}/medium 480w, ${source}/card 960w" sizes="${sizes}"` : "";
  return `<img class="shop-custom-image" src="${source}/${variant}"${responsive} alt="${esc(alt)}" decoding="async" loading="lazy">`;
}

document.addEventListener("load", event => {
  if (event.target.matches?.(".shop-custom-image") && event.target.naturalWidth) {
    event.target.parentElement.classList.add("shop-image-ready");
  }
}, true);
document.addEventListener("error", event => {
  if (event.target.matches?.(".shop-custom-image")) {
    event.target.parentElement.classList.remove("shop-image-ready");
    event.target.remove();
  }
}, true);

function shopArtwork(product, fallback, box, variant = "small", sizes = "") {
  const image = shopArtImage(product.artwork, variant, product.name, sizes);
  return image ? `<span class="shop-image-box ${box}"><span class="shop-image-fallback">${fallback}</span>${image}</span>` : fallback;
}

function shopOverlay(source) {
  const image = shopArtImage(source, "medium", "", "260px");
  return image ? `<span class="shop-frame-overlay" aria-hidden="true">${image}</span>` : "";
}

function shopPortrait(flair, src, name) {
  const photo = `<img src="${esc(src)}" alt="Portrait of ${esc(name)}" class="${frameCls(flair)}">`;
  const overlay = shopOverlay(flair?.frame_art?.portrait_overlay);
  return overlay ? `<span class="shop-framed-portrait">${photo}${overlay}</span>` : photo;
}

function shopFrameArtwork(frame, src = "/static/pilot-photo-default.svg") {
  const fallback = `<div class="frame-demo frame-${esc(frame.style || frame.id)}"><img src="${esc(src)}" alt="Badge frame preview">${shopOverlay(frame.portrait_overlay)}</div>`;
  return shopArtwork(frame, fallback, "shop-image-square");
}

function drawShopImage(context, image, left, top, width, height) {
  const scale = Math.min(width / image.width, height / image.height);
  const w = image.width * scale, h = image.height * scale;
  context.drawImage(image, left + (width - w) / 2, top + (height - h) / 2, w, h);
}

async function badgePatchImage(patch) {
  if (patch.kind === "relief") {
    return await loadImg(patch.artwork) || await loadImg(patch.artwork.replace(/\/current$/, "/generated"));
  }
  const art = patch.artwork ? await loadImg(patch.artwork + "/small") : null;
  if (art) return art;
  const svg = generatedPatch(patch, 104).replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ');
  const url = URL.createObjectURL(new Blob([svg], {type: "image/svg+xml"}));
  try {
    return await loadImg(url);
  } finally {
    URL.revokeObjectURL(url);
  }
}

function confirmShopPurchase(item, text, button) {
  if (!item.artwork) return Promise.resolve(confirm(text));
  const dialog = document.createElement("dialog");
  dialog.className = "shop-management-dialog";
  dialog.setAttribute("aria-label", "Confirm purchase");
  const artwork = button.closest(".shop-item")?.querySelector(".shop-art").innerHTML || "";
  dialog.innerHTML = `<form method="dialog"><h2>Confirm purchase</h2>
    <div class="shop-art">${artwork}</div>
    <p>${esc(text)}</p><div class="row"><button class="btn ghost" value="cancel" autofocus>Cancel</button>
    <button class="btn" value="buy">Confirm purchase</button></div></form>`;
  document.body.append(dialog);
  return new Promise(resolve => {
    dialog.addEventListener("close", () => {
      const approved = dialog.returnValue === "buy";
      dialog.remove();
      button.focus();
      resolve(approved);
    }, {once: true});
    dialog.showModal();
  });
}
