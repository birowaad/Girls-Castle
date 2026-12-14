// Mobile menu toggle (progressive enhancement; the site works without JS).
document.addEventListener("DOMContentLoaded", function () {
  var btn = document.querySelector("[data-menu]");
  var panel = document.getElementById("nav-collapse");
  if (btn && panel) {
    btn.addEventListener("click", function () {
      var open = panel.classList.toggle("open");
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }
});

// Offline / back-online notice, so a weak connection doesn't look like a broken site.
(function () {
  var bar = document.querySelector("[data-net]");
  if (!bar) return;
  var t = null;
  function show(text, keep) { bar.textContent = text; bar.hidden = false; clearTimeout(t); if (!keep) t = setTimeout(function () { bar.hidden = true; }, 3500); }
  window.addEventListener("offline", function () { show(bar.dataset.off, true); });
  window.addEventListener("online", function () { show(bar.dataset.on, false); });
  if (navigator.onLine === false) show(bar.dataset.off, true);
})();

// Installable app + offline reading of saved pages.
if ("serviceWorker" in navigator) {
  window.addEventListener("load", function () { navigator.serviceWorker.register("/sw.js").catch(function () {}); });
  document.addEventListener("submit", function (e) {
    if (/\/auth\/logout/.test(e.target.action || "") && navigator.serviceWorker.controller) navigator.serviceWorker.controller.postMessage("logout");
  });
}
