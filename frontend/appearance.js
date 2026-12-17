/* Visual preferences only. Test settings and permissions stay in the existing workspace. */
(() => {
  const root = document.documentElement;
  const system = window.matchMedia("(prefers-color-scheme: dark)");
  const narrow = window.matchMedia("(max-width: 1200px)");
  const themeKey = "qpilot.appearance.theme";
  const railKey = "qpilot.appearance.rail";
  function read(key) {
    try { return localStorage.getItem(key); } catch { return null; }
  }
  function save(key, value) {
    try { localStorage.setItem(key, value); } catch { /* session still works */ }
  }

  let preference = read(themeKey);
  let collapsed = read(railKey) === "collapsed";

  function render() {
    const dark = preference === "dark" || (preference !== "light" && system.matches);
    root.dataset.theme = dark ? "dark" : "light";
    document.querySelectorAll("[data-theme-toggle]").forEach(button => {
      button.textContent = dark ? "Light mode" : "Dark mode";
      button.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
    });
    const toggle = document.getElementById("railToggle");
    const sidebar = document.getElementById("side");
    if (!toggle || !sidebar) return;
    const hidden = collapsed && !narrow.matches;
    const label = hidden ? "Expand navigation" : "Collapse navigation";
    root.toggleAttribute("data-rail-collapsed", hidden);
    sidebar.inert = hidden;
    toggle.setAttribute("aria-expanded", String(!hidden));
    toggle.setAttribute("aria-label", label);
    toggle.title = label;
  }

  document.addEventListener("click", event => {
    if (event.target.closest("[data-theme-toggle]")) {
      preference = root.dataset.theme === "dark" ? "light" : "dark";
      save(themeKey, preference);
      render();
    } else if (event.target.closest("#railToggle")) {
      collapsed = !collapsed;
      save(railKey, collapsed ? "collapsed" : "expanded");
      render();
    }
  });
  system.addEventListener("change", render);
  narrow.addEventListener("change", render);
  render();
  // React mounts after this script on the dashboard. Sync the accessible label on first mount.
  const app = document.getElementById("root");
  if (app && !app.querySelector("[data-theme-toggle]")) {
    const observer = new MutationObserver(() => {
      if (!app.querySelector("[data-theme-toggle]")) return;
      observer.disconnect();
      render();
    });
    observer.observe(app, { childList: true, subtree: true });
  }
})();
