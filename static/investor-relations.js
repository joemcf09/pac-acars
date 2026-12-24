(() => {
  const appearance = document.querySelector("#ir-appearance");
  const preferred = matchMedia("(prefers-color-scheme: dark)");
  let theme;
  try { theme = localStorage.getItem("pac-theme"); } catch (_) { /* storage unavailable */ }
  const apply = () => {
    const mode = theme === "light" || theme === "dark" ? theme : preferred.matches ? "dark" : "light";
    document.documentElement.dataset.theme = mode;
    appearance.textContent = mode === "dark" ? "Light mode" : "Dark mode";
  };
  appearance.hidden = false;
  appearance.onclick = () => {
    theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    try { localStorage.setItem("pac-theme", theme); } catch (_) { /* use this page's selection */ }
    apply();
  };
  preferred.addEventListener("change", apply);
  apply();
  const print = document.querySelector("#ir-print");
  if (print) { print.hidden = false; print.onclick = () => window.print(); }
})();
