/* The streak celebration (partials/_streak_pop.html): opens once, and touching the flame throws more sparks. */
(function () {
  "use strict";
  var box = document.getElementById("streak-pop"), key = "gc_pop";
  if (!box || !box.showModal) return;
  var mark = box.dataset.kind + box.querySelector("[data-count]").dataset.count + new Date().toDateString();
  try { if (sessionStorage.getItem(key) === mark) return; sessionStorage.setItem(key, mark); } catch (e) { /* private window */ }
  box.showModal();
  /* told to the server only once it is on her screen: on a lost connection it opens again another day */
  var data = new FormData(), meta = document.querySelector('meta[name="csrf-token"]');
  data.append("kind", box.dataset.kind);
  if (window.fetch) fetch(box.dataset.url, { method: "POST", body: data, credentials: "same-origin", keepalive: true,
    headers: { "X-CSRFToken": meta ? meta.content : "" } }).catch(function () { /* offline */ });

  var still = document.documentElement.classList.contains("a11y") ||
    (window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);
  var flame = box.querySelector("[data-flame]"), size = 1;
  flame.addEventListener("click", function () {
    size = Math.min(1.3, size + .06);
    flame.style.setProperty("--grow", size);
    if (still) return;
    var bits = box.querySelector(".st-bits"), copy = bits.cloneNode(true);
    bits.replaceWith(copy);                       // starts the sparks again
  });
  box.addEventListener("click", function (e) { if (e.target === box) box.close(); });
})();
