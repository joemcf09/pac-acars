function ottoReleaseSummary(host, info = {}) {
  const {route, aircraft, count = 0, pounds = 0, cubic, room, volume, fuel, fob, uplift, block, arrival, review, stale} = info;
  const stamp = aviation.stamp;
  const bar = (label, selected, allowed) => {
    const percent = allowed > 0 && selected != null ? Math.round(100*selected/allowed) : null;
    return `<div class="otto-load-bar"><span>${label}</span><b class="${percent > 100 ? "otto-alert" : ""}">
      ${percent == null ? "Unavailable" : percent + "%"}</b>
      <progress aria-label="${label} utilization" max="100" value="${percent == null ? 0 : Math.min(100, percent)}"
        aria-valuetext="${percent == null ? "Unavailable" : percent + "%"}"></progress></div>`;
  };
  host.innerHTML = `<h3>Release summary</h3>
    <p class="otto-summary-route"><b>${esc(route || "Choose a route")}</b><small>${esc(aircraft || "Choose an aircraft")}</small></p>
    ${ottoDefinition([["Selected AWBs", count], ["Selected weight", ottoPounds(pounds)],
      ["Maximum allowable payload", ottoPounds(room)], ["Remaining payload", room == null ? "Unavailable" : ottoPounds(room-pounds)]])}
    ${bar("Payload", pounds, room)}${bar("Cargo volume", cubic, volume)}
    ${ottoDefinition([["Fuel onboard", fob == null ? "Unavailable" : ottoPounds(fob)],
      ["Estimated block fuel", fuel == null ? "Pending plan" : ottoPounds(fuel)],
      ["Estimated uplift", uplift == null ? "Unavailable" : ottoPounds(uplift)],
      ["Estimated block", block == null ? "Pending plan" : aviation.block(block)],
      ["Estimated arrival", arrival == null ? "Pending plan" : stamp(arrival)]])}
    <div class="otto-summary-finance">
      <h4>Financial estimate</h4>
      ${ottoDefinition([["Freight revenue", review ? ottoMoney(review.revenue) : "Pending review"],
        ["Operating expenses", review ? ottoMoney(review.cost) : "Pending review"],
        ["Contribution", review ? ottoMoney(review.revenue-review.cost) : "Pending review"]])}
      <small class="${stale ? "otto-alert" : "muted"}">${review ? "Current release review" : stale ? "Inputs changed. Review the release again." : "Calculated when you review the release."}</small>
    </div>`;
}
