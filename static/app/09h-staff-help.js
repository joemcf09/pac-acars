/* Staff field guidance shared by Fleet and Scheduling. */
let staffHelpSequence = 0;
function staffHelp(label, explanation) {
  const description = "staff-help-" + ++staffHelpSequence;
  return `<button type="button" class="staff-help" aria-label="Help for ${esc(label)}"
    aria-describedby="${description}" data-staff-help="${esc(explanation)}">?</button>
    <span id="${description}" class="sr-only">${esc(explanation)}</span>`;
}

function staffHelpField(label, control, explanation) {
  const id = "staff-help-field-" + ++staffHelpSequence;
  return `<div class="staff-help-field staff-help-stacked"><div class="staff-help-caption">
    <label for="${id}">${esc(label)}</label>${staffHelp(label, explanation)}</div>
    ${control.replace(/^<(input|select)/, `<$1 id="${id}"`)}</div>`;
}

{
  let anchor, tooltip, pinned = false, touch = false;
  const find = event => event.target.closest?.("[data-staff-help]");
  const close = () => {
    tooltip?.remove();
    anchor = tooltip = null;
    pinned = false;
  };
  const openHelp = button => {
    if (anchor === button && tooltip?.isConnected) return;
    close();
    anchor = button;
    tooltip = document.createElement("div");
    tooltip.className = "staff-help-popover";
    tooltip.setAttribute("role", "tooltip");
    tooltip.setAttribute("aria-hidden", "true");
    tooltip.setAttribute("popover", "manual");
    tooltip.textContent = button.dataset.staffHelp;
    (button.closest("dialog") || document.body).append(tooltip);
    tooltip.showPopover();
    const rect = button.getBoundingClientRect();
    tooltip.style.left = Math.max(8, Math.min(rect.left, innerWidth - tooltip.offsetWidth - 8)) + "px";
    tooltip.style.top = (rect.bottom + tooltip.offsetHeight + 12 > innerHeight
      ? Math.max(8, rect.top - tooltip.offsetHeight - 6) : rect.bottom + 6) + "px";
  };
  document.addEventListener("pointerover", event => {
    const button = find(event);
    if (button && event.pointerType === "mouse" && !pinned) openHelp(button);
  });
  document.addEventListener("pointerout", event => {
    if (anchor && find(event) === anchor && !pinned && document.activeElement !== anchor) close();
  });
  document.addEventListener("pointerdown", event => {
    touch = event.pointerType !== "mouse";
    if (anchor && find(event) !== anchor) close();
  });
  document.addEventListener("focusin", event => {
    const button = find(event);
    if (button && !touch) openHelp(button);
  });
  document.addEventListener("focusout", event => { if (anchor && find(event) === anchor && !pinned) close(); });
  document.addEventListener("keydown", event => {
    touch = false;
    if (anchor && event.key === "Escape") { event.preventDefault(); close(); }
    else if (event.key === "Tab" && pinned) close();
  });
  document.addEventListener("click", event => {
    const button = find(event);
    if (!button) return;
    if (pinned && anchor === button) close();
    else { openHelp(button); pinned = true; }
  });
  document.addEventListener("scroll", () => { if (anchor) close(); }, true);
  window.addEventListener("resize", close);
}
