// Day / night switch. The colours are chosen in partials/theme_head.html before the page is painted;
// here the button changes the choice, keeps it on this device, and in her account when she is signed in.
(function () {
  var html = document.documentElement, saved = html.getAttribute("data-theme-saved");   // null when signed out
  function own() { try { return localStorage.getItem("gc_theme"); } catch (e) { return null; } }
  function keepInAccount(theme) {
    if (saved === null || !window.fetch) return;
    fetch(html.getAttribute("data-theme-url"), { method: "POST", credentials: "same-origin", body: new URLSearchParams({ theme: theme }),
      headers: { "X-CSRFToken": document.querySelector('meta[name="csrf-token"]').content } }).catch(function () {});
  }
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-theme-toggle]");
    if (!btn) return;
    var theme = html.classList.contains("dark") ? "light" : "dark";
    try { localStorage.setItem("gc_theme", theme); } catch (err) { /* private window: this page and the account only */ }
    castleTheme(theme);
    keepInAccount(theme);
    if (window.castleAnnounce) castleAnnounce(theme === "dark" ? btn.dataset.nightOn : btn.dataset.dayOn);
  });
  // chosen before she signed in: copy it to an account that has no choice yet (once per visit)
  try {
    if (saved === "" && own() && !sessionStorage.getItem("gc_theme_sent")) { sessionStorage.setItem("gc_theme_sent", "1"); keepInAccount(own()); }
  } catch (e) { /* storage blocked */ }
  window.addEventListener("storage", function (e) { if (e.key === "gc_theme") castleTheme(); });   // other tabs
  window.addEventListener("pageshow", function (e) { if (e.persisted) castleTheme(); });           // back button
})();
